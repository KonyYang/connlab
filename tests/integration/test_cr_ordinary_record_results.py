"""Exercise CR's actual-value projection through the existing Worksheet routes."""

from io import BytesIO

from openpyxl import load_workbook

from backend.api.dependencies import _cr_record_results_reader
from tests.integration.test_llcr_retest import TESTED, finish, group_command, manage
from tests.integration.test_measurement_resistance import (
    BASE, MATRIX, _bytes, _cr_book, choice, command, electrical, lab, ok, review, upload,
)


def _results(lab):
    with lab["factory"]() as db:
        return _cr_record_results_reader(db, lab["settings"])("P1", MATRIX)


def _sign(client, *, reason="Checked assigned specimens and separate voltage and current measurements."):
    current = review(client)
    row, = current["rows"]
    edit = choice(row, verify_scope=True, reason=reason)
    preview = ok(client.post(BASE + "/preview", json=command(current, [edit])))
    return preview["rows"][0], ok(client.post(BASE + "/confirm", json=command(preview, [edit], [row["id"]])))


def test_cr_resistance_and_history_stay_bound_to_separate_voltage_and_current(electrical, lab):
    book = load_workbook(BytesIO(_cr_book(lab)))
    book["CR"]["D6"] = 42
    initial_bytes = _bytes(book)
    assert _results(lab).steps[0].status == "not_measured"
    upload(electrical, ("measured-cr.xlsx", initial_bytes))
    assert _results(lab).steps[0].status == "review_required"
    row, signed = _sign(electrical)
    assert row["status"] == "fail" and signed["saved"] == 1
    initial = _results(lab)
    step, = initial.steps
    assert step.status == "fail" and step.current is not None
    failed, = [reading for reading in step.current.readings if reading.outcome == "fail"]
    assert (failed.sample_id, failed.point_id, failed.raw_value, failed.source_unit) == ("1#", "1", "42", "mV")
    assert (failed.specified_current_a, failed.actual_current_a, failed.value, failed.unit) == ("140", "140", "0.3", "mΩ")
    assert failed.calculation == "(42) mV / 140 A = 0.3 mΩ"
    assert failed.criterion == "R <= 0.25 mΩ"
    assert dict(failed.source_cells)["current"] == "D2"
    assert dict(failed.source_cells)["value"] == "D6"

    ok(electrical.post(TESTED, json=group_command(electrical, 0)))
    manage(electrical, "request", ["2"], reason="Check replacement specimen set.")
    pending_fail = _results(lab).steps[0]
    assert pending_fail.status == "fail" and pending_fail.current == step.current
    manage(electrical, "complete", ["2"])
    pending = _results(lab).steps[0]
    assert pending.status == "review_required" and pending.current is None and pending.history == (step.current,)

    repack = load_workbook(BytesIO(initial_bytes))
    repack.properties.title = "Same readings repackaged"
    upload(electrical, ("measured-cr.xlsx", _bytes(repack)))
    row, denied = _sign(electrical)
    assert denied["saved"] == 0 and any("prior round" in issue for issue in row["issues"])

    retest = load_workbook(BytesIO(initial_bytes))
    for cell, value in {"D6": 21, "E6": 22.4, "F6": 23.8}.items():
        retest["CR"][cell] = value
    upload(electrical, ("measured-cr.xlsx", _bytes(retest)))
    row, signed = _sign(electrical)
    assert row["status"] == "ready" and signed["saved"] == 1
    current = _results(lab)
    assert current.steps[0].status == "pass"
    assert current.steps[0].current.completion_id
    assert current.steps[0].history == (step.current,)
    assert current.steps[0].current.source_sha256 != step.current.source_sha256

    manage(electrical, "request", ["2"], reason="Check one more execution.")
    pending_pass = _results(lab).steps[0]
    assert pending_pass.status == "review_required" and pending_pass.current is None
    assert pending_pass.history == (step.current, current.steps[0].current)
    manage(electrical, "cancel", ["2"], reason="Keep the confirmed current round.")
    assert _results(lab).fingerprint == current.fingerprint


def test_cr_missing_actual_current_or_voltage_cannot_enter_current_record(electrical, lab):
    data = _cr_book(lab)
    book = load_workbook(BytesIO(data))
    book["CR"]["C2"] = "Specified Current Unit:A"
    upload(electrical, ("measured-cr.xlsx", _bytes(book)))
    _, declined = _sign(electrical)
    assert declined["saved"] == 0
    missing = _results(lab).steps[0]
    assert missing.status == "missing_data" and missing.current is None

    book = load_workbook(BytesIO(data))
    book["CR"]["D6"] = None
    upload(electrical, ("measured-cr.xlsx", _bytes(book)))
    _, declined = _sign(electrical)
    assert declined["saved"] == 0
    missing = _results(lab).steps[0]
    assert missing.status == "missing_data" and missing.current is None


def test_cr_does_not_approve_evidence_assigned_before_the_retest_request(electrical, lab):
    initial = _cr_book(lab)
    upload(electrical, ("measurements.xlsx", initial))
    _, signed = _sign(electrical)
    assert signed["saved"] == 1
    previous = _results(lab).steps[0].current
    ok(electrical.post(TESTED, json=group_command(electrical, 0)))

    assigned = load_workbook(BytesIO(initial))
    assigned["CR"]["D6"] = 42
    upload(electrical, ("measurements.xlsx", _bytes(assigned)))
    current = review(electrical)
    row, = current["rows"]
    edit = choice(row, verify_scope=True, reason="Reviewed the assignment from the original file.")
    preview = ok(electrical.post(BASE + "/preview", json=command(current, [edit])))
    receipt = ok(electrical.post(BASE + "/review", json=command(preview, [edit])))
    assert receipt["saved"] == 1

    finish(electrical, "2")
    row, denied = _sign(electrical)
    assert denied["saved"] == 0
    assert any("saved before the retest request" in issue for issue in row["issues"])
    assert _results(lab).steps[0].current is None
    assert _results(lab).steps[0].history == (previous,)
