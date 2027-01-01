"""Done rechecks the affected observations, even if another tab still uses a retired shortcut."""
from dataclasses import replace

import pytest

from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixGroupModel
from backend.infrastructure.storage.repositories.public_folder_workflow import PublicFolderWorkflowRepository
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_group_management import manage
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_results_worksheet import PLAN
from tests.integration.test_worksheet_batch import count, leader, scope
from tests.integration.test_worksheet_drafts import DRAFTS, RECOVER, edit
from tests.integration.test_worksheet_tested import GROUP, PROGRESS, ROW, TESTED, command, group_command, states


CHECK = PLAN + '/quick-check'
STEP = dict(matrix_id='cmv-1', group_id=GROUP, row_id=ROW, step_token='1')


@pytest.fixture
def client(lab):
    scope(lab)
    leader(lab, 'Engineer')
    return lab['client']


def _done(client, revision=0):
    return dict(group_command(client, revision), current_execution=True)


def test_retired_shortcut_cannot_authorize_a_write_even_with_current_progress(lab, client):
    ok(client.post(TESTED, json=command(0, token='1')))
    before = count(lab)
    progress = ok(client.get(PROGRESS))
    stamp = dict(revision=progress['revision'], management_revision=progress['management_revision'],
                 scope=progress['scopes'][GROUP], review_token=ok(client.get(RECOVER))['review_token'])
    assert client.get(CHECK, params=STEP).status_code == 404
    for field in ('result', 'comment'):
        queued = edit(result='No damage', observation='No damage', observation_mode='result',
                      quick_fill=dict(stamp, field=field))
        assert client.post(DRAFTS, json=queued).status_code == 422
    assert count(lab) == before and not ok(client.get(RECOVER))['rows']
    assert ok(client.get(PROGRESS)) == progress
    assert not lab['writer'].reports


def test_retest_and_hold_invalidate_group_done_but_keep_independent_rows(lab, client):
    ok(client.post(TESTED, json=command(0, token='1')))
    original = _done(client, 1)
    manage(client, 'request', ['1'], reason='Customer request')
    assert client.post(TESTED, json=original).status_code == 409
    waiting = _done(client, 1)
    manage(client, 'hold', reason='Awaiting samples')
    assert client.post(TESTED, json=waiting).status_code == 409
    assert count(lab)[0] == 0
    manage(client, 'resume')
    saved = ok(client.post(TESTED, json=_done(client, 1)))
    assert {r['step_token'] for r in saved['adopted']} == {'10(a)', '10(b)'}
    manage(client, 'complete', ['1'])
    assert ok(client.get(RECOVER))['retest_reviews'] == [dict(group_id=GROUP, row_id=ROW, step_token='1')]
    assert count(lab)[0] == 2


def test_done_respects_exclusion_and_uses_complete_substep_identity(lab, client):
    ok(client.post(DRAFTS, json=edit(applicability='exclude', exclusion_reason='Excluded by customer')))
    for change in ({'step_token': '10'}, {'group_id': 'other'}, {'row_id': 'other'}):
        item = command(0, token='10(a)', current_execution=True) | change
        assert client.post(TESTED, json=item).status_code == 409
    saved = ok(client.post(TESTED, json=command(0, token='10(a)', current_execution=True)))
    adopted, = saved['adopted']
    assert adopted['step_token'] == '10(a)' and adopted['result'] == 'No damage'
    assert states(saved) == {'1': 'unknown', '10(a)': 'tested', '10(b)': 'unknown'}
    assert count(lab)[0] == 2 and not lab['writer'].reports


def test_done_preserves_manually_cleared_comment_and_checks_changed_sample_notes(lab, client):
    item = edit(result='No damage', observation='No damage', observation_mode='result',
                comment='', comment_edited=True)
    ok(client.post(DRAFTS, json=item))
    with lab['factory']() as session:
        session.get(ConfirmedMatrixGroupModel, GROUP).sample_note = 'Step 10: Only some samples tested'
        session.commit()
    saved = ok(client.post(TESTED, json=_done(client)))
    assert not saved['adopted']
    row, = ok(client.get(RECOVER))['rows']
    assert row['step_token'] == '1' and row['comment'] == '' and row['version'] == 1
    assert not row['decision'] and count(lab)[0] == 1


def test_specialist_source_protects_its_step_and_a_project_lock_protects_all_steps(lab, client):
    with lab['factory']() as session:
        report = ReportAuthoringRepository(session)
        target = dict(group_id=GROUP, row_id=ROW, step_token='1')
        evidence = dict(matrix_id='cmv-1', result_id='manual', target=target, kind='mechanical_qualitative')
        report.save(replace(report.get('P1'), results=(evidence,)), 0)
        session.commit()
    saved = ok(client.post(TESTED, json=_done(client)))
    assert {r['step_token'] for r in saved['adopted']} == {'10(a)', '10(b)'}
    before = count(lab)
    with lab['factory']() as session:
        public = PublicFolderWorkflowRepository(session)
        public.save_state(replace(public.get_state('P1'), sync_locked=True))
        session.commit()
    request = command(1, 'clear', token='10(a)', current_execution=True)
    assert client.post(TESTED, json=request).status_code == 423
    assert count(lab) == before and states(ok(client.get(PROGRESS))) == states(saved)
