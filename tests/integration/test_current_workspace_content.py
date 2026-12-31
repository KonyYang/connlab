"""Ordinary workspace saves keep one editable projection, independent of draft archives."""
from io import BytesIO

from docx import Document
from sqlalchemy import select

from backend.application.report_authoring import internal_state, version_comparison
from backend.application.report_authoring.document_review import ReportDocumentReview
from backend.infrastructure.storage.models_report_authoring import ReportAuthoringRevisionModel
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_current_matrix_workspace import (
    DRAFTS, PREVIEW, TESTED, _current, _stored, cells, chapter, chapter_edit, command, edit, edit_method,
    editor, enter, generate, ok, render, request, snapshot, target, workspace,
)


def test_edit_reopen_preview_and_generate_do_not_need_internal_versions(workspace, render, monkeypatch):
    client = workspace['client']

    def no_history(*_args, **_kwargs):
        raise AssertionError('Ordinary editing cannot consult an earlier report')

    monkeypatch.setattr(internal_state, '_version_item', no_history)
    monkeypatch.setattr(version_comparison, 'comparable_outputs', no_history)
    monkeypatch.setattr(ReportAuthoringRepository, 'before_output', no_history)
    monkeypatch.setattr(ReportDocumentReview, '_retained_chain', no_history)
    state = enter(client)
    url, stale = chapter_edit(client, state, 'Late edit', send=False)
    ok(chapter_edit(client, state, 'Current objective'))
    edit_method(client, enter(client))
    assert client.post(url, json=stale).status_code == 409
    reopened = enter(client)
    assert not reopened['live'].get('history') and not reopened['live'].get('versions')
    assert 'Current objective' in str(chapter(client, reopened, 1)[1]['blocks'])
    assert 'Entered by the operator' in str(chapter(client, reopened, 5)[1]['blocks'])
    plan = snapshot(workspace['factory'])
    for index in (1, 2, 3):
        ok(client.post(TESTED, json=command(index - 1, **target(plan, index), current_execution=True)))
    rise = target(plan, 3)
    ok(client.post(DRAFTS, json=edit(**rise, result='22.5', observation='', comment='', current_execution=True)))
    ok(client.post(PREVIEW, json=request(workspace, 'save', matrix_id=rise['matrix_id'], **_current(workspace))))
    assert cells(render.docs[-1])[-1] == ['22.5', 'Pass']
    ok(client.post(DRAFTS, json=edit(1, **rise, result='23.5', observation='', comment='Pass', current_execution=True)))
    file = generate(workspace)
    assert cells(file.read_bytes())[-1] == ['23.5', 'Pass']
    for content in (render.docs[-1], file.read_bytes()):
        doc = Document(BytesIO(content))
        assert 'Current objective' in doc.element.xml and 'Entered by the operator' in doc.element.xml
    assert enter(client)['live']['generated_current']
    saved = _stored(workspace)
    assert not saved.live.get('history') and not saved.live.get('generations')
    assert len(saved.outputs) == 1 and not saved.outputs[0].get('parent_output_id')
    model = ReportAuthoringRevisionModel
    with workspace['factory']() as db:
        assert list(db.scalars(select(model.revision).where(model.project_id == 'P1'))) == [saved.revision]


def test_saved_photos_keep_current_sources_after_unrelated_edits(workspace, render):
    from tests.integration.test_report_group_photos import FILES, upload_plan, write, url
    client = workspace['client']
    initial = enter(client)
    saved = ok(write(client, initial, upload_plan(), FILES))
    sources = {s['source_id'] for s in saved['sources']}
    ok(chapter_edit(client, enter(client), 'The housing was inspected.'))
    edit_method(client, enter(client))
    reopened = enter(client)
    assert {s['source_id'] for s in reopened['sources']} == sources
    _, chapter_six = chapter(client, reopened, 6)
    group, = chapter_six['result_photos'][0]['photo_plan']['groups']
    assert group['caption'] == upload_plan()[0]['caption']
    assert len(group['photos']) == 3
    assert client.get(url(reopened) + '/photos/photo-1').content == FILES[0][1]
    matrix = snapshot(workspace['factory']).version.confirmed_matrix_id
    ok(client.post(PREVIEW, json=request(workspace, 'save', matrix_id=matrix, **_current(workspace))))
    assert len(Document(BytesIO(render.docs[-1])).inline_shapes) >= 3
    assert len(_stored(workspace).outputs) == 1
