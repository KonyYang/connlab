"""Conservative filesystem operations for direct Test Record publication."""

from __future__ import annotations

from datetime import datetime
import hashlib
import os
from pathlib import Path
from typing import Callable
from uuid import uuid4

from backend.infrastructure.files.project_folder_required_forms_gateway import (
    _move_without_replace,
    install_new_project_file,
)
from backend.infrastructure.files.recoverable_output_publisher import file_hash, require_safe_output_path
from backend.shared.operation_diagnostics import emit, stage


class TestRecordPublicationTargetChangedError(RuntimeError):
    """Raised when the previewed target changes before publication."""


class TestRecordPublicationGateway:
    """Publish a staged project output without silently overwriting an operator file."""

    def __init__(
        self,
        recycle_file: Callable[[Path], None] | None = None,
        *,
        resource_label: str = "Test Record",
    ) -> None:
        self._recycle_file = recycle_file or _move_to_windows_recycle_bin
        self._resource_label = resource_label

    def fingerprint(self, path: Path) -> str:
        require_safe_output_path(path)
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            before = os.fstat(handle.fileno())
            identity = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            if not before.st_ino:
                raise TestRecordPublicationTargetChangedError("The output file identity is unavailable.")
            digest.update(repr(identity).encode("ascii"))
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
            after = path.stat()
            if identity != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
                raise TestRecordPublicationTargetChangedError("The output file changed during review.")
        return digest.hexdigest()

    def stage_bytes(
        self,
        *,
        content: bytes,
        staging_dir: Path,
        file_name: str,
    ) -> Path:
        """Write one generated output into an isolated staging directory."""
        staging_dir.mkdir(parents=True, exist_ok=False)
        staged_path = staging_dir / file_name
        with staged_path.open("xb") as handle:
            handle.write(content)
        return staged_path

    def publish(
        self,
        *,
        staged_path: Path,
        target_path: Path,
        conflict_action: str,
        history_dir: Path,
        expected_target_fingerprint: str | None,
    ) -> Path | None:
        staged = Path(staged_path)
        target = Path(target_path)
        require_safe_output_path(staged)
        require_safe_output_path(target)
        if not staged.is_file():
            raise FileNotFoundError(f"Staged {self._resource_label} is missing: {staged}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if expected_target_fingerprint is None:
            if target.exists():
                raise TestRecordPublicationTargetChangedError(
                    f"{self._resource_label} target appeared after preview: {target}"
                )
            self._place_new_file(staged, target)
            return None
        if not target.is_file() or self.fingerprint(target) != expected_target_fingerprint:
            raise TestRecordPublicationTargetChangedError(
                f"{self._resource_label} target changed after preview: {target}"
            )
        if conflict_action == "archive":
            return self._archive_and_replace(staged, target, history_dir, expected_target_fingerprint)
        if conflict_action == "recycle":
            self._recycle_and_replace(staged, target, expected_target_fingerprint)
            return None
        raise ValueError(
            f"Unsupported {self._resource_label} conflict action: {conflict_action}"
        )

    def _archive_and_replace(
        self, staged: Path, target: Path, history_dir: Path, expected: str,
    ) -> Path:
        with stage("archive_old_file", target=target, history=history_dir):
            require_safe_output_path(history_dir)
            history_dir.mkdir(parents=True, exist_ok=True)
            archive = _unique_archive_path(
                target,
                history_dir,
                resource_label=self._resource_label,
            )
            self._move_verified(target, archive, expected)
        try:
            self._place_new_file(staged, target)
        except Exception:
            self._restore_if_free(archive, target)
            raise
        return archive

    def _recycle_and_replace(self, staged: Path, target: Path, expected: str) -> None:
        rollback = target.with_name(f".cl-rollback-{uuid4().hex}-{target.name}")
        recovery = target.with_name(f".cl-recovery-{uuid4().hex}-{target.name}")
        recovery_fingerprint = None
        self._move_verified(target, rollback, expected)
        try:
            # Recycle Bin can consume the original before the new file is
            # installed. Keep exact, independently recoverable bytes until then.
            original_hash = file_hash(rollback)
            install_new_project_file(rollback, recovery, preserve_metadata=True)
            if (original_hash is None or file_hash(recovery) != original_hash
                    or self.fingerprint(rollback) != expected):
                raise TestRecordPublicationTargetChangedError("The reviewed output changed during recovery preparation.")
            recovery_fingerprint = self.fingerprint(recovery)
            self._recycle_file(rollback)
            if rollback.exists():
                raise RuntimeError("Recycle Bin operation did not remove the reviewed output.")
            self._place_new_file(staged, target)
        except Exception as exc:
            if rollback.is_file() and self.fingerprint(rollback) == expected and self._restore_if_free(rollback, target):
                self._remove_verified_copy(recovery, recovery_fingerprint)
            elif (recovery_fingerprint is not None and recovery.is_file()
                  and self.fingerprint(recovery) == recovery_fingerprint):
                if not self._restore_if_free(recovery, target):
                    raise TestRecordPublicationTargetChangedError(
                        f"{exc} The reviewed previous file was kept for recovery at {recovery}."
                    ) from exc
            raise
        self._remove_verified_copy(recovery, recovery_fingerprint)

    def _remove_verified_copy(self, path: Path, expected: str | None) -> None:
        if expected is None:
            return
        try:
            if path.is_file() and self.fingerprint(path) == expected:
                path.unlink()
        except (OSError, ValueError, TestRecordPublicationTargetChangedError) as exc:
            # Cleanup cannot change an already completed installation or rollback.
            emit("recovery_copy_retained", cause="cleanup_unavailable", error_type=type(exc).__name__)

    def _move_verified(self, target: Path, retained: Path, expected: str) -> None:
        require_safe_output_path(target)
        require_safe_output_path(retained)
        if self.fingerprint(target) != expected:
            raise TestRecordPublicationTargetChangedError("The output file changed after preview.")
        _move_without_replace(target, retained)
        try:
            if self.fingerprint(retained) != expected:
                raise TestRecordPublicationTargetChangedError("The output file changed before archival.")
        except Exception:
            self._restore_if_free(retained, target)
            raise

    @staticmethod
    def _restore_if_free(retained: Path, target: Path) -> bool:
        if not retained.exists():
            return False
        require_safe_output_path(retained)
        require_safe_output_path(target)
        try:
            _move_without_replace(retained, target)
        except FileExistsError:
            # Keep both copies for review if an operator already installed a file.
            return False
        return True

    def _place_new_file(self, staged: Path, target: Path) -> None:
        with stage("publish_new_file", staging=staged, target=target):
            self._copy_new_file(staged, target)

    def _copy_new_file(self, staged: Path, target: Path) -> None:
        install_new_project_file(staged, target, preserve_metadata=True)


def _unique_archive_path(
    target: Path,
    history_dir: Path,
    *,
    resource_label: str = "file",
) -> Path:
    stamp = datetime.fromtimestamp(target.stat().st_mtime).astimezone().strftime(
        "%Y%m%d-%H%M%S"
    )
    base = history_dir / f"{target.stem}_{stamp}{target.suffix}"
    if not base.exists():
        return base
    for index in range(2, 1000):
        candidate = history_dir / f"{target.stem}_{stamp} ({index}){target.suffix}"
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Cannot create a unique {resource_label} archive near: {base}")


def _move_to_windows_recycle_bin(path: Path) -> None:
    if os.name != "nt":
        raise RuntimeError("Recycle Bin publication is supported only on Windows.")
    from win32com.shell import shell, shellcon

    flags = (
        shellcon.FOF_ALLOWUNDO
        | shellcon.FOF_NOCONFIRMATION
        | shellcon.FOF_NOERRORUI
        | shellcon.FOF_SILENT
    )
    result = shell.SHFileOperation((0, shellcon.FO_DELETE, str(path), None, flags, None, None))
    code = result[0] if isinstance(result, tuple) else result
    aborted = bool(result[1]) if isinstance(result, tuple) and len(result) > 1 else False
    if code or aborted:
        raise OSError(int(code or 1), f"Unable to move file to Recycle Bin: {path}")
