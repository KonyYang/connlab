"""Read-only Matrix Editor projections. No repositories, document paths or Office sessions."""

from dataclasses import replace

from backend.application.confirmed_matrix_test_record_preview_service import (
    is_llcr_test_item, project_confirmed_matrix,
)
from backend.application.matrix_step_output_fields import (
    _format_sample_quantity, _test_sequence_group_label,
    record_step_values, report_methods, report_results, report_sequences,
)
from backend.application.matrix_step_output_intent import step_intents
from backend.application.matrix_step_output_workbooks import WorkbookStep, workbook_outputs
from backend.application.matrix_editor_llcr_cr_record_projection import (
    MatrixEditorLlcrCrRecordGroupInput,
    MatrixEditorLlcrCrRecordRowInput,
    _draft_snapshot,
)
from backend.application.matrix_editor_session_contracts import MatrixEditorSessionDraftSaveCommand
from backend.application.matrix_step_text_output import MatrixStepTextOutputOverride
from backend.domain.confirmed_matrix_authority_models import ConfirmedMatrixCell, ConfirmedMatrixSnapshot


def draft_snapshot(command: MatrixEditorSessionDraftSaveCommand) -> ConfirmedMatrixSnapshot:
    """Use the current-UI workbook adapter, retaining the sparse cells needed by Word."""
    groups = sorted(command.groups, key=lambda group: group.group_order)
    rows = sorted(command.rows, key=lambda row: row.row_order)
    by_id = {group.draft_group_id: group for group in groups}
    row_order = {row.draft_row_id: index for index, row in enumerate(rows, 1)}
    if (len(groups) != len(by_id) or len(rows) != len(row_order)
            or not all((*by_id, *row_order))):
        raise ValueError("Each Matrix group and row needs a unique ID.")
    selected = {group.draft_group_id: group.group_key.strip() for group in groups if group.is_selected}
    if len(selected) != len(set(selected.values())) or not all(selected.values()):
        raise ValueError("Each selected group needs a unique Matrix key.")
    values = {row_id: {} for row_id in row_order}
    for cell in command.cells:
        if cell.draft_group_id not in by_id or cell.draft_row_id not in values:
            raise ValueError("Unknown Matrix cell reference.")
        if cell.draft_group_id not in selected:
            continue
        key = selected[cell.draft_group_id]
        if key in values[cell.draft_row_id]:
            raise ValueError("Duplicate Matrix cell.")
        values[cell.draft_row_id][key] = cell.cell_value
    overrides = []
    for item in command.step_text_overrides or ():
        if item.draft_group_id not in by_id or item.draft_row_id not in row_order:
            raise ValueError("Unknown Matrix step text reference.")
        if item.draft_group_id in selected:
            overrides.append(MatrixStepTextOutputOverride(
                group_key=selected[item.draft_group_id], row_order=row_order[item.draft_row_id],
                step_sequence=item.step_sequence, step_suffix_note=item.step_suffix_note,
                description=item.description, requirement=item.requirement,
            ))
    snapshot = _draft_snapshot(
        project_id=command.project_id,
        groups=tuple(MatrixEditorLlcrCrRecordGroupInput(
            group_key=key, group_label=by_id[group_id].group_label, draft_group_id=group_id,
            sample_quantity_expression=by_id[group_id].sample_quantity_expression or "",
            sample_note=by_id[group_id].sample_note,
        ) for group_id, key in selected.items()),
        rows=tuple(MatrixEditorLlcrCrRecordRowInput(
            draft_row_id=row.draft_row_id, test_item=row.test_item, section=row.source_section or "",
            method=row.method or "", condition=row.condition or "", requirement=row.requirement or "",
            is_sample_row=row.is_sample_row, group_values=values[row.draft_row_id],
        ) for row in rows),
        point_profile=command.point_profile, point_overrides=command.point_overrides or (),
        step_text_overrides=tuple(overrides),
    )
    return replace(snapshot, cells=tuple(
        ConfirmedMatrixCell(
            confirmed_cell_id=f"draft-cell-{group.group_order}-{row.row_order}",
            confirmed_matrix_id=snapshot.version.confirmed_matrix_id,
            confirmed_group_id=group.confirmed_group_id, confirmed_row_id=row.confirmed_row_id,
            draft_group_id=group.draft_group_id, draft_row_id=row.draft_row_id, cell_value=value,
        )
        for group in snapshot.groups for row in snapshot.rows
        if (value := values[row.draft_row_id].get(group.group_key, "").strip())
    ))


def _line(*parts):
    return " · ".join(part for part in parts if part)


def _fields(step, group, sequence, methods, result, workbook, intent):
    number, description, method, condition, *_, remark = record_step_values(step)
    chapter5 = methods[(step.test_item, step.method, step.condition)]
    appendix = ""
    if is_llcr_test_item(step.test_item):
        appendix = "Appendix A · Min / Max / Average / Stdev after dataset review"
    elif intent["directions"]:
        if not workbook:
            workbook = _line("Retained force workbook", *intent["directions"])
        appendix = "Review the evidence and appendix target for each direction."
    elif workbook or intent["quantity"] == "Temperature rise":
        appendix = "Review the evidence and appendix target when adopting results."
    return {
        "test_record": _line(f"Step {number}", description, method, condition,
                             _format_sample_quantity(group.group_label, group.sample_quantity_expression),
                             f"Remark: {remark}" if remark else ""),
        "report_4": _line(_test_sequence_group_label(group.group_label), step.test_item, sequence,
                          f"Samples: {group.sample_quantity_expression}"),
        "report_5": _line(step.test_item, method, condition, chapter5),
        "report_6": _line(f"Step {result[0]}", *result[1:4], "Result / Comment: blank"),
        "workbook": workbook, "appendix": appendix,
    }


def _field_defaults(snapshot, projection, field):
    """Reset one field while retaining the other field's influence on generated text."""
    if not any(getattr(item, field) is not None for item in snapshot.step_text_overrides):
        return projection
    overrides = tuple(replace(item, **{field: None}) for item in snapshot.step_text_overrides)
    return project_confirmed_matrix(replace(snapshot, step_text_overrides=overrides))


def preview_step_outputs(command: MatrixEditorSessionDraftSaveCommand) -> list[dict]:
    snapshot = draft_snapshot(command)
    projection = project_confirmed_matrix(snapshot)
    descriptions = _field_defaults(snapshot, projection, "description")
    requirements = _field_defaults(snapshot, projection, "requirement")
    methods = report_methods(projection.groups)
    workbooks = workbook_outputs(snapshot)
    profile = snapshot.version.point_profile
    group_ids = {group.group_key: group.draft_group_id for group in snapshot.groups}
    output = []
    for group, labels, limits in zip(projection.groups, descriptions.groups, requirements.groups, strict=True):
        sequences = report_sequences(group)
        intents = step_intents(group, delta_enabled=profile is None or profile.delta_r_enabled)
        seen = set()
        for step, label, limit, result, intent in zip(
            group.steps, labels.steps, limits.steps, report_results(group), intents, strict=True,
        ):
            suffix = (step.suffix_note or "").strip()
            key = (step.confirmed_group_id, step.confirmed_row_id, step.sequence, suffix)
            if key in seen:
                raise ValueError(f"{group.group_label}: duplicate step {step.display_token} in the same row.")
            seen.add(key)
            workbook = workbooks.get(key, WorkbookStep())
            intent["warnings"].extend(workbook.issues)
            output.append({
                "draft_group_id": group_ids[group.group_key], "draft_row_id": step.confirmed_row_id,
                "step_sequence": step.sequence, "step_suffix_note": suffix,
                "default_description": label.description if label.description is not None else label.test_item,
                "default_requirement": limit.requirement,
                "description": step.description if step.description is not None else step.test_item,
                "requirement": step.requirement, **intent,
                "baseline": workbook.baseline if intent["quantity"] == "ΔR" else "",
                "outputs": _fields(step, group, sequences[step.test_item], methods, result, workbook.text, intent),
            })
    return output
