"""Review the exact working snapshot without writing a draft, adopting results or opening Word."""
from copy import deepcopy
from dataclasses import replace

import pytest
from sqlalchemy import select

from backend.api.main import app
from backend.domain.enums import ProjectMatrixDraftStatus, ProjectOutputKind, ProjectOutputSource, ProjectOutputStatus
from backend.domain.matrix_contact_measurement_models import MatrixStepContactPlan, contact_plan_to_json
from backend.domain.models import ProjectOutputRecord
from backend.domain.report_authoring import ReportAuthoringState, ReportMapping
from backend.infrastructure.storage.models_project_matrix_draft import (
    ProjectMatrixDraftRecordModel, ProjectMatrixDraftStepQuantityModel,
)
from backend.infrastructure.storage.repositories import ConfirmedMatrixAuthorityRepository
from backend.infrastructure.storage.repositories.project_output_record import ProjectOutputRecordRepository
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from backend.infrastructure.storage.repositories.result_dataset import ResultDatasetRepository
from tests.integration.test_matrix_editor_session_api import (
    _client, _fill_matrix_dates, _legacy_first_confirmation, _matrix_editor_payload, _seed_project, _seed_source_import, _valid_matrix_dates,
)
from tests.unit.test_result_dataset_repository import _dataset

BASE = "/api/projects/P1/matrix-editor/session"


def _request(seed):
    return {
        **deepcopy(seed["editor_draft"]), **_valid_matrix_dates(),
        "source_import_id": seed["active_source_import_id"],
        "source_snapshot_id": seed["active_source_snapshot_id"],
        "expected_active_confirmed_matrix_id": seed["active_confirmed_matrix_id"],
        "expected_active_confirmed_revision": seed["active_confirmed_revision"],
    }


@pytest.fixture
def project(tmp_path):
    client, engine, factory = _client(tmp_path)
    try:
        _seed_project("P1", tmp_path)
        source_id = _seed_source_import("P1", tmp_path)
        draft = client.post("/api/projects/P1/matrix-drafts", json={
            "source_import_id": source_id, "selected_group_keys": ["g1", "g2"],
        }).json()["record"]["project_matrix_draft_id"]
        _fill_matrix_dates(client, draft)
        assert client.post(f"/api/projects/P1/matrix-drafts/{draft}/confirm",
                           json={"confirmed_by": "QA"}).status_code == 201
        _legacy_first_confirmation(factory)
        with factory() as session:
            active = ConfirmedMatrixAuthorityRepository(session).get_active_by_project("P1")
        yield client, factory, active
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _review(client, request):
    response = client.post(BASE + "/impact", json=request)
    assert response.status_code == 200, response.text
    return response.json()


def _record_evidence(factory, active):
    version = active.version
    target = dict(group_id=active.groups[0].confirmed_group_id, row_id=active.rows[0].confirmed_row_id,
                  step_token="1", test_item="Visual Examination", group_label="1")
    result = dict(target=target, matrix_id=version.confirmed_matrix_id, kind="mechanical_qualitative",
                  data={}, outcome="fail", result_id="r1")
    report = ReportAuthoringState("P1", results=(
        result, dict(result, matrix_id="previous", result_id="old", outcome="pass"),
        dict(result, target=dict(target, row_id="different"), result_id="other", outcome="pass"),
    ), outputs=({"operation": "result_update", "evidence": {"result_id": "r1"}},),
        mappings=(ReportMapping("m", "s", "photo", "Samples", "photo 1", matrix_id=version.confirmed_matrix_id,
                                group_id=target["group_id"], row_id=target["row_id"], step_token="1"),))
    record = ProjectOutputRecord(
        "tr1", "P1", ProjectOutputKind.TEST_RECORD_FORM, ProjectOutputStatus.CURRENT,
        ProjectOutputSource.SYSTEM_GENERATED, version.confirmed_at, version.confirmed_at,
        output_path="DO-NOT-READ.docx",
        source_context_signature=f"test-record:v2|matrix:{version.confirmed_matrix_id}@{version.confirmed_revision}|hash",
    )
    with factory() as session:
        ReportAuthoringRepository(session).save(report, 0)
        ProjectOutputRecordRepository(session).create(record)
        session.commit()


def test_change_analysis_links_only_exact_prior_evidence_and_preserves_explicit_blank(project):
    client, factory, active = project
    _record_evidence(factory, active)
    assert client.post("/api/projects/P1/matrix-revisions").status_code == 201
    seed = client.get(BASE).json()
    payload = _request(seed)
    assert _review(client, payload)["changes"] == []
    row = payload["rows"][0]
    group = payload["groups"][0]
    assert row["draft_row_id"] != active.rows[0].draft_row_id
    row.update(method="EIA-364-18", condition="20x", requirement="No cracks")
    group.update(sample_quantity_expression="6+6")
    payload["step_text_overrides"] = [dict(draft_group_id=group["draft_group_id"],
        draft_row_id=row["draft_row_id"], step_sequence=1, description="Inspect both sides", requirement="")]
    preview = _review(client, payload)
    assert preview["active_confirmed_matrix_id"] == active.version.confirmed_matrix_id
    assert preview["before_steps"] == preview["after_steps"] == 1
    change, = preview["changes"]
    fields = {f["kind"]: f for f in change["fields"]}
    assert {"Condition", "Method", "Samples", "Description", "Requirement"} <= fields.keys()
    assert fields["Samples"]["after"] == "6+6"
    assert "blank" in fields["Requirement"]["after"].lower()
    assert "No cracks" in str(fields)
    links = " ".join(change["links"]).lower()
    assert "photo" in links and "fail" in links and "word" in links and "pass" not in links
    assert "Test Record" in str(preview["inventory"]) and "DO-NOT-READ" not in str(preview)
    reopened = client.get(BASE).json()
    for snapshot in (seed, reopened):
        snapshot["source_preview_payload"].pop("generated_at", None)
    assert reopened == seed
    with factory() as session:
        assert ReportAuthoringRepository(session).get("P1").revision == 1
        assert ConfirmedMatrixAuthorityRepository(session).get_active_by_project("P1") == active


def test_reorder_is_not_replacement_and_new_rows_do_not_inherit_old_links(project):
    client, factory, active = project
    _record_evidence(factory, active)
    payload = _request(client.get(BASE).json())
    payload["cells"][0]["cell_value"] = "2(b)"
    change, = _review(client, payload)["changes"]
    sequence = next(f for f in change["fields"] if f["kind"] == "Sequence")
    assert sequence["before"] == "1" and sequence["after"] == "2(b)"
    payload["cells"][0].update(cell_value="1", draft_row_id="new")
    payload["rows"][0].update(draft_row_id="new", source_row_snapshot_id=None)
    changes = _review(client, payload)["changes"]
    by_kind = {c["fields"][0]["kind"]: c for c in changes}
    assert by_kind["Added"]["links"] == []
    assert "fail" in str(by_kind["Removed"]["links"]).lower()


def test_stale_review_rejected_even_on_same_source_without_changing_legacy_confirm(project):
    client, _, active = project
    payload = _request(client.get(BASE).json())
    reviewed = dict(payload, reviewed_matrix_id="previous", confirmed_by="QA")
    response = client.post(BASE + "/confirm", json=reviewed)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "active_matrix_changed"
    for field, value in [("expected_active_confirmed_revision", 44), ("expected_active_confirmed_matrix_id", "other")]:
        stale = dict(payload, **{field: value})
        assert client.post(BASE + "/impact", json=stale).status_code == 409
        assert client.post(BASE + "/confirm", json=dict(stale, confirmed_by="QA",
                           reviewed_matrix_id=active.version.confirmed_matrix_id)).status_code == 409
        assert client.post(BASE + "/confirm", json=dict(stale, confirmed_by="QA")).json()["publish_status"] == "no_change"


def test_reviewed_revision_confirm_preserves_history_and_requires_new_review_after_publish(project):
    client, factory, active = project
    payload = _request(client.get(BASE).json())
    payload["rows"][0]["method"] = "Revised method"
    before = _review(client, payload)
    unsaved = dict(payload, confirmed_by="QA", reviewed_matrix_id=before["active_confirmed_matrix_id"],
                   reviewed_signature=before["review_signature"])
    conflict = client.post(BASE + "/confirm", json=unsaved)
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "matrix_editor_draft_conflict"
    saved = client.put(BASE + "/draft", json=payload).json()
    confirm = dict(payload, confirmed_by="QA", reviewed_matrix_id=before["active_confirmed_matrix_id"],
                   reviewed_signature=before["review_signature"],
                   expected_editor_draft_id=saved["editor_draft_id"],
                   expected_saved_payload_signature=saved["saved_payload_signature"])
    response = client.post(BASE + "/confirm", json=confirm)
    assert response.status_code == 200 and response.json()["publish_status"] == "published", response.text
    assert client.post(BASE + "/confirm", json=confirm).status_code == 409
    with factory() as session:
        versions = ConfirmedMatrixAuthorityRepository(session).list_by_project("P1")
        assert len(versions) == 2
        previous = next(v for v in versions if v.version.confirmed_matrix_id == active.version.confirmed_matrix_id)
        assert previous.rows == active.rows and previous.cells == active.cells


def test_only_latest_current_llcr_links_to_changed_step_and_appendix(project):
    client, factory, active = project
    group, row = active.groups[0], active.rows[0]
    dataset = _dataset("dataset-A", 1)
    sample = replace(dataset.payload.entries[0], confirmed_row_id=row.confirmed_row_id,
                     confirmed_group_id=group.confirmed_group_id, matrix_step_sequence=1, matrix_step_token="1")
    dataset = replace(dataset, confirmed_matrix_id=active.version.confirmed_matrix_id,
                      confirmed_matrix_revision=active.version.confirmed_revision,
                      payload=replace(dataset.payload, entries=(sample,)))
    with factory() as session:
        ResultDatasetRepository(session).create_dataset(dataset)
        session.commit()
    payload = _request(client.get(BASE).json())
    payload["rows"][0]["condition"] = "Changed"
    preview = _review(client, payload)
    assert "Appendix A" in str(preview["changes"][0]["links"])
    assert "LLCR" in str(preview["inventory"])
    with factory() as session:
        ResultDatasetRepository(session).create_dataset(replace(dataset, dataset_id="dataset-B", revision=2,
                                                                confirmed_matrix_id="another"))
        session.commit()
    new_preview = _review(client, payload)
    assert "Appendix A" not in str(new_preview["changes"][0]["links"])
    assert "another Matrix" in str(new_preview["inventory"])


def test_no_step_changes_does_not_hide_schedule_or_group_changes(project):
    client, _, _ = project
    payload = _request(client.get(BASE).json())
    payload["estimated_completion_date"] = "2026-09-13"
    payload["groups"][1]["sample_quantity_expression"] = "15+15"
    payload["point_profile"] = {"categories": [{"prefix": "P", "point_expression": "1-3"}]}
    changes = _review(client, payload)["changes"]
    assert "2026-09-13" in str(changes)
    assert "15+15" in str(changes)
    assert "1-3" in str(changes)


def test_review_uses_confirmed_group_normalization_and_effective_measurement_intent(project):
    client, _, _ = project
    payload = _request(client.get(BASE).json())
    payload["groups"][0]["group_label"] = "Group 1"
    payload["groups"][0]["group_order"] = 2
    payload["groups"][1]["group_order"] = 3
    payload["groups"].insert(0, dict(payload["groups"][0], group_key="unused", draft_group_id="unused",
                                     is_selected=False, group_order=1))
    assert _review(client, payload)["changes"] == []
    payload["rows"][0].update(test_item="LLCR", requirement="Initial ≤ 0.20 mΩ; After ≤ 0.35 mΩ")
    payload["cells"][0]["cell_value"] = "1, 2"
    changed, added = _review(client, payload)["changes"]
    assert any(item["kind"] == "Quantity" and item["after"] == "Absolute R" for item in changed["fields"])
    assert added["fields"][0]["kind"] == "Added"
    assert "After" in str(added) and "0.35" in str(added) and "ΔR" not in str(added)


def test_import_replacement_with_recycled_ids_does_not_link_new_steps(project):
    client, factory, active = project
    _record_evidence(factory, active)
    payload = _request(client.get(BASE).json())
    payload.update(source_import_id="import-2", source_snapshot_id="snapshot-2")
    payload["rows"][0].update(condition="New condition")
    result = _review(client, payload)
    changes = {change["fields"][0]["kind"]: change for change in result["changes"] if change["step"]}
    assert changes["Added"]["links"] == []
    assert "Word" in str(changes["Removed"]["links"])
    assert result["warnings"]


def test_saved_quantity_only_revision_still_requires_review(project):
    client, factory, _ = project
    assert client.post("/api/projects/P1/matrix-revisions").status_code == 201
    seed = client.get(BASE).json()
    _edit_points(factory, seed["editor_draft_id"], "9")
    payload = _request(seed)
    impact = _review(client, payload)
    assert "9" in str(impact["changes"])
    assert "Test points" in str(impact["changes"])
    assert impact["before_steps"] == impact["after_steps"] == 1
    _edit_points(factory, seed["editor_draft_id"], "8")
    stale = client.post(BASE + "/confirm", json=_confirm_request(payload, seed, impact))
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "matrix_review_changed"
    renewed = _review(client, payload)
    accepted = client.post(BASE + "/confirm", json=_confirm_request(payload, seed, renewed))
    assert accepted.status_code == 200 and accepted.json()["publish_status"] == "published"


def _edit_points(factory, draft_id, count):
    with factory.begin() as session:
        item = session.scalar(select(ProjectMatrixDraftStepQuantityModel).where(
            ProjectMatrixDraftStepQuantityModel.project_matrix_draft_id == draft_id
        ))
        item.test_points_per_sample = count


def _confirm_request(payload, saved, review):
    return dict(payload, confirmed_by="QA", reviewed_matrix_id=review["active_confirmed_matrix_id"],
                reviewed_signature=review["review_signature"],
                expected_editor_draft_id=saved["editor_draft_id"],
                expected_saved_payload_signature=saved["saved_payload_signature"])


def test_review_includes_saved_points_alongside_method_change(project):
    client, factory, _ = project
    assert client.post("/api/projects/P1/matrix-revisions").status_code == 201
    seed = client.get(BASE).json()
    _edit_points(factory, seed["editor_draft_id"], "9")
    payload = _request(seed)
    payload["rows"][0]["method"] = "Different method"
    saved = client.put(BASE + "/draft", json=payload).json()
    impact = _review(client, payload)
    fields = {f["kind"]: f["after"] for c in impact["changes"] for f in c["fields"]}
    assert fields["Method"] == "Different method"
    assert fields["Test points per sample"] == "9"
    response = client.post(BASE + "/confirm", json=_confirm_request(payload, saved, impact))
    assert response.status_code == 200 and response.json()["publish_status"] == "published"
    with factory() as session:
        new = ConfirmedMatrixAuthorityRepository(session).get_active_by_project("P1")
        assert new.step_quantities[0].test_points_per_sample == "9"


@pytest.mark.parametrize("edit", ["points", "method", "missing"])
def test_review_signature_prevents_confirming_a_different_saved_revision(project, edit):
    client, factory, active = project
    payload = _request(client.get(BASE).json())
    payload["rows"][0]["method"] = "Reviewed method"
    saved = client.put(BASE + "/draft", json=payload).json()
    review = _review(client, payload)
    if edit == "points":
        _edit_points(factory, saved["editor_draft_id"], "11")
    if edit == "method":
        payload["rows"][0]["method"] = "Unreviewed method"
        saved = client.put(BASE + "/draft", json=payload).json()
    request = _confirm_request(payload, saved, review)
    if edit == "missing":
        request.pop("reviewed_signature")
    response = client.post(BASE + "/confirm", json=request)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "matrix_review_changed"
    with factory() as session:
        assert ConfirmedMatrixAuthorityRepository(session).get_active_by_project("P1") == active
    reviewed_again = _review(client, payload)
    assert reviewed_again["review_signature"]
    if edit != "missing":
        assert review["review_signature"] != reviewed_again["review_signature"]
    assert client.post(BASE + "/confirm", json=_confirm_request(payload, saved, reviewed_again)).status_code == 200


def test_saved_contact_plan_and_schedule_use_same_authority_after_autosave_rekeys_rows(project):
    client, factory, _ = project
    payload = _request(client.get(BASE).json())
    payload["estimated_completion_date"] = "2026-09-13"
    saved = client.put(BASE + "/draft", json=payload).json()
    before = _review(client, payload)
    with factory.begin() as session:
        item = session.scalar(select(ProjectMatrixDraftStepQuantityModel).where(
            ProjectMatrixDraftStepQuantityModel.project_matrix_draft_id == saved["editor_draft_id"]
        ))
        assert item.draft_row_id != payload["rows"][0]["draft_row_id"]
        item.contact_plan_json = contact_plan_to_json(MatrixStepContactPlan(
            contact_kind="llcr", coverage_status="eligible", included=True, exclusion_reason=None,
            is_override=True, readings_per_sample="12", families=(),
        ))
    rejected = client.post(BASE + "/confirm", json=_confirm_request(payload, saved, before))
    assert rejected.status_code == 409 and rejected.json()["detail"]["code"] == "matrix_review_changed"
    current = _review(client, payload)
    fields = {f["kind"]: f["after"] for c in current["changes"] for f in c["fields"]}
    assert fields["Estimated completion date"] == "2026-09-13"
    assert fields["Readings per sample"] == "12"
    assert client.post(BASE + "/confirm", json=_confirm_request(payload, saved, current)).status_code == 200


def _replacement(client, tmp_path):
    source = _seed_source_import("P1", tmp_path, source_document_name="new.docx")
    created = client.post("/api/projects/P1/matrix-drafts", json={
        "source_import_id": source, "selected_group_keys": ["g1"],
    })
    assert created.status_code == 201
    seed = client.get(BASE).json()
    payload = dict(_request(seed), source_import_id=source, source_snapshot_id=seed["editor_source_snapshot_id"])
    payload["rows"][0]["method"] = "New source"
    return payload


@pytest.mark.parametrize("with_tokens", [True, False])
def test_source_replacement_cannot_overwrite_another_sessions_newer_method(project, tmp_path, with_tokens):
    client, factory, active = project
    payload = _replacement(client, tmp_path)
    if with_tokens:
        saved = client.put(BASE + "/draft", json=payload).json()
    else:
        saved = dict(editor_draft_id=None, saved_payload_signature=None)
    request = _confirm_request(payload, saved, _review(client, payload))
    other = deepcopy(payload)
    other["rows"][0]["method"] = "Newer edited method"
    newer = client.put(BASE + "/draft", json=other)
    assert newer.status_code == 200
    rejected = client.post(BASE + "/confirm", json=request)
    assert rejected.status_code == 409 and rejected.json()["detail"]["code"] == "matrix_review_changed"
    reopened = client.get(BASE).json()
    assert reopened["editor_draft"]["rows"][0]["method"] == "Newer edited method"
    assert reopened["saved_payload_signature"] == newer.json()["saved_payload_signature"]
    with factory() as session:
        assert ConfirmedMatrixAuthorityRepository(session).get_active_by_project("P1") == active


@pytest.mark.parametrize("changed", ["expected_editor_draft_id", "expected_saved_payload_signature", "status", "source"])
def test_source_replacement_requires_matching_draft_ownership_and_state(project, tmp_path, changed):
    client, factory, active = project
    payload = _replacement(client, tmp_path)
    saved = client.put(BASE + "/draft", json=payload).json()
    request = _confirm_request(payload, saved, _review(client, payload))
    if changed == "source":
        request["source_snapshot_id"] = "stale-snapshot"
    elif changed == "status":
        with factory.begin() as session:
            session.get(ProjectMatrixDraftRecordModel, saved["editor_draft_id"]).status = ProjectMatrixDraftStatus.SUPERSEDED
    else:
        request[changed] = "stale"
    response = client.post(BASE + "/confirm", json=request)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "matrix_review_changed"
    with factory() as session:
        assert ConfirmedMatrixAuthorityRepository(session).get_active_by_project("P1") == active


def test_source_replacement_allows_fresh_import_without_editor_save_tokens(project, tmp_path):
    client, _, _ = project
    payload = _replacement(client, tmp_path)
    saved = dict(editor_draft_id=None, saved_payload_signature=None)
    request = _confirm_request(payload, saved, _review(client, payload))
    accepted = client.post(BASE + "/confirm", json=request)
    assert accepted.status_code == 200 and accepted.json()["publish_status"] == "published", accepted.text
    assert client.get(BASE).json()["editor_draft"]["rows"][0]["method"] == "New source"


@pytest.mark.parametrize("with_tokens", [True, False])
def test_fresh_source_with_identical_matrix_still_uses_no_change(project, tmp_path, with_tokens):
    client, _, _ = project
    source = _seed_source_import("P1", tmp_path, source_document_name="identical.docx")
    created = client.post("/api/projects/P1/matrix-drafts", json={
        "source_import_id": source, "selected_group_keys": ["g1", "g2"],
    })
    assert created.status_code == 201
    seed = client.get(BASE).json()
    payload = dict(_request(seed), source_import_id=source, source_snapshot_id=seed["editor_source_snapshot_id"])
    legacy = client.post(BASE + "/confirm", json=dict(payload, confirmed_by="QA"))
    assert legacy.status_code == 200 and legacy.json()["publish_status"] == "no_change"
    saved = (client.put(BASE + "/draft", json=payload).json() if with_tokens
             else dict(editor_draft_id=None, saved_payload_signature=None))
    request = _confirm_request(payload, saved, _review(client, payload))
    accepted = client.post(BASE + "/confirm", json=request)
    assert accepted.status_code == 200 and accepted.json()["publish_status"] == "no_change", accepted.text


def test_replacing_source_rechecks_measurements_before_superseding_matrix(project, tmp_path):
    client, factory, active = project
    payload = _replacement(client, tmp_path)
    saved = client.put(BASE + "/draft", json=payload).json()
    reviewed = _review(client, payload)
    imported = client.get(BASE).json()["editor_draft"]
    with factory.begin() as session:
        session.add(ProjectMatrixDraftStepQuantityModel(
            draft_step_quantity_id="new-points", project_matrix_draft_id=saved["editor_draft_id"],
            draft_group_id=imported["groups"][0]["draft_group_id"], draft_row_id=imported["rows"][0]["draft_row_id"],
            step_sequence=1, raw_token="1", test_points_per_sample="8", source="manual",
            review_required=False, updated_at=active.version.confirmed_at,
        ))
    rejected = client.post(BASE + "/confirm", json=_confirm_request(payload, saved, reviewed))
    assert rejected.status_code == 409 and rejected.json()["detail"]["code"] == "matrix_review_changed"
    with factory() as session:
        assert ConfirmedMatrixAuthorityRepository(session).get_active_by_project("P1") == active
    renewed = _review(client, payload)
    assert "Test points per sample: 8" in str(renewed["changes"])
    assert client.post(BASE + "/confirm", json=_confirm_request(payload, saved, renewed)).status_code == 200


def test_llcr_delta_baseline_shares_preview_identity(project):
    client, _, _ = project
    payload = _request(client.get(BASE).json())
    payload["rows"][0].update(test_item="LLCR", requirement="Initial ≤ 0.20 mΩ; ΔR ≤ 0.35 mΩ")
    payload["cells"][0]["cell_value"] = "1, 2"
    projection = client.post(BASE + "/preview", json=payload)
    assert projection.status_code == 200, projection.text
    delta = projection.json()["steps"][1]
    assert delta["quantity"] == "ΔR" and delta["baseline"]
    assert delta["baseline"] in str(_review(client, payload)["changes"])


def test_malformed_historical_receipt_does_not_report_zero_or_block_review(project):
    client, factory, active = project
    target = dict(group_id=active.groups[0].confirmed_group_id, row_id=active.rows[0].confirmed_row_id,
                  step_token="1", test_item="Visual Examination", group_label="1")
    with factory.begin() as session:
        ReportAuthoringRepository(session).save(ReportAuthoringState(
            "P1", outputs=({"operation": "result_update", "evidence": {}},),
            results=(dict(result_id="retained", matrix_id=active.version.confirmed_matrix_id, target=target,
                          kind="mechanical_qualitative", outcome="fail", data={}),),
        ), 0)
    payload = _request(client.get(BASE).json())
    payload["rows"][0]["method"] = "Changed"
    result = _review(client, payload)
    assert "Changed" in str(result["changes"])
    assert "could not be verified" in str(result["warnings"])
    assert "1 stored results" in str(result["inventory"])
    assert "Word links unverified" in str(result["inventory"])
    assert "0 linked to Word" not in str(result["inventory"])
    links = str(result["changes"][0]["links"])
    assert "fail" in links and "Word" not in links


def test_first_edition_review_does_not_create_a_draft_and_unknown_project_is_rejected(tmp_path):
    client, engine, _ = _client(tmp_path)
    try:
        payload = dict(_matrix_editor_payload(), expected_active_confirmed_matrix_id=None,
                       expected_active_confirmed_revision=None, source_import_id=None, source_snapshot_id=None)
        assert client.post(BASE + "/impact", json=payload).status_code == 404
        _seed_project("P1", tmp_path)
        result = _review(client, payload)
        assert result["before_steps"] == 0 and result["after_steps"] == 1
        assert result["inventory"] == [] and result["changes"][0]["fields"][0]["kind"] == "Added"
        assert client.get(BASE).json()["editor_draft_id"] is None
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
