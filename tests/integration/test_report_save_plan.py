"""B3-A: plan only, using real SQLite drafts, Word files and the unchanged B1 endpoints."""
from io import BytesIO

import pytest
from docx import Document

from backend.api.dependencies import get_report_authoring_service
from backend.api.routes_report_authoring import get_working_report_preparation
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixVersionModel,
)
from tests.integration.test_measurement_api import electrical
from tests.integration.test_isolated_report_preview import cells
from tests.integration.test_report_composition import action, chapter
from tests.integration.test_worksheet_adoption import (
    CONFIRM, DRAFTS, RECOVER, WORD, _stored, adopt, begin, command, confirm,
    configured_profile, edit, empty, lab, ok, original, sync,
)
from tests.integration.test_worksheet_write_plan import BATCH, _accept, manual, scope, three


def run(lab, expected=None, **inputs):
    from backend.application.report_authoring.save_plan import plan_report
    with lab['factory']() as db:
        service = get_report_authoring_service(db, lab['settings'])
        editor = dict(expected_revision=service.repository.get('P1').revision) | inputs
        return plan_report(get_working_report_preparation(service), 'P1', editor, expected_plan_id=expected)


def test_only_verify_does_not_create_output_or_credit_manual_original(lab):
    path, base = manual(lab)
    ok(lab['client'].post(CONFIRM, json=confirm(result='No detriment', **base)))
    before = path.read_bytes(), _stored(lab)
    content, info = run(lab)
    assert content == before[0]
    assert info['status'] == 'verify_only' and info['targets'][0]['mode'] == 'verify'
    assert not info['word_changed']
    assert run(lab, info['plan_id'])[1]['plan_id'] == info['plan_id']
    assert before == (path.read_bytes(), _stored(lab))
    client = lab['client']
    ok(adopt(client, command(client)))
    assert run(lab)[1]['status'] == 'unchanged'


def test_create_empty_without_a_matrix_or_confirmation(lab):
    folder, _ = empty(lab)
    with lab['factory']() as db:
        db.get(ConfirmedMatrixVersionModel, 'cmv-1').is_active_authority = False
        db.commit()
    previous = _stored(lab)
    content, info = run(lab)
    assert info['action'] == 'create' and info['status'] == 'ready'
    assert Document(BytesIO(content)).paragraphs and not info['targets']
    assert not list(folder.iterdir()) and _stored(lab) == previous


def test_missing_word_rows_do_not_veto_first_creation(lab):
    folder, _ = empty(lab)
    client = lab['client']
    begin(client)
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '43'
        db.commit()
    ok(client.post(CONFIRM, json=confirm(step_token='43')))
    before = _stored(lab)
    from backend.application.report_authoring import worksheet_publish as legacy
    with lab['factory']() as db:
        service = get_report_authoring_service(db, lab['settings'])
        state = service.repository.get('P1')
        token = legacy.creation_ticket(service.worksheet(), state)
        with pytest.raises(ReportAuthoringConflict, match=legacy.NO_CREATION_MATCH):
            legacy.for_creation(service, state, folder / 'unused.docx', token)
    data, info = run(lab)
    assert info['action'] == 'create' and info['status'] == 'partial'
    assert not info['targets'] and info['excluded'][0]['step_token'] == '43'
    assert cells(data) == ['', '']
    assert _stored(lab) == before and not list(folder.iterdir())


def test_pending_18_of_20_and_unsigned_text(lab):
    folder, _ = empty(lab)
    client = lab['client']
    scope(lab)
    steps = tuple(str(i) for i in range(1, 21))
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = ','.join(steps)
        db.commit()
    begin(client)
    for step in ('4', '19'):
        ok(client.post(CONFIRM, json=confirm(step_token=step, result='', comment='', outcome='pending',
                                            observation='Inspection not finished')))
    request = dict(_accept(ok(client.get(RECOVER))['review_token'], steps), group_accept=True)
    for item in request['rows']:
        if item['step_token'] in ('4', '19'):
            item['expected_version'] = 1
    ok(client.post(BATCH, json=request))
    previous = _stored(lab)
    content, info = run(lab)
    assert info['status'] == 'ready' and len(info['targets']) == 18 and not info['excluded']
    assert {r['step_token'] for r in info['body_review'] if r['status'] == 'pending'} == {'4', '19'}
    assert all(not r.cells[5].text for t in Document(BytesIO(content)).tables if len(t.columns) == 6
               for r in t.rows[1:] if r.cells[0].text in ('4', '19'))
    assert _stored(lab) == previous and not list(folder.iterdir())


def test_pending_changes_stale_preview_and_unrelated_edits(lab):
    client = lab['client']
    path = three(lab)
    base = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(basis=base)))
    original_data, first = run(lab)
    assert original_data != path.read_bytes() and first['status'] == 'ready'
    assert cells(original_data) == [edit()['result'], edit()['comment']] and first['targets'][0]['body_only']
    ok(client.post(CONFIRM, json=confirm(1, basis=base)))
    with pytest.raises(ReportAuthoringConflict):
        run(lab, first['plan_id'])
    ok(client.post(CONFIRM, json=confirm(step_token='2', basis=base)))
    pending = dict(edit(result='', comment='', observation='', basis=base), version=2, state='cleared')
    data, partial = run(lab, worksheet=[pending])
    assert partial['status'] == 'partial' and [r['step_token'] for r in partial['targets']] == ['2']
    assert cells(data) == ['', '']
    assert run(lab, partial['plan_id'], worksheet=[pending])[1]['plan_id'] == partial['plan_id']
    doc = Document(path)
    doc.add_paragraph('external edit')
    doc.save(path)
    assert run(lab)[1]['status'] == 'blocked'
    with pytest.raises(ReportAuthoringConflict):
        run(lab, partial['plan_id'], worksheet=[pending])


def test_changed_method_writes_only_the_text_without_engineering_credit(lab):
    empty(lab)
    client = lab['client']
    state = begin(client)
    ok(client.post(CONFIRM, json=confirm(result='No damage')))
    methods = chapter(client, state, 5)
    table = next(block for block in methods['blocks'] if block['kind'] == 'table')
    table['rows'][1][2] = 'Different test conditions'
    change = action('tables', dict(expected_revision=state['revision'], chapters=[
        dict(chapter_id=methods['id'], method_sources=[], edits=[dict(id=table['id'], rows=table['rows'])])]))
    content, info = run(lab, chapters=[change])
    assert info['applied'] and info['targets'][0]['body_only'] and info['status'] == 'ready'
    assert info['body_review'][0]['status'] == 'basis_changed'
    assert cells(content) == ['No damage', 'Pass']
    assert any('Different test conditions' in c.text for t in Document(BytesIO(content)).tables for c in t._cells)


@pytest.mark.parametrize('delta', [True, False])
def test_real_measurement_baseline_and_source_replacement(electrical, lab, delta):
    from tests.integration.test_measurement_stage_notes import BASE, _plan, prepare, readings, revised, upload
    empty(lab)
    _plan(lab, delta=delta)
    _, sign = prepare(electrical, readings(delta=delta))
    assert ok(electrical.post(BASE + '/confirm', json=sign))['saved'] == 2
    begin(electrical)
    before, initial = run(lab)
    assert before and not initial['targets']
    assert [m['status'] for m in initial['measurements']] == ['confirmed', 'confirmed'], initial
    key = {k: initial['measurements'][0][k] for k in ('group_id', 'row_id', 'step_token')}
    pending = dict(edit(**key, result='Rechecking initial readings'), version=1, state='sending')
    _, reviewing = run(lab, worksheet=[pending])
    assert [m['status'] for m in reviewing['measurements']] == ['review', 'review' if delta else 'confirmed']
    assert run(lab)[1]['plan_id'] == initial['plan_id']
    updated = revised('Initial LLCR test aborted', delta=delta)
    upload(electrical, ('readings.xlsx', updated))
    with pytest.raises(ReportAuthoringConflict):
        run(lab, initial['plan_id'])
    data, changed = run(lab)
    assert data and changed['status'] == 'ready' and not changed['targets']
    assert any(n['status'] == 'measurement_review' for n in changed['body_review'])
    assert [m['status'] for m in changed['measurements']] == ['review', 'review' if delta else 'confirmed']


def test_withdrawal_never_credits_or_erases_prior_pass(lab):
    from uuid import uuid4
    client = lab['client']
    path = original(lab)
    doc = Document(path)
    heading = next(p for p in doc.paragraphs if p.text.startswith('6. TEST RESULTS'))
    heading.insert_paragraph_before('2. CONCLUSIONS')
    heading.insert_paragraph_before('All tests were successful.')
    doc.save(path)
    sync(client)
    ok(client.post(CONFIRM, json=confirm(result='No damage', basis=ok(client.get(WORD))['basis'])))
    ok(adopt(client, command(client)))
    before, signed = run(lab)
    drafts = ok(client.get(RECOVER))
    row = drafts['rows'][0]
    revoke = dict(batch_id=str(uuid4()), action='revoke', confirmed_by='Engineer',
                  review_token=drafts['review_token'], rows=[edit(1, basis=row['basis'], base_result='No damage',
                                                                 result='No damage', base_comment='Pass')])
    ok(client.post(BATCH, json=revoke))
    content, info = run(lab)
    assert content == before == path.read_bytes()
    assert info['input_id'] != signed['input_id'] and not info['targets'] and info['status'] == 'unchanged'
    assert info['body_review'][0]['status'] == 'withdrawn'
    assert info['issues'][0]['step_token'] == '1'
    assert cells(content) == ['No damage', 'Pass']


def test_protected_occupied_and_interrupted_receipts_never_apply(lab, monkeypatch):
    from dataclasses import replace
    from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles
    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
    path = original(lab)
    before = path.read_bytes()
    with monkeypatch.context() as hold:
        hold.setattr(LiveReportFiles, 'busy', lambda *a: True)
        assert run(lab)[1]['status'] == 'blocked'
    with lab['factory']() as db:
        service = get_report_authoring_service(db, lab['settings'])
        journal = service.assets.worksheet_publication('P1', service.repository.get('P1').revision)
    journal.stage(path, {'intent': 'test'})
    assert run(lab)[1]['status'] == 'recovery_required' and journal.read()
    journal.path.write_bytes(b'incomplete')
    assert run(lab)[1]['status'] == 'recovery_required' and journal.path.read_bytes() == b'incomplete'
    with lab['factory']() as db:
        repository = ReportAuthoringRepository(db)
        state = repository.get('P1')
        repository.save_durable(replace(state, delivery=dict(status='completed', scope={'kind': 'final'},
                                                           formal_release=True)), state.revision)
    assert run(lab)[1]['status'] == 'protected' and path.read_bytes() == before


def test_no_false_pass_for_cleared_suggestion_or_fail_and_na(lab):
    client = lab['client']
    path = three(lab)
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(result='', comment='', observation='', basis=basis)))
    for token, outcome, result, comment, observation in [
        ('2', 'fail', 'Damage observed', 'Fail', 'Cracked housing'),
        ('3', 'not_applicable', 'N/A', 'N/A', 'Excluded by customer scope'),
    ]:
        ok(client.post(CONFIRM, json=confirm(step_token=token, outcome=outcome, basis=basis,
                                            result=result, comment=comment, observation=observation)))
    content, info = run(lab)
    assert [entry['comment'] for entry in info['targets']] == ['Fail', 'N/A']
    assert info['body_review'][0]['status'] == 'cleared'
    assert cells(content) == cells(path.read_bytes()) == ['', '']


def test_all_absent_chapter_slots_are_local_and_no_matrix_edits_survive(lab):
    path = original(lab)
    client = lab['client']
    from tests.integration.test_report_authoring_api import docx_bytes
    doc = Document(BytesIO(docx_bytes('DL-2026-05-001')))
    doc.add_paragraph('1. PURPOSE')
    doc.add_paragraph('Existing text.')
    doc.save(path)
    state = sync(client)
    purpose = chapter(client, state, 1)
    rev = state['revision']
    with lab['factory']() as db:
        db.get(ConfirmedMatrixVersionModel, 'cmv-1').is_active_authority = False
        db.commit()
    text = action('chapter', dict(chapter_id=purpose['id'], expected_revision=rev,
                                  edits=[dict(id=purpose['blocks'][0]['id'], text='Independent text.')]))
    # All other chapters have disappeared since an earlier draft. Do not guess their new positions.
    lost = [action('chapter', dict(chapter_id=f'missing-{n}', expected_revision=rev,
                                  edits=[dict(id='missing', text='Must stay out')])) for n in range(9)]
    content, info = run(lab, matrix_id=None, chapters=[*lost, text])
    assert len(info['excluded']) == 9 and info['status'] == 'partial'
    assert Document(BytesIO(content)).paragraphs[-1].text == 'Independent text.'
    assert Document(path).paragraphs[-1].text == 'Existing text.'


def test_no_content_and_all_nine_unresolved_sections(lab):
    from tests.integration.test_report_authoring_api import docx_bytes
    path = original(lab)
    doc = Document(BytesIO(docx_bytes()))
    doc.paragraphs[0].text = ''
    doc.save(path)
    state = sync(lab['client'])
    before = path.read_bytes()
    data, info = run(lab)
    assert before == data and not info['targets'] and info['status'] == 'unchanged'
    missing = [action('chapter', dict(chapter_id=f'old-{number}', expected_revision=state['revision'],
                                      edits=[dict(id='absent', text='No location')])) for number in range(9)]
    data, info = run(lab, chapters=missing)
    assert info['status'] == 'pending_only' and len(info['excluded']) == 9
    assert before == data == path.read_bytes()


def test_order_content_and_matrix_expire_in_independent_read_sessions(lab):
    from contextlib import contextmanager
    from backend.application.report_authoring.save_plan import ReportSavePlanner
    from tests.integration.test_report_composition import group_edit
    from tests.integration.test_report_group_photos import FILES, upload_plan

    @contextmanager
    def open_read():
        with lab['factory']() as db:
            yield get_working_report_preparation(get_report_authoring_service(db, lab['settings']))

    client = lab['client']
    empty(lab)
    state = begin(client)
    photo = group_edit(client, state, upload_plan(), FILES)
    editor = dict(expected_revision=state['revision'], chapters=[photo])
    planner = ReportSavePlanner(open_read)
    content, info = planner.compose('P1', editor)
    assert content and info['applied'], info.get('reason')
    planner.validate('P1', editor, info)
    photo['files'][0]['content'], photo['files'][1]['content'] = (
        photo['files'][1]['content'], photo['files'][0]['content'])
    with pytest.raises(ReportAuthoringConflict):
        planner.validate('P1', editor, info)
    photo['files'][0]['content'], photo['files'][1]['content'] = (
        photo['files'][1]['content'], photo['files'][0]['content'])
    groups = photo['request']['photo_plan']['groups']
    groups[0]['photos'].reverse()
    with pytest.raises(ReportAuthoringConflict):
        planner.validate('P1', editor, info)
    groups[0]['photos'].reverse()
    with lab['factory']() as db:
        db.get(ConfirmedMatrixVersionModel, 'cmv-1').is_active_authority = False
        db.commit()
    with pytest.raises(ReportAuthoringConflict):
        planner.validate('P1', editor, info)


def test_same_snapshot_creates_the_same_selection_as_real_legacy_apply(lab):
    client = lab['client']
    path = original(lab)
    ok(client.post(CONFIRM, json=confirm(basis=ok(client.get(WORD))['basis'])))
    candidate, info = run(lab)
    assert info['status'] == 'ready' and info['word_changed']
    assert cells(path.read_bytes()) == ['', '']
    assert ok(adopt(client, command(client)))['written'] == 1
    assert cells(path.read_bytes()) == cells(candidate)
    assert run(lab)[1]['status'] == 'unchanged'
    with pytest.raises(ReportAuthoringConflict):
        run(lab, info['plan_id'])


def test_two_groups_signed_with_photos_and_independent_purpose(lab):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
    from tests.integration.test_report_composition import group_edit
    from tests.integration.test_report_group_photos import FILES, upload_plan

    folder, _ = empty(lab)
    with lab['factory']() as db:
        row = db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-2')
        row.test_item, row.requirement = 'Visual Examination', 'No damage'
        db.commit()
    client = lab['client']
    state = begin(client)
    edits = []
    for step in state['context']['steps']:
        identity = {k: step[k] for k in ('group_id', 'row_id', 'step_token')}
        ok(client.post(CONFIRM, json=confirm(**identity, result='No damage')))
        photo = group_edit(client, state, upload_plan(), FILES)
        photo['request']['group_id'] = step['group_id']
        edits.append(photo)
    purpose = chapter(client, state, 1)
    edits.append(action('chapter', dict(expected_revision=state['revision'], chapter_id=purpose['id'],
                                        edits=[dict(id=purpose['blocks'][0]['id'], text='Inspection.',
                                                    paragraphs=['Inspection.'])])))
    data, info = run(lab, chapters=edits)
    assert len(info['targets']) == 2 and len(info['applied']) == 3, info['excluded']
    doc = Document(BytesIO(data))
    assert len(doc.inline_shapes) == 6
    assert [t.cell(1, 4).text for t in doc.tables if len(t.columns) == 6] == ['No damage'] * 2
    assert not list(folder.iterdir())


def test_proposed_method_change_rechecks_written_cells_without_erasing_them(lab):
    from tests.integration.test_report_first_entry import action as live_action
    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    ok(client.post(CONFIRM, json=confirm(result='No damage')))
    ticket = ok(client.get(RECOVER))['adoption']['worksheet_review']
    state = ok(live_action(client, state, 'create', worksheet_review=ticket))
    path = folder / state['live']['file_name']
    before = path.read_bytes()
    assert run(lab)[1]['retained'][0]['status'] == 'written'
    methods = chapter(client, state, 5)
    table = next(block for block in methods['blocks'] if block['kind'] == 'table')
    table['rows'][1][2] = 'Updated conditions'
    change = action('tables', dict(expected_revision=state['revision'], chapters=[
        dict(chapter_id=methods['id'], method_sources=[], edits=[dict(id=table['id'], rows=table['rows'])])]))
    content, info = run(lab, chapters=[change])
    assert content and info['status'] == 'ready'
    assert info['body_review'][0]['status'] == 'basis_changed'
    assert not any(row['status'] == 'written' for row in info['retained'])
    assert not info['targets'] and path.read_bytes() == before
    assert cells(content) == cells(before) == ['No damage', 'Pass']


@pytest.mark.parametrize('restricted', [False, True])
def test_bookmark_is_local_but_document_protection_blocks_every_edit(lab, restricted):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    client = lab['client']
    path = three(lab)
    doc = Document(path)
    heading = next(p for p in doc.paragraphs if p.text.startswith('6. TEST RESULTS'))
    heading.insert_paragraph_before('1. PURPOSE')
    heading.insert_paragraph_before('Keep this text.')
    result = next(t for t in doc.tables if len(t.columns) == 6).cell(1, 4)
    for name in ('bookmarkStart', 'bookmarkEnd'):
        mark = OxmlElement('w:' + name)
        mark.set(qn('w:id'), '42')
        if name == 'bookmarkStart':
            mark.set(qn('w:name'), 'ProtectedResult')
        result.paragraphs[0]._p.append(mark)
    if restricted:
        protection = OxmlElement('w:documentProtection')
        protection.set(qn('w:enforcement'), '1')
        protection.set(qn('w:edit'), 'readOnly')
        doc.settings.element.append(protection)
    doc.save(path)
    state = sync(client)
    basis = ok(client.get(WORD))['basis']
    if not restricted:
        for token in ('1', '2'):
            ok(client.post(CONFIRM, json=confirm(step_token=token, basis=basis, result='No damage')))
    purpose = chapter(client, state, 1)
    change = action('chapter', dict(expected_revision=state['revision'], chapter_id=purpose['id'],
                                    edits=[dict(id=purpose['blocks'][0]['id'], text='Independent edit.')]))
    before = path.read_bytes()
    data, info = run(lab, chapters=[change])
    if restricted:
        assert data is None and info['status'] == 'protected'
        return
    assert info['status'] == 'partial', info
    assert [t['step_token'] for t in info['targets']] == ['2']
    assert info['excluded'][0]['step_token'] == '1' and 'bookmark' in info['excluded'][0]['reason']
    current = Document(BytesIO(data))
    table = next(t for t in current.tables if len(t.columns) == 6)
    assert 'ProtectedResult' in table.cell(1, 4)._tc.xml and not table.cell(1, 5).text
    assert table.cell(2, 5).text == 'Pass'
    assert 'Independent edit.' in [p.text for p in current.paragraphs]
    assert before == path.read_bytes()
