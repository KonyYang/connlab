"""New transport plus the existing canonical write fences use isolated fixtures."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.api import dependencies as deps
from backend.api.routes_project_file_generation import get_service, router
from backend.api.main import app
from backend.infrastructure.files.project_file_generation_journal import ProjectFileGenerationJournal
from backend.shared.config import Settings


@pytest.mark.parametrize("failure", [
    None, "missing_lab", "lost_saved_dates", "stale_stage", "official_overwrite", "official_replace_with_backup",
])
def test_create_files_updates_confirmed_application_fields_and_preserves_the_sample_table(tmp_path, failure, caplog):
    from copy import deepcopy
    from docx import Document
    from backend.infrastructure.office import OfficeFacade
    from tests.fixtures.real_style_application_forms import build_real_style_application_form

    original = build_real_style_application_form(tmp_path / "request.docx")
    document = Document(original)
    lab = document.tables[2]
    heading = document.add_paragraph("SECTION 2 TO BE COMPLETED BY THE TESTING LABORATORY")
    lab._tbl.addprevious(deepcopy(lab._tbl))
    lab._tbl.addprevious(heading._p)
    if failure == "missing_lab":
        lab.cell(0, 0).text = "Manual-only lab location"
    ltr = document.add_table(rows=1, cols=2)
    ltr.cell(0, 0).text = "Lab Test Request Number"
    ltr.cell(0, 1).text = "Previous LTR"
    document.save(original)

    office = OfficeFacade()
    reads = []
    verify = office.verify_saved_lab_fields

    def observe_readback(path, expected):
        reads.append((path, expected["received_date"]))
        return verify(path, expected)

    office.verify_saved_lab_fields = observe_readback
    caplog.set_level("INFO", logger="connlab.office")
    _exercise_application_form_refresh(
        tmp_path, original, office,
        read_date=lambda path: Document(path).tables[3].cell(1, 1).text,
        failure=failure,
    )
    import json
    records = [json.loads(row.getMessage()) for row in caplog.records if row.name == "connlab.office"]
    assert records and all(row["operation_id"] for row in records)
    assert all("12 Nov 2026" not in str(row) and str(tmp_path) not in str(row) for row in records)
    if failure in {"official_overwrite", "official_replace_with_backup"}:
        assert any(row["phase"] == "published_verify" and row.get("status") == "failed" for row in records)
        assert any(row["phase"] == "rollback" and row.get("status") == "passed" for row in records)
        original_sha = next(row["artifact"]["sha256"] for row in records if row["phase"] == "published_result")
        assert next(row["artifact"]["sha256"] for row in records if row["phase"] == "after_rollback") == original_sha
    if failure is None:
        target, = [p for p in tmp_path.rglob(original.name) if p.parent.name == "Submitted Material"]
        assert [date for path, date in reads if path == target] == ["10 Nov 2026"] + ["12 Nov 2026"] * 4
        assert any(row.get("location") == "submitted_material" and row.get("field") == "received_date"
                   and row["status"] == "passed" for row in records)
        for publication in (row for row in records if row["phase"] == "published_result"):
            stage, = [row for row in records if row["operation_id"] == publication["operation_id"]
                      and row["phase"] == "stage_copy" and "artifact" in row]
            assert stage["artifact"]["sha256"] == publication["artifact"]["sha256"] == publication["verified_sha256"]
            assert stage["artifact"]["path_id"] != publication["artifact"]["path_id"]


def _exercise_application_form_refresh(tmp_path, original, office, *, read_date, failure=None):
    """Exercise Create Files with the real publisher and a configurable Word adapter."""
    from pathlib import Path
    from shutil import copy2
    from types import SimpleNamespace

    from docx import Document
    from sqlalchemy.orm import Session
    from backend.api.routes_project_basic_information import router as basic_router
    from backend.application.project_application_form_write_back_service import ProjectApplicationFormWriteBackService
    from backend.application.project_basic_information_output import ProjectBasicInformationSnapshotReader
    from backend.application.project_file_generation_service import ProjectFileGenerationService
    from backend.application.project_output_record_service import ProjectOutputRecordService
    from backend.domain import ApplicationForm, FileAsset, FileAssetType, Project, ProjectTestPlanDraftStatus, SampleInfo
    from backend.infrastructure.files.generation_journal import GenerationJournal
    from backend.infrastructure.files.recoverable_project_file_publisher import ProjectFilePublicationGateway
    from backend.infrastructure.storage.database import create_engine, init_db
    from backend.infrastructure.storage.repositories import (
        ApplicationFormRepository, FileAssetRepository, ProjectBasicInformationRepository,
        ProjectOutputRecordRepository, ProjectRepository, SampleInfoRepository,
    )
    from tests.unit.test_project_file_generation_sources import adapter, linked

    project_id = "P1"
    record = linked(tmp_path)
    publisher = ProjectFilePublicationGateway()
    target = record.official_folder_path / "Submitted Material" / original.name
    copy2(original, target)
    original_hash = publisher.hash(original)
    engine = create_engine(f"sqlite:///{(tmp_path / 'refresh.sqlite3').as_posix()}")
    init_db(engine)
    try:
        with Session(engine) as session:
            projects = ProjectRepository(session)
            projects.create(Project(project_id, record.dl_number, "Connector", "Tester"))
            forms, assets = ApplicationFormRepository(session), FileAssetRepository(session)
            form = forms.create(ApplicationForm("F1", project_id, "E-3718", "H", "Tester"))
            forms.retain_original(form, data=original.read_bytes(), source_name=original.name, output_name=original.name,
                                  source_asset_id="A1", values={}, expected_revision=0)
            samples = SampleInfoRepository(session)
            samples.create(SampleInfo("S1", project_id, "Confirmed test sample", "PN-CONFIRMED", row_index=1))
            samples.create(SampleInfo("S2", project_id, "Second confirmed sample", "PN-SECOND", row_index=2))
            assets.create(FileAsset(
                "A1", project_id, FileAssetType.APPLICATION_FORM, original,
                original_name=original.name, sha256=original_hash,
            ))
            session.commit()
            reviewed = [SimpleNamespace(
                draft_id="D1", project_id=project_id, version=1, reviewed_at="2026-11-01",
                updated_at="2026-11-01", status=ProjectTestPlanDraftStatus.REVIEWED,
            )]
            outputs = ProjectOutputRecordService(
                project_store=projects, output_store=ProjectOutputRecordRepository(session),
                draft_store=SimpleNamespace(
                    list_by_project=lambda _: reviewed,
                    get=lambda draft_id: next(draft for draft in reviewed if draft.draft_id == draft_id),
                ),
            )
            components = adapter(tmp_path, workspace=record)
            components.basic = ProjectBasicInformationSnapshotReader(ProjectBasicInformationRepository(session))
            components.resources = SimpleNamespace(get_by_type=lambda _: None)
            components.outputs, components.commit, components.files = outputs, session.commit, publisher
            from backend.infrastructure.files.project_folder_required_forms_gateway import ProjectFolderRequiredFormsFileGateway
            components.application = ProjectApplicationFormWriteBackService(
                project_store=projects, workspace_store=components.workspaces,
                application_form_store=forms, file_asset_store=assets,
                basic_information_reader=components.basic,
                project_schedule_reader=SimpleNamespace(get_latest_confirmed=lambda _: SimpleNamespace(
                    context_signature=f"schedule-{reviewed[-1].draft_id}",
                    estimated_completion_date="30 Nov 2026",
                )),
                output_record_service=outputs, file_gateway=ProjectFolderRequiredFormsFileGateway(), office=office,
            )
            queue = []
            service = ProjectFileGenerationService(
                journal=ProjectFileGenerationJournal(tmp_path / "journal"),
                shared=GenerationJournal(tmp_path / "shared"), components=lambda: components,
                submit=lambda fn, *args: queue.append((fn, args)),
                check_other_writes=lambda _: None, files=publisher,
            )
            isolated = FastAPI()
            isolated.include_router(router)
            isolated.include_router(basic_router)
            isolated.dependency_overrides[get_service] = lambda: service
            isolated.dependency_overrides[deps.get_session] = lambda: session
            settings = Settings(
                data_dir=tmp_path / "data", database_path=tmp_path / "refresh.sqlite3",
                projects_dir=tmp_path / "projects", templates_dir=tmp_path / "templates",
            )
            isolated.dependency_overrides[deps.get_settings] = lambda: settings
            client = TestClient(isolated)
            basic_url = f"/api/projects/{project_id}/basic-information"
            file_url = f"/api/projects/{project_id}/project-folder/files"
            fields = {
                "dl_number": record.dl_number, "project_type": "NPD",
                "product_description": "Connector", "applicable_specifications": "IEC 62368-1",
                "test_item": "Qualification", "tests_to_be_performed": "Safety test", "requested_by": "Tester",
                "project_leader": "Lab User", "lab_performing_tests": "Dongguan",
                "condition_of_samples_when_received": "Acceptable",
                "project_no": "PRJ-101", "sample_status": "Production",
            }

            def confirm(date, *, requested_by="Tester", leader="Lab User"):
                response = client.post(basic_url + "/confirm", json={
                    "values": {**fields, "date_lab_received_samples": date, "requested_by": requested_by,
                               "project_leader": leader},
                    "confirmed_by": "Lab User",
                })
                assert response.status_code == 200, response.text
                session.commit()
                assert len(components.basic.get_latest_confirmed(project_id).sample_rows) == 2

            def preview():
                response = client.get(file_url)
                assert response.status_code == 200, response.text
                choices = response.json()
                return choices["workspace_token"], next(
                    item for item in choices["items"] if item["key"] == "application_form"
                )

            def regenerate(request_id, *, failed_fields=(), stage_mismatch=False, overwrite=False, extra_choices=()):
                workspace_token, item = preview()
                assert item["status"] == "exists" and item["source_token"], item
                response = client.post(file_url + "/start", json={
                    "request_id": request_id, "workspace_token": workspace_token, "items": [{
                        "key": item["key"], "source_token": item["source_token"],
                        "action": "overwrite" if overwrite else "replace_with_backup",
                    }, *extra_choices],
                })
                assert response.status_code == 202, response.text
                operation_id = response.json()["operation_id"]
                run, args = queue.pop()
                run(*args)
                result = client.get(file_url + "/operations/" + operation_id).json()
                if stage_mismatch:
                    item, = result["items"]
                    assert item["status"] == "failed"
                    assert "differs from the verified Word file" in item["message"]
                    assert result["summary"]["replaced"] == 0 and not item.get("application_backfill")
                    return
                if failed_fields:
                    item = result["items"][0]
                    assert item["status"] == "failed", item
                    assert result["status"] == "completed" and result["outcome"] == "partial"
                    assert result["summary"]["replaced"] == 0
                    assert {issue["field"] for issue in item["application_issues"]} == set(failed_fields)
                    assert all(issue["section"] == "Section 2" for issue in item["application_issues"])
                    assert not item.get("application_backfill")
                    comparisons = {row["field"]: row for row in item["application_details"]["section2"]}
                    if failure in {"lost_saved_dates", "official_overwrite", "official_replace_with_backup"}:
                        date = comparisons["Date Lab Received Samples"]
                        assert date["confirmed_value"] == "12 Nov 2026"
                        assert date["saved_value"] == "10 Nov 2026"
                    if failure in {"official_overwrite", "official_replace_with_backup"}:
                        assert "restor" in item["message"].lower()
                        assert "updated" not in item["application_details"]
                        assert result["summary"]["generated"] == 1
                        following = result["items"][1]
                        assert following["key"] == "test_status" and following["status"] == "completed"
                    return
                assert result["summary"]["replaced"] == 1, result
                item, = result["items"]
                assert item["status"] == "completed"
                assert item["application_backfill"]["updated"] > 0
                assert item["application_backfill"]["needs_review"] == len(item.get("application_issues", []))
                details = item["application_details"]
                assert details["verification_source"] == "submitted_material"
                assert len(details["updated"]) == item["application_backfill"]["updated"]
                assert len(details["unchanged"]) == item["application_backfill"]["unchanged"]
                assert details["sample_table"] == "preserved"
                saved = client.get(file_url).json()["operation"]["items"][0]
                assert saved["application_details"] == details
                assert saved["application_backfill"] == item["application_backfill"]
                assert saved.get("application_issues") == item.get("application_issues")
                return record.local_workspace_path / Path(item["backup_path"])

            confirm("10 Nov 2026")
            if failure == "missing_lab":
                regenerate("missing", failed_fields=["Lab Performing the Tests"])
                assert publisher.hash(target) == original_hash
                return
            first_backup = regenerate("first")
            assert read_date(target) == "10 Nov 2026"
            assert Document(target).tables[1]._tbl.xml == Document(original).tables[1]._tbl.xml
            assert publisher.hash(first_backup) == original_hash
            first_hash = publisher.hash(target)

            draft_saved = client.put(basic_url + "/draft", json={
                "values": {**fields, "date_lab_received_samples": "10 Nov 2026", "project_leader": "Draft Lead"},
            })
            assert draft_saved.status_code == 200, draft_saved.text
            session.commit()
            assert any("unconfirmed" in warning for warning in preview()[1]["warnings"])

            assert Document(target).tables[3].cell(0, 3).text == "Lab User"

            confirm("12 Nov 2026", requested_by="New Requestor", leader="Confirmed Lead")
            reviewed.append(SimpleNamespace(
                draft_id="D2", project_id=project_id, version=2, reviewed_at="2026-11-02",
                updated_at="2026-11-02", status=ProjectTestPlanDraftStatus.REVIEWED,
            ))
            assert not preview()[1]["warnings"]
            if failure in {"official_overwrite", "official_replace_with_backup"}:
                registrations = [row.output_record_id for row in outputs.list_records(project_id)]
                verify = office.verify_saved_lab_fields
                official_reads = []
                previous_form = tmp_path / "previous-official.docx"
                copy2(target, previous_form)

                def read_previous_form_at_official_path(path, expected):
                    if path != target:
                        return verify(path, expected)
                    official_reads.append(path)
                    assert read_date(target) == "12 Nov 2026"
                    # Model Word showing the previous saved Section 2 only when opened at the final path.
                    return verify(previous_form, expected)

                office.verify_saved_lab_fields = read_previous_form_at_official_path
                # A later independent output in the same batch must still publish and register.
                components.confirmed.value = SimpleNamespace(
                    version=SimpleNamespace(confirmed_matrix_id="M1", confirmed_revision=1),
                    rows=[], groups=[], step_quantities=[],
                )

                def stage_test_status(*, stage_dir, target_name, **_):
                    from openpyxl import Workbook
                    path = stage_dir / target_name
                    Workbook().save(path)
                    return path

                components.staging = SimpleNamespace(generate=stage_test_status)
                status = next(row for row in client.get(file_url).json()["items"] if row["key"] == "test_status")
                regenerate("official-readback", failed_fields=["Date Lab Received Samples", "Lab Personnel Assigned"],
                           overwrite=failure == "official_overwrite",
                           extra_choices=[{"key": "test_status", "action": "generate_missing",
                                           "source_token": status["source_token"]}])
                assert official_reads == [target]
                assert publisher.hash(target) == first_hash
                assert read_date(target) == "10 Nov 2026"
                assert publisher.hash(first_backup) == original_hash
                all_records = outputs.list_records(project_id)
                assert [row.output_record_id for row in all_records if row.output_path == str(target)] == registrations
                assert any(Path(row.output_path).name.endswith("test status.xlsx") for row in all_records)
                return
            if failure == "stale_stage":
                prepare = publisher.prepare

                def substitute_before_publication(journal, state, item, generated):
                    copy2(original, generated)
                    return prepare(journal, state, item, generated)

                publisher.prepare = substitute_before_publication
                regenerate("stale-stage", stage_mismatch=True)
                assert publisher.hash(target) == first_hash
                assert publisher.hash(first_backup) == original_hash
                return
            if failure == "lost_saved_dates":
                write = office.write_word_application_form_fields_with_owned_session

                def lose_dates_on_save(path, fields, **options):
                    result = write(path, fields, **options)
                    saved = Document(path)
                    saved.tables[3].cell(1, 1).text = "10 Nov 2026"
                    saved.tables[3].cell(1, 3).text = ""
                    saved.save(path)
                    return result

                office.write_word_application_form_fields_with_owned_session = lose_dates_on_save
                regenerate("lost", failed_fields=["Date Lab Received Samples", "Estimated Completion Date"])
                assert publisher.hash(target) == first_hash
                assert publisher.hash(first_backup) == original_hash
                return
            second_backup = regenerate("second")
            assert publisher.hash(second_backup) == first_hash
            assert read_date(second_backup) == "10 Nov 2026"
            assert read_date(target) == "12 Nov 2026"
            regenerated = Document(target)
            assert regenerated.tables[1]._tbl.xml == Document(original).tables[1]._tbl.xml
            assert regenerated.tables[0].cell(0, 1).text == "New Requestor"
            assert regenerated.tables[0].cell(2, 1).text == "PRJ-101"
            assert regenerated.tables[0].cell(2, 3).text == "NPD"
            assert regenerated.tables[0].cell(3, 5).text == "Production"
            assert regenerated.tables[0].cell(3, 1).text == "Safety test"
            assert regenerated.tables[0].cell(3, 3).text == "Validation"
            summary, section_two = regenerated.tables[2:4]
            assert [summary.cell(row, column).text for row, column in ((0, 1), (0, 3), (1, 1), (1, 3), (2, 1))] == [
                "Connector Lab", "Charlie Tester", "2026-04-28", "2026-05-15", "Good",
            ]
            assert [section_two.cell(row, column).text for row, column in ((0, 1), (0, 3), (1, 1), (1, 3), (2, 1))] == [
                "Dongguan", "Confirmed Lead", "12 Nov 2026", "30 Nov 2026", "Acceptable",
            ]
            assert publisher.hash(original) == original_hash

            manual_copy = Document(target)
            manual_copy.add_paragraph("Manual Word edit")
            manual_copy.save(target)
            manual_hash = publisher.hash(target)
            item = preview()[1]
            assert item["source_token"] and item["default_action"] == "skip"
            assert publisher.hash(target) == manual_hash
            original.unlink()
            third_backup = regenerate("third", overwrite=True)
            assert publisher.hash(third_backup) == manual_hash
            # Alternate both real publishers after external deletion. Neither may
            # restore older request fields or consume a manual intermediate edit.
            after_batch = target.read_bytes()
            single = components.application.write_back(project_id)
            session.commit()
            assert single.backup_path.read_bytes() == after_batch
            for doc in (Document(target), Document(single.backup_path)):
                assert doc.tables[0].cell(0, 1).text == "New Requestor"
                assert doc.tables[0].cell(3, 1).text == "Safety test"
                assert doc.tables[3].cell(0, 3).text == "Confirmed Lead"
                assert doc.tables[1]._tbl.xml == regenerated.tables[1]._tbl.xml
            after_single = target.read_bytes()
            fourth_backup = regenerate("fourth")
            assert fourth_backup.read_bytes() == after_single
            assert Document(target).tables[0].cell(0, 1).text == "New Requestor"
            assert Document(target).tables[0].cell(3, 1).text == "Safety test"
            assert all(p.text != "Manual Word edit" for p in Document(target).paragraphs)
            assert read_date(target) == "12 Nov 2026"
    finally:
        engine.dispose()


def test_file_api_accepts_only_choices_and_server_tokens_and_returns_202():
    class Service:
        def start(self, project_id, request):
            return {"project_id": project_id, "request_id": request["request_id"]}
    isolated = FastAPI()
    isolated.include_router(router)
    isolated.dependency_overrides[get_service] = Service
    client = TestClient(isolated)
    payload = {"request_id": "r", "workspace_token": "trusted", "items": [
        {"key": "test_status", "source_token": "matrix", "action": "generate_missing"}]}
    assert client.post("/api/projects/p1/project-folder/files/start", json=payload).status_code == 202
    assert client.post("/api/projects/p1/project-folder/files/start", json={**payload, "target_path": "C:/arbitrary"}).status_code == 422


@pytest.mark.parametrize("status", ["queued", "running", "interrupted", "corrupted"])
@pytest.mark.parametrize("suffix", ["/project-folder/application-form/write-back", "/request-material/collect"])
def test_new_operation_fences_retained_writers_even_without_live_worker(tmp_path, status, suffix):
    settings = Settings(data_dir=tmp_path / "data", projects_dir=tmp_path / "projects",
        templates_dir=tmp_path / "templates", database_path=tmp_path / "fixture.sqlite")
    journal = ProjectFileGenerationJournal(settings.data_dir / "project_file_generation")
    state = journal.create("p1", "r", "signature", "workspace", [])
    if status == "corrupted":
        (journal.project_path("p1") / "operation.json").write_text("{}", encoding="utf-8")
    else:
        state["status"] = status
        journal.save(state)
    app.dependency_overrides[deps.get_settings] = lambda: settings
    try:
        response = TestClient(app, raise_server_exceptions=False).post("/api/projects/p1" + suffix)
        assert response.status_code == 409, response.text
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(("suffix", "folder"), [
    ("open-local", "local"), ("open-public", "public"), ("open-closed", "approved"),
])
@pytest.mark.parametrize("live_lock", [False, True])
@pytest.mark.parametrize("registry_state", ["active", "trash"])
def test_folder_open_during_generation_preserves_registry_access_without_explorer(tmp_path, suffix, folder, live_lock, registry_state):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    from backend.application.project_folder_open_service import ProjectFolderOpenService, ProjectFolderOpenResult
    from backend.domain import Project
    from backend.infrastructure.files.generation_journal import GenerationJournal
    from backend.infrastructure.storage.database import Base, create_session_factory
    from backend.infrastructure.storage.repositories.project import ProjectRepository

    settings = Settings(data_dir=tmp_path / "data", database_path=tmp_path / "isolated.sqlite",
        projects_dir=tmp_path / "projects", templates_dir=tmp_path / "templates")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = create_session_factory(engine)
    with sessions() as session:
        ProjectRepository(session).create(Project(project_id="p1", project_no=None, product_name="Fixture", requestor="Tester", registry_state=registry_state))
        session.commit()
    def isolated_session():
        with sessions() as session:
            yield session
    journal = ProjectFileGenerationJournal(settings.data_dir / "project_file_generation")
    state = journal.create("p1", "r", "signature", "workspace", [])
    state["status"] = "interrupted"
    journal.save(state)
    opened = []
    def open_directory(path):
        opened.append(path)
        return ProjectFolderOpenResult("p1", "opened", "Opened", path)
    context = SimpleNamespace(
        local_official_folder_path=tmp_path / "local", local_official_folder_available=True,
        public_open_path=tmp_path / "public", public_open_folder_available=True,
        public_closed_path=tmp_path / "approved", public_closed_folder_available=True,
    )
    service = ProjectFolderOpenService(workflow_service=SimpleNamespace(context=lambda _: context),
        gateway=SimpleNamespace(open_directory=open_directory))
    app.dependency_overrides[deps.get_settings] = lambda: settings
    app.dependency_overrides[deps.get_session] = isolated_session
    app.dependency_overrides[deps.get_project_folder_open_service] = lambda: service
    try:
        lock = GenerationJournal(settings.data_dir / "project_folder_generation").lock("p1") if live_lock else nullcontext()
        with lock:
            response = TestClient(app).post(f"/api/projects/p1/folder/{suffix}")
        if registry_state == "active":
            assert response.status_code == 200, response.text
            assert opened == [tmp_path / folder]
        else:
            assert response.status_code == 409, response.text
            assert response.json()["detail"]["code"] == "project_registry_read_only"
            assert opened == []
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_open_backup_transport_only_accepts_a_server_operation_id(tmp_path, monkeypatch):
    from backend.api import routes_project_file_generation as route

    operation_id = "a" * 32
    history = tmp_path / "History"
    batch = history / "2026-12-02_14-30-25"
    sent, opened = [], []

    class Service:
        def backup_location(self, project_id, requested_operation):
            sent.append((project_id, requested_operation))
            return history, batch if requested_operation else None

    isolated = FastAPI()
    isolated.include_router(router)
    isolated.dependency_overrides[get_service] = Service
    monkeypatch.setattr(route, "open_explorer_folder", lambda directory, *, select: opened.append((directory, select)))
    with TestClient(isolated) as client:
        url = "/api/projects/p1/project-folder/files/open-backup"
        assert client.post(url, json={"path": "C:/arbitrary"}).status_code == 422
        assert client.post(url, json={"operation_id": "../../arbitrary"}).status_code == 422
        assert client.post(url, json={"operation_id": operation_id}).json() == {"status": "opened"}
        assert client.post(url, json={}).json() == {"status": "opened"}
    assert sent == [("p1", operation_id), ("p1", None)]
    assert opened == [(str(history), str(batch)), (str(history), None)]


@pytest.mark.parametrize("registry_state", ["active", "trash"])
def test_open_backup_during_interruption_keeps_existing_registry_access(tmp_path, monkeypatch, registry_state):
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    from backend.api import routes_project_file_generation as route
    from backend.domain import Project
    from backend.infrastructure.files.generation_journal import GenerationJournal
    from backend.infrastructure.storage.database import Base, create_session_factory
    from backend.infrastructure.storage.repositories.project import ProjectRepository

    settings = Settings(data_dir=tmp_path / "data", projects_dir=tmp_path / "projects",
        templates_dir=tmp_path / "templates", database_path=tmp_path / "fixture.sqlite")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = create_session_factory(engine)
    with sessions() as session:
        ProjectRepository(session).create(Project(project_id="p1", project_no=None,
            product_name="Fixture", requestor="Tester", registry_state=registry_state))
        session.commit()

    def isolated_session():
        with sessions() as session:
            yield session

    journal = ProjectFileGenerationJournal(settings.data_dir / "project_file_generation")
    state = journal.create("p1", "r", "signature", "workspace", [])
    state["status"] = "interrupted"
    journal.save(state)
    history = tmp_path / "History"
    opened = []

    class Service:
        def backup_location(self, project_id, operation_id):
            return history, None

    monkeypatch.setattr(route, "open_explorer_folder", lambda directory, *, select: opened.append((directory, select)))
    app.dependency_overrides[deps.get_settings] = lambda: settings
    app.dependency_overrides[deps.get_session] = isolated_session
    app.dependency_overrides[get_service] = Service
    try:
        with GenerationJournal(settings.data_dir / "project_folder_generation").lock("p1"):
            response = TestClient(app).post("/api/projects/p1/project-folder/files/open-backup")
        if registry_state == "active":
            assert response.status_code == 200, response.text
            assert opened == [(str(history), None)]
        else:
            assert response.status_code == 409, response.text
            assert response.json()["detail"]["code"] == "project_registry_read_only"
            assert not opened
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
