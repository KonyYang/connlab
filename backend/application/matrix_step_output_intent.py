"""Explain the plan's measurement intent without generating observations or decisions."""

import re

from backend.application.confirmed_matrix_test_record_preview_service import is_llcr_test_item
from backend.application.matrix_test_points_authority import electrical_test_kind
from backend.domain.electrical_workbook_blocks import step_families
from backend.domain.force_semantics import force_directions
from backend.domain.results_worksheet import inspection_intent
from backend.domain.step_semantics import llcr_quantity, llcr_requirement

_PHASE = re.compile(r"^\s*(initial|final|after)\b", re.I)


def _resistance(step, index, warnings):
    quantity = llcr_quantity(step.requirement, index)
    if quantity is None:
        warnings.append("Review the original LLCR requirement. A unique resistance limit is not available.")
        return "", ""
    # A manual override can retain both clauses. Resolve stage and quantity from the same one.
    phase = _PHASE.match(llcr_requirement(step.requirement, index) or "")
    stage = phase[1].title() if phase else ""
    return stage, "Absolute R" if quantity == "absolute" else "ΔR"


def step_intents(group, *, delta_enabled: bool):
    index = 0
    for step in group.steps:
        item = step.test_item
        metrics = step_families({"test_item": item})
        electrical = electrical_test_kind(item)
        if electrical:
            metrics.add(electrical)
        directions = force_directions(item)
        labels = [label for kind, label in (("mating", "Mating"), ("unmating", "Withdraw"))
                  if kind in directions]
        warnings = []
        if not step.requirement.strip():
            warnings.append("The step requirement is blank. Check whether this is intentional.")
        if step.description is not None and not step.description.strip():
            warnings.append("The manual step description is blank.")
        stage = quantity = ""
        category = "Quantitative"
        if is_llcr_test_item(item):
            # The workbook family matcher also sees generic CR in "Contact Resistance, Low Level".
            metrics.discard("cr")
            metrics.add("llcr")
            stage, quantity = _resistance(step, index, warnings)
            if quantity == "ΔR" and not delta_enabled:
                warnings.append("ΔR is disabled in the workbook settings. Check the measurement plan.")
            index += 1
        elif directions:
            quantity = "Force"
            if len(directions) > 1 and not directions.issubset(force_directions(step.requirement)):
                warnings.append("Check both force limits. This step requires both directions.")
        elif (re.fullmatch(r"(?:(?:connector|contact) )?retention force|(?:连接器|接触件)?保持力", item.strip(), re.I)
              and re.fullmatch(r"\s*(?:[<>]=?|[≤≥])\s*\d+(?:\.\d+)?\s*N\s*", step.requirement, re.I)):
            quantity = "Force"
        elif len(metrics) == 1:
            metric = next(iter(metrics))
            quantity = {"ir": "Insulation resistance", "dwv": "Withstand voltage"}.get(metric, "Resistance")
        elif re.search(r"\b(?:temperature|t)[ -]?rise\b|温升", item, re.I):
            quantity = "Temperature rise"
        elif inspection := inspection_intent(step):
            category = inspection.category
            if not inspection.criterion:
                warnings.append("Review the complete inspection requirement before confirming a result.")
        else:
            category = "Review"
        if len(metrics) + bool(directions) > 1:
            category, stage, quantity = "Composite", "", ""
            warnings.append("Check each component against the original requirement and workbook mapping.")
        if electrical and "+" in group.sample_quantity_expression:
            warnings.append("IR/DWV uses the first sample quantity. Verify the allocation.")
        yield {
            "test_type": category, "stage": stage, "quantity": quantity,
            "directions": labels, "warnings": warnings,
        }
