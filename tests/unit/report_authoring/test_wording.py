from types import SimpleNamespace

import pytest

from backend.application.report_authoring.wording import (
    choose, preview_template, purpose_drafts, purpose_facts, seed_templates, validate_template,
)


def report(**kwargs):
    return SimpleNamespace(**dict(dict(product_name="New housing", test_description="Qualification testing",
        applicable_specification="GS-12-3344 (Rev. 3)", purpose_revision=0, purpose_text=""), **kwargs))


def test_missing_test_does_not_discard_independently_confirmed_project_values():
    facts = purpose_facts(report(test_description=''))
    context = choose(facts, seed_templates(1))
    purpose_drafts(context, confirmed=True, basis_review='')
    draft = next(t['draft'] for t in context['templates'] if t['id'] == 'seed-p02')
    assert '{{test_item}}' in draft and 'New housing' in draft and 'GS-12-3344 (Rev. 3)' in draft
    assert not context.get('selected_id') and not context.get('suggestion')
    purpose_drafts(context, confirmed=False, basis_review='')
    item = next(t for t in context['templates'] if t['id'] == 'seed-p02')
    assert item['draft'] == item['text']


def test_purpose_stays_in_one_business_class_and_prefers_chosen_variant():
    options = seed_templates(1)
    facts = purpose_facts(report())
    assert facts["scenario"] == "qualification"
    base = next(t for t in options if t["id"] == "seed-p01")
    variant = dict(base, id="variant", text=base["text"].replace("summarizes", "documents"), preferred=True)
    other = dict(next(t for t in options if t["id"] == "seed-p06"), preferred=True, uses=80)
    result = choose(facts, [dict(base, uses=25), variant, other])
    assert "documents" in result["suggestion"] and "New housing" in result["suggestion"]
    assert "GS-12-3344 (Rev. 3)" in result["suggestion"]
    assert not choose(purpose_facts(report(applicable_specification="")), options).get("suggestion")


def test_customer_basis_is_not_decided_by_test_name_or_frequency():
    customer = report(test_description="Humidity test", applicable_specification="Customer Specific Testing")
    both = report(test_description="Humidity test", applicable_specification="GS-12-2299 (Rev. 4) and customer’s special requirements")
    only = choose(purpose_facts(customer), seed_templates(1))
    with_spec = choose(purpose_facts(both), seed_templates(1))
    assert only["selected_id"] == "seed-p06" and "AFCI" not in only["suggestion"]
    assert with_spec["selected_id"] == "seed-p05"
    assert with_spec["suggestion"].count("GS-12-2299") == 1 and with_spec["suggestion"].count("customer") == 1


@pytest.mark.parametrize("clause", ["", " Section 1.5"])
def test_named_request_specification_does_not_assume_afci_or_qualification(clause):
    spec = "HW Power Connector Requirements Specification V1.6"
    facts = purpose_facts(report(test_description="Humidity test", applicable_specification=spec + clause))
    result = choose(facts, seed_templates(1))
    sentence = result["suggestion"]
    assert "Humidity test" in sentence and spec in sentence and sentence.count("1.5") == bool(clause)
    assert "AFCI" not in sentence and "qualification" not in sentence
    for missing in ("see attached", "Specification TBD", "customer to confirm"):
        data = purpose_facts(report(test_description="Humidity test", applicable_specification=missing + clause))
        assert not choose(data, seed_templates(1)).get("suggestion")


@pytest.mark.parametrize("spec", ["See attached specification 1", "see attached", "Specification 3 pending"])
def test_placeholder_basis_cannot_return_through_a_preferred_version(spec):
    item = next(t for t in seed_templates(1) if t['id'] == 'seed-p-named')
    facts = purpose_facts(report(test_description="Humidity test", applicable_specification=spec))
    assert not choose(facts, [item, dict(item, id='revision', preferred=True)]).get("suggestion")
    assert facts["reason"]


def test_preview_replaces_project_values_and_exposes_remaining_facts():
    values = {"product":"A14 connectors","test_item":"humidity testing","specification":"GS-DEMO-A (Rev. 2)"}
    dirty = ("This report summarizes the humidity testing conducted on A14 connectors to assess "
             "conformance to AFCI product specification GS-DEMO-A (Rev. 2) for lot L-24.")
    preview = preview_template(1, dirty, "test", values, [])
    assert preview["warnings"] and "L-24" in preview["text"]
    assert "{{product}}" in preview["text"] and "{{specification}}" in preview["text"]
    safe = preview["text"].replace(" for lot L-24", "")
    assert not validate_template(1, safe, "test")


@pytest.mark.parametrize("unsafe", [
    "The product passed.", "The samples met the requirements.", "The result was 55 A.",
    "The {{product}} meets all requirements.", "The {{product}} failed.", "Results for {{unknown}}.",
])
def test_fixed_verdict_and_old_values_cannot_be_reused(unsafe):
    assert validate_template(2, unsafe, "custom")


def test_purpose_titles_highlight_the_clause_basis_and_conditions():
    starters = seed_templates(1)
    names = {item['id']: item['name'] for item in starters}
    assert len(set(names.values())) == len(starters) == 13
    assert names['seed-p-method'] == 'Test · Section & test standard'
    assert names['seed-p01'] == 'Qualification · AFCI product specification'
    assert names['seed-p02'] == 'Test · AFCI product specification'
    assert names['seed-p03'] == 'Qualification · Specified section'
    assert names['seed-p04'] == 'Qualification · Section & test standard'
    assert names['seed-p06'] == 'Test · Customer special requirements'
    assert names['seed-p07'] == 'Temperature rise · Ambient temperature'
    assert names['seed-p08'] == 'Preconditioning · Customer requirements'
    assert seed_templates(2)[0]['name'] == 'Tested items · Specification'
    for item in starters:
        assert preview_template(1, item['text'], item['scenario'], {}, [])['name'] == item['name']


def test_purpose_title_uses_fixed_test_words_and_safe_differences_before_numbering():
    values = dict(product='CPI 500', specification='GS-78-56')
    options = seed_templates(1)
    sentence = 'This report documents the qualification testing conducted on CPI 500 ' \
               'to assess conformance to AFCI product specification GS-78-56.'
    result = preview_template(1, sentence, 'auto', values, options)
    assert 'documents' in result['name'].lower() and '(2)' not in result['name']
    assert 'CPI' not in result['name'] and 'GS-' not in result['name']
    for subject in ('Visual inspection', 'Contact resistance', 'Mating force'):
        result = preview_template(1, subject+' of {{product}} for Acme Corporation.', 'custom', {}, [])
        assert subject in result['name'] and 'Acme' not in result['name']
    result = preview_template(1, 'Review {{product}} at {{ambient}} with airflow below {{airflow_limit}}.',
                              'custom', {}, [])
    assert 'airflow' in result['name'].lower() and 'temperature rise' not in result['name'].lower()


@pytest.mark.parametrize('conditions', [
    ('at ambient {{ambient}}', 'with airflow not exceeding {{airflow_limit}}', 'airflow'),
    ('with airflow not exceeding {{airflow_limit}}', 'at ambient {{ambient}}', 'ambient'),
    ('at {{ambient}}', 'at {{ambient}} per {{test_standard}}', 'test standard'),
])
def test_purpose_title_distinguishes_conditions_after_preconditioning(conditions):
    earlier, later, difference = conditions
    prefix = 'Temperature rise testing of {{product}} after {{preconditioning}} '
    first = preview_template(1, prefix + earlier + '.', 'preconditioned', {}, [])
    second = preview_template(1, prefix + later + '.', 'preconditioned', {}, [dict(first, chapter=1)])
    assert not first['warnings'] and not second['warnings']
    assert difference in second['name'].lower() and '(2)' not in second['name']


def test_purpose_names_use_safe_distinctions_without_copying_project_values():
    values = dict(product='B24', specification='GS-78-56', test_item='Qualification test')
    options = seed_templates(1)
    sentence = 'This report describes the Qualification test conducted on B24 in accordance with GS-78-56.'
    proposal = preview_template(1, sentence, 'auto', values, options)
    assert not proposal['warnings']
    assert proposal['name'] == 'Qualification · named specification'
    variant = dict(proposal, chapter=1)
    options.append(variant)
    second = preview_template(1, sentence.replace('describes', 'documents'), 'auto', values, options)
    assert second['name'] != proposal['name']
    assert second['name'].startswith('Qualification')
    assert 'B24' not in second['name'] and 'GS-' not in second['name']
    assert preview_template(1, sentence, 'auto', values, options)['name'] == proposal['name']


def test_purpose_names_reflect_replacement_fields_without_changing_conditions():
    text = 'Test {{product}} after {{preconditioning}}.'
    result = preview_template(1, text, 'custom', {}, [])
    assert result['name'] == 'After preconditioning' and result['scenario'] == 'custom'
    ambient = preview_template(1, 'Test {{product}} at {{ambient}}.', 'custom', {}, [])
    assert 'Temperature rise' not in ambient['name']
    assert preview_template(2, '{{statement}}.', 'custom', {}, [])['name'] == 'Other wording'


def test_every_starter_is_a_well_formed_template():
    for chapter in (1, 2):
        for item in seed_templates(chapter):
            assert not validate_template(chapter, item["text"], item["scenario"]), item

def test_manual_history_never_uses_disputed_or_unconfirmed_fields():
    facts = purpose_facts(report(applicable_specification="GS-12-3456 Section 1.2"))
    ctx = choose(facts, seed_templates(1))
    purpose_drafts(ctx, confirmed=True, basis_review="Verify the conflict.")
    assert ctx['draft_values'] == dict(product='New housing', test_item='Qualification testing',
                                       test_name='Qualification')
    purpose_drafts(ctx, confirmed=False, basis_review="")
    assert ctx['draft_values'] == {}


def test_save_current_conclusion_retains_the_phrase_and_removes_the_project():
    from backend.application.report_authoring.conclusion_templates import drafts

    values = dict(product='PwrBlade Ultra Pro Rec.R/A TYPE,WITH 2HP+20S', specification='GS-78-56',
                  test_name='long-term damp heat', test_item='long-term damp heat test', section='9.7',
                  current='480.0 A', ambient='60.00 °C', airflow_limit='0.5 m/s', max_rise='≤21.02 °C',
                  preconditioning='Salt spray',
                  statement='successfully completed the tested items and met the specified requirements')
    options = seed_templates(2)
    context = choose(dict(scenario='tested_pass', values=values), options)
    drafts(context, confirmed=True, basis_review='')
    for item in context['templates'][:10]:
        if '{{max_rise}}' in item['text']:
            values.update(test_name='Temperature rise', test_item='Temperature rise testing')
        preview = preview_template(2, item['draft'], 'auto', values, options)
        assert not preview['warnings'], preview
        assert preview['text'] == item['text']
        assert preview['name'] == item['name']
        assert preview['scenario'] == item['scenario']
    drafts(context, confirmed=True, basis_review='Disputed specification')
    assert context['draft_values']['product'] == values['product']
    assert 'section' not in context['draft_values'] and 'specification' not in context['draft_values']


def test_scoped_draft_uses_the_adopted_location_without_storing_it_in_the_template():
    from backend.application.report_authoring.conclusion_templates import drafts

    values = dict(product='Sample A', specification='GS-12-4567', statement=(
        'successfully completed the tested items (Group B / Step 4) and met the specified requirements'))
    context = choose(dict(scenario='tested_pass', values=values), seed_templates(2))
    drafts(context, confirmed=True, basis_review='')
    tested = context['templates'][0]
    assert tested['draft'] == context['suggestion'] and 'Group B / Step 4' in tested['draft']
    assert '{{confirmed_scope}}' in tested['draft_text'] and 'Group B' not in tested['text']
    assert preview_template(2, tested['draft'], 'auto', values, [])['text'] == tested['text']
    unverified = choose(dict(scenario='tested_pass', values={'product': 'New'}), context['templates'])
    assert not unverified.get('suggestion')


def test_selected_temperature_citation_and_comparison_are_project_bound():
    from backend.application.report_authoring.conclusion_templates import drafts

    values = dict(product='CPI 500', confirmed_scope='Group C / Step 2', max_rise='≤21.02 °C',
                  current='480.0 A', ambient='60.00 °C')
    facts = dict(scenario='measured', values=values)
    context = choose(facts, seed_templates(2))
    drafts(context, confirmed=True, basis_review='')
    measured = next(t for t in context['templates'] if t['scenario'] == 'measured')
    assert '(Group C / Step 2)' in measured['draft'] and '≤21.02 °C' in measured['draft']
    assert measured['draft'] == context['suggestion']
    assert 'Group C' not in measured['text']
    assert preview_template(2, measured['draft'], 'auto', values, [])['text'] == measured['text']
    prescribed = measured['text'].replace('ambient', 'specified ambient', 1)
    assert not choose(facts, [dict(measured, text=prescribed)]).get('suggestion')
    assert validate_template(2, measured['text'].replace('{{max_rise}}', '<{{max_rise}}'), 'measured')
