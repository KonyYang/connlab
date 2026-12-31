"""A checked row acknowledges the current observation, not necessarily a finished test."""
from uuid import uuid4

import pytest

from tests.integration.test_current_execution import mark
from tests.integration.test_current_execution_output import cells, watermark
from tests.integration.test_current_matrix_steps import DRAFTS, edit, editor, ok, publish, snapshot, target
from tests.integration.test_current_matrix_workspace import PREVIEW, _current, action, enter, render, request, workspace
from tests.integration.test_worksheet_drafts import CODES, LOAD, PLAN


def progress(client):
    return ok(client.get('/api/projects/P1/group-completion'))['groups'][0]


def put(client, step, version, result, comment, **extra):
    payload = edit(version, **step, current_execution=True, result=result, comment=comment,
                   observation=result, observation_mode='result', **extra)
    return ok(client.post(DRAFTS, json=payload))


def test_done_progress_recomputes_after_each_edit_and_clear(editor):
    client, factory = editor
    first, second, rise = [target(snapshot(factory), n) for n in (1, 2, 3)]
    put(client, first, 0, 'No detriment', 'Pass')
    put(client, second, 0, 'Minor marks', 'Acceptable')
    put(client, rise, 0, '20', 'On-going')
    for n, step in enumerate((first, second, rise)):
        mark(client, n, step)
    group = progress(client)
    assert group['status'] == 'in_progress' and not group['completed']
    assert group['summary']['finished'] == group['summary']['verified_pass'] == 2
    assert group['summary']['tested'] == 3
    assert [s['outcome'] for s in group['steps']] == ['pass', 'acceptable', 'ongoing']
    for n, (comment, completed, passed) in enumerate([
        ('Pending', False, False), ('Refer', True, False), ('Pass', True, True),
        ('Fail', True, False), ('On-going', False, False),
    ], 1):
        put(client, rise, n, '35' if comment == 'Fail' else '20', comment, comment_edited=True)
        group = progress(client)
        assert (group['completed'], group['passed']) == (completed, passed)
        assert group['summary']['finished'] == (3 if completed else 2)
        registry = next(p for p in ok(client.get('/api/projects/registry')) if p['project_id'] == 'P1')
        assert registry['completed_group_count'] == int(completed)
        assert registry['test_progress']['finished'] == group['summary']['finished']
        assert not any(step['decision'] for step in group['steps'])
    mark(client, 3, second, 'clear')
    group = progress(client)
    assert group['summary']['finished'] == group['summary']['verified_pass'] == 1
    assert group['steps'][1]['saved_comment'] == 'Acceptable'
    assert group['steps'][1]['outcome'] == 'not_started'


def test_environment_defaults_and_incomplete_result(editor):
    client, factory = editor
    publish(client, lambda data: data['rows'][1].update(test_item='Thermal Shock', method='USCAR-2 5.6.1',
                                                       condition='100 cycles', requirement='No damage'))
    step = target(snapshot(factory), 2)
    saved, = mark(client, 0, step)['adopted']
    assert (saved['result'], saved['comment'], saved['decision']) == ('No damage', 'Pass', None)
    assert progress(client)['steps'][1]['outcome'] == 'pass'
    put(client, step, 1, '', 'Pass', comment_edited=True)
    row = progress(client)['steps'][1]
    assert not row['verified_pass'] and not row['finished']


def test_selected_result_maps_but_cannot_override_operator_or_silent_clear(editor):
    client, factory = editor
    first = target(snapshot(factory), 1)
    row = put(client, first, 0, 'No detriment', '', result_selected=True)
    assert row['comment'] == 'Pass' and row['auto_comment']
    row = put(client, first, 1, 'No detriment', 'Pending', comment_edited=True)
    row = put(client, first, row['version'], 'No detrimental condition observed.', 'Pending', result_selected=True)
    assert row['comment'] == 'Pending' and not row.get('auto_comment')
    row = put(client, first, row['version'], 'No detriment', '', comment_edited=True)
    row = put(client, first, row['version'], 'No detrimental condition observed.', '', result_selected=True)
    assert row['comment'] == ''


@pytest.mark.parametrize('comment', ['Pass', 'Acceptable'])
def test_current_conflicting_temperature_is_never_a_green_step(editor, comment):
    client, factory = editor
    step = target(snapshot(factory), 3)
    put(client, step, 0, '35', comment, comment_edited=True)
    mark(client, 0, step)
    row = progress(client)['steps'][2]
    assert row['review_required'] and not row['verified_pass'] and row['reasons']


def test_coding_selection_recomputes_only_automatic_verdict(editor):
    client, factory = editor
    publish(client, lambda data: data['rows'][1].update(test_item='Polarisation and coding',
                                                       method='IEC 60512-13-5', condition=LOAD, requirement=CODES))
    step = target(snapshot(factory), 2)
    normal, adverse = 'No engagement with different codes', 'Different codes could be engaged'
    saved = put(client, step, 0, normal, '', result_selected=True)
    assert saved['auto_comment'] and saved['comment'] == 'Pass'
    mark(client, 0, step)
    saved = put(client, step, 1, adverse, 'Pass', result_selected=True)
    assert saved['auto_comment'] and saved['comment'] == 'Fail'
    row = progress(client)['steps'][1]
    assert row['outcome'] == 'fail' and row['finished'] and not row['verified_pass']
    put(client, step, 2, adverse, 'Pass', comment_edited=True)
    row = progress(client)['steps'][1]
    assert row['result_conflict'] and not row['finished'] and not row['verified_pass']
    saved = put(client, step, 3, normal, 'Pass', result_selected=True)
    assert saved['comment'] == 'Pass' and not saved.get('auto_comment')
    assert progress(client)['steps'][1]['verified_pass']


def test_worksheet_presets_use_history_without_copying_limits_or_finding_text(editor):
    client, factory = editor
    def configure(data):
        data['rows'][1].update(test_item='Mating/Un-mating Force', method='EIA-364-13',
                               condition='25 mm/min', requirement='Mating Force ≤75N, Un-mating Force ≥8N')
    publish(client, configure)
    visual, force, rise = ok(client.get(PLAN))['groups'][0]['rows']
    assert visual['normal_result'] == 'No detriment'
    assert not visual.get('result_phrases') and not visual.get('result_templates')
    assert force['result_templates'] == ['Mating Force ≤ \u2007 N; Un-mating Force ≥ \u2007 N']
    assert rise['requirement'].startswith('<')
    assert rise['result_templates'] == ['≤ \u2007 °C']
    first = target(snapshot(factory), 1)
    put(client, first, 0, 'Damage', 'Fail', comment_edited=True)
    saved = put(client, first, 1, 'No detriment', 'Fail', result_selected=True)
    assert saved['comment'] == 'Fail' and not saved.get('auto_comment')
    mark(client, 0, first)
    assert progress(client)['steps'][0]['result_conflict']


def test_electrical_presets_are_complete_phrases_and_keep_unit_case(editor):
    client, _ = editor
    def configure(data):
        data['rows'][0].update(test_item='Insulation Resistance', requirement='≥1000 MΩ (1 GΩ)')
        data['rows'][1].update(test_item='Dielectric Withstanding Voltage', requirement=(
            'No evidence of arc-over, insulation breakdown, or leakage current >1mA'))
        data['rows'][2].update(test_item='LLCR', requirement='Initial ≤ 10 mΩ; ΔR ≤ 5 mΩ')
    publish(client, configure)
    ir, dwv, llcr = ok(client.get(PLAN))['groups'][0]['rows']
    assert ir['result_templates'] == ['≥ \u2007 MΩ', '≥ \u2007 GΩ', '> \u2007 GΩ']
    assert dwv['result_templates'] == [
        'No evidence of arc-over or insulation breakdown, leakage current ≤ \u2007 nA',
        'No arc-over or insulation breakdown, leakage current = \u2007 nA',
    ]
    # Matrix separates the initial reading from the later change.
    assert 'ΔR' not in llcr['requirement']
    assert llcr['result_templates'] == ['Initial ≤ \u2007 mΩ']


def test_ir_grouped_digits_require_consistent_alternative_units(editor):
    client, _ = editor
    def configure(data):
        for row, requirement in zip(data['rows'], ('≥1,000 MΩ (1 GΩ)', '≥1,00 MΩ', '≥1,000 MΩ (10 GΩ)')):
            row.update(test_item='IR', requirement=requirement)
    publish(client, configure)
    first, malformed, inconsistent = ok(client.get(PLAN))['groups'][0]['rows']
    assert first['result_templates'] == ['≥ \u2007 MΩ', '≥ \u2007 GΩ', '> \u2007 GΩ']
    assert not malformed.get('result_templates') and not inconsistent.get('result_templates')


def test_combined_electrical_and_current_rating_formats_keep_slots_and_fixed_context(editor):
    client, _ = editor
    def configure(data):
        data['rows'][0].update(test_item='IR & DWV', requirement=(
            'IR ≥ 1000 MΩ; DWV No evidence of arc-over, insulation breakdown, or leakage current >1mA'))
        data['rows'][1].update(test_item='Terminal extraction force', requirement='≥30 N')
        data['rows'][2].update(test_item='Current Rating', condition='450 A', requirement='ΔT ≤ 30°C')
    publish(client, configure)
    combined, force, rise = ok(client.get(PLAN))['groups'][0]['rows']
    assert combined['result_templates'][0] == (
        '≥ \u2007 MΩ; No evidence of arc-over or insulation breakdown, leakage current ≤ \u2007 nA')
    assert force['result_templates'] == ['≥ \u2007 N']
    assert rise['result_templates'] == ['ΔT ≤ \u2007 °C @ 450 A']


def test_no_preset_for_unclear_or_mismatched_criteria(editor):
    client, _ = editor
    def configure(data):
        data['rows'][0].update(test_item='Insulation Resistance', requirement='≥100 mΩ')
        data['rows'][1].update(test_item='Mating/Un-mating Force', requirement='See drawing')
        data['rows'][2].update(test_item='T-rise', requirement='≤ 30 °C or 10% by agreement')
    publish(client, configure)
    assert not any(step.get('result_templates') for step in ok(client.get(PLAN))['groups'][0]['rows'])


def test_unit_and_comparison_fragments_do_not_count_as_readings(editor):
    client, factory = editor
    rise = target(snapshot(factory), 3)
    mark(client, 0, rise)
    incomplete = ('≥', '°C', '≤ °C', '≥ ____', 'min', 'μΩ', '≥ 35 °C', '≥ 30 °C')
    for version, result in enumerate(incomplete):
        put(client, rise, version, result, 'Pass', comment_edited=True)
        step = progress(client)['steps'][2]
        assert not step['finished'] and not step['verified_pass'] and step['result_conflict']
    put(client, rise, len(incomplete), '25 °C', 'Pass', comment_edited=True)
    assert progress(client)['steps'][2]['verified_pass']


def test_temperature_format_checks_the_same_limit_and_current_as_the_declared_requirement(editor):
    client, factory = editor
    publish(client, lambda data: data['rows'][2].update(requirement='ΔT ≤ 30 °C @ 450 A'))
    rise = target(snapshot(factory), 3)
    mark(client, 0, rise)
    for version, value in enumerate(('35', '-', '', '22 °C @ 400 A', '30')):
        result = f'ΔT ≤ {value} °C @ 450 A' if '@' not in value else f'ΔT ≤ {value}'
        put(client, rise, version, result, 'Pass', comment_edited=True)
        row = progress(client)['steps'][2]
        assert row['verified_pass'] == (value == '30'), value
        assert bool(row.get('result_conflict')) == (value != '30')


@pytest.mark.parametrize('test,requirement,passing,failing', [
    ('Mating/Un-mating Force', 'Mating Force ≤75N, Un-mating Force ≥8N',
     'Mating Force ≤ 32.5 N; Un-mating Force ≥ 14 N', 'Mating Force ≤ 32.5 N; Un-mating Force ≥ 7.99 N'),
    ('Terminal extraction force', '≥25N', '≥ 25 N', '≥ 24.99 N'),
    ('Mating/Un-mating Force', 'Mating Force <75N, Un-mating Force >8N',
     'Mating Force ≤ 74 N; Un-mating Force ≥ 9 N', 'Mating Force ≤ 75 N; Un-mating Force ≥ 9 N'),
    ('LLCR', 'Initial < 10 mΩ', 'Initial ≤ 9 mΩ', 'Initial ≤ 10 mΩ'),
    ('IR', '≥1,000 MΩ', '≥ 1,000 MΩ', '≥ 999 MΩ'),
    ('IR', '≥1,000 MΩ (1 GΩ)', '> 1 GΩ', '≥ 0.999 GΩ'),
    ('DWV', 'No evidence of arc-over, insulation breakdown, or leakage current >1mA',
     'No evidence of arc-over or insulation breakdown, leakage current ≤ 1000000 nA',
     'No arc-over or insulation breakdown, leakage current = 1000001 nA'),
    ('LLCR', 'Initial ≤ 10 mΩ', 'Initial ≤ 10 mΩ', 'Initial ≤ 10.01 mΩ'),
    ('IR & DWV', 'IR ≥ 1000 MΩ; DWV No evidence of arc-over, insulation breakdown, or leakage current >1mA',
     '≥ 1200 MΩ; No arc-over or insulation breakdown, leakage current = 120 nA',
     '≥ 999 MΩ; No arc-over or insulation breakdown, leakage current = 120 nA'),
])
def test_entered_extrema_suggest_a_comment_without_signing_a_measurement(editor, test, requirement, passing, failing):
    client, factory = editor
    publish(client, lambda data: data['rows'][1].update(test_item=test, requirement=requirement))
    step = target(snapshot(factory), 2)
    saved = put(client, step, 0, passing, '')
    assert saved['comment'] == 'Pass' and saved['auto_comment'] and not saved['decision']
    assert not progress(client)['steps'][1]['effective_tested']
    mark(client, 0, step)
    row = progress(client)['steps'][1]
    assert not row['verified_pass'] and not row['decision']
    assert not row.get('result_conflict')
    saved = put(client, step, 1, failing, 'Pass')
    assert saved['comment'] == 'Fail' and saved['auto_comment']
    saved = put(client, step, 2, 'See notes', 'Fail')
    assert saved['comment'] == 'Pending' and saved['auto_comment']
    put(client, step, 3, passing, 'Acceptable', comment_edited=True)
    saved = put(client, step, 4, failing, 'Acceptable')
    assert saved['comment'] == 'Acceptable' and not saved.get('auto_comment')
    row = progress(client)['steps'][1]
    assert row['result_conflict'] and not row['verified_pass']


def test_paired_force_needs_both_values_and_current_manual_choices_survive(editor):
    client, factory = editor
    publish(client, lambda data: data['rows'][1].update(test_item='Mating / Un-mating Force',
                                                       requirement='Mating Force ≤75N Un-mating Force ≥8N'))
    step = target(snapshot(factory), 2)
    incomplete = 'Mating Force ≤ 75 N; Un-mating Force ≥ \u2007 N'
    passing = incomplete.replace('\u2007', '8')
    failing = passing.replace('75', '75.01')
    for version, (result, expected) in enumerate(((incomplete, 'Pending'), (passing, 'Pass'), (failing, 'Fail'),
                                                 (passing.replace('8 N', '8 kgf'), 'Pending'))):
        saved = put(client, step, version, result, '' if not version else saved['comment'])
        assert saved['comment'] == expected and saved['auto_comment']
    put(client, step, 4, failing, 'Pending', comment_edited=True)
    saved = put(client, step, 5, passing, 'Pending')
    assert saved['comment'] == 'Pending' and not saved.get('auto_comment')
    put(client, step, 6, passing, '', comment_edited=True)
    assert put(client, step, 7, failing, '')['comment'] == ''


def test_temperature_template_uses_extreme_value_and_strictness_from_requirement(editor):
    client, factory = editor
    step = target(snapshot(factory), 3)
    cases = (('<40°C', 'Fail'), ('≤ 30 °C', 'Fail'), ('≤ 29.99 °C', 'Pass'), ('< 30 °C', 'Fail'))
    for version, (result, expected) in enumerate(cases):
        saved = put(client, step, version, result, '' if not version else saved['comment'])
        assert saved['comment'] == expected and saved['auto_comment']


def test_dwv_checks_equivalent_units_and_recognises_nanoamps_as_a_unit(editor):
    client, factory = editor
    def configure(data):
        for row, conversion in zip(data['rows'], ('1x10^6 nA', '1×10⁶ nA', '100 nA')):
            row.update(test_item='DWV', requirement=(
                f'No evidence of arc-over, insulation breakdown, or leakage current >1mA ({conversion})'))
    publish(client, configure)
    explicit, superscript, inconsistent = ok(client.get(PLAN))['groups'][0]['rows']
    assert explicit['result_templates'] == superscript['result_templates']
    assert not inconsistent.get('result_templates')
    for number, template in enumerate(explicit['result_templates'], 1):
        target_row = target(snapshot(factory), number)
        result = template.replace('\u2007', '104')
        assert put(client, target_row, 0, result, '')['comment'] == 'Pass'
        mark(client, number - 1, target_row)
        assert not progress(client)['steps'][number - 1].get('result_conflict')
    saved = put(client, target(snapshot(factory), 3), 0, result, '')
    assert saved['comment'] not in ('Pass', 'Fail')
    first = target(snapshot(factory), 1)
    for version, text in enumerate(('104 nA', result + ' Details see Table 2', '104 nA, other samples N/A'), 1):
        put(client, first, version, text, 'Pass', comment_edited=True)
        row = progress(client)['steps'][0]
        assert bool(row.get('result_conflict')) == ('N/A' in text)
        assert not row['verified_pass']


def test_current_rating_matches_only_verified_current_and_preserves_table_citations(editor):
    client, factory = editor
    publish(client, lambda data: data['rows'][2].update(test_item='Current Rating', condition='450 A',
                                                       requirement='T-Rise ≤30℃@450A'))
    step = target(snapshot(factory), 3)
    cited = 'T-Rise ≤30℃@450A Details see Table 2'
    saved = put(client, step, 0, cited, '')
    assert saved['result'] == cited and saved['comment'] == 'Pass'
    saved = put(client, step, 1, '∆T≤31℃@450ADetails see Table-3', 'Pass')
    assert saved['comment'] == 'Fail'
    saved = put(client, step, 2, 'ΔT ≤ 20 °C @ 400 A', 'Fail')
    assert saved['comment'] == 'Pending'
    saved = put(client, step, 3, cited + ' and other damage', 'Pending')
    assert saved['comment'] == 'Pending'


def test_temperature_with_reference_checks_the_same_verified_current_in_progress(editor):
    client, factory = editor
    publish(client, lambda data: data['rows'][2].update(requirement='ΔT ≤ 30 °C @ 450 A'))
    step = target(snapshot(factory), 3)
    result = 'ΔT ≤ 20 °C @ 450 A Details see Table 2'
    assert put(client, step, 0, result, '')['comment'] == 'Pass'
    mark(client, 0, step)
    assert progress(client)['steps'][2]['verified_pass']
    saved = put(client, step, 1, result.replace('450 A', '400 A'), 'Pass')
    assert saved['comment'] == 'Pending'
    assert not progress(client)['steps'][2]['verified_pass']


def test_strict_ir_requires_more_than_the_limit_and_never_confuses_milli_with_mega(editor):
    client, factory = editor
    publish(client, lambda data: data['rows'][1].update(test_item='IR', requirement='>1 GΩ'))
    step = target(snapshot(factory), 2)
    assert put(client, step, 0, '>1 GΩ', '')['comment'] == 'Fail'
    assert put(client, step, 1, '>1.001 GΩ', 'Fail')['comment'] == 'Pass'
    assert put(client, step, 2, '>10000 mΩ', 'Pass')['comment'] == 'Pending'


def test_a_new_bound_requires_its_own_temperature_waiver(editor):
    client, factory = editor
    rise = target(snapshot(factory), 3)
    waived = put(client, rise, 0, '≥ 35 °C', 'Pass', comment_edited=True, customer_exemption='Customer W-5')
    assert waived.get('customer_exemption') == 'Customer W-5'
    changed = put(client, rise, 1, '≥ 40 °C', 'Pass')
    assert changed['temperature_conflict'] and not changed.get('customer_exemption')


@pytest.mark.parametrize('suffix', [' Details see Table 2', ' Max', ' at 450 A'])
def test_annotated_rise_uses_the_actual_maximum_and_preserves_manual_decisions(editor, suffix):
    client, factory = editor
    rise = target(snapshot(factory), 3)
    mark(client, 0, rise)
    prior = ''
    for version, (reading, expected) in enumerate([('29.9', 'Pass'), ('30', 'Fail'), ('35', 'Fail')]):
        text = reading + ' °C' + suffix
        saved = put(client, rise, version, text, prior)
        assert (saved['result'], saved['comment']) == (text, expected)
        prior = saved['comment']
    for version, comment in enumerate(('Pass', 'Acceptable'), 3):
        saved = put(client, rise, version, text, comment, comment_edited=True)
        assert saved['comment'] == comment and saved['temperature_conflict']
        row = progress(client)['steps'][2]
        assert row['effective_tested'] and row['result_conflict']
        assert not row['finished'] and not row['verified_pass']


def test_unresolved_temperature_or_current_needs_a_readable_value_before_a_pass(editor):
    client, factory = editor
    rise = target(snapshot(factory), 3)
    mark(client, 0, rise)
    values = ('29 °F', '22 °C / 35 °C', '20 °C at 400 A', '20 °C at 450 mA', '29 °C Max and 35 °C')
    for version, text in enumerate(values):
        saved = put(client, rise, version, text, 'Pass', comment_edited=True)
        assert (saved['result'], saved['comment']) == (text, 'Pass')
        row = progress(client)['steps'][2]
        assert row['effective_tested'] and not row['finished'] and row['result_conflict'], text
    put(client, rise, len(values), '20 °C at 450 A', 'Pass')
    assert progress(client)['steps'][2]['verified_pass']


def test_conforming_rise_does_not_override_failure_from_a_separate_observation(editor):
    client, factory = editor
    rise = target(snapshot(factory), 3)
    mark(client, 0, rise)
    saved = ok(client.post(DRAFTS, json=edit(**rise, current_execution=True, result='≤ 29 °C Max',
                                            comment='Fail', comment_edited=True, observation_mode='separate',
                                            observation='Housing cracked during the test')))
    assert saved['comment'] == 'Fail' and saved['observation'] == 'Housing cracked during the test'
    row = progress(client)['steps'][2]
    assert row['finished'] and row['verified_fail'] and not row.get('result_conflict')


@pytest.mark.parametrize('result, comment, correction, verdict', [
    ('35 °C Details see Table 2', 'Pass', '35 °C Details see Table 2', 'Fail'),
    ('30 °C Max', 'Acceptable', '29.9 °C Max', 'Acceptable'),
    ('35 °C at 450 A', 'Pass', '29 °C at 450 A', 'Pass'),
    ('29 °C / 35 °C', 'Pass', '29 °C', 'Pass'),
    ('35 °C', 'Pass - see note', '35 °C', 'Failed'),
    ('≤ 29 °C', 'Under review', '≤ 29 °C', 'Refer'),
    pytest.param('≤ 29 °C Max', 'Fail', '≤ 35 °C Max', 'Fail', id='contrary-fail-max'),
    pytest.param('≤ 29 °C at 450 A', 'Failed', '≤ 29 °C at 450 A', 'Pass', id='contrary-fail-current'),
    pytest.param('', 'Refer', 'See Table 2', 'Refer', id='cleared-reference'),
])
def test_done_progress_and_both_documents_agree_after_correction(
        workspace, render, result, comment, correction, verdict):
    client = workspace['client']
    enter(client)
    plan = snapshot(workspace['factory'])
    for n in (1, 2, 3):
        mark(client, n - 1, target(plan, n))
    rise = target(plan, 3)
    revision = 0
    if not result:
        revision = put(client, rise, 0, 'See Table 1', 'Refer', comment_edited=True)['version']
    for version, (text, decision) in enumerate(((result, comment), (correction, verdict))):
        saved = put(client, rise, revision, text, decision, comment_edited=True)
        revision = saved['version']
        if not text:
            assert saved['body_fields']['result'] == 'clear'
        state = enter(client)
        group = progress(client)
        fields = _current(workspace)
        body = request(workspace, 'save', matrix_id=rise['matrix_id'], **fields)
        preview = ok(client.post(PREVIEW, json=body))
        inspected = ok(action(client, 'inspect-output', state, **fields))
        receipt = ok(action(client, 'generate', state, target_review=inspected['target_review'],
                            request_id=str(uuid4()), **fields))
        output = (workspace['folder'] / inspected['file_name']).read_bytes()
        for document in (render.docs[-1], output):
            assert cells(document) == [['No detriment', 'Pass']] * 2 + [[text, decision]]
        draft = version == 0
        assert (preview['working_copy'], inspected['working_copy'], receipt['live']['generated_working_copy'],
                watermark(render.docs[-1]), watermark(output)) == (draft,) * 5
        assert group['summary']['tested'] == 3
        assert group['summary']['finished'] == (2 if draft else 3)
        assert group['completed'] == (not draft)
        assert group['passed'] == (not draft and decision in ('Pass', 'Acceptable'))
        project = next(p for p in ok(client.get('/api/projects/registry')) if p['project_id'] == 'P1')
        assert project['test_progress']['finished'] == group['summary']['finished']
        assert project['completed_group_count'] == int(group['completed'])
