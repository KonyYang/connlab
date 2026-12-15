"""Workbook applicability and stage fields without expanding sample × point data rows."""

from collections import defaultdict
from dataclasses import dataclass

from backend.application.contact_point_profile_expression import parse_point_expression
from backend.application.matrix_step_output_workbook_fields import (
    ir_dwv_remarks, is_delta_label, is_llcr_reference, record_stage_label, summary_stage_label,
)
from backend.domain.step_semantics import llcr_quantity

from backend.application.confirmed_matrix_llcr_cr_record_projection import (
    _point_profile_stages, _stage_with_selected_points, matrix_record_type,
)
from backend.application.matrix_editor_ir_dwv_record_projection import build_ir_dwv_record_projection
from backend.application.matrix_record_sample_quantity import resolve_matrix_record_sample_count
from backend.application.matrix_step_text_output import confirmed_step_text_lookup
from backend.application.matrix_test_points_authority import (
    effective_matrix_point_profile, effective_point_count, electrical_test_kind,
)


@dataclass(frozen=True, slots=True)
class WorkbookStep:
    text: str = ""
    issues: tuple[str, ...] = ()
    baseline: str = ""


def _identity(item):
    return (
        item.confirmed_group_id, item.confirmed_row_id,
        item.step_sequence, (item.step_suffix_note or "").strip(),
    )


def _electrical_outputs(snapshot, rows):
    targets = {
        item.confirmed_step_quantity_id: _identity(item)
        for item in snapshot.step_quantities if electrical_test_kind(rows[item.confirmed_row_id].test_item)
    }
    if not targets:
        return {}
    projection = build_ir_dwv_record_projection(snapshot)
    if projection.status == "blocked":
        messages = [item.message for item in projection.diagnostics
                    if item.level == "error" and item.code != "no_steps"]
        return {key: WorkbookStep("IR/DWV · Blocked", tuple(messages)) for key in targets.values()}
    output = {}
    for group in projection.workbook.groups:
        for step in group.steps:
            for kind, source in (("IR", step.ir_source_step), ("DWV", step.dwv_source_step)):
                if source is None:
                    continue
                key = targets[source.confirmed_step_quantity_id]
                fields = (
                    f"IR/DWV · {kind}", step.label, source.condition, f"{group.sample_count} samples",
                    f"{len(step.measurement_pairs)} pairs", *ir_dwv_remarks(step)[1:],
                )
                output[key] = WorkbookStep(" · ".join(filter(None, fields)))
    return output


def _missing_initial_points(profile, group, stages, selected, index):
    if not profile or not profile.step_overrides:
        return False
    for category in profile.categories:
        points = parse_point_expression(category["point_expression"]).points
        initial, current = (
            _stage_with_selected_points(
                stages[position], points=points, category_id=category["category_id"],
                group=group, quantity=selected[position], effective_profile=profile,
            ) for position in (0, index)
        )
        if not set(current.point_ids).issubset(initial.point_ids):
            return True
    return False


def _delta_baseline(group, selected, stages, index, profile, warnings):
    first = selected[0]
    if first.step_sequence >= selected[index].step_sequence or not is_llcr_reference(stages[0]):
        warnings.append("Confirm an earlier Initial absolute R for this ΔR measurement.")
        return ""
    if _missing_initial_points(profile, group, stages, selected, index):
        warnings.append("The Initial reading does not cover all ΔR measurement points.")
        return ""
    return f"{group.group_label} / Step {first.step_sequence}{first.step_suffix_note or ''}"


def workbook_outputs(snapshot):
    rows = {row.confirmed_row_id: row for row in snapshot.rows}
    output = _electrical_outputs(snapshot, rows)
    grouped = defaultdict(list)
    for item in snapshot.step_quantities:
        grouped[item.confirmed_group_id].append(item)
    lookup = confirmed_step_text_lookup(snapshot)
    try:
        profile = effective_matrix_point_profile(snapshot)
        issue = "Set Matrix test points for the workbook."
    except ValueError as exc:
        profile = None
        issue = str(exc)
    for group in snapshot.groups:
        items = sorted(grouped[group.confirmed_group_id], key=lambda q: (
            q.step_sequence, rows[q.confirmed_row_id].row_order, q.step_suffix_note or "",
        ))
        for kind in ("llcr", "cr"):
            selected = [q for q in items if matrix_record_type(rows[q.confirmed_row_id], q) == kind]
            if not selected:
                continue
            stages = _point_profile_stages(selected, items, rows, kind, lookup)
            samples = resolve_matrix_record_sample_count(group.sample_quantity_expression, group.sample_note, kind)
            for index, (item, stage) in enumerate(zip(selected, stages, strict=True)):
                count = effective_point_count(
                    profile, group_id=item.draft_group_id, row_id=item.draft_row_id,
                    step_sequence=item.step_sequence, step_suffix_note=item.step_suffix_note or "",
                    record_type=kind,
                ) if profile else 0
                warnings = []
                if not samples:
                    warnings.append(f"Confirm how many samples apply to {kind.upper()} in this group.")
                if not count:
                    warnings.append(issue)
                baseline = ""
                label = record_stage_label(stage, index, kind)
                summary = summary_stage_label(stage, index, kind)
                if kind == "llcr":
                    quantity = llcr_quantity(stage.requirement, index)
                    if quantity == "delta":
                        baseline = _delta_baseline(group, selected, stages, index, profile, warnings)
                    elif quantity == "absolute" and is_delta_label(label):
                        warnings.append("The ΔR label conflicts with an absolute R limit. Statistics stay blank.")
                fields = (
                    kind.upper(), label, f"Summary: {summary}" if summary != label else "",
                    f"Condition: {stage.condition}" if stage.condition else "",
                    f"Plan limit: {stage.requirement}" if stage.requirement else "",
                    f"{samples} samples" if samples else "", f"{count} points/sample" if count else "",
                )
                key = _identity(item)
                prior = output.get(key, WorkbookStep())
                output[key] = WorkbookStep(
                    "\n".join(filter(None, [prior.text, " · ".join(filter(None, fields))])),
                    prior.issues + tuple(warnings), baseline,
                )
    return output
