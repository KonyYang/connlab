"""Backend service for preview-first public folder workflow operations."""

from __future__ import annotations

import json
import os
import stat
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol
from uuid import uuid4
import hashlib

from backend.application.generation_template_names import matches_generation_template
from backend.application.official_project_folder_check_service import (
    OfficialFolderCheckPreview,
)
from backend.application.official_project_workspace_service import OfficialWorkspaceRecord
from backend.application.public_closed_archive import (
    approved_manifest,
    published_recovery_preview,
    recovery_preview,
    verify_approved_manifest,
)
from backend.infrastructure.files.generation_journal import fingerprint
from backend.infrastructure.files.recoverable_output_publisher import file_identity, require_safe_output_path
from backend.infrastructure.files.windows_io_path import ordinary_io_path, public_path_error, windows_io_path
from backend.infrastructure.official_workspace_manifest import workspace_locations_overlap
from backend.application.public_folder_path_resolver import (
    PublicFolderPathError,
    PublicFolderPathResolver,
    PublicFolderPaths,
)
from backend.application.public_folder_year_resolver import (
    PublicFolderYearResolution,
    PublicFolderYearResolver,
)
from backend.domain import Project
from backend.shared.operation_diagnostics import emit


class PublicFolderWorkflowError(ValueError):
    """Base error for public folder workflow failures."""


class PublicFolderWorkflowNotFoundError(LookupError):
    """Raised when a project cannot be found."""


class PublicFolderWorkflowBlockedError(PublicFolderWorkflowError):
    """Raised when execute is blocked by business prerequisites."""


class PublicFolderWorkflowConflictError(PublicFolderWorkflowError):
    """Raised when a conflict or stale preview prevents execute."""


class ProjectRepositoryPort(Protocol):
    """Project lookup operations."""

    def get(self, project_id: str) -> Project | None:
        """Return a project by id."""


class OfficialWorkspaceRepositoryPort(Protocol):
    """Official workspace lookup operations."""

    def get_by_project(self, project_id: str) -> OfficialWorkspaceRecord | None:
        """Return the official workspace for a project."""


class FolderCheckPort(Protocol):
    """Read-only Official project folder check operations."""

    def preview(self, project_id: str) -> OfficialFolderCheckPreview:
        """Return the folder check preview."""


class PublicFolderWorkflowGatewayPort(Protocol):
    """Filesystem operations required by the workflow."""

    def verify_report_pair(self, root: Path, reports: dict | None) -> None:
        """Verify the exact reviewed versions and exclude technical files."""

    def fingerprint(self, path: Path) -> str:
        """Return a file fingerprint."""

    def verify_sync_backup_volume(self, path: Path) -> None:
        """Ensure the backup resides on a local volume."""

    def list_files(self, root: Path) -> tuple[Path, ...]:
        """Return all files under a root."""

    def inspect_submit_material(self, path: Path, relative: Path, expected_sha256: str,
                                project_number: str) -> tuple[str | None, bool, bool]:
        """Return the vetted form role, whether it looks ordinary, and whether readable content lacks an LTR."""

    def list_directories(self, root: Path) -> tuple[Path, ...]:
        """Return all directories under a root."""

    def create_directory(self, target: Path) -> None:
        """Create a directory."""

    def copy_new_file(self, source: Path, target: Path, *, expected_source_fingerprint: str | None = None,
                      expected_root: tuple[Path, tuple[int, int]] | None = None,
                      expected_parent_identity: tuple[int, int] | None = None) -> None:
        """Copy a new file without overwrite."""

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
        """Retain the verified previous version and publish without overwriting a competing write."""

    def move_directory_no_overwrite(self, source: Path, target: Path) -> None:
        """Move a directory without overwrite."""

    def copy_tree_no_overwrite(self, source: Path, target: Path, *, verify_source=None, verify_before_publish=None) -> None:
        """Copy a directory tree without overwrite."""

    def unique_history_target(self, current_local_folder: Path, timestamp: str) -> Path:
        """Return a unique local pull target."""


class PublicFolderWorkflowRepositoryPort(Protocol):
    """Persistence required by public folder workflow operations."""

    def get_state(self, project_id: str) -> "PublicFolderWorkflowState":
        """Return existing or default state."""

    def save_state(self, state: "PublicFolderWorkflowState") -> "PublicFolderWorkflowState":
        """Persist workflow state."""

    def get_file(
        self,
        project_id: str,
        relative_path: Path,
    ) -> "PublicFolderWorkflowFileRecord | None":
        """Return managed file state."""

    def save_file(
        self,
        record: "PublicFolderWorkflowFileRecord",
    ) -> "PublicFolderWorkflowFileRecord":
        """Create or update managed file state."""

    def forget_files(self, project_id: str) -> None:
        """Discard the old file baselines when confirming a different public directory."""

    def rebase_files(
        self,
        *,
        project_id: str,
        old_root: Path,
        new_root: Path,
        operation_id: str,
        updated_at: str,
    ) -> None:
        """Update managed file public paths after Submit move."""

    def recorded_closed_backup(self, project_id: str, operation_id: str) -> Path | None:
        """Find the audited local copy made by Backup Closed."""

    def save_operation(
        self,
        record: "PublicFolderWorkflowOperationRecord",
    ) -> "PublicFolderWorkflowOperationRecord":
        """Persist an operation audit record."""


@dataclass(frozen=True, slots=True)
class PublicFolderWorkflowState:
    """Per-project workflow state."""

    project_id: str
    auto_sync_enabled: bool = False
    sync_locked: bool = False
    submitted_at: str | None = None
    submit_operation_id: str | None = None
    last_sync_operation_id: str | None = None
    last_pull_operation_id: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    binding_json: str | None = None


@dataclass(frozen=True, slots=True)
class PublicFolderWorkflowFileRecord:
    """Managed public workflow file state."""

    project_id: str
    relative_path: Path
    public_path: Path
    local_fingerprint: str
    public_fingerprint: str
    updated_at: str
    operation_id: str


@dataclass(frozen=True, slots=True)
class PublicFolderWorkflowOperationRecord:
    """Operation audit record for Sync, Submit, and Pull."""

    operation_id: str
    project_id: str
    operation_type: str
    status: str
    preview_hash: str
    requested_at: str
    started_at: str
    completed_at: str
    operator: str | None
    public_root: Path | None
    public_root_class: str | None
    public_folder_year: int | None
    year_source: str | None
    local_official_folder_path: Path | None
    public_open_path: Path | None
    public_closed_path: Path | None
    target_path: Path | None
    counts: dict[str, int]
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]
    conflicts: tuple[str, ...]
    snapshot_json: str
    metadata_json: str | None = None


SyncChangeKind = Literal["local_only", "public_only", "both_changed", "unknown"]


@dataclass(frozen=True, slots=True)
class PublicFolderWorkflowItem:
    """One previewed workflow item."""

    kind: str
    relative_path: Path
    local_path: Path | None
    public_path: Path | None
    action: str
    status: str
    message: str
    local_fingerprint: str | None = None
    public_fingerprint: str | None = None
    reason: str | None = None
    restore_token: str | None = None
    # Display evidence does not participate in preview or binding comparisons for write consent.
    local_modified_at: str | None = field(default=None, compare=False)
    public_modified_at: str | None = field(default=None, compare=False)
    local_size_bytes: int | None = field(default=None, compare=False)
    public_size_bytes: int | None = field(default=None, compare=False)
    change_kind: SyncChangeKind | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class PublicSubmitMaterialCandidate:
    relative_path: Path
    label: str


@dataclass(frozen=True, slots=True)
class PublicFolderWorkflowPreview:
    """Read-only preview of one workflow operation."""

    project_id: str
    operation_type: str
    status: str
    local_official_folder_path: Path | None
    public_root: Path | None
    public_root_class: str | None
    public_folder_year: int | None
    year_source: str | None
    year_evidence: str | None
    public_open_path: Path | None
    public_closed_path: Path | None
    target_path: Path | None
    items: tuple[PublicFolderWorkflowItem, ...]
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]
    conflicts: tuple[str, ...]
    required_confirmations: tuple[str, ...]
    counts: dict[str, int]
    preview_hash: str
    next_action: str
    auto_sync_enabled: bool
    sync_locked: bool
    public_open_identity: tuple[int, int] | None = None
    binding_context: str | None = None
    reviewed_reports: dict | None = None
    approval_manifest_hash: str | None = None
    material_candidates: tuple[PublicSubmitMaterialCandidate, ...] = ()
    selected_material_paths: tuple[str, ...] = ()
    confirmed_submit_materials: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class PublicFolderWorkflowContext:
    """Public folder workflow context for UI wiring."""

    project_id: str
    auto_sync_enabled: bool
    sync_locked: bool
    submitted_at: str | None
    public_root: Path | None
    public_root_class: str | None
    public_folder_year: int | None
    year_source: str | None
    year_evidence: str | None
    local_official_folder_path: Path | None
    public_open_path: Path | None
    public_closed_path: Path | None
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]
    local_official_folder_available: bool = False
    public_open_folder_available: bool = False
    public_closed_folder_available: bool = False
    closed_archive_status: str = "blocked"
    submit_resume_available: bool = False


@dataclass(frozen=True, slots=True)
class PublicFolderWorkflowExecuteCommand:
    """Execute command carrying explicit operator confirmation."""

    preview_hash: str
    confirmed: bool
    confirm_directory_creation: bool = False
    operator: str | None = None
    confirm_existing_public_folder: bool = False
    confirm_updates: bool = False
    replace_paths: tuple[str, ...] = ()
    selected_material_paths: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PublicFolderAutoSyncCommand:
    """Persisted auto-sync preference command."""

    auto_sync_enabled: bool


@dataclass(frozen=True, slots=True)
class PublicFolderWorkflowResult:
    """Result of one executed workflow operation."""

    project_id: str
    operation_id: str
    operation_type: str
    status: str
    counts: dict[str, int]
    errors: tuple[str, ...]
    preview: PublicFolderWorkflowPreview
    items: tuple[PublicFolderWorkflowItem, ...] = ()


class PublicFolderWorkflowService:
    """Preview and execute public folder workflow operations."""

    def __init__(
        self,
        *,
        project_repository: ProjectRepositoryPort,
        workspace_repository: OfficialWorkspaceRepositoryPort,
        year_resolver: PublicFolderYearResolver,
        workflow_repository: PublicFolderWorkflowRepositoryPort,
        folder_check_service: FolderCheckPort,
        public_root: Path | None,
        path_resolver: PublicFolderPathResolver | None = None,
        gateway: PublicFolderWorkflowGatewayPort | None = None,
        commit=None,
        workspace_validator=None,
        report_submission=None,
    ) -> None:
        """Create the workflow service."""
        self._projects = project_repository
        self._workspaces = workspace_repository
        self._year_resolver = year_resolver
        self._repository = workflow_repository
        self._folder_check = folder_check_service
        self._public_root = public_root
        self._path_resolver = path_resolver or PublicFolderPathResolver()
        if gateway is None:
            from backend.infrastructure.files.public_folder_workflow_gateway import (
                PublicFolderWorkflowGateway,
            )

            gateway = PublicFolderWorkflowGateway()
        self._gateway = gateway
        self._validate_workspace = workspace_validator or (lambda workspace: None)
        self._report_submission = report_submission or (lambda project_id, public_folder: None)
        from backend.application.public_folder_binding import PublicFolderBinding
        self._commit = commit or (lambda: None)
        self.bindings = PublicFolderBinding(repository=self._repository, workspaces=self._workspaces,
            year_resolver=self._year_resolver, path_resolver=self._path_resolver, public_root=self._public_root,
            commit=self._commit)

    def _workspace(self, project_id):
        try:
            return self._workspaces.get_by_project(project_id)
        except (ValueError, OSError) as exc:
            raise PublicFolderWorkflowBlockedError(str(exc)) from exc

    def sync_backup_folder(self, project_id: str) -> Path:
        self._require_project(project_id)
        workspace = self._workspace(project_id)
        if not self._workspace_available(workspace):
            raise PublicFolderWorkflowBlockedError("The local project folder is unavailable.")
        root = workspace.official_folder_path
        backup_root = root / "History" / "Sync backups"
        if not _safe_child(root, backup_root) or not windows_io_path(backup_root).is_dir():
            raise PublicFolderWorkflowBlockedError("No local sync backup folder is available for this project.")
        return backup_root

    def binding_preview(self, project_id):
        self._require_project(project_id)
        return self.bindings.preview(project_id)

    def confirm_binding(self, project_id, expected_context, candidate_id):
        from backend.application.project_lifecycle_write_guard import ProjectLifecycleWriteGuard, LifecycleWriteOperation
        ProjectLifecycleWriteGuard(self._projects).require_write_allowed(project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE)
        workspace = self._workspace(project_id)
        if workspace is None:
            raise PublicFolderWorkflowBlockedError("Create local project folder first.")
        self._validate_workspace(workspace)
        return self.bindings.confirm(project_id, expected_context, candidate_id)

    def context(self, project_id: str) -> PublicFolderWorkflowContext:
        """Return context, repairing verified description links without moving business files."""
        self._require_project(project_id)
        state = self._repository.get_state(project_id)
        workspace = self._workspace(project_id)
        year = self._resolve_year(project_id)
        blockers = list(year.blockers)
        warnings = list(year.warnings)
        path_issues = []
        location = "closed" if state.sync_locked else "open"
        paths = self._resolve_paths(workspace, year, path_issues, state=state, check_open=False,
                                    check_closed=False, browse_location=location)
        (warnings if paths else blockers).extend(path_issues)
        archive = self.bindings.closed_location(project_id)
        can_browse = bool(paths and state.binding_json and not path_issues)
        pending = False
        resume = False
        try:
            saved_binding = self.bindings._read(state)
            pending = bool((saved_binding or {}).get("pending_submit"))
            resume = pending and self.bindings.can_resume_submit(project_id)
        except (OSError, ValueError):
            pass
        locked = (state.sync_locked or bool(state.submitted_at or state.submit_operation_id)
                  or pending or archive.status == "found" or bool(archive.paths))
        local_official_folder_path = workspace.official_folder_path if workspace else None
        return PublicFolderWorkflowContext(
            project_id=project_id,
            auto_sync_enabled=state.auto_sync_enabled,
            sync_locked=locked,
            submitted_at=state.submitted_at,
            public_root=paths.public_root if paths else self._public_root,
            public_root_class=paths.public_root_class if paths else None,
            public_folder_year=year.year,
            year_source=year.source,
            year_evidence=year.evidence,
            local_official_folder_path=local_official_folder_path,
            public_open_path=paths.public_open_path if paths else None,
            public_closed_path=archive.path or (paths.public_closed_path if paths else None),
            blockers=tuple(blockers),
            warnings=tuple(warnings),
            local_official_folder_available=self._workspace_available(workspace),
            public_open_folder_available=can_browse and location == "open" and not locked,
            public_closed_folder_available=archive.status == "found",
            closed_archive_status=archive.status,
            submit_resume_available=resume,
        )

    def closed_archive_preview(self, project_id: str) -> dict:
        """Look up the exact archive and check the audited local recovery candidate."""
        self._require_project(project_id)
        archive = self.bindings.closed_location(project_id)
        state = self._repository.get_state(project_id)
        try:
            binding = self.bindings._read(state)
        except ValueError:
            return archive.response()
        if not binding or binding["location"] != "closed":
            return archive.response()
        if archive.status != "missing":
            if binding.get("pending_closed_restore"):
                workspace, number, paths = self.bindings._inputs(project_id)
                if self._workspace_available(workspace):
                    return published_recovery_preview(archive, paths=paths, project_id=project_id, number=number,
                                                      binding=binding, file_fingerprint=self._gateway.fingerprint)
            return archive.response()
        workspace, _, paths = self.bindings._inputs(project_id)
        if not self._workspace_available(workspace):
            return {**archive.response(), "status": "blocked", "message": "The local project folder cannot be verified."}
        backup = (self._repository.recorded_closed_backup(project_id, state.last_pull_operation_id)
                  if state.last_pull_operation_id else None)
        if backup is not None:
            try:
                require_safe_output_path(backup)
                self._gateway.verify_sync_backup_volume(backup)
            except (OSError, ValueError, RuntimeError) as exc:
                return {**archive.response(), "status": "blocked", "message": str(exc)}
        return recovery_preview(archive, paths=paths, binding=binding, workspace=workspace,
                                file_fingerprint=self._gateway.fingerprint, backup=backup)

    def recover_closed_archive(self, project_id: str, preview_hash: str, confirmed: bool) -> dict:
        """Restore a verified approved package without reusing the current working copy."""
        if not confirmed:
            raise PublicFolderWorkflowBlockedError("Confirm restoration to Closed first.")
        preview = self.closed_archive_preview(project_id)
        if preview["status"] != "recoverable" or preview.get("preview_hash") != preview_hash:
            raise PublicFolderWorkflowConflictError("Closed recovery changed. Review it again before restoring.")
        state = self._repository.get_state(project_id)
        binding = self.bindings._read(state)
        source, target = Path(preview["source_path"]), Path(preview["target_path"])
        expected = binding["approved_manifest"]
        if not preview.get("resume"):
            self._gateway.verify_report_pair(source, binding.get("approved_reports"))

            def verify_before_publish(staged: Path) -> None:
                verify_approved_manifest(staged, expected, self._gateway.fingerprint)
                if (self.bindings.closed_location(project_id).status != "missing"
                        or file_identity(target.parent) != binding["year_identity"]):
                    raise PublicFolderWorkflowConflictError("A Closed archive appeared or the destination changed during recovery.")
                _, _, paths = self.bindings._inputs(project_id)
                binding["pending_closed_restore"] = {"source": str(source), "target": str(target),
                                                    "root": str(paths.public_root), "identity": file_identity(staged),
                                                    "request_preview_hash": preview_hash}
                self._repository.save_state(replace(state, binding_json=json.dumps(binding, ensure_ascii=False)))
                self._commit()

            self._gateway.copy_tree_no_overwrite(
                source, target,
                verify_source=lambda staged: verify_approved_manifest(staged, expected, self._gateway.fingerprint),
                verify_before_publish=verify_before_publish,
            )
        # Reverify the exact published directory before recording the restored identity.
        pending = binding["pending_closed_restore"]
        published = self.closed_archive_preview(project_id)
        if not published.get("resume") or published["target_path"] != str(target):
            raise PublicFolderWorkflowConflictError("The restored folder requires review. Retain the public and local copies.")
        _, _, paths = self.bindings._inputs(project_id)
        binding.pop("pending_closed_restore")
        binding.update(root=str(paths.public_root), path=str(target), identity=pending["identity"],
                       year_identity=file_identity(target.parent),
                       last_closed_recovery={"source_path": str(source), "restored_at": _now(),
                                             "preview_hash": pending["request_preview_hash"]})
        self._repository.save_state(replace(state, sync_locked=True, updated_at=_now(),
                                           binding_json=json.dumps(binding, ensure_ascii=False)))
        self._commit()
        return {**self.bindings.closed_location(project_id).response(), "message": "The verified archive was restored to Closed."}

    def set_auto_sync(
        self,
        project_id: str,
        command: PublicFolderAutoSyncCommand,
    ) -> PublicFolderWorkflowState:
        """Persist the backend-owned auto-sync preference."""
        self._require_project(project_id)
        now = _now()
        current = self._repository.get_state(project_id)
        state = replace(
            current,
            auto_sync_enabled=command.auto_sync_enabled,
            created_at=current.created_at or now,
            updated_at=now,
        )
        return self._repository.save_state(state)

    def preview_sync(self, project_id: str) -> PublicFolderWorkflowPreview:
        """Preview Sync from local official folder to public Open."""
        base = self._base_preview(project_id, "sync")
        if base.blockers:
            return base
        assert base.local_official_folder_path is not None
        assert base.public_open_path is not None

        items = list(base.items)
        local_root = base.local_official_folder_path
        public_open = base.public_open_path
        bound = bool(self._repository.get_state(project_id).binding_json)
        if not windows_io_path(public_open).exists():
            items.append(_directory_item(Path("."), public_open))
        for directory in self._gateway.list_directories(local_root):
            relative = directory.relative_to(local_root)
            if _is_local_sync_history(relative):
                continue
            if not _safe_child(local_root, directory) or not _safe_child(base.public_root, public_open / relative):
                items.append(PublicFolderWorkflowItem("directory", relative, directory, public_open / relative, "conflict", "conflict", "Redirected folder cannot be synchronized."))
            else:
                items.append(_directory_item(relative, public_open / relative))
        blocked_directories = {item.relative_path for item in items if item.kind == "directory" and item.status == "conflict"}
        items.extend(self._preview_sync_files(project_id, local_root, public_open, base.public_root, blocked_directories, bound))

        warnings = list(base.warnings)
        if _has_extra_public_files(public_open, {item.relative_path for item in items if item.kind == "file"}):
            warnings.append("Public Open folder contains extra unmanaged files.")
        required = list(base.required_confirmations)
        if any(item.kind == "directory" and item.action == "add" for item in items):
            required.append("create_missing_public_directories")
        if any(_sync_file_is_replaceable(item) for item in items):
            required.append("confirm_updates")
        if windows_io_path(public_open).is_dir() and not bound:
            required.append("confirm_existing_public_folder")
        identity = _directory_identity(public_open) if windows_io_path(public_open).is_dir() else None
        return self._final_preview(replace(base, items=tuple(items), warnings=tuple(warnings), required_confirmations=tuple(required), public_open_identity=identity))

    def _preview_sync_files(
        self,
        project_id: str,
        local_root: Path,
        public_open: Path,
        public_root: Path | None,
        blocked_directories: set[Path],
        bound: bool,
    ) -> list[PublicFolderWorkflowItem]:
        local_files = tuple(
            path for path in self._gateway.list_files(local_root)
            if not _is_local_sync_history(path.relative_to(local_root))
        )

        def inspect_file(
            local_file: Path,
        ) -> tuple[str, str | None, os.stat_result | None, os.stat_result | None] | PublicFolderWorkflowItem:
            relative = local_file.relative_to(local_root)
            public_file = public_open / relative
            if not _safe_child(local_root, local_file) or not _safe_child(public_root, public_file):
                return _file_item(relative, local_file, public_file, "conflict", "conflict", "Redirected file cannot be synchronized.")
            if any(parent in blocked_directories for parent in (relative, *relative.parents)):
                return _file_item(relative, local_file, public_file, "conflict", "conflict", "Parent path is not a directory.")
            try:
                local_info = _sync_display_stat(local_file)
                local_digest = self._gateway.fingerprint(local_file)
                try:
                    public_info = windows_io_path(public_file).stat()
                except FileNotFoundError:
                    return local_digest, None, None, None
                if not stat.S_ISREG(public_info.st_mode):
                    return _file_item(relative, local_file, public_file, "conflict", "conflict", "Public Open path is not a file.")
                public_digest = self._gateway.fingerprint(public_file)
                if local_digest == public_digest:
                    return local_digest, public_digest, None, None
                return (
                    local_digest,
                    public_digest,
                    _stable_sync_display_stat(local_file, local_info),
                    _stable_sync_display_stat(public_file, public_info),
                )
            except OSError as exc:
                return _file_item(relative, local_file, public_file, "conflict", "conflict", f"Cannot read file for comparison: {public_path_error(exc)}")

        from backend.application.public_sync_conflicts import missing_file_review

        items = []
        root_identities = None
        # Overlap share latency while keeping database access and preview order on this thread.
        with ThreadPoolExecutor(max_workers=4) as readers:
            for local_file, inspected in zip(local_files, readers.map(inspect_file, local_files), strict=True):
                if isinstance(inspected, PublicFolderWorkflowItem):
                    items.append(inspected)
                    continue
                relative = local_file.relative_to(local_root)
                public_file = public_open / relative
                try:
                    previous = self._repository.get_file(project_id, relative) if bound else None
                except OSError as exc:
                    items.append(_file_item(relative, local_file, public_file, "conflict", "conflict", f"Cannot read file for comparison: {public_path_error(exc)}"))
                    continue
                local_digest, public_digest, local_info, public_info = inspected
                file = _sync_file_item(relative, local_file, public_file, previous, local_digest, public_digest)
                if _sync_file_is_replaceable(file):
                    change_kind = (
                        _sync_change_kind(file, previous)
                        if local_info is not None and public_info is not None else "unknown"
                    )
                    file = replace(file, change_kind=change_kind,
                                   local_modified_at=_sync_modified_at(local_info), public_modified_at=_sync_modified_at(public_info),
                                   local_size_bytes=local_info.st_size if local_info is not None else None,
                                   public_size_bytes=public_info.st_size if public_info is not None else None)
                if file.reason == "public_missing":
                    if root_identities is None:
                        root_identities = _directory_identity(local_root), _directory_identity(public_open)
                    file = missing_file_review(project_id, local_root, public_open, root_identities, file, previous)
                items.append(file)
        return items

    def _conflict_review(self, project_id):
        from backend.application.public_sync_conflicts import PublicSyncConflictReview

        base = self._base_preview(project_id, "sync")
        if not self._repository.get_state(project_id).binding_json:
            raise PublicFolderWorkflowBlockedError("请先确认此项目关联的公共目录。")
        if base.blockers or not base.public_open_path or not base.local_official_folder_path:
            raise PublicFolderWorkflowBlockedError(next(iter(base.blockers), "项目目录不可用。"))
        return PublicSyncConflictReview(base, self._repository, self._gateway)

    def restore_missing(self, project_id: str, selections: list[tuple[str, str]]):
        from backend.application.project_lifecycle_write_guard import (
            LifecycleWriteOperation, ProjectLifecycleWriteGuard, ProjectLifecycleWriteGuardNotFoundError,
        )
        try:
            ProjectLifecycleWriteGuard(self._projects).require_write_allowed(project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE)
        except ProjectLifecycleWriteGuardNotFoundError as exc:
            raise PublicFolderWorkflowNotFoundError(str(exc)) from exc
        return self._conflict_review(project_id).restore(selections, self._save_operation, self._commit)

    def recheck_conflicts(self, project_id: str, relative_paths: list[str]):
        return self._conflict_review(project_id).recheck(relative_paths)

    def inspect_conflict(self, project_id: str, relative_path: str, location: str) -> Path:
        return self._conflict_review(project_id).inspect_location(relative_path, location)

    def _bind_for_sync(
        self, project_id: str, preview: PublicFolderWorkflowPreview, command: PublicFolderWorkflowExecuteCommand,
    ) -> tuple[PublicFolderWorkflowPreview, PublicFolderWorkflowItem | None]:
        if self._repository.get_state(project_id).binding_json:
            return preview, None
        binding = self.bindings.preview(project_id)
        if binding["blockers"]:
            raise PublicFolderWorkflowBlockedError(binding["blockers"][0])
        if binding["expected_context"] != preview.binding_context:
            raise PublicFolderWorkflowConflictError("Public project folder appeared or changed after preview; review again.")
        if binding["can_create"] and command.confirm_directory_creation:
            choice = "create"
        elif (len(binding["candidates"]) == 1 and command.confirm_existing_public_folder
                and binding["candidates"][0]["path"] == str(preview.public_open_path)):
            choice = binding["candidates"][0]["candidate_id"]
        else:
            raise PublicFolderWorkflowBlockedError("Choose and confirm the public project folder before syncing.")
        self.bindings.confirm(project_id, binding["expected_context"], choice)
        bound = self.preview_sync(project_id)
        # Binding can create the project directory, but does not authorize a different file plan.
        created_root = next((item for item in preview.items if item.kind == "directory" and item.relative_path == Path(".") and choice == "create"), None)
        reviewed_items = tuple(item for item in preview.items if item is not created_root)
        if (bound.public_open_path != preview.public_open_path or bound.local_official_folder_path != preview.local_official_folder_path
                or bound.items != reviewed_items or (choice != "create" and bound.public_open_identity != preview.public_open_identity)):
            raise PublicFolderWorkflowConflictError("Files or folders changed during confirmation. Preview the sync again.")
        self._validate_execute_preview(bound, replace(command, preview_hash=bound.preview_hash))
        return bound, replace(created_root, status="completed") if created_root is not None else None

    def execute_sync(
        self,
        project_id: str,
        command: PublicFolderWorkflowExecuteCommand,
    ) -> PublicFolderWorkflowResult:
        """Execute Sync after validating a fresh preview hash."""
        from backend.application.project_lifecycle_write_guard import ProjectLifecycleWriteGuard, LifecycleWriteOperation
        ProjectLifecycleWriteGuard(self._projects).require_write_allowed(project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE)
        preview = self.preview_sync(project_id)
        self._validate_execute_preview(preview, command)
        selected = set(command.replace_paths)
        eligible = {item.relative_path.as_posix() for item in preview.items if _sync_file_is_replaceable(item)}
        if len(selected) != len(command.replace_paths) or not selected <= eligible:
            raise PublicFolderWorkflowConflictError("A selected file cannot be replaced. Preview the sync again.")
        reviewed_preview = preview
        preview, created_root = self._bind_for_sync(project_id, preview, command)
        operation_id = uuid4().hex
        local_root = preview.local_official_folder_path
        assert local_root is not None
        backup_folder = f"{datetime.now().astimezone():%Y-%m-%d_%H-%M-%S} - {operation_id}"
        backup_root = local_root / "History" / "Sync backups" / backup_folder
        errors: list[str] = []
        outcomes: list[PublicFolderWorkflowItem] = [created_root] if created_root is not None else []
        reconciled = False
        project_root = preview.public_open_path
        assert project_root is not None
        root_needs_creation = any(item.public_path == project_root and item.action == "add" for item in preview.items)
        root_identity = None if root_needs_creation else preview.public_open_identity
        if not root_needs_creation and (root_identity is None or _directory_identity(project_root) != root_identity):
            raise PublicFolderWorkflowConflictError("Public project folder identity changed; preview again.")
        blocked_directories = {item.public_path for item in preview.items if item.kind == "directory" and item.status == "conflict" and item.public_path is not None}
        for item in sorted(preview.items, key=lambda entry: len(entry.public_path.parts) if entry.public_path else 0):
            if item.kind != "directory":
                continue
            if item.kind == "directory" and item.action == "add":
                target = _required_public_path(item)
                if any(parent == target or parent in target.parents for parent in blocked_directories):
                    outcomes.append(replace(item, action="conflict", status="conflict", message="Parent path is unavailable."))
                    continue
                try:
                    _require_public_directory(project_root.parent)
                    if not _safe_child(preview.public_root, target):
                        raise RuntimeError("Public folder was redirected.")
                    if target == preview.public_open_path:
                        windows_io_path(target).mkdir(exist_ok=False)
                        root_identity = _directory_identity(target)
                    else:
                        if project_root in target.parents and (root_identity is None or _directory_identity(project_root) != root_identity):
                            raise RuntimeError("Public project folder identity changed; preview again.")
                        self._gateway.create_directory(target)
                except (OSError, RuntimeError, PublicFolderWorkflowConflictError) as exc:
                    if target == preview.public_open_path:
                        if not windows_io_path(project_root.parent).is_dir():
                            raise PublicFolderWorkflowBlockedError(
                                _missing_public_directory_message(project_root.parent)
                            ) from exc
                        raise PublicFolderWorkflowConflictError(
                            "The public project folder appeared or could not be created. "
                            "No project files were copied; preview again and verify the folder."
                        ) from exc
                    if not windows_io_path(project_root.parent).is_dir():
                        exc = RuntimeError(_missing_public_directory_message(project_root.parent))
                    blocked_directories.add(target)
                    detail = _sync_error_detail(exc)
                    message = "Could not create the public folder." if isinstance(exc, OSError) else str(exc)
                    errors.append(f"{item.relative_path}: {detail}")
                    outcomes.append(replace(item, action="conflict", status="conflict", message=message))
                    continue
                outcomes.append(replace(item, status="completed"))
            elif item.status == "conflict":
                outcomes.append(item)
        for item in preview.items:
            if item.kind != "file":
                continue
            replacement = item.relative_path.as_posix() in selected
            if _sync_file_is_replaceable(item) and not replacement:
                outcomes.append(replace(item, action="skip", status="unconfirmed", message="Kept the existing public file."))
                continue
            if not replacement and item.action not in {"add", "reconcile"}:
                outcomes.append(item)
                continue
            if any(parent == item.public_path or parent in item.public_path.parents for parent in blocked_directories if item.public_path is not None):
                outcomes.append(replace(item, action="conflict", status="conflict", message="Parent path is unavailable."))
                continue
            local_path = _required_local_path(item)
            public_path = _required_public_path(item)
            try:
                _require_public_directory(project_root.parent)
                if root_identity is None or _directory_identity(project_root) != root_identity:
                    raise RuntimeError("Public project folder identity changed; preview again.")
                if not _safe_child(preview.local_official_folder_path, local_path) or not _safe_child(preview.public_root, public_path):
                    raise RuntimeError("File path was redirected.")
                if item.action == "add":
                    self._gateway.copy_new_file(local_path, public_path, expected_source_fingerprint=item.local_fingerprint,
                        expected_root=(project_root, root_identity), expected_parent_identity=_directory_identity(public_path.parent))
                    message = "Copied to the public folder."
                elif item.action == "reconcile":
                    if self._gateway.fingerprint(local_path) != item.local_fingerprint:
                        raise RuntimeError("Local file changed after preview.")
                    if self._gateway.fingerprint(public_path) != item.local_fingerprint:
                        raise RuntimeError("Public file changed after preview. Compare both versions.")
                    message = "Both copies match. Recorded their common version."
                else:
                    assert preview.public_root is not None and item.public_fingerprint and item.local_fingerprint
                    backup = backup_root / item.relative_path
                    cleanup_issue = self._gateway.replace_managed_file(local_path, public_path, backup_path=backup,
                        public_root=preview.public_root, local_root=local_root, public_project_root=(project_root, root_identity),
                        expected_public_fingerprint=item.public_fingerprint, expected_source_fingerprint=item.local_fingerprint)
                    message = f"Previous public version backed up locally to {backup}"
                    if cleanup_issue:
                        errors.append(f"{item.relative_path}: {cleanup_issue}")
            except (OSError, RuntimeError, PublicFolderWorkflowConflictError) as exc:
                if not windows_io_path(project_root.parent).is_dir():
                    exc = RuntimeError(_missing_public_directory_message(project_root.parent))
                detail = _sync_error_detail(exc)
                message = str(exc)
                if isinstance(exc, FileExistsError):
                    message = "Target appeared before the copy. Preview the sync again."
                elif isinstance(exc, OSError):
                    action = {"add": "copy the file to Public Open", "reconcile": "verify the copies"}.get(
                        item.action, "replace the public file",
                    )
                    message = f"Could not {action}."
                errors.append(f"{item.relative_path}: {detail}")
                outcomes.append(replace(item, action="conflict", status="conflict", message=message))
                continue
            try:
                self._repository.save_file(
                    PublicFolderWorkflowFileRecord(
                        project_id=project_id,
                        relative_path=item.relative_path,
                        public_path=public_path,
                        local_fingerprint=item.local_fingerprint or "",
                        public_fingerprint=item.local_fingerprint or "",
                        updated_at=_now(),
                        operation_id=operation_id,
                    )
                )
            except Exception as exc:
                if item.action == "reconcile":
                    raise PublicFolderWorkflowError(f"Unable to record the matching version of {item.relative_path}. Retry sync.") from exc
                raise PublicFolderWorkflowError(
                    f"File {item.relative_path} was copied to the public folder, but its sync record could not be saved. "
                    f"{message} Review the public folder before retrying."
                ) from exc
            if item.action == "reconcile":
                outcomes.append(replace(item, action="skip", status="current", message=message))
                reconciled = True
            else:
                outcomes.append(replace(item, action="update" if replacement else item.action, status="completed", message=message))
        file_outcomes = [item for item in outcomes if item.kind == "file"]
        successful = reconciled or any(item.status == "completed" for item in (file_outcomes or outcomes))
        has_conflict = bool(errors) or any(item.status == "conflict" for item in outcomes)
        status = ("partial" if successful else "failed") if has_conflict else "completed"
        if status == "completed" and any(item.status == "unconfirmed" for item in outcomes):
            status = "partial"
        try:
            refreshed_preview = self.preview_sync(project_id)
        except (OSError, RuntimeError, PublicFolderWorkflowConflictError) as exc:
            errors.append(f"Unable to refresh public folder after sync: {public_path_error(exc)}")
            status = "partial" if successful else "failed"
            refreshed_preview = replace(preview, warnings=preview.warnings + ("Public folder could not be refreshed; check the connection.",))
        try:
            self._save_operation(operation_id, reviewed_preview, status, command.operator, errors, outcomes=tuple(outcomes))
            if status == "completed":
                state = self._repository.get_state(project_id)
                self._repository.save_state(
                    replace(
                        state,
                        last_sync_operation_id=operation_id,
                        created_at=state.created_at or _now(),
                        updated_at=_now(),
                    )
                )
        except Exception as exc:
            raise PublicFolderWorkflowError(
                "Sync files may have been copied, but the sync operation record could not be saved. "
                "Files were left in place; review the public folder before retrying."
            ) from exc
        return PublicFolderWorkflowResult(
            project_id=project_id,
            operation_id=operation_id,
            operation_type="sync",
            status=status,
            counts=_sync_outcome_counts(tuple(outcomes)),
            errors=tuple(errors),
            preview=refreshed_preview,
            items=tuple(outcomes),
        )

    def preview_submit(self, project_id: str, selected_material_paths: tuple[str, ...] = ()) -> PublicFolderWorkflowPreview:
        """Preview Submit from public Open to public Closed."""
        base = self._base_preview(project_id, "submit")
        if base.blockers:
            emit("public_submit_blocked", stage="workspace", cause="workflow_prerequisites")
            return base
        if self.bindings.pending_moved(project_id):
            if selected_material_paths:
                return self._final_preview(replace(base, blockers=("Resume the existing approval without selecting new material.",)))
            reports = self.bindings.pending_reports(project_id)
            try:
                self._gateway.verify_report_pair(base.public_closed_path, reports)
                manifest = self.bindings.pending_manifest(project_id)
                if manifest:
                    verify_approved_manifest(base.public_closed_path, manifest, self._gateway.fingerprint)
            except (OSError, ValueError, RuntimeError) as exc:
                emit("public_submit_blocked", stage="recover", cause="closed_verification_failed", error_type=type(exc).__name__)
                return self._final_preview(replace(base, blockers=(str(exc),)))
            item = PublicFolderWorkflowItem("directory", Path("."), base.public_open_path,
                base.public_closed_path, "move", "ready", "Complete the retained approval move's directory association.")
            return self._final_preview(replace(base, items=(item,), reviewed_reports=reports,
                                               approval_manifest_hash=fingerprint(manifest) if manifest else None))
        folder_check = self._folder_check.preview(project_id)
        folder_blockers = _folder_check_blockers(folder_check)
        if folder_blockers:
            emit("public_submit_blocked", stage="material_check", cause="required_project_folder_items")
        blockers = list(base.blockers) + list(folder_blockers)
        items = list(base.items)
        if not blockers:
            assert base.public_open_path is not None
            assert base.public_closed_path is not None
            if not base.public_open_path.is_dir():
                blockers.append("Sync public working copy before Submit.")
            elif base.public_closed_path.exists():
                items.append(
                    PublicFolderWorkflowItem(
                        kind="directory",
                        relative_path=Path("."),
                        local_path=None,
                        public_path=base.public_closed_path,
                        action="conflict",
                        status="conflict",
                        message="Public Closed target already exists.",
                    )
                )
            else:
                step = "approve_report_pair"
                try:
                    workspace = self._workspace(project_id)
                    if workspace is None or workspace.official_folder_path != base.local_official_folder_path:
                        raise ValueError("The local project folder association changed. Preview again.")
                    open_identity = _directory_identity(base.public_open_path)
                    reports = self._report_submission(project_id, base.public_open_path)
                    self._gateway.verify_report_pair(base.local_official_folder_path, reports)
                    self._gateway.verify_report_pair(base.public_open_path, reports)
                    step = "review_materials"
                    manifest = approved_manifest(base.public_open_path, self._gateway.fingerprint)
                    assert base.local_official_folder_path is not None
                    confirmed_materials = self._confirmed_submit_materials(
                        folder_check, base.local_official_folder_path, manifest["files"],
                    )
                    candidates, material_items = self._submit_material_items(
                        workspace, base.public_open_path, manifest["files"],
                        selected_material_paths, {name for name, _ in confirmed_materials},
                    )
                    selected = set(selected_material_paths)
                    available = {candidate.relative_path.as_posix() for candidate in candidates}
                    if selected - available or len(selected) != len(selected_material_paths):
                        emit("public_submit_blocked", stage=step, cause="selection_no_longer_available")
                        blockers.append("Selected submission material is missing, changed, or no longer eligible. Review the current files again.")
                    if _directory_identity(base.public_open_path) != open_identity:
                        raise ValueError("The associated Public Open folder changed. Preview again.")
                    base = replace(base, reviewed_reports=reports, approval_manifest_hash=fingerprint(manifest),
                                   public_open_identity=open_identity, material_candidates=candidates,
                                   selected_material_paths=tuple(sorted(selected & available)),
                                   confirmed_submit_materials=confirmed_materials)
                    items.extend(material_items)
                    for name, digest in confirmed_materials:
                        relative = Path(name)
                        items.append(PublicFolderWorkflowItem(
                            "file", relative, base.local_official_folder_path / relative,
                            base.public_open_path / relative, "skip", "ready",
                            "Confirmed Submitted Material is included in this submission.",
                            local_fingerprint=digest, public_fingerprint=digest,
                        ))
                except (LookupError, OSError, ValueError, RuntimeError) as exc:
                    emit("public_submit_blocked", stage=step, cause="verification_failed", error_type=type(exc).__name__)
                    blockers.append(str(exc))
                if not blockers and not any(item.status == "conflict" for item in items):
                    items.append(
                        PublicFolderWorkflowItem(
                            kind="directory",
                            relative_path=Path("."),
                            local_path=base.public_open_path,
                            public_path=base.public_closed_path,
                            action="move",
                            status="ready",
                            message="Public Open working copy will move to Closed.",
                        )
                    )
                elif not blockers:
                    emit("public_submit_blocked", stage="review_materials", cause="unapproved_public_files")
        return self._final_preview(
            replace(
                base,
                items=tuple(items),
                blockers=tuple(blockers),
                required_confirmations=("submit_to_closed", "no_encryption_or_permissions_v1"),
            )
        )

    def execute_submit(
        self,
        project_id: str,
        command: PublicFolderWorkflowExecuteCommand,
    ) -> PublicFolderWorkflowResult:
        """Execute Submit and persist the backend sync lock."""
        preview = self.preview_submit(project_id, command.selected_material_paths)
        try:
            self._validate_execute_preview(preview, command)
        except PublicFolderWorkflowError as exc:
            emit("public_submit_rejected", stage="validate_consent", error_type=type(exc).__name__)
            raise
        operation_id = uuid4().hex
        errors: list[str] = []
        moved_now = False
        step = "verify_reviewed_package"
        try:
            assert preview.public_open_path is not None
            assert preview.public_closed_path is not None
            _require_public_directory(preview.public_closed_path.parent)
            if not self.bindings.pending_moved(project_id):
                if _directory_identity(preview.public_open_path) != preview.public_open_identity:
                    raise ValueError("The associated Public Open folder changed. Preview again.")
                if self._report_submission(project_id, preview.public_open_path) != preview.reviewed_reports:
                    raise ValueError("Report review changed before submission. Preview again.")
                manifest = approved_manifest(preview.public_open_path, self._gateway.fingerprint)
                if fingerprint(manifest) != preview.approval_manifest_hash:
                    raise ValueError("Approval package changed before submission. Preview again.")
                self.bindings.prepare_submit(project_id, preview.public_closed_path, preview.reviewed_reports, manifest)
                self._gateway.verify_report_pair(preview.local_official_folder_path, preview.reviewed_reports)
                self._gateway.verify_report_pair(preview.public_open_path, preview.reviewed_reports)
                folder_check = self._folder_check.preview(project_id)
                if _folder_check_blockers(folder_check) or self._confirmed_submit_materials(
                    folder_check, preview.local_official_folder_path, manifest["files"],
                ) != preview.confirmed_submit_materials:
                    raise ValueError("Confirmed submission materials changed before Submit. Preview again.")
                self.bindings.require_clear_closed(project_id, ignore_pending=True)
                verify_approved_manifest(preview.public_open_path, manifest, self._gateway.fingerprint)
                if _directory_identity(preview.public_open_path) != preview.public_open_identity:
                    raise ValueError("The associated Public Open folder changed. Preview again.")
                step = "move_to_closed"
                self._gateway.move_directory_no_overwrite(
                    preview.public_open_path,
                    preview.public_closed_path,
                )
                moved_now = True
            step = "verify_closed_package"
            try:
                self._gateway.verify_report_pair(preview.public_closed_path, preview.reviewed_reports)
                retained_manifest = self.bindings.pending_manifest(project_id)
                if retained_manifest:
                    verify_approved_manifest(preview.public_closed_path, retained_manifest, self._gateway.fingerprint)
            except (OSError, ValueError, RuntimeError):
                if moved_now:
                    try:
                        if not self.bindings.pending_moved(project_id):
                            raise ValueError("The retained approval move identity was lost.")
                        self._gateway.move_directory_no_overwrite(preview.public_closed_path, preview.public_open_path)
                    except (OSError, ValueError, RuntimeError) as rollback_error:
                        errors.append(f"Unable to return the unverified package from {preview.public_closed_path} "
                                      f"to {preview.public_open_path}. Retain both paths for review. {rollback_error}")
                raise
            self._repository.rebase_files(
                project_id=project_id,
                old_root=preview.public_open_path,
                new_root=preview.public_closed_path,
                operation_id=operation_id,
                updated_at=_now(),
            )
        except (OSError, RuntimeError, ValueError) as exc:
            emit("public_submit_failed", stage=step, error_type=type(exc).__name__)
            try:
                self.bindings.release_unmoved_reports(project_id)
            except (OSError, RuntimeError, ValueError) as recovery_error:
                errors.append(str(recovery_error))
            if preview.public_closed_path is not None and not preview.public_closed_path.parent.is_dir():
                exc = RuntimeError(_missing_public_directory_message(preview.public_closed_path.parent))
            errors.append(str(exc))
        status = "failed" if errors else "completed"
        self._save_operation(operation_id, preview, status, command.operator, errors)
        if not errors:
            state = self._repository.get_state(project_id)
            now = _now()
            self._repository.save_state(
                replace(
                    state,
                    sync_locked=True,
                    submitted_at=now,
                    submit_operation_id=operation_id,
                    created_at=state.created_at or now,
                    updated_at=now,
                    binding_json=self.bindings.after_submit(project_id, preview.public_closed_path),
                )
            )
        return PublicFolderWorkflowResult(
            project_id=project_id,
            operation_id=operation_id,
            operation_type="submit",
            status=status,
            counts=dict(preview.counts),
            errors=tuple(errors),
            preview=self.preview_submit(project_id),
        )

    def preview_pull(self, project_id: str) -> PublicFolderWorkflowPreview:
        """Preview Pull from public Closed back to a local history target."""
        base = self._base_preview(project_id, "pull")
        if base.blockers:
            return base
        blockers = list(base.blockers)
        items = list(base.items)
        assert base.local_official_folder_path is not None
        assert base.public_closed_path is not None
        if not base.public_closed_path.is_dir():
            blockers.append("Public Closed folder is not available for Pull.")
        else:
            target = self._gateway.unique_history_target(
                base.local_official_folder_path,
                "Closed",
            )
            items.append(
                PublicFolderWorkflowItem(
                    kind="directory",
                    relative_path=Path("."),
                    local_path=base.public_closed_path,
                    public_path=target,
                    action="copy_to_history",
                    status="ready",
                    message="Closed folder will be copied to a local history folder.",
                )
            )
            base = replace(base, target_path=target)
        return self._final_preview(
            replace(base, items=tuple(items), blockers=tuple(blockers), required_confirmations=("pull_to_history",))
        )

    def execute_pull(
        self,
        project_id: str,
        command: PublicFolderWorkflowExecuteCommand,
    ) -> PublicFolderWorkflowResult:
        """Execute Pull to a unique local history folder."""
        preview = self.preview_pull(project_id)
        self._validate_execute_preview(preview, command)
        operation_id = uuid4().hex
        errors: list[str] = []
        try:
            assert preview.public_closed_path is not None
            assert preview.target_path is not None
            self._gateway.copy_tree_no_overwrite(preview.public_closed_path, preview.target_path)
        except (OSError, RuntimeError) as exc:
            errors.append(str(exc))
        status = "failed" if errors else "completed"
        self._save_operation(operation_id, preview, status, command.operator, errors)
        if not errors:
            state = self._repository.get_state(project_id)
            self._repository.save_state(
                replace(
                    state,
                    last_pull_operation_id=operation_id,
                    created_at=state.created_at or _now(),
                    updated_at=_now(),
                )
            )
        return PublicFolderWorkflowResult(
            project_id=project_id,
            operation_id=operation_id,
            operation_type="pull",
            status=status,
            counts=dict(preview.counts),
            errors=tuple(errors),
            preview=self.preview_pull(project_id),
        )

    def _base_preview(
        self,
        project_id: str,
        operation_type: str,
    ) -> PublicFolderWorkflowPreview:
        self._require_project(project_id)
        state = self._repository.get_state(project_id)
        workspace = self._workspace(project_id)
        year = self._resolve_year(project_id)
        blockers = list(year.blockers)
        if not self._workspace_available(workspace):
            blockers.append("Create local project folder before public folder workflow.")
        if operation_type == "submit" and state.sync_locked:
            blockers.append("Approval is complete. Use the approved folder to retrieve this package.")
        if operation_type == "sync" and state.sync_locked:
            blockers.append("Sync is locked after Submit.")
        if operation_type in {"sync", "submit"} and not blockers:
            try:
                saved_binding = self.bindings._read(state)
                pending = (saved_binding or {}).get("pending_submit")
                if pending and operation_type == "sync":
                    blockers.append("Finish the interrupted approval Submit before syncing.")
                elif pending:
                    if not self.bindings.can_resume_submit(project_id):
                        blockers.append("The interrupted approval move cannot be verified. Retain both public locations for review.")
                else:
                    self.bindings.require_clear_closed(project_id)
            except (OSError, ValueError) as exc:
                blockers.append(str(exc))
        paths = self._resolve_paths(workspace, year, blockers, state=state,
                                    check_open=operation_type != "pull", check_closed=operation_type != "sync")
        if paths:
            required_year = paths.open_year_path if operation_type == "sync" else paths.closed_year_path
            for directory in (required_year.parent, required_year):
                if not windows_io_path(directory).is_dir():
                    blockers.append(f"Required public directory is missing or not a folder: {directory}. Check or create it manually.")
        items = tuple()
        return self._final_preview(
            PublicFolderWorkflowPreview(
                project_id=project_id,
                operation_type=operation_type,
                status="blocked" if blockers else "current",
                local_official_folder_path=workspace.official_folder_path if workspace else None,
                public_root=paths.public_root if paths else self._public_root,
                public_root_class=paths.public_root_class if paths else None,
                public_folder_year=year.year,
                year_source=year.source,
                year_evidence=year.evidence,
                public_open_path=paths.public_open_path if paths else None,
                public_closed_path=paths.public_closed_path if paths else None,
                target_path=None,
                items=items,
                blockers=tuple(blockers),
                warnings=year.warnings,
                conflicts=tuple(),
                required_confirmations=tuple(),
                counts=_counts(items),
                preview_hash="",
                next_action="none",
                auto_sync_enabled=state.auto_sync_enabled,
                sync_locked=state.sync_locked,
                binding_context=self.bindings.preview(project_id)["expected_context"],
            )
        )

    def _confirmed_submit_materials(self, folder_check: OfficialFolderCheckPreview, local_root: Path,
                                    public_files: dict[str, str]) -> tuple[tuple[str, str], ...]:
        confirmed = []
        for local_file in getattr(folder_check, "confirmed_submission_files", ()):
            require_safe_output_path(local_file)
            relative = local_file.relative_to(local_root).as_posix()
            public_digest = public_files.get(relative)
            if public_digest is None:
                raise ValueError(f"Required Submitted Material is missing from Public Open: {relative}.")
            if self._gateway.fingerprint(local_file) != public_digest:
                raise ValueError(f"Required Submitted Material differs from its confirmed local file: {relative}.")
            confirmed.append((relative, public_digest))
        return tuple(sorted(confirmed))

    def _submit_material_items(
        self,
        workspace: OfficialWorkspaceRecord,
        public_open_path: Path,
        files: dict[str, str],
        selected: tuple[str, ...],
        confirmed_paths: set[str],
    ) -> tuple[tuple[PublicSubmitMaterialCandidate, ...], tuple[PublicFolderWorkflowItem, ...]]:
        candidates = []
        items = []
        for name, digest in sorted(files.items()):
            if name in confirmed_paths:
                continue
            relative = Path(name)
            public_file = public_open_path / relative
            record = self._repository.get_file(workspace.project_id, relative)
            if record is not None and not _same_path(record.public_path, public_file):
                record = None
            label, ordinary, unnumbered = self._gateway.inspect_submit_material(
                public_file, relative, digest, workspace.dl_number,
            )
            if label:
                candidates.append(PublicSubmitMaterialCandidate(relative, label))
                if name in selected:
                    items.append(PublicFolderWorkflowItem(
                        "file", relative, None, public_file, "skip", "ready",
                        f"Selected {label} is included in this submission.", public_fingerprint=digest,
                    ))
                else:
                    items.append(PublicFolderWorkflowItem(
                        "file", relative, None, public_file, "conflict", "conflict",
                        f"Confirm this {label} for this submission or remove it from Public Open.",
                        public_fingerprint=digest,
                    ))
            elif (ordinary and unnumbered and record is not None
                  and record.local_fingerprint == record.public_fingerprint == digest
                  and self._matches_workspace_template(workspace, public_open_path, relative, digest)):
                items.append(PublicFolderWorkflowItem(
                    "file", relative, None, public_file, "skip", "ready",
                    "Verified project folder template is included with the directory.", public_fingerprint=digest,
                ))
            elif ordinary or record is None:
                message = ("The ordinary form cannot be verified for this project. Check the required material."
                           if ordinary else "Public Open file is not managed by ConnLab; remove or sync through ConnLab before Submit.")
                items.append(PublicFolderWorkflowItem(
                    "file", relative, None, public_file, "conflict", "conflict", message,
                    public_fingerprint=digest,
                ))
        return tuple(candidates), tuple(items)

    def _matches_workspace_template(
        self, workspace: OfficialWorkspaceRecord, public_open_path: Path, relative: Path, digest: str,
    ) -> bool:
        source = workspace.template_source_path
        if (workspace.creation_kind != "template" or source is None or not source.is_absolute()
                or ".." in source.parts or relative.parent != Path(".")
                or not any(matches_generation_template(relative, kind) for kind in ("test_record", "fee_evaluation"))):
            return False
        template_file = source / relative
        try:
            require_safe_output_path(template_file)
            # Adopted legacy folders may point back to their own business directory.
            if (workspace_locations_overlap(source, workspace.local_workspace_path)
                    or workspace_locations_overlap(source, public_open_path)):
                return False
            return windows_io_path(template_file).is_file() and self._gateway.fingerprint(template_file) == digest
        except (OSError, ValueError, RuntimeError):
            return False

    def _validate_execute_preview(
        self,
        preview: PublicFolderWorkflowPreview,
        command: PublicFolderWorkflowExecuteCommand,
    ) -> None:
        if not command.confirmed:
            raise PublicFolderWorkflowBlockedError("Operator confirmation is required.")
        if preview.blockers:
            raise PublicFolderWorkflowBlockedError(preview.blockers[0])
        if preview.preview_hash != command.preview_hash:
            raise PublicFolderWorkflowConflictError("Public folder preview is stale.")
        if (preview.operation_type != "sync" and preview.conflicts) or preview.status == "conflict":
            detail = preview.conflicts[0] if preview.conflicts else "Resolve public folder conflicts."
            raise PublicFolderWorkflowConflictError(detail)
        if "confirm_existing_public_folder" in preview.required_confirmations and not command.confirm_existing_public_folder:
            raise PublicFolderWorkflowBlockedError("Confirm the existing public project folder before syncing.")
        if any(item.action == "add" and item.kind == "directory" for item in preview.items):
            if not command.confirm_directory_creation:
                raise PublicFolderWorkflowBlockedError("Directory creation confirmation is required.")

    def _save_operation(
        self,
        operation_id: str,
        preview: PublicFolderWorkflowPreview,
        status: str,
        operator: str | None,
        errors: list[str],
        *,
        outcomes: tuple[PublicFolderWorkflowItem, ...] | None = None,
    ) -> None:
        now = _now()
        self._repository.save_operation(
            PublicFolderWorkflowOperationRecord(
                operation_id=operation_id,
                project_id=preview.project_id,
                operation_type=preview.operation_type,
                status=status,
                preview_hash=preview.preview_hash,
                requested_at=now,
                started_at=now,
                completed_at=now,
                operator=operator,
                public_root=preview.public_root,
                public_root_class=preview.public_root_class,
                public_folder_year=preview.public_folder_year,
                year_source=preview.year_source,
                local_official_folder_path=preview.local_official_folder_path,
                public_open_path=preview.public_open_path,
                public_closed_path=preview.public_closed_path,
                target_path=preview.target_path,
                counts=_sync_outcome_counts(outcomes) if outcomes is not None else dict(preview.counts),
                blockers=preview.blockers,
                warnings=preview.warnings,
                conflicts=tuple(preview.conflicts) + tuple(errors),
                snapshot_json=json.dumps(_preview_snapshot(preview), sort_keys=True),
                metadata_json=json.dumps({"result_items": [_result_item_snapshot(item) for item in outcomes]}, sort_keys=True) if outcomes is not None else None,
            )
        )

    def _final_preview(self, preview: PublicFolderWorkflowPreview) -> PublicFolderWorkflowPreview:
        items = tuple(sorted(preview.items, key=lambda item: (item.kind, item.relative_path.as_posix(), item.action)))
        counts = _counts(items)
        conflicts = tuple(item.message for item in items if item.status == "conflict")
        if preview.blockers:
            status = "blocked"
            next_action = "none"
        elif conflicts and preview.operation_type == "sync" and any(
            item.kind == "file" and (item.action in {"add", "reconcile"} or _sync_file_is_replaceable(item))
            for item in items
        ):
            status = "partial"
            next_action = "sync"
        elif conflicts:
            status = "conflict"
            next_action = "none"
        elif any(action in counts and counts[action] for action in ("add", "update", "reconcile", "move", "copy_to_history")):
            status = "ready"
            next_action = preview.operation_type
        else:
            status = "current"
            next_action = "none"
        normalized = replace(
            preview,
            status=status,
            items=items,
            conflicts=conflicts,
            counts=counts,
            next_action=next_action,
            preview_hash="",
        )
        return replace(normalized, preview_hash=_preview_hash(normalized))

    def _resolve_year(self, project_id: str) -> PublicFolderYearResolution:
        try:
            return self._year_resolver.resolve(project_id)
        except LookupError as exc:
            raise PublicFolderWorkflowNotFoundError(str(exc)) from exc

    def _resolve_paths(
        self,
        workspace: OfficialWorkspaceRecord | None,
        year: PublicFolderYearResolution,
        blockers: list[str],
        *,
        state: PublicFolderWorkflowState,
        check_open: bool,
        check_closed: bool,
        browse_location: str | None = None,
    ) -> PublicFolderPaths | None:
        if workspace is None:
            return None
        try:
            paths = self._path_resolver.resolve(
                public_root=self._public_root,
                year=year.year,
                project_folder_name=workspace.official_folder_path.name,
                check_open=check_open,
                check_closed=check_closed,
            )
            if not state.binding_json and not state.sync_locked:
                if check_open:
                    reviewed = self.bindings.preview(workspace.project_id)
                    if reviewed["blockers"]:
                        blockers.extend(reviewed["blockers"])
                    elif (not reviewed["can_create"] and (len(reviewed["candidates"]) != 1
                            or reviewed["candidates"][0]["path"] != str(paths.public_open_path))):
                        blockers.append("Choose and confirm the existing public project folder before syncing.")
                return paths
            return self.bindings.verified(workspace.project_id, paths, browse_location=browse_location)
        except (PublicFolderPathError, ValueError, OSError) as exc:
            blockers.append(public_path_error(exc))
            if not check_open and not check_closed and "paths" in locals():
                return paths
            return None

    def _workspace_available(self, workspace):
        if workspace is None or not windows_io_path(workspace.official_folder_path).is_dir():
            return False
        try:
            self._validate_workspace(workspace)
            return True
        except (ValueError, OSError):
            return False

    def _require_project(self, project_id: str) -> Project:
        project = self._projects.get(project_id)
        if project is None:
            raise PublicFolderWorkflowNotFoundError(f"Project not found: {project_id}")
        return project


def _folder_check_blockers(preview: OfficialFolderCheckPreview) -> tuple[str, ...]:
    if preview.status in {"blocked", "conflict"}:
        return preview.blockers or ("Project Folder check must be resolved before Submit.",)
    if preview.status == "missing":
        missing = tuple(f"{item.label}: {item.message}" for item in (*preview.required_folders, *preview.required_files)
                        if item.status == "missing")
        return missing or ("Complete required Project Folder items before Submit.",)
    return tuple()


def _require_public_directory(path: Path) -> None:
    if not windows_io_path(path).is_dir():
        raise RuntimeError(_missing_public_directory_message(path))


def _missing_public_directory_message(path: Path) -> str:
    return f"Required public directory is missing or not a folder: {path}. Check or create it manually."


def _directory_identity(path: Path) -> tuple[int, int]:
    info = windows_io_path(path).stat(follow_symlinks=False)
    if (not info.st_ino or not stat.S_ISDIR(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise PublicFolderWorkflowConflictError("Cannot verify the public project folder identity; preview again.")
    return (info.st_dev, info.st_ino)


def _directory_item(relative: Path, public_path: Path) -> PublicFolderWorkflowItem:
    native = windows_io_path(public_path)
    if not native.exists():
        return PublicFolderWorkflowItem("directory", relative, None, public_path, "add", "ready", "Directory will be created.")
    if native.is_dir():
        return PublicFolderWorkflowItem("directory", relative, None, public_path, "skip", "current", "Directory already exists.")
    return PublicFolderWorkflowItem("directory", relative, None, public_path, "conflict", "conflict", "Public Open path is a file, expected directory.")


def _safe_child(root: Path | None, candidate: Path) -> bool:
    if root is None:
        return False
    try:
        relative = candidate.relative_to(root)
        if ".." in relative.parts:
            return False
        resolved = ordinary_io_path(windows_io_path(candidate).resolve())
        resolved.relative_to(ordinary_io_path(windows_io_path(root).resolve()))
        current = root
        for part in relative.parts:
            current = current / part
            try:
                info = windows_io_path(current).lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
                return False
        return True
    except (ValueError, OSError, RuntimeError):
        return False


def _same_path(first: Path, second: Path) -> bool:
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def _file_item(
    relative: Path,
    local_path: Path,
    public_path: Path,
    action: str,
    status: str,
    message: str,
) -> PublicFolderWorkflowItem:
    return PublicFolderWorkflowItem("file", relative, local_path, public_path, action, status, message)


def _is_local_sync_history(relative: Path) -> bool:
    return bool(relative.parts and relative.parts[0].casefold() == "history")


def _sync_file_is_replaceable(item: PublicFolderWorkflowItem) -> bool:
    return (
        item.kind == "file"
        and bool(item.local_fingerprint and item.public_fingerprint)
        and (item.action == "update" or item.reason == "content_differs")
    )


def _sync_display_stat(path: Path) -> os.stat_result | None:
    try:
        info = windows_io_path(path).lstat()
    except OSError:
        return None
    if (not info.st_ino or not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        return None
    return info


def _stable_sync_display_stat(path: Path, before: os.stat_result | None) -> os.stat_result | None:
    if before is None:
        return None
    after = _sync_display_stat(path)
    if (after is None or not os.path.samestat(before, after)
            or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) !=
               (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
        return None
    return after


def _sync_modified_at(info: os.stat_result | None) -> str | None:
    if info is None:
        return None
    try:
        return datetime.fromtimestamp(info.st_mtime, tz=UTC).isoformat()
    except (OSError, OverflowError, ValueError):
        return None


def _sync_error_detail(exc: Exception) -> str:
    # A gateway can attach an OS error while keeping recovery instructions in the main message.
    cause = exc.__cause__
    return public_path_error(cause if isinstance(cause, OSError) else exc)


def _sync_change_kind(item: PublicFolderWorkflowItem, previous: PublicFolderWorkflowFileRecord | None) -> SyncChangeKind:
    if previous is None or item.public_path is None or not _same_path(previous.public_path, item.public_path):
        return "unknown"
    shared = previous.public_fingerprint
    if shared != previous.local_fingerprint or len(shared) != 64 or any(c not in "0123456789abcdef" for c in shared):
        return "unknown"
    if item.public_fingerprint == shared:
        return "local_only"
    if item.local_fingerprint == shared:
        return "public_only"
    return "both_changed"


def _sync_file_item(
    relative: Path,
    local_path: Path,
    public_path: Path,
    previous: PublicFolderWorkflowFileRecord | None,
    local_fingerprint: str,
    public_fingerprint: str | None,
) -> PublicFolderWorkflowItem:
    if public_fingerprint is None:
        if previous is not None and _same_path(previous.public_path, public_path):
            return replace(_file_item(relative, local_path, public_path, "conflict", "conflict",
                "Previously synced public file is missing. Check the public folder and local sync backups before restoring it."), local_fingerprint=local_fingerprint, reason="public_missing")
        return replace(_file_item(relative, local_path, public_path, "add", "ready", "Will be copied to public Open."), local_fingerprint=local_fingerprint)
    if public_fingerprint == local_fingerprint:
        if (previous is not None and _same_path(previous.public_path, public_path)
                and (previous.public_fingerprint != public_fingerprint or previous.local_fingerprint != local_fingerprint)):
            return replace(_file_item(relative, local_path, public_path, "reconcile", "ready", "Both copies match. Record their current version."), local_fingerprint=local_fingerprint, public_fingerprint=public_fingerprint)
        return replace(_file_item(relative, local_path, public_path, "skip", "current", "Public Open file is current."), local_fingerprint=local_fingerprint, public_fingerprint=public_fingerprint)
    if previous is None or not _same_path(previous.public_path, public_path):
        return replace(_file_item(relative, local_path, public_path, "conflict", "conflict", "Public Open file is not managed by ConnLab."), local_fingerprint=local_fingerprint, public_fingerprint=public_fingerprint, reason="content_differs")
    if public_fingerprint != previous.public_fingerprint:
        return replace(_file_item(relative, local_path, public_path, "conflict", "conflict", "Public Open file changed outside ConnLab."), local_fingerprint=local_fingerprint, public_fingerprint=public_fingerprint, reason="content_differs")
    if previous.local_fingerprint != previous.public_fingerprint or local_fingerprint == previous.local_fingerprint:
        return replace(_file_item(relative, local_path, public_path, "conflict", "conflict", "The last sync does not establish a common file version. Compare both copies."), local_fingerprint=local_fingerprint, public_fingerprint=public_fingerprint, reason="content_differs")
    return replace(_file_item(relative, local_path, public_path, "update", "ready", "Only the local file changed. Confirm to back up and update the public copy."), local_fingerprint=local_fingerprint, public_fingerprint=public_fingerprint)


def _has_extra_public_files(public_folder: Path, planned_files: set[Path]) -> bool:
    native = windows_io_path(public_folder)
    return native.is_dir() and any(
        path.relative_to(native) not in planned_files and path.is_file()
        for path in native.rglob("*")
    )


def _counts(items: tuple[PublicFolderWorkflowItem, ...]) -> dict[str, int]:
    counts = {key: 0 for key in ("add", "update", "skip", "conflict", "move", "copy_to_history")}
    for item in items:
        counts[item.action] = counts.get(item.action, 0) + 1
    return counts


def _sync_outcome_counts(items: tuple[PublicFolderWorkflowItem, ...]) -> dict[str, int]:
    counts = _counts(tuple(item for item in items if item.kind == "file"))
    counts["directory_conflict"] = sum(item.kind == "directory" and item.status == "conflict" for item in items)
    counts["directory_add"] = sum(item.kind == "directory" and item.status == "completed" for item in items)
    return counts


def _result_item_snapshot(item: PublicFolderWorkflowItem) -> dict[str, object]:
    return {"kind": item.kind, "relative_path": item.relative_path.as_posix(), "action": item.action, "status": item.status, "message": item.message}


def _preview_hash(preview: PublicFolderWorkflowPreview) -> str:
    payload = _preview_snapshot(preview)
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _preview_snapshot(preview: PublicFolderWorkflowPreview) -> dict[str, object]:
    return {
        **({"reviewed_reports": preview.reviewed_reports} if preview.reviewed_reports else {}),
        **({"approval_manifest_hash": preview.approval_manifest_hash} if preview.approval_manifest_hash else {}),
        **({"selected_material_paths": list(preview.selected_material_paths)} if preview.selected_material_paths else {}),
        **({"confirmed_submit_materials": dict(preview.confirmed_submit_materials)} if preview.confirmed_submit_materials else {}),
        "project_id": preview.project_id,
        "operation_type": preview.operation_type,
        "public_root": _path(preview.public_root),
        "public_root_class": preview.public_root_class,
        "public_folder_year": preview.public_folder_year,
        "year_source": preview.year_source,
        "local_official_folder_path": _path(preview.local_official_folder_path),
        "public_open_path": _path(preview.public_open_path),
        "public_open_identity": preview.public_open_identity,
        "binding_context": preview.binding_context,
        "public_closed_path": _path(preview.public_closed_path),
        "target_path": _path(preview.target_path),
        "items": [
            {
                "kind": item.kind,
                "relative_path": item.relative_path.as_posix(),
                "local_path": _path(item.local_path),
                "public_path": _path(item.public_path),
                "action": item.action,
                "status": item.status,
                "message": item.message,
                "local_fingerprint": item.local_fingerprint,
                "public_fingerprint": item.public_fingerprint,
            }
            for item in preview.items
        ],
        "blockers": list(preview.blockers),
        "warnings": list(preview.warnings),
        "conflicts": list(preview.conflicts),
        "required_confirmations": list(preview.required_confirmations),
        "auto_sync_enabled": preview.auto_sync_enabled,
        "sync_locked": preview.sync_locked,
    }


def _path(path: Path | None) -> str | None:
    return str(path) if path is not None else None


def _required_local_path(item: PublicFolderWorkflowItem) -> Path:
    if item.local_path is None:
        raise PublicFolderWorkflowBlockedError("Preview item is missing a local path.")
    return item.local_path


def _required_public_path(item: PublicFolderWorkflowItem) -> Path:
    if item.public_path is None:
        raise PublicFolderWorkflowBlockedError("Preview item is missing a public path.")
    return item.public_path


def _now() -> str:
    return datetime.now(UTC).isoformat()
