"""Report-initiated plan edits run through real Matrix publication and worksheet reads."""
from io import BytesIO

from docx import Document
import pytest

from tests.integration.test_current_matrix_workspace import (
    DRAFTS, TESTED, _current, action, command, edit, editor, enter, ok, publish, render,
    snapshot, workspace,
)
from tests.integration.test_current_matrix_steps import EDITOR
from tests.integration.test_current_matrix_sequence import preview
from tests.integration.test_current_summary_workspace import summaries, rows

PLAN = EDITOR + '/report-steps'
VISUAL = 'Visual Examination'
RISE = 'Temperature rise (Post MFG)'
VOLTAGE = 'Contact Resistance (Voltage Drop)'
CYCLE = 'Temperature rise (Via current cycling)'


def qualification(data):
    """Only synthetic values, within the test database and generated blank template."""
    group = data['groups'][0]
    group.update(group_label='7', sample_quantity_expression='3')
    data['groups'].append(dict(group, group_label='8', group_order=2, group_key='g8', draft_group_id='group8'))
    values = [
        (VISUAL, 'EIA-364-18B', '10x min magnification', 'No detrimental condition', '1,5', '1,5'),
        ('LLCR', 'EIA-364-23D', '20mV max,100mA max', 'Initial ≤0.25mΩ', '2', '2'),
        (RISE, 'EIA-364-70D', 'After MFG 96h, Method 2, 75A', 'T-Rise ≤30°C', '3', ''),
        (CYCLE, 'EIA-364-70D', 'Current cycling, Method 2, 75A', 'T-Rise ≤30°C', '', '3'),
        (VOLTAGE, 'EIA-364-06D', '75ADC', 'Voltage Drop ≤15mV', '4', '4'),
    ]
    sample = data['rows'][0]
    data['rows'], data['cells'] = [], []
    for number, (test, method, condition, requirement, *steps) in enumerate(values, 1):
        rid = f'case-row-{number}'
        data['rows'].append(dict(sample, draft_row_id=rid, row_order=number, test_item=test,
                                 method=method, condition=condition, requirement=requirement))
        for g, value in zip(data['groups'], steps):
            if value:
                data['cells'].append(dict(draft_row_id=rid, draft_group_id=g['draft_group_id'], cell_value=value))


@pytest.fixture
def case(workspace):
    client = workspace['client']
    publish(client, qualification)
    enter(client)
    return workspace


def read(client):
    return ok(client.get(PLAN))


def apply(client, plan, **change):
    version = {k: plan[k] for k in ('matrix_id', 'revision', 'report_revision', 'report_output_id')}
    return client.post(PLAN, json=dict(**version, **change))


def target(plan, number, group=0):
    g = plan['groups'][group]
    step = g['steps'][number - 1]
    return dict(matrix_id=plan['matrix_id'], group_id=g['id'], row_id=step['row_id'], step_token=step['token'])


def insert(plan, **fields):
    return dict(action='insert', group_id=plan['groups'][0]['id'], position=3,
                test=VISUAL, **fields)


def test_numeric_footnote_is_not_a_step_or_detail_number(workspace, render):
    from tests.integration.test_report_execution_details import DETAILS, save, seven, tables

    def with_notes(data):
        qualification(data)
        for cell in data['cells']:
            if cell['draft_group_id'] != 'group8' and cell['cell_value'] in ('3', '4'):
                cell['cell_value'] += '(1)'

    client = workspace['client']
    publish(client, with_notes)
    enter(client)
    plan = read(client)
    original = plan['groups'][0]['steps'][2]
    ok(client.post(DETAILS, json=save(plan, seven())))
    added = ok(apply(client, plan, **insert(plan)))

    def check(expected, number):
        reopened = read(client)
        step = reopened['groups'][0]['steps'][number - 1]
        assert step['step_id'] == original['step_id'] and step['scope_id'] == original['scope_id']
        sheet = ok(client.get(DRAFTS.removesuffix('/drafts')))['groups'][0]['rows']
        assert sheet[number - 1]['token'] == step['token'] == f'{number}(1)'
        assert sheet[number - 1]['display_number'] == str(number)
        assert step['generated_note'] == '(1)'
        ok(preview(workspace))
        first, second = tables(render.docs[-1])
        assert [row[0] for row in first] == expected.split()
        assert [row[0] for row in second] == list('12345')
        assert first[number][4:] == ['≤12.6°C @75A', 'Pass']
        assert first[-2][3] == VOLTAGE + ' (1)'

    check('1 2 3 4-1 4-2 4-3 5 6', 4)
    ok(apply(client, added, action='remove', step_ids=[added['groups'][0]['steps'][2]['step_id']]))
    check('1 2 3-1 3-2 3-3 4 5', 3)
    restored = read(client)
    fourth = restored['groups'][0]['steps'][3]
    changed = ok(apply(client, restored, action='edit', step_ids=[fourth['step_id']],
                       description='Manual description (1)'))
    manual = changed['groups'][0]['steps'][3]
    assert manual['description'] == 'Manual description (1)' and 'generated_note' not in manual


def test_insert_preserves_original_source_fee_and_two_groups_on_repeated_row(case):
    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
    from tests.integration.test_current_matrix_links import _check_current_charge
    from tests.integration.test_current_step_portability import _map_source, _confirm_operator_fee, png

    client, factory = case['client'], case['factory']
    plan = read(client)
    photos = [target(plan, 5), target(plan, 5, 1)]
    revision = enter(client)['revision']
    for index, step in enumerate(photos):
        revision = _map_source(client, revision, 'photo', f'end{index}.png', png(['blue', 'green'][index]),
                               step, f'End {index}')
    _map_source(client, revision, 'temperature', 'rise.csv', b'Sample,Rise\nSN2,12.6\n', target(plan, 3), '12.6')
    _confirm_operator_fee(client, factory, photos[0])
    with factory() as db:
        before = ReportAuthoringRepository(db).get('P1')
    assert apply(client, plan, **insert(plan)).status_code == 409
    plan = read(client)
    after = ok(apply(client, plan, **insert(plan)))
    assert after['report_revision'] == before.revision + 1 == read(client)['report_revision']
    assert after['report_output_id'] == plan['report_output_id']
    _check_current_charge(client, target(after, 6))
    with factory() as db:
        report = ReportAuthoringRepository(db).get('P1')
        assert report.sources == before.sources
        for original, moved, step in zip(before.mappings, report.mappings,
                                         [target(after, 6), target(after, 5, 1), target(after, 4)], strict=True):
            assert (moved.source_id, moved.value, moved.confirmed_at) == (
                original.source_id, original.value, original.confirmed_at)
            assert (moved.group_id, moved.row_id, moved.step_token) == (
                step['group_id'], step['row_id'], step['step_token'])


def test_insert_keeps_repeated_step_results_and_refreshes_all_tables(case, render):
    client = case['client']
    plan = read(client)
    g7, g8 = plan['groups']
    assert len(g7['steps']) == len(g8['steps']) == 5
    for i in (1, 5):
        ok(client.post(DRAFTS, json=edit(**target(plan, i), current_execution=True,
                                        result=f'Original {i}', comment='Acceptable', observation='')))
    change = insert(plan)
    new = ok(apply(client, plan, **change))
    group = new['groups'][0]
    original = g7['steps']
    assert new['matrix_id'] == plan['matrix_id'] and new['revision'] == 1 + plan['revision']
    assert new['target'] == {k: v for k, v in target(new, 3).items() if k != 'matrix_id'}
    assert [s['test'] for s in group['steps']] == [VISUAL, 'LLCR', VISUAL, RISE, VOLTAGE, VISUAL]
    old_ids = [s['step_id'] for s in original]
    ids = [s['step_id'] for s in group['steps']]
    assert ids[:2] + ids[3:] == old_ids and ids[2] not in old_ids
    assert [s['step_id'] for s in new['groups'][1]['steps']] == [s['step_id'] for s in g8['steps']]
    assert apply(client, plan, **change).status_code == 409
    assert not ok(client.get(EDITOR))['editor_draft_id']
    drafts = ok(client.get(DRAFTS, params={'matrix_id': plan['matrix_id']}))['rows']
    assert {d['step_token']: d['result'] for d in drafts} == {'1': 'Original 1', '6': 'Original 5'}
    _, sequence, methods = summaries(client, enter(client))
    assert next(r[1:] for r in rows(sequence) if r[0] == VISUAL) == ['1,3,6', '1,5']
    assert sum(r[0] == VISUAL for r in rows(methods)) == 1
    ok(preview(case))
    doc = Document(BytesIO(render.docs[-1]))
    assert any(t.cell(1, 0).text == '1' and len(t.rows) == 7 for t in doc.tables)
    assert not list(case['folder'].iterdir())


def test_chapter_six_matches_the_plan_after_inserting_and_removing_a_repeat(case, monkeypatch):
    from zipfile import ZipFile
    from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets

    client = case['client']
    plan = read(client)
    query = {'matrix_id': plan['matrix_id']}
    check = DRAFTS.removesuffix('/drafts') + '/check'
    original = ok(client.get(check, params=query))['word']
    ok(client.post(DRAFTS, json=edit(**target(plan, 5), current_execution=True,
                                    result='Original last visual', comment='Pass', observation='')))
    updated = ok(apply(client, plan, **insert(plan)))
    compose = ReportAuthoringAssets.compose_report

    def repackage(assets, *args, **kwargs):
        data = BytesIO(compose(assets, *args, **kwargs))
        with ZipFile(data, 'a') as archive:
            archive.comment = b'Recomposed from the approved template'
        return data.getvalue()

    monkeypatch.setattr(ReportAuthoringAssets, 'compose_report', repackage)

    def assert_current(last_token):
        checked = ok(client.get(check, params=query))
        word = checked['word']
        assert word['basis'] != original['basis']
        # The physical template stays intact. Only a verified empty layout can use Matrix order.
        assert word['groups'] == original['groups'] and word.get('generated_layout')
        assert checked['drafts']['plan_editable']
        row, = checked['drafts']['rows']
        assert (row['step_token'], row['result']) == (last_token, 'Original last visual')
        assert row['basis'] == word['basis'] and row.get('word_state') != 'conflict'

    assert_current('6')
    added = updated['groups'][0]['steps'][2]
    removed = ok(apply(client, updated, action='remove', step_ids=[added['step_id']]))
    assert_current('5')
    assert [s['step_id'] for s in removed['groups'][0]['steps']] == [s['step_id'] for s in plan['groups'][0]['steps']]

    def changed_result(assets, *args, **kwargs):
        doc = Document(BytesIO(compose(assets, *args, **kwargs)))
        table = next(t for t in doc.tables if t.cell(0, 0).text == 'Step')
        table.cell(1, 4).text = 'Manually entered result'
        data = BytesIO()
        doc.save(data)
        return data.getvalue()

    monkeypatch.setattr(ReportAuthoringAssets, 'compose_report', changed_result)
    assert not ok(client.get(check, params=query))['word'].get('generated_layout')


def test_two_moves_must_not_reuse_an_old_write_address_for_a_sibling(case):
    client = case['client']
    plan = read(client)
    steps = plan['groups'][0]['steps']
    first = ok(apply(client, plan, action='move', step_ids=[steps[1]['step_id']], position=1))
    second = ok(apply(client, first, action='move', step_ids=[steps[-1]['step_id']], position=1))
    assert second['groups'][0]['steps'][0]['step_id'] == steps[4]['step_id']
    assert second['groups'][0]['steps'][2]['step_id'] == steps[0]['step_id']
    stale = target(plan, 1)
    assert client.post(DRAFTS, json=edit(0, **stale, current_execution=True, result='First visual')).status_code == 409
    assert client.post(TESTED, json=command(0, 'test', **stale, current_execution=True)).status_code == 409
    assert not ok(client.get(DRAFTS, params={'matrix_id': plan['matrix_id']}))['rows']


def test_move_across_same_test_and_delete_only_empty_step(case):
    client = case['client']
    plan = read(client)
    steps = plan['groups'][0]['steps']
    for i in (1, 5):
        ok(client.post(DRAFTS, json=edit(**target(plan, i), current_execution=True,
                                        result=f'Observation {i}', comment='Pass', observation='')))
    moved = ok(apply(client, plan, action='move', step_ids=[steps[4]['step_id']], position=1))
    assert [s['step_id'] for s in moved['groups'][0]['steps']] == [steps[i]['step_id'] for i in (4, 0, 1, 2, 3)]
    drafts = ok(client.get(DRAFTS, params={'matrix_id': plan['matrix_id']}))['rows']
    assert {d['step_token']: d['result'] for d in drafts} == {'1': 'Observation 5', '2': 'Observation 1'}
    stale = client.post(DRAFTS, json=edit(1, **target(plan, 1), current_execution=True, result='Wrong step'))
    assert stale.status_code == 409
    assert apply(client, moved, action='remove', step_ids=[steps[4]['step_id']]).status_code == 409
    assert not ok(client.get(EDITOR))['editor_draft_id']
    removed = ok(apply(client, moved, action='remove', step_ids=[steps[3]['step_id']]))
    assert [s['token'] for s in removed['groups'][0]['steps']] == ['1','2','3','4']


def test_scoped_method_edit_leaves_other_group_unchanged(case, render):
    client = case['client']
    plan = read(client)
    step = plan['groups'][0]['steps'][1]
    new = ok(apply(client, plan, action='edit', step_ids=[step['step_id']], condition='10mV max,100mA max'))
    first, second = [g['steps'][1] for g in new['groups']]
    assert first['condition'].startswith('10mV') and second['condition'].startswith('20mV')
    assert first['step_id'] == step['step_id'] and first['scope_id'] != step['scope_id']
    _, _, methods = summaries(client, enter(client))
    assert len([r for r in rows(methods) if r[0] == 'LLCR']) == 2
    ok(preview(case))
    from backend.infrastructure.office.report_authoring.worksheet_writer import read_worksheet
    _, links = read_worksheet(render.docs[-1])
    for label, step in [('7', first), ('8', second)]:
        context = links[label, '2']
        assert not context['issue'] and context['condition'] == step['condition']
        assert context['requirement'] == step['requirement']


def test_scoped_requirement_shows_group_and_resolves_a_single_shared_method(case, render):
    client = case['client']
    plan = read(client)
    step = plan['groups'][0]['steps'][0]
    changed = ok(apply(client, plan, action='edit', step_ids=[step['step_id']], requirement='No scratches'))
    first, second = changed['groups']
    assert first['steps'][0]['requirement'] == 'No scratches'
    assert first['steps'][4]['requirement'] == second['steps'][0]['requirement'] == 'No detrimental condition'
    ok(preview(case))
    from backend.infrastructure.office.report_authoring.worksheet_writer import read_worksheet
    _, links = read_worksheet(render.docs[-1])
    assert links['7', '1']['requirement'] == 'No scratches'
    assert links['7', '5']['requirement'] == links['8', '1']['requirement'] == 'No detrimental condition'
    doc = Document(BytesIO(render.docs[-1]))
    methods = next(t for t in doc.tables if t.cell(0, 1).text == 'Test Method')
    assert 'Group 7 · Step 1 — No scratches' in methods.cell(1, 3).text
    assert 'Group 8 · Step 5 — No detrimental condition' in methods.cell(1, 3).text


def test_pending_matrix_draft_is_never_published_by_report(case):
    client = case['client']
    initial = read(client)
    session = ok(client.get(EDITOR))
    data = dict(session['editor_draft'], source_import_id=session['editor_source_import_id'],
                source_snapshot_id=session['editor_source_snapshot_id'],
                expected_active_confirmed_matrix_id=initial['matrix_id'],
                expected_active_confirmed_revision=initial['revision'])
    data['rows'][0]['requirement'] = 'Unconfirmed'
    ok(client.put(EDITOR + '/draft', json=data))
    assert read(client)['blocked']
    assert apply(client, initial, **insert(initial)).status_code == 409
    assert ok(client.get(EDITOR))['editor_draft']['rows'][0]['requirement'] == 'Unconfirmed'
    assert snapshot(case['factory']).version.confirmed_revision == initial['revision']


def test_authored_method_conflict_rolls_back_the_whole_operation(case):
    from tests.integration.test_current_matrix_workspace import edit_method
    client = case['client']
    plan = read(client)
    step = plan['groups'][0]['steps'][0]
    edit_method(client, enter(client), value='Reviewed method wording')
    plan = read(client)
    response = apply(client, plan, action='edit', step_ids=[step['step_id']], method='EIA-364-18C')
    assert response.status_code == 409 and 'Chapter 5' in response.text
    assert read(client) == plan and not ok(client.get(EDITOR))['editor_draft_id']
    _, _, methods = summaries(client, enter(client))
    assert rows(methods)[1][1] == 'Reviewed method wording'


def test_method_wording_cannot_change_the_standard_revision(case, render):
    from tests.integration.test_current_matrix_workspace import edit_method
    client = case['client']
    edit_method(client, enter(client), value='Per EIA-364-18C')
    blocked = preview(case)
    assert blocked.status_code == 409 and 'Test Method' in blocked.text and 'Edit plan' in blocked.text
    plan = read(client)
    assert apply(client, plan, **insert(plan)).status_code == 409
    assert read(client) == plan
    edit_method(client, enter(client), value='Per ANSI/EIA-364-18B')
    assert preview(case).status_code == 200
    plan = read(client)
    ok(apply(client, plan, **insert(plan)))
    assert rows(summaries(client, enter(client))[2])[1][1] == 'Per ANSI/EIA-364-18B'


@pytest.mark.parametrize('test,bad,wording', [
    (RISE, 'After MFG 96 min, Method 2, 75A', 'After MFG 96 h, Method 2, 75 A'),
    (VOLTAGE, '75AAC', '75 A DC'),
])
def test_method_wording_preserves_duration_and_current_type(case, render, test, bad, wording):
    from tests.integration.test_current_matrix_workspace import edit_method
    from tests.integration.test_report_execution_details import DETAILS, save, seven
    client = case['client']
    ok(client.post(DETAILS, json=save(read(client), seven())))
    table = rows(summaries(client, enter(client))[2])
    row = next(i for i, entry in enumerate(table) if entry[0] == test)
    edit_method(client, enter(client), row=row, column=2, value=bad)
    assert preview(case).status_code == 409
    edit_method(client, enter(client), row=row, column=2, value=wording)
    ok(preview(case))
