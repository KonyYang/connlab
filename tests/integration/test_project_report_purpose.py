"""A2 starts with project identity only and ends by opening the actual generated Word."""
from dataclasses import replace
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from fastapi import HTTPException, UploadFile
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.api.routes_report_purpose import (
    get_purpose, inspect_template, list_templates, PurposeEdit, save_purpose, save_template, TemplateInput,
)
from backend.application.test_report_draft_service import GenerateTestReportDraftCommand, TestReportDraftService
from backend.infrastructure.files.report_chapter_patterns import ChapterPatterns
from backend.infrastructure.office.report_purpose import read_historical_purpose
from backend.infrastructure.office.test_report_document_gateway import TestReportDocumentGateway
from backend.infrastructure.project_library.ownership import capture
from backend.infrastructure.storage.database import init_db
from backend.infrastructure.storage.report_purpose_repository import ReportPurposeRepository
from tests.integration.test_internal_report_generation_api import BASE, lab, official_report
from tests.unit.test_confirmed_matrix_authority_repository import _seed_project
from tests.unit.test_test_report_document_gateway import _build_template
from tests.unit.test_test_report_draft_service import (
    _BasicInformationReader, _basic_information, _preview, _PreviewService, _ScheduleReader,
)


def test_startup_to_complete_report_and_portable_history(tmp_path: Path):
    historical = tmp_path / "Prior.docx"
    word = Document()
    word.add_paragraph("1.PURPOSE")
    word.add_paragraph("Original project wording.")
    paragraph = word.add_paragraph("This report covers ")
    for mark, value in (("del", "obsolete parts"), ("ins", "the connector.")):
        change = OxmlElement("w:" + mark)
        run = OxmlElement("w:r")
        content = OxmlElement("w:delText" if mark == "del" else "w:t")
        content.text = value
        run.append(content)
        change.append(run)
        paragraph._p.append(change)
    word.add_paragraph("2. CONCLUSIONS")
    word.add_paragraph("Historical decision.")
    word.save(historical)
    with historical.open("rb") as content:
        inspected = inspect_template(UploadFile(content, filename=historical.name))
    assert inspected["text"] == "Original project wording.\nThis report covers the connector."

    templates = ChapterPatterns(tmp_path / "wording")
    engine = create_engine("sqlite:///" + str(tmp_path / "workspace.db"))
    init_db(engine)
    with Session(engine) as session:
        _seed_project(session)
        template = save_template(TemplateInput(name="Connector wording", **inspected), templates)
        template_id = template.id
        assert list_templates(templates)["templates"][0].source_sha256 == inspected["source_sha256"]
        assert get_purpose("P1", session).revision == 0
        assert get_purpose("P1", session).confirmed_fields == {}
        draft = "Our amended test instructions.\nOur second amended sentence about {{specification}}."
        saved = save_purpose("P1", PurposeEdit(expected_revision=0, text=draft, template_id=template_id), session, templates)
        assert saved.revision == 1
        session.commit()

    with Session(engine) as session:
        assert get_purpose("P1", session).text == draft
        assert get_purpose("P1", session).template_id == template_id
        portable = capture(session, "P1")["report_purpose_revisions"][0]
        assert portable["text"] == draft
        assert portable["source_sha256"] == inspected["source_sha256"]
        assert portable["template_name"] == "Connector wording"
        with pytest.raises(HTTPException) as stale:
            save_purpose("P1", PurposeEdit(expected_revision=0, text="stale"), session, templates)
        assert stale.value.status_code == 409

        service = TestReportDraftService(preview_service=_PreviewService(_preview()),
            basic_information_reader=_BasicInformationReader(_basic_information()),
            project_schedule_reader=_ScheduleReader(), writer=TestReportDocumentGateway(),
            purpose_reader=ReportPurposeRepository(session).get)
        template_path = _build_template(tmp_path / "approved.docx")
        for mode in ("managed_draft", "official_current", "managed_draft"):
            command = GenerateTestReportDraftCommand("P1", template_path, tmp_path / mode, mode)
            assert service.prepare(command).report.purpose_revision == saved.revision
            output = service.generate(command).output_path
            body = [p.text for p in Document(output).paragraphs]
            assert read_historical_purpose(output) == draft.replace("{{specification}}", "GS-12-2113 Rev.7")
            assert body.count("Our amended test instructions.") == 1
            assert body.count("2. CONCLUSIONS") == 1
        assert get_purpose("P1", session).text == draft
    engine.dispose()


def test_ambiguous_body_headings_and_invalid_files_are_rejected(tmp_path):
    path = tmp_path / "ambiguous.docx"
    word = Document()
    for text in ("1. PURPOSE", "handwritten", "1. PURPOSE", "2. CONCLUSIONS"):
        word.add_paragraph(text)
    word.save(path)
    for data in (path.read_bytes(), b"not a word package"):
        with pytest.raises(HTTPException) as problem:
            inspect_template(UploadFile(BytesIO(data), filename="ambiguous.docx"))
        assert problem.value.status_code == 422


@pytest.mark.parametrize('headings', [
    ('6. TEST RESULTS',),
    ('Review these test results before proceeding.',),
    ('Unnumbered purpose notes', '6. TEST RESULTS'),
    ('1. PURPOSE', 'Original text.', '6. TEST RESULTS'),
    ('1. PURPOSE', '1. PURPOSE', '2. CONCLUSIONS', '6. TEST RESULTS'),
])
def test_legacy_results_only_regeneration_still_protects_ambiguous_and_manual_purpose(lab, headings):
    current, _ = official_report(lab)
    word = Document()
    for title in headings:
        word.add_paragraph(title)
    word.save(current)
    before = current.read_bytes()
    client = lab['client']
    preview = client.get(BASE + '/generation-preview').json()
    if headings == ('6. TEST RESULTS',):
        assert preview['status'] == 'ready' and preview['requires_confirmation']
        denied = client.post(BASE + '/generate', json={'preview_token': preview['preview_token']})
        assert denied.status_code == 409
    else:
        assert preview['status'] == 'blocked'
    draft = client.put('/api/projects/P1/report-workspace/purpose',
                       json={'expected_revision': 0, 'text': 'Manual scope.'})
    assert draft.is_success
    assert client.get(BASE + '/generation-preview').json()['status'] == 'blocked'
    cleared = client.put('/api/projects/P1/report-workspace/purpose',
                         json={'expected_revision': draft.json()['revision'], 'text': ''})
    assert cleared.is_success
    assert client.get(BASE + '/generation-preview').json()['status'] == 'blocked'
    assert current.read_bytes() == before
    assert not lab['writer'].reports


def test_http_download_uses_fresh_saved_draft_and_detects_current_word_conflict(lab, monkeypatch):
    from backend.api import dependencies

    client = lab["client"]
    url = "/api/projects/P1/report-workspace/purpose"
    initial = client.get(url).json()
    assert initial["revision"] == 0 and initial["text"] == "" and initial["template_id"] is None
    assert initial["confirmed_fields"] == {"product": "Latest Connector", "test_item": "Qualification Testing",
                                           "specification": "Approved Spec"}
    _build_template(lab["template"])
    monkeypatch.setattr(dependencies, "TestReportDocumentGateway", TestReportDocumentGateway)
    pre_edit = client.get(BASE + "/generation-preview").json()["preview_token"]
    response = client.put(url, json={"expected_revision": 0, "text": "Amended purpose for {{product}}."})
    assert response.status_code == 200, response.text
    assert client.post(BASE + "/download-draft", json={"preview_token": pre_edit}).status_code == 409
    preview = client.get(BASE + "/generation-preview").json()
    assert preview["purpose_comparison"] is None
    download = client.post(BASE + "/download-draft", json={"preview_token": preview["preview_token"]})
    assert download.status_code == 200, download.text
    assert [p.text for p in Document(BytesIO(download.content)).paragraphs].count("Amended purpose for Latest Connector.") == 1

    current, _ = official_report(lab)
    word = Document()
    for text in ("1. PURPOSE", "Operator amended this in Word.", "2. CONCLUSIONS"):
        word.add_paragraph(text)
    word.save(current)
    preview = client.get(BASE + "/generation-preview").json()
    assert preview["purpose_comparison"] == {"current_word": "Operator amended this in Word.",
                                            "project_draft": "Amended purpose for Latest Connector."}
    result = client.post(BASE + "/generate", json={"preview_token": preview["preview_token"],
                                                  "archive_and_regenerate": True})
    assert result.status_code == 409
    assert "Review the existing Word Purpose" in result.json()["detail"]
    assert read_historical_purpose(current) == "Operator amended this in Word."
    chosen = {"preview_token": preview["preview_token"], "archive_and_regenerate": True,
              "purpose_text": "Operator amended this in Word.\nMerged project wording."}
    published = client.post(BASE + "/generate", json=chosen)
    assert published.status_code == 200, published.text
    assert read_historical_purpose(Path(published.json()["file_path"])) == chosen["purpose_text"]
    assert read_historical_purpose(Path(published.json()["archive_path"])) == "Operator amended this in Word."
    assert client.post(BASE + "/generate", json=chosen).status_code == 409


def test_download_can_keep_or_merge_word_text_after_comparison(lab, monkeypatch):
    from backend.api import dependencies

    client = lab["client"]
    url = "/api/projects/P1/report-workspace/purpose"
    _build_template(lab["template"])
    monkeypatch.setattr(dependencies, "TestReportDocumentGateway", TestReportDocumentGateway)
    response = client.put(url, json={"expected_revision": 0, "text": "New draft."})
    assert response.status_code == 200
    first = client.get(BASE + "/generation-preview").json()
    current = Path(first["target_path"])
    current.parent.mkdir(parents=True, exist_ok=True)
    word = Document()
    for text in ("1. PURPOSE", "Manual edit.", "2. CONCLUSIONS"):
        word.add_paragraph(text)
    word.save(current)
    with lab["factory"]() as session:
        dependencies.get_report_workspace_service(session).register_generated_report(
            project_id="P1", path=current, confirmed_matrix_id="cmv-1", created_by="Operator",
            previous_path=None, archive_path=None)
    preview = client.get(BASE + "/generation-preview").json()
    assert preview["purpose_comparison"] == {"current_word": "Manual edit.", "project_draft": "New draft."}
    for wording in ("Manual edit.", "Manual edit.\nNew draft."):
        download = client.post(BASE + "/download-draft", json={"preview_token": preview["preview_token"], "purpose_text": wording})
        assert download.status_code == 200, download.text
        body = [p.text for p in Document(BytesIO(download.content)).paragraphs]
        assert body[body.index("1. PURPOSE") + 1:body.index("2. CONCLUSIONS")] == wording.splitlines()
    assert read_historical_purpose(current) == "Manual edit."
    assert client.get(url).json()["text"] == "New draft."


def test_simultaneous_edits_select_one_revision_and_rollback_keeps_the_previous_text(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from backend.infrastructure.storage.report_purpose_repository import PurposeConflictError

    engine = create_engine("sqlite:///" + str(tmp_path / "purpose-race.db"))
    init_db(engine)
    with Session(engine) as session:
        _seed_project(session)
        session.commit()
        ReportPurposeRepository(session).save("P1", 0, "Rolled back", None, None)
        session.rollback()
        assert ReportPurposeRepository(session).get("P1").revision == 0
    gate = Barrier(2)

    class ConcurrentStore(ReportPurposeRepository):
        def _latest(self, project_id):
            initial = super()._latest(project_id)
            gate.wait(timeout=10)
            return initial

    def write(value):
        with Session(engine) as session:
            try:
                ConcurrentStore(session).save("P1", 0, value, None, None)
                session.commit()
                return value
            except PurposeConflictError:
                return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(write, ("Left edit", "Right edit")))
    assert results.count(None) == 1
    with Session(engine) as session:
        persisted = ReportPurposeRepository(session).get("P1")
        assert persisted.revision == 1 and persisted.text == next(r for r in results if r is not None)
    engine.dispose()



def test_templates_are_shared_across_project_and_word_editors(lab):
    from backend.infrastructure.storage.models import ProjectModel

    with lab["factory"]() as session:
        session.add(ProjectModel(project_id="P2", product_name="Next connector", requestor="Lab", status="ltr_registered"))
        session.commit()
    client = lab["client"]
    starter = "/api/report-templates/purpose"
    editor = "/api/projects/P1/report-workspace/authoring/chapter-patterns"
    source = {"name": "Qualification", "text": "Evaluate {{product}}.", "source_name": "Prior Rev_A.docx",
              "source_sha256": "d" * 64}
    first = client.post(starter, json=source)
    assert first.status_code == 200, first.text
    visible = client.get(editor, params={"chapter": 1}).json()
    assert visible[0]["id"] == first.json()["id"]
    other = client.post(editor, json={**visible[0], "name": "Alternate purpose", "text": "Second version."})
    assert other.status_code == 200, other.text
    shared = client.get(starter).json()["templates"]
    assert {item["id"] for item in shared} == {first.json()["id"], other.json()["id"]}
    chosen = client.put("/api/projects/P2/report-workspace/purpose", json={
        "expected_revision": 0, "template_id": other.json()["id"], "text": "Only my project edit."})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["confirmed_fields"] == {}
    assert client.get("/api/projects/P1/report-workspace/purpose").json()["text"] == ""
    assert client.get(editor, params={"chapter": 1}).json()[0]["text"] == "Second version."


def test_upgrade_keeps_early_project_text_and_template_identity(tmp_path):
    from types import SimpleNamespace
    from backend.api.routes_report_purpose import get_patterns
    from backend.infrastructure.storage.models_report_purpose import ReportPurposeRevisionModel

    engine = create_engine("sqlite:///" + str(tmp_path / "early.db"))
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE report_purpose_revisions (project_id TEXT, revision INTEGER, text TEXT, template_id TEXT, PRIMARY KEY(project_id, revision))")
        conn.exec_driver_sql("CREATE TABLE report_chapter_templates (id TEXT PRIMARY KEY, section TEXT, name TEXT, text TEXT, source_name TEXT, source_sha256 TEXT)")
        conn.exec_driver_sql("INSERT INTO report_purpose_revisions VALUES ('P1',1,'My edited wording','early')")
        conn.exec_driver_sql("INSERT INTO report_chapter_templates VALUES ('early','purpose','Prior wording','Prior test details','Prior Rev_A.docx',?)", ("e" * 64,))
    settings = SimpleNamespace(data_dir=tmp_path)
    init_db(engine)
    with Session(engine) as session:
        revision = session.get(ReportPurposeRevisionModel, ("P1", 1))
        assert revision.text == "My edited wording"
        assert revision.template_name == "Prior wording"
        assert revision.source_sha256 == "e" * 64
        restored = get_patterns(settings, session).list(1)
        assert len(restored) == 1 and restored[0]["id"] == revision.template_id
    init_db(engine)
    with Session(engine) as session:
        assert len(get_patterns(settings, session).list(1)) == 1
    engine.dispose()


def test_scope_specific_purpose_uses_current_facts_and_matrix_without_overwriting_manual_text():
    from backend.application.report_authoring.purpose_wording import purpose_suggestions
    from tests.unit.test_test_report_document_gateway import _report
    report = replace(_report(), product_name='EK500', applicable_specification='', purpose_text='Manual wording.')
    choices = {item['label']: item['text'] for item in purpose_suggestions(report)}
    assert 'EK500' in choices['Project test scope'] and '[To be confirmed]' in choices['Project test scope']
    assert 'selected' in choices['Interim scope'] and 'conformance' not in choices['Interim scope']
    assert 'Visual Examination' in choices['Single test · Visual Examination']
    assert 'Manual wording.' == report.purpose_text


def test_purpose_startup_links_only_an_identified_project_specification(lab):
    import json
    from backend.infrastructure.storage.models import ProjectBasicInformationRecordModel
    from tests.integration.test_report_project_information import INFO

    with lab['factory']() as session:
        record = session.get(ProjectBasicInformationRecordModel, 'basic-1')
        values = json.loads(record.values_json)
        record.values_json = json.dumps({**values, 'applicable_specifications': 'GS--'})
        session.commit()
    _build_template(lab['template'])
    client = lab['client']
    info = client.get(INFO).json()
    assert '[To be confirmed]' in info['resolved_purpose'] and 'GS--' not in info['resolved_purpose']
    assert not next(field['value'] for field in info['fields'] if field['label'] == 'Specification')
    assert 'specification' not in client.get('/api/projects/P1/report-workspace/purpose').json()['confirmed_fields']
    preview = client.post(INFO + '/preview', json={'mode': 'standard', 'expected_revision': 0})
    assert preview.is_success, preview.text
    assert next(c['proposed'] for c in preview.json()['changes'] if c['id'] == 'purpose') == info['resolved_purpose']


@pytest.mark.parametrize(('wording', 'reviewed', 'expected'), [
    ('', None, 'AFCI product specification [To be confirmed].'),
    ('Evaluate against {{specification}}.', None, 'Evaluate against [To be confirmed].'),
    ('Use the lab note GS-- verbatim.', None, 'Use the lab note GS-- verbatim.'),
    ('Evaluate against {{specification}}.', 'Signed: GS-12-2391 Rev.3.', 'Signed: GS-12-2391 Rev.3.'),
])
def test_generated_word_preserves_reviewed_purpose_and_marks_an_incomplete_specification(tmp_path, wording, reviewed, expected):
    from tests.unit.test_test_report_document_gateway import _report

    template = _build_template(tmp_path / 'template.docx')
    report = replace(_report(), applicable_specification='GS--', purpose_text=wording, reviewed_purpose=reviewed)
    output = tmp_path / 'draft.docx'
    TestReportDocumentGateway().generate(template_path=template, output_path=output, report=report)
    assert expected in read_historical_purpose(output)


@pytest.mark.parametrize('incomplete', ['GS--', '[GS-XX-XXXX (Rev.X, DATE)]', 'GS-XX-XXXX (Rev.X, DATE)'])
def test_purpose_import_keeps_manual_specification_and_clears_other_projects_specification(tmp_path, incomplete):
    from backend.infrastructure.office.report_authoring.project_word import prepare_word
    from tests.unit.test_test_report_document_gateway import _report

    template = _build_template(tmp_path / 'approved.docx')
    current = tmp_path / 'manual.docx'
    word = Document(template)
    word.paragraphs[1].text = 'This engineering study follows GS-12-2391 Rev.3.'
    word.save(current)
    report = replace(_report(), groups=(), applicable_specification=incomplete)
    update = prepare_word(current, template, None, report, 'update', None, {})
    assert all(c['id'] != 'purpose' for c in update['changes'])
    reuse = prepare_word(current, template, None, report, 'similar', None, {})
    proposal = next(c['proposed'] for c in reuse['changes'] if c['id'] == 'reuse.purpose')
    assert proposal == 'This engineering study follows [To be confirmed].'


@pytest.mark.parametrize('specification', ['IEC 60512-2-1:2002', 'Customer QP-42 [Rev.X, DATE]'])
def test_purpose_keeps_non_gs_specifications_verbatim(specification):
    from backend.application.report_authoring.purpose_wording import generated_purpose, purpose_suggestions
    from tests.unit.test_test_report_document_gateway import _report

    report = replace(_report(), applicable_specification=specification)
    assert specification in generated_purpose(report)
    assert all(specification in option['text'] for option in purpose_suggestions(report))
