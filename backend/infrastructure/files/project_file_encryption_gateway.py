"""Recoverable filesystem transaction for one encrypted project file."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from itertools import count
import json
import logging
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
from typing import Protocol

from backend.application.project_file_encryption_service import (
    ProjectFileEncryptionPlanItem,
    ProjectFileEncryptionRecoveryRequiredError,
    project_file_encryption_fingerprint,
)
from backend.infrastructure.files.public_folder_workflow_gateway import _rename_directory_no_replace
from backend.infrastructure.files.recoverable_output_publisher import (
    file_hash,
    file_identity,
    require_safe_output_path,
)


class OfficeFilePasswordGatewayPort(Protocol):
    def is_encrypted(self, path: Path) -> bool: ...

    def encrypt_and_verify(
        self, *, source_path: Path, output_path: Path, password: str, office_kind: str,
    ) -> None: ...

    def verify_workbench_output(self, path: Path, password: str) -> None: ...


class ProjectFileEncryptionConflictError(RuntimeError):
    """A file or directory changed during this transaction."""


class ProjectFileEncryptionRollbackError(ProjectFileEncryptionRecoveryRequiredError):
    """Restoration would overwrite a new file or the retained original changed."""


class _Paths:
    """Remember ordinary parent directories and reject redirected or replaced ones."""

    def __init__(self, workspace: Path):
        self.workspace = workspace
        self.directories = {}

    def check(self, *paths: Path) -> None:
        for path in paths:
            if not path.is_absolute() or ".." in path.parts or not path.is_relative_to(self.workspace):
                raise ValueError("Encryption file is outside the registered workspace.")
            require_safe_output_path(path)
            for parent in path.parents:
                if not parent.is_relative_to(self.workspace):
                    break
                if parent in self.directories or parent.exists():
                    identity = file_identity(parent)
                    if not parent.is_dir() or self.directories.setdefault(parent, identity) != identity:
                        raise ProjectFileEncryptionConflictError("An encryption directory changed.")

    def mkdir(self, directory: Path) -> None:
        self.check(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.check(directory / ".directory-check")

    def move(self, source: Path, target: Path) -> None:
        self.check(source, target)
        # Windows rename and Linux RENAME_NOREPLACE are atomic for ordinary files too.
        _rename_directory_no_replace(source, target)


def _version(paths: _Paths, path: Path, original_name: str):
    paths.check(path)
    if not path.is_file():
        raise ProjectFileEncryptionConflictError(f"File is unavailable: {original_name}")
    identity = file_identity(path)
    fingerprint = project_file_encryption_fingerprint(path, original_name=original_name)
    paths.check(path)
    if file_identity(path) != identity:
        raise ProjectFileEncryptionConflictError(f"File changed while reading: {original_name}")
    return identity, fingerprint


def _require_version(paths: _Paths, path: Path, original_name: str, expected) -> None:
    if _version(paths, path, original_name) != expected:
        raise ProjectFileEncryptionConflictError(f"File changed after preview: {original_name}")


@contextmanager
def _claim(paths: _Paths, original: Path, retained: Path, expected):
    """Acquire the actual directory entry and restore only into a vacant original name."""
    paths.move(original, retained)
    claimed_identity = file_identity(retained)
    try:
        _require_version(paths, retained, original.name, expected)
        yield
    except BaseException:
        try:
            paths.check(retained)
            # If somebody replaced a History/recovery entry, leave their file in place.
            if file_identity(retained) != claimed_identity:
                raise ProjectFileEncryptionConflictError(f"Retained file changed: {retained.name}")
            paths.move(retained, original)
        except (ValueError, OSError, RuntimeError) as restore:
            raise ProjectFileEncryptionRollbackError(
                f"Could not restore {original.name}. Retained file: {retained}"
            ) from restore
        raise


_STAMP = re.compile(r"[0-9]{20}(?:-[0-9]+)?")


def _archive_original(paths, snapshot, filename, expected_snapshot, archive_root, stamp):
    """Retain the verified snapshot before acquiring any user file."""
    _require_version(paths, snapshot, filename, expected_snapshot)
    digest = file_hash(snapshot)
    paths.mkdir(archive_root)
    canonical = archive_root / filename
    versions = archive_root / "Versions"

    def destinations():
        yield canonical
        paths.check(versions)
        if versions.exists():
            for batch in sorted(versions.iterdir()):
                candidate = batch / filename
                if _STAMP.fullmatch(batch.name):
                    paths.check(candidate)
                    if candidate.exists():
                        yield candidate
        for number in count(1):
            yield versions / (stamp if number == 1 else f"{stamp}-{number}") / filename

    for candidate in destinations():
        paths.check(candidate)
        if candidate.exists():
            if file_hash(candidate) == digest:
                return candidate, digest
            continue
        paths.mkdir(candidate.parent)
        try:
            paths.move(snapshot, candidate)
        except FileExistsError:
            paths.check(candidate)
            if file_hash(candidate) != digest:
                continue
        return candidate, digest


def _record_recovery(paths, marker, *, item, archive, archive_root, digest, previous, output, history_root):
    # Use only names validated again against the registered workspace on restart.
    data = {
        "version": 1, "location": item.location, "name": item.source_path.name,
        "archive_batch": None if archive.parent == archive_root else archive.parent.name,
        "history_batch": history_root.parent.name,
        "original_sha256": digest, "previous_sha256": previous, "output_sha256": file_hash(output),
    }
    pending = marker.with_suffix(".new")
    paths.check(pending)
    with pending.open("x", encoding="utf-8") as stream:
        json.dump(data, stream)
        stream.flush()
        os.fsync(stream.fileno())
    paths.move(pending, marker)
    return data


def _recovery_instructions(paths, source_book, official, marker):
    paths.check(marker)
    if marker.stat().st_size > 8192:
        raise ValueError("Oversized recovery receipt.")
    data = json.loads(marker.read_text(encoding="utf-8"))
    name, location = data["name"], data["location"]
    if (data["version"] != 1 or location not in {"official_root", "test_results"}
            or not isinstance(name, str) or not name or Path(name).name != name
            or Path(name).is_reserved() or any(ord(char) < 32 or char in '<>:"/\\\\|?*' for char in name)
            or name.endswith((" ", "."))
            or Path(name).suffix.lower() not in {".doc", ".docx", ".xls", ".xlsx", ".pptx"}):
        raise ValueError("Invalid file in encryption receipt.")
    results = location == "test_results"
    archive_dir = source_book / "Test results" if results else source_book
    batch = data["archive_batch"]
    if batch is not None:
        if not _STAMP.fullmatch(batch):
            raise ValueError("Invalid archive batch.")
        archive_dir = archive_dir / "Versions" / batch
    stamp = data["history_batch"]
    if not re.fullmatch(r"[0-9]{20}", stamp):
        raise ValueError("Invalid history batch.")
    digest, previous, protected = data["original_sha256"], data["previous_sha256"], data["output_sha256"]
    fingerprints = [digest, protected]
    if previous is not None:
        fingerprints.append(previous)
    for value in fingerprints:
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("Invalid encryption receipt fingerprint.")
    source = (official / "Test results" if results else official) / name
    target = source.with_stem(source.stem + "_Secured") if results else source
    archive = archive_dir / name
    backup = paths.workspace / "History" / "Encryption" / stamp / "Test results" / target.name
    paths.check(source, target, archive, backup)

    def relative(path):
        return path.relative_to(paths.workspace).as_posix()

    def restore(stored, expected, destination):
        if file_hash(destination) is not None:
            return f"Keep the existing {relative(destination)} and compare it with {relative(stored)}."
        if file_hash(stored) == expected:
            return f"Copy {relative(stored)} to the missing {relative(destination)} only while that name is vacant."
        return f"Inspect the missing or changed backup {relative(stored)} before restoring {relative(destination)}."

    steps = [f"Check the interrupted encryption of {relative(source)}."]
    current = file_hash(target)
    if current == protected and file_hash(archive) == digest:
        steps.append(f"The verified encrypted output is at {relative(target)} and the original is at {relative(archive)}.")
        if results and source.exists():
            steps.append(f"A current source also exists at {relative(source)} in the public sync scope. "
                         "Keep this file and preview it for encryption before syncing.")
    else:
        steps.append(restore(archive, digest, source))
    if previous is not None:
        if current == protected and file_hash(backup) == previous:
            steps.append(f"The previous secured file is at {relative(backup)}.")
        elif current != previous:
            steps.append(restore(backup, previous, target))
    steps.append(f"Once the operation has stopped and the files are checked, move {relative(marker.parent)} "
                 "to a new private folder under workspace History/Encryption, outside Source Book, then preview again.")
    return " ".join(steps)


def _cleanup_stage(paths, stage, disposables, retained, receipt):
    # A failed rollback leaves both the durable receipt and any acquired original.
    # Cleanup cannot change a completed transaction's reported result.
    try:
        for disposable in disposables:
            paths.check(disposable)
            disposable.unlink(missing_ok=True)
        paths.check(retained, receipt)
        if not retained.exists() and retained.parent.exists():
            retained.parent.rmdir()
        if not receipt.exists():
            stage.rmdir()
    except (ValueError, OSError, RuntimeError):
        logging.getLogger(__name__).warning("Retained encryption transaction files at %s", stage, exc_info=True)


class LocalProjectFileEncryptionGateway:
    """Stage outside the official folder and commit only verified, previewed file versions."""

    def __init__(self, protector: OfficeFilePasswordGatewayPort) -> None:
        self._protector = protector

    def recovery_blockers(self, *, source_book: Path, official: Path) -> tuple[str, ...]:
        """Describe remaining files and safe manual recovery without applying any changes."""
        paths = _Paths(source_book.parent)
        messages = []
        paths.check(source_book / ".temporary")
        for stage in sorted(source_book.iterdir()):
            if not stage.name.startswith(".connlab-encryption-"):
                continue
            marker = stage / "recovery.json"
            try:
                paths.check(marker)
                if marker.exists():
                    messages.append(_recovery_instructions(paths, source_book, official, marker))
                elif stage.is_dir() and any(stage.iterdir()):
                    messages.append(
                        f"Encryption working files remain in Source Book/{stage.name}. "
                        "If encryption is running, wait for it to finish. Otherwise compare the working files "
                        "with the official files and archived originals. Once checked, move this whole folder "
                        "to a new private folder under workspace History/Encryption and preview again."
                    )
            except (TypeError, KeyError, ValueError, OSError, RuntimeError):
                messages.append(f"Cannot verify the recovery receipt in Source Book/{stage.name}. "
                                "Keep the transaction files and check them before retrying encryption.")
        return tuple(messages)

    def encrypt(
        self, *, item: ProjectFileEncryptionPlanItem, password: str,
        history_root: Path, overwrite: bool, source_book: Path,
    ) -> Path:
        source, target = item.source_path, item.target_path
        paths = _Paths(source_book.parent)
        paths.check(source_book, source, target, history_root)
        if not source_book.is_dir():
            raise FileNotFoundError("The registered Source Book is unavailable.")
        results = item.mode == "secured_copy"
        official = source.parent.parent if results else source.parent
        if (source_book.is_relative_to(official) or official.is_relative_to(source_book)
                or history_root.is_relative_to(official) or target.parent != source.parent):
            raise ValueError("Invalid source, archive or target location for project encryption.")
        source_version = _version(paths, source, source.name)
        if getattr(source.stat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_READONLY:
            raise PermissionError(f"The original is marked read-only: {source.name}")
        if source_version[1] != item.source_fingerprint:
            raise ProjectFileEncryptionConflictError(f"Source changed after preview: {source.name}")
        target_version = None
        if results and target.exists():
            if not overwrite or not item.conflict:
                raise ProjectFileEncryptionConflictError(f"Secured target exists: {target.name}")
            target_version = _version(paths, target, target.name)
        if results and item.target_fingerprint != (target_version[1] if target_version else None):
            raise ProjectFileEncryptionConflictError(f"Secured target changed: {target.name}")

        paths.check(source_book / ".temporary")
        stage = Path(tempfile.mkdtemp(prefix=".connlab-encryption-", dir=source_book))
        working = stage / ("input" + source.suffix)
        output = stage / ("output" + source.suffix)
        archive_stage = stage / "archive.tmp"
        retained = stage / "original" / source.name
        receipt = stage / "recovery.json"
        try:
            paths.check(working, output, archive_stage)
            shutil.copy2(source, archive_stage)
            snapshot_version = _version(paths, archive_stage, source.name)
            if snapshot_version[1] != item.source_fingerprint:
                raise ProjectFileEncryptionConflictError(f"Source changed before encryption: {source.name}")
            shutil.copyfile(archive_stage, working)
            if self._protector.is_encrypted(working):
                raise ProjectFileEncryptionConflictError(f"Source is already encrypted: {source.name}")
            self._protector.encrypt_and_verify(
                source_path=working, output_path=output, password=password, office_kind=item.office_kind,
            )
            output_version = _version(paths, output, target.name)
            self._protector.verify_workbench_output(output, password)
            _require_version(paths, output, target.name, output_version)
            _require_version(paths, source, source.name, source_version)
            paths.check(target)
            if target_version:
                _require_version(paths, target, target.name, target_version)
            elif results and target.exists():
                raise ProjectFileEncryptionConflictError(f"Secured target appeared: {target.name}")

            archive_root = source_book / "Test results" if results else source_book
            archive, digest = _archive_original(
                paths, archive_stage, source.name, snapshot_version, archive_root, history_root.parent.name,
            )
            paths.check(archive)
            if file_hash(archive) != digest:
                raise ProjectFileEncryptionConflictError("The archived original changed.")
            paths.mkdir(retained.parent)
            _require_version(paths, source, source.name, source_version)
            paths.check(target, output)
            recovery = _record_recovery(
                paths, receipt, item=item, archive=archive, archive_root=archive_root, digest=digest,
                previous=file_hash(target) if target_version else None, output=output, history_root=history_root,
            )
            try:
                with ExitStack() as claims:
                    claims.enter_context(_claim(paths, source, retained, source_version))
                    if target_version:
                        paths.mkdir(history_root)
                        claims.enter_context(_claim(paths, target, history_root / target.name, target_version))
                    _require_version(paths, retained, source.name, source_version)
                    _require_version(paths, output, target.name, output_version)
                    if target_version:
                        _require_version(paths, history_root / target.name, target.name, target_version)
                    paths.check(archive, source)
                    if file_hash(archive) != digest or source.exists():
                        raise ProjectFileEncryptionConflictError("The source or archived original changed before publication.")
                    paths.move(output, target)
            except Exception as exc:
                paths.check(source, target, retained)
                restored = (not retained.exists() and file_hash(source) == digest
                            and (not results or file_hash(target) == recovery["previous_sha256"]))
                if restored:
                    receipt.unlink()
                    raise
                raise ProjectFileEncryptionRollbackError(f"Check the transaction receipt: {receipt}") from exc
            # The permanent original is in Source Book. Keep a concurrently edited
            # acquired file for recovery even if publication already succeeded.
            try:
                _require_version(paths, retained, source.name, source_version)
                paths.check(archive, target, source, history_root / target.name)
                if file_hash(archive) != digest or file_hash(target) != recovery["output_sha256"]:
                    raise ProjectFileEncryptionConflictError("Committed file contents changed.")
                if results and source.exists():
                    raise ProjectFileEncryptionConflictError("A new result source appeared before completion.")
                if target_version and file_hash(history_root / target.name) != recovery["previous_sha256"]:
                    raise ProjectFileEncryptionConflictError("The previous secured file changed.")
                retained.unlink()
                receipt.unlink()
            except (OSError, ValueError, RuntimeError) as exc:
                raise ProjectFileEncryptionRollbackError(f"Inspect the retained original: {retained}") from exc
            return target
        finally:
            _cleanup_stage(paths, stage, (working, output, archive_stage, receipt.with_suffix(".new")), retained, receipt)
