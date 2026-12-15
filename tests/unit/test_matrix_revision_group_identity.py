"""A recreated manual group cannot inherit old evidence through revision comparisons."""

from dataclasses import replace

import pytest

from backend.application.matrix_editor_session_contracts import MatrixEditorSessionDraftSaveCommand
from backend.application.matrix_editor_session_projection import _build_editor_draft_from_active
from backend.application.matrix_revision_impact import revision_impact
from backend.application.matrix_revision_impact_evidence import RevisionEvidence
from tests.unit.test_matrix_editor_session_service import _build_active_snapshot


def _comparison(*, new_id, new_key="manual_group_1", snapshot="sms-1", source=None):
    active = _build_active_snapshot()
    group = replace(active.groups[0], group_key="manual_group_1", group_label="Gd", source_group_snapshot_id=None)
    active = replace(active, groups=(group,))
    editor = _build_editor_draft_from_active(active)
    draft = MatrixEditorSessionDraftSaveCommand(
        project_id="P1", expected_active_confirmed_matrix_id="cmv-1", expected_active_confirmed_revision=1,
        source_import_id=None, source_snapshot_id=snapshot, source_document_path=None,
        source_document_name=None, source_format=None,
        groups=(replace(editor.groups[0], draft_group_id=new_id, group_key=new_key,
                        source_group_snapshot_id=source),),
        rows=(replace(editor.rows[0], condition="New condition"),),
        cells=(replace(editor.cells[0], draft_group_id=new_id),),
        post_test_buffer_days="0", planned_test_start_date="2026-09-01",
        planned_test_complete_date="2026-09-01", estimated_completion_date="2026-09-01",
    )
    evidence = RevisionEvidence(links={("cg-1", "cr-1", "1"): ["previous Word"]})
    return revision_impact(active, draft, evidence)


@pytest.mark.parametrize("new_id", ["cloned", "dg-1"])
def test_manual_group_uses_same_snapshot_unique_key_for_definitions_only(new_id):
    review = _comparison(new_id=new_id)
    change, = review["changes"]
    assert change["fields"] == [{"kind": "Condition", "before": "10x min magnification", "after": "New condition"}]
    assert change["links"] == []
    assert "Gd" in str(review["warnings"])


@pytest.mark.parametrize("change", [
    {"new_key": "manual_group_2"}, {"snapshot": "new-snapshot"}, {"source": "other-origin"},
])
def test_recycled_draft_group_id_with_different_origin_does_not_match(change):
    review = _comparison(new_id="dg-1", **change)
    by_kind = {item["fields"][0]["kind"]: item for item in review["changes"] if item["step"]}
    assert by_kind["Added"]["links"] == []
    assert by_kind["Removed"]["links"] == ["previous Word"]
