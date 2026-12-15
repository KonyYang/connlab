"""An observation is not a measurement, a placeholder or its own verdict."""
from types import SimpleNamespace

import pytest

from backend.domain.results_worksheet import ordinary_qualitative, validate_observation


@pytest.mark.parametrize('title', [
    'Visual Inspection', 'Visual Examination', 'Examination', 'Visual', 'Mis-mating', 'Mis mating',
    'Polarisation and Coding', 'Polarization & Coding', '目视检查',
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
