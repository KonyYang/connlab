"""Wording can travel between projects. Scope, measurements and review cannot."""
import pytest

from backend.application.report_authoring.conclusion_templates import drafts
from backend.application.report_authoring.purpose_transfer import encode_package, export_package
from backend.application.report_authoring.wording import choose, preview_template, validate_template
from backend.infrastructure.files.report_wording import WordingLibrary
from tests.unit.report_authoring.test_conclusion_review import reviewed
from tests.unit.report_authoring.test_wording_scenarios import row


ORIGINAL = dict(product='EK550 connectors', specification='GS-12-2113 Rev. 7', section='9.7',
                test_name='damp heat', test_item='damp heat test',
                max_rise='38.120 °C', current='450 A', ambient='27.962 °C')
OTHER = dict(product='PwrBlade assembly', specification='GS-78-56', section='7.4', test_name='retention force')
PHRASES = [
    ('tested_pass', 'The tested samples complied with the specified requirements.'),
    ('tested_pass', 'The {{product}} met the applicable requirements of {{specification}} for the tests performed.'),
    ('tested_pass', 'The samples satisfied the requirements for the tested items.'),
    ('all_pass', 'All test items met the requirements of {{specification}}.'),
    ('section_pass', 'All tests specified in Section {{section}} of {{specification}} were passed.'),
    ('single_pass', 'The {{product}} successfully completed the {{test_name}} test item and satisfied the requirements.'),
    ('measured', 'The maximum temperature rise was {{max_rise}} at {{current}}, with an ambient temperature of {{ambient}}.'),
]


@pytest.mark.parametrize('scenario,template', PHRASES)
def test_handwritten_patterns_are_reusable_but_do_not_count_as_evidence(scenario, template):
    body = template.replace('{{', '{').replace('}}', '}').format(**ORIGINAL)
    preview = preview_template(2, body, 'auto', ORIGINAL, [])
    assert not preview['warnings'], preview
    assert (preview['scenario'], preview['text']) == (scenario, template)
    if scenario != 'measured':
        with pytest.raises(ValueError):
            reviewed(body, [row('1', 'fail')], basis=ORIGINAL['specification']+' Section 9.7')


def test_disputed_basis_keeps_manual_fields_without_proposing_completed_sentences(tmp_path):
    patterns = WordingLibrary(tmp_path).list(2)
    facts = dict(scenario='custom', values=dict(ORIGINAL, specification='手动阀'), reason='Check the basis')
    context = choose(facts, patterns)
    drafts(context, confirmed=True, basis_review='Check GS-12-1941')
    assert not context.get('suggestion')
    assert context['draft_values']['product'] == ORIGINAL['product']
    assert context['draft_values']['max_rise'] == ORIGINAL['max_rise']
    assert not {'specification', 'section', 'test_standard'} & context['draft_values'].keys()
    assert any('{{specification}}' in option['text'] for option in context['templates'])
    assert any('{{' not in option['text'] for option in context['templates'])
    assert not any(option.get('draft') for option in context['templates'])
    assert context['values']['specification'] == '手动阀'


def test_cross_machine_import_retains_fixed_phrases_and_separates_three_scopes(tmp_path):
    first, second = WordingLibrary(tmp_path/'source'), WordingLibrary(tmp_path/'other')
    original_purpose = second.list(1)
    for scenario, text in PHRASES:
        saved = first.save(dict(chapter=2, text=text, scenario=scenario, name='Local', auto_name=True),
                           project_id='old')
        assert saved['scenario'] == scenario
    item = next(i for i in first.list(2) if i['text'] == PHRASES[0][1])
    revised = item['text'].replace('specified', 'applicable')
    first.save(dict(chapter=2, text=revised, scenario='tested_pass', name='Local', auto_name=True,
                    version_of=item['id']), project_id='old')
    exported = encode_package(export_package(first.list(2), 2))
    assert all(value not in exported.decode() for value in ORIGINAL.values())
    preview = second.import_templates(2, exported)
    assert not preview['errors']
    assert second.import_templates(2, exported, token=preview['token'])['imported'] == len(PHRASES)
    assert second.import_templates(2, exported)['new_templates'] == []
    assert second.list(1) == original_purpose
    context = choose(dict(scenario='tested_pass', values=OTHER, reason='No adopted results'), second.list(2))
    assert not context.get('suggestion')
    drafts(context, confirmed=True, basis_review='')
    by_text = {i['text']: i for i in context['templates']}
    assert PHRASES[0][1] not in by_text and by_text[revised]['draft'] == revised
    for scope, text in PHRASES[1:]:
        item = by_text[text]
        assert item['scenario'] == scope
        expected = text if scope == 'measured' else text.replace('{{', '{').replace('}}', '}').format(**OTHER)
        assert item['draft'] == expected


@pytest.mark.parametrize('unit', ['°C', '℃'])
def test_old_measurement_templates_include_units_only_once_in_first_word_and_preview(unit):
    text = ('The maximum temperature rise was {{max_rise}} '+unit+' at {{current}} A '
            'with an ambient temperature of {{ambient}} '+unit+'.')
    template = dict(id='legacy', chapter=2, text=text, name='Legacy rise', scenario='measured')
    values = dict(ORIGINAL, max_rise='≤15.405 °C', current='44 A', ambient='24.192 °C')
    context = choose(dict(scenario='measured',values=values), [template])
    drafts(context, confirmed=True, basis_review='')
    expected = 'The maximum temperature rise was ≤15.405 °C at 44 A with an ambient temperature of 24.192 °C.'
    assert context['suggestion'] == context['templates'][0]['draft'] == expected
    assert template['text'] == text


@pytest.mark.parametrize('bad', [
    'The EK550 samples passed all tests.',
    'All tests met the requirements of GS-12-2113.',
    'All test items for Alpha connectors passed.',
    'The samples failed all tests.',
    'The samples passed all tests at 480 A.',
    'All test items met the requirements. The connector failed.',
])
def test_foreign_project_claims_cannot_be_packaged_under_a_general_heading(bad):
    assert validate_template(2, bad, 'all_pass')


@pytest.mark.parametrize('index', [0, 1, 2, 3, 4, 5])
def test_custom_phrases_are_checked_against_the_new_projects_actual_scope(index):
    scenario, text = PHRASES[index]
    basis = 'GS-12-5000 (Rev. 3)'
    current = dict(product='New housing', specification=basis, section='9.7', test_name='Contact resistance')
    if scenario == 'section_pass':
        basis += ' Section 9.7'
    sentence = text.replace('{{', '{').replace('}}', '}').format(**current)
    rows = [row('1', 'pass'), row('2', 'pass')]
    reviewed(sentence, rows, basis=basis)
    with pytest.raises(ValueError, match='fail'):
        reviewed(sentence, [rows[0], row('2', 'fail')], basis=basis)
    if scenario in ('section_pass', 'all_pass'):
        with pytest.raises(ValueError, match='scope'):
            reviewed(sentence, rows, basis=basis, scope=rows[:1])
        with pytest.raises(ValueError, match='specified section|scope'):
            reviewed(sentence, [rows[0], row('2', 'not_applicable')], basis=basis)
