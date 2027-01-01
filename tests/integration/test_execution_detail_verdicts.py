"""Recheck composite test verdicts at the editor, progress and Word boundaries."""
import json
from uuid import uuid4

import pytest
from sqlalchemy import select

from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel as Worksheet
from tests.integration.test_current_matrix_workspace import _current, action
from tests.integration.test_done_progress import watermark
from tests.integration.test_report_execution_details import (
    DETAILS, case, drafts, editor, eight, enter, mark, ok, preview, progress, read, render,
    save, seven, tables, target, workspace,
)
from tests.integration.test_report_voltage_drop import BASE, check, configure, measured_book, measured_llcr

OVER_LIMIT = '35°C @75A. Table 6'
INITIAL = 'Steady State Current (Initial)'
AFTER = 'Steady State Current (After cycling)'


def assert_review(parent):
    row = parent['execution_details'][2]
    assert row['outcome'] == 'review' and row['issue']
    assert not parent['done'] and parent['detail_summary']['review'] == 1
    assert parent['detail_summary']['finished'] == len(parent['execution_details']) - 1


@pytest.mark.parametrize('name,requirement', [
    (INITIAL, 'T-Rise ≤30°C'),
    (AFTER, 'T-Rise ≤30°C'),
    ('Current Cycling (160 cycles)', 'T-Rise ≤30°C'),
    ('Steady State Current', 'T-Rise ≤30°C max'),
    ('Steady State Current', 'T-Rise ≤30°C or per agreement'),
])
def test_temperature_stage_cannot_bypass_limit_with_manual_pass(case, name, requirement):
    client, rows = case['client'], eight()
    rows[2].update(test=name, requirement=requirement, result=OVER_LIMIT)
    assert_review(ok(client.post(DETAILS, json=save(read(client), rows, group=1))))


def test_table_six_stages_keep_independent_verdicts_and_waivers(case, render):
    client, rows = case['client'], eight()
    plan = read(client)
    rows[2].update(test=INITIAL, result=OVER_LIMIT, comment='Fail')
    rows[4].update(test=AFTER, requirement='T-Rise ≤30°C max', result='30°C @75A. Table 6')
    saved = ok(client.post(DETAILS, json=save(plan, rows, group=1)))
    assert saved['done'] and saved['detail_summary']['failed'] == 1
    assert [saved['execution_details'][i]['outcome'] for i in (2, 4)] == ['fail', 'pass']
    rows[2].update(comment='Pass', customer_exemption='Customer W-5')
    ok(client.post(DETAILS, json=save(plan, rows, 1, group=1)))
    reopened, = drafts(client, plan)
    assert reopened['done'] and reopened['execution_details'][2]['customer_exemption'] == 'Customer W-5'
    ok(preview(case))
    word = tables(render.docs[-1])[1]
    assert word[4][4:] == [OVER_LIMIT, 'Pass']
    assert word[6][4:] == [rows[4]['result'], 'Pass']
    rows[2]['result'] = '36°C @75A. Table 6'
    changed = ok(client.post(DETAILS, json=save(plan, rows, 2, group=1)))
    assert_review(changed)
    assert not changed['execution_details'][2].get('customer_exemption')


@pytest.mark.parametrize('requirement,reference', [
    ('Record curve only', 'Ref.'),
    ('Record data', 'Refer'),
    ('Plot the voltage trace for information', 'Ref.'),
])
def test_profile_with_only_a_table_reference_is_never_a_pass(case, requirement, reference):
    client, rows = case['client'], seven()
    plan = read(client)
    rows[2].update(requirement=requirement, comment='Pass')
    assert_review(ok(client.post(DETAILS, json=save(plan, rows))))
    rows[2]['comment'] = reference
    saved = ok(client.post(DETAILS, json=save(plan, rows, 1)))
    assert saved['done'] and saved['detail_summary']['references'] == 1
    parent = progress(client)['steps'][2]
    assert parent['finished'] and parent['outcome'] == 'refer' and not parent['verified_pass']


def test_customer_exemption_cannot_authorize_another_load(workspace):
    client = workspace['client']
    enter(client)
    plan, rows = read(client), seven()
    assert plan['groups'][0]['steps'][2]['condition'] == '450 A'
    rows[1].update(result='35°C @75A', customer_exemption='Waive the rise limit')
    saved = ok(client.post(DETAILS, json=save(plan, rows)))
    item = saved['execution_details'][1]
    assert not saved['done'] and '450' in item['issue'] and not item.get('customer_exemption')


@pytest.mark.parametrize('observation,reading', [
    ('Housing cracked', OVER_LIMIT), ('1 sample cracked', '35'), ('1 of 3 housings cracked', '35. Table 6'),
])
def test_visual_cycle_checks_keep_observed_failures_and_reject_temperature_readings(case, render, observation, reading):
    client, rows = case['client'], eight()
    plan = read(client)
    rows[2].update(test=INITIAL, requirement='No visible damage', result='No visible damage')
    rows[3].update(test='Current Cycling (160 cycles)', requirement='No detrimental condition',
                   result=observation, comment='Fail')
    rows[4].update(test=AFTER, requirement='No visible damage', result=reading)
    saved = ok(client.post(DETAILS, json=save(plan, rows, group=1)))
    assert [row['outcome'] for row in saved['execution_details'][2:]] == ['pass', 'fail', 'review']
    assert saved['detail_summary']['failed'] == 1 and not saved['done']
    ok(preview(case))
    word = tables(render.docs[-1])[1]
    assert word[4][4:] == ['No visible damage', 'Pass']
    assert word[5][4:] == [observation, 'Fail'] and word[6][4:] == ['', '']


def test_inherited_load_and_reference_only_text_are_checked_without_changing_inputs(case):
    client, rows = case['client'], seven()
    rows[0].update(result='Details see Table 1', comment='Acceptable')
    rows[1].update(condition='', result='13°C @80A')
    rows[2].update(test='Voltage Drop Profiling (Initial)', result='Curve recorded', comment='Pass',
                   requirement='For information only')
    saved = ok(client.post(DETAILS, json=save(read(client), rows)))
    assert saved['detail_summary']['review'] == 3
    assert saved['execution_details'][1]['condition'] == ''


def test_compact_table_number_preserves_the_reading_and_load_in_group_seven(case, render):
    client, rows = case['client'], seven()
    plan = read(client)
    rows[1].update(requirement='T-Rise ≤30℃', result='T-Rise ≤12.6℃@75A\nDetails see table1')
    assert ok(client.post(DETAILS, json=save(plan, rows)))['done']
    ok(preview(case))
    assert tables(render.docs[-1])[0][3][4:] == [rows[1]['result'], 'Pass']
    for version, reading in enumerate(('35℃@75A', '12.6℃@80A'), 1):
        rows[1]['result'] = f'T-Rise ≤{reading}\nDetails see table1'
        saved = ok(client.post(DETAILS, json=save(plan, rows, version)))
        assert not saved['done'] and saved['execution_details'][1]['outcome'] == 'review'


def test_multiple_references_alone_cannot_replace_a_finding(case, render):
    client, original = case['client'], seven()[0]
    citations = (
        'Tables 1 and 2', 'Table 1, Table 2', 'Fig. 19 and Fig. 20', 'Details see Fig.19&20', '详见表 2、表 3',
        'Table 1\nTable 2', 'Fig. 19\nFig. 20', '表1和表2', 'See Tables 1, 2, and 3',
    )
    rows = [dict(original, detail_id=str(uuid4()), result=text, comment='Pass') for text in citations]
    rows[1]['comment'] = 'Acceptable'
    rows.append(original)
    saved = ok(client.post(DETAILS, json=save(read(client), rows)))
    assert saved['detail_summary']['review'] == len(citations) and not saved['done']
    assert not progress(client)['steps'][2]['finished']
    ok(preview(case))
    word = tables(render.docs[-1])[0][2:-2]
    assert all(row[4:] == ['', ''] for row in word[:-1])
    assert word[-1][4:] == [original['result'], 'Acceptable']


def seed_legacy_pass(case, request):
    """Simulate the old writer's cached Pass and completed parent in the isolated fixture."""
    ok(case['client'].post(DETAILS, json=request))
    with case['factory'].begin() as db:
        record = db.scalar(select(Worksheet).where(Worksheet.request_id == request['request_id']))
        data = json.loads(record.payload_json)
        children = data['execution_details']
        children[2].update(outcome='pass', done=True, auto_comment=True)
        children[2].pop('issue', None)
        references = sum(row['outcome'] == 'refer' for row in children)
        data['detail_summary'].update(review=0, finished=len(children), passed=len(children) - references)
        data['done'] = True
        record.payload_json = json.dumps(data, ensure_ascii=False)


def test_legacy_passes_are_rechecked_for_progress_preview_and_generated_word(case, render):
    client, first, second = case['client'], seven(), eight()
    plan = configure(case)
    first[2].update(requirement='Record curve only', comment='Pass')
    second[2].update(test=INITIAL, result=OVER_LIMIT)
    for group, rows in enumerate((first, second)):
        request = save(plan, rows, group=group)
        seed_legacy_pass(case, request)
        assert_review(ok(client.post(DETAILS, json=request)))
    project = next(p for p in ok(client.get('/api/projects/registry')) if p['project_id'] == 'P1')
    assert project['test_progress']['finished'] == 0

    # All other steps are complete, including the separately confirmed voltage measurement.
    _, sign = check(client, plan, measured_llcr(), measured_book(7), measured_book(8, voltage=.0138, unit='V'))
    assert ok(client.post(BASE + '/confirm', json=sign))['saved'] == 4
    for group in (0, 1):
        for index, number in enumerate((1, 2, 4, 5)):
            mark(client, 4 * group + index, target(plan, number, group))

    state = enter(client)
    groups = ok(client.get('/api/projects/P1/group-completion'))['groups']
    for group in groups:
        parent = group['steps'][2]
        assert parent['outcome'] == 'review' and not parent['finished'] and not parent['effective_tested']
    assert [group['summary']['finished'] for group in groups] == [4, 4]
    reopened = {row['group_id']: row for row in drafts(client, plan) if row.get('execution_details')}
    for group, source in zip(plan['groups'], (first, second), strict=True):
        row = reopened[group['id']]
        assert_review(row)
        assert row['execution_details'][2]['result'] == source[2]['result']
        assert row['execution_details'][2]['comment'] == 'Pass' and row['version'] == 1

    assert ok(preview(case))['working_copy']
    fields = _current(case)
    inspected = ok(action(client, 'inspect-output', state, **fields))
    ok(action(client, 'generate', state, target_review=inspected['target_review'], request_id=str(uuid4()), **fields))
    path = case['folder'] / inspected['file_name']
    output = path.read_bytes()
    for document in (render.docs[-1], output):
        assert watermark(document)
        g7, g8 = tables(document)
        assert g7[4][0] == g8[4][0] == '3-3'
        assert g7[4][4:] == g8[4][4:] == ['', '']
        assert g7[5][4:] == ['≤13.8mV @75A', 'Pass']
        assert g8[6][4:] == [second[4]['result'], 'Pass']
    first[2]['comment'] = 'Ref.'
    second[2]['comment'] = 'Fail'
    for group, rows in enumerate((first, second)):
        assert ok(client.post(DETAILS, json=save(plan, rows, 1, group=group)))['done']
    assert not ok(preview(case))['working_copy']
    g7, g8 = tables(render.docs[-1])
    assert g7[4][4:] == ['Details see Table 2', 'Ref.'] and g8[4][4:] == [OVER_LIMIT, 'Fail']
    assert path.read_bytes() == output
