"""Checklist combinations use measured conditions and observations, never prior Pass text."""
import pytest

from backend.domain.force_review import evaluate_force, force_options
from backend.domain.force_review_mapping import complementary_contacts
from tests.unit.test_force_review import block, plan, reading


def step(item, condition, requirement):
    return plan(test_item=item, stage_count=1, samples="1", description=item,
                condition=condition, requirement=requirement)


def data(kind, value, unit="N", **changes):
    return block(kind=kind, stage="", condition="", records=[reading(kind, value, unit=unit, **changes)])


def test_peak_pin_coverage_and_separate_end_observations():
    target = step("Contact Retention Force", "25 mm/min", "≥15 N/Pin")
    source = data("retention", "20")
    checked = {"verify_scope": True}
    assert evaluate_force(source, target, checked)["suggested"] == "pending"
    rows = [reading("retention", "16.6", position="P1L", part="Receptacle"),
            reading("retention", "14.999", position="P1R", part="Receptacle", cell="D11")]
    review = evaluate_force(source | {"records": rows}, target, checked)
    assert review["suggested"] == "fail" and "D11" in review["limit_warning"]


def test_composite_retention_preserves_each_end_and_requires_actual_hold():
    target = step("Connector Retention Force", "25 mm/min", "≥240 N")
    peak = data("retention", "2760", part="Header") | {"condition": "25mm/min"}
    hold = data("hold", "242.6", part="Receptacle", cell="D50") | {"condition": "25 mm/min; 240 N / 6 s"}
    assert force_options(hold, [target])[1] == target
    assert force_options(peak, [target])[1] == target
    combined = peak | {"components": [peak, hold], "records": peak["records"] + hold["records"]}
    draft = evaluate_force(combined, target, {"verify_scope": True})
    assert draft["needs_force_observation"] and draft["suggested"] == "pending"
    for note in ("", "Pass", "Keep 6 s", "Held for 4 s, no damage", "No damage", "Not held for 6 s"):
        assert evaluate_force(combined, target, {"verify_scope": True, "force_observation": note})["suggested"] == "pending"
    valid = {"verify_scope": True, "force_observation": "Held for 6 s, no damage"}
    review = evaluate_force(combined, target, valid)
    assert review["suggested"] == "pass", review
    assert [s["direction"] for s in review["force_summary"]] == ["retention", "hold"]
    assert "6 s" in review["summary"] and "2760" in review["summary"] and "242.6" in review["summary"]
    hold["records"][0]["part"] = "Header"
    draft = evaluate_force(combined, target, valid)
    assert draft["needs_assignment"] and draft["suggested"] == "pending"
    assigned = valid | {"part_assignment": "peak_board"}
    assert evaluate_force(combined, target, assigned)["suggested"] == "pending"
    resolved = evaluate_force(combined, target, assigned | {"reason": "Fixture records show a cable hold"})
    assert resolved["suggested"] == "pass" and "cable" in resolved["summary"].lower()


def test_peak_alone_never_satisfies_an_explicit_hold_and_missing_duration_is_not_a_pass():
    target = step("Sustained retention force", "240 N for 6 s", "≥240 N")
    assert force_options(data("retention", "300"), [target])[1] is None
    checked = {"verify_scope": True}
    for duration in ("", "5", "0", "NaN"):
        source = data("hold", "240.7", duration_s=duration, observation="No damage")
        assert evaluate_force(source, target, checked)["suggested"] == "pending"
    for value, observation, outcome in [
        ("239.99", "No damage", "fail"), ("240", "No damage", "pass"),
        ("240", "Damage observed", "fail"), ("250", "Pass", "pending"),
    ]:
        source = data("hold", value, duration_s="6", observation=observation)
        assert evaluate_force(source, target, checked)["suggested"] == outcome
    no_observation = data("hold", "240.7", duration_s="6")
    assert evaluate_force(no_observation, target, checked)["suggested"] == "pending"


@pytest.mark.parametrize(("direction", "item", "condition", "requirement", "unit", "valid", "over", "observation"), [
    ("pull", "Cable clamp resistance to pull", "200 N", "offset ≤5mm", "mm", "4.999", "5.001",
     "200 N applied, no damage"),
    ("torsion", "Cable clamp resistance to torsion", "1.2 Nm", "≤±45⁰", "°", "-43", "-45.01",
     "1.2 Nm applied, no abnormality"),
])
def test_pull_and_torsion_need_correct_applied_load_and_observation(direction, item, condition,
                                                                    requirement, unit, valid, over, observation):
    target = step(item, condition, requirement)
    source = data(direction, valid, unit)
    checked = {"verify_scope": True, "force_observation": observation}
    for note in ("", "No damage", "Pass", "100 N applied, no damage", "150 Nm applied, no abnormality"):
        assert evaluate_force(source, target, checked | {"force_observation": note})["suggested"] == "pending"
    accepted = evaluate_force(source, target, checked)
    assert accepted["suggested"] == "pass", accepted
    assert valid.lstrip("-") in accepted["force_summary"][0]["max"]
    assert evaluate_force(data(direction, over, unit), target, checked)["suggested"] == "fail"
    assert evaluate_force(data(direction, valid, "N"), target, checked)["suggested"] == "pending"
    assert evaluate_force(source | {"condition": "120 N"}, target, checked)["suggested"] == "pending"


def test_composite_polarisation_needs_force_time_engagement_and_electrical_observation():
    target = step("Polarisation and coding", "100 N, Keep 6 second",
                  "Not be engaged with different codes, 1500 VDC no breakdown or flashover")
    source = data("polarisation", "100", duration_s="6")
    checked = {"verify_scope": True, "force_observation": "No engagement with different codes, 1500 VDC"}
    incomplete = evaluate_force(source, target, checked)
    assert incomplete["needs_observation"] and incomplete["suggested"] == "pending"
    safe = checked | {"observation": "no_breakdown"}
    for note in ("", "Pass", "No engagement with different codes", "No engagement, 500 VDC",
                 "Not be engaged with different codes, 1500 VDC", "No engagement, 1500 VAC"):
        assert evaluate_force(source, target, safe | {"force_observation": note})["suggested"] == "pending"
    assert evaluate_force(source, target, safe)["suggested"] == "pass"
    assert evaluate_force(source, target, safe | {"observation": "breakdown"})["suggested"] == "fail"
    failed = safe | {"force_observation": "Different codes could be engaged, 1500 VDC"}
    assert evaluate_force(source, target, failed)["suggested"] == "fail"
    assert evaluate_force(data("polarisation", "100"), target, safe)["suggested"] == "pending"
    assert evaluate_force(source, target | {"test_item": "Mis-mating"}, safe)["suggested"] == "pending"


def test_031_peak_and_historical_pass_cannot_stand_in_for_applied_load_or_observation():
    target = step("Polarisation and coding", "100 N, Keep 6 second",
                  "Not be engaged with different codes, 1500 VDC no breakdown or flashover")
    source = data("polarisation", "105.13", quantity="peak", observation="Pass")
    source["condition"] = "100 N / 6 s; 1500 VDC"
    checked = {"verify_scope": True, "observation": "no_breakdown"}
    for text in ("", "No engagement, 1500 VDC", "Held for 6 s, no engagement, 1500 VDC",
                 "100 N for 6 s, 1500 VDC, Pass", "100 N for 6 s, 1500 VDC, no engagement, 500 VAC"):
        assert evaluate_force(source, target, checked | {"force_observation": text})["suggested"] == "pending"
    checked["force_observation"] = "100 N for 6 s, 1500 VDC, no engagement with different codes"
    actual = evaluate_force(source, target, checked)
    assert actual["suggested"] == "pass", actual["issues"]
    assert "peak" in actual["summary"].lower() and "105.13" in actual["summary"]
    assert evaluate_force(source, target | {"condition": "100 N max, keep 6 s"}, checked)["suggested"] == "pending"
    source["records"][0]["value"] = source["records"][0]["raw_value"] = "96.5"
    assert evaluate_force(source, target, checked)["suggested"] == "pending"


def test_018_peak_and_pdf_hold_can_only_join_when_conditions_and_ends_are_resolved():
    target = step("Connector Retention Force", "25 mm/min", "≥240 N")
    peak = data("retention", "2760", part="Header") | {
        "requires_hold": True, "facts": {"Contact Retention!A28": "Receptacle Keep 6s with 240N"}}
    assert evaluate_force(peak, target, {"verify_scope": True})["suggested"] == "pending"
    hold = data("hold", "242.62", part="Header", cell="FEnd") | {"condition": "240 N maintained 6sec"}
    joint = peak | {"components": [peak, hold], "records": peak["records"] + hold["records"]}
    declared = {"force_observation": "Held for 6 s, no damage", "verify_scope": True}
    assert evaluate_force(joint, target, declared)["needs_assignment"]
    declared.update(part_assignment="peak_board", reason="Setup record identifies the cable end")
    assert evaluate_force(joint, target, declared)["suggested"] == "pass"
    for wrong in ("200 N maintained 6sec", "240 N maintained 4sec"):
        hold["condition"] = wrong
        assert evaluate_force(joint, target, declared)["suggested"] == "pending"
    hold["condition"] = "240 N maintained 6sec"
    hold["records"][0]["quantity"] = "peak"
    assert evaluate_force(joint, target, declared)["suggested"] == "pending"


def test_stated_hold_and_cable_damage_must_not_conflict_with_manual_declarations():
    target = step("Cable pull", "200 N", "offset ≤5 mm")
    checked = {"force_observation": "200 N applied, no damage", "verify_scope": True}
    source = data("pull", "0", unit="mm", observation="Damage observed")
    assert evaluate_force(source, target, checked)["suggested"] == "pending"
    assert evaluate_force(data("pull", "0", unit="mm"), target | {"condition": "200N plus 1500 VDC"}, checked)["suggested"] == "pending"


def test_complementary_contact_sheets_share_the_step_but_not_the_limits():
    target = step("Contact Retention Force", "12.7mm/min",
                  "Power contact ≥80N; Signal contact on cable≥10N, on PCB≥5N")
    power = data("retention", "234.1", part="Header", position="PE", sheet_name="Power contact")
    power["sheet_name"] = "Power contact"
    signal = data("retention", "5.1", part="on PCB", position="S3", sheet_name="Signal contact")
    signal["sheet_name"] = "Signal contact"
    signal["records"].append(reading("retention", "10.1", part="on cable", position="S3",
                                     sheet_name="Signal contact", cell="L6"))
    assert complementary_contacts(power, signal, target)
    assert not complementary_contacts(power, power, target)
    assert not complementary_contacts(power, signal, target | {"requirement": "≥5N"})
    assert not complementary_contacts(power, signal | {"group": "10"}, target)
    checked = {"verify_scope": True}
    assert evaluate_force(power, target, checked)["suggested"] == "pending"
    assert evaluate_force(signal, target, checked)["suggested"] == "pending"
    combined = power | {"components": [power, signal], "records": power["records"] + signal["records"]}
    review = evaluate_force(combined, target, checked)
    assert review["suggested"] == "pass", review
    assert {s["direction"]: s["limit"] for s in review["force_summary"]} == {
        "Power contact": "80", "Signal contact on PCB": "5", "Signal contact on cable": "10"}
    signal["records"][-1].update(value="9.99", raw_value="9.99")
    failed = evaluate_force(combined, target, checked)
    assert failed["suggested"] == "fail" and failed["force_violations"] == ["Signal contact!L6"]
    for change in ({"position": "P1"}, {"part": "unknown"}, {"position": ""}, {"part": "on PCB"}):
        incomplete = combined["records"][:-1] + [signal["records"][-1] | change]
        assert evaluate_force(combined | {"records": incomplete}, target, checked)["suggested"] == "pending"


def test_separate_peak_hold_limits_and_unqualified_retention_cannot_hide_unchecked_components():
    target = step("Connector Retention Force", "25 mm/min", "Peak ≥300 N; Hold ≥240 N")
    source = data("retention", "299.99", part="Header")
    held = data("hold", "242.55", part="Receptacle", duration_s="6", observation="No damage")
    held.update(condition="240 N / 6 s")
    combined = source | {"components": [source, held], "records": source["records"] + held["records"]}
    signed = {"verify_scope": True}
    assert evaluate_force(source, target, signed)["suggested"] == "pending"
    assert evaluate_force(held, target, signed)["suggested"] == "pending"
    fail = evaluate_force(combined, target, signed)
    assert fail["suggested"] == "fail" and [s["limit"] for s in fail["force_summary"]] == ["300", "240"]
    assert evaluate_force(combined, target | {"requirement": "Hold ≥240 N"}, signed)["suggested"] == "pending"
