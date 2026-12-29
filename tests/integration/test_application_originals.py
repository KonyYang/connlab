"""Registered Application Form intake and explicit legacy-source recovery."""

from datetime import date
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import dependencies as deps
from backend.api.routes_project_application_form_write_back import router
from backend.domain import ApplicationForm, LtrRecord, LtrStatus, Project, ProjectStatus
from backend.infrastructure.office.application_original import parse_original
from backend.infrastructure.project_library.ownership import ProjectLibraryError, capture, plain, typed_record
from backend.infrastructure.storage.database import create_database_engine, create_session_factory, init_db
from backend.shared.config import Settings
from tests.fixtures.real_style_application_forms import build_real_style_application_form


BASE = "/api/projects/P1/project-folder/application-form"
UPLOAD = "/api/projects/P1/application-form"


@pytest.fixture()
def imports(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", projects_dir=tmp_path / "projects",
                        templates_dir=tmp_path / "templates", database_path=tmp_path / "connlab.sqlite3")
    engine = create_database_engine(settings)
    init_db(engine)
    factory = create_session_factory(engine)

    def override_session():
        with factory.begin() as session:
            yield session

    with factory.begin() as session:
        deps.ProjectRepository(session).create(Project(
            project_id="P1", project_no="DL-2026-05-001", product_name="Connector", requestor="Alice",
            status=ProjectStatus.LTR_REGISTERED, created_on=date(2026, 5, 12)))
        deps.LtrRecordRepository(session).create(LtrRecord(
            "ltr", "P1", "DL-2026-05-001", LtrStatus.REGISTERED))

    app = FastAPI()
    app.include_router(router)
    from backend.api.routes_intake import router as intake_router
    app.include_router(intake_router)
    app.dependency_overrides[deps.get_session] = override_session
    app.dependency_overrides[deps.get_settings] = lambda: settings
    try:
        with TestClient(app) as client:
            yield client, factory
    finally:
        engine.dispose()


def test_legacy_source_download_and_hint_adoption_are_explicit_and_project_scoped(imports):
    from docx import Document

    client, factory = imports

    def source(limit):
        report = Document()
        statement = report.add_paragraph("Transfer time: ")
        statement.add_run(f"≤ {limit} s")
        output = BytesIO()
        report.save(output)
        return output.getvalue()

    def retain(data, revision):
        with factory.begin() as session:
            forms = deps.ApplicationFormRepository(session)
            form = forms.get("historical")
            if form is None:
                form = forms.create(ApplicationForm("historical", "P1", "E-3718", "H", "Alice"))
            return forms.retain_original(form, data=data, source_name="received.docx", output_name="received.docx",
                                         source_asset_id=None, values={}, expected_revision=revision)

    recovery = BASE + "/legacy-source"
    timing = recovery + "/timing-hint"
    first = source(45)
    retained = retain(first, 0)
    assert client.get(recovery).content == first
    assert client.get(recovery.replace("P1", "P2")).status_code == 404
    assert client.get(BASE + "/originals").status_code == 404
    review = client.get(timing).json()
    assert review["transfer_time_hint"] == "≤45 s"
    with factory() as session:
        assert deps.ApplicationFormRepository(session).get("historical").transfer_time_hint is None
    second = source(55)
    retain(second, 1)
    assert client.post(timing, json={"review_token": review["review_token"]}).status_code == 409
    review = client.get(timing).json()
    for _ in range(2):
        assert client.post(timing, json={"review_token": review["review_token"]}).json() == {
            "transfer_time_hint": "≤55 s"
        }
    with factory() as session:
        repository = deps.ApplicationFormRepository(session)
        assert repository.get("historical").transfer_time_hint == "≤55 s"
        assert repository.current_original("P1", 1).data == first
        assert repository.current_original("P1").data == second
        row = {"data": plain(retained.data), "sha256": retained.sha256}
        assert typed_record("application_form_originals", row)["data"] == first
        with pytest.raises(ProjectLibraryError):
            typed_record("application_form_originals", {**row, "data": plain(second)})


def test_invalid_upload_leaves_no_registered_source_or_file(imports, tmp_path):
    client, factory = imports
    request = build_real_style_application_form(tmp_path / "request.docx").read_bytes()
    for filename, data in [("wrong.txt", request), ("request.docx", b"broken")]:
        response = client.post(UPLOAD, files={"file": (filename, data)})
        assert response.status_code == 409, response.text
    assert not list((tmp_path / "data" / "projects").rglob("*.docx"))
    with factory() as session:
        assert deps.FileAssetRepository(session).list_by_project("P1") == []
        assert deps.ApplicationFormRepository(session).list_by_project("P1") == []


@pytest.mark.parametrize("state", ["stopped", "closed"])
def test_nonactive_project_rejects_upload_and_single_output(imports, tmp_path, state):
    from backend.domain import ProjectClosureType, ProjectLifecycleState

    client, factory = imports
    data = build_real_style_application_form(tmp_path / "request.docx").read_bytes()
    with factory.begin() as session:
        projects = deps.ProjectRepository(session)
        projects.update(replace(projects.get("P1"), lifecycle_state=ProjectLifecycleState(state),
                                closure_type=ProjectClosureType.COMPLETED if state == "closed" else None))
    assert client.post(UPLOAD, files={"file": ("request.docx", data)}).status_code == 409
    assert client.post(BASE + "/write-back").status_code == 409
    assert client.get(BASE + "/legacy-source").status_code == 404


def test_uploaded_source_archives_once_without_a_long_term_word_version(imports, tmp_path):
    from tests.unit.test_project_file_generation_sources import linked

    client, factory = imports
    data = build_real_style_application_form(tmp_path / "request.docx").read_bytes()
    files = {"file": ("selected.docx", data)}
    assert client.post(UPLOAD, files=files).status_code == 201
    assert client.post(UPLOAD, files=files).status_code == 409
    assert client.get(BASE + "/legacy-source").status_code == 404
    workspace = linked(tmp_path)
    with factory.begin() as session:
        collection = deps.get_project_request_material_collection_service(session)
        collection._workspaces = SimpleNamespace(get_by_project=lambda _: workspace)
        registered, = deps.FileAssetRepository(session).list_by_project("P1")
        assert registered.path.read_bytes() == data
        preview = collection.preview("P1")
        assert not preview.blockers and [item.source_name for item in preview.items] == ["selected.docx"]
        result = collection.collect("P1")
        assert len(result.copied_paths) == 1
        assert preview.items[0].target_path.read_bytes() == data
    with factory() as session:
        snapshot = capture(session, "P1")
        assert len(snapshot["project_request_material_collection_items"]) == 1
        assert snapshot["application_form_originals"] == []


@pytest.mark.parametrize("header_value, body_value, columns, accepted", [
    ("DL-2026-05-001", None, 1, True), ("", None, 1, True),
    ("DL-2026-05-002", None, 1, False), ("DL-2026-05-002", None, 3, False),
    ("DL-2026-05-002", "DL-2026-05-001", 3, False),
    ("DL-2026-05-001", "DL-2026-05-002", 3, False),
    ("DL-2026-05-001", "DL-2026-05-001", 3, True),
])
def test_header_ltr_stops_at_page_and_cannot_be_masked_by_a_body_field(
        imports, tmp_path, header_value, body_value, columns, accepted):
    from docx import Document
    client, factory = imports
    path = build_real_style_application_form(tmp_path / "request.docx")
    doc = Document(path)
    header = doc.sections[0].header
    table = header.add_table(rows=1, cols=columns, width=0)
    cell = table.cell(0, columns - 1)
    cell.text = "Lab Test Request Number:"
    cell.add_paragraph(header_value)
    cell.add_paragraph("Page 1 / 2")
    if body_value:
        body = doc.add_table(rows=1, cols=2)
        body.cell(0, 0).text = "Lab Test Request Number"
        body.cell(0, 1).text = body_value
    doc.save(path)
    files = {"file": (path.name, path.read_bytes())}
    response = client.post(UPLOAD, files=files)
    if not accepted:
        assert response.status_code == 409 and "LTR" in response.text
        return
    assert response.status_code == 201, response.text
    with factory() as session:
        form, = deps.ApplicationFormRepository(session).list_by_project("P1")
        assert (form.lab_test_request_number or "") == (header_value or body_value or "")


@pytest.mark.parametrize("placement", ["paragraphs", "cell-prefix", "first-footer", "even-footer",
                                       "body-conflict", "short-conflict"])
def test_wrong_ltr_in_a_labelled_slot_blocks_upload(
        imports, tmp_path, placement):
    from docx import Document
    client, _ = imports
    path = build_real_style_application_form(tmp_path / "request.docx")
    doc = Document(path)
    section = doc.sections[0]
    label = "Lab Test Request Number:"
    wrong = "DL-2026-05-002"
    if placement == "paragraphs":
        slot = section.header
    elif placement in {"cell-prefix", "body-conflict", "short-conflict"}:
        slot = section.header.tables[0].cell(0, 0)
        if placement in {"body-conflict", "short-conflict"}:
            row = doc.add_table(rows=1, cols=2).rows[0]
            row.cells[0].text, row.cells[1].text = label, "DL-2026-05-001"
            if placement == "short-conflict":
                label = "LTR："
    else:
        if placement == "first-footer":
            section.different_first_page_header_footer = True
            footer = section.first_page_footer
        else:
            doc.settings.odd_and_even_pages_header_footer = True
            footer = section.even_page_footer
        slot = footer.add_table(rows=1, cols=1, width=0).cell(0, 0)
    for text in (label, "", wrong, "Page 1 / 1"):
        slot.add_paragraph(text)
    doc.save(path)
    response = client.post(UPLOAD, files={"file": (path.name, path.read_bytes())})
    assert response.status_code == 409 and "LTR" in response.text
    assert client.get(BASE + "/legacy-source").status_code == 404


@pytest.mark.parametrize("number", ["DL-2026-05-001", ""])
def test_labelled_ltr_stops_at_page_and_ignores_unrelated_body_references(imports, tmp_path, number):
    from docx import Document
    client, _ = imports
    path = build_real_style_application_form(tmp_path / "request.docx")
    doc = Document(path)
    for text in ("Lab Test Request Number:", number, "Page 1 / 1", "DL-2026-05-007"):
        doc.sections[0].header.add_paragraph(text)
    doc.add_paragraph("Compare the previous report DL-2026-05-002.")
    doc.add_paragraph("DL-2026-05-003")
    doc.save(path)
    data = path.read_bytes()
    assert (parse_original(data, sha256(data).hexdigest()).lab_test_request_number or "") == number
    assert client.post(UPLOAD, files={"file": (path.name, data)}).status_code == 201


@pytest.mark.parametrize("note", [
    "LTR: refer to previous request DL-2026-05-099.",
    "Related record\nLTR: DL-2026-05-099 (historical only)",
])
@pytest.mark.parametrize("number", ["", "DL-2026-05-001"])
@pytest.mark.parametrize("heading", ["Remarks of the Laboratory (Conclusion) :", "Additional Information"])
def test_short_ltr_in_narrative_is_not_an_identity_slot(imports, tmp_path, note, number, heading):
    from docx import Document

    client, _ = imports
    path = build_real_style_application_form(tmp_path / "request.docx")
    doc = Document(path)
    doc.sections[0].header.add_paragraph(f"LTR: {number} Page 1 / 1")
    if heading == "Additional Information":
        doc.add_paragraph(heading)
        remarks = doc.add_table(rows=1, cols=1)
    else:
        remarks = doc.add_table(rows=2, cols=1)
        remarks.cell(0, 0).text = heading
    remarks.rows[-1].cells[0].text = note
    doc.save(path)
    data = path.read_bytes()
    assert (parse_original(data, sha256(data).hexdigest()).lab_test_request_number or "") == number

    # A separate number field after the narrative still binds the request.
    remarks.add_row().cells[0].text = "LTR： DL-2026-05-002"
    doc.save(path)
    refused = client.post(UPLOAD, files={"file": (path.name, path.read_bytes())})
    assert refused.status_code == 409 and "LTR" in refused.text
    assert client.post(UPLOAD, files={"file": (path.name, data)}).status_code == 201


@pytest.mark.parametrize("label", ["LTR:", "ltr ：", "LTR #"])
def test_short_ltr_rejects_other_project_before_review_or_commit(imports, tmp_path, label):
    from docx import Document

    client, _ = imports
    path = tmp_path / "request.docx"

    def request(number):
        doc = Document(build_real_style_application_form(path))
        slot = doc.sections[0].header.tables[0].cell(0, 0)
        for text in (label, "", number, "Page 2 / 3"):
            slot.add_paragraph(text)
        doc.save(path)
        return {"file": (path.name, path.read_bytes())}

    wrong = request("DL-2026-05-002")
    response = client.post(UPLOAD, files=wrong)
    assert response.status_code == 409 and "LTR" in response.text
    assert client.get(BASE + "/legacy-source").status_code == 404

    valid = request("DL-2026-05-001")
    assert client.post(UPLOAD, files=valid).status_code == 201
    assert client.post(UPLOAD, files=wrong).status_code == 409


@pytest.mark.parametrize("value", ["", "DL-2026-05-001"])
def test_short_ltr_ignores_prose_and_retains_unassigned_requests(imports, tmp_path, value):
    from docx import Document

    client, _ = imports
    path = build_real_style_application_form(tmp_path / "request.docx")
    doc = Document(path)
    doc.sections[0].header.add_paragraph(f"LTR: {value} Page 1 / 1")
    doc.add_paragraph("Compare prior LTR: DL-2026-05-099.")
    doc.add_paragraph("LTR reference for the previous test is DL-2026-05-098.")
    doc.save(path)
    data = path.read_bytes()
    assert (parse_original(data, sha256(data).hexdigest()).lab_test_request_number or "") == value
    assert client.post(UPLOAD, files={"file": (path.name, data)}).status_code == 201


def test_block_control_in_header_is_checked_but_placeholder_and_deletion_are_ignored(
        imports, tmp_path):
    from docx import Document
    from docx.oxml import OxmlElement
    client, _ = imports
    path = build_real_style_application_form(tmp_path / "request.docx")
    doc = Document(path)
    doc.add_paragraph("Lab Test Request Number: DL-2026-05-001")
    header = doc.sections[0].header
    table = header.add_table(rows=1, cols=1, width=0)
    slot = table.cell(0, 0)
    slot.text = "Lab Test Request Number:"
    slot.add_paragraph("DL-2026-05-002")
    slot.add_paragraph("Page 1 / 1")
    control = OxmlElement("w:sdt")
    properties = OxmlElement("w:sdtPr")
    content = OxmlElement("w:sdtContent")
    control.append(properties)
    control.append(content)
    content.append(table._tbl)
    header._element.append(control)
    doc.save(path)
    response = client.post(UPLOAD, files={"file": (path.name, path.read_bytes())})
    assert response.status_code == 409 and "conflicting LTR" in response.text
    assert client.get(BASE + "/legacy-source").status_code == 404

    placeholder = OxmlElement("w:showingPlcHdr")
    properties.append(placeholder)
    doc.save(path)
    data = path.read_bytes()
    assert parse_original(data, sha256(data).hexdigest()).lab_test_request_number == "DL-2026-05-001"
    properties.remove(placeholder)
    deletion = OxmlElement("w:del")
    deletion.append(control)
    header._element.append(deletion)
    doc.save(path)
    assert client.post(UPLOAD, files={"file": (path.name, path.read_bytes())}).status_code == 201
