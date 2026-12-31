"""Match a concrete execution only through its own group, row and occurrence."""
from collections import Counter, defaultdict
from dataclasses import replace

from backend.application.confirmed_matrix_test_record_preview_service import is_llcr_test_item, project_confirmed_matrix
from backend.application.matrix_draft_identity import PlanOrigins, cloned_group_id, cloned_row_id
from backend.application.matrix_step_cell_projection import occurrence_counts
from backend.application.matrix_test_points_authority import step_point_selection
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.domain.results_worksheet import measurement_text as _display_text
from backend.domain.worksheet_sample_notes import explicit_samples, renumber_sample_note


def quantity_key(item):
    token = str(item.step_sequence) + (item.step_suffix_note or '').strip()
    return item.confirmed_group_id, item.confirmed_row_id, token


def binding(item):
    """First publication and legacy rows already have a unique physical ID."""
    origin = item.confirmed_step_quantity_id
    return item.step_id or origin, item.execution_scope_id or origin


def _conditions(matrix):
    """Free descriptions and notes have no authority over an execution."""
    durations = {quantity_key(d): d.normalized_hours for d in matrix.duration_authorities}
    overrides = {(o.draft_group_id, o.draft_row_id, o.step_sequence): o for o in matrix.version.point_overrides}
    selections = {quantity_key(q): overrides.get((q.draft_group_id, q.draft_row_id, q.step_sequence))
                  for q in matrix.step_quantities}
    result = {}
    for group in project_confirmed_matrix(matrix).groups:
        for step in group.steps:
            token = str(step.sequence) + (step.suffix_note or '')
            key = step.confirmed_group_id, step.confirmed_row_id, token
            result[key] = (_display_text(step.test_item).casefold(), _display_text(step.method),
                           _display_text(step.condition), _display_text(step.requirement),
                           _display_text(group.sample_quantity_expression), durations.get(key),
                           step_point_selection(matrix.version.point_profile, step.test_item, selections.get(key)))
        # The measured LLCR phase is determined by the sequence, never by an editable caption.
        llcr = [s for s in group.steps if is_llcr_test_item(s.test_item)]
        for index, step in enumerate(llcr):
            key = step.confirmed_group_id, step.confirmed_row_id, str(step.sequence) + (step.suffix_note or '')
            result[key] += (index == 0, index == len(llcr) - 1)
    counts = occurrence_counts((c.confirmed_group_id, c.confirmed_row_id, c.cell_value) for c in matrix.cells)
    return result, counts


def _measurement(q):
    return (q.test_points_per_sample, q.readings_per_point, q.contact_points_per_sample, q.contact_plan)


def _by_cell(quantities):
    groups = defaultdict(list)
    for q in quantities:
        groups[q.draft_group_id, q.draft_row_id].append(q)
    return groups


def _explicit_steps(active, published, origins, groups, before, after):
    """The operation specifies a one-to-one mapping, even when two siblings swap numbers."""
    from backend.application.matrix_editor_session_contracts import MatrixEditorSessionDraftConflictError

    old = {binding(q)[0]: q for q in active.step_quantities}
    labels = defaultdict(dict)
    remaining = dict(origins)
    result = []
    for new in published.step_quantities:
        group = groups.get(new.draft_group_id)
        slot = group, new.step_sequence
        if slot not in remaining:
            raise MatrixEditorSessionDraftConflictError('The plan changed. Check the step sequence again.')
        source = remaining.pop(slot)
        if source:
            prior = old.pop(source.step_id, None)
            if (not prior or prior.draft_group_id != group or prior.draft_row_id != source.draft_row_id
                    or prior.step_sequence != source.sequence):
                raise MatrixEditorSessionDraftConflictError('The selected step has changed. Reopen this group.')
            identity, scope = binding(prior)
            key = quantity_key(new)
            unchanged = before[quantity_key(prior)] == after[key] and _measurement(prior) == _measurement(new)
            new = replace(new, step_id=identity, execution_scope_id=scope if unchanged else None)
            labels[new.confirmed_group_id][prior.step_sequence] = key[2]
        result.append(new)
    if remaining:
        raise MatrixEditorSessionDraftConflictError('A planned step is missing. Check the sequence in Matrix.')
    return _apply_sample_assignments(active, replace(published, step_quantities=tuple(result)), groups, labels)


def continue_steps(active, published, *, origins: PlanOrigins | None = None):
    """Only exact clones can continue. Imported replacements never enter here."""
    draft = published.version.project_matrix_draft_id
    groups = {cloned_group_id(draft, g.draft_group_id): g.draft_group_id for g in active.groups}
    rows = {cloned_row_id(draft, r.draft_row_id): r.draft_row_id for r in active.rows}
    before, old_counts = _conditions(active)
    after, new_counts = _conditions(published)
    if origins is not None:
        return _explicit_steps(active, published, origins, groups, before, after)
    original = _by_cell(active.step_quantities)
    updated = []
    for new in published.step_quantities:
        group, row = new.draft_group_id, new.draft_row_id
        candidates = original.get((groups.get(group), rows.get(row)), ())
        if not candidates:
            updated.append(new)
            continue
        numbers = old_counts[candidates[0].confirmed_group_id, candidates[0].confirmed_row_id]
        siblings = new_counts[new.confirmed_group_id, new.confirmed_row_id]
        # A unique occurrence may be renumbered. In a repeated cell, never
        # infer which occurrence was removed or added from relative position.
        if numbers.total() != 1 or siblings.total() != 1:
            candidates = [q for q in candidates if q.step_sequence == new.step_sequence]
        # Suffixes are footnote marks. Duplicate numbers in an old cell
        # cannot establish a one-to-one continuation, even with different marks.
        if len(candidates) == 1 and siblings[new.step_sequence] == numbers[candidates[0].step_sequence] == 1:
            old = candidates[0]
            old_key, new_key = quantity_key(old), quantity_key(new)
            if old_key in before and new_key in after:
                identity, scope = binding(old)
                unchanged = before[old_key] == after[new_key] and _measurement(old) == _measurement(new)
                # The new physical ID is fresh even for 450 -> 500 -> 450.
                new = replace(new, step_id=identity, execution_scope_id=scope if unchanged else None)
        updated.append(new)
    result = replace(published, step_quantities=tuple(updated))
    labels = _note_targets(active, result, groups, rows, old_counts, new_counts)
    return _apply_sample_assignments(active, result, groups, labels)


def _note_targets(active, result, groups, rows, old_counts, new_counts):
    """A cloned cell can carry a label even if the old step never had a quantity."""
    old_groups = {g.draft_group_id: g.confirmed_group_id for g in active.groups}
    old_rows = {r.draft_row_id: r.confirmed_row_id for r in active.rows}
    labels = defaultdict(dict)
    for q in result.step_quantities:
        source = old_groups.get(groups.get(q.draft_group_id)), old_rows.get(rows.get(q.draft_row_id))
        before = old_counts.get(source)
        if not before:
            continue
        after = new_counts[q.confirmed_group_id, q.confirmed_row_id]
        old = next(iter(before)) if before.total() == after.total() == 1 else q.step_sequence
        if before[old] == after[q.step_sequence] == 1:
            labels[q.confirmed_group_id][old] = quantity_key(q)[2]
    return labels


def _apply_sample_assignments(active, result, groups, labels):
    previous = {g.draft_group_id: g for g in active.groups}
    moves = defaultdict(dict)
    # A sample allocation belongs to the step, even if its electrical conditions change.
    numbers = {binding(q)[0]: q.step_sequence for q in active.step_quantities}
    for q in result.step_quantities:
        if q.step_id in numbers:
            moves[q.confirmed_group_id][numbers[q.step_id]] = q
    updated, changed = [], set()
    for group in result.groups:
        prior = previous.get(groups.get(group.draft_group_id))
        if prior and (prior.sample_note or group.sample_note):
            gid = group.confirmed_group_id
            if prior.sample_note and group.sample_note:
                note = renumber_sample_note(group.sample_note, labels[gid], original=prior.sample_note)
                group = replace(group, sample_note=note)
            before = explicit_samples(prior.sample_note)
            after = explicit_samples(group.sample_note)
            for old, q in moves[gid].items():
                if before.get(old) != after.get(q.step_sequence):
                    changed.add(q.step_id)
        updated.append(group)
    steps = tuple(replace(q, execution_scope_id=None) if q.step_id in changed else q
                  for q in result.step_quantities)
    return replace(result, groups=tuple(updated), step_quantities=steps)


def current_step_keys(previous, current, *, require_same_scope=True):
    """Translate retained step references, including photos, without changing the source record."""
    if previous.version.project_id != current.version.project_id:
        return {}

    def identity(q):
        return binding(q) if require_same_scope else binding(q)[0]

    sources = Counter(identity(q) for q in previous.step_quantities)
    targets = defaultdict(list)
    for q in current.step_quantities:
        targets[identity(q)].append(quantity_key(q))
    return {quantity_key(q): targets[identity(q)][0] for q in previous.step_quantities
            if sources[identity(q)] == 1 and len(targets[identity(q)]) == 1}


def changed_conditions(previous, current, affected):
    """Offer a choice only for the same test and samples with just the condition changed."""
    def details(matrix):
        conditions, _ = _conditions(matrix)
        notes = {g.confirmed_group_id: explicit_samples(g.sample_note) for g in matrix.groups}
        steps = {(s.confirmed_group_id, s.confirmed_row_id, str(s.sequence) + (s.suffix_note or '')): s
                 for g in project_confirmed_matrix(matrix).groups for s in g.steps}
        details = {}
        for q in matrix.step_quantities:
            key = quantity_key(q)
            if key not in conditions:
                continue
            fields = conditions[key]
            samples = notes[key[0]].get(q.step_sequence)
            details[key] = steps[key], (fields[:2], fields[3:], _measurement(q), samples)
        return details

    before, after = details(previous), details(current)
    groups = {g.confirmed_group_id: g.group_label or g.group_key for g in current.groups}
    result = {}
    for key, target in affected.items():
        if key not in before or target not in after:
            continue
        old, origin = before[key]
        new, destination = after[target]
        if origin == destination and _display_text(old.condition) != _display_text(new.condition):
            group = groups[target[0]]
            label = f"Group {group}" if group.isdigit() else group
            result[key] = (f"{label} · Step {target[2]} · {new.test_item} · "
                           f"{old.condition or '—'} → {new.condition or '—'}", old.condition)
    return result


def current_plan_snapshot(previous, published):
    """Keep the root and cloned objects. A changed execution scope needs fresh write coordinates."""
    root = previous.version.confirmed_matrix_id
    draft = published.version.project_matrix_draft_id
    groups = {cloned_group_id(draft, g.draft_group_id): g.confirmed_group_id for g in previous.groups}
    rows = {cloned_row_id(draft, r.draft_row_id): r.confirmed_row_id for r in previous.rows}
    # A retired occurrence must not accept a delayed request, even if its number is reused.
    continuing = current_step_keys(previous, published)
    retired = {q.confirmed_row_id for q in previous.step_quantities if quantity_key(q) not in continuing}
    # A new sibling could reuse a number from an earlier screen on the same row.
    retained = set(continuing.values())
    expanded = {q.confirmed_row_id for q in published.step_quantities if quantity_key(q) not in retained}
    group_ids = {g.confirmed_group_id: groups.get(g.draft_group_id, g.confirmed_group_id)
                 for g in published.groups}
    # An address can be reused by a different sibling two or more edits later.
    # Retire the row whenever an occurrence in a repeated cell moves.
    old_keys = {quantity_key(q) for q in previous.step_quantities}
    counts = Counter(key[:2] for key in old_keys)
    prior_rows = {r.confirmed_row_id: rows.get(r.draft_row_id) for r in published.rows}
    for key, (group, row, token) in continuing.items():
        address = group_ids[group], prior_rows[row], token
        if address != key and (address in old_keys or counts[key[:2]] > 1):
            expanded.add(row)
    row_ids = {}
    for row in published.rows:
        old = rows.get(row.draft_row_id)
        new = row.confirmed_row_id
        row_ids[new] = old if old and old not in retired and new not in expanded else new

    def remap(items, **fields):
        return tuple(replace(item, confirmed_group_id=group_ids[item.confirmed_group_id],
                             confirmed_row_id=row_ids[item.confirmed_row_id], **fields) for item in items)

    return replace(published, version=replace(published.version, confirmed_matrix_id=root),
                   groups=tuple(replace(g, confirmed_matrix_id=root, confirmed_group_id=group_ids[g.confirmed_group_id])
                                for g in published.groups),
                   rows=tuple(replace(r, confirmed_matrix_id=root, confirmed_row_id=row_ids[r.confirmed_row_id])
                              for r in published.rows),
                   cells=remap(published.cells, confirmed_matrix_id=root),
                   step_quantities=remap(published.step_quantities, confirmed_matrix_id=root),
                   duration_authorities=remap(published.duration_authorities, confirmed_matrix_id=root),
                   step_text_overrides=remap(published.step_text_overrides))


def current_target(matrices, project_id, request):
    """Translate only an ordinary single-step write. Never redirect a batch or signature."""
    current = matrices.get_active_by_project(project_id)
    if not current:
        return request
    if current.version.confirmed_matrix_id == request['matrix_id']:
        # Only a single, uninterrupted occurrence can be located by its stable group and row.
        matches = [q for q in current.step_quantities if q.confirmed_group_id == request['group_id']
                   and q.confirmed_row_id == request['row_id']]
        if (len(matches) == 1 and matches[0].execution_scope_id
                and quantity_key(matches[0])[2] != request['step_token']
                and matrices.is_current_copy(request['matrix_id'])):
            return dict(request, step_token=quantity_key(matches[0])[2])
        return request
    previous = matrices.get(request['matrix_id'])
    if previous and previous.version.project_id == current.version.project_id == project_id:
        key = request['group_id'], request['row_id'], request['step_token']
        match = current_step_keys(previous, current).get(key)
        if match:
            group, row, token = match
            return dict(request, matrix_id=current.version.confirmed_matrix_id,
                        group_id=group, row_id=row, step_token=token)
    raise ReportAuthoringConflict('The step or its test conditions changed. Keep your input and reopen this step.')
