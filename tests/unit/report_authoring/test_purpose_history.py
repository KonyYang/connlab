"""Historical Purpose is a manual draft, never authority for a product, condition or requirement."""
import re

import pytest

from backend.application.report_authoring.purpose_history import historical_purpose
from backend.application.report_authoring.wording import choose, preview_template, purpose_drafts, purpose_facts
from tests.unit.report_authoring.test_wording import report


SOURCE = ('This report summarizes the temperature rise testing conducted on Old Assembly '
          'to evaluate the temperature rise at 60 °C elevated ambient temperature, '
          'in accordance with the customer’s special requirements.')
QUALIFICATION = ('This report summarizes the qualification testing conducted on Old Assembly '
                 'to assess the conformance to AFCI product specification GS-12-2222 (Rev. A 12/31/2025)')


def context(test, basis, **extra):
    current = report(test_description=test, applicable_specification=basis)
    ctx = choose(purpose_facts(current, extra=extra), [])
    purpose_drafts(ctx, confirmed=True, basis_review='')
    return ctx


def render(source, ctx):
    proposal = historical_purpose(source)
    return re.sub(r'\{\{(\w+)\}\}', lambda m: ctx['draft_values'].get(m[1], m[0]), proposal['text'])


def test_temperature_copies_the_phrase_but_neither_condition_nor_basis():
    ctx = context('Temperature rise test', 'Customer Specific Testing', ambient='55.00 °C')
    sentence = render(SOURCE, ctx)
    assert sentence == ('This report summarizes the Temperature rise test conducted on New housing '
                        'to evaluate the temperature rise at an ambient temperature of 55.00 °C, '
                        'in accordance with the customer’s special requirements.')
    saved = preview_template(1, sentence, ctx['scenario'], ctx['values'], [])
    assert not saved['warnings'] and '55.00' not in saved['text']
    assert '{{ambient}}' in saved['text'] and '{{product}}' in saved['text']

    customer = SOURCE.replace(', in accordance', ' with airflow lower than 0.5m/s, in accordance')
    assert '0.5' not in render(customer, ctx) and '{{airflow_limit}}' in render(customer, ctx)
    other = context('Qualification testing', 'GS-12-2182 REV2 (Section 9.7)', ambient='27.962 °C')
    pending = render(SOURCE, other)
    assert 'Qualification' not in pending and 'customer’s' not in pending and 'elevated' not in pending
    assert '{{customer_basis}}' in pending and '{{thermal_test}}' in pending


@pytest.mark.parametrize('basis', ['GS-12-2182 REV2 (Section 9.7)', 'GS-12-2182 REV2 Section 9.7'])
def test_a_clause_cannot_silently_turn_into_an_unscoped_qualification(basis):
    ctx = context('Qualification testing', basis)
    assert '{{general_specification}}' in render(QUALIFICATION + '.', ctx)
    clause = render(QUALIFICATION + ' for Section 4.2.', ctx)
    assert clause.endswith('GS-12-2182 REV2 for Section 9.7.') and '4.2' not in clause
    assert not preview_template(1, clause, ctx['scenario'], ctx['values'], [])['warnings']


def test_customer_and_combined_basis_remain_distinct():
    combined = QUALIFICATION + ' and the customer’s special requirements.'
    only = context('Humidity test', 'Customer Specific Testing')
    both = context('Humidity test', 'GS-12-1234 (Rev. 4) and customer’s special requirements')
    assert '{{combined_specification}}' in render(combined, only)
    sentence = render(combined, both)
    assert 'Humidity test' in sentence and 'qualification' not in sentence
    assert 'GS-12-1234 (Rev. 4)' in sentence and sentence.count('customer') == 1
    assert not preview_template(1, sentence, both['scenario'], both['values'], [])['warnings']


def test_additional_facts_are_marked_without_losing_the_reusable_paragraph():
    text = historical_purpose(QUALIFICATION + '. Only Lot RED was tested on June 1.\nAcme passed.')
    assert '{{general_specification}}' in text['text']
    assert text['text'].endswith('{{detail}}\n{{detail_2}}') and text['warnings']
    assert not any(old in text['text'] for old in ['RED', 'Acme', '2025', 'GS-', 'Old', 'passed'])


def test_readable_prompts_round_trip_only_as_recognized_template_variables():
    proposal = preview_template(1, 'Testing on Current connector per [Enter specification].',
                                'qualification', {'product': 'Current connector'}, [])
    assert proposal['text'] == 'Testing on {{product}} per {{specification}}.'
    assert not proposal['warnings']
    unknown = preview_template(1, proposal['text']+' [Enter project detail]', 'qualification', {}, [])
    assert unknown['warnings']

@pytest.mark.parametrize(('scenario', 'name', 'old', 'current'), [
    ('temperature', 'ambient', '34 °C', '42 °C'),
    ('preconditioned', 'preconditioning', 'salt spray', 'dry heat'),
])
def test_conditions_after_product_survive_direct_reuse(scenario, name, old, current):
    from backend.application.report_authoring.wording import seed_templates

    source = next(row['text'] for row in seed_templates(1) if row['scenario'] == scenario)
    sentence = (source.replace('{{product}}', 'Green Housing')
                .replace('{{test_item}}', 'Temperature rise test')
                .replace('{{' + name + '}}', old))
    facts = context('Temperature rise test', 'Customer Specific Testing')
    pending = render(sentence, facts)
    assert '{{' + name + '}}' in pending and old not in pending
    updated = render(sentence, context('Temperature rise test', 'Customer Specific Testing', **{name: current}))
    assert current in updated and 'Green Housing' not in updated
