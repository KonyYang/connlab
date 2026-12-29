"""A single internal DOCX and an independently rendered preview, through the public endpoints."""
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

from docx import Document
import pytest

from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixVersionModel,
)
from tests.integration.test_report_preview_api import PREVIEW, render, request
from tests.integration.test_report_save_dependencies import (
    _text, _paragraph, _sample, _gallery, _catalog, group_edit, action, FILES, _pictures, seven_photos, chapter,
)
from tests.integration.test_worksheet_adoption import (
    BASE, WORD, RECOVER, DRAFTS, CONFIRM, PLAN, _stored, begin, configured_profile,
    confirm, edit, empty, lab, ok, original, sync,
)
from tests.integration.test_worksheet_write_plan import manual
from tests.integration.test_report_revision import initial_release_draft, _selection

SAVE = BASE + '/save'


@pytest.mark.parametrize('template_state', ('missing', 'incompatible', 'damaged'))
def test_saves_existing_paragraphs_and_cells_when_template_cannot_render(lab, template_state):
    from tests.integration.test_internal_authoring import action, enter

    folder, _ = empty(lab)
    template = Document(lab['template'])
    template.add_heading('Appendix Local Notes', level=1)
    template.add_paragraph('Replace this existing paragraph')
    template.add_paragraph('Clear this existing paragraph')
    template.add_paragraph('Keep this existing paragraph')
    template.add_table(rows=1, cols=2).cell(0, 0).text = 'Observation'
    template.save(lab['template'])
    usable = lab['template'].read_bytes()
    state = enter(lab['client'])
    client = lab['client']

    def directory(saved):
        return ok(client.get(f"{BASE}/outputs/{saved['outputs'][-1]['output_id']}/chapters",
                             params={'expected_revision': saved['revision']}))['chapters']

    chapters = directory(state)
    appendix = next(chapter for chapter in chapters if chapter['title'] == 'Appendix Local Notes')
    by_text = {block.get('text'): block['id'] for block in appendix['blocks'] if block['kind'] == 'paragraph'}
    table = next(block for block in appendix['blocks'] if block['kind'] == 'table')
    purpose = next(chapter for chapter in chapters if chapter['number'] == 1)
    purpose_anchor = next(block['id'] for block in purpose['blocks'] if block['kind'] == 'paragraph')

    if template_state == 'missing':
        lab['template'].unlink()
    elif template_state == 'damaged':
        lab['template'].write_bytes(b'Damaged template package')
    else:
        template.paragraphs[0].insert_paragraph_before('A shifted template structure')
        template.save(lab['template'])

    changes = dict(expected_revision=state['revision'], chapter_id=appendix['id'], edits=[
        dict(id=by_text['Replace this existing paragraph'], text='Saved first paragraph'),
        dict(id=by_text['Clear this existing paragraph'], text=''),
        dict(id=table['id'], rows=[['Observation', 'Saved existing cell']]),
    ])
    held = dict(expected_revision=state['revision'], chapter_id=purpose['id'], edits=[
        dict(id=purpose_anchor, text='Do not publish yet\nSecond paragraph needs the template',
             paragraphs=['Do not publish yet', 'Second paragraph needs the template']),
    ])
    request = submit(snapshot(lab, dict(kind='chapter', request=changes), dict(kind='chapter', request=held)))
    saved = ok(client.post(SAVE, json=request))
    assert saved['plan']['status'] == 'partial' and saved['plan']['content_only'] is True
    assert {item['index'] for item in saved['plan']['applied']} == {0}
    assert {item['index'] for item in saved['plan']['excluded']} == {1}
    assert 'template' in saved['plan']['excluded'][0]['reason'].casefold()
    replay = ok(client.post(SAVE, json={**request, 'receipt_only': True}))
    assert replay['replayed'] and replay['plan']['content_only'] is True
    current = directory(saved['state'])
    appendix = next(chapter for chapter in current if chapter['id'] == appendix['id'])
    assert [block['text'] for block in appendix['blocks'] if block['kind'] == 'paragraph'] == [
        'Saved first paragraph', '', 'Keep this existing paragraph',
    ]
    assert next(block['rows'] for block in appendix['blocks'] if block['kind'] == 'table') == [
        ['Observation', 'Saved existing cell'],
    ]
    assert 'Second paragraph needs the template' not in str(current)
    assert not list(folder.iterdir())

    lab['template'].write_bytes(usable)
    destination = ok(action(client, 'inspect-output', saved['state']))
    ok(action(client, 'generate', saved['state'], request_id=str(uuid4()), target_review=destination['target_review']))
    report = Document(folder / destination['file_name'])
    body = [paragraph.text for paragraph in report.paragraphs]
    first = body.index('Saved first paragraph')
    assert body[first:first + 3] == ['Saved first paragraph', '', 'Keep this existing paragraph']
    assert report.tables[-1].cell(0, 1).text == 'Saved existing cell'


@pytest.mark.parametrize('template_state', ('missing', 'incompatible', 'damaged'))
def test_worksheet_keeps_ordinary_drafts_available_without_a_renderable_template(lab, template_state):
    from tests.integration.test_internal_authoring import adopt

    client = lab['client']
    path = original(lab)
    template = Document(path)
    template.paragraphs[0].text = 'Approved template wording before editing'
    template.save(lab['template'])
    usable = lab['template'].read_bytes()
    state = adopt(lab)
    path.unlink()
    current = ok(client.get(WORD))
    assert current['status'] == 'current' and current['groups']

    if template_state == 'missing':
        lab['template'].unlink()
    elif template_state == 'damaged':
        lab['template'].write_bytes(b'Damaged template package')
    else:
        template = Document(lab['template'])
        template.paragraphs[0].insert_paragraph_before('A shifted template structure')
        template.save(lab['template'])

    url = PLAN + '/check?matrix_id=cmv-1'
    checked = ok(client.get(url))
    word = checked['word']
    assert word['status'] == 'saved_content'
    assert word['groups'] == current['groups'] and word['file_name'] == current['file_name']
    assert word['basis'] and word['basis'] != current['basis']
    assert 'approved template' in word['notice']
    assert checked['drafts']['editable'] and not checked['drafts'].get('adoption')
    assert not word.get('body_receipts')
    row = edit(result='Observation recorded offline', comment='Pending', observation='', basis=word['basis'])
    saved = ok(client.post(DRAFTS, json=row))
    assert saved['version'] == 1
    pending = ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert pending['plan']['status'] == 'pending_only'
    assert pending['plan']['excluded'][0]['kind'] == 'worksheet'
    attempted = client.post(CONFIRM, json=confirm(1, basis=word['basis'], result='No damage'))
    assert attempted.status_code == 409
    for drafts in (ok(client.get(url))['drafts'], ok(client.get(RECOVER))):
        assert len(drafts['rows']) == 1 and not drafts.get('adoption')
        stored = drafts['rows'][0]
        assert stored['result'] == row['result'] and stored['comment'] == row['comment']
        assert stored['version'] == saved['version'] and not stored['decision'] and not stored.get('word_state')
    assert _stored(lab).revision == state['revision'] and not path.exists()

    lab['template'].write_bytes(usable)
    resumed = ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert resumed['plan']['targets'][0]['body_only'] and not resumed['plan'].get('content_only')
    restored = ok(client.get(WORD))
    assert restored['status'] == 'current'
    assert restored['groups'][0]['rows'][0][-2:] == [row['result'], row['comment']]
    assert not ok(client.get(RECOVER))['rows'][0]['decision'] and not path.exists()


def snapshot(lab, *edits, **overrides):
    state = _stored(lab)
    ticket = {}
    if state.outputs:
        adoption = ok(lab['client'].get(RECOVER)).get('adoption') or {}
        ticket = dict(token=adoption.get('token', ''), worksheet_review=adoption.get('worksheet_review', ''))
        if (state.live or {}).get('preparing'):
            ticket['creation_review'] = sync(lab['client'])['live'].get('creation_review', '')
    return request(lab, 'save', chapters=list(edits), **ticket) | overrides


def submit(body, **extra):
    return dict(body, request_id=str(uuid4())) | extra


def package(data):
    with ZipFile(BytesIO(data)) as z:
        return {key: z.read(key) for key in z.namelist()}


@pytest.mark.parametrize('matrix,prepared', [(True, True), (False, True), (False, False)])
def test_empty_stage_preview_is_private_create_once_then_reopen(lab, render, matrix, prepared):
    folder, _ = empty(lab)
    client = lab['client']
    if not matrix:
        with lab['factory']() as db:
            db.get(ConfirmedMatrixVersionModel, 'cmv-1').is_active_authority = False
            db.commit()
    if prepared:
        begin(client)
    body = request(lab, 'save', matrix_id='cmv-1' if matrix else None)
    before = _stored(lab)
    view = ok(client.post(PREVIEW, json=body))
    assert not list(folder.iterdir()) and _stored(lab) == before and view['action'] == 'create'
    operation = submit(body, plan_id=view['plan_id'])
    result = ok(client.post(SAVE, json=operation))
    path = folder / result['state']['live']['file_name']
    assert result['state']['live']['status'] == 'current'
    assert package(path.read_bytes()) == package(render.docs[-1])
    saved = path.stat().st_mtime_ns, _stored(lab)
    assert ok(client.post(SAVE, json=operation))['replayed']
    current = sync(client)
    assert current['revision'] == result['state']['revision']
    response = ok(client.post(SAVE, json=submit(request(lab, 'save', matrix_id=body['matrix_id']))))
    assert response['plan']['status'] == 'unchanged'
    assert (path.stat().st_mtime_ns, _stored(lab)) == saved


def test_no_matching_targets_still_create(lab):
    folder, _ = empty(lab)
    client = lab['client']
    begin(client)
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '43'
        db.commit()
    ok(client.post(CONFIRM, json=confirm(step_token='43')))
    result = ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert result['plan']['status'] == 'partial' and not result['plan']['targets']
    assert (folder / result['state']['live']['file_name']).is_file()


def test_combined_save_preserves_missing_photo_and_adopts_only_confirmed_rows(lab, monkeypatch, render):
    folder, _ = empty(lab)
    client = lab['client']
    _catalog(lab, monkeypatch)
    state = begin(client)
    ok(client.post(CONFIRM, json=confirm(result='No damage')))
    purpose = _text(client, state, 1, 'Joint purpose.')
    sample = _sample(client, state, [_paragraph(client, state)], [_gallery(0, 'Lost')], FILES[:1])
    sample['files'][0].pop('content')
    equipment = action('equipment', dict(expected_revision=state['revision'], report_ids=['DG-L-0002'],
                                         expected_sha256=state['outputs'][-1]['artifact']['sha256']))
    group = group_edit(client, state, [_gallery(0, 'Setup')], FILES[1:2])
    body = snapshot(lab, purpose, sample, equipment, group)
    before = _stored(lab)
    preview = ok(client.post(PREVIEW, json=body))
    assert ok(client.post(PREVIEW+'/validate', json=dict(body, input_id=preview['input_id'])))['valid']
    assert _stored(lab) == before and not list(folder.iterdir())
    result = ok(client.post(SAVE, json=submit(body, plan_id=preview['plan_id'])))
    plan = result['plan']
    assert plan['status'] == 'partial' and {p['index'] for p in plan['applied']} == set(range(4))
    assert any(p.get('index') == 1 and p.get('photo_group') == 1 for p in plan['excluded'])
    path = folder / result['state']['live']['file_name']
    assert package(path.read_bytes()) == package(render.docs[-1])
    doc = Document(path)
    assert {'Received lot A.', 'Joint purpose.'} <= {p.text for p in doc.paragraphs}
    assert {'No damage', 'DG-L-0002'} <= {c.text for t in doc.tables for c in t._cells}
    assert _pictures(doc) == [FILES[1][1]]
    assert ok(client.get(RECOVER))['rows'][0]['word_state'] == 'written'
    assert len(_stored(lab).outputs) == len(before.outputs) + 1
    assert not _stored(lab).customer_outputs and not _stored(lab).delivery


def test_preview_keeps_previously_confirmed_targets_when_editing_another_step(lab, render):
    from tests.integration.test_report_incremental_save import acknowledged, after_preview
    from tests.integration.test_worksheet_batch import scope
    folder, _ = empty(lab)
    client = lab['client']
    scope(lab)
    begin(client)
    for step in ('1', '10(a)', '10(b)'):
        ok(client.post(CONFIRM, json=confirm(step_token=step, result='No damage')))
    state = ok(client.post(SAVE, json=submit(snapshot(lab))))['state']
    path = folder / state['live']['file_name']
    basis = ok(client.get(WORD))['basis']

    def revise(step, version, text):
        req = edit(version, step_token=step, result=text, comment='Fail', observation=text,
                   observation_mode='result', basis=basis, base_result='No damage', base_comment='Pass')
        return acknowledged(ok(client.post(DRAFTS, json=req)), req)

    revise('1', 1, 'Surface scratch')
    revise('10(b)', 1, 'First version')
    view = ok(client.post(PREVIEW, json=snapshot(lab)))
    assert len(view['targets']) == 2 and all(t['previous_confirmation'] for t in view['targets'])
    latest = 'Revised!\nFinal line'
    proof = revise('10(b)', 2, latest)
    op = submit(snapshot(lab), replan=after_preview(view, proof))
    plan = ok(client.post(SAVE, json=op))['plan']
    assert plan['replaces_plan_id'] == view['plan_id']
    assert all(t['previous_confirmation'] and t['body_only'] for t in plan['targets'])
    assert result_cells(path, '1') == ['Surface scratch', 'Fail']
    assert result_cells(path, '10(a)') == ['No damage', 'Pass']
    assert result_cells(path, '10(b)') == [latest, 'Fail']


def test_verified_human_result_no_word_version_or_new_signature(lab):
    path, base = manual(lab)
    client = lab['client']
    signed = ok(client.post(CONFIRM, json=confirm(result='No detriment', **base)))
    old = path.read_bytes(), path.stat().st_mtime_ns, _stored(lab).outputs[-1]['output_id']
    result = ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert result['plan']['status'] == 'verify_only'
    row = ok(client.get(RECOVER))['rows'][0]
    assert row['word_state'] == 'written' and row['decision'] == signed['decision']
    assert old == (path.read_bytes(), path.stat().st_mtime_ns, _stored(lab).outputs[-1]['output_id'])


def test_current_save_from_another_section_requires_same_authority_but_not_mounted_table(lab, render):
    path = original(lab)
    client = lab['client']
    ok(client.post(CONFIRM, json=confirm(basis=ok(client.get(WORD))['basis'])))
    body = snapshot(lab)
    assert body['token']
    preview = ok(client.post(PREVIEW, json=body))
    plan = ok(client.post(SAVE, json=submit(body, plan_id=preview['plan_id'], token='')))['plan']
    assert plan['targets'] and plan['plan_id'] == preview['plan_id']
    assert package(path.read_bytes()) == package(render.docs[-1])


def test_missing_chapters_and_incomplete_equipment_or_revision_do_not_veto_text(lab):
    from tests.integration.test_report_authoring_api import docx_bytes
    path = original(lab)
    doc = Document(BytesIO(docx_bytes('DL-2026-05-001')))
    doc.add_paragraph('1. PURPOSE')
    doc.add_paragraph('Before.')
    doc.save(path)
    client = lab['client']
    state = sync(client)
    rev = state['revision']
    missing = [action('chapter', dict(chapter_id=f'missing-{i}', expected_revision=rev,
                      edits=[dict(id='missing', text='Unknown')])) for i in range(9)]
    invalid = [action('revision', dict(_selection(state), mode='initial', revision_date='', description='')),
               action('equipment', dict(expected_revision=rev, report_ids=[]))]
    body = snapshot(lab, *missing, *invalid, _text(client, state, 1, 'After.'))
    result = ok(client.post(SAVE, json=submit(body)))
    assert {item['index'] for item in result['plan']['excluded']} == set(range(11))
    assert Document(path).paragraphs[-1].text == 'After.'
    assert not result['state']['customer_outputs'] and not result['state']['delivery']


def test_no_release_or_renaming_on_joint_initial_revision(lab, initial_release_draft, render):
    path, _, state = initial_release_draft
    client = lab['client']
    revision = action('revision', dict(_selection(state), mode='initial', description='Original Release',
                                       revision_date='2026-12-03'))
    body = snapshot(lab, _text(client, state, 1, 'Editable purpose.'), revision)
    view = ok(client.post(PREVIEW, json=body))
    result = ok(client.post(SAVE, json=submit(body, plan_id=view['plan_id'])))
    assert len(result['plan']['applied']) == 2
    assert not result['state']['live']['issued'] and not result['state']['delivery']
    assert 'Original Release' in Document(path)._element.xml
    assert package(path.read_bytes()) == package(render.docs[-1])


def test_two_real_groups_publish_together_with_photos_once(lab, render):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
    from tests.integration.test_report_group_photos import upload_plan
    folder, _ = empty(lab)
    with lab['factory']() as db:
        row = db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-2')
        row.test_item, row.requirement = 'Visual Examination', 'No damage'
        db.commit()
    client = lab['client']
    state = begin(client)
    edits = [_text(client, state, 1, 'Two groups.')]
    for step in state['context']['steps']:
        identity = {k: step[k] for k in ('group_id', 'row_id', 'step_token')}
        ok(client.post(CONFIRM, json=confirm(**identity, result='No damage')))
        photo = group_edit(client, state, upload_plan(), FILES)
        photo['request']['group_id'] = step['group_id']
        edits.append(photo)
    body = snapshot(lab, *edits)
    preview = ok(client.post(PREVIEW, json=body))
    result = ok(client.post(SAVE, json=submit(body, plan_id=preview['plan_id'])))
    assert len(result['plan']['targets']) == 2 and len(result['plan']['applied']) == 3
    saved = result['state']
    assert len(saved['outputs']) == len(state['outputs']) + 1
    path = folder / saved['live']['file_name']
    assert len(Document(path).inline_shapes) == 6
    assert package(path.read_bytes()) == package(render.docs[-1])
    assert [row['word_state'] for row in ok(client.get(RECOVER))['rows']] == ['written'] * 2


def test_existing_list_of_seven_then_resupply_missing_eighth_in_a_new_save(lab, seven_photos, render):
    state, path, change, upload = seven_photos
    client = lab['client']
    text = 'See Figures 1, 3 and 7.'
    note = action('chapter', dict(expected_revision=state['revision'], chapter_id=chapter(client, state, 3)['id'],
                                  edits=[_paragraph(client, state, text)]))
    before = _pictures(Document(path))
    partial = ok(client.post(SAVE, json=submit(snapshot(lab, note, change))))
    assert partial['plan']['status'] == 'partial'
    assert text in Document(path)._element.xml and _pictures(Document(path)) == before
    saved = partial['state']
    groups = chapter(client, saved)['result_photos'][0]['photo_plan']['groups']
    retry = group_edit(client, saved, [*groups, _gallery(0, 'Extra')])
    retry['files'] = [dict(change['files'][0], content=upload)]
    request = snapshot(lab, retry)
    view = ok(client.post(PREVIEW, json=request))
    assert view['status'] == 'ready', view['excluded']
    outcome = ok(client.post(SAVE, json=submit(request, plan_id=view['plan_id'])))
    assert not outcome['plan']['excluded']
    assert package(path.read_bytes()) == package(render.docs[-1])
    doc = Document(path)
    assert text in doc._element.xml and len(doc.inline_shapes) == 8
    assert _pictures(doc)[:7] == before
    # A move within a compound citation is not an append, and cannot be guessed.
    saved = outcome['state']
    groups = chapter(client, saved)['result_photos'][0]['photo_plan']['groups']
    groups[0]['photos'].reverse()
    before = path.read_bytes()
    conflict = ok(client.post(SAVE, json=submit(snapshot(lab, group_edit(client, saved, groups)))))
    assert conflict['plan']['status'] == 'pending_only' and path.read_bytes() == before


# B3-B.1. An internal document records the author's words, never a synthetic attestation.
def result_cells(path, token='1'):
    return next([c.text for c in r.cells[4:]] for table in Document(path).tables if len(table.columns) == 6
                for r in table.rows[1:] if r.cells[0].text == token)


@pytest.mark.parametrize('result,comment', [
    ('No dertriment', 'Pass'), ('20N~30N', 'Pass'), ('12.35 mΩ\nΔR ≤ 0.17 mΩ', 'Ref.'),
    ('', 'N/A'), ('Custom ① & #', ''), ('Scratch', 'Accept.'), ('', 'Pending'), ('Damage', 'Fail'),
])
def test_user_text_preview_write_reopen_without_attestation(lab, render, result, comment):
    from tests.integration.test_worksheet_adoption import coverage
    path = original(lab)
    client = lab['client']
    original_bytes = path.read_bytes()
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(result=result, comment=comment, observation='', basis=basis)))
    body = snapshot(lab)
    preview = ok(client.post(PREVIEW, json=body))
    assert path.read_bytes() == original_bytes
    assert result_cells(BytesIO(render.docs[-1])) == [result, comment]
    operation = submit(body, plan_id=preview['plan_id'])
    saved = ok(client.post(SAVE, json=operation))
    assert saved['plan']['status'] == 'ready' and not saved['plan']['excluded']
    assert saved['plan']['body_review']
    assert ok(client.post(SAVE, json=operation))['replayed']
    assert result_cells(path) == [result, comment] and package(path.read_bytes()) == package(render.docs[-1])
    evidence = _stored(lab).outputs[-1]['evidence']
    assert not evidence.get('worksheet_rows') and evidence['worksheet_body'][0]['version'] == 1
    sync(client)
    row = ok(client.get(RECOVER))['rows'][0]
    assert row['body_written'] and not row['decision'] and not coverage(client)['applied_result_ids']
    assert row['base_result'] == result and row['base_comment'] == comment
    assert ok(client.post(SAVE, json=submit(snapshot(lab))))['plan']['status'] == 'unchanged'


def test_body_manual_one_column_clear_and_external_collision(lab):
    path, base = manual(lab)
    client = lab['client']
    ok(client.post(DRAFTS, json=edit(result='', comment='Pass', observation='', **base)))
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert result_cells(path) == ['', 'Pass']
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(1, basis=basis, base_comment='Pass', result='', comment='Ref.', observation='')))
    doc = Document(path)
    next(t for t in doc.tables if len(t.columns) == 6).cell(1, 5).text = 'External'
    doc.save(path)
    sync(client)
    plan = ok(client.post(SAVE, json=submit(snapshot(lab))))['plan']
    assert plan['status'] == 'pending_only' and result_cells(path) == ['', 'External']
    # Show the actual protected Word cells, not the draft's stale base.
    rejected = next(i for i in plan['excluded'] if i['kind'] == 'worksheet')
    assert rejected['word_value'] == {'result': '', 'comment': 'External'}
    assert rejected['draft_value'] == {'result': '', 'comment': 'Ref.'}
    assert not plan['targets']


@pytest.mark.parametrize('legacy', [False, True])
def test_undo_before_creation_retains_only_previously_adopted_body(lab, render, legacy):
    import json
    from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel
    from tests.integration.test_worksheet_batch import BATCH, scope, prepare
    from tests.integration.test_worksheet_write_plan import _accept, _undo
    folder, _ = empty(lab)
    client = lab['client']
    scope(lab)
    begin(client)
    token = ok(client.get(RECOVER))['review_token']
    for action, step in (('save', '1'), ('suggest', '10(a)')):
        assert len(ok(client.post(BATCH, json=prepare(token, action, (step,))))['rows']) == 1
    if legacy:
        # Plain pre-B3-B.1 autosave, before column intent was recorded.
        with lab['factory']() as db:
            record = db.query(ResultsWorksheetRevisionModel).filter_by(step_token='1').one()
            old = json.loads(record.payload_json)
            old.pop('body_fields')
            record.payload_json = json.dumps(old)
            db.commit()
    request = dict(_accept(token), group_accept=True)
    for row in request['rows'][:2]:
        row['expected_version'] = 1
    signed = ok(client.post(BATCH, json=request))
    assert len(signed['rows']) == 3
    ok(client.post(BATCH, json=_undo(request, signed)))
    assert not any(r['decision'] for r in ok(client.get(RECOVER))['rows'])
    body = snapshot(lab)
    preview = ok(client.post(PREVIEW, json=body))
    state = ok(client.post(SAVE, json=submit(body, plan_id=preview['plan_id'])))['state']
    path = folder / state['live']['file_name']
    for doc in (BytesIO(render.docs[-1]), path):
        assert [result_cells(doc, s) for s in ('1', '10(a)', '10(b)')] == [
            ['No damage', 'Pass'], ['No damage', 'Pass'], ['', '']]
    rows = ok(client.get(RECOVER))['rows']
    assert sum(bool(r.get('body_written')) for r in rows) == 2 and not any(r['decision'] for r in rows)


@pytest.mark.parametrize('source', ['typed', 'group', 'fill'])
def test_body_fill_then_group_verify_unchanged_doc(lab, source):
    from tests.integration.test_worksheet_batch import BATCH, scope, prepare
    from tests.integration.test_worksheet_write_plan import _accept
    folder, _ = empty(lab)
    client = lab['client']
    scope(lab)
    begin(client)
    token = ok(client.get(RECOVER))['review_token']
    batch = prepare(token, 'save' if source == 'typed' else 'suggest')
    assert len(ok(client.post(BATCH, json=batch))['rows']) == 3
    state = ok(client.post(SAVE, json=submit(snapshot(lab))))['state']
    path = folder / state['live']['file_name']
    assert all(result_cells(path, t) == ['No damage', 'Pass'] for t in ('1', '10(a)', '10(b)'))
    drafts = ok(client.get(RECOVER))
    assert all(r['body_written'] and not r['decision'] for r in drafts['rows'])
    before = path.read_bytes(), path.stat().st_mtime_ns
    request = dict(_accept(drafts['review_token'], version=1), group_accept=True)
    if source == 'fill':
        request = dict(prepare(drafts['review_token'], 'confirm', version=1), confirmed_by='Engineer')
    basis = ok(client.get(WORD))['basis']
    for row in request['rows']:
        row.update(basis=basis, base_result='No damage', base_comment='Pass')
    verified = ok(client.post(BATCH, json=request))
    assert len(verified['rows']) == 3 and not verified['skipped']
    if source == 'typed':
        from tests.integration.test_worksheet_write_plan import _undo
        assert len(ok(client.post(BATCH, json=_undo(request, verified)))['rows']) == 3
        drafts = ok(client.get(RECOVER))
        assert all(r['body_written'] and not r['decision'] for r in drafts['rows'])
        return
    assert ok(client.post(SAVE, json=submit(snapshot(lab))))['plan']['status'] == 'verify_only'
    assert before == (path.read_bytes(), path.stat().st_mtime_ns)
    assert all(r['decision'] and r['word_state'] == 'written' for r in ok(client.get(RECOVER))['rows'])


def test_body_changed_after_confirmation_never_uses_previous_credit(lab):
    from tests.integration.test_worksheet_adoption import coverage
    client = lab['client']
    path = original(lab)
    ok(client.post(CONFIRM, json=confirm(basis=ok(client.get(WORD))['basis'], result='No damage')))
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert coverage(client)['applied_result_ids']
    ok(client.post(DRAFTS, json=edit(1, basis=ok(client.get(WORD))['basis'], base_result='No damage',
                                     base_comment='Pass', result='Damage', comment='Fail')))
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert result_cells(path) == ['Damage', 'Fail']
    assert not coverage(client)['applied_result_ids']
    current = ok(client.get(RECOVER))['rows'][0]
    assert current['body_written'] and not current['decision']
    assert _stored(lab).outputs[-2]['evidence']['worksheet_rows']


def test_unsigned_word_pass_never_clears_release_checks_or_stale_edits(lab):
    from tests.integration.test_report_conclusion_consistency import with_conclusion, chapter, customer_request, SUCCESS
    from tests.integration.test_worksheet_adoption import review
    client = lab['client']
    with_conclusion(lab)
    loaded = snapshot(lab, worksheet_versions=[])
    row = edit(result='No damage', comment='Pass', observation='', basis=ok(client.get(WORD))['basis'])
    ok(client.post(DRAFTS, json=row))
    assert client.post(SAVE, json=submit(loaded)).status_code == 409
    saved = ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert saved['plan']['status'] == 'ready' and saved['plan']['issues']
    assert saved['plan']['body_conflicts'] == []
    chapter_two = chapter(client)
    assert chapter_two['blocks'][0]['text'] == SUCCESS and chapter_two['conclusion_conflict']
    assert any(i['step_token'] == '1' for i in chapter_two['result_issues'])
    assert 'worksheet_review' in {i['code'] for i in review(lab)['findings']}
    assert 'conclusion_conflict' in {i['code'] for i in ok(client.get(BASE + '/delivery'))['issues']}
    response = client.post(BASE + '/customer/generate', json=customer_request(sync(client)))
    assert response.status_code == 409 and 'Chapter 2' in response.text


def test_fail_text_warns_on_composed_preview_save_and_reopen_without_credit(lab, render):
    from tests.integration.test_report_conclusion_consistency import SUCCESS
    from tests.integration.test_worksheet_batch import scope
    folder, _ = empty(lab)
    client = lab['client']
    scope(lab)
    state = begin(client)
    for token, comment in [('10(a)', 'Pass'), ('10(b)', 'Fail')]:
        ok(client.post(DRAFTS, json=edit(step_token=token, result='20N~50N', comment=comment, observation='')))
    body = snapshot(lab, _text(client, state, 2, SUCCESS))
    preview = ok(client.post(PREVIEW, json=body))
    assert not list(folder.iterdir()) and preview['status'] == 'ready'
    assert result_cells(BytesIO(render.docs[-1]), '10(b)') == ['20N~50N', 'Fail']
    warning, = preview['body_conflicts']
    assert warning == dict(group_id='cmg-cmv-1-1', row_id='cmr-cmv-1-1', group_label='G1',
                           step_token='10(b)', reason=warning['reason'])
    assert 'Chapter 2' in warning['reason'] and 'Fail' in warning['reason']
    saved = ok(client.post(SAVE, json=submit(body, plan_id=preview['plan_id'])))
    assert saved['plan']['status'] == 'ready' and not saved['plan']['excluded']
    assert saved['plan']['body_conflicts'] == [warning]
    path = folder / saved['state']['live']['file_name']
    assert package(path.read_bytes()) == package(render.docs[-1])
    state = sync(client)
    conclusions = chapter(client, state, 2)
    assert conclusions['blocks'][0]['text'] == SUCCESS and conclusions['body_conflicts'] == [warning]
    assert not any(row['decision'] for row in ok(client.get(RECOVER))['rows'])
    assert not any(row['applied_result_ids'] for row in ok(client.get(BASE + '/coverage'))['rows'])
    assert 'conclusion_conflict' in {item['code'] for item in ok(client.get(BASE + '/delivery'))['issues']}
    unchanged = snapshot(lab)
    assert ok(client.post(PREVIEW, json=unchanged))['body_conflicts'] == [warning]
    again = ok(client.post(SAVE, json=submit(unchanged)))['plan']
    assert again['status'] == 'unchanged' and again['body_conflicts'] == [warning]
    corrected = snapshot(lab, _text(client, state, 2, 'Group G1 / Step 10(a) passed. Step 10(b) failed.'))
    assert ok(client.post(PREVIEW, json=corrected))['body_conflicts'] == []
    assert not ok(client.post(SAVE, json=submit(corrected)))['plan']['body_conflicts']
    assert result_cells(path, '10(b)') == ['20N~50N', 'Fail']


@pytest.mark.parametrize('conclusion,verdict,expected', [
    ('The samples successfully completed the tested items and met the specified requirements.', 'Fail', True),
    ('Group G1 / Step 1 was successful.', 'FAIL.', True),
    ('Group G2 passed.', 'Fail', False),
    ('The following steps met the requirements: Group G1 / Step 1.', 'Fail', True),
    ('The samples successfully completed the tested items (Group G2 / Step 2) and met the requirements.',
     'Fail', False),
    ('The samples did not meet the requirements.', 'Fail', False),
    ('Review in progress.', 'Fail', False),
    ('All test items passed.', 'No failure', False),
])
def test_fail_text_in_manual_word_is_compared_only_to_applicable_success(lab, conclusion, verdict, expected):
    path = original(lab)
    doc = Document(path)
    heading = next(p for p in doc.paragraphs if p.text.startswith('6. TEST'))
    heading.insert_paragraph_before('2. CONCLUSIONS')
    heading.insert_paragraph_before(conclusion)
    row = next(table for table in doc.tables if len(table.columns) == 6).rows[1]
    row.cells[4].text, row.cells[5].text = '20N~50N', verdict
    doc.save(path)
    before = path.read_bytes()
    client = lab['client']
    state = sync(client)
    warnings = chapter(client, state, 2)['body_conflicts']
    assert [item['step_token'] for item in warnings] == (['1'] if expected else [])
    saved = ok(client.post(SAVE, json=submit(snapshot(lab))))['plan']
    assert saved['body_conflicts'] == warnings and saved['status'] == 'unchanged'
    assert not ok(client.get(RECOVER))['rows'] and path.read_bytes() == before


def test_partial_manual_word_row_is_not_a_batch_attestation(lab):
    from tests.integration.test_worksheet_batch import BATCH, scope
    from tests.integration.test_worksheet_write_plan import _accept
    folder, _ = empty(lab)
    scope(lab)
    client = lab['client']
    begin(client)
    state = ok(client.post(SAVE, json=submit(snapshot(lab))))['state']
    path = folder / state['live']['file_name']
    document = Document(path)
    next(table for table in document.tables if len(table.columns) == 6).cell(1, 4).text = 'No damage'
    document.save(path)
    sync(client)
    ok(client.post(DRAFTS, json=edit(result='No damage', base_result='No damage', observation='No damage',
                                     observation_mode='result', basis=ok(client.get(WORD))['basis'])))
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert result_cells(path) == ['No damage', 'Pass']
    drafts = ok(client.get(RECOVER))
    request = dict(_accept(drafts['review_token'], ['1'], version=1), group_accept=True)
    request['rows'][0].update(basis=ok(client.get(WORD))['basis'], base_result='No damage', base_comment='Pass')
    reply = ok(client.post(BATCH, json=request))
    assert not reply['rows'] and reply['skipped']
    assert drafts['rows'][0]['body_manual']
    assert not ok(client.get(RECOVER))['rows'][0]['decision']


def test_manual_llcr_text_retires_only_same_step_until_dataset_reapplied():
    from types import SimpleNamespace
    from backend.application.report_authoring.llcr_projection import word_coverage
    from tests.unit.test_result_dataset_repository import _dataset
    dataset = _dataset('test', 1)
    applied = dict(operation='llcr_update', evidence=dict(dataset_revision_id='test'))
    targets = [dict(group_id='G', row_id='R', step_token=token) for token in ('1(a)', '1(b)')]
    projected = [dict(result_id=t['step_token'], target=t) for t in targets]
    changes = dict(operation='incremental_save', evidence=dict(worksheet_body=[dict(targets[0], comment='Fail')]))
    state = SimpleNamespace(results=[], outputs=[applied, changes])
    assert word_coverage(state, dataset, projected, None, []) == (['1(b)'], {}, ())
    state.outputs.append(applied)
    assert word_coverage(state, dataset, projected, None, []) == (['1(a)', '1(b)'], {}, ())


def test_withdraw_before_word_save_keeps_the_engineers_unwritten_changes(lab):
    from tests.integration.test_worksheet_batch import BATCH
    from tests.integration.test_worksheet_adoption import coverage
    client = lab['client']
    path = original(lab)
    ok(client.post(CONFIRM, json=confirm(basis=ok(client.get(WORD))['basis'], result='No damage')))
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    values = dict(basis=ok(client.get(WORD))['basis'], base_result='No damage', base_comment='Pass',
                  result='Cracked housing', comment='Fail', observation='Cracked housing', observation_mode='result')
    ok(client.post(CONFIRM, json=confirm(1, outcome='fail', **values)))
    drafts = ok(client.get(RECOVER))
    request = dict(batch_id=str(uuid4()), action='revoke', confirmed_by='Engineer',
                   review_token=drafts['review_token'], rows=[edit(2, **values)])
    assert ok(client.post(BATCH, json=request))['rows'][0]['revocation']
    saved = ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert saved['plan']['status'] == 'ready' and saved['plan']['targets'][0]['body_only']
    assert result_cells(path) == ['Cracked housing', 'Fail']
    assert not coverage(client)['applied_result_ids']


def test_signed_single_column_na_keeps_text_without_an_adoption_receipt(lab):
    from tests.integration.test_worksheet_adoption import coverage
    path = original(lab)
    client = lab['client']
    ok(client.post(CONFIRM, json=confirm(result='', comment='N/A', observation='No tested pins in this group',
                                         outcome='not_applicable', basis=ok(client.get(WORD))['basis'])))
    reply = ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert reply['plan']['status'] == 'ready' and result_cells(path) == ['', 'N/A']
    assert reply['plan']['targets'][0]['body_only']
    assert not coverage(client)['applied_result_ids']
    assert ok(client.post(SAVE, json=submit(snapshot(lab))))['plan']['status'] == 'unchanged'


@pytest.mark.parametrize('kind', ['external_reference', 'linked_temperature'])
def test_replacing_result_text_does_not_release_retained_customer_region(kind):
    from types import SimpleNamespace
    from backend.application.report_authoring.service import ReportAuthoringService
    step = dict(group_id='G1', row_id='R1', step_token='2')
    retained = dict(result_id='A', kind=kind, target=step, data=dict(adoption=dict(customer_reference_allowed=False)))
    initial = dict(operation='result_update', evidence={'result_id': 'A'})
    changed = dict(operation='incremental_save', evidence=dict(worksheet_body=[dict(step, comment='Fail')]))
    state = SimpleNamespace(results=[retained], outputs=[initial, changed])
    service = SimpleNamespace(active_result_ids=ReportAuthoringService.active_result_ids,
                              _confirmed_result=lambda *_: retained)
    assert not service.active_result_ids(state)
    with pytest.raises(ValueError, match='customer disclosure permission'):
        ReportAuthoringService._customer_results(service, state, {}, None, [], reviewed=True)
