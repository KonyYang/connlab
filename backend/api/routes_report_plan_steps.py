"""Apply a scoped plan change from a generated report using Matrix's transaction."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.api.dependencies import (get_matrix_editor_session_service, get_project_schedule_service,
                                      get_report_authoring_service, get_session)
from backend.api.report_edit_diagnostics import report_edit_stage
from backend.application.report_authoring.summary_workspace import (
    check_plan_projection, check_plan_source, report_coordinates, report_plan_blocker,
)
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.api.lifecycle_errors import lifecycle_guard_not_found, lifecycle_readonly_conflict
from backend.application.matrix_editor_session_contracts import (
    MatrixConditionChange, MatrixEditorSessionActiveChangedError, MatrixEditorSessionDraftConflictError,
    MatrixEditorSessionNotFoundError,
)
from backend.application.project_lifecycle_write_guard import (
    ProjectLifecycleReadonlyError, ProjectLifecycleWriteGuardNotFoundError,
)
from backend.application.project_schedule_service import (
    ProjectScheduleConflictError, ProjectScheduleProjectNotFoundError, ProjectScheduleReadinessError,
)

router = APIRouter(tags=['matrix-editor-session'])
_PATH = '/api/projects/{project_id}/matrix-editor/session/report-steps'


class PlanChange(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    matrix_id: str
    revision: int = Field(ge=1)
    report_revision: int = Field(ge=0)
    report_output_id: str
    action: Literal['insert', 'move', 'edit', 'remove']
    step_ids: list[str] = Field(default_factory=list)
    group_id: str | None = None
    position: int | None = Field(default=None, ge=1)
    test: str | None = None
    method: str | None = None
    condition: str | None = None
    requirement: str | None = None
    description: str | None = None
    condition_action: Literal['correct', 'retest'] | None = None
    condition_token: str | None = None


@router.get(_PATH)
def plan(project_id: str, editor=Depends(get_matrix_editor_session_service),
         report=Depends(get_report_authoring_service)):
    try:
        data = editor.report_plan(project_id)
        state = report.repository.get(project_id)
        data.update(report_coordinates(state))
        if not data.get('blocked') and (reason := report_plan_blocker(state)):
            data['blocked'] = reason
        return data
    except MatrixEditorSessionNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post(_PATH)
def apply(project_id: str, request: PlanChange, editor=Depends(get_matrix_editor_session_service),
          schedule=Depends(get_project_schedule_service), session: Session = Depends(get_session),
          report=Depends(get_report_authoring_service)):
    action = 'report_step_' + request.action
    try:
        with session.begin_nested():
            with report_edit_stage(action, 'publish_matrix'):
                schedule.verify_legacy_revision(project_id, expected_revision_id=None, expected_fingerprint=None)
                change = request.model_dump(exclude_none=True)
                result = editor.apply_report_step(project_id, change,
                                                  check_source=lambda: check_plan_source(report, project_id, change))
            with report_edit_stage(action, 'check_report_chapters'):
                result.update(check_plan_projection(report, project_id))
            return result
    except MatrixConditionChange as exc:
        raise HTTPException(409, dict(code='matrix_condition_change', message=str(exc),
                                      steps=exc.steps, change_token=exc.token)) from exc
    except ProjectLifecycleWriteGuardNotFoundError as exc:
        raise lifecycle_guard_not_found(exc) from exc
    except ProjectLifecycleReadonlyError as exc:
        raise lifecycle_readonly_conflict(exc) from exc
    except (MatrixEditorSessionNotFoundError, ProjectScheduleProjectNotFoundError) as exc:
        raise HTTPException(404, str(exc)) from exc
    except (MatrixEditorSessionActiveChangedError, MatrixEditorSessionDraftConflictError,
            ProjectScheduleConflictError, ReportAuthoringConflict) as exc:
        raise HTTPException(409, str(exc)) from exc
    except (ProjectScheduleReadinessError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
