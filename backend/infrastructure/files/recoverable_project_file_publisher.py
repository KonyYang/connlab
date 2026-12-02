"""Frozen-effect publisher with durable backups and exclusive target creation."""

import os
import re
from datetime import datetime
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

    def publish(self, effect):
        self.verify_workspace()
        stage, target = Path(effect["stage"]), Path(effect["target"])
        self._verify_publication_paths(stage, target, effect)
        if file_hash(stage) != effect["sha"] or file_identity(stage) != effect["identity"]:
            raise ValueError("The owned staged file changed; retain it for recovery.")
        backup = Path(effect["backup"]) if effect["backup"] else None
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
                    raise ValueError("Verified History backup disappeared; recovery stopped.")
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
            raise ValueError("History backup changed; retain both files for review.")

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
        if item["action"] == "replace_with_backup":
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
        return effect

    @staticmethod
    def publish(journal, state, effect, verify_workspace):
        RecoverableProjectFilePublisher(journal, state, verify_workspace).publish(effect)
