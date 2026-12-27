"""Project API routes."""

from __future__ import annotations

from datetime import date
from uuid import UUID
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from backend.domain.group_management import InconsistentManagementHistory
from backend.api.routes_local_identity import COOKIE_PATH, _cookie_name, _local_request, get_identity_service
from backend.api.dependencies import (
    get_settings,
    get_project_lifecycle_management_service,
    get_project_lifecycle_state_service,
    get_project_registry_summary_service,
    get_group_completion_service,
    get_project_service,
)
from backend.application.project_lifecycle_management_service import (
    ProjectLifecycleManagementError,
    ProjectLifecycleManagementNotFoundError,
    ProjectLifecycleManagementService,
    ProjectStopCommand,
    ProjectStopResult,
    TemporaryProjectDeletePreview,
    TemporaryProjectDeleteResult,
)
from backend.application.project_lifecycle_state_service import (
    ActivateProjectLifecycleCommand,
    CloseAdministrativeProjectCommand,
    CloseCompletedProjectCommand,
    CloseProjectLifecycleCommand,
    ProjectLifecycleStateError,
    ProjectLifecycleStateNotFoundError,
    ProjectLifecycleStateService,
    ProjectLifecycleView,
    ResumeProjectLifecycleCommand,
    StopProjectLifecycleCommand,
)
from backend.application.project_registry_summary_service import (
    ProjectRegistryRow,
    ProjectRegistrySummaryService,
)
from backend.application.project_service import (
    CreateProjectCommand,
    CreateTemporaryProjectCommand,
    ProjectNotFoundError,
    ProjectService,
)
from backend.domain import Project


router = APIRouter(prefix="/api/projects", tags=["projects"])


class RetestStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_id: str = Field(min_length=1, max_length=256)
    step_token: str = Field(min_length=1, max_length=256)
    retest_id: UUID | None = None


class ManagementCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal["hold", "resume", "stop", "reopen", "request", "complete", "cancel", "resolve"]
    request_id: UUID
    matrix_id: str = Field(min_length=1, max_length=256)
    group_id: str = Field(min_length=1, max_length=256)
    scope: str = Field(pattern=r"^[0-9a-f]{64}$")
    revision: int = Field(ge=0, strict=True)
    reason: str = Field(default="", max_length=1000)
    detail: str = Field(default="", max_length=1000)
    confirmed: bool = Field(default=False, strict=True)
    occurred_at: AwareDatetime | None = None
    steps: list[RetestStep] = Field(default_factory=list)


# Keep the identity cookie scoped to its existing path. Include this router
# through the same project mutation guard as all other project commands.
management_router = APIRouter(prefix=COOKIE_PATH + "/projects", tags=["projects"])


@management_router.post("/{project_id}/group-management", response_model=dict[str, Any])
def manage_group(request: Request, project_id: str, command: ManagementCommand,
                 service=Depends(get_group_completion_service), settings=Depends(get_settings)):
    from backend.application.group_management import change
    from backend.application.report_authoring.worksheet_drafts import WorksheetLocked
    from backend.domain.report_authoring import ReportAuthoringConflict
    from backend.shared.operation_diagnostics import operation, stage, diagnostic_message

    try:
        with operation("group_management_" + command.action, project_id=project_id):
            token = request.cookies.get(_cookie_name(request))
            if token:
                _local_request(request)
                if (request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}"
                        or request.headers.get("x-connlab-identity") != "1"):
                    raise HTTPException(403, "A same-origin local request is required.")
            user = get_identity_service(settings).session(token) if token else None
            view = change(service, project_id, command.model_dump(mode="json", exclude_none=True), user)
            with stage("commit_and_snapshot"):
                snapshots = request.state.finish_project_write(verify_replay=True)
                return dict(view, snapshot_failed=snapshots.get(project_id, False))
    except WorksheetLocked as exc:
        raise HTTPException(423, str(exc)) from exc
    except ReportAuthoringConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except (LookupError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, diagnostic_message(exc, "Check the saved group history before retrying.")) from exc


class GroupCompletionUpdateRequest(BaseModel):
    confirmed_matrix_id: str
    expected_event_id: str | None = None
    completed: bool | None = None
    description: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def require_change(self):
        if "completed" in self.model_fields_set and self.completed is None:
            raise ValueError("Completed must be true or false when provided.")
        if self.completed is None and "description" not in self.model_fields_set:
            raise ValueError("Provide completion or a description to save.")
        return self


@router.get("/{project_id}/group-completion")
def get_group_completion(project_id: str, service=Depends(get_group_completion_service)):
    try:
        result = service.read(project_id)
    except InconsistentManagementHistory as exc:
        raise HTTPException(409, str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail="No confirmed Matrix.")
    return result


@router.put("/{project_id}/group-completion/{group_key}")
def update_group_completion(project_id: str, group_key: str, request: GroupCompletionUpdateRequest,
                            service=Depends(get_group_completion_service)):
    try:
        changes = {"description": request.description} if "description" in request.model_fields_set else {}
        if "expected_event_id" in request.model_fields_set:
            changes["expected_event_id"] = request.expected_event_id
        return service.update(project_id, request.confirmed_matrix_id, group_key, request.completed, **changes)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


class ProjectCreateRequest(BaseModel):
    """Request body for creating a project."""

    project_no: str | None = None
    product_name: str = Field(min_length=1)
    requestor: str = Field(min_length=1)
    business_unit: str | None = None


class TemporaryIntakeSnapshotRequest(BaseModel):
    """Versioned current editor values; provenance never grants project ownership."""
    model_config = ConfigDict(extra='forbid')
    version: Literal[1] = 1
    fields: dict[str, str] = Field(default_factory=dict)
    samples: list[dict[str, str]] = Field(default_factory=list)
    requested_testing_rows: list[dict[str, str]] = Field(default_factory=list)
    project_setup: dict[str, str] = Field(default_factory=dict)
    source_case_id: str | None = None
    selected_form_asset_id: str | None = None


class TemporaryProjectCreateRequest(BaseModel):
    """Request body for creating a temporary planning project."""

    request_summary: str | None = None
    sample_description: str | None = None
    test_item: str | None = None
    requestor: str | None = None
    source_asset_ids: list[str] = Field(default_factory=list)
    notes: str | None = None
    intake_snapshot: TemporaryIntakeSnapshotRequest | None = None


class ProjectResponse(BaseModel):
    """Typed project response returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    project_id: str
    display_project_id: str | None = None
    former_ltr_numbers: list[str] = Field(default_factory=list)
    library_member_id: str | None = None
    project_no: str | None = None
    product_name: str
    requestor: str
    status: str
    business_unit: str | None = None
    created_on: date | None = None
    sample_description: str | None = None
    test_item: str | None = None
    temporary_source_asset_ids: list[str] = Field(default_factory=list)
    temporary_notes: str | None = None
    is_legacy_temporary: bool = False
    registry_state: str = "active"
    registry_revision: int = 0


class TemporaryProjectCreateResponse(BaseModel):
    """Response returned after creating a temporary planning project."""

    project_id: str
    display_project_id: str
    display_project_id_kind: str
    has_registered_ltr: bool
    status: str
    next_route: str


class TemporaryProjectDeletePreviewResponse(BaseModel):
    """Response for safe temporary project deletion preview."""

    project_id: str
    can_delete: bool
    blockers: list[str]
    warnings: list[str]
    recommended_action: str


class TemporaryProjectDeleteResponse(BaseModel):
    """Response returned after deleting a safe temporary project."""

    project_id: str
    deleted: bool
    deleted_temporary_context: bool


class ProjectStopRequest(BaseModel):
    """Request body for stopping a project."""

    reason: str | None = None
    operator: str | None = None


class ProjectStopResponse(BaseModel):
    """Response returned after stopping a project."""

    project_id: str
    previous_status: str
    status: str
    status_label: str
    reason: str
    audit_recorded: bool


class ProjectLifecycleActionRequest(BaseModel):
    """Request body for stop/resume lifecycle actions."""

    reason: str | None = None
    operator: str | None = None


class ProjectLifecycleCloseCompletedRequest(BaseModel):
    """Request body for completed project closure."""

    close_note: str = Field(min_length=1)
    manual_completion_confirmed: bool
    output_summary_acknowledged: bool
    operator: str | None = None


class ProjectLifecycleCloseAdministrativeRequest(BaseModel):
    """Request body for administrative project closure."""

    reason: str = Field(min_length=1)
    operator: str | None = None


class ProjectLifecycleCloseRequest(BaseModel):
    """Request body for unified project closure."""

    reason_category: str = Field(min_length=1)
    note: str = ""
    operator: str | None = None


class ProjectLifecycleResponse(BaseModel):
    """Typed lifecycle state response returned by TASK_337A APIs."""

    project_id: str
    lifecycle_state: str
    registry_state: str = "active"
    closure_type: str | None = None
    close_reason_category: str | None = None
    close_reason_label: str | None = None
    status: str
    status_label: str
    readonly: bool
    allowed_actions: list[str]
    stopped_at: str | None = None
    stopped_reason: str | None = None
    closed_at: str | None = None
    closed_reason: str | None = None
    completion_summary: dict[str, object] | None = None
    warnings: list[str] = Field(default_factory=list)


class ProjectRegistryRowResponse(BaseModel):
    """Typed row returned by the Project registry summary endpoint."""

    project_id: str
    registry_state: str = "active"
    registry_revision: int = 0
    completed_group_count: int | None = None
    total_group_count: int | None = None
    estimated_completion_date: str | None = None
    group_completion_details: list[dict] = Field(default_factory=list)
    test_progress: dict | None = None
    has_confirmed_matrix: bool = False
    ltr_number: str | None = None
    sample_description: str | None = None
    test_item: str | None = None
    requestor: str
    business_unit: str | None = None
    status: str
    progress: int
    notes: str | None = None
    display_project_id: str
    display_project_id_kind: str
    has_registered_ltr: bool
    temporary_project_id: str | None = None
    registered_ltr_number: str | None = None
    temporary_source_asset_ids: list[str] = Field(default_factory=list)


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    request: ProjectCreateRequest,
    service: ProjectService = Depends(get_project_service),
    registry_service: ProjectRegistrySummaryService = Depends(
        get_project_registry_summary_service
    ),
) -> ProjectResponse:
    """Create a project."""
    project = service.create_project(
        CreateProjectCommand(
            project_no=request.project_no,
            product_name=request.product_name,
            requestor=request.requestor,
            business_unit=request.business_unit,
        )
    )
    return _to_response(project, registry_service.get_row(project.project_id, include_progress=False))


@router.post(
    "/temporary",
    response_model=TemporaryProjectCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_temporary_project(
    request: TemporaryProjectCreateRequest,
    service: ProjectService = Depends(get_project_service),
    registry_service: ProjectRegistrySummaryService = Depends(
        get_project_registry_summary_service
    ),
) -> TemporaryProjectCreateResponse:
    """Create an active temporary planning project without registering an LTR."""
    try:
        project = service.create_temporary_project(
            CreateTemporaryProjectCommand(
                request_summary=request.request_summary,
                sample_description=request.sample_description,
                test_item=request.test_item,
                requestor=request.requestor,
                source_asset_ids=tuple(request.source_asset_ids),
                notes=request.notes,
                intake_snapshot=request.intake_snapshot.model_dump() if request.intake_snapshot is not None else None,
            )
        )
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    registry_row = registry_service.get_row(project.project_id, include_progress=False)
    if registry_row is None:
        raise HTTPException(
            status_code=500,
            detail="Temporary project was created but registry identity could not be resolved.",
        )
    return TemporaryProjectCreateResponse(
        project_id=project.project_id,
        display_project_id=registry_row.display_project_id,
        display_project_id_kind=registry_row.display_project_id_kind,
        has_registered_ltr=registry_row.has_registered_ltr,
        status=project.status.value,
        next_route=f"/projects/{project.project_id}",
    )


@router.get("", response_model=list[ProjectResponse])
def list_projects(
    service: ProjectService = Depends(get_project_service),
    registry_service: ProjectRegistrySummaryService = Depends(
        get_project_registry_summary_service
    ),
) -> list[ProjectResponse]:
    """List projects."""
    return [
        _to_response(project, registry_service.get_row(project.project_id, include_progress=False))
        for project in service.list_projects()
    ]


@router.get("/registry", response_model=list[ProjectRegistryRowResponse])
def list_project_registry_rows(
    service: ProjectRegistrySummaryService = Depends(
        get_project_registry_summary_service
    ),
) -> list[ProjectRegistryRowResponse]:
    """List display-ready Project registry rows."""
    return [_to_registry_response(row) for row in service.list_rows()]


@router.get(
    "/{project_id}/delete-preview",
    response_model=TemporaryProjectDeletePreviewResponse,
)
def preview_temporary_project_delete(
    project_id: str,
    service: ProjectLifecycleManagementService = Depends(
        get_project_lifecycle_management_service
    ),
) -> TemporaryProjectDeletePreviewResponse:
    """Preview whether a temporary project can be safely deleted."""
    try:
        preview = service.preview_temporary_delete(project_id)
    except ProjectLifecycleManagementNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _to_delete_preview_response(preview)


@router.delete(
    "/{project_id}/temporary",
    response_model=TemporaryProjectDeleteResponse,
)
def delete_temporary_project(
    project_id: str,
    service: ProjectLifecycleManagementService = Depends(
        get_project_lifecycle_management_service
    ),
) -> TemporaryProjectDeleteResponse:
    """Delete one safe mistaken or duplicate temporary planning project."""
    try:
        result = service.delete_temporary_project(project_id)
    except ProjectLifecycleManagementNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProjectLifecycleManagementError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _to_delete_response(result)


@router.post("/{project_id}/stop", response_model=ProjectStopResponse)
def stop_project(
    project_id: str,
    request: ProjectStopRequest,
    service: ProjectLifecycleManagementService = Depends(
        get_project_lifecycle_management_service
    ),
    lifecycle_service: ProjectLifecycleStateService = Depends(
        get_project_lifecycle_state_service
    ),
) -> ProjectStopResponse:
    """Stop a project while preserving history."""
    try:
        result = service.stop_project(
            ProjectStopCommand(
                project_id=project_id,
                reason=request.reason,
                operator=request.operator,
            )
        )
        if result.audit_recorded:
            lifecycle_service.record_legacy_stop_result(
                project_id=project_id,
                previous_status=result.previous_status,
                reason=result.reason,
                operator=request.operator,
            )
    except ProjectLifecycleManagementNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProjectLifecycleStateError as exc:
        raise _lifecycle_conflict(exc, project_id, lifecycle_service) from exc
    return _to_stop_response(result)


@router.get("/{project_id}/lifecycle", response_model=ProjectLifecycleResponse)
def get_project_lifecycle(
    project_id: str,
    service: ProjectLifecycleStateService = Depends(
        get_project_lifecycle_state_service
    ),
) -> ProjectLifecycleResponse:
    """Return TASK_337A lifecycle overlay state for one project."""
    try:
        view = service.get_lifecycle(project_id)
    except ProjectLifecycleStateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _to_lifecycle_response(view)


@router.post(
    "/{project_id}/lifecycle/stop",
    response_model=ProjectLifecycleResponse,
)
def stop_project_lifecycle(
    project_id: str,
    request: ProjectLifecycleActionRequest,
    service: ProjectLifecycleStateService = Depends(
        get_project_lifecycle_state_service
    ),
) -> ProjectLifecycleResponse:
    """Stop a project through the lifecycle overlay API."""
    try:
        view = service.stop_project(
            StopProjectLifecycleCommand(
                project_id=project_id,
                reason=request.reason,
                operator=request.operator,
            )
        )
    except ProjectLifecycleStateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProjectLifecycleStateError as exc:
        raise _lifecycle_conflict(exc, project_id, service) from exc
    return _to_lifecycle_response(view)


@router.post(
    "/{project_id}/lifecycle/resume",
    response_model=ProjectLifecycleResponse,
)
def resume_project_lifecycle(
    project_id: str,
    request: ProjectLifecycleActionRequest,
    service: ProjectLifecycleStateService = Depends(
        get_project_lifecycle_state_service
    ),
) -> ProjectLifecycleResponse:
    """Resume a stopped project through the lifecycle overlay API."""
    try:
        view = service.resume_project(
            ResumeProjectLifecycleCommand(
                project_id=project_id,
                reason=request.reason,
                operator=request.operator,
            )
        )
    except ProjectLifecycleStateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProjectLifecycleStateError as exc:
        raise _lifecycle_conflict(exc, project_id, service) from exc
    return _to_lifecycle_response(view)


@router.post(
    "/{project_id}/lifecycle/activate",
    response_model=ProjectLifecycleResponse,
)
def activate_project_lifecycle(
    project_id: str,
    request: ProjectLifecycleActionRequest,
    service: ProjectLifecycleStateService = Depends(
        get_project_lifecycle_state_service
    ),
) -> ProjectLifecycleResponse:
    """Activate a stopped or closed project through the lifecycle overlay API."""
    try:
        view = service.activate_project(
            ActivateProjectLifecycleCommand(
                project_id=project_id,
                reason=request.reason or "",
                operator=request.operator,
            )
        )
    except ProjectLifecycleStateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProjectLifecycleStateError as exc:
        raise _lifecycle_conflict(exc, project_id, service) from exc
    return _to_lifecycle_response(view)


@router.post(
    "/{project_id}/lifecycle/close",
    response_model=ProjectLifecycleResponse,
)
def close_project_lifecycle(
    project_id: str,
    request: ProjectLifecycleCloseRequest,
    service: ProjectLifecycleStateService = Depends(
        get_project_lifecycle_state_service
    ),
) -> ProjectLifecycleResponse:
    """Close a project with one business close reason category."""
    try:
        view = service.close_project(
            CloseProjectLifecycleCommand(
                project_id=project_id,
                reason_category=request.reason_category,
                note=request.note,
                operator=request.operator,
            )
        )
    except ProjectLifecycleStateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProjectLifecycleStateError as exc:
        raise _lifecycle_conflict(exc, project_id, service) from exc
    return _to_lifecycle_response(view)


@router.post(
    "/{project_id}/lifecycle/close-completed",
    response_model=ProjectLifecycleResponse,
)
def close_completed_project_lifecycle(
    project_id: str,
    request: ProjectLifecycleCloseCompletedRequest,
    service: ProjectLifecycleStateService = Depends(
        get_project_lifecycle_state_service
    ),
) -> ProjectLifecycleResponse:
    """Close a formal project as completed."""
    try:
        view = service.close_completed_project(
            CloseCompletedProjectCommand(
                project_id=project_id,
                close_note=request.close_note,
                manual_completion_confirmed=request.manual_completion_confirmed,
                output_summary_acknowledged=request.output_summary_acknowledged,
                operator=request.operator,
            )
        )
    except ProjectLifecycleStateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProjectLifecycleStateError as exc:
        raise _lifecycle_conflict(exc, project_id, service) from exc
    return _to_lifecycle_response(view)


@router.post(
    "/{project_id}/lifecycle/close-administrative",
    response_model=ProjectLifecycleResponse,
)
def close_administrative_project_lifecycle(
    project_id: str,
    request: ProjectLifecycleCloseAdministrativeRequest,
    service: ProjectLifecycleStateService = Depends(
        get_project_lifecycle_state_service
    ),
) -> ProjectLifecycleResponse:
    """Close any project administratively."""
    try:
        view = service.close_administrative_project(
            CloseAdministrativeProjectCommand(
                project_id=project_id,
                reason=request.reason,
                operator=request.operator,
            )
        )
    except ProjectLifecycleStateNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProjectLifecycleStateError as exc:
        raise _lifecycle_conflict(exc, project_id, service) from exc
    return _to_lifecycle_response(view)


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: str,
    service: ProjectService = Depends(get_project_service),
    registry_service: ProjectRegistrySummaryService = Depends(
        get_project_registry_summary_service
    ),
) -> ProjectResponse:
    """Get one project by ID."""
    try:
        project = service.get_project(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _to_response(project, registry_service.get_row(project_id, include_progress=False))


def _to_response(
    project: Project,
    registry_row: ProjectRegistryRow | None = None,
) -> ProjectResponse:
    """Convert a project domain object to an API response DTO."""
    return ProjectResponse(
        is_legacy_temporary=bool(registry_row and registry_row.display_project_id_kind == "temporary"),
        project_id=project.project_id,
        display_project_id=registry_row.display_project_id if registry_row else None,
        former_ltr_numbers=list(registry_row.former_ltr_numbers) if registry_row else [],
        library_member_id=registry_row.library_member_id if registry_row else None,
        registry_state=project.registry_state,
        registry_revision=project.registry_revision,
        project_no=project.project_no,
        product_name=project.product_name,
        requestor=project.requestor,
        status=project.status.value,
        business_unit=project.business_unit,
        created_on=project.created_on,
        sample_description=registry_row.sample_description if registry_row else None,
        test_item=registry_row.test_item if registry_row else None,
        temporary_source_asset_ids=(
            list(registry_row.temporary_source_asset_ids) if registry_row else []
        ),
        temporary_notes=(
            registry_row.notes
            if registry_row and registry_row.display_project_id_kind == "temporary"
            else None
        ),
    )


def _to_registry_response(row: ProjectRegistryRow) -> ProjectRegistryRowResponse:
    """Convert a registry application row to an API response DTO."""
    return ProjectRegistryRowResponse(
        completed_group_count=row.completed_group_count,
        total_group_count=row.total_group_count,
        estimated_completion_date=row.estimated_completion_date,
        group_completion_details=list(row.group_completion_details),
        test_progress=row.test_progress,
        project_id=row.project_id,
        registry_state=row.registry_state,
        registry_revision=row.registry_revision,
        has_confirmed_matrix=row.has_confirmed_matrix,
        ltr_number=row.ltr_number,
        sample_description=row.sample_description,
        test_item=row.test_item,
        requestor=row.requestor,
        business_unit=row.business_unit,
        status=row.status,
        progress=row.progress,
        notes=row.notes,
        display_project_id=row.display_project_id,
        display_project_id_kind=row.display_project_id_kind,
        has_registered_ltr=row.has_registered_ltr,
        temporary_project_id=row.temporary_project_id,
        registered_ltr_number=row.registered_ltr_number,
        temporary_source_asset_ids=list(row.temporary_source_asset_ids),
    )


def _to_delete_preview_response(
    preview: TemporaryProjectDeletePreview,
) -> TemporaryProjectDeletePreviewResponse:
    """Convert safe-delete preview into an API response."""
    return TemporaryProjectDeletePreviewResponse(
        project_id=preview.project_id,
        can_delete=preview.can_delete,
        blockers=list(preview.blockers),
        warnings=list(preview.warnings),
        recommended_action=preview.recommended_action,
    )


def _to_delete_response(
    result: TemporaryProjectDeleteResult,
) -> TemporaryProjectDeleteResponse:
    """Convert delete result into an API response."""
    return TemporaryProjectDeleteResponse(
        project_id=result.project_id,
        deleted=result.deleted,
        deleted_temporary_context=result.deleted_temporary_context,
    )


def _to_stop_response(result: ProjectStopResult | ProjectLifecycleView) -> ProjectStopResponse:
    """Convert stop result into an API response."""
    return ProjectStopResponse(
        project_id=result.project_id,
        previous_status=result.previous_status or result.status,
        status=result.status,
        status_label=result.status_label,
        reason=getattr(result, "reason", None) or result.stopped_reason or "",
        audit_recorded=result.audit_recorded,
    )


def _to_lifecycle_response(view: ProjectLifecycleView) -> ProjectLifecycleResponse:
    """Convert lifecycle service view into an API response."""
    return ProjectLifecycleResponse(
        project_id=view.project_id,
        registry_state=view.registry_state,
        lifecycle_state=view.lifecycle_state.value,
        closure_type=_api_closure_type(view),
        close_reason_category=(
            view.close_reason_category.value if view.close_reason_category else None
        ),
        close_reason_label=view.close_reason_label,
        status=view.status,
        status_label=view.status_label,
        readonly=view.readonly,
        allowed_actions=list(view.allowed_actions),
        stopped_at=view.stopped_at,
        stopped_reason=view.stopped_reason,
        closed_at=view.closed_at,
        closed_reason=view.closed_reason,
        completion_summary=view.completion_summary,
        warnings=list(view.warnings),
    )


def _lifecycle_conflict(
    exc: ProjectLifecycleStateError,
    project_id: str,
    service: ProjectLifecycleStateService,
) -> HTTPException:
    view = service.get_lifecycle(project_id)
    return HTTPException(
        status_code=409,
        detail={
            "code": "project_lifecycle_conflict",
            "project_id": project_id,
            "lifecycle_state": view.lifecycle_state.value,
            "closure_type": _api_closure_type(view),
            "close_reason_category": (
                view.close_reason_category.value if view.close_reason_category else None
            ),
            "close_reason_label": view.close_reason_label,
            "can_activate": "activate" in view.allowed_actions,
            "message": str(exc),
            "allowed_actions": list(view.allowed_actions),
        },
    )


def _api_closure_type(view: ProjectLifecycleView) -> str | None:
    """Return legacy closure type without exposing administrative as business data."""
    if view.close_reason_category and view.close_reason_category.value == "completed":
        return "completed"
    if view.closure_type and view.closure_type.value == "completed":
        return "completed"
    return None
