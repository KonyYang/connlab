"""Exercise a single active plan through the editor in a disposable project library."""
import pytest
from sqlalchemy import func, select

from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixVersionModel as Matrix
from backend.infrastructure.storage.models_project_matrix_draft import ProjectMatrixDraftRecordModel as Scratch
from backend.infrastructure.storage.models_report_authoring import StepExecutionRevisionModel as Event
from backend.infrastructure.storage.repositories.current_matrix import enable_current_copy
from tests.integration.test_matrix_editor_session_api import _valid_matrix_dates
from tests.integration.test_current_matrix_steps import (
    DRAFTS, EDITOR, TESTED, command, confirm_response, edit, editor, ok, publish, reorder, snapshot, target,
)


def test_current_matrix_single_root_preserves_only_matching_steps(editor):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, 'P1')
    root = snapshot(factory)
    first = target(root, 1)
    temp = target(root, 3)
    ok(client.post(DRAFTS, json=edit(**first, comment='Fail', result='Cracked', observation='Separate note')))
    ok(client.post(TESTED, json=command(0, **first)))
    publish(client, reorder)
    for condition in ('500 A', '450 A'):
        publish(client, lambda data: data['rows'][2].update(condition=condition))
        current = snapshot(factory)
        assert target(current, 3)['row_id'] != temp['row_id']
        assert current.version.confirmed_matrix_id == first['matrix_id']
        with factory() as db:
            assert db.scalar(select(func.count()).select_from(Matrix)) == 1
            assert db.scalar(select(func.count()).select_from(Event)) == 0
            assert db.scalar(select(func.count()).select_from(Scratch)) <= 2
        params = dict(matrix_id=first['matrix_id'])
        row, = ok(client.get(DRAFTS, params=params))['rows']
        assert (row['step_token'], row['result'], row['comment'], row['observation']) == (
            '2', 'Cracked', 'Fail', 'Separate note')
        progress = ok(client.get(TESTED, params=params))
        assert [r['step_token'] for r in progress['rows'] if r['effective_tested']] == ['2']
    assert client.post(DRAFTS, json=edit(**temp, result='35')).status_code == 409
    assert client.post(TESTED, json=command(0, **temp)).status_code == 409
    moved = target(current, 2)
    assert progress['revision'] == 1
    assert client.post(TESTED, json=command(0, 'clear', **moved, current_execution=True)).status_code == 409
    ok(client.post(TESTED, json=command(progress['revision'], 'clear', **moved)))
    publish(client, reorder)
    assert not any(r['effective_tested'] for r in ok(client.get(TESTED, params=params))['rows'])


def test_old_number_cannot_address_new_occurrence_in_retained_cell(editor):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, 'P1')
    first = target(snapshot(factory), 1)
    publish(client, reorder)

    def add_sibling(data):
        for cell in data['cells']:
            cell['cell_value'] = {'2': '1,2', '1': '3', '3': '4'}[cell['cell_value']]

    publish(client, add_sibling)
    assert client.post(TESTED, json=command(0, **first)).status_code == 409
    assert client.post(DRAFTS, json=edit(**first, result='Old result')).status_code == 409


def test_late_single_step_edit_follows_unique_reorder(editor):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, 'P1')
    first = target(snapshot(factory), 1)
    publish(client, reorder)
    row = ok(client.post(DRAFTS, json=edit(**first, result='Checked', comment='Refer')))
    assert (row['row_id'], row['step_token']) == (first['row_id'], '2')
    progress = ok(client.post(TESTED, json=command(0, **first, current_execution=True)))
    assert [r['step_token'] for r in progress['rows'] if r['effective_tested']] == ['2']


def test_condition_conflict_rolls_back_current_facts_and_retains_editable_input(editor):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, 'P1')
    plan = snapshot(factory)
    temp = target(plan, 3)
    ok(client.post(DRAFTS, json=edit(**temp, result='20', comment='Pending')))
    ok(client.post(TESTED, json=command(0, **temp)))
    response = confirm_response(client, lambda data: data['rows'][2].update(condition='500 A'))
    assert response.status_code == 409 and 'execution' in response.json()['detail']['message']
    assert snapshot(factory) == plan
    assert ok(client.get(EDITOR))['editor_draft']['rows'][2]['condition'] == '500 A'
    params = {'matrix_id': temp['matrix_id']}
    row, = ok(client.get(DRAFTS, params=params))['rows']
    assert (row['result'], row['comment']) == ('20', 'Pending')
    assert [r['step_token'] for r in ok(client.get(TESTED, params=params))['rows'] if r['effective_tested']] == ['3']


def test_activation_refuses_to_compact_original_journal_or_version_chain(editor):
    client, factory = editor
    original = snapshot(factory)
    first = target(original, 1)
    ok(client.post(TESTED, json=command(0, **first)))
    with factory.begin() as db, pytest.raises(ValueError, match='original execution journal'):
        enable_current_copy(db, 'P1')
    publish(client, reorder)
    with factory.begin() as db, pytest.raises(ValueError, match='separate single-plan'):
        enable_current_copy(db, 'P1')
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Event)) == 1
        assert db.scalars(select(Matrix.current_execution_json)).all() == [None, None]


def test_old_matrix_editor_cannot_replace_confirmed_changes_from_the_same_import(editor):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, 'P1')
    opened = ok(client.get(EDITOR))
    previous = dict(opened['editor_draft'], **_valid_matrix_dates(),
                    source_import_id=opened['editor_source_import_id'],
                    source_snapshot_id=opened['editor_source_snapshot_id'],
                    expected_active_confirmed_matrix_id=opened['active_confirmed_matrix_id'],
                    expected_active_confirmed_revision=opened['active_confirmed_revision'])
    publish(client, lambda d: d['rows'][2].update(condition='500 A'))
    for revision in (opened['active_confirmed_revision'], None):
        payload = dict(previous, expected_active_confirmed_revision=revision)
        assert client.put(EDITOR + '/draft', json=payload).status_code == 409
        assert client.post(EDITOR + '/confirm', json=dict(payload, confirmed_by='operator')).status_code == 409
    assert snapshot(factory).rows[2].condition == '500 A'
