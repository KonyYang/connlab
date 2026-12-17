"""Chapter 6 measurement operations share the worksheet's project transaction."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from backend.api.dependencies import get_worksheet_drafts, get_measurement_store
from backend.api.routes_worksheet_drafts import _request, _receipt, _WRITES, Identity
from backend.application.report_authoring.measurement_review import Review, import_files, readings, submit
from backend.infrastructure.office.report_authoring.measurement_workbook import measurement_tables


router = APIRouter(prefix='/worksheet/import')


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class InventoryItem(Strict):
    relative_path: str = Field(min_length=1, max_length=4096)
    file_token: Identity


class Selection(Strict):
    root_token: str = Field(default='', max_length=512)
    source_ids: list[Identity] = Field(default_factory=list, max_length=100)
    items: list[InventoryItem] = Field(default_factory=list, max_length=100)


class Choice(Strict):
    id: Identity
    target_id: str = Field(max_length=128)
    reason: str = Field(max_length=4096)
    observation: Literal['', 'no_breakdown', 'breakdown']
    verify_scope: bool = Field(strict=True)
    allocation: int = Field(default=0, strict=True, ge=0, le=50000)
    specimens: list[Identity] = Field(default_factory=list, max_length=50000)
    excluded: bool = Field(default=False, strict=True)
    magnitude: bool = Field(default=False, strict=True)
    button: Literal['', 'pressed', 'released'] = ''
    force_observation: str = Field(default='', max_length=4096)
    sample_map: dict[Identity, Identity] = Field(default_factory=dict, max_length=50000)
    part_assignment: Literal['', 'peak_board', 'peak_cable'] = ''
    hold_field: Literal['', 'end', 'end1'] = ''


class Command(Strict):
    matrix_id: Identity
    token: str = Field(max_length=2000000)
    request_id: UUID
    rows: list[Choice] = Field(max_length=5000)
    selected: list[Identity] = Field(max_length=5000)
    leader: str = Field(max_length=120)


@router.get('')
def review(project_id: str, matrix_id: str, response: Response, ws=Depends(get_worksheet_drafts),
           store=Depends(get_measurement_store)):
    response.headers['Cache-Control'] = 'no-store'
    return _request(lambda: Review(ws, store, project_id, matrix_id).view())


@router.get('/inventory')
def inventory(project_id: str, response: Response, ws=Depends(get_worksheet_drafts)):
    response.headers['Cache-Control'] = 'no-store'
    return _request(ws.authoring.inventory.scan, project_id)


@router.get('/blocks/{key}')
def block(project_id: str, matrix_id: str, key: str, response: Response, ws=Depends(get_worksheet_drafts),
          store=Depends(get_measurement_store)):
    response.headers['Cache-Control'] = 'no-store'
    return _request(readings, ws, store, project_id, matrix_id, key)


def _files(files, selection):
    try:
        chosen = Selection.model_validate_json(selection).model_dump()
    except ValueError as exc:
        raise ValueError('Check the selected source identifiers.') from exc
    if len(files) + len(chosen['items']) + len(chosen['source_ids']) > 100:
        raise ValueError('Import up to 100 files at once.')
    return ((f.filename, f.file.read(220*1024*1024+1)) for f in files), chosen


@router.post('/sources', dependencies=_WRITES)
def sources(request: Request, project_id: str, request_id: UUID = Form(...), matrix_id: str = Form(...),
            files: list[UploadFile] = File(default=[]), selection: str = Form('{}'),
            ws=Depends(get_worksheet_drafts), store=Depends(get_measurement_store)):
    uploads, chosen = _request(_files, files, selection)
    response = _request(import_files, ws, store, measurement_tables, project_id, matrix_id,
                        str(request_id), uploads, chosen)
    return _receipt(request, project_id, response)


@router.post('/preview')
def preview(project_id: str, command: Command, ws=Depends(get_worksheet_drafts), store=Depends(get_measurement_store)):
    return _request(submit, ws, store, project_id, 'preview', command.model_dump(mode='json'))


@router.post('/review', dependencies=_WRITES)
def save(request: Request, project_id: str, command: Command, ws=Depends(get_worksheet_drafts),
         store=Depends(get_measurement_store)):
    result = _request(submit, ws, store, project_id, 'review', command.model_dump(mode='json'))
    return _receipt(request, project_id, result)


@router.post('/confirm', dependencies=_WRITES)
def confirm(request: Request, project_id: str, command: Command, ws=Depends(get_worksheet_drafts),
            store=Depends(get_measurement_store)):
    result = _request(submit, ws, store, project_id, 'confirm', command.model_dump(mode='json'))
    return _receipt(request, project_id, result)
