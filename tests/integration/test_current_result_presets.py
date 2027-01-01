"""Exercise Chapter 6 presets through real worksheet reads, edits and Done receipts."""
import pytest

from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
from backend.application.report_authoring.result_templates import measured_comment, result_templates
from tests.integration.test_current_execution import mark, read
from tests.integration.test_current_execution_output import (
    action, assert_no_release, cells, empty, enter, lab, preview, render, reviewed, step,
)
from tests.integration.test_current_matrix_steps import DRAFTS, TESTED, command, edit, editor, ok, publish, snapshot, target
from tests.integration.test_done_progress import progress, put
from tests.integration.test_worksheet_drafts import PLAN


VISUAL = ('Examination of Product', 'No detrimental condition', 'EIA-364-18B', '10x min magnification')
LLCR = ('Contact Resistance (Low Level)', 'ΔR ≤ 0.17 mΩ', 'EIA-364-23', '100 mA')
DURABILITY = ('Durability (Preconditioning 20 cycles)', 'No damage', 'EIA-364-09D', '20 cycles, mm/min')
THERMAL = ('Thermal Shock', 'No damage', 'EIA-364-32G',
           'Number of Cycles - 10 Cycles b; Temperature Range - from -55 to +85 ℃ c')
HUMIDITY = ('Cycling Temperature& Humidity', 'No damage', 'EIA-364-31F',
            'Relative Humidity and temperature: temperature 25 ± 3 °C at 80 ± 5% relative humidity '
            'and 65 ± 3 °C at 50 ± 5% relative humidity b; Duration – 24 cycles c')
RESEAT = ('Reseating', 'No damage', 'GS-12-2113 Rev.7 7.8', 'Manual 3 cycles')
SHOCK = ('Mechanical Shock', 'No damage, No discontinuity >1us', 'EIA-364-27C',
         'Condition – A (50G, 11 millisecond, half-sine pulse type) b; Shocks - 3 shocks in both directions')
VIBRATION = ('Random Vibration', 'No damage, No discontinuity >1us', 'EIA-364-28F',
             'Test Condition VIID- 15 minutes each axis b')


def configure(data, cases):
    data['groups'][0]['sample_quantity_expression'] = '5'
    rows, cells = data['rows'], data['cells']
    for index, (name, requirement, method, condition) in enumerate(cases):
        if index >= len(rows):
            number = index + 1
            rows.append(dict(rows[0], draft_row_id=f'r{number}', row_order=number))
            cells.append(dict(cells[0], draft_row_id=f'r{number}', cell_value=str(number)))
        rows[index].update(test_item=name, requirement=requirement, method=method, condition=condition)


def test_cr_staged_specification_prefills_and_compares_the_initial_reading(editor):
    client, factory = editor
    publish(client, lambda data: configure(data, [
        ('Contact Resistance', 'Initial: ≤ 0.25 mΩ', 'EIA-364-06C', '20 mV max, 100 mA max'),
    ]))
    step = target(snapshot(factory), 1)
    row = ok(client.get(PLAN))['groups'][0]['rows'][0]
    assert row['result_templates'][0] == 'Initial ≤   mΩ'
    assert put(client, step, 0, 'Initial ≤ 0.25 mΩ', '')['comment'] == 'Pass'
    assert put(client, step, 1, 'Initial ≤ 0.26 mΩ', 'Pass')['comment'] == 'Fail'
    assert put(client, step, 2, 'Initial ≤ 0.24 mΩ', 'Acceptable', comment_edited=True)['comment'] == 'Acceptable'


def test_two_temperature_limits_follow_the_current_and_require_both_readings(editor):
    client, factory = editor
    publish(client, lambda data: configure(data, [
        ('Current Rating', '∆T≤30℃@300A ∆T≤45℃@340A', 'EIA-364-70D', 'Method 2, 300A and 340A'),
    ]))
    step = target(snapshot(factory), 1)
    row = ok(client.get(PLAN))['groups'][0]['rows'][0]
    assert row['result_templates'] == ['ΔT ≤   °C @ 300 A; ΔT ≤   °C @ 340 A']
    for version, (reading, before, expected) in enumerate([
        ('ΔT ≤ 30 °C @ 300 A; ΔT ≤   °C @ 340 A', '', 'Pending'),
        ('ΔT ≤ 45 °C @ 340 A; ΔT ≤ 30 °C @ 300 A', 'Pending', 'Pass'),
        ('ΔT ≤ 30.1 °C @ 300 A; ΔT ≤ 44 °C @ 340 A', 'Pass', 'Fail'),
        ('ΔT ≤ 29 °C @ 300 A; ΔT ≤ 44 °C @ 345 A', 'Fail', 'Pending'),
        ('ΔT ≤ 29 °C @ 300 A; ΔT ≤ 29 °C @ 300 A', 'Pending', 'Pending'),
    ]):
        assert put(client, step, version, reading, before)['comment'] == expected


def test_observation_options_without_a_criterion_cannot_be_confirmed_as_prefilled_pass(editor):
    client, factory = editor
    publish(client, lambda data: configure(data, [
        ('Durability (Preconditioning)', '', 'EIA-364-09D', '50 cycles'),
        ('Thermal distrubance', 'No damage', 'EIA-364-110', '10 minutes'),
        ('Examination of connector(s)', '', 'EIA-364-18B', '10x'),
        ('Thermal Shock', '', 'EIA-364-32G', 'No samples tested'),
    ]))
    first = target(snapshot(factory), 1)
    group = first['group_id']
    rows = ok(client.get(PLAN))['groups'][0]['rows']
    assert rows[0]['current_observation_options'] == ['No damage']
    assert rows[1]['current_normal_result'] == 'No damage'
    assert rows[2]['current_observation_options'] == ['No detriment']
    assert not rows[3].get('current_observation_options')
    status, _ = read(client, snapshot(factory))
    adopted = mark(client, 0, dict(group_id=group, matrix_id=first['matrix_id'], scope=status['scopes'][group]))['adopted']
    assert [(row['step_token'], row['result'], row['comment']) for row in adopted] == [('2', 'No damage', 'Pass')]
    assert put(client, first, 0, 'No damage', '', result_selected=True)['comment'] == 'Pending'


def test_historical_formats_with_incomplete_specifications_keep_comment_pending(editor):
    client, factory = editor
    empty = '\u2007'
    cases = [
        ('Contact Resistance', '≤ mΩ', f'≤ {empty} mΩ'),
        ('Contact Resistance at Low Level', 'initially and 20milliohm final', f'Initial ≤ {empty} mΩ'),
        ('Contact Resistance(Low Level)', '≤ mΩ', f'Final ≤ {empty} mΩ'),
        ('Contact Retention Force', 'Header N; Rec. N', f'Header {empty} N; Rec. {empty} N'),
        ('Contact Retention Force', 'N', f'{empty} N'),
        ('Contact retention force', 'N', f'{empty} N'),
        ('Current Rating', 'T-Rise', f'ΔT ≤ {empty} °C'),
        ('Insulation Resistance', 'MΩ (GΩ)', f'{empty} MΩ'),
        ('Insulation Resistance', 'initially and 1,000 megohms after environmental exposure', f'{empty} MΩ'),
        ('Insulation Resistance', 'initially and 500M ohms after environmental exposure', f'{empty} MΩ'),
        ('Mating / Un-mating Force', 'N', f'Mating Force {empty} N; Un-mating Force {empty} N'),
        ('Mating/Un-mating Force', 'Mating Force N Un-mating Force N', f'Mating Force {empty} N; Un-mating Force {empty} N'),
        ('Mating/Unmating Force', 'N', f'Mating Force {empty} N; Un-mating Force {empty} N'),
        ('Mating/Unmating force', 'N', f'Mating Force {empty} N; Un-mating Force {empty} N'),
    ]
    publish(client, lambda data: configure(data, [(t, req, '', '') for t, req, _ in cases]))
    rows = ok(client.get(PLAN))['groups'][0]['rows']
    for row, (_, _, expected) in zip(rows, cases, strict=True):
        assert row['result_templates'][0] == expected
    for n in (1, 2, 3, 4, 7, 8, 11):
        reading = cases[n-1][2].replace(empty, '10')
        assert put(client, target(snapshot(factory), n), 0, reading, '')['comment'] == 'Pending'


def test_temperature_degree_typo_uses_the_current_step_current(editor):
    client, factory = editor
    publish(client, lambda data: configure(data, [
        ('Current Rating', 'T-Rise≤30oC', 'EIA-364-70D', 'Method 2, 4x6AWG wires: 250A'),
    ]))
    step = target(snapshot(factory), 1)
    row = ok(client.get(PLAN))['groups'][0]['rows'][0]
    assert row['result_templates'] == ['ΔT ≤   °C @ 250 A']
    assert put(client, step, 0, 'ΔT ≤ 30 °C @ 250 A', '')['comment'] == 'Pass'
    assert put(client, step, 1, 'ΔT ≤ 30.1 °C @ 250 A', 'Pass')['comment'] == 'Fail'
    put(client, step, 2, 'ΔT ≤ 25 °C @ 400 A', 'Pass', comment_edited=True)
    mark(client, 0, step)
    fact = progress(client)['steps'][0]
    assert 'test current' in fact['result_conflict']
    assert not fact['verified_pass']
    ok(client.post(DRAFTS, json=edit(3, **step, current_execution=True, result='ΔT ≤ 31 °C @ 250 A',
                                   comment='Pass', comment_edited=True, observation='No damage',
                                   observation_mode='separate')))
    fact = progress(client)['steps'][0]
    assert 'indicate Fail' in fact['result_conflict']
    assert not fact['verified_pass']


def test_contact_resistance_keeps_the_current_stage_and_reuses_the_original_short_form():
    initial = dict(test='LLCR', requirement='≤ 0.25 mΩ', description='Initial LLCR', metrics=['llcr'])
    final = dict(initial, description='Final LLCR')
    assert result_templates(initial)[0] == 'Initial ≤ \u2007 mΩ'
    assert result_templates(final)[0] == 'Final ≤ \u2007 mΩ'
    assert measured_comment(initial, 'Initial ≤ 0.25 mΩ') == 'Pass'
    assert measured_comment(initial, '≤ 0.26 mΩ') == 'Fail'
    assert measured_comment(final, 'Final ≤ 0.25 mΩ') == 'Pass'
    assert measured_comment(final, 'ΔR ≤ 0.22 mΩ') == 'Pending'
    after = dict(initial, description='After Thermal Shock', requirement='Final ≤ 0.10 mΩ')
    assert not result_templates(after)
    assert not result_templates(dict(initial, requirement='ΔR ≤ 0.10 mΩ'))
    mixed = dict(initial, description='LLCR', requirement='Initial ≤ 0.25 mΩ; Final ≤ 0.10 mΩ')
    assert not result_templates(mixed)
    assert measured_comment(mixed, 'Initial ≤ 0.20 mΩ') is None


def test_combination_without_an_ir_limit_cannot_pass_from_a_single_reading():
    row = dict(test='IR & DWV', metrics=['ir', 'dwv'], requirement=(
        'MΩ (GΩ); DWV No evidence of arc-over, insulation breakdown, or leakage current >1mA'))
    format_text = result_templates(row)[0]
    assert format_text.count('\u2007') == 2
    assert measured_comment(row, format_text.replace('\u2007', '10', 1)) == 'Pending'
    assert measured_comment(row, format_text.replace('\u2007', '10')) == 'Pending'


def test_current_group_confirms_six_observations_only_and_leaves_all_five_readings_empty(editor):
    client, factory = editor
    cases = (VISUAL, LLCR, DURABILITY, LLCR, THERMAL, LLCR, HUMIDITY, LLCR, RESEAT, LLCR, VISUAL)
    publish(client, lambda data: configure(data, cases))
    plan = snapshot(factory)
    steps = ok(client.get(PLAN))['groups'][0]['rows']
    expected = {'1': 'No detriment', '3': 'No damage', '5': 'No damage',
                '7': 'No damage', '9': 'No damage', '11': 'No detriment'}
    assert {r['token']: r['current_normal_result'] for r in steps if r.get('current_normal_result')} == expected
    assert not any(r['qualitative'] or r.get('normal_result') or r.get('current_applicability') for r in steps)
    status, drafts = read(client, plan)
    assert drafts == []
    first = target(plan, 1)
    group = first['group_id']
    receipt = mark(client, 0, dict(group_id=group, matrix_id=first['matrix_id'], scope=status['scopes'][group]))
    assert {r['step_token']: r['result'] for r in receipt['adopted']} == expected
    assert all(r['comment'] == 'Pass' and not r['decision'] for r in receipt['adopted'])
    summary = progress(client)['summary']
    assert summary['finished'] == summary['verified_pass'] == 6
    assert summary['applicable'] == 11


def test_both_observations_are_confirmed_together_and_explicit_changes_survive(editor):
    client, factory = editor
    publish(client, lambda data: configure(data, [SHOCK, VIBRATION, DURABILITY]))
    a, b, c = [target(snapshot(factory), n) for n in (1, 2, 3)]
    saved, = mark(client, 0, a)['adopted']
    assert saved['result'] == SHOCK[1] and saved['comment'] == 'Pass'
    assert put(client, b, 0, VIBRATION[1], '', result_selected=True)['comment'] == 'Pass'
    mark(client, 1, b)
    assert progress(client)['summary']['verified_pass'] == 2
    assert put(client, a, 1, 'No damage', 'Pass')['comment'] == 'Pending'
    put(client, a, 2, 'No damage', 'Pass', comment_edited=True)
    assert progress(client)['steps'][0]['result_conflict']
    put(client, a, 3, 'No damage, discontinuity 3 µs', 'Fail', comment_edited=True)
    assert progress(client)['steps'][0]['outcome'] == 'fail'
    put(client, a, 4, SHOCK[1] + '; Details see Table 1', 'Pass', comment_edited=True)
    assert progress(client)['steps'][0]['outcome'] == 'pass'
    put(client, c, 0, 'Wear trace', 'Acceptable', comment_edited=True)
    assert not mark(client, 2, c)['adopted']
    assert progress(client)['steps'][2]['outcome'] == 'acceptable'


def test_preview_contains_only_confirmed_observations_and_does_not_sign_them(lab, render):
    with lab['factory']() as db:
        for index, case in enumerate((DURABILITY, VIBRATION), 1):
            row = db.get(ConfirmedMatrixRowModel, f'cmr-cmv-1-{index}')
            row.test_item, row.requirement, row.method, row.condition = case
        db.commit()
    folder, _ = empty(lab)
    client = lab['client']
    enter(client)
    assert preview(lab)['working_copy']
    assert cells(render.docs[-1]) == [['', ''], ['', '']]
    for index in (1, 2):
        ok(client.post(TESTED, json=command(index - 1, **step(index))))
    assert not preview(lab)['working_copy']
    assert cells(render.docs[-1]) == [['No damage', 'Pass'], [VIBRATION[1], 'Pass']]
    state = enter(client)
    output, request = reviewed(client, state)
    ok(action(client, 'generate', state, **request))
    assert cells((folder / output['file_name']).read_bytes()) == cells(render.docs[-1])
    assert_no_release(lab)


def test_unperformed_inspections_offer_and_adopt_no_normal_wording_even_for_legacy_titles(editor):
    client, factory = editor
    cases = [(title, 'No damage', '', note)
             for title in ('Thermal Shock', 'Visual Examination', 'Durability')
             for note in ('No samples tested', 'Test omitted', 'Did not test', 'No tests required',
                          '免测', '无法测试', '无需测试')]
    publish(client, lambda data: configure(data, cases))
    steps = ok(client.get(PLAN))['groups'][0]['rows']
    assert not any(s.get('normal_result') or s.get('normal_alternatives') or s.get('current_normal_result')
                   for s in steps)
    plan = snapshot(factory)
    first = target(plan, 1)
    group = first['group_id']
    status, _ = read(client, plan)
    assert not mark(client, 0, dict(group_id=group, matrix_id=first['matrix_id'],
                                    scope=status['scopes'][group]))['adopted']
    assert not progress(client)['summary']['verified_pass']


def test_current_preset_does_not_generalize_from_partial_criteria_or_conditions(editor):
    client, factory = editor
    cases = [
        ('MFG', 'No damage, LLCR ≤ 10 mΩ', '', 'Class IIA'),
        ('Durability', 'No damage', '', '10 cycles, IR ≥ 1 MΩ'),
        ('Durability', 'No damage', '', 'Not tested'),
        ('Examination of Product', 'No detrimental condition', 'DWV', '10x'),
        ('Thermal Shock', 'No damage', 'EIA-364-32G', 'Temperature rise ≤ 30 °C'),
        ('Cycling Temperature & Humidity', 'No damage', 'EIA-364-31F and 2 F', '24 cycles'),
        ('Reseating', 'No damage', '', 'Only 3 of 5 samples tested'),
        ('Random Vibration', 'No damage, No discontinuity >10us', '', ''),
        ('Random Vibration', 'No damage, No discontinuity >1us; IR ≥1MΩ', '', ''),
        ('T-rise', 'No damage', '', ''),
        ('Unknown', 'No damage', '', ''),
        ('Durability', 'No damage', '', 'Initial and final'),
        (*DURABILITY[:3], '10 cycles'),
        (*DURABILITY[:3], '0 cycles'),
        (*HUMIDITY[:3], 'T-rise 30°C'),
        (*VIBRATION[:3], 'Discontinuity of 2 µs observed'),
        (*VIBRATION[:3], 'Discontinuity detected'),
        (*VIBRATION[:3], 'Discontinuity not monitored'),
        (*SHOCK[:3], '瞬断未监测'),
        ('IPX5 Testing', 'No water ingress inside the connector', '', 'Water ingress observed'),
        ('Mixed Flowing Gas corrosion (MFG)', 'No damage', '', 'Corrosion observed'),
        ('Durability', 'No damage', '', 'No samples tested'),
        ('Reseating', 'No damage', '', 'Test omitted'),
        ('MFG', 'No damage', '', '免测'),
        ('Thermal Disturbance', 'No damage', '', 'Did not test'),
        ('Examination of Product', 'No detrimental condition', '', '无需测试'),
    ]
    publish(client, lambda data: configure(data, cases))
    assert not any(r.get('current_normal_result') or r.get('normal_result')
                   for r in ok(client.get(PLAN))['groups'][0]['rows'])


@pytest.mark.parametrize('name,requirement,template,good,bad', [
    ('MFG', 'ΔR ≤ 0.17 mΩ', 'ΔR ≤   mΩ', 'ΔR ≤ 0.17 mΩ', 'ΔR ≤ 0.18 mΩ'),
    ('High temperature Life （125°C, 114 hours ）', 'Maximum Change: 0.17 mΩ',
     'Maximum Change:   mΩ', 'Maximum Change: 0.1 mΩ', 'Maximum Change: 0.18 mΩ'),
    ('Floater Displacement Force (Side Force)', '10 N ≤ Displacement Force ≤ 40 N',
     '  N ~   N', '10 N ~ 40 N', '9 N ~ 40 N'),
    ('Mating/unmating Force', 'Mating Force: ≤55N Unmating Force: ≥10N',
     'Mating Force ≤   N; Un-mating Force ≥   N', 'Mating Force ≤ 50 N; Un-mating Force ≥ 10 N',
     'Mating Force ≤ 50 N; Un-mating Force ≥ 9 N'),
    ('PTH Diameter', 'PTH: ø0.70mm~ø0.80mm', 'PTH: ø  mm ~ ø  mm',
     'PTH: ø0.70 mm ~ ø0.80 mm', 'PTH: ø0.70 mm ~ ø0.81 mm'),
    ('Solder-ability - Dip and Look', '≥95% Coverage', '≥  % Coverage', '≥ 95% Coverage', '≥ 94% Coverage'),
    ('Connector Latch Retention', '≥110N', '≥   N', '≥ 110 N', '≥ 109 N'),
    ('CR', 'CR≤0.25mΩ', 'CR ≤   mΩ', 'CR ≤ 0.25 mΩ', 'CR ≤ 0.26 mΩ'),
    ('LLCR', 'LLCR≤0.25mΩ', '≤   mΩ', '≤ 0.25 mΩ', '≤ 0.26 mΩ'),
    ('Insulation Resistance', 'Final ≥1000MΩ (1GΩ)', '≥   MΩ', '≥ 1000 MΩ', '≥ 999 MΩ'),
    ('Mating/Un-mating Force', 'Mating ≤ 75N; Un-mating ≥ 15N', 'Mating ≤   N; Un-mating ≥   N',
     'Mating ≤ 75 N; Un-mating ≥ 15 N', 'Mating ≤ 76 N; Un-mating ≥ 15 N'),
])
def test_more_readings_start_empty_and_require_the_complete_format(editor, name, requirement, template, good, bad):
    client, factory = editor
    publish(client, lambda data: data['rows'][1].update(test_item=name, requirement=requirement))
    step = target(snapshot(factory), 2)
    row = ok(client.get(PLAN))['groups'][0]['rows'][1]
    assert row['result_templates'][0] == template and not row.get('current_normal_result')
    assert not mark(client, 0, step)['adopted']
    assert put(client, step, 0, good, '')['comment'] == 'Pass'
    assert put(client, step, 1, bad, 'Pass')['comment'] == 'Fail'
    assert put(client, step, 2, template, 'Fail')['comment'] == 'Pending'
    assert not progress(client)['steps'][1]['verified_pass']


def test_exposure_requirement_selects_the_format_and_does_not_copy_measured_values(editor):
    client, _ = editor
    cases = [
        ('MFG', 'No damage', 'EIA-364-65C', '224 hours unmated, 112 hours mated'),
        ('MFG', 'ΔR ≤ 0.17 mΩ', 'EIA-364-65C', '224 hours unmated, 112 hours mated'),
        ('Pre-High temperature Life （125°C for 56 Hours）', 'Maximum Change: 0.17 mΩ', '', '56 hours'),
        ('Thermal Disturbance', 'No damage', '', 'Temperature range – between 15 ± 3 °C and 85 ± 3 °C'),
        ('Dust exposure', 'No damage', 'EIA-364-91B', '1 hour'),
        ('Visual Exam.', 'No detrimental condition', 'EIA-364-18B', '10x'),
        ('Durability(Pre.)', 'No damage', '', '20 cycles'),
        ('IPX5 Testing', 'No water ingress inside the connector', '', ''),
        ('Salt-Spray', 'No damage', '', '48 hours'),
        ('Mixed Flowing Gas corrosion (MFG)', 'No damage', 'EIA-364-65C', 'Class IIA'),
    ]
    publish(client, lambda data: configure(data, cases))
    rows = ok(client.get(PLAN))['groups'][0]['rows']
    assert [row.get('current_normal_result') for row in rows] == [
        'No damage', None, None, 'No damage', 'No damage', 'No detriment', 'No damage',
        'No water ingress inside the connector', 'No damage', 'No damage']
    assert rows[1]['result_templates'] == ['ΔR ≤   mΩ']
    assert rows[2]['result_templates'] == ['Maximum Change:   mΩ']


def test_current_selection_respects_a_separate_observation(editor):
    from tests.integration.test_current_matrix_steps import DRAFTS, edit
    client, factory = editor
    publish(client, lambda data: configure(data, [DURABILITY, SHOCK, RESEAT]))
    payload = edit(0, **target(snapshot(factory), 1), current_execution=True, result='No damage',
                   result_selected=True, comment='', observation_mode='separate', observation='Wear on contacts')
    row = ok(client.post(DRAFTS, json=payload))
    assert not row['comment'] and not row.get('auto_comment')
