"""Exercise local Matrix row/group identity through revision, autosave and confirmation."""

from dataclasses import fields, replace

import pytest

from backend.application.matrix_editor_session_contracts import (
    MatrixEditorSessionConfirmCommand,
    MatrixEditorSessionDraftConflictError,
    MatrixEditorSessionError,
)
from backend.application.matrix_revision_flow_service import (
    CreateMatrixRevisionDraftCommand,
    MatrixRevisionFlowService,
)
from backend.application.project_matrix_draft_persistence_service import ProjectMatrixDraftPersistenceService
from backend.domain.confirmed_matrix_authority_models import ConfirmedMatrixStepTextOverride
from tests.unit.test_matrix_editor_session_service import (
    _ConfirmedStore, _ProjectStore, _build_active_snapshot, _save_command, _service,
)
from tests.unit.test_project_matrix_draft_persistence_service import _DraftStore


class _RevisionDraftStore(_DraftStore):
    def get_by_project_and_base_confirmed_matrix(self, project_id, base_confirmed_matrix_id):
        return next((record for record in self.list_by_project(project_id)
                     if record.base_confirmed_matrix_id == base_confirmed_matrix_id), None)


def _manual_plan():
    base = _build_active_snapshot()
    return replace(
        base,
        groups=(replace(base.groups[0], source_group_snapshot_id=None),),
        rows=(replace(base.rows[0], source_row_snapshot_id=None),),
    )


@pytest.fixture
def editor():
    return _create_editor(_manual_plan())


def _create_editor(active):
    projects, drafts = _ProjectStore(), _RevisionDraftStore()
    revision = MatrixRevisionFlowService(
        project_store=projects, draft_store=drafts, confirmed_store=_ConfirmedStore(active),
    )
    service = _service(
        active=active, source_snapshot=None, draft_store=drafts,
        matrix_revision_flow_service=revision,
        draft_persistence_service=ProjectMatrixDraftPersistenceService(
            project_store=projects, source_store=None, draft_store=drafts,
        ),
    )
    seed = service.get_seed(project_id="P1")
    request = replace(
        _save_command(), groups=seed.editor_draft.groups, rows=seed.editor_draft.rows,
        cells=seed.editor_draft.cells, post_test_buffer_days=seed.post_test_buffer_days,
        planned_test_start_date=seed.planned_test_start_date,
        planned_test_complete_date=seed.planned_test_complete_date,
        estimated_completion_date=seed.estimated_completion_date,
    )
    draft = revision.create_revision_draft(CreateMatrixRevisionDraftCommand("P1"))
    return service, request, draft


def _confirm(service, request, saved=None):
    return service.confirm_session(MatrixEditorSessionConfirmCommand(
        **{item.name: getattr(request, item.name) for item in fields(request)},
        confirmed_by="QA",
        expected_editor_draft_id=saved.editor_draft_id if saved else None,
        expected_saved_payload_signature=saved.saved_payload_signature if saved else None,
    ))


@pytest.mark.parametrize("note", ["Step 1: SN2; Photos optional", "Step 1: inspect housing"])
def test_legacy_step_without_quantity_retains_its_note_on_punctuation_edit(note):
    plan = _manual_plan()
    assert not plan.step_quantities
    service, request, _ = _create_editor(replace(plan, groups=(replace(plan.groups[0], sample_note=note),)))
    row = request.rows[0]
    changed = replace(request, rows=(replace(row, requirement=row.requirement + "."),))
    saved = service.save_editor_draft(changed)
    assert service.get_seed(project_id="P1").editor_draft.groups[0].sample_note == note
    published = _confirm(service, changed, saved).confirmed_snapshot
    assert published.groups[0].sample_note == note
    assert _create_editor(published)[1].groups[0].sample_note == note
    assert not any(q.step_id for q in published.step_quantities)


def test_manual_rows_and_groups_keep_their_clone_ids_across_autosaves_and_reordering(editor):
    service, request, draft = editor
    group, row, cell = request.groups[0], request.rows[0], request.cells[0]
    copy = replace(
        request,
        groups=(replace(group, draft_group_id="local-group", group_key="other"), replace(group, group_order=2)),
        rows=(replace(row, draft_row_id="local-row"), replace(row, row_order=2)),
        cells=(replace(cell, draft_group_id="local-group", draft_row_id="local-row"), cell),
    )
    for edit in (request, copy):
        service.save_editor_draft(edit)
        reopened = service.get_seed(project_id="P1").editor_draft
        assert reopened.rows[-1].draft_row_id == draft.rows[0].draft_row_id
        assert reopened.groups[-1].draft_group_id == draft.groups[0].draft_group_id
    assert reopened.rows[0].draft_row_id != reopened.rows[1].draft_row_id
    assert reopened.groups[0].draft_group_id != reopened.groups[1].draft_group_id
    assert {(item.draft_group_id, item.draft_row_id) for item in reopened.cells} == {
        (group.draft_group_id, row.draft_row_id)
        for group, row in zip(reopened.groups, reopened.rows, strict=True)
    }


def test_unchanged_manual_plan_remains_no_change_before_and_after_autosave(editor):
    service, request, _ = editor
    assert _confirm(service, request).publish_status == "no_change"
    saved = service.save_editor_draft(request)
    assert _confirm(service, request, saved).publish_status == "no_change"
    reopened = service.get_seed(project_id="P1").editor_draft
    restored = replace(request, groups=reopened.groups, rows=reopened.rows, cells=reopened.cells)
    assert _confirm(service, restored, saved).publish_status == "no_change"


def test_reordering_identical_rows_and_renumbering_their_steps_is_a_change():
    plan = _manual_plan()
    second_row = replace(plan.rows[0], row_order=2, confirmed_row_id="cr-2", draft_row_id="dr-2")
    second_cell = replace(
        plan.cells[0], confirmed_cell_id="cc-2", confirmed_row_id="cr-2", draft_row_id="dr-2", cell_value="2",
    )
    service, request, draft = _create_editor(replace(
        plan, rows=plan.rows + (second_row,), cells=plan.cells + (second_cell,),
    ))
    changed = replace(
        request,
        rows=(replace(request.rows[1], row_order=1), replace(request.rows[0], row_order=2)),
        cells=(replace(request.cells[0], cell_value="2"), replace(request.cells[1], cell_value="1")),
    )
    result = _confirm(service, changed, service.save_editor_draft(changed))
    assert result.publish_status == "published"
    assert [row.draft_row_id for row in result.confirmed_snapshot.rows] == [
        draft.rows[1].draft_row_id, draft.rows[0].draft_row_id,
    ]


def test_source_link_still_identifies_unchanged_imported_rows_and_groups():
    service, request, _ = _create_editor(_build_active_snapshot())
    imported = replace(
        request,
        groups=(replace(request.groups[0], draft_group_id="legacy-group"),),
        rows=(replace(request.rows[0], draft_row_id="legacy-row"),),
        cells=(replace(request.cells[0], draft_group_id="legacy-group", draft_row_id="legacy-row"),),
    )
    assert _confirm(service, imported, service.save_editor_draft(imported)).publish_status == "no_change"


def test_partial_editor_preserves_omitted_step_text_on_cloned_manual_rows():
    plan = _manual_plan()
    override = ConfirmedMatrixStepTextOverride(
        confirmed_group_id=plan.groups[0].confirmed_group_id,
        confirmed_row_id=plan.rows[0].confirmed_row_id,
        step_sequence=1, description="Inspect both sides", requirement="",
    )
    service, request, _ = _create_editor(replace(plan, step_text_overrides=(override,)))
    saved = service.save_editor_draft(request)
    assert _confirm(service, request, saved).publish_status == "no_change"
    text, = service.get_seed(project_id="P1").editor_draft.step_text_overrides
    assert (text.description, text.requirement) == ("Inspect both sides", "")


@pytest.mark.parametrize("axis", ["group", "row"])
def test_equal_text_after_delete_and_recreate_requires_saved_replacement(editor, axis):
    service, request, draft = editor
    replacement = {f"draft_{axis}_id": "local-copy"}
    items = getattr(request, f"{axis}s")
    changed = replace(
        request, **{f"{axis}s": (replace(items[0], **replacement),)},
        cells=(replace(request.cells[0], **replacement),),
    )
    with pytest.raises(MatrixEditorSessionDraftConflictError):
        _confirm(service, changed)
    saved = service.save_editor_draft(changed)
    with pytest.raises(MatrixEditorSessionDraftConflictError):
        _confirm(service, request, saved)
    result = _confirm(service, changed, saved)
    assert result.publish_status == "published"
    published = result.confirmed_snapshot
    assert (published.groups[0].draft_group_id == draft.groups[0].draft_group_id) == (axis != "group")
    assert (published.rows[0].draft_row_id == draft.rows[0].draft_row_id) == (axis != "row")


@pytest.mark.parametrize("axis", ["group", "row"])
def test_original_and_clone_cannot_both_claim_the_same_stored_id(editor, axis):
    service, request, draft = editor
    if axis == "row":
        update = replace(request, rows=request.rows + (replace(
            request.rows[0], draft_row_id=draft.rows[0].draft_row_id, row_order=2,
        ),))
    else:
        update = replace(request, groups=request.groups + (replace(
            request.groups[0], draft_group_id=draft.groups[0].draft_group_id, group_key="other", group_order=2,
        ),))
    with pytest.raises(MatrixEditorSessionError, match=f"Duplicate draft {axis} identity"):
        service.save_editor_draft(update)
