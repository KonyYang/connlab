"""Workbook changes must not carry a signed Pass through an adverse finding."""
from io import BytesIO

import pytest
from openpyxl import load_workbook

from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel,
    ConfirmedMatrixStepTextOverrideModel,
)
from tests.integration.test_measurement_api import BASE, choice, command, electrical, lab, ok, review, upload
from tests.integration.test_measurement_resistance import _bytes, _plan, prepare, readings, recovered


def revised(note, *, delta=False, placement="notes"):
    wb = load_workbook(BytesIO(readings(delta=delta)))
    if placement == "notes":
        wb.create_sheet("Notes")["B2"] = note
    elif placement == "header":
        wb["P"]["D7"], wb["P"]["F7"] = "Remarks", note
    elif placement == "row":
        wb["P"]["G9"], wb["P"]["G10"] = "Remarks", note
    else:
        wb["P"]["B14"] = note
    return _bytes(wb)


_DEFAULT_STAGES = (
    "Initial LLCR", "∆R After Thermal Shock", "∆R After Cyclic Temperature & Humidity", "Final ∆R",
)


def four_stage_readings(note="", *, dual=False, stages=_DEFAULT_STAGES):
    wb = load_workbook(BytesIO(readings(delta=True)))
    summary = wb["Summary"]
    summary["A3"] = "Group 2"
    summary["B3"] = stages[0]
    summary.insert_rows(4, 2)
    for row, stage in zip((4, 5, 6), stages[1:], strict=True):
        summary.cell(row, 2, stage)
    sheet = wb["P"]
    sheet.title = "HP"
    sheet["A10"] = "Group 2"
    sheet["B10"] = stages[0]
    sheet.insert_rows(11, 2)
    for row, stage in zip((11, 12, 13), stages[1:], strict=True):
        sheet.cell(row, 2, stage)
        if row < 13:
            sheet.cell(row, 3, 1)
            sheet.cell(row, 4, .126)
            sheet.cell(row, 5, .198)
            sheet.cell(row, 6, .108)
    if dual:
        summary["C1"], summary["G1"] = "Power", "Signal"
        for col, label in enumerate(("Min", "Max", "Avg", "Stdev"), 7):
            summary.cell(2, col, label)
        wb.copy_worksheet(sheet).title = "S"
    sheet["B106"] = note
    return _bytes(wb)


def four_stage_plan(lab, *, dual=False, stages=_DEFAULT_STAGES):
    _plan(lab, delta=True, points=("P", "S") if dual else ("P",))
    with lab["factory"]() as db:
        db.get(ConfirmedMatrixCellModel, "cmc-cmv-1-1").cell_value = "2,4,6,8"
        group = db.get(ConfirmedMatrixGroupModel, "cmg-cmv-1-1")
        group.group_key = group.group_label = "2"
        if dual:
            db.get(ConfirmedMatrixRowModel, "cmr-cmv-1-1").requirement = (
                "Initial: Power Pin≤0.25mΩ, Signal Pin≤30mΩ;\n"
                "After test: Power Pin ∆R≤0.25mΩ, Signal Pin ∆R≤10mΩ"
            )
        for sequence, description in zip((4, 6, 8), stages[1:], strict=True):
            db.add(ConfirmedMatrixStepTextOverrideModel(
                confirmed_matrix_id="cmv-1", confirmed_group_id="cmg-cmv-1-1",
                confirmed_row_id="cmr-cmv-1-1", step_sequence=sequence, description=description,
            ))
        db.commit()


def test_first_import_attributes_compound_delta_finding_to_thermal_shock_only(electrical, lab):
    four_stage_plan(lab, dual=True)
    data = four_stage_readings("Group 2 Final ∆R passed, ∆R After Thermal Shock failed", dual=True)
    view, request = prepare(electrical, data)
    assert [(r["status"], r["suggested"]) for r in view["rows"]] == [
        ("ready", "pass"), ("review", "pending"), ("ready", "pass"), ("ready", "pass"),
    ], [(r.get("step_token"), r.get("stage"), r["issues"]) for r in view["rows"]]
    result = ok(electrical.post(BASE + "/confirm", json=request))
    assert result["saved"] == 3 and len(result["skipped"]) == 1
    assert [(r["status"], r["outcome"]) for r in recovered(electrical)["measurements"]] == [
        ("confirmed", "pass"), ("review", "pending"), ("confirmed", "pass"), ("confirmed", "pass"),
    ]


@pytest.mark.parametrize("symbol", ["∆R", "ΔR", "Delta R"])
@pytest.mark.parametrize("finding", ["failed", "not tested", "retest"])
@pytest.mark.parametrize(("treatment", "reverse"), [
    ("Thermal Shock", False), ("Thermal Shock", True), ("Cyclic Temperature & Humidity", False),
])
def test_signed_revision_invalidates_only_the_actual_intermediate_finding(
        electrical, lab, treatment, reverse, finding, symbol):
    four_stage_plan(lab)
    _, request = prepare(electrical, four_stage_readings())
    signed = ok(electrical.post(BASE + "/confirm", json=request))
    assert signed["saved"] == 4
    if reverse:
        note = f"Group 2 {symbol} After {treatment} {finding}, Final {symbol} passed"
    else:
        note = f"Group 2 Final {symbol} passed, {symbol} After {treatment} {finding}"
    data = four_stage_readings(note)
    updated = upload(electrical, ("readings.xlsx", data))
    affected = 1 if treatment == "Thermal Shock" else 2
    expected = ["review" if i == affected else "confirmed" for i in range(4)]
    for state in (updated, review(electrical), upload(electrical, ("readings.xlsx", data))):
        assert [r["status"] for r in state["rows"]] == expected
        for i, row in enumerate(state["rows"]):
            if i != affected:
                assert row["confirmed_at"] == signed["rows"][i]["confirmed_at"]
    assert [r["status"] for r in recovered(electrical)["measurements"]] == expected


@pytest.mark.parametrize("reverse", [False, True])
def test_signed_nested_stage_revision_invalidates_both_explicit_stages(electrical, lab, reverse):
    short = "∆R After Thermal Shock"
    long = "∆R After Thermal Shock Chamber"
    stages = ("Initial LLCR", short, long, "Final ∆R")
    four_stage_plan(lab, stages=stages)
    _, request = prepare(electrical, four_stage_readings(stages=stages))
    signed = ok(electrical.post(BASE + "/confirm", json=request))
    assert signed["saved"] == 4
    first, second = (short, long) if reverse else (long, short)
    data = four_stage_readings(f"Group 2 {first} and {second} failed", stages=stages)
    updated = upload(electrical, ("readings.xlsx", data))
    expected = ["confirmed", "review", "review", "confirmed"]
    for state in (updated, review(electrical), upload(electrical, ("readings.xlsx", data))):
        assert [r["status"] for r in state["rows"]] == expected
        assert state["rows"][0]["confirmed_at"] == signed["rows"][0]["confirmed_at"]
        assert state["rows"][3]["confirmed_at"] == signed["rows"][3]["confirmed_at"]
    assert [r["status"] for r in recovered(electrical)["measurements"]] == expected


@pytest.mark.parametrize("treatment", ["", "Humidity"])
def test_signed_revision_with_ambiguous_treatment_invalidates_every_possible_stage(electrical, lab, treatment):
    four_stage_plan(lab)
    _, request = prepare(electrical, four_stage_readings())
    signed = ok(electrical.post(BASE + "/confirm", json=request))
    assert signed["saved"] == 4
    subject = "∆R After" + (f" {treatment}" if treatment else "")
    data = four_stage_readings(f"Group 2 Final ∆R passed, {subject} failed")
    updated = upload(electrical, ("readings.xlsx", data))
    expected = ["confirmed", "review", "review", "confirmed"]
    for state in (updated, review(electrical), upload(electrical, ("readings.xlsx", data))):
        assert [r["status"] for r in state["rows"]] == expected
        assert [r["suggested"] for r in state["rows"][1:3]] == ["pending", "pending"]
        assert state["rows"][0]["confirmed_at"] == signed["rows"][0]["confirmed_at"]
        assert state["rows"][3]["confirmed_at"] == signed["rows"][3]["confirmed_at"]
    assert [r["status"] for r in recovered(electrical)["measurements"]] == expected


def test_initial_finding_still_invalidates_every_dependent_delta(electrical, lab):
    four_stage_plan(lab)
    _, request = prepare(electrical, four_stage_readings())
    assert ok(electrical.post(BASE + "/confirm", json=request))["saved"] == 4
    data = four_stage_readings("Group 2 Initial LLCR failed, Final ∆R passed")
    updated = upload(electrical, ("readings.xlsx", data))
    assert [r["status"] for r in updated["rows"]] == ["review"] * 4
    assert all(r["suggested"] == "pending" for r in updated["rows"])
    assert [r["status"] for r in recovered(electrical)["measurements"]] == ["review"] * 4


@pytest.mark.parametrize("finding", ["failed", "not tested", "retest", "test aborted",
                                     "result: NG", "canceled", "测试中止"])
def test_batch_cannot_sign_the_final_finding_on_first_import(electrical, lab, finding):
    _plan(lab)
    data = revised("Group G1 Initial LLCR passed, Final LLCR " + finding)
    view, request = prepare(electrical, data)
    assert [(r["status"], r["suggested"]) for r in view["rows"]] == [("ready", "pass"), ("review", "pending")]
    result = ok(electrical.post(BASE + "/confirm", json=request))
    assert result["saved"] == 1 and len(result["skipped"]) == 1
    assert [(r["step_token"], r["outcome"]) for r in recovered(electrical)["measurements"]] == [
        ("2", "pass"), ("6", "pending")]


@pytest.mark.parametrize(("finding", "placement"), [
    ("failed", "notes"), ("not tested", "footer"), ("retest", "notes"), ("test aborted", "header"),
    ("result: NG", "notes"), ("canceled", "notes"), ("测试中止", "footer"),
])
def test_reimport_keeps_the_original_unaffected_signature_only(electrical, lab, finding, placement):
    _plan(lab)
    _, request = prepare(electrical, readings())
    signed = ok(electrical.post(BASE + "/confirm", json=request))
    assert signed["saved"] == 2
    data = revised("Group G1 Initial LLCR passed, Final LLCR " + finding, placement=placement)
    updated = upload(electrical, ("readings.xlsx", data))
    for state in (updated, review(electrical), upload(electrical, ("readings.xlsx", data))):
        a, b = state["rows"]
        assert a["confirmed_at"] == signed["rows"][0]["confirmed_at"] and a["status"] == "confirmed"
        assert b["status"] == "review" and b["suggested"] == "pending" and not b["confirmed_by"]
    assert [(r["status"], r["outcome"]) for r in recovered(electrical)["measurements"]] == [
        ("confirmed", "pass"), ("review", "pending")]
    assert [r["version"] for r in recovered(electrical)["rows"]] == [1, 1]


@pytest.mark.parametrize("delta", [True, False])
def test_initial_problem_revokes_only_dependent_deltas(electrical, lab, delta):
    _plan(lab, delta=delta)
    _, request = prepare(electrical, readings(delta=delta))
    assert ok(electrical.post(BASE + "/confirm", json=request))["saved"] == 2
    revised_book = revised("Group G1 Final LLCR passed but Initial LLCR test aborted", delta=delta)
    updated = upload(electrical, ("readings.xlsx", revised_book))
    for rows in (updated["rows"], review(electrical)["rows"], recovered(electrical)["measurements"]):
        assert [r["status"] for r in rows] == ["review", "review" if delta else "confirmed"]
    if delta:
        assert updated["rows"][1]["suggested"] == "pending"
        assert not ok(electrical.post(BASE + "/confirm", json=command(
            updated, [], [updated["rows"][1]["id"]])))["saved"]
