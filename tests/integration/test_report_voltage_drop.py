"""Check the measured voltage independently of the profile in the same qualification report."""
from io import BytesIO
from uuid import uuid4

from openpyxl import Workbook, load_workbook
import pytest

from backend.api.dependencies import _cr_record_results_reader
from backend.api.routes_local_identity import get_profile_service
from tests.integration.test_current_matrix_sequence import SAVE, _current, chapter, request, submit
from tests.integration.test_measurement_api import BASE, choice
from tests.integration.test_measurement_resistance import _bytes, readings
from tests.integration.test_report_execution_details import (
    DETAILS, DRAFTS, case, editor, eight, enter, mark, ok, preview, read, render, save, seven, tables, target, workspace,
)
from tests.integration.test_report_plan_steps import apply, insert, publish


def measured_book(group, *, voltage=13.8, current=75, label='Measured Current', unit='mV'):
    book = Workbook()
    sheet = book.active
    sheet.title = 'CR'
    sheet['C2'], sheet['D2'] = f'{label} Unit:A', current
    sheet['C4'] = f'Group {group} Unit:{unit}'
    sheet.append([None, None, 'Position', '1#', '2#', '3#'])
    sheet.append([None, None, '1', 0.0131 if unit == 'V' else 13.1, 0.0136 if unit == 'V' else 13.6, voltage])
    return (f'cr-group-{group}.xlsx', _bytes(book))


def measured_llcr():
    book = load_workbook(BytesIO(readings(initial=0.172)))
    book['Summary']['A3'], book['Summary']['A4'], book['Summary']['B4'] = 'Group 7', 'Group 8', 'Initial LLCR'
    sheet = book['P']
    sheet.title = 'CR'
    sheet['A10'], sheet['A11'], sheet['B11'], sheet['E11'] = 'Group 7', 'Group 8', 'Initial LLCR', 0.172
    return ('llcr.xlsx', _bytes(book))


def configure(case):
    client = case['client']
    get_profile_service(case['settings']).save('Test Operator')
    points = {'categories': [{'prefix': 'CR', 'point_expression': '1', 'cr_selected': True}]}
    publish(client, lambda data: data.update(point_profile=points))
    enter(client)
    return read(client)


def check(client, plan, *workbooks):
    def command(view, rows, selected=()):
        return dict(matrix_id=plan['matrix_id'], token=view['token'], request_id=str(uuid4()),
                    rows=rows, selected=list(selected), leader=view['leader'])

    first = ok(client.post(BASE + '/sources', data={'matrix_id': plan['matrix_id'], 'request_id': str(uuid4())},
                           files=[('files', item) for item in workbooks]))
    edits = [choice(row, verify_scope=True) for row in first['rows']]
    checked = ok(client.post(BASE + '/preview', json=command(first, edits)))
    return checked['rows'], command(checked, edits, [r['id'] for r in edits])


@pytest.mark.parametrize('insert_first', [False, True])
def test_confirm_records_after_renumbering_and_protect_the_signed_coordinates(case, render, insert_first):
    client = case['client']
    plan = configure(case)
    for group, details in enumerate((seven(), eight())):
        ok(client.post(DETAILS, json=save(plan, details, group=group)))
    plan = read(client)
    if insert_first:
        plan = ok(apply(client, plan, **insert(plan)))
    offset = int(insert_first)
    rows, sign = check(client, plan, measured_llcr(), measured_book(7), measured_book(8, voltage=0.0138, unit='V'))
    assert len(rows) == 4 and all(r['status'] == 'ready' for r in rows), [r['issues'] for r in rows]
    for group, position in (('7', str(4 + offset)), ('8', '4')):
        llcr, = [r for r in rows if (r['group'], r['step_token']) == (group, '2')]
        voltage, = [r for r in rows if (r['group'], r['step_token']) == (group, position)]
        assert '0.172mΩ' in llcr['preview']
        assert voltage['preview'] == '≤13.8mV @75A'
        assert voltage['statistics'][0]['unit'] == 'mV'
    assert ok(client.post(BASE + '/confirm', json=sign))['saved'] == 4
    with case['factory']() as db:
        records = _cr_record_results_reader(db, case['settings'])('P1', plan['matrix_id'])
    assert len(records.steps) == 2
    for step in records.steps:
        assert step.status == 'pass' and step.current
        assert all(r.criterion == 'Voltage drop <= 15 mV' and r.outcome == 'pass' for r in step.current.readings)
    revision = 0
    for group in (0, 1):
        numbers = (1, 2, 3, 5, 6) if insert_first and not group else (1, 2, 4, 5)
        for number in numbers:
            mark(client, revision, target(plan, number, group))
            revision += 1
    overview = ok(client.get('/api/projects/P1/group-completion'))['groups']
    assert all(g['completed'] and not g['passed'] for g in overview)
    assert [g['summary']['finished'] for g in overview] == [5 + offset, 5]
    assert not ok(preview(case))['working_copy']
    first, second = tables(render.docs[-1])
    assert first[4 + offset][4:] == ['Details see Table 2', 'Ref.']
    assert first[5 + offset][4:] == second[7][4:] == ['≤13.8mV @75A', 'Pass']
    state = enter(client)
    _, results = chapter(client, state, 6)
    note = dict(kind='notes', request=dict(
        chapter_id=results['id'], expected_revision=state['revision'], group_id=results['result_photos'][0]['group_id'],
        matrix_id=plan['matrix_id'], notes=[dict(id='local-0', text='* MFG was performed externally.')]))
    saved = ok(client.post(SAVE, json=submit(request(case, 'save', matrix_id=plan['matrix_id'], chapters=[note],
                                                   worksheet_versions=_current(case)['worksheet_versions']))))
    assert not saved['plan']['targets'] and not saved['plan']['excluded']
    assert not ok(preview(case))['working_copy']
    assert tables(render.docs[-1]) == [first, second]
    plan = read(client)
    adoption = ok(client.get(DRAFTS, params={'matrix_id': plan['matrix_id']}))['adoption']
    assert not adoption['can_save'] and 'execution details' in adoption['write_blocker']
    legacy = client.post(DRAFTS.removesuffix('/drafts') + '/apply', json=dict(
        matrix_id=plan['matrix_id'], request_id=str(uuid4()), token=adoption['token']))
    assert legacy.status_code == 409 and 'execution details' in legacy.text
    changed = apply(client, plan, action='edit', step_ids=[plan['groups'][0]['steps'][1]['step_id']],
                    condition='10mV max,100mA max')
    assert changed.status_code == 409 and read(client) == plan
    refused = apply(client, plan, **insert(plan))
    assert refused.status_code == 409 and f'Group 7 · Step {4 + offset}' in refused.text
    assert 'measurement' in refused.text and read(client) == plan
    assert not ok(preview(case))['working_copy']
    assert tables(render.docs[-1]) == [first, second]


@pytest.mark.parametrize('inputs,status', [
    ({'voltage': 15}, 'ready'), ({'voltage': 15.0001}, 'fail'),
    ({'current': 80}, 'review'), ({'label': 'Nominal Current'}, 'review'),
])
def test_cr_voltage_requires_actual_current_and_compares_unrounded_readings(case, inputs, status):
    plan = configure(case)
    rows, _ = check(case['client'], plan, measured_book(7, **inputs))
    row, = rows
    assert row['status'] == status, row['issues']
    if status == 'fail':
        assert '15.0001 mV' in row['limit_warning'] and '15 mV' in row['limit_warning']
