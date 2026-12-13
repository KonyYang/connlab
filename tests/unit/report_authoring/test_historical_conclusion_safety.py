"""Run the original-Word preview against an isolated, real Chapter 6 table."""
from unittest.mock import Mock

import pytest
from docx import Document

from backend.application.report_authoring.chapters import preview_conclusion
from backend.application.report_authoring.conclusion_draft import conclusion_draft
from backend.application.report_authoring.word_verdicts import expected_verdict


FORCE = 'Mating/Withdraw force'
LIMITS = 'Mating force ≤120 N; Withdraw force ≥200 N'
PAIR = 'Mating force ≤100 N; Withdraw force ≥210 N'
STEP = dict(group_id='g', row_id='r', group_label='Ab', step_token='4', test_item=FORCE)


def preview(tmp_path, result, comment='Pass', *, item='Visual', requirement='No damage', omit_test=False):
    path = tmp_path / 'original.docx'
    doc = Document()
    doc.add_paragraph('6. TEST RESULTS')
    doc.add_paragraph('Group Ab Test Results')
    fields = {'Step': '4', 'Test': item, 'Requirement': requirement, 'Result': result, 'Comment': comment}
    if omit_test:
        del fields['Test']
    table = doc.add_table(rows=0, cols=len(fields))
    for values in (fields.keys(), fields.values()):
        for cell, value in zip(table.add_row().cells, values):
            cell.text = value
    doc.save(path)
    original = path.read_bytes()
    service = Mock()
    service._editable.return_value = (object(), {})
    service._current_output.return_value = dict(base_source_id='base', artifact=dict(
        source_id='original', file_name=path.name, role='original', size_bytes=len(original),
        sha256='hash', created_at='today'))
    service._source.return_value.role = 'original'
    service.assets.path.return_value = path
    service.working_coverage.return_value = {'rows': [dict(STEP, test_item=item, status='missing')]}
    response = preview_conclusion(service, 'project', 'output', 1, [STEP])
    assert path.read_bytes() == original
    return response


@pytest.mark.parametrize('result', [
    'TBD', 'To be confirmed', '  t.B.d.  ', '[TBD]', '(TO BE CONFIRMED).', 'TBC!',
    'To be determined', 'Result: [T.B.C.]', 'No damage\nFinal: TBD', '待确认', '...', '',
    'Damage observed', 'Cracks found', 'Breakdown occurred', 'Out of specification',
    'Did not pass', 'Not acceptable', 'No damage, but cracks were found',
    'T–B–D', '[T_B_D]', 'To-be-confirmed!', '未通过', '击穿', 'Arc-over observed', 'NG',
    'Not OK', 'No damage, cracks found', 'No breakdown, flashover detected',
    '[N/A]', 'N.A.', 'Not applicable!', 'No result', 'Not measured', 'Not recorded',
    '[To be assigned]', 'Not yet conducted', 'N.G.', 'No data available', '待测',
    'Not yet confirmed', 'No observations recorded', '[Pending!]', 'No results available',
    'No evidence of arc-over, insulation breakdown occurred', 'No damage\nCracks observed',
])
def test_unfinished_or_contradictory_result_is_not_pass(tmp_path, result):
    response = preview(tmp_path, result)
    assert 'met the requirements' not in response['text']
    assert 'awaiting confirmed results' in response['text']
    assert 'Step 4' in ' '.join(response['warnings'])


@pytest.mark.parametrize('result,comment,phrase', [
    ('No detriment', 'Passed.', 'met the requirements'),
    ('No cracks or damage', 'Pass', 'met the requirements'),
    ('No evidence of mechanical damage', 'Pass', 'met the requirements'),
    ('Breakdown was not observed', 'Pass', 'met the requirements'),
    ('No breakdown/flashover', 'Pass', 'met the requirements'),
    ('未击穿', 'Pass', 'met the requirements'),
    ('No evidence of arc-over or insulation breakdown; Leakage current≤7nA', 'Pass', 'met the requirements'),
    ('No evidence of arc-over, insulation breakdown ,Leakage current≤7nA', 'Pass', 'met the requirements'),
    ('No arc-over, no insulation breakdown', 'Pass', 'met the requirements'),
    ('No visible damage or cracks', 'Pass', 'met the requirements'),
    ('SN_TBD1 measured [0.20 mΩ]', 'Pass', 'met the requirements'),
    ('Damage observed', 'Fail', 'did not meet'),
    ('On-going', '/', 'marked On-going'), ('N/A', '/', 'not applicable'),
    ('No damage observed', 'Fail', 'awaiting confirmed results'),
])
def test_preserve_explicit_human_observations_and_check_verdict(tmp_path, result, comment, phrase):
    response = preview(tmp_path, result, comment)
    assert phrase in response['text']
    assert bool(response.get('warnings')) == ('awaiting' in phrase)


@pytest.mark.parametrize('result,requirement,omit_test', [
    ('Mating force ≤100 N', LIMITS, False), ('Withdraw force ≥210 N', LIMITS, False),
    ('Mating force ≤100 N', LIMITS, True), ('Mating force ≤100 N; Withdraw force TBD', LIMITS, False),
    ('Mating force ≤100 N; Withdraw force ≤210 N', LIMITS, False),
    ('Mating force 130 N; Withdraw force 210 N', LIMITS, False),
    ('Mating force 100 N; Withdraw force 210 kgf', LIMITS, False),
    (PAIR + '; Mating force 135 N', LIMITS, False), (PAIR, '', False), ('Pass', LIMITS, False),
    ('Mating force ≤120N; Withdraw force 200N', 'Mating force <120 N; Withdraw force ≥200 N', False),
    ('Mating force 100 N; Withdraw force ≥200N', 'Mating force ≤120 N; Withdraw force >200 N', False),
    ('Mating force 100 N; Withdraw force ≥200N', 'Mating force ≤120 N', False),
    ('Mating force 10² N; Withdraw force ≥200N', LIMITS, False),
])
def test_force_original_requires_proof_for_each_direction(tmp_path, result, requirement, omit_test):
    response = preview(tmp_path, result, item=FORCE, requirement=requirement, omit_test=omit_test)
    assert 'awaiting confirmed results' in response['text']
    assert 'met the requirements' not in response['text']
    assert 'Step 4' in ' '.join(response['warnings'])


@pytest.mark.parametrize('result', [PAIR, 'Withdrawal: 210 N\nMating: 100 N', 'MF=120N; UMF=200N',
                                    'Mating force ≤100 N / Withdraw force ≥210 N',
                                    'Maximum mating force: 100 N\nMinimum un-mating force: 210 N'])
def test_force_original_accepts_a_clear_manual_pair(tmp_path, result):
    response = preview(tmp_path, result, item=FORCE, requirement=LIMITS)
    assert 'met the requirements' in response['text']
    assert not response.get('warnings')


def test_explicit_force_failure_and_contradictory_verdict(tmp_path):
    bad = preview(tmp_path, 'Mating 135 N; Withdrawal 210 N', 'Fail', item=FORCE, requirement=LIMITS)
    assert 'did not meet' in bad['text']
    conflict = preview(tmp_path, PAIR, 'Fail', item=FORCE, requirement=LIMITS)
    assert 'awaiting' in conflict['text'] and conflict['warnings']
    ambiguous = preview(tmp_path, 'Mating ≤135 N; Withdrawal 210 N', 'Fail', item=FORCE, requirement=LIMITS)
    assert 'awaiting' in ambiguous['text'] and ambiguous['warnings']


@pytest.mark.parametrize('components,verdict,phrase', [
    (['mating'], 'Pending', 'awaiting'), (['unmating'], 'Pending', 'awaiting'),
    (['mating', 'mating'], 'Pending', 'awaiting'),
    (['mating', 'unmating'], 'Pass', 'met the requirements'),
    (['mating', 'unmating', 'mating'], 'Pending', 'awaiting'),
    (['ir'], 'Pending', 'awaiting'),
])
def test_structured_and_word_verdict_use_same_required_directions(components, verdict, phrase):
    evidence = [dict(result_id=str(i), status='applied', outcome='pass', component=c)
                for i, c in enumerate(components)]
    row = dict(STEP, status='ready', applied_result_ids=[e['result_id'] for e in evidence], evidence=evidence)
    results = [dict(target=STEP, outcome='pass', kind='electrical' if c == 'ir' else 'mechanical',
                    data={'test_type': c} if c == 'ir' else {'force_component': c}) for c in components]
    assert phrase in conclusion_draft([row], [STEP])
    assert expected_verdict(results) == verdict


def test_a_scoped_waiver_is_not_a_force_measurement_or_a_pass():
    waiver = dict(target=STEP, kind='external_reference', outcome='not_applicable', data={})
    row = dict(STEP, status='not_applicable', applied_result_ids=['waiver'],
               evidence=[dict(component='external_reference', result_id='waiver',
                              status='applied', outcome='not_applicable')])
    assert 'not applicable' in conclusion_draft([row], [STEP])
    assert expected_verdict([waiver]) == 'N/A'
    first = dict(target=STEP, kind='mechanical', data={'force_component': 'mating'}, outcome='pass',
                 profile={'applied_force_outcomes': {'unmating': 'pass'}})
    assert expected_verdict([first]) == 'Pending'
    assert expected_verdict([waiver, first]) == expected_verdict([first, waiver]) == 'Pending'
