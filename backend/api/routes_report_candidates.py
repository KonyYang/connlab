"""Read-only report discovery and explicit snapshot retention."""
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from backend.api.dependencies import get_report_authoring_service
from backend.api.project_folder_write_guard import require_project_folder_write_slot
from backend.api.routes_project_library import get_configured_library
from backend.application.report_authoring.report_candidates import ReportCandidates
from backend.infrastructure.office.report_authoring.candidate_word import CandidateWord


router = APIRouter()
Scope = Literal['project', 'library']


def candidates(authoring=Depends(get_report_authoring_service), library=Depends(get_configured_library)):
    return ReportCandidates(authoring, library.store, CandidateWord(library.files))


class RetainCandidate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    scope: Scope
    candidate_id: str = Field(pattern=r'^[0-9a-f]{64}\.[0-9a-f]{64}$')
    expected_revision: int = Field(ge=0)
    for_content_review: bool = False


@router.get('/report-candidates')
def search(project_id: str, scope: Scope, product_series: str = Query('', max_length=256),
           test_type: str = Query('', max_length=256), standard: str = Query('', max_length=256),
           report_number: str = Query('', max_length=128), offset: int = Query(0, ge=0),
           limit: int = Query(20, ge=1, le=100), service=Depends(candidates)):
    from backend.api.routes_report_authoring import _error

    try:
        return service.search(project_id, scope, product_series=product_series, test_type=test_type,
                              standard=standard, report_number=report_number, offset=offset, limit=limit)
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc


@router.post('/report-candidates/retain', dependencies=[Depends(require_project_folder_write_slot)])
def retain(project_id: str, request: RetainCandidate, service=Depends(candidates)):
    from backend.api.routes_report_authoring import _error

    try:
        return service.retain(project_id, **request.model_dump())
    except (LookupError, ValueError, OSError) as exc:
        raise _error(exc) from exc
