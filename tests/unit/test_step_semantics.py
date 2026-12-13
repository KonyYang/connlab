"""Step intent must survive the trip from Matrix to report outputs."""

import pytest

from backend.domain.step_semantics import llcr_quantity, llcr_requirement


@pytest.mark.parametrize("follow,quantity", [
    ("After ≤ 0.35mΩ", "absolute"), ("R ≤ 0.35 mΩ", "absolute"),
    ("≤ 0.35mΩ", "absolute"), ("After test ≤ 0.35mΩ", "absolute"),
    ("ΔR ≤ 0.35mΩ", "delta"), ("∆R ≤ 0.35mΩ", "delta"), ("Delta R < 350 µΩ", "delta"),
])
def test_llcr_stage_and_quantity_are_independent(follow, quantity):
    requirement = f"Initial ≤ 0.20mΩ;               {follow}"
    assert llcr_quantity(requirement, 0) == "absolute"
    assert llcr_requirement(requirement, 0) == "Initial ≤ 0.20mΩ"
    assert llcr_quantity(requirement, 1) == quantity
    assert llcr_requirement(requirement, 1) == follow


@pytest.mark.parametrize("text,index", [
    ("Initial ≤ 0.20mΩ", 1), ("", 1),
    ("Initial ≤ 0.20mΩ; After ≤ 0.35mΩ; ΔR ≤ 0.15mΩ", 1),
    ("Power ≤ 0.35mΩ; Signal ≤ 10mΩ", 1),
    ("After ≤0.35mΩ or > 0.15 mΩ", 1), ("After ≤0.35mΩ (not ΔR)", 1),
    ("After ≤0.35 MΩ", 1), ("After ≤0.35mΩ unless rejected", 1),
    ("After change ≤ 0.35mΩ", 1), ("After ≤ 0.35mΩ increase", 1),
])
def test_missing_or_ambiguous_llcr_selection_requires_review(text, index):
    assert llcr_quantity(text, index) is None
    assert llcr_requirement(text, index) is None
