"""Compare plan definitions only. A matched step never carries evidence into a new authority."""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace

from backend.application.confirmed_matrix_test_record_preview_service import project_confirmed_matrix
from backend.application.matrix_editor_confirmed_snapshot_builder import _normalize_group_label
from backend.application.matrix_editor_session_contracts import MatrixEditorSessionDraftSaveCommand
from backend.application.matrix_editor_session_signature import (
    _build_signature_from_confirmed,
    _build_signature_from_session_payload,
    _schedule_signature_from_command,
    _schedule_signature_from_confirmed,
)
from backend.application.matrix_revision_impact_evidence import RevisionEvidence
from backend.application.matrix_step_output import draft_snapshot
from backend.application.matrix_step_output_intent import step_intents
from backend.application.matrix_step_output_workbooks import WorkbookStep, workbook_outputs
from backend.application.matrix_step_text_output import confirmed_step_text_lookup
from backend.domain.confirmed_matrix_authority_models import ConfirmedMatrixSnapshot
from backend.domain.project_matrix_draft_models import ProjectMatrixDraftSnapshot


def _lineage(previous, incoming, axis, replaced):
    """A revision may recreate draft IDs. Only an unambiguous source ID can bridge that gap."""
    identity = f"draft_{axis}_id"
    source = f"source_{axis}_snapshot_id"
    candidates = {getattr(entry, identity): getattr(entry, source) for entry in previous}
    current = {getattr(entry, identity): getattr(entry, source) for entry in incoming}
    old_counts, new_counts = Counter(candidates.values()), Counter(current.values())
    stable = {origin: key for key, origin in candidates.items()
              if origin and old_counts[origin] == new_counts[origin] == 1}
    matches = {}
    if not replaced:
        for key, origin in current.items():
            if not origin and axis == "group":
                continue
            if key in candidates and candidates[key] == origin:
                matches[key] = key
            elif origin in stable:
                matches[key] = stable[origin]
    # Unmatched IDs must stay distinct even across imports that recycled them.
    return {key: matches.get(key, ("new", key)) for key in current}


def _compare_manual_groups(old, current, group_ids):
    """Unique keys survive revision cloning but can be recycled after deletion.

    They permit a same-snapshot definition diff only. In particular the old
    group must never supply result links when the key is the only bridge.
    """
    counts = Counter(g.group_key.strip() for g in old.values())
    incoming = Counter(g.group_key.strip() for g in current.values())
    manual = {g.group_key.strip(): g for g in old.values() if not g.source_group_snapshot_id}
    uncertain = {}
    for group in current.values():
        key = group.group_key.strip()
        if (group.source_group_snapshot_id or not key or key not in manual
                or counts[key] != 1 or incoming[key] != 1):
            continue
        previous_id = manual[key].draft_group_id
        group_ids[group.draft_group_id] = previous_id
        uncertain[previous_id] = group.group_label
    return uncertain


def _points(profile):
    if not profile:
        return ""
    values = [f"{c.prefix} {c.point_expression}" + ("" if getattr(c, "cr_selected", True) else " (CR off)")
              for c in profile.categories]
    if hasattr(profile, "delta_r_enabled"):
        values.append("ΔR on" if profile.delta_r_enabled else "ΔR off")
        for label, value in (("IR", profile.ir_points_per_sample), ("DWV", profile.dwv_points_per_sample),
                             ("Pairs", profile.electrical_point_pairs)):
            if value:
                values.append(f"{label} {value}")
    return " · ".join(values) or "(no points)"


def _group_values(group):
    return {"Group": _normalize_group_label(group.group_label, fallback=str(group.group_order)),
            "Group key": group.group_key.strip(),
            "Group order": str(group.group_order), "Samples": (group.sample_quantity_expression or "").strip(),
            "Sample note": (group.sample_note or "").strip()}


def _row_values(row):
    return {"Test Item": row.test_item.strip(), "Section": (row.source_section or "").strip(),
            "Row order": str(row.row_order), "Method": (row.method or "").strip(),
            "Condition": (row.condition or "").strip(), "Original requirement": (row.requirement or "").strip(),
            "Days": (row.day_expression or "").strip()}


@dataclass(frozen=True)
class _Step:
    group: str
    item: str
    token: str
    fields: dict[str, str]
    evidence_key: tuple[str, str, str]


def _display(value, manual):
    return ("Manual · " if manual else "Auto · ") + (value or "(blank)")


def _quantity_fields(quantities):
    fields = {}
    for item in quantities:
        key = (item.draft_group_id, item.draft_row_id, item.step_sequence, (item.step_suffix_note or "").strip())
        plan = item.contact_plan
        fields[key] = {
            "Test points per sample": item.test_points_per_sample or "",
            "Readings per point": item.readings_per_point or "",
            "Contacts per sample": item.contact_points_per_sample or "",
            "Readings per sample": (plan.readings_per_sample or "") if plan else "",
            "Contact plan": " · ".join(filter(None, (
                plan.contact_kind, plan.coverage_status, "Included" if plan.included else "Excluded",
                plan.exclusion_reason, "Manual" if plan.is_override else "Auto",
            ))) if plan else "",
            "Contact families": " · ".join(
                f"{f.record_prefix} {f.family_label}: {f.count_per_sample}" + ("" if f.included else " (excluded)")
                for f in plan.families
            ) if plan else "",
        }
    return fields


def _definitions(snapshot, groups, rows, group_ids, row_ids, *, draft=None, quantities=()):
    """Project both sides through Test Record rules, retaining raw requirements and override origin."""
    steps = defaultdict(dict)
    by_group = {item.confirmed_group_id: item for item in snapshot.groups}
    by_row = {item.confirmed_row_id: item for item in snapshot.rows}
    points = {(o.draft_group_id, o.draft_row_id, o.step_sequence, (o.step_suffix_note or "").strip()): _points(o)
              for o in snapshot.version.point_overrides}
    durations = {}
    for item in draft.duration_authorities if draft else snapshot.duration_authorities:
        group_id = item.draft_group_id if draft else by_group[item.confirmed_group_id].draft_group_id
        row_id = item.draft_row_id if draft else by_row[item.confirmed_row_id].draft_row_id
        durations[group_id, row_id, item.step_sequence, (item.step_suffix_note or "").strip()] = (
            f"{item.duration_value:f} {item.duration_unit} · {item.status}"
        )
    overrides = confirmed_step_text_lookup(snapshot)
    per_step = _quantity_fields(quantities)
    workbooks = workbook_outputs(snapshot)
    profile = snapshot.version.point_profile
    for group in project_confirmed_matrix(snapshot).groups:
        intents = step_intents(group, delta_enabled=profile is None or profile.delta_r_enabled)
        for step, intent in zip(group.steps, intents, strict=True):
            gid = by_group[step.confirmed_group_id].draft_group_id
            rid = by_row[step.confirmed_row_id].draft_row_id
            suffix = (step.suffix_note or "").strip()
            token = f"{step.sequence}{suffix}"
            key = (gid, rid, step.sequence, suffix)
            output_key = (step.confirmed_group_id, step.confirmed_row_id, step.sequence, suffix)
            override = overrides.get(output_key)
            workbook = workbooks.get(output_key, WorkbookStep())
            fields = {
                "Sequence": token, **_group_values(groups[gid]), **_row_values(rows[rid]),
                "Description": _display(step.test_item if step.description is None else step.description,
                                        override is not None and override.description is not None),
                "Requirement": _display(step.requirement, step.requirement_is_override),
                "Type": intent["test_type"], "Stage": intent["stage"], "Quantity": intent["quantity"],
                "Baseline": workbook.baseline if intent["quantity"] == "ΔR" else "",
                "Workbook": workbook.text, "Directions": " / ".join(intent["directions"]),
                "Step points": points.get(key, ""), "Duration": durations.get(key, ""),
                **per_step.get(key, {}),
            }
            cell = steps[group_ids[gid], row_ids[rid]]
            if token in cell:
                raise ValueError(f"Duplicate step {token} in Group {group.group_label}. Review the sequence.")
            cell[token] = _Step(group.group_label, step.test_item, token, fields,
                                (step.confirmed_group_id, step.confirmed_row_id, token))
    return steps


def _fields(before, after):
    return [{"kind": name, "before": before.get(name, ""), "after": after.get(name, "")}
            for name in dict.fromkeys((*before, *after)) if before.get(name, "") != after.get(name, "")]


def _step_summary(step):
    if not step:
        return ""
    # A newly introduced test may change the sample plan at the same time.
    summary = [step.item]
    for key in ("Samples", "Method", "Condition", "Requirement", "Baseline", "Test points per sample",
                "Readings per point", "Contacts per sample", "Readings per sample", "Contact plan", "Contact families"):
        if step.fields.get(key):
            summary.append(f"{key}: {step.fields[key]}")
    return " · ".join(summary)


def _step_changes(previous, incoming, links):
    # A token change is a reorder only within the same group and row. Do not
    # invent pairs for multiple unmatched occurrences of the same test.
    gone = previous.keys() - incoming.keys()
    added = incoming.keys() - previous.keys()
    moved = next(iter(gone)) if len(gone) == len(added) == 1 else None
    pairs = [(previous.get(token) or previous.get(moved), step) for token, step in incoming.items()]
    pairs.extend((step, None) for token, step in previous.items() if token in gone and token != moved)
    for old, new in pairs:
        step = new or old
        if old and new:
            fields = _fields(old.fields, new.fields)
            if all(s.fields["Requirement"] == _display(s.fields["Original requirement"], False) for s in (old, new)):
                fields = [field for field in fields if field["kind"] != "Original requirement"]
        else:
            fields = [{"kind": "Added" if new else "Removed",
                       "before": _step_summary(old), "after": _step_summary(new)}]
        if fields:
            yield {"group": step.group, "step": step.token, "test_item": step.item, "fields": fields,
                   "links": links.get(old.evidence_key, []) if old else []}


def _unscheduled_changes(before, after, ids, scheduled, axis):
    # Empty groups and tests without a sequence can still affect the next Matrix.
    groups = axis == "group"
    values = _group_values if groups else _row_values
    current = {ids[key]: item for key, item in after.items()}
    for key in dict.fromkeys((*before, *current)):
        if key in scheduled:
            continue
        old, new = before.get(key), current.get(key)
        fields = _fields(values(old) if old else {}, values(new) if new else {})
        if fields:
            item = new or old
            yield {"group": item.group_label if groups else "", "step": "", "fields": fields, "links": [],
                   "test_item": "Group settings" if groups else item.test_item}


def _plan_changes(active, draft, replaced):
    before = _schedule_signature_from_confirmed(active)
    after = _schedule_signature_from_command(draft)
    before["Measurement points"] = _points(active.version.point_profile)
    after["Measurement points"] = _points(draft.point_profile)
    if replaced:
        before["Source"], after["Source"] = "Previous import", "New import"
    fields = _fields({k.replace("_", " ").capitalize(): v for k, v in before.items()},
                     {k.replace("_", " ").capitalize(): v for k, v in after.items()})
    return [{"group": "", "step": "", "test_item": "Matrix plan", "fields": fields, "links": []}] if fields else []


def revision_impact(active: ConfirmedMatrixSnapshot | None, draft: MatrixEditorSessionDraftSaveCommand,
                    evidence: RevisionEvidence, *, quantity_revision: ProjectMatrixDraftSnapshot | None = None) -> dict:
    # Confirmation numbers only the selected groups and strips a leading "Group".
    groups_in_order = sorted((g for g in draft.groups if g.is_selected), key=lambda g: g.group_order)
    groups = {
        group.draft_group_id: replace(group, group_order=order,
                                      group_label=_normalize_group_label(group.group_label, fallback=str(order)))
        for order, group in enumerate(groups_in_order, 1)
    }
    draft = replace(draft, groups=tuple(groups.get(g.draft_group_id, g) for g in draft.groups))
    future = draft_snapshot(draft)
    replaced = bool(active and (
        (draft.source_snapshot_id and draft.source_snapshot_id != active.version.source_snapshot_id)
        or (draft.source_import_id and draft.source_import_id != active.version.source_import_id)
    ))
    old_groups = {g.draft_group_id: g for g in active.groups} if active else {}
    old_rows = {r.draft_row_id: r for r in active.rows} if active else {}
    rows = {r.draft_row_id: r for r in draft.rows if not r.is_sample_row}
    group_ids = _lineage(old_groups.values(), groups.values(), "group", replaced)
    uncertain = {}
    if active and not replaced and draft.source_snapshot_id and draft.source_snapshot_id == active.version.source_snapshot_id:
        uncertain = _compare_manual_groups(old_groups, groups, group_ids)
    row_ids = _lineage(old_rows.values(), rows.values(), "row", replaced)
    previous = _definitions(active, old_groups, old_rows, {k: k for k in old_groups}, {k: k for k in old_rows},
                            quantities=active.step_quantities if quantity_revision else ()) if active else {}
    incoming = _definitions(future, groups, rows, group_ids, row_ids, draft=draft,
                            quantities=quantity_revision.step_quantities if quantity_revision else ())
    changes = _plan_changes(active, draft, replaced) if active else []
    keys = dict.fromkeys((*previous, *incoming))
    for key in keys:
        links = {} if key[0] in uncertain else evidence.links
        changes.extend(_step_changes(previous.get(key, {}), incoming.get(key, {}), links))
    changes.extend(_unscheduled_changes(old_groups, groups, group_ids, {g for g, _ in keys}, "group"))
    changes.extend(_unscheduled_changes(old_rows, rows, row_ids, {r for _, r in keys}, "row"))
    warnings = list(evidence.warnings)
    if uncertain:
        labels = ", ".join(uncertain.values())
        warnings.append(f"Check group identity for {labels}. Only the unique group keys match within this source. "
                        "Definitions were compared without linking results or evidence.")
    if quantity_revision:
        warnings.append("Saved measurement settings or their source differ. Check the measurement plan before confirming.")
    if active and not changes and _build_signature_from_confirmed(active) != _build_signature_from_session_payload(draft):
        changes.append({"group": "", "step": "", "test_item": "Matrix plan", "links": [],
                        "fields": [{"kind": "Source detail", "before": "Confirmed", "after": "Changed"}]})
        warnings.append("The Matrix content differs outside the displayed steps. Check original cells and durations.")
    if active and (replaced or (previous.keys() - incoming.keys() and incoming.keys() - previous.keys())):
        warnings.append("Steps without a unique shared group and row identity are shown separately. "
                        "Matching names or numbers do not transfer evidence.")
    return {
        "active_confirmed_matrix_id": active.version.confirmed_matrix_id if active else None,
        "active_confirmed_revision": active.version.confirmed_revision if active else None,
        "before_steps": sum(map(len, previous.values())), "after_steps": sum(map(len, incoming.values())),
        "changes": changes, "inventory": evidence.inventory, "warnings": warnings,
    }
