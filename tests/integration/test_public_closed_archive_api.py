"""Isolated Closed archive checks through the Workbench API."""

from dataclasses import replace
import json
from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest

from backend.api import dependencies as deps
from backend.domain import ExternalResource, ExternalResourceType


fixture = runpy.run_path(str(Path(__file__).with_name("test_basic_project_workspace_api.py")))
PREFIX = "/api/projects/P1/public-folder-workflow"


def _approve(client, op, **extra):
    preview = client.post(f"{PREFIX}/{op}/preview").json()
    assert preview["status"] == "ready", preview
    response = client.post(f"{PREFIX}/{op}/execute", json={
        "preview_hash": preview["preview_hash"], "confirmed": True, **extra})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "completed", result
    return result


def test_renamed_closed_archive_blocks_sync_binding_and_repeat_submission(tmp_path):
    with fixture["prepared"](tmp_path) as (client, sessions, _, _):
        local = Path(fixture["create"](client)["official_project_folder_path"])
        (local / "test.txt").write_text("working")
        public = tmp_path / "Lab Projects Folder"
        (public / "Open projects" / "2026").mkdir(parents=True)
        year = public / "Closed Projects" / "2026"
        archived = year / "DL-2026-09-002A Previously approved description"
        archived.mkdir(parents=True)
        (year / "DL-2026-09-002 Superseded number").mkdir()
        (archived / "test.txt").write_text("approved")
        with sessions() as session:
            deps.ExternalResourceRepository(session).upsert(
                ExternalResource("public", ExternalResourceType.OFFICIAL_PUBLIC_DRIVE_ROOT, public))
            session.commit()
        lookup = client.get(PREFIX + "/closed/preview").json()
        assert lookup["status"] == "found" and lookup["paths"] == [str(archived)]
        context = client.get(PREFIX + "/context").json()
        assert context["sync_locked"] and context["public_closed_folder_available"]
        assert context["public_closed_path"] == str(archived)
        for endpoint in ("/sync/preview", "/submit/preview"):
            assert client.post(PREFIX + endpoint).json()["status"] == "blocked"
        assert client.get(PREFIX + "/binding/preview").json()["status"] == "blocked"
        assert (archived / "test.txt").read_text() == "approved"
        assert not (public / "Open projects" / "2026" / local.name).exists()
        duplicate = archived.with_name("DL-2026-09-002A Another archive")
        duplicate.mkdir()
        conflict = client.get(PREFIX + "/closed/preview").json()
        assert conflict["status"] == "blocked"
        assert set(conflict["paths"]) == {str(archived), str(duplicate)}


@pytest.mark.parametrize("interrupt_completion", [False, True])
def test_restore_uses_only_audited_local_closed_contents(tmp_path, monkeypatch, interrupt_completion):
    monkeypatch.setattr(deps, "get_official_project_folder_check_service", lambda *_: SimpleNamespace(
        preview=lambda _: SimpleNamespace(status="complete", blockers=())))
    with fixture["prepared"](tmp_path) as (client, sessions, _, public):
        local = Path(fixture["create"](client)["official_project_folder_path"])
        (local / "measurement.txt").write_text("approved bytes")
        (public / "Closed" / "2026").mkdir(parents=True)
        _approve(client, "sync", confirm_directory_creation=True)
        _approve(client, "submit")
        closed = public / "Closed" / "2026" / local.name
        renamed = closed.with_name("DL-2026-09-002A New description")
        closed.rename(renamed)
        assert client.get(PREFIX + "/context").json()["public_closed_path"] == str(renamed)
        pull = client.post(PREFIX + "/pull/preview").json()
        assert pull["status"] == "ready", pull
        backup = Path(pull["target_path"])
        _approve(client, "pull")
        with sessions() as session:
            original = deps.PublicFolderWorkflowRepository(session).get_state("P1")
        renamed.rename(tmp_path / "retained deleted copy")
        (local / "measurement.txt").write_text("changed after approval")
        recovery = client.get(PREFIX + "/closed/preview").json()
        assert recovery["status"] == "recoverable", recovery
        assert Path(recovery["source_path"]) == backup and Path(recovery["target_path"]) == closed
        execute = PREFIX + "/closed/recover"
        assert client.post(execute, json={"preview_hash": recovery["preview_hash"], "confirmed": False}).status_code == 409
        (backup / "unexpected.txt").write_text("private file")
        assert client.get(PREFIX + "/closed/preview").json()["status"] == "blocked"
        assert client.post(execute, json={"preview_hash": recovery["preview_hash"], "confirmed": True}).status_code == 409
        assert not closed.exists()
        (backup / "unexpected.txt").unlink()
        if interrupt_completion:
            save = deps.PublicFolderWorkflowRepository.save_state

            def stop_after_publish(self, state):
                if json.loads(state.binding_json).get("last_closed_recovery"):
                    raise RuntimeError("Injected interruption after recovery publish.")
                return save(self, state)

            monkeypatch.setattr(deps.PublicFolderWorkflowRepository, "save_state", stop_after_publish)
            interrupted = client.post(execute, json={"preview_hash": recovery["preview_hash"], "confirmed": True})
            assert interrupted.status_code == 409 and closed.is_dir()
            monkeypatch.setattr(deps.PublicFolderWorkflowRepository, "save_state", save)
            recovery = client.get(PREFIX + "/closed/preview").json()
            assert recovery["status"] == "recoverable" and recovery["resume"], recovery
        done = client.post(execute, json={"preview_hash": recovery["preview_hash"], "confirmed": True})
        assert done.status_code == 200 and done.json()["status"] == "found", done.text
        assert (closed / "measurement.txt").read_text() == "approved bytes"
        assert (local / "measurement.txt").read_text() == "changed after approval"
        assert list(closed.parent.iterdir()) == [closed]
        assert client.post(PREFIX + "/submit/preview").json()["status"] == "blocked"
        assert client.post(PREFIX + "/sync/preview").json()["status"] == "blocked"
        with sessions() as session:
            saved = deps.PublicFolderWorkflowRepository(session).get_state("P1")
            assert saved.sync_locked and saved.submit_operation_id == original.submit_operation_id
            assert saved.submitted_at == original.submitted_at
            assert "pending_closed_restore" not in json.loads(saved.binding_json)


def test_submitted_legacy_without_recovery_proof_stays_locked(tmp_path):
    with fixture["prepared"](tmp_path) as (client, sessions, _, _):
        fixture["create"](client)
        with sessions() as session:
            repo = deps.PublicFolderWorkflowRepository(session)
            repo.save_state(replace(repo.get_state("P1"), sync_locked=True, submitted_at="2026-01-01"))
            session.commit()
        lookup = client.get(PREFIX + "/closed/preview").json()
        assert lookup["status"] == "blocked" and "saved approval identity" in lookup["message"].casefold()
        assert client.post(PREFIX + "/sync/preview").json()["status"] == "blocked"
        assert client.post(PREFIX + "/submit/preview").json()["status"] == "blocked"
