"""Recheck changed professional evidence through the same API used by both worksheet entries."""
from io import BytesIO

import pytest
from openpyxl import load_workbook
from openpyxl.styles import Font

from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixGroupModel,
)
from tests.integration.test_measurement_api import (
    BASE, MATRIX, PLAN, book, choice, command, electrical, lab, ok, prepare, review, upload,
)


def revised(*, ir_note="", dwv_note="", field="", formatted=False, instructions=False):
    wb = load_workbook(BytesIO(book(note=dwv_note)))
    sheet = wb["Group G1"]
    sheet["A2"] = "Remarks: " + ir_note
    sheet.insert_rows(1, 4)
    sheet["A1"], sheet["B1"] = "Instrument", "Gage ID"
    sheet["A2"], sheet["B2"] = "Compliance Analyzer", "DG-Q-0624"
    sheet["A3"] = "Start Date: 2026/7/28"
    sheet["A4"], sheet["B4"] = "Finish Date:", "2026/7/28"
    if field:
        sheet[field] = {"B2": "DG-Q-0625", "A3": "Start Date: 2026/7/27", "B4": "2026/7/29"}[field]
    if instructions:
        wb.create_sheet("Instructions")["A1"] = "Copy this form for the next test."
    if formatted:
        sheet["B10"].font = Font(bold=True)
    data = BytesIO()
    wb.save(data)
    wb.close()
    return data.getvalue()


def summaries(client):
    data = ok(client.get(PLAN + "/drafts", params={"matrix_id": MATRIX}))
    return {r["step_token"]: r["status"] for r in data["measurements"]}


@pytest.mark.parametrize(("metric", "note"), [
    ("ir", "IR test failed"), ("ir", "IR测试不合格"), ("ir", "Sample #1 failed IR test"),
    ("dwv", "Test result: FAIL"), ("dwv", "DWV test failed"), ("dwv", "复测仍不合格"),
])
def test_failed_record_cannot_enter_batch_even_after_normal_declaration(electrical, metric, note):
    data = revised(**{metric + "_note": note})
    view, sign = prepare(electrical, data)
    signed = ok(electrical.post(BASE + "/confirm", json=sign))
    assert signed["saved"] == 1 and len(signed["skipped"]) == 1
    for table in [view, signed, review(electrical)]:
        blocked = next(r for r in table["rows"] if r["metric"] == metric)
        assert blocked["status"] == "review" and blocked["suggested"] == "pending"
        assert not blocked["can_declare"] and not blocked["confirmed_by"]
    assert summaries(electrical) == ({"1": "review", "2": "confirmed"} if metric == "ir"
                                    else {"1": "confirmed", "2": "review"})


@pytest.mark.parametrize("change", [
    {"field": "A3"}, {"field": "B4"}, {"field": "B2"},
    {"ir_note": "Ambient change investigated"}, {"ir_note": "Retest"}, {"ir_note": "IR test failed"},
])
def test_new_evidence_cannot_inherit_old_decision_in_either_view(electrical, change):
    _, sign = prepare(electrical, revised())
    signed = ok(electrical.post(BASE + "/confirm", json=sign))
    assert signed["saved"] == 2
    new = upload(electrical, ("test.xlsx", revised(**change)))
    for table in (new, review(electrical)):
        ir, dwv = table["rows"]
        assert ir["status"] == "review" and not ir["confirmed_by"]
        assert dwv["status"] == "confirmed" and dwv["confirmed_at"] == signed["rows"][1]["confirmed_at"]
    assert summaries(electrical) == {"1": "review", "2": "confirmed"}


@pytest.mark.parametrize("instructions", [False, True])
def test_style_and_rename_keep_both_decisions_without_new_drafts(electrical, instructions):
    _, sign = prepare(electrical, revised(ir_note="No failure observed", instructions=instructions))
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 2
    data = revised(ir_note="No failure observed", formatted=True, instructions=instructions)
    for name in ("test.xlsx", "renamed.xlsx"):
        view = upload(electrical, (name, data))
        assert all(r["status"] == "confirmed" for r in view["rows"])
        assert summaries(electrical) == {"1": "confirmed", "2": "confirmed"}
    assert [r["version"] for r in ok(electrical.get(PLAN + "/drafts", params={"matrix_id": MATRIX}))["rows"]] == [1, 1]


@pytest.mark.parametrize("note", ["Retest", "Retest: No failure observed"])
def test_retest_requires_separate_explanation_and_action(electrical, note):
    view, sign = prepare(electrical, revised(ir_note=note))
    assert view["rows"][0]["status"] == "review"
    edits = [choice(r, verify_scope=True, observation="no_breakdown" if r["metric"] == "dwv" else "",
                    reason="Replacement run documented" if r["metric"] == "ir" else "") for r in view["rows"]]
    updated = ok(electrical.post(BASE + "/preview", json=command(view, edits)))
    group = ok(electrical.post(BASE + "/confirm", json=command(updated, edits, sign["selected"])))
    assert group["saved"] == 1 and group["rows"][1]["status"] == "confirmed"
    assert len(group["skipped"]) == 1 and "separately" in group["skipped"][0]
    # The skipped suggestion was never saved. The engineer must see the individual
    # preview, including the reason, before signing a retest in its own command.
    retry = ok(electrical.post(BASE + "/preview", json=command(group, edits[:1])))
    alone = ok(electrical.post(BASE + "/confirm", json=command(retry, edits[:1], sign["selected"][:1])))
    assert alone["saved"] == 1 and alone["rows"][0]["status"] == "confirmed"
    assert summaries(electrical) == {"1": "confirmed", "2": "confirmed"}


def test_limit_warning_cannot_be_hidden_by_missing_observation(electrical):
    table, _ = prepare(electrical, book(leakage=1200), observe=False)
    dwv = table["rows"][1]
    assert dwv["needs_observation"] and dwv["status"] == "review"
    assert "1.2 mA" in dwv["limit_warning"] and "≤ 1 mA" in dwv["limit_warning"]


def test_scope_saved_for_matching_stages_not_inferred_from_observations(electrical, lab):
    with lab["factory"]() as db:
        db.get(ConfirmedMatrixGroupModel, "cmg-cmv-1-1").sample_quantity_expression = "3+2"
        db.get(ConfirmedMatrixCellModel, "cmc-cmv-1-1").cell_value = "1,3,5"
        db.commit()
    wb = load_workbook(BytesIO(book()))
    del wb["Group G2"]
    for i, sample in enumerate(("#5", "#5", "#6")):
        sheet = wb.active if not i else wb.create_sheet(f"Group G1 phase {i}")
        sheet["A1"] = f"Item/Process: Group G1 IR-Step {2*i+1}"
        sheet["A3"] = "IR: 500 VDC 120s"
        for j, values in enumerate([("UNITS", "GΩ", "GΩ"), ("SAMPLE ID", "#4", sample), ("A&B", 1, 2)], 4):
            for k, val in enumerate(values, 1):
                sheet.cell(j, k, val)
    buf = BytesIO()
    wb.save(buf)
    wb.close()
    table = upload(electrical, ("Readings.xlsx", buf.getvalue()))
    a, b, c = table["rows"]
    assert a["scope_key"] and a["scope_key"] == b["scope_key"] != c["scope_key"]
    assert a["sample_ids"] == ["#4", "#5"] and a["allocations"] == [3, 2]
    edits = [choice(r, allocation=2, specimens=["#4", "#5"], verify_scope=True) for r in table["rows"]]
    checked = ok(electrical.post(BASE + "/preview", json=command(table, edits)))
    signed = ok(electrical.post(BASE + "/confirm", json=command(checked, edits, [r["id"] for r in edits])))
    assert signed["saved"] == 2 and len(signed["skipped"]) == 1
    first, second, other = review(electrical)["rows"]
    for row in (first, second):
        assert row["status"] == "confirmed" and row["allocation"] == 2 and row["specimens"] == ["#4", "#5"]
    assert other["status"] == "review"
    assert summaries(electrical) == {"1": "confirmed", "3": "confirmed", "5": "review"}


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_legacy_parse_is_not_proof_even_with_matching_bytes(electrical, lab, version):
    from backend.infrastructure.storage.models_report_authoring import MeasurementSourceRevisionModel
    import json

    data = revised()
    _, sign = prepare(electrical, data)
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 2
    with lab["factory"]() as db:
        original = db.query(MeasurementSourceRevisionModel).one()
        meta = json.loads(original.metadata_json)
        meta["profile"] = f"worksheet.ir-dwv.{version}"
        original.metadata_json = json.dumps(meta)
        db.commit()
    assert all(r["status"] == "review" for r in review(electrical)["rows"])
    assert summaries(electrical) == {"1": "review", "2": "review"}
    new = upload(electrical, ("test.xlsx", data))
    assert len(new["sources"]) == 2 and all(r["status"] != "confirmed" for r in new["rows"])


def test_unassigned_failure_note_cannot_keep_a_current_pass_for_that_measurement(electrical):
    data = revised()
    _, sign = prepare(electrical, data)
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 2
    wb = load_workbook(BytesIO(data))
    wb.create_sheet("Notes")["A1"] = "Group G1 Step 1: IR test failed"
    out = BytesIO()
    wb.save(out)
    wb.close()
    result = upload(electrical, ("test.xlsx", out.getvalue()))
    ir, dwv = result["rows"]
    assert ir["status"] == "review" and any("Notes!A1" in s for s in ir["issues"])
    assert dwv["status"] == "confirmed"
    assert summaries(electrical) == {"1": "review", "2": "confirmed"}


def _outside_record(location, text):
    wb = load_workbook(BytesIO(revised()))
    if location == "Notes":
        wb.create_sheet(location)["A1"] = text
    else:
        sheet = wb[location]
        sheet.append(["Max"])
        sheet.append([text])
    out = BytesIO()
    wb.save(out)
    wb.close()
    return out.getvalue()


@pytest.mark.parametrize(("location", "note", "metric"), [
    ("Group G1", "Remarks: IR test failed", "ir"),
    ("Group G1", "Remarks: Group G1 Step 1 IR test failed", "ir"),
    ("Group G1", "Remarks: IR retest", "ir"),
    ("Group G1", "Test result: FAIL", "ir"),
    ("Group G2", "Remarks: DWV test failed", "dwv"),
    ("Notes", "DWV: 击穿", "dwv"),
    ("Notes", "DWV breakdown observed", "dwv"),
])
@pytest.mark.parametrize("signed_first", [False, True], ids=["import", "revision"])
def test_outside_record_blocks_only_its_metric_in_confirm_and_recovery(electrical, location, note, metric, signed_first):
    updated = _outside_record(location, note)
    if signed_first:
        _, sign = prepare(electrical, revised())
        saved = ok(electrical.post(BASE + "/confirm", json=sign))
        assert saved["saved"] == 2
        result = upload(electrical, ("test.xlsx", updated))
    else:
        preview, sign = prepare(electrical, updated)
        assert next(r for r in preview["rows"] if r["metric"] == metric)["suggested"] == "pending"
        result = ok(electrical.post(BASE + "/confirm", json=sign))
        assert result["saved"] == 1 and len(result["skipped"]) == 1
    for table in (result, review(electrical)):
        for index, row in enumerate(table["rows"]):
            if row["metric"] == metric:
                assert row["status"] == "review" and not row["confirmed_by"]
            else:
                assert row["status"] == "confirmed"
                if signed_first:
                    assert row["confirmed_at"] == saved["rows"][index]["confirmed_at"]
    assert summaries(electrical) == ({"1": "review", "2": "confirmed"} if metric == "ir"
                                    else {"1": "confirmed", "2": "review"})


def test_header_can_flag_a_different_groups_measurement(electrical):
    view, sign = prepare(electrical, revised(ir_note="Group G2 Step 2 DWV test failed"))
    signed = ok(electrical.post(BASE + "/confirm", json=sign))
    assert signed["saved"] == 1 and len(signed["skipped"]) == 1
    assert view["rows"][1]["suggested"] == "pending"
    assert summaries(electrical) == {"1": "confirmed", "2": "review"}
