"""Preserve legacy records, including ambiguous duplicate step numbers with different footnotes."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from backend.api.dependencies import _group_completion, get_report_authoring_service
from backend.application.report_authoring.step_execution import progress
from backend.infrastructure.project_library.files import PORTABLE_FILE, fingerprint
from backend.infrastructure.storage.models import FileAssetModel, ProjectPublicFolderWorkflowStateModel
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixStepTextOverrideModel,
)
from backend.infrastructure.storage.models_report_authoring import StepExecutionRevisionModel
from backend.infrastructure.storage.repositories.fee_evaluation_pricing_draft_edit import (
    FeeEvaluationPricingDraftEditRepository,
)
from backend.infrastructure.storage.repositories.result_dataset import ResultDatasetRepository
from tests.fixtures.project_library.full_graph import AT, GROUP_ID, MATRIX_ID, PROJECT_ID, ROW_ID, seed_full_graph
from tests.integration.test_project_library_portability import app_at, confirm
from tests.integration.test_worksheet_drafts import DRAFTS, edit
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


def _prepare(client, member, expected_records=3):
    endpoint = f"{LIBRARY}/members/{member}"
    info = client.get(endpoint + "/portable").json()
    response = client.post(endpoint + "/prepare", json={"fingerprint": info["fingerprint"]})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "current"
    assert response.json()["record_counts"].get(FAMILY, 0) == expected_records


@pytest.fixture(scope="module")
def source(tmp_path_factory):
    with seed_full_graph(tmp_path_factory.mktemp("tested-source")) as graph:
        lab = graph["lab"]
        with lab["factory"]() as session:
            # Model an active, local project before submission. The full graph defaults to submitted.
            workflow = session.get(ProjectPublicFolderWorkflowStateModel, PROJECT_ID)
            workflow.auto_sync_enabled = False
            workflow.submitted_at = workflow.submit_operation_id = None
            # Old physical records must round-trip losslessly. Footnotes do not define new steps.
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
        result = client.post(DRAFTS, json=edit(step_token="10(b)", result="Housing cracked",
                                              comment="Fail", observation="样品 2 有裂纹"))
        assert result.status_code == 200, result.text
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


def _restore_and_prepare(client, folder, expected_records=3):
    review = client.post(LIBRARY + "/restore-plan", json={"folder": str(folder)}).json()
    assert review["status"] == "ready", review
    member = confirm(client, LIBRARY + "/restore", review)["member"]
    assert member["snapshot_status"] == "current"
    _prepare(client, member["member_id"], expected_records)
    return member


def _check_restored_project(engine, settings, *, historical):
    with Session(engine) as session:
        worksheet = get_report_authoring_service(session, settings).worksheet()
        current = states(progress(worksheet, PROJECT_ID, MATRIX_ID))
        assert current == ({"1": "unknown", "10(a)": "unknown", "10(b)": "unknown"} if historical else
                           {"1": "tested", "10(a)": "not_tested", "10(b)": "tested"})
        rows = worksheet.recover(PROJECT_ID, MATRIX_ID)["rows"]
        assert [(r["group_id"], r["row_id"], r["step_token"], r["result"], r["comment"], r["observation"])
                for r in rows] == [(GROUP, ROW, "10(b)", "Housing cracked", "Fail", "样品 2 有裂纹")]
        assert rows[0]["decision"] is None
        fees = FeeEvaluationPricingDraftEditRepository(session).get_latest_by_project(PROJECT_ID)
        charge, = fees.edited_values.rows
        assert (charge.confirmed_group_id, charge.confirmed_row_id, charge.step_token, charge.testing_fee) == (
            GROUP_ID, ROW_ID, "2", "25")
        dataset = ResultDatasetRepository(session).latest_dataset(PROJECT_ID)
        entry, = dataset.payload.entries
        assert (dataset.confirmed_matrix_id, entry.confirmed_group_id, entry.confirmed_row_id,
                entry.matrix_step_token) == (MATRIX_ID, GROUP_ID, ROW_ID, "2")
        reading, = entry.measurements
        assert (str(reading.raw_value), str(reading.value), reading.unit) == ("0.248", "0.198", "mΩ")
        workbook = Path(session.get(FileAssetModel, "qa-llcr-workbook").path)
        assert workbook.resolve().is_relative_to(settings.projects_dir.resolve())
        assert sha256(workbook.read_bytes()).hexdigest() == dataset.source.sha256
        note = workbook.parent.parent / "Photos" / "operator-note.txt"
        assert note.read_text(encoding="utf-8") == "Operator-created photo note survives copying.\n"
        service = _group_completion(session)
        completion = service.read(PROJECT_ID)
        group = completion["groups"][0]
        assert group["description"] == "Keep this handover" and group["completed_at"]
        if historical:
            assert group["historical"] and group["completed"]
            assert group["summary"]["tested"] == group["summary"]["not_tested"] == 0
        else:
            assert group["status"] == "check_completion" and not group["completed"]
            assert group["summary"]["tested"] == 2 and group["summary"]["not_tested"] == 1
        registry = service.read_many([PROJECT_ID])[PROJECT_ID]
        assert registry["completed_count"] == completion["completed_count"] == int(historical)


def test_legacy_group_only_packet_keeps_attestation_without_inventing_step_progress(source, tmp_path):
    incoming = shutil.copytree(source, tmp_path / "legacy")
    body = json.loads((incoming / PORTABLE_FILE).read_text(encoding="utf-8"))["body"]
    body["rows"].pop(FAMILY)
    _write_packet(incoming, body)
    original = (incoming / PORTABLE_FILE).read_bytes()
    client, settings, engine = app_at(tmp_path / "target")
    try:
        _restore_and_prepare(client, incoming, expected_records=0)
        _check_restored_project(engine, settings, historical=True)
        assert (incoming / PORTABLE_FILE).read_bytes() == original
    finally:
        client.close()
        engine.dispose()


def test_restore_and_reexport_preserve_step_history_and_detect_legacy_conflict(source, tmp_path):
    client, settings, engine = app_at(tmp_path / "target")
    try:
        member = _restore_and_prepare(client, source)
        restored = Path(member["folder_path"])
        exported = json.loads((restored / PORTABLE_FILE).read_text(encoding="utf-8"))["body"]
        original = json.loads((source / PORTABLE_FILE).read_text(encoding="utf-8"))["body"]
        assert exported["rows"][FAMILY] == original["rows"][FAMILY]
        group = next(r for r in exported["rows"][FAMILY] if r["matrix_id"] == MATRIX_ID and r["revision"] == 1)
        assert len(json.loads(group["payload_json"])["command"]["scope"]) == 64

        _check_restored_project(engine, settings, historical=False)
        second, other_settings, other_engine = app_at(tmp_path / "second")
        try:
            _restore_and_prepare(second, restored)
            _check_restored_project(other_engine, other_settings, historical=False)
        finally:
            second.close()
            other_engine.dispose()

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
