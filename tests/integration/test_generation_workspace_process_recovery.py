"""Hard process-exit windows around real workspace publication and SQLite indexing."""

from pathlib import Path
import os
import shutil
import subprocess
import sys
import runpy
from fastapi.testclient import TestClient
from backend.api.main import app

import pytest
from sqlalchemy import create_engine

from backend.api import dependencies as deps
from backend.api.project_folder_generation_composition import ProjectFolderGenerationRunner
from backend.application.project_basic_information_service import (
    ConfirmProjectBasicInformationCommand,
)
from backend.domain import Project, ProjectStatus, LtrRecord, LtrStatus, ExternalResource, ExternalResourceType, FileAsset, FileAssetType
from backend.infrastructure.files.recoverable_output_publisher import RecoverableOutputPublisher
from backend.infrastructure.storage.database import Base, create_session_factory
from backend.infrastructure.storage.models_project_schedule import ProjectScheduleRevisionModel  # noqa: F401
from backend.shared.config import Settings


@pytest.fixture
def tmp_path(portable_tmp_path):
    """Reserve the path budget for the workspace and its controlled file names."""
    return portable_tmp_path


def _settings(root):
    return Settings(data_dir=root / "data", projects_dir=root / "projects", templates_dir=root / "templates",
                    database_path=root / "connlab.sqlite3")


def _confirm_basic_information(session):
    deps.get_project_basic_information_service(session).confirm(
        ConfirmProjectBasicInformationCommand(
            project_id="P1",
            values={
                "dl_number": "DL-001",
                "project_type": "NPD",
                "product_description": "Connector",
                "test_item": "Qualification Testing",
                "tests_to_be_performed": "Qualification Testing",
                "requested_by": "Test",
                "project_leader": "Engineer",
                "lab_performing_tests": "Dongguan",
                "date_lab_received_samples": "2026-09-05",
            },
            confirmed_by="operator",
        )
    )
    # This suite starts through the real package preflight. Seed its real
    # authorities, instead of bypassing checks to isolate the workspace step.
    root = Path(session.bind.url.database).parent
    template = root / "template"
    for name in ("E-4243_D Customer Feedback Form.xlsx", "FDQF-E-176 Testing Fee Evaluation.xlsx",
                 "FDQF-E-036 Test Record.docx"):
        (template / name).write_bytes(b"controlled template")
    from backend.domain import ApplicationForm
    deps.ApplicationFormRepository(session).create(ApplicationForm("app-form", "P1", "F1", "1", "Test"))
    if not deps.FileAssetRepository(session).list_by_project("P1"):
        source = root / "application.docx"
        source.write_bytes(b"original application")
        deps.FileAssetRepository(session).create(FileAsset("form", "P1", FileAssetType.APPLICATION_FORM,
            source, original_name=source.name, source_role="selected_application_form"))
    session.commit()
    fixture = runpy.run_path(str(Path(__file__).with_name("test_matrix_editor_session_api.py")))
    source_id = fixture["_seed_source_import"]("P1", root)
    overrides = dict(app.dependency_overrides)
    def get_session():
        yield session
    app.dependency_overrides[deps.get_session] = get_session
    app.dependency_overrides[deps.get_settings] = lambda: _settings(root)
    client = TestClient(app)
    def ok(response):
        assert response.status_code in (200, 201), response.text
        return response.json()
    try:
        draft = ok(client.post("/api/projects/P1/matrix-drafts", json={
            "source_import_id": source_id, "selected_group_keys": ["g1", "g2"]}))
        draft_id = draft["record"]["project_matrix_draft_id"]
        ok(client.put(f"/api/projects/P1/matrix-drafts/{draft_id}", json={
            "groups": draft["groups"], "rows": draft["rows"], "cells": draft["cells"],
            "post_test_buffer_days": "0", "planned_test_start_date": "2026-09-06",
            "planned_test_complete_date": "2026-09-15",
            "estimated_completion_date": "2026-09-15",
        }))
        ok(client.post(f"/api/projects/P1/matrix-drafts/{draft_id}/confirm",
                       json={"confirmed_by": "operator"}))
        fee_draft = ok(client.get("/api/projects/P1/confirmed-matrix/fee-draft"))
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
        pricing = ok(client.put("/api/projects/P1/confirmed-matrix/fee-evaluation/pricing-draft",
                                json={"rows": fee_rows, "summary": {
                                    "condition_confirmation_spend_time": "0",
                                    "external_cost": "0", "lab_manpower_hourly_rate": "200",
                                }}))
        ok(client.post("/api/projects/P1/confirmed-fee/versions", json={
            "confirmed_by": "operator", "expected_pricing_draft_edit_id": pricing["saved_draft_edit_id"],
            "expected_generation": pricing["saved_generation"],
            "expected_payload_fingerprint": pricing["saved_payload_fingerprint"],
            "expected_validation_token": pricing["saved_validation_token"],
            "summary": {key: "0" for key in ("testing_fee_total", "working_hours", "lab_manpower_cost", "external_cost", "grand_cost")}}))
        session.commit()
    finally:
        client.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(overrides)


@pytest.mark.parametrize("replaced", ["local_workspace_path", "official_folder_path", "source_book_path", None])
@pytest.mark.parametrize("reuse_existing", [False, True])
def test_later_step_refuses_replaced_workspace_directories_but_allows_new_output_contents(tmp_path, replaced, reuse_existing, monkeypatch):
    settings = _settings(tmp_path)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    Base.metadata.create_all(engine)
    sessions = create_session_factory(engine)
    template, destination = tmp_path / "template", tmp_path / "output"
    destination.mkdir()
    for name in ("E-mail", "Submitted Material", "Photos", "Test results/Final Examination"):
        (template / name).mkdir(parents=True)
    source = tmp_path / "application.docx"
    source.write_bytes(b"original application")
    with sessions() as session:
        deps.ProjectRepository(session).create(Project("P1", "DL-001", "Connector", "Test", ProjectStatus.DRAFT))
        deps.LtrRecordRepository(session).create(LtrRecord("ltr", "P1", "DL-001", LtrStatus.REGISTERED))
        deps.FileAssetRepository(session).create(FileAsset("form", "P1", FileAssetType.APPLICATION_FORM,
            source, original_name=source.name, source_role="selected_application_form"))
        resources = deps.ExternalResourceRepository(session)
        resources.upsert(ExternalResource("root", ExternalResourceType.PROJECT_OUTPUT_ROOT, destination))
        resources.upsert(ExternalResource("template", ExternalResourceType.PROJECT_FOLDER_TEMPLATE, template))
        _confirm_basic_information(session)
        session.commit()
    runner = ProjectFolderGenerationRunner(sessions, settings)
    from functools import wraps
    from inspect import signature
    original_factory = deps.get_official_project_workspace_service
    @wraps(original_factory)
    def owned_workspace_factory(*args, **kwargs):
        supplied = kwargs.get("settings", args[1] if len(args) > 1 else None)
        assert supplied == runner.settings, "The worker must retain its runner's data-instance configuration."
        return original_factory(*args, **kwargs)
    owned_workspace_factory.__signature__ = signature(original_factory, eval_str=True)
    monkeypatch.setattr(deps, "get_official_project_workspace_service", owned_workspace_factory)
    service = runner.service()
    service.dispatch = lambda callback: None
    try:
        service.start("P1", None, runner.preview_context("P1"), "request")
        state = runner.journal.read("P1")
        runner.run_step(state, "workspace")
        if reuse_existing:
            state.update(status="completed")
            runner.journal.save(state)
            service.start(
                "P1",
                "backup_and_recreate",
                runner.preview_context("P1", "backup_rebuild"),
                "reuse",
            )
            state = runner.journal.read("P1")
            runner.run_step(state, "workspace")
        state.update(step=1, completed_steps=["workspace"])
        runner.journal.save(state)
        with sessions() as session:
            record = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
        if replaced:
            target = getattr(record, replaced)
            original = target.with_name(target.name + "-original")
            target.rename(original)
            shutil.copytree(original, target, copy_function=os.link)  # Preserve file identity too; only directories change.
            before = sorted(str(path.relative_to(target)) for path in target.rglob("*"))
            with pytest.raises(ValueError, match="directory|workspace"):
                runner.run_step(state, "materials")
            assert sorted(str(path.relative_to(target)) for path in target.rglob("*")) == before
        else:
            (record.official_folder_path / "generated-earlier.txt").write_bytes(b"legitimate evolving output")
            runner.run_step(state, "materials")
            assert (record.official_folder_path / "Submitted Material" / source.name).read_bytes() == source.read_bytes()
    finally:
        runner.pool.shutdown()
        engine.dispose()


def _child(root, mode):
    if mode.startswith("ir_"):
        return _ir_dwv_child(root, mode)
    settings = _settings(root)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    runner = ProjectFolderGenerationRunner(create_session_factory(engine), settings)
    state = runner.journal.read("P1")
    if mode == "copy":
        original = shutil.copy2
        original_tree = shutil.copytree
        def interrupted_copy(*args, **kwargs):
            result = original(*args, **kwargs)
            os._exit(31)
        def interrupted_tree(source, target):
            shutil.copytree = original_tree
            return original_tree(source, target, copy_function=interrupted_copy)
        shutil.copytree = interrupted_tree
    if mode in {"move", "backup", "before_backup"}:
        original = Path.rename
        def interrupted_move(path, target):
            business_child = path.parent.name == "DL-001" and path.name.startswith("DL-001 ")
            if mode == "before_backup" and business_child:
                os._exit(35)
            result = original(path, target)
            if (mode == "move" and Path(target).name == "DL-001") or (mode == "backup" and business_child):
                os._exit(32)
            return result
        Path.rename = interrupted_move
    if mode == "manifest":
        original = RecoverableOutputPublisher.publish_file
        def interrupted_manifest(self, key, *args, **kwargs):
            result = original(self, key, *args, **kwargs)
            if key == "manifest":
                os._exit(33)
            return result
        RecoverableOutputPublisher.publish_file = interrupted_manifest
    runner.run_step(state, "workspace")
    runner.pool.shutdown()
    engine.dispose()
    if mode == "db":
        os._exit(34)


@pytest.mark.parametrize("window,exit_code", [("copy", 31), ("move", 32), ("manifest", 33), ("db", 34), ("backup", 32)])
def test_fresh_process_recovers_workspace_without_replaying_conflict_or_copy(tmp_path, window, exit_code):
    settings = _settings(tmp_path)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    Base.metadata.create_all(engine)
    sessions = create_session_factory(engine)
    template, destination = tmp_path / "template", tmp_path / "output"
    destination.mkdir()
    for name in ("E-mail", "Submitted Material", "Photos", "Test results/Final Examination"):
        (template / name).mkdir(parents=True)
    (template / "template.txt").write_text("fixture bytes", encoding="utf-8")
    with sessions() as session:
        deps.ProjectRepository(session).create(Project(project_id="P1", project_no="DL-001", product_name="Connector", requestor="Test", status=ProjectStatus.DRAFT))
        deps.LtrRecordRepository(session).create(LtrRecord(ltr_id="ltr", project_id="P1", ltr_number="DL-001", status=LtrStatus.REGISTERED))
        resources = deps.ExternalResourceRepository(session)
        resources.upsert(ExternalResource("root", ExternalResourceType.PROJECT_OUTPUT_ROOT, destination))
        resources.upsert(ExternalResource("template", ExternalResourceType.PROJECT_FOLDER_TEMPLATE, template))
        _confirm_basic_information(session)
        session.commit()
    if window == "backup":
        with sessions() as session:
            existing = deps.get_official_project_workspace_service(session).create("P1")
            session.commit()
        (existing.official_folder_path / "foreign.txt").write_bytes(b"must survive")
    runner = ProjectFolderGenerationRunner(sessions, settings)
    service = runner.service()
    service.dispatch = lambda callback: None
    intent = "backup_rebuild" if window == "backup" else "create"
    service.start(
        "P1",
        "backup_and_recreate" if window == "backup" else None,
        runner.preview_context("P1", intent),
        "request",
    )
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).parents[2]))
    def run(mode):
        return subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path), mode],
                              env=env, capture_output=True, text=True, timeout=40)
    crashed = run(window)
    assert crashed.returncode == exit_code, crashed.stdout + crashed.stderr
    orphan_stages = {path: path.read_bytes() for path in (destination / ".connlab").rglob("*")
                     if path.is_file()} if window == "copy" else {}
    if window == "copy":
        assert "workspace" not in runner.journal.read("P1")["effects"]
        assert orphan_stages
    recovered = run("recover")
    assert recovered.returncode == 0, recovered.stdout + recovered.stderr
    with sessions() as session:
        record = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
        identity = record.workspace_id
    before = (record.official_folder_path / "template.txt").stat().st_mtime_ns
    recovered_again = run("recover")
    assert recovered_again.returncode == 0, recovered_again.stdout + recovered_again.stderr
    with sessions() as session:
        assert deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1").workspace_id == identity
    assert (record.official_folder_path / "template.txt").read_bytes() == b"fixture bytes"
    assert (record.official_folder_path / "template.txt").stat().st_mtime_ns == before
    assert record.manifest_path.is_file()
    assert record.source_book_path.is_dir()
    for orphan, original_bytes in orphan_stages.items():
        assert orphan.read_bytes() == original_bytes  # Never delete an unjournaled attempt.
    if window == "backup":
        effect = runner.journal.read("P1")["effects"]["workspace"]
        assert (Path(effect["backup"]) / "foreign.txt").read_bytes() == b"must survive"
        assert Path(effect["backup"]).is_dir()
        assert Path(effect["backup"]).name.startswith("DL-001 ")
    runner.pool.shutdown()
    engine.dispose()


def test_changed_folder_after_process_exit_resumes_same_archive_rebuild(tmp_path):
    settings = _settings(tmp_path)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    Base.metadata.create_all(engine)
    sessions = create_session_factory(engine)
    template, destination = tmp_path / "template", tmp_path / "output"
    for name in ("E-mail", "Submitted Material", "Photos", "Test results/Final Examination"):
        (template / name).mkdir(parents=True)
    (template / "template-marker.txt").write_text("fresh template", encoding="utf-8")
    destination.mkdir()
    workspace = destination / "DL-001"
    with sessions() as session:
        deps.ProjectRepository(session).create(Project("P1", "DL-001", "Connector", "Test", ProjectStatus.DRAFT))
        deps.LtrRecordRepository(session).create(LtrRecord("ltr", "P1", "DL-001", LtrStatus.REGISTERED))
        resources = deps.ExternalResourceRepository(session)
        resources.upsert(ExternalResource("root", ExternalResourceType.PROJECT_OUTPUT_ROOT, destination))
        resources.upsert(ExternalResource("template", ExternalResourceType.PROJECT_FOLDER_TEMPLATE, template))
        _confirm_basic_information(session)
        session.commit()
    with sessions() as session:
        existing = deps.get_official_project_workspace_service(session).create("P1")
        session.commit()
    operator_file = existing.official_folder_path / "operator.txt"
    operator_file.write_text("before save", encoding="utf-8")
    runner = ProjectFolderGenerationRunner(sessions, settings)
    service = runner.service()
    service.dispatch = lambda callback: None
    try:
        started = service.start(
            "P1",
            "backup_and_recreate",
            runner.preview_context("P1", "backup_rebuild"),
            "initial",
        )
        crashed = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), str(tmp_path), "before_backup"],
            env=dict(os.environ, PYTHONPATH=str(Path(__file__).parents[2])),
            capture_output=True, text=True, timeout=40,
        )
        assert crashed.returncode == 35, crashed.stdout + crashed.stderr
        operator_file.write_text("operator saved edits", encoding="utf-8")

        resumed = service.resume("P1", started["operation_id"])
        assert resumed["operation_id"] == started["operation_id"]
        assert resumed["status"] == "queued"
        runner.run_step(runner.journal.read("P1"), "workspace")
        history = Path(runner.journal.read("P1")["effects"]["workspace"]["backup"])
        assert history.parent == workspace / "History" / "Folders"
        assert (history / "operator.txt").read_text(encoding="utf-8") == "operator saved edits"
        with sessions() as session:
            record = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
            assert record.local_workspace_path == workspace
            assert record.official_folder_path.is_dir()
            assert (record.official_folder_path / "template-marker.txt").read_text(encoding="utf-8") == "fresh template"
            assert not (record.official_folder_path / "operator.txt").exists()
            assert record.source_book_path.is_dir()
    finally:
        runner.pool.shutdown()
        engine.dispose()


def _ir_dwv_child(root, window):
    from backend.infrastructure.files.project_folder_required_forms_gateway import RecoverableContactRecordPublisher
    settings = _settings(root)
    engine = create_engine(f"sqlite:///{settings.database_path.as_posix()}")
    runner = ProjectFolderGenerationRunner(create_session_factory(engine), settings)
    state = runner.journal.read("P1")
    if window in {"ir_after_install", "ir_legacy_receipt"}:
        publish = RecoverableContactRecordPublisher.publish

        def interrupted_publication(self, record_type, source, target, expected_old, record=None):
            publish(self, record_type, source, target, expected_old, record)
            if record_type != "ir_dwv":
                return
            if window == "ir_legacy_receipt":
                effect = self.state["effects"]["llcr_cr_records:ir_dwv"]
                # Reproduce an installed workbook from a pre-P0 operation that
                # still had a pending legacy registration at interruption.
                effect["record"] = {
                    "project_id": "P1", "output_kind": "ir_dwv_record_form",
                    "status": "current", "source": "system_generated",
                    "output_path": str(target), "output_sha256": effect["new"]["sha"],
                    "output_size_bytes": Path(target).stat().st_size,
                    "source_context_signature": "contact-record:ir_dwv|legacy-recovery-fixture",
                }
                self.journal.save(self.state)
                os._exit(73)
            os._exit(71)

        RecoverableContactRecordPublisher.publish = interrupted_publication
    runner.run_step(state, "llcr_cr_records")
    if window == "ir_after_step":
        os._exit(72)  # Files are reconciled; the outer operation checkpoint has not advanced.
    runner.pool.shutdown()
    engine.dispose()


@pytest.mark.parametrize("window,exit_code,legacy_records", [
    ("ir_after_install", 71, 0),
    ("ir_after_step", 72, 0),
    ("ir_legacy_receipt", 73, 1),
])
def test_new_process_recovers_ir_dwv_without_rewriting_workbook_or_duplicate_registration(
    tmp_path, monkeypatch, window, exit_code, legacy_records,
):
    fixture_module = runpy.run_path(str(Path(__file__).with_name("test_project_folder_generation_complete_chain.py")))
    fixture = fixture_module["seed_create_folder_ir_dwv_project"](tmp_path, monkeypatch)
    runner = fixture.runner
    try:
        fixture.service.start("P1", None, runner.preview_context("P1"), "process-record")
        fixture.callbacks.clear()
        state = runner.journal.read("P1")
        from backend.application.project_folder_generation_service import GENERATION_STEPS
        for name in GENERATION_STEPS[:-1]:
            runner.run_step(state, name)
            state["completed_steps"].append(name)
            state["step"] += 1
            runner.journal.save(state)
        state["status"] = "running"
        runner.journal.save(state)
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).parents[2]))
        def child(mode):
            return subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path), mode],
                                  env=env, capture_output=True, text=True, timeout=40)
        crashed = child(window)
        assert crashed.returncode == exit_code, crashed.stdout + crashed.stderr
        with fixture.sessions() as session:
            workspace = deps.ProjectOfficialWorkspaceRepository(session).get_by_project("P1")
        target = workspace.official_folder_path / "Test results" / "DL-2026-10-IRDWV IR&DWV Record.xlsx"
        original_bytes, original_mtime = target.read_bytes(), target.stat().st_mtime_ns
        assert original_bytes.startswith(b"PK")
        for _ in range(2):
            recovered = child("ir_recover")
            assert recovered.returncode == 0, recovered.stdout + recovered.stderr
            assert target.read_bytes() == original_bytes and target.stat().st_mtime_ns == original_mtime
        fixture.service.resume("P1", state["operation_id"])
        fixture.callbacks.pop()()
        assert fixture.service.read("P1")["status"] == "completed"
        with fixture.sessions() as session:
            records = [record for record in deps.get_project_output_record_service(session).list_records("P1")
                       if record.output_kind.value == "ir_dwv_record_form"]
            assert len(records) == legacy_records
            if legacy_records:
                assert records[0].output_path == str(target)
        assert target.read_bytes() == original_bytes and target.stat().st_mtime_ns == original_mtime
    finally:
        app.dependency_overrides.clear()
        fixture.client.close()
        runner.pool.shutdown()
        fixture.engine.dispose()


if __name__ == "__main__":
    _child(Path(sys.argv[1]), sys.argv[2])
