"""Project Folder Application Form Word write-back API."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from backend.api import dependencies as deps
from backend.application.application_original_service import LegacyApplicationFormSource
from backend.application.project_request_material_collection_helpers import safe_material_filename
from backend.application.project_lifecycle_write_guard import LifecycleWriteOperation

from backend.api.project_folder_write_guard import require_project_folder_write_slot
from backend.api.dependencies import get_project_application_form_write_back_service
from backend.application.project_application_form_write_back_service import (
    ProjectApplicationFormWriteBackError,
    ProjectApplicationFormWriteBackNotFoundError,
    ProjectApplicationFormWriteBackResult,
    ProjectApplicationFormWriteBackService,
)


router = APIRouter(
    prefix="/api/projects/{project_id}/project-folder/application-form",
    tags=["project-folder-application-form"],
)


def get_legacy_source(session=Depends(deps.get_session)):
    return LegacyApplicationFormSource(
        forms=deps.ApplicationFormRepository(session), projects=deps.ProjectRepository(session),
    )


def _read_original(action):
    try:
        return action()
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, "Cannot read the Application Form. Check the file and retry.") from exc


@router.get("/legacy-source")
def download_legacy_application_form(project_id: str, service=Depends(get_legacy_source)):
    original = _read_original(lambda: service.download(project_id))
    name = safe_material_filename(original.source_name, original.form_id)
    return Response(
        original.data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Cache-Control": "no-store",
                 "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}"},
    )


class LegacyApplicationHintConfirmation(BaseModel):
    review_token: str = Field(min_length=64, max_length=64)


@router.get("/legacy-source/timing-hint")
def review_legacy_application_hint(project_id: str, response: Response, service=Depends(get_legacy_source)):
    response.headers["Cache-Control"] = "no-store"
    return _read_original(lambda: service.review_hint(project_id))


@router.post("/legacy-source/timing-hint", dependencies=[Depends(require_project_folder_write_slot)])
def adopt_legacy_application_hint(project_id: str, request: LegacyApplicationHintConfirmation,
                                  service=Depends(get_legacy_source),
                                  guard=Depends(deps.get_project_lifecycle_write_guard)):
    _read_original(lambda: guard.require_write_allowed(project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE))
    return _read_original(lambda: service.review_hint(project_id, expected_review=request.review_token))


class ApplicationFormWriteBackFieldResponse(BaseModel):
    """One Word field write-back response."""

    field_key: str
    label: str
    old_value: str
    new_value: str
    location: str


class ApplicationFormWriteBackTimingResponse(BaseModel):
    """One Application Form write-back timing response."""

    label: str
    elapsed_ms: int


class ApplicationFormWriteBackResponse(BaseModel):
    """Application Form write-back response."""

    project_id: str
    target_path: str
    status: str
    changed_fields: list[ApplicationFormWriteBackFieldResponse]
    unchanged_fields: list[ApplicationFormWriteBackFieldResponse]
    warnings: list[str]
    application_issues: list[dict]
    application_backfill: dict[str, int]
    updated_row_numbers: list[int]
    unchanged_row_numbers: list[int]
    output_record_id: str | None
    timings: list[ApplicationFormWriteBackTimingResponse] = Field(default_factory=list)
    office_timings: list[ApplicationFormWriteBackTimingResponse] = Field(default_factory=list)


class ReviewWorkingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate: str | None = Field(default=None, max_length=255)
    rebuild: bool = False


class ApproveWorkingRequest(ReviewWorkingRequest):
    token: str = Field(min_length=64, max_length=64)
    fields: list[str] = Field(max_length=500)
    create: bool = False
    review_operation_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


@router.post("/write-back/review")
def review_working_request(
    project_id: str,
    request: ReviewWorkingRequest,
    response: Response,
    service: ProjectApplicationFormWriteBackService = Depends(get_project_application_form_write_back_service),
):
    response.headers["Cache-Control"] = "no-store"
    try:
        return service.review_working_request(project_id, **request.model_dump())
    except ProjectApplicationFormWriteBackNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, "Cannot access the Application Form. Close it in Word and check file access.") from exc


@router.post("/write-back", response_model=ApplicationFormWriteBackResponse,
    dependencies=[Depends(require_project_folder_write_slot)])
def write_back_application_form(
    project_id: str,
    review: ApproveWorkingRequest | None = None,
    service: ProjectApplicationFormWriteBackService = Depends(
        get_project_application_form_write_back_service
    ),
    guard=Depends(deps.get_project_lifecycle_write_guard),
) -> ApplicationFormWriteBackResponse:
    """Write structured project/application data into the copied Word form."""
    _read_original(lambda: guard.require_write_allowed(project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE))
    try:
        options = {"review_approval": review.model_dump()} if review is not None else {}
        return _response(service.write_back(project_id, **options))
    except ProjectApplicationFormWriteBackNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _response(
    result: ProjectApplicationFormWriteBackResult,
) -> ApplicationFormWriteBackResponse:
    return ApplicationFormWriteBackResponse(
        project_id=result.project_id,
        target_path=str(result.target_path),
        status=result.status,
        changed_fields=[_field(field) for field in result.changed_fields],
        unchanged_fields=[_field(field) for field in result.unchanged_fields],
        warnings=list(result.warnings),
        application_issues=list(result.application_issues),
        application_backfill=result.application_backfill,
        updated_row_numbers=list(result.updated_row_numbers),
        unchanged_row_numbers=list(result.unchanged_row_numbers),
        output_record_id=result.output_record_id,
        timings=[_timing(item) for item in result.timings],
        office_timings=[_timing(item) for item in result.office_timings],
    )


def _field(field) -> ApplicationFormWriteBackFieldResponse:
    return ApplicationFormWriteBackFieldResponse(
        field_key=field.field_key,
        label=field.label,
        old_value=field.old_value,
        new_value=field.new_value,
        location=field.location,
    )


def _timing(item) -> ApplicationFormWriteBackTimingResponse:
    return ApplicationFormWriteBackTimingResponse(
        label=item.label,
        elapsed_ms=item.elapsed_ms,
    )
