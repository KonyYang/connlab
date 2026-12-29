"""One public Start completes the real services on isolated SQLite/files; Office is fake."""

from pathlib import Path
import runpy
from types import SimpleNamespace
from hashlib import sha256
import pytest
from docx import Document
from openpyxl import load_workbook

from backend.api import dependencies as deps
from backend.api.main import app
from backend.api.project_folder_generation_composition import ProjectFolderGenerationRunner
from backend.domain import (
    ApplicationForm, ExternalResource, ExternalResourceType, FileAsset, FileAssetType,
    IntakeCase, IntakeCaseStatus, IntakePackage, IntakePackageSourceType, IntakePackageStatus, LtrRecord, LtrStatus,
)
from backend.infrastructure.office import OfficeFacade
from backend.infrastructure.office.models import FeeEvaluationWorkbookWriteResult
from backend.infrastructure.office.office_lifecycle import OfficeAutomationUnavailable
from backend.infrastructure.office.office_protected_document_gateway import OfficeProtectedDocumentError


@pytest.fixture
def tmp_path(portable_tmp_path):
    """Reserve the path budget for the workspace and its controlled file names."""
    return portable_tmp_path


def _ok(response):
    assert response.status_code in (200, 201, 202), response.text
    return response.json()


def _write_form_fixture(path, fields):
    document = Document()
    document.sections[0].footer.paragraphs[0].text = "Form No. E-3718 Rev H"
    request = {
        "ltr_number": "Lab Test Request Number", "requested_by": "Requested By",
        "product_description": "Product Description", "project_type": "Project Type", "test_item": "Requested Testing",
    }
    lab = {
        "lab": "Lab Performing the Tests", "project_leader": "Lab Personnel Assigned",
        "received_date": "Date Lab Received Samples", "estimated_completion_date": "Estimated Completion Date",
        "sample_condition": "Condition of Samples when Received",
    }
    for heading, labels in (("Section 1", request), ("Section 2", lab)):
        document.add_paragraph(heading)
        table = document.add_table(rows=0, cols=2)
        for key, label in labels.items():
            row = table.add_row()
            row.cells[0].text = label
            row.cells[1].text = fields.get(key, "")
    document.save(path)


def _matched_request(path, *, ltr, requester, product, received, estimated):
    _write_form_fixture(path, {
        "ltr_number": ltr, "requested_by": requester, "product_description": product,
        "project_type": "NPD", "test_item": "Qualification Testing", "lab": "Dongguan",
        "project_leader": "Engineer", "received_date": received, "estimated_completion_date": estimated,
        "sample_condition": "Acceptable",
    })


def _unexpected_application_writer(*_args, **_kwargs):
    raise AssertionError("Folder generation must not rewrite an already collected Application Form.")


def _ordinary_form_paths(workspace):
    root, dl = workspace.official_folder_path, workspace.dl_number
    return {
        "test_record": root / "Submitted Material" / f"{dl} Test Record.docx",
        "fee_form": root / f"{dl} Fee Form.xlsx",
        "llcr_record": root / "Test results" / f"{dl} LLCR Record.xlsx",
        "cr_record": root / "Test results" / f"{dl} CR Record.xlsx",
        "ir_dwv_record": root / "Test results" / f"{dl} IR&DWV Record.xlsx",
    }


def _file_facts(paths):
    return {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}


def seed_create_folder_ir_dwv_project(root, monkeypatch, *, pairs="Odd&Even，P1&P2", samples="5+5(d)",
                                     include_contact=False, manual_request=False):
    """Complete isolated Create folder fixture, reusable for browser/recovery checks."""
    fixture = runpy.run_path(str(Path(__file__).with_name("test_matrix_editor_session_api.py")))
    electrical = runpy.run_path(str(Path(__file__).with_name("test_matrix_editor_ir_dwv_record_generation_api.py")))
    client, engine, sessions = fixture["_client"](root)
    settings = app.dependency_overrides[deps.get_settings]()
    with sessions() as session:
        seeded = electrical["seed_ir_dwv_project"](session, root, project_id="P1", official=False, samples=samples,
                                                    template_folder=root / "folder-template")
    seed = _ok(client.get("/api/projects/P1/matrix-editor/session"))
    payload = {**seed["editor_draft"],
        "source_import_id": seed["editor_source_import_id"], "source_snapshot_id": seed["editor_source_snapshot_id"],
        "expected_active_confirmed_matrix_id": seed["active_confirmed_matrix_id"],
        "expected_active_confirmed_revision": seed["active_confirmed_revision"],
        "point_profile": {"categories": [], "electrical_point_pairs": pairs},
        "post_test_buffer_days": "0", "planned_test_start_date": "2026-10-01",
        "planned_test_complete_date": "2026-10-02", "estimated_completion_date": "2026-10-02",
    }
    if include_contact:
        payload["point_profile"]["categories"] = [{"prefix": "HP", "point_expression": "1,2", "cr_selected": True}]
        for kind, token in (("LLCR", "3"), ("Contact Resistance, Specified Current", "4")):
            row_id = "contact-" + token
            payload["rows"].append({**payload["rows"][0], "draft_row_id": row_id,
                "source_row_snapshot_id": None, "test_item": kind, "condition": "", "requirement": ""})
            payload["cells"].append({"draft_row_id": row_id, "draft_group_id": payload["groups"][0]["draft_group_id"], "cell_value": token})
    _ok(client.put("/api/projects/P1/matrix-editor/session/draft", json=payload))
    saved = _ok(client.get("/api/projects/P1/matrix-editor/session"))
    _ok(client.post("/api/projects/P1/matrix-editor/session/confirm", json={**payload, **saved["editor_draft"], "confirmed_by": "operator",
        "expected_editor_draft_id": saved["editor_draft_id"], "expected_saved_payload_signature": saved["saved_payload_signature"]}))
    source = root / "application.docx"
    template, output = root / "folder-template", root / "output"
    output.mkdir()
    for name in ("E-mail", "Submitted Material", "Photos", "Test results/Final Examination"):
        (template / name).mkdir(parents=True)
    for name in ("E-4243_D Customer Feedback Form.xlsx", "FDQF-E-176 Testing Fee Evaluation.xlsx", "FDQF-E-036 Test Record.docx"):
        (template / name).write_bytes(b"isolated controlled template")
    if manual_request:
        _write_form_fixture(template / "E-3718_H Application Form.docx", {})
    else:
        _matched_request(source, ltr="DL-2026-10-IRDWV", requester="Confirmed requestor",
                         product="Isolated authoritative connector", received="2026-10-01", estimated="2026-10-02")
    with sessions() as session:
        deps.ApplicationFormRepository(session).create(ApplicationForm("form", "P1", "E-3718", "H", "Confirmed requestor"))
        if manual_request:
            intake = root / "manual_intake.json"
            intake.write_text("{}", encoding="utf-8")
            deps.IntakePackageRepository(session).create(IntakePackage(
                "manual", IntakePackageSourceType.MANUAL, IntakePackageStatus.CONFIRMED, intake.name, intake,
            ))
            deps.IntakeCaseRepository(session).create(IntakeCase("case", "manual", None, IntakeCaseStatus.CONFIRMED, "P1"))
        else:
            deps.FileAssetRepository(session).create(FileAsset("app", "P1", FileAssetType.APPLICATION_FORM,
                source, original_name=source.name, source_role="selected_application_form",
                sha256=sha256(source.read_bytes()).hexdigest()))
        resources = deps.ExternalResourceRepository(session)
        resources.upsert(ExternalResource("root", ExternalResourceType.PROJECT_OUTPUT_ROOT, output))
        resources.upsert(ExternalResource("template", ExternalResourceType.PROJECT_FOLDER_TEMPLATE, template))
        session.commit()
    _ok(client.post("/api/projects/P1/basic-information/confirm", json={"confirmed_by": "operator", "values": {
        "dl_number": "DL-2026-10-IRDWV", "project_type": "NPD", "product_description": "Isolated authoritative connector",
        "tests_to_be_performed": "Qualification Testing", "test_item": "Qualification Testing",
        "requested_by": "Confirmed requestor", "project_leader": "Engineer", "lab_performing_tests": "Dongguan",
        "date_lab_received_samples": "2026-10-01", "condition_of_samples_when_received": "Acceptable"}}))
    fee = _ok(client.get("/api/projects/P1/confirmed-matrix/fee-draft"))
    rows = [{"source_line_id": f"{line['line_id']}:{token}:{index}",
        "confirmed_group_id": line["confirmed_group_id"], "confirmed_row_id": line["confirmed_row_id"],
        "step_token": token, "step_index": index, "spend_time": "0", "unit_price": "0", "unit_type": "per sample",
        "units": "1", "base_fee": "0", "discount": "0%", "testing_fee": "0"}
        for group in fee["groups"] for line in group["line_items"] for index, token in enumerate(line["step_tokens"])]
    pricing = _ok(client.put("/api/projects/P1/confirmed-matrix/fee-evaluation/pricing-draft", json={"rows": rows,
        "summary": {"condition_confirmation_spend_time": "0", "external_cost": "0", "lab_manpower_hourly_rate": "200"}}))
    _ok(client.post("/api/projects/P1/confirmed-fee/versions", json={"confirmed_by": "operator",
        "expected_pricing_draft_edit_id": pricing["saved_draft_edit_id"], "expected_generation": pricing["saved_generation"],
        "expected_payload_fingerprint": pricing["saved_payload_fingerprint"], "expected_validation_token": pricing["saved_validation_token"],
        "summary": {key: "0" for key in ("testing_fee_total", "working_hours", "lab_manpower_cost", "external_cost", "grand_cost")}}))
    def document(_self, **kwargs):
        path = kwargs["output_path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"isolated Office output")
        return path
    monkeypatch.setattr(deps.TestRecordDocumentGateway, "generate_from_confirmed_matrix", document)
    monkeypatch.setattr(deps.FeeEvaluationWorkbookGateway, "generate_matrix_basic_fill",
                        lambda self, **kwargs: FeeEvaluationWorkbookWriteResult(output_path=document(self, **kwargs), status="generated"))
    monkeypatch.setattr(deps.CustomerFeedbackWorkbookGateway, "generate", lambda self, **kwargs: (document(self, **kwargs), ()))
    monkeypatch.setattr(OfficeFacade, "write_word_application_form_fields_with_owned_session", _unexpected_application_writer)
    runner = ProjectFolderGenerationRunner(sessions, settings)
    service = runner.service()
    callbacks = []
    service.dispatch = callbacks.append
    app.dependency_overrides[deps.get_project_folder_generation_service] = lambda: service
    return SimpleNamespace(client=client, engine=engine, sessions=sessions, settings=settings,
                           runner=runner, service=service, callbacks=callbacks, template=seeded.template,
                           source=source)


def test_create_folder_generates_one_combined_ir_dwv_workbook_and_archives_measured_form(tmp_path, monkeypatch):
    fixture = seed_create_folder_ir_dwv_project(tmp_path, monkeypatch)
    client, runner = fixture.client, fixture.runner
    url = "/api/projects/P1/project-folder/generation"
    try:
        preview = _ok(client.get(url + "/preview"))
        electrical = [item for item in preview["workspace_preview"]["file_preflight"]["items"] if item["key"] == "ir_dwv_record"]
        assert len(electrical) == 1 and electrical[0]["action"] == "generate"
        _ok(client.post(url + "/start", json={"expected_context": preview["expected_context"], "request_id": "create"}))
        fixture.callbacks.pop()()
        result = _ok(client.get(url))
        assert result["status"] == "completed", result
        with fixture.sessions() as session:
            records = deps.get_project_output_record_service(session).list_records("P1")
            workspace = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
        assert {record.output_kind.value for record in records} == {"customer_feedback_form", "test_status"}
        forms = _ordinary_form_paths(workspace)
        target = forms["ir_dwv_record"]
        ordinary_before = _file_facts((forms["fee_form"], forms["test_record"]))
        assert target.name == "DL-2026-10-IRDWV IR&DWV Record.xlsx"
        workbook = load_workbook(target)
        try:
            sheet = workbook.worksheets[0]
            assert "Isolated authoritative connector" in str(sheet["I11"].value)
            assert sheet["C22"].value is None
            text = " ".join(str(cell.value) for row in sheet for cell in row if cell.value is not None)
            assert "Odd&Even" in text and "P1&P2" in text and "500 VDC" in text and "1500 VDC" in text
        finally:
            workbook.close()
        original_bytes, original_mtime = target.read_bytes(), target.stat().st_mtime_ns
        repeated = _ok(client.post(url + "/start", json={"expected_context": preview["expected_context"], "request_id": "create"}))
        assert repeated["operation_id"] == result["operation_id"]
        _ok(client.post(url + "/resume", json={"operation_id": result["operation_id"]}))
        assert not fixture.callbacks
        assert target.read_bytes() == original_bytes and target.stat().st_mtime_ns == original_mtime
        working_request = workspace.official_folder_path / "Submitted Material" / fixture.source.name
        assert working_request.read_bytes() == fixture.source.read_bytes()
        edited = Document(working_request)
        edited.add_paragraph("Test Sample Information")
        sample_table = edited.add_table(rows=2, cols=3)
        for index, (header, value) in enumerate(zip(
            ("Product Name", "Part Number", "Qty"), ("Engineer added sample", "PN-NEW", "2"), strict=True,
        )):
            sample_table.cell(0, index).text = header
            sample_table.cell(1, index).text = value
        edited.save(working_request)
        manual = working_request.read_bytes(), working_request.stat().st_mtime_ns
        target.write_bytes(b"measurements retained exactly")
        preview = _ok(client.get(url + "/preview?intent=update_in_place"))
        assert next(item for item in preview["workspace_preview"]["file_preflight"]["items"] if item["key"] == "ir_dwv_record")["action"] == "archive_generate"
        _ok(client.post(url + "/start", json={"expected_context": preview["expected_context"], "request_id": "update", "conflict_strategy": "update_in_place"}))
        fixture.callbacks.pop()()
        updated = _ok(client.get(url))
        assert updated["status"] == "completed"
        issues = {issue["key"]: issue["message"] for issue in updated["issues"]}
        assert set(issues) == {"fee_form", "test_record", "application_form"}
        assert "Review Application Form differences" in issues["application_form"]
        assert all("Existing file was kept" in issues[key] for key in ("fee_form", "test_record"))
        assert _file_facts(ordinary_before) == ordinary_before
        assert (working_request.read_bytes(), working_request.stat().st_mtime_ns) == manual
        archives = list((workspace.local_workspace_path / "History" / "Test results").glob("*IR&DWV Record*.xlsx"))
        assert len(archives) == 1 and archives[0].read_bytes() == b"measurements retained exactly"
        assert target.read_bytes().startswith(b"PK")
    finally:
        app.dependency_overrides.clear()
        client.close()
        runner.pool.shutdown()
        fixture.engine.dispose()


def test_create_folder_completes_with_warning_when_only_explicit_ir_dwv_pairs_are_missing(tmp_path, monkeypatch):
    fixture = seed_create_folder_ir_dwv_project(tmp_path, monkeypatch, pairs="")
    try:
        url = "/api/projects/P1/project-folder/generation"
        preview = _ok(fixture.client.get(url + "/preview"))
        item = next(item for item in preview["workspace_preview"]["file_preflight"]["items"] if item["key"] == "ir_dwv_record")
        assert item["action"] == "skip" and preview["start_blockers"] == []
        _ok(fixture.client.post(url + "/start", json={"expected_context": preview["expected_context"], "request_id": "skip"}))
        fixture.callbacks.pop()()
        result = _ok(fixture.client.get(url))
        assert result["status"] == "completed" and "measurement pairs" in result["message"]
        with fixture.sessions() as session:
            workspace = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
            assert {record.output_kind.value for record in deps.get_project_output_record_service(session).list_records("P1")} == {
                "customer_feedback_form", "test_status",
            }
        forms = _ordinary_form_paths(workspace)
        assert forms["fee_form"].is_file() and forms["test_record"].is_file()
        assert (workspace.official_folder_path / "Submitted Material" / fixture.source.name).read_bytes() == fixture.source.read_bytes()
        assert not list((workspace.official_folder_path / "Test results").glob("*IR&DWV Record.xlsx"))
    finally:
        app.dependency_overrides.clear()
        fixture.client.close()
        fixture.runner.pool.shutdown()
        fixture.engine.dispose()


@pytest.mark.parametrize("failure", [
    "ir_template", "ir_template_and_pairs", "test_record_writer", "application_writer",
    "application_protected_read", "missing_attachment", "missing_application",
])
def test_create_folder_retains_independent_outputs_and_reports_failed_artifact(tmp_path, monkeypatch, failure):
    manual_failure = failure in {"application_writer", "application_protected_read"}
    fixture = seed_create_folder_ir_dwv_project(tmp_path, monkeypatch,
        pairs="" if failure == "ir_template_and_pairs" else "P1&P2", manual_request=manual_failure)
    application_attempts = []
    if failure.startswith("ir_template"):
        fixture.template.unlink()
        expected_keys = ["ir_dwv_record"]
    elif failure == "test_record_writer":
        def unavailable(_self, **_kwargs):
            raise RuntimeError("Word could not prepare the Test Record")
        monkeypatch.setattr(deps.TestRecordDocumentGateway, "generate_from_confirmed_matrix", unavailable)
        expected_keys = ["test_record"]
    elif failure == "application_writer":
        def unavailable(_self, path, fields, **kwargs):
            assert path.read_bytes() == (tmp_path / "folder-template" / "E-3718_H Application Form.docx").read_bytes()
            assert fields["ltr_number"] == "DL-2026-10-IRDWV"
            application_attempts.append(path)
            raise OfficeAutomationUnavailable("Word could not prepare the Application Form")
        monkeypatch.setattr(OfficeFacade, "write_word_application_form_fields_with_owned_session", unavailable)
        failure_message = "Word could not prepare the Application Form"
        expected_keys = ["application_form"]
    elif failure == "application_protected_read":
        def protected(_self, path, _keys):
            assert path.read_bytes() == (tmp_path / "folder-template" / "E-3718_H Application Form.docx").read_bytes()
            application_attempts.append(path)
            raise OfficeProtectedDocumentError("The protected Application Form could not be opened")
        monkeypatch.setattr(OfficeFacade, "read_application_form_values", protected)
        failure_message = "The protected Application Form could not be opened"
        expected_keys = ["application_form"]
    elif failure == "missing_application":
        fixture.source.unlink()
        with fixture.sessions() as session:
            for asset_id, filename, role, content in (("mail", "request.msg", "email_source", b"original request email"),
                                                       ("spec", "drawing.pdf", "supporting_attachment", b"original drawing")):
                path = tmp_path / filename
                path.write_bytes(content)
                deps.FileAssetRepository(session).create(FileAsset(asset_id, "P1", FileAssetType.ATTACHMENT,
                    path, original_name=filename, source_role=role))
            session.commit()
        expected_keys = ["materials", "application_form"]
    else:
        with fixture.sessions() as session:
            deps.FileAssetRepository(session).create(FileAsset("missing", "P1", FileAssetType.ATTACHMENT,
                tmp_path / "missing-spec.pdf", original_name="missing-spec.pdf"))
            session.commit()
        expected_keys = ["materials"]
    try:
        url = "/api/projects/P1/project-folder/generation"
        preview = _ok(fixture.client.get(url + "/preview"))
        assert preview["start_blockers"] == []
        _ok(fixture.client.post(url + "/start", json={"expected_context": preview["expected_context"], "request_id": "partial"}))
        fixture.callbacks.pop()()
        result = _ok(fixture.client.get(url))
        assert result["status"] == "completed", result
        assert result["outcome"] == "partial"
        assert [item["key"] for item in result["issues"]] == expected_keys
        with fixture.sessions() as session:
            workspace = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
            records = deps.get_project_output_record_service(session).list_records("P1")
        assert workspace.official_folder_path.is_dir()
        assert {record.output_kind.value for record in records} == {"customer_feedback_form", "test_status"}
        forms = _ordinary_form_paths(workspace)
        expected_forms = {"fee_form", "test_record", "ir_dwv_record"} - set(expected_keys)
        assert {key for key, form in forms.items() if form.is_file()} == expected_forms
        if manual_failure:
            assert len(application_attempts) == 1
            assert result["issues"][0]["message"] == failure_message
            assert not list((workspace.official_folder_path / "Submitted Material").glob("*Application Form*.docx"))
        if failure == "missing_application":
            assert (workspace.official_folder_path / "E-mail" / "request.msg").read_bytes() == b"original request email"
            assert (workspace.official_folder_path / "Submitted Material" / "drawing.pdf").read_bytes() == b"original drawing"
        before = _file_facts([Path(record.output_path) for record in records]
                             + [forms[key] for key in expected_forms])
        assert _ok(fixture.client.post(url + "/resume", json={"operation_id": result["operation_id"]}))["issues"] == result["issues"]
        assert not fixture.callbacks
        assert before == _file_facts(before)
    finally:
        app.dependency_overrides.clear()
        fixture.client.close()
        fixture.runner.pool.shutdown()
        fixture.engine.dispose()


@pytest.mark.parametrize("failed_kind", ["llcr", "cr"])
def test_contact_source_failure_keeps_other_contact_workbooks(tmp_path, monkeypatch, failed_kind):
    fixture = seed_create_folder_ir_dwv_project(tmp_path, monkeypatch, include_contact=True, samples="5")
    from backend.infrastructure.office.llcr_cr_specialized_record_workbook_gateway import LlcrCrSpecializedRecordWorkbookGateway
    write = LlcrCrSpecializedRecordWorkbookGateway.write
    def prepare(self, *, output_path, projection):
        if output_path.name.startswith(failed_kind + "-"):
            raise RuntimeError("The selected workbook could not be prepared")
        return write(self, output_path=output_path, projection=projection)
    monkeypatch.setattr(LlcrCrSpecializedRecordWorkbookGateway, "write", prepare)
    try:
        url = "/api/projects/P1/project-folder/generation"
        preview = _ok(fixture.client.get(url + "/preview"))
        _ok(fixture.client.post(url + "/start", json={"expected_context": preview["expected_context"], "request_id": "contact-failure"}))
        fixture.callbacks.pop()()
        result = _ok(fixture.client.get(url))
        assert result["status"] == "completed", result
        assert [issue["key"] for issue in result["issues"]] == [failed_kind + "_record"]
        with fixture.sessions() as session:
            kinds = {record.output_kind.value for record in deps.get_project_output_record_service(session).list_records("P1")}
            workspace = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
        assert kinds == {"customer_feedback_form", "test_status"}
        forms = _ordinary_form_paths(workspace)
        assert forms["ir_dwv_record"].is_file()
        assert forms["cr_record" if failed_kind == "llcr" else "llcr_record"].is_file()
        assert not forms[failed_kind + "_record"].exists()
    finally:
        app.dependency_overrides.clear()
        fixture.client.close()
        fixture.runner.pool.shutdown()
        fixture.engine.dispose()


def test_contact_resume_clears_only_source_issues_that_later_succeed(tmp_path, monkeypatch):
    fixture = seed_create_folder_ir_dwv_project(tmp_path, monkeypatch, include_contact=True, samples="5")
    from backend.infrastructure.office.llcr_cr_specialized_record_workbook_gateway import LlcrCrSpecializedRecordWorkbookGateway
    from backend.infrastructure.files.project_folder_required_forms_gateway import RecoverableContactRecordPublisher
    write = LlcrCrSpecializedRecordWorkbookGateway.write
    publish = RecoverableContactRecordPublisher.publish
    failed_source = interrupted = False
    def prepare(self, *, output_path, projection):
        nonlocal failed_source
        if output_path.name.startswith("llcr-") and not failed_source:
            failed_source = True
            raise RuntimeError("Transient LLCR source preparation failure")
        return write(self, output_path=output_path, projection=projection)
    def publish_then_interrupt(self, record_type, *args, **kwargs):
        nonlocal interrupted
        publish(self, record_type, *args, **kwargs)
        if record_type == "cr" and not interrupted:
            interrupted = True
            raise RuntimeError("Interrupted after CR publication before recording the step result")
    monkeypatch.setattr(LlcrCrSpecializedRecordWorkbookGateway, "write", prepare)
    monkeypatch.setattr(RecoverableContactRecordPublisher, "publish", publish_then_interrupt)
    try:
        url = "/api/projects/P1/project-folder/generation"
        preview = _ok(fixture.client.get(url + "/preview"))
        _ok(fixture.client.post(url + "/start", json={"expected_context": preview["expected_context"], "request_id": "contact-resume"}))
        fixture.callbacks.pop()()
        blocked = _ok(fixture.client.get(url))
        assert blocked["status"] == "blocked"
        assert [issue["key"] for issue in blocked["issues"]] == ["llcr_record"]
        with fixture.sessions() as session:
            workspace = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
        forms = _ordinary_form_paths(workspace)
        completed_cr = _file_facts([forms["cr_record"]])
        _ok(fixture.client.post(url + "/resume", json={"operation_id": blocked["operation_id"]}))
        fixture.callbacks.pop()()
        completed = _ok(fixture.client.get(url))
        assert completed["status"] == "completed", completed
        assert completed["outcome"] == "complete" and completed["issues"] == []
        with fixture.sessions() as session:
            kinds = {record.output_kind.value for record in deps.get_project_output_record_service(session).list_records("P1")}
        assert kinds == {"customer_feedback_form", "test_status"}
        assert _file_facts([forms["cr_record"]]) == completed_cr
        assert forms["llcr_record"].is_file() and forms["ir_dwv_record"].is_file()
    finally:
        app.dependency_overrides.clear()
        fixture.client.close()
        fixture.runner.pool.shutdown()
        fixture.engine.dispose()


def test_rebuild_still_blocks_material_sources_inside_replaced_folder(tmp_path, monkeypatch):
    fixture = seed_create_folder_ir_dwv_project(tmp_path, monkeypatch)
    try:
        url = "/api/projects/P1/project-folder/generation"
        preview = _ok(fixture.client.get(url + "/preview"))
        official = Path(preview["workspace_preview"]["official_project_folder_path"])
        official.mkdir(parents=True)
        source = official / "only-copy.pdf"
        source.write_bytes(b"original material must not move before source collection")
        with fixture.sessions() as session:
            deps.FileAssetRepository(session).create(FileAsset("inside", "P1", FileAssetType.ATTACHMENT,
                source, original_name=source.name))
            session.commit()
        preview = _ok(fixture.client.get(url + "/preview?intent=backup_rebuild"))
        assert any("independent source" in message.casefold() for message in preview["start_blockers"]), preview
        response = fixture.client.post(url + "/start", json={"expected_context": preview["expected_context"],
            "request_id": "unsafe-rebuild", "conflict_strategy": "backup_and_recreate"})
        assert response.status_code == 409
        assert not fixture.callbacks
        assert source.read_bytes() == b"original material must not move before source collection"
    finally:
        app.dependency_overrides.clear()
        fixture.client.close()
        fixture.runner.pool.shutdown()
        fixture.engine.dispose()


@pytest.mark.parametrize("race", ["authority", "target"])
def test_source_preparation_does_not_hide_context_or_publication_races(tmp_path, monkeypatch, race):
    fixture = seed_create_folder_ir_dwv_project(tmp_path, monkeypatch)
    write = deps.TestRecordDocumentGateway.generate_from_confirmed_matrix
    replaced = []
    def prepare(self, **kwargs):
        if race == "authority":
            fixture.template.write_bytes(fixture.template.read_bytes() + b"authority changed")
            raise RuntimeError("Word failed while authority changed")
        with fixture.sessions() as session:
            workspace = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
            target = workspace.official_folder_path / "Submitted Material" / "DL-2026-10-IRDWV Test Record.docx"
        target.write_bytes(b"operator-created file")
        replaced.append(target)
        return write(self, **kwargs)
    monkeypatch.setattr(deps.TestRecordDocumentGateway, "generate_from_confirmed_matrix", prepare)
    try:
        url = "/api/projects/P1/project-folder/generation"
        preview = _ok(fixture.client.get(url + "/preview"))
        _ok(fixture.client.post(url + "/start", json={"expected_context": preview["expected_context"], "request_id": "race"}))
        fixture.callbacks.pop()()
        result = _ok(fixture.client.get(url))
        assert result["status"] == "blocked", result
        assert result["outcome"] is None
        with fixture.sessions() as session:
            kinds = {record.output_kind.value for record in deps.get_project_output_record_service(session).list_records("P1")}
            workspace = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
        assert "test_status" not in kinds
        assert not _ordinary_form_paths(workspace)["ir_dwv_record"].exists()
        if replaced:
            assert replaced[0].read_bytes() == b"operator-created file"
    finally:
        app.dependency_overrides.clear()
        fixture.client.close()
        fixture.runner.pool.shutdown()
        fixture.engine.dispose()


@pytest.mark.parametrize("conflicting_record", [False, True])
def test_redirected_output_directory_stops_generation_without_writing_outside(tmp_path, monkeypatch, conflicting_record):
    import os
    if os.name != "nt":
        pytest.skip("Windows junction safety regression")
    import _winapi
    fixture = seed_create_folder_ir_dwv_project(tmp_path, monkeypatch)
    run_step = fixture.service.run_step
    outside = tmp_path / "unapproved-output"
    junction = None
    before = {}
    def redirect_then_run(state, name):
        nonlocal junction, before
        if name == "test_record" and junction is None:
            with fixture.sessions() as session:
                workspace = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
            junction = workspace.official_folder_path / "Submitted Material"
            junction.rename(outside)
            _winapi.CreateJunction(str(outside), str(junction))
            if conflicting_record:
                (outside / "DL-2026-10-IRDWV Test Record.docx").write_bytes(b"operator conflict")
            before = {path.name: path.read_bytes() for path in outside.iterdir() if path.is_file()}
        return run_step(state, name)
    fixture.service.run_step = redirect_then_run
    try:
        url = "/api/projects/P1/project-folder/generation"
        preview = _ok(fixture.client.get(url + "/preview"))
        _ok(fixture.client.post(url + "/start", json={"expected_context": preview["expected_context"], "request_id": "junction"}))
        fixture.callbacks.pop()()
        result = _ok(fixture.client.get(url))
        assert result["status"] == "blocked", result
        assert {path.name: path.read_bytes() for path in outside.iterdir() if path.is_file()} == before
    finally:
        if junction is not None and os.path.lexists(junction):
            os.rmdir(junction)  # Remove only the isolated junction, never its destination.
        app.dependency_overrides.clear()
        fixture.client.close()
        fixture.runner.pool.shutdown()
        fixture.engine.dispose()


@pytest.mark.parametrize("change", ["template", "pairs"])
def test_create_folder_rejects_stale_ir_dwv_preview_before_creating_directory(tmp_path, monkeypatch, change):
    fixture = seed_create_folder_ir_dwv_project(tmp_path, monkeypatch)
    try:
        preview = _ok(fixture.client.get("/api/projects/P1/project-folder/generation/preview"))
        if change == "template":
            fixture.template.write_bytes(fixture.template.read_bytes() + b"template changed")
        else:
            seed = _ok(fixture.client.get("/api/projects/P1/matrix-editor/session"))
            payload = {**seed["editor_draft"], "source_import_id": seed["editor_source_import_id"],
                "source_snapshot_id": seed["editor_source_snapshot_id"],
                "expected_active_confirmed_matrix_id": seed["active_confirmed_matrix_id"],
                "expected_active_confirmed_revision": seed["active_confirmed_revision"],
                "point_profile": {"categories": [], "electrical_point_pairs": "P3&P4"},
                "post_test_buffer_days": "0", "planned_test_start_date": "2026-10-01",
                "planned_test_complete_date": "2026-10-02", "estimated_completion_date": "2026-10-02"}
            _ok(fixture.client.put("/api/projects/P1/matrix-editor/session/draft", json=payload))
            saved = _ok(fixture.client.get("/api/projects/P1/matrix-editor/session"))
            _ok(fixture.client.post("/api/projects/P1/matrix-editor/session/confirm", json={**payload, "confirmed_by": "operator",
                "expected_editor_draft_id": saved["editor_draft_id"], "expected_saved_payload_signature": saved["saved_payload_signature"]}))
        denied = fixture.client.post("/api/projects/P1/project-folder/generation/start", json={
            "expected_context": preview["expected_context"], "request_id": "stale"})
        assert denied.status_code == 409 and "preview changed" in denied.json()["detail"].lower()
        assert not fixture.callbacks
        assert not list((tmp_path / "output").iterdir())
    finally:
        app.dependency_overrides.clear()
        fixture.client.close()
        fixture.runner.pool.shutdown()
        fixture.engine.dispose()


def test_create_folder_checks_ir_dwv_template_again_after_workbook_generation(tmp_path, monkeypatch):
    fixture = seed_create_folder_ir_dwv_project(tmp_path, monkeypatch)
    from backend.application.matrix_editor_ir_dwv_record_generation_service import MatrixEditorIrDwvRecordGenerationService
    write = MatrixEditorIrDwvRecordGenerationService.write
    def changed_template(self, **kwargs):
        result = write(self, **kwargs)
        fixture.template.write_bytes(fixture.template.read_bytes() + b"changed during generation")
        return result
    monkeypatch.setattr(MatrixEditorIrDwvRecordGenerationService, "write", changed_template)
    try:
        preview = _ok(fixture.client.get("/api/projects/P1/project-folder/generation/preview"))
        _ok(fixture.client.post("/api/projects/P1/project-folder/generation/start", json={
            "expected_context": preview["expected_context"], "request_id": "changed-during-write"}))
        fixture.callbacks.pop()()
        result = _ok(fixture.client.get("/api/projects/P1/project-folder/generation"))
        assert result["status"] == "blocked" and "IR/DWV sources changed" in result["message"]
        with fixture.sessions() as session:
            workspace = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
            assert not any(record.output_kind.value == "ir_dwv_record_form"
                           for record in deps.get_project_output_record_service(session).list_records("P1"))
        assert not list((workspace.official_folder_path / "Test results").glob("*IR&DWV Record.xlsx"))
        assert not list((fixture.settings.data_dir / "stage" / result["operation_id"]).glob("ir_dwv-*.xlsx"))
    finally:
        app.dependency_overrides.clear()
        fixture.client.close()
        fixture.runner.pool.shutdown()
        fixture.engine.dispose()


def test_v3_operation_uses_original_preview_and_never_adds_ir_dwv_approval(tmp_path, monkeypatch):
    fixture = seed_create_folder_ir_dwv_project(tmp_path, monkeypatch)
    try:
        preview = fixture.runner.preview("P1")
        started = fixture.service.start("P1", None, preview["expected_context"], "v3-operation")
        fixture.callbacks.clear()
        state = fixture.runner.journal.read("P1")
        state.update(preview_context_version=3, preview_context=preview["contact_expected_context"], contact_record_targets={})
        fixture.runner.journal.save(state)
        fixture.service.resume("P1", started["operation_id"])
        fixture.callbacks.pop()()
        assert fixture.service.read("P1")["status"] == "completed"
        assert fixture.runner.journal.read("P1")["contact_record_targets"] == {}
        with fixture.sessions() as session:
            workspace = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
            assert not any(record.output_kind.value == "ir_dwv_record_form"
                           for record in deps.get_project_output_record_service(session).list_records("P1"))
        assert not list((workspace.official_folder_path / "Test results").glob("*IR&DWV Record.xlsx"))
    finally:
        app.dependency_overrides.clear()
        fixture.client.close()
        fixture.runner.pool.shutdown()
        fixture.engine.dispose()


@pytest.mark.parametrize("include_email", [True, False])
def test_one_start_completes_all_real_steps_and_reconnect_never_rewrites_outputs(tmp_path, monkeypatch, include_email):
    fixture = runpy.run_path(str(Path(__file__).with_name("test_matrix_editor_session_api.py")))
    client, engine, sessions = fixture["_client"](tmp_path)
    settings = app.dependency_overrides[deps.get_settings]()
    runner = ProjectFolderGenerationRunner(sessions, settings)
    service = runner.service()
    callbacks = []
    service.dispatch = callbacks.append
    app.dependency_overrides[deps.get_project_folder_generation_service] = lambda: service
    try:
        fixture["_seed_project"]("P1", tmp_path)
        source_id = fixture["_seed_source_import"]("P1", tmp_path)
        draft = _ok(client.post("/api/projects/P1/matrix-drafts", json={
            "source_import_id": source_id, "selected_group_keys": ["g1", "g2"]}))
        draft_id = draft["record"]["project_matrix_draft_id"]
        _ok(client.put(f"/api/projects/P1/matrix-drafts/{draft_id}", json={
            "groups": draft["groups"], "rows": draft["rows"], "cells": draft["cells"],
            "post_test_buffer_days": "0", "planned_test_start_date": "2026-09-06",
            "planned_test_complete_date": "2026-09-15",
            "estimated_completion_date": "2026-09-15",
        }))
        _ok(client.post(f"/api/projects/P1/matrix-drafts/{draft_id}/confirm",
                        json={"confirmed_by": "operator"}))
        source = tmp_path / "application.docx"
        _matched_request(source, ltr="DL-2026-05-P1", requester="Alice", product="Connector",
                         received="2026-09-05", estimated="2026-09-15")
        received_request = source.read_bytes()
        template, output = tmp_path / "template", tmp_path / "output"
        output.mkdir()
        for name in ("E-mail", "Submitted Material", "Photos", "Test results/Final Examination"):
            (template / name).mkdir(parents=True)
        for name in ("E-4243_D Customer Feedback Form.xlsx", "FDQF-E-176 Testing Fee Evaluation.xlsx",
                     "FDQF-E-036 Test Record.docx"):
            (template / name).write_bytes(b"controlled template")
        with sessions() as session:
            deps.LtrRecordRepository(session).create(LtrRecord("ltr", "P1", "DL-2026-05-P1", LtrStatus.REGISTERED))
            deps.ApplicationFormRepository(session).create(ApplicationForm("form", "P1", "E-3718", "H", "Alice"))
            deps.FileAssetRepository(session).create(FileAsset("app", "P1", FileAssetType.APPLICATION_FORM,
                source, original_name=source.name, source_role="selected_application_form",
                sha256=sha256(source.read_bytes()).hexdigest()))
            if include_email:
                email = tmp_path / "request.msg"
                email.write_bytes(b"request email")
                deps.FileAssetRepository(session).create(FileAsset("email", "P1", FileAssetType.ATTACHMENT,
                    email, original_name=email.name, source_role="email_source",
                    sha256=sha256(email.read_bytes()).hexdigest()))
            resources = deps.ExternalResourceRepository(session)
            resources.upsert(ExternalResource("root", ExternalResourceType.PROJECT_OUTPUT_ROOT, output))
            resources.upsert(ExternalResource("template", ExternalResourceType.PROJECT_FOLDER_TEMPLATE, template))
            session.commit()
        _ok(client.post("/api/projects/P1/basic-information/confirm", json={"confirmed_by": "operator", "values": {
            "dl_number": "DL-2026-05-P1", "project_type": "NPD", "product_description": "Connector",
            "tests_to_be_performed": "Qualification Testing", "requested_by": "Alice", "project_leader": "Engineer",
            "test_item": "Qualification Testing",
            "lab_performing_tests": "Dongguan", "date_lab_received_samples": "2026-09-05",
            "condition_of_samples_when_received": "Acceptable"}}))
        fee_draft = _ok(client.get("/api/projects/P1/confirmed-matrix/fee-draft"))
        fee_rows = [{
            "source_line_id": f"{line['line_id']}:{token}:{index}",
            "confirmed_group_id": line["confirmed_group_id"],
            "confirmed_row_id": line["confirmed_row_id"],
            "step_token": token, "step_index": index,
            "spend_time": "0", "unit_price": "0", "unit_type": "per sample",
            "units": "1", "base_fee": "0", "discount": "0%", "testing_fee": "0",
        } for group in fee_draft["groups"] for line in group["line_items"]
          for index, token in enumerate(line["step_tokens"])]
        assert fee_rows
        pricing = _ok(client.put("/api/projects/P1/confirmed-matrix/fee-evaluation/pricing-draft",
                                 json={"rows": fee_rows, "summary": {
                                     "condition_confirmation_spend_time": "0",
                                     "external_cost": "0", "lab_manpower_hourly_rate": "200",
                                 }}))
        _ok(client.post("/api/projects/P1/confirmed-fee/versions", json={
            "confirmed_by": "operator", "expected_pricing_draft_edit_id": pricing["saved_draft_edit_id"],
            "expected_generation": pricing["saved_generation"],
            "expected_payload_fingerprint": pricing["saved_payload_fingerprint"],
            "expected_validation_token": pricing["saved_validation_token"],
            "summary": {key: "0" for key in ("testing_fee_total", "working_hours", "lab_manpower_cost", "external_cost", "grand_cost")}}))

        staged_paths = []

        def write_document(self, **kwargs):
            path = kwargs["output_path"]
            staged_paths.append(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fake Office record with confirmed Matrix")
            return path

        def write_fee(self, **kwargs):
            path = write_document(self, **kwargs)
            return FeeEvaluationWorkbookWriteResult(output_path=path, status="generated")

        def write_feedback(self, **kwargs):
            return write_document(self, **kwargs), ()

        monkeypatch.setattr(deps.TestRecordDocumentGateway, "generate_from_confirmed_matrix", write_document)
        monkeypatch.setattr(deps.FeeEvaluationWorkbookGateway, "generate_matrix_basic_fill", write_fee)
        monkeypatch.setattr(deps.CustomerFeedbackWorkbookGateway, "generate", write_feedback)
        monkeypatch.setattr(OfficeFacade, "write_word_application_form_fields_with_owned_session", _unexpected_application_writer)

        url = "/api/projects/P1/project-folder/generation"
        preview = _ok(client.get(url + "/preview"))
        readiness = preview["workspace_preview"]["file_preflight"]
        assert readiness["directory_status"] == "ready"
        assert readiness["package_ready"] is False  # The Application Form still needs archiving.
        assert len(readiness["items"]) == 6
        assert not tuple(output.iterdir()), "Preflight must not create a project folder"
        assert next(item for item in readiness["items"] if item["key"] == "test_status")["status"] == "ready"
        source.unlink()
        missing_source_preview = _ok(client.get(url + "/preview"))
        material_error = next(item for item in missing_source_preview["workspace_preview"]["file_preflight"]["items"]
                              if item["key"] == "materials")
        assert material_error["status"] == "blocked"
        assert preview["expected_context"] != missing_source_preview["expected_context"]
        stale = client.post(url + "/start", json={"expected_context": preview["expected_context"], "request_id": "stale-source"})
        assert stale.status_code == 409
        assert not callbacks and not tuple(output.iterdir())
        source.write_bytes(received_request)
        preview = _ok(client.get(url + "/preview"))
        request = {"expected_context": preview["expected_context"], "request_id": "whole-chain"}
        started = _ok(client.post(url + "/start", json=request))
        assert len(callbacks) == 1
        callbacks.pop()()  # One backend job runs all services; no further frontend write requests.
        completed = _ok(client.get(url))
        assert completed["status"] == "completed", completed
        assert completed["completed_steps"] == ["workspace", "materials", "check", "customer_feedback_form",
                                              "fee_form", "test_record", "test_status", "application_form",
                                              "llcr_cr_records"]
        # Regenerable Office inputs must not inherit the durable journal's deep hash path.
        assert staged_paths
        for path in staged_paths:
            relative_parent = path.parent.relative_to(settings.data_dir)
            assert len(str(relative_parent)) < 100, relative_parent
            assert started["operation_id"] in relative_parent.parts
        with sessions() as session:
            records = deps.get_project_output_record_service(session).list_records("P1")
            assert {record.output_kind.value for record in records} == {
                "customer_feedback_form", "test_status",
            }
            workspace = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
            assert workspace.official_folder_path.is_dir()
            assert workspace.official_folder_path.name == "DL-2026-05-P1 Connector Qualification Testing"
            collected = deps.ProjectRequestMaterialCollectionRepository(session).latest_by_project("P1")
            assert collected is not None
        form_paths = _ordinary_form_paths(workspace)
        files = _file_facts([Path(record.output_path) for record in records]
                            + [form_paths["fee_form"], form_paths["test_record"]])
        working_request = workspace.official_folder_path / "Submitted Material" / source.name
        assert source.read_bytes() == working_request.read_bytes() == received_request
        working_facts = working_request.read_bytes(), working_request.stat().st_mtime_ns
        if include_email:
            collected_email = next((workspace.official_folder_path / "E-mail").iterdir())
            original_email = collected_email.read_bytes()
            collected_email.write_bytes(b"operator-edited request email")
            material_conflict = _ok(client.get(url + "/preview"))
            assert material_conflict["start_blockers"] == []
            assert material_conflict["workspace_preview"]["status"] == "completed"
            assert any("Request materials" in item for item in material_conflict["review_conflicts"])
            collected_email.write_bytes(original_email)
        after_preview = _ok(client.get(url + "/preview"))
        forms_url = "/api/projects/P1/project-folder/required-forms/preview"
        after_items = {item["key"]: item for item in _ok(client.get(forms_url))["items"]}
        for key in ("customer_feedback_form", "test_status"):
            assert after_items[key]["status"] == "current", after_items[key]
        for key in ("fee_form", "test_record"):
            assert (after_items[key]["status"], after_items[key]["action"]) == ("ready", "generate")
        locked_target = form_paths["test_record"]
        reads = []
        original_open = Path.open
        def locked_open(path, *args, **kwargs):
            if path == locked_target:
                reads.append(path)
                raise PermissionError("Isolated output lock")
            return original_open(path, *args, **kwargs)
        with monkeypatch.context() as patch:
            patch.setattr(Path, "open", locked_open)
            locked_preview = _ok(client.get(url + "/preview"))
        locked_items = {item["key"]: item for item in locked_preview["workspace_preview"]["file_preflight"]["items"]}
        assert not reads and locked_preview["start_blockers"] == []
        assert locked_items["test_record"]["status"] == "ready"
        assert locked_items["test_status"]["status"] == "current"
        record_template = template / "FDQF-E-036 Test Record.docx"
        record_template.write_bytes(b"controlled template revision 2")
        assert _ok(client.get(url + "/preview"))["expected_context"] != after_preview["expected_context"]
        template_changed = _ok(client.get(forms_url))
        template_changed_items = {item["key"]: item for item in template_changed["items"]}
        assert template_changed_items["test_record"]["action"] == "generate"
        assert template_changed_items["test_status"]["action"] == "skip"
        record_template.write_bytes(b"controlled template")
        revision = _ok(client.post("/api/projects/P1/matrix-revisions"))
        revision_id = revision["record"]["project_matrix_draft_id"]
        _ok(client.put(f"/api/projects/P1/matrix-drafts/{revision_id}", json={
            "groups": revision["groups"], "rows": revision["rows"], "cells": revision["cells"],
            "post_test_buffer_days": "0", "planned_test_start_date": "2026-09-06",
            "planned_test_complete_date": "2026-09-16",
            "estimated_completion_date": "2026-09-16",
        }))
        _ok(client.post(f"/api/projects/P1/matrix-drafts/{revision_id}/confirm-revision", json={
            "confirmed_by": "operator", "superseded_reason": "Updated completion date",
        }))
        stale_outputs = _ok(client.get(forms_url))
        stale_items = {item["key"]: item for item in stale_outputs["items"]}
        assert stale_items["fee_form"]["action"] == "blocked"
        assert stale_items["test_record"]["action"] == "generate"
        assert stale_items["test_status"]["action"] == "update"
        revised_fee_draft = _ok(client.get("/api/projects/P1/confirmed-matrix/fee-draft"))
        revised_fee_rows = [{
            "source_line_id": f"{line['line_id']}:{token}:{index}",
            "confirmed_group_id": line["confirmed_group_id"],
            "confirmed_row_id": line["confirmed_row_id"],
            "step_token": token, "step_index": index,
            "spend_time": "0", "unit_price": "0", "unit_type": "per sample",
            "units": "1", "base_fee": "0", "discount": "0%", "testing_fee": "0",
        } for group in revised_fee_draft["groups"] for line in group["line_items"]
          for index, token in enumerate(line["step_tokens"])]
        revised_pricing = _ok(client.put("/api/projects/P1/confirmed-matrix/fee-evaluation/pricing-draft",
                                  json={"rows": revised_fee_rows, "summary": {
                                      "condition_confirmation_spend_time": "0",
                                      "external_cost": "0", "lab_manpower_hourly_rate": "200",
                                  }}))
        _ok(client.post("/api/projects/P1/confirmed-fee/versions", json={
            "confirmed_by": "operator", "expected_pricing_draft_edit_id": revised_pricing["saved_draft_edit_id"],
            "expected_generation": revised_pricing["saved_generation"],
            "expected_payload_fingerprint": revised_pricing["saved_payload_fingerprint"],
            "expected_validation_token": revised_pricing["saved_validation_token"],
            "summary": {key: "0" for key in (
                "testing_fee_total", "working_hours", "lab_manpower_cost", "external_cost", "grand_cost"
            )},
        }))
        changed = _ok(client.get(forms_url))
        changed_items = {item["key"]: item for item in changed["items"]}
        assert changed_items["customer_feedback_form"]["action"] == "update"
        assert changed_items["fee_form"]["action"] == "generate", changed_items
        assert changed_items["test_record"]["action"] == "generate"
        assert changed_items["test_status"]["action"] == "update"
        assert _ok(client.post(url + "/start", json=request))["operation_id"] == started["operation_id"]
        assert _ok(client.post(url + "/resume", json={"operation_id": started["operation_id"]}))["status"] == "completed"
        assert not callbacks
        assert files == {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in files}
        assert (working_request.read_bytes(), working_request.stat().st_mtime_ns) == working_facts
        fee_target = form_paths["fee_form"]
        fee_target.write_bytes(b"operator changes must be retained")
        conflict = _ok(client.get(url + "/preview"))
        assert conflict["workspace_preview"]["status"] == "completed"
        assert conflict["start_blockers"] == []
        assert conflict["review_conflicts"] == []
        rejected = client.post(url + "/start", json={
            "expected_context": conflict["expected_context"], "request_id": "conflicting-update"})
        assert rejected.status_code == 409
        assert "already exists" in rejected.json()["detail"]
        assert not callbacks
        assert fee_target.read_bytes() == b"operator changes must be retained"
        rebuild_preview = _ok(client.get(url + "/preview?intent=backup_rebuild"))
        rebuilt = _ok(client.post(url + "/start", json={
            "expected_context": rebuild_preview["expected_context"], "request_id": "backup-rebuild",
            "conflict_strategy": "backup_and_recreate"}))
        callbacks.pop()()
        result = _ok(client.get(url))
        assert result["status"] == "completed", result
        assert result["operation_id"] == rebuilt["operation_id"]
        assert fee_target.read_bytes() != b"operator changes must be retained"
        history_root = workspace.local_workspace_path / "History" / "Folders"
        history = [path for path in history_root.iterdir()
                   if path.is_dir() and path.name.startswith(workspace.official_folder_path.name + " ")]
        assert len(history) == 1
        assert (history[0] / fee_target.name).read_bytes() == b"operator changes must be retained"
        fee_target.write_bytes(b"explicitly discarded output")
        overwrite_preview = _ok(client.get(url + "/preview?intent=backup_rebuild"))
        overwrite = client.post(url + "/start", json={
            "expected_context": overwrite_preview["expected_context"], "request_id": "delete-rebuild",
            "conflict_strategy": "overwrite_rebuild", "overwrite_confirmed": True})
        assert overwrite.status_code == 422
        assert not callbacks
        assert fee_target.read_bytes() == b"explicitly discarded output"
        assert not list(settings.data_dir.rglob("overwrite-old"))
        assert [path for path in history_root.iterdir()
                if path.is_dir() and path.name.startswith(workspace.official_folder_path.name + " ")] == history
    finally:
        app.dependency_overrides.clear()
        runner.pool.shutdown()
        engine.dispose()
