"""Check the same test order in the preview candidate and ordinary DOCX after a Chapter 4 edit."""
from copy import deepcopy
from dataclasses import replace
from io import BytesIO
from uuid import uuid4

import pytest
from docx import Document

from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_incremental_report_save import SAVE, _text, submit
from tests.integration.test_results_worksheet import PLAN
from tests.integration.test_current_matrix_workspace import (
    DRAFTS, PREVIEW, TESTED, _current, _stored, action, chapter, command, edit, edit_method, editor, enter, generate,
    ok, publish, render, request, snapshot, swap_temperature, target, workspace,
)


def edit_size(client, value):
    state = enter(client)
    url, sequence = chapter(client, state, 4)
    block, = [b for b in sequence['blocks'] if b['kind'] == 'table']
    block['rows'][-1][1] = value
    ok(client.post(url, json=dict(expected_revision=state['revision'], chapter_id=sequence['id'],
                                  edits=[dict(id=block['id'], rows=block['rows'])])))


def preview(workspace):
    matrix = snapshot(workspace['factory']).version.confirmed_matrix_id
    return workspace['client'].post(PREVIEW, json=request(workspace, 'save', matrix_id=matrix, **_current(workspace)))


def check_document(doc, rise_first, with_results=True):
    tables = {t.cell(0, 0).text: [[c.text for c in row.cells] for row in t.rows] for t in doc.tables}
    sequence = dict(tables['Test Items'][2:])
    # The equipment table can also use "Item" as its first header.
    methods = next([[c.text for c in r.cells] for r in t.rows[1:]] for t in doc.tables
                   if t.cell(0, 1).text == 'Test Method')
    results = tables['Step'][1:]
    visual, rise = 'Visual Examination', 'T-rise'
    assert (sequence[visual], sequence[rise]) == (('2,3', '1') if rise_first else ('1,2', '3'))
    assert tables['Test Items'][-1][-1] == '5 pcs'
    assert {row[0]: row[2] for row in methods} == {visual: '10x min magnification', rise: '450 A'}
    assert [row[0] for row in methods] == ([rise, visual] if rise_first else [visual, rise])
    order = [rise, visual, visual] if rise_first else [visual, visual, rise]
    assert [(row[0], row[1]) for row in results] == [(str(i), name) for i, name in enumerate(order, 1)]
    if with_results:
        assert next(row[1] for row in methods if row[0] == visual) == 'Entered by the operator'
        assert [row[-2:] for row in results] == [['20' if name == rise else 'No detriment', 'Pass'] for name in order]


def test_edited_quantity_does_not_hide_a_reorder_in_a_working_copy(workspace, render):
    client = workspace['client']
    edit_size(client, '5 pcs')
    publish(client, swap_temperature)
    assert ok(preview(workspace))['working_copy']
    fields, state = _current(workspace), enter(client)
    inspection = ok(action(client, 'inspect-output', state, **fields))
    assert inspection['working_copy']
    ok(action(client, 'generate', state, target_review=inspection['target_review'], request_id=str(uuid4()), **fields))
    output = workspace['folder'] / inspection['file_name']
    for doc in (Document(BytesIO(render.docs[-1])), Document(output)):
        check_document(doc, True, with_results=False)


@pytest.mark.parametrize('keep_chapter_marker', [True, False])
def test_legacy_quantity_without_cell_ownership_cannot_hide_a_stale_sequence(workspace, render, keep_chapter_marker):
    client = workspace['client']
    edit_size(client, '5 pcs')
    with workspace['factory'].begin() as db:
        reports = ReportAuthoringRepository(db)
        previous = reports.get('P1')
        marker = dict(previous.live)
        generated = marker.pop('generated_tables')
        if keep_chapter_marker:
            marker['generated_tables'] = dict(chapters=[5, 6], signature=generated['signature'])
        reports.save(replace(previous, live=marker), previous.revision)
    ok(preview(workspace))
    publish(client, swap_temperature)
    blocked = preview(workspace)
    assert blocked.status_code == 409 and 'Chapter 4' in blocked.text
    refused = action(client, 'inspect-output', enter(client), **_current(workspace))
    assert refused.status_code == 409 and 'Chapter 4' in refused.text
    assert not list(workspace['folder'].iterdir())


def test_reopened_worksheet_uses_plan_after_temperature_moves(workspace, render):
    client = workspace['client']
    edit_size(client, '5 pcs')
    plan = snapshot(workspace['factory'])
    old = target(plan, 3)
    ok(client.post(TESTED, json=command(0, **target(plan, 1), current_execution=True)))
    publish(client, swap_temperature)
    ok(client.post(DRAFTS, json=edit(**old, result='22.5', observation='', comment='', current_execution=True)))
    enter(client)
    checked = ok(client.get(PLAN + '/check', params={'matrix_id': old['matrix_id']}))
    rows = {row['step_token']: row for row in checked['drafts']['rows']}
    assert rows['1']['result'] == '22.5'
    assert rows['3']['result'] == 'No detriment'
    for row in rows.values():
        assert row.get('word_state') != 'conflict' and row['basis'] == checked['word']['basis']
        assert not row.get('decision') and not row.get('body_written')
    # Preserve the original template for evidence checks. Its empty layout has no result ownership.
    assert checked['word']['groups'][0]['rows'][-1][1] == 'T-rise'
    assert checked['word'].get('generated_layout')
    # An earlier internal copy with a manual cell cannot be treated as an empty template.
    with workspace['factory'].begin() as db:
        reports = ReportAuthoringRepository(db)
        previous = reports.get('P1')
        marker = deepcopy(previous.live)
        marker['content']['groups'][0]['rows'][-1][4] = 'Manual observation'
        reports.save(replace(previous, live=marker), previous.revision)
    saved = ok(client.get(PLAN + '/check', params={'matrix_id': old['matrix_id']}))
    assert not saved['word'].get('generated_layout')
    assert saved['word']['groups'][0]['rows'][-1][4] == 'Manual observation'


def test_save_other_chapter_after_preview_does_not_publish_results_to_an_old_layout(workspace, render):
    client = workspace['client']
    edit_size(client, '5 pcs')
    edit_method(client, enter(client))
    plan = snapshot(workspace['factory'])
    for i in (1, 2, 3):
        ok(client.post(TESTED, json=command(i - 1, **target(plan, i), current_execution=True)))

    def temperature(key, version, value):
        return ok(client.post(DRAFTS, json=edit(version, **key, result=value, observation='', comment='Pass' if version else '',
                                                current_execution=True)))

    def rotate(plan):
        for cell in plan['cells']:
            cell['cell_value'] = {'1': '2', '2': '3', '3': '1'}[cell['cell_value']]

    old = target(plan, 3)
    first = temperature(old, 0, '21.5')
    publish(client, rotate)
    moved = temperature(old, first['version'], '22.5')
    assert moved['step_token'] == '1'
    state = enter(client)
    ok(preview(workspace))
    temperature(target(snapshot(workspace['factory']), 1), moved['version'], '23.5')
    change = _text(client, state, 1, 'Inspect the connector.')
    body = request(workspace, 'save', matrix_id=old['matrix_id'], chapters=[change],
                   worksheet_versions=_current(workspace)['worksheet_versions'])
    ok(client.post(SAVE, json=submit(body)))
    enter(client)
    checked = ok(client.get(PLAN + '/check', params={'matrix_id': old['matrix_id']}))
    output = generate(workspace)
    assert checked['word'].get('generated_layout')
    assert not any(row.get('body_written') for row in checked['drafts']['rows'])
    ok(preview(workspace))
    for doc in (Document(BytesIO(render.docs[-1])), Document(output)):
        assert 'Inspect the connector.' in [p.text for p in doc.paragraphs]
        tables = {t.cell(0, 0).text: [[c.text for c in row.cells] for row in t.rows] for t in doc.tables}
        sequence = dict(tables['Test Items'][2:])
        assert (sequence['Visual Examination'], sequence['T-rise']) == ('2,3', '1')
        assert tables['Test Items'][-1][-1] == '5 pcs'
        assert 'Entered by the operator' in doc.element.xml
        assert [row[-2:] for row in tables['Step'][1:]] == [['23.5', 'Pass']] + [['No detriment', 'Pass']] * 2


def test_edited_size_survives_two_reorders_with_matching_sequence_methods_and_results(workspace, render):
    client = workspace['client']
    edit_size(client, '5 pcs')
    edit_method(client, enter(client))
    plan = snapshot(workspace['factory'])
    for i in (1, 2, 3):
        ok(client.post(TESTED, json=command(i - 1, **target(plan, i), current_execution=True)))
    ok(client.post(DRAFTS, json=edit(**target(plan, 3), result='20', observation='', comment='', current_execution=True)))
    for rise_first in (True, False):
        publish(client, swap_temperature)
        enter(client)
        ok(preview(workspace))
        output = generate(workspace)
        for doc in (Document(BytesIO(render.docs[-1])), Document(output)):
            check_document(doc, rise_first)
        output.rename(workspace['root'] / f'generated-{rise_first}.docx')


def test_changed_sample_count_cannot_silently_keep_wrong_authored_quantity(workspace, render):
    client = workspace['client']
    edit_size(client, '5 pcs')
    assert _stored(workspace).live['dl_number'] == 'DL-2026-05-001'
    publish(client, lambda plan: plan['groups'][0].update(sample_quantity_expression='6'))
    blocked = preview(workspace)
    assert blocked.status_code == 409 and 'Chapter 4' in blocked.text
    state = enter(client)
    refused = action(client, 'inspect-output', state, **_current(workspace))
    assert refused.status_code == 409 and 'Chapter 4' in refused.text
    _, sequence = chapter(client, state, 4)
    block, = [b for b in sequence['blocks'] if b['kind'] == 'table']
    assert block['rows'][-1][1] == '5 pcs'
    assert not list(workspace['folder'].iterdir())
    edit_size(client, '6 pcs')
    ok(preview(workspace))
    doc = Document(BytesIO(render.docs[-1]))
    table, = [t for t in doc.tables if t.cell(0, 0).text == 'Test Items']
    assert table.rows[-1].cells[1].text == '6 pcs'

    # A correction belongs to the 6-sample run even if the Matrix returns to 5.
    publish(client, lambda plan: plan['groups'][0].update(sample_quantity_expression='5'))
    blocked = preview(workspace)
    assert blocked.status_code == 409 and 'Chapter 4' in blocked.text
    assert action(client, 'inspect-output', enter(client), **_current(workspace)).status_code == 409
    edit_size(client, '5 pcs')
    ok(preview(workspace))
    doc = Document(BytesIO(render.docs[-1]))
    table, = [t for t in doc.tables if t.cell(0, 0).text == 'Test Items']
    assert table.rows[-1].cells[1].text == '5 pcs'
