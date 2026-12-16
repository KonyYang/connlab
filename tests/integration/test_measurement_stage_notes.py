"""Workbook changes must not carry a signed Pass through an adverse finding."""
from io import BytesIO

import pytest
from openpyxl import load_workbook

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
