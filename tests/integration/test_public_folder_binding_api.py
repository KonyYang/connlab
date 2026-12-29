import json
from pathlib import Path
import runpy
from types import SimpleNamespace
import pytest

from backend.api import dependencies as deps
from backend.infrastructure.files.public_folder_workflow_gateway import PublicFolderWorkflowGateway


fixture = runpy.run_path(str(Path(__file__).with_name("test_basic_project_workspace_api.py")))


def test_binding_is_committed_before_partial_sync_and_description_change_does_not_duplicate(tmp_path, monkeypatch):
    with fixture["prepared"](tmp_path) as (client, sessions, _, public):
        result = fixture["create"](client)
        folder = Path(result["official_project_folder_path"])
        (folder / "a.txt").write_bytes(b"a")
        (folder / "b.txt").write_bytes(b"b")
        prefix = "/api/projects/P1/public-folder-workflow"
        preview = client.get(prefix + "/binding/preview").json()
        assert preview["can_create"] and preview["candidates"] == []
        confirmation = client.post(prefix + "/binding/confirm", json={"expected_context": preview["expected_context"], "candidate_id": "create"})
        assert confirmation.status_code == 200, confirmation.text
        assert confirmation.json()["status"] == "bound"
        destination = Path(confirmation.json()["current_path"])
        assert list(destination.iterdir()) == []
        original = PublicFolderWorkflowGateway.copy_new_file
        observed = []
        def copy(self, source, target, **kwargs):
            with sessions() as other:
                saved = deps.PublicFolderWorkflowRepository(other).get_state("P1")
                assert json.loads(saved.binding_json)["path"] == str(destination)
                observed.append(target.name)
            if source.name == "a.txt":
                raise PermissionError("injected individual file failure")
            return original(self, source, target, **kwargs)
        monkeypatch.setattr(PublicFolderWorkflowGateway, "copy_new_file", copy)
        sync = client.post(prefix + "/sync/preview").json()
        copied = client.post(prefix + "/sync/execute", json={"preview_hash": sync["preview_hash"], "confirmed": True, "confirm_directory_creation": True})
        assert copied.status_code == 200, copied.text
        assert copied.json()["status"] == "partial"
        assert (destination / "b.txt").read_bytes() == b"b"
        assert not (destination / "a.txt").exists()
        assert observed
        assert client.get(prefix + "/binding/preview").json()["current_path"] == str(destination)


def test_browsing_does_not_relink_a_renamed_local_folder(tmp_path, monkeypatch):
    from hashlib import sha256

    with fixture["prepared"](tmp_path) as (client, sessions, _, public):
        local = Path(fixture["create"](client)["official_project_folder_path"])
        prefix = "/api/projects/P1/public-folder-workflow"
        binding = client.get(prefix + "/binding/preview").json()
        confirmed = client.post(prefix + "/binding/confirm", json={
            "candidate_id": "create", "expected_context": binding["expected_context"]})
        assert confirmed.status_code == 200, confirmed.text
        parked = local.with_name(local.name + ".qa-parked")
        local.rename(parked)
        registered_manifest = parked.parent / ".connlab" / "manifest.json"

        def signatures():
            with sessions() as session:
                sqlite = session.connection().connection.driver_connection
                rows = "\n".join(sqlite.iterdump()).encode("utf-8")
            return sha256(rows).digest(), sha256(registered_manifest.read_bytes()).digest()

        launched = []
        monkeypatch.setattr("backend.infrastructure.files.local_folder_open_gateway.launch_shell_path",
                            lambda path: launched.append(Path(path)))
        initial = signatures()
        response = client.get(prefix + "/context", params={"browse_only": "true"})
        assert response.status_code == 200, response.text
        context = response.json()
        assert not context["local_official_folder_available"]
        assert Path(context["local_official_folder_path"]) == local
        assert context["public_open_folder_available"]
        assert signatures() == initial
        for route, expected in (("open-local", "blocked"), ("open-public", "opened"), ("open-closed", "blocked")):
            response = client.post(f"/api/projects/P1/folder/{route}")
            assert response.status_code == 200, response.text
            assert response.json()["status"] == expected
            assert signatures() == initial
        assert launched == [public / "Open" / "2026" / local.name]
        assert parked.is_dir() and not local.exists()


def test_only_verified_approval_folder_can_be_opened_before_and_after_submission(tmp_path, monkeypatch):
    from backend.application.project_folder_open_service import ProjectFolderOpenResult
    from backend.infrastructure.files.generation_journal import GenerationJournal

    launched = []

    def record_open(self, path):
        launched.append(path)
        return ProjectFolderOpenResult("", "opened", "Opened", path)

    monkeypatch.setattr(deps.LocalFolderOpenGateway, "open_directory", record_open)
    monkeypatch.setattr(deps, "get_official_project_folder_check_service", lambda *_: SimpleNamespace(
        preview=lambda _: SimpleNamespace(status="complete", blockers=())))
    with fixture["prepared"](tmp_path) as (client, _, _, public):
        local = Path(fixture["create"](client)["official_project_folder_path"])
        (local / "measurements.csv").write_bytes(b"local original")
        opened = public / "Open" / "2026" / "DL-2026-09-002A Confirmed name"
        closed = public / "Closed" / "2026" / opened.name
        opened.mkdir()
        closed.parent.mkdir(parents=True)
        prefix = "/api/projects/P1/public-folder-workflow"
        browse = "/api/projects/P1/folder/"
        def ctx():
            return client.get(prefix + "/context").json()

        assert client.post(browse + "open-closed").json()["status"] == "blocked"
        binding = client.get(prefix + "/binding/preview").json()
        selected, = binding["candidates"]
        result = client.post(prefix + "/binding/confirm", json={
            "candidate_id": selected["candidate_id"], "expected_context": binding["expected_context"]})
        assert result.status_code == 200, result.text
        before = ctx()
        assert before["public_open_folder_available"] and not before["public_closed_folder_available"]
        assert client.post(browse + "open-public").json()["status"] == "opened"
        assert client.post(browse + "open-closed").json()["status"] == "blocked"
        assert launched == [opened]

        sync = client.post(prefix + "/sync/preview").json()
        synced = client.post(prefix + "/sync/execute", json={
            "preview_hash": sync["preview_hash"], "confirmed": True, "confirm_directory_creation": True})
        assert synced.status_code == 200, synced.text
        submit = client.post(prefix + "/submit/preview").json()
        submitted = client.post(prefix + "/submit/execute", json={
            "preview_hash": submit["preview_hash"], "confirmed": True})
        assert submitted.status_code == 200, submitted.text
        opened.mkdir()  # An unrelated replacement under Open cannot grant access.
        after = ctx()
        assert not after["public_open_folder_available"] and after["public_closed_folder_available"]
        assert Path(after["public_closed_path"]) == closed
        assert client.post(browse + "open-public").json()["status"] == "blocked"
        with GenerationJournal(tmp_path / "data" / "project_folder_generation").lock("P1"):
            assert client.post(browse + "open-closed", json={"path": str(local)}).json()["status"] == "opened"
        assert launched == [opened, closed]
        assert (closed / "measurements.csv").read_bytes() == (local / "measurements.csv").read_bytes() == b"local original"
        closed.rename(closed.with_name("moved aside"))
        assert not ctx()["public_closed_folder_available"]
        closed.mkdir()
        assert client.post(browse + "open-closed").json()["status"] == "blocked"
        assert launched == [opened, closed]


def test_binding_confirmation_cannot_approve_raw_or_stale_path(tmp_path):
    with fixture["prepared"](tmp_path) as (client, sessions, _, public):
        fixture["create"](client)
        prefix = "/api/projects/P1/public-folder-workflow/binding"
        preview = client.get(prefix + "/preview").json()
        outside = tmp_path / "outside"
        denied = client.post(prefix + "/confirm", json={"expected_context": preview["expected_context"], "candidate_id": str(outside)})
        assert denied.status_code == 409 and not outside.exists()
        candidate = public / "Open" / "2026" / "DL-2026-09-002A Old description"
        candidate.mkdir()
        stale = client.post(prefix + "/confirm", json={"expected_context": preview["expected_context"], "candidate_id": "create"})
        assert stale.status_code == 409
        with sessions() as session:
            assert deps.PublicFolderWorkflowRepository(session).get_state("P1").binding_json is None


def test_submit_restart_recovers_only_proven_closed_directory_metadata(tmp_path, monkeypatch):
    from backend.infrastructure.storage.repositories.public_folder_workflow import PublicFolderWorkflowRepository
    with fixture["prepared"](tmp_path) as (client, sessions, _, public):
        local = Path(fixture["create"](client)["official_project_folder_path"])
        (local / "record.txt").write_bytes(b"retained result")
        (public / "Closed" / "2026").mkdir(parents=True)
        monkeypatch.setattr(deps, "get_official_project_folder_check_service", lambda *_: SimpleNamespace(
            preview=lambda _: SimpleNamespace(status="complete", blockers=())))
        prefix = "/api/projects/P1/public-folder-workflow"
        sync = client.post(prefix + "/sync/preview").json()
        synced = client.post(prefix + "/sync/execute", json={"preview_hash": sync["preview_hash"], "confirmed": True, "confirm_directory_creation": True})
        assert synced.status_code == 200, synced.text
        original = PublicFolderWorkflowRepository.save_state
        def fail_after_move(self, state):
            if state.sync_locked:
                raise RuntimeError("injected DB interruption after public move")
            return original(self, state)
        monkeypatch.setattr(PublicFolderWorkflowRepository, "save_state", fail_after_move)
        submit = client.post(prefix + "/submit/preview").json()
        assert not submit["blockers"], submit
        with pytest.raises(RuntimeError, match="after public move"):
            client.post(prefix + "/submit/execute", json={"preview_hash": submit["preview_hash"], "confirmed": True})
        closed = public / "Closed" / "2026" / local.name
        assert (closed / "record.txt").read_bytes() == b"retained result"
        with sessions() as fresh:
            retained = json.loads(deps.PublicFolderWorkflowRepository(fresh).get_state("P1").binding_json)
            assert retained["pending_submit"]["target"] == str(closed)
        monkeypatch.setattr(PublicFolderWorkflowRepository, "save_state", original)
        interrupted = client.get(prefix + "/context").json()
        assert not interrupted["public_open_folder_available"] and not interrupted["public_closed_folder_available"]
        assert interrupted["sync_locked"] and interrupted["submit_resume_available"]
        assert client.post("/api/projects/P1/folder/open-closed").json()["status"] == "blocked"
        assert client.post(prefix + "/sync/preview").json()["blockers"]
        restarted = client.post(prefix + "/submit/preview").json()
        assert restarted["status"] == "ready", restarted
        completed = client.post(prefix + "/submit/execute", json={"preview_hash": restarted["preview_hash"], "confirmed": True})
        assert completed.status_code == 200, completed.text
        assert completed.json()["status"] == "completed"
        with sessions() as fresh:
            saved = deps.PublicFolderWorkflowRepository(fresh).get_state("P1")
            assert saved.sync_locked
            assert json.loads(saved.binding_json)["path"] == str(closed)
            assert "pending_submit" not in json.loads(saved.binding_json)
        assert not (public / "Open" / "2026" / local.name).exists()


def test_submit_reviews_actual_replacement_and_checks_confirmed_public_attachment(tmp_path, monkeypatch, caplog):
    from docx import Document
    import logging

    caplog.set_level(logging.INFO, logger="connlab.operations")
    with fixture["prepared"](tmp_path) as (client, sessions, _, public):
        local = Path(fixture["create"](client)["official_project_folder_path"])
        (public / "Closed" / "2026").mkdir(parents=True)
        required_relative = "Submitted Material/Confirmed request.pdf"
        other_required_relative = "Submitted Material/Referenced test record.docx"
        old_relative = "Submitted Material/DL-2026-09-002A Test Record.docx"
        replacement_relative = "Submitted Material/Measured results.docx"
        (local / required_relative).write_bytes(b"confirmed source attachment")
        reference = Document()
        reference.add_paragraph("Prior Test Record · FDQF-E-036")
        reference.add_paragraph("Referenced Lab Test Request Number: DL-2026-08-015B2")
        reference.save(local / other_required_relative)
        reference_bytes = (local / other_required_relative).read_bytes()
        record = Document()
        record.add_paragraph("Laboratory Test Record · FDQF-E-036")
        record.add_paragraph("Lab Test Request Number: DL-2026-09-002A")
        record.save(local / old_relative)
        monkeypatch.setattr(deps, "get_official_project_folder_check_service", lambda *_: SimpleNamespace(
            preview=lambda _: SimpleNamespace(status="ready", blockers=(),
                confirmed_submission_files=(local / required_relative, local / other_required_relative))))
        prefix = "/api/projects/P1/public-folder-workflow"
        sync = client.post(prefix + "/sync/preview").json()
        synced = client.post(prefix + "/sync/execute", json={
            "preview_hash": sync["preview_hash"], "confirmed": True, "confirm_directory_creation": True,
        })
        assert synced.status_code == 200 and synced.json()["status"] == "completed", synced.text
        opened = Path(sync["public_open_path"])
        first = client.post(prefix + "/submit/preview").json()
        assert first["material_candidates"] == [{"relative_path": old_relative, "label": "Test Record"}]
        assert first["status"] == "conflict"

        (opened / old_relative).rename(opened / replacement_relative)
        (local / old_relative).unlink()
        required = opened / required_relative
        required.unlink()
        selection = {"selected_material_paths": [replacement_relative]}
        absent = client.post(prefix + "/submit/preview", json=selection).json()
        assert absent["status"] == "blocked" and "Required Submitted Material is missing" in absent["blockers"][0]
        local_attachment = local / required_relative
        source_bytes = local_attachment.read_bytes()
        local_attachment.unlink()
        absent_in_both = client.post(prefix + "/submit/preview", json=selection).json()
        assert absent_in_both["status"] == "blocked" and required_relative in absent_in_both["blockers"][0]
        assert (opened / other_required_relative).is_file()
        local_attachment.write_bytes(source_bytes)
        required.write_bytes(b"changed source attachment")
        changed = client.post(prefix + "/submit/preview", json=selection).json()
        assert changed["status"] == "blocked" and "differs" in changed["blockers"][0]
        required.write_bytes((local / required_relative).read_bytes())

        extra = opened / "Unknown notes.txt"
        extra.write_bytes(b"must never be part of the approval")
        assert client.post(prefix + "/submit/preview", json=selection).json()["status"] == "conflict"
        extra.unlink()
        reviewed = client.post(prefix + "/submit/preview", json=selection).json()
        assert reviewed["status"] == "ready" and reviewed["selected_material_paths"] == [replacement_relative]
        assert reviewed["material_candidates"] == [{"relative_path": replacement_relative, "label": "Test Record"}]
        rejected = client.post(prefix + "/submit/execute", json={"preview_hash": reviewed["preview_hash"], "confirmed": True})
        assert rejected.status_code == 409
        original = (opened / replacement_relative).read_bytes()
        completed = client.post(prefix + "/submit/execute", json={
            **selection, "preview_hash": reviewed["preview_hash"], "confirmed": True,
        })
        assert completed.status_code == 200 and completed.json()["status"] == "completed", completed.text
        closed = Path(reviewed["public_closed_path"])
        assert (closed / replacement_relative).read_bytes() == original
        assert (closed / required_relative).read_bytes() == b"confirmed source attachment"
        assert (closed / other_required_relative).read_bytes() == reference_bytes
        assert not opened.exists() and not (closed / old_relative).exists()
        with sessions() as session:
            binding = json.loads(deps.PublicFolderWorkflowRepository(session).get_state("P1").binding_json)
        assert set(binding["approved_manifest"]["files"]) == {required_relative, other_required_relative, replacement_relative}

    diagnostics = [record.message for record in caplog.records if record.name == "connlab.operations"]
    assert any('"stage": "review_materials"' in row and '"event": "public_submit_blocked"' in row for row in diagnostics)
    assert any('"stage": "validate_consent"' in row and '"event": "public_submit_rejected"' in row for row in diagnostics)
    assert all(required_relative not in row and replacement_relative not in row and str(tmp_path) not in row for row in diagnostics)


def test_invalid_saved_association_keeps_rebinding_reachable_without_open_authority(tmp_path):
    with fixture["prepared"](tmp_path) as (client, sessions, _, public):
        local = Path(fixture["create"](client)["official_project_folder_path"])
        (local / "managed.txt").write_bytes(b"managed")
        prefix = "/api/projects/P1/public-folder-workflow"
        preview = client.post(prefix + "/sync/preview").json()
        result = client.post(prefix + "/sync/execute", json={"preview_hash": preview["preview_hash"], "confirmed": True, "confirm_directory_creation": True})
        assert result.status_code == 200, result.text
        original = public / "Open" / "2026" / local.name
        changed = original.with_name("DL-2026-09-002A Manual new description")
        original.rename(changed)
        context = client.get(prefix + "/context").json()
        assert context["local_official_folder_available"]
        assert context["blockers"] == []
        assert context["warnings"]
        assert not context["public_open_folder_available"]
        sync = client.post(prefix + "/sync/preview").json()
        assert sync["status"] == "blocked"
        choices = client.get(prefix + "/binding/preview").json()
        assert choices["status"] == "review_required" and len(choices["candidates"]) == 1
        confirmed = client.post(prefix + "/binding/confirm", json={"expected_context": choices["expected_context"], "candidate_id": choices["candidates"][0]["candidate_id"]})
        assert confirmed.status_code == 200, confirmed.text
        with sessions() as session:
            record = deps.PublicFolderWorkflowRepository(session).get_file("P1", Path("managed.txt"))
            assert record.public_path == changed / "managed.txt"
        assert not original.exists()


@pytest.mark.parametrize("replace_mode", ["empty", "same_path_occupied", "malformed_previous_binding"])
def test_explicit_rebinding_discards_authority_for_previous_folder(tmp_path, replace_mode):
    from dataclasses import replace

    with fixture["prepared"](tmp_path) as (client, sessions, _, public):
        local = Path(fixture["create"](client)["official_project_folder_path"])
        (local / "managed.docx").write_bytes(b"original")
        prefix = "/api/projects/P1/public-folder-workflow"
        initial = client.post(prefix + "/sync/preview").json()
        response = client.post(prefix + "/sync/execute", json={"preview_hash": initial["preview_hash"],
                               "confirmed": True, "confirm_directory_creation": True})
        assert response.status_code == 200, response.text
        folder = Path(initial["public_open_path"])
        if replace_mode == "malformed_previous_binding":
            with sessions() as session:
                repo = deps.PublicFolderWorkflowRepository(session)
                repo.save_state(replace(repo.get_state("P1"), binding_json="{invalid"))
                session.commit()
        folder.rename(folder.with_name("previous public folder"))
        if replace_mode == "same_path_occupied":
            folder.mkdir()
            (folder / "managed.docx").write_bytes(b"original")
        (local / "managed.docx").write_bytes(b"new local")
        choice = client.get(prefix + "/binding/preview").json()
        assert choice["has_previous_binding"] is True
        selected = "create" if choice["can_create"] else choice["candidates"][0]["candidate_id"]
        confirmed = client.post(prefix + "/binding/confirm", json={"expected_context": choice["expected_context"], "candidate_id": selected})
        assert confirmed.status_code == 200, confirmed.text
        sync = client.post(prefix + "/sync/preview").json()
        managed, = (item for item in sync["items"] if item["relative_path"] == "managed.docx")
        assert managed["action"] == ("conflict" if replace_mode == "same_path_occupied" else "add")
        with sessions() as session:
            assert deps.PublicFolderWorkflowRepository(session).get_file("P1", Path("managed.docx")) is None
