"""The second Tab must check current facts even if the first draft is still queued."""
from dataclasses import replace
from uuid import uuid4

import pytest

from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixGroupModel
from backend.infrastructure.storage.repositories.public_folder_workflow import PublicFolderWorkflowRepository
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository
from tests.integration.test_group_management import manage
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_results_worksheet import PLAN
from tests.integration.test_worksheet_batch import count, leader, scope
from tests.integration.test_worksheet_drafts import CONFIRM, DRAFTS, RECOVER, confirm, edit
from tests.integration.test_worksheet_tested import GROUP, PROGRESS, ROW, TESTED, command, group_command


CHECK = PLAN + '/quick-check'
STEP = dict(matrix_id='cmv-1', group_id=GROUP, row_id=ROW, step_token='1')


@pytest.fixture
def client(lab):
    scope(lab)
    leader(lab, 'Engineer')
    return lab['client']


def check(client, status=200, **changes):
    response = client.get(CHECK, params=STEP | changes)
    assert response.status_code == status, response.text
    assert response.headers['cache-control'] == 'no-store'
    return response.json()


def stamp(client):
    current = ok(client.get(PROGRESS))
    return dict(revision=current['revision'], management_revision=current['management_revision'],
                scope=current['scopes'][GROUP], review_token=ok(client.get(RECOVER))['review_token'])


def test_each_tab_checks_fresh_execution_without_writing_or_granting_a_future_save(lab, client):
    check(client, 409)
    ok(client.post(TESTED, json=command(0, token='1')))
    before = count(lab)
    source = stamp(client)
    expected = dict(project_id='P1', **STEP, **source)
    assert check(client) == expected
    assert count(lab) == before
    first = edit(result='No damage', observation='No damage', observation_mode='result', comment='',
                 quick_fill=dict(source, field='result'))
    saved = ok(client.post(DRAFTS, json=first))
    assert check(client) == expected
    ok(client.post(TESTED, json=command(1, 'clear', token='1')))
    after_clear = count(lab)
    check(client, 409)
    second = dict(first, request_id=str(uuid4()), expected_version=1, comment='Pass',
                  quick_fill=dict(source, field='comment'))
    assert client.post(DRAFTS, json=second).status_code == 409
    assert count(lab) == after_clear
    recovered, = ok(client.get(RECOVER))['rows']
    assert recovered.pop('quick_issue') and recovered == saved
    ok(client.post(TESTED, json=command(2, token='1')))
    check(client, 409)  # The old Result was accepted before execution was withdrawn.
    assert not lab['writer'].reports


def test_retest_hold_and_completion_are_checked_per_step_even_before_the_review_token_changes(client):
    ok(client.post(TESTED, json=group_command(client, 0)))
    original = check(client)
    manage(client, 'request', ['1'], reason='Customer request')
    check(client, 409)
    adjacent = check(client, step_token='10(a)')
    assert adjacent['review_token'] == original['review_token']
    assert adjacent['management_revision'] == 1 and adjacent['scope'] != original['scope']
    manage(client, 'hold', reason='Awaiting samples')
    check(client, 409, step_token='10(a)')
    manage(client, 'resume')
    manage(client, 'cancel', ['1'], reason='Scope confirmed')
    assert check(client) == dict(project_id='P1', **STEP, **stamp(client))
    manage(client, 'request', ['1'], reason='New samples')
    manage(client, 'complete', ['1'])
    check(client, 409)
    assert check(client, step_token='10(b)')['review_token'] != original['review_token']


def test_exclusions_do_not_trigger_word_comparison_and_only_the_exact_tested_step_is_eligible(lab, client, monkeypatch):
    ok(client.post(CONFIRM, json=confirm(result='N/A', comment='', outcome='not_applicable',
                                         observation='Excluded by customer scope')))
    ok(client.post(TESTED, json=command(0, token='10(a)')))
    source = stamp(client)
    before = count(lab)
    monkeypatch.setattr(ReportAuthoringRepository, 'get', lambda *args: pytest.fail('Loaded Word ancestry'))
    assert check(client, step_token='10(a)') == STEP | source | dict(project_id='P1', step_token='10(a)')
    for change in ({}, {'matrix_id': 'old'}, {'group_id': 'other'}, {'row_id': 'other'},
                   {'step_token': '10'}, {'step_token': '10(b)'}):
        check(client, 409, **change)
    assert count(lab) == before
    assert not lab['writer'].reports


def test_preflight_protects_identical_manual_text_and_rechecks_changed_sample_notes(lab, client):
    ok(client.post(TESTED, json=group_command(client, 0)))
    ok(client.post(DRAFTS, json=edit(result='No damage', observation='No damage', observation_mode='result', comment='')))
    check(client, 409)
    check(client, step_token='10(a)')
    with lab['factory']() as session:
        session.get(ConfirmedMatrixGroupModel, GROUP).sample_note = 'Step 10: Only some samples tested'
        session.commit()
    check(client, 409, step_token='10(a)')


def test_new_specialist_source_protects_its_step_and_a_project_lock_protects_all_steps(lab, client):
    ok(client.post(TESTED, json=group_command(client, 0)))
    check(client)
    with lab['factory']() as session:
        report = ReportAuthoringRepository(session)
        target = dict(group_id=GROUP, row_id=ROW, step_token='1')
        evidence = dict(matrix_id='cmv-1', result_id='manual', target=target, kind='mechanical_qualitative')
        report.save(replace(report.get('P1'), results=(evidence,)), 0)
        session.commit()
    check(client, 409)
    check(client, step_token='10(a)')
    with lab['factory']() as session:
        public = PublicFolderWorkflowRepository(session)
        public.save_state(replace(public.get_state('P1'), sync_locked=True))
        session.commit()
    check(client, 409, step_token='10(a)')


def test_unavailable_management_read_cannot_reuse_previous_success(lab, client, monkeypatch, caplog, tmp_path):
    from io import BytesIO
    from zipfile import ZipFile

    ok(client.post(TESTED, json=command(0, token='1')))
    before = count(lab)
    check(client)

    def unavailable(*args):
        raise OSError('Injected management read failure')

    caplog.set_level('INFO', logger='connlab.operations')
    monkeypatch.setattr(WorksheetRepository, 'management_events', unavailable)
    assert 'review_token' not in check(client, 503)
    assert count(lab) == before
    monkeypatch.setattr('backend.api.routes_diagnostics.log_destination', lambda: (tmp_path, None))
    messages = [r.getMessage() for r in caplog.records if r.name == 'connlab.operations']
    (tmp_path / 'connlab.log').write_text('\n'.join(messages), encoding='utf-8')
    with ZipFile(BytesIO(client.get('/api/support/diagnostics').content)) as bundle:
        exported = bundle.read('logs/connlab.log').decode('utf-8')
    assert all(field in exported for field in ('worksheet_quick_check', 'verify_eligibility', 'OSError', '503'))
    assert GROUP not in exported and 'Injected management read failure' not in exported


def test_undo_requires_the_exact_draft_and_live_round_without_changing_tab_or_writing(lab, client, monkeypatch):
    ok(client.post(TESTED, json=command(0, token='1')))
    source = stamp(client)
    expected = dict(project_id='P1', **STEP, **source)
    assert check(client, restore_version=0) == expected
    check(client, 409, restore_version=1)
    assert client.get(CHECK, params=STEP | dict(restore_version=-1)).status_code == 422
    first = edit(result='No damage', observation='No damage', observation_mode='result', comment='',
                 quick_fill=dict(source, field='result'))
    ok(client.post(DRAFTS, json=first))
    assert check(client, restore_version=1) == check(client) == expected
    second = dict(first, request_id=str(uuid4()), expected_version=1, comment='Pass',
                  quick_fill=dict(source, field='comment'))
    ok(client.post(DRAFTS, json=second))
    check(client, 409)
    check(client, 409, restore_version=1)
    assert check(client, restore_version=2) == expected
    abnormal = edit(2, result='Cracks', observation='Cracks', observation_mode='result', comment='')
    ok(client.post(DRAFTS, json=abnormal))
    before = count(lab)
    with monkeypatch.context() as patch:
        patch.setattr(ReportAuthoringRepository, 'get', lambda *args: pytest.fail('Loaded Word ancestry'))
        check(client, 409)
        check(client, 409, restore_version=2)
        assert check(client, restore_version=3) == expected
    assert count(lab) == before
    manage(client, 'request', ['1'], reason='Check the specimen')
    check(client, 409, restore_version=3)
    manage(client, 'cancel', ['1'], reason='Scope confirmed')
    check(client, 409, restore_version=3)


def test_undo_cannot_borrow_another_step_or_replace_manual_text(client):
    ok(client.post(TESTED, json=group_command(client, 0)))
    second = edit(result='No damage', observation='No damage', observation_mode='result',
                  quick_fill=dict(stamp(client), field='comment'))
    ok(client.post(DRAFTS, json=second))
    manual = edit(result='Cracks', observation='Cracks', observation_mode='result', comment='')
    ok(client.post(DRAFTS, json=dict(manual, step_token='10(a)')))
    check(client, 409, step_token='10(a)', restore_version=1)
    typed = edit(1, result='No damage', observation='No damage', observation_mode='result', comment_edited=True)
    ok(client.post(DRAFTS, json=typed))
    check(client, 409, restore_version=2)
    ok(client.post(DRAFTS, json=dict(manual, expected_version=2, request_id=str(uuid4()))))
    check(client, 409, restore_version=3)
