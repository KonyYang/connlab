"""External resource registry API routes."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.api.dependencies import (
    get_external_resource_service,
    get_default_storage_locations, get_settings, get_session,
    get_ltr_workbook_local_config_service,
    get_local_path_picker_service,
)
from backend.application.external_resource_service import (
    ExternalResourceNotFoundError,
    ExternalResourceWorksheetNameError,
    ExternalResourceService,
    WorksheetNameUpdate,
    effective_standard_worksheet_name,
)
from backend.application.ltr_workbook_local_config_service import (
    LtrWorkbookLocalConfigService,
)
from backend.application.local_path_picker_service import LocalPathPickerService
from backend.domain import ExternalResource, ExternalResourceType


router = APIRouter(tags=["external-resources"])


class ExternalResourceUpsertRequest(BaseModel):
    """Request body for registering an external resource."""

    path: str = Field(min_length=1)
    active: bool = True
    worksheet_name: str | None = None


class ExternalResourceResponse(BaseModel):
    """External resource registry response."""

    resource_id: str
    resource_type: ExternalResourceType
    path: str
    active: bool
    validation_status: str
    last_validated_at: str | None
    validation_failure_reason: str | None
    worksheet_name: str | None


class ExternalResourcePickResponse(BaseModel):
    """Native picker selection response."""

    path: str | None


@router.get(
    "/api/external-resources",
    response_model=list[ExternalResourceResponse],
)
def list_external_resources(
    service: ExternalResourceService = Depends(get_external_resource_service),
) -> list[ExternalResourceResponse]:
    """Return registered external resources."""
    return [_to_response(resource) for resource in service.list_resources()]


@router.put(
    "/api/external-resources/{resource_type}",
    response_model=ExternalResourceResponse,
)
def upsert_external_resource(
    resource_type: ExternalResourceType,
    request: ExternalResourceUpsertRequest,
    service: ExternalResourceService = Depends(get_external_resource_service),
    ltr_config: LtrWorkbookLocalConfigService = Depends(
        get_ltr_workbook_local_config_service
    ),
    session=Depends(get_session), settings=Depends(get_settings),
) -> ExternalResourceResponse:
    """Register or update an external resource path."""
    try:
        if request.active and resource_type in {ExternalResourceType.PROJECT_OUTPUT_ROOT, ExternalResourceType.TEMPORARY_MATERIALS_ROOT}:
            defaults = get_default_storage_locations(session, settings)
            existing = defaults.resources.get_by_type(resource_type)
            if existing is None or existing.path != Path(request.path):
                defaults.directories.create(Path(request.path))
        resource = service.upsert_resource(
            resource_type,
            Path(request.path),
            request.active,
            worksheet_name=WorksheetNameUpdate(
                supplied="worksheet_name" in request.model_fields_set,
                value=request.worksheet_name,
            ),
        )
    except (ExternalResourceWorksheetNameError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if resource_type is ExternalResourceType.LTR_WORKBOOK:
        ltr_config.sync_workbook_path(resource.path)
    return _to_response(resource)


class WorksheetRequest(BaseModel):
    path: str = Field(min_length=1)


@router.post("/api/external-resources/standard_record_excel/worksheets")
def standard_worksheets(
    request: WorksheetRequest,
    service: ExternalResourceService = Depends(get_external_resource_service),
) -> dict[str, tuple[str, ...]]:
    try:
        return {"sheet_names": service.standard_worksheets(Path(request.path.strip()))}
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/external-resources/{resource_type}/checked-save")
def checked_save(
    resource_type: ExternalResourceType,
    request: ExternalResourceUpsertRequest,
    service: ExternalResourceService = Depends(get_external_resource_service),
    ltr_config: LtrWorkbookLocalConfigService = Depends(get_ltr_workbook_local_config_service),
    session=Depends(get_session), settings=Depends(get_settings),
) -> ExternalResourceResponse:
    """Settings submits one candidate. Existing registry consumers retain their original PUT contract."""
    path = Path(request.path.strip())
    if resource_type not in {
        ExternalResourceType.PROJECT_OUTPUT_ROOT, ExternalResourceType.TEMPORARY_MATERIALS_ROOT,
        ExternalResourceType.PROJECT_FOLDER_TEMPLATE, ExternalResourceType.OFFICIAL_PUBLIC_DRIVE_ROOT,
        ExternalResourceType.LTR_WORKBOOK, ExternalResourceType.STANDARD_RECORD_EXCEL,
        ExternalResourceType.EQUIPMENT_CALIBRATION_EXCEL,
    }:
        raise HTTPException(status_code=400, detail="This resource is not editable in Settings.")
    if "worksheet_name" in request.model_fields_set and resource_type is not ExternalResourceType.STANDARD_RECORD_EXCEL:
        raise HTTPException(status_code=400, detail="Only the standards workbook accepts a worksheet.")
    if not request.active or not path.is_absolute():
        raise HTTPException(status_code=400, detail="Enter a full path to an active resource.")
    try:
        if resource_type in {ExternalResourceType.PROJECT_OUTPUT_ROOT, ExternalResourceType.TEMPORARY_MATERIALS_ROOT}:
            defaults = get_default_storage_locations(session, settings)
            existing = defaults.resources.get_by_type(resource_type)
            if existing is None or existing.path != path:
                defaults.directories.create(path)
        resource = service.upsert_resource(
            resource_type, path, True,
            worksheet_name=WorksheetNameUpdate(
                supplied="worksheet_name" in request.model_fields_set, value=request.worksheet_name,
            ),
            checked=True,
        )
        response = _to_response(resource)
        # Complete the transaction here so a commit error can still undo the TOML replacement.
        if resource_type is ExternalResourceType.LTR_WORKBOOK:
            ltr_config.commit_path(path, session.commit)
        else:
            session.commit()
        return response
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logging.getLogger(__name__).exception("Failed to save %s", resource_type.value)
        raise HTTPException(status_code=500, detail="Could not save. Check configuration access and retry.") from exc


@router.post(
    "/api/external-resources/{resource_type}/validate",
    response_model=ExternalResourceResponse,
)
def validate_external_resource(
    resource_type: ExternalResourceType,
    service: ExternalResourceService = Depends(get_external_resource_service),
) -> ExternalResourceResponse:
    """Validate one registered external resource."""
    try:
        return _to_response(service.validate_resource(resource_type))
    except ExternalResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/api/external-resources/{resource_type}/pick",
    response_model=ExternalResourcePickResponse,
)
def pick_external_resource_path(
    resource_type: ExternalResourceType,
    service: LocalPathPickerService = Depends(get_local_path_picker_service),
) -> ExternalResourcePickResponse:
    """Open a native picker for one external resource path."""
    selected = service.pick_path(resource_type)
    return ExternalResourcePickResponse(path=str(selected) if selected else None)


def _to_response(resource: ExternalResource) -> ExternalResourceResponse:
    """Convert a domain resource to an API response."""
    return ExternalResourceResponse(
        resource_id=resource.resource_id,
        resource_type=resource.resource_type,
        path=str(resource.path),
        active=resource.active,
        validation_status=resource.validation_status.value,
        last_validated_at=resource.last_validated_at,
        validation_failure_reason=resource.validation_failure_reason,
        worksheet_name=effective_standard_worksheet_name(resource),
    )
