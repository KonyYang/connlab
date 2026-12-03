"""Review one or more independently assigned blocks in a retained electrical workbook."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StringConstraints

from backend.api.dependencies import get_report_authoring_service
from backend.api.project_folder_write_guard import require_project_folder_write_slot
from backend.api.routes_report_authoring import _error, _state
from backend.application.report_authoring.electrical_workbooks import confirm, preview
from backend.infrastructure.office.report_authoring.electrical_workbook import workbook_tables


router = APIRouter(prefix='/api/projects/{project_id}/report-workspace/authoring/electrical-workbook')
Identity = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]


class Inspection(BaseModel):
    source_id: Identity
    expected_revision: int = Field(ge=0)


class Selection(BaseModel):
    block_id: Identity
    group_id: Identity
    row_id: Identity
    step_token: Identity
    mapping_reason: str = Field(default='', max_length=1000)
    breakdown_cell: str = Field(default='', max_length=10)
    statistic: Literal['maximum','minimum','mean','range'] = 'maximum'
    outcome: Literal['pending','pass','fail'] = 'pending'
    acceptance_reason: str = Field(default='', max_length=2000)


class Confirmation(Inspection):
    preview_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    confirmed_by: Identity
    blocks: list[Selection] = Field(min_length=1, max_length=1000)


@router.post('/preview')
def inspect_electrical(project_id: str, request: Inspection, service=Depends(get_report_authoring_service)):
    try:
        return preview(service,project_id,request.model_dump(),workbook_tables)
    except (ValueError,LookupError,OSError) as exc:
        raise _error(exc) from exc


@router.post('/confirm', dependencies=[Depends(require_project_folder_write_slot)])
def confirm_electrical(project_id: str, request: Confirmation, service=Depends(get_report_authoring_service)):
    try:
        confirm(service,project_id,request.model_dump(),workbook_tables)
        return _state(service,project_id)
    except (ValueError,LookupError,OSError) as exc:
        raise _error(exc) from exc

