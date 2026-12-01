"""Preview and execute controlled encryption for official project files."""

from __future__ import annotations

import hashlib
import json
import logging
import stat
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Literal, Protocol

from backend.application.official_project_workspace_service import OfficialWorkspaceRecord
from backend.modules.ltr import LtrNumberError, excel_password_for_dl_number
from backend.shared.office_document_password import OFFICE_DOCUMENT_PASSWORD


_log = logging.getLogger(__name__)

ConflictAction = Literal["overwrite", "skip"]
FileLocation = Literal["official_root", "test_results"]
OfficeKind = Literal["word", "excel", "powerpoint"]
EncryptionMode = Literal["replace_in_place", "secured_copy"]

_ROOT_FILE_KINDS: dict[str, OfficeKind] = {
    ".doc": "word",
    ".docx": "word",
    ".pptx": "powerpoint",
}
_TEST_RESULTS_FILE_KINDS: dict[str, OfficeKind] = {
    **_ROOT_FILE_KINDS,
    ".xls": "excel",
    ".xlsx": "excel",
}


class ProjectFileEncryptionError(RuntimeError):
    """Base error for controlled project-file encryption."""


class ProjectFileEncryptionWorkspaceNotFoundError(ProjectFileEncryptionError):
    """Raised when the project has no trusted local official workspace."""


class ProjectFileEncryptionPlanStaleError(ProjectFileEncryptionError):
    """Raised when files changed after preview and before execution."""


class ProjectFileEncryptionBlockedError(ProjectFileEncryptionError):
    """Raised when a blocked preview is submitted for execution."""


class ProjectFileEncryptionRecoveryRequiredError(ProjectFileEncryptionError):
    """Original files need operator attention after an interrupted rollback."""


class OfficialWorkspaceRepositoryPort(Protocol):
    """Workspace lookup required by the encryption service."""

    def get_by_project(self, project_id: str) -> OfficialWorkspaceRecord | None:
        """Return the project workspace record when it exists."""


class ProjectFileEncryptionGatewayPort(Protocol):
    """Transactional file-mutation boundary used by the service."""

    def recovery_blockers(self, *, source_book: Path, official: Path) -> tuple[str, ...]:
        """Return path-safe recovery instructions for any unfinished transactions."""

    def encrypt(
        self,
        *,
        item: "ProjectFileEncryptionPlanItem",
        password: str,
        history_root: Path,
        overwrite: bool,
        source_book: Path,
    ) -> Path:
        """Encrypt one planned item and return its final path."""


@dataclass(frozen=True, slots=True)
class ProjectFileEncryptionPlanItem:
    """One backend-resolved file mutation in an encryption plan."""

    source_path: Path
    target_path: Path
    file_name: str
    location: FileLocation
    office_kind: OfficeKind
    mode: EncryptionMode
    conflict: bool
    source_fingerprint: str
    target_fingerprint: str | None
    inspection_error: str | None = None


@dataclass(frozen=True, slots=True)
class ProjectFileEncryptionPreview:
    """Safe preview exposed to API consumers."""

    project_id: str
    status: Literal["ready", "conflict", "empty", "blocked"]
    plan_token: str
    items: tuple[ProjectFileEncryptionPlanItem, ...]
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]
    workspace_signature: tuple[str, ...] = ()

    @property
    def conflict_count(self) -> int:
        return sum(1 for item in self.items if item.conflict)


@dataclass(frozen=True, slots=True)
class ProjectFileEncryptionCommand:
    """Execute a previously previewed project-file encryption plan."""

    project_id: str
    expected_plan_token: str
    conflict_action: ConflictAction
    conflicts_only: bool = False


@dataclass(frozen=True, slots=True)
class ProjectFileEncryptionItemResult:
    """Observable outcome for one preview item."""

    file_name: str
    location: FileLocation
    status: Literal["encrypted", "skipped", "failed"]
    message: str


@dataclass(frozen=True, slots=True)
class ProjectFileEncryptionResult:
    """Batch execution result; one Office failure does not hide other outcomes."""

    project_id: str
    encrypted_count: int
    skipped_count: int
    failed_count: int
    items: tuple[ProjectFileEncryptionItemResult, ...]


class ProjectFileEncryptionService:
    """Own file selection, trusted paths, password policy, and stale-plan checks."""

    def __init__(
        self,
        *,
        workspace_repository: OfficialWorkspaceRepositoryPort,
        gateway: ProjectFileEncryptionGatewayPort,
        is_encrypted: Callable[[Path], bool],
        verify_registration: Callable[[OfficialWorkspaceRecord, str], object],
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._workspace_repository = workspace_repository
        self._gateway = gateway
        self._is_encrypted = is_encrypted
        self._verify_registration = verify_registration
        self._now = now or datetime.now

    def preview(self, project_id: str) -> ProjectFileEncryptionPreview:
        """Build a nonrecursive plan from the trusted official workspace record."""
        return self._preview(self._workspace(project_id))

    def _preview(self, workspace: OfficialWorkspaceRecord) -> ProjectFileEncryptionPreview:
        project_id = workspace.project_id
        official = workspace.official_folder_path
        results = official / "Test results"
        try:
            authority = self._workspace_signature(workspace)
            blockers = self._gateway.recovery_blockers(
                source_book=workspace.source_book_path, official=official,
            )
            if blockers:
                return self._blocked_preview(project_id, blockers)
            items = tuple(sorted((
                *self._scan_layer(official, location="official_root", file_kinds=_ROOT_FILE_KINDS),
                *self._scan_layer(results, location="test_results", file_kinds=_TEST_RESULTS_FILE_KINDS),
            ), key=lambda item: (item.location, item.file_name.casefold())))
        except (OSError, ProjectFileEncryptionBlockedError) as exc:
            message = (str(exc) if isinstance(exc, ProjectFileEncryptionBlockedError) else
                       "The registered folders cannot be read. Check their location and access, then retry.")
            return self._blocked_preview(project_id, (message,))
        status: Literal["ready", "conflict", "empty", "blocked"]
        if not items:
            status = "empty"
        elif any(item.conflict for item in items):
            status = "conflict"
        else:
            status = "ready"
        return ProjectFileEncryptionPreview(
            project_id=project_id,
            status=status,
            plan_token=_plan_token(items, authority),
            workspace_signature=authority,
            items=items,
            blockers=(),
            warnings=(
                "Only the official folder root and Test results current layer are scanned; subfolders are not processed.",
            ),
        )

    @staticmethod
    def _blocked_preview(project_id: str, blockers: tuple[str, ...]) -> ProjectFileEncryptionPreview:
        return ProjectFileEncryptionPreview(
            project_id=project_id, status="blocked", plan_token=_plan_token((), blockers),
            items=(), blockers=blockers, warnings=(),
        )

    def execute(self, command: ProjectFileEncryptionCommand) -> ProjectFileEncryptionResult:
        """Execute an unchanged preview using one timestamped History location."""
        if command.conflict_action not in {"overwrite", "skip"}:
            raise ValueError("conflict_action must be 'overwrite' or 'skip'.")
        workspace = self._workspace(command.project_id)
        preview = self._preview(workspace)
        if preview.status == "blocked":
            raise ProjectFileEncryptionBlockedError(preview.blockers[0])
        if preview.plan_token != command.expected_plan_token:
            raise ProjectFileEncryptionPlanStaleError(
                "Project files changed. Choose Encrypt files again to check the current files."
            )
        timestamp = self._now().strftime("%Y%m%d%H%M%S%f")
        history_root = (
            workspace.local_workspace_path
            / "History"
            / "Encryption"
            / timestamp
            / "Test results"
        )
        excel_password = _derive_excel_password(workspace.dl_number)
        outcomes: list[ProjectFileEncryptionItemResult] = []
        for item in preview.items:
            if command.conflicts_only and not item.conflict:
                continue
            if item.inspection_error:
                outcomes.append(ProjectFileEncryptionItemResult(
                    item.file_name, item.location, "failed", item.inspection_error,
                ))
                continue
            if item.conflict and command.conflict_action == "skip":
                outcomes.append(
                    ProjectFileEncryptionItemResult(
                        file_name=item.file_name,
                        location=item.location,
                        status="skipped",
                        message="Existing secured file was kept; source was not changed.",
                    )
                )
                continue
            try:
                matches = (self._workspace_signature(workspace) == preview.workspace_signature
                           and _item_matches_preview(item))
            except (OSError, ProjectFileEncryptionBlockedError):
                matches = False
            if not matches:
                outcomes.append(
                    ProjectFileEncryptionItemResult(
                        file_name=item.file_name,
                        location=item.location,
                        status="failed",
                        message="The file or project folder changed. Choose Encrypt files again to check the current files.",
                    )
                )
                continue
            password = (
                excel_password
                if item.office_kind == "excel"
                else OFFICE_DOCUMENT_PASSWORD
            )
            try:
                self._gateway.encrypt(
                    item=item,
                    password=password,
                    history_root=history_root,
                    overwrite=item.conflict and command.conflict_action == "overwrite",
                    source_book=workspace.source_book_path,
                )
            except Exception as exc:
                _log.warning("Cannot encrypt project file %s (%s)", item.file_name, type(exc).__name__)
                outcomes.append(
                    ProjectFileEncryptionItemResult(
                        file_name=item.file_name,
                        location=item.location,
                        status="failed",
                        message=_safe_error_message(exc),
                    )
                )
            else:
                outcomes.append(
                    ProjectFileEncryptionItemResult(
                        file_name=item.file_name,
                        location=item.location,
                        status="encrypted",
                        message="Encrypted successfully.",
                    )
                )
        return ProjectFileEncryptionResult(
            project_id=command.project_id,
            encrypted_count=sum(item.status == "encrypted" for item in outcomes),
            skipped_count=sum(item.status == "skipped" for item in outcomes),
            failed_count=sum(item.status == "failed" for item in outcomes),
            items=tuple(outcomes),
        )

    def _workspace(self, project_id: str) -> OfficialWorkspaceRecord:
        workspace = self._workspace_repository.get_by_project(project_id)
        if workspace is None:
            raise ProjectFileEncryptionWorkspaceNotFoundError(
                "Create the local project folder before encrypting project files."
            )
        return workspace

    def _workspace_signature(self, workspace: OfficialWorkspaceRecord) -> tuple[str, ...]:
        local = workspace.local_workspace_path
        official = workspace.official_folder_path
        book = workspace.source_book_path
        results = official / "Test results"
        try:
            self._verify_registration(workspace, workspace.project_id)
        except (OSError, ValueError) as exc:
            raise ProjectFileEncryptionBlockedError(
                "The registered project folder identity could not be verified. Restore or link the correct folder."
            ) from exc
        if official.name.casefold() in {"source book", ".connlab", "history"}:
            raise ProjectFileEncryptionBlockedError("The registered official project folder is a reserved workspace folder.")
        if not book.is_dir():
            raise ProjectFileEncryptionBlockedError("The registered Source Book folder is missing. Restore it before encrypting.")
        if _is_redirected(results) or not results.is_dir():
            raise ProjectFileEncryptionBlockedError("Test results must be a direct, accessible folder in the official project.")
        signature = [workspace.project_id, workspace.workspace_id, workspace.dl_number]
        for path in (local, official, results, book):
            info = path.lstat()
            signature.extend((str(path), str(info.st_dev), str(info.st_ino)))
        return tuple(signature)

    def _scan_layer(
        self,
        directory: Path,
        *,
        location: FileLocation,
        file_kinds: dict[str, OfficeKind],
    ) -> tuple[ProjectFileEncryptionPlanItem, ...]:
        items: list[ProjectFileEncryptionPlanItem] = []
        for source in directory.iterdir():
            suffix = source.suffix.lower()
            if (suffix not in file_kinds or source.name.casefold().startswith(("~$", ".connlab-encryption-"))
                    or source.stem.casefold().endswith("_secured")):
                continue
            if location == "official_root":
                target = source
                mode: EncryptionMode = "replace_in_place"
            else:
                target = source.with_name(f"{source.stem}_Secured{source.suffix}")
                mode = "secured_copy"
            source_fingerprint = ""
            target_fingerprint = None
            inspection_error = None
            try:
                if _is_redirected(source) or not source.is_file():
                    continue
                source_fingerprint = project_file_encryption_fingerprint(source)
                if self._is_encrypted(source):
                    continue
                if target != source:
                    if _is_redirected(target) or (target.exists() and not target.is_file()):
                        raise ValueError("Unsafe secured output path.")
                    if target.is_file():
                        target_fingerprint = project_file_encryption_fingerprint(target)
            except (OSError, ValueError) as exc:
                _log.warning("Cannot inspect project file %s (%s)", source.name, type(exc).__name__)
                inspection_error = ("Could not safely inspect the source or its output. "
                                    "Check the file and its location, then choose Encrypt files again.")
            items.append(
                ProjectFileEncryptionPlanItem(
                    source_path=source,
                    target_path=target,
                    file_name=source.name,
                    location=location,
                    office_kind=file_kinds[suffix],
                    mode=mode,
                    conflict=target_fingerprint is not None,
                    source_fingerprint=source_fingerprint,
                    target_fingerprint=target_fingerprint,
                    inspection_error=inspection_error,
                )
            )
        return tuple(items)


def _derive_excel_password(dl_number: str) -> str:
    try:
        return excel_password_for_dl_number(dl_number)
    except LtrNumberError as exc:
        raise ProjectFileEncryptionBlockedError(
            "The project DL number cannot be converted to the Excel password format."
        ) from exc


def _is_redirected(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def project_file_encryption_fingerprint(path: Path, *, original_name: str | None = None) -> str:
    """Content and modification signature, also valid for a claimed file under its original name."""
    metadata = path.stat()
    digest = hashlib.sha256()
    digest.update((original_name or path.name).encode("utf-8"))
    digest.update(str(metadata.st_size).encode("ascii"))
    digest.update(str(metadata.st_mtime_ns).encode("ascii"))
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _plan_token(
    items: tuple[ProjectFileEncryptionPlanItem, ...],
    context: tuple[str, ...],
) -> str:
    payload = {
        "context": context,
        "items": [
            {
                "location": item.location,
                "name": item.file_name,
                "kind": item.office_kind,
                "mode": item.mode,
                "source": item.source_fingerprint,
                "target": item.target_fingerprint,
                "inspection_error": item.inspection_error,
            }
            for item in items
        ],
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _safe_error_message(exc: Exception) -> str:
    if isinstance(exc, ProjectFileEncryptionRecoveryRequiredError):
        return ("Could not restore all original file locations. Keep the Source Book, History and "
                "transaction files. Choose Encrypt files again for recovery instructions.")
    return (
        "Encryption failed. Check the source and existing copies. "
        "Close the file in Microsoft Office and try again."
    )


def _item_matches_preview(item: ProjectFileEncryptionPlanItem) -> bool:
    if not item.source_path.is_file() or _is_redirected(item.source_path):
        return False
    if project_file_encryption_fingerprint(item.source_path) != item.source_fingerprint:
        return False
    if item.target_path == item.source_path:
        return True
    if _is_redirected(item.target_path):
        return False
    if item.target_fingerprint is None:
        return not item.target_path.exists()
    return (
        item.target_path.is_file()
        and project_file_encryption_fingerprint(item.target_path) == item.target_fingerprint
    )
