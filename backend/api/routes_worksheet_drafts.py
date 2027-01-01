"""Chapter 6 row revisions use the registry write guard, never the file-writing routes."""
import logging
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from backend.api.dependencies import get_worksheet_drafts, get_measurement_store
from backend.api.report_edit_diagnostics import report_edit_stage
from backend.application.report_authoring.measurement_summary import recover
from backend.api.project_registry_access_guard import require_registry_write_access
from backend.api.project_folder_write_guard import require_project_folder_write_slot
from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.application.report_authoring.worksheet_batch import save_batch
from backend.application.report_authoring.worksheet_drafts import WorksheetLocked
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.domain.results_worksheet import MAX_WORKSHEET_CELL_LENGTH


router = APIRouter(prefix='/worksheet')
# Some FastAPI versions preserve nested routers as a wrapper. The registry
# scanner then cannot see these POSTs when it walks the parent router.
_WRITES = [Depends(require_registry_write_access)]

Identity = Annotated[str, Field(min_length=1, max_length=256)]
Cell = Annotated[str, Field(max_length=MAX_WORKSHEET_CELL_LENGTH)]
Original = Annotated[str, Field(max_length=65536)]


class QuickFill(BaseModel):
    model_config = ConfigDict(extra='forbid')

    revision: int = Field(ge=0, strict=True)
    management_revision: int = Field(ge=0, strict=True)
    scope: str = Field(pattern=r'^[0-9a-f]{64}$')
    review_token: str = Field(pattern=r'^[0-9a-f]{64}$')
    field: Literal['result', 'comment', 'retained']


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
    quick_fill: QuickFill | None = None
    comment_edited: Literal[True] | None = None
    current_execution: Literal[True] | None = None
    customer_exemption: str | None = Field(default=None, max_length=500)
    merge_token: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')


class WorksheetEdit(DraftEdit):
    result_selected: Literal[True] | None = None
    comment_continues: bool | None = Field(default=None, strict=True)
    applicability: Literal['exclude', 'restore'] | None = None
    exclusion_reason: str | None = Field(default=None, max_length=2000)


class DetailReference(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['table', 'figure', 'source']
    id: Identity
    label: Cell
    section: str | None = Field(default=None, max_length=500)


class ExecutionDetail(BaseModel):
    model_config = ConfigDict(extra='forbid')
    detail_id: UUID
    test: Cell
    method: Cell
    condition: Cell
    samples: Cell | None = None
    requirement: Cell
    description: Cell
    result: Cell
    comment: Cell
    done: bool = Field(strict=True)
    auto_comment: bool | None = Field(default=None, strict=True)
    exclusion_reason: str | None = Field(default=None, max_length=2000)
    customer_exemption: str | None = Field(default=None, max_length=500)
    references: list[DetailReference] | None = None


class DetailWrite(BaseModel):
    model_config = ConfigDict(extra='forbid')
    matrix_id: Identity
    matrix_revision: int = Field(ge=1, strict=True)
    group_id: Identity
    row_id: Identity
    step_token: Identity
    expected_version: int = Field(ge=0, strict=True)
    request_id: UUID
    execution_details: list[ExecutionDetail]
    adopt_into: UUID | None = None
    original_into: UUID | None = None
    original_result: Original | None = None
    original_comment: Original | None = None
    original_condition: Original | None = None
    expected_done: bool | None = Field(default=None, strict=True)
    expand_record: bool | None = Field(default=None, strict=True)


class TestedObservation(DraftEdit):
    outcome: Literal['pass', 'fail', 'not_applicable'] | None = None
    reviewed: bool | None = Field(default=None, strict=True)
    source_token: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')


class ConfirmObservation(DraftEdit):
    review_token: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    outcome: Literal['pass', 'fail', 'not_applicable', 'pending']
    confirmed_by: str = Field(min_length=1, max_length=120)


class TestingScope(BaseModel):
    model_config = ConfigDict(extra='forbid')

    revision: int = Field(ge=0, strict=True)
    management_revision: int = Field(ge=0, strict=True)
    scopes: dict[Identity, Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]]


class WorksheetBatch(BaseModel):
    model_config = ConfigDict(extra='forbid')

    batch_id: UUID
    review_token: str = Field(pattern=r'^[0-9a-f]{64}$')
    action: Literal['save', 'suggest', 'remove', 'confirm', 'accept', 'revoke', 'undo']
    undo_batch_id: UUID | None = None
    group_accept: bool | None = Field(default=None, strict=True)
    testing: TestingScope | None = None
    confirmed_by: str | None = Field(default=None, max_length=120)
    rows: list[DraftEdit] = Field(min_length=1, max_length=1000)


class ConfirmTested(BaseModel):
    model_config = ConfigDict(extra='forbid')

    matrix_id: Identity
    group_id: Identity
    request_id: UUID
    mode: Literal['row', 'group']
    revision: int = Field(ge=0, strict=True)
    management_revision: int = Field(ge=0, strict=True)
    scope: str = Field(pattern=r'^[0-9a-f]{64}$')
    review_token: str = Field(pattern=r'^[0-9a-f]{64}$')
    confirmed_by: str = Field(min_length=1, max_length=120)
    rows: list[TestedObservation] = Field(min_length=1, max_length=1000)


class RetainedCell(BaseModel):
    model_config = ConfigDict(extra='forbid')
    row_id: Identity
    step_token: Identity


class TestedCommand(BaseModel):
    model_config = ConfigDict(extra='forbid')

    current_execution: Literal[True] | None = None
    preserve_values: Literal[True] | list[RetainedCell] | None = None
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


@router.get('/quick-check')
def check_quick_fill(project_id: str, matrix_id: Identity, group_id: Identity, row_id: Identity,
                     step_token: Identity, response: Response,
                     restore_version: Annotated[int | None, Query(ge=0)] = None,
                     service=Depends(get_worksheet_drafts)):
    from backend.application.report_authoring.worksheet_eligibility import quick_check

    response.headers['Cache-Control'] = 'no-store'
    try:
        return _request(quick_check, service, project_id, matrix_id,
                        dict(group_id=group_id, row_id=row_id, step_token=step_token),
                        restore_version=restore_version)
    except HTTPException as exc:
        # Export bounded failure evidence only. Never log step identities or observations.
        logging.getLogger('connlab.operations').info(
            'operation=worksheet_quick_check stage=verify_eligibility type=%s status_code=%s',
            type(exc.__cause__).__name__, exc.status_code)
        exc.headers = {**(exc.headers or {}), 'Cache-Control': 'no-store'}
        raise


@router.post('/tested-confirm', dependencies=_WRITES)
def confirm_tested_rows(request: Request, project_id: str, command: ConfirmTested,
                        service=Depends(get_worksheet_drafts)):
    from backend.application.report_authoring.tested_confirmation import confirm_tested
    from backend.shared.operation_diagnostics import operation, stage

    with operation('worksheet_confirm_tested', operation_id=str(command.request_id), project_id=project_id):
        saved = _request(confirm_tested, service, project_id, command.model_dump(mode='json', exclude_none=True))
        with stage('commit_confirmation'):
            return _receipt(request, project_id, saved)


@router.post('/tested', dependencies=_WRITES)
def update_tested_progress(request: Request, project_id: str, command: TestedCommand,
                           service=Depends(get_worksheet_drafts)):
    from backend.application.report_authoring.step_execution import change_progress

    # An explicitly null row must never expand into a whole-group request.
    payload = command.model_dump(mode='json', exclude_unset=True)
    current = payload.pop('current_execution', False)
    preserve = payload.pop('preserve_values', False)
    saved = _request(change_progress, service, project_id, payload, current_execution=current,
                     preserve_values=preserve)
    return _receipt(request, project_id, saved)


@router.get('/detail-references')
def detail_references(project_id: str, response: Response, matrix_id: Identity, group_id: Identity,
                      row_id: Identity, step_token: Identity, service=Depends(get_worksheet_drafts),
                      store=Depends(get_measurement_store)):
    from backend.application.report_authoring.detail_references import available
    response.headers['Cache-Control'] = 'no-store'
    return _request(available, service, store, project_id, dict(
        matrix_id=matrix_id, group_id=group_id, row_id=row_id, step_token=step_token))


@router.post('/details', dependencies=_WRITES)
def save_execution_details(request: Request, project_id: str, edit: DetailWrite,
                           service=Depends(get_worksheet_drafts), store=Depends(get_measurement_store)):
    from backend.application.report_authoring.execution_details import save_details
    with report_edit_stage('save_execution_details', 'save_details'):
        saved = _request(save_details, service, store, project_id, edit.model_dump(mode='json', exclude_none=True))
    with report_edit_stage('save_execution_details', 'commit_details'):
        return _receipt(request, project_id, saved)


@router.post('/drafts', dependencies=_WRITES)
def save_worksheet(request: Request, project_id: str, edit: WorksheetEdit, service=Depends(get_worksheet_drafts)):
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
    from backend.shared.operation_diagnostics import operation, stage

    with operation('worksheet_apply', operation_id=str(command.request_id), project_id=project_id):
        with stage('adopt_confirmed_results'):
            result = _request(apply, service, project_id, command.model_dump(mode='json'))
        with stage('commit_receipt'):
            return _receipt(request, project_id, result)
