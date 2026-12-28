"""Application Form explicit import, version protection, portability and restore."""

from datetime import date
from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import dependencies as deps
from backend.api.routes_project_application_form_write_back import router
from backend.domain import LtrRecord, LtrStatus, Project, ProjectStatus
from backend.infrastructure.project_library.ownership import ProjectLibraryError, plain, typed_record
from backend.infrastructure.storage.database import create_database_engine, create_session_factory, init_db
from backend.shared.config import Settings
from tests.fixtures.real_style_application_forms import build_real_style_application_form


BASE = "/api/projects/P1/project-folder/application-form/originals"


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


def test_preview_then_replace_and_restore_do_not_read_or_replace_user_files(imports, tmp_path):
    client, factory = imports
    path = build_real_style_application_form(tmp_path / "request.docx")
    first = path.read_bytes()
    second = build_real_style_application_form(path, tester_modified=True).read_bytes()
    path.unlink()

    def review(data):
        result = client.post(BASE + "/preview", files={"file": ("request.docx", data)})
        assert result.status_code == 200, result.text
        return result.json()["review_token"]

    def save(data, token):
        return client.post(BASE, files={"file": ("request.docx", data)}, data={"review_token": token})

    one, stale = review(first), review(second)
    assert client.get(BASE).json()["versions"] == []
    assert save(second, one).status_code == 409
    assert save(first, one).json()["revision"] == 1
    assert save(second, stale).status_code == 409
    assert save(first, review(first)).json()["revision"] == 1
    assert save(second, review(second)).json()["revision"] == 2
    for version, data in enumerate([first, second], start=1):
        assert client.get(f"{BASE}/{version}").content == data
    assert client.get(BASE.replace("P1", "P2") + "/1").status_code == 404
    assert client.get(BASE + "/3").status_code == 404
    assert save(client.get(BASE + "/1").content, review(first)).json()["revision"] == 3
    assert [row["revision"] for row in client.get(BASE).json()["versions"]] == [3, 2, 1]
    with factory() as session:
        repository = deps.ApplicationFormRepository(session)
        assert repository.list_by_project("P1")[0].project_number == "PRJ-038-A"
        assert "PRJ-038-T" in repository.current_original("P1", 2).fields_json
        retained = repository.current_original("P1")
        assert retained.data == first
        row = {"data": plain(retained.data), "sha256": retained.sha256}
        assert typed_record("application_form_originals", row)["data"] == first
        with pytest.raises(ProjectLibraryError):
            typed_record("application_form_originals", {**row, "data": plain(second)})
    assert not path.exists()


def test_import_rejects_unknown_packages_or_unrelated_form_bindings(imports, tmp_path):
    client, _ = imports
    request = build_real_style_application_form(tmp_path / "request.docx").read_bytes()
    for filename, data, form in [("wrong.txt", request, {}), ("request.docx", b"broken", {}),
                                 ("request.docx", request, {"form_id": "another-project"})]:
        response = client.post(BASE + "/preview", files={"file": (filename, data)}, data=form)
        assert response.status_code == 409, response.text
    assert client.get(BASE).json()["versions"] == []


@pytest.mark.parametrize("state", ["stopped", "closed"])
def test_nonactive_project_rejects_original_and_single_output(imports, tmp_path, state):
    from backend.domain import ProjectClosureType, ProjectLifecycleState
    client, factory = imports
    data = build_real_style_application_form(tmp_path / "request.docx").read_bytes()
    files = {"file": ("request.docx", data)}
    token = client.post(BASE + "/preview", files=files).json()["review_token"]
    with factory.begin() as session:
        projects = deps.ProjectRepository(session)
        projects.update(replace(projects.get("P1"), lifecycle_state=ProjectLifecycleState(state),
                                closure_type=ProjectClosureType.COMPLETED if state == "closed" else None))
    assert client.post(BASE, files=files, data={"review_token": token}).status_code == 409
    assert client.post("/api/projects/P1/application-form", files=files).status_code == 409
    assert client.post(BASE.removesuffix("/originals") + "/write-back").status_code == 409
    assert client.get(BASE).json()["versions"] == []


def test_legacy_upload_and_explicit_import_do_not_accept_another_project_ltr(imports, tmp_path):
    from docx import Document
    client, _ = imports
    path = build_real_style_application_form(tmp_path / "other.docx")
    doc = Document(path)
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Lab Test Request Number"
    table.cell(0, 1).text = "DL-2026-05-002"
    doc.save(path)
    for url in [BASE + "/preview", "/api/projects/P1/application-form"]:
        response = client.post(url, files={"file": (path.name, path.read_bytes())})
        assert response.status_code == 409 and "LTR" in response.text
    assert client.get(BASE).json()["versions"] == []


def test_uploaded_original_is_collectable_without_any_legacy_file_asset(imports, tmp_path):
    from tests.unit.test_project_file_generation_sources import linked
    from backend.domain import FileAsset, FileAssetType

    client, factory = imports
    data = build_real_style_application_form(tmp_path / "request.docx").read_bytes()
    files = {"file": ("selected.docx", data)}
    token = client.post(BASE + "/preview", files=files).json()["review_token"]
    assert client.post(BASE, files=files, data={"review_token": token}).status_code == 200
    workspace = linked(tmp_path)
    with factory.begin() as session:
        collection = deps.get_project_request_material_collection_service(session)
        collection._workspaces = SimpleNamespace(get_by_project=lambda _: workspace)
        assert len(collection.preview("P1").items) == 1
        deps.FileAssetRepository(session).create(FileAsset(
            "another", "P1", FileAssetType.APPLICATION_FORM, tmp_path / "missing.docx",
            original_name="wrong.docx", source_role="selected_application_form"))
        planned = collection.preview("P1")
        assert not planned.blockers and [item.source_name for item in planned.items] == ["selected.docx"]
        result = collection.collect("P1")
        assert len(result.copied_paths) == 1
        assert planned.items[0].target_path.read_bytes() == data
    from backend.infrastructure.project_library.ownership import capture
    with factory() as session:
        snapshot = capture(session, "P1")
        assert len(snapshot["project_request_material_collection_items"]) == 1
        assert typed_record("application_form_originals", snapshot["application_form_originals"][0])["data"] == data


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("header_value, body_value, columns, accepted", [
    ("DL-2026-05-001", None, 1, True), ("", None, 1, True),
    ("DL-2026-05-002", None, 1, False), ("DL-2026-05-002", None, 3, False),
    ("DL-2026-05-002", "DL-2026-05-001", 3, False),
    ("DL-2026-05-001", "DL-2026-05-002", 3, False),
    ("DL-2026-05-001", "DL-2026-05-001", 3, True),
])
def test_header_ltr_stops_at_page_and_cannot_be_masked_by_a_body_field(
        imports, tmp_path, header_value, body_value, columns, accepted, legacy):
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
    url = "/api/projects/P1/application-form" if legacy else BASE + "/preview"
    files = {"file": (path.name, path.read_bytes())}
    response = client.post(url, files=files)
    if not accepted:
        assert response.status_code == 409 and "LTR" in response.text
        assert client.get(BASE).json()["versions"] == []
        return
    assert response.status_code in (200, 201), response.text
    if not legacy:
        assert response.json()["document_ltr"] == (header_value or body_value or "")
        assert client.post(BASE, files=files, data={"review_token": response.json()["review_token"]}).status_code == 200
    with factory() as session:
        fields = deps.ApplicationFormRepository(session).current_original("P1").fields_json
        assert "Page 1 / 2" not in fields


@pytest.mark.parametrize("placement", ["paragraphs", "cell-prefix", "first-footer", "even-footer",
                                       "body-conflict", "short-conflict"])
def test_wrong_ltr_in_a_labelled_slot_blocks_preview_and_legacy_upload_without_version(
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
    for url in (BASE + "/preview", "/api/projects/P1/application-form"):
        response = client.post(url, files={"file": (path.name, path.read_bytes())})
        assert response.status_code == 409 and "LTR" in response.text
        assert client.get(BASE).json()["versions"] == []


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
    review = client.post(BASE + "/preview", files={"file": (path.name, path.read_bytes())})
    assert review.status_code == 200 and review.json()["document_ltr"] == number
    assert client.get(BASE).json()["versions"] == []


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
    files = {"file": (path.name, path.read_bytes())}
    preview = client.post(BASE + "/preview", files=files)
    assert preview.status_code == 200 and preview.json()["document_ltr"] == number
    saved = client.post(BASE, files=files, data={"review_token": preview.json()["review_token"]})
    assert saved.status_code == 200 and client.get(BASE + "/1").content == path.read_bytes()

    # A separate number field after the narrative still binds the request.
    remarks.add_row().cells[0].text = "LTR： DL-2026-05-002"
    doc.save(path)
    refused = client.post(BASE + "/preview", files={"file": (path.name, path.read_bytes())})
    assert refused.status_code == 409 and "LTR" in refused.text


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
    for url in (BASE + "/preview", "/api/projects/P1/application-form"):
        response = client.post(url, files=wrong)
        assert response.status_code == 409 and "LTR" in response.text
        assert client.get(BASE).json()["versions"] == []

    valid = request("DL-2026-05-001")
    review = client.post(BASE + "/preview", files=valid).json()
    assert review["document_ltr"] == "DL-2026-05-001"
    assert client.post(BASE, files=valid, data={"review_token": review["review_token"]}).status_code == 200
    before = client.get(BASE).json()
    token = client.post(BASE + "/preview", files=valid).json()["review_token"]
    direct = client.post(BASE, files=wrong, data={"review_token": token})
    assert direct.status_code == 409 and "LTR" in direct.text
    assert client.get(BASE).json() == before
    assert client.get(BASE + "/1").content == valid["file"][1]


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
    files = {"file": (path.name, path.read_bytes())}
    preview = client.post(BASE + "/preview", files=files)
    assert preview.status_code == 200 and preview.json()["document_ltr"] == value
    saved = client.post(BASE, files=files, data={"review_token": preview.json()["review_token"]})
    assert saved.status_code == 200 and saved.json()["revision"] == 1


def test_block_control_in_header_is_checked_on_both_routes_but_placeholder_and_deletion_are_ignored(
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
    for url in (BASE + "/preview", "/api/projects/P1/application-form"):
        response = client.post(url, files={"file": (path.name, path.read_bytes())})
        assert response.status_code == 409 and "conflicting LTR" in response.text
        assert client.get(BASE).json()["versions"] == []

    placeholder = OxmlElement("w:showingPlcHdr")
    properties.append(placeholder)
    doc.save(path)
    review = client.post(BASE + "/preview", files={"file": (path.name, path.read_bytes())})
    assert review.status_code == 200 and review.json()["document_ltr"] == "DL-2026-05-001"
    properties.remove(placeholder)
    deletion = OxmlElement("w:del")
    deletion.append(control)
    header._element.append(deletion)
    doc.save(path)
    review = client.post(BASE + "/preview", files={"file": (path.name, path.read_bytes())})
    assert review.status_code == 200 and review.json()["document_ltr"] == "DL-2026-05-001"
    assert client.get(BASE).json()["versions"] == []
