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
    BASE, WORD, RECOVER, DRAFTS, CONFIRM, _stored, begin, configured_profile,
    confirm, edit, empty, lab, ok, original, sync,
)
from tests.integration.test_worksheet_write_plan import manual
from tests.integration.test_report_revision import initial_release_draft, _selection

SAVE = BASE + '/save'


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
