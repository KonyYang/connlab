"""Read the same confirmed scope through Report, Workspace and the registry."""

import pytest

from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel,
)
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_worksheet_tested import (
    GROUP, PROGRESS, ROW, TESTED, CONFIRM, DRAFTS, command, confirm, edit, group_command, leader,
)

STATUS = '/api/projects/P1/group-completion'


def seven(lab, note=None):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '1,2,3,4,5,6,7'
        db.get(ConfirmedMatrixRowModel, ROW).requirement = 'No damage'
        db.get(ConfirmedMatrixGroupModel, GROUP).sample_note = note
        db.commit()
    leader(lab, 'Engineer')
    return lab['client']


def exclude(client, token='7'):
    return ok(client.post(CONFIRM, json=confirm(step_token=token, outcome='not_applicable',
              result='N/A', comment='', observation='Excluded by customer scope')))


def check(client):
    workspace = ok(client.get(STATUS))
    row = next(p for p in ok(client.get('/api/projects/registry')) if p['project_id'] == 'P1')
    assert row['completed_group_count'] == workspace['completed_count']
    assert row['total_group_count'] == workspace['total_count']
    report = ok(client.get(PROGRESS))
    for key in ['applicable', 'tested', 'eligible', 'not_applicable', 'unknown', 'not_tested', 'incomplete', 'conflict']:
        assert workspace['summary'][key] == row['test_progress'][key]
        for group in workspace['groups']:
            assert group['summary'][key] == report['group_counts'][group['group_id']][key]
    return workspace['groups'][0]


@pytest.mark.parametrize('kind,applicable,eligible,completed', [
    ('not_applicable', 6, 6, True), ('incomplete', 7, 6, False), ('unknown', 7, 7, False),
])
def test_actual_denominator_and_bulk_scope(lab, kind, applicable, eligible, completed):
    client = seven(lab, 'Step 7: tested 2/5 samples' if kind == 'incomplete' else None)
    if kind == 'unknown':
        ok(client.post(DRAFTS, json=edit(step_token='7', result='N/A', comment='')))
        for n in range(6):
            saved = ok(client.post(TESTED, json=command(n, token=str(n+1))))
    else:
        if kind == 'not_applicable':
            exclude(client)
        saved = ok(client.post(TESTED, json=group_command(client, 0)))
        assert saved['changed'] == 6
    group = check(client)
    assert group['completed'] is completed and not group['passed']
    counts = group['summary']
    assert counts['total'] == 7 and counts['applicable'] == applicable
    assert counts['eligible'] == eligible and counts['tested'] == 6 and counts[kind] == 1
    assert saved['group_counts'][GROUP]['tested'] == 6


def test_all_excluded_is_neither_complete_nor_pass(lab):
    client = seven(lab)
    for i in range(1, 8):
        exclude(client, str(i))
    assert check(client)['status'] == 'not_applicable'
    view = ok(client.get(STATUS))
    assert view['total_count'] == 1 and view['summary']['na_groups'] == 1
    assert view['completed_count'] == 0 and not view['groups'][0]['passed']


def test_late_exclusion_preserves_history_without_silently_reinstating_it(lab):
    client = seven(lab)
    request = group_command(client, 0)
    ok(client.post(TESTED, json=request))
    exclude(client)
    assert check(client)['summary']['tested'] == 6
    assert client.post(TESTED, json=command(1, 'undo', undo_request_id=request['request_id'])).status_code == 409
    cleared = ok(client.post(TESTED, json=group_command(client, 1, 'clear')))
    assert cleared['changed'] == 6
    ok(client.post(DRAFTS, json=edit(1, step_token='7')))
    row = check(client)['steps'][6]
    assert row['state'] == 'tested' and row['restriction'] == 'conflict' and not row['effective_tested']
    ok(client.post(TESTED, json=command(2, 'clear', token='7')))
    ok(client.post(TESTED, json=group_command(client, 3)))
    assert check(client)['completed']


def test_expired_exclusion_never_reactivates_earlier_execution(lab):
    client = seven(lab)
    ok(client.post(TESTED, json=group_command(client, 0)))
    exclude(client)
    assert check(client)['summary']['applicable'] == 6
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, ROW).requirement = 'No deformation'
        db.commit()
    group = check(client)
    assert group['summary']['applicable'] == 7
    assert not group['completed'] and group['steps'][6]['restriction'] == 'conflict'


@pytest.mark.parametrize('outcome', ['pass', 'fail'])
def test_completed_group_verdict_requires_verified_evidence(lab, outcome):
    client = seven(lab)
    ok(client.post(TESTED, json=group_command(client, 0)))
    assert check(client)['summary']['pending_review'] == 7
    for index in range(1, 8):
        evidence = confirm(step_token=str(index))
        if index == 4 and outcome == 'fail':
            evidence.update(result='Damage observed', comment='Fail', observation='Sample 3 cracked', outcome='fail')
        ok(client.post(CONFIRM, json=evidence))
    group = check(client)
    assert group['completed'] and group['passed'] == (outcome == 'pass')
    assert group['summary']['verified_fail'] == int(outcome == 'fail')
    assert group['summary']['pending_review'] == 0


def test_later_matrix_execution_contradiction_is_visible(lab):
    client = seven(lab)
    ok(client.post(TESTED, json=group_command(client, 0)))
    with lab['factory']() as db:
        db.get(ConfirmedMatrixGroupModel, GROUP).sample_note = 'Step 7: Not tested'
        db.commit()
    group = check(client)
    assert group['status'] == 'check_execution' and not group['completed']
    assert group['summary']['tested'] == 6 and group['summary']['conflict'] == 1


def test_historical_attestation_notes_conflict_and_true_undo(lab):
    client = seven(lab)
    url = STATUS + '/' + ok(client.get(STATUS))['groups'][0]['group_key']
    payload = {'confirmed_matrix_id': 'cmv-1'}
    original = ok(client.put(url, json=dict(payload, completed=True, description='Retain me')))['groups'][0]
    assert original['historical'] and original['summary']['tested'] == 0
    ok(client.post(TESTED, json=command(0, token='1')))
    assert check(client)['historical']
    ok(client.post(TESTED, json=group_command(client, 1)))
    assert not check(client)['historical']
    clear = command(2, 'clear', token='2')
    ok(client.post(TESTED, json=clear))
    assert check(client)['status'] == 'check_completion'
    note = dict(payload, description='New note', expected_event_id=original['event_id'])
    saved = ok(client.put(url, json=note))['groups'][0]
    assert not saved['completed']
    assert client.put(url, json=dict(note, description='stale')).status_code == 409
    assert check(client)['description'] == 'New note'
    ok(client.put(url, json=dict(note, description='', expected_event_id=saved['event_id'])))
    assert not check(client)['completed']
    ok(client.post(TESTED, json=command(3, 'undo', undo_request_id=clear['request_id'])))
    restored = check(client)
    assert restored['completed'] and not restored['historical']
    assert restored['description'] == '' and restored['completed_at'] == original['completed_at']

def test_unrecognized_matrix_token_never_disappears_into_a_completed_group(lab):
    client = seven(lab)
    ok(client.post(TESTED, json=group_command(client, 0)))
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value += ',missing'
        db.commit()
    group = check(client)
    assert group['status'] == 'check_matrix' and not group['completed'] and not group['passed']
