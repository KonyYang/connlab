"""Portable Tested history must stay bound to each exact Matrix step."""
import json
from pathlib import Path
import shutil
from uuid import uuid4

import pytest

from backend.infrastructure.project_library.files import PORTABLE_FILE, fingerprint
from backend.infrastructure.storage.models import ProjectPublicFolderWorkflowStateModel
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixStepTextOverrideModel,
)
from backend.infrastructure.storage.models_report_authoring import StepExecutionRevisionModel
from tests.fixtures.project_library.full_graph import AT, MATRIX_ID, PROJECT_ID, seed_full_graph
from tests.integration.test_project_library_portability import app_at, confirm
from tests.integration.test_worksheet_tested import GROUP, ROW, TESTED, command, group_command, states


FAMILY = "step_execution_revisions"
LIBRARY = "/api/project-library"


def _historical_revision():
    step = dict(group_id="qa-history-" + GROUP, row_id="qa-history-" + ROW, step_token="1")
    request = command(0, matrix_id="qa-matrix-history", **step)
    payload = dict(command=request, actor=None, saved_at=AT,
                   changes=[dict(before="unknown", after="tested", **step)])
    return StepExecutionRevisionModel(project_id=PROJECT_ID, matrix_id=request["matrix_id"], revision=1,
                                      request_id=request["request_id"], payload_json=json.dumps(payload))


def _prepare(client, member):
    endpoint = f"{LIBRARY}/members/{member}"
    info = client.get(endpoint + "/portable").json()
    response = client.post(endpoint + "/prepare", json={"fingerprint": info["fingerprint"]})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "current"
    assert response.json()["record_counts"][FAMILY] == 3


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    with seed_full_graph(tmp_path_factory.mktemp("tested-source")) as graph:
        lab = graph["lab"]
        with lab["factory"]() as session:
            # Model an active, local project before submission. The full graph defaults to submitted.
            workflow = session.get(ProjectPublicFolderWorkflowStateModel, PROJECT_ID)
            workflow.auto_sync_enabled = False
            workflow.submitted_at = workflow.submit_operation_id = None
            session.get(ConfirmedMatrixCellModel, "cmc-cmv-1-1").cell_value = "1,10 (a),10 (b)"
            for suffix in ("(a)", "(b)"):
                session.add(ConfirmedMatrixStepTextOverrideModel(
                    confirmed_matrix_id=MATRIX_ID, confirmed_group_id=GROUP, confirmed_row_id=ROW,
                    step_sequence=10, step_suffix_note=suffix, description="Examination " + suffix))
            session.add(_historical_revision())
            session.commit()
        client = lab["client"]
        endpoint = f"/api/projects/{PROJECT_ID}/group-completion"
        key = client.get(endpoint).json()["groups"][0]["group_key"]
        note = {"confirmed_matrix_id": MATRIX_ID, "completed": True, "description": "Keep this handover"}
        marked = client.put(endpoint + "/" + key, json=note)
        assert marked.status_code == 200, marked.text
        assert marked.json()["groups"][0]["historical"]
        for request in (group_command(client, 0), command(1, "clear", "10(a)")):
            result = client.post(TESTED, json=request)
            assert result.status_code == 200, result.text
        assert states(result.json()) == {"1": "tested", "10(a)": "not_tested", "10(b)": "tested"}
        folder = str(graph["project_root"])
        plan = client.post(LIBRARY + "/intake-plan", json={"sources": [folder]}).json()
        batch = client.post(LIBRARY + "/batches", json={
            "plan_id": plan["plan_id"], "fingerprint": plan["fingerprint"], "selected": [folder]}).json()
        _prepare(client, batch["items"][0]["member_id"])
        return graph["project_root"]


def _write_packet(folder, body):
    fields = ("project_id", "ltr_number", "title", "rows", "files", "assets", "operation_history")
    body["source_signature"] = fingerprint({key: body[key] for key in fields})
    packet = {"body": body, "checksum": fingerprint(body)}
    (folder / PORTABLE_FILE).write_text(json.dumps(packet), encoding="utf-8")


def test_restore_and_reexport_preserve_step_history_and_detect_legacy_conflict(source, tmp_path):
    client, _, engine = app_at(tmp_path / "target")
    try:
        review = client.post(LIBRARY + "/restore-plan", json={"folder": str(source)}).json()
        assert review["status"] == "ready", review
        member = confirm(client, LIBRARY + "/restore", review)["member"]
        assert member["snapshot_status"] == "current"
        _prepare(client, member["member_id"])
        restored = Path(member["folder_path"])
        exported = json.loads((restored / PORTABLE_FILE).read_text(encoding="utf-8"))["body"]
        original = json.loads((source / PORTABLE_FILE).read_text(encoding="utf-8"))["body"]
        assert exported["rows"][FAMILY] == original["rows"][FAMILY]
        group = next(r for r in exported["rows"][FAMILY] if r["matrix_id"] == MATRIX_ID and r["revision"] == 1)
        assert len(json.loads(group["payload_json"])["command"]["scope"]) == 64

        from sqlalchemy.orm import Session
        from backend.api.dependencies import _group_completion

        with Session(engine) as session:
            service = _group_completion(session)
            progress = service.read(PROJECT_ID)
            group = progress["groups"][0]
            assert group["description"] == "Keep this handover" and group["completed_at"]
            assert group["status"] == "check_completion" and not group["completed"]
            assert group["summary"]["tested"] == 2 and group["summary"]["not_tested"] == 1
            registry = service.read_many([PROJECT_ID])[PROJECT_ID]
            assert registry["completed_count"] == progress["completed_count"] == 0

        # An old packet remains readable but cannot silently erase newer progress.
        exported["rows"].pop(FAMILY)
        _write_packet(restored, exported)
        status = client.get(f"{LIBRARY}/members/{member['member_id']}/portable").json()
        assert status["status"] == "stale"
        conflict = client.post(LIBRARY + "/restore-plan", json={"folder": str(restored)}).json()
        assert conflict["status"] == "conflict", conflict
        assert any("Step execution" in item for item in conflict["differences"]), conflict
    finally:
        client.close()
        engine.dispose()


@pytest.mark.parametrize("damage", ["lost_suffix", "other_matrix", "other_row", "broken_chain",
                                     "gap", "wrong_receipt", "missing_scope"])
def test_restore_review_rejects_inconsistent_step_history_before_copy(source, tmp_path, damage):
    copy = shutil.copytree(source, tmp_path / "incoming")
    body = json.loads((copy / PORTABLE_FILE).read_text(encoding="utf-8"))["body"]
    revision = 1 if damage == "missing_scope" else 2
    record = next(row for row in body["rows"][FAMILY] if row["matrix_id"] == MATRIX_ID and row["revision"] == revision)
    event = json.loads(record["payload_json"])
    if damage == "lost_suffix":
        event["command"]["step_token"] = event["changes"][0]["step_token"] = "10"
    elif damage == "other_matrix":
        event["command"]["matrix_id"] = "qa-matrix-history"
    elif damage == "other_row":
        event["command"]["row_id"] = event["changes"][0]["row_id"] = "qa-history-" + ROW
    elif damage == "broken_chain":
        event["changes"][0]["before"] = "not_tested"
    elif damage == "gap":
        record["revision"] = 3
    elif damage == "wrong_receipt":
        record["request_id"] = str(uuid4())
    elif damage == "missing_scope":
        event["command"].pop("scope")
    record["payload_json"] = json.dumps(event)
    _write_packet(copy, body)
    client, settings, engine = app_at(tmp_path / "target")
    try:
        review = client.post(LIBRARY + "/restore-plan", json={"folder": str(copy)}).json()
        assert review["status"] == "unavailable", review
        assert "step execution" in " ".join(review["blockers"]).lower(), review
        assert not list(settings.projects_dir.iterdir())
    finally:
        client.close()
        engine.dispose()
