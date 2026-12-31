"""Exercise R1 via the same draft, confirmation, adoption and review endpoints as the UI."""
import json
from uuid import uuid4

import pytest

from backend.application.report_authoring.conclusion_draft import _outcome
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel, ConfirmedMatrixStepTextOverrideModel,
)
from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel
from tests.integration.test_r1_decisions import (
    BATCH, CONFIRM, DRAFTS, PLAN, RECOVER, _batch, _cell, confirm, count, lab, ok, shock,
)
from tests.integration.test_worksheet_adoption import (
    BASE, WORD, action, begin, empty,
)


def _sign(row):
    return confirm(**row, confirmed_by='Test Owner')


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
def test_incomplete_plan_cannot_offer_sign_or_recover_a_normal_result(lab, shock, field, note):
    saved = ok(shock.post(CONFIRM, json=_sign(_cell('2'))))
    saved.pop('reviewed_scope')  # A pre-R1 signature with no complete scope to compare.
    with lab['factory']() as db:
        db.query(ResultsWorksheetRevisionModel).one().payload_json = json.dumps(saved)
        db.commit()
    _set_fact(lab, field, note)
    plan = ok(shock.get(PLAN))['groups'][0]['rows'][1]
    assert not plan.get('normal_result')
    for _ in range(2):
        row, = ok(shock.get(RECOVER))['rows']
        assert row['decision'] is None and row['result'] == saved['result']
    assert shock.post(CONFIRM, json=_sign(_cell('2', 1))).status_code == 422
    assert count(lab)[0] == 1


@pytest.mark.parametrize('field,note', [
    ('description', 'Test skipped'), ('condition', 'Test not finished'),
    ('condition', 'Test stopped after 10 cycles'), ('description', '本次未做'),
    ('condition', '测试暂停'), ('description', '仅完成10次循环，目标100次'),
    ('description', '10/100 cycles completed'), ('condition', 'Only 10 of 100 cycles completed'),
    ('description', '测试已暂停'), ('description', '10/100 次循环'),
])
def test_one_interrupted_step_leaves_independent_steps_signable(lab, shock, field, note):
    _set_fact(lab, field, note)
    request = _batch(shock, [_cell(k) for k in '123'])
    for _ in range(2):
        reply = ok(shock.post(BATCH, json=request))
        assert [r['step_token'] for r in reply['skipped']] == ['2']
        assert [r['step_token'] for r in reply['rows'] if r['decision']] == ['1', '3']
    assert count(lab)[0] == 2


@pytest.mark.parametrize('field,note', [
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
])
def test_conflicting_report_or_observation_can_only_be_saved_as_draft(lab, shock, field, note):
    item = _cell('2', observation_mode='separate', **{field: note})
    saved = ok(shock.post(DRAFTS, json=item))
    request = _sign(dict(item, expected_version=1, request_id=str(uuid4())))
    assert shock.post(CONFIRM, json=request).status_code == 422
    assert ok(shock.post(DRAFTS, json=item)) == saved
    # Simulate a legacy decision and replay of the original idempotent draft write.
    old = dict(saved, decision=dict(outcome='pass', confirmed_by='Historical engineer',
                                    confirmed_at='2026-12-17T01:00:00Z'))
    with lab['factory']() as db:
        db.query(ResultsWorksheetRevisionModel).one().payload_json = json.dumps(old)
        db.commit()
    assert not ok(shock.post(DRAFTS, json=item))['decision']
    row, = ok(shock.get(RECOVER))['rows']
    assert row[field] == note and not row['decision']
    assert shock.post(CONFIRM, json=request).status_code == 422
    assert count(lab)[0] == 1


@pytest.mark.parametrize('field,note', [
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
])
def test_confirmed_exposure_and_history_are_not_adverse(shock, field, note):
    item = _cell('2', observation_mode='separate', **{field: note})
    signed = ok(shock.post(CONFIRM, json=_sign(item)))
    restored, = ok(shock.get(RECOVER))['rows']
    assert restored['decision'] == signed['decision'] and restored[field] == note


def test_invalid_historical_text_never_reaches_word_or_coverage(lab, shock):
    empty(lab)
    state = begin(shock)
    batch = _batch(shock, [_cell(k) for k in '123'])
    signed = ok(shock.post(BATCH, json=batch))
    # A past client signed all three before this validation was added.
    with lab['factory']() as db:
        for item in db.query(ResultsWorksheetRevisionModel):
            old = json.loads(item.payload_json)
            if old['step_token'] == '2':
                old.update(result='No damage. 10 minutes dwell time', observation_mode='separate')
                item.payload_json = json.dumps(old)
        db.commit()
    replay = ok(shock.post(BATCH, json=batch))
    assert [r['step_token'] for r in replay['rows'] if r['decision']] == ['1', '3']
    drafts = ok(shock.get(RECOVER))
    assert len(signed['rows']) == 3 and sum(bool(r['decision']) for r in drafts['rows']) == 2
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
    assert shock.post(CONFIRM, json=_sign(_cell('2'))).status_code == 422
    command = _batch(shock, [_cell(k) for k in '123'])
    for _ in range(2):
        reply = ok(shock.post(BATCH, json=command))
        assert [r['step_token'] for r in reply['skipped']] == ['2']
        assert [r['step_token'] for r in reply['rows'] if r['decision']] == ['1', '3']
    assert count(lab)[0] == 2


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
def test_valid_exposure_or_allocation_preserves_group_confirmation(lab, shock, note):
    _set_fact(lab, 'sample_note', note)
    signed = ok(shock.post(BATCH, json=_batch(shock, [_cell(k) for k in '123'])))
    assert not signed['skipped'] and len(signed['rows']) == 3
    assert all(r['decision'] for r in ok(shock.get(RECOVER))['rows'])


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
    signed = ok(shock.post(BATCH, json=_batch(shock, [_cell(k) for k in '123'])))
    original = {r['step_token']: r['decision'] for r in signed['rows']}
    # Older versions stored the whole group note in each signature.
    with lab['factory']() as db:
        for item in db.query(ResultsWorksheetRevisionModel):
            old = json.loads(item.payload_json)
            old['reviewed_scope']['sample_note'] = note
            item.payload_json = json.dumps(old)
        db.commit()
    _set_fact(lab, 'sample_note', note)
    restored = ok(shock.get(RECOVER))['rows']
    assert {r['step_token']: r['decision'] for r in restored} == {**original, '2': None}
    assert count(lab)[0] == 3


def test_later_sample_note_rechecks_only_step_two_before_word_adoption(lab, shock):
    empty(lab)
    state = begin(shock)
    signed = ok(shock.post(BATCH, json=_batch(shock, [_cell(k) for k in '123'])))
    assert len(signed['rows']) == 3
    _set_fact(lab, 'sample_note', 'Step 2: Actual dwell time: 10 min')
    drafts = ok(shock.get(RECOVER))
    assert sorted(r['step_token'] for r in drafts['rows'] if r['decision']) == ['1', '3']
    ok(action(shock, state, 'create', worksheet_review=drafts['adoption']['worksheet_review']))
    result = ok(shock.get(WORD))['groups'][0]['rows']
    assert [r[-2:] for r in result] == [['No detriment', 'Pass'], ['', ''], ['No detriment', 'Pass']]
    coverage = ok(shock.get(BASE+'/coverage'))['rows']
    assert {r['step_token']: _outcome(r) for r in coverage if r['group_id'] == 'cmg-cmv-1-1'} == {
        '1': 'pass', '2': 'pending', '3': 'pass'}
    assert count(lab)[0] == 3
