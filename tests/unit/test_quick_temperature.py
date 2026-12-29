"""A typed temperature never replaces the retained readings."""
from types import SimpleNamespace

import pytest

from backend.application.report_authoring.quick_temperature import validate_temperature


def check(*, result='21.5 °C', peak=41.5, samples=3, condition='450A', method='EIA-364-70D',
          current=450, comment='Pass', copies=1, outcome='pass'):
    target = dict(group_id='g', row_id='r', step_token='2')
    source = dict(selection=dict(sample_count=samples, temperature_columns=[3,4,5],
                                 thermocouples_per_sample=1, ambient_column=1, current_column=2,
                                 start_row=2, end_row=3), sample_ids=['a','b','c'][:samples],
                  unit='°C', quantity='measured_temperature_rise',
                  raw_rows=[dict(source_row=i,values=[20,current,37,38,peak]) for i in (2,3)],
                  analysis=dict(thermocouples_per_sample=1, points=[dict(source_row=3,current=current,
                                rises=[17,18,peak-20],sample_maxima=[17,18,peak-20],maximum=peak-20)]))
    retained = dict(kind='temperature',matrix_id='m',target=target,result_id='result',source_id='csv',
                    source_sha256='a'*64, data=source,outcome=outcome,confirmed_by='Engineer')
    state = SimpleNamespace(project_id='p',results=[retained]*copies,mappings=[],
                            sources=[SimpleNamespace(source_id='csv', file_name='Measured.csv')])
    author = SimpleNamespace(repository=SimpleNamespace(get=lambda p: state),
        project_context=lambda p, **kw:dict(matrix_id='m',steps=[target]),
        _confirmed_result=lambda *args, retired: retained)
    return validate_temperature(SimpleNamespace(authoring=author),dict(matrix_id='m',project_id='p'),
        dict(id='g'),dict(test='T-rise',method=method,condition=condition,samples='3',
        requirement='＜30°C',token='2',row_id='r'),dict(**target,result=result,comment=comment))


def test_confirm_temperature_against_all_three_samples():
    assert check()['result_id']=='result'


@pytest.mark.parametrize('changes', [
    dict(result='21.5'), dict(result='21.4 °C'), dict(peak=50,result='30.0 °C'),
    dict(samples=1), dict(method='EIA-364-70B'), dict(condition='450A / 500A'),
    dict(current=449),dict(comment='Fail'),dict(copies=0),dict(copies=2),dict(outcome='pending'),
])
def test_cannot_confirm_by_typing_or_selecting_a_favourable_value(changes):
    with pytest.raises(ValueError):
        check(**changes)
