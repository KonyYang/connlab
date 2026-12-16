"""Resistance stage safety for the small source index and the full measurement review."""
import pytest

from backend.domain.resistance_review import evaluate_resistance, resistance_phase_issue
from tests.unit.test_resistance_review import cr_plan, cr_source, dual_source, evidence, follow_up, plan


@pytest.mark.parametrize(("stage", "description", "changes"), [
    ("Final LLCR after Thermal Shock", "Final LLCR after Humidity", {}),
    ("Final LLCR (Thermal Shock)", "Final LLCR (Humidity)", {}),
    ("Step 6: Final LLCR - Thermal Shock", "Step 6: Final LLCR - Humidity", {}),
    ("Final LLCR after Thermal Shock", "Final LLCR (Humidity)", {}),
    ("Final LLCR after -40°C", "Final LLCR after 40°C", {}),
    ("Initial / Final LLCR", "Initial LLCR", {"stage_index": 0}),
    ("After Durability (Preconditioning)", "After Durability", {}),
    ("Step 6: Final LLCR after Thermal Shock", "After Humidity", {}),
    ("After Thermal Shock (Step 6)", "Final LLCR after Humidity", {}),
    ("Final LLCR after Thermal Shock, Step 6", "Step 6: Final LLCR after Humidity", {}),
    ("Final LLCR after Thermal Shock", "Final LLCR", {"test_item": "LLCR after Humidity"}),
    ("Final LLCR", "Final LLCR after Humidity", {"test_item": "LLCR after Thermal Shock"}),
    ("Initial LLCR after Thermal Shock", "Initial LLCR after Humidity", {"stage_index": 0}),
    ("Initial LLCR before Thermal Shock", "Initial LLCR before Humidity", {"stage_index": 0}),
    ("Initial LLCR", "Initial LLCR", {"stage_index": 0, "test_item": "LLCR after Humidity"}),
    ("After Thermal Shock", "Final LLCR after Thermal Shock", {"stage_count": 3}),
    ("Step 6(a): Final LLCR after Thermal Shock", "Final LLCR after Thermal Shock", {}),
])
def test_step_and_position_cannot_override_a_conflicting_treatment(stage, description, changes):
    target = plan(step_token="6", stage_index=1, description=description, requirement="≤0.30mΩ") | changes
    source = evidence(stage=stage, stage_index=target["stage_index"], specifications={})
    manual = dict(verify_scope=True, reason="Checked this specimen and the selected step.")
    review = evaluate_resistance(source, target, manual)
    assert review["suggested"] == "pending" and review["issues"]
    assert not review["can_verify"] and review["preview"].startswith("Partial")
    assert resistance_phase_issue({k: source[k] for k in ("metric", "stage", "quantity")}, target)


def test_explicit_matrix_condition_is_part_of_the_stage_check_before_current_validation():
    index = dict(metric="llcr", stage="Final LLCR after Thermal Shock", quantity="absolute")
    target = plan(stage_index=1, description="Final LLCR", condition="20mV max, 100mA max after Humidity")
    assert resistance_phase_issue(index, target)
    assert not resistance_phase_issue(index, target | {"condition": "20mV max, 100mA max after Thermal Shock"})


def test_cr_single_stage_still_needs_matching_treatment():
    source = cr_source(stage="Final CR after Thermal Shock")
    target = cr_plan(description="Final CR after Humidity")
    assert evaluate_resistance(source, target, {"verify_scope": True})["suggested"] == "pending"


@pytest.mark.parametrize(("stage", "description"), [
    ("Final LLCR", "Final LLCR after Humidity"),
    ("Final LLCR after Thermal Shock", "Final LLCR"),
    ("Final LLCR (after Thermal Shock)", "Final LLCR after Thermal Shock"),
    ("Final LLCR (Thermal Shock)", "Final LLCR after Thermal Shock"),
    ("Final LLCR - Thermal Shock", "Final LLCR (Thermal Shock)"),
    ("Step No. 6: Final LLCR after Thermal Shock", "After thermal shock"),
    ("After Thermal Shock — Step 6", "Final LLCR after Thermal Shock"),
    ("Final LLCR after Thermal Shock (Step 6)", "Step 6 Final LLCR after Thermal Shock"),
    ("After Thermal Shock (Step 6)", "After Thermal Shock"),
    ("After Durability (Preconditioning)", "After Durability (Pre)"),
    ("After Cyclic Temperature & Humidity", "After Cyclic Temperature & Humidity"),
])
def test_generic_endpoints_and_equivalent_qualified_stages_remain_usable(stage, description):
    source = dual_source(True, stage=stage)
    target = follow_up(description=description, step_token="6", stage_count=2)
    review = evaluate_resistance(source, target, {})
    assert review["suggested"] == "pass", review["issues"]
