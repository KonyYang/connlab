"""Current editor steps must retain both identity and scope across independent libraries."""
from dataclasses import asdict, replace
from datetime import date
import json
from pathlib import Path
import shutil
from uuid import uuid4

from sqlalchemy.orm import Session

from backend.api.dependencies import get_confirmed_matrix_fee_draft_service, get_report_authoring_service, get_settings
from backend.api.main import app
from backend.api.routes_local_identity import get_profile_service
from backend.application.confirmed_fee_pricing_snapshot import edited_values_payload_from_confirmed_fee_snapshot
from backend.application.confirmed_matrix_fee_draft_service import BuildConfirmedMatrixFeeDraftCommand
from backend.application.fee_evaluation_pricing_draft_serialization import (
    edited_values_from_payload, edited_values_to_payload,
)
from backend.application.matrix_fee_rebase_promotion_values import (
    edited_values_from_fee_draft, summary_from_edited_values,
)
from backend.application.matrix_step_identity import current_step_keys, quantity_key
from backend.application.report_authoring.step_execution import progress
from backend.infrastructure.project_library.files import PORTABLE_FILE
from backend.infrastructure.storage.models import ProjectFolderRecordModel, ProjectModel
from backend.infrastructure.storage.models_matrix_source import SourceMatrixImportRecordModel
from backend.infrastructure.storage.repositories import ConfirmedMatrixAuthorityRepository
from backend.infrastructure.storage.repositories.confirmed_fee_authority import ConfirmedFeeAuthorityRepository
from backend.infrastructure.storage.repositories.fee_evaluation_pricing_draft_edit import (
    FeeEvaluationPricingDraftEditRepository,
)
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_current_matrix_steps import EDITOR, editor, ok, publish, reorder, snapshot, target
from tests.integration.test_project_library_portability import app_at
from tests.integration.test_project_library_step_execution import LIBRARY, _prepare, _restore_and_prepare, _write_packet
from tests.integration.test_report_authoring_api import BASE, upload
from tests.integration.test_report_sample_chapter import png
from tests.integration.test_worksheet_batch import BATCH
from tests.integration.test_worksheet_drafts import CONFIRM, DRAFTS, confirm, edit
from tests.integration.test_worksheet_tested import TESTED, command


def _export_project(client, factory, root, *, expected_records=1):
    settings = replace(app.dependency_overrides[get_settings](), library_root=root)
    app.dependency_overrides[get_settings] = lambda: settings
    settings.projects_dir.mkdir(parents=True, exist_ok=True)
    number = "DL-2026-05-032"
    source = root / f"{number} Connector"
    (source / ".connlab").mkdir(parents=True)
    manifest = {"project_id": "P1", "dl_number": number}
    (source / ".connlab/manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with factory() as db:
        db.get(ProjectModel, "P1").project_no = number
        db.add(ProjectFolderRecordModel(folder_id="local", project_id="P1",
                                        folder_path=str(source), created_on=date(2026, 5, 22)))
        db.commit()
    plan = ok(client.post(LIBRARY + "/intake-plan", json={"sources": [str(source)]}))
    batch = ok(client.post(LIBRARY + "/batches", json={
        "plan_id": plan["plan_id"], "fingerprint": plan["fingerprint"], "selected": [str(source)]}))
    assert batch["counts"]["added"] == 1, batch
    member, = ok(client.get(LIBRARY + "/members"))["items"]
    _prepare(client, member["member_id"], expected_records=expected_records)
    return Path(member["folder_path"])


def _bindings(matrix):
    return {step.step_sequence: (step.step_id, step.execution_scope_id) for step in matrix.step_quantities}


def _map_source(client, revision, role, name, data, step, note):
    state = ok(upload({"client": client}, role=role, revision=revision, name=name, content=data))
    result = ok(client.post(BASE + "/mappings", json={
        "expected_revision": state["revision"], "source_id": state["sources"][-1]["source_id"],
        "kind": role, "source_locator": name, "label": "Sample 2", "value": note,
        "status": "confirmed", "reason": "Operator note", "sample_ids": ["SN2"],
        **{k: step[k] for k in ("group_id", "row_id", "step_token")},
    }))
    return result["revision"]


def _seed_existing_work(client, factory, matrix):
    first, second, third = (target(matrix, n) for n in (1, 2, 3))
    # A manual editor fixture has no imported notes. Seed the cached preview as on a legacy project.
    source = ok(client.get(EDITOR))["source_preview_payload"]
    group, = source["groups"]
    group["steps"] = [dict(sequence=1, raw_token="1", test_item="Visual Examination",
                           source_note="Keep sample 2 separate.", source_note_origin="step")]
    with factory() as db:
        record = db.get(SourceMatrixImportRecordModel, matrix.version.source_import_id)
        record.source_preview_payload_json = json.dumps(source)
        db.commit()
    get_profile_service(app.dependency_overrides[get_settings]()).save("Engineer")
    ok(client.post(DRAFTS, json=edit(**first, result="Housing cracked", comment="Fail", observation="样品 2 有裂纹")))
    ok(client.post(TESTED, json=command(0, **first)))
    ok(client.post(CONFIRM, json=confirm(**second, outcome="not_applicable",
                                        result="N/A", comment="", observation="Excluded by customer scope")))
    ok(client.post(DRAFTS, json=edit(**third, result="20", comment="Pass")))
    ok(client.post(DRAFTS, json=edit(1, **third, result="", comment="", observation="复核传感器安装位置")))

    revision = _map_source(client, 0, "photo", "housing.png", png("blue"), first, "样品 2 外壳裂纹")
    _map_source(client, revision, "temperature", "rise.csv", b"Sample,Rise\nSN2,20\n", third, "20")
    _confirm_operator_fee(client, factory, first)


def _confirm_operator_fee(client, factory, first):
    def is_target(row):
        return (row['confirmed_group_id'], row['confirmed_row_id'], row['step_token']) == (
            first['group_id'], first['row_id'], first['step_token'])

    with factory() as db:
        fees = get_confirmed_matrix_fee_draft_service(db, app.dependency_overrides[get_settings]())
        draft = fees.build_draft(BuildConfirmedMatrixFeeDraftCommand(project_id="P1"))
        values = edited_values_to_payload(edited_values_from_fee_draft(draft))
    charge, = [r for r in values["rows"] if is_target(r)]
    charge.update(unit_price="5", units="5", base_fee="0", discount="0%", unit_type="per sample",
                  testing_fee="25", notes="Manual allowance")
    values["summary"]["lab_manpower_hourly_rate"] = "200"
    endpoint = "/api/projects/P1/confirmed-matrix/fee-evaluation/pricing-draft"
    saved = ok(client.put(endpoint, json=values))
    assert saved["status"] == "current_v2"
    saved_charge, = [r for r in saved["payload"]["rows"] if is_target(r)]
    assert (saved_charge["testing_fee"], saved_charge["notes"]) == ("25", "Manual allowance")
    summary = summary_from_edited_values(edited_values_from_payload(saved["payload"]))
    confirmation = ok(client.post("/api/projects/P1/confirmed-fee/versions", json={
        "confirmed_by": "Engineer", "expected_pricing_draft_edit_id": saved["saved_draft_edit_id"],
        "expected_generation": saved["saved_generation"], "expected_validation_token": saved["saved_validation_token"],
        "expected_payload_fingerprint": saved["saved_payload_fingerprint"], "summary": asdict(summary),
    }))
    assert confirmation["confirmed_fee"]["confirmed_by"] == "Engineer"


def _check_existing_work(db, settings, original_id):
    matrices = ConfirmedMatrixAuthorityRepository(db)
    original = matrices.get(original_id)
    current = matrices.get_active_by_project("P1")
    moved = current_step_keys(original, current)
    before = {q.step_sequence: quantity_key(q) for q in original.step_quantities}
    after = {q.step_sequence: quantity_key(q) for q in current.step_quantities}
    assert moved == {before[1]: after[2], before[2]: after[1], before[3]: after[3]}
    source = db.get(SourceMatrixImportRecordModel, original.version.source_import_id)
    note, = json.loads(source.source_preview_payload_json)["groups"][0]["steps"]
    assert note["source_note"] == "Keep sample 2 separate."
    assert moved[before[note["sequence"]]] == after[2]
    text, = current.step_text_overrides
    assert quantity_key(text) == after[2] and after[2][2] == "2(b)"
    assert text.description == "Inspect housing under the lamp."
    service = get_report_authoring_service(db, settings)
    worksheet = service.worksheet()
    recovered = worksheet.recover("P1", current.version.confirmed_matrix_id)
    linked, _ = worksheet.store.professional_exclusions("P1", current.version.confirmed_matrix_id)
    assert linked == {after[3]}
    assert recovered["blocked"] == [dict(zip(("group_id", "row_id", "step_token"), after[3]))]
    entries = recovered["rows"]
    rows = {(r["group_id"], r["row_id"], r["step_token"]): r for r in entries}
    assert len(rows) == len(entries) == 3
    failure, excluded, blank = (rows[after[n]] for n in (2, 1, 3))
    assert (failure["result"], failure["comment"], failure["observation"]) == (
        "Housing cracked", "Fail", "样品 2 有裂纹")
    assert (excluded["result"], excluded["observation"]) == ("N/A", "Excluded by customer scope")
    assert (blank["result"], blank["comment"], blank["observation"]) == ("", "", "复核传感器安装位置")
    assert blank["body_fields"] == {"result": "clear", "comment": "clear"}
    status = progress(worksheet, "P1", current.version.confirmed_matrix_id)
    assert [r["step_token"] for r in status["rows"] if r["effective_tested"]] == ["2(b)"]
    counts = status["group_counts"][after[1][0]]
    assert (counts["not_applicable"], counts["tested"], counts["applicable"]) == (1, 1, 2)

    state = ReportAuthoringRepository(db).get("P1")
    assert sorted(item.kind for item in state.mappings) == ["photo", "temperature"]
    for item in state.mappings:
        old = item.group_id, item.row_id, item.step_token
        index = {"photo": 1, "temperature": 3}[item.kind]
        assert item.matrix_id == original_id and old == before[index]
        assert moved[old] == after[2 if index == 1 else 3]
        assert item.sample_ids == ("SN2",) and item.value == ("样品 2 外壳裂纹" if index == 1 else "20")
        source, = [s for s in state.sources if s.source_id == item.source_id]
        assert service.assets.read("P1", source) == (png("blue") if index == 1 else b"Sample,Rise\nSN2,20\n")
    _check_operator_fee(db, original_id, moved, after[2])


def _check_operator_fee(db, original_id, moved, current_step):
    fees, = [f for f in ConfirmedFeeAuthorityRepository(db).list_by_project("P1") if f.confirmed_by == "Engineer"]
    reviewed = edited_values_payload_from_confirmed_fee_snapshot(fees.pricing_snapshot_json)
    charge, = [r for r in edited_values_from_payload(reviewed).rows if r.notes == "Manual allowance"]
    assert fees.confirmed_matrix_id == original_id
    assert moved[charge.confirmed_group_id, charge.confirmed_row_id, charge.step_token] == current_step
    assert (charge.testing_fee, charge.notes) == ("25", "Manual allowance")
    latest = FeeEvaluationPricingDraftEditRepository(db).get_latest_by_project("P1")
    adjusted, = [r for r in latest.edited_values.rows if r.notes == "Manual allowance"]
    assert (adjusted.confirmed_group_id, adjusted.confirmed_row_id, adjusted.step_token,
            adjusted.testing_fee) == (*current_step[:2], "2", "25")


def test_existing_work_survives_reorder_description_footnotes_and_two_restores(editor, tmp_path):
    client, factory = editor
    first = snapshot(factory)
    _seed_existing_work(client, factory, first)
    publish(client, reorder)

    def annotate(data):
        cell, = [c for c in data["cells"] if c["cell_value"] == "2"]
        cell["cell_value"] = "2(a)"
        data["step_text_overrides"] = [dict(draft_group_id=cell["draft_group_id"],
            draft_row_id=cell["draft_row_id"], step_sequence=2, step_suffix_note="(a)",
            description="Inspect housing.", requirement=None)]

    def revise(data):
        cell, = [c for c in data["cells"] if c["cell_value"] == "2(a)"]
        cell["cell_value"] = "2(b)"
        data["step_text_overrides"][0]["description"] = "Inspect housing under the lamp."

    publish(client, annotate)
    publish(client, revise)
    photo, = [item for item in ok(client.get(BASE))["mappings"] if item["kind"] == "photo"]
    active = target(snapshot(factory), 2)
    assert all(photo[k] == v for k, v in dict(active, step_token="2(b)").items())
    with factory() as db:
        _check_existing_work(db, app.dependency_overrides[get_settings](), first.version.confirmed_matrix_id)
    source = _export_project(client, factory, tmp_path)
    for name in ("second", "third"):
        restored, settings, engine = app_at(tmp_path / name)
        try:
            member = _restore_and_prepare(restored, source, expected_records=1)
            source = Path(member["folder_path"])
            with Session(engine) as db:
                _check_existing_work(db, settings, first.version.confirmed_matrix_id)
        finally:
            restored.close()
            engine.dispose()


def test_current_suggestion_and_manual_waiver_survive_reorder_and_two_restores(editor, tmp_path):
    client, factory = editor
    matrix = snapshot(factory)
    visual, temp = target(matrix, 1), target(matrix, 3)
    ok(client.post(TESTED, json=command(0, **visual, current_execution=True)))
    ok(client.post(DRAFTS, json=edit(**temp, current_execution=True, result="35", comment="Pass",
                                     comment_edited=True, customer_exemption="Fixture W-5")))
    ok(client.post(TESTED, json=command(1, **temp, current_execution=True)))
    publish(client, reorder)
    source = _export_project(client, factory, tmp_path, expected_records=2)
    for name in ("second", "third"):
        restored, settings, engine = app_at(tmp_path / name)
        try:
            member = _restore_and_prepare(restored, source, expected_records=2)
            source = Path(member["folder_path"])
            with Session(engine) as db:
                active = ConfirmedMatrixAuthorityRepository(db).get_active_by_project("P1")
                current = active.version.confirmed_matrix_id
                ws = get_report_authoring_service(db, settings).worksheet()
                rows = {row["step_token"]: row for row in ws.recover("P1", current)["rows"]}
                assert set(rows) == {"2", "3"}
                assert all(row["current_execution"] and row["decision"] is None for row in rows.values())
                assert rows["2"]["auto_comment"] and rows["2"]["result"] == "No detriment"
                assert rows["3"]["customer_exemption"] == "Fixture W-5" and not rows["3"].get("auto_comment")
                assert {row["step_token"] for row in progress(ws, "P1", current)["rows"]
                        if row["effective_tested"]} == {"2", "3"}
        finally:
            restored.close()
            engine.dispose()


def test_temperature_link_moves_with_step_only_while_its_execution_scope_survives(editor):
    client, factory = editor
    original = target(snapshot(factory), 3)
    data = b"Sample,Rise\nSN2,20\n"
    _map_source(client, 0, "temperature", "rise.csv", data, original, "20")

    def move_temperature(plan):
        for cell in plan["cells"]:
            cell["cell_value"] = {"1": "3", "2": "2", "3": "1"}[cell["cell_value"]]

    publish(client, move_temperature)
    matrix = snapshot(factory)
    temperature, visual = target(matrix, 1), target(matrix, 3)
    recovered = ok(client.get(DRAFTS, params={"matrix_id": temperature["matrix_id"]}))
    assert recovered["blocked"] == [{k: v for k, v in temperature.items() if k != "matrix_id"}]
    batch = ok(client.post(BATCH, json={
        "action": "suggest", "batch_id": str(uuid4()), "review_token": recovered["review_token"],
        "rows": [edit(**step, result="No detriment", observation="No detriment", observation_mode="result")
                 for step in (temperature, visual)],
    }))
    assert [r["step_token"] for r in batch["rows"]] == ["3"]
    skipped, = batch["skipped"]
    assert skipped["step_token"] == "1" and "professional evidence" in skipped["reason"]
    for amps in ("500 A", "450 A"):
        publish(client, lambda plan: plan["rows"][2].update(condition=amps))
        current = snapshot(factory).version.confirmed_matrix_id
        assert not ok(client.get(DRAFTS, params={"matrix_id": current}))["blocked"]
        with factory() as db:
            service = get_report_authoring_service(db, app.dependency_overrides[get_settings]())
            linked, _ = service.worksheet().store.professional_exclusions("P1", current)
            assert not linked
            state = ReportAuthoringRepository(db).get("P1")
            mapping, = state.mappings
            assert all(getattr(mapping, k) == v for k, v in original.items())
            assert service.assets.read("P1", state.sources[0]) == data


def _reconfirmed_project(editor, tmp_path):
    client, factory = editor
    first = snapshot(factory)
    origins = {step.step_sequence: step.confirmed_step_quantity_id for step in first.step_quantities}
    original = target(first, 1)
    ok(client.post(DRAFTS, json=edit(**original, result="Housing cracked", comment="Fail", observation="样品 2 有裂纹")))
    ok(client.post(TESTED, json=command(0, **original)))
    publish(client, lambda data: data["rows"][2].update(condition="500 A"))
    changed = snapshot(factory)
    scope, = [step.confirmed_step_quantity_id for step in changed.step_quantities if step.step_sequence == 3]
    assert scope != origins[3]
    publish(client, reorder)
    current = snapshot(factory)
    expected = {1: (origins[2], origins[2]), 2: (origins[1], origins[1]), 3: (origins[3], scope)}
    assert _bindings(current) == expected
    return _export_project(client, factory, tmp_path), expected, target(current, 2)


def test_reconfirmed_step_identity_and_scope_survive_two_restores(editor, tmp_path):
    source, expected, step = _reconfirmed_project(editor, tmp_path)
    for name in ("second", "third"):
        restored, settings, engine = app_at(tmp_path / name)
        try:
            member = _restore_and_prepare(restored, source, expected_records=1)
            source = Path(member["folder_path"])
            with Session(engine) as db:
                matrix = ConfirmedMatrixAuthorityRepository(db).get_active_by_project("P1")
                assert _bindings(matrix) == expected
                assert target(matrix, 2) == step
                worksheet = get_report_authoring_service(db, settings).worksheet()
                recovered = worksheet.recover("P1", matrix.version.confirmed_matrix_id)
                row, = recovered["rows"]
                assert recovered["matrix_id"] == step["matrix_id"]
                assert all(row[k] == step[k] for k in ("group_id", "row_id", "step_token"))
                assert (row["result"], row["comment"], row["observation"]) == ("Housing cracked", "Fail", "样品 2 有裂纹")
                current = progress(worksheet, "P1", step["matrix_id"])
                tested, = [r for r in current["rows"] if r["effective_tested"]]
                assert all(tested[k] == step[k] for k in ("group_id", "row_id", "step_token"))
        finally:
            restored.close()
            engine.dispose()


def test_restore_rejects_reassigned_step_or_expired_scope_before_copy(editor, tmp_path):
    source, expected, step = _reconfirmed_project(editor, tmp_path)
    incoming = shutil.copytree(source, tmp_path / "incoming")
    original = (incoming / PORTABLE_FILE).read_text(encoding="utf-8")
    client, settings, engine = app_at(tmp_path / "target")
    try:
        for damage, changes in {
            "swapped bindings": {"step_id": expected[1][0], "execution_scope_id": expected[1][1]},
            "unowned step": {"step_id": "other-project-step"},
            "duplicate binding": {"step_id": expected[1][0], "execution_scope_id": expected[1][1]},
            "non-origin as step": {"step_id": expected[3][1]},
            "another step's scope": {"execution_scope_id": expected[1][1]},
            "expired scope": {"execution_scope_id": expected[3][0]},
            "scope without step": {"step_id": None},
        }.items():
            body = json.loads(original)["body"]
            steps = {q["step_sequence"]: q for q in body["rows"]["confirmed_matrix_step_quantities"]
                     if q["confirmed_matrix_id"] == step["matrix_id"]}
            if damage == "swapped bindings":
                steps[1].update(step_id=expected[3][0], execution_scope_id=expected[3][1])
            steps[3].update(changes)
            _write_packet(incoming, body)
            review = ok(client.post(LIBRARY + "/restore-plan", json={"folder": str(incoming)}))
            assert review["status"] == "unavailable", (damage, review)
            assert "step binding" in " ".join(review["blockers"]).lower(), (damage, review)
            assert not list(settings.projects_dir.iterdir())
    finally:
        client.close()
        engine.dispose()


def test_restore_rejects_exchanged_occurrences_within_one_matrix_cell(editor, tmp_path):
    client, factory = editor

    def add_occurrence(data):
        cell, = [c for c in data["cells"] if c["cell_value"] == "1"]
        cell["cell_value"] = "1,4"

    publish(client, add_occurrence)
    publish(client, lambda data: data["rows"][2].update(condition="500 A"))
    current = snapshot(factory)
    source = _export_project(client, factory, tmp_path, expected_records=0)
    incoming = shutil.copytree(source, tmp_path / "incoming")
    body = json.loads((incoming / PORTABLE_FILE).read_text(encoding="utf-8"))["body"]
    steps = {q["step_sequence"]: q for q in body["rows"]["confirmed_matrix_step_quantities"]
             if q["confirmed_matrix_id"] == current.version.confirmed_matrix_id}
    for key in ("step_id", "execution_scope_id"):
        steps[1][key], steps[4][key] = steps[4][key], steps[1][key]
    _write_packet(incoming, body)
    restored, settings, engine = app_at(tmp_path / "target")
    try:
        review = ok(restored.post(LIBRARY + "/restore-plan", json={"folder": str(incoming)}))
        assert review["status"] == "unavailable", review
        assert "step binding" in " ".join(review["blockers"]).lower()
        assert not list(settings.projects_dir.iterdir())
    finally:
        restored.close()
        engine.dispose()
