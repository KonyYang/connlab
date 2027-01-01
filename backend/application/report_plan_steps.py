"""Plan operations from Report Editor. Only the Matrix session may publish a change."""

from collections import defaultdict
from dataclasses import dataclass, replace
from uuid import uuid4

from backend.application.confirmed_matrix_test_record_preview_service import project_confirmed_matrix
from backend.application.matrix_draft_identity import StepOrigin
from backend.application.matrix_editor_session_contracts import (
    MatrixEditorSessionCell, MatrixEditorSessionDraftConflictError as Conflict,
    MatrixEditorSessionDraftSaveCommand, MatrixEditorSessionError as Invalid, MatrixEditorSessionRow,
)
from backend.application.matrix_editor_session_projection import (
    _build_editor_draft_from_active, _confirm_command_from_save_command,
)
from backend.application.matrix_step_identity import binding, quantity_key
from backend.application.matrix_step_output_fields import (
    _test_sequence_group_label, report_methods, report_results, report_step_numbers,
)
from backend.domain.project_matrix_draft_models import ProjectMatrixDraftStepTextOverride


def report_steps(active, blocked=None):
    if not active:
        return dict(matrix_id='', revision=0, groups=[], blocked=blocked or 'Confirm the Matrix first.')
    version = active.version
    data = dict(matrix_id=version.confirmed_matrix_id, revision=version.confirmed_revision, groups=[])
    projected = project_confirmed_matrix(active).groups
    quantities = {quantity_key(q): binding(q) for q in active.step_quantities}
    methods = {key: i for i, key in enumerate(report_methods(projected))}
    names = dict.fromkeys(s.test_item for g in projected for s in g.steps)
    sequence_rows = {name: i for i, name in enumerate(names)}
    identities = set()
    for group in projected:
        steps, numbers = [], set()
        for step, output in zip(group.steps, report_results(group), strict=True):
            token = str(step.sequence) + (step.suffix_note or '').strip()
            key = step.confirmed_group_id, step.confirmed_row_id, token
            identity, scope = quantities.get(key, ('', ''))
            if not identity or identity in identities or step.sequence in numbers:
                blocked = 'Check duplicate numbers or missing steps in Matrix before editing this plan.'
            identities.add(identity)
            numbers.add(step.sequence)
            steps.append(dict(step_id=identity, scope_id=scope, row_id=step.confirmed_row_id,
                              token=token, sequence=step.sequence, test=step.test_item,
                              method=step.method, condition=step.condition, requirement=step.requirement,
                              description=output[3], sequence_row_index=sequence_rows[step.test_item],
                              method_index=methods[step.test_item, step.method, step.condition]))
            # An automatic note belongs to this Matrix occurrence. A manually
            # authored description remains copyable even if it has the same text.
            if step.suffix_note and step.description is None:
                steps[-1]['generated_note'] = step.suffix_note.strip()
        aliases = report_step_numbers(steps)
        for item in steps:
            if item['token'] in aliases:
                item['display_number'] = aliases[item['token']]
        data['groups'].append(dict(id=group.steps[0].confirmed_group_id,
                                   label=_test_sequence_group_label(group.group_label), steps=steps))
    if blocked:
        data['blocked'] = blocked
    return data


@dataclass
class _Occurrence:
    group: str
    row: str
    number: int
    suffix: str
    origin: StepOrigin | None
    description: str | None = None
    requirement: str | None = None


def _occurrences(active, draft):
    text = {(t.draft_group_id, t.draft_row_id, t.step_sequence): t for t in draft.step_text_overrides}
    groups = {group.draft_group_id: [] for group in draft.groups}
    for q in sorted(active.step_quantities, key=lambda q: q.step_sequence):
        group, row, number = q.draft_group_id, q.draft_row_id, q.step_sequence
        override = text.get((group, row, number))
        groups[group].append(_Occurrence(
            group, row, number, (q.step_suffix_note or '').strip(), StepOrigin(row, number, binding(q)[0]),
            override.description if override else None, override.requirement if override else None,
        ))
    return groups


def _new_id():
    return 'report-step-' + uuid4().hex


def _insert_row(rows, fields):
    test = fields.get('test_item', '')
    if not test:
        raise Invalid('Enter a test name.')
    options = [r for r in rows.values() if r.test_item == test and
               all((getattr(r, k) or '') == v for k, v in fields.items())]
    if len(options) > 1:
        raise Invalid('Several Matrix rows match. Specify the method and condition in Matrix.')
    if options:
        return options[0]
    row = MatrixEditorSessionRow(_new_id(), None, max(r.row_order for r in rows.values()) + 1,
                                 test, None, fields.get('method'), fields.get('condition'),
                                 fields.get('requirement'), False)
    rows[row.draft_row_id] = row
    return row


def _edit_rows(rows, all_steps, selected, fields, change):
    affected = {s.row for s in selected}
    for rid in affected:
        row = rows[rid]
        subset = [s for s in selected if s.row == rid]
        changes = {k: v for k, v in fields.items() if (getattr(row, k) or '') != v}
        complete = len(subset) == sum(s.row == rid for s in all_steps)
        # A requirement may be overridden on a single occurrence without cloning a method.
        if not complete:
            changes.pop('requirement', None)
        if changes:
            row = replace(row, **changes)
            if not complete:
                row = replace(row, draft_row_id=_new_id(), source_row_snapshot_id=None,
                              row_order=max(r.row_order for r in rows.values()) + 1)
            rows[row.draft_row_id] = row
        for step in subset:
            step.row = row.draft_row_id
            if 'description' in change:
                step.description = change['description'].strip()
            if 'requirement' in fields:
                value = fields['requirement']
                step.requirement = None if value == (row.requirement or '') else value


def _arrange(active, groups, rows, change):
    action = change['action']
    ids = change.get('step_ids', [])
    all_steps = [step for group in groups.values() for step in group]
    by_id = {step.origin.step_id: step for step in all_steps}
    if len(ids) != len(set(ids)) or not set(ids) <= by_id.keys():
        raise Conflict('The selected steps changed. Reopen the group.')
    selected = [by_id[i] for i in ids]
    fields = {k: change[k].strip() for k in ('method', 'condition', 'requirement') if k in change}
    if 'test' in change:
        fields['test_item'] = change['test'].strip()
        if not fields['test_item']:
            raise Invalid('Enter a test name.')
    if action == 'insert':
        group = next((g.draft_group_id for g in active.groups if g.confirmed_group_id == change.get('group_id')), None)
        if group is None or selected:
            raise Invalid('Select one current group to insert a step.')
        row = _insert_row(rows, fields)
        step = _Occurrence(group, row.draft_row_id, 0, '', None, change.get('description') or None)
    else:
        if not selected or (action != 'edit' and len(selected) != 1):
            raise Invalid('Select the step to change.')
        step = selected[0]
        if action == 'edit':
            _edit_rows(rows, all_steps, selected, fields, change)
            return step
        if fields or 'description' in change:
            raise Invalid('Move or remove steps separately from technical changes.')
        groups[step.group].remove(step)
    siblings = groups[step.group]
    if action != 'remove':
        position = change.get('position')
        if not position or position > len(siblings) + 1:
            raise Invalid('Choose a position in this group.')
        siblings.insert(position - 1, step)
    elif not siblings:
        raise Invalid('Keep one step in the group or adjust the group in Matrix.')
    for number, item in enumerate(siblings, 1):
        item.number = number
    return None if action == 'remove' else step


def _command(active, change):
    draft = _build_editor_draft_from_active(active)
    groups = _occurrences(active, draft)
    rows = {r.draft_row_id: r for r in draft.rows}
    target = _arrange(active, groups, rows, change)
    cells, origins, texts, destinations = defaultdict(list), {}, [], {}
    for group, steps in groups.items():
        for s in steps:
            origins[group, s.number] = s.origin
            if s.origin:
                destinations[group, s.origin.draft_row_id, s.origin.sequence] = s
            cells[s.row, group].append(str(s.number) + s.suffix)
            if s.description is not None or s.requirement is not None:
                texts.append(ProjectMatrixDraftStepTextOverride(group, s.row, s.number, s.suffix,
                                                                s.description, s.requirement))
    durations = []
    for d in draft.duration_authorities:
        s = destinations.get((d.draft_group_id, d.draft_row_id, d.step_sequence))
        if s:
            durations.append(replace(d, draft_row_id=s.row, step_sequence=s.number))
    v = active.version
    occupied = {r for r, g in cells}
    original = {c.draft_row_id for c in draft.cells}
    return MatrixEditorSessionDraftSaveCommand(
        project_id=v.project_id, expected_active_confirmed_matrix_id=v.confirmed_matrix_id,
        expected_active_confirmed_revision=v.confirmed_revision, source_document_path=None,
        source_document_name=None, source_format=None, source_import_id=v.source_import_id,
        source_snapshot_id=v.source_snapshot_id, groups=draft.groups,
        rows=tuple(r for rid, r in rows.items() if rid in occupied or rid not in original),
        cells=tuple(MatrixEditorSessionCell(r, g, ','.join(values)) for (r, g), values in cells.items()),
        step_text_overrides=tuple(texts), duration_authorities=tuple(durations),
        point_profile=draft.point_profile, point_overrides=draft.point_overrides, plan_origins=origins,
        pre_test_buffer_days=v.pre_test_buffer_days, post_test_buffer_days=v.post_test_buffer_days,
        sample_received_date=v.sample_received_date, planned_test_start_date=v.planned_test_start_date,
        planned_test_complete_date=v.planned_test_complete_date, estimated_completion_date=v.estimated_completion_date,
    ), target


def publish_step(editor, active, change):
    """Caller holds the plan reservation and a savepoint for both editor operations."""
    command, target = _command(active, change)
    saved = editor.save_editor_draft(command)
    confirm = _confirm_command_from_save_command(command, confirmed_by='Report Editor')
    result = editor.confirm_session(replace(
        confirm, expected_editor_draft_id=saved.editor_draft_id,
        expected_saved_payload_signature=saved.saved_payload_signature,
        condition_action=change.get('condition_action'), condition_token=change.get('condition_token'),
    ))
    current = result.confirmed_snapshot
    if not current:
        raise Conflict('The step did not change. The existing plan has been kept.')
    data = report_steps(current)
    if target:
        group_id = next(g.confirmed_group_id for g in active.groups if g.draft_group_id == target.group)
        q = next(q for q in current.step_quantities
                 if q.confirmed_group_id == group_id and q.step_sequence == target.number)
        data['target'] = dict(group_id=group_id, row_id=q.confirmed_row_id, step_token=quantity_key(q)[2])
    if result.fee_rebase_promotion_status == 'failed':
        data['warning'] = 'Matrix updated. Review the fee calculation in Fees.'
    return data
