"""Execution progress is explicit and independent of report content and decisions."""
from dataclasses import replace
from uuid import uuid4

import pytest

from backend.application.project_library.automatic_snapshot import AutomaticPortableSnapshotService, AutomaticSnapshotResult
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel,
)
from tests.integration.test_incremental_report_save import PREVIEW, SAVE, original, render, result_cells, snapshot, submit
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_results_worksheet import PLAN, WORD, _stored
from tests.integration.test_worksheet_batch import leader, scope
from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_worksheet_drafts import DRAFTS, RECOVER, confirm, edit


TESTED = PLAN + '/tested'
PROGRESS = TESTED + '?matrix_id=cmv-1'
GROUP = 'cmg-cmv-1-1'
ROW = 'cmr-cmv-1-1'


def command(revision, action='test', token=None, **overrides):
    step = dict(step_token=token, row_id=ROW) if token else {}
    return dict(matrix_id='cmv-1', group_id=GROUP, request_id=str(uuid4()),
                revision=revision, action=action, **step) | overrides


def states(result, group=GROUP):
    return {r['step_token']: r['state'] for r in result['rows'] if r['group_id'] == group}


def group_command(client, revision, action='test'):
    return command(revision, action, scope=ok(client.get(PROGRESS))['scopes'][GROUP])


def test_group_scope_does_not_expand_when_another_window_removes_an_exclusion(lab):
    client = lab['client']
    scope(lab)
    leader(lab, 'Engineer')
    ok(client.post(DRAFTS, json=edit(applicability='exclude', exclusion_reason='Customer scope')))
    group = group_command(client, 0)
    assert client.post(TESTED, json=command(0)).status_code == 422
    assert client.post(TESTED, json=command(0, token='10(a)', scope=group['scope'])).status_code == 422
    ok(client.post(DRAFTS, json=edit(1, applicability="restore")))
    assert client.post(TESTED, json=group).status_code == 409
    current = group_command(client, 0)
    assert current['scope'] != group['scope']
    ok(client.post(DRAFTS, json=edit(2, result='A different wording')))
    saved = ok(client.post(TESTED, json=current))
    assert saved['changed'] == 3 and saved['scopes'][GROUP] == current['scope']
    assert client.post(TESTED, json=command(1, 'clear', scope=group['scope'])).status_code == 409
    assert ok(client.get(PROGRESS))['rows'] == saved['rows']


def test_tested_uses_complete_step_identity_and_leaves_report_and_text_alone(lab):
    client = lab['client']
    with lab['factory']() as session:
        session.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '1,10(a),10(b)'
        session.commit()
    original = _stored(lab)
    draft = ok(client.post(DRAFTS, json=edit(result='N/A', comment='Pending', step_token='10(a)')))
    initial = ok(client.get(PROGRESS))
    assert initial['revision'] == 0 and not initial['read_only']
    assert states(initial) == {'1': 'unknown', '10(a)': 'unknown', '10(b)': 'unknown'}
    updated = ok(client.post(TESTED, json=command(0, token='10(a)')))
    assert updated['revision'] == 1 and updated['changed'] == 1
    assert states(updated) == {'1': 'unknown', '10(a)': 'tested', '10(b)': 'unknown'}
    assert ok(client.get(RECOVER))['rows'] == [draft]
    ok(client.post(DRAFTS, json=edit(1, result='Fail', comment='', step_token='10(a)')))
    assert states(ok(client.get(PROGRESS))) == states(updated)
    cleared = ok(client.post(TESTED, json=command(1, 'clear', '10(a)')))
    assert states(cleared) == {'1': 'unknown', '10(a)': 'not_tested', '10(b)': 'unknown'}
    assert _stored(lab) == original and not lab['writer'].reports


def test_group_command_is_atomic_replayable_and_undo_restores_only_its_actual_changes(lab):
    client = lab['client']
    with lab['factory']() as session:
        session.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '1,3,5(a),5(b)'
        session.commit()
    first = command(0, token='1')
    previous = ok(client.post(TESTED, json=first))
    group = group_command(client, 1)
    full = ok(client.post(TESTED, json=group))
    assert full['revision'] == 2 and full['changed'] == 3
    assert states(full) == {'1': 'tested', '3': 'tested', '5(a)': 'tested', '5(b)': 'tested'}
    assert all(r['state'] == 'unknown' for r in full['rows'] if r['group_id'] != GROUP)
    assert ok(client.post(TESTED, json=group)) == full
    for late in (group_command(client, 1, 'clear'), dict(group, action='clear'), dict(group, revision=2),
                 command(2, 'undo', undo_request_id=first['request_id'])):
        assert client.post(TESTED, json=late).status_code == 409
    assert ok(client.post(TESTED, json=group_command(client, 2)))['changed'] == 0
    undo = command(2, 'undo', undo_request_id=group['request_id'])
    restored = ok(client.post(TESTED, json=undo))
    assert restored['revision'] == 3 and restored['changed'] == 3
    assert restored['rows'] == previous['rows']
    assert ok(client.post(TESTED, json=undo)) == restored
    clear = group_command(client, 3, 'clear')
    cleared = ok(client.post(TESTED, json=clear))
    assert cleared['changed'] == 1
    assert states(cleared) == {'1': 'not_tested', '3': 'unknown', '5(a)': 'unknown', '5(b)': 'unknown'}
    assert client.post(TESTED, json=undo).status_code == 409
    assert ok(client.post(TESTED, json=command(4, 'undo', undo_request_id=clear['request_id'])))['rows'] == previous['rows']


def test_group_skips_explicit_non_applicability_and_incomplete_run_but_not_pending_analysis(lab):
    client = lab['client']
    scope(lab)
    leader(lab, 'Engineer')
    with lab['factory']() as session:
        session.get(ConfirmedMatrixGroupModel, GROUP).sample_note = 'Step 10(a): tested 2/5 samples'
        session.commit()
    signed = seed_signed(lab, confirm(outcome='not_applicable', result='N/A',
                comment='', observation='Excluded by customer scope'))
    pending = seed_signed(lab, confirm(step_token='10(b)', outcome='pending',
                 result='Under review', comment='', observation='Analysis in progress'))
    rows = {row['step_token']: row for row in ok(client.get(PROGRESS))['rows'] if row['group_id'] == GROUP}
    assert rows['1']['blocked'] and rows['10(a)']['blocked'] and not rows['10(b)']['blocked']
    assert client.post(TESTED, json=command(0, token='1')).status_code == 409
    group = ok(client.post(TESTED, json=group_command(client, 0)))
    assert group['changed'] == 1 and states(group) == {'1': 'unknown', '10(a)': 'unknown', '10(b)': 'tested'}
    saved_exclusion, saved_pending = ok(client.get(RECOVER))['rows']
    assert saved_exclusion == signed and saved_pending['decision'] is None
    assert saved_pending['historical_decision']['outcome'] == pending['decision']['outcome']


def test_professional_and_unclassified_steps_need_neither_word_nor_evidence_to_be_tested(lab):
    client = lab['client']
    scope(lab)
    with lab['factory']() as session:
        session.get(ConfirmedMatrixRowModel, ROW).test_item = 'LLCR'
        session.get(ConfirmedMatrixGroupModel, GROUP).sample_note = 'Step 10(b): Test aborted'
        session.commit()
    assert states(ok(client.post(TESTED, json=group_command(client, 0)))) == {
        '1': 'tested', '10(a)': 'tested', '10(b)': 'unknown'}
    assert ok(client.get(RECOVER))['rows'] == []


def test_malformed_or_stale_identity_cannot_become_a_group_action(lab):
    client = lab['client']
    for change in (dict(row_id=None, step_token=None), dict(row_id=ROW), dict(step_token='1'),
                   dict(action='undo'), dict(rows=[]), dict(group_id='cmg-cmv-1-2', row_id=ROW, step_token='1'),
                   dict(row_id=ROW, step_token='1(a)'), dict(matrix_id='inactive')):
        assert client.post(TESTED, json=command(0, **change)).status_code in (409, 422), change
    assert ok(client.get(PROGRESS))['revision'] == 0


def test_progress_does_not_expire_preview_or_create_engineering_evidence(lab, render):
    from zipfile import ZipFile
    from tests.integration.test_worksheet_adoption import coverage

    path = original(lab)
    client = lab['client']
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(result='20N~30N', comment='Pass', observation='', basis=basis)))
    status = '/api/projects/P1/group-completion'
    key = ok(client.get(status))['groups'][0]['group_key']
    note = dict(confirmed_matrix_id='cmv-1', description='Private management handover')
    ok(client.put(status + '/' + key, json=note))
    body = snapshot(lab)
    view = ok(client.post(PREVIEW, json=body))
    before = path.read_bytes(), _stored(lab), len(render.docs)
    changed = group_command(client, 0)
    ok(client.post(TESTED, json=changed))
    ok(client.post(TESTED, json=command(1, 'undo', undo_request_id=changed['request_id'])))
    assert (path.read_bytes(), _stored(lab), len(render.docs)) == before
    assert ok(client.post(PREVIEW + '/validate', json=dict(body, input_id=view['input_id'])))['valid']
    saved = ok(client.post(SAVE, json=submit(body, plan_id=view['plan_id'])))
    assert saved['plan']['body_review'] and result_cells(path) == ['20N~30N', 'Pass']
    with ZipFile(path) as doc:
        assert all(note['description'].encode() not in doc.read(name) for name in doc.namelist())
    assert ok(client.get(status))['groups'][0]['description'] == note['description']
    assert not coverage(client)['applied_result_ids']
    assert states(ok(client.get(PROGRESS))) == {'1': 'unknown'}


def test_group_transaction_and_snapshot_failure_retry_have_separate_boundaries(lab, monkeypatch):
    from sqlalchemy import event
    from tests.integration.test_worksheet_batch import count

    scope(lab)
    client = lab['client']
    before = count(lab)[1]
    calls = []

    def refresh(self, project, *, project_locked):
        assert project_locked and project == 'P1'
        calls.append(count(lab)[1])
        return AutomaticSnapshotResult('failed' if len(calls) == 1 else 'updated')

    def interrupt(_conn, _cursor, sql, *_):
        if 'INSERT INTO step_execution_revisions' in sql:
            raise OSError('Simulated disk failure before commit')

    monkeypatch.setattr(AutomaticPortableSnapshotService, 'refresh', refresh)
    engine = lab['factory'].kw['bind']
    request = group_command(client, 0)
    event.listen(engine, 'after_cursor_execute', interrupt)
    try:
        assert client.post(TESTED, json=request).status_code == 503
    finally:
        event.remove(engine, 'after_cursor_execute', interrupt)
    assert ok(client.get(PROGRESS))['revision'] == 0 and not calls
    result = ok(client.post(TESTED, json=request))
    assert result['changed'] == 3 and result['snapshot_failed']
    assert ok(client.post(TESTED, json=request))['revision'] == 1
    assert calls == [before + 1]
    assert ok(client.post(PLAN + '/snapshot-retry')) == {'snapshot_failed': False}
    assert calls == [before + 1, before + 1] and ok(client.get(PROGRESS))['revision'] == 1


@pytest.mark.parametrize('reason', ['issued', 'submitted'])
def test_readonly_projects_keep_progress_but_block_even_undo(lab, reason):
    from backend.infrastructure.storage.repositories.public_folder_workflow import PublicFolderWorkflowRepository

    client = lab['client']
    request = group_command(client, 0)
    ok(client.post(TESTED, json=request))
    with lab['factory']() as session:
        if reason == 'issued':
            repo = ReportAuthoringRepository(session)
            previous = repo.get('P1')
            delivery = dict(status='completed', scope={'kind': 'final'}, formal_release=True)
            repo.save_durable(replace(previous, delivery=delivery), previous.revision)
        else:
            workflow = PublicFolderWorkflowRepository(session)
            workflow.save_state(replace(workflow.get_state('P1'), sync_locked=True))
            session.commit()
    progress = ok(client.get(PROGRESS))
    assert progress['read_only'] and states(progress) == {'1': 'tested'}
    status = '/api/projects/P1/group-completion'
    view = ok(client.get(status))
    assert view['read_only']
    url = status + '/' + view['groups'][0]['group_key']
    assert client.put(url, json=dict(confirmed_matrix_id='cmv-1', description='blocked')).status_code == 409
    assert ok(client.get(status))['groups'][0]['description'] == view['groups'][0]['description']
    for operation in [group_command(client, 1, 'clear'), command(1, 'undo', undo_request_id=request['request_id'])]:
        assert client.post(TESTED, json=operation).status_code == 423
    assert ok(client.get(PROGRESS)) == progress


def test_legacy_upgrade_and_matrix_supersession_never_infer_or_carry_progress(lab):
    from backend.domain import ConfirmedMatrixStatus
    from backend.infrastructure.storage.database import init_db
    from backend.infrastructure.storage.models_report_authoring import StepExecutionRevisionModel
    from backend.infrastructure.storage.repositories import ConfirmedMatrixAuthorityRepository, ProjectMatrixDraftRepository
    from tests.unit.test_confirmed_matrix_authority_repository import _build_confirmed_snapshot

    client = lab['client']
    leader(lab, 'Engineer')
    signed = seed_signed(lab, confirm())
    # Reproduce an existing pre-Tested database using the isolated lab only.
    engine = lab['factory'].kw['bind']
    StepExecutionRevisionModel.__table__.drop(engine)
    init_db(engine)
    assert states(ok(client.get(PROGRESS))) == {'1': 'unknown'}
    old = group_command(client, 0)
    ok(client.post(TESTED, json=old))
    init_db(engine)
    assert states(ok(client.get(PROGRESS))) == {'1': 'tested'}
    retained, = ok(client.get(RECOVER))['rows']
    assert retained['decision'] is None and retained['historical_decision']['outcome'] == signed['decision']['outcome']
    with lab['factory']() as session:
        repo = ConfirmedMatrixAuthorityRepository(session)
        draft = ProjectMatrixDraftRepository(session).get(repo.get('cmv-1').version.project_matrix_draft_id)
        matrix = _build_confirmed_snapshot(confirmed_matrix_id='cmv-2', draft=draft,
                                           status=ConfirmedMatrixStatus.CONFIRMED)
        matrix = replace(matrix, version=replace(matrix.version, confirmed_revision=2))
        repo.supersede_active_and_create_snapshot(previous_active_confirmed_matrix_id='cmv-1', snapshot=matrix)
        session.commit()
    assert client.post(TESTED, json=old).status_code == 409
    assert client.get(PROGRESS).status_code == 409
    fresh = ok(client.get(TESTED + '?matrix_id=cmv-2'))
    assert fresh['revision'] == 0 and all(r['state'] == 'unknown' for r in fresh['rows'])
    reused = dict(old, matrix_id='cmv-2', group_id='cmg-cmv-2-1')
    assert client.post(TESTED, json=reused).status_code == 409
    assert ok(client.get(TESTED + '?matrix_id=cmv-2')) == fresh


def test_concurrent_edits_stale_replays_and_forged_undo_cannot_change_the_winner(lab):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    client = lab['client']
    scope(lab)
    barrier = Barrier(2)

    def attempt(token):
        request = command(0, token=token)
        barrier.wait(timeout=5)
        return request, client.post(TESTED, json=request)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, ('1', '10(a)')))
    assert sorted(response.status_code for _, response in results) == [200, 409]
    winner, = [request for request, response in results if response.is_success]
    assert ok(client.get(PROGRESS))['revision'] == 1
    full = ok(client.post(TESTED, json=group_command(client, 1)))
    assert full['changed'] == 2
    assert client.post(TESTED, json=dict(winner, revision=2)).status_code == 409
    assert client.post(TESTED, json=command(2, 'undo', undo_request_id=winner['request_id'])).status_code == 409
    assert ok(client.get(PROGRESS))['revision'] == 2


def test_undo_never_reinstates_tested_over_a_new_explicit_exception(lab):
    client = lab['client']
    scope(lab)
    leader(lab, 'Engineer')
    ok(client.post(TESTED, json=group_command(client, 0)))
    clear = group_command(client, 1, 'clear')
    previous = ok(client.post(TESTED, json=clear))
    seed_signed(lab, confirm(step_token='10(a)', outcome='not_applicable', result='N/A',
                                         comment='', observation='Excluded by customer scope'))
    assert client.post(TESTED, json=command(2, 'undo', undo_request_id=clear['request_id'])).status_code == 409
    assert states(ok(client.get(PROGRESS))) == states(previous)


def test_matrix_coverage_checks_separate_analysis_and_retests_from_actual_interruptions(lab):
    client = lab['client']
    scope(lab)
    with lab['factory']() as session:
        session.get(ConfirmedMatrixGroupModel, GROUP).sample_note = (
            'Step 1: 结果待核对，缺少测试数据; Step 10(a): Analysis in progress; '
            'Step 10(b): Retest interrupted')
        session.commit()
    assert states(ok(client.post(TESTED, json=group_command(client, 0)))) == {
        '1': 'tested', '10(a)': 'tested', '10(b)': 'unknown'}


@pytest.mark.parametrize('condition,contradiction,allowed', [
    ('100 cycles', 'completed 40 cycles', 'actual 100 cycles'),
    ('100 cycles', 'actual 40 cycles', 'planned 40 cycles'),
    ('30 minutes dwell time, 100 cycles', 'actual dwell time 10 min', 'actual dwell time 1800 s'),
    ('C1', 'Testing not carried out', 'Test completed, analysis not completed'),
    ('C1', '仅测试了部分样品', '实际完成 40 次循环'),
    ('C1', 'No test was performed', 'No damage, test complete'),
    ('C1', 'No tests performed', 'Previous report: "No tests performed"'),
    ('C1', 'Only some samples tested', 'All samples tested'),
    ('C1', '部分样品尚未完成', '部分样品用于初检'),
    ('C1', '待测', '试验已完成，数据待核'),
])
def test_group_excludes_only_explicit_execution_conflicts(lab, condition, contradiction, allowed):
    client = lab['client']
    scope(lab)
    with lab['factory']() as session:
        session.get(ConfirmedMatrixRowModel, ROW).condition = condition
        session.get(ConfirmedMatrixGroupModel, GROUP).sample_note = (
            f'Step 1: {contradiction}; Step 10(a): {allowed}; Step 10(b): Test completed, analysis not completed')
        session.commit()
    denied = client.post(TESTED, json=command(0, token='1'))
    assert denied.status_code == 409, denied.text
    assert ok(client.post(TESTED, json=command(0, token='10(b)')))['changed'] == 1
    group = ok(client.post(TESTED, json=group_command(client, 1)))
    assert group['changed'] == 1 and states(group) == {
        '1': 'unknown', '10(a)': 'tested', '10(b)': 'tested'}
