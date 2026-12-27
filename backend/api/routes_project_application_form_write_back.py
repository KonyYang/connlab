"""Project Folder Application Form Word write-back API."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from backend.api import dependencies as deps
from backend.application.application_original_service import ApplicationOriginalService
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


def get_originals(session=Depends(deps.get_session)):
    return ApplicationOriginalService(
        forms=deps.ApplicationFormRepository(session), projects=deps.ProjectRepository(session),
        assets=deps.FileAssetRepository(session), workspaces=deps.ProjectOfficialWorkspaceRepository(session),
        ltrs=deps.LtrRecordRepository(session),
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


@router.get("/originals")
def list_originals(project_id: str, service=Depends(get_originals)):
    return _read_original(lambda: service.inventory(project_id))


@router.get("/originals/{revision}")
def download_original(project_id: str, revision: int, service=Depends(get_originals)):
    original = _read_original(lambda: service.download(project_id, revision))
    return Response(original.data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Cache-Control": "no-store",
                 "Content-Disposition": f"attachment; filename*=UTF-8''{quote(original.source_name, safe='')}"})


def _upload_content(file):
    limit = 64 * 1024 * 1024
    content = file.file.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(413, "The Application Form exceeds the 64 MB import limit.")
    return content


@router.post("/originals/preview")
def review_original(project_id: str, file: UploadFile = File(...), form_id: str | None = Form(None),
                    service=Depends(get_originals)):
    return _read_original(lambda: service.import_original(project_id, filename=file.filename or "",
        data=_upload_content(file), form_id=form_id))


@router.post("/originals", dependencies=[Depends(require_project_folder_write_slot)])
def retain_original(project_id: str, file: UploadFile = File(...), form_id: str | None = Form(None),
                    review_token: str = Form(min_length=64, max_length=64), service=Depends(get_originals),
                    guard=Depends(deps.get_project_lifecycle_write_guard)):
    _read_original(lambda: guard.require_write_allowed(project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE))
    return _read_original(lambda: service.import_original(project_id, filename=file.filename or "",
        data=_upload_content(file), form_id=form_id, review_token=review_token))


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


@router.post("/write-back", response_model=ApplicationFormWriteBackResponse,
    dependencies=[Depends(require_project_folder_write_slot)])
def write_back_application_form(
    project_id: str,
    service: ProjectApplicationFormWriteBackService = Depends(
        get_project_application_form_write_back_service
    ),
    guard=Depends(deps.get_project_lifecycle_write_guard),
) -> ApplicationFormWriteBackResponse:
    """Write structured project/application data into the copied Word form."""
    _read_original(lambda: guard.require_write_allowed(project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE))
    try:
        return _response(service.write_back(project_id))
    except ProjectApplicationFormWriteBackNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ProjectApplicationFormWriteBackError as exc:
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
