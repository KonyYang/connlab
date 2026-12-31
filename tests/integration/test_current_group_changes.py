"""Group metadata must not freeze an otherwise editable current plan."""
import pytest
from sqlalchemy.orm import Session

from backend.api.dependencies import _group_completion, get_settings
from backend.api.main import app
from backend.api.routes_local_identity import get_profile_service
from backend.infrastructure.storage.repositories.group_completion import GroupCompletionRepository
from tests.integration.test_current_matrix_steps import EDITOR, confirm_response, ok, publish, snapshot
from tests.integration.test_current_step_portability import _export_project
from tests.integration.test_group_management import STATUS, manage
from tests.integration.test_matrix_editor_session_api import _client, _matrix_editor_payload, _seed_project
from tests.integration.test_project_library_portability import app_at
from tests.integration.test_project_library_step_execution import _restore_and_prepare


@pytest.fixture
def plan(tmp_path):
    client, engine, factory = _client(tmp_path)
    try:
        _seed_project('P1', tmp_path)
        draft = dict(_matrix_editor_payload(), expected_active_confirmed_matrix_id=None,
                     expected_active_confirmed_revision=None, source_import_id=None, source_snapshot_id=None,
                     source_format='manual', source_document_path=None, source_document_name=None)
        draft['rows'][0].update(test_item='T-rise', method='EIA-364-70D', condition='450 A', requirement='< 30°C')
        saved = ok(client.put(EDITOR + '/draft', json=draft))
        draft.update(source_import_id=saved['source_import_id'], source_snapshot_id=saved['source_snapshot_id'])
        ok(client.post(EDITOR + '/confirm', json=dict(draft, confirmed_by='operator')))
        assert ok(client.get(EDITOR))['current_plan']
        yield client, factory
    finally:
        app.dependency_overrides.clear()
        client.close()
        engine.dispose()


@pytest.mark.parametrize('changes', [
    [{'description': 'For production'}, {'description': ''}],
    [{'completed': True}, {'completed': False}],
    [{'description': 'For production'}],
], ids=['cleared', 'revoked', 'note'])
def test_group_note_or_revoked_completion_does_not_lock_condition(plan, changes):
    client, factory = plan
    matrix = snapshot(factory).version.confirmed_matrix_id
    for change in changes:
        saved = ok(client.put(STATUS + '/g1', json=dict(change, confirmed_matrix_id=matrix)))['groups'][0]
    publish(client, lambda d: d['groups'][0].update(sample_note='Photo optional'))
    for condition in ('500 A', '450 A'):
        publish(client, lambda d: d['rows'][0].update(condition=condition))
        current = snapshot(factory)
        assert current.rows[0].condition == condition and current.groups[0].sample_note == 'Photo optional'
        status = ok(client.get(STATUS))
        group = status['groups'][0]
        assert status['completed_count'] == status['summary']['tested'] == 0
        assert group['description'] == saved['description'] and group['event_id'] == saved['event_id']
    with factory() as db:
        assert len(GroupCompletionRepository(db).list_by_project('P1')) == len(changes)
    ok(client.put(STATUS + '/g1', json=dict(confirmed_matrix_id=matrix, completed=True)))
    assert confirm_response(client, lambda d: d['rows'][0].update(condition='500 A')).status_code == 409
    assert ok(client.get(STATUS))['completed_count'] == 1


def test_resumed_group_date_edit_keeps_closed_history_through_restore(plan, tmp_path):
    client, factory = plan
    get_profile_service(app.dependency_overrides[get_settings]()).save('Engineer')
    group = snapshot(factory).groups[0].confirmed_group_id
    manage(client, 'hold', group_id=group, reason='Awaiting samples')
    resumed = manage(client, 'resume', group_id=group)['groups'][0]['management']
    assert [e['action'] for e in resumed['history']] == ['hold', 'resume']
    publish(client, lambda d: d.update(planned_test_start_date='2026-09-11', planned_test_complete_date='2026-09-11',
                                       estimated_completion_date='2026-09-11'))
    assert snapshot(factory).version.planned_test_start_date == '2026-09-11'
    assert ok(client.get(STATUS))['groups'][0]['management']['history'] == resumed['history']
    source = _export_project(client, factory, tmp_path, expected_records=0)
    restored, _, engine = app_at(tmp_path / 'restored')
    try:
        _restore_and_prepare(restored, source, expected_records=0)
        with Session(engine) as db:
            status = _group_completion(db).read('P1')
        assert status['groups'][0]['management']['history'] == resumed['history']
        assert not status['management_review'] and not status['groups'][0]['management']['mode']
    finally:
        restored.close()
        engine.dispose()
