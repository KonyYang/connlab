"""Exercise both successful binding and incomplete evidence for every starter."""
import re
from types import SimpleNamespace

import pytest

from backend.application.report_authoring.wording import (
    choose, preview_template, purpose_facts, seed_templates, validate_template,
)
from backend.application.report_authoring.wording_scope import conclusion_facts
from tests.unit.report_authoring.test_wording import report
from tests.unit.report_authoring.test_wording_measurements import measured


ALL = [*seed_templates(1), *seed_templates(2)]
PROJECT = dict(product='Current housing', specification='GS-12-5000 (Rev. 4)', test_item='Qualification testing',
               test_standard='IEC 60512', section='2.3', cutoff_date='2026-06-12', retest_scope='group A',
               change='contact replacement', preconditioning='24 h salt spray', max_rise='≤21.02 °C',
               current='480.0 A', ambient='60.00 °C', airflow_limit='0.50 m/s', statement='current evidence')


@pytest.mark.parametrize('item', ALL, ids=lambda item: item['id'])
@pytest.mark.parametrize('complete', [True, False], ids=['complete', 'missing'])
def test_enabled_templates_require_their_own_inputs(item, complete):
    tokens = re.findall(r'\{\{(\w+)\}\}', item['text'])
    values = dict(PROJECT)
    if not complete:
        values.pop(tokens[-1])
    selected = choose(dict(scenario=item['scenario'], values=values), [item])
    if complete:
        assert all(values[k] in selected['suggestion'] for k in tokens)
        assert '{{' not in selected['suggestion']
    else:
        assert selected['reason'] and not selected.get('suggestion')


def row(key, verdict):
    return dict(group_id='G', row_id=key, step_token=key, group_label='A', test_item='Resistance',
                applied_result_ids=[key], evidence=[dict(outcome=verdict,result_id=key,status='applied')],
                status='ready' if verdict in ('pass','fail') else 'not_applicable' if verdict=='not_applicable' else 'missing')


def draft(rows, *, scope=None, details=None, purpose=None):
    purpose = purpose or purpose_facts(report())
    facts = conclusion_facts(SimpleNamespace(results=[]), {}, {'rows':rows}, purpose, scope=scope, details=details)
    return choose(facts, seed_templates(2))


def test_mixed_scope_failures_and_missing_steps_never_become_blanket_passes():
    passed, failed, missing, na = [row(str(i),v) for i,v in enumerate(('pass','fail','pending','not_applicable'))]
    assert not draft([passed,missing]).get('suggestion')
    assert 'omits a failure' in draft([passed,failed],scope=[passed])['reason']
    assert 'did not meet' in draft([passed,failed])['suggestion']
    assert 'tested items' in draft([passed,na])['suggestion']
    assert 'all test items' not in draft([passed,missing],scope=[passed])['suggestion']
    assert not draft([na]).get('suggestion')
    interim = draft([passed,missing], details=dict(kind='interim',cutoff_date='2026-10-31'))
    assert 'As of 2026-10-31' in interim['suggestion'] and 'awaiting' in interim['suggestion']
    retest = draft([failed], details=dict(kind='retest',retest_scope='A',change='repair'))
    assert 'repair' in retest['suggestion'] and 'did not meet' in retest['suggestion']


@pytest.mark.parametrize('test_item', ['Visual inspection', 'LLCR', 'Temperature rise', 'Insulation resistance'])
def test_a_passed_resistance_reading_cannot_qualify_an_unrelated_step(test_item):
    adopted = row('1', 'pass')
    adopted['test_item'] = test_item
    adopted['evidence'][0]['component'] = 'cr'
    decision = draft([adopted])
    assert not decision.get('suggestion')
    assert test_item in decision['reason']
    adopted['test_item'] = 'Contact resistance'
    assert draft([adopted])['selected_id'] == 'seed-c01'


def test_scoped_basis_and_customer_requirements():
    purpose = purpose_facts(report(applicable_specification='GS-12-5000 (Rev. B) Section 2.3 IEC 60512'))
    assert choose(purpose, seed_templates(1))['selected_id']=='seed-p04'
    assert 'Section 2.3' in draft([row('1','pass')],purpose=purpose)['suggestion']
    customer = purpose_facts(report(applicable_specification='Customer special requirements'))
    assert 'AFCI' not in draft([row('1','pass')], purpose=customer)['suggestion']
    for basis in ['GS-12-5000 and GS-10-0009','Section 1 or Clause 2 of GS-12-5000','']:
        conflict = purpose_facts(report(applicable_specification=basis))
        assert conflict['reason'] and not draft([row('1','pass')],purpose=conflict).get('suggestion')


def test_measured_and_reviewed_airflow_never_infer_pass(measured):
    state,context,rows = measured
    rows[0].update(status='needs_review', group_label='A')
    purpose = purpose_facts(report(test_description='Temperature rise testing', applicable_specification='Customer requirements'))
    def create(**fields):
        details = dict(kind='measurement', source_id='record', locator='Sheet 1',result_id='m',**fields) if fields else {}
        return choose(conclusion_facts(state,context,dict(rows=rows),purpose,details=details),seed_templates(2))
    short = create()['suggestion']
    assert '21.02' in short and '60.00' in short and '480' in short
    assert 'met' not in short and 'passed' not in short and 'airflow' not in short
    with_wind = create(airflow_limit='0.50 m/s', rise_relation='≤')['suggestion']
    assert '≤21.02' in with_wind and 'below 0.50 m/s' in with_wind
    assert not create(preconditioning='unsupported').get('suggestion')
    assert 'Salt spray' in create(preconditioning='Salt spray')['suggestion']


@pytest.mark.parametrize('text', [
    'Testing on Old Connector under {{specification}}.',
    'The {{product}} is for PowerBlade housing under {{specification}}.',
    'The {{product}} is for lot ALPHA under {{specification}}.',
    'The {{product}} is for customer requirements under {{specification}}.',
])
def test_qualifications_do_not_inherit_fixed_identifiers_or_a_different_basis(text):
    assert validate_template(1, text, 'qualification')


def test_fixed_project_details_are_not_reused_as_a_custom_conclusion():
    assert validate_template(2,'The former housing is compliant.', 'custom')
    assert validate_template(2,'The {{product}} failed to fail.', 'custom')
    assert validate_template(2,'The {{product}} was above the limit.', 'custom')
    assert validate_template(2,'All items {{statement}}.', 'tested_pass')
    assert validate_template(2,'The {{product}} {{statement}}.', 'retest')


def test_preview_edits_only_the_template_and_handles_same_paragraph_removal():
    original = 'Qualification of Current housing under GS-12-5000 (Rev. 4), only for lot Z-032.'
    first = preview_template(1,original,'qualification',PROJECT,[])
    assert first['warnings']
    second = preview_template(1,first['text'].split(', only')[0]+'.','qualification',PROJECT,[])
    assert not second['warnings']
    assert 'lot Z-032' in original
    new = choose(purpose_facts(report()), [dict(second, chapter=1, id='variant')])
    assert new['suggestion']=='Qualification of New housing under GS-12-3344 (Rev. 3).'
