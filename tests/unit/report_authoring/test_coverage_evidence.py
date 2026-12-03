from backend.application.report_authoring.coverage import report_coverage
from backend.domain.report_authoring import ReportAuthoringState, ReportSource


def step(token):
    return dict(group_id='group', row_id='row', group_label='A', step_token=token, test_item='IR & DWV')


def reading(identifier, component, outcome='pass', token='3a'):
    return dict(result_id=identifier, source_id='s', kind='electrical', target=step(token),
                profile={'anchor': 'B7'}, outcome=outcome,
                data={'sheet_name': 'Readings', 'workbook_component': component})


def coverage(records, applied, errors=None):
    state = ReportAuthoringState(project_id='P', results=tuple(records),
        sources=(ReportSource('s', 'electrical', 'Record.xlsx', 'hash', 100, ''),))
    return report_coverage(state, {'matrix_id': 'M', 'steps': [step('3a'), step('3b')]},
                           applied_result_ids=applied, result_errors=errors or {})['rows']


def test_effective_components_keep_alternatives_and_stale_history_separate_by_full_step():
    rows = coverage([reading('retired', 'ir'), reading('alternative', 'ir'), reading('used', 'ir'),
                     reading('fail', 'dwv', 'fail'), reading('other', 'ir', token='3b')],
                    ['used', 'fail', 'other'], {'retired': 'Older Matrix.'})
    assert rows[0]['status'] == 'ready'
    evidence = {item['result_id']: item for item in rows[0]['evidence']}
    assert evidence['used'] == dict(result_id='used', component='ir', source='Record.xlsx',
                                    locator='Readings!B7', outcome='pass', status='applied', reason='')
    assert evidence['fail']['outcome'] == 'fail'
    assert evidence['alternative']['status'] == 'available'
    assert evidence['retired']['status'] == 'stale'
    assert evidence['retired']['reason'] == 'Older Matrix.'
    assert rows[1]['status'] == 'needs_review'
    assert any('dwv' in reason for reason in rows[1]['reasons'])
    assert [item['result_id'] for item in rows[1]['evidence']] == ['other']


def test_stale_applied_evidence_cannot_be_resolved_by_an_available_replacement():
    row = coverage([reading('old', 'ir'), reading('new', 'ir'), reading('d', 'dwv')],
                   ['old'], {'old': 'Newer file.'})[0]
    assert row['status'] == 'needs_review'
    assert row['applied_result_ids'] == []
    assert 'Newer file.' in row['reasons']


def test_all_required_components_explicitly_not_applicable_preserve_that_outcome():
    row = coverage([reading('i', 'ir', 'not_applicable'), reading('d', 'dwv', 'not_applicable')],
                   ['i', 'd'])[0]
    assert row['status'] == 'not_applicable'
    assert {item['outcome'] for item in row['evidence']} == {'not_applicable'}
