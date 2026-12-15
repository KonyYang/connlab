"""Check the actual saved sentence and adopted context independently of its template."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from backend.application.report_authoring.wording import purpose_facts
from backend.application.report_authoring.wording_scope import check_review, conclusion_facts, evidence_details
from tests.unit.report_authoring.test_wording import report
from tests.unit.report_authoring.test_wording_measurements import measured
from tests.unit.report_authoring.test_wording_scenarios import row


SHORT = 'The samples successfully completed the tested items and met the specified requirements.'
SECTION = ('The samples successfully completed all test items for Section 9.7 and met '
           'the specified requirements of AFCI product specification GS-12-5000 (Rev. 3).')


def reviewed(text, rows, *, scope=None, basis='GS-12-5000 (Rev. 3) Section 9.7', rules=None):
    facts = purpose_facts(report(applicable_specification=basis))
    return check_review(text, dict(rows=rows), scope or rows, {}, SimpleNamespace(results=[]), {},
                        basis=facts, rules=rules)


def test_project_has_independent_short_and_scoped_conclusions():
    rows = [row('1', 'pass'), row('2', 'pass')]
    reviewed(SECTION, rows)
    reviewed(SHORT, rows)
    reviewed(SHORT + ' See Section 6 for details.', rows)
    reviewed(SECTION.replace('all test items for Section 9.7', 'the test items'), rows)
    reviewed('Completed in the laboratory. ' + SHORT, rows)
    with pytest.raises(ValueError, match='product'):
        reviewed(SHORT.replace('samples', 'Old housing'), rows)
    with pytest.raises(ValueError, match='section'):
        reviewed(SHORT.rstrip('.') + ' under Clause 9.9.', rows)
    for changed in ('9.8', '', '9.70'):
        with pytest.raises(ValueError, match='section|Section'):
            reviewed(SECTION.replace('9.7', changed), rows)
    with pytest.raises(ValueError, match='section|Section'):
        reviewed(SECTION.replace(' for Section 9.7', ''), rows)
    for before, after in [('5000', '4000'), ('Rev. 3', 'Rev. 4'), ('Rev. 3', 'Rev. 30')]:
        with pytest.raises(ValueError, match='specification'):
            reviewed(SECTION.replace(before, after), rows)
    with pytest.raises(ValueError, match='scope'):
        reviewed(SECTION, rows, scope=rows[:1])


def test_manual_blanket_pass_cannot_be_confirmed_for_pending_or_failed_items():
    for missing in (dict(row('2', 'pending'), applied_result_ids=[], evidence=[]),
                    row('2', 'not_applicable'), row('2', 'fail')):
        rows = [row('1', 'pass'), missing]
        if missing['status'] == 'not_applicable':
            reviewed(SHORT, rows)
        else:
            with pytest.raises(ValueError):
                reviewed(SHORT + ' Step 2 is pending.', rows)
            with pytest.raises(ValueError):
                reviewed('The samples met the requirements. Step 2 is pending.', rows)
        with pytest.raises(ValueError):
            reviewed(SECTION, rows)
    with pytest.raises(ValueError):
        reviewed(SHORT + ' Step 2 failed.', [row('1','pass'), row('2','fail')])
    with pytest.raises(ValueError):
        reviewed(SHORT, [row('1', 'not_applicable')])


def test_matrix_item_name_and_section_are_available_with_unfinished_results():
    item = dict(row('1', 'pending'), test_item='Long-term damp heat Testing',
                evidence=[], applied_result_ids=[])
    basis = purpose_facts(report(applicable_specification='GS-12-5000 (Rev. 3) Section 9.7'))
    decision = conclusion_facts(SimpleNamespace(results=[]), {}, {'rows':[item]}, basis)
    assert decision['values']['section'] == '9.7'
    assert decision['values']['test_name'] == 'Long-term damp heat'
    assert 'statement' not in decision['values']
    item['evidence'] = [dict(component='external_reference', outcome='pass', result_id='src', status='applied')]
    item.update(status='ready', applied_result_ids=['src'])
    single = SHORT.replace('tested items', 'long-term damp heat test item')
    reviewed(single, [item], basis='GS-12-5000 (Rev. 3)')
    with pytest.raises(ValueError, match='test item'):
        reviewed(single.replace('damp heat', 'salt spray'), [item], basis='GS-12-5000 (Rev. 3)')


def _numeric(measured, text, **conditions):
    state, context, rows = measured
    rows[0].update(status='needs_review', group_label='A')
    details = dict(kind='measurement', source_id='record', locator='G5', result_id='m', **conditions) if conditions else {}
    return check_review(text, dict(rows=rows), rows, details, state, context)


def test_wording_after_treatment_accepts_known_bound_without_printing_ambient(measured):
    short = ('The maximum temperature rises ≤21.02°C when the product after the salt spray exposure '
             'was energized at 480.0A.')
    conditions = dict(preconditioning='Salt spray', rise_relation='≤')
    assert _numeric(measured, short, **conditions)
    for phrase in ('before', 'without', 'after 36 hours of', 'not after'):
        with pytest.raises(ValueError, match='preconditioning'):
            _numeric(measured, short.replace('after', phrase), **conditions)
    with pytest.raises(ValueError, match='preconditioning'):
        _numeric(measured, short.replace('exposure', 'exposure for 36 hours'), **conditions)
    for before, after in [('≤',''), ('≤','<'), ('salt spray','humidity'), ('480.0A','480A')]:
        with pytest.raises(ValueError):
            _numeric(measured, short.replace(before, after), **conditions)
    with pytest.raises(ValueError):
        _numeric(measured, short, rise_relation='≤')


def test_single_test_in_a_longer_matrix_needs_a_matching_project_item():
    rows = [dict(row('1', 'pass'), test_item='Visual examination'),
            dict(row('2', 'pass'), test_item='Long-Term Damp Heat')]
    for item in rows:
        item['evidence'][0]['component'] = 'external_reference'
    basis = purpose_facts(report(test_description='Long-term damp heat testing'))
    state = SimpleNamespace(results=[])
    decision = conclusion_facts(state, {}, dict(rows=rows), basis)
    assert decision['values']['test_name'].casefold() == 'long-term damp heat'
    assert decision['scenario'] == 'single_pass'
    text = SHORT.replace('tested items', 'long-term damp heat test item')
    check_review(text, dict(rows=rows), rows, {}, state, {}, basis=basis)
    rows[1]['test_item'] = 'Cold'
    with pytest.raises(ValueError, match='test item'):
        check_review(text, dict(rows=rows), rows, {}, state, {}, basis=basis)


def test_verified_wind_and_elevated_ambient_are_not_interchangeable(measured):
    sentence = ('The maximum temperature rise was 21.02 °C when the samples were energized at 480.0A '
                'current at 60.00°C elevated ambient temperature with airflow lower than 0.50m/s.')
    assert _numeric(measured, sentence, airflow_limit='0.50')
    for changed in (sentence.replace('lower than', 'at'),
                    sentence.replace('60.00°C elevated ambient temperature', 'a specified ambient temperature of 60.00°C'),
                    sentence.replace('elevated', 'specified'),
                    sentence.replace('elevated', 'nominal'),
                    sentence.replace('21.02', 'swap').replace('60.00','21.02').replace('swap', '60.00'),
                    sentence.replace('lower than 0.50','lower than 0.5')):
        with pytest.raises(ValueError):
            _numeric(measured, changed, airflow_limit='0.50')
    with pytest.raises(ValueError):
        _numeric(measured, sentence)


def test_planned_conditions_do_not_leak_into_measurements_or_substitute_for_a_record(measured):
    state, context, rows = measured
    rows[0].update(status='needs_review', group_label='A')
    planned = purpose_facts(report(), extra=dict(ambient='70 °C', airflow_limit='1 m/s',
                                                  preconditioning='Salt spray'))
    values = conclusion_facts(state, context, dict(rows=rows), planned)['values']
    assert values['ambient'] == '60.00 °C'
    assert 'airflow_limit' not in values and 'preconditioning' not in values
    sentence = 'After salt spray, the maximum temperature rise was 21.02 °C at 480.0 A, with an ambient temperature of 60.00 °C.'
    with pytest.raises(ValueError, match='preconditioning'):
        _numeric(measured, sentence)
    with pytest.raises(ValueError):
        _numeric(measured, sentence.replace('After salt spray, ', 'All tests passed. '))
    state.results[0]['data']['raw_rows'][3]['values'][0] = None
    values = conclusion_facts(state, context, dict(rows=rows), planned)['values']
    assert 'ambient' not in values and 'max_rise' not in values


def test_temperature_can_be_measured_after_an_adopted_pretreatment_step(measured):
    state, context, rows = measured
    measured_row = dict(rows[0], status='needs_review', group_label='A')
    treatment = dict(row('2', 'pass'), **context['steps'][0])
    treatment['evidence'][0]['component'] = 'external_reference'
    details = dict(kind='measurement', source_id='record', locator='G5', result_id='m',
                   preconditioning='Salt spray', rise_relation='≤')
    all_rows = [treatment, measured_row]
    facts = conclusion_facts(state, context, dict(rows=all_rows), purpose_facts(report()), details=details)
    assert facts['scenario'] == 'post_treatment' and facts['values']['max_rise'] == '≤21.02 °C'
    text = 'The maximum temperature rise was ≤21.02 °C after salt spray exposure at 480.0 A.'
    assert check_review(text, dict(rows=all_rows), all_rows, details, state, context)


def test_temperature_project_with_visual_checks_still_draws_from_its_measurement(measured):
    state, context, rows = measured
    rows[0].update(status='needs_review', group_label='A')
    visual = dict(row('1', 'pass'), test_item='Visual examination')
    visual['evidence'][0]['component'] = 'external_reference'
    basis = purpose_facts(report(test_description='Temperature rise testing',
                                 applicable_specification='Customer requirements'))
    selection = conclusion_facts(state, context, dict(rows=[visual, *rows]), basis)
    assert selection['scenario'] == 'measured'
    assert selection['values']['max_rise'] == '21.02 °C'


def test_applied_temperature_data_does_not_prove_the_project_product_or_exposure(measured):
    short = 'The maximum temperature rise of the Old connector was 21.02 °C at 480.0 A with 60.00 °C ambient temperature.'
    state, context, rows = measured
    rows[0].update(status='needs_review', group_label='A')
    with pytest.raises(ValueError, match='product'):
        check_review(short, dict(rows=rows), rows, {}, state, context, product='New connector')
    with pytest.raises(ValueError, match='preconditioning'):
        _numeric(measured, short.replace('Old connector', 'samples after salt spray'))


def test_ambiguous_temperature_groups_need_an_explicit_selection_and_location(measured):
    state, context, rows = measured
    rows[0].update(status='needs_review', group_label='A')
    other = deepcopy(state.results[0])
    other['result_id'] = 'other'
    other['target']['group_id'] = 'G2'
    other['data']['selection']['current_decimals'] = 2
    state = replace(state, results=(*state.results, other))
    context['steps'].append(other['target'])
    rows.append(dict(rows[0], group_id='G2', group_label='B', applied_result_ids=['other'],
                     usable_result_ids=['other']))
    basis = purpose_facts(report())
    options = conclusion_facts(state, context, dict(rows=rows), basis)
    assert 'current' not in options['values'] and options.get('reason')
    details = evidence_details(None, state, rows, dict(kind='measurement', result_id='other'))
    chosen = conclusion_facts(state, context, dict(rows=rows), basis, details=details)
    assert chosen['values']['current'] == '480.00 A'
    assert chosen['values']['confirmed_scope'] == 'Group B / Step 10*'
    text = 'The maximum rise was 21.02°C at 480.00 A with 60.00°C ambient temperature.'
    with pytest.raises(ValueError, match='Group B'):
        check_review(text, dict(rows=rows), rows, details, state, context)
    # The first group still needs its own evidence.
    assert not check_review('Group B / Step 10*: '+text, dict(rows=rows), rows, details, state, context)
    with pytest.raises(ValueError):
        check_review('Group B / Step 10*: '+text.replace('480.00','480.0'), dict(rows=rows), rows,
                     details, state, context)


def test_partial_release_only_covers_all_of_a_clause_when_matrix_identifies_the_whole_clause():
    rows = [row('1','pass'), row('2','pass')]
    rules = {('G', '1', '1'): ('Section 9.7', '', ''), ('G', '2', '2'): ('Section 9.8', '', '')}
    reviewed(SECTION, rows, scope=rows[:1], rules=rules)
    rules[('G','2','2')] = ('Section 9.7', '', '')
    with pytest.raises(ValueError, match='scope'):
        reviewed(SECTION, rows, scope=rows[:1], rules=rules)


def test_temperature_scope_with_an_ampere_like_sample_id_is_not_an_extra_current(measured):
    state, context, rows = measured
    other = deepcopy(state.results[0])
    other['result_id'] = 'second'
    other['data']['sample_ids'] = ['1A', '1B']
    state = replace(state, results=(*state.results, other))
    rows[0].update(status='needs_review', group_label='A', applied_result_ids=['m', 'second'],
                   usable_result_ids=['m', 'second'])
    details = dict(kind='measurement', result_id='second')
    facts = conclusion_facts(state, context, dict(rows=rows), purpose_facts(report()), details=details)
    text = ('The maximum rise was 21.02°C at 480.0 A with 60.00°C ambient temperature '
            f"({facts['values']['confirmed_scope']}).")
    assert '1A, 1B' in text
    assert check_review(text, dict(rows=rows), rows, details, state, context)
    with pytest.raises(ValueError, match='Identify'):
        check_review(text.replace('1A, 1B', '2A, 2B'), dict(rows=rows), rows, details, state, context)
