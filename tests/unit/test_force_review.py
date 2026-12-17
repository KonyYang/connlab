"""Mechanical evidence is reviewed against one complete, current Matrix step."""
from copy import deepcopy

import pytest

from backend.domain.force_review import evaluate_force, force_kind, force_options, force_stage_issue


def plan(**changes):
    return dict(
        group_label="Group 6a", step_token="3", stage_index=0, stage_count=2,
        test_item="Mating/Un-mating Force", description="Initial", method="EIA-364-13E",
        condition="12.7 mm/min", requirement="MF ≤100 N, UMF ≥20 N", samples="2", sample_note="",
    ) | changes


def reading(direction, value, sn="#1", unit="N", cell="D10", **changes):
    return dict(
        direction=direction, sample_id=sn, colour="", part="", position="", curve="",
        value=value, raw_value=value, unit=unit, sheet_name="Summary", source_cells={"value": cell},
    ) | changes


def pair(sn="#1", mf="62.2", umf="66.3", row=10, **changes):
    return [reading("mating", mf, sn, cell=f"D{row}", **changes),
            reading("unmating", umf, sn, cell=f"E{row}", **changes)]


def block(**changes):
    return dict(
        kind="mating", metric="force", group="6a", sheet_group="", sheet_name="Summary",
        anchor="D9", stage="Initial", condition="12.7mm/min", issues=[], facts={},
        records=pair() + pair("#2", "61.9", "68", 11),
    ) | changes


@pytest.mark.parametrize(("item", "kind"), [
    ("Mating/Withdraw force", "mating"), ("MF / UMF", "mating"),
    ("Insertion force", "mating"), ("Un-mating Force", "mating"),
    ("Single Pin Mating/Un-mating", "mating"), ("Contact Retention Force", "retention"),
    ("Sustained retention force", "hold"), ("Cable clamp resistance to pull", "pull"),
    ("Cable clamp resistance to torsion", "torsion"), ("Polarisation and coding", "polarisation"),
    ("Mis‑mating", ""), ("Mis-mating force", ""), ("Mis-mating and Mating Force", ""),
    ("Mating cycles", ""), ("Mating durability", ""), ("Pull ring lateral force", ""),
])
def test_kind_keeps_wrong_orientation_and_other_tests_separate(item, kind):
    assert force_kind({"test_item": item}) == kind


def test_index_and_raw_recovery_share_exact_group_step_direction_and_phase():
    first = plan(step_token="3(a)")
    last = plan(step_token="8", stage_index=1, description="Final")
    targets = [first, last, plan(group_label="6"), plan(test_item="Mis-mating")]
    index = block(stage="Initial Step 3(a)", directions=["mating", "unmating"])
    del index["records"]
    assert force_options(index, targets)[1] == first
    assert force_options(index | {"stage": "Final"}, targets)[1] == last
    for bad in ({"stage": "Step 3"}, {"stage": "Step 3(b)"}, {"stage": "Step 3(a) / 3(b)"},
                {"sheet_group": "6"}, {"group": "6"}, {"stage": "Final"}, {"condition": "25.4mm/min"}):
        assert force_stage_issue(index | bad, first)
        assert force_options(index | bad, [first])[1] is None
        assert evaluate_force(block() | bad, first, {"verify_scope": True})["suggested"] == "pending"
    assert force_options(index | {"group": ""}, [first])[1] is None
    assert force_options(index | {"directions": ["unmating"]}, [plan(test_item="Mating force")])[0] == []
    assert force_options(index | {"directions": ["mating"]}, [first])[1] == first


def test_after_treatment_is_not_a_generic_final_or_another_after():
    target = plan(step_token="7", stage_index=1, description="After vibration")
    assert force_options(block(stage="After vibration"), [target])[1] == target
    assert force_stage_issue(block(stage="After thermal shock"), target)
    assert force_stage_issue(block(stage="Initial"), target)


def test_compare_each_direction_before_rounding_and_locate_actual_extremes():
    data = block(records=pair(mf="99.991", umf="20.059") + pair("#2", "93.6", "29.11", 11))
    snapshot = deepcopy(data)
    review = evaluate_force(data, plan(), {})
    assert review["suggested"] == "pass", review["issues"]
    assert data == snapshot
    a, b = review["force_summary"]
    assert [a[k] for k in ("direction", "unit", "count", "max", "limit", "comparison", "outcome", "locator")] == [
        "mating", "N", 2, "99.991", "100", "<=", "pass", "Summary!D10"]
    assert b["comparison"] == ">=" and b["min"] == "20.059" and b["locator"] == "Summary!E10"
    assert "≤100" in review["summary"] and "≥20" in review["summary"]
    failed = evaluate_force(data, plan(requirement="MF <99.991N ; UMF >20.059N"), {})
    assert failed["suggested"] == "fail"
    assert set(failed["force_violations"]) == {"Summary!D10", "Summary!E10"}
    assert "99.991" in failed["limit_warning"] and "D10" in failed["limit_warning"]
    assert all(row["outcome"] == "fail" for row in failed["force_summary"])


def test_signed_withdrawal_only_after_explicit_magnitude_review_and_raw_value_cannot_change():
    data = block(records=pair(mf="14.74", umf="-8.58", unit="kgf"))
    target = plan(samples="1", requirement="Mating Force ≤15Kgf, Un-mating force ≥8.6Kgf")
    draft = evaluate_force(data, target, {"verify_scope": True})
    assert draft["needs_magnitude"] and draft["suggested"] == "pending"
    review = evaluate_force(data, target, {"magnitude": True})
    assert review["suggested"] == "fail", review
    assert "14.8" in review["summary"] and "8.5" in review["summary"]
    assert data["records"][1]["value"] == "-8.58"
    for change in ({"value": "8.58"}, {"unit": "N"}, {"raw_value": "8.58"}):
        invalid = block(records=[data["records"][0], data["records"][1] | change])
        assert evaluate_force(invalid, target, {"magnitude": True})["suggested"] == "pending"


@pytest.mark.parametrize("change", [
    {"records": [*pair(), pair("#2")[0]]}, {"records": [*pair(), *pair("#2"), pair()[0]]},
    {"records": pair() + pair("#2", "-1", "80", 11)}, {"records": pair() + pair("#2", "", "80", 11)},
    {"records": pair() + pair("#2", "NaN", "80", 11)}, {"records": pair() + pair("#2", row=11, missing=True)},
    {"records": pair() + pair("#2", row=11, colour="Orange")}, {"records": pair() + pair("#2", row=11, part="Header")},
    {"issues": ["No valid source."]}, {"specifications": {"Records!D8": "MF ≤110 N; UMF ≥20 N"}},
])
def test_evidence_gaps_cannot_be_overridden_by_review_or_manual_mapping(change):
    result = evaluate_force(block(**change), plan(), {"verify_scope": True, "magnitude": True, "reason": "Checked"})
    assert result["suggested"] == "pending" and result["issues"] and not result["can_verify"]


@pytest.mark.parametrize("requirement", [
    "≤100N", "MF ≤100N", "MF ≤100N, MF ≤20N", "MF ≤100N, UMF ≥20N ≥20N",
    "MF ≤100N, UMF ≥20N and no fracture", "MF ≤100N, UMF ≥2kgf",
])
def test_missing_ambiguous_or_extra_criteria_cannot_be_dropped(requirement):
    assert evaluate_force(block(), plan(requirement=requirement), {"verify_scope": True})["suggested"] == "pending"


def test_duplicate_sn_by_colour_completeness_and_button_are_checked_independently():
    rows = [r for n in range(4) for r in pair(f"#{n // 2 + 1}", row=10+n, colour=("Orange", "Black")[n % 2])]
    data = block(records=rows)
    target = plan(requirement="Mating force≤120 N; withdraw force≥50 N with Button")
    draft = evaluate_force(data, target, {"verify_scope": True})
    assert draft["needs_button"] and draft["suggested"] == "pending"
    assigned = {"button": "pressed", "verify_scope": True}
    review = evaluate_force(data, target, assigned)
    assert review["sample_ids"] == ["#1", "#2"] and review["suggested"] == "pass", review
    assert review["force_summary"][0]["count"] == 4
    assert evaluate_force(block(records=rows[:-2]), target, assigned)["suggested"] == "pending"
    pressed = target | {"condition": "12.7 mm/min, button pressed"}
    assert evaluate_force(data | {"condition": "12.7 mm/min, button released"}, pressed, assigned)["suggested"] == "pending"


def test_unassigned_curves_require_unique_reviewed_specimens_and_preserve_the_source():
    data = block(records=pair("", curve="1.20") + pair("", row=11, curve="1.21"))
    target = plan(samples="1+2")
    mapped = {"allocation": 2, "specimens": ["#2", "#3"], "verify_scope": True,
              "sample_map": {"1.20": "#2", "1.21": "#3"}}
    for mapping in ({}, {"1.20": "#2"}, {"1.20": "#2", "1.21": "#2"}, mapped["sample_map"] | {"4": "#4"}):
        assert evaluate_force(data, target, mapped | {"sample_map": mapping})["suggested"] == "pending"
    assert evaluate_force(data, target, mapped)["suggested"] == "pass"
    assert data["records"][0]["sample_id"] == ""
    assert evaluate_force(block(), plan(), mapped)["suggested"] == "pending"


def test_retest_scope_and_missing_test_speed_never_authorise_an_unperformed_test():
    assert evaluate_force(block(retest=True), plan(), {})["suggested"] == "pending"
    approved = evaluate_force(block(retest=True), plan(), {"reason": "Retested with new fixture"})
    assert approved["suggested"] == "pass" and not approved["can_verify"] and not approved["can_share"]
    assert evaluate_force(block(), plan(), {"reason": "Only 1 of 2 samples tested"})["suggested"] == "pending"
    draft = evaluate_force(block(condition=""), plan(), {})
    assert draft["needs_scope"] and draft["can_verify"] and draft["suggested"] == "pending"
    assert evaluate_force(block(condition=""), plan(), {"verify_scope": True})["suggested"] == "pass"


@pytest.mark.parametrize(("direction", "name", "limit", "value", "outcome"), [
    ("mating", "Mating Force", "≤100 N", "100", "pass"),
    ("mating", "Mating Force", "<100 N", "99.999999", "pass"),
    ("mating", "Mating Force", "100 N max", "100.00001", "fail"),
    ("unmating", "Withdrawal force", "20 N min", "20", "pass"),
    ("unmating", "Withdrawal force", ">20 N", "20", "fail"),
    ("unmating", "Withdrawal force", "≤30 N", "30.00001", "fail"),
])
def test_single_direction_uses_the_actual_comparator(direction, name, limit, value, outcome):
    target = plan(test_item=name, requirement=limit, samples="1")
    source = block(records=[reading(direction, value)])
    result = evaluate_force(source, target, {})
    assert result["suggested"] == outcome
    if limit == "<100 N":
        assert "99.999999" in result["summary"]


@pytest.mark.parametrize("change", [
    {"facts": {"A7": "Item/Process: Group 6a / Step 8"}},
    {"facts": {"A7": "Item/Process: Group 6a / Mis-mating"}},
    {"facts": {"A7": "Test Condition: 100 mm/min"}},
    {"condition": "0mm/min"}, {"condition": "12.7 mm/s"},
    {"condition": "12.7 mm/min, button released", "facts": {"A8": "Button pressed"}},
    {"stage": "Steps 3-5"}, {"stage": "Step 3*"},
])
def test_manual_mapping_never_overrides_conflicting_source_identity(change):
    source = block(**change)
    assert force_options(source, [plan()])[1] is None
    assert evaluate_force(source, plan(), {"reason": "Mapped", "verify_scope": True})["suggested"] == "pending"


@pytest.mark.parametrize("condition", [
    "12.7 mm/min, 500 VDC", "12.7 mm/min, no damage", "0 mm/min", "25 cycles", "TBD",
])
def test_special_conditions_cannot_silently_be_discarded(condition):
    result = evaluate_force(block(condition=""), plan(condition=condition), {"verify_scope": True})
    assert result["suggested"] == "pending"


def test_directional_fragments_cannot_bridge_different_stages_or_extra_conditions():
    first, last = pair()
    combined = block(records=[first, last], components=[
        block(records=[first]), block(records=[last], stage="Final")])
    assert evaluate_force(combined, plan(samples="1"), {"verify_scope": True})["suggested"] == "pending"
    combined["components"][1].update(stage="Initial", issues=["Review the original source."])
    assert evaluate_force(combined, plan(samples="1"), {"verify_scope": True})["suggested"] == "pending"


def test_button_instruction_is_not_a_measured_state_and_pressed_and_released_must_agree():
    requirement = "Mating ≤120 N; withdrawal ≥20 N with button pressed"
    target = plan(requirement=requirement)
    source = block(facts={"B7": "Requirement: " + requirement}, specifications={"B7": requirement})
    unresolved = evaluate_force(source, target, {"verify_scope": True})
    assert unresolved["needs_button"] and unresolved["suggested"] == "pending"
    assert evaluate_force(source, target, {"button": "pressed"})["suggested"] == "pass"
    assert evaluate_force(source, target, {"button": "released"})["suggested"] == "pending"
    actual = block(condition="12.7 mm/min with button pressed")
    assert evaluate_force(actual, target, {})["suggested"] == "pass"
    contrary = target | {"requirement": "MF ≤120 N, UMF ≥20 N without pressing the button"}
    assert force_stage_issue(actual, contrary)
    assert evaluate_force(actual, plan(requirement="MF ≤120 N, UMF ≥20 N with Button"), {})["needs_scope"]


def test_scope_attestation_cannot_erase_a_conflicting_condition_on_another_component():
    first, last = pair()
    combined = block(records=[first, last], components=[
        block(records=[first], condition="25mm/min"), block(records=[last], condition="50mm/min")])
    assert evaluate_force(combined, plan(samples="1", condition=""), {"verify_scope": True})["suggested"] == "pending"
    source = block(records=pair(curve="1.1") + pair("#2", row=11, curve="1.1"))
    assert evaluate_force(source, plan(), {"verify_scope": True})["suggested"] == "pending"
