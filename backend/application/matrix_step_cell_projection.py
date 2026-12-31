"""Read a Matrix cell with the suffix spelling registered by its own snapshot."""

from collections import Counter, defaultdict
from itertools import chain

from backend.modules.test_plan.matrix_step_sequence_validation import parse_step_tokens, step_cell_for_projection


def occurrence_counts(cells):
    """Count actual tokens. A legacy cell may have fewer quantity records than steps."""
    counts = defaultdict(Counter)
    for group, row, value in cells:
        tokens, errors = parse_step_tokens(value, normalize_editor_suffix=True)
        if not errors:
            counts[group, row].update(token.sequence for token in tokens)
    return counts


def confirmed_cell_values(snapshot):
    registered = defaultdict(set)
    matrix_id = snapshot.version.confirmed_matrix_id
    for item in chain(snapshot.step_quantities, getattr(snapshot, "step_text_overrides", ()),
                      getattr(snapshot, "duration_authorities", ())):
        if getattr(item, "confirmed_matrix_id", matrix_id) != matrix_id:
            continue
        registered[item.confirmed_group_id, item.confirmed_row_id].add(
            (item.step_sequence, (item.step_suffix_note or "").strip())
        )
    # Point exceptions refer to draft IDs even when owned by a confirmed version.
    if overrides := getattr(snapshot.version, "point_overrides", ()):
        groups = {g.draft_group_id: g.confirmed_group_id for g in snapshot.groups}
        rows = {r.draft_row_id: r.confirmed_row_id for r in snapshot.rows}
        for item in overrides:
            key = groups.get(item.draft_group_id), rows.get(item.draft_row_id)
            registered[key].add((item.step_sequence, item.step_suffix_note.strip()))
    values = {}
    for cell in snapshot.cells:
        key = cell.confirmed_group_id, cell.confirmed_row_id
        values[key] = step_cell_for_projection(cell.cell_value, registered[key], editing=False)
    return values


def draft_cell_values(draft):
    return editor_cell_values(draft.cells, chain(
        draft.step_quantities, draft.step_text_overrides, draft.duration_authorities, draft.record.point_overrides,
    ))


def editor_cell_values(cells, items):
    registered = defaultdict(set)
    for item in items:
        registered[item.draft_group_id, item.draft_row_id].add(
            (item.step_sequence, (item.step_suffix_note or "").strip())
        )
    values = {}
    for cell in cells:
        key = cell.draft_group_id, cell.draft_row_id
        values[key] = step_cell_for_projection(cell.cell_value, registered[key], editing=True)
    return values
