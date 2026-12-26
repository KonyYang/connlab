"""B2-P1. Real project services and DOCX with a recording Word renderer."""
from contextlib import contextmanager
from io import BytesIO
from threading import Event

import pytest
from docx import Document

from backend.api.dependencies import get_report_authoring_service
from backend.api.routes_report_authoring import get_working_report_preparation
from backend.domain.report_authoring import ReportAuthoringConflict
from tests.integration.test_worksheet_adoption import (
    CONFIRM, DRAFTS, WORD, _stored, action, adopt, begin, command, configured_profile,
    confirm, edit, empty, lab, ok, original,
)
from tests.integration.test_worksheet_write_plan import manual, preview


class Recorder:
    def __init__(self):
        self.docs = []
        self.on_render = lambda: None

    def render(self, content, *, review, cancel=None):
        self.docs.append(content)
        self.on_render()
        return {'content': b'%PDF-sample', 'page_count': 1}


@pytest.fixture
def isolated(lab):
    from backend.application.report_authoring.isolated_preview import IsolatedReportPreview
    renderer = Recorder()

    @contextmanager
    def session():
        with lab['factory']() as db:
            service = get_report_authoring_service(db, lab['settings'])
            service.document_review.renderer = renderer
            yield get_working_report_preparation(service)

    return IsolatedReportPreview(session), renderer


def cells(raw):
    return next([c.text for c in table.rows[1].cells[4:]]
                for table in Document(BytesIO(raw)).tables if len(table.columns) == 6)


def test_before_begin_and_before_create(lab, isolated):
    report, recorder = isolated
    folder, _ = empty(lab)
    before = _stored(lab)
    new = report.render('P1')
    assert new['mode'] == 'initial' and not new['targets']
    assert cells(recorder.docs[-1]) == ['', '']
    assert _stored(lab) == before and not list(folder.iterdir())
    client = lab['client']
    ok(client.post(CONFIRM, json=confirm(result='No damage')))
    with pytest.raises(ReportAuthoringConflict):
        report.validate('P1', new['input_id'])
    assert len(report.render('P1')['targets']) == 1
    assert cells(recorder.docs[-1]) == ['No damage', 'Pass']
    state = begin(client)
    stored = _stored(lab)
    draft = report.render('P1')
    assert draft['mode'] == 'preparing' and draft['worksheet_review']
    assert _stored(lab) == stored and not list(folder.iterdir())
    ok(action(client, state, 'create', worksheet_review=draft['worksheet_review']))
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == cells(recorder.docs[-1])


def test_bound_preview_matches_publication_and_excludes_plain_drafts(lab, isolated):
    report, recorder = isolated
    path = original(lab)
    before = path.read_bytes()
    client = lab['client']
    basis = ok(client.get(WORD))['basis']
    ok(client.post(DRAFTS, json=edit(basis=basis)))
    unsigned = report.render('P1')
    assert not unsigned['targets'] and recorder.docs[-1] == before
    ok(client.post(CONFIRM, json=confirm(1, basis=basis, result='No damage')))
    request = command(client)
    expected = ok(preview(client, request))
    state = _stored(lab)
    result = report.render('P1')
    assert all(result[key] == expected[key] for key in ('plan_id', 'targets', 'excluded', 'token'))
    assert result['input_id'] != unsigned['input_id']
    assert _stored(lab) == state and path.read_bytes() == before
    report.validate('P1', result['input_id'])
    ok(adopt(client, dict(request, plan_id=result['plan_id'])))
    assert cells(recorder.docs[-1]) == cells(path.read_bytes()) == ['No damage', 'Pass']
    with pytest.raises(ReportAuthoringConflict):
        report.validate('P1', result['input_id'])


def test_manual_source_and_concurrent_external_change(lab, isolated):
    report, recorder = isolated
    path, base = manual(lab)
    ok(lab['client'].post(CONFIRM, json=confirm(result='No damage', **base)))
    before = path.read_bytes()
    result = report.render('P1')
    assert not result['targets'] and recorder.docs[-1] == before
    assert result['excluded'][0]['status'] == 'manual'
    doc = Document(path)
    doc.add_paragraph('Edited in Word')
    recorder.on_render = lambda: doc.save(path)
    with pytest.raises(ReportAuthoringConflict):
        report.render('P1')
    assert Document(path).paragraphs[-1].text == 'Edited in Word'


def test_hidden_draft_change_cancel_and_failure(lab, isolated):
    report, recorder = isolated
    path = original(lab)
    before = path.read_bytes()
    client = lab['client']
    basis = ok(client.get(WORD))['basis']
    recorder.on_render = lambda: ok(client.post(DRAFTS, json=edit(basis=basis)))
    with pytest.raises(ReportAuthoringConflict):
        report.render('P1')
    event = Event()
    recorder.on_render = event.set
    with pytest.raises(ValueError, match='cancel'):
        report.render('P1', cancel=event)
    with pytest.raises(ValueError, match='cancel'):
        report.render('P1', cancel=event)
    assert len(recorder.docs) == 2
    recorder.on_render = lambda: (_ for _ in ()).throw(ValueError('no PDF'))
    with pytest.raises(ValueError, match='no PDF'):
        report.render('P1')
    assert path.read_bytes() == before


def test_busy_word_is_source_only_and_becomes_stale_on_unlock(lab, isolated, monkeypatch):
    from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles
    report, recorder = isolated
    path = original(lab)
    before = path.read_bytes()
    client = lab['client']
    ok(client.post(CONFIRM, json=confirm(result='No damage', basis=ok(client.get(WORD))['basis'])))
    with monkeypatch.context() as patch:
        patch.setattr(LiveReportFiles, 'busy', lambda *args: True)
        held = report.render('P1')
        assert held['mode'] == 'source_only' and not held['targets'] and 'token' not in held
        assert recorder.docs[-1] == before and held['reason']
    with pytest.raises(ReportAuthoringConflict):
        report.validate('P1', held['input_id'])
    assert len(report.render('P1')['targets']) == 1


def test_retained_draft_change_during_export_rejects_pdf(lab, isolated):
    report, recorder = isolated
    empty(lab)
    begin(lab['client'])
    from backend.domain.report_authoring import ReportSource
    with lab['factory']() as db:
        service = get_report_authoring_service(db, lab['settings'])
        asset = service.assets.path('P1', ReportSource(**_stored(lab).outputs[-1]['artifact']))
    recorder.on_render = lambda: asset.write_bytes(b'corrupt test fixture')
    with pytest.raises(ValueError, match='retained evidence'):
        report.render('P1')


def test_pending_collision_never_offers_a_creation_ticket(lab, isolated):
    from tests.integration.test_report_authoring_api import docx_bytes
    report, recorder = isolated
    folder, _ = empty(lab)
    state = begin(lab['client'])
    ok(lab['client'].post(CONFIRM, json=confirm(result='No damage')))
    path = folder / state['live']['file_name']
    data = docx_bytes()
    path.write_bytes(data)
    with pytest.raises(ReportAuthoringConflict):
        report.render('P1')
    assert not recorder.docs and path.read_bytes() == data


def test_incompatible_prepared_conditions_are_source_only(lab, isolated):
    from backend.api.routes_report_chapters import read_chapters, write_tables, TableWrite
    report, recorder = isolated
    empty(lab)
    state = begin(lab['client'])
    ok(lab['client'].post(CONFIRM, json=confirm(result='No damage')))
    with lab['factory']() as db:
        service = get_report_authoring_service(db, lab['settings'])
        output = state['outputs'][-1]['output_id']
        chapters = read_chapters('P1', output, state['revision'], service)['chapters']
        chapter = next(c for c in chapters if c['number'] == 5)
        table = next(b for b in chapter['blocks'] if b['kind'] == 'table')
        rows = table['rows']
        rows[1][2] = 'Different test conditions'
        update = TableWrite(expected_revision=state['revision'], chapters=[
            dict(chapter_id=chapter['id'], edits=[dict(id=table['id'], rows=rows)])])
        write_tables('P1', output, update, service)
        db.commit()
    result = report.render('P1')
    assert result['mode'] == 'source_only' and result['reason']
    assert not result['targets'] and 'worksheet_review' not in result
    assert cells(recorder.docs[-1]) == ['', '']


def test_diagnostic_source_and_current_save_plan_remain_independent_and_read_only(lab, isolated):
    from hashlib import sha256
    report, recorder = isolated
    client = lab['client']
    path = original(lab)
    ok(client.post(CONFIRM, json=confirm(basis=ok(client.get(WORD))['basis'], result='No damage')))
    before = path.read_bytes(), _stored(lab)
    assert report.diagnostic_source('P1') == before[0]
    data, info, composition = report.diagnostic_candidate('P1')
    assert composition['mode'] == info['mode'] == 'save'
    assert info['source_document_sha256'] == sha256(before[0]).hexdigest()
    assert info['document_sha256'] == sha256(data).hexdigest()
    assert cells(data) == ['No damage', 'Pass'] and data != before[0]
    assert before == (path.read_bytes(), _stored(lab)) and not recorder.docs
    report.validate('P1', info['input_id'], composition=composition)
    path.write_bytes(b'changed outside the isolated operation')
    with pytest.raises(ReportAuthoringConflict):
        report.validate('P1', info['input_id'], composition=composition)


def test_diagnostic_source_requires_existing_report_and_does_not_block_creation_preview(lab, isolated):
    from backend.application.report_authoring.isolated_preview import DiagnosticReportUnavailable
    report, recorder = isolated
    folder, _ = empty(lab)
    before = _stored(lab)
    with pytest.raises(DiagnosticReportUnavailable):
        report.diagnostic_source('P1')
    data, info, composition = report.diagnostic_candidate('P1')
    assert info['action'] == 'create' and data.startswith(b'PK')
    assert len(info['source_document_sha256']) == 64
    report.validate('P1', info['input_id'], composition=composition)
    assert not recorder.docs and not list(folder.iterdir()) and before == _stored(lab)
