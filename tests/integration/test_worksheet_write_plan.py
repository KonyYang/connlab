"""B1: compare the read-only write plan with real isolated Word publication."""
from uuid import uuid4

import pytest
from docx import Document

from backend.application.project_library.automatic_snapshot import AutomaticPortableSnapshotService, AutomaticSnapshotResult
from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixCellModel
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_worksheet_batch import BATCH, count, leader, prepare, scope
from tests.integration.test_worksheet_adoption import (
    BASE, CONFIRM, DRAFTS, PLAN, RECOVER, WORD, _stored, adopt, command, confirm,
    configured_profile, edit, lab, ok, original, sync,
)
from tests.integration.test_report_group_photos import FILES, chapter, write


def preview(client, request):
    return client.get(PLAN + '/write-preview', params={k: v for k, v in request.items() if k != 'request_id'})


def three(lab):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '1,2,3'
        db.commit()
    client = lab['client']
    path = original(lab)
    doc = Document(path)
    table = next(t for t in doc.tables if len(t.columns) == 6)
    for row in ok(client.get(PLAN))['groups'][0]['rows'][1:]:
        for c, value in zip(table.add_row().cells, [row['token'], row['test'], row['requirement'],
                                                   row['description'], '', ''], strict=True):
            c.text = value
    doc.save(path)
    sync(client)
    return path


def test_two_ready_figure_scope_and_no_empty_commit(lab):
    client = lab['client']
    path = three(lab)
    pair = [dict(caption='Inspection', photos=[dict(file_index=i) for i in range(2)])]
    state = ok(write(client, ok(client.get(BASE)), pair, FILES[:2]))
    groups = chapter(client, state)['result_photos'][0]['photo_plan']['groups']
    groups[0]['photos'].reverse()
    basis = ok(client.get(WORD))['basis']
    for step, value in [('1', 'No damage'), ('3', 'No damage. See Figure 1.')]:
        ok(client.post(CONFIRM, json=confirm(step_token=step, result=value, basis=basis)))
    blocked = write(client, state, groups)
    assert blocked.status_code == 409 and 'Step 3' in blocked.text and 'Step 1' not in blocked.text
    request = command(client)
    unchanged = _stored(lab), path.read_bytes()
    planned = ok(preview(client, request))
    assert (_stored(lab), path.read_bytes()) == unchanged
    assert {item['step_token'] for item in planned['targets']} == {'1', '3'}
    assert {(r['group_id'], r['step_token'], r['status']) for r in planned['excluded']} == {
        (g['id'], '2', 'unconfirmed') for g in ok(client.get(PLAN))['groups']}
    assert adopt(client, dict(request, plan_id='1'*64)).status_code == 409
    request['plan_id'] = planned['plan_id']
    receipt = ok(adopt(client, request))
    assert receipt['saved'] == 2 and receipt['output_id'] == _stored(lab).outputs[-1]['output_id']
    assert receipt['plan_id'] == planned['plan_id']
    cells = ok(client.get(WORD))['groups'][0]['rows']
    assert {r[0]:r[4:] for r in cells if any(r[4:])} == {
        t['step_token']:[t['result'], t['comment']] for t in planned['targets']}
    saved = _stored(lab)
    assert ok(adopt(client, request))['saved'] == 0
    assert ok(adopt(client, command(client)))['saved'] == 0
    assert not ok(preview(client, command(client)))['targets'] and _stored(lab) == saved
    # A new independent result becomes ready before the photos resume.
    ok(client.post(CONFIRM, json=confirm(step_token='2', basis=ok(client.get(WORD))['basis'])))
    ok(write(client, ok(client.get(BASE)), groups))
    assert ok(client.get(WORD))['groups'][0]['rows'][2][4].endswith('Figure 2.')
    assert [r['step_token'] for r in ok(preview(client, command(client)))['targets']] == ['2']


def manual(lab):
    path = original(lab)
    doc = Document(path)
    cells = next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells
    cells[4].text, cells[5].text = 'No detriment', 'Pass'
    doc.save(path)
    sync(lab['client'])
    return path, dict(basis=ok(lab['client'].get(WORD))['basis'], base_result='No detriment', base_comment='Pass')


def test_manual_takeover_is_separate_explicit_and_version_bound(lab):
    client = lab['client']
    path, base = manual(lab)
    before = path.read_bytes()
    assert not ok(client.get(RECOVER))['rows']
    ok(client.post(DRAFTS, json=edit(result='No damage', **base)))
    assert not ok(preview(client, command(client)))['targets']
    ok(client.post(CONFIRM, json=confirm(1, result='No damage', **base)))
    request = command(client)
    assert adopt(client, request).status_code == 409
    projected = ok(preview(client, request))
    assert not projected['targets'] and projected['excluded'][0]['status'] == 'manual'
    request['manual_review'] = projected['excluded'][0]['manual_review']
    authorized = ok(preview(client, request))
    row, = authorized['targets']
    assert row['base_result'] == 'No detriment' and row['result'] == 'No damage'
    assert path.read_bytes() == before
    assert adopt(client, request).status_code == 409
    request['plan_id'] = authorized['plan_id']
    assert adopt(client, dict(request, manual_review='0'*64)).status_code == 409
    receipt = ok(adopt(client, request))
    assert receipt['saved'] == 1 and receipt['plan_id'] == authorized['plan_id']
    assert adopt(client, dict(request, plan_id='2'*64)).status_code == 409
    assert ok(adopt(client, request))['saved'] == 0
    assert adopt(client, {**request, **command(client)}).status_code == 409
    assert ok(client.get(WORD))['groups'][0]['rows'][0][4] == 'No damage'
    assert _stored(lab).outputs[-2]['artifact']['sha256'] == base['basis']


def _accept(token, steps=('1', '10(a)', '10(b)'), version=0):
    return dict(prepare(token, 'accept', steps, version), confirmed_by='Engineer')


def _undo(command, signed):
    rows = {(r['group_id'], r['row_id'], r['step_token']): r for r in signed['rows']}
    return dict(action='undo', batch_id=str(uuid4()), undo_batch_id=command['batch_id'],
                review_token=command['review_token'], confirmed_by=command['confirmed_by'],
                rows=[dict(item, request_id=str(uuid4()), expected_version=rows[key]['version'])
                      for item in command['rows']
                      if (key := (item['group_id'], item['row_id'], item['step_token'])) in rows])


def test_undo_restores_suggestions_and_draft_atomically_then_permits_group_confirmation(lab, monkeypatch):
    client = lab['client']
    token = scope(lab)
    first = edit(result='No damage', observation='', comment='')
    ok(client.post(DRAFTS, json=first))
    prepared = prepare(token, steps=('10(a)',))
    ok(client.post(BATCH, json=prepared))
    request = _accept(token)
    for item in request['rows'][:2]:
        item['expected_version'] = 1
    signed = ok(client.post(BATCH, json=request))
    assert len(signed['rows']) == 3
    undo = _undo(request, signed)
    calls = []

    def snapshot(self, project, *, project_locked):
        assert project_locked
        calls.append(count(lab))
        return AutomaticSnapshotResult('updated')

    monkeypatch.setattr(AutomaticPortableSnapshotService, 'refresh', snapshot)
    start = count(lab)
    result = ok(client.post(BATCH, json=undo))
    assert result.pop('snapshot_failed') is False
    assert result == ok(client.post(BATCH, json=undo))
    assert calls == [(start[0] + 3, start[1] + 1)]
    rows = result['rows']
    assert not result['skipped'] and len(rows) == 3
    assert all(not r['decision'] and 'revocation' not in r and r['undo_of'] == request['batch_id']
               and r['undone_at'] and r['undone_by'] == 'Engineer' for r in rows)
    assert rows[0]['result'] == 'No damage' and not rows[0]['comment'] and 'observation_mode' not in rows[0]
    assert rows[1]['suggestion_id'] == prepared['batch_id']
    assert rows[2]['observation_mode'] == 'result' and not any(rows[2][k] for k in ('result', 'comment', 'observation'))
    assert [r['version'] for r in rows] == [3, 3, 2]
    assert sorted(ok(client.get(RECOVER))['rows'], key=lambda r: r['step_token']) == rows
    again = dict(_accept(token), group_accept=True)
    for item, row in zip(again['rows'], rows, strict=True):
        item['expected_version'] = row['version']
    assert len(ok(client.post(BATCH, json=again))['rows']) == 3
    assert client.post(BATCH, json=undo).status_code == 409


def test_undo_only_successes_and_no_partial_restore_after_concurrent_change(lab):
    client = lab['client']
    token = scope(lab)
    first, = ok(client.post(BATCH, json=_accept(token, ('1',))))['rows']
    request = _accept(token)
    signed = ok(client.post(BATCH, json=request))
    assert [r['step_token'] for r in signed['rows']] == ['10(a)', '10(b)']
    undo = _undo(request, signed)
    assert client.post(BATCH, json=dict(undo, rows=undo['rows'][:1])).status_code == 409
    assert client.post(BATCH, json=dict(undo, rows=[dict(r, result='changed') for r in undo['rows']])).status_code == 409
    assert count(lab)[0] == 3
    assert len(ok(client.post(BATCH, json=undo))['rows']) == 2
    request = _accept(token, ('10(a)', '10(b)'), 2)
    undo = _undo(request, ok(client.post(BATCH, json=request)))
    ok(client.post(DRAFTS, json=edit(3, step_token='10(b)', result='Other window')))
    assert client.post(BATCH, json=undo).status_code == 409
    current = {r['step_token']: r for r in ok(client.get(RECOVER))['rows']}
    assert current['1'] == first and current['10(a)']['decision'] and current['10(b)']['result'] == 'Other window'
    assert count(lab)[0] == 8


def test_undo_of_single_reconfirmation_preserves_explicit_withdrawal(lab):
    client = lab['client']
    token = scope(lab)
    ok(client.post(BATCH, json=_accept(token, ('1',))))
    revoke = dict(_accept(token, ('1',), 1), action='revoke')
    withdrawn, = ok(client.post(BATCH, json=revoke))['rows']
    assert not ok(client.post(BATCH, json=dict(_accept(token, ('1',), 2), group_accept=True)))['rows']
    request = _accept(token, ('1',), 2)
    undo = _undo(request, ok(client.post(BATCH, json=request)))
    restored, = ok(client.post(BATCH, json=undo))['rows']
    assert restored['revocation'] == withdrawn['revocation'] and restored['decision'] is None
    assert restored['result'] == restored['observation'] == 'No damage' and restored['comment'] == 'Pass'


def test_undo_withdrawal_survives_manual_and_batched_draft_changes(lab):
    client = lab['client']
    token = scope(lab)
    ok(client.post(BATCH, json=_accept(token, ('1',))))
    revoke = dict(_accept(token, ('1',), 1), action='revoke')
    withdrawn, = ok(client.post(BATCH, json=revoke))['rows']
    draft = edit(2, result='No damage', observation='No damage', observation_mode='result', comment='')
    assert ok(client.post(DRAFTS, json=draft))['revocation'] == withdrawn['revocation']
    save = prepare(token, 'save', ('1',), 3)
    updated, = ok(client.post(BATCH, json=save))['rows']
    assert updated['revocation'] == withdrawn['revocation']
    assert not ok(client.post(BATCH, json=dict(_accept(token, ('1',), 4), group_accept=True)))['rows']
    checked, = ok(client.post(BATCH, json=_accept(token, ('1',), 4)))['rows']
    assert checked['decision'] and 'revocation' not in checked


@pytest.mark.parametrize('change', ['scope', 'leader', 'word'])
def test_undo_rechecks_authority_even_with_updated_client_inputs(lab, change):
    client = lab['client']
    token = scope(lab)
    request = _accept(token)
    undo = _undo(request, ok(client.post(BATCH, json=request)))
    if change == 'scope':
        with lab['factory']() as db:
            db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '1,10(a),10(b),11'
            db.commit()
        undo['review_token'] = ok(client.get(RECOVER))['review_token']
    elif change == 'leader':
        leader(lab, 'Other name')
        undo['confirmed_by'] = 'Other name'
    else:
        original(lab)
        for r in undo['rows']:
            r['basis'] = ok(client.get(WORD))['basis']
    assert client.post(BATCH, json=undo).status_code == 409
    assert count(lab)[0] == 3


def test_undo_conflicting_request_rolls_back_and_failed_snapshot_recovers_separately(lab, monkeypatch):
    client = lab['client']
    request = _accept(scope(lab))
    signed = ok(client.post(BATCH, json=request))
    undo = _undo(request, signed)
    duplicate = [*undo['rows'][:2], dict(undo['rows'][2], request_id=request['rows'][2]['request_id'])]
    before = count(lab)
    assert client.post(BATCH, json=dict(undo, rows=duplicate)).status_code == 409
    assert count(lab) == before and all(r['decision'] for r in ok(client.get(RECOVER))['rows'])
    outcomes = iter(['failed', 'updated'])
    monkeypatch.setattr(AutomaticPortableSnapshotService, 'refresh',
                        lambda *args, **kwargs: AutomaticSnapshotResult(next(outcomes)))
    reply = ok(client.post(BATCH, json=undo))
    committed = count(lab)
    assert reply['snapshot_failed'] and committed == (6, before[1] + 1)
    assert ok(client.post(PLAN + '/snapshot-retry')) == {'snapshot_failed': False}
    assert reply['rows'] == ok(client.post(BATCH, json=undo))['rows'] and count(lab) == committed


def test_undo_18_of_20_pending_stay_pending_and_only_one_extra_revision_each(lab):
    client = lab['client']
    scope(lab)
    steps = tuple(str(i) for i in range(1, 21))
    with lab['factory']() as session:
        session.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = ','.join(steps)
        session.commit()
    token = ok(client.get(RECOVER))['review_token']
    pending = {}
    for step in ('4', '19'):
        pending_request = confirm(step_token=step, result='', comment='', outcome='pending',
                                  observation='Inspection not finished')
        pending[step] = ok(client.post(CONFIRM, json=pending_request))
    request = dict(_accept(token, steps), group_accept=True)
    for item in request['rows']:
        if item['step_token'] in pending:
            item['expected_version'] = 1
    signed = ok(client.post(BATCH, json=request))
    assert len(signed['rows']) == 18 and {r['step_token'] for r in signed['skipped']} == set(pending)
    undo = _undo(request, signed)
    assert len(ok(client.post(BATCH, json=undo))['rows']) == 18
    assert count(lab)[0] == 38
    restored = {r['step_token']: r for r in ok(client.get(RECOVER))['rows']}
    assert {k: r for k, r in restored.items() if r['decision']} == pending
    again = dict(_accept(token, tuple(k for k in steps if k not in pending), 2), group_accept=True)
    assert len(ok(client.post(BATCH, json=again))['rows']) == 18 and count(lab)[0] == 56


def test_undo_rejected_after_word_write_and_reconfirmation_over_old_word(lab):
    client = lab['client']
    scope(lab)
    path = original(lab)
    doc = Document(path)
    next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells[2].text = 'No damage'
    doc.save(path)
    sync(client)
    token = ok(client.get(RECOVER))['review_token']
    request = _accept(token, ('1',))
    request['rows'][0]['basis'] = ok(client.get(WORD))['basis']
    signed = ok(client.post(BATCH, json=request))
    assert len(signed['rows']) == 1
    undo = _undo(request, signed)
    assert ok(adopt(client, command(client)))['saved'] == 1
    written = path.read_bytes()
    assert client.post(BATCH, json=undo).status_code == 409
    current = ok(client.get(RECOVER))['rows'][0]
    assert current['word_state'] == 'written' and current['decision']
    base = {k: current[k] for k in ('basis', 'base_result', 'base_comment')}
    revoke = dict(_accept(token, ('1',), 1), action='revoke')
    revoke['rows'][0].update(base)
    revoked, = ok(client.post(BATCH, json=revoke))['rows']
    assert revoked['revocation'] and ok(client.get(RECOVER))['rows'][0]['word_state'] == 'outdated'
    recheck = _accept(token, ('1',), 2)
    recheck['rows'][0].update(base)
    checked = ok(client.post(BATCH, json=recheck))
    assert len(checked['rows']) == 1
    assert client.post(BATCH, json=_undo(recheck, checked)).status_code == 409
    assert path.read_bytes() == written and count(lab)[0] == 3


def test_undo_independent_observation_and_other_report_revision_are_protected(lab):
    client = lab['client']
    token = scope(lab)
    special = edit(result='No damage', observation='No damage', observation_mode='separate')
    independent = ok(client.post(DRAFTS, json=special))
    request = dict(_accept(token), group_accept=True)
    request['rows'][0]['expected_version'] = 1
    signed = ok(client.post(BATCH, json=request))
    assert [r['step_token'] for r in signed['skipped']] == ['1']
    undo = _undo(request, signed)
    with lab['factory']() as session:
        repository = ReportAuthoringRepository(session)
        state = repository.get('P1')
        repository.save(state, state.revision)
        session.commit()
    assert ok(client.get(WORD))['basis'] == 'none'
    assert client.post(BATCH, json=undo).status_code == 409
    current = {r['step_token']: r for r in ok(client.get(RECOVER))['rows']}
    assert current['1'] == independent and count(lab)[0] == 3


@pytest.mark.parametrize('prior', [
    {'observation': 'No damage'},  # Legacy separate observation, coincidentally equal to Result.
    {'observation_mode': 'separate', 'observation': 'No damage'},
])
def test_undo_protects_independent_observation_until_explicit_saved_relink(lab, prior):
    client = lab['client']
    token = scope(lab)
    original_draft = ok(client.post(DRAFTS, json=edit(result='No damage', **prior)))
    single = _accept(token, ('1',), 1)
    assert not ok(client.post(BATCH, json=single))['rows']
    legacy = _accept(token, ('1', '10(a)'))
    legacy['rows'][0]['expected_version'] = 1
    reply = ok(client.post(BATCH, json=legacy))
    assert [r['step_token'] for r in reply['rows']] == ['10(a)']
    assert [r['step_token'] for r in reply['skipped']] == ['1']
    recovered = {r['step_token']: r for r in ok(client.get(RECOVER))['rows']}
    assert recovered['1'] == original_draft
    relinked = edit(1, result='No damage', observation='No damage', observation_mode='result')
    draft = ok(client.post(DRAFTS, json=relinked))
    assert draft['version'] == 2 and not draft['decision']
    accept = _accept(token, ('1',), 2)
    checked = ok(client.post(BATCH, json=accept))
    assert checked['rows'][0]['decision']['outcome'] == 'pass'
    restored, = ok(client.post(BATCH, json=_undo(accept, checked)))['rows']
    assert restored['observation_mode'] == 'result' and restored['observation'] == 'No damage'


def test_undo_restores_explicit_blank_observation_from_legacy_batch_and_blocks_automatic_fill(lab):
    client = lab['client']
    token = scope(lab)
    blank = edit(result='', comment='', observation='', observation_mode='separate')
    ok(client.post(DRAFTS, json=blank))
    suggestion = prepare(token, 'suggest', ('1',), 1)
    assert not ok(client.post(BATCH, json=suggestion))['rows']
    assert not ok(client.post(BATCH, json=dict(_accept(token, ('1',), 1), group_accept=True)))['rows']
    # Legacy R1 callers may explicitly supply a new observation for an empty field.
    legacy = _accept(token, ('1', '10(a)'))
    legacy['rows'][0]['expected_version'] = 1
    checked = ok(client.post(BATCH, json=legacy))
    assert len(checked['rows']) == 2
    restored = ok(client.post(BATCH, json=_undo(legacy, checked)))['rows']
    assert [r['observation_mode'] for r in restored] == ['separate', 'result']
    assert not any(r['observation'] for r in restored)


def test_original_exact_confirmation_and_external_conflict(lab):
    client = lab['client']
    path, base = manual(lab)
    before = path.read_bytes()
    ok(client.post(CONFIRM, json=confirm(result='No detriment', **base)))
    request = command(client)
    assert ok(preview(client, request))['targets'][0]['mode'] == 'verify'
    assert ok(adopt(client, request))['saved'] == 1 and path.read_bytes() == before
    other = command(client)
    doc = Document(path)
    next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells[4].text = 'Recheck'
    doc.save(path)
    assert preview(client, other).status_code == 409
    assert adopt(client, other).status_code == 409
    sync(client)
    assert not any('manual_review' in e for e in ok(preview(client, command(client)))['excluded'])

def test_verifying_original_does_not_grant_future_overwrite(lab):
    client = lab['client']
    path, base = manual(lab)
    before = path.read_bytes()
    ok(client.post(CONFIRM, json=confirm(result='No detriment', **base)))
    assert ok(adopt(client, command(client)))['saved'] == 1
    assert ok(client.get(RECOVER))['rows'][0]['word_state'] == 'written'
    ok(client.post(CONFIRM, json=confirm(1, result='No damage', **base)))
    request = command(client)
    assert adopt(client, request).status_code == 409
    assert path.read_bytes() == before
    request['manual_review'] = ok(preview(client, request))['excluded'][0]['manual_review']
    request['plan_id'] = ok(preview(client, request))['plan_id']
    receipt = ok(adopt(client, request))
    assert receipt['saved'] == 1 and receipt['token'] == request['token']
    assert ok(client.get(WORD))['groups'][0]['rows'][0][4] == 'No damage'
