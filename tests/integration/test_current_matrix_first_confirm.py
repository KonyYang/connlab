"""Public first confirmation must not require an offline conversion or history."""
from io import BytesIO

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from backend.api.main import app
from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixVersionModel as Matrix
from backend.infrastructure.storage.repositories import ConfirmedMatrixAuthorityRepository
from tests.integration.test_current_matrix_steps import EDITOR, ok, publish
from tests.integration.test_matrix_editor_session_api import (
    _client, _matrix_editor_payload, _seed_project, _valid_matrix_dates,
)


def _excel_draft(client):
    sheet_file = Workbook()
    sheet = sheet_file.active
    sheet.append(['Test Item', 'Section', 'Test Method', 'Condition', 'Requirement', 'Group 1', 'Notes'])
    sheet.append(['Visual Examination', '5.1', 'EIA-364-18B', '10x', 'No damage', '1', None])
    sheet.append(['Sample size', None, None, None, None, '5', None])
    sheet.append(['Time', None, None, None, None, '1 d', None])
    sheet.append(['Fee', None, None, None, None, None, None])
    stream = BytesIO()
    sheet_file.save(stream)
    sheet_file.close()
    preview = ok(client.post('/api/test-plan/matrix-preview-from-upload',
                             files={'file': ('Matrix.xlsx', stream.getvalue())}))
    assert preview['source_format'] == '.xlsx' and not preview['blockers']
    ok(client.post('/api/projects/P1/matrix-import/commit', json=dict(
        standard_version_unavailable_action='preserve_imported_methods',
        source_document_path='Matrix.xlsx', source_document_name='Matrix.xlsx', source_format='.xlsx',
        selected_group_keys=[preview['groups'][0]['group_key']], preview_payload=preview)))
    return _opened(client)


def _opened(client):
    seed = ok(client.get(EDITOR))
    return dict(seed['editor_draft'], **_valid_matrix_dates(),
                source_import_id=seed['editor_source_import_id'], source_snapshot_id=seed['editor_source_snapshot_id'],
                expected_active_confirmed_matrix_id=seed['active_confirmed_matrix_id'],
                expected_active_confirmed_revision=seed['active_confirmed_revision'])


@pytest.mark.parametrize('excel', [False, True], ids=['manual', 'xlsx'])
def test_new_editor_plan_stays_current_without_legacy_access(tmp_path, monkeypatch, excel):
    client, engine, factory = _client(tmp_path)
    try:
        _seed_project('P1', tmp_path)
        draft = _excel_draft(client) if excel else dict(
            _matrix_editor_payload(), expected_active_confirmed_matrix_id=None, expected_active_confirmed_revision=None,
            source_import_id=None, source_snapshot_id=None, source_format='manual',
            source_document_path=None, source_document_name=None)
        saved = ok(client.put(EDITOR + '/draft', json=draft))
        draft.update(source_import_id=saved['source_import_id'], source_snapshot_id=saved['source_snapshot_id'])
        first = ok(client.post(EDITOR + '/confirm', json=dict(draft, confirmed_by='operator')))
        assert first['message'] == 'Matrix confirmed.'
        opened = ok(client.get(EDITOR))
        assert opened['current_plan']
        root = opened['active_confirmed_matrix_id']

        def no_history(*args, **kwargs):
            raise AssertionError('The editor must use the current Matrix alone.')

        monkeypatch.setattr(ConfirmedMatrixAuthorityRepository, 'list_by_project', no_history)
        for method in ('First method', 'Latest method'):
            publish(client, lambda data: data['rows'][0].update(method=method))
            latest = ok(client.get(EDITOR))
            assert latest['active_confirmed_matrix_id'] == root and latest['current_plan']
            assert latest['editor_draft']['rows'][0]['method'] == method
        change = _opened(client)
        change['rows'][0]['method'] = 'Discard this edit'
        ok(client.put(EDITOR + '/draft', json=change))
        assert ok(client.delete(EDITOR + '/draft'))['discarded']
        assert _opened(client)['rows'][0]['method'] == 'Latest method'
        # A date change preserves a group-only attestation, without inventing individual executions.
        group_key = _opened(client)['groups'][0]['group_key']
        status = '/api/projects/P1/group-completion'
        marked = ok(client.put(f'{status}/{group_key}', json=dict(confirmed_matrix_id=root, completed=True)))
        publish(client, lambda data: data.update(estimated_completion_date='2026-09-11'))
        after = ok(client.get(status))
        assert after['completed_count'] == 1 and after['summary']['tested'] == 0
        assert after['groups'][0]['completed_at'] == marked['groups'][0]['completed_at']
        with factory() as session:
            plan, = session.scalars(select(Matrix)).all()
            assert plan.confirmed_matrix_id == root and plan.current_execution_json == '[]'
            assert not plan.superseded_by_confirmed_matrix_id
    finally:
        app.dependency_overrides.clear()
        client.close()
        engine.dispose()
