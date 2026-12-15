"""Read-only Matrix review. Keep the confirm endpoint as the sole publisher."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.dependencies import get_matrix_editor_session_service, get_session
from backend.api.matrix_editor_preview_request import draft_command
from backend.api.matrix_editor_session_dtos import MatrixEditorSessionDraftSaveRequest
from backend.application.matrix_editor_session_service import (
    MatrixEditorSessionActiveChangedError,
    MatrixEditorSessionNotFoundError,
    MatrixEditorSessionService,
)
from backend.application.matrix_revision_impact import revision_impact
from backend.application.matrix_revision_impact_evidence import revision_evidence
from backend.infrastructure.storage.repositories.project_output_record import ProjectOutputRecordRepository
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from backend.infrastructure.storage.repositories.result_dataset import ResultDatasetRepository

router = APIRouter(tags=["matrix-editor-session"])


@router.post("/api/projects/{project_id}/matrix-editor/session/impact")
def review_matrix_revision(
    project_id: str,
    request: MatrixEditorSessionDraftSaveRequest,
    service: MatrixEditorSessionService = Depends(get_matrix_editor_session_service),
    session: Session = Depends(get_session),
) -> dict:
    try:
        active, draft, quantity_revision, signature = service.revision_inputs(draft_command(project_id, request))
        evidence = revision_evidence(
            active, ProjectOutputRecordRepository(session),
            ReportAuthoringRepository(session), ResultDatasetRepository(session),
        )
        impact = revision_impact(active, draft, evidence, quantity_revision=quantity_revision)
        return {**impact, "review_signature": signature}
    except MatrixEditorSessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MatrixEditorSessionActiveChangedError as exc:
        raise HTTPException(status_code=409, detail={"code": "active_matrix_changed", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
