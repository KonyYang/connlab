"""Project Word operations. Clients identify versions, never filesystem paths."""
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from backend.api.dependencies import get_report_authoring_service, get_session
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


@router.post('/{action}', dependencies=write)
def version_action(project_id: str, action: Literal['begin','create','migrate','folder','backup','preview','restore'],
                   request: VersionAction, service=Depends(get_report_authoring_service)):
    from .routes_report_authoring import _state, _error, get_working_report_preparation
    from backend.application.report_authoring.first_report import begin, StandardStart
    try:
        if action == 'begin':
            begin(get_working_report_preparation(service), project_id, StandardStart(request.expected_revision))
        elif action == 'create':
            service.live.create(project_id, request.expected_revision, request.creation_review)
        else:
            service.live.action(project_id, action, request.expected_revision, request.output_id)
        return _state(service, project_id)
    except errors as exc:
        raise _error(exc) from exc
