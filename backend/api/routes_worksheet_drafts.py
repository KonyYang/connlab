"""Chapter 6 row revisions use the registry write guard, never the file-writing routes."""
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from backend.api.dependencies import get_worksheet_drafts, get_measurement_store
from backend.application.report_authoring.measurement_summary import recover
from backend.api.project_registry_access_guard import require_registry_write_access
from backend.api.project_folder_write_guard import require_project_folder_write_slot
from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.application.report_authoring.worksheet_batch import save_batch
from backend.application.report_authoring.worksheet_drafts import WorksheetLocked
from backend.domain.report_authoring import ReportAuthoringConflict


router = APIRouter(prefix='/worksheet')
# Some FastAPI versions preserve nested routers as a wrapper. The registry
# scanner then cannot see these POSTs when it walks the parent router.
_WRITES = [Depends(require_registry_write_access)]

Identity = Annotated[str, Field(min_length=1, max_length=256)]
Cell = Annotated[str, Field(max_length=16384)]
Original = Annotated[str, Field(max_length=65536)]


class DraftEdit(BaseModel):
    model_config = ConfigDict(extra='forbid')

    matrix_id: Identity
    group_id: Identity
    row_id: Identity
    step_token: Identity
    expected_version: int = Field(ge=0, strict=True)
    request_id: UUID
    result: Cell
    comment: Cell
    observation: Cell
    observation_mode: Literal['result', 'separate'] | None = None
    basis: str = Field(pattern=r'^(?:none|[0-9a-f]{64})$')
    base_result: Original
    base_comment: Original


class ConfirmObservation(DraftEdit):
    review_token: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    outcome: Literal['pass', 'fail', 'not_applicable', 'pending']
    confirmed_by: str = Field(min_length=1, max_length=120)


class WorksheetBatch(BaseModel):
    model_config = ConfigDict(extra='forbid')

    batch_id: UUID
    review_token: str = Field(pattern=r'^[0-9a-f]{64}$')
    action: Literal['save', 'suggest', 'remove', 'confirm', 'accept', 'revoke', 'undo']
    undo_batch_id: UUID | None = None
    group_accept: bool | None = Field(default=None, strict=True)
    confirmed_by: str | None = Field(default=None, max_length=120)
    rows: list[DraftEdit] = Field(min_length=1, max_length=1000)


class TestedCommand(BaseModel):
    model_config = ConfigDict(extra='forbid')

    matrix_id: Identity
    group_id: Identity
    request_id: UUID
    revision: int = Field(ge=0, strict=True)
    action: Literal['test', 'clear', 'undo']
    row_id: Identity | None = None
    step_token: Identity | None = None
    undo_request_id: UUID | None = None
    scope: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')


def _request(action, *args, **kwargs):
    try:
        return action(*args, **kwargs)
    except WorksheetLocked as exc:
        raise HTTPException(423, str(exc)) from exc
    except (ReportAuthoringConflict, CurrentReportFileConflictError) as exc:
        raise HTTPException(409, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, 'Project not found.') from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(503, 'The worksheet is unavailable. Keep your edits and retry.') from exc


@router.get('/check')
def check_worksheet(project_id: str, matrix_id: str, response: Response,
                    service=Depends(get_worksheet_drafts),
                    store=Depends(get_measurement_store)):
    from backend.application.report_authoring.worksheet_adoption import worksheet_check

    response.headers['Cache-Control'] = 'no-store'
    return _request(worksheet_check, service, store, project_id, matrix_id)


@router.get('/drafts')
def worksheet_drafts(project_id: str, matrix_id: str, response: Response, overview: bool = False,
                     service=Depends(get_worksheet_drafts),
                     store=Depends(get_measurement_store)):
    response.headers['Cache-Control'] = 'no-store'
    from backend.application.report_authoring.worksheet_adoption import project_drafts

    result = _request(recover, service, store, project_id, matrix_id, overview)
    return _request(project_drafts, service, result, overview=overview)


def _receipt(request, project_id, saved):
    # Commit within the write guard, before FastAPI serializes the response.
    statuses = request.state.finish_project_write(verify_replay=True)
    if project_id in statuses:
        return dict(saved, snapshot_failed=statuses[project_id])
    return saved


@router.get('/tested')
def tested_progress(project_id: str, matrix_id: Identity, response: Response,
                    service=Depends(get_worksheet_drafts)):
    from backend.application.report_authoring.step_execution import progress

    response.headers['Cache-Control'] = 'no-store'
    return _request(progress, service, project_id, matrix_id)


@router.post('/tested', dependencies=_WRITES)
def update_tested_progress(request: Request, project_id: str, command: TestedCommand,
                           service=Depends(get_worksheet_drafts)):
    from backend.application.report_authoring.step_execution import change_progress

    # An explicitly null row must never expand into a whole-group request.
    saved = _request(change_progress, service, project_id, command.model_dump(mode='json', exclude_unset=True))
    return _receipt(request, project_id, saved)


@router.post('/drafts', dependencies=_WRITES)
def save_worksheet(request: Request, project_id: str, edit: DraftEdit, service=Depends(get_worksheet_drafts)):
    saved = _request(service.save, project_id, edit.model_dump(mode='json', exclude_none=True))
    return _receipt(request, project_id, saved)


@router.post('/confirm', dependencies=_WRITES)
def confirm_observation(request: Request, project_id: str, edit: ConfirmObservation, service=Depends(get_worksheet_drafts)):
    saved = _request(service.save, project_id, edit.model_dump(mode='json', exclude_none=True), confirm=True)
    return _receipt(request, project_id, saved)


@router.post('/batch', dependencies=_WRITES)
def batch(request: Request, project_id: str, command: WorksheetBatch, service=Depends(get_worksheet_drafts)):
    saved = _request(save_batch, service, project_id, command.model_dump(mode='json', exclude_none=True))
    return _receipt(request, project_id, saved)


@router.post('/snapshot-retry', dependencies=_WRITES)
def retry_snapshot(request: Request, project_id: str):
    statuses = request.state.finish_project_write(retry_snapshot=True)
    return {'snapshot_failed': statuses.get(project_id, True)}


class WorksheetApply(BaseModel):
    model_config = ConfigDict(extra='forbid')
    matrix_id: Identity
    token: str = Field(pattern=r'^[0-9a-f]{64}$')
    plan_id: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    manual_review: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    request_id: UUID


@router.get('/write-preview')
def preview_results(project_id: str, matrix_id: Identity, token: str, response: Response,
                    manual_review: str | None = None, service=Depends(get_worksheet_drafts)):
    from backend.application.report_authoring.worksheet_publish import preview
    response.headers['Cache-Control'] = 'no-store'
    return _request(preview, service, project_id, matrix_id, token, manual_review)


@router.post('/apply', dependencies=[Depends(require_project_folder_write_slot), *_WRITES])
def apply_results(request: Request, project_id: str, command: WorksheetApply, service=Depends(get_worksheet_drafts)):
    from backend.application.report_authoring.worksheet_publish import apply
    result = _request(apply, service, project_id, command.model_dump(mode='json'))
    return _receipt(request, project_id, result)
