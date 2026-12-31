"""Check the same test order in the preview candidate and ordinary DOCX after a Chapter 4 edit."""
from copy import deepcopy
from dataclasses import replace
from io import BytesIO
from uuid import uuid4

import pytest
from docx import Document
from sqlalchemy import select

from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixVersionModel
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_incremental_report_save import SAVE, _text, submit
from tests.integration.test_matrix_editor_session_api import _legacy_first_confirmation
from tests.integration.test_results_worksheet import PLAN
from tests.integration.test_current_matrix_workspace import (
    DRAFTS, PREVIEW, TESTED, _current, _stored, action, chapter, command, edit, edit_method, editor, enter, generate,
    ok, publish, render, request, snapshot, swap_temperature, target, workspace,
)


def edit_size(client, value, row=-1):
    state = enter(client)
    url, sequence = chapter(client, state, 4)
    block, = [b for b in sequence['blocks'] if b['kind'] == 'table']
    block['rows'][row][1] = value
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


def _fill_current_results(workspace, temperature='20'):
    client = workspace['client']
    edit_size(client, '5 pcs')
    edit_method(client, enter(client))
    plan = snapshot(workspace['factory'])
    for i in (1, 2, 3):
        ok(client.post(TESTED, json=command(i - 1, **target(plan, i), current_execution=True)))
    ok(client.post(DRAFTS, json=edit(**target(plan, 3), result=temperature, observation='', comment='', current_execution=True)))


def test_edited_size_survives_two_reorders_with_matching_sequence_methods_and_results(workspace, render):
    client = workspace['client']
    _fill_current_results(workspace)
    for rise_first in (True, False):
        publish(client, swap_temperature)
        enter(client)
        ok(preview(workspace))
        output = generate(workspace)
        for doc in (Document(BytesIO(render.docs[-1])), Document(output)):
            check_document(doc, rise_first)
        output.rename(workspace['root'] / f'generated-{rise_first}.docx')


def _check_word_preview(workspace, scratch, temperature):
    from base64 import b64decode
    from contextlib import ExitStack
    from time import monotonic

    import pdfplumber
    import pythoncom
    import win32api
    import win32con
    import win32event
    from backend.infrastructure.office.report_authoring.visual_preview import WordReportPreview
    from backend.shared.office_trace import trace_scope

    handles, completed, interfaces = [], [], {}
    with ExitStack() as stack:
        def observe(event):
            if event['phase'] == 'word_owned':
                # A wait-only handle to the verified process survives PID reuse.
                handle = win32api.OpenProcess(win32con.SYNCHRONIZE, False, event['owned_pid'])
                stack.callback(handle.Close)
                handles.append((event['owned_pid'], handle))
            elif event.get('status') == 'passed':
                completed.append((event['phase'], event.get('resource')))
                if event['phase'] in ('com_initialize', 'com_uninitialize'):
                    interfaces[event['phase']] = pythoncom._GetInterfaceCount()

        with trace_scope(observer=observe, work_root=scratch):
            rendered = ok(preview(workspace))
        (pid, handle), = handles
        started = monotonic()
        # A bare Word instance can take over 10 s to exit after releasing every interface.
        exited = win32event.WaitForSingleObject(handle, 30000) == win32event.WAIT_OBJECT_0
        waited = monotonic() - started
        assert exited, f'Word {pid} still alive after {waited:.2f} s, {interfaces=}'
    assert {('close', None), ('quit', None), ('com_uninitialize', None),
            ('cleanup', 'process_handle'), ('cleanup', 'temporary_directory')} <= set(completed)
    assert WordReportPreview.available() and not list(scratch.iterdir())
    assert interfaces['com_uninitialize'] == interfaces['com_initialize']
    with pdfplumber.open(BytesIO(b64decode(rendered['content_base64']))) as pdf:
        assert rendered['page_count'] == len(pdf.pages)
        visible = ''.join(''.join((page.extract_text(use_text_flow=True) or '').split()) for page in pdf.pages)
    for token in ('5pcs', 'Enteredbytheoperator', temperature, 'Nodetriment'):
        assert token in visible, visible
    print(f'Word preview {temperature} C, PID {pid} exited after {waited:.2f} s wait, '
          f'{interfaces=}, cleanup verified, PDF pages={rendered["page_count"]}')


@pytest.mark.office_integration
def test_current_plan_preview_with_installed_word_and_later_result(workspace):
    from itertools import pairwise

    client = workspace['client']
    _fill_current_results(workspace, '20.5')
    publish(client, swap_temperature)
    enter(client)
    scratch = workspace['root'] / 'word-preview'
    scratch.mkdir()
    temp = target(snapshot(workspace['factory']), 1)
    for version, (temperature, updated) in enumerate(pairwise(('20.5', '21.5', '22.5', '23.5')), 1):
        _check_word_preview(workspace, scratch, temperature)
        ok(client.post(DRAFTS, json=edit(version, **temp, result=updated,
                                         observation='', comment='Pass', current_execution=True)))
    report = Document(generate(workspace))
    check_document(report, True, with_results=False)
    assert '23.5' in report.element.xml and '22.5' not in report.element.xml


@pytest.mark.parametrize('number, row, column, value, corrected', [
    (4, -1, 1, '8 pcs', '5 pcs'),
    (4, 2, 1, '2,1', '1, 2'),
    (5, 2, 3, '< 10°C', '<30.0 ℃'),
    (5, 2, 3, '≤ 30°C', '<30°C'),
    (5, 2, 2, '500 A', '450.0 A at ambient'),
])
def test_edited_summary_cannot_change_plan_numbers(workspace, render, number, row, column, value, corrected):
    client = workspace['client']
    edit_method(client, enter(client))

    def write(text):
        if number == 4:
            edit_size(client, text, row)
        else:
            edit_method(client, enter(client), row, column, text)

    write(value)
    plan = snapshot(workspace['factory'])
    for i in (1, 2, 3):
        ok(client.post(TESTED, json=command(i - 1, **target(plan, i), current_execution=True)))
    ok(client.post(DRAFTS, json=edit(**target(plan, 3), result='20', observation='', comment='', current_execution=True)))
    state = enter(client)
    _, chapter_data = chapter(client, state, number)
    table, = [b for b in chapter_data['blocks'] if b['kind'] == 'table']
    assert table['rows'][row][column] == value
    if number == 4:
        location = row % len(table['rows']), column
        assert any((item['row'], item['column']) == location and item.get('impact')
                   for item in table['differences'])
    blocked = preview(workspace)
    refused = action(client, 'inspect-output', state, **_current(workspace))
    for response in (blocked, refused):
        assert response.status_code == 409, response.text[:250]
        assert f'Chapter {number}' in response.text and table['rows'][row][0] in response.text
        assert (table['rows'][0][column] if number == 5 else 'Group 1') in response.text
    assert not list(workspace['folder'].iterdir())
    write(corrected)
    if number == 4 and row == -1:
        _, reopened = chapter(client, enter(client), 4)
        summary, = [b for b in reopened['blocks'] if b['kind'] == 'table']
        assert summary['rows'][row][column] == '5 pcs'
        assert not summary.get('differences')
    assert not ok(preview(workspace))['working_copy']
    for doc in (Document(BytesIO(render.docs[-1])), Document(generate(workspace))):
        assert corrected in [c.text for t in doc.tables for r in t.rows for c in r.cells]
        assert 'Entered by the operator' in doc.element.xml
        results, = [t for t in doc.tables if t.cell(0, 0).text == 'Step']
        assert [c.text for c in results.rows[-1].cells[-2:]] == ['20', 'Pass']


@pytest.mark.parametrize('kind, number', [('chapter', 5), ('tables', 5), ('tables', 4)])
def test_pending_summary_edit_cannot_bypass_current_preview(workspace, render, kind, number):
    client = workspace['client']
    state = enter(client)
    plan = snapshot(workspace['factory'])
    for i in (1, 2, 3):
        ok(client.post(TESTED, json=command(i - 1, **target(plan, i), current_execution=True)))
    ok(client.post(DRAFTS, json=edit(**target(plan, 3), result='20', observation='', comment='', current_execution=True)))
    _, summary = chapter(client, state, number)
    block, = [b for b in summary['blocks'] if b['kind'] == 'table']
    row, col, wrong, correct = (2, 3, '< 10°C', '<30.0 ℃') if number == 5 else (-1, 1, '8 pcs', '5 pcs')
    block['rows'][row][col] = wrong
    section = dict(chapter_id=summary['id'], edits=[dict(id=block['id'], rows=block['rows'])])
    payload = dict(chapters=[section]) if kind == 'tables' else section
    change = dict(kind=kind, request=dict(expected_revision=state['revision'], **payload))
    body = request(workspace, 'save', matrix_id=plan.version.confirmed_matrix_id, chapters=[change], **_current(workspace))
    blocked = client.post(PREVIEW, json=body)
    assert blocked.status_code == 409 and block['rows'][row][0] in blocked.text
    assert ('Requirement' if number == 5 else 'Group 1') in blocked.text
    assert not render.docs
    block['rows'][row][col] = correct
    assert not ok(client.post(PREVIEW, json=body))['working_copy']
    doc = Document(BytesIO(render.docs[-1]))
    assert correct in [c.text for t in doc.tables for r in t.rows for c in r.cells]


def test_legacy_plan_keeps_its_storage_and_checks_both_saved_tables(workspace, render):
    _legacy_first_confirmation(workspace['factory'])
    client = workspace['client']
    edit_size(client, '8 pcs')
    edit_method(client, enter(client), 2, 3, '< 10°C')
    plan = snapshot(workspace['factory'])
    for i in (1, 2, 3):
        ok(client.post(TESTED, json=command(i - 1, **target(plan, i), current_execution=True)))
    ok(client.post(DRAFTS, json=edit(**target(plan, 3), result='20', observation='', comment='', current_execution=True)))
    for number in (4, 5):
        blocked = preview(workspace)
        refused = action(client, 'inspect-output', enter(client), **_current(workspace))
        for response in (blocked, refused):
            assert response.status_code == 409 and f'Chapter {number}' in response.text
        if number == 4:
            edit_size(client, '5 pcs')
        else:
            edit_method(client, enter(client), 2, 3, '<30.0°C')
    assert not ok(preview(workspace))['working_copy']
    assert generate(workspace).is_file()
    with workspace['factory']() as db:
        assert db.scalar(select(ConfirmedMatrixVersionModel)).current_execution_json is None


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
