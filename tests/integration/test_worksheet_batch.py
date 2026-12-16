"""Real project-locked requests in the disposable report fixture."""
from uuid import uuid4

import pytest

from backend.api.routes_local_identity import get_profile_service
from backend.application.project_library.automatic_snapshot import AutomaticPortableSnapshotService, AutomaticSnapshotResult
from backend.infrastructure.storage.models import ProjectModel
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel,
    ConfirmedMatrixStepTextOverrideModel,
)
from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel
from tests.integration.test_internal_report_generation_api import lab, official_report
from tests.integration.test_live_report import ok, sync
from tests.integration.test_results_worksheet import PLAN, WORD, _source
from tests.integration.test_worksheet_drafts import CONFIRM, DRAFTS, RECOVER, confirm, edit

BATCH = PLAN + '/batch'


def leader(lab, name='Test Owner'):
    get_profile_service(lab['settings']).save(name)


def scope(lab):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '1,10(a),10(b)'
        db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1').requirement = 'No damage'
        db.commit()
    return ok(lab['client'].get(RECOVER))['review_token']


def prepare(token, action='suggest', steps=('1', '10(a)', '10(b)'), version=0):
    return dict(action=action, batch_id=str(uuid4()), review_token=token,
                rows=[edit(version, step_token=step, result='No damage', observation='No damage',
                           observation_mode='result') for step in steps],
                **({'confirmed_by': 'Test Owner'} if action == 'confirm' else {}))


def count(lab):
    with lab['factory']() as db:
        return db.query(ResultsWorksheetRevisionModel).count(), db.get(ProjectModel, 'P1').registry_revision


def test_local_leader_is_rechecked_without_blocking_drafts_or_changing_history(lab):
    client = lab['client']
    ok(client.post(DRAFTS, json=edit()))
    request = confirm(1, confirmed_by='Test Owner')
    assert client.post(CONFIRM, json=request).status_code == 422
    leader(lab, 'Lab User')
    assert client.post(CONFIRM, json=confirm(1, confirmed_by='Lab User')).status_code == 422
    leader(lab)
    assert client.post(CONFIRM, json=confirm(1, confirmed_by='Not the leader')).status_code == 409
    signed = ok(client.post(CONFIRM, json=request))
    leader(lab, 'Another leader')
    assert ok(client.post(CONFIRM, json=request)) == signed
    assert ok(client.get(RECOVER))['rows'] == [signed]
    assert signed['decision']['confirmed_by'] == 'Test Owner'
    assert client.post(DRAFTS, json=edit(2, observation_mode='result')).status_code == 422


def test_reviewed_fill_then_confirm_is_two_transactions_and_two_snapshots(lab, monkeypatch):
    client = lab['client']
    with lab['factory']() as db:
        group = db.get(ConfirmedMatrixGroupModel, 'cmg-cmv-1-1')
        group.sample_quantity_expression = '5+5(d)'
        group.sample_note = '(d) Keep the two sets separate.'
        db.commit()
    token = scope(lab)
    plan = ok(client.get(PLAN))
    candidates = plan['groups'][0]['rows']
    assert candidates[0]['phase'] == 'Initial'
    assert candidates[-1]['phase'] == 'Final'
    assert candidates[0]['samples'] and candidates[0]['normal_result'] == 'No damage'
    calls = []

    def refresh(self, project, *, project_locked):
        assert project_locked
        calls.append(count(lab))
        return AutomaticSnapshotResult('updated')

    monkeypatch.setattr(AutomaticPortableSnapshotService, 'refresh', refresh)
    fill = prepare(token)
    start = count(lab)[1]
    drafts = ok(client.post(BATCH, json=fill))
    assert not drafts['skipped'] and len(drafts['rows']) == 3
    assert all(not row['decision'] and row['suggestion_id'] == fill['batch_id'] for row in drafts['rows'])
    assert ok(client.post(BATCH, json=fill))['rows'] == drafts['rows']
    assert calls == [(3, start + 1)]
    sign = prepare(token, 'confirm', version=1)
    assert client.post(BATCH, json=sign).status_code == 422
    leader(lab)
    signed = ok(client.post(BATCH, json=sign))
    assert len(signed['rows']) == 3 and not signed['skipped']
    assert all(r['decision']['outcome'] == 'pass' and r['version'] == 2 and
               r['decision']['confirmed_by'] == 'Test Owner' and r['decision']['confirmed_at'] and
               r['batch_id'] == sign['batch_id'] and 'suggestion_id' not in r for r in signed['rows'])
    reviewed = signed['rows'][0]['reviewed_scope']
    assert reviewed['samples'] == '5+5(d)' and reviewed['sample_note'] == '(d) Keep the two sets separate.'
    assert reviewed['phase'] == 'Initial'
    leader(lab, 'New owner')
    assert ok(client.post(BATCH, json=sign))['rows'] == signed['rows']
    assert calls == [(3, start + 1), (6, start + 2)]
    assert sorted(ok(client.get(RECOVER))['rows'], key=lambda r: r['step_token']) == signed['rows']
    assert not lab['writer'].reports


@pytest.mark.parametrize('action', ['confirm', 'remove'])
def test_skip_individual_conflict_never_erase_a_hand_edit_or_enlarge_a_retry(lab, action):
    client = lab['client']
    token = scope(lab)
    leader(lab)
    ok(client.post(BATCH, json=prepare(token)))
    changed = ok(client.post(DRAFTS, json=edit(1, comment='Pending', result='6/7 pcs tested')))
    command = prepare(token, action, version=1)
    result = ok(client.post(BATCH, json=command))
    assert [r['step_token'] for r in result['rows']] == ['10(a)', '10(b)']
    assert [r['step_token'] for r in result['skipped']] == ['1']
    assert all(bool(r['decision']) == (action == 'confirm') for r in result['rows'])
    if action == 'remove':
        assert all(not any(r[k] for k in ('result','comment','observation')) for r in result['rows'])
    assert changed in ok(client.get(RECOVER))['rows']
    assert ok(client.post(BATCH, json=command))['rows'] == result['rows']
    assert count(lab)[0] == 6
    assert client.post(BATCH, json=command | {'rows': command['rows'][1:]}).status_code == 409


def test_common_baseline_change_stops_all_and_no_automatic_manual_or_specialist_adoption(lab):
    client = lab['client']
    token = scope(lab)
    plain = ok(client.post(DRAFTS, json=edit(result='No damage', observation='No damage', observation_mode='result')))
    leader(lab)
    assert not ok(client.post(BATCH, json=prepare(token, 'confirm', ('1',), 1)))['rows']
    assert not ok(client.post(BATCH, json=prepare(token, 'remove', ('1',), 1)))['rows']
    assert not ok(client.post(BATCH, json=prepare(token, 'suggest', ('1',), 1)))['rows']
    fill = prepare(token)
    fill['rows'][2]['basis'] = 'a'*64
    assert client.post(BATCH, json=fill).status_code == 409
    with lab['factory']() as db:
        db.get(ProjectModel, 'P1').product_name = 'Different project description'
        db.commit()
    assert client.post(BATCH, json=prepare(token)).status_code == 409
    assert ok(client.get(RECOVER))['rows'] == [plain]


def test_autosave_is_atomic_under_storage_failure_and_supports_single_row_replay(lab):
    from sqlalchemy import event
    client = lab['client']
    token = scope(lab)
    command = prepare(token, 'save')
    with lab['factory']() as db:
        engine = db.get_bind()

    def fail_after_insert(connection, cursor, statement, parameters, context, many):
        if 'insert into results_worksheet_revisions' in statement.lower():
            raise OSError('Simulated local disk error')
    event.listen(engine, 'after_cursor_execute', fail_after_insert)
    try:
        assert client.post(BATCH, json=command).status_code == 503
    finally:
        event.remove(engine, 'after_cursor_execute', fail_after_insert)
    assert not count(lab)[0]
    reply = ok(client.post(BATCH, json=command))
    assert len(reply['rows']) == 3 and not reply['skipped']
    assert ok(client.post(DRAFTS, json=command['rows'][0])) == reply['rows'][0]
    assert ok(client.post(BATCH, json=command))['rows'] == reply['rows']
    assert count(lab)[0] == 3


def test_snapshot_failure_is_post_commit_and_retry_only_refreshes_snapshot(lab, monkeypatch):
    client = lab['client']
    token = scope(lab)
    command = prepare(token, 'save')
    outcomes = iter(['failed', 'updated'])
    monkeypatch.setattr(AutomaticPortableSnapshotService, 'refresh',
                        lambda *a, **kw: AutomaticSnapshotResult(next(outcomes)))
    reply = ok(client.post(BATCH, json=command))
    assert reply['snapshot_failed'] and len(reply['rows']) == 3
    committed = count(lab)
    assert ok(client.post(PLAN + '/snapshot-retry')) == {'snapshot_failed': False}
    assert count(lab) == committed
    assert ok(client.get(RECOVER))['rows'] == reply['rows']


@pytest.mark.parametrize('description,original', [('Manually changed stage', ''), ('', 'By author')])
def test_manual_word_content_or_changed_step_description_excludes_automatic_suggestions(lab, description, original):
    from io import BytesIO
    from docx import Document

    client = lab['client']
    token = scope(lab)
    row = ok(client.get(PLAN))['groups'][0]['rows'][0]
    doc = Document(BytesIO(_source()))
    cells = doc.tables[-2].rows[1].cells
    for i, value in enumerate((row['test'], row['requirement'], description or row['description'], original, ''), 1):
        cells[i].text = value
    path, _ = official_report(lab)
    doc.save(path)
    source = path.read_bytes()
    sync(client)
    word = ok(client.get(WORD))
    assert word['groups'][0]['rows'][0][4] == original
    body = prepare(token, steps=('1',))
    body['rows'][0].update(basis=word['basis'], base_result=original)
    reply = ok(client.post(BATCH, json=body))
    assert not reply['rows'] and len(reply['skipped']) == 1
    assert path.read_bytes() == source and count(lab)[0] == 0


def test_confirmation_rechecks_leader_and_concurrent_matrix_authority(lab):
    client = lab['client']
    token = scope(lab)
    ok(client.post(BATCH, json=prepare(token)))
    request = prepare(token, 'confirm', version=1)
    leader(lab, 'Another owner')
    assert client.post(BATCH, json=request).status_code == 409
    leader(lab, 'N/A')
    assert client.post(BATCH, json=request | {'confirmed_by': 'N/A'}).status_code == 422
    leader(lab)
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1').requirement = 'No visual damage'
        db.commit()
    assert client.post(BATCH, json=request).status_code == 409
    assert count(lab)[0] == 3 and all(not row['decision'] for row in ok(client.get(RECOVER))['rows'])


def test_lost_acknowledgement_during_repair_does_not_republish_current_snapshot(lab, monkeypatch):
    from backend.infrastructure.project_library.portability import ProjectPortability
    from backend.infrastructure.storage.repositories.project_library import ProjectLibraryRepository

    token = scope(lab)
    client = lab['client']
    # Only the snapshot boundary is substituted. All writes use the registered routes.
    monkeypatch.setattr(ProjectLibraryRepository, 'member_for_project', lambda *a: {'project_id': 'P1'})
    monkeypatch.setattr(ProjectLibraryRepository, 'workspace', lambda *a: True)
    calls = []

    def refresh(*args, **kwargs):
        calls.append(count(lab))
        return AutomaticSnapshotResult('failed' if len(calls) == 1 else 'updated')

    monkeypatch.setattr(AutomaticPortableSnapshotService, 'refresh', refresh)
    monkeypatch.setattr(ProjectPortability, 'status', lambda *a: {'status': 'current' if len(calls) > 1 else 'stale'})
    command = prepare(token)
    reply = ok(client.post(BATCH, json=command))
    assert reply['snapshot_failed'] and ok(client.post(BATCH, json=command)) == reply
    assert len(calls) == 1
    for _ in range(2):
        assert ok(client.post(PLAN + '/snapshot-retry')) == {'snapshot_failed': False}
    assert len(calls) == 2 and calls[0] == calls[1] == count(lab)


def test_no_op_in_mixed_autosave_is_still_acknowledged_on_retry(lab):
    token = scope(lab)
    client = lab['client']
    command = prepare(token, 'save')
    original = ok(client.post(DRAFTS, json=command['rows'][0]))
    command['rows'][0].update(expected_version=1, request_id=str(uuid4()))
    first = ok(client.post(BATCH, json=command))
    assert first['rows'][0] == original and len(first['rows']) == 3
    assert ok(client.post(BATCH, json=command)) == first
    assert count(lab)[0] == 3


@pytest.mark.parametrize('note, eligible', [
    ('6/7 pcs tested', False), ('未执行试验', False), ('7/7 pcs tested', True),
    ('(d) 5pcs for LLCR test another 5pcs loose connector for DWV test.', True),
])
def test_matrix_sample_notes_gate_suggestions_and_cannot_be_bypassed_on_confirmation(lab, note, eligible):
    client = lab['client']
    leader(lab)
    token = scope(lab)
    ok(client.post(BATCH, json=prepare(token)))
    with lab['factory']() as db:
        group = db.get(ConfirmedMatrixGroupModel, 'cmg-cmv-1-1')
        group.sample_quantity_expression = '5+5(d)' if note.startswith('(d)') else '7'
        group.sample_note = note
        db.commit()
    row = ok(client.get(PLAN))['groups'][0]['rows'][0]
    assert row['sample_note'] == note
    token = ok(client.get(RECOVER))['review_token']
    result = ok(client.post(BATCH, json=prepare(token, 'confirm', version=1)))
    assert len(result['rows']) == (3 if eligible else 0)
    assert len(result['skipped']) == (0 if eligible else 3)
    assert bool(row.get('normal_result')) == eligible
    assert all(bool(r['decision']) == eligible for r in ok(client.get(RECOVER))['rows'])


def test_recovery_suppresses_a_contradicted_batch_without_changing_immutable_versions(lab):
    client = lab['client']
    leader(lab)
    token = scope(lab)
    ok(client.post(BATCH, json=prepare(token)))
    signed = ok(client.post(BATCH, json=prepare(token, 'confirm', version=1)))
    assert len(signed['rows']) == 3 and all(r['decision'] for r in signed['rows'])
    with lab['factory']() as db:
        db.get(ConfirmedMatrixGroupModel, 'cmg-cmv-1-1').sample_note = 'Only 6 of 7 pcs tested'
        db.commit()
    recovered = ok(client.get(RECOVER))['rows']
    assert len(recovered) == 3 and not any(r['decision'] for r in recovered)
    original = prepare(token, 'confirm', steps=('1',), version=2)['rows'][0]
    for signer in ('Test Owner', 'Replacement Owner'):
        leader(lab, signer)
        retry = original | dict(confirmed_by=signer, outcome='pass', request_id=str(uuid4()))
        assert client.post(CONFIRM, json=retry).status_code == 422
        assert client.post(CONFIRM, json=retry | {'comment': 'Pass, inspected'}).status_code == 422
    with lab['factory']() as db:
        db.get(ConfirmedMatrixGroupModel, 'cmg-cmv-1-1').sample_note = 'Different allocation'
        db.commit()
    assert client.post(CONFIRM, json=retry).status_code == 422
    assert count(lab)[0] == 6
    with lab['factory']() as db:
        db.get(ConfirmedMatrixGroupModel, 'cmg-cmv-1-1').sample_note = None
        db.commit()
    assert all(r['decision'] for r in ok(client.get(RECOVER))['rows'])


def _set_inspection_context(lab, field, text):
    # Simulate current Matrix facts for already-signed rows in this disposable project only.
    with lab['factory']() as db:
        if field == 'sample_note':
            db.get(ConfirmedMatrixGroupModel, 'cmg-cmv-1-1').sample_note = text
        elif field == 'description':
            for sequence, suffix in ((1, ''), (10, '(a)'), (10, '(b)')):
                db.add(ConfirmedMatrixStepTextOverrideModel(
                    confirmed_matrix_id='cmv-1', confirmed_group_id='cmg-cmv-1-1',
                    confirmed_row_id='cmr-cmv-1-1', step_sequence=sequence,
                    step_suffix_note=suffix, description=text,
                ))
        else:
            setattr(db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1'), field, text)
        db.commit()


@pytest.mark.parametrize('field,text', [
    ('sample_note', '未测'), ('sample_note', '未完成'),
    ('sample_note', 'Not tested'), ('sample_note', 'Test not performed'),
    ('sample_note', 'To be tested'),
    ('condition', '未执行测试'), ('description', '6/7 pcs tested'), ('method', 'Not tested'),
])
def test_incomplete_matrix_context_blocks_new_and_recovered_verdicts(lab, field, text):
    client = lab['client']
    leader(lab)
    scope(lab)
    passed = confirm(confirmed_by='Test Owner', result='No damage', observation='No damage')
    signed = ok(client.post(CONFIRM, json=passed))
    assert signed['decision']['outcome'] == 'pass'
    _set_inspection_context(lab, field, text)
    plan = ok(client.get(PLAN))
    rows = plan['groups'][0]['rows']
    assert all(r['qualitative'] and not r.get('normal_result') for r in rows)
    recovered = ok(client.get(RECOVER))
    batch = prepare(recovered['review_token'], steps=('10(a)', '10(b)'))
    excluded = ok(client.post(BATCH, json=batch))
    assert not excluded['rows'] and len(excluded['skipped']) == 2

    positive = client.post(CONFIRM, json={**passed, 'request_id': str(uuid4()), 'step_token': '10(a)'})
    negative = client.post(CONFIRM, json=confirm(
        step_token='10(b)', outcome='fail', result='Cracks observed', observation='Cracked housing',
        comment='Fail', confirmed_by='Test Owner',
    ))
    after = ok(client.get(RECOVER))['rows']
    outcomes = [r['decision']['outcome'] if r['decision'] else None for r in after]
    assert (positive.status_code, negative.status_code, outcomes) == (422, 422, [None])
    assert recovered['rows'] == after == [dict(signed, decision=None)]
    assert client.post(CONFIRM, json=passed).status_code == 422
    draft = {key: value for key, value in passed.items() if key not in ('confirmed_by', 'outcome')}
    unchanged = ok(client.post(DRAFTS, json=dict(draft, request_id=str(uuid4()), expected_version=1)))
    assert unchanged == after[0]
    assert count(lab)[0] == 1
    for row in rows:
        assert row[field] == text
        assert row['execution_issue'] == positive.json()['detail'] == negative.json()['detail']
    assert all(r['reason'] == rows[0]['execution_issue'] for r in excluded['skipped'])
    assert not lab['writer'].reports


def test_step_specific_gap_only_skips_the_affected_suffix_after_fresh_review(lab):
    client = lab['client']
    leader(lab)
    token = scope(lab)
    ok(client.post(BATCH, json=prepare(token)))
    with lab['factory']() as db:
        db.add(ConfirmedMatrixStepTextOverrideModel(
            confirmed_matrix_id='cmv-1', confirmed_group_id='cmg-cmv-1-1',
            confirmed_row_id='cmr-cmv-1-1', step_sequence=10,
            step_suffix_note='(b)', description='6/7 pcs tested',
        ))
        db.commit()
    assert client.post(BATCH, json=prepare(token, 'confirm', version=1)).status_code == 409
    fresh = ok(client.get(RECOVER))['review_token']
    reviewed = ok(client.post(BATCH, json=prepare(fresh, 'confirm', version=1)))
    assert [r['step_token'] for r in reviewed['rows']] == ['1', '10(a)']
    assert [r['step_token'] for r in reviewed['skipped']] == ['10(b)']
    assert 'Step Description' in reviewed['skipped'][0]['reason']
    current = {r['step_token']: r for r in ok(client.get(RECOVER))['rows']}
    assert all(current[t]['decision']['outcome'] == 'pass' for t in ('1', '10(a)'))
    assert not current['10(b)']['decision'] and current['10(b)']['version'] == 1
    assert count(lab)[0] == 5


def test_current_matrix_gap_preserves_drafts_unresolved_decisions_and_manual_fail_history(lab):
    client = lab['client']
    leader(lab)
    scope(lab)
    _set_inspection_context(lab, 'sample_note', '7/7 pcs tested. See Figure 6/7.')
    _set_inspection_context(lab, 'requirement', 'Housing shall remain intact')
    row = ok(client.get(PLAN))['groups'][0]['rows'][0]
    assert row['qualitative'] and not row.get('normal_result') and not row.get('execution_issue')
    original = ok(client.post(CONFIRM, json=confirm(
        confirmed_by='Test Owner', outcome='fail', result='Cracks observed',
        observation='Cracked housing', comment='Fail',
    )))
    _set_inspection_context(lab, 'sample_note', '未测')
    assert ok(client.get(RECOVER))['rows'] == [dict(original, decision=None)]
    for token, outcome, reason in [('10(a)', 'pending', 'Awaiting retest'),
                                   ('10(b)', 'not_applicable', 'Customer excluded this test')]:
        draft = edit(step_token=token, result='', observation=reason, comment='')
        assert ok(client.post(DRAFTS, json=draft))['observation'] == reason
        request = dict(draft, expected_version=1, request_id=str(uuid4()), outcome=outcome, confirmed_by='Test Owner')
        assert ok(client.post(CONFIRM, json=request))['decision']['outcome'] == outcome
    after = {r['step_token']: r for r in ok(client.get(RECOVER))['rows']}
    assert after['1'] == dict(original, decision=None)
    assert after['10(a)']['decision']['outcome'] == 'pending'
    assert after['10(b)']['decision']['outcome'] == 'not_applicable'
    assert count(lab)[0] == 5
    _set_inspection_context(lab, 'sample_note', '7/7 pcs tested. See Figure 6/7.')
    assert original in ok(client.get(RECOVER))['rows']
    assert count(lab)[0] == 5


@pytest.mark.parametrize('sample_note,comment', [
    ('7/7 pcs tested', 'Pass, inspected for 30 s'),
    ('待测样品分配：3+3件，全部已测试', 'Pass'),
])
def test_individual_visual_observation_remains_valid_with_non_load_context(lab, sample_note, comment):
    client = lab['client']
    leader(lab)
    with lab['factory']() as db:
        step = db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1')
        step.requirement = 'Housing shall remain intact'
        step.condition = 'After test'
        group = db.get(ConfirmedMatrixGroupModel, 'cmg-cmv-1-1')
        group.sample_quantity_expression = '3+3' if '3+3' in sample_note else '7'
        group.sample_note = sample_note
        db.commit()
    request = confirm(confirmed_by='Test Owner', result='No damage', observation='No damage', comment=comment)
    signed = ok(client.post(CONFIRM, json=request))
    assert signed['decision']['outcome'] == 'pass'
    assert ok(client.get(RECOVER))['rows'] == [signed]
    _set_inspection_context(lab, 'condition', '80 N max, Keep 6 seconds')
    mismatch = dict(request, request_id=str(uuid4()), expected_version=1, comment='Pass, 80 N for 2 s')
    assert client.post(CONFIRM, json=mismatch).status_code == 422
