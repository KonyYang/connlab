"""Public folder workflow API routes for Sync, Submit, and Pull."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictBool, StrictStr
from backend.api.project_folder_write_guard import require_project_folder_write_slot

from backend.api.dependencies import get_public_folder_conflict_service, get_public_folder_context_service, get_public_folder_workflow_service
from backend.infrastructure.files.sync_conflict_inspection import open_sync_conflict_target
from backend.shared.operation_diagnostics import attach_failure, context_payload, emit, operation
from backend.application.public_folder_workflow_service import (
    PublicFolderAutoSyncCommand,
    PublicFolderWorkflowBlockedError,
    PublicFolderWorkflowConflictError,
    PublicFolderWorkflowContext,
    PublicFolderWorkflowError,
    PublicFolderWorkflowExecuteCommand,
    PublicFolderWorkflowItem,
    PublicFolderWorkflowNotFoundError,
    PublicFolderWorkflowPreview,
    PublicFolderWorkflowResult,
    PublicFolderWorkflowService,
    PublicFolderWorkflowState,
    SyncChangeKind,
)


router = APIRouter(
    prefix="/api/projects/{project_id}/public-folder-workflow",
    tags=["public-folder-workflow"],
)


class PublicFolderWorkflowItemResponse(BaseModel):
    """Response DTO for one preview item."""

    kind: str
    relative_path: str
    local_path: str | None
    public_path: str | None
    action: str
    status: str
    message: str
    reason: str | None = None
    restore_token: str | None = None
    local_modified_at: str | None = None
    public_modified_at: str | None = None
    local_size_bytes: int | None = None
    public_size_bytes: int | None = None
    change_kind: SyncChangeKind | None = None


class PublicSubmitMaterialCandidateResponse(BaseModel):
    relative_path: str
    label: str


class PublicFolderWorkflowPreviewResponse(BaseModel):
    """Response DTO for public folder workflow previews."""

    project_id: str
    operation_type: str
    status: str
    local_official_folder_path: str | None
    public_root: str | None
    public_root_class: str | None
    public_folder_year: int | None
    year_source: str | None
    year_evidence: str | None
    public_open_path: str | None
    public_closed_path: str | None
    target_path: str | None
    items: list[PublicFolderWorkflowItemResponse]
    blockers: list[str]
    warnings: list[str]
    conflicts: list[str]
    required_confirmations: list[str]
    counts: dict[str, int]
    preview_hash: str
    next_action: str
    auto_sync_enabled: bool
    sync_locked: bool
    material_candidates: list[PublicSubmitMaterialCandidateResponse] = Field(default_factory=list)
    selected_material_paths: list[str] = Field(default_factory=list)


class PublicFolderWorkflowContextResponse(BaseModel):
    """Response DTO for public folder workflow context."""

    project_id: str
    auto_sync_enabled: bool
    sync_locked: bool
    submitted_at: str | None
    public_root: str | None
    public_root_class: str | None
    public_folder_year: int | None
    year_source: str | None
    year_evidence: str | None
    local_official_folder_path: str | None
    public_open_path: str | None
    public_closed_path: str | None
    blockers: list[str]
    warnings: list[str]
    local_official_folder_available: bool = False
    public_open_folder_available: bool = False
    public_closed_folder_available: bool = False
    closed_archive_status: Literal["found", "missing", "blocked"] = "blocked"
    submit_resume_available: bool = False


class PublicSubmitMaterialSelection(BaseModel):
    selected_material_paths: list[StrictStr] = Field(default_factory=list, max_length=128)


class PublicFolderWorkflowExecuteRequest(PublicSubmitMaterialSelection):
    """Request DTO for explicit execute operations."""

    preview_hash: str
    confirmed: bool
    confirm_directory_creation: bool = False
    confirm_existing_public_folder: bool = False
    confirm_updates: StrictBool = False
    replace_paths: list[StrictStr] = Field(default_factory=list)
    operator: str | None = None


class ClosedArchiveRecoveryRequest(BaseModel):
    preview_hash: str = Field(min_length=1)
    confirmed: StrictBool


class PublicFolderAutoSyncRequest(BaseModel):
    """Request DTO for persisted auto-sync preference."""

    auto_sync_enabled: bool


class PublicFolderBindingRequest(BaseModel):
    expected_context: str
    candidate_id: str


@router.get("/binding/preview")
def preview_public_folder_binding(project_id: str, service=Depends(get_public_folder_workflow_service)):
    try:
        return service.binding_preview(project_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/binding/confirm", dependencies=[Depends(require_project_folder_write_slot)])
def confirm_public_folder_binding(project_id: str, request: PublicFolderBindingRequest,
                                  service=Depends(get_public_folder_workflow_service)):
    try:
        return service.confirm_binding(project_id, request.expected_context, request.candidate_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(409, str(exc)) from exc


class PublicFolderWorkflowStateResponse(BaseModel):
    """Response DTO for persisted workflow state."""

    project_id: str
    auto_sync_enabled: bool
    sync_locked: bool
    submitted_at: str | None
    submit_operation_id: str | None
    last_sync_operation_id: str | None
    last_pull_operation_id: str | None
    created_at: str | None
    updated_at: str | None


class PublicFolderWorkflowResultResponse(BaseModel):
    """Response DTO for execute results."""

    project_id: str
    operation_id: str
    operation_type: str
    status: str
    counts: dict[str, int]
    errors: list[str]
    preview: PublicFolderWorkflowPreviewResponse
    items: list[PublicFolderWorkflowItemResponse] = Field(default_factory=list)


@router.get("/context", response_model=PublicFolderWorkflowContextResponse)
def get_public_folder_workflow_context(
    project_id: str,
    service: PublicFolderWorkflowService = Depends(get_public_folder_context_service),
) -> PublicFolderWorkflowContextResponse:
    """Return public folder workflow context."""
    try:
        return _context_response(service.context(project_id))
    except PublicFolderWorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PublicFolderWorkflowError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/auto-sync", response_model=PublicFolderWorkflowStateResponse)
def set_public_folder_auto_sync(
    project_id: str,
    request: PublicFolderAutoSyncRequest,
    service: PublicFolderWorkflowService = Depends(get_public_folder_workflow_service),
) -> PublicFolderWorkflowStateResponse:
    """Persist the backend-owned auto-sync preference."""
    try:
        return _state_response(
            service.set_auto_sync(
                project_id,
                PublicFolderAutoSyncCommand(auto_sync_enabled=request.auto_sync_enabled),
            )
        )
    except PublicFolderWorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/sync/preview", response_model=PublicFolderWorkflowPreviewResponse)
def preview_sync(
    project_id: str,
    service: PublicFolderWorkflowService = Depends(get_public_folder_workflow_service),
) -> PublicFolderWorkflowPreviewResponse:
    """Return a read-only Sync preview."""
    return _preview_route(lambda: service.preview_sync(project_id))


@router.post("/sync/execute", response_model=PublicFolderWorkflowResultResponse, dependencies=[Depends(require_project_folder_write_slot)])
def execute_sync(
    project_id: str,
    request: PublicFolderWorkflowExecuteRequest,
    service: PublicFolderWorkflowService = Depends(get_public_folder_workflow_service),
) -> PublicFolderWorkflowResultResponse:
    """Execute Sync after explicit confirmation and preview-hash validation."""
    return _result_route(lambda: service.execute_sync(project_id, _execute_command(request)))


@router.post("/sync/open-backups")
def open_backups(
    project_id: str,
    service: PublicFolderWorkflowService = Depends(get_public_folder_workflow_service),
):
    """Open the registered project's local backup directory."""
    try:
        open_sync_conflict_target(service.sync_backup_folder(project_id), "public_parent")
        return {"message": "Opened local sync backups."}
    except PublicFolderWorkflowNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from exc


class MissingFileSelection(BaseModel):
    relative_path: str = Field(min_length=1)
    restore_token: str = Field(pattern="^[0-9a-f]{64}$")


class RestoreMissingRequest(BaseModel):
    items: list[MissingFileSelection] = Field(min_length=1)


class RestoreItemResponse(BaseModel):
    relative_path: str
    status: Literal["current", "restored", "changed", "blocked"]
    message: str
    item: PublicFolderWorkflowItemResponse | None = None


class RestoreMissingResponse(BaseModel):
    items: list[RestoreItemResponse]

    @classmethod
    def from_outcomes(cls, outcomes):
        return cls(items=[
            RestoreItemResponse(relative_path=i.relative_path.as_posix(), status=i.status, message=i.message,
                                item=_item_response(i.item) if i.item else None) for i in outcomes])


class RecheckConflictsRequest(BaseModel):
    relative_paths: list[str] = Field(min_length=1)


class InspectConflictRequest(BaseModel):
    relative_path: str = Field(min_length=1)
    location: Literal["public_parent", "local_file", "public_file"]


@router.post("/sync/restore-missing", response_model=RestoreMissingResponse,
             dependencies=[Depends(require_project_folder_write_slot)])
def restore_missing(project_id: str, request: RestoreMissingRequest,
                    service: PublicFolderWorkflowService = Depends(get_public_folder_conflict_service)):
    try:
        outcomes = service.restore_missing(project_id, [(i.relative_path, i.restore_token) for i in request.items])
        return RestoreMissingResponse.from_outcomes(outcomes)
    except PublicFolderWorkflowNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/sync/recheck-conflicts", response_model=RestoreMissingResponse)
def recheck_conflicts(project_id: str, request: RecheckConflictsRequest,
                      service: PublicFolderWorkflowService = Depends(get_public_folder_conflict_service)):
    try:
        return RestoreMissingResponse.from_outcomes(service.recheck_conflicts(project_id, request.relative_paths))
    except PublicFolderWorkflowNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/sync/inspect-conflict")
def inspect_conflict(project_id: str, request: InspectConflictRequest,
                     service: PublicFolderWorkflowService = Depends(get_public_folder_conflict_service)):
    try:
        path = service.inspect_conflict(project_id, request.relative_path, request.location)
        return {"message": open_sync_conflict_target(path, request.location)}
    except PublicFolderWorkflowNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/closed/preview")
def preview_closed_archive(project_id: str, service=Depends(get_public_folder_conflict_service)):
    try:
        return service.closed_archive_preview(project_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/closed/recover", dependencies=[Depends(require_project_folder_write_slot)])
def recover_closed_archive(project_id: str, request: ClosedArchiveRecoveryRequest,
                           service=Depends(get_public_folder_conflict_service)):
    try:
        return service.recover_closed_archive(project_id, request.preview_hash, request.confirmed)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/submit/preview", response_model=PublicFolderWorkflowPreviewResponse)
def preview_submit(
    project_id: str,
    request: PublicSubmitMaterialSelection | None = None,
    service: PublicFolderWorkflowService = Depends(get_public_folder_workflow_service),
) -> PublicFolderWorkflowPreviewResponse:
    """Return a read-only Submit preview."""
    selected = tuple(request.selected_material_paths) if request is not None else ()
    return _preview_route(lambda: _diagnose_submit("public_submit_preview", project_id, lambda:
        service.preview_submit(project_id, selected) if selected else service.preview_submit(project_id)))


@router.post("/submit/execute", response_model=PublicFolderWorkflowResultResponse, dependencies=[Depends(require_project_folder_write_slot)])
def execute_submit(
    project_id: str,
    request: PublicFolderWorkflowExecuteRequest,
    service: PublicFolderWorkflowService = Depends(get_public_folder_workflow_service),
) -> PublicFolderWorkflowResultResponse:
    """Execute Submit and persist backend sync lock."""
    return _result_route(lambda: _diagnose_submit("public_submit_execute", project_id, lambda:
        service.execute_submit(project_id, _execute_command(request))))


def _diagnose_submit(name, project_id, callback):
    with operation(name, project_id=project_id) as diagnostic:
        try:
            result = callback()
        except Exception as exc:
            # Operator errors can name real files. Export only bounded stage and cause codes.
            attach_failure(exc, {**context_payload(), "exceptions": [{"type": type(exc).__name__}]})
            raise
        if result.status in {"blocked", "conflict", "failed"}:
            diagnostic["failed"] = True
            emit("public_submit_result", status=result.status)
        return result


@router.post("/pull/preview", response_model=PublicFolderWorkflowPreviewResponse)
def preview_pull(
    project_id: str,
    service: PublicFolderWorkflowService = Depends(get_public_folder_workflow_service),
) -> PublicFolderWorkflowPreviewResponse:
    """Return a read-only Pull preview."""
    return _preview_route(lambda: service.preview_pull(project_id))


@router.post("/pull/execute", response_model=PublicFolderWorkflowResultResponse, dependencies=[Depends(require_project_folder_write_slot)])
def execute_pull(
    project_id: str,
    request: PublicFolderWorkflowExecuteRequest,
    service: PublicFolderWorkflowService = Depends(get_public_folder_workflow_service),
) -> PublicFolderWorkflowResultResponse:
    """Execute Pull to a local history folder."""
    return _result_route(lambda: service.execute_pull(project_id, _execute_command(request)))


def _preview_route(callback) -> PublicFolderWorkflowPreviewResponse:
    try:
        return _preview_response(callback())
    except PublicFolderWorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PublicFolderWorkflowError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _result_route(callback) -> PublicFolderWorkflowResultResponse:
    try:
        return _result_response(callback())
    except PublicFolderWorkflowNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (PublicFolderWorkflowBlockedError, PublicFolderWorkflowConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PublicFolderWorkflowError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _execute_command(request: PublicFolderWorkflowExecuteRequest) -> PublicFolderWorkflowExecuteCommand:
    return PublicFolderWorkflowExecuteCommand(
        preview_hash=request.preview_hash,
        confirmed=request.confirmed,
        confirm_directory_creation=request.confirm_directory_creation,
        confirm_existing_public_folder=request.confirm_existing_public_folder,
        confirm_updates=request.confirm_updates,
        replace_paths=tuple(request.replace_paths),
        selected_material_paths=tuple(request.selected_material_paths),
        operator=request.operator,
    )


def _context_response(context: PublicFolderWorkflowContext) -> PublicFolderWorkflowContextResponse:
    return PublicFolderWorkflowContextResponse(
        project_id=context.project_id,
        auto_sync_enabled=context.auto_sync_enabled,
        sync_locked=context.sync_locked,
        submitted_at=context.submitted_at,
        public_root=_path(context.public_root),
        public_root_class=context.public_root_class,
        public_folder_year=context.public_folder_year,
        year_source=context.year_source,
        year_evidence=context.year_evidence,
        local_official_folder_path=_path(context.local_official_folder_path),
        public_open_path=_path(context.public_open_path),
        public_closed_path=_path(context.public_closed_path),
        blockers=list(context.blockers),
        warnings=list(context.warnings),
        local_official_folder_available=context.local_official_folder_available,
        public_open_folder_available=context.public_open_folder_available,
        public_closed_folder_available=context.public_closed_folder_available,
        closed_archive_status=context.closed_archive_status,
        submit_resume_available=context.submit_resume_available,
    )


def _state_response(state: PublicFolderWorkflowState) -> PublicFolderWorkflowStateResponse:
    return PublicFolderWorkflowStateResponse(
        project_id=state.project_id,
        auto_sync_enabled=state.auto_sync_enabled,
        sync_locked=state.sync_locked,
        submitted_at=state.submitted_at,
        submit_operation_id=state.submit_operation_id,
        last_sync_operation_id=state.last_sync_operation_id,
        last_pull_operation_id=state.last_pull_operation_id,
        created_at=state.created_at,
        updated_at=state.updated_at,
    )


def _result_response(result: PublicFolderWorkflowResult) -> PublicFolderWorkflowResultResponse:
    return PublicFolderWorkflowResultResponse(
        project_id=result.project_id,
        operation_id=result.operation_id,
        operation_type=result.operation_type,
        status=result.status,
        counts=dict(result.counts),
        errors=list(result.errors),
        preview=_preview_response(result.preview),
        items=[_item_response(item) for item in result.items],
    )


def _preview_response(preview: PublicFolderWorkflowPreview) -> PublicFolderWorkflowPreviewResponse:
    return PublicFolderWorkflowPreviewResponse(
        project_id=preview.project_id,
        operation_type=preview.operation_type,
        status=preview.status,
        local_official_folder_path=_path(preview.local_official_folder_path),
        public_root=_path(preview.public_root),
        public_root_class=preview.public_root_class,
        public_folder_year=preview.public_folder_year,
        year_source=preview.year_source,
        year_evidence=preview.year_evidence,
        public_open_path=_path(preview.public_open_path),
        public_closed_path=_path(preview.public_closed_path),
        target_path=_path(preview.target_path),
        items=[_item_response(item) for item in preview.items],
        blockers=list(preview.blockers),
        warnings=list(preview.warnings),
        conflicts=list(preview.conflicts),
        required_confirmations=list(preview.required_confirmations),
        counts=dict(preview.counts),
        preview_hash=preview.preview_hash,
        next_action=preview.next_action,
        auto_sync_enabled=preview.auto_sync_enabled,
        sync_locked=preview.sync_locked,
        material_candidates=[PublicSubmitMaterialCandidateResponse(relative_path=item.relative_path.as_posix(), label=item.label)
                             for item in preview.material_candidates],
        selected_material_paths=list(preview.selected_material_paths),
    )


def _item_response(item: PublicFolderWorkflowItem) -> PublicFolderWorkflowItemResponse:
    return PublicFolderWorkflowItemResponse(
        kind=item.kind,
        relative_path=item.relative_path.as_posix(),
        local_path=_path(item.local_path),
        public_path=_path(item.public_path),
        action=item.action,
        status=item.status,
        message=item.message,
        reason=item.reason,
        restore_token=item.restore_token,
        local_modified_at=item.local_modified_at,
        public_modified_at=item.public_modified_at,
        local_size_bytes=item.local_size_bytes,
        public_size_bytes=item.public_size_bytes,
        change_kind=item.change_kind,
    )


def _path(path: Path | None) -> str | None:
    return str(path) if path is not None else None
