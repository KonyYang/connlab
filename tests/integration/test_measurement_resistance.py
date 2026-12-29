"""Exercise the unified chapter 6 transaction, including the recovered worksheet index."""
from io import BytesIO
from uuid import uuid4

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook

from backend.domain.matrix_contact_measurement_models import MatrixPointCategory, MatrixPointProfile, point_profile_to_json
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel, ConfirmedMatrixVersionModel,
)
from tests.integration.test_measurement_api import (
    BASE, MATRIX, PLAN, choice, command, electrical, lab, ok, review, upload,
)
from tests.integration.test_live_report import official_report, sync
from tests.integration.test_results_worksheet import _source, _stored


def _plan(lab, *, delta=False, points=("P",), samples="3"):
    with lab["factory"]() as db:
        authority = db.get(ConfirmedMatrixVersionModel, MATRIX)
        authority.point_profile_json = point_profile_to_json(MatrixPointProfile(
            categories=tuple(MatrixPointCategory(label, "1") for label in points),
            delta_r_enabled=delta,
        )) if points else None
        row = db.get(ConfirmedMatrixRowModel, "cmr-cmv-1-1")
        row.test_item = "Contact Resistance, Low Level (LLCR)"
        row.condition = "20mV max,100mA max"
        row.requirement = "Initial ≤ 0.30mΩ; " + ("After ΔR ≤ 0.30mΩ" if delta else "After ≤ 0.45mΩ")
        db.get(ConfirmedMatrixGroupModel, "cmg-cmv-1-1").sample_quantity_expression = samples
        db.get(ConfirmedMatrixCellModel, "cmc-cmv-1-1").cell_value = "2,6"
        db.commit()


def _bytes(wb):
    data = BytesIO()
    wb.save(data)
    wb.close()
    return data.getvalue()


def readings(*, delta=False, initial=0.0794, footer="", bulk_title="Cable bulk Resistance"):
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    summary.append(["Test Step", None, "Statistics"])
    summary.append([None, None, "Min", "Max", "Avg", "Stdev"])
    summary.append(["Group G1", "Initial LLCR"])
    summary.append([None, "Final ΔR" if delta else "Final LLCR"])
    sheet = wb.create_sheet("P")
    sheet["A1"], sheet["B1"] = "unit:mΩ", bulk_title
    for row in range(2, 5):
        sheet[f"A{row}"], sheet[f"B{row}"] = f"bulk{row-1}", 0
    sheet["D5"], sheet["F5"] = "Test Condition", "20mV max,100mA max"
    sheet["A9"], sheet["C9"] = "unit:mΩ", "S/N"
    for col, sn in enumerate(["1#", "2#", "3#"], 4):
        sheet.cell(9, col, sn)
    sheet.append(["Group G1", "Initial LLCR", 1, 0.0767, initial, 0.0746])
    sheet.append([None, "Final LLCR", 1, 0.126, 0.198, 0.108])
    if footer:
        sheet["B14"] = footer
    return _bytes(wb)


def prepare(client, content, **changes):
    first = upload(client, ("readings.xlsx", content))
    edits = [choice(row, verify_scope=True, **changes) for row in first["rows"]]
    checked = ok(client.post(BASE + "/preview", json=command(first, edits)))
    return checked, command(checked, edits, [r["id"] for r in edits])


def recovered(client):
    return ok(client.get(PLAN + "/drafts", params={"matrix_id": MATRIX}))


def test_llcr_uses_one_transaction_for_both_stages_and_restores_without_word(electrical, lab):
    _plan(lab)
    before = _stored(lab)
    plan = ok(electrical.get(PLAN))
    assert [r.get("metrics") for r in plan["groups"][0]["rows"]] == [["llcr"], ["llcr"]]
    data = readings()
    view, sign = prepare(electrical, data)
    rows = view["rows"]
    assert [r["step_token"] for r in rows] == ["2", "6"], view
    assert [r["status"] for r in rows] == ["ready", "ready"], [r["issues"] for r in rows]
    for row, maximum, stdev in zip(rows, ("0.079", "0.198"), ("0.002", "0.048"), strict=True):
        assert maximum in row["preview"] and maximum in row["summary"]
        assert row["statistics"][0]["max"] == maximum
        assert row["statistics"][0]["stdev"] == stdev
        assert row["expected_points"] == {"P": ["1"]}
    signed = ok(electrical.post(BASE + "/confirm", json=sign))
    assert signed["saved"] == 2 and not signed["skipped"]
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 2
    again = upload(electrical, ("readings.xlsx", data))
    assert len(again["sources"]) == 1
    assert all(r["confirmed_by"] == "Engineer" for r in review(electrical)["rows"])
    current = recovered(electrical)
    assert [r["status"] for r in current["measurements"]] == ["confirmed", "confirmed"]
    assert [r["version"] for r in current["rows"]] == [1, 1]
    assert _stored(lab) == before and not lab["writer"].reports


@pytest.mark.parametrize("note", [
    "LLCR test failed", "LLCR 测试不合格", "Group G1 LLCR retest", "LLCR replacement test",
    "LLCR failed, IR passed", "IR passed, LLCR failed", "LLCR not tested", "LLCR 未执行",
])
def test_notes_sheet_cannot_be_overruled_by_compliant_resistance(electrical, lab, note):
    _plan(lab)
    wb = load_workbook(BytesIO(readings()))
    wb.create_sheet("Notes")["B11"] = note
    preview, sign = prepare(electrical, _bytes(wb))
    assert len(preview["rows"]) == 2
    for row in preview["rows"]:
        assert row["status"] == "review"
        assert any("Notes!B11" in key for key in row["facts"])
    assert not ok(electrical.post(BASE + "/confirm", json=sign))["saved"]


def test_delta_cannot_confirm_without_its_exact_initial_record(electrical, lab):
    _plan(lab, delta=True)
    view, sign = prepare(electrical, readings(delta=True))
    assert len(view["rows"]) == 2
    a, b = view["rows"]
    assert b["quantity"] == "delta" and "0.119" in b["preview"]
    selected = command(view, sign["rows"], [b["id"]])
    refused = ok(electrical.post(BASE + "/confirm", json=selected))
    assert not refused["saved"] and refused["skipped"]
    view, sign = prepare(electrical, readings(delta=True))
    signed = ok(electrical.post(BASE + "/confirm", json=sign))
    assert signed["saved"] == 2
    initial, delta = recovered(electrical)["measurements"]
    assert delta["baseline"] == {k: initial[k] for k in ("group_id", "row_id", "step_token")} | {"draft_version": 1}
    upload(electrical, ("readings.xlsx", readings(delta=True, initial=0.0793)))
    assert [r["status"] for r in recovered(electrical)["measurements"]] == ["review", "review"]
    assert all(not r["confirmed_by"] for r in review(electrical)["rows"])


def test_equivalent_header_reuses_both_but_delta_depends_on_initial_facts(electrical, lab):
    _plan(lab, delta=True, samples="3+2")
    view, sign = prepare(electrical, readings(delta=True), allocation=1, specimens=["#1", "#2", "#3"])
    assert view["rows"][0]["scope_key"] == view["rows"][1]["scope_key"] != ""
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 2
    source = readings(delta=True, bulk_title="Resistance")
    changed = upload(electrical, ("readings.xlsx", source))
    assert [r["status"] for r in changed["rows"]] == ["confirmed", "confirmed"]
    assert all(r["status"] == "confirmed" for r in recovered(electrical)["measurements"])
    wb = load_workbook(BytesIO(source))
    wb["P"]["S10"] = "Test Date: Oct. 15"
    changed = upload(electrical, ("readings.xlsx", _bytes(wb)))
    assert all(r["status"] == "review" for r in changed["rows"])
    assert all(r["status"] == "review" for r in recovered(electrical)["measurements"])


def test_independent_absolute_final_and_existing_dataset_ownership(electrical, lab):
    from tests.integration.test_report_batch_llcr_api import seed_llcr
    _plan(lab)
    view, sign = prepare(electrical, readings())
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 2
    # A confirmed legacy Dataset can still be selected without rewriting it or
    # leaving two independently valid judgments for its first step.
    legacy = seed_llcr(lab)
    assert legacy.payload.entries[0].matrix_step_token == "2"
    assert [r["status"] for r in review(electrical)["rows"]] == ["review", "confirmed"]
    assert [r["status"] for r in recovered(electrical)["measurements"]] == ["review", "confirmed"]
    edited = upload(electrical, ("readings.xlsx", readings(initial=.08)))
    assert edited["rows"][1]["status"] == "confirmed"


def test_missing_category_and_missing_stage_remain_visible(electrical, lab):
    _plan(lab, points=("P", "S"))
    wb = load_workbook(BytesIO(readings()))
    wb["P"].delete_rows(11)
    wb["Summary"].delete_rows(4)
    view, sign = prepare(electrical, _bytes(wb))
    assert any("G1" in warning and "6" in warning for warning in view["warnings"])
    assert any("categories" in error for error in view["rows"][0]["issues"])
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 0


def test_same_workbook_supports_ir_dwv_and_resistance_without_cross_claims(electrical, lab):
    from tests.integration.test_measurement_api import book
    _plan(lab)
    wb = load_workbook(BytesIO(readings()))
    dwv = load_workbook(BytesIO(book()))
    sheet = wb.create_sheet("Group G2")
    for data in dwv["Group G2"].values:
        sheet.append(data)
    dwv.close()
    wb.create_sheet("Notes")["B1"] = "Remarks: Group G1 Initial LLCR test failed"
    view = upload(electrical, ("combined.xlsx", _bytes(wb)))
    assert len(view["sources"]) == 1 and len(view["rows"]) == 3
    early, late, other = view["rows"]
    assert any("Notes!B1" in issue for issue in early["issues"])
    assert late["status"] == "ready" and late["step_token"] == "6"
    assert other["metric"] == "dwv" and other["needs_observation"]
    assert not any("Notes!B1" in issue for issue in other["issues"])


def _cr_book(lab, *, dl=""):
    _plan(lab, points=("CR",))
    with lab["factory"]() as db:
        row = db.get(ConfirmedMatrixRowModel, "cmr-cmv-1-1")
        row.test_item, row.condition, row.requirement = "Contact Resistance (CR)", "140 A", "≤0.25mΩ"
        db.get(ConfirmedMatrixCellModel, "cmc-cmv-1-1").cell_value = "2"
        db.commit()
    wb = Workbook()
    sheet = wb.active
    sheet.title = "CR"
    if dl:
        sheet["C1"], sheet["E1"] = "LTR", dl
    sheet["C2"], sheet["D2"], sheet["C4"] = "Current Unit:A", 140, "Group G1 Unit:mV"
    sheet.append([None, None, "Position", "1#", "2#", "3#"])
    sheet.append([None, None, "1", 21.1, 23.6, 24])
    return _bytes(wb)


def _bind_resistance_report(client, lab, manual_result=""):
    plan = ok(client.get(PLAN))
    path, _ = official_report(lab)
    doc = Document(BytesIO(_source()))
    for table, group in zip([t for t in doc.tables if len(t.columns) == 6], plan["groups"], strict=True):
        for index, row in enumerate(group["rows"], 1):
            target = table.rows[index] if index < len(table.rows) else table.add_row()
            values = [row["token"], row["test"], row["requirement"], row["description"], "", ""]
            if group["label"] == "G1" and index == 1:
                values[4] = manual_result
            for cell, value in zip(target.cells, values, strict=True):
                cell.text = value
    section = next(p for p in doc.paragraphs if p.text.startswith("6. TEST"))
    section.insert_paragraph_before("5. TEST METHODS/REQUIREMENTS")
    methods = doc.add_table(rows=1, cols=4)
    section._p.addprevious(methods._tbl)
    for cell, label in zip(methods.rows[0].cells, ("Item", "Test Method", "Condition", "Requirement"), strict=True):
        cell.text = label
    all_methods = dict.fromkeys(
        (row["test"], row["method"], row["condition"], row.get("method_requirement", row["requirement"]))
        for group in plan["groups"] for row in group["rows"]
    )
    for entries in all_methods:
        for cell, value in zip(methods.add_row().cells, entries, strict=True):
            cell.text = value
    doc.save(path)
    sync(client)
    return path


def test_adopted_llcr_initial_remains_the_baseline_for_later_delta_review(electrical, lab):
    _plan(lab, delta=True)
    view, prepared = prepare(electrical, readings(delta=True))
    initial, delta = view["rows"]
    signed = command(view, prepared["rows"], [initial["id"]])
    assert ok(electrical.post(BASE + "/confirm", json=signed))["saved"] == 1
    _bind_resistance_report(electrical, lab)

    def apply_current():
        snapshot = recovered(electrical)
        assert snapshot["adoption"]["ready"] == 1
        request = {"matrix_id": MATRIX, "request_id": str(uuid4()), "token": snapshot["adoption"]["token"]}
        assert ok(electrical.post(PLAN + "/apply", json=request))["saved"] == 1

    apply_current()
    view = review(electrical)
    assert view["rows"][0]["status"] == "confirmed"
    assert view["rows"][1]["status"] == "ready"
    assert ok(electrical.post(BASE + "/confirm", json=command(view, [], [delta["id"]])))["saved"] == 1
    apply_current()

    assert [row["adopted"] for row in recovered(electrical)["measurements"]] == [True, True]
    first, last = _stored(lab).outputs[-2:]
    initial_receipt, = first["evidence"]["worksheet_rows"]
    delta_receipt, = last["evidence"]["worksheet_rows"]
    assert delta_receipt["measurement"]["baseline"] == [
        initial_receipt["measurement"]["id"], initial_receipt["measurement"]["version"],
    ]


@pytest.mark.parametrize(("manual_result", "publish_mode"), [
    ("", "apply"), ("Engineer original", "apply"), ("", "save"),
])
def test_confirmed_cr_apply_preserves_manual_report_and_replays_a_specialist_receipt(
    electrical, lab, manual_result, publish_mode,
):
    data = _cr_book(lab)
    _, signed = prepare(electrical, data)
    assert ok(electrical.post(BASE + "/confirm", json=signed))["saved"] == 1

    path = _bind_resistance_report(electrical, lab, manual_result)
    result = recovered(electrical)
    original_draft, = result["rows"]
    assert original_draft["decision"] is None
    request = {"matrix_id": MATRIX, "request_id": str(uuid4()), "token": result["adoption"]["token"]}

    if manual_result:
        original_bytes = path.read_bytes()
        original_state = _stored(lab)
        assert electrical.post(PLAN + "/apply", json=request).status_code == 409
        assert path.read_bytes() == original_bytes
        assert _stored(lab) == original_state
        return

    measurement, = result["measurements"]
    assert result["adoption"]["ready"] == 1 and not measurement["adopted"]
    if publish_mode == "save":
        from tests.integration.test_incremental_report_save import SAVE, snapshot, submit
        save_request = submit(snapshot(lab))
        response = ok(electrical.post(SAVE, json=save_request))
        assert len(response["plan"]["targets"]) == 1
        assert ok(electrical.post(SAVE, json=save_request))["replayed"]
    else:
        assert ok(electrical.post(PLAN + "/apply", json=request))["saved"] == 1
    saved = recovered(electrical)
    assert saved["rows"][0]["version"] == original_draft["version"]
    assert saved["rows"][0]["decision"] is None
    assert saved["measurements"][0]["adopted"]
    receipt, = _stored(lab).outputs[-1]["evidence"]["worksheet_rows"]
    assert receipt["measurement"] == measurement["measurement"]
    assert receipt["measurement"]["metric"] == "cr"
    assert receipt["measurement"]["source_id"] == measurement["measurement"]["id"].split(":")[0]
    assert receipt["result"] == measurement["summary"] and receipt["comment"] == "Pass"
    repeated = request if publish_mode == "apply" else dict(
        request, token=saved["adoption"]["token"], request_id=str(uuid4()))
    assert ok(electrical.post(PLAN + "/apply", json=repeated))["saved"] == 0

    changed = load_workbook(BytesIO(data))
    changed["CR"]["D6"] = 45
    upload(electrical, ("readings.xlsx", _bytes(changed)))
    current = recovered(electrical)["measurements"][0]
    assert current["status"] == "review" and not current.get("adopted")
    assert electrical.post(PLAN + "/apply", json=request).status_code == 409
    assert _stored(lab).outputs[-1]["evidence"]["worksheet_rows"] == [receipt]


def test_cr_voltage_and_actual_current_are_traceable_and_rechecked(electrical, lab):
    data = _cr_book(lab)
    view, sign = prepare(electrical, data)
    row, = view["rows"]
    assert row["status"] == "ready" and "0.171" in row["preview"], row["issues"]
    raw = ok(electrical.get(BASE + "/blocks/" + row["id"], params={"matrix_id": MATRIX}))["records"][0]
    assert raw["source_cells"]["current"] == "D2" and raw["raw_value"] == "21.1"
    assert raw["source_unit"] == "mV" and str(raw["current_a"]) == "140"
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 1
    assert recovered(electrical)["measurements"][0]["status"] == "confirmed"
    wb = load_workbook(BytesIO(data))
    wb["CR"]["D2"] = 150
    updated = upload(electrical, ("readings.xlsx", _bytes(wb)))
    assert updated["rows"][0]["status"] == "review"
    assert recovered(electrical)["measurements"][0]["status"] == "review"


def test_same_content_rename_may_omit_own_dl_but_not_change_project(electrical, lab):
    _plan(lab)
    source = readings()
    tagged = upload(electrical, ("DL-2026-05-001 LLCR.xlsx", source))
    sign = command(tagged, [], [r["id"] for r in tagged["rows"]])
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 2
    renamed = upload(electrical, ("LLCR copy.xlsx", source))
    assert len(renamed["sources"]) == 1
    assert renamed["sources"][0]["aliases"] == ["LLCR copy.xlsx"]
    assert [r["status"] for r in renamed["rows"]] == ["confirmed", "confirmed"]
    unrelated = upload(electrical, ("DL-2026-05-001A LLCR.xlsx", source))
    assert len(unrelated["sources"]) == 2
    assert all(r["status"] == "review" for r in unrelated["rows"])
    assert all(r["status"] == "review" for r in recovered(electrical)["measurements"])


def test_draft_change_invalidates_its_confirmed_dependent_not_other_sources(electrical, lab):
    from tests.integration.test_worksheet_drafts import edit
    _plan(lab, delta=True)
    view, sign = prepare(electrical, readings(delta=True))
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 2
    row = recovered(electrical)["rows"][0]
    update = edit(**{k: row[k] for k in ("row_id", "group_id", "step_token")},
                  result="Review instrument log", expected_version=row["version"])
    ok(electrical.post(PLAN + "/drafts", json=update))
    assert [r["status"] for r in recovered(electrical)["measurements"]] == ["review", "review"]
    assert [r["status"] for r in review(electrical)["rows"]] == ["review", "review"]


def test_bad_cache_exposes_both_values_without_blocking_independent_stage(electrical, lab):
    _plan(lab)
    wb = load_workbook(BytesIO(readings()))
    for column, value in zip("CDEF", [.0746, .0794, .0769, .099], strict=True):
        wb["Summary"][column + "3"] = value
    view, sign = prepare(electrical, _bytes(wb))
    first, last = view["rows"]
    stats, = first["statistics"]
    assert stats["recorded"]["stdev"] == "0.099"
    assert stats["values"]["stdev"].startswith("0.002406")
    assert stats["source"] == "Summary!C3:F3"
    assert first["status"] == "review" and last["status"] == "ready"
    saved = ok(electrical.post(BASE + "/confirm", json=sign))
    assert saved["saved"] == 1 and len(saved["skipped"]) == 1
    assert [r["status"] for r in recovered(electrical)["measurements"]] == ["review", "confirmed"]


def test_unrelated_summary_gap_keeps_signed_stages_and_surfaces_missing_source(electrical, lab):
    _plan(lab)
    _, sign = prepare(electrical, readings())
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 2
    wb = load_workbook(BytesIO(readings()))
    wb["Summary"].append(["Group G8", "Initial LLCR"])
    result = upload(electrical, ("readings.xlsx", _bytes(wb)))
    assert any("Summary!B5" in warning for warning in result["warnings"])
    assert [r["status"] for r in result["rows"]] == ["confirmed", "confirmed"]
    assert [r["status"] for r in recovered(electrical)["measurements"]] == ["confirmed", "confirmed"]


def test_foreign_ltr_in_a_cr_header_blocks_even_when_the_file_is_renamed(electrical, lab):
    view, sign = prepare(electrical, _cr_book(lab, dl="DL-2026-09-031"))
    assert view["rows"][0]["status"] == "review"
    assert any("project" in issue for issue in view["rows"][0]["issues"])
    assert not ok(electrical.post(BASE + "/confirm", json=sign))["saved"]


@pytest.mark.parametrize("prefix", ["Specified", "Required", "Rated"])
def test_nominal_current_in_native_cr_grid_is_not_a_measurement(electrical, lab, prefix):
    wb = load_workbook(BytesIO(_cr_book(lab)))
    wb["CR"]["C2"] = f"{prefix} Current Unit:A"
    view, sign = prepare(electrical, _bytes(wb))
    row, = view["rows"]
    assert row["status"] == "review"
    assert any("actual" in issue for issue in row["issues"])
    record = ok(electrical.get(BASE + "/blocks/" + row["id"], params={"matrix_id": MATRIX}))["records"][0]
    assert record["current_source"] == "specified" and record["current_a"] is None
    assert str(record["specified_current_a"]) == "140"
    assert not ok(electrical.post(BASE + "/confirm", json=sign))["saved"]


def test_instruction_and_negative_measurement_notes_preserve_normal_results(electrical, lab):
    _plan(lab)
    wb = load_workbook(BytesIO(readings()))
    notes = wb.create_sheet("Notes")
    notes["B11"] = "IR failed, LLCR passed"
    notes["B12"] = "No LLCR failure observed"
    notes["B13"] = "Instructions: if LLCR not tested, enter a remark"
    view, sign = prepare(electrical, _bytes(wb))
    assert all(row["status"] == "ready" for row in view["rows"])
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 2


@pytest.mark.parametrize("note", ["Group G2 DWV test failed", "Group G2 DWV retest", "Group G2 DWV: 击穿"])
def test_mixed_workbook_dwv_record_on_llcr_sheet_never_silently_dropped(electrical, lab, note):
    from tests.integration.test_measurement_api import book
    _plan(lab)
    wb = load_workbook(BytesIO(readings()))
    wb["P"]["A17"] = note
    dwv = load_workbook(BytesIO(book()))
    sheet = wb.create_sheet("Group G2")
    for data in dwv["Group G2"].values:
        sheet.append(data)
    dwv.close()
    view = upload(electrical, ("mixed.xlsx", _bytes(wb)))
    early, late, other = view["rows"]
    assert early["status"] == late["status"] == "ready"
    edits = [choice(other, verify_scope=True, observation="no_breakdown")]
    check = ok(electrical.post(BASE + "/preview", json=command(view, edits)))
    row = check["rows"][-1]
    assert row["status"] == "review" and "P!A17" in row["facts"]
    result = ok(electrical.post(BASE + "/confirm", json=command(check, edits, [row["id"]])))
    assert result["saved"] == 0


def test_initial_reconfirmed_under_other_allocation_cannot_revive_previous_delta(electrical, lab):
    from tests.integration.test_worksheet_drafts import edit
    _plan(lab, delta=True, samples="3+3")
    content = readings(delta=True)
    ids = ["#1", "#2", "#3"]
    view, sign = prepare(electrical, content, allocation=1, specimens=ids)
    assert ok(electrical.post(BASE + "/confirm", json=sign))["saved"] == 2
    initial, _ = recovered(electrical)["rows"]
    update = edit(**{k: initial[k] for k in ("row_id", "group_id", "step_token")},
                  observation="", comment="", result="Recheck initial", expected_version=initial["version"])
    ok(electrical.post(PLAN + "/drafts", json=update))
    current = review(electrical)
    edits = [choice(current["rows"][0], verify_scope=True, allocation=2, specimens=ids, reason="New assignment")]
    check = ok(electrical.post(BASE + "/preview", json=command(current, edits)))
    signed = ok(electrical.post(BASE + "/confirm", json=command(check, edits, [edits[0]["id"]])))
    assert signed["saved"] == 1 and signed["rows"][1]["status"] == "review"
    assert [r["status"] for r in recovered(electrical)["measurements"]] == ["confirmed", "review"]


@pytest.mark.parametrize("suffix", ["(a)", "*", "#", "a", "(b)"])
def test_legacy_projection_suffix_claim_is_scoped_to_one_exact_step(electrical, lab, monkeypatch, suffix):
    from types import SimpleNamespace
    from backend.application.report_authoring.sections import WorkingReportSections
    from backend.application.confirmed_matrix_llcr_cr_record_projection import _source_step

    _plan(lab)
    token = "2" + suffix
    with lab["factory"]() as db:
        db.get(ConfirmedMatrixCellModel, "cmc-cmv-1-1").cell_value = token + ",6"
        db.commit()
    plan = ok(electrical.get(PLAN))
    assert plan["groups"][0]["rows"][0]["token"] == token

    def old_claim(*_):
        entry = SimpleNamespace(confirmed_group_id="cmg-cmv-1-1", confirmed_row_id="cmr-cmv-1-1",
                                matrix_step_token=_source_step(SimpleNamespace(raw_token="2",
                                    step_sequence=2, step_suffix_note=suffix)), matrix_step_sequence=2)
        return SimpleNamespace(payload=SimpleNamespace(entries=[entry])), ""
    monkeypatch.setattr(WorkingReportSections, "current_llcr_dataset", old_claim)
    first = upload(electrical, ("signed.xlsx", readings()))
    target = next(item for item in first["targets"] if item["step_token"] == token and "llcr" in item["metrics"])
    check = choice(first["rows"][0], target_id=target["id"], reason="Checked suffix")
    current = ok(electrical.post(BASE + "/preview", json=command(first, [check])))
    assert current["rows"][0]["step_token"] == token
    assert any("specialist" in err for err in current["rows"][0]["issues"])
    assert not any("specialist" in err for err in current["rows"][1]["issues"])


@pytest.mark.parametrize("name", ["old.xlsx", "renamed.xlsx"])
def test_mixed_v3_source_scans_missing_grids_once_and_preserves_dwv(electrical, lab, monkeypatch, name):
    from backend.application.report_authoring import measurement_sources
    from backend.domain.measurement_import import extract
    from tests.integration.test_measurement_api import book
    _plan(lab)
    wb = load_workbook(BytesIO(readings()))
    dwv = load_workbook(BytesIO(book()))
    sheet = wb.create_sheet("Group G2")
    for data in dwv["Group G2"].values:
        sheet.append(data)
    dwv.close()
    payload = _bytes(wb)
    with monkeypatch.context() as patch:
        patch.setattr(measurement_sources, "extract_measurements", extract)
        old = upload(electrical, ("old.xlsx", payload))
    assert len(old["rows"]) == 1 and old["warnings"]
    edits = [choice(old["rows"][0], verify_scope=True, observation="no_breakdown")]
    checked = ok(electrical.post(BASE + "/preview", json=command(old, edits)))
    signed = ok(electrical.post(BASE + "/confirm", json=command(checked, edits, [edits[0]["id"]])))
    assert signed["saved"] == 1
    for _ in range(2):
        current = upload(electrical, (name, payload))
        assert [row["metric"] for row in current["rows"]] == ["llcr", "llcr", "dwv"]
        assert current["rows"][-1]["status"] == "confirmed"
        assert len(current["sources"]) == 2
    assert any(r["status"] == "confirmed" and r["step_token"] == "2" for r in recovered(electrical)["measurements"])


def test_stale_delta_selection_does_not_adopt_a_new_initial_signature(electrical, lab):
    from tests.integration.test_worksheet_drafts import edit
    _plan(lab, delta=True)
    preview, sign = prepare(electrical, readings(delta=True))
    first, delta = preview["rows"]
    signed = ok(electrical.post(BASE + "/confirm", json=command(preview, sign["rows"], [first["id"]])))
    assert signed["saved"] == 1
    old = command(signed, [], [delta["id"]])
    initial = recovered(electrical)["rows"][0]
    ok(electrical.post(PLAN + "/drafts", json=edit(initial["version"], step_token="2",
                       result="Review initial log", observation="", comment="")))
    latest = review(electrical)
    changed = [choice(latest["rows"][0], verify_scope=True, reason="New initial approval")]
    updated = ok(electrical.post(BASE + "/preview", json=command(latest, changed)))
    approved = ok(electrical.post(BASE + "/confirm", json=command(updated, changed, [first["id"]])))
    assert approved["saved"] == 1 and approved["rows"][1]["status"] == "ready"
    stale = ok(electrical.post(BASE + "/confirm", json=old))
    assert stale["saved"] == 0 and stale["skipped"]
    assert recovered(electrical)["measurements"][1]["status"] == "review"
    retry = command(stale, [], [delta["id"]])
    assert ok(electrical.post(BASE + "/confirm", json=retry))["saved"] == 1
