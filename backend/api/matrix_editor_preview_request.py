"""Use the autosave payload for read-only previews, including edits not yet persisted."""
from backend.api.matrix_editor_session_dtos import MatrixEditorSessionDraftSaveRequest
from backend.api.matrix_editor_session_response_mappers import (
    _to_point_overrides, _to_point_profile, _to_session_cells,
    _to_session_duration_authorities, _to_session_groups, _to_session_rows,
)
from backend.application.matrix_editor_session_contracts import MatrixEditorSessionDraftSaveCommand
from backend.domain.project_matrix_draft_models import ProjectMatrixDraftStepTextOverride


def draft_command(project_id: str, request: MatrixEditorSessionDraftSaveRequest) -> MatrixEditorSessionDraftSaveCommand:
    return MatrixEditorSessionDraftSaveCommand(
        project_id=project_id,
        expected_active_confirmed_matrix_id=request.expected_active_confirmed_matrix_id,
        expected_active_confirmed_revision=request.expected_active_confirmed_revision,
        source_document_path=request.source_document_path,
        source_document_name=request.source_document_name,
        source_format=request.source_format,
        source_import_id=request.source_import_id,
        source_snapshot_id=request.source_snapshot_id,
        groups=_to_session_groups(request.groups),
        rows=_to_session_rows(request.rows),
        cells=_to_session_cells(request.cells),
        point_profile=_to_point_profile(request.point_profile),
        point_overrides=_to_point_overrides(request.point_overrides),
        step_text_overrides=(tuple(ProjectMatrixDraftStepTextOverride(**item.model_dump())
                                   for item in request.step_text_overrides)
                             if request.step_text_overrides is not None else None),
        duration_authorities=_to_session_duration_authorities(request.duration_authorities),
        pre_test_buffer_days=request.pre_test_buffer_days,
        post_test_buffer_days=request.post_test_buffer_days,
        sample_received_date=request.sample_received_date,
        planned_test_start_date=request.planned_test_start_date,
        planned_test_complete_date=request.planned_test_complete_date,
        estimated_completion_date=request.estimated_completion_date,
    )
