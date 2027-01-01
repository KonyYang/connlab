"""Exercise the direct editor path. Originals and release credentials must remain independent."""
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest

from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_worksheet_tested import TESTED, command as done_command
from tests.integration.test_internal_authoring import (
    BASE, DRAFTS, PREVIEW, RECOVER, SAVE, WORD, _stored, action, adopt, configured_profile, edit,
    empty, enter, lab, ok, original, render, result_cells, snapshot, submit,
)


def current(client):
    rows = ok(client.get(RECOVER))['rows']
    return dict(current_content=True, worksheet_versions=[
        {k: r[k] for k in ('group_id', 'row_id', 'step_token', 'version')} for r in rows])


def reviewed(client, state):
    fields = current(client)
    check = ok(action(client, 'inspect-output', state, **fields))
    return check, dict(fields, target_review=check['target_review'], request_id=str(uuid4()))


def test_background_text_save_tracks_the_edited_block_before_resuming_input(lab):
    from tests.integration.test_live_report import edit as chapter_edit

    folder, _ = empty(lab)
    client = lab['client']
    state = enter(client)
    _, body = chapter_edit(client, state, 'Typing a purpose', send=False)
    first = body['edits'][0]['id']
    saved = ok(client.post(SAVE, json=submit(snapshot(lab, dict(kind='chapter', request=body)))))
    _, next_body = chapter_edit(client, saved['state'], 'Typing a purpose 123456', send=False)
    matched = next(item for item in saved['plan']['applied'] if item.get('index') == 0)
    assert matched['block_remap'][first] == [next_body['edits'][0]['id']]
    final = ok(client.post(SAVE, json=submit(snapshot(lab, dict(kind='chapter', request=next_body)))))
    assert not final['plan']['excluded'] and not list(folder.iterdir())


def watermark(data):
    with ZipFile(BytesIO(data)) as package:
        return any(b'string="DRAFT"' in package.read(n) for n in package.namelist()
                   if n.startswith('word/header') and n.endswith('.xml'))


def pending_cells(data):
    from lxml import etree
    from backend.infrastructure.office.report_authoring.word_copy import NS

    with ZipFile(BytesIO(data)) as package:
        xml = etree.fromstring(package.read('word/document.xml'))
        shaded = xml.xpath('//w:tc[w:tcPr/w:shd[@w:val="thinDiagStripe"]]', namespaces=NS)
        return [''.join(cell.xpath('.//w:t/text()', namespaces=NS)) for cell in shaded]


@pytest.mark.parametrize('wording', [('No visible damage', 'Pending'), ('Defect A', 'Failed'),
                                    ('20 °C', ''), ('', 'Refer'), ('Yellowish', 'Acceptable')])
def test_unchecked_text_stays_in_editor_while_preview_and_generated_cells_stay_blank(lab, render, wording):
    client = lab['client']
    path = original(lab)
    old = path.read_bytes()
    state = adopt(lab)
    template = lab['template'].read_bytes()
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(result=wording[0], comment=wording[1], observation='', basis=basis)))
    saved = ok(client.post(SAVE, json=submit(snapshot(lab))))
    state = saved['state']
    drafts = ok(client.get(RECOVER))
    before = _stored(lab)
    view = ok(client.post(PREVIEW, json=snapshot(lab, **current(client))))
    preview = render.docs[-1]
    assert view['working_copy'] and watermark(preview)
    assert result_cells(BytesIO(preview)) == ['', '']
    assert [drafts['rows'][0][k] for k in ('result', 'comment')] == list(wording)
    check, request = reviewed(client, state)
    assert check['working_copy'] and not check['exists'] and check['file_name'].endswith('_Draft.docx')
    target = path.with_name(check['file_name'])
    assert not target.exists() and _stored(lab) == before
    result = ok(action(client, 'generate', state, **request))
    assert result['live']['generated_current'] and result['live']['generated_working_copy']
    assert result['live']['generated_name'] == target.name
    assert watermark(target.read_bytes())
    assert result_cells(target) == ['', '']
    assert pending_cells(preview) == pending_cells(target.read_bytes()) == []
    assert path.read_bytes() == old and lab['template'].read_bytes() == template
    assert ok(client.get(RECOVER))['rows'] == drafts['rows']
    assert not drafts['rows'][0].get('decision')
    stamp = target.stat().st_mtime_ns
    replay = ok(action(client, 'generate', state, **request, receipt_only=True))
    assert replay['revision'] == result['revision'] and target.stat().st_mtime_ns == stamp
    legacy = {name: request[name] for name in ('request_id', 'target_review')}
    assert action(client, 'generate', state, **legacy).status_code == 409


def test_empty_rows_stay_blank_and_preview_is_private(lab, render):
    from tests.integration.test_worksheet_batch import scope
    client = lab['client']
    folder, _ = empty(lab)
    scope(lab)
    state = enter(client)
    view = ok(client.post(PREVIEW, json=snapshot(lab, **current(client))))
    assert view['working_copy']
    cells = result_cells(BytesIO(render.docs[-1]))
    assert cells == ['', ''] and watermark(render.docs[-1])
    assert not list(folder.iterdir()) and ok(client.get(RECOVER))['rows'] == []
    check, request = reviewed(client, state)
    ok(action(client, 'generate', state, **request))
    assert result_cells(folder / check['file_name']) == cells
    assert pending_cells(render.docs[-1]) == []
    assert ok(client.get(RECOVER))['rows'] == []
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == ['', '']


def test_protected_blank_is_preserved_and_real_input_cannot_be_silently_omitted(lab, render):
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
    from backend.infrastructure.office.report_authoring.worksheet_writer import read_worksheet
    from tests.integration.test_live_report import sync
    from tests.integration.test_worksheet_write_plan import three

    client = lab['client']
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1').requirement = 'No damage'
        db.commit()
    path = three(lab)
    doc = Document(path)
    table = next(t for t in doc.tables if len(t.columns) == 6)
    table.cell(1, 2).text = 'No damage'
    for name in ('bookmarkStart', 'bookmarkEnd'):
        mark = OxmlElement('w:' + name)
        mark.set(qn('w:id'), '42')
        if name == 'bookmarkStart':
            mark.set(qn('w:name'), 'RetainedCell')
        table.cell(1, 4).paragraphs[0]._p.append(mark)
    doc.save(path)
    sync(client)
    before = path.read_bytes()
    state = adopt(lab)
    view = ok(client.post(PREVIEW, json=snapshot(lab, **current(client))))
    target, command = reviewed(client, state)
    ok(action(client, 'generate', state, **command))
    draft = path.with_name(target['file_name']).read_bytes()
    assert view['working_copy'] and path.read_bytes() == before
    for data in (render.docs[-1], draft):
        groups, _ = read_worksheet(data)
        assert [row[-2:] for row in groups[0]['rows']] == [['', '']] * 3
        with ZipFile(BytesIO(data)) as package:
            assert b'RetainedCell' in package.read('word/document.xml')
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(basis=basis, result='Cracked', observation='', comment='Failed')))
    ok(client.post(TESTED, json=done_command(0, token='1', current_execution=True)))
    state = ok(client.get(BASE))
    blocked = action(client, 'inspect-output', state, **current(client))
    assert blocked.status_code == 409 and 'Step 1' in blocked.text
    assert client.post(PREVIEW, json=snapshot(lab, **current(client))).status_code == 409
    assert path.read_bytes() == before and path.with_name(target['file_name']).read_bytes() == draft


@pytest.mark.parametrize('adopt_comment', [False, True])
def test_only_a_deliberately_adopted_comment_follows_a_new_result(lab, render, adopt_comment):
    from tests.integration.test_worksheet_write_plan import manual

    client = lab['client']
    path, base = manual(lab)
    state = adopt(lab)
    base['basis'] = ok(client.get(WORD))['basis']
    request = edit(result='New observation', comment='Pass', observation='', **base)
    if adopt_comment:
        request['comment_edited'] = True
    row = ok(client.post(DRAFTS, json=request))
    assert ('comment' in row['body_fields']) is adopt_comment
    ok(client.post(TESTED, json=done_command(0, token='1', current_execution=True)))
    view = ok(client.post(PREVIEW, json=snapshot(lab, **current(client))))
    target, command = reviewed(client, state)
    ok(action(client, 'generate', state, **command))
    assert view['working_copy'] and result_cells(path) == ['No detriment', 'Pass']
    for data in (render.docs[-1], path.with_name(target['file_name']).read_bytes()):
        assert result_cells(BytesIO(data)) == ['New observation', 'Pass' if adopt_comment else '']
        assert pending_cells(data) == ([] if adopt_comment else ['New observation'])


def test_explicit_blank_is_not_a_suggestion_and_only_open_can_use_working_copy(lab, render, monkeypatch):
    from backend.api import dependencies
    from backend.application.report_authoring.internal_output import verify_output
    from backend.domain.report_authoring import ReportAuthoringConflict
    from tests.integration.test_worksheet_write_plan import manual

    client = lab['client']
    path, base = manual(lab)
    original_bytes = path.read_bytes()
    adopt(lab)
    base['basis'] = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(result='', comment='', observation='', **base)))
    state = ok(client.post(SAVE, json=submit(snapshot(lab))))['state']
    assert ok(client.post(PREVIEW, json=snapshot(lab, **current(client))))['working_copy']
    assert result_cells(BytesIO(render.docs[-1])) == ['', '']
    checked, command = reviewed(client, state)
    generated = ok(action(client, 'generate', state, **command))
    copy = path.with_name(checked['file_name'])
    assert result_cells(copy) == ['', ''] and path.read_bytes() == original_bytes
    opened = []
    monkeypatch.setattr('backend.infrastructure.office.report_authoring.live_files.LiveReportFiles.open_editable',
                        lambda _, path: opened.append(path))
    ok(client.post(BASE + '/outputs/' + generated['outputs'][-1]['output_id'] + '/open'))
    assert opened == [copy]
    with lab['factory']() as session:
        service = dependencies.get_report_authoring_service(session, lab['settings'])
        with pytest.raises(ReportAuthoringConflict, match='working copy cannot be released'):
            verify_output(service.live, service.repository.get('P1'))
    copy.write_bytes(original_bytes)
    assert client.post(BASE + '/outputs/' + generated['outputs'][-1]['output_id'] + '/open').status_code == 409
    assert opened == [copy]


def test_changed_basis_after_render_before_writer_lock_blocks_generation(lab, monkeypatch):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository

    folder, _ = empty(lab)
    client = lab['client']
    state = enter(client)
    checked, command = reviewed(client, state)
    save = ReportAuthoringRepository.save_with_file
    before = _stored(lab)

    def late_change(repository, update, revision, write):
        with lab['factory']() as db:
            db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1').condition = 'New condition'
            db.commit()
        return save(repository, update, revision, write)

    monkeypatch.setattr(ReportAuthoringRepository, 'save_with_file', late_change)
    assert action(client, 'generate', state, **command).status_code == 409
    assert not (folder / checked['file_name']).exists() and _stored(lab) == before


def test_late_draft_after_inspection_rejects_both_stale_and_relabelled_requests(lab):
    client = lab['client']
    path = original(lab)
    state = adopt(lab)
    target, command = reviewed(client, state)
    draft = path.with_name(target['file_name'])
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(result='Changed during generation', comment='Pending', observation='', basis=basis)))
    assert action(client, 'generate', state, **command).status_code == 409
    assert action(client, 'generate', state, **{**command, **current(client)}).status_code == 409
    absent = action(client, 'generate', state, **command, receipt_only=True)
    assert absent.status_code == 409 and absent.json()['detail']['code'] == 'report_generation_review'
    assert not draft.exists() and _stored(lab).revision == state['revision']


def test_clicked_content_includes_project_draft_without_promoting_or_replacing_old_word(lab, render):
    client = lab['client']
    path = original(lab)
    state = adopt(lab)
    before = path.read_bytes()
    original_cells = ok(client.get(WORD))['groups'][0]['rows'][0][-2:]
    candidate = snapshot(lab, **current(client))
    view = ok(client.post(PREVIEW, json=candidate))
    validation = dict(candidate, input_id=view['input_id'])
    assert ok(client.post(PREVIEW + '/validate', json=validation))['valid']
    assert client.post(SAVE, json=submit(candidate)).status_code == 422
    wording = ['No detrimental condition observed.', 'Pending']
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(result=wording[0], comment=wording[1], observation='', basis=basis)))
    ok(client.post(TESTED, json=done_command(0, token='1', current_execution=True)))
    assert client.post(PREVIEW + '/validate', json=validation).status_code == 409
    checked, command = reviewed(client, state)
    assert checked['working_copy']
    before_output = _stored(lab)
    ok(action(client, 'generate', state, **command))
    assert result_cells(path.with_name(checked['file_name'])) == wording
    assert result_cells(BytesIO(render.docs[-1])) != wording and path.read_bytes() == before
    assert _stored(lab).outputs == before_output.outputs
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == original_cells


def test_preview_then_chapter_and_last_character_edit_generate_only_the_new_content(lab, render):
    from docx import Document
    from tests.integration.test_live_report import edit as chapter_edit

    folder, _ = empty(lab)
    client = lab['client']
    state = enter(client)
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(basis=basis, result='12.3', comment='Pending', observation='')))
    ok(client.post(TESTED, json=done_command(0, token='1', current_execution=True)))
    _, purpose = chapter_edit(client, state, 'First proposal', send=False)
    chapter = dict(kind='chapter', request=purpose)
    ok(client.post(PREVIEW, json=snapshot(lab, chapter, **current(client))))
    assert 'First proposal' in Document(BytesIO(render.docs[-1]))._element.xml
    assert result_cells(BytesIO(render.docs[-1])) == ['12.3', 'Pending']
    assert not list(folder.iterdir())
    purpose['edits'][0]['text'] = 'Last visible proposal'
    ok(client.post(DRAFTS, json=edit(1, basis=basis, result='12.34', comment='Pending', observation='')))
    snapshot_at_click = current(client)
    request = snapshot(lab, chapter, worksheet_versions=snapshot_at_click['worksheet_versions'])
    saved = ok(client.post(SAVE, json=submit(request)))
    assert not saved['plan']['excluded'] and current(client) == snapshot_at_click
    state = saved['state']
    check, generate = reviewed(client, state)
    ok(action(client, 'generate', state, **generate))
    report = folder / check['file_name']
    xml = Document(report)._element.xml
    assert 'Last visible proposal' in xml and 'First proposal' not in xml
    assert result_cells(report) == ['12.34', 'Pending'] and watermark(report.read_bytes())


def test_unavailable_template_never_substitutes_cached_or_previous_output(lab):
    client = lab['client']
    path = original(lab)
    state = adopt(lab)
    checked, command = reviewed(client, state)
    before = path.read_bytes()
    lab['template'].unlink()
    blocked = action(client, 'generate', state, **command)
    assert blocked.status_code in (409, 422) and 'template' in blocked.text.lower()
    assert not path.with_name(checked['file_name']).exists()
    assert path.read_bytes() == before and _stored(lab).revision == state['revision']


def test_generation_becomes_previous_when_same_report_gets_another_worksheet_edit(lab):
    client = lab['client']
    path = original(lab)
    state = adopt(lab)
    target, command = reviewed(client, state)
    generated = ok(action(client, 'generate', state, **command))
    draft = path.with_name(target['file_name'])
    data = draft.read_bytes()
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(result='Later', comment='Pending', observation='', basis=basis)))
    refreshed = ok(client.get(BASE))
    assert refreshed['revision'] == generated['revision'] and not refreshed['live']['generated_current']
    prior = ok(action(client, 'generate', state, **command, receipt_only=True))
    assert not prior['live']['generated_current'] and prior['live']['checked_generation_id'] == command['request_id']
    assert data == draft.read_bytes()


def confirmed_rows(lab, outcome, *, provisional_second=False, save_body=True):
    """Two physical groups with earlier observations and separately recorded execution."""
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
    from tests.integration.test_worksheet_drafts import confirm

    with lab['factory']() as db:
        for no in (1, 2):
            row = db.get(ConfirmedMatrixRowModel, f'cmr-cmv-1-{no}')
            row.test_item = 'Visual Examination' if no == 1 else 'Visual inspection'
            row.requirement = 'No damage'
        db.commit()
    folder, _ = empty(lab)
    client = lab['client']
    enter(client)
    basis = ok(client.get(WORD))['basis']
    for no in (1, 2):
        identity = dict(group_id=f'cmg-cmv-1-{no}', row_id=f'cmr-cmv-1-{no}', step_token=str(no))
        if no == 2 and provisional_second:
            ok(client.post(DRAFTS, json=edit(**identity, result='No damage', observation='', comment='Pass',
                                              basis=basis)))
            continue
        verdict = outcome if no == 1 else 'pass'
        value = 'No damage' if verdict == 'pass' else 'Crack on side wall'
        ok(client.post(TESTED, json=done_command(no - 1, **identity)))
        seed_signed(lab, confirm(**identity, result=value, observation=value, comment=verdict.title(),
                                 basis=basis, outcome=verdict))
    if not save_body:
        return ok(client.get(BASE)), folder
    saved = ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert len(saved['plan']['targets']) == 2 and not saved['plan']['excluded']
    return saved['state'], folder


def test_generation_alone_does_not_issue_a_body_receipt_for_results_not_yet_adopted(lab):
    from backend.api import dependencies
    from backend.application.report_authoring.internal_output import verify_output
    from backend.domain.report_authoring import ReportAuthoringConflict

    client = lab['client']
    state, folder = confirmed_rows(lab, 'pass', save_body=False)
    before = _stored(lab)
    target, request = reviewed(client, state)
    ok(action(client, 'generate', state, **request))
    assert result_cells(folder / target['file_name']) == ['No damage', 'Pass']
    assert _stored(lab).outputs == before.outputs
    with lab['factory']() as session:
        service = dependencies.get_report_authoring_service(session, lab['settings'])
        with pytest.raises(ReportAuthoringConflict, match='before delivery'):
            verify_output(service.live, service.repository.get('P1'))


def test_identical_observations_only_appear_for_the_step_marked_done(lab, render):
    client = lab['client']
    state, folder = confirmed_rows(lab, 'pass', provisional_second=True)
    original = client.get(state['outputs'][-1]['download_url']).content
    view = ok(client.post(PREVIEW, json=snapshot(lab, **current(client))))
    assert view['working_copy'] and pending_cells(render.docs[-1]) == []
    target, request = reviewed(client, state)
    generated = ok(action(client, 'generate', state, **request))
    report = folder / target['file_name']
    assert generated['live']['generated_working_copy'] and watermark(report.read_bytes())
    assert client.get(generated['outputs'][-1]['download_url']).content == original
    assert not pending_cells(original)
    for data in (render.docs[-1], report.read_bytes()):
        assert pending_cells(data) == []
        assert result_cells(BytesIO(data), '1') == ['No damage', 'Pass']
        assert result_cells(BytesIO(data), '2') == ['', '']
    drafts = ok(client.get(RECOVER))['rows']
    assert all(not row.get('decision') for row in drafts)
    assert sum(bool(row.get('historical_decision')) for row in drafts) == 1


def test_corrected_failure_replaces_a_historical_pass_only_in_current_output(lab, render):
    client = lab['client']
    state, folder = confirmed_rows(lab, 'pass')
    before = client.get(state['outputs'][-1]['download_url']).content
    assert result_cells(BytesIO(before)) == ['No damage', 'Pass']
    row = ok(client.post(DRAFTS, json=edit(
        1, result='Housing cracked', observation='Housing cracked', observation_mode='result',
        comment='Fail', comment_edited=True, basis=ok(client.get(WORD))['basis'],
        base_result='No damage', base_comment='Pass')))
    assert not row['decision'] and row['historical_decision']['outcome'] == 'pass'
    step = ok(client.get('/api/projects/P1/group-completion'))['groups'][0]['steps'][0]
    assert step['finished'] and step['outcome'] == 'fail' and not step['verified_pass']
    assert not ok(client.post(PREVIEW, json=snapshot(lab, **current(client))))['working_copy']
    checked, request = reviewed(client, state)
    generated = ok(action(client, 'generate', state, **request))
    for data in (render.docs[-1], (folder / checked['file_name']).read_bytes()):
        assert not watermark(data) and not pending_cells(data)
        assert result_cells(BytesIO(data), '1') == ['Housing cracked', 'Fail']
        assert result_cells(BytesIO(data), '2') == ['No damage', 'Pass']
    assert client.get(generated['outputs'][-1]['download_url']).content == before


def test_customer_preparation_never_uses_working_copy_as_its_source(lab, monkeypatch):
    from tests.integration.test_internal_report_revision import (
        customer_request, internal_state, live_pair, retain_original_note,
    )

    retain_original_note(monkeypatch, '1. PURPOSE', 'Qualification testing.')
    legacy, path, _ = live_pair(lab, monkeypatch)
    client = lab['client']
    state = internal_state(lab)
    path.unlink()
    path.with_name(legacy['customer_outputs'][-1]['file_name']).unlink()
    checked, command = reviewed(client, state)
    assert checked['working_copy']
    generated = ok(action(client, 'generate', state, **command))
    draft = path.with_name(checked['file_name'])
    assert watermark(draft.read_bytes()) and not path.exists()
    draft.write_bytes(b'Not a customer source')
    prepared = ok(client.post(BASE + '/customer/generate', json=customer_request(generated)))
    customer = path.with_name(prepared['customer_outputs'][-1]['file_name'])
    assert customer.is_file() and not path.exists() and draft.read_bytes() == b'Not a customer source'


@pytest.mark.parametrize('outcome', ['pass', 'fail'])
def test_confirmed_group_uses_normal_name_and_keeps_true_fail(lab, render, outcome):
    client = lab['client']
    state, folder = confirmed_rows(lab, outcome)
    preview = ok(client.post(PREVIEW, json=snapshot(lab, **current(client))))
    assert not preview['working_copy'] and not watermark(render.docs[-1])
    target, request = reviewed(client, state)
    assert not target['working_copy'] and not target['exists']
    assert target['file_name'] == state['live']['file_name']
    generated = ok(action(client, 'generate', state, **request))
    assert generated['live']['generated_current'] and not generated['live']['generated_working_copy']
    report = folder / target['file_name']
    assert not watermark(report.read_bytes())
    assert pending_cells(report.read_bytes()) == []
    assert result_cells(report)[1] == outcome.title()
    assert result_cells(report) == result_cells(BytesIO(render.docs[-1]))
    before = report.read_bytes()
    ok(client.post(TESTED, json=done_command(2, 'clear', token='1', current_execution=True)))
    assert not ok(client.get(BASE))['live']['generated_current']
    incomplete, request = reviewed(client, generated)
    assert incomplete['working_copy'] and incomplete['file_name'] != report.name and not incomplete['exists']
    assert ok(client.post(PREVIEW, json=snapshot(lab, **current(client))))['working_copy']
    ok(action(client, 'generate', generated, **request))
    for data in (render.docs[-1], (folder / incomplete['file_name']).read_bytes()):
        assert watermark(data) and result_cells(BytesIO(data), '1') == ['', '']
        assert result_cells(BytesIO(data), '2') == ['No damage', 'Pass']
    row = next(r for r in ok(client.get(RECOVER))['rows'] if r['step_token'] == '1')
    assert not row['decision'] and row['historical_decision']['outcome'] == outcome
    assert row['comment'] == outcome.title() and report.read_bytes() == before


def test_working_copy_requires_fresh_explicit_overwrite_and_preserves_history(lab):
    from docx import Document

    client = lab['client']
    path = original(lab)
    state = adopt(lab)
    target, request = reviewed(client, state)
    generated = ok(action(client, 'generate', state, **request))
    draft = path.with_name(target['file_name'])
    manual = Document(draft)
    manual.add_paragraph('Manual working copy')
    manual.save(draft)
    second, request = reviewed(client, generated)
    assert second['working_copy'] and second['exists'] and second['replace_allowed']
    assert action(client, 'generate', generated, **request).status_code == 409
    assert action(client, 'generate', generated, **request, replace_sha256=second['sha256']).status_code == 409
    manual.add_paragraph('Changed after review')
    manual.save(draft)
    before = draft.read_bytes()
    assert action(client, 'generate', generated, **request, replace_sha256=second['sha256'],
                  existing_file_action='archive').status_code == 409
    assert draft.read_bytes() == before
    updated, reviewed_request = reviewed(client, generated)
    ok(action(client, 'generate', generated, **reviewed_request, replace_sha256=updated['sha256'],
              existing_file_action='archive'))
    assert draft.read_bytes() != before
    assert (path.parent.parent / 'History' / 'Report' / draft.name).read_bytes() == before


@pytest.mark.parametrize('choice', ['archive', 'overwrite'])
def test_unrecognized_namesake_needs_explicit_choice_and_preserves_exact_bytes(lab, choice):
    from docx import Document

    client = lab['client']
    state, folder = confirmed_rows(lab, 'pass')
    target, request = reviewed(client, state)
    generated = ok(action(client, 'generate', state, **request))
    path = folder / target['file_name']
    # A namesake might be a completely different document. Never import or reinterpret it.
    manual = Document()
    manual.add_paragraph('Independent operator document')
    manual.save(path)
    before = path.read_bytes()
    history = folder.parent / 'History' / 'Report'
    recovery = lab['settings'].data_dir / 'report_output_recovery'
    stored = _stored(lab)
    collision, replacement = reviewed(client, generated)
    assert collision['exists'] and collision['replace_allowed'] and collision['file_name'] == path.name
    assert not collision['candidates']
    assert path.read_bytes() == before and _stored(lab) == stored
    assert not list(history.glob('*.docx')) and not list(recovery.rglob('*.docx'))
    replacement['replace_sha256'] = collision['sha256']
    assert action(client, 'generate', generated, **replacement).status_code == 409
    assert path.read_bytes() == before
    ok(action(client, 'generate', generated, **replacement, existing_file_action=choice))
    assert result_cells(path) == ['No damage', 'Pass']
    if choice == 'archive':
        assert (history / path.name).read_bytes() == before
        assert not list(recovery.rglob('*.docx'))
    else:
        saved, = recovery.rglob('*.docx')
        assert saved.read_bytes() == before
        assert not list(history.glob('*.docx'))


def test_generation_without_current_view_cannot_replace_by_digest_alone(lab):
    path = original(lab)
    state = adopt(lab)
    client = lab['client']
    old = path.read_bytes()
    target = ok(action(client, 'inspect-output', state))
    assert target['exists'] and target['replace_allowed']
    refused = action(client, 'generate', state, request_id=str(uuid4()),
                     replace_sha256=target['sha256'], target_review=target['target_review'])
    assert refused.status_code == 409
    assert path.read_bytes() == old and _stored(lab).revision == state['revision']


def test_output_rechecks_file_identity_and_restores_unreadable_word_on_interruption(lab, monkeypatch):
    from backend.infrastructure.office.report_authoring import live_files

    folder, _ = empty(lab)
    client = lab['client']
    state = enter(client)
    target, _ = reviewed(client, state)
    path = folder / target['file_name']
    before = b'Unrecognized content kept by the operator'
    path.write_bytes(before)
    with monkeypatch.context() as patch:
        patch.setattr(live_files.LiveReportFiles, 'busy', lambda self, checked: checked == path)
        busy, _ = reviewed(client, state)
        assert busy['exists'] and not busy['replace_allowed'] and 'in use' in busy['reason']
    old, request = reviewed(client, state)
    assert old['replace_allowed']
    other = path.with_name('new.docx')
    other.write_bytes(before)
    other.replace(path)
    refused = action(client, 'generate', state, **request, replace_sha256=old['sha256'],
                     existing_file_action='archive')
    assert refused.status_code == 409 and path.read_bytes() == before

    interrupted = []

    def interrupt(target, stage, displaced):
        target.rename(displaced)
        interrupted.append(target.name)
        raise PermissionError('Simulated interruption during file replacement')

    fresh, request = reviewed(client, state)
    assert fresh['target_review'] != old['target_review']
    monkeypatch.setattr(live_files, '_swap', interrupt)
    rejected = action(client, 'generate', state, **request, replace_sha256=fresh['sha256'],
                      existing_file_action='archive')
    assert rejected.status_code == 409 and interrupted == [path.name]
    assert path.read_bytes() == before and _stored(lab).revision == state['revision']
    assert not list((folder.parent / 'History' / 'Report').glob('*.docx'))


@pytest.mark.parametrize('superseded', [False, True])
def test_unknown_generation_uses_installed_draft_receipt_even_after_edit(lab, monkeypatch, superseded):
    from sqlalchemy.exc import SQLAlchemyError
    from sqlalchemy.orm import Session
    from tests.integration.test_live_report import edit as chapter_edit

    folder, _ = empty(lab)
    client = lab['client']
    state = enter(client)
    checked, command = reviewed(client, state)
    path = folder / checked['file_name']
    assert checked['working_copy'] and not path.exists()
    assert action(client, 'generate', state, **command, receipt_only=True).status_code == 409
    assert not path.exists()
    original_commit = Session.commit

    def interrupt(session):
        if path.exists():
            raise SQLAlchemyError('Stopped after install')
        return original_commit(session)

    with monkeypatch.context() as patch:
        patch.setattr(Session, 'commit', interrupt)
        assert action(client, 'generate', state, **command).status_code == 503
    witness = path.read_bytes(), path.stat().st_mtime_ns
    if superseded:
        ok(chapter_edit(client, state, 'Another chapter'))
    receipt = ok(action(client, 'generate', state, **command, receipt_only=True))
    assert receipt['live']['checked_generation_id'] == command['request_id']
    assert receipt['live']['generated_current'] is not superseded
    assert ok(action(client, 'generate', state, **command, receipt_only=True))['revision'] == receipt['revision']
    assert (path.read_bytes(), path.stat().st_mtime_ns) == witness
