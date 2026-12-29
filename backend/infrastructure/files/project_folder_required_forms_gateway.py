"""Filesystem gateway for Project Folder Required forms placement."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import stat
from tempfile import NamedTemporaryFile
from uuid import uuid4

from backend.infrastructure.files.recoverable_output_publisher import (
    file_hash, file_identity, require_safe_output_path,
)
from backend.shared.office_trace import event, phase, snapshot
from backend.infrastructure.files.generation_journal import json_value

from backend.application.project_folder_required_forms_service import (
    RequiredFormsTargetChangedError,
    compute_sha256,
)


class ProjectFolderRequiredFormsFileGateway:
    """Safely place generated Required forms into the Official project folder."""

    @staticmethod
    def require_working_form_writable(path: Path) -> None:
        require_safe_output_path(path)
        info = path.stat()
        if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_READONLY
                or not info.st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)):
            raise PermissionError("The Application Form file is read-only. Review its permissions before updating.")
        markers = {path.with_name("~$" + path.name), path.with_name("~$" + path.name[2:])}
        if any(marker.exists() for marker in markers):
            raise PermissionError("The Application Form appears to be open in Word. Close it before updating.")

    def create_new(self, source: Path, target: Path, *, key: str) -> None:
        """Copy a new file to target and fail if the target already exists."""
        require_safe_output_path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        install_new_project_file(source, target)

    def update_managed(
        self,
        source: Path,
        target: Path,
        *,
        key: str,
        expected_existing_sha256: str,
    ) -> None:
        """Replace a ConnLab-managed target only if it is still unchanged."""
        if compute_sha256(target) != expected_existing_sha256:
            raise RequiredFormsTargetChangedError(str(target))
        temporary = target.with_name(f".{target.name}.connlab-tmp")
        try:
            shutil.copyfile(source, temporary)
            if compute_sha256(target) != expected_existing_sha256:
                raise RequiredFormsTargetChangedError(str(target))
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

    def archive_application_form(self, target, workspace, *, prior, identity):
        # Never put a recoverable original under the short-lived Word working directory.
        backup = workspace / "History" / "Files" / uuid4().hex / target.name
        require_safe_output_path(backup)
        require_safe_output_path(target)
        if not target.is_relative_to(workspace) or file_identity(target) != identity or file_hash(target) != prior:
            raise ValueError("Application Form target changed before backup.")
        backup.parent.mkdir(parents=True, exist_ok=False)
        require_safe_output_path(backup)
        self.create_new(target, backup, key="application_form")
        with backup.open("r+b") as handle:
            os.fsync(handle.fileno())
        if file_hash(backup) != prior:
            raise ValueError("The Application Form backup does not match the previous file.")
        event("backup", backup=snapshot(backup))
        return backup

    @staticmethod
    def quarantine_application_form(target, workspace, *, identity, digest):
        failed = workspace / "History" / "Files" / uuid4().hex / target.name
        require_safe_output_path(failed)
        failed.parent.mkdir(parents=True, exist_ok=False)
        require_safe_output_path(target)
        require_safe_output_path(failed)
        if not target.is_relative_to(workspace) or file_identity(target) != identity or file_hash(target) != digest:
            raise ValueError("The new Application Form changed during verification. It was retained for review.")
        _move_without_replace(target, failed)

    @staticmethod
    def install_application_form(source, target, *, prior, identity, verified_sha256, before_replace=None):
        """Install or restore only verified bytes over the same, still unmodified file."""
        require_safe_output_path(source)
        require_safe_output_path(target)
        stage = target.with_name(f".cl-{uuid4().hex}.tmp")
        stage_identity = None
        try:
            with phase("stage_copy"):
                with source.open("rb") as input_file, stage.open("xb") as output:
                    info = os.fstat(output.fileno())
                    stage_identity = [info.st_dev, info.st_ino]
                    shutil.copyfileobj(input_file, output)
                    output.flush()
                    os.fsync(output.fileno())
                event("stage_copy", artifact=snapshot(stage))
                require_safe_output_path(stage)
                if file_hash(stage) != verified_sha256 or file_identity(stage) != stage_identity:
                    raise ValueError("The staged Application Form differs from the verified copy.")
            if before_replace is not None:
                before_replace(stage_identity)
                require_safe_output_path(stage)
                if file_hash(stage) != verified_sha256 or file_identity(stage) != stage_identity:
                    raise ValueError("The verified Application Form changed before replacement.")
            require_safe_output_path(target)
            if prior is None:
                _move_without_replace(stage, target)
            else:
                if file_hash(target) != prior or file_identity(target) != identity:
                    raise ValueError("Application Form target changed before replacement.")
                from backend.infrastructure.office.report_authoring.live_files import replace_verified_word_stage

                replace_verified_word_stage(
                    target, stage, expected_sha256=prior, expected_identity=identity, candidate_sha256=verified_sha256,
                )
            return stage_identity
        except BaseException:
            try:
                if stage_identity and stage.exists():
                    with phase("cleanup", resource="stage"):
                        require_safe_output_path(stage)
                        if file_identity(stage) == stage_identity:
                            stage.unlink()
            except Exception as exc:
                event("cleanup", status="failed", failure=exc)
            raise


class RecoverableContactRecordPublisher:
    """Archive an existing measured form before no-clobber publication of a new blank form.

    The generation journal owns every transition. A retry accepts only the exact
    original inode or the exact archive/new inode recorded before the first move.
    """

    _STEP = "llcr_cr_records"

    def __init__(self, journal, state: dict, workspace: Path, verify_context, *, verify_inputs=None):
        self.journal, self.state = journal, state
        self.workspace = Path(workspace)
        self.verify_context = verify_context
        self.verify_inputs = verify_inputs or verify_context

    def publish(self, record_type: str, source: Path, target: Path, expected_old: dict | None, record=None) -> None:
        if record_type not in {"llcr", "cr", "ir_dwv"}:
            raise ValueError("Only LLCR and CR forms are supported.")
        key = f"{self._STEP}:{record_type}"
        effect = self.state["effects"].get(key)
        if effect is None:
            target = Path(target)
            self._check_target_path(target)
            current = self._facts(target)
            if current != expected_old:
                raise ValueError("Contact record target changed after preview; no file was moved.")
            source = Path(source)
            if self._facts(source) is None:
                raise ValueError("The staged contact record is missing.")
            stage_dir = self.workspace / ".connlab" / "generation" / self.state["operation_id"]
            self._ensure_directory(stage_dir)
            staged = stage_dir / f"{record_type}-{uuid4().hex}.xlsx"
            with source.open("rb") as input_file, staged.open("xb") as output:
                shutil.copyfileobj(input_file, output)
                output.flush()
                os.fsync(output.fileno())
            history = self.workspace / "History" / "Test results"
            archive = history / f"{target.stem} {self.state['operation_id']}{target.suffix}"
            effect = {
                "type": "contact_record", "step": self._STEP, "record_type": record_type,
                "target": str(target), "archive": str(archive), "stage": str(staged),
                "prior": current, "new": self._facts(staged), "record": json_value(record),
                "workspace_identity": file_identity(self.workspace),
                "target_parent_identity": file_identity(target.parent),
                "stage_parent_identity": file_identity(staged.parent),
            }
            if record_type in {"llcr", "cr"}:
                effect["plan_only"] = True
            self.state["effects"][key] = effect
            self.journal.save(self.state)
        self._recover_one(effect)

    def recover(self, register=None) -> None:
        for effect in self.state["effects"].values():
            if effect.get("type") == "contact_record" and effect.get("step") == self._STEP:
                installed = self._recover_one(effect)
                if installed and register is not None and effect.get("record") is not None:
                    register(effect["record"])

    def verify_completed(self) -> None:
        if self._STEP not in self.state["completed_steps"]:
            return
        for effect in self.state["effects"].values():
            if effect.get("type") != "contact_record" or effect.get("step") != self._STEP or effect.get("retired"):
                continue
            target, archive = Path(effect["target"]), Path(effect["archive"])
            self._check_target_path(target)
            if (file_identity(self.workspace) != effect["workspace_identity"]
                    or file_identity(target.parent) != effect["target_parent_identity"]):
                raise ValueError("Completed contact record directory changed; recovery stopped.")
            if effect.get("archive_parent_identity") is not None and (
                not archive.parent.is_dir()
                or _is_redirected(archive.parent)
                or file_identity(archive.parent) != effect["archive_parent_identity"]
            ):
                raise ValueError("Completed contact record History directory changed; recovery stopped.")
            if self._facts(target) != effect["new"]:
                raise ValueError("A completed contact record changed; recovery stopped.")
            if effect["prior"] is not None and self._facts(archive) != effect["prior"]:
                raise ValueError("An archived contact record changed; recovery stopped.")

    def _recover_one(self, effect: dict) -> bool:
        if effect.get("retired"):
            return False
        self.verify_context()
        target, archive, staged = (Path(effect[key]) for key in ("target", "archive", "stage"))
        self._check_target_path(target)
        self._ensure_directory(staged.parent)
        if (file_identity(self.workspace) != effect["workspace_identity"]
                or file_identity(target.parent) != effect["target_parent_identity"]
                or file_identity(staged.parent) != effect["stage_parent_identity"]):
            raise ValueError("Contact record directories changed; recovery stopped.")
        prior, new = effect["prior"], effect["new"]
        if os.path.lexists(archive.parent):
            self._ensure_directory(archive.parent)
        if effect.get("archive_parent_identity") is not None:
            if not archive.parent.is_dir() or file_identity(archive.parent) != effect["archive_parent_identity"]:
                raise ValueError("Contact record History directory changed; recovery stopped.")
        existing, archived = self._facts(target), self._facts(archive)
        if existing == new:
            if prior is not None and archived != prior:
                raise ValueError("Archived contact record changed; recovery stopped.")
            self._remove_owned_stage(staged, target, new)
            return True
        if effect["record_type"] in {"llcr", "cr"} and not effect.get("plan_only"):
            self._retire_result_export(effect, target, archive, staged, existing, archived)
            return False
        self.verify_inputs()
        if prior is None:
            if existing is not None or archived is not None:
                raise ValueError("Contact record target appeared; recovery will not overwrite it.")
        else:
            if archived is None:
                if existing != prior:
                    raise ValueError("Measured contact record changed before archive; recovery stopped.")
                self._ensure_directory(archive.parent)
                effect["archive_parent_identity"] = file_identity(archive.parent)
                self.journal.save(self.state)
                self.verify_context()
                if (self._facts(target) != prior
                        or file_identity(archive.parent) != effect["archive_parent_identity"]):
                    raise ValueError("Measured contact record changed before archive; recovery stopped.")
                _move_without_replace(target, archive)
                archived = self._facts(archive)
                if file_identity(archive.parent) != effect["archive_parent_identity"]:
                    raise ValueError("Contact record History directory changed during archive.")
            if archived != prior:
                raise ValueError("Archived contact record changed; recovery stopped.")
            if self._facts(target) is not None:
                raise ValueError("Contact record target changed during archive; recovery stopped.")
        if self._facts(staged) != new:
            raise ValueError("Staged contact record changed; recovery stopped.")
        self.verify_inputs()
        if self._facts(target) is not None:
            raise ValueError("Contact record target appeared; recovery will not overwrite it.")
        os.link(staged, target)
        if self._facts(target) != new:
            raise ValueError("Published contact record identity changed; recovery stopped.")
        self._remove_owned_stage(staged, target, new)
        return True

    def _retire_result_export(self, effect, target, archive, staged, existing, archived):
        """Retain old measured bytes privately without installing them as a blank form."""
        prior = effect["prior"]
        if self._facts(staged) != effect["new"]:
            raise ValueError("The earlier staged contact record changed. Retain it for review.")
        if prior is not None and existing is None:
            if archived != prior or not effect.get("archive_parent_identity"):
                raise ValueError("The archived contact record could not be verified for restoration.")
            self.verify_context()
            if file_identity(archive.parent) != effect["archive_parent_identity"] or self._facts(archive) != prior:
                raise ValueError("The archived contact record changed before restoration.")
            _move_without_replace(archive, target)
            if self._facts(target) != prior:
                raise ValueError("The restored contact record could not be verified.")
        effect["retired"] = True
        self.journal.save(self.state)

    def _remove_owned_stage(self, staged: Path, target: Path, expected: dict) -> None:
        if os.path.lexists(staged):
            if (self._facts(staged) != expected or self._facts(target) != expected
                    or file_identity(staged) != file_identity(target)):
                raise ValueError("Contact record stage changed; it was not removed.")
            staged.unlink()

    def _check_target_path(self, target: Path) -> None:
        if not target.is_relative_to(self.workspace) or target == self.workspace:
            raise ValueError("Contact record target is outside the project workspace.")
        self._ensure_directory(target.parent)

    def _ensure_directory(self, directory: Path) -> None:
        if not directory.is_relative_to(self.workspace):
            raise ValueError("Contact record path is outside the project workspace.")
        current = self.workspace
        if _is_redirected(current) or not current.is_dir():
            raise ValueError("Contact record workspace is missing or redirected.")
        for part in directory.relative_to(self.workspace).parts:
            current = current / part
            self._require_safe_directory(current)

    @staticmethod
    def _require_safe_directory(current: Path) -> None:
        if _is_redirected(current):
            raise ValueError("Contact record directory is redirected.")
        if current.exists() and not current.is_dir():
            raise ValueError("Contact record directory is not a directory.")
        if not current.exists():
            current.mkdir()

    @staticmethod
    def _facts(path: Path) -> dict | None:
        if os.path.lexists(path) and (_is_redirected(path) or not path.is_file()):
            raise ValueError("Contact record path is not a regular file.")
        sha = file_hash(path)
        return {"sha": sha, "identity": file_identity(path)} if sha is not None else None


def _is_redirected(path: Path) -> bool:
    if not os.path.lexists(path):
        return False
    info = path.lstat()
    return path.is_symlink() or bool(
        getattr(info, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


def _move_without_replace(source: Path, destination: Path) -> None:
    """Move atomically, never replacing an operator-owned History entry."""
    if os.name == "nt":
        # os.rename uses MoveFileExW without REPLACE_EXISTING on Windows.
        source.rename(destination)
        return
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    move = getattr(libc, "renameat2", None)
    if move is None:
        raise ValueError("No atomic no-replace archive move is available on this filesystem.")
    move.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    move.restype = ctypes.c_int
    if move(-100, os.fsencode(source), -100, os.fsencode(destination), 1) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(source))


def install_new_project_file(source: Path, target: Path, *, preserve_metadata=False) -> None:
    """Stage complete bytes beside the target, then install without replacing it."""
    require_safe_output_path(source)
    require_safe_output_path(target)
    pending = None
    identity = None
    try:
        with source.open("rb") as original, NamedTemporaryFile(
            dir=target.parent, prefix=".connlab-pending-", suffix=".tmp", delete=False,
        ) as output:
            pending = Path(output.name)
            opened = os.fstat(output.fileno())
            identity = [opened.st_dev, opened.st_ino]
            shutil.copyfileobj(original, output)
            output.flush()
            os.fsync(output.fileno())
        require_safe_output_path(target)
        require_safe_output_path(pending)
        if file_identity(pending) != identity:
            raise RequiredFormsTargetChangedError("The staged output changed before installation.")
        if preserve_metadata:
            shutil.copystat(source, pending)
        _move_without_replace(pending, target)
    finally:
        if pending is not None and pending.is_file() and not pending.is_symlink():
            if file_identity(pending) == identity:
                pending.unlink()
