"""An engineer edits the same current summary cells seen on reopening and in both output paths."""
from io import BytesIO
from uuid import uuid4

import pytest
from docx import Document

from tests.integration.test_current_matrix_method_changes import add_llcr, delete_rise
from tests.integration.test_current_matrix_sequence import edit_size, preview
from tests.integration.test_current_matrix_workspace import (
    TESTED, _current, _stored, action, chapter, command, edit_method, editor, enter, ok, publish, render,
    request, snapshot, swap_temperature, target, workspace,
)
from tests.integration.test_incremental_report_save import SAVE, submit


def summaries(client, state):
    def read(number):
        url, section = chapter(client, state, number)
        block, = [b for b in section['blocks'] if b['kind'] == 'table']
        return url, dict(chapter_id=section['id'], edits=[dict(id=block['id'], rows=block['rows'])])

    url, steps = read(4)
    _, methods = read(5)
    return url, steps, methods


def rows(section):
    return section['edits'][0]['rows']


def check_outputs(workspace, render, steps, methods):
    client = workspace['client']
    state = enter(client)
    fields = _current(workspace)
    ok(preview(workspace))
    inspected = ok(action(client, 'inspect-output', state, **fields))
    ok(action(client, 'generate', state, target_review=inspected['target_review'], request_id=str(uuid4()), **fields))
    for doc in (Document(BytesIO(render.docs[-1])), Document(workspace['folder'] / inspected['file_name'])):
        sequence, = [t for t in doc.tables if t.cell(0, 0).text == 'Test Items']
        table, = [t for t in doc.tables if t.cell(0, 1).text == 'Test Method']
        assert [[c.text for c in r.cells] for r in sequence.rows[2:]] == rows(steps)[2:]
        assert [[c.text for c in r.cells] for r in table.rows] == rows(methods)


def test_reopen_shows_current_order_without_saving_a_copy(workspace, render):
    client = workspace['client']
    edit_size(client, '5 pcs')
    edit_method(client, enter(client))
    publish(client, swap_temperature)
    before = _stored(workspace)
    _, steps, methods = summaries(client, enter(client))
    assert _stored(workspace) == before
    assert dict(rows(steps)[2:4]) == {'T-rise': '1', 'Visual Examination': '2,3'}
    assert rows(steps)[-1][1] == '5 pcs'
    assert [row[:2] for row in rows(methods)[1:]] == [
        ['T-rise', 'EIA-364-70D'], ['Visual Examination', 'Entered by the operator']]
    check_outputs(workspace, render, steps, methods)


def test_reopen_hides_removed_blank_step(workspace, render):
    client = workspace['client']
    edit_method(client, enter(client))
    publish(client, delete_rise)
    _, steps, methods = summaries(client, enter(client))
    assert rows(steps)[2:-1] == [['Visual Examination', '1,2']]
    assert [row[:2] for row in rows(methods)[1:]] == [['Visual Examination', 'Entered by the operator']]
    check_outputs(workspace, render, steps, methods)


def test_stale_whole_grid_cannot_replace_reordered_methods(workspace):
    client = workspace['client']
    state = enter(client)
    url, _, old = summaries(client, state)
    publish(client, swap_temperature)
    rows(old)[1][1] = 'Edited before reload'
    before = _stored(workspace)
    rejected = client.post(url + '/tables', json=dict(expected_revision=state['revision'], chapters=[old]))
    assert rejected.status_code == 409 and 'Reload' in rejected.text
    assert _stored(workspace) == before
    _, _, current = summaries(client, enter(client))
    assert rows(current)[1][:2] == ['T-rise', 'EIA-364-70D']


def move_llcr_first(plan):
    plan['rows'][0]['row_order'], plan['rows'][3]['row_order'] = 4, 1
    plan['rows'][0], plan['rows'][3] = plan['rows'][3], plan['rows'][0]
    for cell in plan['cells']:
        cell['cell_value'] = {'1': '4', '2': '2', '3': '3', '4': '1'}[cell['cell_value']]


@pytest.mark.parametrize('route', ['chapter', 'tables', 'save'])
def test_edit_new_method_reopen_and_move_again(workspace, render, route):
    client = workspace['client']
    edit_size(client, '5 pcs')
    edit_method(client, enter(client))
    plan = snapshot(workspace['factory'])
    ok(client.post(TESTED, json=command(0, **target(plan, 1), current_execution=True)))
    publish(client, add_llcr)
    state = enter(client)
    url, steps, methods = summaries(client, state)
    assert rows(steps)[-2] == ['LLCR', '4']
    assert rows(methods)[-1][:2] == ['LLCR', 'EIA-364-23']
    rows(methods)[-1][1] = 'Manual LLCR method'
    if route == 'chapter':
        ok(client.post(url, json=dict(expected_revision=state['revision'], **methods)))
    else:
        rows(steps)[-1][1] = '5 pcs.'
        body = dict(expected_revision=state['revision'], chapters=[steps, methods])
        if route == 'tables':
            ok(client.post(url + '/tables', json=body))
        else:
            change = dict(kind='tables', request=body)
            editor_state = request(workspace, 'save', matrix_id=plan.version.confirmed_matrix_id, chapters=[change])
            saved = ok(client.post(SAVE, json=submit(editor_state)))
            assert not saved['plan']['excluded']
    _, current, saved = summaries(client, enter(client))
    assert rows(current) == rows(steps) and rows(saved) == rows(methods)
    assert '_summary_base' not in _stored(workspace).live
    publish(client, move_llcr_first)
    _, current, saved = summaries(client, enter(client))
    assert dict(rows(current)[2:-1]) == {'LLCR': '1', 'Visual Examination': '2,4', 'T-rise': '3'}
    assert rows(current)[-1][1] == rows(steps)[-1][1]
    assert rows(saved)[1][:2] == ['LLCR', 'Manual LLCR method']
    assert dict(row[:2] for row in rows(saved)[1:])['Visual Examination'] == 'Entered by the operator'
    check_outputs(workspace, render, current, saved)
