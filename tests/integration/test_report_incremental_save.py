"""After a preview only acknowledged edits in the same editor can refresh its scope."""
from io import BytesIO
from uuid import uuid4

from docx import Document
import pytest

from tests.integration.test_report_save_dependencies import galleries
from tests.integration.test_incremental_report_save import (
    DRAFTS, PREVIEW, SAVE, WORD, _stored, _text, begin, edit, empty, lab, ok, original,
    render, result_cells, snapshot, submit, sync,
)


def acknowledged(row, request):
    fields = ('group_id', 'row_id', 'step_token', 'version')
    return dict({k: row[k] for k in fields}, request_id=request['request_id'])


def after_preview(view, *edits):
    return dict(plan_id=view['plan_id'], guard=view['save_guard'], edits=list(edits))


def test_edit_after_preview_saves_latest_once_without_render_or_attestation(lab, render):
    path = original(lab)
    client = lab['client']
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(result='20N~30N', comment='Pass', observation='', basis=basis)))
    view = ok(client.post(PREVIEW, json=snapshot(lab)))
    assert result_cells(BytesIO(render.docs[-1])) == ['20N~30N', 'Pass']
    proof = []
    for version, comment in enumerate(('Pass', 'Fail'), 1):
        req = edit(version, result='20N~50N', comment=comment, observation='', basis=basis)
        proof.append(acknowledged(ok(client.post(DRAFTS, json=req)), req))
    body = snapshot(lab, token='')  # Chapter 6 unmounted after a switch
    op = submit(body, replan=after_preview(view, *proof))
    answer = ok(client.post(SAVE, json=op))
    assert answer['plan']['replaces_plan_id'] == view['plan_id'] != answer['plan']['plan_id']
    assert result_cells(path) == ['20N~50N', 'Fail']
    assert answer['plan']['targets'][0]['body_only'] and not answer['plan']['excluded']
    revision = _stored(lab).revision
    assert ok(client.post(SAVE, json=op))['replayed']
    assert _stored(lab).revision == revision and len(render.docs) == 1


@pytest.mark.parametrize('change', ['foreign', 'gap', 'forged-gap', 'wrong-id', 'old-guard', 'external', 'old-exact'])
def test_edit_after_preview_cannot_adopt_other_writes(lab, render, change):
    path = original(lab)
    client = lab['client']
    basis = ok(client.get(WORD))['basis']
    view = ok(client.post(PREVIEW, json=snapshot(lab)))
    intermediate = change in ('gap', 'forged-gap')
    if intermediate:
        ok(client.post(DRAFTS, json=edit(basis=basis)))
    req = edit(int(intermediate), result='20N~50N', comment='Fail', observation='', basis=basis)
    proof = acknowledged(ok(client.post(DRAFTS, json=req)), req)
    body = snapshot(lab)
    if change == 'external':
        doc = Document(path)
        doc.add_paragraph('Edited outside this report window')
        doc.save(path)
    if change == 'wrong-id':
        proof['request_id'] = str(uuid4())
    op = submit(body, replan=after_preview(view, *([] if change == 'foreign' else [proof])))
    if change == 'forged-gap':
        op['replan']['edits'].insert(0, dict(proof, version=1, request_id=str(uuid4())))
    if change == 'old-guard':
        op['replan']['plan_id'] = '0' * 64
    if change == 'old-exact':
        op = submit(body, plan_id=view['plan_id'])
    before = path.read_bytes(), _stored(lab).revision
    assert client.post(SAVE, json=op).status_code == 409
    assert (path.read_bytes(), _stored(lab).revision) == before and len(render.docs) == 1


def test_preview_then_add_purpose_and_create_without_word_render(lab, render):
    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    view = ok(client.post(PREVIEW, json=snapshot(lab)))
    text = 'New wording without a second preview'
    current = snapshot(lab, _text(client, state, 1, text))
    result = ok(client.post(SAVE, json=submit(current, replan=after_preview(view))))
    assert len(render.docs) == 1
    assert any(text in p.text for p in Document(folder/result['state']['live']['file_name']).paragraphs)


def test_other_window_confirmed_legacy_llcr_dataset_invalidates_preview(lab, render):
    from tests.integration.test_report_batch_llcr_api import BASE, seed_llcr
    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    before = _stored(lab).revision
    view = ok(client.post(PREVIEW, json=snapshot(lab)))
    dataset = seed_llcr(lab)
    assert ok(client.get(BASE + '/coverage'))['llcr_dataset']['dataset_id'] == dataset.dataset_id
    purpose = _text(client, state, 1, 'Revised purpose after preview.')
    request = submit(snapshot(lab, purpose), replan=after_preview(view))
    assert client.post(SAVE, json=request).status_code == 409
    assert _stored(lab).revision == before
    assert not (folder / state['live']['file_name']).exists()


def test_preview_multiple_purpose_paragraphs_then_edit_a_later_worksheet_cell(lab, render):
    path = original(lab)
    doc = Document(path)
    heading = next(p for p in doc.paragraphs if p.text == '6. TEST RESULTS')
    for text in ('1. PURPOSE', 'Original purpose.'):
        heading.insert_paragraph_before(text)
    doc.save(path)
    client = lab['client']
    purpose = _text(client, sync(client), 1, 'First paragraph.', 'Second paragraph.')
    basis = ok(client.get(WORD))['basis']
    view = ok(client.post(PREVIEW, json=snapshot(lab, purpose)))
    assert any(item.get('block_remap') for item in view['applied'])
    req = edit(result='20N~50N', comment='Fail', observation='', basis=basis)
    proof = acknowledged(ok(client.post(DRAFTS, json=req)), req)
    request = submit(snapshot(lab, purpose), replan=after_preview(view, proof))
    ok(client.post(SAVE, json=request))
    assert {'First paragraph.', 'Second paragraph.'} <= {p.text for p in Document(path).paragraphs}
    assert result_cells(path) == ['20N~50N', 'Fail'] and len(render.docs) == 1


def test_photo_reorder_is_not_an_acknowledged_text_change(lab, render, galleries):
    path, (_, first, _, _) = galleries
    client = lab['client']
    state = sync(client)
    before = path.read_bytes(), _stored(lab).revision
    view = ok(client.post(PREVIEW, json=snapshot(lab)))
    text = _text(client, state, 1, 'Changed text and a different photo order.')
    op = submit(snapshot(lab, first, text), replan=after_preview(view))
    assert client.post(SAVE, json=op).status_code == 409
    assert (path.read_bytes(), _stored(lab).revision) == before
