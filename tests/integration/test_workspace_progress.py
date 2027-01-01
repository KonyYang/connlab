"""Read the same confirmed scope through Report, Workspace and the registry."""

import pytest

from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel,
)
from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_worksheet_tested import (
    GROUP, PROGRESS, ROW, TESTED, DRAFTS, command, group_command, leader,
)
from tests.integration.test_worksheet_drafts import confirm, edit

STATUS = '/api/projects/P1/group-completion'


def seven(lab, note=None):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '1,2,3,4,5,6,7'
        db.get(ConfirmedMatrixRowModel, ROW).requirement = 'No damage'
        db.get(ConfirmedMatrixGroupModel, GROUP).sample_note = note
        db.commit()
    leader(lab, 'Engineer')
    return lab['client']


def exclude(lab, token='7'):
    return seed_signed(lab, confirm(step_token=token, outcome='not_applicable',
                                   result='N/A', comment='', observation='Excluded by customer scope'))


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
            exclude(lab)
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
        exclude(lab, str(i))
    assert check(client)['status'] == 'not_applicable'
    view = ok(client.get(STATUS))
    assert view['total_count'] == 1 and view['summary']['na_groups'] == 1
    assert view['completed_count'] == 0 and not view['groups'][0]['passed']


def test_late_exclusion_preserves_history_without_silently_reinstating_it(lab):
    client = seven(lab)
    request = group_command(client, 0)
    ok(client.post(TESTED, json=request))
    exclude(lab)
    assert check(client)['summary']['tested'] == 6
    assert client.post(TESTED, json=command(1, 'undo', undo_request_id=request['request_id'])).status_code == 409
    cleared = ok(client.post(TESTED, json=group_command(client, 1, 'clear')))
    assert cleared['changed'] == 6
    ok(client.post(DRAFTS, json=edit(1, step_token='7')))
    row = check(client)['steps'][6]
    assert row['state'] == 'tested' and row['restriction'] == 'conflict' and not row['effective_tested']
    ok(client.post(TESTED, json=command(2, 'clear', token='7')))
    ok(client.post(TESTED, json=group_command(client, 3)))
    group = check(client)
    assert group['summary']['tested'] == group['summary']['applicable'] == 7
    assert not group['steps'][6]['restriction'] and not group['passed']


def test_expired_exclusion_never_reactivates_earlier_execution(lab):
    client = seven(lab)
    ok(client.post(TESTED, json=group_command(client, 0)))
    exclude(lab)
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
        seed_signed(lab, evidence)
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

def test_registry_with_word_keeps_execution_scope_and_defers_reported_failure(lab):
    from tests.integration.test_worksheet_adoption import WORD, original

    client = lab['client']
    original(lab)
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(result='Damage', comment='Fail', basis=basis)))
    ok(client.post(TESTED, json=group_command(client, 0)))
    rows = ok(client.get('/api/projects/registry'))
    project = next(p for p in rows if p['project_id'] == 'P1')
    assert project['test_progress']['evidence_pending']
    assert project['test_progress']['tested'] == 1
    group = check(client)
    assert group['summary']['reported_fail'] == 1 and group['completed'] and not group['passed']


def test_word_conflict_invalidates_adopted_exclusion_on_all_surfaces(lab):
    from docx import Document
    from tests.integration.test_worksheet_adoption import WORD, adopt, command as adoption, original, sync

    client = lab['client']
    leader(lab, 'Engineer')
    path = original(lab)
    evidence = confirm(outcome='not_applicable', basis=ok(client.get(WORD))['basis'],
                       result='N/A', comment='N/A', observation='Excluded by customer scope')
    seed_signed(lab, evidence)
    ok(adopt(client, adoption(client)))
    assert check(client)['status'] == 'not_applicable'
    doc = Document(path)
    for table in doc.tables:
        if len(table.columns) == 6:
            table.rows[1].cells[4].text = 'Damage observed'
            table.rows[1].cells[5].text = 'Fail'
    doc.save(path)
    sync(client)
    after = path.read_bytes()
    group = check(client)
    assert group['summary']['applicable'] == group['summary']['eligible'] == 1
    assert group['steps'][0]['review_required'] and not group['steps'][0]['not_applicable']
    assert path.read_bytes() == after


def test_reviewed_specialist_exclusion_requires_current_source(lab):
    from tests.integration.test_report_preparation_coverage import confirm_cr, upload

    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, ROW).test_item = 'Contact Resistance (CR)'
        db.commit()
    client = lab['client']
    ok(client.post(TESTED, json=group_command(client, 0)))
    state = ok(upload(lab, role='cr', name='CR.csv', content=b'SN,V,I\nSN1,50,100\n'))
    reviewed = confirm_cr(lab, state, outcome='not_applicable')
    assert check(client)['status'] == 'not_applicable'
    assert ok(client.post(TESTED, json=group_command(client, 1)))['changed'] == 0
    ok(upload(lab, role='cr', name='CR.csv', revision=reviewed['revision'],
              content=b'SN,V,I\nSN1,60,100\n'))
    group = check(client)
    assert group['summary']['applicable'] == 1 and not group['completed']
    assert group['steps'][0]['restriction'] == 'conflict'

def test_missing_original_warns_once_without_manufacturing_failures(lab):
    from tests.integration.test_worksheet_adoption import original

    path = original(lab)
    path.rename(path.with_suffix('.unavailable'))
    status = ok(lab['client'].get(STATUS))
    assert status['word_unverified']
    assert status['summary']['verified_fail'] == status['summary']['verified_pass'] == 0
    assert status['summary']['review_required'] == 0 and not status['groups'][0]['passed']
