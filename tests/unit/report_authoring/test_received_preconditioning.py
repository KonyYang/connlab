"""Current Rating uses a Matrix-selected measured point, never the fitted rating."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from docx import Document

from backend.api.routes_report_chapters import EvidenceDetails
from backend.application.report_authoring.chapters import preview_conclusion
from backend.application.report_authoring.results import ReportResultReader
from backend.application.report_authoring.service import ReportAuthoringService
from backend.application.report_authoring.wording import purpose_facts
from backend.application.report_authoring.wording_evidence import matrix_rules
from backend.application.report_authoring.wording_scope import check_review, conclusion_facts, evidence_details
from backend.application.tools_temperature_service import ToolsTemperatureService
from backend.infrastructure.office.temperature_workbook_gateway import TemperatureWorkbookGateway
from tests.unit.report_authoring.test_wording import report
from tests.unit.report_authoring.test_wording_measurements import measured


DETAILS = dict(kind='measurement', source_id='record', locator='Sheet 2 row 8',
               preconditioning='Salt spray', preconditioning_origin='received',
               received_samples_confirmed=True, sample_ids=['A', 'B'], result_id='m', rise_relation='≤')
SHORT = 'The maximum temperature rise was ≤17 °C after salt spray exposure at 500.0 A.'


def checked(state, rows, **changes):
    service = ReportAuthoringService(repository=None, assets=SimpleNamespace(read=lambda *_: b'record'),
                                     inspect_upload=None, project_context=None)
    details = EvidenceDetails(**dict(DETAILS, **changes)).model_dump()
    return evidence_details(service, state, rows, details)


@pytest.mark.parametrize('treatment', [True, False])
def test_review_can_read_measurements_without_a_wording_suggestion(tmp_path, measured, monkeypatch, treatment):
    state, context, rows = measured
    rows[0].update(group_label='A', status='needs_review', evidence=[
        dict(result_id='m', status='applied', component='temperature', outcome='pending')])
    word = tmp_path / 'draft.docx'
    doc = Document()
    doc.add_paragraph('2. CONCLUSIONS')
    doc.add_paragraph('Manual draft.')
    doc.save(word)
    service = Mock()
    service._editable.return_value = (state, context)
    service._current_output.return_value = dict(base_source_id='base', artifact=dict(
        source_id='draft', file_name=word.name, role='template', size_bytes=word.stat().st_size,
        sha256='hash', created_at='today'))
    service._source.return_value.role = 'template'
    service.assets.path.return_value = word
    service.assets.root = tmp_path
    service.document_review._ancestors.return_value = []
    service.working_coverage.return_value = dict(rows=rows)
    description = 'Temperature rise after salt spray' if treatment else 'Temperature rise testing'
    if not treatment:
        monkeypatch.setattr('backend.application.report_authoring.wording_workflow.templates', lambda *_: [])
    service.read_information.return_value = SimpleNamespace(
        report=report(test_description=description), basic_confirmed=True, basis_review='')
    details = dict(kind='measurement', result_id='m')
    result = preview_conclusion(service, 'P', 'draft', 1, rows, details)
    wording = result['wording']
    assert not result['text'] and not wording.get('suggestion')
    assert ('preconditioning' if treatment else 'No active wording') in wording['reason']
    assert [wording['values'][k] for k in ('max_rise', 'current', 'ambient')] == [
        '21.02 °C', '480.0 A', '60.00 °C']
    with pytest.raises(ValueError, match='supporting project record'):
        preview_conclusion(service, 'P', 'draft', 1, rows, dict(details, preconditioning='Salt spray'))
    with pytest.raises(ValueError, match='single applied'):
        preview_conclusion(service, 'P', 'draft', 1, rows, dict(details, result_id='obsolete'))


def rules(*, quantity='2', **edits):
    step = dict(test_item='Current Rating', method='EIA 364-70D', condition='Method 2,500A',
                requirement='∆T ≤ 55℃', sequence=10, suffix_note='*', confirmed_group_id='G', confirmed_row_id='r')
    group = SimpleNamespace(sample_quantity_expression=quantity, steps=[SimpleNamespace(**dict(step, **edits))])
    return matrix_rules(SimpleNamespace(report=SimpleNamespace(groups=[group])))


@pytest.fixture
def rating(measured):
    state, context, rows = measured
    context['steps'] = [context['steps'][-1]]
    context['steps'][0]['test_item'] = 'Current Rating'
    evidence = dict(result_id='m', status='applied', component='temperature', outcome='pending')
    rows[0].update(test_item='Current Rating', group_label='A', status='needs_review', evidence=[evidence])
    return state, context, rows


def test_current_rating_compliance_checks_bare_current_against_the_corresponding_measured_stage(rating):
    state, context, rows = rating
    rows[0].update(status='ready')
    rows[0]['evidence'][0]['outcome'] = 'pass'
    text = 'The samples met the specified requirements.'
    rule = dict(condition='500A', method='EIA-364-70D', requirement='ΔT ≤ 17⁰C')
    check_review(text, dict(rows=rows), rows, {}, state, context, rules=rules(**rule))
    for change in (dict(requirement='ΔT < 17⁰C'), dict(condition='480A'), dict(condition='490A'),
                   dict(method='EIA-364-23'), dict(quantity='3'), dict(condition='500A / 480A')):
        with pytest.raises(ValueError, match='conflicts|match this test'):
            check_review(text, dict(rows=rows), rows, {}, state, context, rules=rules(**{**rule, **change}))


def test_received_batch_is_linked_to_a_project_source_and_one_adopted_result(rating):
    state, _, rows = rating
    assert checked(state, rows) == DETAILS
    for invalid in (dict(source_id=''), dict(source_id='old'), dict(source_id='src'), dict(locator=' '),
                    dict(preconditioning=''), dict(preconditioning_origin=''), dict(received_samples_confirmed=False),
                    dict(received_samples_confirmed='true'), dict(result_id=''), dict(result_id='other'),
                    dict(sample_ids=['A']), dict(sample_ids=['A','B','B']), dict(sample_ids=['A','C']),
                    dict(sample_ids=[]), dict(kind='retest', change='X', retest_scope='Y')):
        with pytest.raises(ValueError):
            checked(state, rows, **invalid)
    current = replace(state.sources[1], source_id='new')
    with pytest.raises(ValueError, match='latest'):
        checked(replace(state, sources=(*state.sources,current)), rows)
    with pytest.raises(LookupError):
        checked(state, rows, source_id='other-project')
    with pytest.raises(ValueError):
        checked(state, [dict(rows[0], applied_result_ids=[])])


def test_rating_uses_measured_stage_at_prescribed_current_not_larger_rise_at_480_a(rating):
    state, context, rows = rating
    details = checked(state, rows)
    facts = conclusion_facts(state, context, dict(rows=rows), purpose_facts(report()),
                             details=details, rules=rules())
    assert facts['scenario'] == 'post_treatment'
    assert facts['values']['max_rise'] == '≤17 °C'
    assert facts['values']['ambient'] == '24 °C'
    assert facts['values']['current'] == '500.0 A'
    assert check_review(SHORT, dict(rows=rows), rows, details, state, context, rules=rules())
    for false_claim in (SHORT.replace('17', '21.02').replace('500.0','480.0'),
                        SHORT.replace('≤', ''), SHORT.replace('after', 'before'),
                        SHORT+' The samples meet the requirements.'):
        with pytest.raises(ValueError):
            check_review(false_claim, dict(rows=rows), rows, details, state, context, rules=rules())


@pytest.mark.parametrize('change', [
    dict(method=''), dict(method='EIA-364-23'), dict(requirement='≤ 55℃'),
    dict(condition='Method 2500A'),
    dict(condition='500 A'), dict(condition='Method 2, 500 A / 480 A'), dict(quantity='3'),
    dict(condition='Method 2, 550 A'), dict(condition='Method 2, 490 A'),
])
def test_rating_requires_one_matching_matrix_condition_and_measured_endpoint(rating, change):
    state, context, rows = rating
    details = checked(state, rows)
    selection = rules(**change)
    facts = conclusion_facts(state, context, dict(rows=rows), purpose_facts(report()),
                             details=details, rules=selection)
    assert 'max_rise' not in facts['values']
    with pytest.raises(ValueError):
        check_review(SHORT, dict(rows=rows), rows, details, state, context, rules=selection)


def test_rating_uses_confirmed_display_current_and_keeps_the_step_limit_out_of_the_result(rating):
    # Synthetic source rows exercise current rounding and a later overload.
    # The reported comparator must come from the record, never the Matrix limit.
    state, context, rows = rating
    workbook = TemperatureWorkbookGateway()
    reader = ReportResultReader(workbook, ToolsTemperatureService(workbook))
    csv = (b'Ambient,I,T1,T2,T3\n20,100,23,24,25\n20,100,25,26,27\n'
           b'20,549.6,64,60,55\n21,549.6,73.1,69,62\n24,605,80,77,79\n24,605,87,82,81\n')
    samples = ['1#','2#','3#']
    state.results[0]['data'] = reader.preview(csv, 'rating.csv', {
        'kind':'temperature', 'sheet_name':'', 'sample_ids':samples,
        'temperature_selection':dict(header_row=1, start_row=2, end_row=7, ambient_column=1,
            current_column=2, current_decimals=0, temperature_columns=[3,4,5],
            thermocouples_per_sample=1, sample_count=3, sample_groups=[[3],[4],[5]]),
        'zero_intercept':True, 'acknowledge_warnings':True,
    })
    selection = rules(quantity='3', condition='Method 2,550A')
    details = checked(state, rows, sample_ids=samples, rise_relation='')
    facts = conclusion_facts(state, context, dict(rows=rows), purpose_facts(report()),
                             details=details, rules=selection)
    assert facts['values']['max_rise'] == '52.1 °C'
    assert facts['values']['ambient'] == '21 °C'
    assert facts['values']['current'] == '550 A'
    sentence = 'The maximum temperature rise was 52.1 °C after salt spray exposure at 550 A.'
    assert check_review(sentence, dict(rows=rows), rows, details, state, context, rules=selection)
    for changed in ('≤52.1', '63', '55'):
        with pytest.raises(ValueError):
            check_review(sentence.replace('52.1',changed), dict(rows=rows), rows,
                         details, state, context, rules=selection)


def test_an_adopted_pass_cannot_supersede_a_contradictory_rating_limit(rating):
    state, context, rows = rating
    state.results[0]['outcome'] = rows[0]['evidence'][0]['outcome'] = 'pass'
    rows[0]['status'] = 'ready'
    sentence = 'The samples meet the requirements.'
    check_review(sentence, dict(rows=rows), rows, {}, state, context, rules=rules())
    with pytest.raises(ValueError, match='Pass'):
        check_review(sentence, dict(rows=rows), rows, {}, state, context, rules=rules(requirement='ΔT < 17 °C'))


def test_only_confirmed_as_received_treatment_can_skip_the_lab_step(measured):
    state, context, rows = measured
    context['steps'] = context['steps'][1:]
    rows[0].update(status='needs_review', group_label='A')
    text = SHORT.replace('17','21.02').replace('500.0','480.0')
    assert check_review(text, dict(rows=rows), rows, checked(state, rows), state, context)
    lab = checked(state, rows, preconditioning_origin='', sample_ids=[], received_samples_confirmed=False)
    with pytest.raises(ValueError, match='earlier Matrix step'):
        check_review(text, dict(rows=rows), rows, lab, state, context)
    for key in ('source_id','locator','sample_ids','result_id','received_samples_confirmed'):
        with pytest.raises(ValueError):
            check_review(text, dict(rows=rows), rows, {k:v for k,v in DETAILS.items() if k != key}, state, context)
