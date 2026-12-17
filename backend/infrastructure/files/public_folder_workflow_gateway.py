"""Filesystem gateway for TASK_346C public folder workflow operations."""

from __future__ import annotations

import hashlib
import errno
import os
import shutil
import sys
import stat
import tempfile
from pathlib import Path
from backend.infrastructure.files.recoverable_output_publisher import require_safe_output_path
from backend.infrastructure.files.report_submission_materials import is_lab_report, is_technical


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
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def list_files(self, root: Path) -> tuple[Path, ...]:
        """Return files under a root in deterministic order."""
        return tuple(sorted((path for path in root.rglob("*") if path.is_file()), key=str))

    def list_directories(self, root: Path) -> tuple[Path, ...]:
        """Return directories under a root in deterministic order."""
        return tuple(sorted((path for path in root.rglob("*") if path.is_dir()), key=str))

    def create_directory(self, target: Path) -> None:
        """Create a preview-listed directory."""
        target.mkdir(exist_ok=True)

    def copy_new_file(self, source: Path, target: Path, *, expected_source_fingerprint: str | None = None,
                      expected_root: tuple[Path, tuple[int, int]] | None = None,
                      expected_parent_identity: tuple[int, int] | None = None) -> None:
        """Copy a file only when the target is still missing."""
        if expected_root and (not target.is_relative_to(expected_root[0]) or _directory_identity(expected_root[0]) != expected_root[1]):
            raise PublicFolderWorkflowTargetChangedError("The associated public project folder changed.")
        if target.exists():
            raise PublicFolderWorkflowTargetChangedError(
                f"Public folder target appeared before copy: {target}"
            )
        parent_identity = _directory_identity(target.parent)
        if expected_parent_identity is not None and parent_identity != expected_parent_identity:
            raise PublicFolderWorkflowTargetChangedError(f"The reviewed public folder changed before copy: {target.parent}")
        temporary = self._copy_to_temporary(source, target)
        try:
            staged = temporary.lstat()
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
            current = temporary.lstat()
            if (_redirected(current) or not os.path.samestat(staged, current)
                    or (staged.st_size, staged.st_mtime_ns) != (current.st_size, current.st_mtime_ns)):
                raise PublicFolderWorkflowTargetChangedError(f"The public folder or staged file changed during copy: {target}")
            try:
                # Install the already verified bytes on the share without downloading and uploading them again.
                _rename_directory_no_replace(temporary, target)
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
            if not moved and _directory_identity(target.parent) == parent_identity and temporary.exists():
                if os.path.samestat(staged, temporary.lstat()):
                    temporary.unlink()

    def replace_managed_file(
        self,
        source: Path,
        target: Path,
        *,
        expected_public_fingerprint: str,
        expected_source_fingerprint: str,
        backup_path: Path,
        public_root: Path,
    ) -> None:
        """Acquire the old file as its backup, verify it and install the reviewed bytes."""
        archive_root = public_root / "Sync backups"
        if (not public_root.is_absolute() or not target.is_relative_to(public_root)
                or not backup_path.is_relative_to(archive_root) or target.is_relative_to(archive_root)
                or any(".." in path.parts for path in (source, public_root, target, backup_path))):
            raise PublicFolderWorkflowTargetChangedError("Invalid public file or backup location.")
        _require_unredirected(source, target, backup_path)
        target_parent = _directory_identity(target.parent)
        if not target.is_file() or self.fingerprint(target) != expected_public_fingerprint:
            raise PublicFolderWorkflowTargetChangedError(f"Public file changed before backup: {target}")
        _prepare_backup_parent(public_root, backup_path.parent)
        backup_parent = _directory_identity(backup_path.parent)
        # An interrupted update must not leave staged documents inside the approval package.
        temporary = self._copy_to_temporary(source, backup_path)
        try:
            if self.fingerprint(temporary) != expected_source_fingerprint:
                raise PublicFolderWorkflowTargetChangedError(f"Local file changed during copy: {source}")
            _require_parents(target, target_parent, backup_path, backup_parent)
            _rename_directory_no_replace(target, backup_path)
            try:
                _require_parents(target, target_parent, backup_path, backup_parent)
                if not backup_path.is_file() or self.fingerprint(backup_path) != expected_public_fingerprint:
                    raise PublicFolderWorkflowTargetChangedError(f"The public version changed during backup: {target}")
                _require_unredirected(temporary)
                _rename_directory_no_replace(temporary, target)
            except (OSError, PublicFolderWorkflowTargetChangedError) as exc:
                try:
                    _require_parents(target, target_parent, backup_path, backup_parent)
                    # Only a vacant destination may receive the acquired version again.
                    _rename_directory_no_replace(backup_path, target)
                except (OSError, PublicFolderWorkflowTargetChangedError) as restore_error:
                    raise PublicFolderWorkflowTargetChangedError(
                        f"Update stopped. Check the public file {target} and its retained backup {backup_path}. {exc}"
                    ) from restore_error
                raise PublicFolderWorkflowTargetChangedError(
                    f"Update stopped. The previous public file was restored: {target}. {exc}"
                ) from exc
        finally:
            if temporary.exists() and _directory_identity(backup_path.parent) == backup_parent:
                temporary.unlink()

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

    def copy_tree_no_overwrite(self, source: Path, target: Path) -> None:
        """Publish a completed local copy only when the target is still free."""
        if not source.is_dir():
            raise PublicFolderWorkflowTargetChangedError(
                f"Public Closed source is missing: {source}"
            )
        if target.exists():
            raise PublicFolderWorkflowTargetChangedError(
                f"Local pull target already exists: {target}"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        # Copy beside the destination so a failed share read cannot publish a partial tree.
        with tempfile.TemporaryDirectory(prefix=".cl-", dir=target.parent) as temporary:
            staged_copy = Path(temporary) / "copy"
            shutil.copytree(source, staged_copy)
            try:
                _rename_directory_no_replace(staged_copy, target)
            except FileExistsError as exc:
                raise PublicFolderWorkflowTargetChangedError(
                    f"Local pull target already exists: {target}"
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
        descriptor, name = tempfile.mkstemp(dir=target.parent, prefix='.cl-', suffix='.tmp')
        os.close(descriptor)
        temporary = Path(name)
        try:
            shutil.copy2(source, temporary)
        except Exception:
            if temporary.exists():
                temporary.unlink()
            raise
        return temporary

    def _place_new_file_without_overwrite(self, temporary: Path, target: Path) -> None:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        try:
            descriptor = os.open(target, flags)
        except FileExistsError as exc:
            raise PublicFolderWorkflowTargetChangedError(
                f"Public folder target appeared before copy: {target}"
            ) from exc
        try:
            with temporary.open("rb") as source_handle, os.fdopen(descriptor, "wb") as target_handle:
                shutil.copyfileobj(source_handle, target_handle)
            shutil.copystat(temporary, target)
        except Exception as exc:
            raise PublicFolderWorkflowTargetChangedError(
                f"Copy failed; the destination may be incomplete or changed. Review it manually: {target}"
            ) from exc


def _require_unredirected(*paths: Path) -> None:
    for path in paths:
        try:
            require_safe_output_path(path)
        except ValueError as exc:
            raise PublicFolderWorkflowTargetChangedError(f"Folder or file was redirected: {path}") from exc


def _redirected(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _directory_identity(path: Path) -> tuple[int, int]:
    # Each network ancestor needs a single no-follow lookup, including the directory whose identity we return.
    for directory in (*reversed(path.parents), path):
        info = directory.lstat()
        if _redirected(info):
            raise PublicFolderWorkflowTargetChangedError(f"Folder or file was redirected: {directory}")
        if not stat.S_ISDIR(info.st_mode):
            raise PublicFolderWorkflowTargetChangedError(f"Cannot verify public directory: {directory}")
    if not info.st_ino:
        raise PublicFolderWorkflowTargetChangedError(f"Cannot verify public directory: {path}")
    return info.st_dev, info.st_ino


def _prepare_backup_parent(root: Path, parent: Path) -> None:
    current = root
    for part in parent.relative_to(root).parts:
        if not current.is_dir():
            raise PublicFolderWorkflowTargetChangedError(f"Backup parent is unavailable: {current}")
        current = current / part
        _require_unredirected(current)
        current.mkdir(exist_ok=True)


def _require_parents(target: Path, target_identity, backup: Path, backup_identity) -> None:
    _require_unredirected(target, backup)
    if _directory_identity(target.parent) != target_identity or _directory_identity(backup.parent) != backup_identity:
        raise PublicFolderWorkflowTargetChangedError("The target or backup folder changed. Preview the sync again.")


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
