"""Run the original-Word preview against an isolated, real Chapter 6 table."""
from unittest.mock import Mock

import pytest
from docx import Document
from docx.oxml import OxmlElement

from backend.application.report_authoring.chapters import preview_conclusion
from backend.application.report_authoring.conclusion_draft import conclusion_draft
from backend.application.report_authoring.word_verdicts import expected_verdict


FORCE = 'Mating/Withdraw force'
LIMITS = 'Mating force ≤120 N; Withdraw force ≥200 N'
PAIR = 'Mating force ≤100 N; Withdraw force ≥210 N'
STEP = dict(group_id='g', row_id='r', group_label='Ab', step_token='4', test_item=FORCE)


def preview(tmp_path, result, comment='Pass', *, item='Visual', requirement='No damage', omit_test=False,
            condition=None, description=None):
    path = tmp_path / 'original.docx'
    doc = Document()
    doc.add_paragraph('6. TEST RESULTS')
    doc.add_paragraph('Group Ab Test Results')
    fields = {'Step': '4', 'Test': item, 'Requirement': requirement, 'Result': result, 'Comment': comment}
    if description is not None:
        fields['Step Description'] = description
    if omit_test:
        del fields['Test']
    table = doc.add_table(rows=0, cols=len(fields))
    for values in (fields.keys(), fields.values()):
        for cell, value in zip(table.add_row().cells, values):
            cell.text = value
    doc.save(path)
    original = path.read_bytes()
    service = Mock()
    context = {}
    if condition is not None:
        context['matrix_id'] = 'matrix'
        service.worksheet.return_value._plan.return_value = {'groups': [
            {'id': 'g', 'rows': [{'row_id': 'r', 'token': '4', 'condition': condition}]}]}
    service._editable.return_value = (object(), context)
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
    '本次未执行热冲击测试', 'No damage. 本次未做热冲击试验',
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

@pytest.mark.parametrize('result', [
    'No damage. Test skipped', 'No damage. Test on hold', 'No damage. 本次未执行该步骤',
    'No damage. 仅完成10次循环，目标100次', 'No damage. Accept.',
    'No damage. 10 minutes dwell time',
])
def test_original_without_a_signature_cannot_bypass_observation_review(tmp_path, result):
    response = preview(tmp_path, result, item='Thermal Shock')
    assert 'awaiting confirmed results' in response['text'] and response['warnings']
    assert 'met the requirements' not in response['text']


@pytest.mark.parametrize('condition,description,result,valid', [
    ('30minutes/dwell time, 100cycles', 'Thermal Shock', 'No damage. 30 minutes dwell time', True),
    ('30minutes/dwell time, 100cycles', 'Thermal Shock', 'No damage. 10 minutes dwell time', False),
    ('30minutes/dwell time, 100cycles', 'Thermal Shock', 'No damage. 100 cycles', True),
    ('30minutes/dwell time, 100cycles', 'Test skipped', 'No damage', False),
    ('30minutes/dwell time, 100cycles', '测试暂停', 'No damage', False),
    ('Test on hold', 'Thermal Shock', 'No damage', False),
])
def test_original_result_uses_exact_plan_and_original_description(tmp_path, condition, description, result, valid):
    response = preview(tmp_path, result, item='Thermal Shock', condition=condition, description=description)
    assert ('met the requirements' in response['text']) is valid
    assert bool(response.get('warnings')) is not valid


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


@pytest.mark.parametrize("wrapper", ["plain", "row", "cell", "invalid", "single"])
def test_thermal_shock_historical_preview_requires_one_unambiguous_visible_word_row(tmp_path, wrapper):
    from backend.infrastructure.office.report_authoring.interim_scope import historical_step_outcomes

    source = tmp_path / "historical.docx"
    doc = Document()
    doc.add_paragraph("6. TEST RESULTS")
    doc.add_paragraph("Group 1 Test Results")
    table = doc.add_table(rows=0, cols=6)
    lines = [
        ("Step", "Test", "Requirement", "Step Description", "Result", "Comment"),
        ("2", "Thermal Shock", "No damage", "Thermal Shock", "No damage", "Pass"),
    ]
    if wrapper != "single":
        lines.append(("2", "Thermal Shock", "No damage", "Thermal Shock", "Damage found", "Fail"))
    for values in lines:
        for cell, value in zip(table.add_row().cells, values):
            cell.text = value
    if wrapper != "plain":
        row = table.rows[-1]
        target = row.cells[0]._tc if wrapper == "cell" else row._tr
        control = OxmlElement("w:sdt")
        content = OxmlElement("w:sdtContent")
        control.append(content)
        target.addprevious(control)
        content.append(target)
        if wrapper == "invalid":
            control.append(OxmlElement("w:sdtContent"))
    doc.save(source)
    original = source.read_bytes()
    step = dict(STEP, test_item="Thermal Shock", group_label="1", step_token="2", status="missing",
                inspection_plan=dict(condition="30minutes/dwell time, 100cycles"))
    warnings = []
    sentence = conclusion_draft([step], [step], warnings=warnings,
                                read_word_outcomes=lambda rows: historical_step_outcomes(source, rows))
    if wrapper == "single":
        assert "met the requirements" in sentence and not warnings
    else:
        assert "awaiting confirmed results" in sentence and "met the requirements" not in sentence
        assert "Step 2" in warnings[0]
    assert source.read_bytes() == original
