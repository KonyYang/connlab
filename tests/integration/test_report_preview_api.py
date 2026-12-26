"""P2 full-report preview through the actual API, SQL repository and Word builders."""
from io import BytesIO

from docx import Document
import pytest

from backend.infrastructure.office.report_authoring.visual_preview import WordReportPreview
from tests.integration.test_isolated_report_preview import Recorder, cells
from tests.integration.test_worksheet_batch import scope
from tests.integration.test_worksheet_adoption import (
    BASE, CONFIRM, DRAFTS, RECOVER, WORD, _stored, action, adopt, begin, command, confirm,
    configured_profile, edit, empty, lab, ok, original, sync,
)
from tests.integration.test_worksheet_write_plan import FILES, chapter, manual, three, write


PREVIEW = BASE + '/preview'


@pytest.fixture
def render(monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(WordReportPreview, 'render', recorder.render)
    return recorder


def request(lab, mode='working', action='none', **changes):
    state = _stored(lab)
    source = state.outputs[-1] if state.outputs else {}
    return dict(mode=mode, action=action, expected_revision=state.revision,
                matrix_id='cmv-1', output_id=source.get('output_id'),
                output_sha256=source.get('artifact', {}).get('sha256')) | changes


def test_unprepared_suggestions_and_first_creation_never_publish(lab, render):
    folder, _ = empty(lab)
    scope(lab)  # Visual / No damage, including the distinct 10(a) and 10(b) steps.
    client = lab['client']
    before = _stored(lab)
    result = ok(client.post(PREVIEW, json=request(lab)))
    assert result['mode'] == 'working' and result['draft'] and not result['targets']
    assert 'unconfirmed' in cells(render.docs[-1])[1].lower()
    assert _stored(lab) == before and not list(folder.iterdir())
    state = begin(client)
    ok(client.post(CONFIRM, json=confirm(result='No damage')))
    before = _stored(lab)
    proof = dict(worksheet_review=ok(client.get(RECOVER))['adoption']['worksheet_review'],
                 creation_review=state['live'].get('creation_review', ''))
    preview = ok(client.post(PREVIEW, json=request(lab, 'write', 'create', **proof)))
    assert len(preview['targets']) == 1 and not list(folder.iterdir()) and _stored(lab) == before
    ok(action(client, state, 'create', worksheet_review=proof['worksheet_review']))
    assert cells(render.docs[-1]) == ok(client.get(WORD))['groups'][0]['rows'][0][-2:]


def test_create_preview_never_invents_another_windows_review(lab, render):
    folder, _ = empty(lab)
    scope(lab)
    client = lab['client']
    state = begin(client)
    old = request(lab, 'write', 'create', worksheet_review=state['live'].get('worksheet_review', ''),
                  creation_review=state['live'].get('creation_review', ''))
    assert not old['worksheet_review']
    ok(client.post(CONFIRM, json=confirm(result='No damage')))
    assert action(client, state, 'create').status_code == 409
    assert client.post(PREVIEW, json=old).status_code == 409
    assert not render.docs and not list(folder.iterdir())


def test_current_buffer_beats_draft_but_never_enters_write(lab, render):
    client = lab['client']
    path = original(lab)
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(result='Database text', basis=basis)))
    before = path.read_bytes(), _stored(lab)
    draft = ok(client.post(PREVIEW, json=request(lab)))
    assert cells(render.docs[-1])[0] == 'Database text'
    row = edit(result='Not yet saved', basis=basis)
    for key in ('matrix_id', 'request_id', 'expected_version'):
        row.pop(key)
    body = request(lab, worksheet=[dict(row, version=1)])
    result = ok(client.post(PREVIEW, json=body))
    assert cells(render.docs[-1])[0] == 'Not yet saved'
    assert result['input_id'] != draft['input_id'] and result['warnings']
    validate = dict(body, input_id=result['input_id'])
    assert ok(client.post(PREVIEW + '/validate', json=validate))['valid']
    row['result'] = 'Changed again'
    assert client.post(PREVIEW + '/validate', json=dict(validate, worksheet=[dict(row, version=1)])).status_code == 409
    retained = ok(client.post(PREVIEW, json=dict(body, mode='write')))
    assert not retained['targets'] and retained['excluded'] and render.docs[-1] == before[0]
    assert before == (path.read_bytes(), _stored(lab))
    ok(client.post(CONFIRM, json=confirm(1, basis=basis)))
    assert client.post(PREVIEW + '/validate', json=validate).status_code == 409
    assert client.post(PREVIEW, json=body).status_code == 409


@pytest.mark.parametrize('change', ['source', 'specification'])
def test_validate_requires_current_conclusion_evidence_without_editor_changes(lab, render, change):
    import json
    from sqlalchemy import update
    from backend.infrastructure.storage.models import ProjectBasicInformationRecordModel
    from tests.integration.test_qualification_wording import qualification
    from tests.integration.test_report_composition import session
    client = lab['client']
    state = qualification(lab)
    ok(action(client, state, 'create'))
    payload = request(lab)
    first = ok(client.post(PREVIEW, json=payload))
    assert not first['warnings']
    if change == 'source':
        with session(lab) as (service, current, _):
            source = next(s for s in current.sources if s.role == 'cr')
            service.assets.path('P1', source).write_bytes(b'changed isolated fixture')
    else:
        with lab['factory']() as db:
            facts = {**lab['basic'].values, 'applicable_specifications': 'GS-12-4567 (Rev. C)'}
            db.execute(update(ProjectBasicInformationRecordModel).values(values_json=json.dumps(facts)))
            db.commit()
    assert client.post(PREVIEW + '/validate', json=dict(payload, input_id=first['input_id'])).status_code == 409
    current = ok(client.post(PREVIEW, json=payload))
    assert current['input_id'] != first['input_id']
    assert any('Chapter 2' in message for message in current['warnings'])


def test_manual_text_and_external_revision_are_protected(lab, render):
    client = lab['client']
    path, _ = manual(lab)
    before = path.read_bytes()
    payload = request(lab)
    result = ok(client.post(PREVIEW, json=payload))
    assert cells(render.docs[-1]) == cells(before) and not result['targets']
    doc = Document(path)
    doc.add_paragraph('Another engineer')
    render.on_render = lambda: doc.save(path)
    assert client.post(PREVIEW, json=payload).status_code == 409
    assert Document(path).paragraphs[-1].text == 'Another engineer'


def test_untouched_results_are_not_applied_by_unrelated_action(lab, render):
    path = original(lab)
    client = lab['client']
    ok(client.post(CONFIRM, json=confirm(basis=ok(client.get(WORD))['basis'])))
    before = path.read_bytes(), _stored(lab)
    remaining = ok(client.post(PREVIEW, json=request(lab, 'write')))
    assert not remaining['targets'] and cells(render.docs[-1]) == ['', '']
    write_request = command(client)
    plan = ok(client.post(PREVIEW, json=request(lab, 'write', 'worksheet', token=write_request['token'])))
    assert before == (path.read_bytes(), _stored(lab))
    assert len(plan['targets']) == 1
    ok(adopt(client, dict(write_request, plan_id=plan['plan_id'])))
    assert cells(render.docs[-1]) == cells(path.read_bytes())
    assert client.post(PREVIEW, json=request(lab, 'write', 'worksheet', token=write_request['token'])).status_code == 409


def test_scene_10_hold_apply_restore_photos_and_reopen(lab, render):
    client = lab['client']
    path = three(lab)
    pair = [dict(caption='Inspection', photos=[dict(file_index=i) for i in range(2)])]
    state = ok(write(client, ok(client.get(BASE)), pair, FILES[:2]))
    basis = ok(client.get(WORD))['basis']
    for step, value in [('1', 'No damage'), ('3', 'No damage. See Figure 1.')]:
        ok(client.post(CONFIRM, json=confirm(step_token=step, result=value, basis=basis)))

    def photos():
        current = ok(client.get(BASE))
        section = chapter(client, current)
        groups = section['result_photos'][0]['photo_plan']['groups']
        groups[0]['photos'].reverse()
        return dict(kind='group', request=dict(expected_revision=current['revision'], chapter_id=section['id'],
                     matrix_id='cmv-1', group_id='cmg-cmv-1-1', edits=[], photo_plan=dict(groups=groups)))

    def content(data):
        doc = Document(BytesIO(data))
        table = next(t for t in doc.tables if len(t.columns) == 6)
        return ([[c.text for c in row.cells] for row in table.rows],
                [doc.part.related_parts[s._inline.graphic.graphicData.pic.blipFill.blip.embed].blob
                 for s in doc.inline_shapes], [p.text for p in doc.paragraphs])

    initial = path.read_bytes(), _stored(lab)
    changed = photos()
    response = client.post(PREVIEW, json=request(lab, 'write', 'photos', chapters=[changed]))
    assert response.status_code == 409 and 'Step 3' in response.text
    draft = ok(client.post(PREVIEW, json=request(lab, chapters=[changed])))
    working = content(render.docs[-1])
    assert working[0][3][4].endswith('Figure 2.') and working[1] == content(initial[0])[1][::-1]
    assert draft['warnings'] and (path.read_bytes(), _stored(lab)) == initial

    # Park the photo edit. Both ready rows must be written against the old numbering.
    save = command(client)
    plan = ok(client.post(PREVIEW, json=request(lab, 'write', 'worksheet', token=save['token'])))
    assert {t['step_token'] for t in plan['targets']} == {'1', '3'}
    assert content(render.docs[-1])[0][3][4].endswith('Figure 1.')
    ok(adopt(client, dict(save, plan_id=plan['plan_id'])))
    assert content(render.docs[-1]) == content(path.read_bytes())
    assert client.post(PREVIEW, json=request(lab, chapters=[changed])).status_code == 409
    ok(client.post(CONFIRM, json=confirm(step_token='2', basis=ok(client.get(WORD))['basis'])))
    resumed = photos()
    plan = ok(client.post(PREVIEW, json=request(lab, 'write', 'photos', chapters=[resumed])))
    assert not plan['targets'] and plan['edits'] == ['group']
    assert content(render.docs[-1])[0][2][4:] == ['', '']
    ok(write(client, ok(client.get(BASE)), resumed['request']['photo_plan']['groups']))
    assert content(render.docs[-1]) == content(path.read_bytes())
    assert content(render.docs[-1])[0][3][4].endswith('Figure 2.')
    assert content(render.docs[-1])[1] == working[1]


def test_existing_successful_conclusion_warns_without_rewording(lab, render):
    client = lab['client']
    path = original(lab)
    doc = Document(path)
    title = next(p for p in doc.paragraphs if p.text.startswith('6. TEST RESULTS'))
    title.insert_paragraph_before('2. CONCLUSIONS')
    title.insert_paragraph_before('All tests were successful.')
    doc.save(path)
    sync(client)
    before = path.read_bytes(), _stored(lab)
    body = request(lab)
    result = ok(client.post(PREVIEW, json=body))
    assert any('Chapter 2' in warning for warning in result['warnings'])
    assert result['issues'][0]['step_token'] == '1'
    assert 'All tests were successful.' in [p.text for p in Document(BytesIO(render.docs[-1])).paragraphs]
    assert before == (path.read_bytes(), _stored(lab))



def test_new_photo_validate_by_digest_and_no_additions_on_bad_input(lab, render):
    from base64 import b64encode
    from hashlib import sha256
    client = lab['client']
    path = original(lab)
    state = ok(client.get(BASE))
    name, data = FILES[0]
    group = dict(kind='group', files=[dict(name=name, content=b64encode(data).decode())],
                 request=dict(expected_revision=state['revision'], chapter_id=chapter(client, state)['id'],
                              group_id=state['context']['steps'][0]['group_id'], matrix_id='cmv-1',
                              photo_plan=dict(groups=[dict(caption='Test setup', photos=[dict(file_index=0)])])))
    body = request(lab, 'write', 'photos', chapters=[group])
    before = path.read_bytes(), _stored(lab)
    view = ok(client.post(PREVIEW, json=body))
    assert len(Document(BytesIO(render.docs[-1])).inline_shapes) == 1
    verify = dict(body, input_id=view['input_id'])
    group['files'] = [dict(name=name, content_sha256=sha256(data).hexdigest())]
    assert ok(client.post(PREVIEW + '/validate', json=verify))['valid']
    assert client.post(PREVIEW, json=body).status_code == 422
    group['files'][0]['content_sha256'] = '1' * 64
    assert client.post(PREVIEW + '/validate', json=verify).status_code == 409
    assert before == (path.read_bytes(), _stored(lab)) and len(render.docs) == 1


def test_occupied_word_has_no_enabled_write_and_expires_on_unlock(lab, render, monkeypatch):
    from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles
    path = original(lab)
    client = lab['client']
    ok(client.post(CONFIRM, json=confirm(basis=ok(client.get(WORD))['basis'])))
    before = path.read_bytes(), _stored(lab)
    payload = request(lab, 'write', 'worksheet', token=command(client)['token'])
    with monkeypatch.context() as hold:
        hold.setattr(LiveReportFiles, 'busy', lambda *a: True)
        source = ok(client.post(PREVIEW, json=payload))
    assert source['source_mode'] == 'source_only' and source['action'] == 'none'
    assert source['warnings'] and not source['targets'] and render.docs[-1] == before[0]
    assert client.post(PREVIEW + '/validate', json=dict(payload, input_id=source['input_id'])).status_code == 409
    assert before == (path.read_bytes(), _stored(lab))


def test_delayed_signing_during_render_and_matrix_switch_discard_the_pdf(lab, render):
    client = lab['client']
    path = original(lab)
    basis = ok(client.get(WORD))['basis']
    render.on_render = lambda: ok(client.post(CONFIRM, json=confirm(basis=basis)))
    body = request(lab)
    assert client.post(PREVIEW, json=body).status_code == 409
    assert client.post(PREVIEW, json=dict(body, matrix_id='other')).status_code == 409
    assert len(render.docs) == 1 and cells(path.read_bytes()) == ['', '']



def test_no_matrix_keeps_existing_word_and_chapter_edit(lab, render):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixVersionModel
    client = lab['client']
    path = original(lab)
    doc = Document(path)
    title = next(p for p in doc.paragraphs if p.text.startswith('6. TEST RESULTS'))
    title.insert_paragraph_before('1. PURPOSE')
    title.insert_paragraph_before('Original purpose')
    doc.save(path)
    state = sync(client)
    section = chapter(client, state, 1)
    with lab['factory']() as db:
        db.get(ConfirmedMatrixVersionModel, 'cmv-1').is_active_authority = False
        db.commit()
    draft = dict(kind='chapter', request=dict(chapter_id=section['id'], expected_revision=state['revision'],
                 edits=[dict(id=section['blocks'][0]['id'], text='For technical review')]))
    body = request(lab, matrix_id=None, chapters=[draft])
    before = _stored(lab), path.read_bytes()
    result = ok(client.post(PREVIEW, json=body))
    assert result['edits'] == ['chapter']
    assert 'For technical review' in [p.text for p in Document(BytesIO(render.docs[-1])).paragraphs]
    assert before == (_stored(lab), path.read_bytes())


def test_worksheet_edit_downgrades_visible_success_without_altering_written_receipt(lab, render):
    client = lab['client']
    path = original(lab)
    doc = Document(path)
    title = next(p for p in doc.paragraphs if p.text.startswith('6. TEST RESULTS'))
    title.insert_paragraph_before('2. CONCLUSIONS')
    title.insert_paragraph_before('All tests were successful.')
    doc.save(path)
    sync(client)
    ok(client.post(CONFIRM, json=confirm(result='No damage', basis=ok(client.get(WORD))['basis'])))
    ok(adopt(client, command(client)))
    before = _stored(lab), path.read_bytes()
    row = edit(result='Check for cracks', comment='Pending', basis=ok(client.get(WORD))['basis'],
               base_result='No damage', base_comment='Pass')
    for key in ('matrix_id', 'request_id', 'expected_version'):
        row.pop(key)
    body = request(lab, worksheet=[dict(row, version=1)])
    result = ok(client.post(PREVIEW, json=body))
    assert result['issues'][0]['step_token'] == '1'
    assert cells(render.docs[-1])[0] == 'Check for cracks'
    ok(client.post(PREVIEW, json=dict(body, mode='write')))
    assert cells(render.docs[-1]) == ['No damage', 'Pass']
    assert before == (_stored(lab), path.read_bytes())


def test_preview_browser_disconnect_reaches_renderer():
    import asyncio
    import json
    from threading import Event
    from fastapi import FastAPI
    from backend.api.routes_report_preview import preview_service, router

    received = Event()

    class Renderer:
        def render(self, project, *, composition, cancel=None):
            if cancel is not None and cancel.wait(2):
                received.set()
            raise ValueError('Cancelled test preview.')

    async def exercise():
        app = FastAPI()
        app.include_router(router, prefix='/report/{project_id}')
        app.dependency_overrides[preview_service] = Renderer
        payload = dict(mode='working', action='none', expected_revision=0)
        messages = iter(({'type': 'http.request', 'body': json.dumps(payload).encode()},
                         {'type': 'http.disconnect'}))

        async def receive():
            return next(messages)

        async def send(message):
            return None

        await app(dict(type='http', method='POST', path='/report/P1/preview',
                       headers=[(b'content-type', b'application/json')], query_string=b''), receive, send)

    asyncio.run(exercise())
    assert received.is_set()


def test_api_preview_identifies_input_and_failed_step_without_project_values(lab, render):
    from hashlib import sha256
    from backend.shared.office_trace import trace_scope

    records = []
    path = original(lab)
    body = request(lab, mode='save')
    with trace_scope(observer=records.append):
        response = lab['client'].post(PREVIEW, json=body)
        assert response.status_code == 200
        preview_id = response.headers['X-Preview-ID']
        entries = [r for r in records if r.get('preview_id') == preview_id]
        source = next(r for r in entries if r['phase'] == 'source_document')
        candidate = next(r for r in entries if r['phase'] == 'candidate_docx')
        assert source['source_document_sha256'] == sha256(path.read_bytes()).hexdigest()
        assert candidate['candidate_document_sha256'] == sha256(render.docs[-1]).hexdigest()
        assert candidate['builder'] == 'plan_report' and candidate['input_id'] == response.json()['input_id']
        assert any(r['phase'] == 'api_response' and r['status'] == 'passed' for r in entries)
        records.clear()
        blocked = lab['client'].post(PREVIEW, json=dict(body, expected_revision=999))
    assert blocked.status_code == 409
    assert records and all(r.get('preview_id') != preview_id for r in records)
    assert any(r['phase'] == 'plan_report' and r['status'] == 'failed' for r in records)
    assert not any(r['phase'] in ('word_dispatch', 'export') for r in records)
