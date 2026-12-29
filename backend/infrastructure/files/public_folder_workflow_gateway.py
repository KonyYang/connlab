"""Filesystem gateway for TASK_346C public folder workflow operations."""

from __future__ import annotations

import hashlib
from contextlib import ExitStack
import errno
import os
import shutil
import sys
import stat
import tempfile
from pathlib import Path
from backend.infrastructure.files.recoverable_output_publisher import require_safe_output_path
from backend.infrastructure.files.report_submission_materials import is_lab_report, is_technical
from backend.infrastructure.files.windows_io_path import ordinary_path_errors, public_path_error, windows_io_path


class PublicFolderWorkflowTargetChangedError(RuntimeError):
    """Raised when a previewed filesystem target changes before execute."""


class _NoReplaceMoveUnavailable(PublicFolderWorkflowTargetChangedError):
    """Atomic no-replace rename is unavailable on this platform."""


class PublicFolderWorkflowGateway:
    """Conservative file operations for Sync, Submit, and Pull."""

    def verify_report_pair(self, root: Path, reports: dict | None) -> None:
        files = (reports or {}).get('files', [])
        if reports is not None and len(files) != 2:
            raise ValueError("The reviewed report pair is incomplete. Check Report delivery.")
        expected = set()
        for item in files:
            relative = Path(item.get('relative_path', ''))
            if relative.anchor or '..' in relative.parts or relative.suffix.casefold() != '.docx':
                raise ValueError("The reviewed report location is invalid. Check Report delivery.")
            path = root / relative
            require_safe_output_path(path)
            if path in expected or not path.is_file() or self.fingerprint(path) != item.get('sha256'):
                raise ValueError(f"Review and sync the current report before Submit. File missing or changed in {path}.")
            expected.add(path)
        # Verify each ancestor before descending. A linked folder must not expand the approval package.
        hashes = {item['sha256'] for item in files}
        sizes = {path.stat().st_size for path in expected}
        pending = [root]
        while pending:
            for path in pending.pop().iterdir():
                require_safe_output_path(path)
                if is_technical(path):
                    raise ValueError(f"Keep backup, draft and temporary files outside the approval folder. Check {path}.")
                if path.is_dir():
                    pending.append(path)
                elif (path not in expected and
                      ((sizes and path.stat().st_size in sizes and self.fingerprint(path) in hashes)
                       or is_lab_report(path))):
                    raise ValueError(f"Check the unreviewed report in Report Workbench before Submit. See {path}.")

    def fingerprint(self, path: Path) -> str:
        """Return a SHA-256 fingerprint for a file."""
        digest = hashlib.sha256()
        with ordinary_path_errors(), windows_io_path(path).open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def inspect_submit_material(self, path: Path, relative: Path, expected_sha256: str,
                                project_number: str) -> tuple[str | None, bool, bool]:
        """Classify the exact ordinary form bytes included in this Submit preview."""
        from backend.infrastructure.files.public_submit_material_reader import read_material

        return read_material(path, relative, expected_sha256, project_number)

    def list_files(self, root: Path) -> tuple[Path, ...]:
        """Return files under a root in deterministic order."""
        native = windows_io_path(root)
        with ordinary_path_errors():
            return tuple(sorted((root / path.relative_to(native) for path in native.rglob("*") if path.is_file()), key=str))

    def list_directories(self, root: Path) -> tuple[Path, ...]:
        """Return directories under a root in deterministic order."""
        native = windows_io_path(root)
        with ordinary_path_errors():
            return tuple(sorted((root / path.relative_to(native) for path in native.rglob("*") if path.is_dir()), key=str))

    def create_directory(self, target: Path) -> None:
        """Create a preview-listed directory."""
        windows_io_path(target).mkdir(exist_ok=True)

    def copy_new_file(self, source: Path, target: Path, *, expected_source_fingerprint: str | None = None,
                      expected_root: tuple[Path, tuple[int, int]] | None = None,
                      expected_parent_identity: tuple[int, int] | None = None) -> None:
        """Copy a file only when the target is still missing."""
        if expected_root and (not target.is_relative_to(expected_root[0]) or _directory_identity(expected_root[0]) != expected_root[1]):
            raise PublicFolderWorkflowTargetChangedError("The associated public project folder changed.")
        if windows_io_path(target).exists():
            raise PublicFolderWorkflowTargetChangedError(
                f"Public folder target appeared before copy: {target}"
            )
        parent_identity = _directory_identity(target.parent)
        if expected_parent_identity is not None and parent_identity != expected_parent_identity:
            raise PublicFolderWorkflowTargetChangedError(f"The reviewed public folder changed before copy: {target.parent}")
        temporary = self._copy_to_temporary(source, target)
        try:
            staged = windows_io_path(temporary).lstat()
        except OSError as exc:
            raise PublicFolderWorkflowTargetChangedError(
                f"Cannot verify the staged file. Check the public folder for {temporary} before retrying."
            ) from exc
        if not staged.st_ino or not stat.S_ISREG(staged.st_mode) or _redirected(staged):
            raise PublicFolderWorkflowTargetChangedError(f"Cannot identify the staged file. Check {temporary} before retrying.")
        moved = False
        try:
            if expected_source_fingerprint is not None and self.fingerprint(temporary) != expected_source_fingerprint:
                raise PublicFolderWorkflowTargetChangedError(f"Local file changed during copy: {source}")
            # Both names share this parent. The install primitive rejects any occupied target, including links.
            if (expected_root and _directory_identity(expected_root[0]) != expected_root[1]) or _directory_identity(target.parent) != parent_identity:
                raise PublicFolderWorkflowTargetChangedError(f"The public folder changed during copy: {target}")
            current = windows_io_path(temporary).lstat()
            if (_redirected(current) or not os.path.samestat(staged, current)
                    or (staged.st_size, staged.st_mtime_ns) != (current.st_size, current.st_mtime_ns)):
                raise PublicFolderWorkflowTargetChangedError(f"The public folder or staged file changed during copy: {target}")
            try:
                # Install the already verified bytes on the share without downloading and uploading them again.
                _rename_sync_file(temporary, target)
                moved = True
            except FileExistsError as exc:
                raise PublicFolderWorkflowTargetChangedError(f"Public folder target appeared before copy: {target}") from exc
            except _NoReplaceMoveUnavailable:
                self._place_new_file_without_overwrite(temporary, target)
            except OSError as exc:
                # Windows maps unsupported SMB operations and unrelated errors to EINVAL.
                winerror = getattr(exc, "winerror", None)
                if winerror is not None:
                    if winerror not in {1, 50, 120}:
                        raise
                elif exc.errno not in {errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP}:
                    raise
                self._place_new_file_without_overwrite(temporary, target)
        finally:
            if not moved and _directory_identity(target.parent) == parent_identity and windows_io_path(temporary).exists():
                if os.path.samestat(staged, windows_io_path(temporary).lstat()):
                    _discard_sync_stage_file(temporary, staged, parent_identity, own_copy=True)

    def verify_sync_backup_volume(self, path: Path) -> None:
        """On Windows, backups must stay on a volume attached to this computer."""
        if os.name != "nt":
            return
        import ctypes

        drive = path.anchor.removeprefix("\\\\?\\")
        if len(drive) != 3 or drive[1:] != ":\\" or ctypes.windll.kernel32.GetDriveTypeW(drive) not in {2, 3}:
            raise PublicFolderWorkflowTargetChangedError(
                "Sync backups require a project folder on a local drive. Move the project or keep the public version."
            )

    def replace_managed_file(
        self,
        source: Path,
        target: Path,
        *,
        expected_public_fingerprint: str,
        expected_source_fingerprint: str,
        backup_path: Path,
        public_root: Path,
        local_root: Path,
        public_project_root: tuple[Path, tuple[int, int]],
    ) -> str | None:
        """Install reviewed bytes after local backup, returning any post-install cleanup issue."""
        project_root, project_identity = public_project_root
        archive_root = local_root / "History" / "Sync backups"
        _require_sync_locations(source, target, backup_path, local_root, archive_root, public_root, project_root)
        self.verify_sync_backup_volume(local_root)
        target_parent = _directory_identity(target.parent)
        local_identity = _directory_identity(local_root)
        _require_writable_public_file(target, self._verify_sync_file(target, expected_public_fingerprint))
        _prepare_backup_parent(local_root, backup_path.parent)
        backup_parent = _directory_identity(backup_path.parent)
        self.copy_new_file(target, backup_path, expected_source_fingerprint=expected_public_fingerprint,
                           expected_root=(local_root, local_identity), expected_parent_identity=backup_parent)
        self._verify_sync_file(backup_path, expected_public_fingerprint)

        # Same-share staging allows no-replace renames without putting temporary files in the approval package.
        _require_parents(target, target_parent, backup_path, backup_parent)
        if _directory_identity(project_root) != project_identity:
            raise PublicFolderWorkflowTargetChangedError("The associated public project folder changed.")
        staging = _temporary_sync_directory(project_root.parent, ".connlab-sync-")
        staging_identity = _directory_identity(staging)
        incoming = staging / "incoming"
        acquired = staging / "previous"
        incoming_identity = None
        try:
            self.copy_new_file(source, incoming, expected_source_fingerprint=expected_source_fingerprint,
                               expected_parent_identity=staging_identity)
            incoming_identity = self._verify_sync_file(incoming, expected_source_fingerprint)
            _require_parents(target, target_parent, backup_path, backup_parent)
            self._verify_sync_file(backup_path, expected_public_fingerprint)
            _require_writable_public_file(target, self._verify_sync_file(target, expected_public_fingerprint))
            if _directory_identity(project_root) != project_identity or _directory_identity(staging) != staging_identity:
                raise PublicFolderWorkflowTargetChangedError("The public project or staging folder changed.")
            try:
                _rename_sync_file(target, acquired)
            except (OSError, _NoReplaceMoveUnavailable) as exc:
                message = "Could not stage the previous public file."
                if isinstance(exc, _NoReplaceMoveUnavailable):
                    message = f"{message} {exc}"
                raise PublicFolderWorkflowTargetChangedError(message) from exc
            try:
                _require_parents(target, target_parent, backup_path, backup_parent)
                if _directory_identity(project_root) != project_identity or _directory_identity(staging) != staging_identity:
                    raise PublicFolderWorkflowTargetChangedError("The public project or staging folder changed.")
                captured = self._verify_sync_file(acquired, expected_public_fingerprint)
                _require_writable_public_file(target, captured)
                self._verify_sync_file(backup_path, expected_public_fingerprint)
                self._verify_sync_file(incoming, expected_source_fingerprint)
                _rename_sync_file(incoming, target)
            except (OSError, PublicFolderWorkflowTargetChangedError) as exc:
                recovery = self._recover_acquired_sync_file(
                    target, target_parent, acquired, staging_identity, backup_path, backup_parent,
                )
                message = f"Could not install the replacement. {recovery}"
                if isinstance(exc, PublicFolderWorkflowTargetChangedError):
                    message = f"{message} {exc}"
                raise PublicFolderWorkflowTargetChangedError(message) from exc
            try:
                if not _discard_sync_stage_file(acquired, captured, staging_identity):
                    return f"Replacement installed; the captured file changed before cleanup. Review {acquired}."
            except (OSError, PublicFolderWorkflowTargetChangedError) as exc:
                return f"Replacement installed; cleanup needs attention at {acquired}. {public_path_error(exc)}"
            return None
        finally:
            try:
                if _directory_identity(staging) == staging_identity:
                    if incoming_identity is not None and windows_io_path(incoming).exists():
                        _discard_sync_stage_file(incoming, incoming_identity, staging_identity, own_copy=True)
                    windows_io_path(staging).rmdir()
            except (OSError, PublicFolderWorkflowTargetChangedError):
                # On interruption the acquired file may be the only copy of a concurrent edit.
                pass

    def _verify_sync_file(self, path: Path, expected: str) -> os.stat_result:
        _require_unredirected(path)
        before = windows_io_path(path).lstat()
        if not stat.S_ISREG(before.st_mode) or _redirected(before):
            raise PublicFolderWorkflowTargetChangedError(f"Expected a regular sync file: {path}")
        digest = self.fingerprint(path)
        after = windows_io_path(path).lstat()
        if digest != expected or not _same_sync_file(before, after):
            raise PublicFolderWorkflowTargetChangedError(f"File content changed during sync: {path}")
        return after

    def _recover_acquired_sync_file(
        self, target: Path, target_parent: tuple[int, int], acquired: Path, staging_identity: tuple[int, int],
        backup_path: Path, backup_parent: tuple[int, int],
    ) -> str:
        try:
            _require_unredirected(target, acquired)
            if _directory_identity(target.parent) != target_parent or _directory_identity(acquired.parent) != staging_identity:
                raise PublicFolderWorkflowTargetChangedError("The target or staging folder changed.")
            _rename_sync_file(acquired, target)
            return f"The previous public file was restored: {target}. Local backup: {backup_path}."
        except (OSError, PublicFolderWorkflowTargetChangedError):
            pass
        try:
            _require_unredirected(acquired, backup_path)
            if _directory_identity(acquired.parent) != staging_identity or _directory_identity(backup_path.parent) != backup_parent:
                raise PublicFolderWorkflowTargetChangedError("The staging or backup folder changed.")
            captured_fingerprint = self.fingerprint(acquired)
            captured = self._verify_sync_file(acquired, captured_fingerprint)
            try:
                self._verify_sync_file(backup_path, captured_fingerprint)
                retained = backup_path
            except (OSError, PublicFolderWorkflowTargetChangedError):
                retained_dir = _temporary_sync_directory(backup_path.parent, "Concurrent public version - ")
                retained = retained_dir / backup_path.name
                self.copy_new_file(acquired, retained, expected_source_fingerprint=captured_fingerprint)
                self._verify_sync_file(retained, captured_fingerprint)
            if not _discard_sync_stage_file(acquired, captured, staging_identity):
                return f"Check the public file {target} and the retained versions at {retained} and {acquired}."
            return f"Check the public file {target}. The acquired public version is retained locally at {retained}."
        except (OSError, PublicFolderWorkflowTargetChangedError):
            return f"Check the public file {target}, captured version {acquired}, and local backup {backup_path}."

    def move_directory_no_overwrite(self, source: Path, target: Path) -> None:
        """Move one directory only when the target does not already exist."""
        if not source.is_dir():
            raise PublicFolderWorkflowTargetChangedError(
                f"Public Open working copy is missing: {source}"
            )
        if target.exists():
            raise PublicFolderWorkflowTargetChangedError(
                f"Public Closed target already exists: {target}"
            )
        try:
            _rename_directory_no_replace(source, target)
        except OSError as exc:
            if exc.errno == errno.EXDEV:
                raise PublicFolderWorkflowTargetChangedError(
                    "Cannot move between these public locations. The Open project folder remains unchanged; check the shared-drive setup."
                ) from exc
            raise

    def copy_tree_no_overwrite(self, source: Path, target: Path, *, verify_source=None, verify_before_publish=None) -> None:
        """Publish a completed copy only when the target is still free."""
        if not source.is_dir():
            raise PublicFolderWorkflowTargetChangedError(
                f"Public Closed source is missing: {source}"
            )
        operation = "Local pull" if verify_before_publish is None else "Closed restore"
        if target.exists():
            raise PublicFolderWorkflowTargetChangedError(f"{operation} target already exists: {target}")
        if verify_before_publish is None:
            target.parent.mkdir(parents=True, exist_ok=True)
        else:
            _require_unredirected(source, target.parent)
            parent_identity = _directory_identity(target.parent)
        with ExitStack() as stack:
            if verify_source is not None:
                # Filter changed or extra local files before any bytes are copied to the share.
                local_temp = stack.enter_context(tempfile.TemporaryDirectory(prefix=".cl-", dir=source.parent))
                local_copy = Path(local_temp) / "copy"
                shutil.copytree(source, local_copy, symlinks=True)
                verify_source(local_copy)
                source = local_copy
            # Copy beside the destination so a failed share read cannot publish a partial tree.
            temporary = stack.enter_context(tempfile.TemporaryDirectory(prefix=".cl-", dir=target.parent))
            staged_copy = Path(temporary) / "copy"
            if verify_before_publish is None:
                shutil.copytree(source, staged_copy)
            else:
                shutil.copytree(source, staged_copy, symlinks=True)
                verify_before_publish(staged_copy)
                _require_unredirected(staged_copy, target.parent)
                if _directory_identity(target.parent) != parent_identity:
                    raise PublicFolderWorkflowTargetChangedError("Closed restore destination changed.")
            try:
                _rename_directory_no_replace(staged_copy, target)
            except FileExistsError as exc:
                raise PublicFolderWorkflowTargetChangedError(
                    f"{operation} target already exists: {target}"
                ) from exc

    def unique_history_target(self, current_local_folder: Path, timestamp: str) -> Path:
        """Return a unique local history target next to the current local folder."""
        safe_stamp = (
            timestamp.replace(":", "")
            .replace("+", "")
            .replace(".", "")
            .replace("-", "")
        )
        base = current_local_folder.with_name(f"{current_local_folder.name} - Pull {safe_stamp}")
        candidate = base
        index = 2
        while candidate.exists():
            candidate = base.with_name(f"{base.name} ({index})")
            index += 1
        return candidate

    def _copy_to_temporary(self, source: Path, target: Path) -> Path:
        descriptor, name = tempfile.mkstemp(dir=windows_io_path(target.parent), prefix='.cl-', suffix='.tmp')
        os.close(descriptor)
        temporary = target.parent / Path(name).name
        native_temp = windows_io_path(temporary)
        try:
            shutil.copy2(windows_io_path(source), native_temp)
        except Exception:
            native_temp.unlink(missing_ok=True)
            raise
        return temporary

    def _place_new_file_without_overwrite(self, temporary: Path, target: Path) -> None:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        try:
            descriptor = os.open(windows_io_path(target), flags)
        except FileExistsError as exc:
            raise PublicFolderWorkflowTargetChangedError(
                f"Public folder target appeared before copy: {target}"
            ) from exc
        try:
            with os.fdopen(descriptor, "wb") as target_handle, windows_io_path(temporary).open("rb") as source_handle:
                shutil.copyfileobj(source_handle, target_handle)
            shutil.copystat(windows_io_path(temporary), windows_io_path(target))
        except Exception as exc:
            raise PublicFolderWorkflowTargetChangedError(
                f"Copy failed; the destination may be incomplete or changed. Review it manually: {target}"
            ) from exc


def _require_unredirected(*paths: Path) -> None:
    for path in paths:
        try:
            require_safe_output_path(windows_io_path(path))
        except ValueError as exc:
            raise PublicFolderWorkflowTargetChangedError(f"Folder or file was redirected: {path}") from exc


def _redirected(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _directory_identity(path: Path) -> tuple[int, int]:
    # Each network ancestor needs a single no-follow lookup, including the directory whose identity we return.
    for directory in (*reversed(path.parents), path):
        info = windows_io_path(directory).lstat()
        if _redirected(info):
            raise PublicFolderWorkflowTargetChangedError(f"Folder or file was redirected: {directory}")
        if not stat.S_ISDIR(info.st_mode):
            raise PublicFolderWorkflowTargetChangedError(f"Cannot verify public directory: {directory}")
    if not info.st_ino:
        raise PublicFolderWorkflowTargetChangedError(f"Cannot verify public directory: {path}")
    return info.st_dev, info.st_ino


def _require_sync_locations(
    source: Path, target: Path, backup: Path, local_root: Path, archive_root: Path,
    public_root: Path, project_root: Path,
) -> None:
    paths = (source, target, backup, local_root, public_root, project_root)
    if any(not path.is_absolute() or ".." in path.parts for path in paths):
        raise PublicFolderWorkflowTargetChangedError("Invalid public file or local backup location.")
    _require_unredirected(*paths)
    local = windows_io_path(local_root).resolve(strict=True)
    public = windows_io_path(public_root).resolve(strict=True)
    if (local.is_relative_to(public) or public.is_relative_to(local)
            or not project_root.is_relative_to(public_root) or project_root == public_root
            or not target.is_relative_to(project_root) or not source.is_relative_to(local_root)
            or not backup.is_relative_to(archive_root) or source.is_relative_to(local_root / "History")):
        raise PublicFolderWorkflowTargetChangedError("The backup must be inside the local project and outside the public drive.")
    relative = source.relative_to(local_root)
    if target.relative_to(project_root) != relative or backup.relative_to(archive_root).parts[1:] != relative.parts:
        raise PublicFolderWorkflowTargetChangedError("The selected file and backup locations do not match.")


def _same_sync_file(before: os.stat_result, after: os.stat_result) -> bool:
    return (bool(before.st_ino) and not _redirected(after) and os.path.samestat(before, after)
            and (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns))


def _require_writable_public_file(path: Path, info: os.stat_result) -> None:
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_READONLY:
        raise PublicFolderWorkflowTargetChangedError(f"The public file is read-only. Clear read-only or keep the public version: {path}")


def _discard_sync_stage_file(path: Path, captured: os.stat_result, folder: tuple[int, int], *, own_copy: bool = False) -> bool:
    native = windows_io_path(path)
    current = native.lstat()
    if _directory_identity(path.parent) != folder or not _same_sync_file(captured, current):
        return False
    if own_copy and current.st_nlink == 1 and getattr(current, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_READONLY:
        # This is an identified disposable copy. Never clear the captured public file's attributes.
        native.chmod(current.st_mode | stat.S_IWRITE)
        if _directory_identity(path.parent) != folder or not _same_sync_file(current, native.lstat()):
            return False
    native.unlink()
    return True


def _prepare_backup_parent(root: Path, parent: Path) -> None:
    current = root
    for part in parent.relative_to(root).parts:
        if not windows_io_path(current).is_dir():
            raise PublicFolderWorkflowTargetChangedError(f"Backup parent is unavailable: {current}")
        current = current / part
        _require_unredirected(current)
        windows_io_path(current).mkdir(exist_ok=True)


def _require_parents(target: Path, target_identity, backup: Path, backup_identity) -> None:
    _require_unredirected(target, backup)
    if _directory_identity(target.parent) != target_identity or _directory_identity(backup.parent) != backup_identity:
        raise PublicFolderWorkflowTargetChangedError("The target or backup folder changed. Preview the sync again.")


def _temporary_sync_directory(parent: Path, prefix: str) -> Path:
    name = tempfile.mkdtemp(prefix=prefix, dir=windows_io_path(parent))
    return parent / Path(name).name


def _rename_sync_file(source: Path, target: Path) -> None:
    _rename_directory_no_replace(windows_io_path(source), windows_io_path(target))


def _rename_directory_no_replace(source: Path, target: Path) -> None:
    """Move atomically without overwriting or creating a missing parent."""
    if os.name == "nt":
        os.rename(source, target)
        return
    if sys.platform.startswith("linux"):
        import ctypes

        library = ctypes.CDLL(None, use_errno=True)
        rename = getattr(library, "renameat2", None)
        if rename is not None:
            rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
            rename.restype = ctypes.c_int
            if rename(-100, os.fsencode(source), -100, os.fsencode(target), 1) == 0:
                return
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error), str(source), str(target))
    raise _NoReplaceMoveUnavailable(
        "This filesystem does not support a safe move that preserves an existing destination."
    )
