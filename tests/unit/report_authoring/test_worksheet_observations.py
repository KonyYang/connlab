"""An observation is not a measurement, a placeholder or its own verdict."""
from types import SimpleNamespace

import pytest

from backend.domain.results_worksheet import ordinary_qualitative, validate_observation


@pytest.mark.parametrize('title', [
    'Visual Inspection', 'Visual Examination', 'Examination', 'Visual', '目视检查',
])
def test_plain_qualitative_titles_use_the_projected_step(title):
    step = SimpleNamespace(test_item=title, description='', requirement='No damage', condition='', method='EIA-364-18')
    assert ordinary_qualitative(step)
    for field, value in [('requirement', 'No damage, R ≤ 10 mΩ'), ('method', 'DWV'),
                         ('condition', '30 N'), ('description', 'LLCR')]:
        assert not ordinary_qualitative(SimpleNamespace(**(vars(step) | {field: value})))


@pytest.mark.parametrize('value', [
    'No detriment', 'No damage', 'No damage observed', 'No visual damage', 'No visible damage or cracks', 'No deformation',
    'No evidence of mechanical damage', '未发现明显损坏', '未见损伤', '无明显异常', '未发生误插',
    'Mis-mating was not possible', 'No wrong mating was possible', '未发现破损', '未观察到任何缺陷', '未观察到损伤',
    '没有发现明显缺陷', '未见明显变形', '无明显的变形', '未观察到任何缺陷或变形',
    'No detrimental', 'Different codes could not be engaged.',
])
def test_common_observations_are_permitted_when_signed(value):
    validate_observation(dict(confirmed_by='Lab A', result=value, observation=value, comment='Pass',
                              outcome='pass'), 'No damage')


@pytest.mark.parametrize('value', [
    'Pass', 'OK', 'Not OK', 'N.A.', '[Pending]', 'T.B.D.', '____', 'No observation recorded',
    'Out of spec', 'Failed', 'Not tested', 'Cracks found', 'No damage, but cracks found',
    'N.G.', 'Damage observed', '待确认', '不符合', '损坏', '不满足要求', '发现裂纹', '误插成功',
    '发现明显缺陷', '发现明显变形', '未观察到缺陷，但发现变形',
    'Mis-mating possible', 'Could mate in the wrong orientation', 'Different codes could be engaged.',
    'LLCR = 0.2 mΩ', 'Mating force 110 N', 'IR ≥ 200 MΩ', '18.3 °C',
])
def test_placeholder_or_adverse_observation_cannot_be_signed_as_pass(value):
    with pytest.raises(ValueError):
        validate_observation(dict(confirmed_by='Lab A', result='No damage', observation=value, comment='Pass',
                                  outcome='pass'), 'No damage')


@pytest.mark.parametrize('value', ['No observation', 'Not inspected', 'No test performed', 'Not checked', '未检查', '未进行测试',
                                   '没有进行测试', '无数据', '没有观察结果'])
@pytest.mark.parametrize('outcome', ['pass', 'fail'])
def test_unperformed_inspection_cannot_support_a_verdict(value, outcome):
    with pytest.raises(ValueError):
        validate_observation(dict(confirmed_by='Operator', observation=value, result='No damage',
                                  comment='', outcome=outcome), 'No damage')


@pytest.mark.parametrize('outcome', ['pending', 'not_applicable'])
def test_unperformed_inspection_can_explain_a_pending_or_excluded_test(outcome):
    validate_observation(dict(confirmed_by='Operator', observation='未检查，客户取消', result='',
                              comment='', outcome=outcome), 'No damage')


@pytest.mark.parametrize('name', ['Inspection', 'Dimensional Examination', 'Examination and IR', 'Examination / DWV'])
def test_examination_does_not_match_other_titles(name):
    step = SimpleNamespace(test_item=name, description='', requirement='No damage', method='', condition='')
    assert not ordinary_qualitative(step)


@pytest.mark.parametrize('value', ['发现破损', '发现明显变形', '发现明显缺陷', 'Cracked housing', 'Different codes could be engaged.'])
def test_explicit_failure_is_recorded(value):
    validate_observation(dict(confirmed_by='Operator', observation=value, result=value, comment='Fail',
                              outcome='fail'), 'No damage')


@pytest.mark.parametrize('value', ['', ' ', '/', 'TBD', 'N/A', 'Not confirmed'])
def test_no_pass_without_a_meaningful_criterion(value):
    with pytest.raises(ValueError):
        validate_observation(dict(confirmed_by='Lab A', result='No damage', observation='No damage',
                                  comment='Pass', outcome='pass'), value)


@pytest.mark.parametrize('criterion,observed', [
    ('Not be engaged with different codes', '不同编码可插合'),
    ('Not be engaged in the wrong way with same code', '同编码反向可以插合'),
    ('Not be engaged with different codes', 'No damage'),
    ('Not be engaged with different codes', 'No engagement in the wrong orientation with the same code'),
    ('Not be engaged with different codes', 'No engagement with different codes but one pair mated'),
    ('Not be engaged in the wrong way with same code', 'No engagement with different codes'),
])
def test_engagement_pass_needs_the_right_observation(criterion, observed):
    with pytest.raises(ValueError):
        validate_observation(dict(confirmed_by='Lab A', result=observed, observation=observed,
                                  comment='Pass', outcome='pass'), criterion)


@pytest.mark.parametrize('value', ['No damage', 'No visible damage', '未见损伤'])
def test_explicit_absence_of_damage_conflicts_with_a_visual_fail(value):
    with pytest.raises(ValueError):
        validate_observation(dict(confirmed_by='Lab A', result=value, observation=value,
                                  comment='Fail', outcome='fail'), 'No damage')


@pytest.mark.parametrize('title,requirement,wording', [
    ('Polarization & Coding', 'Not be engaged with different codes', 'Different codes could not be engaged.'),
    ('Polarisation and Coding', '不同编码不得插合', 'No engagement with different codes'),
    ('Mis mating', 'Not be engaged in the wrong way with same code', 'No reverse engagement.'),
    ('Mis-mating', '同编码反向不可插合', '未发生误插'),
])
def test_condition_can_be_repeated_only_as_the_applicable_load_and_duration(title, requirement, wording):
    step = SimpleNamespace(test_item=title, requirement=requirement, method='IEC 60512-13-5',
                           description='', condition='80 N max, Keep 6 seconds')
    assert ordinary_qualitative(step)
    request = dict(result=wording, comment='Pass', outcome='pass', confirmed_by='Engineer')
    for suffix in ('', ' under 80 N for 6 s'):
        validate_observation(dict(request, observation=wording.rstrip('.') + suffix),
                             requirement, condition=step.condition)
    for suffix in (' at 100 N for 6 s', ' under 80 N for 2 s', ', mating force 60N'):
        with pytest.raises(ValueError):
            validate_observation(dict(request, observation=wording.rstrip('.') + suffix),
                                 requirement, condition=step.condition)
    for change in (dict(requirement=requirement + ' and DWV'), dict(description='IR'),
                   dict(method='LLCR'), dict(condition='withdraw force ≥200N')):
        assert not ordinary_qualitative(SimpleNamespace(**(vars(step) | change)))


@pytest.mark.parametrize('outcome', ['pending', 'not_applicable'])
def test_an_explicit_report_verdict_conflicts_with_an_unresolved_decision(outcome):
    with pytest.raises(ValueError):
        validate_observation(dict(confirmed_by='Lab A', result='', observation='Need a new test',
                                  comment='Pass', outcome=outcome), 'No damage')


@pytest.mark.parametrize('change', [
    dict(observation='不同编码不得插合'), dict(observation='Different codes must not be engaged'),
    dict(comment='未保持6秒'), dict(comment='仅测试部分样品'), dict(comment='Not all samples tested'),
    dict(comment='Pass, held for 2 s only'), dict(comment='Pass, 100 N, 2 seconds'),
    dict(comment='条件未达到'), dict(comment='Only some samples were tested'),
    dict(comment='Pass, force exceeded limit'), dict(comment='Load was not applied'),
    dict(comment='只测了部分样品'), dict(comment='No test data'),
    dict(comment='Required duration was not met'),
])
def test_plan_repetition_or_unmet_test_conditions_cannot_support_pass(change):
    request = dict(result='No engagement with different codes', comment='Pass', observation='不同编码无法插合',
                   confirmed_by='Engineer', outcome='pass')
    with pytest.raises(ValueError):
        validate_observation(request | change, 'Not be engaged with different codes', condition='80N max,Keep 6 second')


@pytest.mark.parametrize('comment', ['通过。', '合格，符合所有要求', 'Pass.', 'Verdict: Passed', '检验通过'])
def test_fail_conflicts_with_a_favorable_comment(comment):
    with pytest.raises(ValueError):
        validate_observation(dict(result='Different codes could be engaged', comment=comment,
                                  observation='不同编码可插合', confirmed_by='Engineer', outcome='fail'),
                             'Not be engaged with different codes')


@pytest.mark.parametrize('comment', ['Pass', '80 N max, Keep 6 second', 'Pass, 80N for 6s'])
def test_negative_finding_with_condition_note_does_not_invert_the_chinese_negation(comment):
    validate_observation(dict(result='No reverse engagement', comment=comment, observation='同编码反向不可误插',
                              confirmed_by='Engineer', outcome='pass'),
                         'Not be engaged in the wrong way with same code', condition='80N max,Keep 6 second')


def test_a_visual_inspection_after_a_defined_load_still_requires_a_visual_finding():
    step = SimpleNamespace(test_item='Visual inspection', description='', requirement='No damage',
                           condition='Apply a force of 80 N for 6 s', method='')
    assert ordinary_qualitative(step)
    step.requirement = 'No damage and force ≥ 80 N'
    assert not ordinary_qualitative(step)


@pytest.mark.parametrize('comment', ['Can be inserted in reverse', 'Reverse insertion possible',
                                     'Only 2 of 3 samples tested', '2/3 samples tested', '仅完成2/3'])
def test_reverse_insertion_or_explicit_incomplete_count_needs_review(comment):
    with pytest.raises(ValueError):
        validate_observation(dict(result='Not be engaged in the wrong way with same code', comment=comment,
                                  observation='No reverse engagement', confirmed_by='Engineer', outcome='pass'),
                             'Not be engaged in the wrong way with same code', condition='80N max,Keep 6 second')


def test_complete_sample_count_with_no_engagement():
    validate_observation(dict(result='No engagement with different codes', comment='3 of 3 samples tested',
                              observation='不同编码无法插合', confirmed_by='Engineer', outcome='pass'),
                         'Not be engaged with different codes', condition='80N max,Keep 6 second')


@pytest.mark.parametrize('comment', [
    '6/7 samples tested', '仅测试部分样品', '80 N for 2 s', '6 / 7 PC tested', '6 of 7 pieces tested',
    'Only 6 out of 7 pcs tested', 'Test not executed', 'Testing was not carried out', 'No test performed',
    'Test not done', 'Did not perform the test', '未执行', '未做该项试验', '仅6件/7件已测试',
    '6/7 samples已测试', '6/7 PCS已测试', '未执行 测试', '已测6/7', '已测 6/7',
    '试验未执行', '未执行该项试验', '尚未执行本项测试', '已测试 6/7 件', '6/7 个样品', '仅完成6/7',
])
def test_incomplete_sample_or_unperformed_test_is_not_pass(comment):
    with pytest.raises(ValueError):
        validate_observation(dict(outcome='pass', observation='不同编码无法插合', result='No engagement with different codes',
                                  comment=comment, confirmed_by='QA'), 'Not be engaged with different codes',
                             condition='80N max, Keep 6 second')


@pytest.mark.parametrize('value', ['7/7 pcs tested', '7 of 7 pieces tested', '全部7件已执行测试', '7/7 samples tested',
                                   '7 out of 7 pcs tested', 'Tested on 6/7/2026', 'Tested 6/7/2026',
                                   '7件/7件已测试', 'See Figure 6/7', 'Pass, 80N for 6s', '7/7 samples已测试',
                                   '7/7 PCS已测试', '已测 7/7', 'See Fig 6/7 schematic'])
def test_coverage_recognizes_complete_counts_and_avoids_unrelated_fractions(value):
    validate_observation(dict(outcome='pass', observation='不同编码无法插合', result='No engagement with different codes',
                              comment=value, confirmed_by='QA'), 'Not be engaged with different codes',
                         condition='80N max, Keep 6 second')


@pytest.mark.parametrize('field', ['comment', 'result'])
@pytest.mark.parametrize('value', ['PASS, 7/7 tested', 'Fail — test repeated', 'Passed. See photo', '不合格，反向插入',
                                   '通过，已测试', 'Decision: Fail', ';Pass.', 'Pass: no damage', 'Pass；见图', 'Fail\nSee Figure 2'])
def test_explicit_current_verdict_with_a_note_conflicts_with_pending(field, value):
    request = dict(outcome='pending', observation='Awaiting a recheck', result='', comment='', confirmed_by='QA')
    with pytest.raises(ValueError):
        validate_observation(request | {field: value}, 'No damage')


@pytest.mark.parametrize('value', ['Previous report: Pass', 'See “Fail, reverse insertion possible”',
                                   '历史报告为通过，本次待核对', 'Pass criteria under review', 'Failure mode under review',
                                   'Pass/fail not determined', 'Pass-fail criteria apply', 'Fail criteria in section 5'])
def test_a_reference_is_not_an_explicit_current_verdict(value):
    validate_observation(dict(outcome='pending', observation='Review in progress', result='', comment=value,
                              confirmed_by='QA'), 'No damage')


@pytest.mark.parametrize('samples,eligible', [
    ('3+3', True), ('6+6', True), ('15+15', True), ('5+5(d)', True), ('5+(5e)', True),
    ('0', False), ('3+0', False), ('Unknown', False), ('3+?', False), ('6/7', False),
])
def test_normal_scope_keeps_combinations_and_requires_clear_sample_coverage(samples, eligible):
    from backend.domain.results_worksheet import inspection_intent, normal_inspection

    step = SimpleNamespace(test_item='Visual', description='Final inspection', requirement='No damage',
                           condition='', method='EIA-364-18')
    row = normal_inspection(step, inspection_intent(step), 0, 2, samples)
    assert row['phase'] == 'Final' and row['samples'] == samples
    assert bool(row.get('normal_result')) == eligible


@pytest.mark.parametrize('field', ['condition', 'description'])
@pytest.mark.parametrize('note', ['未执行试验', '未执行测试', 'not executed', 'Only 6 of 7 pcs tested',
                                  '6/7 pcs tested', 'Fail', 'No observation'])
def test_annotated_exception_in_plan_cannot_receive_normal_suggestion(field, note):
    from backend.domain.results_worksheet import normal_inspection, inspection_intent

    step = SimpleNamespace(test_item='Visual', description='Final visual', requirement='No damage',
                           condition='7/7 samples tested', method='')
    assert normal_inspection(step, inspection_intent(step), 1, 2, '7')['normal_result']
    setattr(step, field, note)
    assert not normal_inspection(step, inspection_intent(step), 1, 2, '7').get('normal_result')


@pytest.mark.parametrize('note,blocked', [
    ('Previous report: “Not tested”. Current test: 7/7 pcs tested', False),
    ('历史报告：“未测”，本次已测7/7件', False),
    ('Previous report: “7/7 pcs tested”. Current test: Not tested', True),
    ('历史报告：“未测”，本次6/7 pcs tested', True),
    ('Previous report: Pass. Test not performed', True),
    ('“Not tested”', True),
    ('待测', True), ('条件不满足', True),
    ('Previous report: “Pass”. 7/7 pcs tested', False),
    ('7/7 pcs tested. See Figure 6/7', False),
])
def test_current_execution_check_respects_attributed_quotes_and_checks_remaining_text(note, blocked):
    from backend.domain.results_worksheet import inspection_intent, normal_inspection

    step = SimpleNamespace(test_item='Visual', description='Final visual', requirement='No damage',
                           condition='Final inspection', method='EIA-364-18')
    row = normal_inspection(step, inspection_intent(step), 0, 1, '7', sample_note=note)
    assert row['sample_note'] == note
    assert bool(row.get('execution_issue')) == blocked
    if note.startswith('Previous report: “Pass”'):
        assert row.get('normal_result') == 'No damage'
    request = dict(outcome='pass', result='No damage', observation='未观察到损伤', comment='Pass', confirmed_by='QA')
    if blocked:
        with pytest.raises(ValueError, match='Sample note'):
            validate_observation(request, step.requirement, sample_note=note)
    else:
        validate_observation(request, step.requirement, sample_note=note)


@pytest.mark.parametrize('condition', ['Keep 6 seconds', '保持6秒', '80 N for 6 s'])
def test_visual_timing_comment_cannot_contradict_explicit_duration(condition):
    request = dict(confirmed_by='QA', observation='No damage', result='No damage',
                   outcome='pass', comment='Pass, inspected for 2 s')
    with pytest.raises(ValueError, match='hold time'):
        validate_observation(request, 'No damage', condition=condition)


@pytest.mark.parametrize('condition,note', [
    ('Keep 6 seconds', '6 s'), ('Keep 6 seconds', 'inspected for 6 s'),
    ('保持6秒', '保持6秒'), ('Hold 6.0 sec', '6 seconds'),
    ('Keep 1 minute', '60 s'),
])
@pytest.mark.parametrize('outcome,observation', [('pass', 'No damage'), ('fail', 'Cracked housing')])
def test_visual_duration_matches_the_entire_timing_note(condition, note, outcome, observation):
    request = dict(confirmed_by='QA', outcome=outcome, observation=observation,
                   result=observation, comment=f'{outcome.title()}，{note}')
    validate_observation(request, 'Housing shall remain intact', condition=condition)


@pytest.mark.parametrize('condition,note', [
    ('保持6秒', '保持2秒'), ('Keep 6 seconds', '6 min'), ('Keep 6 seconds', '0.6 s'),
    ('Keep 6 seconds', '2 s, inspected for 6 s'), ('Keep 6 seconds', '80 N for 6 s'),
    ('80 N max, Keep 6 seconds', '6 s'), ('80 N max, Keep 6 seconds', '100 N for 6 s'),
    ('80 N max, Keep 6 seconds', '80 N for 2 s'),
])
def test_visual_duration_never_accepts_a_partial_or_mismatched_condition(condition, note):
    request = dict(confirmed_by='QA', observation='Cracked housing', result='Cracked housing',
                   outcome='fail', comment='Fail, ' + note)
    with pytest.raises(ValueError):
        validate_observation(request, 'Housing shall remain intact', condition=condition)


def test_equal_visual_duration_does_not_resolve_a_conflicting_observation_or_execution_gap():
    request = dict(confirmed_by='QA', observation='No damage', result='No damage',
                   outcome='pass', comment='Pass, 6 s')
    for note in ('未测', '6/7 pcs tested'):
        with pytest.raises(ValueError, match='Sample note'):
            validate_observation(request, 'Housing shall remain intact', condition='Keep 6 seconds', sample_note=note)
    with pytest.raises(ValueError, match='cannot support Fail'):
        validate_observation(dict(request, outcome='fail', comment='Fail, 6 s'),
                             'Housing shall remain intact', condition='Keep 6 seconds')


@pytest.mark.parametrize('outcome,observation', [('pass', 'No damage'), ('fail', 'Cracked housing')])
def test_visual_duration_does_not_consume_a_decimal_point_after_the_verdict(outcome, observation):
    request = dict(confirmed_by='QA', outcome=outcome, observation=observation, result=observation)
    for suffix in ('. 6 s', ', 6.0 s'):
        validate_observation(dict(request, comment=outcome.title() + suffix),
                             'Housing shall remain intact', condition='Keep 6 seconds')
    with pytest.raises(ValueError, match='hold time'):
        validate_observation(dict(request, comment=outcome.title() + ' .6 s'),
                             'Housing shall remain intact', condition='Keep 6 seconds')


@pytest.mark.parametrize('field', ['observation', 'result', 'comment'])
@pytest.mark.parametrize('phrase,valid', [
    ('1,100 cycles', False), ('1,030 minutes dwell time', False),
    ('10ms dwell time', False), ('10 milliseconds dwell time', False),
    ('10毫秒驻留时间', False), ('10 min驻留', False), ('驻留时间10秒', False), ('10 cycles后', False),
    ('All 100 cycles completed', True), ('Test completed after 100 cycles', True),
    ('测试完成100次循环', True), ('30 min驻留', True),
    ('30 minutes dwell time, 10 cycles', False), ('> 100 cycles', False),
    ('Previous report: “10 min dwell time”. Test not skipped', True),
    ('Test was not skipped. Test on hold', False),
    ('Step 2 skipped', False), ('Step 2(a) was skipped', False),
    ('No skipped tests', True), ('No skipped steps', True),
    ('本次未做：试验室', False), ('本次未做（原因待核）', False),
])
def test_explicit_exposure_clauses_are_checked_in_every_result_field(field, phrase, valid):
    request = dict(outcome='pass', confirmed_by='QA', observation='No damage', result='No damage', comment='Pass')
    request[field] += '. ' + phrase

    def check():
        validate_observation(request, 'No damage', condition='-40℃~125℃, 30minutes/dwell time, 100cycles',
                             environment=True)
    if valid:
        check()
    else:
        with pytest.raises(ValueError):
            check()


def test_exposure_and_verdict_alone_are_not_an_observation():
    request = dict(outcome='pass', confirmed_by='QA', observation='Pass, 100 cycles',
                   result='No damage', comment='Pass')
    with pytest.raises(ValueError):
        validate_observation(request, 'No damage', condition='100 cycles', environment=True)
