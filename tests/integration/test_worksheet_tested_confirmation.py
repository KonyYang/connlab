"""Confirm only the reviewed results and record their execution in a single registry commit."""
from uuid import uuid4

import pytest

from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_results_worksheet import PLAN
from tests.integration.test_worksheet_batch import count, leader, prepare, scope
from tests.integration.test_worksheet_drafts import RECOVER
from tests.integration.test_worksheet_tested import GROUP, PROGRESS, TESTED, group_command, states


CONFIRM = PLAN + '/professional-review'


def _request(client, *tokens):
    progress = ok(client.get(PROGRESS))
    review = ok(client.get(RECOVER))
    rows = prepare(review['review_token'], steps=tokens)['rows']
    versions = {r['step_token']: r['version'] for r in review['rows'] if r['group_id'] == GROUP}
    for row in rows:
        row['expected_version'] = versions.get(row['step_token'], 0)
    return dict(request_id=str(uuid4()), matrix_id='cmv-1', group_id=GROUP, revision=progress['revision'],
                management_revision=progress['management_revision'], scope=progress['scopes'][GROUP],
                review_token=review['review_token'], confirmed_by='Test Owner',
                mode='row' if len(rows) == 1 else 'group', rows=rows)


@pytest.fixture
def client(lab):
    scope(lab)
    leader(lab)
    return lab['client']


@pytest.mark.parametrize('note,blocked', [
    ('', False),
    ('Step 1: Use specimens B1, B2 and B3 only', True),
    ('Step 10(a): Use specimens B1, B2 and B3 only', False),
])
def test_temperature_adoption_has_one_authoritative_source_and_no_extra_delivery_credit(lab, note, blocked):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import (
        ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel,
    )
    from tests.integration.test_incremental_report_save import SAVE, begin, empty, result_cells, snapshot, submit
    from tests.integration.test_report_authoring_api import BASE, upload
    from tests.integration.test_worksheet_adoption import coverage

    client = lab['client']
    with lab['factory']() as db:
        db.get(ConfirmedMatrixGroupModel, GROUP).sample_quantity_expression = '3'
        db.get(ConfirmedMatrixGroupModel, GROUP).sample_note = note or None
        if note.startswith('Step 10(a)'):
            from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixCellModel
            db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '1,10(a)'
        target = db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1')
        target.test_item, target.method = 'T-rise', 'EIA-364-70D'
        target.condition, target.requirement = '450 A', '<30 °C'
        db.commit()
    folder, _ = empty(lab)
    leader(lab)
    begin(client)
    revision = ok(client.get(BASE))['revision']
    source = ok(upload(lab, role='temperature', name='source.csv', revision=revision, content=(
        b'Ambient,I,T1,T2,T3\n20,100,26,27,28\n20,100,26,27,28\n20,450,41,42,43\n20,450,41,42,43\n')))
    body = _request(client, '1')
    row = body['rows'][0]
    row.update(result='23 °C', observation='23 °C')
    assert ok(client.post(CONFIRM, json=body))['skipped']
    selection = dict(header_row=1, start_row=2, end_row=5, ambient_column=1, current_column=2,
                     temperature_columns=[3, 4, 5], thermocouples_per_sample=1, sample_count=3)
    record = dict(expected_revision=source['revision'], source_id=source['sources'][-1]['source_id'],
                  kind='temperature', group_id=GROUP, row_id=row['row_id'], step_token='1',
                  sample_ids=['S1', 'S2', 'S3'], temperature_selection=selection, outcome='pass',
                  acceptance_reason='All three samples below 30 °C', confirmed_by='Test Owner')
    preview = ok(client.post(BASE + '/results/preview', json=record))
    signed = ok(client.post(BASE + '/results/confirm', json=dict(
        record, preview_sha256=preview['preview_sha256'], outcome='pass', confirmed_by='Test Owner')))
    result, = signed['results']
    result_id = result['result_id']
    assert result['target']['row_id'] == row['row_id'] and result['target']['step_token'] == '1'
    assert result['data']['sample_ids'] == ['S1', 'S2', 'S3']
    original, = [s for s in signed['sources'] if s['source_id'] == result['source_id']]
    assert original['file_name'] == 'source.csv' and original['sha256'] == result['source_sha256']
    step, = [r for g in ok(client.get(PLAN))['groups'] if g['id'] == GROUP for r in g['rows'] if r['token'] == '1']
    check = ok(client.get(RECOVER))['temperature_checks'][0]
    row['source_token'] = check.get('source_token', '0' * 64)
    saved = ok(client.post(CONFIRM, json=body))
    if blocked:
        assert not saved['confirmed'] and not saved['changed'] and len(saved['skipped']) == 1
        assert 'sample allocation' in saved['skipped'][0]['reason']
        assert step['sample_note'] == note
        assert not ok(client.get(RECOVER))['rows']
        return
    assert not step.get('sample_note')
    assert not saved['skipped'], saved['skipped']
    assert saved['confirmed'][0]['temperature_basis']['result_id'] == result_id
    current = coverage(client)
    assert current['result_ids'] == [result_id]
    output = ok(client.post(SAVE, json=submit(snapshot(lab))))
    path = folder / output['state']['live']['file_name']
    assert result_cells(path, '1') == ['23 °C', 'Pass'], output['plan']
    written = coverage(client)
    assert written['result_ids'] == [result_id]
    assert written['status'] == current['status'] == 'ready'
    assert written['applied_result_ids'] == current['applied_result_ids']
    assert ok(client.get(RECOVER))['rows'][0]['word_state'] == 'written'


def test_confirmation_failure_is_diagnosable_without_exporting_inputs(client, caplog, monkeypatch, tmp_path):
    import logging
    from io import BytesIO
    from zipfile import ZipFile

    monkeypatch.setattr('backend.api.routes_diagnostics.log_destination', lambda: (tmp_path, None))
    caplog.set_level(logging.INFO, logger='connlab.operations')
    body = _request(client, '1')
    body['rows'][0]['result'] = 'private laboratory values'
    assert client.post(CONFIRM, json=dict(body, revision=37)).status_code == 409
    messages = [r.getMessage() for r in caplog.records if r.name == 'connlab.operations']
    (tmp_path / 'connlab.log').write_text('\n'.join(messages), encoding='utf-8')
    result = client.get('/api/support/diagnostics')
    assert result.is_success
    with ZipFile(BytesIO(result.content)) as bundle:
        exported = bundle.read('logs/connlab.log').decode('utf-8')
    for required in ('worksheet_professional_review', 'check_confirmation_scope', 'ReportAuthoringConflict'):
        assert required in exported
    assert 'private laboratory values' not in exported and 'Test Owner' not in exported


@pytest.mark.parametrize('extra', [{}, {'reviewed': True}, {'reviewed': True, 'source_token': 'a' * 64},
    {'outcome': 'not_applicable', 'reviewed': True, 'observation_mode': 'separate', 'observation': 'Excluded by scope'}])
def test_ordinary_row_cannot_acquire_a_professional_decision(lab, client, extra):
    body = _request(client, '1')
    body['rows'][0].update(extra)
    before = count(lab)
    assert client.post(PLAN + '/tested-confirm', json=body).status_code == 404
    result = ok(client.post(CONFIRM, json=body))
    assert not result['changed'] and not result['confirmed'] and result['skipped']
    assert count(lab) == before and not ok(client.get(RECOVER))['rows']
    assert states(ok(client.get(PROGRESS)))['1'] == 'unknown'


def test_group_done_records_progress_without_review_or_signer(lab, client):
    body = _request(client, '1', '10(a)', '10(b)')
    assert client.post(CONFIRM, json=body).status_code == 422
    change = dict(group_command(client, 0), current_execution=True)
    result = ok(client.post(TESTED, json=change))
    assert result['changed'] == 3 and set(states(result).values()) == {'tested'}
    assert all(row['decision'] is None for row in ok(client.get(RECOVER))['rows'])
    before = count(lab)
    assert ok(client.post(TESTED, json=change))['revision'] == result['revision']
    assert count(lab) == before


def test_completed_retest_review_is_atomic_and_replays_only_its_own_snapshot(lab, client, monkeypatch):
    from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository
    from tests.integration.test_group_management import manage
    from tests.integration.test_worksheet_tested import command

    progress = ok(client.post(TESTED, json=command(0, token='1')))
    manage(client, 'request', ['1'], reason='Check the replacement sample')
    manage(client, 'complete', ['1'])
    ok(client.post(TESTED, json=command(progress['revision'], 'clear', token='1')))
    review = _request(client, '1')
    review['rows'][0].update(reviewed=True, outcome='pass')
    initial = count(lab)

    def fail(*args):
        raise OSError('Injected execution write failure')

    with monkeypatch.context() as patch:
        patch.setattr(WorksheetRepository, 'append_progress', fail)
        assert client.post(CONFIRM, json=review).status_code == 503
    assert count(lab) == initial and not ok(client.get(RECOVER))['rows']
    saved = ok(client.post(CONFIRM, json=review))
    assert saved['changed'] == 1 and saved['confirmed'][0]['retest_completion']
    before_retry = count(lab)
    replay = ok(client.post(CONFIRM, json=review))
    assert replay['confirmed'] == saved['confirmed'] and replay['revision'] == saved['revision']
    assert count(lab) == before_retry
