"""Report Workspace routes for LLCR datasets and Internal Report revisions."""

from __future__ import annotations

from pathlib import Path
import shutil
import tempfile
import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from backend.api.dependencies import (
    get_customer_report_projection_service,
    get_project_customer_report_job_service,
    get_current_report_update_service,
    get_equipment_report_update_service,
    get_llcr_result_dataset_service,
    get_report_workspace_service,
    get_internal_report_generation_service,
    get_settings,
    get_test_report_template_resource_store,
)
from backend.application.customer_report_projection_service import (
    CustomerReportGenerationCommand,
    CustomerReportGenerationResult,
    CustomerReportMissingAfterPreviewError,
    CustomerReportProjectionError,
    CustomerReportProjectionService,
    CustomerReportProjectionState,
)
from backend.application.project_customer_report_job_service import ProjectCustomerReportJobExpired
from backend.application.current_report_update_service import (
    CurrentReportArtifact,
    CurrentReportFileConflictError,
    CurrentReportUpdateError,
    CurrentReportUpdatePreview,
    CurrentReportUpdateResult,
    CurrentReportUpdateService,
    PublishManagedReportCommand,
    UpdateCurrentLlcrReportCommand,
)
from backend.application.equipment_report_update_service import (
    EquipmentListExternalOverride,
    EquipmentListPreview,
    EquipmentListUpdateCommand,
    EquipmentReportUpdateError,
    EquipmentReportUpdateService,
)
from backend.application.llcr_result_dataset_service import (
    ConfirmLlcrImportCommand,
    InspectLlcrImportCommand,
    LlcrImportConflictError,
    LlcrResultDatasetService,
)
from backend.application.report_workspace_service import (
    GenerateCustomerReportCommand,
    GenerateInitialReportCommand,
    GenerateLlcrReportCommand,
    ReportWorkspaceError,
    ReportWorkspaceService,
)
from backend.application.test_report_template_resource import (
    TestReportTemplateResourceError,
    TestReportTemplateResourceStore,
    resolve_customer_report_template_path,
    resolve_test_report_template_path,
)
from backend.domain.result_dataset_models import (
    LlcrConfirmationDecision,
    LlcrImportPreview,
    LlcrStageReading,
    ReportDraftRevision,
    ResultDatasetRevision,
)
from backend.shared.config import Settings
from backend.api.project_folder_write_guard import require_project_folder_write_slot
from backend.api.routes_live_report import require_legacy_report

legacy_write = [Depends(require_project_folder_write_slot), Depends(require_legacy_report)]
from backend.api.routes_report_section_updates import router as section_updates_router
from backend.application.internal_report_generation_service import GenerateInternalReportCommand, InternalReportGenerationService


@asynccontextmanager
async def _report_jobs_lifespan(_app):
    yield
    if get_project_customer_report_job_service.cache_info().currsize:
        from starlette.concurrency import run_in_threadpool
        await run_in_threadpool(get_project_customer_report_job_service().close)
        get_project_customer_report_job_service.cache_clear()


router = APIRouter(tags=["report-workspace"], lifespan=_report_jobs_lifespan)
router.include_router(section_updates_router)
logger = logging.getLogger(__name__)


class LlcrDecisionRequest(BaseModel):
    result_id: str
    outcome: str
    override_reason: str | None = None


class ConfirmLlcrImportRequest(BaseModel):
    preview_id: str
    confirmed_by: str = "Lab User"
    decisions: list[LlcrDecisionRequest]


class GenerateInitialReportRequest(BaseModel):
    created_by: str = "Lab User"


class GenerateInternalReportRequest(BaseModel):
    preview_token: str = Field(min_length=64, max_length=64)
    archive_and_regenerate: bool = False
    purpose_text: str | None = Field(default=None, max_length=40000)
    created_by: str = "Lab User"


@router.get("/api/projects/{project_id}/report-workspace/internal-report/generation-preview")
def preview_internal_report_generation(project_id: str, service: InternalReportGenerationService = Depends(get_internal_report_generation_service)) -> dict:
    preview = service.preview(project_id)
    return {"project_id": preview.project_id, "status": preview.status,
            "preview_token": preview.preview_token, "requires_confirmation": preview.requires_confirmation,
            "mode": preview.mode, "current_path": str(preview.current_path) if preview.current_path else None,
            "target_path": str(preview.target_path) if preview.target_path else None,
            "blockers": list(preview.blockers), "purpose_comparison": preview.purpose_comparison}


@router.post("/api/projects/{project_id}/report-workspace/internal-report/generate", dependencies=legacy_write)
def generate_internal_report(project_id: str, request: GenerateInternalReportRequest,
                             service: InternalReportGenerationService = Depends(get_internal_report_generation_service)) -> dict:
    try:
        result = service.generate(GenerateInternalReportCommand(project_id, request.preview_token, request.archive_and_regenerate, request.created_by, request.purpose_text))
    except (ValueError, LookupError, CurrentReportFileConflictError) as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except OSError as exc:
        logger.exception("Internal Report filesystem failure for project %s", project_id)
        path = exc.filename2 or exc.filename
        if path:
            raise HTTPException(409, detail=f"Cannot access {path}: {exc.strerror or exc}. Restore access and preview again.") from exc
        raise HTTPException(409, detail=f"Report generation or publication failed: {exc}. Review the current report and History/Report, then preview again.") from exc
    except Exception as exc:
        logger.exception("Internal Report generation or metadata commit failed for project %s", project_id)
        raise HTTPException(500, detail="Internal Report generation could not finish. Review the current report and History/Report, then preview again. If the issue persists, check generation logs.") from exc
    return {"project_id": result.project_id, "mode": result.mode, "file_name": result.file_name,
            "file_path": str(result.file_path), "file_sha256": result.file_sha256,
            "archive_path": str(result.archive_path) if result.archive_path else None}


@router.post("/api/projects/{project_id}/report-workspace/internal-report/download-draft", dependencies=legacy_write)
def download_internal_report_draft(project_id: str, request: GenerateInternalReportRequest,
                                  service: InternalReportGenerationService = Depends(get_internal_report_generation_service)) -> FileResponse:
    try:
        result = service.download_draft(GenerateInternalReportCommand(project_id, request.preview_token, purpose_text=request.purpose_text))
    except (ValueError, LookupError) as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Internal Report draft download failed for project %s", project_id)
        raise HTTPException(500, detail="Could not generate the report draft. Check the approved template and try again.") from exc
    return FileResponse(
        path=result.output_path, filename=result.file_name,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        background=BackgroundTask(shutil.rmtree, result.output_path.parent),
    )


class GenerateLlcrReportRequest(BaseModel):
    dataset_id: str
    created_by: str = "Lab User"


class PreviewCurrentLlcrReportRequest(BaseModel):
    dataset_id: str


class UpdateCurrentLlcrReportRequest(BaseModel):
    dataset_id: str
    expected_report_sha256: str = Field(min_length=64, max_length=64)
    updated_by: str = "Lab User"


class PublishManagedReportRequest(BaseModel):
    expected_report_sha256: str = Field(min_length=64, max_length=64)


class GenerateCurrentCustomerReportRequest(BaseModel):
    expected_internal_report_sha256: str = Field(min_length=64, max_length=64)
    expected_customer_report_sha256: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
    )


@router.post("/api/projects/{project_id}/report-workspace/current-customer-report/jobs", status_code=202,
             dependencies=[Depends(require_legacy_report)])
def start_project_customer_report_job(project_id: str, request: GenerateCurrentCustomerReportRequest,
                                     service=Depends(get_project_customer_report_job_service)):
    return service.start(project_id, request.expected_internal_report_sha256, request.expected_customer_report_sha256)


@router.get("/api/projects/{project_id}/report-workspace/current-customer-report/jobs/latest")
def latest_project_customer_report_job(project_id: str, service=Depends(get_project_customer_report_job_service)):
    return service.latest(project_id)


@router.get("/api/projects/{project_id}/report-workspace/current-customer-report/jobs/{operation_id}")
def read_project_customer_report_job(project_id: str, operation_id: str, service=Depends(get_project_customer_report_job_service)):
    try:
        return service.read(project_id, operation_id)
    except ProjectCustomerReportJobExpired as exc:
        raise HTTPException(410, detail={"code": "customer_report_job_expired", "message": str(exc)}) from exc


@router.get("/api/projects/{project_id}/report-workspace/current-customer-report/jobs/{operation_id}/download")
def download_project_customer_report_job(project_id: str, operation_id: str, service=Depends(get_project_customer_report_job_service)):
    lease = service.download(project_id, operation_id)
    try:
        path = lease.__enter__()
    except ProjectCustomerReportJobExpired as exc:
        raise HTTPException(410, detail={"code": "customer_report_job_expired", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except OSError as exc:
        lease.__exit__(None, None, None)
        raise HTTPException(410, detail="Customer report download is unavailable. Generate again.") from exc

    class LeasedDownload(FileResponse):
        async def __call__(self, scope, receive, send):
            try:
                await super().__call__(scope, receive, send)
            finally:
                lease.__exit__(None, None, None)
    return LeasedDownload(path, filename=path.name,
                          media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


class EquipmentExternalOverrideRequest(BaseModel):
    source_reference: str
    item: str
    manufacturer: str
    id_number: str
    last_calibration: str
    calibration_due: str
    reason: str


class PreviewEquipmentListRequest(BaseModel):
    external_overrides: list[EquipmentExternalOverrideRequest] = Field(default_factory=list)


class UpdateEquipmentListRequest(PreviewEquipmentListRequest):
    expected_report_sha256: str = Field(min_length=64, max_length=64)
    expected_source_sha256: str = Field(min_length=64, max_length=64)
    expected_catalog_sha256: str = Field(min_length=64, max_length=64)
    acknowledge_expired: bool = False
    updated_by: str = "Lab User"


@router.get("/api/projects/{project_id}/report-workspace")
def get_report_workspace(
    project_id: str,
    service: ReportWorkspaceService = Depends(get_report_workspace_service),
) -> dict:
    state = service.get_state(project_id)
    return {
        "project_id": state.project_id,
        "basic_information_status": state.basic_information_status,
        "confirmed_basic_information_version": state.confirmed_basic_information_version,
        "active_confirmed_matrix_id": state.active_confirmed_matrix_id,
        "active_confirmed_matrix_revision": state.active_confirmed_matrix_revision,
        "latest_report_revision": (
            _report_response(state.latest_report_revision)
            if state.latest_report_revision is not None
            else None
        ),
        "datasets": [
            _dataset_response(item, include_readings=index == len(state.datasets) - 1)
            for index, item in enumerate(state.datasets)
        ],
        "report_revisions": [_report_response(item) for item in state.report_revisions],
    }


@router.get("/api/projects/{project_id}/report-workspace/current-report")
def get_current_report(
    project_id: str,
    service: CurrentReportUpdateService = Depends(get_current_report_update_service),
) -> dict:
    try:
        report = service.get_current_report(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    return _current_report_response(project_id, report)


@router.post("/api/projects/{project_id}/report-workspace/current-report/publish", dependencies=legacy_write)
def publish_managed_report(
    project_id: str,
    request: PublishManagedReportRequest,
    service: CurrentReportUpdateService = Depends(get_current_report_update_service),
) -> dict:
    try:
        report = service.publish_managed_report(
            PublishManagedReportCommand(
                project_id=project_id,
                expected_report_sha256=request.expected_report_sha256,
            )
        )
    except (CurrentReportUpdateError, CurrentReportFileConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    return _current_report_response(project_id, report)


@router.post(
    "/api/projects/{project_id}/report-workspace/current-report/llcr/preview"
)
def preview_current_report_llcr_update(
    project_id: str,
    request: PreviewCurrentLlcrReportRequest,
    service: CurrentReportUpdateService = Depends(get_current_report_update_service),
) -> dict:
    try:
        preview = service.preview_llcr_update(
            project_id=project_id,
            dataset_id=request.dataset_id,
        )
    except CurrentReportUpdateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    return _current_report_preview_response(project_id, preview)


@router.post("/api/projects/{project_id}/report-workspace/current-report/llcr", dependencies=legacy_write)
def update_current_report_llcr(
    project_id: str,
    request: UpdateCurrentLlcrReportRequest,
    service: CurrentReportUpdateService = Depends(get_current_report_update_service),
) -> dict:
    try:
        result = service.update_llcr(
            UpdateCurrentLlcrReportCommand(
                project_id=project_id,
                dataset_id=request.dataset_id,
                expected_report_sha256=request.expected_report_sha256,
                updated_by=request.updated_by,
            )
        )
    except (CurrentReportUpdateError, CurrentReportFileConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    return _current_report_update_response(result)


@router.get("/api/projects/{project_id}/report-workspace/current-report/download")
def download_current_report(
    project_id: str,
    service: CurrentReportUpdateService = Depends(get_current_report_update_service),
) -> FileResponse:
    try:
        report = service.get_current_report(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    if report.status != "ready" or report.file_path is None or report.file_name is None:
        raise HTTPException(status_code=409, detail="The current internal report is unavailable.")
    return FileResponse(
        report.file_path,
        filename=report.file_name,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


@router.get(
    "/api/projects/{project_id}/report-workspace/current-customer-report", dependencies=[Depends(require_legacy_report)]
)
def get_current_customer_report(
    project_id: str,
    service: CustomerReportProjectionService = Depends(
        get_customer_report_projection_service
    ),
) -> dict:
    try:
        state = service.get_state(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    return _customer_report_state_response(project_id, state)


@router.post(
    "/api/projects/{project_id}/report-workspace/current-customer-report", dependencies=legacy_write
)
def generate_current_customer_report(
    project_id: str,
    request: GenerateCurrentCustomerReportRequest,
    service: CustomerReportProjectionService = Depends(
        get_customer_report_projection_service
    ),
    template_store: TestReportTemplateResourceStore = Depends(
        get_test_report_template_resource_store
    ),
):
    try:
        result = service.generate(
            CustomerReportGenerationCommand(
                project_id=project_id,
                template_path=resolve_customer_report_template_path(template_store),
                expected_internal_report_sha256=(
                    request.expected_internal_report_sha256
                ),
                expected_customer_report_sha256=(
                    request.expected_customer_report_sha256
                ),
            )
        )
    except CustomerReportMissingAfterPreviewError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": exc.code,
                "message": str(exc),
                "can_regenerate": True,
            },
        ) from exc
    except (CustomerReportProjectionError, CurrentReportFileConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except (TestReportTemplateResourceError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if result.mode == "managed_download":
        return FileResponse(
            result.file_path,
            filename=result.file_name,
            media_type=(
                "application/vnd.openxmlformats-officedocument."
                "wordprocessingml.document"
            ),
            background=BackgroundTask(Path(result.file_path).unlink, missing_ok=True),
        )
    return _customer_report_generation_response(result)


@router.get(
    "/api/projects/{project_id}/report-workspace/current-customer-report/download"
)
def download_current_customer_report(
    project_id: str,
    service: CustomerReportProjectionService = Depends(
        get_customer_report_projection_service
    ),
) -> FileResponse:
    try:
        state = service.get_state(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    if (
        not state.download_url_available
        or state.file_path is None
        or state.file_name is None
    ):
        raise HTTPException(status_code=409, detail="The customer report is unavailable.")
    return FileResponse(
        state.file_path,
        filename=state.file_name,
        media_type=(
            "application/vnd.openxmlformats-officedocument."
            "wordprocessingml.document"
        ),
    )


@router.post(
    "/api/projects/{project_id}/report-workspace/current-report/equipment/preview"
)
def preview_current_report_equipment_update(
    project_id: str,
    request: PreviewEquipmentListRequest,
    service: EquipmentReportUpdateService = Depends(get_equipment_report_update_service),
) -> dict:
    try:
        preview = service.preview(
            project_id=project_id,
            external_overrides=_equipment_overrides(request.external_overrides),
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    return _equipment_preview_response(project_id, preview)


@router.post("/api/projects/{project_id}/report-workspace/current-report/equipment", dependencies=legacy_write)
def update_current_report_equipment_list(
    project_id: str,
    request: UpdateEquipmentListRequest,
    service: EquipmentReportUpdateService = Depends(get_equipment_report_update_service),
) -> dict:
    try:
        result = service.update(
            EquipmentListUpdateCommand(
                project_id=project_id,
                expected_report_sha256=request.expected_report_sha256,
                expected_source_sha256=request.expected_source_sha256,
                expected_catalog_sha256=request.expected_catalog_sha256,
                acknowledge_expired=request.acknowledge_expired,
                external_overrides=_equipment_overrides(request.external_overrides),
                updated_by=request.updated_by,
            )
        )
    except (EquipmentReportUpdateError, CurrentReportFileConflictError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    return {
        "project_id": result.project_id,
        "file_name": result.file_name,
        "mode": result.mode,
        "changed": result.changed,
        "current_sha256": result.current_sha256,
        "archive_path": (
            str(result.archive_path) if result.archive_path is not None else None
        ),
        "updated_by": result.updated_by,
    }


@router.post("/api/projects/{project_id}/report-workspace/current-report/equipment/update",
             dependencies=legacy_write)
async def update_equipment_list_one_click(
    project_id: str, file: UploadFile | None = File(default=None),
    references_text: str | None = Form(default=None), updated_by: str = Form("Lab User"),
    service: EquipmentReportUpdateService = Depends(get_equipment_report_update_service),
) -> dict:
    content = None
    if file is not None:
        if not (file.filename or "").casefold().endswith(".docx"):
            raise HTTPException(422, detail="EquipmentID must be a Word Document (.docx). Open the source in Word, use Save As > Word Document (.docx), then select it.")
        content = await file.read(20 * 1024 * 1024 + 1)
        if len(content) > 20 * 1024 * 1024:
            raise HTTPException(413, detail="Equipment selection document exceeds the 20 MB limit.")
    if references_text is not None and len(references_text) > 100000:
        raise HTTPException(413, detail="Equipment ID text is too long.")
    try:
        outcome = await run_in_threadpool(service.update_one_click, project_id=project_id,
            updated_by=updated_by, content=content, references_text=references_text)
    except (EquipmentReportUpdateError, CurrentReportFileConflictError) as exc:
        logger.warning("Equipment List update failed for project %s: %s", project_id, exc, exc_info=exc.__cause__ is not None)
        raise HTTPException(409, detail=str(exc)) from exc
    except (ValueError, OSError, RuntimeError) as exc:
        logger.warning("Equipment List update failed for project %s: %s", project_id, exc, exc_info=True)
        raise HTTPException(409, detail="ConnLab could not complete the Equipment List update. In Settings, choose Export diagnostic package and send the ZIP for support.") from exc
    if outcome.status == "source_required":
        return {"status": "source_required", "project_id": project_id}
    result = outcome.update
    return {"status": "completed", "project_id": project_id,
        "file_name": result.file_name, "changed": result.changed,
        "current_sha256": result.current_sha256,
        "archive_path": str(result.archive_path) if result.archive_path else None,
        "statistics": {
            "filled": len(outcome.rows),
            "unmatched": [row.source_reference for row in outcome.rows if row.status == "unmatched"],
            "incomplete": [row.source_reference for row in outcome.rows if row.status == "incomplete"],
            "expired": [row.id_number for row in outcome.rows if row.expired],
        }}


@router.post("/api/projects/{project_id}/report-workspace/llcr/inspect")
async def inspect_llcr_result(
    project_id: str,
    file: UploadFile = File(...),
    imported_by: str = Form("Lab User"),
    service: LlcrResultDatasetService = Depends(get_llcr_result_dataset_service),
) -> dict:
    content = await file.read()
    if len(content) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="LLCR workbook exceeds the 50 MB limit.")
    try:
        preview = service.inspect(
            InspectLlcrImportCommand(
                project_id=project_id,
                file_name=file.filename or "LLCR.xlsx",
                content=content,
                imported_by=imported_by,
            )
        )
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _preview_response(preview)


@router.post("/api/projects/{project_id}/report-workspace/llcr/confirm")
def confirm_llcr_result(
    project_id: str,
    request: ConfirmLlcrImportRequest = Body(...),
    service: LlcrResultDatasetService = Depends(get_llcr_result_dataset_service),
) -> dict:
    try:
        dataset = service.confirm(
            ConfirmLlcrImportCommand(
                project_id=project_id,
                preview_id=request.preview_id,
                confirmed_by=request.confirmed_by,
                decisions=tuple(
                    LlcrConfirmationDecision(
                        item.result_id,
                        item.outcome,
                        item.override_reason,
                    )
                    for item in request.decisions
                ),
            )
        )
    except LlcrImportConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _dataset_response(dataset)


@router.delete(
    "/api/projects/{project_id}/report-workspace/llcr/previews/{preview_id}",
    status_code=204,
)
def cancel_llcr_preview(
    project_id: str,
    preview_id: str,
    service: LlcrResultDatasetService = Depends(get_llcr_result_dataset_service),
) -> Response:
    try:
        service.cancel(project_id=project_id, preview_id=preview_id)
    except LlcrImportConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Response(status_code=204)


@router.post("/api/projects/{project_id}/report-workspace/initial-drafts", dependencies=legacy_write)
def generate_initial_report(
    project_id: str,
    request: GenerateInitialReportRequest = Body(default=GenerateInitialReportRequest()),
    service: ReportWorkspaceService = Depends(get_report_workspace_service),
    settings: Settings = Depends(get_settings),
    template_store: TestReportTemplateResourceStore = Depends(
        get_test_report_template_resource_store
    ),
) -> dict:
    try:
        template = resolve_test_report_template_path(template_store)
        revision = service.generate_initial(
            GenerateInitialReportCommand(
                project_id,
                template,
                settings.data_dir / "generated_test_reports",
                request.created_by,
            )
        )
    except (TestReportTemplateResourceError, ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _report_response(revision)


@router.post("/api/projects/{project_id}/report-workspace/llcr-drafts", dependencies=legacy_write)
def generate_llcr_report(
    project_id: str,
    request: GenerateLlcrReportRequest,
    service: ReportWorkspaceService = Depends(get_report_workspace_service),
    settings: Settings = Depends(get_settings),
    template_store: TestReportTemplateResourceStore = Depends(
        get_test_report_template_resource_store
    ),
) -> dict:
    try:
        template_path = None
        if service.get_state(project_id).latest_report_revision is None:
            template_path = resolve_test_report_template_path(template_store)
        revision = service.generate_llcr_report(
            GenerateLlcrReportCommand(
                project_id=project_id,
                dataset_id=request.dataset_id,
                output_dir=settings.data_dir / "generated_test_reports",
                created_by=request.created_by,
                template_path=template_path,
            )
        )
    except ReportWorkspaceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (TestReportTemplateResourceError, ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _report_response(revision)


@router.get(
    "/api/projects/{project_id}/report-workspace/drafts/{report_revision_id}/download"
)
def download_report_revision(
    project_id: str,
    report_revision_id: str,
    service: ReportWorkspaceService = Depends(get_report_workspace_service),
) -> FileResponse:
    try:
        revision = service.get_report_revision(project_id, report_revision_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    return FileResponse(
        revision.file_path,
        filename=revision.file_name,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


@router.api_route(
    "/api/projects/{project_id}/report-workspace/drafts/"
    "{report_revision_id}/customer-report",
    methods=["GET", "POST"],
    dependencies=[Depends(require_legacy_report)],
)
def generate_customer_report(
    project_id: str,
    report_revision_id: str,
    service: ReportWorkspaceService = Depends(get_report_workspace_service),
    settings: Settings = Depends(get_settings),
    template_store: TestReportTemplateResourceStore = Depends(
        get_test_report_template_resource_store
    ),
) -> FileResponse:
    download_root = settings.data_dir / "customer_report_downloads"
    download_root.mkdir(parents=True, exist_ok=True)
    temporary_root = Path(tempfile.mkdtemp(prefix="customer-report-", dir=download_root))
    try:
        template_path = resolve_customer_report_template_path(template_store)
        result = service.generate_customer_report(
            GenerateCustomerReportCommand(
                project_id=project_id,
                report_revision_id=report_revision_id,
                template_path=template_path,
                output_dir=temporary_root,
            )
        )
    except LookupError as exc:
        shutil.rmtree(temporary_root, ignore_errors=True)
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        shutil.rmtree(temporary_root, ignore_errors=True)
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except (TestReportTemplateResourceError, ReportWorkspaceError, ValueError) as exc:
        shutil.rmtree(temporary_root, ignore_errors=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        shutil.rmtree(temporary_root, ignore_errors=True)
        raise
    return FileResponse(
        result.file_path,
        filename=result.file_name,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        background=BackgroundTask(shutil.rmtree, temporary_root, ignore_errors=True),
    )


def _preview_response(preview: LlcrImportPreview) -> dict:
    readings = preview.partial_readings or _entry_readings(preview.entries)
    return {
        "preview_id": preview.preview_id,
        "project_id": preview.project_id,
        "confirmed_matrix_id": preview.confirmed_matrix_id,
        "confirmed_matrix_revision": preview.confirmed_matrix_revision,
        "source": {
            "file_name": preview.source.file_name,
            "sha256": preview.source.sha256,
            "size_bytes": preview.source.size_bytes,
        },
        "parser_profile_version": preview.parser_profile_version,
        "detected_sheets": list(preview.detected_sheets),
        "can_confirm": preview.can_confirm,
        "sample_count": len({(r.group_label, r.measurement.sample_index) for r in readings}),
        "test_point_count": len({(r.group_label, r.measurement.position) for r in readings}),
        "readings": [_reading_response(reading) for reading in readings],
        "result_count": len(preview.entries),
        "entries": [_entry_response(item) for item in preview.entries],
        "diagnostics": [
            {
                "code": item.code,
                "severity": item.severity,
                "message": item.message,
                "group_label": item.group_label,
                "step_token": item.step_token,
            }
            for item in preview.diagnostics
        ],
    }


def _entry_response(item) -> dict:
    return {
        "result_id": item.result_id,
        "group_label": item.group_label,
        "matrix_step_token": item.matrix_step_token,
        "stage": item.stage,
        "stage_label": item.stage_label,
        "requirement": item.requirement,
        "unit": item.requirement_unit,
        "measurement_count": len(item.measurements),
        "summary_min": str(item.summary_min),
        "summary_max": str(item.summary_max),
        "summary_average": str(item.summary_average),
        "provisional_outcome": item.provisional_outcome,
        "confirmed_outcome": item.confirmed_outcome,
        "override_reason": item.override_reason,
        "source_range": item.source_range,
        "report_target": f"Group {item.group_label} / Step {item.matrix_step_token} / Result + Comment",
    }


def _entry_readings(entries):
    return tuple(
        LlcrStageReading(entry.group_label, entry.matrix_step_token, entry.stage,
                         entry.stage_label, measurement,
                         "unavailable" if measurement.raw_value is None else "present")
        for entry in entries for measurement in entry.measurements
    )


def _reading_response(reading: LlcrStageReading) -> dict:
    measurement = reading.measurement
    return {
        "group_label": reading.group_label,
        "step_token": reading.step_token,
        "stage": reading.stage,
        "stage_label": reading.stage_label,
        "sample_index": measurement.sample_index,
        "position": measurement.position,
        "raw_status": reading.raw_status,
        "raw_value": str(measurement.raw_value) if measurement.raw_value is not None else None,
        "raw_unit": measurement.raw_unit,
        "raw_source_cell": measurement.raw_source_cell,
        "source_sheet": measurement.source_sheet,
        "source_cell": measurement.source_cell,
        "value": str(measurement.value) if measurement.value is not None else None,
        "unit": measurement.unit,
    }


def _dataset_response(item: ResultDatasetRevision, *, include_readings: bool = True) -> dict:
    result = {
        "dataset_id": item.dataset_id,
        "dataset_type": item.dataset_type,
        "revision": item.revision,
        "project_id": item.project_id,
        "confirmed_matrix_id": item.confirmed_matrix_id,
        "confirmed_matrix_revision": item.confirmed_matrix_revision,
        "source_file_name": item.source.file_name,
        "source_sha256": item.source.sha256,
        "parser_profile_version": item.parser_profile_version,
        "validation_status": item.validation_status,
        "confirmed_at": item.confirmed_at,
        "confirmed_by": item.confirmed_by,
        "entries": [_entry_response(entry) for entry in item.payload.entries],
    }
    if include_readings:
        result["readings"] = [_reading_response(reading) for reading in _entry_readings(item.payload.entries)]
    return result


def _report_response(item: ReportDraftRevision) -> dict:
    return {
        "report_revision_id": item.report_revision_id,
        "revision": item.revision,
        "file_name": item.file_name,
        "file_sha256": item.file_sha256,
        "size_bytes": item.size_bytes,
        "confirmed_matrix_id": item.confirmed_matrix_id,
        "result_dataset_id": item.result_dataset_id,
        "base_report_revision_id": item.base_report_revision_id,
        "created_at": item.created_at,
        "created_by": item.created_by,
        "download_url": (
            f"/api/projects/{item.project_id}/report-workspace/drafts/"
            f"{item.report_revision_id}/download"
        ),
    }


def _current_report_response(project_id: str, item: CurrentReportArtifact) -> dict:
    return {
        "status": item.status,
        "mode": item.mode,
        "file_name": item.file_name,
        "file_path": str(item.file_path) if item.file_path is not None else None,
        "file_sha256": item.file_sha256,
        "report_revision_id": item.report_revision_id,
        "folder_path": str(item.folder_path) if item.folder_path is not None else None,
        "official_folder_path": (
            str(item.official_folder_path)
            if item.official_folder_path is not None
            else None
        ),
        "can_publish_to_official": item.can_publish_to_official,
        "download_url": (
            f"/api/projects/{project_id}/report-workspace/current-report/download"
            if item.status == "ready"
            else None
        ),
    }


def _customer_report_state_response(
    project_id: str,
    item: CustomerReportProjectionState,
) -> dict:
    return {
        "project_id": item.project_id,
        "status": item.status,
        "mode": item.mode,
        "file_name": item.file_name,
        "file_sha256": item.file_sha256,
        "internal_report_sha256": item.internal_report_sha256,
        "generated_from_internal_sha256": item.generated_from_internal_sha256,
        "can_generate": item.can_generate,
        "blockers": list(item.blockers),
        "warnings": list(item.warnings),
        "download_url": (
            f"/api/projects/{project_id}/report-workspace/"
            "current-customer-report/download"
            if item.download_url_available
            else None
        ),
    }


def _customer_report_generation_response(
    result: CustomerReportGenerationResult,
) -> dict:
    return {
        "project_id": result.project_id,
        "mode": result.mode,
        "file_name": result.file_name,
        "file_sha256": result.file_sha256,
        "source_report_sha256": result.source_report_sha256,
        "changed": result.changed,
        "archive_path": (
            str(result.archive_path) if result.archive_path is not None else None
        ),
    }


def _current_report_preview_response(
    project_id: str,
    preview: CurrentReportUpdatePreview,
) -> dict:
    return {
        "project_id": preview.project_id,
        "dataset_id": preview.dataset_id,
        "status": preview.status,
        "current_report": _current_report_response(project_id, preview.current_report),
        "blockers": list(preview.blockers),
        "warnings": list(preview.warnings),
    }


def _current_report_update_response(result: CurrentReportUpdateResult) -> dict:
    return {
        "project_id": result.project_id,
        "dataset_id": result.dataset_id,
        "file_name": result.file_name,
        "mode": result.mode,
        "changed": result.changed,
        "current_sha256": result.current_sha256,
        "archive_path": str(result.archive_path) if result.archive_path is not None else None,
        "updated_by": result.updated_by,
    }


def _equipment_overrides(
    items: list[EquipmentExternalOverrideRequest],
) -> tuple[EquipmentListExternalOverride, ...]:
    return tuple(
        EquipmentListExternalOverride(
            source_reference=item.source_reference,
            item=item.item,
            manufacturer=item.manufacturer,
            id_number=item.id_number,
            last_calibration=item.last_calibration,
            calibration_due=item.calibration_due,
            reason=item.reason,
        )
        for item in items
    )


def _equipment_preview_response(project_id: str, preview: EquipmentListPreview) -> dict:
    return {
        "project_id": preview.project_id,
        "status": preview.status,
        "current_report": _current_report_response(project_id, preview.current_report),
        "source_file_name": preview.source_file_name,
        "source_sha256": preview.source_sha256,
        "catalog_file_name": preview.catalog_file_name,
        "catalog_sha256": preview.catalog_sha256,
        "rows": [
            {
                "source_reference": row.source_reference,
                "status": row.status,
                "item": row.item,
                "manufacturer": row.manufacturer,
                "id_number": row.id_number,
                "last_calibration": row.last_calibration,
                "calibration_due": row.calibration_due,
                "source_sheet": row.source_sheet,
                "expired": row.expired,
                "external_reason": row.external_reason,
            }
            for row in preview.rows
        ],
        "blockers": list(preview.blockers),
        "warnings": list(preview.warnings),
        "requires_expired_acknowledgement": preview.requires_expired_acknowledgement,
    }
