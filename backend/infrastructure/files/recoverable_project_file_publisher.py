"""Frozen-effect publisher with durable backups and exclusive target creation."""

from contextlib import contextmanager
import os
import re
import shutil
import stat
from datetime import datetime
from hashlib import file_digest
from pathlib import Path
from uuid import uuid4
from backend.application.project_file_generation_types import ProjectFileTargetLockedError

from backend.infrastructure.files.recoverable_output_publisher import (
    file_hash, file_identity, require_safe_output_path,
)
from backend.infrastructure.files.project_folder_required_forms_gateway import _move_without_replace
from backend.infrastructure.files.generation_journal import fingerprint


_TIMESTAMP_DIRECTORY = re.compile(r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}(?:_\d{2,})?")


def _backup_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d_%H-%M-%S")


def _next_backup_path(parent: Path, name: str, *, reserved=(), file=False) -> Path:
    require_safe_output_path(parent)
    occupied = {entry.name.casefold() for entry in parent.iterdir()} if parent.exists() else set()
    occupied.update(path.name.casefold() for path in reserved if path.parent == parent)
    if name.casefold() not in occupied:
        return parent / name
    stem, extension = (Path(name).stem, Path(name).suffix) if file else (name, "")
    for index in range(2, len(occupied) + 2):
        candidate = f"{stem}_{index:02}{extension}"
        if candidate.casefold() not in occupied:
            return parent / candidate
    raise ValueError("Unable to choose a unique project file backup name.")


def sync_file(path):
    with Path(path).open("r+b") as handle:
        os.fsync(handle.fileno())


def sync_directory(path):
    if os.name != "nt":
        descriptor = os.open(path, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def _overwrite_original_path(stage: Path, target: Path) -> Path:
    return stage.parent / ".overwrite-original" / target.name


def _open_overwrite_file(path, *, delete=False):
    if os.name != "nt":
        return path.open("rb")
    import ctypes
    import msvcrt
    import pywintypes
    import win32con
    import win32file

    from backend.infrastructure.project_library.material_paths import material_io_path

    access = win32con.GENERIC_READ | (win32con.DELETE if delete else 0)
    # Deny replacement and edits while the verified output and original are in use.
    try:
        handle = win32file.CreateFile(str(material_io_path(path)), access, win32con.FILE_SHARE_READ,
                                      None, win32con.OPEN_EXISTING, win32file.FILE_FLAG_OPEN_REPARSE_POINT, None)
    except pywintypes.error as exc:
        raise ctypes.WinError(exc.winerror) from exc
    try:
        descriptor = msvcrt.open_osfhandle(int(handle), os.O_RDONLY | os.O_BINARY)
    except BaseException:
        handle.Close()
        raise
    handle.Detach()
    return os.fdopen(descriptor, "rb")


@contextmanager
def _verified_overwrite_file(path, expected_identity, expected_sha, *, delete=False):
    require_safe_output_path(path)
    with _open_overwrite_file(path, delete=delete) as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or [info.st_dev, info.st_ino] != expected_identity
                or file_digest(stream, "sha256").hexdigest() != expected_sha
                or file_identity(path) != expected_identity):
            raise ValueError("An Application Form changed during overwrite; retain files for review.")
        yield stream


def _remove_overwrite_original(path, expected_identity, expected_sha):
    """On Windows, mark the same verified handle for deletion before releasing it."""
    with _verified_overwrite_file(path, expected_identity, expected_sha, delete=True) as stream:
        if os.name == "nt":
            import ctypes
            import msvcrt
            import pywintypes
            import win32file

            try:
                win32file.SetFileInformationByHandle(msvcrt.get_osfhandle(stream.fileno()),
                                                     win32file.FileDispositionInfo, b"\x01")
            except pywintypes.error as exc:
                raise ctypes.WinError(exc.winerror) from exc
        else:
            path.unlink()


def _copy_restoration_file(source, destination):
    if os.name == "nt":
        import ctypes
        import pywintypes
        import win32file
        from backend.infrastructure.project_library.material_paths import material_io_path

        # A stream copy of the DOCX bytes would drop NTFS alternate streams and
        # other native file metadata. Refuse collisions at the OS copy boundary.
        try:
            win32file.CopyFile(str(material_io_path(source)), str(material_io_path(destination)), True)
        except pywintypes.error as exc:
            raise ctypes.WinError(exc.winerror) from exc
        sync_file(destination)
    else:
        with destination.open("xb") as output, source.open("rb") as original:
            shutil.copyfileobj(original, output)
            output.flush()
            os.fsync(output.fileno())
        shutil.copystat(source, destination)


def target_action(action, *args):
    """Only classify filesystem calls, never journal or database permission errors."""
    try:
        return action(*args)
    except PermissionError as exc:
        raise ProjectFileTargetLockedError(str(exc)) from exc


class RecoverableProjectFilePublisher:
    def __init__(self, journal, state, verify_workspace=None):
        self.journal, self.state = journal, state
        self.verify_workspace = verify_workspace or (lambda: None)

    def prepare(self, stage, target, backup, *, expected_prior=None, expected_identity=None):
        stage, target = Path(stage), Path(target)
        for path in (stage, target):
            require_safe_output_path(path)
        prior = file_hash(target)
        if expected_prior is not None and prior != expected_prior:
            raise ValueError("Target changed during generation.")
        if expected_identity is not None and file_identity(target) != expected_identity:
            raise ValueError("Target identity changed during generation.")
        if prior is not None and backup is None:
            raise ValueError("Target reappeared; existing files require explicit backup replacement.")
        if backup is not None and prior is None:
            raise ValueError("Replacement target changed during generation.")
        sync_file(stage)
        effect = {"stage": str(stage), "target": str(target), "backup": str(backup) if backup else None,
                  "sha": file_hash(stage), "identity": file_identity(stage),
                  "prior": prior, "prior_identity": file_identity(target) if prior else None,
                  "phase": "ready", "stage_parent_identity": file_identity(stage.parent),
                  "target_parent_identity": file_identity(target.parent),
                  "backup_parent_identity": None}
        if backup:
            directories = []
            parent = Path(backup).parent
            while not parent.exists():
                directories.append({"path": str(parent), "identity": None})
                parent = parent.parent
            require_safe_output_path(parent)
            effect["history_anchor"] = {"path": str(parent), "identity": file_identity(parent)}
            effect["history_directories"] = list(reversed(directories))
        # Also prove hard-link support and volume compatibility before archiving.
        if stage.stat().st_dev != target.parent.stat().st_dev:
            raise ValueError("Staging and target must use the same filesystem volume.")
        probe = stage.parent / ("link-probe-" + uuid4().hex)
        os.link(stage, probe)
        probe.unlink()
        return effect

    def publish(self, effect, *, before_install=None):
        self.verify_workspace()
        stage, target = Path(effect["stage"]), Path(effect["target"])
        self._verify_publication_paths(stage, target, effect)
        if file_hash(stage) != effect["sha"] or file_identity(stage) != effect["identity"]:
            raise ValueError("The owned staged file changed; retain it for recovery.")
        backup = Path(effect["backup"]) if effect["backup"] else None
        if effect.get("overwrite_original"):
            self._verify_overwrite_location(stage, target, backup, effect)
        if backup is not None and effect.get("timestamped_backup") and backup.parent.exists():
            self._verify_history_root(backup.parent.parent, self.state["backup_batch"])
        if backup is not None and effect["phase"] not in {"ready", "backup_intent"}:
            self._verify_backup(backup, effect)
        if target.exists() and target_action(file_hash, target) == effect["sha"] and file_identity(target) == effect["identity"]:
            effect["phase"] = "published"
            self.journal.save(self.state)
            return
        if effect["phase"] == "published":
            raise ValueError("Published target changed; recovery cannot overwrite manual changes.")
        if backup is not None:
            require_safe_output_path(backup)
            if backup.exists():
                self._verify_backup(backup, effect)
            else:
                if effect["phase"] not in {"ready", "backup_intent"}:
                    raise ValueError("The retained previous file disappeared; recovery stopped.")
                if effect.get("timestamped_backup"):
                    self._archive_to_timestamp_batch(stage, target, backup, effect)
                else:
                    self._verify_prior(target, effect)
                    effect["phase"] = "backup_intent"
                    self.journal.save(self.state)
                    self._prepare_history(effect)
                    effect["backup_parent_identity"] = file_identity(backup.parent)
                    self.journal.save(self.state)
                    self._archive_original(target, backup, effect)
                # A manual replacement racing the move is retained for review.
                self._verify_backup(backup, effect)
            if target.exists():
                raise ValueError("Target reappeared after backup; recovery stopped.")
            # A process may have died immediately after the archive move, before
            # any flush. Recovery must establish durability again before linking.
            target_action(sync_file, backup)
            sync_directory(backup.parent)
            if effect.get("timestamped_backup"):
                sync_directory(backup.parent.parent)
            sync_directory(target.parent)
            effect["phase"] = "removed"
            self.journal.save(self.state)
        elif target.exists():
            raise ValueError("Target reappeared; exclusive publication refused it.")
        effect["phase"] = "publication_intent"
        self.journal.save(self.state)
        self.verify_workspace()
        if backup is not None and effect.get("timestamped_backup"):
            self._verify_history_root(backup.parent.parent, self.state["backup_batch"])
            require_safe_output_path(backup)
            if (file_identity(backup.parent) != effect["backup_parent_identity"]
                    or file_identity(backup) != effect["prior_identity"]):
                raise ValueError("History backup changed; retain both files for review.")
        if backup is not None and effect.get("overwrite_original"):
            self._verify_overwrite_directories(effect)
            self._verify_backup(backup, effect)
        if before_install:
            before_install()
        self._verify_publication_paths(stage, target, effect)
        if file_identity(stage) != effect["identity"]:
            raise ValueError("The owned staged file changed; retain it for recovery.")
        target_action(os.link, stage, target)
        target_action(sync_file, target)
        sync_directory(target.parent)
        if file_identity(target) != effect["identity"] or file_hash(target) != effect["sha"]:
            raise ValueError("Published target changed before receipt verification.")
        effect["phase"] = "published"
        self.journal.save(self.state)

    def cancel_uninstalled_application(self, effect):
        """Leave an expired candidate uninstalled and restore any verified archived original."""
        return self._cancel_uninstalled("application_form", "application_cancel_pending", effect)

    def cancel_uninstalled_record(self, key, effect):
        if key not in {"test_record", "llcr_record", "cr_record"}:
            raise ValueError("The saved candidate does not belong to a record form.")
        return self._cancel_uninstalled(key, "record_form_cancel_pending", effect)

    def _cancel_uninstalled(self, key, pending_flag, effect):
        if (not effect.get(pending_flag) or effect["phase"] == "published"
                or self.state["effects"].get(key) is not effect):
            raise ValueError("The file has no unpublished replacement to cancel.")
        self.verify_workspace()
        stage, target = (Path(effect[key]) for key in ("stage", "target"))
        self._verify_publication_paths(stage, target, effect)
        if effect["phase"] == "ready":
            return False  # No archive or installation has been attempted.
        if target.exists():
            identity = file_identity(target)
            if identity == effect.get("restore_identity"):
                with _verified_overwrite_file(target, identity, effect["prior"]):
                    sync_directory(target.parent)
                return True  # Process loss after the exclusive restoration.
            if effect["phase"] == "backup_intent" and identity == effect["prior_identity"]:
                self._verify_prior(target, effect)
                return False
            raise ValueError("The destination contains a different file. Retain it and the recovery files.")
        if not effect["backup"]:
            return False
        backup = Path(effect["backup"])
        if effect.get("timestamped_backup"):
            batch = self.state["backup_batch"]
            self._verify_history_root(backup.parent.parent, batch)
            if not backup.exists() and effect["phase"] == "backup_intent" and batch.get("pending"):
                pending_backup = Path(batch["pending"]) / backup.name
                self._verify_backup(pending_backup, effect)
                self._archive_to_timestamp_batch(stage, target, backup, effect)
        self._verify_backup(backup, effect)
        restore = self._prepare_restoration(stage, target, backup, effect)
        self._install_restored_application(stage, target, restore, effect)
        return True

    def complete_application_publication(self, effect):
        """Remove only the verified private aliases after durable output registration."""
        if (effect.get("application_cleanup") != "pending" or effect["phase"] != "published"
                or self.state["effects"].get("application_form") is not effect):
            raise ValueError("The Application Form publication was not registered.")
        self.verify_workspace()
        stage, target = (Path(effect[key]) for key in ("stage", "target"))
        self._verify_publication_paths(stage, target, effect)
        try:
            with _verified_overwrite_file(target, effect["identity"], effect["sha"]):
                if effect.get("overwrite_original"):
                    self._discard_overwrite_original(stage, target, effect)
                self._clean_link(stage, effect["stage_parent_identity"], effect["identity"], effect["sha"])
        except PermissionError as exc:
            raise ProjectFileTargetLockedError(str(exc)) from exc

    def rollback_application_publication(self, effect):
        """Undo only our verified link and exclusively restore the previous contents."""
        if (effect.get("application_verification") != "rollback_pending" or effect["phase"] != "published"
                or self.state["effects"].get("application_form") is not effect or effect.get("application_cleanup")):
            raise ValueError("The Application Form has no unregistered publication to restore.")
        self.verify_workspace()
        stage, target = Path(effect["stage"]), Path(effect["target"])
        self._verify_publication_paths(stage, target, effect)
        backup = Path(effect["backup"]) if effect["backup"] else None
        if backup:
            if effect.get("overwrite_original"):
                self._verify_overwrite_location(stage, target, backup, effect)
                self._verify_overwrite_directories(effect)
            if effect.get("timestamped_backup"):
                self._verify_history_root(backup.parent.parent, self.state["backup_batch"])
            self._verify_backup(backup, effect)
            restore = self._prepare_restoration(stage, target, backup, effect)
            if target.exists() and file_identity(target) == effect["restore_identity"]:
                # Process loss after the exclusive move and before recording completion.
                with _verified_overwrite_file(target, effect["restore_identity"], effect["prior"]):
                    sync_directory(target.parent)
                return
            with _verified_overwrite_file(restore, effect["restore_identity"], effect["prior"]):
                pass
        if target.exists():
            target_action(_remove_overwrite_original, target, effect["identity"], effect["sha"])
        sync_directory(target.parent)
        if backup:
            self._install_restored_application(stage, target, restore, effect)

    def _install_restored_application(self, stage, target, restore, effect):
        self.verify_workspace()
        self._verify_publication_paths(stage, target, effect)
        with _verified_overwrite_file(restore, effect["restore_identity"], effect["prior"]):
            pass
        target_action(_move_without_replace, restore, target)
        with _verified_overwrite_file(target, effect["restore_identity"], effect["prior"]):
            sync_directory(target.parent)
            sync_directory(restore.parent)

    def _prepare_restoration(self, stage, target, backup, effect):
        # Keep an independent History copy. Prepare and identify all recovery bytes
        # before the first change to the operator-visible target.
        if "restore_file" not in effect:
            restore = stage.parent / f"restore-{uuid4().hex}{target.suffix}"
            with _verified_overwrite_file(backup, effect["prior_identity"], effect["prior"]):
                _copy_restoration_file(backup, restore)
            if file_hash(restore) != effect["prior"]:
                raise ValueError("The prepared restoration differs from the retained original.")
            sync_directory(restore.parent)
            effect.update(restore_file=str(restore), restore_identity=file_identity(restore))
            self.journal.save(self.state)
        restore = Path(effect["restore_file"])
        if restore.parent != stage.parent or restore in {stage, target, backup}:
            raise ValueError("The restoration path changed.")
        require_safe_output_path(restore)
        return restore

    def _discard_overwrite_original(self, stage, target, effect):
        backup = Path(effect["backup"])
        self._verify_overwrite_location(stage, target, backup, effect)
        self._verify_overwrite_directories(effect)
        require_safe_output_path(backup)
        if backup.exists():
            self._verify_backup(backup, effect)
        # Older releases kept their completed stage hardlink. Only use aliases proven
        # by a matching prior receipt for this target and this exact file identity.
        for alias in effect.get("overwrite_aliases", []):
            self._clean_link(Path(alias["path"]), alias["parent_identity"], effect["prior_identity"], effect["prior"])
        self._clean_link(backup, effect["backup_parent_identity"], effect["prior_identity"], effect["prior"])

    @staticmethod
    def _clean_link(path, parent_identity, expected_identity, expected_sha):
        require_safe_output_path(path)
        if path.exists():
            if file_identity(path.parent) != parent_identity:
                raise ValueError("The Application Form staging directory changed; retain files for review.")
            _remove_overwrite_original(path, expected_identity, expected_sha)
        # A missing link is valid after a crash between deletion and the final receipt.
        sync_directory(path.parent)

    def _verify_overwrite_location(self, stage, target, backup, effect):
        if (self.state["effects"].get("application_form") is not effect
                or backup != _overwrite_original_path(stage, target)):
            raise ValueError("The saved original Application Form location is invalid.")

    @staticmethod
    def _verify_overwrite_directories(effect):
        for recorded in (effect["history_anchor"], *effect["history_directories"]):
            path = Path(recorded["path"])
            require_safe_output_path(path)
            if not path.is_dir() or file_identity(path) != recorded["identity"]:
                raise ValueError("The retained Application Form directory changed; recovery stopped.")

    @staticmethod
    def _verify_publication_paths(stage, target, effect):
        for path in (stage, target):
            require_safe_output_path(path)
        if (file_identity(stage.parent) != effect["stage_parent_identity"]
                or file_identity(target.parent) != effect["target_parent_identity"]):
            raise ValueError("Publication parent directory changed; retain files for review.")

    def _archive_to_timestamp_batch(self, stage, target, backup, effect):
        batch = self.state["backup_batch"]
        history = Path(self.state["workspace"]["local"]) / "History"
        if backup.parent != Path(batch["path"]) or backup.parent.parent != history:
            raise ValueError("The saved project backup directory is invalid.")
        require_safe_output_path(history)
        if batch["history_identity"] is None:
            history.mkdir(exist_ok=True)
            require_safe_output_path(history)
            batch["history_identity"] = file_identity(history)
            self.journal.save(self.state)
        self._verify_history_root(history, batch)
        if history.stat().st_dev != target.parent.stat().st_dev:
            raise ValueError("The project and its backup directory must use the same filesystem volume.")

        if backup.parent.exists():
            if not backup.parent.is_dir() or file_identity(backup.parent) != batch["identity"]:
                raise ValueError("The project backup directory changed; retain files for review.")
            self._move_original_to_backup(target, backup, effect, batch["identity"])
            return

        # The visible timestamp directory appears atomically with its first old
        # file. Its identity, pending path and final path survive process loss.
        pending = self._pending_backup_directory(stage, batch, effect["stage_parent_identity"])
        pending_backup = pending / backup.name
        if pending_backup.exists():
            self._verify_backup(pending_backup, effect)
        else:
            self._move_original_to_backup(target, pending_backup, effect, batch["identity"])
        self._verify_backup(pending_backup, effect)
        target_action(sync_file, pending_backup)
        sync_directory(pending)
        self._verify_history_root(history, batch)
        require_safe_output_path(backup.parent)
        if file_identity(pending) != batch["identity"]:
            raise ValueError("The staged project backup directory changed; retain files for review.")
        target_action(_move_without_replace, pending, backup.parent)
        sync_directory(pending.parent)
        self._verify_history_root(history, batch)

    def _pending_backup_directory(self, stage, batch, stage_parent_identity):
        if batch["pending"] is None:
            # A crash before saving this identity can leave an empty private
            # directory, but no operator file can have been moved into it.
            pending = stage.parent / f".connlab-backup-{uuid4().hex}"
            require_safe_output_path(pending)
            if file_identity(pending.parent) != stage_parent_identity:
                raise ValueError("The staged project backup parent changed; retain files for review.")
            pending.mkdir()
            batch.update(pending=str(pending), identity=file_identity(pending),
                         pending_parent_identity=stage_parent_identity)
            self.journal.save(self.state)
        pending = Path(batch["pending"])
        operation_stage = Path(self.state["workspace"]["stage_parent"]) / self.state["operation_id"]
        require_safe_output_path(pending)
        if (pending.parent.parent != operation_stage or not pending.is_dir()
                or file_identity(pending) != batch["identity"]
                or file_identity(pending.parent) != batch["pending_parent_identity"]):
            raise ValueError("The staged project backup directory changed; retain files for review.")
        return pending

    def _move_original_to_backup(self, target, backup, effect, parent_identity):
        require_safe_output_path(backup)
        self._verify_prior(target, effect)
        effect["phase"] = "backup_intent"
        effect["backup_parent_identity"] = parent_identity
        self.journal.save(self.state)
        self._archive_original(target, backup, effect)

    def _archive_original(self, target, backup, effect):
        self.verify_workspace()
        require_safe_output_path(backup)
        if effect.get("timestamped_backup"):
            batch = self.state["backup_batch"]
            if backup.parent == Path(batch["path"]):
                self._verify_history_root(backup.parent.parent, batch)
            elif (backup.parent != Path(batch["pending"])
                  or file_identity(backup.parent.parent) != batch["pending_parent_identity"]):
                raise ValueError("The staged project backup parent changed; retain files for review.")
        if effect.get("overwrite_original"):
            self._verify_overwrite_directories(effect)
        if file_identity(backup.parent) != effect["backup_parent_identity"]:
            raise ValueError("The project backup directory changed; retain files for review.")
        require_safe_output_path(target)
        if file_identity(target.parent) != effect["target_parent_identity"]:
            raise ValueError("Replacement target parent changed; backup replacement stopped.")
        self._verify_prior(target, effect)
        target_action(_move_without_replace, target, backup)

    @staticmethod
    def _verify_history_root(history, batch):
        require_safe_output_path(history)
        if not history.is_dir() or file_identity(history) != batch["history_identity"]:
            raise ValueError("The project History directory changed; retain files for review.")

    @staticmethod
    def _verify_prior(target, effect):
        if target_action(file_hash, target) != effect["prior"] or file_identity(target) != effect["prior_identity"]:
            raise ValueError("Replacement target changed; backup replacement stopped.")

    @staticmethod
    def _verify_backup(backup, effect):
        require_safe_output_path(backup)
        if (not backup.exists() or file_identity(backup.parent) != effect["backup_parent_identity"]
                or target_action(file_hash, backup) != effect["prior"] or file_identity(backup) != effect["prior_identity"]):
            raise ValueError("The previous file or its backup changed; retain both files for review.")

    def _prepare_history(self, effect):
        anchor = effect["history_anchor"]
        path = Path(anchor["path"])
        require_safe_output_path(path)
        if file_identity(path) != anchor["identity"]:
            raise ValueError("History parent changed; retain files for review.")
        for directory in effect["history_directories"]:
            path = Path(directory["path"])
            require_safe_output_path(path)
            if directory["identity"] is not None:
                if not path.is_dir() or file_identity(path) != directory["identity"]:
                    raise ValueError("History directory changed during recovery.")
            else:
                if path.exists():
                    raise ValueError("History directory ownership is unknown; retain it for review.")
                self.journal.save(self.state)
                path.mkdir()
                if effect.get("overwrite_original"):
                    sync_directory(path.parent)
                directory["identity"] = file_identity(path)
                self.journal.save(self.state)


class ProjectFilePublicationGateway:
    """Filesystem seam for the application coordinator; retain every staged artifact."""

    hash = staticmethod(file_hash)
    identity = staticmethod(file_identity)
    require_safe = staticmethod(require_safe_output_path)
    fingerprint = staticmethod(fingerprint)
    is_dir = staticmethod(lambda path: Path(path).is_dir())
    is_file = staticmethod(lambda path: Path(path).is_file())
    is_empty = staticmethod(lambda path: not any(Path(path).iterdir()))
    size = staticmethod(lambda path: Path(path).stat().st_size)

    @staticmethod
    def history_with_backups(workspace):
        history = Path(workspace["local"]) / "History"
        require_safe_output_path(history)
        if not history.is_dir():
            return None
        for directory in history.iterdir():
            try:
                require_safe_output_path(directory)
                if not directory.is_dir():
                    continue
                if _TIMESTAMP_DIRECTORY.fullmatch(directory.name):
                    if ProjectFilePublicationGateway._contains_backup_file(directory):
                        return history
                elif directory.name.casefold() == "files":
                    if ProjectFilePublicationGateway._contains_backup_file(directory):
                        return history
                    if any(ProjectFilePublicationGateway._contains_backup_file(batch)
                           for batch in directory.iterdir() if batch.is_dir()):
                        return history
            except (ValueError, OSError):
                # Other History contents may be unreadable or unowned.
                continue
        return None

    @staticmethod
    def _contains_backup_file(directory):
        try:
            require_safe_output_path(directory)
            for file in directory.iterdir():
                try:
                    require_safe_output_path(file)
                    if file.is_file():
                        return True
                except (ValueError, OSError):
                    continue
        except (ValueError, OSError):
            return False
        return False

    @staticmethod
    def operation_backup_directory(state):
        workspace = state.get("workspace")
        if not workspace or not workspace.get("local"):
            return None
        history = Path(workspace["local"]) / "History"
        if state.get("backup_layout") == "timestamp":
            batch = state.get("backup_batch") or {}
            if not batch.get("path"):
                return None
            directory = Path(batch["path"])
            if directory.parent != history or not _TIMESTAMP_DIRECTORY.fullmatch(directory.name):
                return None
        else:
            directory = history / "Files" / state["operation_id"]
        for effect in state["effects"].values():
            try:
                if not effect.get("backup"):
                    continue
                backup = Path(effect["backup"])
                if backup.parent != directory:
                    continue
                require_safe_output_path(backup)
                if not (backup.is_file() and file_identity(backup) == effect.get("prior_identity")
                        and file_identity(directory) == effect.get("backup_parent_identity")):
                    continue
                if state.get("backup_layout") == "timestamp":
                    RecoverableProjectFilePublisher._verify_history_root(history, batch)
                return directory
            except (ValueError, OSError):
                continue
        return None

    @staticmethod
    def facts(target):
        if target is None:
            return None
        target = Path(target)
        require_safe_output_path(target)
        return {"sha": file_hash(target), "identity": file_identity(target)} if target.exists() else None

    @staticmethod
    def prepare_stage(journal, state, item):
        stage = Path(state["workspace"]["stage_parent"]) / state["operation_id"] / item["key"]
        require_safe_output_path(stage)
        item.update(stage=str(stage), stage_identity=None, status="generating")
        journal.save(state)
        if stage.exists():
            raise ValueError("Unowned staging location is occupied; retain it for review.")
        stage.mkdir(parents=True)
        item["stage_identity"] = file_identity(stage)
        journal.save(state)
        return stage

    @staticmethod
    def verify_generated(item, generated):
        stage, generated = Path(item["stage"]), Path(generated)
        require_safe_output_path(generated)
        if generated.parent != stage or file_identity(stage) != item["stage_identity"]:
            raise ValueError("Generator returned a file outside its owned staging directory.")

    @staticmethod
    def verify_stage(item):
        stage = Path(item["stage"])
        require_safe_output_path(stage)
        if stage.exists() and (not item.get("stage_identity") or file_identity(stage) != item["stage_identity"]):
            raise ValueError("Incomplete staging ownership is unknown. Retain files for manual review.")

    @staticmethod
    def verify_incomplete_stage(item):
        ProjectFilePublicationGateway.verify_stage(item)
        stage = Path(item["stage"])
        if stage.exists() and any(stage.iterdir()):
            raise ValueError("Unjournaled staged bytes need manual review. Retain this operation and all staged files.")

    @staticmethod
    def prepare(journal, state, item, generated):
        target = Path(item["target"])
        if ProjectFilePublicationGateway.facts(target) != item["prior"]:
            raise ValueError("Target changed during generation; generated staging was retained.")
        backup = None
        batch = state.get("backup_batch")
        timestamped = item["action"] == "replace_with_backup" and state.get("backup_layout") == "timestamp"
        overwrite = item["action"] == "overwrite"
        if overwrite:
            if item["key"] != "application_form":
                raise ValueError("Overwrite is available only for the Application Form.")
            backup = _overwrite_original_path(Path(generated), target)
            require_safe_output_path(backup)
            if backup.parent.exists():
                raise ValueError("The original Application Form staging directory is already occupied.")
        elif item["action"] == "replace_with_backup":
            history = Path(state["workspace"]["local"]) / "History"
            if timestamped:
                if batch is None:
                    directory = _next_backup_path(history, _backup_timestamp())
                    batch = {"path": str(directory), "pending": None, "identity": None,
                             "history_identity": file_identity(history) if history.exists() else None}
                directory = Path(batch["path"])
                if directory.parent != history or not _TIMESTAMP_DIRECTORY.fullmatch(directory.name):
                    raise ValueError("The saved project backup directory is invalid.")
                reserved = [Path(effect["backup"]) for effect in state["effects"].values() if effect.get("backup")]
                backup = _next_backup_path(directory, target.name, reserved=reserved, file=True)
            else:
                # Operations saved by earlier releases keep their established archive paths.
                backup = history / "Files" / state["operation_id"] / target.name
        effect = RecoverableProjectFilePublisher(journal, state).prepare(generated, target, backup,
            expected_prior=item["prior"]["sha"] if item["prior"] else None,
            expected_identity=item["prior"]["identity"] if item["prior"] else None)
        if timestamped:
            effect["timestamped_backup"] = True
            state["backup_batch"] = batch
        if overwrite:
            effect["overwrite_original"] = True
        return effect

    @staticmethod
    def publish(journal, state, effect, verify_workspace, *, before_install=None):
        RecoverableProjectFilePublisher(journal, state, verify_workspace).publish(effect, before_install=before_install)

    @staticmethod
    def cancel_uninstalled_application(journal, state, effect, verify_workspace):
        return RecoverableProjectFilePublisher(journal, state, verify_workspace).cancel_uninstalled_application(effect)

    @staticmethod
    def cancel_uninstalled_record(journal, state, key, effect, verify_workspace):
        return RecoverableProjectFilePublisher(journal, state, verify_workspace).cancel_uninstalled_record(key, effect)

    @staticmethod
    def complete_application_publication(journal, state, effect, verify_workspace):
        RecoverableProjectFilePublisher(journal, state, verify_workspace).complete_application_publication(effect)

    @staticmethod
    def rollback_application_publication(journal, state, effect, verify_workspace):
        RecoverableProjectFilePublisher(journal, state, verify_workspace).rollback_application_publication(effect)

    @staticmethod
    def find_overwrite_aliases(state, effect, prior_operations):
        target = Path(effect["target"])
        workspace = state["workspace"]
        stages = Path(workspace["stage_parent"])
        aliases = []
        for operation in prior_operations:
            if operation["project_id"] != state["project_id"]:
                continue
            # A refreshed manifest changes the workspace token without moving any file.
            former_workspace = operation["workspace"]
            if any(not former_workspace.get(key) or Path(former_workspace[key]) != Path(workspace[key])
                   for key in ("local", "official", "stage_parent")):
                continue
            manifest = workspace.get("manifest")
            former_manifest = former_workspace.get("manifest")
            if bool(manifest) != bool(former_manifest) or (manifest and Path(manifest) != Path(former_manifest)):
                continue
            previous = operation["effects"].get("application_form")
            previous_item = next((item for item in operation["items"] if item["key"] == "application_form"), None)
            if (not previous or not previous_item or previous_item["status"] != "completed"
                    or not previous_item.get("output_record_id") or previous.get("phase") != "published"
                    or previous.get("identity") != effect["prior_identity"] or previous.get("sha") != effect["prior"]
                    or previous.get("application_cleanup") == "complete" or Path(previous["target"]) != target):
                continue
            parent = stages / operation["operation_id"] / "application_form"
            alias = parent / target.name
            parent_identity = previous.get("stage_parent_identity")
            if (parent_identity and Path(previous["stage"]) == alias and previous_item.get("stage") == str(parent)
                    and previous_item.get("stage_identity") == parent_identity):
                require_safe_output_path(alias)
                if alias.exists() and file_identity(alias) == effect["prior_identity"]:
                    aliases.append({"path": str(alias), "parent_identity": parent_identity})
        return aliases
