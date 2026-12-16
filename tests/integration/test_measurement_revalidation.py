"""Signed revisions must survive reopening only for facts the current reader can verify."""
from io import BytesIO
import json

import pytest
from openpyxl import load_workbook

from backend.application.report_authoring import measurement_sources, measurement_targets
from backend.domain import resistance_review
from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets
from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixStepTextOverrideModel
from backend.infrastructure.storage.models_report_authoring import (
    MeasurementReviewRevisionModel, MeasurementSourceRevisionModel,
)
from tests.integration.test_measurement_api import (
    BASE, MATRIX, PLAN, book, choice, command, electrical, lab, ok, prepare, review, upload,
)
from tests.integration.test_measurement_resistance import _bytes, _plan, readings, recovered


def _previous_reader(lab, profile):
    # Simulate the old app's immutable source metadata without changing the
    # original bytes, the stored readings or the signed review.
    with lab["factory"]() as db:
        for source in db.query(MeasurementSourceRevisionModel):
            source.metadata_json = json.dumps(dict(json.loads(source.metadata_json), profile=profile))
        db.commit()


def _signed_with_notes(client, lab, monkeypatch, body, note, *, ir=False):
    wb = load_workbook(BytesIO(body))
    wb.create_sheet("Notes")["B11"] = note
    content = _bytes(wb)
    read = measurement_sources.extract_measurements
    with monkeypatch.context() as old:
        old.setattr(measurement_sources, "extract_measurements",
                    lambda tables: read([s for s in tables if s.sheet_name != "Notes"]))
        _, sign = prepare(client, content)
        signed = ok(client.post(BASE + "/confirm", json=sign))
        assert signed["saved"] == 2
        upload(client, ("alias.xlsx", content))
    _previous_reader(lab, "worksheet.ir-dwv.v3" if ir else "worksheet.resistance.v1")
    return content, signed


def _check(client, expected):
    full = review(client)["rows"]
    summary = {r["step_token"]: r for r in recovered(client)["measurements"]}
    assert [r["status"] for r in full] == expected
    for row in full:
        light = summary[row["step_token"]]
        assert light["status"] == row["status"]
        assert light["confirmed_by"] == row["confirmed_by"]
        if row["status"] == "review":
            assert not row["confirmed_by"] and row["suggested"] == light["outcome"] == "pending"
    return full


@pytest.mark.parametrize(("phase", "delta", "expected"), [
    ("Final", False, ["confirmed", "review"]),
    ("Initial", False, ["review", "confirmed"]),
    ("Initial", True, ["review", "review"]),
])
def test_reopen_rechecks_old_notes_without_changing_history(electrical, lab, monkeypatch, phase, delta, expected):
    _plan(lab, delta=delta)
    note = "Group G1 Initial LLCR passed, Final LLCR 测试中止" if phase == "Final" else "Group G1 Initial LLCR failed"
    _, signed = _signed_with_notes(electrical, lab, monkeypatch, readings(delta=delta), note)
    rows = _check(electrical, expected)
    affected = rows[0 if phase == "Initial" else 1]
    assert any("original" in issue for issue in affected["issues"])
    assert electrical.get(BASE + "/blocks/" + affected["id"], params={"matrix_id": MATRIX}).status_code == 409
    assert not ok(electrical.post(BASE + "/confirm", json=command(signed, [], [affected["id"]])))["saved"]
    with lab["factory"]() as db:
        assert db.query(MeasurementSourceRevisionModel).count() == 2
        first = db.query(MeasurementReviewRevisionModel).filter_by(revision=1).one()
        assert all(row["status"] == "confirmed" for row in json.loads(first.payload_json)["rows"])
    assert [d["version"] for d in recovered(electrical)["rows"]] == [1, 1]


@pytest.mark.parametrize("ir", [False, True])
def test_reselect_alias_reindexes_once_and_retains_other_signed_blocks(electrical, lab, monkeypatch, ir):
    if not ir:
        _plan(lab)
    note = "Group G1 Step 1 IR test failed" if ir else "Group G1 Initial LLCR failed"
    content, signed = _signed_with_notes(electrical, lab, monkeypatch, book() if ir else readings(), note, ir=ir)
    _check(electrical, ["review", "confirmed"])
    for name in ("renamed.xlsx", "alias.xlsx", "test.xlsx"):
        latest = upload(electrical, (name, content))
        assert [s["current"] for s in latest["sources"]] == [False, True]
        assert any("Notes!B11" in issue for issue in latest["rows"][0]["issues"])
        assert latest["rows"][1]["confirmed_at"] == signed["rows"][1]["confirmed_at"]
    _check(electrical, ["review", "confirmed"])


def test_old_historical_bytes_cannot_restore_ignored_note_after_replacement(electrical, lab, monkeypatch):
    _plan(lab)
    content, _ = _signed_with_notes(electrical, lab, monkeypatch, readings(), "Group G1 Final LLCR failed")
    clean = readings()
    # Replace every active origin before restoring the original bytes.
    upload(electrical, ("test.xlsx", clean), ("alias.xlsx", clean))
    restored = upload(electrical, ("test.xlsx", content), ("alias.xlsx", content))
    assert any("Notes!B11" in issue for issue in restored["rows"][-1]["issues"])
    assert all(r["status"] != "confirmed" for r in restored["rows"] if r["step_token"] == "6")


def test_unchanged_old_signatures_need_verified_original_even_when_cached(electrical, lab, monkeypatch):
    _plan(lab)
    content = readings()
    _, sign = prepare(electrical, content)
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 2
    _previous_reader(lab, "worksheet.resistance.v1")
    read = measurement_sources.extract_measurements
    calls = []

    def counted(tables):
        calls.append(len(tables))
        return read(tables)

    with monkeypatch.context() as broken:
        def unreadable(*args):
            raise ValueError("Cannot open this protected workbook")
        broken.setattr(measurement_sources, "extract_measurements", unreadable)
        _check(electrical, ["review", "review"])
    monkeypatch.setattr(measurement_sources, "extract_measurements", counted)
    _check(electrical, ["confirmed", "confirmed"])
    assert len(calls) == 1
    with monkeypatch.context() as missing:
        def unavailable(*args):
            raise FileNotFoundError("Lost retained file")
        missing.setattr(ReportAuthoringAssets, "read", unavailable)
        _check(electrical, ["review", "review"])
    _check(electrical, ["confirmed", "confirmed"])
    assert len(calls) == 1
    current = upload(electrical, ("test.xlsx", content))
    assert [s["current"] for s in current["sources"]] == [False, True]
    _check(electrical, ["confirmed", "confirmed"])


def test_recovery_enforces_current_stage_on_a_signed_manual_assignment(electrical, lab, monkeypatch):
    _plan(lab)
    with lab["factory"]() as db:
        db.add(ConfirmedMatrixStepTextOverrideModel(
            confirmed_matrix_id=MATRIX, confirmed_group_id="cmg-cmv-1-1", confirmed_row_id="cmr-cmv-1-1",
            step_sequence=6, description="Final LLCR after Humidity"))
        db.commit()
    wb = load_workbook(BytesIO(readings()))
    wb["Summary"]["B4"] = wb["P"]["B11"] = "Final LLCR after Thermal Shock"
    with monkeypatch.context() as old:
        old.setattr(measurement_targets, "resistance_phase_issue", lambda *_: False)
        old.setattr(resistance_review, "resistance_phase_issue", lambda *_: False)
        initial = upload(electrical, ("test.xlsx", _bytes(wb)))
        target = next(t["id"] for t in initial["targets"] if t["step_token"] == "6")
        edits = [choice(initial["rows"][1], target_id=target, reason="Previous manual assignment", verify_scope=True)]
        preview = ok(electrical.post(BASE + "/preview", json=command(initial, edits)))
        sign = command(preview, edits, [r["id"] for r in preview["rows"]])
        assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 2
    _previous_reader(lab, "worksheet.resistance.v1")
    _check(electrical, ["confirmed", "review"])


@pytest.mark.parametrize(("note", "expected"), [
    ("", ["confirmed", "confirmed"]),
    ("No failure", ["confirmed", "confirmed"]),
    ("Group G1 Initial LLCR passed, Final LLCR test aborted", ["confirmed", "review"]),
    ("说明：Group G1 Initial LLCR passed, Final LLCR failed", ["confirmed", "review"]),
])
def test_original_v1_shared_header_does_not_revoke_an_independent_signature(electrical, lab, monkeypatch,
                                                                           note, expected):
    _plan(lab)
    wb = load_workbook(BytesIO(readings()))
    wb["P"]["D7"], wb["P"]["F7"] = "Remarks", note
    content = _bytes(wb)
    read = measurement_sources.extract_measurements

    def previous(tables):
        # v1 copied the whole header into each block, even if the old
        # finding scanner missed an explicit verdict in that header.
        data = read(tables)
        for block in data["blocks"]:
            block["facts"]["P!D7"] = "Remarks"
            if note:
                block["facts"]["P!F7"] = note
            block["issues"] = []
        return data

    with monkeypatch.context() as old:
        old.setattr(measurement_sources, "extract_measurements", previous)
        _, sign = prepare(electrical, content)
        saved = ok(electrical.post(BASE + "/confirm", json=sign))
        assert saved["saved"] == 2
    _previous_reader(lab, "worksheet.resistance.v1")
    for action in ("reopen", "reselect", "change"):
        if action == "reselect":
            upload(electrical, ("readings.xlsx", content))
        if action == "change":
            changed = load_workbook(BytesIO(content))
            changed["P"]["D10"] = 0.078
            upload(electrical, ("readings.xlsx", _bytes(changed)))
            assert review(electrical)["rows"][0]["status"] != "confirmed"
            continue
        rows = _check(electrical, expected)
        assert rows[0]["confirmed_at"] == saved["rows"][0]["confirmed_at"]


def test_new_clean_revision_cannot_borrow_a_signature_from_an_old_missed_failure(electrical, lab, monkeypatch):
    _plan(lab)
    _signed_with_notes(electrical, lab, monkeypatch, readings(), "Group G1 Final LLCR failed")
    # Both stored blocks match the replacement only because the old reader
    # omitted the adverse finding. A fresh signature is required on step 6.
    clean = readings()
    upload(electrical, ("test.xlsx", clean), ("alias.xlsx", clean))
    with monkeypatch.context() as overview:
        def unexpected(*args):
            pytest.fail("Overview cannot open current or inherited originals")
        overview.setattr(ReportAuthoringAssets, "read", unexpected)
        result = ok(electrical.get(PLAN + "/drafts", params={"matrix_id": MATRIX, "overview": True}))
        assert len(result["blocked"]) == 2 and "measurements" not in result
    current = review(electrical)["rows"]
    assert current[0]["status"] == "confirmed"
    assert current[1]["status"] != "confirmed" and not current[1]["confirmed_by"]
    assert [r["status"] for r in recovered(electrical)["measurements"]] == ["confirmed", "review"]
