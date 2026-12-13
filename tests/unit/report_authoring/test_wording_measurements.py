"""Use real temperature selections and analysis, not values parsed from old prose."""
from copy import deepcopy

import pytest

from backend.application.report_authoring.results import ReportResultReader
from backend.application.report_authoring.wording_measurements import measurement_facts
from backend.application.tools_temperature_service import ToolsTemperatureService
from backend.domain.report_authoring import ReportAuthoringState, ReportSource
from backend.infrastructure.office.temperature_workbook_gateway import TemperatureWorkbookGateway


@pytest.fixture
def measured():
    workbook = TemperatureWorkbookGateway()
    reader = ReportResultReader(workbook, ToolsTemperatureService(workbook))
    csv = (b'Ambient,I,T1,T2\n20,1,24,25\n20,1,26,29\n'
           b'60,4.8,80,80\n60,4.8,80.11,81.02\n24,5,35,37\n24,5,40,41\n')
    data = reader.preview(csv, 'data.csv', {
        'kind': 'temperature', 'sheet_name': '', 'sample_ids': ['A', 'B'],
        'temperature_selection': dict(header_row=1, start_row=2, end_row=7, ambient_column=1, current_column=2,
                                      current_multiplier=100, current_decimals=1, temperature_columns=[3, 4],
                                      thermocouples_per_sample=1, sample_count=2, sample_groups=[[3], [4]]),
        'zero_intercept': True, 'acknowledge_warnings': True,
    })
    # Raw XLSX/CSV may store calibrated text with trailing zeroes.
    data['raw_rows'][3]['values'][0] = '60.00'
    target = dict(group_id='G', row_id='r', step_token='10*', test_item='Temperature rise')
    observed = dict(kind='temperature', source_id='src', source_sha256='hash', target=target,
                    result_id='m', matrix_id='matrix', outcome='pending', data=data)
    state = ReportAuthoringState('P', sources=(
        ReportSource('src', 'temperature', 'data.csv', 'hash', len(csv), ''),
        ReportSource('record', 'evidence', 'record.xlsx', 'record-hash', 32, ''),
        ReportSource('old', 'layout_reference', 'history.docx', 'layout-hash', 32, ''),
    ), results=(observed,))
    earlier = dict(group_id='G', row_id='spray', step_token='2', test_item='Salt spray')
    context = {'matrix_id': 'matrix', 'steps': [earlier, target]}
    return state, context, [dict(**target, applied_result_ids=['m'], usable_result_ids=['m'])]


def test_only_maximum_measured_row_supplies_the_conditions_and_preserves_precision(measured):
    state, context, rows = measured
    data = state.results[0]['data']
    data['analysis']['points'][0]['maximum'] = 999
    data['report_metadata'] = {'ambient_temperature': '40', 'test_condition': 'airflow below 0.5 m/s'}
    values, warnings = measurement_facts(state, context, rows)
    assert values == {'max_rise': '21.02 °C', 'current': '480.0 A', 'ambient': '60.00 °C'}
    assert not warnings
    assert measurement_facts(state, context, []) == ({}, [])


@pytest.mark.parametrize('flow', ['0.50', '0.50 m/s'])
def test_confirmed_environment_and_preconditioning_are_bound_to_the_current_result(measured, flow):
    state, context, rows = measured
    context['wording_conditions'] = {'m': dict(source_id='record', locator='Sheet 2!G5',
        airflow_limit=flow, preconditioning='96 h salt spray', rise_relation='≤')}
    values, warnings = measurement_facts(state, context, rows)
    assert not warnings
    assert values['airflow_limit'] == '0.50 m/s'
    assert values['preconditioning'] == '96 h salt spray'
    assert values['rise_relation'] == '≤'
    assert values['max_rise'] == '≤21.02 °C'


@pytest.mark.parametrize('fault', ['different step', 'changed matrix', 'wrong sample count', 'duplicate sample',
    'wrong current', 'absent ambient', 'absent row', 'changed channels', 'wrong group layout', 'unverified maximum',
    'missing stable point', 'invalid stage', 'stale selection', 'tied different conditions', 'linked temperature',
    'several results', 'exclusion', 'not applicable', 'more temperature steps', 'different test'])
def test_ambiguous_or_untraceable_temperature_is_not_recommended(measured, fault):
    state, context, rows = measured
    result = state.results[0]
    data = result['data']
    row = data['raw_rows'][3]['values']
    point = data['analysis']['points'][2]
    if fault == 'different step':
        rows[0]['step_token'] = '20'
    elif fault == 'changed matrix':
        context['matrix_id'] = 'new'
    elif fault == 'wrong sample count':
        data['sample_ids'].pop()
    elif fault == 'duplicate sample':
        data['sample_ids'] = ['A', 'A']
    elif fault == 'wrong current':
        row[1] = 500
    elif fault == 'absent ambient':
        row[0] = None
    elif fault == 'absent row':
        data['raw_rows'].pop(3)
    elif fault == 'changed channels':
        row[-1] = 120
    elif fault == 'wrong group layout':
        data['selection']['sample_groups'] = [[4], [3]]
    elif fault == 'unverified maximum':
        point['maximum'] = '999'
    elif fault == 'missing stable point':
        data['analysis']['points'] = data['analysis']['points'][:2]
    elif fault == 'invalid stage':
        point['source_row'] = 4
    elif fault == 'stale selection':
        rows[0]['usable_result_ids'] = []
    elif fault == 'tied different conditions':
        data['raw_rows'][-1]['values'][-1] = 45.02
        data['analysis']['points'][-1].update(maximum=21.02, sample_maxima=[16, 21.02], rises=[16, 21.02])
    elif fault == 'linked temperature':
        result['kind'] = 'linked_temperature'
        result['data'] = {'excerpt': 'Max 21.02 °C at 480 A', 'adoption': {'confirmed': True}}
    elif fault == 'several results':
        from dataclasses import replace
        other = deepcopy(result)
        other['result_id'] = 'other'
        state = replace(state, results=(*state.results, other))
        rows[0]['applied_result_ids'].append('other')
        rows[0]['usable_result_ids'].append('other')
    elif fault == 'exclusion':
        data['selection']['excluded_rows'] = [5]
    elif fault == 'not applicable':
        result['outcome'] = 'not_applicable'
    elif fault == 'more temperature steps':
        rows.append({**rows[0], 'step_token': '11', 'applied_result_ids': []})
    elif fault == 'different test':
        rows[0]['test_item'] = 'Vibration'
    values, warnings = measurement_facts(state, context, rows)
    assert not values and warnings


@pytest.mark.parametrize('record', [
    {'source_id': 'old'}, {'locator': ''}, {'airflow_limit': '≤0.5 m/s'}, {'sample_ids': ['B']}, {'result_id': 'other'},
    {'source_row': 3}, {'airflow_limit': '0.5 mph'}, {'airflow_limit': '-0.5 m/s'},
])
def test_airflow_never_comes_from_an_unverified_reference_or_an_incompatible_comparison(measured, record):
    state, context, rows = measured
    context['wording_conditions'] = {'m': {'source_id': 'record', 'locator': 'Environment!C1',
                                           'airflow_limit': '0.5 m/s', **record}}
    values, warnings = measurement_facts(state, context, rows)
    assert 'airflow_limit' not in values and warnings


@pytest.mark.parametrize('key, value', [('step_token', '11'), ('group_id', 'other'), ('test_item', 'Heat aging')])
def test_preconditioning_requires_a_corresponding_earlier_matrix_step(measured, key, value):
    state, context, rows = measured
    context['steps'][0][key] = value
    context['wording_conditions'] = {'m': dict(source_id='record', locator='Execution row 4',
                                                preconditioning='96 h salt spray')}
    values, warnings = measurement_facts(state, context, rows)
    assert 'preconditioning' not in values and warnings
