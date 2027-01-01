"""Verify current Done and legacy observations against the same Matrix execution facts."""

import pytest

from backend.application.report_authoring.conclusion_draft import _outcome
from backend.application.report_authoring.worksheet_drafts import current_decision, reviewed_scope
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel, ConfirmedMatrixStepTextOverrideModel,
)
from tests.integration.test_r1_decisions import (
    DRAFTS, PLAN, RECOVER, TESTED, _cell, _done, _history, _passed, _performed, count, lab, ok, shock,
)
from tests.integration.test_worksheet_adoption import (
    BASE, WORD, action, begin, empty,
)


def _check_group_done(lab, client, expected):
    command = _done(client)
    for _ in range(2):
        saved = ok(client.post(TESTED, json=command))
        assert {r['step_token'] for r in saved['adopted']} == expected
        assert all(r['comment'] == 'Pass' and not r['decision'] for r in saved['adopted'])
    assert count(lab)[0] == len(expected)


def _set_fact(lab, field, note):
    with lab['factory']() as db:
        if field == 'sample_note':
            db.get(ConfirmedMatrixGroupModel, 'cmg-cmv-1-1').sample_note = note
        elif field == 'description':
            db.add(ConfirmedMatrixStepTextOverrideModel(
                confirmed_matrix_id='cmv-1', confirmed_group_id='cmg-cmv-1-1',
                confirmed_row_id='cmr-cmv-1-2', step_sequence=2, description=note))
        else:
            db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-2').condition += '; ' + note
        db.commit()


@pytest.mark.parametrize('field,note', [
    ('condition', '本次未执行热冲击测试'), ('description', '本次未做热冲击试验'),
    ('sample_note', 'Step 2: Actual dwell time: 10 min'),
    ('condition', 'Test skipped'), ('description', 'Test not finished'),
    ('sample_note', 'Test on hold'), ('condition', 'Test stopped after 10 cycles'),
    ('description', '本次未执行该步骤'), ('sample_note', '本次未做'),
    ('condition', '测试暂停'), ('description', '仅完成10次循环，目标100次'),
])
def test_incomplete_plan_cannot_offer_or_restore_a_normal_result(lab, shock, field, note):
    _performed(shock)
    saved = _history(lab, _cell('2'), reviewed_scope=None)
    assert _passed(shock) == {'2'}
    _set_fact(lab, field, note)
    plan = ok(shock.get(PLAN))['groups'][0]['rows'][1]
    assert not plan.get('normal_result')
    row, = ok(shock.get(RECOVER))['rows']
    assert row['result'] == saved['result'] and row['historical_decision']['outcome'] == 'pass'
    assert not _passed(shock) and count(lab)[0] == 1


@pytest.mark.parametrize('field,note', [
    ('description', 'Test skipped'), ('condition', 'Test not finished'),
    ('condition', 'Test stopped after 10 cycles'), ('description', '本次未做'),
    ('condition', '测试暂停'), ('description', '仅完成10次循环，目标100次'),
    ('description', '10/100 cycles completed'), ('condition', 'Only 10 of 100 cycles completed'),
    ('description', '测试已暂停'), ('description', '10/100 次循环'),
])
def test_one_interrupted_step_does_not_prevent_independent_results(lab, shock, field, note):
    _set_fact(lab, field, note)
    _check_group_done(lab, shock, {'1', '3'})


CONFLICTING_TEXT = [
    ('result', '本次未执行热冲击测试'), ('result', 'No damage. 本次未做热冲击试验'),
    ('observation', '本次未执行热冲击测试'), ('comment', 'Pass. 本次未做热冲击试验'),
    ('comment', 'Pass, Test skipped'), ('result', 'No damage. Test not finished'),
    ('observation', 'No damage. Test on hold'), ('result', 'No damage. Test stopped after 10 cycles'),
    ('observation', '本次未执行该步骤'), ('comment', 'Pass，本次未做'),
    ('result', 'No damage. 测试暂停'), ('observation', '仅完成10次循环，目标100次'),
    ('result', 'No damage. 10 minutes dwell time'), ('observation', 'No damage. 10 min dwell time'),
    ('comment', 'Pass, 10 minutes dwell time'), ('observation', 'No damage, 驻留时间10分钟'),
    ('result', 'No damage. 30 seconds dwell time'), ('comment', 'Pass，循环10次'),
    ('observation', 'No damage. 10-minute dwell time'), ('comment', 'Pass. Test skipped after setup'),
    ('result', 'No damage. 100 cycles, 50 V'), ('observation', 'No damage. 30 minutes transfer time'),
    ('comment', 'Pass. Previous report: “Test completed”. This test was skipped.'),
    ('comment', 'Accept.'), ('result', 'No damage. Accept.'), ('observation', 'No damage. ACCEPT.'),
]


COMPATIBLE_TEXT = [
    ('result', 'No damage. 30 minutes dwell time, 100 cycles'),
    ('observation', 'No damage. 100 cycles completed. Dwell time: 30 min'),
    ('comment', 'Pass，驻留30分钟，完成100次循环'),
    ('comment', 'Pass. Test was not skipped or stopped. No steps were skipped.'),
    ('comment', 'Pass. Previous report: “Test skipped, 10 minutes dwell time. Accept.”. Test completed.'),
    ('observation', '未跳过任何步骤，测试未暂停，已完成100次循环，无损伤'),
    ('result', 'No damage. All samples acceptable.'),
    ('comment', 'Pass. 100/100 cycles completed'), ('result', 'No damage. Test not on hold.'),
    ('comment', 'Pass 100 cycles'), ('comment', 'Pass, 1800 seconds dwell time'),
    ('result', 'No damage. 0.5 h dwell time'),
]


@pytest.mark.parametrize('texts,valid', [(CONFLICTING_TEXT, False), (COMPATIBLE_TEXT, True)],
                         ids=['incomplete-or-conflicting', 'compatible-exposure-or-history'])
def test_recheck_archived_observation_against_real_matrix_condition(lab, shock, texts, valid):
    saved = _history(lab, _cell('2', observation_mode='separate'))
    step = ok(shock.get(PLAN))['groups'][0]['rows'][1]
    for field, note in texts:
        row = dict(saved, **{field: note})
        checked = current_decision(row, step, set())
        assert bool(checked['decision']) is valid, (field, note)
        assert checked[field] == note


@pytest.mark.parametrize('field,note', [
    ('result', 'No damage. 10 minutes dwell time'),
    ('observation', 'No damage. 10 min dwell time'),
    ('comment', 'Pass. Test skipped after setup'),
])
def test_conflicting_text_can_be_saved_but_cannot_restore_a_historical_pass(lab, shock, field, note):
    item = _cell('2', observation_mode='separate', comment_edited=True, **{field: note})
    saved = ok(shock.post(DRAFTS, json=item))
    assert not saved['decision'] and ok(shock.post(DRAFTS, json=item)) == saved
    _performed(shock)
    _history(lab, _cell('2', 1, observation_mode='separate', **{field: note}))
    row, = ok(shock.get(RECOVER))['rows']
    assert row[field] == note and row['historical_decision']['outcome'] == 'pass'
    assert not _passed(shock) and count(lab)[0] == 2


def test_invalid_historical_text_never_reaches_word_or_coverage(lab, shock):
    empty(lab)
    state = begin(shock)
    _performed(shock)
    _history(lab, _cell('1'))
    _history(lab, _cell('2', result='No damage. 10 minutes dwell time', observation_mode='separate'))
    _history(lab, _cell('3'))
    drafts = ok(shock.get(RECOVER))
    assert len(drafts['rows']) == 3 and _passed(shock) == {'1', '3'}
    ok(action(shock, state, 'create', worksheet_review=drafts['adoption']['worksheet_review']))
    result = ok(shock.get(WORD))['groups'][0]['rows']
    assert [r[-2:] for r in result] == [['No detriment', 'Pass'], ['', ''], ['No detriment', 'Pass']]
    coverage = ok(shock.get(BASE+'/coverage'))['rows']
    assert {r['step_token']: _outcome(r) for r in coverage if r['group_id'] == 'cmg-cmv-1-1'} == {
        '1': 'pass', '2': 'pending', '3': 'pass'}
    assert not ok(shock.get(RECOVER))['adoption']['ready']
    assert count(lab)[0] == 3


@pytest.mark.parametrize('note', [
    'Step 2: Actual dwell time: 10 min',
    'Step 2: Only 10 cycles completed, 100 cycles required',
    'Step 2: 未执行热冲击测试',
    'Step 2: 10/100 cycles completed',
    'Step 2: Actual cycles completed: 10',
    'Step 2: Actual: 10 cycles',
    'Step 2: Completed 10/10 cycles',
    'Step 2: 本次未做热冲击（Thermal Shock）试验',
    '3+2 samples; Step 2: Actual dwell time: 30 min, 10 cycles completed',
])
def test_step_specific_execution_note_blocks_only_the_named_step(lab, shock, note):
    _set_fact(lab, 'sample_note', note)
    rows = ok(shock.get(PLAN))['groups'][0]['rows']
    assert [r['token'] for r in rows if r.get('normal_result')] == ['1', '3']
    assert 'Sample note' in rows[1]['execution_issue']
    _check_group_done(lab, shock, {'1', '3'})


@pytest.mark.parametrize('note', [
    'Step 2: Actual dwell time: 30 min, 100 cycles completed',
    'Step 2: 100/100 cycles completed',
    'Step 2: Actual cycles completed: 100',
    'Step 2: Actual: 100 cycles',
    'Step 2: Completed 100/100 cycles',
    'Step 2: 实际驻留30分钟，完成100次循环',
    'Step 2: Actual dwell time: 0.5 h; Step 2: Actual cycles: 100',
    'Step 2: Dwell time required: 30 min, 100 cycles required',
    '3+2 samples. #1–3 LLCR, #4–5 IR/DWV',
    'Step 2: Previous report: “未执行热冲击测试”. 100 cycles completed',
])
def test_valid_exposure_or_allocation_preserves_group_done(lab, shock, note):
    _set_fact(lab, 'sample_note', note)
    _check_group_done(lab, shock, {'1', '2', '3'})


@pytest.mark.parametrize('tokens, note, affected', [
    ('2(a),2(b)', 'Step 2(a): 未执行热冲击测试', ['2(a)']),
    ('2(a),2(b)', 'Step 2: 未执行热冲击测试', ['2(a)', '2(b)']),
    ('2(b)', 'Step 2(a): 未执行热冲击测试', ['2(b)']),
    ('2', 'Step 22: Actual dwell time: 10 min', []),
    ('2', 'Step 2: 未执行热冲击测试; 6/7 pcs tested', ['1', '2', '3']),
    ('2', 'Step 2: 10/100 cycles completed\nStep 1: Test skipped', ['1', '2']),
    ('2', 'Step 2: 10/100 cycles completed, Step 3: test skipped', ['1', '2', '3']),
    ('2', 'Step 2: 100 cycles completed. Group 1: 6/7 pcs tested', ['1', '2', '3']),
    ('2', 'Step 2: 正常。整组未执行测试', ['1', '2', '3']),
    ('2', 'Step 1: 已完成Step 2: 未执行热冲击测试', ['1', '2', '3']),
])
def test_sample_note_targets_its_number_and_preserves_group_warnings(lab, shock, tokens, note, affected):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel, 'step-two').cell_value = tokens
        db.commit()
    _set_fact(lab, 'sample_note', note)
    rows = ok(shock.get(PLAN))['groups'][0]['rows']
    assert sorted(r['token'] for r in rows) == sorted(['1', *tokens.split(','), '3'])
    assert sorted(r['token'] for r in rows if r.get('execution_issue')) == affected
    assert all(r.get('group_sample_note', r.get('sample_note')) == note for r in rows)


@pytest.mark.parametrize('note, affected', [
    ('Step 2: 未执行热冲击测试', ['2', '2']),
    ('整组未执行测试', ['1', '2', '2', '3']),
])
def test_duplicate_numbers_receive_numbered_and_group_warnings_in_scope(lab, shock, note, affected):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '1,2,3'
        db.commit()
    _set_fact(lab, 'sample_note', note)
    rows = ok(shock.get(PLAN))['groups'][0]['rows']
    assert len(rows) == 4
    assert {r['row_id'] for r in rows if r['token'] == '2'} == {'cmr-cmv-1-1', 'cmr-cmv-1-2'}
    assert sorted(r['token'] for r in rows if r.get('execution_issue')) == affected


def test_unchanged_legacy_group_note_is_rechecked_without_losing_sibling_history(lab, shock):
    note = 'Step 2: 未执行热冲击测试'
    _performed(shock)
    for step in ok(shock.get(PLAN))['groups'][0]['rows']:
        scope = dict(reviewed_scope(step), sample_note=note)
        _history(lab, _cell(step['token']), reviewed_scope=scope)
    _set_fact(lab, 'sample_note', note)
    restored = ok(shock.get(RECOVER))['rows']
    assert _passed(shock) == {'1', '3'}
    assert all(r['historical_decision']['reviewed_scope']['sample_note'] == note for r in restored)
    assert len(restored) == count(lab)[0] == 3


def test_later_sample_note_rechecks_only_step_two_before_word_adoption(lab, shock):
    empty(lab)
    state = begin(shock)
    _performed(shock)
    for token in '123':
        _history(lab, _cell(token))
    assert _passed(shock) == {'1', '2', '3'}
    _set_fact(lab, 'sample_note', 'Step 2: Actual dwell time: 10 min')
    drafts = ok(shock.get(RECOVER))
    assert _passed(shock) == {'1', '3'}
    ok(action(shock, state, 'create', worksheet_review=drafts['adoption']['worksheet_review']))
    result = ok(shock.get(WORD))['groups'][0]['rows']
    assert [r[-2:] for r in result] == [['No detriment', 'Pass'], ['', ''], ['No detriment', 'Pass']]
    coverage = ok(shock.get(BASE+'/coverage'))['rows']
    assert {r['step_token']: _outcome(r) for r in coverage if r['group_id'] == 'cmg-cmv-1-1'} == {
        '1': 'pass', '2': 'pending', '3': 'pass'}
    assert count(lab)[0] == 3
