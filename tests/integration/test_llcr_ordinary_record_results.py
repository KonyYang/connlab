"""Ordinary outputs use the same checked authority as the real Worksheet routes."""

from backend.api.dependencies import _llcr_record_results_reader
from tests.integration.test_llcr_retest import TESTED, _edit, finish, group_command, manage
from tests.integration.test_measurement_resistance import (
    BASE, MATRIX, _plan, choice, command, electrical, lab, ok, readings, review, upload,
)


def _results(lab):
    with lab["factory"]() as db:
        return _llcr_record_results_reader(db, lab["settings"])("P1", MATRIX)


def _sign_step(client, token):
    view = review(client)
    row = next(row for row in view["rows"] if row["step_token"] == token)
    edit = choice(row, verify_scope=True, reason="Checked the exact specimens and original readings.")
    preview = ok(client.post(BASE + "/preview", json=command(view, [edit])))
    signed = ok(client.post(BASE + "/confirm", json=command(preview, [edit], [row["id"]])))
    assert signed["saved"] == 1, signed["skipped"]


def test_ordinary_llcr_records_use_the_verified_current_run_and_keep_initial_failure(electrical, lab):
    _plan(lab)
    planned = _results(lab)
    assert [step.status for step in planned.steps] == ["not_measured", "not_measured"]
    assert not planned.has_content

    original = readings(initial=.412)
    upload(electrical, ("llcr.xlsx", original))
    assert {step.status for step in _results(lab).steps} == {"review_required"}
    _sign_step(electrical, "2")
    _sign_step(electrical, "6")
    first = _results(lab)
    initial, final = first.steps
    assert (initial.status, final.status) == ("fail", "pass")
    assert initial.current.source_file == "llcr.xlsx"
    failure = next(reading for reading in initial.current.readings if reading.outcome == "fail")
    assert (failure.sample_id, failure.point_id, failure.value) == ("2#", "1", "0.412")
    assert "0.3" in failure.criterion
    assert dict(failure.source_cells)["value"] == "E10"
    assert initial.current.confirmed_by == "Engineer"
    assert first.fingerprint != planned.fingerprint

    ok(electrical.post(TESTED, json=group_command(electrical, 0)))
    manage(electrical, "request", ["2", "6"], reason="Check the next execution round.")
    failed, passing = _results(lab).steps
    assert failed.status == "fail" and failed.current == initial.current
    assert passing.status == "review_required" and passing.current is None
    assert passing.history == (final.current,)
    manage(electrical, "cancel", ["2", "6"], reason="Keep the recorded execution.")
    assert _results(lab).fingerprint == first.fingerprint
    finish(electrical, "2")
    pending = _results(lab).steps[0]
    assert pending.status == "review_required" and pending.current is None
    assert pending.history == (initial.current,)
    fresh = _edit(original, D10=.075, E10=.084, F10=.093)
    upload(electrical, ("llcr.xlsx", fresh))
    _sign_step(electrical, "2")
    result = _results(lab)
    assert result.steps[0].status == "pass"
    assert result.steps[0].current.completion_id
    assert result.steps[0].current.source_sha256 != initial.current.source_sha256
    assert result.steps[0].history == (initial.current,)
    assert result.fingerprint != first.fingerprint


def test_ordinary_llcr_record_marks_missing_raw_cells_without_a_verdict(electrical, lab):
    _plan(lab)
    uploaded = upload(electrical, ("llcr.xlsx", _edit(readings(), E10=None)))
    diagnosis = [(row.get("step_token"), row["target_id"], row["issues"]) for row in uploaded["rows"]]
    missing, other = _results(lab).steps
    assert missing.status == "missing_data" and missing.current is None, diagnosis
    assert other.status == "review_required" and other.current is None
