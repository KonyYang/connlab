"""Force evidence joins the same worksheet, source history and signed transaction."""
from openpyxl import Workbook

from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel,
)
from tests.integration.test_measurement_api import (
    BASE, MATRIX, PLAN, choice, command, electrical, lab, ok, review, upload,
)
from tests.integration.test_measurement_resistance import _bytes, recovered


def force_plan(lab):
    with lab["factory"]() as db:
        row = db.get(ConfirmedMatrixRowModel, "cmr-cmv-1-1")
        row.test_item = "Mating/Withdraw force"
        row.condition = "50 mm/min"
        row.requirement = "Mating force ≤ 120 N; Withdraw force ≥ 20 N"
        db.get(ConfirmedMatrixGroupModel, "cmg-cmv-1-1").sample_quantity_expression = "2"
        db.get(ConfirmedMatrixCellModel, "cmc-cmv-1-1").cell_value = "2,6"
        db.commit()


def summary(final=35, *, group="G1"):
    wb = Workbook()
    sheet = wb.active
    sheet.title = "Test"
    sheet.append(["Unit: N", "Group " + group])
    sheet.append(["SN", "Initial", None, "Final"])
    sheet.append([None, "MF", "UMF", "MF", "UMF"])
    sheet.append(["#1", 68.3, 70.3, final, 31.1])
    sheet.append(["#2", 52.2, 56.7, 31.7, 30.8])
    return _bytes(wb)


def check(client, view, **values):
    edits = [choice(row, verify_scope=True, **values) for row in view["rows"]]
    checked = ok(client.post(BASE + "/preview", json=command(view, edits)))
    return checked, command(checked, edits, [r["id"] for r in edits])


def test_two_directions_reopen_and_recheck_changed_final_only(electrical, lab):
    force_plan(lab)
    plan = ok(electrical.get(PLAN))
    assert [r.get("metrics") for r in plan["groups"][0]["rows"]] == [["force"], ["force"]]
    original = summary()
    view, request = check(electrical, upload(electrical, ("force.xlsx", original)))
    assert [r["status"] for r in view["rows"]] == ["ready", "ready"], view["rows"]
    assert all(len(r["force_summary"]) == 2 for r in view["rows"])
    assert ok(electrical.post(BASE + "/confirm", json=request))["saved"] == 2
    assert ok(electrical.post(BASE + "/confirm", json=request))["saved"] == 2
    assert len(upload(electrical, ("force.xlsx", original))["sources"]) == 1
    assert [m["outcome"] for m in recovered(electrical)["measurements"]] == ["pass", "pass"]
    new = upload(electrical, ("force.xlsx", summary(120.0001)))
    assert len(new["sources"]) == 2
    assert [r["status"] == "confirmed" for r in review(electrical)["rows"]] == [True, False]
    assert [m["outcome"] for m in recovered(electrical)["measurements"]] == ["pass", "pending"]
    final = new["rows"][1]
    edit = [choice(final, verify_scope=True)]
    checked = ok(electrical.post(BASE + "/preview", json=command(new, edit)))
    assert checked["rows"][1]["status"] == "fail", checked["rows"][1]


def test_competing_acceptable_readings_cannot_be_silently_selected(electrical, lab):
    force_plan(lab)
    first = upload(electrical, ("force.xlsx", summary()), ("second.xlsx", summary(42)))
    view, request = check(electrical, first)
    assert len(view["rows"]) == 4, view["warnings"]
    assert all(r["status"] == "review" and r["suggested"] == "pending" for r in view["rows"])
    assert ok(electrical.post(BASE + "/confirm", json=request))["saved"] == 0


def _single(lab, test, condition, requirement):
    force_plan(lab)
    with lab["factory"]() as db:
        row = db.get(ConfirmedMatrixRowModel, "cmr-cmv-1-1")
        row.test_item, row.condition, row.requirement = test, condition, requirement
        db.get(ConfirmedMatrixCellModel, "cmc-cmv-1-1").cell_value = "2"
        db.commit()


def _pdf(*lines):
    from tests.unit.test_report_tools_package import instrument_pdf

    return instrument_pdf(["LTR No : DL-2026-05-001", "Test Group : Group G1", *lines, "n = 2"])


def test_peak_and_hold_companion_replacement_invalidates_signed_result(electrical, lab):
    _single(lab, "Connector Retention Force", "25 mm/min", "≥240 N")
    peak = _pdf("Retention Force", "Fmax N mm", "1 #1 2760 5.7", "2 #2 2810 5.5")

    def held(reading):
        return _pdf("Retention Force 240N", "Test Condition : 25 mm/min 240N 6s",
                    "FEnd section FEnd section 1 Fmax N N N mm", "1.1 #1 239 247.71 248 1.8",
                    "1.2 #2 239 " + reading + " 248 1.8")

    first = upload(electrical, ("retention.pdf", peak), ("hold.pdf", held("247.09")))
    assert len(first["rows"]) == 1, first["warnings"]
    row = first["rows"][0]
    assert row["status"] == "review" and row["needs_hold_field"] and row["needs_assignment"]
    evidence = ok(electrical.get(BASE + "/blocks/" + row["id"], params={"matrix_id": MATRIX}))
    assert evidence["source_fingerprint"] == row["source_fingerprint"]
    assert len(evidence["records"]) == 4 and evidence["records"][-1]["end1"] == "247.09"
    values = dict(force_observation="Held for 6 s, no damage", part_assignment="peak_board",
                  reason="Checked the fixture and the two connector ends")
    fail, _ = check(electrical, first, hold_field="end", **values)
    assert fail["rows"][0]["status"] == "fail", fail["rows"]
    checked, request = check(electrical, first, hold_field="end1", **values)
    assert checked["rows"][0]["status"] == "ready", checked["rows"]
    assert ok(electrical.post(BASE + "/confirm", json=request))["saved"] == 1
    assert recovered(electrical)["measurements"][0]["outcome"] == "pass"
    newer = upload(electrical, ("hold.pdf", held("238.01")))
    assert newer["rows"][0]["status"] == "review"
    assert not newer["rows"][0]["hold_field"]
    assert recovered(electrical)["measurements"][0]["outcome"] == "pending"
    assert review(electrical)["rows"][0]["status"] == "review"


def test_tools_zip_reuses_assignments_and_signed_values_but_needs_new_confirmation(electrical, lab):
    from tests.unit.test_report_tools_package import analyze_folder, service, workbook_bytes

    _single(lab, "Mating/Withdraw force", "50 mm/min", "MF ≤120N; UMF ≥150N")
    raw = _pdf("MF UMF Fmax N N N mm", "Test Condition : 50mm/min", "72 1 107 -310.01 107 15.2",
               "73 1 109 -330 109 16.2")
    files = [("Test results/mating.pdf", raw)]
    analysis = analyze_folder(files)
    section = analysis["sections"][0]
    options = {"project": analysis["project"], "sections": {section["id"]: {
        "rows": [{"curve": "72", "sample": "#1", "colour": "", "part": ""},
                 {"curve": "73", "sample": "#2", "colour": "", "part": ""}],
        "withdraw_magnitude": True}}}
    package = service()
    package.mechanical_renderer = workbook_bytes
    name, content = package.export_mechanical(files, options)
    view = upload(electrical, (name, content))
    assert len(view["rows"]) == 1, view["warnings"]
    row = view["rows"][0]
    assert row["magnitude"] and not row["curves"] and not row["confirmed_by"]
    evidence = ok(electrical.get(BASE + "/blocks/" + row["id"], params={"matrix_id": MATRIX}))
    assert evidence["records"][1]["raw_value"] == "-310.01"
    assert evidence["records"][1]["sample_id"] == "#1"
    checked, request = check(electrical, view, magnitude=True)
    assert checked["rows"][0]["status"] == "ready", checked["rows"]
    assert ok(electrical.post(BASE + "/confirm", json=request))["saved"] == 1
    assert recovered(electrical)["measurements"][0]["outcome"] == "pass"
