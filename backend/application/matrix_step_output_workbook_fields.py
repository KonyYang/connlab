"""Stage and summary labels shared between workbook templates and Matrix previews."""

import re

from backend.domain.step_semantics import llcr_quantity


def is_llcr_reference(first) -> bool:
    """An explicitly post-test reading cannot supply an initial value for ΔR."""
    return (
        llcr_quantity(first.requirement, 0) == "absolute"
        and not is_delta_label(first.label)
        and not any(re.match(r"^\s*(?:after|final)\b", value, re.I) for value in (first.label, first.requirement))
    )


def record_stage_label(stage, stage_index: int, record_type: str) -> str:
    if stage.description_is_override:
        return stage.label.strip()
    value = stage.label.strip()
    if stage_index == 0 and value == "Initial":
        return f"Initial {record_type.upper()}"
    if value == "Final":
        return f"Final {record_type.upper()}"
    return value


def is_delta_label(label: str) -> bool:
    return bool(re.search(r"[Δ∆]\s*R\b|\bdelta\s*r\b", label, re.IGNORECASE))


def summary_stage_label(stage, stage_index: int, record_type: str) -> str:
    record_label = record_stage_label(stage, stage_index, record_type)
    if record_type != "llcr" or llcr_quantity(stage.requirement, stage_index) != "delta":
        return record_label
    if is_delta_label(record_label):
        return record_label
    if stage.label.strip() == "Final":
        return "Final ∆R"
    return f"∆R {record_label}"


def ir_dwv_remarks(step) -> list[str]:
    lines = ["Remarks:"]
    for label, enabled, source in (("IR", step.ir_enabled, step.ir_source_step),
                                  ("DWV", step.dwv_enabled, step.dwv_source_step)):
        if enabled and source is not None and source.requirement and source.requirement.strip():
            lines.append(f"{label} Requirement: {source.requirement}")
    return lines
