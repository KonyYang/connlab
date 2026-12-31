"""Opt-in extraction writes only a new portable project, never the working library."""
from pathlib import Path
import json

import pytest

from backend.api.dependencies import get_report_authoring_service, get_settings
from backend.api.main import app
from backend.api.routes_project_library import get_project_library_service
from backend.domain import step_execution
from backend.domain.project_library import ProjectLibraryConflict
from backend.infrastructure.project_library.files import inventory
from backend.infrastructure.storage.models import ProjectPublicFolderWorkflowStateModel
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_current_matrix_links import _check_current_charge
from tests.integration.test_current_matrix_roundtrip import _packet, _use_restored_project
from tests.integration.test_current_matrix_steps import editor, ok, publish, reorder, snapshot, target
from tests.integration.test_current_step_portability import _export_project, _seed_existing_work, png
from tests.integration.test_project_library_portability import app_at
from tests.integration.test_project_library_step_execution import _prepare, _restore_and_prepare
from tests.integration.test_worksheet_drafts import DRAFTS, edit
from tests.integration.test_worksheet_tested import TESTED, command


def _extract(factory, destination):
    with factory() as db:
        service = get_project_library_service(db, app.dependency_overrides[get_settings]())
        member, = service.store.members()
        return service.portability.extract_current_copy(member, destination)


def _check_work(client, factory, settings, number):
    plan = snapshot(factory)
    failure = target(plan, number)
    _check_current_charge(client, failure)
    params = {"matrix_id": failure["matrix_id"]}
    drafts = ok(client.get(DRAFTS, params=params))["rows"]
    rows = {int(r["step_token"]): r for r in drafts}
    assert len(drafts) == len(rows) == 3
    assert (rows[number]["result"], rows[number]["comment"], rows[number]["observation"]) == (
        "Housing cracked", "Fail", "样品 2 有裂纹")
    assert rows[3]["body_fields"] == {"result": "clear", "comment": "clear"}
    assert rows[3]["observation"] == "复核传感器安装位置"
    assert rows[3 - number]["observation"] == "Excluded by customer scope"
    assert all(not r.get("decision") for r in drafts)
    status = ok(client.get(TESTED, params=params))
    assert [r["step_token"] for r in status["rows"] if r["effective_tested"]] == [str(number)]
    assert status["group_counts"][failure["group_id"]]["applicable"] == 2
    with factory() as db:
        report = ReportAuthoringRepository(db).get("P1")
        service = get_report_authoring_service(db, settings)
        assert len(report.mappings) == 2
        for mapping in report.mappings:
            expected = target(plan, number if mapping.kind == "photo" else 3)
            assert all(getattr(mapping, k) == v for k, v in expected.items())
            source, = [s for s in report.sources if s.source_id == mapping.source_id]
            assert service.assets.read("P1", source) == (
                png("blue") if mapping.kind == "photo" else b"Sample,Rise\nSN2,20\n")


def test_extract_legacy_then_restore_edit_export_and_restore(editor, tmp_path, monkeypatch):
    client, factory = editor
    original = snapshot(factory)
    _seed_existing_work(client, factory, original)
    publish(client, reorder)
    current = snapshot(factory)
    source = _export_project(client, factory, tmp_path)
    before = inventory(source)
    folder = _extract(factory, tmp_path / "standalone")
    assert before == inventory(source) and current == snapshot(factory)
    assert len(_packet(source)["rows"]["confirmed_matrix_versions"]) == 2
    assert not (folder / ".connlab/portable/revisions").exists()

    def no_chain(*args, **kwargs):
        raise AssertionError("The extracted project must not replay another plan.")

    monkeypatch.setattr(step_execution, "replay_bound_steps", no_chain)
    for number in (2, 1):
        rows = _packet(folder)["rows"]
        root, = rows["confirmed_matrix_versions"]
        assert root["confirmed_matrix_id"] == current.version.confirmed_matrix_id
        assert json.loads(root["current_execution_json"])[0]["step_token"] == str(number)
        assert not rows["step_execution_revisions"]
        assert all(r["matrix_id"] == root["confirmed_matrix_id"] for r in rows["results_worksheet_revisions"])
        library, settings, engine = app_at(tmp_path / f"machine{number}")
        try:
            member = _restore_and_prepare(library, folder, expected_records=0)
            folder = Path(member["folder_path"])
            with monkeypatch.context() as restored:
                other = _use_restored_project(restored, settings, engine)
                _check_work(client, other, settings, number)
                if number == 2:
                    publish(client, reorder)
                    _check_work(client, other, settings, 1)
                    _prepare(library, member["member_id"], expected_records=0)
        finally:
            library.close()
            engine.dispose()


def test_extract_declines_detached_results_and_never_replaces_a_folder(editor, tmp_path):
    client, factory = editor
    first = target(snapshot(factory), 3)
    ok(client.post(DRAFTS, json=edit(**first, result="20", comment="Pass")))
    ok(client.post(TESTED, json=command(0, **first)))
    publish(client, lambda plan: plan["rows"][2].update(condition="500 A"))
    source = _export_project(client, factory, tmp_path)
    before = inventory(source)
    for destination in (source, source / "nested", tmp_path / "detached"):
        with pytest.raises(ProjectLibraryConflict):
            _extract(factory, destination)
    assert not (tmp_path / "detached").exists() and before == inventory(source)


def test_automatic_pricing_and_current_actions_survive_but_submitted_projects_are_protected(editor, tmp_path):
    client, factory = editor
    first = target(snapshot(factory), 1)
    ok(client.post(TESTED, json=command(0, **first, current_execution=True)))
    publish(client, reorder)
    moved = target(snapshot(factory), 2)
    ok(client.post(TESTED, json=command(0, "clear", **moved, current_execution=True)))
    source = _export_project(client, factory, tmp_path, expected_records=2)
    original = _packet(source)["rows"]
    assert original["confirmed_fee_versions"][0]["confirmed_by"] == "ConnLab Auto"
    rows = _packet(_extract(factory, tmp_path / "copy"))["rows"]
    root, = rows["confirmed_matrix_versions"]
    action, = json.loads(root["current_execution_json"])
    assert (action["state"], action["tested_at"], action["step_token"]) == ("not_tested", None, "2")
    assert rows["fee_evaluation_pricing_draft_edits"] == [
        r for r in original["fee_evaluation_pricing_draft_edits"] if r["confirmed_matrix_id"] == moved["matrix_id"]]
    with factory.begin() as db:
        db.add(ProjectPublicFolderWorkflowStateModel(
            project_id="P1", submitted_at="2026-12-30T08:00:00+00:00", submit_operation_id="submitted"))
    with pytest.raises(ProjectLibraryConflict, match="submitted"):
        _extract(factory, tmp_path / "submitted")
    assert not (tmp_path / "submitted").exists() and _packet(source)["rows"] == original
