"""Project Word operations using versions and verified names within the registered folder."""
import logging
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from backend.api.dependencies import get_report_authoring_service, get_session, get_settings
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from backend.api.project_folder_write_guard import require_project_folder_write_slot
from backend.application.current_report_update_service import CurrentReportFileConflictError

router = APIRouter(prefix='/live')
write = [Depends(require_project_folder_write_slot)]
errors = (LookupError, ValueError, OSError, CurrentReportFileConflictError)


def require_legacy_report(project_id: str, session=Depends(get_session)):
    if ReportAuthoringRepository(session).get(project_id).live is not None:
        raise HTTPException(409, 'This project uses Report Workbench. Refresh it and edit the current report there.')


class VersionAction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(ge=0)
    output_id: str = ''
    creation_review: str = Field(default='', max_length=64)


@router.get('/status')
def status(project_id: str, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _error
    try:
        return service.live.status(service.repository.get(project_id))
    except errors as exc:
        raise _error(exc) from exc


@router.post('/sync', dependencies=write)
def sync(project_id: str, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _state, _error
    try:
        service.live.sync(project_id)
        return _state(service, project_id)
    except errors as exc:
        raise _error(exc) from exc


class PickSource(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(ge=0)


def _pick_document(request: PickSource, session=Depends(get_session), settings=Depends(get_settings)):
    from sqlalchemy.orm import Session
    from .routes_project_library import get_configured_library
    from backend.infrastructure.files.windows_project_folder_dialog import pick_report_source

    # Release the catalog read before waiting for the operator. The write guard
    # and the revision check run only after the native dialog returns.
    with Session(session.get_bind()) as reader:
        roots = get_configured_library(reader, settings).store.roots
        directories = [path for _, path, enabled in roots if enabled]
    try:
        return request.expected_revision, pick_report_source(directories)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        logging.getLogger(__name__).exception('Historical report selection failed')
        raise HTTPException(503, 'Cannot select or read the report. Check access or use … → Advanced import.') from exc


@router.post('/pick-source')
def pick_source(project_id: str, selection=Depends(_pick_document), guard=Depends(require_project_folder_write_slot),
                service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _state, _error, get_working_report_preparation
    revision, document = selection
    if document is None:
        return None
    try:
        result = get_working_report_preparation(service).historical_preview(project_id, revision, *document)
        return {**result, 'state': _state(service, project_id)}
    except errors as exc:
        raise _error(exc) from exc


class RelinkReport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(ge=0)
    file_name: str = Field(min_length=1, max_length=255)
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


@router.get('/relink-candidates')
def relink_candidates(project_id: str, expected_revision: int = Query(ge=0),
                      service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _error
    try:
        return {'candidates': service.live.relink_candidates(project_id, expected_revision)}
    except errors as exc:
        raise _error(exc) from exc


@router.post('/relink', dependencies=write)
def relink(project_id: str, request: RelinkReport, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _state, _error
    try:
        service.live.relink(project_id, request.expected_revision, request.file_name, request.sha256)
        return _state(service, project_id)
    except errors as exc:
        raise _error(exc) from exc


@router.post('/{action}', dependencies=write)
def version_action(project_id: str, action: Literal['begin','create','migrate','folder','backup','preview','restore'],
                   request: VersionAction, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _state, _error, get_working_report_preparation
    from backend.application.report_authoring.first_report import begin, ReportStart
    try:
        if action == 'begin':
            begin(get_working_report_preparation(service), project_id, ReportStart(request.expected_revision))
        elif action == 'create':
            service.live.create(project_id, request.expected_revision, request.creation_review)
        else:
            service.live.action(project_id, action, request.expected_revision, request.output_id)
        return _state(service, project_id)
    except errors as exc:
        raise _error(exc) from exc
