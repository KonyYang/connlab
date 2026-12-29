"""New-process recovery through the real runner, SQLite and fake form generator."""

from pathlib import Path
from hashlib import sha256
import json
import os
import runpy
import subprocess
import sys
import shutil
import stat
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine

from backend.api import dependencies as deps
from backend.api.project_folder_generation_composition import ProjectFolderGenerationRunner
from backend.api.project_folder_preflight import contact_record_preflight
from backend.domain import Project, ProjectStatus, FileAsset, FileAssetType, LtrRecord, LtrStatus
from backend.domain import ExternalResource, ExternalResourceType
from backend.application.official_project_workspace_service import OfficialWorkspacePreview, OfficialWorkspaceRecord
from backend.application.project_basic_information_service import ConfirmProjectBasicInformationCommand
from backend.application.project_folder_generation_service import ProjectFolderGenerationService, ProjectFolderInUseError
from backend.infrastructure.files.generation_journal import GenerationJournal, fingerprint
from backend.infrastructure.files.recoverable_output_publisher import RecoverableOutputPublisher
from backend.infrastructure.files.recoverable_workspace_publisher import RecoverableWorkspacePublisher
from backend.infrastructure.official_workspace_manifest import (
    OfficialWorkspaceManifest, OfficialWorkspaceManifestGateway, stable_folder_identity,
)
from backend.infrastructure.storage.database import Base, create_session_factory
from backend.infrastructure.storage.project_schedule_schema_migration import bootstrap_project_schedule_schema
from backend.shared.config import Settings
from backend.application.project_application_form_write_back_service import ProjectApplicationFormWriteBackService
from backend.infrastructure.files.project_folder_required_forms_gateway import ProjectFolderRequiredFormsFileGateway
from backend.infrastructure.files.project_folder_required_forms_gateway import RecoverableContactRecordPublisher


@pytest.fixture
def tmp_path(portable_tmp_path):
    """Reserve the path budget for the workspace and its controlled file names."""
    return portable_tmp_path


def test_recovery_identity_ignores_unused_template_locations_but_tracks_managed_files(tmp_path):
    from dataclasses import replace
    from backend.shared.config import TestRecordSettings

    settings = _settings(tmp_path)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    Base.metadata.create_all(engine)
    bootstrap_project_schedule_schema(engine)
    sessions = create_session_factory(engine)
    folder = tmp_path / "Template"
    folder.mkdir()
    word = folder / "FDQF-E-036 Test Record.docx"
    word.write_bytes(b"approved")
    external_word, external_ir = tmp_path / "old.docx", tmp_path / "old.xlsx"
    external_word.write_bytes(b"old record")
    external_ir.write_bytes(b"old insulation form")
    with sessions.begin() as session:
        deps.ProjectRepository(session).create(Project("P1", "DL-001", "Connector", "Test", ProjectStatus.DRAFT))
        deps.ExternalResourceRepository(session).upsert(
            ExternalResource("template", ExternalResourceType.PROJECT_FOLDER_TEMPLATE, folder))
    runner = ProjectFolderGenerationRunner(sessions, settings)
    try:
        expected = runner.context("P1")
        runner.settings = replace(settings, test_record=TestRecordSettings(template_path=external_word))
        assert runner.context("P1") == expected
        with sessions.begin() as session:
            deps.ExternalResourceRepository(session).upsert(
                ExternalResource("ir", ExternalResourceType.IR_DWV_RECORD_TEMPLATE, external_ir))
        assert runner.context("P1") == expected
        with sessions.begin() as session:
            deps.ExternalResourceRepository(session).upsert(
                ExternalResource("application", ExternalResourceType.APPLICATION_FORM_TEMPLATE, external_word))
        assert runner.context("P1") == expected
        external_word.unlink()
        external_ir.unlink()
        assert runner.context("P1") == expected
        managed_ir = folder / "FDQF-E-033 IR&DWV.xlsx"
        managed_ir.write_bytes(b"managed workbook")
        before_registration = runner.context("P1")
        with sessions.begin() as session:
            deps.ExternalResourceRepository(session).upsert(
                ExternalResource("ir", ExternalResourceType.IR_DWV_RECORD_TEMPLATE, managed_ir))
        assert runner.context("P1") == before_registration
        word.write_bytes(b"revised")
        assert runner.context("P1") != before_registration
    finally:
        runner.pool.shutdown()
        engine.dispose()


@pytest.mark.parametrize("change,can_resume", [
    ("application_only", True), ("application_directory", True), ("application_directory_changed", False),
    ("ir_not_selected", True), ("managed_ir_selected", True),
    ("managed_ir_alias_missing", True), ("managed_word_selected", True), ("external_ir_selected", False),
    ("external_word_selected", False), ("managed_word_changed", False),
    ("unreadable_old_resource", False),
])
def test_resume_historical_templates_requires_exact_original_inputs(tmp_path, monkeypatch, change, can_resume):
    from backend.infrastructure.files.generation_journal import fingerprint

    settings = _settings(tmp_path)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    Base.metadata.create_all(engine)
    bootstrap_project_schedule_schema(engine)
    sessions = create_session_factory(engine)
    folder = settings.templates_dir
    folder.mkdir()
    managed_word = folder / "FDQF-E-036 Test Record.docx"
    managed_word.write_bytes(b"approved Word")
    app_template = tmp_path / "obsolete E-3718.docx"
    if change.startswith("application_directory"):
        app_template = tmp_path / "Old templates"
        app_template.mkdir()
        (app_template / "request.docx").write_bytes(b"old application template")
    else:
        app_template.write_bytes(b"old application template")
    external_ir = tmp_path / "old IR&DWV.xlsx"
    external_ir.write_bytes(b"different IR source")
    resources = [ExternalResource("application", ExternalResourceType.APPLICATION_FORM_TEMPLATE, app_template)]
    selected_ir = change in {"external_ir_selected", "managed_ir_selected", "managed_ir_alias_missing"}
    if selected_ir or change == "ir_not_selected":
        ir_path = external_ir
        if change == "managed_ir_selected":
            ir_path = folder / "FDQF-E-033 IR&DWV.xlsx"
            ir_path.write_bytes(b"managed IR form")
        if change == "managed_ir_alias_missing":
            ir_path = folder / "FDQF-E-033 old IR&DWV.xlsx"
            (folder / "FDQF-E-033 active IR&DWV.xlsx").write_bytes(b"current managed IR form")
        resources.append(ExternalResource("ir", ExternalResourceType.IR_DWV_RECORD_TEMPLATE, ir_path))
    resources.extend([
        ExternalResource("template", ExternalResourceType.PROJECT_FOLDER_TEMPLATE, folder),
        ExternalResource("output", ExternalResourceType.PROJECT_OUTPUT_ROOT, settings.projects_dir),
    ])
    with sessions.begin() as session:
        project = Project("P1", "DL-001", "Fixture", "Test", ProjectStatus.DRAFT)
        deps.ProjectRepository(session).create(project)
        for resource in resources:
            deps.ExternalResourceRepository(session).upsert(resource)
        project = deps.ProjectRepository(session).get("P1")
    # A frozen pre-upgrade approval for this empty project, independent of the new resolver.
    def hash_file(path):
        return sha256(path.read_bytes()).hexdigest() if path.exists() else None

    old_word_path = {"external_word_selected": app_template, "managed_word_selected": managed_word}.get(change)
    old_word = (str(old_word_path), hash_file(old_word_path)) if old_word_path else ("None", None)
    def old_template_hash(path):
        if path.is_dir():
            return fingerprint([(item.name, hash_file(item)) for item in sorted(path.iterdir())])
        return hash_file(path)

    original = fingerprint({
        "project": project, "assets": [], "source_files": [], "forms": [], "ltrs": [],
        "matrix": None, "schedule": None, "basic": None, "fee": None,
        "resources": resources, "templates": [
            (str(item.path), old_template_hash(item.path))
            for item in resources if item.resource_type is not ExternalResourceType.PROJECT_OUTPUT_ROOT
        ],
        "test_record_template": old_word,
    })
    runner = ProjectFolderGenerationRunner(sessions, settings)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(runner, "context", lambda *_args: original)
            approved_preview = runner.preview("P1")["expected_context"]
        state = runner.journal.create("P1", None, original)
        state.update(status="blocked", preview_context=approved_preview, preview_context_version=4,
                     contact_record_targets={"ir_dwv": {"action": "generate"}} if selected_ir else {})
        runner.journal.save(state)
        if change == "application_directory_changed":
            (app_template / "request.docx").write_bytes(b"changed")
        if change == "managed_word_changed":
            managed_word.write_bytes(b"changed")
        if change == "unreadable_old_resource":
            app_template.unlink()
        assert runner.preview("P1")["recovery"]["inputs_match"] is can_resume
        service = runner.service()
        pending = []
        service.dispatch = pending.append
        if can_resume:
            assert service.resume("P1", state["operation_id"])["status"] == "queued"
            assert len(pending) == 1
            # New starts (including an explicitly reviewed replacement) keep managed-only inputs.
            assert runner.context("P1") != original
        else:
            with pytest.raises(ValueError, match="inputs changed"):
                service.resume("P1", state["operation_id"])
            assert not pending
        assert runner.journal.read("P1")["context"] == original
    finally:
        runner.pool.shutdown()
        engine.dispose()


def _settings(root):
    return Settings(data_dir=root / "data", projects_dir=root / "projects", templates_dir=root / "templates",
                    database_path=root / "fixture.sqlite")


@pytest.mark.parametrize("failure", ["locked", "reopen", "external"])
@pytest.mark.parametrize("interrupted", [False, True])
@pytest.mark.parametrize("include_request", [True, False], ids=["complete", "missing_request_fields"])
def test_recoverable_form_retries_only_after_proven_no_replace_or_restoration(
    tmp_path, monkeypatch, failure, interrupted, include_request,
):
    from docx import Document
    from backend.domain import ProjectOutputStatus
    from backend.application.project_application_form_write_back_service import ProjectApplicationFormFieldsError
    from backend.infrastructure.files.recoverable_output_publisher import file_hash, file_identity
    from backend.infrastructure.office import OfficeFacade

    fixtures = runpy.run_path(str(Path(__file__).parents[1] / "unit" / "test_project_application_form_write_back_service.py"))
    target = tmp_path / "project" / "official" / "Submitted Material" / "application.docx"
    fixtures["_write_docx"](target, include_request=include_request)
    prior = target.read_bytes()
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", None, "inputs")
    state.update(status="blocked", completed_steps=["materials"])
    state["effects"]["materials:request"] = {
        "type": "file", "step": "materials", "target": str(target),
        "identity": file_identity(target), "sha": file_hash(target),
    }
    publisher = RecoverableOutputPublisher(journal, state, "application_form")
    outputs = fixtures["_OutputStore"]()
    office = OfficeFacade()
    verify = office.verify_saved_lab_fields
    checkpoints = []
    save = journal.save
    replace = os.replace

    def save_checkpoint(current):
        save(current)
        if current["effects"].get("application_form:application_form", {}).get("verification_pending"):
            checkpoints.append(journal.read("P1"))

    def replace_unless_locked(source, destination):
        if destination == target and failure == "locked":
            raise PermissionError("target locked")
        return replace(source, destination)

    def reject_installed(path, expected):
        if path != target:
            return verify(path, expected)
        if failure == "external":
            # An unrelated replacement with the same bytes is not a proven rollback.
            external = tmp_path / "edited.docx"
            external.write_bytes(prior)
            replace(external, target)
        raise ValueError("reopen failed")

    with monkeypatch.context() as patch:
        patch.setattr(journal, "save", save_checkpoint)
        patch.setattr(os, "replace", replace_unless_locked)
        patch.setattr(office, "verify_saved_lab_fields", reject_installed)
        with pytest.raises(PermissionError if failure == "locked" else ProjectApplicationFormFieldsError):
            fixtures["_direct_service"](target, outputs, office=office).write_back("P1", recovery=publisher)
    assert target.read_bytes() == prior and not outputs.commands
    if interrupted:
        # Simulate process loss after the filesystem action, before journal cleanup.
        save(checkpoints[-1])
    resumed = RecoverableOutputPublisher(journal, journal.read("P1"), "application_form")
    records = []
    if failure == "external":
        with pytest.raises(ValueError, match="verification"):
            resumed.recover_files(records.append)
        assert not ProjectFolderGenerationService._can_replace(resumed.state)
    else:
        if not interrupted:
            assert ProjectFolderGenerationService._can_replace(resumed.state)
        resumed.recover_files(records.append)
        resumed.verify_completed_files()
        assert ProjectFolderGenerationService._can_replace(journal.read("P1"))
        assert not list(target.parent.glob(".connlab-*"))
        assert resumed.state["effects"]["materials:request"]["identity"] == file_identity(target)
        result = fixtures["_direct_service"](target, outputs).write_back("P1", recovery=resumed)
        assert len(outputs.commands) == 1
        assert fixtures["_read_table_values"](target)["LTR Number"] == "DL-001"
        if include_request:
            assert result.status == "updated" and not result.application_issues
            assert outputs.commands[0].status is ProjectOutputStatus.CURRENT
            rows = Document(target).tables[1].rows
            assert {r.cells[0].text: r.cells[1].text for r in rows} == {
                "Project number": "PN-1",
                "Product name": "Connector from Basic Info",
                "Requested testing": "BI Qualification Test",
                "Requested by": "Requester BI",
                "Email": "requester@example.test",
            }
        else:
            assert result.status == "needs_review"
            assert {item["field"] for item in result.application_issues} == {
                "Project number", "Product description", "Requested testing", "Requester", "Email",
            }
            assert outputs.commands[0].status is ProjectOutputStatus.STALE
            assert all(item["field"] in outputs.commands[0].note for item in result.application_issues)
    assert not records


@pytest.mark.parametrize("failure", ["wrong_stage", "unverified"])
def test_recoverable_form_never_registers_a_wrong_or_unverified_installation(tmp_path, failure):
    from backend.infrastructure.files.recoverable_output_publisher import file_hash, file_identity
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", None, "inputs")
    source, target = tmp_path / "candidate.docx", tmp_path / "original.docx"
    source.write_bytes(b"verified")
    target.write_bytes(b"original")
    publisher = RecoverableOutputPublisher(journal, state, "application_form")
    digest = file_hash(source)
    if failure == "wrong_stage":
        source.write_bytes(b"unverified replacement")

    def verify(identity):
        assert identity == file_identity(target)
        raise ValueError("reopen failed")

    with pytest.raises(ValueError, match="verified|reopen failed"):
        publisher.publish_file("application_form", source, target, file_hash(target), {"kind": "form"},
                               expected_sha256=digest, expected_identity=file_identity(target), verify_installed=verify)
    records = []
    resumed = RecoverableOutputPublisher(journal, journal.read("P1"), "application_form")
    if failure == "wrong_stage":
        resumed.recover_files(records.append)
        assert target.read_bytes() == b"original"
    else:
        with pytest.raises(ValueError, match="verification"):
            resumed.recover_files(records.append)
    assert not records


@pytest.mark.parametrize("phase", ["publish", "stage", "recover"])
def test_output_publisher_rejects_redirected_target_and_staging_ancestors(tmp_path, phase):
    if os.name != "nt":
        pytest.skip("Windows junction safety regression")
    import _winapi
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", None, "inputs")
    source = tmp_path / "source.docx"
    source.write_bytes(b"generated source")
    target_root = tmp_path / "approved"
    target_root.mkdir()
    target = target_root / "form.docx"
    outside = tmp_path / "outside"
    stage_root = tmp_path / "stage"
    publisher = RecoverableOutputPublisher(journal, state, "forms", publication_root=stage_root)
    junction = stage_root if phase == "stage" else target_root
    if phase == "recover":
        publisher.publish_file("form", source, target, None, {"kind": "form"})
        target_root.rename(outside)
    else:
        outside.mkdir()
        if phase == "publish":
            target_root.rmdir()
    _winapi.CreateJunction(str(outside), str(junction))
    before = {path.name: path.read_bytes() for path in outside.iterdir() if path.is_file()}
    records = []
    try:
        with pytest.raises(ValueError, match="link or junction"):
            if phase == "recover":
                publisher.recover_files(records.append)
            else:
                publisher.publish_file("form", source, target, None)
        assert records == []
        assert {path.name: path.read_bytes() for path in outside.iterdir() if path.is_file()} == before
        if phase != "recover":
            assert state["effects"] == {}
    finally:
        os.rmdir(junction)  # Isolated junction only; the destination remains intact.


@pytest.mark.parametrize("errors,expected_action", [
    ([], "generate"),
    (["missing_measurement_pairs"], "skip"),
    (["missing_measurement_pairs", "sample_count_invalid"], "blocked"),
    (["template_unavailable"], "blocked"),
])
def test_ir_dwv_folder_preflight_skips_only_missing_pairs_and_binds_measured_target(
    tmp_path, monkeypatch, errors, expected_action,
):
    workspace = SimpleNamespace(dl_number="DL-001", official_folder_path=tmp_path / "Official")
    snapshot = SimpleNamespace(
        version=SimpleNamespace(point_profile=None),
        rows=[SimpleNamespace(confirmed_row_id="ir", test_item="Insulation Resistance"),
              SimpleNamespace(confirmed_row_id="dwv", test_item="Dielectric Withstanding Voltage")],
        step_quantities=[SimpleNamespace(confirmed_row_id="ir", contact_plan=None),
                         SimpleNamespace(confirmed_row_id="dwv", contact_plan=None)],
    )
    monkeypatch.setattr(deps, "ConfirmedMatrixAuthorityRepository",
                        lambda _: SimpleNamespace(get_active_by_project=lambda _: snapshot))
    projection = SimpleNamespace(status="blocked" if errors else "ready", preview_fingerprint="ir-fingerprint",
        diagnostics=[SimpleNamespace(code="equipment_template_defaults", message="Template defaults", level="info"),
                     *[SimpleNamespace(code=code, message=code, level="error") for code in errors]])
    monkeypatch.setattr(deps, "get_matrix_editor_ir_dwv_record_generation_service",
                        lambda *_: SimpleNamespace(preview=lambda *_: projection))
    targets, items = contact_record_preflight("P1", workspace, object(), settings=_settings(tmp_path))
    assert list(targets) == ["ir_dwv"]
    assert items[0]["label"] == "IR&DWV blank record"
    assert items[0]["action"] == expected_action
    assert Path(targets["ir_dwv"]["target"]).name == "DL-001 IR&DWV Record.xlsx"
    if expected_action != "generate":
        return
    target = Path(targets["ir_dwv"]["target"])
    target.parent.mkdir(parents=True)
    target.write_bytes(b"operator measurements")
    targets, items = contact_record_preflight("P1", workspace, object(), settings=_settings(tmp_path))
    assert items[0]["action"] == "archive_generate"
    assert targets["ir_dwv"]["prior"]["sha"] == sha256(b"operator measurements").hexdigest()
    rebuilding, items = contact_record_preflight("P1", workspace, object(), settings=_settings(tmp_path), rebuilding=True)
    assert rebuilding["ir_dwv"]["prior"] is None
    assert "History/Folders" in items[0]["message"]


def test_contact_record_publication_archives_measured_form_without_overwriting_and_recovers(tmp_path):
    workspace = tmp_path / "DL-001"
    target = workspace / "Official" / "Test results" / "DL-001 LLCR Record.xlsx"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"measured readings")
    source = tmp_path / "new.xlsx"
    source.write_bytes(b"new blank form")
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", "update_in_place", "matrix-v2")
    original = {"sha": sha256(target.read_bytes()).hexdigest(),
                "identity": [target.stat().st_dev, target.stat().st_ino]}
    publisher = RecoverableContactRecordPublisher(journal, state, workspace, lambda: None)

    publisher.publish("llcr", source, target, original)

    archives = list((workspace / "History" / "Test results").glob("DL-001 LLCR Record *.xlsx"))
    assert len(archives) == 1
    assert archives[0].read_bytes() == b"measured readings"
    assert target.read_bytes() == b"new blank form"
    assert not Path(state["effects"]["llcr_cr_records:llcr"]["stage"]).exists()
    publisher.recover()
    assert archives[0].read_bytes() == b"measured readings"
    assert target.read_bytes() == b"new blank form"


def test_contact_record_recovery_rejects_modified_history_without_touching_current_form(tmp_path):
    workspace = tmp_path / "DL-001"
    target = workspace / "Official" / "Test results" / "DL-001 LLCR Record.xlsx"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"measured")
    original = {"sha": sha256(target.read_bytes()).hexdigest(),
                "identity": [target.stat().st_dev, target.stat().st_ino]}
    source = tmp_path / "blank.xlsx"
    source.write_bytes(b"blank")
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", "update_in_place", "matrix")
    publisher = RecoverableContactRecordPublisher(journal, state, workspace, lambda: None)
    publisher.publish("llcr", source, target, original)
    archive = workspace / "History" / "Test results" / f"DL-001 LLCR Record {state['operation_id']}.xlsx"
    archive.write_bytes(b"operator amended history")

    with pytest.raises(ValueError, match="Archived contact record changed"):
        publisher.recover()

    assert target.read_bytes() == b"blank"
    assert archive.read_bytes() == b"operator amended history"


@pytest.mark.parametrize("kind,label", [("cr", "CR"), ("ir_dwv", "IR&DWV")])
def test_contact_record_publication_rejects_old_file_changed_after_preview(tmp_path, kind, label):
    workspace = tmp_path / "DL-001"
    target = workspace / "Official" / "Test results" / f"DL-001 {label} Record.xlsx"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"original measurements")
    original = {"sha": sha256(target.read_bytes()).hexdigest(),
                "identity": [target.stat().st_dev, target.stat().st_ino]}
    target.write_bytes(b"new operator measurements")
    source = tmp_path / "new.xlsx"
    source.write_bytes(b"blank form")
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", "update_in_place", "matrix-v2")

    with pytest.raises(ValueError, match="changed"):
        RecoverableContactRecordPublisher(journal, state, workspace, lambda: None).publish(
            kind, source, target, original,
        )

    assert target.read_bytes() == b"new operator measurements"
    assert not (workspace / "History" / "Test results").exists()


def test_contact_record_recovery_after_archive_never_overwrites_new_manual_target(tmp_path, monkeypatch):
    workspace = tmp_path / "DL-001"
    target = workspace / "Official" / "Test results" / "DL-001 LLCR Record.xlsx"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"old measured data")
    original = {"sha": sha256(target.read_bytes()).hexdigest(),
                "identity": [target.stat().st_dev, target.stat().st_ino]}
    source = tmp_path / "blank.xlsx"
    source.write_bytes(b"new blank")
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", "update_in_place", "matrix")
    publisher = RecoverableContactRecordPublisher(journal, state, workspace, lambda: None)
    original_link = os.link

    def interrupt_before_new(source_path, destination, *args, **kwargs):
        if Path(destination) == target:
            raise OSError("interrupted after archive")
        return original_link(source_path, destination, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", interrupt_before_new)
        with pytest.raises(OSError, match="interrupted after archive"):
            publisher.publish("llcr", source, target, original)
    archive = workspace / "History" / "Test results" / f"DL-001 LLCR Record {state['operation_id']}.xlsx"
    assert archive.read_bytes() == b"old measured data"
    assert not target.exists()
    target.write_bytes(b"operator added a different file")
    with pytest.raises(ValueError, match="changed|appeared"):
        publisher.recover()
    assert target.read_bytes() == b"operator added a different file"
    assert archive.read_bytes() == b"old measured data"


@pytest.mark.parametrize("record_type", ["llcr", "cr"])
@pytest.mark.parametrize("scenario", ["approved", "plan-changed", "legacy-approval"])
def test_runner_contact_form_step_archives_old_measurements_and_recovers_installation(
    tmp_path, monkeypatch, record_type, scenario,
):
    settings = _settings(tmp_path)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    Base.metadata.create_all(engine)
    sessions = create_session_factory(engine)
    workspace = tmp_path / "DL-001"
    official = workspace / "DL-001 Operator Folder"
    target = official / "Test results" / f"DL-001 {record_type.upper()} Record.xlsx"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"operator measurements")
    source_book = workspace / "Source Book"
    source_book.mkdir()
    record = OfficialWorkspaceRecord(
        "workspace", "P1", "DL-001", workspace, source_book, official,
        workspace / ".connlab" / "manifest.json", tmp_path / "template", "2026-09-25",
    )
    with sessions() as session:
        deps.ProjectRepository(session).create(Project(
            project_id="P1", project_no="DL-001", product_name="Fixture",
            requestor="Test", status=ProjectStatus.DRAFT,
        ))
        deps.ProjectOfficialWorkspaceRepository(session).save(record)
        session.commit()
    runner = ProjectFolderGenerationRunner(sessions, settings)
    runner.context = lambda *_: "confirmed-matrix"
    state = runner.journal.create("P1", "update_in_place", "confirmed-matrix")
    state["completed_steps"] = ["workspace"]
    state["workspace_directories"] = {
        key: {"path": str(path), "identity": [path.stat().st_dev, path.stat().st_ino]}
        for key, path in (("local_workspace_path", workspace), ("official_folder_path", official),
                          ("source_book_path", source_book))
    }
    state["contact_record_targets"] = {record_type: {
        "target": str(target), "prior": {"sha": sha256(target.read_bytes()).hexdigest(),
                                       "identity": [target.stat().st_dev, target.stat().st_ino]},
        "action": "archive_generate", "preview_fingerprint": "matrix-v2-points",
    }}
    if scenario != "legacy-approval":
        state["contact_record_targets"][record_type]["plan_only"] = True
    runner.journal.save(state)
    projection = SimpleNamespace(
        status="ready", preview_fingerprint="blank-form" if scenario == "legacy-approval" else "matrix-v2-points",
        confirmed_matrix_id="matrix-1", confirmed_revision=2,
    )
    monkeypatch.setattr(deps, "get_llcr_cr_record_workbook_preview_service",
                        lambda _session, *_settings: SimpleNamespace(preview=lambda *_args: projection))
    written = []

    def write(_self, *, output_path, projection):
        written.append(output_path)
        output_path.write_bytes(b"new blank form")
        if scenario == "plan-changed":
            projection.preview_fingerprint = "newly-reviewed-llcr"
        return output_path

    monkeypatch.setattr("backend.api.project_folder_generation_composition.LlcrCrSpecializedRecordWorkbookGateway.write", write)
    publish = RecoverableContactRecordPublisher.publish

    def interrupt_after_publication(self, *args):
        publish(self, *args)
        raise OSError("simulated crash after workbook installation")

    monkeypatch.setattr(RecoverableContactRecordPublisher, "publish", interrupt_after_publication)
    try:
        if scenario == "legacy-approval":
            runner.run_step(state, "llcr_cr_records")
            result = runner.journal.read("P1")
            assert not written and not result["effects"]
            assert target.read_bytes() == b"operator measurements"
            assert result["issues"][0]["key"] == f"{record_type}_record"
            assert "generate a new blank form" in result["issues"][0]["message"]
            return
        if scenario == "plan-changed":
            with pytest.raises(ValueError, match=f"{record_type.upper()} record inputs changed"):
                runner.run_step(state, "llcr_cr_records")
            assert target.read_bytes() == b"operator measurements"
            assert not state["effects"]
            assert not (workspace / "History").exists()
            assert not list((settings.data_dir / "stage" / state["operation_id"]).glob("*.xlsx"))
            return
        with pytest.raises(OSError, match="simulated crash"):
            runner.run_step(state, "llcr_cr_records")
        assert target.read_bytes() == b"new blank form"
        assert not list((settings.data_dir / "stage" / state["operation_id"]).glob("*.xlsx"))
        archive = workspace / "History" / "Test results" / f"DL-001 {record_type.upper()} Record {state['operation_id']}.xlsx"
        assert archive.read_bytes() == b"operator measurements"
        runner.run_step(state, "llcr_cr_records")
        assert len(written) == 1
        assert target.read_bytes() == b"new blank form"
        assert archive.read_bytes() == b"operator measurements"
        with sessions() as session:
            assert deps.get_project_output_record_service(session).list_records("P1") == []
        assert not Path(state["effects"][f"llcr_cr_records:{record_type}"]["stage"]).exists()
        old_target = target.read_bytes()
        legacy = runner.journal.create("P1", "update_in_place", "confirmed-matrix")
        legacy["completed_steps"] = ["workspace"]
        legacy["workspace_directories"] = state["workspace_directories"]
        runner.journal.save(legacy)
        runner.run_step(legacy, "llcr_cr_records")
        assert "older operation" in legacy["warnings"][0]
        assert target.read_bytes() == old_target
    finally:
        runner.pool.shutdown()
        engine.dispose()


def test_contact_record_preview_skips_only_missing_explicit_points_and_shows_history_move(tmp_path, monkeypatch):
    workspace = SimpleNamespace(
        dl_number="DL-001", official_folder_path=tmp_path / "Official",
    )
    target = workspace.official_folder_path / "Test results" / "DL-001 LLCR Record.xlsx"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"measured")
    snapshot = SimpleNamespace(
        version=SimpleNamespace(point_profile=None),
        rows=[SimpleNamespace(confirmed_row_id="row", test_item="LLCR")],
        step_quantities=[SimpleNamespace(confirmed_row_id="row")],
    )
    monkeypatch.setattr(deps, "ConfirmedMatrixAuthorityRepository",
                        lambda _session: SimpleNamespace(get_active_by_project=lambda _project_id: snapshot))

    targets, items = contact_record_preflight("P1", workspace, object())
    assert items[0]["action"] == "skip"
    assert "Test points" in items[0]["message"]
    assert target.read_bytes() == b"measured"

    snapshot.version.point_profile = object()
    projection = SimpleNamespace(status="ready", preview_fingerprint="matrix-fp")
    monkeypatch.setattr(deps, "get_llcr_cr_record_workbook_preview_service",
                        lambda _session, *_settings: SimpleNamespace(preview=lambda *_args: projection))
    targets, items = contact_record_preflight("P1", workspace, object())
    assert items[0]["action"] == "archive_generate"
    assert "History/Test results" in items[0]["message"]
    assert targets["llcr"]["prior"]["sha"] == sha256(b"measured").hexdigest()
    assert target.read_bytes() == b"measured"

    rebuild_targets, rebuild_items = contact_record_preflight(
        "P1", workspace, object(), rebuilding=True,
    )
    assert rebuild_targets["llcr"]["prior"] is None
    assert "History/Folders" in rebuild_items[0]["message"]

    projection.status = "blocked"
    projection.diagnostics = [SimpleNamespace(message="Sample count is invalid")]
    targets, items = contact_record_preflight("P1", workspace, object())
    assert items[0]["status"] == "blocked"
    assert "Sample count" in items[0]["message"]


@pytest.mark.parametrize("contact_kind,expected_kind", [
    ("llcr", "llcr"),
    ("cr_specified_current", "cr"),
])
def test_contact_record_preview_recognizes_structured_contact_plan_for_legacy_test_names(
    tmp_path, monkeypatch, contact_kind, expected_kind,
):
    workspace = SimpleNamespace(dl_number="DL-001", official_folder_path=tmp_path / "Official")
    snapshot = SimpleNamespace(
        version=SimpleNamespace(point_profile=object()),
        rows=[SimpleNamespace(confirmed_row_id="row", test_item="Contact measurement")],
        step_quantities=[SimpleNamespace(
            confirmed_row_id="row",
            contact_plan=SimpleNamespace(included=True, contact_kind=contact_kind),
        )],
    )
    monkeypatch.setattr(deps, "ConfirmedMatrixAuthorityRepository",
                        lambda _session: SimpleNamespace(get_active_by_project=lambda _project_id: snapshot))
    projection = SimpleNamespace(status="ready", preview_fingerprint="matrix-fp")
    monkeypatch.setattr(deps, "get_llcr_cr_record_workbook_preview_service",
                        lambda _session, *_settings: SimpleNamespace(preview=lambda *_args: projection))

    targets, items = contact_record_preflight("P1", workspace, object())

    assert list(targets) == [expected_kind]
    assert items[0]["action"] == "generate"
    assert Path(targets[expected_kind]["target"]).name == f"DL-001 {expected_kind.upper()} Record.xlsx"


@pytest.mark.parametrize("status,diagnostics", [
    ("empty", []),
    ("blocked", [SimpleNamespace(code="step_point_coverage_empty", message="No points for this step")]),
])
def test_contact_record_preview_skips_only_explicitly_missing_point_coverage(
    tmp_path, monkeypatch, status, diagnostics,
):
    workspace = SimpleNamespace(dl_number="DL-001", official_folder_path=tmp_path / "Official")
    snapshot = SimpleNamespace(
        version=SimpleNamespace(point_profile=object()),
        rows=[SimpleNamespace(confirmed_row_id="row", test_item="CR")],
        step_quantities=[SimpleNamespace(confirmed_row_id="row")],
    )
    monkeypatch.setattr(deps, "ConfirmedMatrixAuthorityRepository",
                        lambda _session: SimpleNamespace(get_active_by_project=lambda _project_id: snapshot))
    projection = SimpleNamespace(status=status, preview_fingerprint=None, diagnostics=diagnostics)
    monkeypatch.setattr(deps, "get_llcr_cr_record_workbook_preview_service",
                        lambda _session, *_settings: SimpleNamespace(preview=lambda *_args: projection))

    targets, items = contact_record_preflight("P1", workspace, object())

    assert items[0]["action"] == "skip"
    assert "CR" in items[0]["message"]
    assert targets["cr"]["prior"] is None


def _archive_recreate_preview(tmp_path):
    workspace = tmp_path / "projects" / "DL-001"
    old, new = workspace / "DL-001 Original", workspace / "DL-001 Confirmed"
    old.mkdir(parents=True)
    (old / "operator.txt").write_text("keep", encoding="utf-8")
    (workspace / "Source Book").mkdir()
    template = tmp_path / "template"
    template.mkdir()
    (template / "template.txt").write_text("new", encoding="utf-8")
    manifest_path = workspace / ".connlab" / "manifest.json"
    OfficialWorkspaceManifestGateway().write_adoption(manifest_path, OfficialWorkspaceManifest(
        1, "P1", "DL-001", str(workspace), str(workspace / "Source Book"),
        str(old), str(template), "2026-09-25T00:00:00+00:00", stable_folder_identity(old),
    ))
    preview = OfficialWorkspacePreview(
        project_id="P1", dl_number="DL-001", local_workspace_root=workspace.parent,
        local_workspace_path=workspace, source_book_path=workspace / "Source Book",
        template_path=template, official_folder_path=new, manifest_path=manifest_path,
        template_root_mode="template_root", status="completed", blockers=(), warnings=(),
        planned_paths=(), conflict_paths=(old,),
    )
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", "backup_and_recreate", "context")
    state["archive_source_identity_only"] = True
    journal.save(state)
    return preview, journal, state, old, new


@pytest.mark.parametrize("stage_change", ["empty", "altered"])
def test_recovery_rejects_changed_stage_before_archive_side_effects(tmp_path, monkeypatch, stage_change):
    preview, journal, state, old, new = _archive_recreate_preview(tmp_path)
    original_save = journal.save

    def interrupt_after_checkpoint(saved_state):
        original_save(saved_state)
        if saved_state["effects"].get("workspace"):
            raise OSError("simulated interruption after durable checkpoint")

    with monkeypatch.context() as patch:
        patch.setattr(journal, "save", interrupt_after_checkpoint)
        with pytest.raises(OSError, match="simulated interruption"):
            RecoverableWorkspacePublisher(journal, state).create(
                preview, "backup_and_recreate", SimpleNamespace(save=lambda record: record),
            )

    effect = journal.read("P1")["effects"]["workspace"]
    staged_file = Path(effect["stage"]) / "template.txt"
    if stage_change == "empty":
        staged_file.unlink()
    else:
        staged_file.write_text("changed", encoding="utf-8")

    with pytest.raises(ValueError, match="stage changed"):
        RecoverableWorkspacePublisher(journal, journal.read("P1")).recover(
            SimpleNamespace(save=lambda record: record)
        )

    assert (old / "operator.txt").read_text(encoding="utf-8") == "keep"
    assert not (preview.local_workspace_path / "History").exists()
    assert not Path(effect["backup"]).exists()
    assert not new.exists()


def test_partial_stage_cleanup_does_not_retain_corrupt_checkpoint(tmp_path, monkeypatch):
    preview, journal, state, old, new = _archive_recreate_preview(tmp_path)
    real_rename = Path.rename
    orphan_stages = []

    def deny_old_folder_move(path, target):
        if path == old:
            raise PermissionError("simulated WinError 5")
        return real_rename(path, target)

    def partially_delete_stage(path):
        orphan_stages.append(Path(path))
        (Path(path) / "template.txt").unlink()
        raise PermissionError("simulated partial stage cleanup")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", deny_old_folder_move)
        patch.setattr(shutil, "rmtree", partially_delete_stage)
        with pytest.raises(ProjectFolderInUseError, match="DL-001 Original"):
            RecoverableWorkspacePublisher(journal, state).create(
                preview, "backup_and_recreate", SimpleNamespace(save=lambda record: record),
            )

    assert "workspace" not in state["effects"]
    assert "workspace" not in journal.read("P1")["effects"]
    assert (old / "operator.txt").read_text(encoding="utf-8") == "keep"
    assert not new.exists()
    assert len(orphan_stages) == 1
    assert orphan_stages[0].is_dir()
    assert not (orphan_stages[0] / "template.txt").exists()

    retry_state = journal.create("P1", "backup_and_recreate", "context")
    retry_state["archive_source_identity_only"] = True
    journal.save(retry_state)
    result = RecoverableWorkspacePublisher(journal, retry_state).create(
        preview, "backup_and_recreate", SimpleNamespace(save=lambda record: record),
    )

    archives = list((preview.local_workspace_path / "History" / "Folders").glob("DL-001 Original *"))
    assert len(archives) == 1
    assert (archives[0] / "operator.txt").read_text(encoding="utf-8") == "keep"
    assert (result.official_folder_path / "template.txt").read_text(encoding="utf-8") == "new"
    assert orphan_stages[0].is_dir()


def test_recoverable_backup_archives_only_active_ltr_child_under_history(tmp_path):
    workspace = tmp_path / "projects" / "DL-001"
    official = workspace / "DL-001 Original"
    official.mkdir(parents=True)
    (workspace / "Source Book").mkdir()
    (workspace / "History").mkdir()
    (workspace / "History" / "existing.txt").write_text("keep", encoding="utf-8")
    (official / "operator.txt").write_text("keep", encoding="utf-8")
    template = tmp_path / "template"
    template.mkdir()
    (template / "template.txt").write_text("new", encoding="utf-8")
    preview = OfficialWorkspacePreview(
        project_id="P1", dl_number="DL-001", local_workspace_root=workspace.parent,
        local_workspace_path=workspace, source_book_path=workspace / "Source Book",
        template_path=template, official_folder_path=official,
        manifest_path=workspace / ".connlab" / "manifest.json",
        template_root_mode="template_root", status="completed", blockers=(), warnings=(),
        planned_paths=(), conflict_paths=(official,),
    )
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", "backup_and_recreate", "fixture")

    class Repository:
        def save(self, record):
            return record

    result = RecoverableWorkspacePublisher(journal, state).create(
        preview, "backup_and_recreate", Repository()
    )

    archives = list((workspace / "History" / "Folders").glob("DL-001 Original [0-9]*"))
    assert len(archives) == 1
    assert (archives[0] / "operator.txt").read_text(encoding="utf-8") == "keep"
    assert (workspace / "History" / "existing.txt").read_text(encoding="utf-8") == "keep"
    assert (result.official_folder_path / "template.txt").read_text(encoding="utf-8") == "new"
    assert json.loads(result.record.manifest_path.read_text(encoding="utf-8"))[
        "official_folder_identity"
    ] == [result.official_folder_path.stat().st_dev, result.official_folder_path.stat().st_ino]


@pytest.mark.parametrize("ltr_workspace_name", ["DL-001", "legacy-DL-001"])
def test_rebuild_archives_changed_old_tree_without_reading_it_and_uses_confirmed_name(tmp_path, monkeypatch, ltr_workspace_name):
    workspace = tmp_path / "projects" / ltr_workspace_name
    old, new = workspace / "DL-001 Original", workspace / "DL-001 Confirmed Description"
    (old / "arbitrary operator directory").mkdir(parents=True)
    (old / "arbitrary operator directory" / "updated.docx").write_bytes(b"operator-edited")
    (workspace / "Source Book").mkdir()
    template = tmp_path / "template"
    template.mkdir()
    (template / "template.txt").write_text("new", encoding="utf-8")
    manifest_path = workspace / ".connlab" / "manifest.json"
    OfficialWorkspaceManifestGateway().write_adoption(manifest_path, OfficialWorkspaceManifest(
        1, "P1", "DL-001", str(workspace), str(workspace / "Source Book"),
        str(old), str(template), "2026-09-25T00:00:00+00:00", stable_folder_identity(old),
    ))
    preview = OfficialWorkspacePreview(
        project_id="P1", dl_number="DL-001", local_workspace_root=workspace.parent,
        local_workspace_path=workspace, source_book_path=workspace / "Source Book",
        template_path=template, official_folder_path=new,
        manifest_path=manifest_path,
        template_root_mode="template_root", status="completed", blockers=(), warnings=(),
        planned_paths=(), conflict_paths=(old,),
    )
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", "backup_and_recreate", "context")
    state["archive_source_identity_only"] = True
    journal.save(state)
    from backend.infrastructure.files import recoverable_workspace_publisher as module
    real_tree_hash = module.tree_hash

    def reject_old_tree(path):
        if path == old or path.parent == old:
            raise PermissionError("old business files must not be inspected")
        return real_tree_hash(path)

    monkeypatch.setattr(module, "tree_hash", reject_old_tree)
    real_rglob = Path.rglob

    def reject_old_descendant_scan(path, pattern):
        if path == old:
            raise AssertionError("archive must not inspect old subfolders or files")
        return real_rglob(path, pattern)

    monkeypatch.setattr(Path, "rglob", reject_old_descendant_scan)
    def operator_updates_after_review():
        (old / "arbitrary operator directory" / "updated.docx").write_bytes(b"second edit")

    result = RecoverableWorkspacePublisher(
        journal, state, verify_initial_preview=operator_updates_after_review,
    ).create(
        preview, "backup_and_recreate", SimpleNamespace(save=lambda record: record)
    )

    archived = Path(state["effects"]["workspace"]["backup"])
    assert result.official_folder_path == new
    assert (archived / "arbitrary operator directory" / "updated.docx").read_bytes() == b"second edit"
    assert not (new / "arbitrary operator directory").exists()
    assert (new / "template.txt").read_text(encoding="utf-8") == "new"


def test_rebuild_never_publishes_outside_indexed_ltr_workspace(tmp_path):
    workspace = tmp_path / "legacy" / "DL-001"
    old = workspace / "DL-001 Original"
    old.mkdir(parents=True)
    (old / "operator.txt").write_text("keep", encoding="utf-8")
    (workspace / "Source Book").mkdir()
    current_workspace = tmp_path / "current" / "DL-001"
    current_workspace.mkdir(parents=True)
    foreign_target = current_workspace / "DL-001 Confirmed"
    template = tmp_path / "template"
    template.mkdir()
    (template / "template.txt").write_text("new", encoding="utf-8")
    preview = OfficialWorkspacePreview(
        project_id="P1", dl_number="DL-001", local_workspace_root=workspace.parent,
        local_workspace_path=workspace, source_book_path=workspace / "Source Book",
        template_path=template, official_folder_path=foreign_target,
        manifest_path=workspace / ".connlab" / "manifest.json",
        template_root_mode="template_root", status="completed", blockers=(), warnings=(),
        planned_paths=(), conflict_paths=(old,),
    )
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", "backup_and_recreate", "context")
    state["archive_source_identity_only"] = True
    journal.save(state)

    with pytest.raises(ValueError, match="indexed LTR workspace"):
        RecoverableWorkspacePublisher(journal, state).create(
            preview, "backup_and_recreate", SimpleNamespace(save=lambda record: record),
        )

    assert (old / "operator.txt").read_text(encoding="utf-8") == "keep"
    assert not foreign_target.exists()
    assert not (workspace / "History" / "Folders").exists()


@pytest.mark.parametrize("change", ["replaced_source", "removed_manifest"])
def test_rebuild_rejects_changed_manifest_or_source_after_review(tmp_path, change):
    workspace = tmp_path / "projects" / "DL-001"
    old = workspace / "DL-001 Original"
    old.mkdir(parents=True)
    (old / "operator.txt").write_text("original", encoding="utf-8")
    (workspace / "Source Book").mkdir()
    manifest_path = workspace / ".connlab" / "manifest.json"
    OfficialWorkspaceManifestGateway().write_adoption(manifest_path, OfficialWorkspaceManifest(
        1, "P1", "DL-001", str(workspace), str(workspace / "Source Book"),
        str(old), str(tmp_path / "template"), "2026-09-25T00:00:00+00:00",
        stable_folder_identity(old),
    ))
    template = tmp_path / "template"
    template.mkdir()
    (template / "template.txt").write_text("new", encoding="utf-8")
    preview = OfficialWorkspacePreview(
        project_id="P1", dl_number="DL-001", local_workspace_root=workspace.parent,
        local_workspace_path=workspace, source_book_path=workspace / "Source Book",
        template_path=template, official_folder_path=workspace / "DL-001 Confirmed",
        manifest_path=manifest_path, template_root_mode="template_root", status="completed",
        blockers=(), warnings=(), planned_paths=(), conflict_paths=(old,),
    )
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", "backup_and_recreate", "context")
    state["archive_source_identity_only"] = True
    journal.save(state)

    def replace_source_after_review():
        if change == "removed_manifest":
            manifest_path.unlink()
        else:
            old.rename(tmp_path / "detached-original")
            old.mkdir()
            (old / "operator.txt").write_text("replacement", encoding="utf-8")

    with pytest.raises(ValueError, match="identity"):
        RecoverableWorkspacePublisher(
            journal, state, verify_initial_preview=replace_source_after_review,
        ).create(preview, "backup_and_recreate", SimpleNamespace(save=lambda record: record))

    assert (old / "operator.txt").read_text(encoding="utf-8") == (
        "original" if change == "removed_manifest" else "replacement"
    )
    assert not (workspace / "History" / "Folders").exists()
    assert not (workspace / "DL-001 Confirmed").exists()


def test_recovery_blocks_new_active_sibling_after_old_folder_was_archived(tmp_path, monkeypatch):
    workspace = tmp_path / "projects" / "DL-001"
    old, new = workspace / "DL-001 Original", workspace / "DL-001 Confirmed"
    old.mkdir(parents=True)
    (old / "operator.txt").write_text("old content", encoding="utf-8")
    (workspace / "Source Book").mkdir()
    template = tmp_path / "template"
    template.mkdir()
    (template / "template.txt").write_text("new content", encoding="utf-8")
    manifest_path = workspace / ".connlab" / "manifest.json"
    OfficialWorkspaceManifestGateway().write_adoption(manifest_path, OfficialWorkspaceManifest(
        1, "P1", "DL-001", str(workspace), str(workspace / "Source Book"),
        str(old), str(template), "2026-09-25T00:00:00+00:00", stable_folder_identity(old),
    ))
    preview = OfficialWorkspacePreview(
        project_id="P1", dl_number="DL-001", local_workspace_root=workspace.parent,
        local_workspace_path=workspace, source_book_path=workspace / "Source Book",
        template_path=template, official_folder_path=new,
        manifest_path=manifest_path,
        template_root_mode="template_root", status="completed", blockers=(), warnings=(),
        planned_paths=(), conflict_paths=(old,),
    )
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", "backup_and_recreate", "context")
    state["archive_source_identity_only"] = True
    journal.save(state)
    publisher = RecoverableWorkspacePublisher(journal, state)
    real_rename = Path.rename
    interrupted = False

    def interrupt_after_archive(path, target):
        nonlocal interrupted
        if path == Path(state["effects"]["workspace"]["stage"]) and target == new and not interrupted:
            interrupted = True
            raise OSError("simulated process interruption before publishing the new folder")
        return real_rename(path, target)

    monkeypatch.setattr(Path, "rename", interrupt_after_archive)
    with pytest.raises(OSError, match="simulated process interruption"):
        publisher.create(preview, "backup_and_recreate", SimpleNamespace(save=lambda record: record))
    monkeypatch.setattr(Path, "rename", real_rename)
    archived = Path(state["effects"]["workspace"]["backup"])
    assert (archived / "operator.txt").read_text(encoding="utf-8") == "old content"
    sibling = workspace / "DL-001 Unexpected sibling"
    sibling.mkdir()

    with pytest.raises(ValueError, match="active LTR folder"):
        publisher.recover(SimpleNamespace(save=lambda record: record))

    assert sibling.is_dir()
    assert (archived / "operator.txt").read_text(encoding="utf-8") == "old content"
    assert not new.exists()


def test_recovery_blocks_new_active_sibling_after_new_folder_was_published(tmp_path):
    workspace = tmp_path / "projects" / "DL-001"
    old, new = workspace / "DL-001 Original", workspace / "DL-001 Confirmed"
    old.mkdir(parents=True)
    (old / "operator.txt").write_text("old content", encoding="utf-8")
    (workspace / "Source Book").mkdir()
    template = tmp_path / "template"
    template.mkdir()
    (template / "template.txt").write_text("new content", encoding="utf-8")
    manifest_path = workspace / ".connlab" / "manifest.json"
    OfficialWorkspaceManifestGateway().write_adoption(manifest_path, OfficialWorkspaceManifest(
        1, "P1", "DL-001", str(workspace), str(workspace / "Source Book"),
        str(old), str(template), "2026-09-25T00:00:00+00:00", stable_folder_identity(old),
    ))
    preview = OfficialWorkspacePreview(
        project_id="P1", dl_number="DL-001", local_workspace_root=workspace.parent,
        local_workspace_path=workspace, source_book_path=workspace / "Source Book",
        template_path=template, official_folder_path=new, manifest_path=manifest_path,
        template_root_mode="template_root", status="completed", blockers=(), warnings=(),
        planned_paths=(), conflict_paths=(old,),
    )
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", "backup_and_recreate", "context")
    state["archive_source_identity_only"] = True
    journal.save(state)

    class Repository:
        def __init__(self):
            self.fail_once = True

        def save(self, record):
            if self.fail_once:
                self.fail_once = False
                raise OSError("simulated index write outage")
            return record

    repository = Repository()
    publisher = RecoverableWorkspacePublisher(journal, state)
    with pytest.raises(OSError, match="simulated index write outage"):
        publisher.create(preview, "backup_and_recreate", repository)
    archived = Path(state["effects"]["workspace"]["backup"])
    assert (archived / "operator.txt").read_text(encoding="utf-8") == "old content"
    assert (new / "template.txt").read_text(encoding="utf-8") == "new content"
    sibling = workspace / "DL-001 Unexpected sibling"
    sibling.mkdir()

    with pytest.raises(ValueError, match="active LTR folder"):
        publisher.recover(repository)

    assert sibling.is_dir()
    assert (archived / "operator.txt").read_text(encoding="utf-8") == "old content"


@pytest.mark.parametrize("archived_asset_type", [
    None, FileAssetType.APPLICATION_FORM, FileAssetType.OTHER, FileAssetType.LTR,
])
def test_runner_rebuild_uses_latest_confirmed_name_and_never_copies_old_business_tree(tmp_path, archived_asset_type):
    settings = _settings(tmp_path)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    Base.metadata.create_all(engine)
    bootstrap_project_schedule_schema(engine)
    sessions = create_session_factory(engine)
    template = tmp_path / "template"
    for name in ("E-mail", "Submitted Material", "Photos", "Test results/Final Examination"):
        (template / name).mkdir(parents=True)
    (template / "template.txt").write_text("template", encoding="utf-8")
    root = tmp_path / "output"
    root.mkdir()
    workspace = root / "DL-001"
    old = workspace / "DL-001 Original Qualification Testing"
    (old / "operator subfolder").mkdir(parents=True)
    (old / "operator subfolder" / "changed.docx").write_bytes(b"keep in history")
    (workspace / "Source Book").mkdir()
    manifest_path = workspace / ".connlab" / "manifest.json"
    record = OfficialWorkspaceRecord(
        "workspace-1", "P1", "DL-001", workspace, workspace / "Source Book",
        old, manifest_path, template, "2026-09-25T00:00:00+00:00",
    )
    OfficialWorkspaceManifestGateway().write_adoption(manifest_path, OfficialWorkspaceManifest(
        1, "P1", "DL-001", str(workspace), str(workspace / "Source Book"),
        str(old), str(template), record.created_at, stable_folder_identity(old),
    ))
    with sessions() as session:
        deps.ProjectRepository(session).create(Project(
            project_id="P1", project_no="DL-001", product_name="Fallback",
            requestor="Test", status=ProjectStatus.DRAFT,
        ))
        deps.LtrRecordRepository(session).create(LtrRecord("ltr", "P1", "DL-001", LtrStatus.REGISTERED))
        resources = deps.ExternalResourceRepository(session)
        resources.upsert(ExternalResource("root", ExternalResourceType.PROJECT_OUTPUT_ROOT, root))
        resources.upsert(ExternalResource("template", ExternalResourceType.PROJECT_FOLDER_TEMPLATE, template))
        deps.ProjectOfficialWorkspaceRepository(session).save(record)
        if archived_asset_type is not None:
            deps.FileAssetRepository(session).create(FileAsset(
                "source", "P1", archived_asset_type,
                old / "operator subfolder" / "changed.docx",
                original_name="changed.docx",
                source_role="selected_application_form" if archived_asset_type == FileAssetType.APPLICATION_FORM else None,
            ))
        deps.get_project_basic_information_service(session).confirm(ConfirmProjectBasicInformationCommand(
            project_id="P1", confirmed_by="operator", values={
                "dl_number": "DL-001", "project_type": "NPD", "product_description": "Confirmed Product",
                "test_item": "Qualification Testing", "tests_to_be_performed": "Qualification Testing",
                "requested_by": "Test", "project_leader": "Engineer", "lab_performing_tests": "Dongguan",
            },
        ))
        session.commit()
    runner = ProjectFolderGenerationRunner(sessions, settings)
    runner.context = lambda *_: "confirmed authority"
    runner.preview_context_matches = lambda *_args, **_kwargs: True
    try:
        actual_preview = runner.preview("P1", "backup_rebuild")
        preview = actual_preview["workspace_preview"]
        assert preview["conflict_paths"] == [str(old)]
        assert preview["official_project_folder_path"] == str(workspace / "DL-001 Confirmed Product Qualification Testing")
        if archived_asset_type is not None:
            assert any("inside the folder being archived" in item for item in actual_preview["start_blockers"])
            with pytest.raises(ValueError, match="inside the folder being archived"):
                runner.service().start(
                    "P1", "backup_and_recreate", actual_preview["expected_context"], "reviewed-archive",
                )
            assert old.is_dir()
            return
        relocation_journal = GenerationJournal(settings.data_dir / "official_folder_relocation")
        pending = relocation_journal.create("P1", "rename_to_confirmed", "old reviewed name")
        pending["effects"]["relocation"] = {
            "source": str(old), "target": str(workspace / "DL-001 Old target"),
            "suggested": str(workspace / "DL-001 Old target"),
            "directory_identity": stable_folder_identity(old), "record": record,
        }
        relocation_journal.save(pending)
        runner.preview = lambda *_: {
            "expected_context": actual_preview["expected_context"],
            "start_blockers": [], "review_conflicts": [],
            "workspace_preview": {"status": "completed", "conflict_paths": [str(old)]},
        }
        service = runner.service()
        queued = []
        service.dispatch = queued.append
        started = service.start("P1", "backup_and_recreate", actual_preview["expected_context"], "reviewed-archive")
        assert started["status"] == "queued"
        assert relocation_journal.read("P1")["status"] == "completed"
        state = runner.journal.read("P1")
        runner.run_step(state, "workspace")
        with sessions() as session:
            updated = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
        assert updated.official_folder_path == workspace / "DL-001 Confirmed Product Qualification Testing"
        archived = next((workspace / "History" / "Folders").glob("DL-001 Original Qualification Testing *"))
        assert (archived / "operator subfolder" / "changed.docx").read_bytes() == b"keep in history"
        assert not (updated.official_folder_path / "operator subfolder").exists()
        assert (updated.official_folder_path / "template.txt").read_text(encoding="utf-8") == "template"
    finally:
        runner.pool.shutdown()
        engine.dispose()


@pytest.mark.parametrize("target_changed", [False, True])
def test_resume_old_folder_preview_accepts_only_the_same_reviewed_workspace_and_targets(tmp_path, target_changed):
    journal = GenerationJournal(tmp_path / "journal")
    old = {"target": "approved.xlsx", "prior": None, "action": "generate", "preview_fingerprint": "old-format"}
    state = journal.create("P1", None, "confirmed inputs")
    payload = {"context": state["context"], "preview": "approved workspace", "targets": (),
               "manifest": "same manifest", "contact_record_targets": {"cr": old}}
    state.update(status="blocked", preview_context_version=4, contact_record_targets={"cr": old},
                 preview_context=fingerprint({**payload, "intent": "create"}))
    journal.save(state)
    current_form = {**old, "preview_fingerprint": "plan-v2", "plan_only": True}
    if target_changed:
        current_form["prior"] = {"sha": "operator file appeared"}
    current = {**payload, "contact_record_targets": {"cr": current_form}}

    def preview(_project, intent, recovery):
        return {"expected_context": fingerprint({**current, "intent": intent}),
                "legacy_contact_layout_contexts": ProjectFolderGenerationRunner._legacy_contact_layout_contexts(
                    current, intent, recovery,
                )}

    queued = []
    service = ProjectFolderGenerationService(
        journal, lambda _project: "confirmed inputs", lambda *_args: None,
        queued.append, recovery_preview=preview,
    )
    if target_changed:
        with pytest.raises(ValueError, match="Workspace preview or target changed"):
            service.resume("P1", state["operation_id"])
        assert not queued
    else:
        assert service.resume("P1", state["operation_id"])["status"] == "queued"
        assert len(queued) == 1


def test_resume_recovery_after_archived_source_move_uses_saved_workspace_effect(tmp_path):
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", "backup_and_recreate", "confirmed inputs")
    state.update(status="blocked", preview_context="pre-move review", preview_context_version=2)
    state["effects"]["workspace"] = {"step": "workspace", "type": "workspace"}
    journal.save(state)
    queued = []
    service = ProjectFolderGenerationService(
        journal, lambda _project_id: "confirmed inputs", lambda *_args: None,
        queued.append, preview=lambda *_args: {"expected_context": "post-move review"},
    )

    resumed = service.resume("P1", state["operation_id"])

    assert resumed["status"] == "queued"
    assert len(queued) == 1


def test_legacy_pre_effect_rebuild_resume_keeps_original_folder_target(tmp_path):
    settings = _settings(tmp_path)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    Base.metadata.create_all(engine)
    bootstrap_project_schedule_schema(engine)
    sessions = create_session_factory(engine)
    template = tmp_path / "template"
    for name in ("E-mail", "Submitted Material", "Photos", "Test results/Final Examination"):
        (template / name).mkdir(parents=True)
    (template / "template.txt").write_text("template-only", encoding="utf-8")
    root = tmp_path / "output"
    root.mkdir()
    workspace = root / "DL-001"
    old = workspace / "DL-001 Original"
    old.mkdir(parents=True)
    (old / "operator.txt").write_text("keep in History", encoding="utf-8")
    (workspace / "Source Book").mkdir()
    manifest_path = workspace / ".connlab" / "manifest.json"
    record = OfficialWorkspaceRecord(
        "workspace-1", "P1", "DL-001", workspace, workspace / "Source Book",
        old, manifest_path, template, "2026-09-25T00:00:00+00:00",
    )
    OfficialWorkspaceManifestGateway().write_adoption(manifest_path, OfficialWorkspaceManifest(
        1, "P1", "DL-001", str(workspace), str(workspace / "Source Book"),
        str(old), str(template), record.created_at, stable_folder_identity(old),
    ))
    with sessions() as session:
        deps.ProjectRepository(session).create(Project("P1", "DL-001", "Fallback", "Test", ProjectStatus.DRAFT))
        deps.LtrRecordRepository(session).create(LtrRecord("ltr", "P1", "DL-001", LtrStatus.REGISTERED))
        resources = deps.ExternalResourceRepository(session)
        resources.upsert(ExternalResource("root", ExternalResourceType.PROJECT_OUTPUT_ROOT, root))
        resources.upsert(ExternalResource("template", ExternalResourceType.PROJECT_FOLDER_TEMPLATE, template))
        deps.ProjectOfficialWorkspaceRepository(session).save(record)
        deps.get_project_basic_information_service(session).confirm(ConfirmProjectBasicInformationCommand(
            project_id="P1", confirmed_by="operator", values={
                "dl_number": "DL-001", "project_type": "NPD", "product_description": "Confirmed Product",
                "test_item": "Qualification Testing", "tests_to_be_performed": "Qualification Testing",
                "requested_by": "Test", "project_leader": "Engineer", "lab_performing_tests": "Dongguan",
            },
        ))
        session.commit()
    runner = ProjectFolderGenerationRunner(sessions, settings)
    runner.context = lambda *_: "approved historical inputs"
    try:
        state = runner.journal.create("P1", "backup_and_recreate", "approved historical inputs")
        historical_preview = runner.preview("P1", "backup_rebuild")
        state.update(status="blocked", preview_context=historical_preview["legacy_expected_context"])
        runner.journal.save(state)
        queued = []
        service = runner.service()
        service.dispatch = queued.append

        resumed = service.resume("P1", state["operation_id"])
        assert resumed["status"] == "queued"
        assert len(queued) == 1
        runner.run_step(runner.journal.read("P1"), "workspace")

        with sessions() as session:
            rebuilt = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
        assert rebuilt.official_folder_path == old
        assert (old / "template.txt").read_text(encoding="utf-8") == "template-only"
        assert not (old / "operator.txt").exists()
        assert not (workspace / "DL-001 Confirmed Product Qualification Testing").exists()
        archived = next((workspace / "History" / "Folders").glob("DL-001 Original *"))
        assert (archived / "operator.txt").read_text(encoding="utf-8") == "keep in History"
    finally:
        runner.pool.shutdown()
        engine.dispose()


@pytest.mark.parametrize("legacy_manifest", [False, True])
def test_runner_update_in_place_reuses_verified_custom_folder_without_rebuilding(tmp_path, legacy_manifest):
    settings = _settings(tmp_path)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    Base.metadata.create_all(engine)
    sessions = create_session_factory(engine)
    template = tmp_path / "template"
    for name in ("E-mail", "Submitted Material", "Photos", "Test results/Final Examination"):
        (template / name).mkdir(parents=True)
    (template / "new-template-file.txt").write_text("new", encoding="utf-8")
    output = tmp_path / "output"
    output.mkdir()
    workspace = output / "DL-001"
    custom = workspace / "DL-001 Operator Custom"
    custom.mkdir(parents=True)
    (workspace / "Source Book").mkdir()
    operator_file = custom / "operator.txt"
    operator_file.write_text("keep", encoding="utf-8")
    manifest_path = workspace / ".connlab" / "manifest.json"
    record = OfficialWorkspaceRecord(
        "workspace-1", "P1", "DL-001", workspace, workspace / "Source Book",
        custom, manifest_path, template, "2026-09-25T00:00:00+00:00",
    )
    OfficialWorkspaceManifestGateway().write_adoption(manifest_path, OfficialWorkspaceManifest(
        1, "P1", "DL-001", str(workspace), str(workspace / "Source Book"),
        str(custom), str(template), record.created_at,
        None if legacy_manifest else stable_folder_identity(custom),
        "DL-001 Connector Qualification Testing",
    ))
    with sessions() as session:
        deps.ProjectRepository(session).create(Project(
            project_id="P1", project_no="DL-001", product_name="Connector",
            requestor="Test", status=ProjectStatus.DRAFT,
        ))
        deps.LtrRecordRepository(session).create(LtrRecord(
            "ltr", "P1", "DL-001", LtrStatus.REGISTERED,
        ))
        resources = deps.ExternalResourceRepository(session)
        resources.upsert(ExternalResource("root", ExternalResourceType.PROJECT_OUTPUT_ROOT, output))
        resources.upsert(ExternalResource("template", ExternalResourceType.PROJECT_FOLDER_TEMPLATE, template))
        deps.ProjectOfficialWorkspaceRepository(session).save(record)
        session.commit()
    runner = ProjectFolderGenerationRunner(sessions, settings)
    runner.context = lambda *_: "fixture"
    runner.preview_context_matches = lambda *_args, **_kwargs: True
    state = runner.journal.create("P1", "update_in_place", "fixture")
    state.update(preview_context="fixture", preview_context_version=2)
    runner.journal.save(state)
    try:
        runner.run_step(state, "workspace")
        with sessions() as session:
            retained = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
        assert retained.official_folder_path == custom
        assert operator_file.read_text(encoding="utf-8") == "keep"
        assert not (custom / "new-template-file.txt").exists()
        assert not (workspace / "History").exists()
        assert state["workspace_directories"]["official_folder_path"]["identity"] == stable_folder_identity(custom)
    finally:
        runner.pool.shutdown()
        engine.dispose()


@pytest.mark.skipif(os.name != "nt", reason="Windows readonly deletion semantics")
@pytest.mark.parametrize("input_change", ["first_denial", "after_chmod", None])
def test_runner_revalidates_real_inputs_around_readonly_cleanup(tmp_path, monkeypatch, input_change):
    # Runner.context loads schedule storage lazily; register it before fixture DDL.
    from backend.infrastructure.storage import models_project_schedule  # noqa: F401

    settings = _settings(tmp_path)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    Base.metadata.create_all(engine)
    sessions = create_session_factory(engine)
    source = tmp_path / "source.txt"
    source.write_text("approved input", encoding="utf-8")
    with sessions() as session:
        deps.ProjectRepository(session).create(Project(
            project_id="P1", project_no="DL-001", product_name="Fixture",
            requestor="Test", status=ProjectStatus.DRAFT,
        ))
        deps.FileAssetRepository(session).create(FileAsset(
            "attachment", "P1", FileAssetType.ATTACHMENT, source,
            original_name=source.name, source_role="supporting_attachment",
        ))
        session.commit()
    runner = ProjectFolderGenerationRunner(sessions, settings)
    workspace = tmp_path / "workspace"
    official, template = workspace / "Official", tmp_path / "template"
    official.mkdir(parents=True)
    template.mkdir()
    (official / "old.txt").write_text("previous output", encoding="utf-8")
    (template / "new.txt").write_text("generated output", encoding="utf-8")
    preview = OfficialWorkspacePreview(
        project_id="P1", dl_number="DL-001", local_workspace_root=tmp_path,
        local_workspace_path=workspace, source_book_path=workspace / "Source Book",
        template_path=template, official_folder_path=official,
        manifest_path=workspace / ".connlab" / "manifest.json",
        template_root_mode="template_root", status="exists", blockers=(), warnings=(),
        planned_paths=(), conflict_paths=(official,),
    )
    target = None
    real_unlink, real_chmod = Path.unlink, Path.chmod
    attempts, attribute_changes = [], []
    try:
        state = runner.journal.create("P1", "overwrite_rebuild", runner.context("P1"))
        with sessions() as session:
            RecoverableWorkspacePublisher(runner.journal, state).create(
                preview, "overwrite_rebuild", deps.ProjectOfficialWorkspaceRepository(session)
            )
            session.commit()
        backup = Path(state["effects"]["workspace"]["backup"])
        target = backup / "old.txt"
        target.chmod(stat.S_IREAD)

        def unlink(path, *args, **kwargs):
            if path == target:
                attempts.append(path)
            try:
                return real_unlink(path, *args, **kwargs)
            except PermissionError:
                if path == target and input_change == "first_denial":
                    source.write_text("changed input", encoding="utf-8")
                raise

        def chmod(path, *args, **kwargs):
            result = real_chmod(path, *args, **kwargs)
            if path == target:
                attribute_changes.append(path)
                if input_change == "after_chmod":
                    source.write_text("changed input", encoding="utf-8")
            return result

        monkeypatch.setattr(Path, "unlink", unlink)
        monkeypatch.setattr(Path, "chmod", chmod)
        if input_change is not None:
            with pytest.raises(ValueError, match="Generation inputs changed"):
                runner.finalize(state)
            assert target.read_text(encoding="utf-8") == "previous output"
            assert len(attempts) == 1
            assert len(attribute_changes) == (1 if input_change == "after_chmod" else 0)
            assert bool(target.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY) == (
                input_change == "first_denial"
            )
            assert not runner.journal.read("P1")["effects"]["workspace"].get("overwrite_deleted")
        else:
            runner.finalize(state)
            assert not backup.exists()
            assert len(attempts) == 2
            assert len(attribute_changes) == 1
            assert runner.journal.read("P1")["effects"]["workspace"]["overwrite_deleted"] is True
        assert (official / "new.txt").read_text(encoding="utf-8") == "generated output"
    finally:
        if target is not None and target.exists():
            real_chmod(target, stat.S_IWRITE)
        runner.pool.shutdown()
        engine.dispose()


@pytest.mark.parametrize("missing_attachment", [False, True])
def test_materials_step_keeps_available_sources_and_reports_missing_attachments(tmp_path, missing_attachment):
    settings = _settings(tmp_path)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    Base.metadata.create_all(engine)
    sessions = create_session_factory(engine)
    workspace, official = tmp_path / "workspace", tmp_path / "workspace" / "Official"
    official.mkdir(parents=True)
    source = tmp_path / "application.docx"
    source.write_bytes(b"submitted form")
    with sessions() as session:
        deps.ProjectRepository(session).create(Project(project_id="P1", project_no="DL-001", product_name="Fixture", requestor="Test", status=ProjectStatus.DRAFT))
        deps.ProjectOfficialWorkspaceRepository(session).save(OfficialWorkspaceRecord(
            workspace_id="workspace", project_id="P1", dl_number="DL-001", local_workspace_path=workspace,
            source_book_path=workspace / "Source Book", official_folder_path=official,
            manifest_path=workspace / ".connlab" / "manifest.json", template_source_path=tmp_path / "template", created_at="2026-09-05T00:00:00+00:00"))
        deps.FileAssetRepository(session).create(FileAsset("app", "P1", FileAssetType.APPLICATION_FORM,
            source, original_name=source.name, source_role="selected_application_form"))
        if missing_attachment:
            deps.FileAssetRepository(session).create(FileAsset("attachment", "P1", FileAssetType.ATTACHMENT,
                tmp_path / "missing.pdf", original_name="missing.pdf", source_role="supporting_attachment"))
        session.commit()
    runner = ProjectFolderGenerationRunner(sessions, settings)
    runner.context = lambda *_: "fixture authority"
    state = runner.journal.create("P1", None, "fixture authority")
    try:
        runner.run_step(state, "materials")
        with sessions() as session:
            collection = deps.ProjectRequestMaterialCollectionRepository(session).latest_by_project("P1")
            assert collection.collection_id == state["operation_id"]
            assert "Request email missing" in collection.warnings
        target = official / "Submitted Material" / source.name
        before = target.stat().st_mtime_ns
        runner.run_step(state, "materials")
        assert target.stat().st_mtime_ns == before
        assert bool(state.get("issues")) is missing_attachment
        if missing_attachment:
            assert state["issues"][0]["label"] == "missing.pdf"
    finally:
        runner.pool.shutdown()
        engine.dispose()


def _child(root, mode):
    settings = _settings(root)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    sessions = create_session_factory(engine)
    fixtures = runpy.run_path(str(Path(__file__).parents[1] / "unit" / "test_project_folder_required_forms_service.py"))
    runner = ProjectFolderGenerationRunner(sessions, settings)
    state = runner.journal.read("P1")
    runner.context = lambda *_: "fixture authority"
    generator = fixtures["_Generator"](root)
    if mode == "recover":
        def reject_repeat(**kwargs):
            raise AssertionError("Recovery regenerated a published form")
        generator.generate = reject_repeat
    deps._build_project_folder_required_forms_service = lambda session, settings, **_: fixtures["_service"](
        root, output_service=deps.get_project_output_record_service(session), generator=generator)
    if mode == "before_db":
        from backend.application.project_output_record_service import ProjectOutputRecordService
        ProjectOutputRecordService.register_output = lambda *args, **kwargs: os._exit(23)
    runner.run_step(state, "customer_feedback_form")
    runner.pool.shutdown()
    engine.dispose()
    if mode == "after_db":
        os._exit(24)


def _application_child(root, mode):
    settings = _settings(root)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    runner = ProjectFolderGenerationRunner(create_session_factory(engine), settings)
    state = runner.journal.read("P1")
    runner.context = lambda *_: "fixture authority"
    fixtures = runpy.run_path(str(Path(__file__).parents[1] / "unit" / "test_project_application_form_write_back_service.py"))
    official, source = root / "official", root / "source.docx"
    target = official / "Submitted Material" / "application.docx"
    class FakeOffice:
        def verify_saved_lab_fields(self, path, expected):
            from backend.infrastructure.office.models import SavedLabVerification
            assert path.read_bytes() == b"complete fake Office result"
            return SavedLabVerification(dict(expected))

        def write_word_application_form_fields_with_owned_session(self, staged, fields, **kwargs):
            assert staged != target
            assert target.read_bytes() == source.read_bytes()
            if mode == "app_recover":
                raise AssertionError("Recovery repeated Office edits")
            staged.write_bytes(b"partial fake Office edit" if mode == "app_office" else b"complete fake Office result")
            if mode == "app_office":
                os._exit(41)
            issues = ()
            if mode == "app_partial":
                from backend.infrastructure.office.models import WordApplicationFormIssue
                issues = (WordApplicationFormIssue("tests_and_specifications", "No matching row.", 2),)
            return SimpleNamespace(changed_fields=(), unchanged_fields=(), warnings=(), issues=issues)
    deps.get_project_application_form_write_back_service = lambda session, settings: ProjectApplicationFormWriteBackService(
        project_store=fixtures["_ProjectStore"](), workspace_store=fixtures["_WorkspaceStore"](official),
        project_schedule_reader=fixtures["_ConfirmedSchedule"](),
        application_form_store=fixtures["_ApplicationFormStore"](source, output_name=target.name), file_asset_store=fixtures["_FileAssetStore"](source),
        basic_information_reader=fixtures["_BasicInformationReader"](fixtures["_basic_information"]()),
        output_record_service=deps.get_project_output_record_service(session),
        file_gateway=ProjectFolderRequiredFormsFileGateway(), office=FakeOffice(),
    )
    if mode in {"app_before_db", "app_partial"}:
        from backend.application.project_output_record_service import ProjectOutputRecordService
        ProjectOutputRecordService.register_output = lambda *args, **kwargs: os._exit(42)
    runner.run_step(state, "application_form")
    runner.pool.shutdown()
    engine.dispose()
    if mode == "app_after_db":
        os._exit(43)


def _seed_recovery_workspace(sessions, record, state):
    """Seed the real registration and directory checkpoint preceding a file step."""
    paths = {key: getattr(record, key) for key in
             ("local_workspace_path", "official_folder_path", "source_book_path")}
    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True)
    for relative in ("E-mail", "Submitted Material", "Photos", "Test results/Final Examination"):
        (record.official_folder_path / relative).mkdir(parents=True, exist_ok=True)
    with sessions() as session:
        deps.ProjectOfficialWorkspaceRepository(session).save(record)
        session.commit()
    state["completed_steps"] = ["workspace"]
    state["workspace_directories"] = {
        key: {"path": str(path), "identity": [path.stat().st_dev, path.stat().st_ino]}
        for key, path in paths.items()
    }


@pytest.mark.parametrize("window,exit_code", [("before_db", 23), ("after_db", 24)])
def test_new_process_recovers_published_output_and_committed_record_without_regeneration(tmp_path, window, exit_code):
    settings = _settings(tmp_path)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    Base.metadata.create_all(engine)
    sessions = create_session_factory(engine)
    with sessions() as session:
        deps.ProjectRepository(session).create(Project(project_id="P1", project_no="DL-001", product_name="Fixture",
                                                     requestor="Test", status=ProjectStatus.DRAFT))
        session.commit()
    journal = GenerationJournal(settings.data_dir / "project_folder_generation")
    state = journal.create("P1", None, "fixture authority")
    fixtures = runpy.run_path(str(Path(__file__).parents[1] / "unit" / "test_project_folder_required_forms_service.py"))
    _seed_recovery_workspace(sessions, fixtures["_workspace"](tmp_path), state)
    state["step"] = 3
    journal.save(state)
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).parents[2]))
    def run(mode):
        return subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path), mode],
                              env=env, capture_output=True, text=True, timeout=40)
    crashed = run(window)
    assert crashed.returncode == exit_code, crashed.stdout + crashed.stderr
    state = journal.read("P1")
    effect = state["effects"]["customer_feedback_form:customer_feedback_form"]
    target = Path(effect["target"])
    original_bytes, original_mtime = target.read_bytes(), target.stat().st_mtime_ns
    recovered = run("recover")
    assert recovered.returncode == 0, recovered.stdout + recovered.stderr
    recovered_again = run("recover")
    assert recovered_again.returncode == 0, recovered_again.stdout + recovered_again.stderr
    with sessions() as session:
        records = deps.get_project_output_record_service(session).list_records("P1")
        assert len(records) == 1
        assert records[0].output_path == str(target)
    assert target.read_bytes() == original_bytes
    assert target.stat().st_mtime_ns == original_mtime
    engine.dispose()


@pytest.mark.parametrize("window,exit_code", [("app_office", 41), ("app_before_db", 42), ("app_after_db", 43), ("app_partial", 42)])
def test_application_form_process_crash_never_edits_final_in_place_or_repeats_committed_office(tmp_path, window, exit_code):
    settings = _settings(tmp_path)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    Base.metadata.create_all(engine)
    sessions = create_session_factory(engine)
    with sessions() as session:
        deps.ProjectRepository(session).create(Project(project_id="P1", project_no="DL-001", product_name="Fixture", requestor="Test", status=ProjectStatus.DRAFT))
        session.commit()
    source, target = tmp_path / "source.docx", tmp_path / "official" / "Submitted Material" / "application.docx"
    source.write_bytes(b"original source bytes")
    target.parent.mkdir(parents=True)
    shutil.copy2(source, target)
    journal = GenerationJournal(settings.data_dir / "project_folder_generation")
    state = journal.create("P1", None, "fixture authority")
    fixtures = runpy.run_path(str(Path(__file__).parents[1] / "unit" / "test_project_application_form_write_back_service.py"))
    _seed_recovery_workspace(sessions, fixtures["_WorkspaceStore"](tmp_path / "official").get_by_project("P1"), state)
    with sessions() as session:
        deps.FileAssetRepository(session).create(FileAsset("app-source", "P1", FileAssetType.APPLICATION_FORM,
            source, original_name=target.name, source_role="selected_application_form"))
        session.commit()
    journal.save(state)
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).parents[2]))
    def run(mode):
        return subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path), mode], env=env,
                              capture_output=True, text=True, timeout=40)
    crashed = run(window)
    assert crashed.returncode == exit_code, crashed.stdout + crashed.stderr
    if window == "app_office":
        assert target.read_bytes() == b"original source bytes"
        assert set(path.name for path in target.parent.iterdir()) == {"application.docx"}
        recovered = run("app_finish")
    else:
        assert target.read_bytes() == b"complete fake Office result"
        recovered = run("app_recover")
    assert recovered.returncode == 0, recovered.stdout + recovered.stderr
    before = target.stat().st_mtime_ns
    recovered_again = run("app_recover")
    assert recovered_again.returncode == 0, recovered_again.stdout + recovered_again.stderr
    assert target.read_bytes() == b"complete fake Office result"
    assert target.stat().st_mtime_ns == before
    assert source.read_bytes() == b"original source bytes"
    with sessions() as session:
        records = deps.get_project_output_record_service(session).list_records("P1")
        assert len(records) == 1
        if window == "app_partial":
            assert records[0].status.value == "stale" and "row 2" in records[0].note
            assert any("row 2" in item["message"] for item in journal.read("P1")["issues"])
    engine.dispose()


if __name__ == "__main__":
    (_application_child if sys.argv[2].startswith("app_") else _child)(Path(sys.argv[1]), sys.argv[2])
