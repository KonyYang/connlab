"""After a preview only acknowledged edits in the same editor can refresh its scope."""
from io import BytesIO
from uuid import uuid4

from docx import Document
import pytest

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
