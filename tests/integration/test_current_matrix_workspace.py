"""Single-plan publication after real internal workspace entry, editing and ordinary output."""
from dataclasses import replace
from io import BytesIO
from uuid import uuid4

import pytest
from docx import Document

from backend.api.dependencies import get_settings
from backend.api.main import app
from backend.application.project_basic_information_service import ProjectBasicInformationRecord
from backend.application.report_authoring.internal_state import untouched_template
from backend.domain import ExternalResource, ExternalResourceType, ExternalResourceValidationStatus
from backend.infrastructure.storage.models import ProjectModel
from backend.infrastructure.storage.repositories import ExternalResourceRepository, ProjectBasicInformationRepository
from backend.infrastructure.storage.repositories.current_matrix import enable_current_copy
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_current_matrix_steps import (
    DRAFTS, TESTED, command, confirm_response, edit, editor, ok, publish, reorder, snapshot, target,
)
from tests.integration.test_current_execution_output import cells
from tests.integration.test_internal_authoring import _stored, action, empty, enter, render
from tests.integration.test_live_report import edit as chapter_edit
from tests.integration.test_report_consistency import chapter
from tests.integration.test_report_preview_api import PREVIEW, request


@pytest.fixture
def workspace(editor, tmp_path, monkeypatch):
    client, factory = editor
    monkeypatch.setattr("backend.infrastructure.files.downloaded_internal_report_source.user_downloads_directory",
                        lambda: tmp_path / 'downloads')
    settings = app.dependency_overrides[get_settings]()
    settings.templates_dir.mkdir(exist_ok=True)
    lab = dict(root=tmp_path, settings=settings, factory=factory, client=client,
               template=settings.templates_dir / 'E-3707_H Laboratory Test Report.docx')
    with factory.begin() as db:
        db.get(ProjectModel, 'P1').project_no = 'DL-2026-05-001'
        ProjectBasicInformationRepository(db).create_confirmed(ProjectBasicInformationRecord(
            'basic-1', 'P1', 'confirmed', 1,
            dict(dl_number='DL-2026-05-001', product_description='Latest Connector', test_item='Qualification Testing',
                 applicable_specifications='Approved Spec', date_lab_received_samples='2026-05-30'),
            'source-signature-1', '2026-06-01', '2026-06-01', '2026-06-01', 'Operator'))
        ExternalResourceRepository(db).upsert(ExternalResource(
            'templates', ExternalResourceType.PROJECT_FOLDER_TEMPLATE,
            settings.templates_dir, True, ExternalResourceValidationStatus.VALID))
        enable_current_copy(db, 'P1')
    folder, _ = empty(lab)
    lab['folder'] = folder
    return lab


def test_opening_chapter_six_does_not_lock_the_plan(workspace):
    client = workspace['client']
    state = enter(client)
    assert state['live']['internal'] and state['live']['structured_content']
    original = _stored(workspace)
    assert untouched_template(original) and len(original.outputs) == 1
    publish(client, lambda plan: plan['groups'][0].update(sample_note='Photos optional'))
    assert snapshot(workspace['factory']).groups[0].sample_note == 'Photos optional'
    assert _stored(workspace) == original and not list(workspace['folder'].iterdir())


def _current(workspace):
    client = workspace['client']
    matrix = snapshot(workspace['factory']).version.confirmed_matrix_id
    rows = ok(client.get(DRAFTS, params={'matrix_id': matrix}))['rows']
    return dict(current_content=True, worksheet_versions=[
        {k: r[k] for k in ('group_id', 'row_id', 'step_token', 'version')} for r in rows])


def swap_temperature(plan):
    plan['rows'][0]['row_order'], plan['rows'][2]['row_order'] = 3, 1
    plan['rows'].reverse()
    for cell in plan['cells']:
        cell['cell_value'] = {'1': '3', '2': '2', '3': '1'}[cell['cell_value']]


def generate(workspace):
    client = workspace['client']
    fields, state = _current(workspace), enter(client)
    inspected = ok(action(client, 'inspect-output', state, **fields))
    assert not inspected['working_copy'] and not inspected['exists']
    ok(action(client, 'generate', state, target_review=inspected['target_review'], request_id=str(uuid4()), **fields))
    return workspace['folder'] / inspected['file_name']


def edit_method(client, state, row=1, column=1, value='Entered by the operator'):
    url, methods = chapter(client, state, 5)
    block = next(b for b in methods['blocks'] if b['kind'] == 'table')
    block['rows'][row][column] = value
    return ok(client.post(url, json=dict(expected_revision=state['revision'], chapter_id=methods['id'],
                                         edits=[dict(id=block['id'], rows=block['rows'])])))


@pytest.mark.parametrize('swap', [False, True])
def test_authored_method_preserves_other_matrix_condition_updates(workspace, render, swap):
    client, factory = workspace['client'], workspace['factory']
    edit_method(client, enter(client))

    def change(plan):
        plan['rows'][2]['condition'] = '500 A'
        if swap:
            swap_temperature(plan)

    publish(client, change)
    plan = snapshot(factory)
    for index in (1, 2, 3):
        ok(client.post(TESTED, json=command(index - 1, **target(plan, index), current_execution=True)))
    rise = target(plan, 1 if swap else 3)
    ok(client.post(DRAFTS, json=edit(**rise, result='20', observation='', comment='', current_execution=True)))
    ok(client.post(PREVIEW, json=request(workspace, 'save', matrix_id=rise['matrix_id'], **_current(workspace))))
    output = generate(workspace)
    values = []
    for doc in (Document(BytesIO(render.docs[-1])), Document(output)):
        table = next(t for t in doc.tables if t.cell(0, 1).text == 'Test Method')
        rows = {r.cells[0].text: r.cells for r in table.rows[1:]}
        values.append((rows['Visual Examination'][1].text, rows['T-rise'][2].text))
    assert values == [('Entered by the operator', '500 A')] * 2


def test_same_method_cell_conflict_preserves_input_until_corrected(workspace, render):
    client = workspace['client']
    edit_method(client, enter(client), 2, 2, '450 A at room temperature')
    publish(client, lambda plan: plan['rows'][2].update(condition='500 A'))
    matrix = snapshot(workspace['factory']).version.confirmed_matrix_id
    preview = request(workspace, 'save', matrix_id=matrix, **_current(workspace))
    blocked = client.post(PREVIEW, json=preview)
    assert blocked.status_code == 409 and 'Chapter 5' in blocked.text
    state = enter(client)
    refused = action(client, 'inspect-output', state, **_current(workspace))
    assert refused.status_code == 409 and 'Chapter 5' in refused.text
    _, methods = chapter(client, state, 5)
    table = next(b for b in methods['blocks'] if b['kind'] == 'table')
    assert table['rows'][2][2] == '450 A at room temperature'
    assert not list(workspace['folder'].iterdir())
    edit_method(client, state, 2, 2, '500 A')
    ok(client.post(PREVIEW, json=request(workspace, 'save', matrix_id=matrix, **_current(workspace))))
    assert '500 A' in Document(BytesIO(render.docs[-1])).element.xml


def as_older_template(workspace):
    with workspace['factory'].begin() as db:
        reports = ReportAuthoringRepository(db)
        original = reports.get('P1')
        marker = {k: v for k, v in original.live.items() if k != 'generated_tables'}
        reports.save(replace(original, live=marker), original.revision)
    return enter(workspace['client'])


def test_older_authored_table_does_not_silently_output_an_outdated_condition(workspace, render):
    client = workspace['client']
    edit_method(client, enter(client))
    as_older_template(workspace)
    matrix = snapshot(workspace['factory']).version.confirmed_matrix_id
    ok(client.post(PREVIEW, json=request(workspace, 'save', matrix_id=matrix, **_current(workspace))))
    original = _stored(workspace)
    publish(client, lambda plan: plan['rows'][2].update(condition='500 A'))
    blocked = client.post(PREVIEW, json=request(workspace, 'save', matrix_id=matrix, **_current(workspace)))
    assert blocked.status_code == 409 and 'Chapter 5' in blocked.text
    assert original == _stored(workspace)


@pytest.mark.parametrize('older_template', [False, True])
def test_reordering_the_matrix_keeps_an_authored_method_cell(workspace, render, older_template):
    client = workspace['client']
    state = enter(client)
    if older_template:
        state = as_older_template(workspace)
    edit_method(client, state)
    publish(client, swap_temperature)
    rise = target(snapshot(workspace['factory']), 1)
    ok(client.post(TESTED, json=command(0, **rise, current_execution=True)))
    ok(client.post(DRAFTS, json=edit(**rise, result='20', observation='', comment='', current_execution=True)))
    ok(client.post(PREVIEW, json=request(workspace, 'save', matrix_id=rise['matrix_id'], **_current(workspace))))
    assert cells(render.docs[-1])[0] == ['20', 'Pass']
    assert 'Entered by the operator' in Document(BytesIO(render.docs[-1])).element.xml
    assert not list(workspace['folder'].iterdir())


def test_output_then_matrix_reorder_preserves_internal_edits_and_generated_word(workspace, render, monkeypatch):
    client, factory = workspace['client'], workspace['factory']
    ok(chapter_edit(client, enter(client), 'Keep the operator purpose.'))
    plan = snapshot(factory)
    for index in (1, 2, 3):
        ok(client.post(TESTED, json=command(index - 1, **target(plan, index), current_execution=True)))
    rise = target(plan, 3)
    ok(client.post(DRAFTS, json=edit(**rise, result='20', observation='', comment='', current_execution=True)))
    fields = _current(workspace)
    ok(client.post(PREVIEW, json=request(workspace, 'save', matrix_id=rise['matrix_id'], **fields)))
    assert cells(render.docs[-1])[-1] == ['20', 'Pass']
    publish(client, lambda plan: plan['groups'][0].update(sample_note='Photos optional'))
    assert not list(workspace['folder'].iterdir())
    destination = generate(workspace)
    assert cells(destination.read_bytes()) == cells(render.docs[-1])
    assert any('Keep the operator purpose.' in p.text for p in Document(destination).paragraphs)
    assert enter(client)['live']['generated_current']
    original = _stored(workspace)
    destination.write_bytes(b'Manually changed on another computer')
    with monkeypatch.context() as scoped:
        scoped.setattr('backend.infrastructure.office.report_authoring.live_files.LiveReportFiles.read',
                       lambda *args: pytest.fail('Matrix changes must not read an external Word file.'))
        publish(client, swap_temperature)
        rise = target(snapshot(factory), 1)
        assert _stored(workspace) == original
        assert not enter(client)['live']['generated_current']
        amended = edit(1, **rise, result='22.5', observation='', comment='Pass', current_execution=True)
        ok(client.post(DRAFTS, json=amended))
        ok(client.post(PREVIEW, json=request(workspace, 'save', matrix_id=rise['matrix_id'], **_current(workspace))))
    assert cells(render.docs[-1])[0] == ['22.5', 'Pass']
    assert cells(render.docs[-1])[2] == ['No detriment', 'Pass']
    assert any('Keep the operator purpose.' in p.text for p in Document(BytesIO(render.docs[-1])).paragraphs)
    moved = destination.rename(workspace['root'] / 'manually-saved.docx')
    refreshed = generate(workspace)
    assert cells(refreshed.read_bytes()) == cells(render.docs[-1])
    assert any('Keep the operator purpose.' in p.text for p in Document(refreshed).paragraphs)
    assert moved.read_bytes() == b'Manually changed on another computer'


@pytest.mark.parametrize('protection', ['formal', 'original', 'measurement', 'imported'])
def test_current_plan_keeps_protected_records(workspace, protection):
    client, factory = workspace['client'], workspace['factory']
    enter(client)
    with factory.begin() as db:
        reports = ReportAuthoringRepository(db)
        state = reports.get('P1')
        if protection == 'formal':
            issue = dict(status='completed', formal_release=True, output_id=state.outputs[-1]['output_id'])
            issued = reports.save(replace(state, delivery=issue), state.revision)
            reports.save(replace(issued, delivery=None), issued.revision)
        elif protection == 'original':
            reports.save(replace(state, live=None), state.revision)
        elif protection == 'imported':
            issued = dict(state.live, imported_issued=[{'source_id': state.base_source_id}])
            reports.save(replace(state, live=issued), state.revision)
        else:
            reports.save(replace(state, results=({'outcome': 'pass'},)), state.revision)
    original, previous = _stored(workspace), snapshot(factory)
    response = confirm_response(client, reorder)
    assert response.status_code == 409 and 'protected' in response.json()['detail']['message']
    assert _stored(workspace) == original and snapshot(factory) == previous
