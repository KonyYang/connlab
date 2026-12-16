"""Electrical import at the workbook and professional review interfaces."""
from dataclasses import replace

import pytest

from backend.domain import measurement_import as review
from backend.domain.temperature_data import WorkbookTable


def sample(*, condition="500 VDC 2 minutes", value=">0.5", dwv=800, note="",
           dwv_condition="1500 VAC 1min", pair="A&B", units=("GΩ", "µA")):
    return WorkbookTable("IR.xlsx", ("Group 2",), "Group 2", (
        ("Item/Process: Group 2 IR&DWV-Step 10(a)", None, "Request No.: DL-2026-07-013"),
        ("Remarks: " + note,),
        ("1. IR testing/ 1# " + condition, None, "2. DWV testing/ 1# " + dwv_condition),
        ("UNITS", *units),
        ("SAMPLE ID", "1#", "1#"),
        (pair, value, dwv),
        ("Min",),
    ))


def target(metric="ir", **kw):
    return dict({
        "test_item": "Insulation Resistance" if metric == "ir" else "Dielectric Withstanding Voltage",
        "condition": "500VDC 120s" if metric == "ir" else "1500 VAC, 60s",
        "requirement": "≥500 MΩ" if metric == "ir" else
                       "No evidence of arc-over, insulation breakdown, or leakage current >1mA",
        "samples": "1", "sample_note": "", "pairs": ["A&B"], "group_label": "2",
        "step_token": "10(a)", "description": "", "method": "",
    }, **kw)


def test_combined_record_preserves_stage_censored_units_trace_and_separate_dwv_observation():
    data = review.extract([sample()])
    ir, dwv = data["blocks"]
    assert [ir["metric"], dwv["metric"]] == ["ir", "dwv"]
    assert ir["stage"] == "Step 10(a)"
    assert ir["records"][0]["source_cells"]["value"] == "B6"
    assert ir["records"][0]["raw_value"] == ">0.5"
    assert ir["records"][0]["value"] == "500"
    assert review.evaluate(ir, target(), {})["suggested"] == "pass"
    missing = review.evaluate(dwv, target("dwv"), {})
    assert missing["needs_observation"] and missing["suggested"] == "pending"
    confirmed = review.evaluate(dwv, target("dwv"), {"observation": "no_breakdown"})
    assert confirmed["suggested"] == "pass" and not confirmed["issues"]


@pytest.mark.parametrize(("value", "condition", "requirement", "expected"), [
    (">0.5", "500 VDC 120 s", ">500 MΩ", "pass"),
    ("≥0.5", "500 VDC 120 s", ">500 MΩ", "pending"),
    ("<0.5", "500 VDC 120 s", "500MΩ minimum", "fail"),
    ("<0.52", "500 VDC 120 s", "≥500MΩ", "pending"),
    (0.46, "500 VDC 120 s", "≥500 MΩ", "fail"),
    (0.7, "500 VAC 120 s", "≥500 MΩ", "pending"),
    (0.7, "500 VDC 10 s", "≥500 MΩ", "pending"),
    (0.7, "500 VDC 120 s", "Power ≥500MΩ, Signal ≥1 GΩ", "pending"),
    (0.7, "500 VDC 120 s", "≥500 mΩ", "pending"),
    (None, "500 VDC 120 s", "≥500 MΩ", "pending"),
])
def test_ir_bounds_waveform_duration_and_explicit_limit(value, condition, requirement, expected):
    ir = review.extract([sample(value=value)])["blocks"][0]
    result = review.evaluate(ir, target(condition=condition, requirement=requirement), {"verify_scope": True})
    assert result["suggested"] == expected
    assert bool(result["issues"]) == (expected == "pending")


def legacy_sheet(group="6b"):
    return WorkbookTable("record.xlsx", ("Group 6b ",), "Group 6b ", (
        ("Item/Process: IR DWV testing", None, "Request No.: DL-2026-07-013"),
        ("DWV: Power Pin 3800VDC, Signal Pin 1000VDC, 1minute",),
        ("UNITS", "nA", "nA"),
        ("SAMPLE ID", f"Group {group}-#4", f"Group {group}-#5"),
        ("P1&PE", 1.8, 0),
        ("S1&S4", 0, 3),
        ("Min",),
    ))


def test_legacy_pair_voltages_and_sample_allocation_are_verified_independently():
    dwv, = review.extract([legacy_sheet()])["blocks"]
    assert [r["voltage_v"] for r in dwv["records"]] == ["3800", "3800", "1000", "1000"]
    assert {r["condition_locator"] for r in dwv["records"]} == {"Group 6b !A2"}
    planned = dict(group_label="6b", samples="2", pairs=["P1&PE", "S1&S4"],
                   condition="Power Pin 3800 VDC, Signal Pin 1000 VDC, 60 s")
    choice = {"observation": "no_breakdown"}
    assert review.evaluate(dwv, target("dwv", **planned), choice)["needs_scope"]
    choice["verify_scope"] = True
    confirmed = review.evaluate(dwv, target("dwv", **planned), choice)
    assert not confirmed["issues"] and confirmed["suggested"] == "pass"
    for key, wrong in (("samples", "3"), ("pairs", ["P1&PE"]), ("condition", "3800VDC 60s"),
                       ("sample_note", "未测"), ("condition", "Power Pin 3800VAC, Signal Pin 1000VDC, 60s")):
        assert review.evaluate(dwv, target("dwv", **{**planned, key: wrong}), choice)["suggested"] == "pending"
    wrong_group, = review.extract([legacy_sheet("6a")])["blocks"]
    assert review.evaluate(wrong_group, target("dwv", **planned), choice)["suggested"] == "pending"


def test_bound_without_comparator_and_missing_point_list_require_explicit_review():
    ir = review.extract([sample()])["blocks"][0]
    for planned in (target(requirement="500 MΩ"), target(pairs=[])):
        assert review.evaluate(ir, planned, {})["suggested"] == "pending"
        assert review.evaluate(ir, planned, {"verify_scope": True})["suggested"] == "pass"
    assert review.evaluate(ir, target(samples="3+3"), {"verify_scope": True})["suggested"] == "pending"


@pytest.mark.parametrize(("note", "current", "observation", "limit", "expected"), [
    ("breakdown", 300, "no_breakdown", "No breakdown, leakage ≤1mA", "pending"),
    ("flashover", 300, "no_breakdown", "No breakdown or flashover", "pending"),
    ("arc-over during test", 300, "no_breakdown", "No breakdown or flashover", "pending"),
    ("no breakdown", 300, "", "No breakdown or flashover", "pending"),
    ("no breakdown or flashover", 300, "", "No breakdown or flashover", "pass"),
    ("No breakdown", 300, "breakdown", "1 mA maximum; no breakdown", "pending"),
    ("", 300, "breakdown", "No breakdown or flashover", "fail"),
    ("", 1000, "no_breakdown", "No breakdown, leakage current <1 mA", "fail"),
    ("", 1000, "no_breakdown", "No breakdown, leakage current ≤1 mA", "pass"),
    ("", 1001, "no_breakdown", "No evidence of arc-over, insulation breakdown, or leakage current >1mA", "fail"),
    ("", "<1100", "no_breakdown", "No breakdown, leakage ≤1 mA", "pending"),
    ("", 0, "no_breakdown", "1 mA maximum; no breakdown", "pass"),
    ("", None, "no_breakdown", "No breakdown, leakage ≤1 mA", "pending"),
    ("", 300, "no_breakdown", "No breakdown and no discontinuity >1us", "pending"),
    ("", 300, "no_breakdown", "Power current ≤1mA, Signal current ≤0.1mA", "pending"),
    ("Test not performed", 300, "no_breakdown", "No evidence of arc-over, insulation breakdown, or leakage current >1mA", "pending"),
])
def test_dwv_requires_consistent_leakage_and_observation(note, current, observation, limit, expected):
    block = review.extract([sample(note=note, dwv=current)])["blocks"][1]
    decision = review.evaluate(block, target("dwv", requirement=limit),
                               {"observation": observation, "verify_scope": True})
    assert decision["suggested"] == expected
    assert bool(decision["issues"]) == (expected == "pending")
    if expected != "pending":
        assert decision["observation"] == (observation or "no_breakdown")


@pytest.mark.parametrize("defect", ["unit", "sample", "column", "unmarked"])
def test_missing_headers_are_reported_without_blocking_independent_blocks(defect):
    rows = list(sample().rows)
    if defect == "unit":
        rows[3] = ("UNITS", "mΩ", "µA")
    elif defect == "sample":
        rows[4] = ("SAMPLE ID", None, "1#")
    elif defect == "column":
        rows[3] = ("UNITS", None, "µA")
        rows[4] = ("SAMPLE ID", None, "1#")
    else:
        rows[3] = ("HEADER", "GΩ", "µA")
    data = review.extract([replace(sample(), rows=tuple(rows)), legacy_sheet()])
    assert any("Group 2" in warning for warning in data["warnings"])
    assert not next(b for b in data["blocks"] if b["sheet_name"] == "Group 6b ")["issues"]
    if defect == "column":
        block = next(b for b in data["blocks"] if b["sheet_name"] == "Group 2")
        assert any("B6" in issue for issue in block["issues"])


def test_second_units_header_without_a_new_title_cannot_replace_a_block():
    original = sample()
    data = review.extract([replace(original, rows=original.rows + original.rows[3:])])
    assert len({b["block_id"] for b in data["blocks"]}) == len(data["blocks"])
    assert data["warnings"] and all(b["issues"] for b in data["blocks"])


def test_numbers_beyond_last_unit_column_require_review():
    original = sample()
    rows = list(original.rows)
    rows[5] += (0,)
    blocks = review.extract([replace(original, rows=tuple(rows))])["blocks"]
    assert all(any("D6" in issue for issue in b["issues"]) for b in blocks)


def test_record_specifications_are_not_observations_and_cannot_supersede_matrix_limits():
    text = "IR Requirement: ≥0.7 GΩ\nDWV Requirement: No breakdown"
    ir, dwv = review.extract([sample(note=text, value=0.8)])["blocks"]
    assert review.evaluate(ir, target(), {"verify_scope": True})["suggested"] == "pending"
    assert review.evaluate(ir, target(requirement="≥700 MΩ"), {})["suggested"] == "pass"
    assert not dwv["breakdown_sources"]
    assert review.evaluate(dwv, target("dwv", requirement="No breakdown"), {})["needs_observation"]


def test_review_reason_and_sample_identity_must_not_indicate_missing_execution():
    original = sample()
    ir = review.extract([original])["blocks"][0]
    assert review.evaluate(ir, target(), {"reason": "未执行测试"})["suggested"] == "pending"
    rows = list(original.rows)
    rows[4] = ("SAMPLE ID", "Not tested", "1#")
    rows[2] = ("IR: 500VDC 120s",)
    ir = review.extract([replace(original, rows=tuple(rows))])["blocks"][0]
    assert review.evaluate(ir, target(), {"verify_scope": True})["suggested"] == "pending"


def test_unit_cannot_reclassify_explicit_test_or_override_incompatible_matrix():
    original = sample()
    rows = list(original.rows)
    rows[0] = ("Item/Process: Group 2 DWV-Step 10(a)",)
    ir = review.extract([replace(original, rows=tuple(rows))])["blocks"][0]
    assert review.evaluate(ir, target(), {"verify_scope": True})["suggested"] == "pending"
    ir = review.extract([original])["blocks"][0]
    assert review.evaluate(ir, target(test_item="LLCR"), {"verify_scope": True})["suggested"] == "pending"


def test_generated_specimen_specific_power_and_signal_conditions():
    condition = "Power Pin 3800VDC, Signal Pin 1000VDC, 1minute"
    table = sample(pair="P1&PE", dwv_condition=condition)
    rows = list(table.rows)
    rows.insert(-1, ("S2&S3", 0.8, 700))
    dwv = review.extract([replace(table, rows=tuple(rows))])["blocks"][1]
    planned = target("dwv", condition=condition, pairs=["P1&PE", "S2&S3"])
    assert review.evaluate(dwv, planned, {"observation": "no_breakdown"})["suggested"] == "pass"


@pytest.mark.parametrize(("planned", "as_run", "decision"), [
    ("500.5 VDC 120s", "5 VDC 120s", "pending"),
    ("500.0 VDC 120s", "500 VDC 120s", "pass"),
    ("500.5 VDC 120s", "500.5 VDC 120s", "pass"),
    ("1. IR testing/ 1# 500.5 VDC 120s", "500.5 VDC 120s", "pass"),
])
def test_decimal_voltage_is_never_a_list_marker(planned, as_run, decision):
    ir = review.extract([sample(condition=as_run)])["blocks"][0]
    result = review.evaluate(ir, target(condition=planned), {"verify_scope": True})
    assert result["suggested"] == decision


def test_separate_request_value_stays_in_its_own_block():
    original = sample()
    rows = [a + (None,) * (5 - len(a)) + b for a, b in zip(original.rows, original.rows, strict=True)]
    rows[0] = (rows[0][0], None, "Request No.:", None, "DL-2026-09-001", *rows[0][5:])
    imported = review.extract([replace(original, rows=tuple(rows))])
    assert len(imported["blocks"]) == 4
    for block in imported["blocks"]:
        labels = " ".join(block["project_labels"])
        first = block["anchor"] == "A1"
        assert ("DL-2026-09-001" in labels) == first
        assert ("DL-2026-07-013" in labels) != first


@pytest.mark.parametrize("note", ["Fail", "IR result: FAIL", "IR Requirement: ≥0.8 GΩ\nIR Requirement: ≥0.5 GΩ"])
def test_an_earlier_conflict_in_a_record_is_not_overridden_by_later_passing_data(note):
    ir, dwv = review.extract([sample(note=note, value=0.7)])["blocks"]
    check = review.evaluate(ir, target(pairs=[]), {"verify_scope": True})
    assert check["suggested"] == "pending" and not check["can_verify"]
    if note.startswith("IR"):
        assert review.evaluate(dwv, target("dwv"), {"observation": "no_breakdown"})["suggested"] == "pass"


@pytest.mark.parametrize("defect", ["missing units", "missing sample row", "no readable units"])
def test_incomplete_second_sheet_area_blocks_only_the_affected_group_and_metric(defect):
    first = sample()
    second = list(first.rows)
    second[0] = ("Item/Process: Group 2 IR-Step 10(a)",)
    if defect == "missing units":
        second[3] = ()
    elif defect == "missing sample row":
        second[4] = ()
    else:
        second[3] = ("UNITS", "mΩ")
    independent = list(first.rows)
    independent[0] = ("Item/Process: Group 3 IR&DWV-Step 10(a)",)
    data = review.extract([replace(first, rows=first.rows + tuple(second + independent))])
    ir, dwv, other_ir, other_dwv = data["blocks"]
    assert data["warnings"]
    assert review.evaluate(ir, target(), {})["suggested"] == "pending"
    assert not dwv["issues"] and not other_ir["issues"] and not other_dwv["issues"]


@pytest.mark.parametrize(("reading", "note", "observed", "allow"), [
    (200, "", "", True), (200, "No breakdown", "", True),
    (200, "breakdown", "", False), (200, "breakdown", "no_breakdown", False),
    (200, "", "breakdown", False), (200, "Fail", "", False),
    (None, "", "", False), (1001, "", "", False), ("<1100", "", "", False),
])
def test_scope_and_declaration_require_sound_records_not_each_other(reading, note, observed, allow):
    block = review.extract([sample(note=note, dwv=reading)])["blocks"][1]
    result = review.evaluate(block, target("dwv", pairs=[]), {"observation": observed})
    assert result["can_verify"] is allow and result["can_declare"] is allow
    assert result["suggested"] == "pending"


@pytest.mark.parametrize("value", ["1e99999", "0.1e-9999", "9"*400])
def test_out_of_range_numeric_text_cannot_be_signed_or_expand_into_draft(value):
    blocks=review.extract([sample(value=value)])["blocks"]
    ir=next(b for b in blocks if b["metric"]=="ir")
    evaluated=review.evaluate(ir,target(),{"verify_scope": True})
    assert evaluated["suggested"]=="pending" and len(evaluated["summary"])<16384
    assert not next(b for b in blocks if b["metric"]=="dwv")["issues"]


def combination_block(ids):
    sheet = sample()
    columns = len(ids)
    rows = (("Item/Process: Group 2 IR-Step 10(a)",), ("IR: 500 VDC 120 s",),
            ("UNITS", *["GΩ"] * columns), ("SAMPLE ID", *("Group 2-" + sn for sn in ids)),
            ("A&B", *[1] * columns), ("Min",))
    return review.extract([replace(sheet, rows=rows)])["blocks"][0]


@pytest.mark.parametrize(("quantity", "segment", "ids"), [
    ("3+2", 2, ["#4", "#5"]), ("2+3", 1, ["#4", "#5"]),
    ("3+3", 2, ["#4", "#5", "#6"]), ("3+3", 1, ["#1", "#2", "#3"]),
    ("1+1", 2, ["#2"]),
])
def test_combo_requires_the_actual_assignment_not_a_count_or_a_checkbox(quantity, segment, ids):
    ir = combination_block(ids)
    plan = target(samples=quantity)
    choice = dict(allocation=segment, specimens=ids, verify_scope=True)
    for change in ({"verify_scope": False}, {"allocation": 0}, {"allocation": 3},
                   {"specimens": []}, {"specimens": [*ids[:-1], "#99"]}, {"specimens": ids + ids}):
        assert review.evaluate(ir, plan, choice | change)["suggested"] == "pending"
    assert review.evaluate(ir, plan, {"verify_scope": True})["suggested"] == "pending"
    checked = review.evaluate(ir, plan, choice)
    assert checked["sample_ids"] == ids and checked["allocations"] == list(map(int, quantity.split("+")))
    assert checked["suggested"] == "pass"


@pytest.mark.parametrize(("quantity", "segment", "expected"), [
    ("3+2", 1, ["#4", "#5"]), ("2+3", 2, ["#4", "#5"]),
    ("3+3", 2, ["#4", "#5", "#6"]), ("3+2", 2, ["#1", "#2"]),
    ("3+2", 2, ["#4", "#4"]), ("2", 1, ["#4", "#5"]),
])
def test_combo_explicit_wrong_or_incomplete_coverage_never_passes(quantity, segment, expected):
    ir = combination_block(["#4", "#5"])
    result = review.evaluate(ir, target(samples=quantity),
                             dict(allocation=segment, specimens=expected, verify_scope=True))
    assert result["suggested"] == "pending" and not result["can_verify"]


@pytest.mark.parametrize(("value", "warn"), [(1200, True), (">1000", True), (1000, False),
                                            ("<1200", False), ("≥1000", False), (None, False)])
def test_known_limit_breach_remains_visible_while_observation_is_missing(value, warn):
    dwv = review.extract([sample(dwv=value)])["blocks"][1]
    result = review.evaluate(dwv, target("dwv"), {})
    assert result["suggested"] == "pending" and result["needs_observation"]
    assert bool(result["limit_warning"]) is warn
    if warn:
        assert "≤ 1 mA" in result["limit_warning"] and "C6" in result["limit_warning"]
        assert ("1.2 mA" if value == 1200 else ">1 mA") in result["limit_warning"]
        assert not result["can_declare"]
        assert review.evaluate(dwv, target("dwv"), {"observation": "no_breakdown"})["suggested"] == "fail"
