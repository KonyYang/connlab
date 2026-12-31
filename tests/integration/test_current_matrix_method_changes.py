"""Current plan additions and removals must not orphan an unrelated authored method."""
from io import BytesIO
from uuid import uuid4

import pytest
from docx import Document

from tests.integration.test_current_matrix_sequence import edit_size, preview
from tests.integration.test_current_matrix_workspace import (
    TESTED, _current, action, chapter, command, edit_method, editor, enter, generate, ok, publish, render,
    snapshot, target, workspace,
)


def add_llcr(data):
    data['rows'].append(dict(data['rows'][2], draft_row_id='llcr', source_row_snapshot_id=None,
                             row_order=4, test_item='LLCR', method='EIA-364-23', condition='100 mA',
                             requirement='Initial ≤0.2 mΩ'))
    data['cells'].append(dict(data['cells'][2], draft_row_id='llcr', cell_value='4'))


def delete_rise(data):
    rise = data['rows'].pop()
    data['cells'] = [c for c in data['cells'] if c['draft_row_id'] != rise['draft_row_id']]


def duplicate_visual(data):
    add_llcr(data)
    data['rows'][-1].update(test_item='Visual Examination', method='Other method')


def test_corrected_condition_must_not_survive_return_to_initial_plan(workspace, render):
    client = workspace['client']
    edit_method(client, enter(client), 2, 2, '450 A at ambient')
    publish(client, lambda plan: plan['rows'][2].update(condition='500 A'))
    assert preview(workspace).status_code == 409
    edit_method(client, enter(client), 2, 2, '500 A')
    ok(preview(workspace))

    def change_back(plan):
        plan['rows'][2].update(condition='450 A', requirement='< 31°C')

    publish(client, change_back)
    blocked = preview(workspace)
    assert blocked.status_code == 409 and 'Chapter 5' in blocked.text
    assert action(client, 'inspect-output', enter(client), **_current(workspace)).status_code == 409
    edit_method(client, enter(client), 2, 2, '450 A')
    ok(preview(workspace))
    doc = Document(BytesIO(render.docs[-1]))
    table, = [t for t in doc.tables if t.cell(0, 1).text == 'Test Method']
    assert table.rows[2].cells[2].text == '450 A'


@pytest.mark.parametrize('change', [add_llcr, delete_rise])
def test_edit_method_then_add_or_remove_an_unrelated_item(workspace, render, change):
    client = workspace['client']
    edit_method(client, enter(client))
    edit_size(client, '5 pcs')
    plan = snapshot(workspace['factory'])
    for i in (1, 2):
        ok(client.post(TESTED, json=command(i - 1, **target(plan, i), current_execution=True)))
    ok(preview(workspace))
    original = Document(BytesIO(render.docs[-1]))
    before, = [t for t in original.tables if t.cell(0, 1).text == 'Test Method']
    assert [r.cells[1].text for r in before.rows[1:]] == ['Entered by the operator', 'EIA-364-70D']
    publish(client, change)
    state = enter(client)
    assert ok(preview(workspace))['working_copy'] == (change == add_llcr)
    fields = _current(workspace)
    inspection = ok(action(client, 'inspect-output', state, **fields))
    assert inspection['working_copy'] == (change == add_llcr)
    ok(action(client, 'generate', state, target_review=inspection['target_review'], request_id=str(uuid4()), **fields))
    output = workspace['folder'] / inspection['file_name']
    for doc in (Document(BytesIO(render.docs[-1])), Document(output)):
        sequence, = [t for t in doc.tables if t.cell(0, 0).text == 'Test Items']
        methods, = [t for t in doc.tables if t.cell(0, 1).text == 'Test Method']
        results, = [t for t in doc.tables if t.cell(0, 0).text == 'Step']
        assert sequence.rows[-1].cells[1].text == '5 pcs'
        assert [r.cells[1].text for r in methods.rows[1:]] == (
            ['Entered by the operator', 'EIA-364-70D', 'EIA-364-23']
            if change == add_llcr else ['Entered by the operator'])
        names = ['Visual Examination'] + (['T-rise', 'LLCR'] if change == add_llcr else [])
        assert [r.cells[0].text for r in methods.rows[1:]] == names
        assert [r.cells[0].text for r in sequence.rows[2:-1]] == names
        assert [r.cells[1].text for r in results.rows[1:]] == ['Visual Examination', *names]
        assert [r.cells[-1].text for r in results.rows[1:3]] == ['Pass', 'Pass']


def test_method_correction_to_changed_plan_is_not_an_undo(workspace, render):
    client = workspace['client']
    edit_method(client, enter(client), 2, 1, 'Temporary caption')
    publish(client, lambda plan: plan['rows'][2].update(method='Changed method'))
    edit_method(client, enter(client), 2, 1, 'Changed method')
    ok(preview(workspace))
    publish(client, lambda plan: plan['rows'][2].update(method='EIA-364-70D'))
    blocked = preview(workspace)
    assert blocked.status_code == 409 and 'T-rise' in blocked.text and 'Test Method' in blocked.text
    assert action(client, 'inspect-output', enter(client), **_current(workspace)).status_code == 409


@pytest.mark.parametrize('delete_first', [False, True])
def test_restore_original_method_releases_the_removed_item(workspace, render, delete_first):
    client = workspace['client']
    edit_size(client, '5 pcs')
    plan = snapshot(workspace['factory'])
    for i in (1, 2):
        ok(client.post(TESTED, json=command(i - 1, **target(plan, i), current_execution=True)))
    if delete_first:
        edit_method(client, enter(client))
    edit_method(client, enter(client), 2, 1, 'Temporary caption')
    if delete_first:
        publish(client, delete_rise)
        assert preview(workspace).status_code == 409
    edit_method(client, enter(client), 2, 1, 'EIA-364-70D')
    if not delete_first:
        publish(client, delete_rise)
    enter(client)
    assert not ok(preview(workspace))['working_copy']
    for doc in (Document(BytesIO(render.docs[-1])), Document(generate(workspace))):
        methods, = [t for t in doc.tables if t.cell(0, 1).text == 'Test Method']
        assert len(methods.rows) == 2
        expected = 'Entered by the operator' if delete_first else 'EIA-364-18B'
        assert methods.rows[1].cells[1].text == expected
        assert '5 pcs' in doc.element.xml and 'T-rise' not in doc.element.xml
        results, = [t for t in doc.tables if t.cell(0, 0).text == 'Step']
        assert [r.cells[-1].text for r in results.rows[1:]] == ['Pass', 'Pass']


@pytest.mark.parametrize('change, row', [(delete_rise, 2), (duplicate_visual, 1)])
def test_removed_or_ambiguous_authored_method_keeps_the_original(workspace, render, change, row):
    client = workspace['client']
    edit_method(client, enter(client), row)
    publish(client, change)
    blocked = preview(workspace)
    assert blocked.status_code == 409 and 'Chapter 5' in blocked.text
    state = enter(client)
    refused = action(client, 'inspect-output', state, **_current(workspace))
    assert refused.status_code == 409 and 'Chapter 5' in refused.text
    _, methods = chapter(client, state, 5)
    table, = [b for b in methods['blocks'] if b['kind'] == 'table']
    assert table['rows'][row][1] == 'Entered by the operator'
    assert table['rows'][row][0] in blocked.text and 'Test Method' in blocked.text
    assert not list(workspace['folder'].iterdir())
