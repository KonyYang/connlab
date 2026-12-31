"""Confirm only the reviewed results and record their execution in a single registry commit."""
from uuid import uuid4

import pytest

from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository
from tests.integration.test_group_management import manage
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_results_worksheet import PLAN
from tests.integration.test_worksheet_batch import BATCH, count, leader, prepare, scope
from tests.integration.test_worksheet_drafts import DRAFTS, RECOVER, edit
from tests.integration.test_worksheet_tested import GROUP, PROGRESS, TESTED, command, group_command, states


CONFIRM = PLAN + '/tested-confirm'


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


def test_controlled_group_confirms_only_valid_rows_and_replays_without_new_edits(lab, client):
    body = _request(client, '1', '10(a)', '10(b)')
    body['rows'][2]['comment'] = 'Fail'
    saved = ok(client.post(CONFIRM, json=body))
    assert saved['changed'] == 2 and saved['request_id'] == body['request_id']
    assert [s['step_token'] for s in saved['confirmed']] == ['1', '10(a)']
    assert saved['skipped'][0]['step_token'] == '10(b)' and saved['skipped'][0]['reason']
    assert all(r['decision']['outcome'] == 'pass' for r in saved['confirmed'])
    assert states(saved) == {'1': 'tested', '10(a)': 'tested', '10(b)': 'unknown'}
    assert not lab['writer'].reports
    initial = count(lab)
    retry = ok(client.post(CONFIRM, json=body))
    assert states(retry) == states(saved) and count(lab) == initial
    assert len(retry['confirmed']) == 2 and len(retry['skipped']) == 1
    body['rows'][2]['comment'] = 'Pass'
    assert client.post(CONFIRM, json=body).status_code == 409
    assert count(lab) == initial
    ok(client.post(DRAFTS, json=edit(1, result='Crack found', comment='Fail')))
    assert states(ok(client.get(PROGRESS))) == states(saved)
    rows = {r['step_token']: r for r in ok(client.get(RECOVER))['rows']}
    assert not rows['1']['decision'] and rows['10(a)']['decision']
    assert client.post(CONFIRM, json=body).status_code == 409


def test_clear_execution_retires_the_current_green_mark_without_deleting_the_decision(client):
    receipt = ok(client.post(CONFIRM, json=_request(client, '1')))
    ok(client.post(TESTED, json=command(receipt['revision'], 'clear', token='1')))
    group = ok(client.get('/api/projects/P1/group-completion'))['groups'][0]
    row = group['steps'][0]
    assert row['state'] == 'not_tested' and not row['verified_pass']
    assert row['review_required'] and not group['summary']['verified_pass']
    draft = ok(client.get(RECOVER))['rows'][0]
    assert draft['decision']['outcome'] == 'pass' and draft['quick_issue']


def test_combined_request_keeps_existing_tested_and_current_signature(lab, client):
    ok(client.post(TESTED, json=command(0, token='1')))
    first = ok(client.post(CONFIRM, json=_request(client, '1')))
    assert first['changed'] == 0 and first['revision'] == 1
    before = first['confirmed'][0]
    second = ok(client.post(CONFIRM, json=_request(client, '1', '10(b)')))
    assert second['changed'] == 1 and before == second['confirmed'][0]
    assert count(lab)[0] == 2
    undo = command(2, 'undo', undo_request_id=second['request_id'])
    assert states(ok(client.post(TESTED, json=undo))) == {'1': 'tested', '10(a)': 'unknown', '10(b)': 'unknown'}
    group = ok(client.get('/api/projects/P1/group-completion'))['groups'][0]
    rows = {r['step_token']: r for r in group['steps']}
    drafts = {r['step_token']: r for r in ok(client.get(RECOVER))['rows']}
    assert drafts['10(b)']['quick_issue'] and drafts['10(b)']['decision']['outcome'] == 'pass'
    assert not rows['10(b)']['verified_pass'] and rows['10(b)']['review_required']
    assert rows['1']['verified_pass'] and group['summary']['verified_pass'] == 1
    # An all-retained group can need a Tested event but no new draft rows.
    restored = _request(client, '1', '10(b)')
    assert ok(client.post(CONFIRM, json=restored))['changed'] == 1
    replay = ok(client.post(CONFIRM, json=restored))
    assert len(replay['confirmed']) == 2 and replay['revision'] == 4 and not replay['changed']
    assert count(lab)[0] == 2
    restored_group = ok(client.get('/api/projects/P1/group-completion'))['groups'][0]
    assert restored_group['summary']['verified_pass'] == 2


def test_scope_guards_and_explicit_execution_only_stay_independent(lab, client):
    body = _request(client, '1')
    for field, value in [('scope', '0'*64), ('revision', 7), ('management_revision', 1),
                         ('review_token', '0'*64), ('confirmed_by', 'Wrong leader')]:
        assert client.post(CONFIRM, json=body | {field: value}).status_code == 409
    assert ok(client.get(PROGRESS))['revision'] == 0 and not ok(client.get(RECOVER))['rows']
    manage(client, 'hold', reason='Awaiting samples')
    assert client.post(CONFIRM, json=body).status_code == 409
    skipped = ok(client.post(CONFIRM, json=_request(client, '1')))
    assert not skipped['confirmed'] and skipped['skipped'] and not skipped['changed']
    explicit = ok(client.post(TESTED, json=command(0, token='1')))
    assert states(explicit)['1'] == 'tested' and not ok(client.get(RECOVER))['rows']
    manage(client, 'resume')
    before = _request(client, '1')
    manage(client, 'request', ['1'], reason='Customer request')
    assert client.post(CONFIRM, json=before).status_code == 409
    partial = ok(client.post(CONFIRM, json=_request(client, '1', '10(a)')))
    assert [r['step_token'] for r in partial['confirmed']] == ['10(a)']
    assert partial['skipped'][0]['step_token'] == '1'
    manage(client, 'complete', ['1'])
    assert not ok(client.post(CONFIRM, json=_request(client, '1')))['confirmed']


def test_failure_after_staging_drafts_rolls_back_both_actions(client, monkeypatch):
    def fail(*args):
        raise OSError('Injected execution write failure')

    monkeypatch.setattr(WorksheetRepository, 'append_progress', fail)
    assert client.post(CONFIRM, json=_request(client, '1')).status_code == 503
    assert not ok(client.get(RECOVER))['rows']
    assert ok(client.get(PROGRESS))['revision'] == 0


def _quick(client):
    body = _request(client, '1')
    quick = {k: body[k] for k in ('revision', 'management_revision', 'scope', 'review_token')}
    return dict(body['rows'][0], quick_fill={**quick, 'field': 'comment'})


@pytest.mark.parametrize('single', [True, False])
def test_quick_pass_requires_tested_rechecks_on_read_and_protects_retyped_text(client, single):
    if single:
        send = lambda row: client.post(DRAFTS, json=row)
    else:
        def send(row):
            return client.post(BATCH, json=dict(action='save', batch_id=str(uuid4()),
                               review_token=ok(client.get(RECOVER))['review_token'], rows=[row]))

    row = _quick(client)
    invalid = send(row)
    assert invalid.status_code == 409 if single else ok(invalid)['skipped']
    ok(client.post(TESTED, json=command(0, token='1')))
    row = _quick(client)
    ok(send(row))
    assert ok(client.get(RECOVER))['rows'][0]['quick_fill'] == row['quick_fill']
    manage(client, 'request', ['1'], reason='Check again')
    draft = ok(client.get(RECOVER))['rows'][0]
    assert draft['quick_issue'] and draft['comment'] == 'Pass'
    # User retyped the same text. Its authorship must change even though the text is unchanged.
    row.pop('quick_fill')
    ok(send(dict(row, expected_version=1, request_id=str(uuid4()))))
    draft = ok(client.get(RECOVER))['rows'][0]
    assert draft['version'] == 2 and 'quick_fill' not in draft and 'quick_issue' not in draft

@pytest.mark.parametrize('batch', [False, True])
def test_result_only_edit_protects_the_retained_pass_during_a_retest(lab, client, batch):
    from tests.integration.test_incremental_report_save import SAVE, begin, empty, result_cells, snapshot, submit
    folder, _ = empty(lab)
    begin(client)
    ok(client.post(TESTED, json=group_command(client, 0)))
    first = _quick(client)
    ok(client.post(DRAFTS, json=first))
    manage(client, 'request', ['1'], reason='Confirm the sample identity')
    changed = dict(first, request_id=str(uuid4()), expected_version=1,
                   result='Crack observed', observation='Crack observed')
    if batch:
        changed['quick_fill'] = dict(first['quick_fill'], field='retained')
        response = ok(client.post(BATCH, json=dict(action='save', batch_id=str(uuid4()), rows=[changed],
                                                      review_token=ok(client.get(RECOVER))['review_token'])))
        assert not response['skipped']
    else:
        changed.pop('quick_fill')  # Missing provenance is not proof of authorship.
        ok(client.post(DRAFTS, json=changed))
    row = ok(client.get(RECOVER))['rows'][0]
    assert row['quick_issue'] and row['comment'] == 'Pass' and row['quick_fill']['field'] == 'retained'
    ok(client.post(DRAFTS, json=edit(step_token='10(a)', result='Separate result', comment='Fail')))
    out = ok(client.post(SAVE, json=submit(snapshot(lab))))
    path = folder / out['state']['live']['file_name']
    assert result_cells(path, '1') == ['', '']
    assert result_cells(path, '10(a)') == ['Separate result', 'Fail']
    assert any(e.get('step_token') == '1' for e in out['plan']['excluded'])


def test_pending_retest_does_not_count_previous_pass_as_current(client):
    ok(client.post(CONFIRM, json=_request(client, '1')))
    pending = manage(client, 'request', ['1'], reason='Review the specimen')
    row = pending['groups'][0]['steps'][0]
    assert row['previous_pass'] and not row['verified_pass']
    assert pending['summary']['verified_pass'] == pending['groups'][0]['summary']['verified_pass'] == 0
    restored = manage(client, 'cancel', ['1'], reason='Scope confirmed')
    assert restored['groups'][0]['steps'][0]['verified_pass']


def test_explicit_save_checks_the_last_retest_boundary_and_preserves_independent_rows(lab, client):
    from tests.integration.test_incremental_report_save import SAVE, begin, empty, result_cells, snapshot, submit
    folder, _ = empty(lab)
    begin(client)
    ok(client.post(TESTED, json=group_command(client, 0)))
    ok(client.post(DRAFTS, json=_quick(client)))
    ok(client.post(DRAFTS, json=edit(step_token='10(a)', result='Crack', comment='Fail')))
    before = submit(snapshot(lab))
    manage(client, 'request', ['1'], reason='Customer request')
    result = ok(client.post(SAVE, json=before))
    path = folder / result['state']['live']['file_name']
    assert result_cells(path, '1') == ['', '']
    assert result_cells(path, '10(a)') == ['Crack', 'Fail']
    assert any(e.get('step_token') == '1' and e['status'] == 'stale' for e in result['plan']['excluded'])
    assert ok(client.get(RECOVER))['rows'][0]['comment'] == 'Pass'


def test_late_receipt_preserves_the_original_write_without_reapplying_after_a_retest(lab, client):
    from tests.integration.test_incremental_report_save import SAVE, begin, empty, result_cells, snapshot, submit
    folder, _ = empty(lab)
    begin(client)
    ok(client.post(TESTED, json=group_command(client, 0)))
    ok(client.post(DRAFTS, json=_quick(client)))
    original = submit(snapshot(lab))
    result = ok(client.post(SAVE, json=original))
    path = folder / result['state']['live']['file_name']
    assert result_cells(path, '1') == ['No damage', 'Pass']
    before = path.stat().st_mtime_ns, path.read_bytes()
    manage(client, 'request', ['1'], reason='Customer request')
    replay = ok(client.post(SAVE, json=original))
    assert replay['replayed'] and before == (path.stat().st_mtime_ns, path.read_bytes())
    draft = ok(client.get(RECOVER))['rows'][0]
    assert draft['body_written'] and draft.get('quick_issue')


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

def test_batch_follows_testing_and_review_until_explicit_output(lab, client):
    from tests.integration.test_incremental_report_save import SAVE, begin, empty, result_cells, snapshot, submit
    folder, _ = empty(lab)
    begin(client)
    scope = ok(client.get(PROGRESS))
    testing = {k: scope[k] for k in ('revision', 'management_revision', 'scopes')}
    request = dict(prepare(ok(client.get(RECOVER))['review_token']), testing=testing)
    updated = ok(client.post(TESTED, json=group_command(client, 0)))
    assert len(ok(client.post(BATCH, json=request))['skipped']) == 3
    assert not ok(client.get(RECOVER))['rows']
    testing['revision'] = updated['revision']
    assert len(ok(client.post(BATCH, json=request))['rows']) == 3
    ok(client.post(TESTED, json=command(1, 'clear', token='1')))
    output = ok(client.post(SAVE, json=submit(snapshot(lab))))
    path = folder / output['state']['live']['file_name']
    assert result_cells(path, '1') == ['', '']
    assert result_cells(path, '10(a)') == ['No damage', 'Pass']
    assert result_cells(path, '10(b)') == ['No damage', 'Pass']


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
    for required in ('worksheet_confirm_tested', 'check_confirmation_scope', 'ReportAuthoringConflict'):
        assert required in exported
    assert 'private laboratory values' not in exported and 'Test Owner' not in exported

def test_quick_source_is_recoverable_after_manual_override_and_undo(client):
    ok(client.post(TESTED, json=command(0, token='1')))
    second = _quick(client)
    first = dict(second, comment='', quick_fill=dict(second['quick_fill'], field='result'))
    row = ok(client.post(DRAFTS, json=first))
    for target in (second, first, second):
        row = ok(client.post(DRAFTS, json=dict(target, request_id=str(uuid4()), expected_version=row['version'])))
        assert row['quick_fill'] == target['quick_fill']
    manual = dict(second, result='Cracks', observation='Cracks', comment='', request_id=str(uuid4()),
                  expected_version=row['version'])
    manual.pop('quick_fill')
    changed = ok(client.post(DRAFTS, json=manual))
    assert 'quick_fill' not in changed
    restored = ok(client.post(DRAFTS, json=dict(second, request_id=str(uuid4()), expected_version=changed['version'])))
    assert restored['quick_fill'] == second['quick_fill']
    assert restored['comment'] == 'Pass' and not restored['decision']
    assert ok(client.get(PROGRESS))['revision'] == 1


@pytest.mark.parametrize('changed_back', [False, True])
def test_continuity_is_explicit_and_binds_current_and_previous_matrix_versions(lab, changed_back):
    from tests.integration.test_worksheet_adoption import WORD, adopt, command as apply_command
    from tests.integration.test_worksheet_basis import supersede, with_scope
    from tests.integration.test_worksheet_drafts import CONFIRM as SIGN, confirm
    client = lab['client']
    leader(lab, 'Engineer')
    path = with_scope(lab)
    signed = ok(client.post(SIGN, json=confirm(basis=ok(client.get(WORD))['basis'], result='No damage')))
    assert ok(adopt(client, apply_command(client)))['written'] == 1
    before = path.read_bytes()
    if changed_back:
        supersede(lab, sample_note='Use specimens B1–B5')
        identity = supersede(lab, 3)
    else:
        identity = supersede(lab)
    params = dict(matrix_id=identity['matrix_id'])
    progress = ok(client.get(TESTED, params=params))
    review = ok(client.get(DRAFTS, params=params))
    assert not review['rows']
    word = ok(client.get(PLAN + '/word', params=params))
    row = edit(**identity, result=signed['result'], comment='Pass', observation=signed['result'],
               observation_mode='result', base_result=signed['result'], base_comment='Pass', basis=word['basis'])
    request = dict(**params, group_id=row['group_id'], mode='group', request_id=str(uuid4()),
                   revision=progress['revision'], management_revision=progress['management_revision'],
                   scope=progress['scopes'][row['group_id']], review_token=review['review_token'],
                   rows=[row], confirmed_by='Engineer')
    result = ok(client.post(CONFIRM, json=request))
    if changed_back:
        assert result['skipped'] and not result['confirmed']
        assert not ok(client.get(DRAFTS, params=params))['rows']
        assert path.read_bytes() == before
        return
    assert not result['skipped'], result['skipped']
    new = result['confirmed'][0]
    assert new['continued_from']['matrix_id'] == 'cmv-1'
    assert new['continued_from']['version'] == signed['version']
    assert new['observation'] == signed['observation']
    current = ok(client.get(DRAFTS, params=params))['rows'][0]
    assert current['decision'] == new['decision'] and current['word_state'] == 'ready'
    assert path.read_bytes() == before
