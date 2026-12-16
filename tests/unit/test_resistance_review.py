"""The Chapter 6 review contract, with engineering comparisons before display rounding."""
import pytest

from backend.application.report_authoring.measurement_sources import project_mismatch
from backend.domain.resistance_evidence import extract_measurements
from backend.domain.resistance_import import extract_resistance
from backend.domain.resistance_review import evaluate_resistance
from tests.unit.test_measurement_import import sample
from tests.unit.test_resistance_import import raw, sheet, summary


def plan(**changes):
    return dict(
        group_label="D", step_token="2", stage_index=0, stage_count=2, test_item="LLCR",
        description="Initial LLCR", condition="20mV max, 100mA max", requirement="Initial ≤0.30mΩ",
        samples="3", method="", sample_note="", expected_points={"P": ["1"]}, point_issues=[],
    ) | changes


def reading(value, sn="1#", point="1", category="Power", **changes):
    return dict(
        value=value, corrected_value=value, unit="mΩ", source_unit="mΩ", raw_value=value,
        source_cells={"value": "D13", "baseline": ""}, sheet_name="P", category=category,
        sample_id=sn, pair=point, quantity="absolute", missing=False,
    ) | changes


def evidence(**changes):
    return dict(
        metric="llcr", group="D", sheet_name="P", stage="Initial LLCR", stage_index=0,
        conditions={"P!F5": "20mV max,100mA max"},
        specifications={"P!F6": "Initial: ≤0.30mΩ; After test: ≤0.45mΩ"},
        issues=[], records=[reading("0.0767"), reading("0.0794", "2#"), reading("0.0746", "3#")],
        quantity="absolute", categories=["Power"],
    ) | changes


def test_018_group_d_text_and_appendix_derive_from_the_same_unrounded_readings():
    review = evaluate_resistance(evidence(), plan(), {})
    assert review["suggested"] == "pass", review["issues"]
    assert review["summary"] == review["preview"] == "Initial ≤0.079mΩ"
    [row] = review["statistics"]
    assert [row[key] for key in ("min", "max", "average", "stdev")] == ["0.075", "0.079", "0.077", "0.002"]

    final = evidence(stage_index=1, stage="Final LLCR", records=[
        reading("0.126"), reading("0.198", "2#"), reading("0.108", "3#"),
    ])
    target = plan(stage_index=1, description="Final LLCR", step_token="6", requirement="After ≤0.45mΩ")
    review = evaluate_resistance(final, target, {})
    assert review["suggested"] == "pass", review["issues"]
    assert review["summary"] == "Final ≤0.198mΩ"
    [row] = review["statistics"]
    assert [row[key] for key in ("min", "max", "average", "stdev")] == ["0.108", "0.198", "0.144", "0.048"]


@pytest.mark.parametrize(("value", "limit", "outcome"), [
    ("0.3", "≤0.3mΩ", "pass"), ("0.3", "<0.3mΩ", "fail"), ("0.30001", "≤300µΩ", "fail"),
    ("0.30001", "<0.00031Ω", "pass"), ("0.3", "≤0.3MΩ", "pending"),
])
def test_rounded_display_value_is_never_the_limit_comparison(value, limit, outcome):
    source = evidence(records=[reading(value)], specifications={})
    review = evaluate_resistance(source, plan(requirement=limit, samples="1"), {"verify_scope": True})
    assert review["suggested"] == outcome, review
    assert review["statistics"][0]["max"] == "0.300"
    assert review["statistics"][0]["stdev"] == "0.000"
    if outcome == "fail":
        assert value in review["limit_warning"] and "D13" in review["limit_warning"]


@pytest.mark.parametrize("change", [
    {"expected_points": {}},
    {"expected_points": {"HP": ["1"], "Signal": ["S1"]}},
    {"expected_points": {"P": ["P1", "P2"]}},
    {"expected_points": {"P": ["1", "P1"]}},
    {"expected_points": {"P": ["1"], "Power": ["1"]}},
    {"point_issues": ["No confirmed scope for this stage."]},
    {"samples": "4"}, {"sample_note": "Only 2 of 3 pcs tested"},
    {"condition": "未执行测试"},
])
def test_review_cannot_complete_a_missing_category_point_or_specimen(change):
    review = evaluate_resistance(evidence(), plan(**change), {"verify_scope": True})
    assert review["suggested"] == "pending" and not review["can_verify"]
    assert review["preview"] and review["issues"]


@pytest.mark.parametrize("change", [
    {"records": [reading("0.1"), reading("0.2", point="P1"), reading("0.1", "2#")]},
    {"records": [reading("0.1"), reading("0.1", "2#", "P2"), reading("0.1", "3#")]},
    {"records": [reading("0.1", "Group A-#1"), reading("0.1", "2#"), reading("0.1", "3#")]},
    {"records": [reading("-0.01"), reading("0.1", "2#"), reading("0.1", "3#")]},
    {"records": [reading(None), reading("0.1", "2#"), reading("0.1", "3#")]},
    {"records": [reading("0.1", unit="MΩ"), reading("0.1", "2#"), reading("0.1", "3#")]},
    {"categories": ["Power", "Signal"]}, {"issues": ["Stage differs from Summary!B3"]},
    {"group": "A"}, {"stage": "Final LLCR"},
])
def test_bad_or_duplicate_data_cannot_be_resolved_by_scope_attestation(change):
    review = evaluate_resistance(evidence(**change), plan(), {"verify_scope": True})
    assert review["suggested"] == "pending" and review["issues"]


def test_combined_assignment_uses_explicit_specimens_and_same_category_prefix():
    records = [reading("0.1", sn, point="P1") for sn in ("#4", "#5", "#6")]
    source, target = evidence(records=records), plan(samples="2+3", expected_points={"P": ["1"]})
    draft = evaluate_resistance(source, target, {"verify_scope": True})
    assert draft["suggested"] == "pending" and draft["allocations"] == [2, 3]
    assert draft["sample_ids"] == ["#4", "#5", "#6"] and draft["can_share"]
    choice = dict(allocation=2, specimens=draft["sample_ids"], verify_scope=True)
    for error in ({"allocation": 1}, {"specimens": ["#4", "#5"]}, {"verify_scope": False}):
        assert evaluate_resistance(source, target, choice | error)["suggested"] == "pending"
    signed = evaluate_resistance(source, target, choice)
    assert signed["suggested"] == "pass" and signed["can_share"]


def test_retest_requires_individual_basis_and_review_note_cannot_deny_execution():
    source = evidence(retest=True)
    assert evaluate_resistance(source, plan(), {})["suggested"] == "pending"
    assert evaluate_resistance(source, plan(), {"reason": "Not tested"})["suggested"] == "pending"
    review = evaluate_resistance(source, plan(), {"reason": "Repeat after fixture change"})
    assert review["suggested"] == "pass" and not review["can_share"]


DUAL = ("Initial: Power Pin≤0.25mΩ, Signal Pin≤30mΩ;\n"
        "After test: Power Pin ∆R≤0.25mΩ, Signal Pin ∆R≤10mΩ")


def power_signal(**changes):
    return plan(expected_points={"HP": ["P1"], "S": ["1"]}, samples="1",
                condition="20 mV, 100 mA", requirement=DUAL, stage_count=3) | changes


def follow_up(**changes):
    return power_signal(stage_index=1, step_token="5", description="After Thermal Shock") | changes


def dual_source(delta=False, **changes):
    stages = dict(HP="Power", S="Signal")
    rows = [reading("0.12", point="P1", sheet_name="HP"), reading("13", point="S1", category="Signal", sheet_name="S")]
    if delta:
        rows[0].update(quantity="delta", value="0.12", corrected_value="0.24", raw_value="0.24",
                       baseline_mohm="0.12", source_cells={"value": "D14", "baseline": "D10"})
        rows[1].update(quantity="delta", value="-0.75", corrected_value="12.25", raw_value="12.25",
                       baseline_mohm="13", source_cells={"value": "D34", "baseline": "D10"})
    combined = "20 mV, 100 mA,Power ≤0.25mΩ, Signal ≤30mΩ;\nAfter test: Power ΔR ≤0.25 mΩ, Signal ΔR ≤10mΩ"
    return evidence(categories=list(stages.values()), records=rows,
                    conditions={f"{s}!F5": combined for s in stages}, specifications={},
                    stage="After Thermal Shock" if delta else "Initial LLCR", stage_index=int(delta),
                    quantity="delta" if delta else "absolute") | changes


def test_two_categories_require_their_own_limits_and_keep_signed_change():
    first = evaluate_resistance(dual_source(), power_signal(), {})
    assert first["suggested"] == "pass", first
    assert [s["max"] for s in first["statistics"]] == ["0.120", "13.000"]
    after = dual_source(delta=True)
    reviewed = evaluate_resistance(after, follow_up(), {})
    assert reviewed["suggested"] == "pass", reviewed
    assert [s["min"] for s in reviewed["statistics"]] == ["0.120", "-0.750"]
    assert "∆R" in reviewed["summary"] and "Signal" in reviewed["summary"]
    after["records"][1].update(value="10.00001", corrected_value="23.00001", raw_value="23.00001")
    failed = evaluate_resistance(after, follow_up(), {})
    assert failed["suggested"] == "fail" and "Signal" in failed["limit_warning"]


@pytest.mark.parametrize("change", [
    {"requirement": "Initial ≤0.25mΩ"}, {"requirement": "Power ≤0.25mΩ, Signal ≤30mΩ"},
    {"requirement": DUAL.replace("Signal Pin ∆R≤10mΩ", "Signal Pin ∆R≤20mΩ")},
    {"requirement": DUAL.replace("Signal Pin ∆R≤10mΩ", "Signal Pin ∆R≤10mΩ or 12mΩ")},
    {"expected_points": {"HP": ["P1"], "S": ["S1", "S4"]}},
    {"condition": "50mV, 100mA"}, {"delta_r_enabled": False},
])
def test_multi_category_conflicts_cannot_be_overridden_by_review(change):
    review = evaluate_resistance(dual_source(True), follow_up(**change), {"verify_scope": True})
    assert review["suggested"] == "pending", review


@pytest.mark.parametrize("replacement", [
    {"baseline_mohm": None}, {"baseline_mohm": "0.1"}, {"baseline_mohm": "-2"},
    {"source_cells": {"value": "D14", "baseline": ""}}, {"corrected_value": None}, {"quantity": "absolute"},
])
def test_delta_requires_applicable_traceable_initial_measurement(replacement):
    after = dual_source(True)
    after["records"][0].update(replacement)
    review = evaluate_resistance(after, follow_up(), {"verify_scope": True})
    assert review["suggested"] == "pending" and review["issues"]


@pytest.mark.parametrize("change", [
    {"condition": "20mV max, 200mA max"}, {"requirement": "Initial ≤0.20mΩ"},
    {"requirement": "Final ≤0.30mΩ"}, {"requirement": "Initial ΔR ≤0.30mΩ"},
])
def test_explicit_workbook_condition_requirement_and_quantity_are_not_advisory(change):
    review = evaluate_resistance(evidence(), plan(**change), {"verify_scope": True})
    assert review["suggested"] == "pending" and review["issues"]


def test_absolute_later_stage_does_not_become_delta_when_delta_support_is_available():
    target = plan(stage_index=1, step_token="6", description="Final LLCR", delta_r_enabled=True,
                  requirement="Initial ≤0.20mΩ; After ≤0.35mΩ")
    source = evidence(stage_index=1, stage="Final LLCR", specifications={})
    review = evaluate_resistance(source, target, {})
    assert review["suggested"] == "pass" and "∆R" not in review["summary"]


def test_summary_reference_retained_for_preview_without_using_cached_result():
    source = evidence(statistics=[{"category": "Power", "sheet_name": "P", "anchor": "B13",
                                   "summary_cells": {"min": "Summary!C6", "max": "Summary!D6",
                                                     "average": "Summary!E6", "stdev": "Summary!F6"}}])
    review = evaluate_resistance(source, plan(), {})
    assert "Summary!" in review["statistics"][0]["source"]


def cr_source(**changes):
    power = reading("0.15", point="P1", sheet_name="CR", raw_value="21", source_unit="mV", current_a="140",
                    current_source="measured", source_cells={"value": "D4", "current": "E8"})
    signal = reading("19.66", point="S7", category="Signal", sheet_name="CR", raw_value="0.01966", source_unit="V",
                     current_a="1", current_source="measured", source_cells={"value": "H4", "current": "H8"})
    return evidence(stage="CR", metric="cr", categories=["Power", "Signal"], conditions={}, specifications={},
                    records=[power, signal]) | changes


def cr_plan(**changes):
    return plan(test_item="Contact Resistance", stage_count=1, description="CR", samples="1",
                expected_points={"HP": ["1"], "S": ["7"]}, condition="Power 140A, Signal 1A",
                requirement="Power Pin ≤0.25mΩ, Signal Pin ≤30mΩ") | changes


@pytest.mark.parametrize("condition", ["Power 140A, Signal 1A", "140A per Power Pin, 1A per Signal Pin"])
def test_derived_cr_checks_both_actual_currents_and_voltage_units(condition):
    target = cr_plan(condition=condition)
    review = evaluate_resistance(cr_source(), target, {})
    assert review["suggested"] == "pass", review
    assert "Power CR ≤0.150mΩ" in review["summary"] and "Signal CR ≤19.660mΩ" in review["summary"]


@pytest.mark.parametrize("change", [
    {"current_source": "specified"}, {"current_source": "template"}, {"current_a": "0"}, {"current_a": None},
    {"current_a": "100"}, {"source_cells": {"value": "D4"}}, {"source_unit": "mA"}, {"raw_value": "25"},
    {"value": "0.14"}, {"bulk_value": "1"},
])
def test_cr_requires_traceable_actual_current_and_matching_u_over_i(change):
    source = cr_source()
    source["records"][0].update(change)
    review = evaluate_resistance(source, cr_plan(), {"verify_scope": True})
    assert review["suggested"] == "pending", review


@pytest.mark.parametrize("condition", ["", "140A", "Signal 140A, Power 1A", "140A max", "Power 140A, Signal 1mA"])
def test_missing_or_contradictory_per_channel_cr_conditions_need_review(condition):
    review = evaluate_resistance(cr_source(), cr_plan(condition=condition), {"verify_scope": True})
    assert review["suggested"] == "pending", review


def test_cr_uses_bulk_corrected_voltage_and_measured_current_before_limit_comparison():
    power = cr_source()["records"][0]
    power.update(raw_value="36", bulk_value="1", value="0.25", corrected_value="0.25")
    source = cr_source(categories=["Power"], records=[power])
    target = cr_plan(expected_points={"HP": ["1"]}, condition="140A", requirement="≤0.25mΩ")
    assert evaluate_resistance(source, target, {})["suggested"] == "pass"
    power.update(raw_value="36.00014", value="0.250001", corrected_value="0.250001")
    failed = evaluate_resistance(source, target, {})
    assert failed["suggested"] == "fail" and "0.250001" in failed["limit_warning"]


@pytest.mark.parametrize(("source", "change"), [
    ({"stage": "After Thermal Shock"}, {"description": "After Damp Heat", "stage_index": 1, "stage_count": 3}),
    ({"stage": "After Thermal Shock"}, {"description": "Initial LLCR"}),
    ({"stage": "After Thermal Shock"}, {"description": "After Thermal Shock", "stage_index": 1,
                                         "stage_count": 3, "requirement": "Final ≤0.30mΩ"}),
    ({"stage": "Final LLCR"}, {"stage_count": 1, "description": "Initial LLCR"}),
    ({"stage": "Initial LLCR"}, {"description": "Final LLCR"}),
    ({"stage": "Initial LLCR"}, {"description": "Initial ΔR"}),
    ({"stage": "Initial LLCR"}, {"condition": "0 mV, 0 mA"}),
    ({"stage": "Initial LLCR"}, {"expected_points": {"Power": [""]}}),
])
def test_stage_conflicts_and_invalid_conditions_do_not_yield_an_actionable_result(source, change):
    review = evaluate_resistance(evidence(**source, specifications={}, conditions={}),
                                 plan(requirement="≤0.30mΩ") | change, {"verify_scope": True})
    assert review["suggested"] == "pending" and review["issues"]
    assert "≤" not in review["preview"] and review["preview"].startswith("Partial")


def test_missing_or_duplicate_readings_are_explicitly_partial_in_both_views():
    source = evidence()
    source["records"][2]["value"] = None
    review = evaluate_resistance(source, plan(), {})
    assert review["suggested"] == "pending" and review["issues"]
    assert "≤" not in review["summary"] and review["preview"].startswith("Partial")
    assert review["statistics"][0]["count"] == 2
    source = evidence(issues=["Repeated point/sample at D239 (S6, 1#)."])
    review = evaluate_resistance(source, plan(), {})
    assert "S6" in review["issues"][0] and review["preview"].startswith("Partial")


def test_aliases_and_contact_resistance_low_level_use_shared_metric_and_point_names():
    target = plan(test_item="Contact Resistance, Low Level", metrics=["llcr"], expected_points={"High Power": ["1"]})
    review = evaluate_resistance(evidence(), target, {})
    assert review["suggested"] == "pass"


@pytest.mark.parametrize("invalid", [
    {"source_unit": "µΩ"}, {"raw_value": "0.07"}, {"corrected_value": "0.07"}, {"bulk_value": "-0.002"},
    {"source_cells": {"value": ""}},
])
def test_llcr_requires_traceable_corrected_measurements(invalid):
    source = evidence()
    source["records"][0].update(invalid)
    review = evaluate_resistance(source, plan(), {"verify_scope": True})
    assert review["suggested"] == "pending" and review["issues"]


def test_llcr_ohms_and_bulk_correction_are_applied_before_comparison():
    record = reading("0.3", raw_value="0.0015", source_unit="Ω", bulk_value="0.0012")
    target = plan(samples="1")
    assert evaluate_resistance(evidence(records=[record]), target, {})["suggested"] == "pass"
    record["bulk_value"] = "0.00119999"
    assert evaluate_resistance(evidence(records=[record]), target, {})["suggested"] == "pending"


@pytest.mark.parametrize(("label", "value"), [
    ("LTR:", "DL-2026-09-031"), ("LTR No.：", "DL-2026-09-031"),
    ("Request No.: DL-2026-09-031", None), ("Request  Number：", "DL-2026-09-031"),
    ("ltr：dl-2026-09-031A2", None),
])
@pytest.mark.parametrize("layout", ["resistance", "voltage", "grid", "summary"])
def test_project_identity_in_merged_and_inline_fields_is_checked_even_after_renaming(layout, label, value):
    if layout == "grid":
        tables = [sheet("CR", [[None, None, label, None, value], [None, None, "Unit(mV)"],
                               [None, None, "No.", "P1", "S7"], [None, None, "1#", 21.1, 19.66], [],
                               [None, None, "Current(A)", "Power:", 140, "Signal:", 1],
                               [None, None, "Unit(mΩ)", "Group 8"]])]
    elif layout == "summary":
        tables = [raw(), sheet("Summary", [[label, None, value], *summary().rows])]
    else:
        voltage = dict(heading="Voltage", unit="mV", A6="Measured Current(A)", B6=10,
                       B10="Initial CR", B14="Final CR") if layout == "voltage" else {}
        tables = [raw(**voltage, D1=label, F1=value, shift=1)]
    blocks = extract_resistance(tables)["blocks"]
    assert blocks
    for block in blocks:
        assert project_mismatch(block, ["renamed.xlsx"], "DL-2026-07-013"), block["project_labels"]
        assert (value or label) in block["project_labels"]


def test_current_project_is_not_invalidated_by_an_unrelated_reference_in_other_metadata():
    current = raw(D1="Request No.: DL-2026-07-013", F1=None, F2="Ref. DL-2026-09-031")
    blocks = extract_resistance([current, summary()])["blocks"]
    assert blocks and not any(project_mismatch(b, ["renamed.xlsx"], "DL-2026-07-013") for b in blocks)


@pytest.mark.parametrize(("stage", "summary_stage"), [
    ("Initial CR", "Initial LLCR"), ("Initial LLCR", "Initial CR"), ("Initial CR", "Initial CR"),
    ("Initial CR", None), ("Step 2 After Thermal Shock", "Step 2 After Thermal Shock"),
    ("Step No. 2: Final LLCR", "Step No. 2: Final LLCR"),
    ("Step 2(a) Initial LLCR", "Step 2(a) Initial LLCR"),
])
def test_explicit_step_cannot_erase_a_conflicting_method_or_treatment(stage, summary_stage):
    tables = [raw(B10=stage)]
    if summary_stage:
        tables.append(summary((summary_stage, "∆R After durability", "Final LLCR")))
    block = extract_resistance(tables)["blocks"][0]
    target = plan(samples="2", expected_points={"P": ["1", "2"]}, stage_count=3)
    review = evaluate_resistance(block, target, {"verify_scope": True})
    assert review["suggested"] == "pending", review
    if "CR" in stage and "LLCR" not in stage or summary_stage == "Initial CR":
        assert block["issues"]


def test_voltage_layout_and_resistance_caption_cannot_be_interchanged():
    grid = raw(heading="Voltage", unit="mV", A6="Measured Current(A)", B6=10,
               B10="Initial CR", B14="Final CR")
    workbook = summary(("Initial LLCR", "After durability", "Final CR"))
    first = extract_resistance((grid, workbook))["blocks"][0]
    assert any("Summary!B3" in warning for warning in first["issues"])


def test_step_number_and_phase_match_together_even_with_a_suffix():
    stage = "Step No. 2(a): Initial LLCR"
    workbook = summary((stage, "∆R After durability", "Final LLCR"))
    first = extract_resistance([raw(B10=stage), workbook])["blocks"][0]
    target = plan(step_token="2(a)", samples="2", expected_points={"P": ["1", "2"]}, stage_count=3)
    assert evaluate_resistance(first, target, {})["suggested"] == "pass"


def test_project_labels_include_other_ids_next_to_the_primary_request():
    current = raw(D1="LTR", E1="DL-2026-07-013", F1="DL-2026-09-031")
    blocks = extract_resistance([current, summary()])["blocks"]
    assert all(project_mismatch(b, ["renamed.xlsx"], "DL-2026-07-013") for b in blocks)


@pytest.mark.parametrize(("requirement", "outcome"), [
    ("Initial ≤0.30mΩ", "pending"), ("After ≤0.45mΩ", "pass"),
])
def test_explicit_step_prefix_does_not_change_the_only_measured_final_stage_limit(requirement, outcome):
    target = plan(stage_count=1, description="LLCR", requirement=requirement)
    source = evidence(stage="Step 2 Final LLCR")
    review = evaluate_resistance(source, target, {})
    assert review["suggested"] == outcome


def _mixed_notes(text, *, header=False):
    cr = sheet("CR", [
        [], [None, None, "Unit(mV)"], [None, None, "No.", "P1", "S7"],
        [None, None, "1#", 21.1, 19.66], [],
        [None, None, "Current(A)", "Power:", 140, "Signal:", 1],
        [None, None, "Unit(mΩ)", "Group 8"], [None, None, None, "Power Pin", "Signal Pin"],
        [None, None, "No.", "P1", "S7"], [None, None, "1#", .15071428571428572, 19.66],
    ])
    notes = [sample(note=text)] if header else [sample(), sheet("Notes", [[text]])]
    return extract_measurements([raw(), summary(), cr, *notes])["blocks"]


@pytest.mark.parametrize(("text", "affected"), [
    ("LLCR failed but IR passed", {"llcr"}),
    ("IR passed but LLCR failed", {"llcr"}),
    ("LLCR failed, insulation resistance passed", {"llcr"}),
    ("LLCR测试失败，IR通过", {"llcr"}),
    ("LLCR failed, IR passed", {"llcr"}),
    ("LLCR failed but CR passed", {"llcr"}),
    ("LLCR passed but CR failed", {"cr"}),
    ("LLCR/IR failed", {"llcr", "ir"}),
    ("LLCR and IR failed", {"llcr", "ir"}),
    ("IR failed but LLCR passed", {"ir"}),
    ("IR测试不合格，LLCR通过", {"ir"}),
    ("DWV breakdown observed but LLCR passed", {"dwv"}),
    ("No LLCR failure observed but IR passed", set()),
    ("Instructions: if LLCR fails, IR must be checked", set()),
])
def test_mixed_notes_preserve_the_sources_and_dispositions_of_independent_tests(text, affected):
    before = _mixed_notes("")
    blocks = _mixed_notes(text)
    assert {b["metric"] for b in blocks} == {"llcr", "cr", "ir", "dwv"}
    assert {b["metric"] for b in blocks if b["issues"]} == affected
    for old, block in zip(before, blocks, strict=True):
        if block["metric"] not in affected:
            assert block == old
        else:
            assert block["facts"]["Notes!A1"] == text
    first = next(b for b in blocks if b["metric"] == "llcr")
    target = plan(samples="2", expected_points={"P": ["1", "2"]}, stage_count=3)
    assert evaluate_resistance(first, target, {})["suggested"] == ("pending" if "llcr" in affected else "pass")


@pytest.mark.parametrize(("text", "affected"), [
    ("LLCR failed but IR passed", {"llcr"}),
    ("IR passed but LLCR failed", {"llcr"}),
    ("IR failed but LLCR passed", {"ir"}),
    ("LLCR测试失败，IR通过", {"llcr"}),
    ("LLCR测试失败但IR通过", {"llcr"}),
    ("IR测试失败但LLCR通过", {"ir"}),
    ("LLCR passed, flashover observed", {"dwv"}),
    ("LLCR passed, no flashover observed", set()),
])
def test_same_mixed_verdicts_in_electrical_form_do_not_cross_tests(text, affected):
    blocks = _mixed_notes(text, header=True)
    assert {b["metric"] for b in blocks if b["issues"]} == affected
