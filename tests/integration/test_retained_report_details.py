"""A retained report may carry different original text and worksheet drafts."""
from io import BytesIO
from uuid import uuid4

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from backend.application.report_authoring.internal_state import migrated_layout_origin, ordinary_template_workspace
from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets
from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_current_matrix_sequence import (
    SAVE, _current, _legacy_first_confirmation, _stored, _text, action, edit, editor, enter, ok,
    preview, render, request, submit, workspace,
)
from tests.integration.test_done_progress import mark, progress, put
from tests.integration.test_internal_authoring import adopt
from tests.integration.test_legacy_execution_details import _children
from tests.integration.test_live_report import create, sync
from tests.integration.test_report_execution_details import DETAILS, DRAFTS, drafts, read, save, tables, target
from tests.integration.test_signed_ordinary_results import _edit, _generate, _history, _record, legacy, signed


def _protect_table(table, kind, column=1):
    paragraph = table.cell(1, column).paragraphs[0]._p
    if kind == 'bookmark':
        start, end = OxmlElement('w:bookmarkStart'), OxmlElement('w:bookmarkEnd')
        start.set(qn('w:name'), 'KeepOriginalStep')
        for marker in (start, end):
            marker.set(qn('w:id'), '822')
        paragraph.insert(0, start)
        paragraph.append(end)
    elif kind == 'numbering':
        paragraph.get_or_add_pPr().append(OxmlElement('w:numPr'))
    else:
        values = [kind, 'Historical test', 'Keep original', 'Recorded separately', 'Original reading', 'Refer']
        for cell, value in zip(table.add_row().cells, values, strict=True):
            cell.text = value


@pytest.fixture
def retained(workspace, request):
    client = workspace['client']
    _legacy_first_confirmation(workspace['factory'])
    state = create(client)
    path = workspace['folder'] / state['live']['file_name']
    doc = Document(path)
    results = next(t for t in doc.tables if t.cell(0, 0).text == 'Step')
    if getattr(request, 'param', '') == 'long_result':
        results.cell(1, 4).text = 'X' * 17000
        results.cell(1, 5).text = 'Refer'
    elif hasattr(request, 'param'):
        _protect_table(results, request.param)
    else:
        results.cell(1, 4).text = 'No detriment'
        results.cell(1, 5).text = 'Refer'
    doc.save(path)
    sync(client)
    adopt(workspace)
    stored = _stored(workspace)
    assert migrated_layout_origin(stored) and not ordinary_template_workspace(stored)
    workspace['old_file'] = path
    return workspace


def check(client, plan):
    return ok(client.get(DETAILS.removesuffix('/details') + '/check', params={'matrix_id': plan['matrix_id']}))


def original(source, detail):
    return dict(original_into=detail['detail_id'], original_result=source['result'],
                original_comment=source['comment'], original_condition=source['condition'])


def _check_block(client, plan, reason):
    checked = check(client, plan)['drafts']
    recovered = ok(client.get(DRAFTS, params={'matrix_id': plan['matrix_id']}))
    assert checked['details_editable'] and checked['detail_blocks'] == recovered['detail_blocks']
    block, = checked['detail_blocks']
    assert block['step_token'] == '1' and 'Group 1' in block['reason'] and reason in block['reason']
    return checked['rows']


@pytest.mark.parametrize('retained,reason', [('bookmark', 'bookmark'), ('numbering', 'numbering'), ('1-1', '1-1')],
                         indirect=['retained'])
def test_protected_detail_row_blocks_save_but_not_neighbor(retained, reason, render):
    client = retained['client']
    plan = read(client)
    before = _stored(retained)
    old = retained['old_file'].read_bytes()
    assert not _check_block(client, plan, reason)
    denied = client.post(DETAILS, json=save(plan, _children(), number=1))
    assert denied.status_code == 409 and reason in denied.text
    assert not drafts(client, plan) and _stored(retained) == before
    ok(client.post(DETAILS, json=save(plan, _children(), number=2)))
    assert ok(preview(retained))['working_copy']
    output = render.docs[-1]
    rendered = tables(output)[0]
    assert [r[0] for r in rendered[:4]] == ['1', '2-1', '2-2', '3']
    if reason == '1-1':
        assert rendered[-1][0] == '1-1' and rendered[-1][-2:] == ['Original reading', 'Refer']
    else:
        doc = Document(BytesIO(output))
        row = next(t for t in doc.tables if t.cell(0, 0).text == 'Step').rows[1]
        assert ('KeepOriginalStep' if reason == 'bookmark' else 'w:numPr') in row._tr.xml
    assert old == retained['old_file'].read_bytes()


@pytest.mark.parametrize('signed', ['retained', 'template'], indirect=True)
def test_signed_correction_survives_word_and_a_separate_chapter_save(legacy, signed, render):
    plan, parent = signed
    client = legacy['client']
    original = _record(legacy, plan, parent['version'])
    row, = drafts(client, plan)
    first = ok(client.post(DRAFTS, json=_edit(plan, row, 'Housing split', 'Fail', comment_edited=True)))
    assert _generate(legacy, render)[0][-2:] == ['Housing split', 'Fail']
    after_word, = drafts(client, plan)
    _history(after_word, parent)
    second = ok(client.post(DRAFTS, json=_edit(plan, after_word, 'Housing cracked', 'Fail')))
    assert second['version'] == first['version'] + 1
    change = _text(client, enter(client), 1, 'Additional text in Chapter 1.')
    body = request(legacy, 'save', matrix_id=plan['matrix_id'], chapters=[change],
                   worksheet_versions=_current(legacy)['worksheet_versions'])
    ok(client.post(SAVE, json=submit(body)))
    reopened, = drafts(client, plan)
    _history(reopened, parent)
    assert reopened['result'] == 'Housing cracked' and reopened['basis'] != after_word['basis']
    edited = ok(client.post(DRAFTS, json=_edit(plan, reopened, 'See Table 2', 'Refer', comment_edited=True)))
    _history(edited, parent)
    ok(preview(legacy))
    assert tables(render.docs[-1])[0][0][-2:] == ['See Table 2', 'Refer']
    assert _record(legacy, plan, parent['version']) == original


@pytest.mark.parametrize('column,reason', [(1, 'bookmark'), (4, 'Result'), (5, 'Comment'), (1, '1-1')])
def test_signed_ordinary_parent_keeps_physical_row_protection(legacy, signed, monkeypatch, column, reason):
    plan, parent = signed
    client = legacy['client']
    current = _stored(legacy).outputs[-1]['output_id']
    read_asset = ReportAuthoringAssets.read
    package = BytesIO()

    def with_bookmark(self, project_id, source):
        data = read_asset(self, project_id, source)
        if source.source_id != current:
            return data
        if not package.tell():
            doc = Document(BytesIO(data))
            _protect_table(next(t for t in doc.tables if t.cell(0, 0).text == 'Step'),
                           '1-1' if reason == '1-1' else 'bookmark', column)
            doc.save(package)
        return package.getvalue()

    monkeypatch.setattr(ReportAuthoringAssets, 'read', with_bookmark)
    row, = _check_block(client, plan, reason)
    children = _children()
    denied = client.post(DETAILS, json=save(plan, children, parent['version'], number=1,
                                           adopt_into=children[0]['detail_id'], expected_done=True))
    assert denied.status_code == 409 and ('1-1' if reason == '1-1' else 'bookmark') in denied.text
    after, = drafts(client, plan)
    assert after['version'] == parent['version']
    assert not after.get('execution_details')
    changed = client.post(DRAFTS, json=_edit(plan, row, 'Broken housing', 'Fail', comment_edited=True))
    if column in (4, 5):
        assert after['decision'] is None and row['historical_decision']['confirmed_at'] == parent['decision']['confirmed_at']
        assert changed.status_code == 409 and reason in changed.text
        assert not _record(legacy, plan, parent['version'] + 1)
    else:
        _history(row, parent)
        _history(ok(changed), parent)
        edited, = drafts(client, plan)
        assert edited['result'] == 'Broken housing' and edited['comment'] == 'Fail'


@pytest.mark.parametrize('retained', ['long_result'], indirect=True)
def test_large_original_stays_intact_when_a_detail_cannot_round_trip_it(retained, render):
    client = retained['client']
    plan = read(client)
    assert not _check_block(client, plan, '16,384')
    entries = _children()
    denied = client.post(DETAILS, json=dict(save(plan, entries, number=1),
        original_into=entries[0]['detail_id'], original_result='X' * 17000, original_comment='Refer',
        original_condition=''))
    assert denied.status_code == 409 and '16,384' in denied.text
    assert not drafts(client, plan)
    ok(client.post(DETAILS, json=save(plan, entries, number=2)))
    ok(preview(retained))
    assert tables(render.docs[-1])[0][0][-2:] == ['X' * 17000, 'Refer']


def test_retained_original_requires_explicit_exact_selection(retained, render):
    client = retained['client']
    plan = read(client)
    checked = check(client, plan)['drafts']
    assert checked['details_editable'] and not checked['plan_editable']
    source, = checked['detail_originals']
    assert not source['has_draft'] and source['result'] == 'No detriment'
    entries = _children()
    command = save(plan, entries, number=1)
    assert client.post(DETAILS, json=command).status_code == 409
    command.update(original(source, entries[0]))
    assert client.post(DETAILS, json=dict(command, original_result='Different')).status_code == 409
    assert client.post(DETAILS, json=dict(command, original_condition='Changed')).status_code == 409
    saved = ok(client.post(DETAILS, json=command))
    assert not saved['done'] and saved['execution_details'][0]['result'] == 'No detriment'
    assert saved['execution_details'][0]['comment'] == 'Pending'
    assert ok(preview(retained))['working_copy']
    assert [row[0] for row in tables(render.docs[-1])[0]] == ['1-1', '1-2', '2', '3']


@pytest.mark.parametrize('invalid', ['origin', 'branch', 'issued'])
def test_retained_details_require_the_original_authorized_report_on_reopen(retained, render, invalid):
    client = retained['client']
    plan = read(client)
    entries = _children()
    ok(client.post(DETAILS, json=save(plan, entries)))
    with retained['factory'].begin() as db:
        repo = ReportAuthoringRepository(db)
        state = repo.get('P1')
        if invalid == 'origin':
            state.live['migration']['layout_origin']['sha256'] = '0' * 64
        elif invalid == 'branch':
            state.live['migration']['previous_id'] = uuid4().hex
        else:
            state.live.setdefault('history', []).append(dict(issued=True))
        repo.save(state, state.revision)
    checked = check(client, plan)['drafts']
    assert not checked['details_editable']
    assert ('issued revision' if invalid == 'issued' else 'source cannot be verified') in checked['details_blocked']
    assert client.post(DETAILS, json=save(plan, entries, 1)).status_code == 409
    assert preview(retained).status_code == 409 and not render.docs


def test_retained_same_text_has_one_destination_and_keeps_done(retained):
    client = retained['client']
    plan = read(client)
    basis = check(client, plan)['word']['basis']
    step = target(plan, 1)
    put(client, step, 0, 'No detriment', 'Refer', basis=basis, base_result='No detriment', base_comment='Refer')
    mark(client, 0, step)
    source, = check(client, plan)['drafts']['detail_originals']
    assert source['has_draft'] and source['same_draft']
    children = _children()
    command = save(plan, children, 1, number=1, expected_done=True,
                   adopt_into=children[0]['detail_id'], **original(source, children[1]))
    assert client.post(DETAILS, json=command).status_code == 409
    saved = ok(client.post(DETAILS, json=dict(command, original_into=children[0]['detail_id'])))
    a, b = saved['execution_details']
    assert a['done'] and a['result'] == 'No detriment' and a['comment'] == 'Refer'
    assert not b['done'] and not b['result']


def test_pre_current_ordinary_unsigned_draft_can_be_assigned(retained):
    client = retained['client']
    plan = read(client)
    basis = check(client, plan)['word']['basis']
    ok(client.post(DRAFTS, json=edit(**target(plan, 3), basis=basis,
                                    result='20', comment='Pass', observation='')))
    children = _children()
    saved = ok(client.post(DETAILS, json=save(plan, children, 1, number=3, expected_done=False,
                                               adopt_into=children[1]['detail_id'])))
    assert not saved['done'] and saved['execution_details'][1]['result'] == '20'


def test_conflicting_conditions_require_separate_destinations_and_preserve_neighbors(retained, render):
    client = retained['client']
    plan = read(client)
    step1, step2 = target(plan, 1), target(plan, 2)
    basis = check(client, plan)['word']['basis']
    old = ' detrimental condition observed.'
    put(client, step1, 0, 'No detriment', 'Pass', basis=basis, base_result='No detriment', base_comment='Refer')
    put(client, step2, 0, old, 'Acceptable', basis=basis)
    mark(client, 0, step1)
    mark(client, 1, step2)
    body = request(retained, 'save', matrix_id=plan['matrix_id'],
                   chapters=[_text(client, enter(client), 1, 'Keep this paragraph.')],
                   worksheet_versions=_current(retained)['worksheet_versions'])
    ok(client.post(SAVE, json=submit(body)))
    prior = check(client, plan)['word']
    assert prior['groups'][0]['rows'][1][-2:] == [old, 'Acceptable']
    put(client, step2, 1, 'No detriment', 'Pass', basis=prior['basis'], base_result=old, base_comment='Acceptable')
    # Reproduce a retained report whose historic condition differs from the active Matrix.
    with retained['factory'].begin() as db:
        db.get(ConfirmedMatrixRowModel, step2['row_id']).condition = '10x min stereo maciro'
    checked = check(client, plan)['drafts']
    source, = checked['detail_originals']
    assert source['result'] == old and source['has_draft'] and not source['same_draft']
    assert source['condition'] == '10x min magnification' and source['plan_condition'] == '10x min stereo maciro'
    assert checked['detail_blocks'][0]['step_token'] == '1'
    children = _children()
    command = save(plan, children, 2, number=2, adopt_into=children[1]['detail_id'], expected_done=True,
                   **original(source, children[0]))
    assert client.post(DETAILS, json=dict(command, original_into=command['adopt_into'])).status_code == 409
    before = _stored(retained)
    original_bytes = retained['old_file'].read_bytes()
    saved = ok(client.post(DETAILS, json=command))
    assert saved == ok(client.post(DETAILS, json=command))
    assert [d['result'] for d in saved['execution_details']] == [old, 'No detriment']
    assert all(not d['done'] and d['comment'] == 'Pending' for d in saved['execution_details'])
    assert saved['detail_summary']['review'] == 2 and saved['execution_details'][0]['condition'] == source['condition']
    assert not progress(client)['steps'][1]['finished']
    reopened = next(r for r in drafts(client, plan) if r['step_token'] == '2')
    assert reopened.get('word_state') != 'conflict' and reopened['execution_details'] == saved['execution_details']
    children[0].update(result=old, comment='Pass', done=True)
    children[1].update(result='No detrimental condition observed.', comment='Pass', done=True)
    updated = ok(client.post(DETAILS, json=save(plan, children, 3, number=2)))
    assert [d['outcome'] for d in updated['execution_details']] == ['review', 'pass']
    assert ok(preview(retained))['working_copy']
    fields = _current(retained)
    state = enter(client)
    inspected = ok(action(client, 'inspect-output', state, **fields))
    ok(action(client, 'generate', state, target_review=inspected['target_review'], request_id=str(uuid4()), **fields))
    content = (retained['folder'] / inspected['file_name']).read_bytes()
    assert tables(content) == tables(render.docs[-1])
    rows = tables(content)[0]
    assert [r[0] for r in rows] == ['1', '2-1', '2-2', '3']
    assert rows[0][-2:] == ['', ''] and rows[1][-2:] == ['', '']
    assert check(client, plan)['word']['groups'][0]['rows'][0][-2:] == ['No detriment', 'Pass']
    assert rows[2][-2:] == ['No detrimental condition observed.', 'Pass']
    assert _stored(retained).outputs == before.outputs and retained['old_file'].read_bytes() == original_bytes
