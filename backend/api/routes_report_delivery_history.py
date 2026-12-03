"""Open the verified Word pair belonging to a completed project delivery."""
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from backend.api.dependencies import get_report_authoring_service
from backend.api.routes_report_authoring import _error
from backend.application.current_report_update_service import CurrentReportFileConflictError

router = APIRouter(prefix='/api/projects/{project_id}/report-workspace/authoring/delivery/history')


@router.get('')
def history(project_id: str, service=Depends(get_report_authoring_service)):
    try:
        return service.delivery.history(project_id)
    except (LookupError, ValueError, OSError, CurrentReportFileConflictError) as exc:
        raise _error(exc) from exc


@router.get('/{operation_id}/{role}')
def open_file(project_id: str, operation_id: str, role: Literal['internal', 'customer'],
              service=Depends(get_report_authoring_service)):
    try:
        name, data = service.delivery.history_file(project_id, operation_id, role)
        return Response(data, media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            headers={'Content-Disposition': "attachment; filename*=UTF-8''" + quote(name, safe='')})
    except (LookupError, ValueError, OSError, CurrentReportFileConflictError) as exc:
        raise _error(exc) from exc
