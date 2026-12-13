"""Chapter 3 table identities and private column recovery tied to report lineage."""
from copy import deepcopy
from hashlib import sha256
import json
import re


def visible(grid):
    return [col for col in grid['columns'] if not col.get('hidden')]


def _signature(rows):
    return sha256(json.dumps(rows, ensure_ascii=False).encode('utf-8')).hexdigest()


def _identity(rows, grid):
    roles = [col['role'] for col in visible(grid)]
    if 'part' not in roles:
        return []
    return [_signature([row[roles.index(key)].strip() for key in ('part', 'lot') if key in roles])
            if row[roles.index('part')].strip() else '' for row in rows[1:]]


def _table(chapter):
    tables = [b for b in chapter['blocks'] if b.get('sample_grid')]
    return tables[0] if len(tables) == 1 else None


def restore_grid(chapter, ancestors):
    """Never restore a hidden value to an unrelated row based only on position."""
    block = _table(chapter)
    if not block:
        return
    saved = next((prev['evidence']['sample_grid'] for prev in ancestors
                  if prev.get('evidence', {}).get('sample_grid')), None)
    if not saved:
        return
    rows, base = block['rows'], block['sample_grid']
    state = deepcopy(saved['state'])
    hidden = any(c.get('hidden') for c in state['columns'])
    warning = 'The Word sample list changed. Check hidden data in the previous report version.'
    if [c['label'] for c in visible(state)] != rows[0] or [c['role'] for c in visible(state)] != [
            c['role'] for c in visible(base)]:
        if hidden:
            base['warning'] = warning
        return
    if saved['signature'] != _signature(rows):
        old, new = saved['identity'], _identity(rows, base)
        if not new or not all(new) or len(set(new)) != len(new) or len(set(old)) != len(old) or not set(old).issubset(new):
            if hidden:
                base['warning'] = warning
            return
        order = [old.index(key) if key in old else None for key in new]
        state['row_ids'] = [state['row_ids'][i] if i is not None else 'word-'+key[:24] for i, key in zip(order, new)]
        for column in state['columns']:
            if column.get('hidden'):
                column['values'] = [column['values'][i] if i is not None else '' for i in order]
    state.pop('locked', None)
    state.pop('warning', None)
    if base.get('locked'):
        state['locked'] = base['locked']
    block['sample_grid'] = state


def carry_reviewed_cells(chapter, ancestors, changes, selected, evidence):
    """Cell-only imports preserve row identity, even when correcting a Lot.

    Project only proven substitutions on the exact Word rows. On reopen, the
    signature must still match or restore_grid will check the identities again.
    """
    restore_grid(chapter, ancestors)
    block = _table(chapter)
    if not block or block['sample_grid'].get('warning'):
        return
    grid = block['sample_grid']
    rows = deepcopy(block['rows'])
    applied = False
    for change in changes:
        for field in change.get('fields') or [change]:
            match = re.fullmatch(r'sample\.(\d+)\.(\d+)', field['id'])
            if not match or not {field['id'], change['id']} & selected:
                continue
            i, j = map(int, match.groups())
            if not 0 < i < len(rows) or j >= len(rows[i]) or rows[i][j] != field['current']:
                return
            rows[i][j] = field['proposed']
            applied = True
    if applied:
        evidence['sample_grid'] = dict(state=grid, signature=_signature(rows), identity=_identity(rows, grid))


def record_grid(chapter, edits, evidence):
    """Keep hidden cells off the Word package, including its customer projection."""
    block = _table(chapter)
    for edit in edits:
        if not block or edit['id'] != block['id']:
            if edit.get('sample_grid') is not None:
                raise ValueError('Select one unambiguous sample table before changing its layout.')
            continue
        rows = edit.get('rows')
        if not rows:
            raise ValueError('Include the visible sample rows.')
        # Only the service can attach the original row/column order to the edit.
        original = block['sample_grid']
        edit['_original_grid'] = original
        state = deepcopy(edit.get('sample_grid') or original)
        if not edit.get('sample_grid'):
            for col, label in zip(visible(state), rows[0]):
                col['label'] = label
        validate_shape(rows, state, original)
        evidence['sample_grid'] = dict(state=state, signature=_signature(rows), identity=_identity(rows, state))


def validate_shape(rows, state, original):
    columns, ids = state['columns'], state['row_ids']
    old_roles = {c['id']: c['role'] for c in original['columns']}
    shown = visible(state)
    if (not rows or len(rows) != len(ids) + 1 or len(set(ids)) != len(ids)
            or len(columns) > 63 or len({c['id'] for c in columns}) != len(columns)
            or rows[0] != [c['label'] for c in shown] or any(len(row) != len(shown) for row in rows)):
        raise ValueError('Match each sample row and column to its Word value exactly once.')
    roles = [c['role'] for c in columns if c['role'] != 'custom']
    if len(set(roles)) != len(roles) or not {'part', 'description'} <= {c['role'] for c in shown}:
        raise ValueError('Keep one Description and Part # visible and use each standard column only once.')
    if any(not any(c['id'] == ident and c['role'] == role for c in shown)
           for ident, role in old_roles.items() if role in {'description', 'part'}):
        raise ValueError('Retain the original part and description columns for matching samples.')
    labels = [c['label'].strip().casefold() for c in columns]
    if '' in labels or len(set(labels)) != len(labels):
        raise ValueError('Give each sample column a different, nonempty name.')
    for col in columns:
        if col['id'] in old_roles and old_roles[col['id']] != col['role']:
            raise ValueError('The sample column meaning changed. Reload the Word table.')
        if col.get('hidden') and len(col.get('values') or []) != len(ids):
            raise ValueError('Retain one value per sample for each hidden column.')
        if not col.get('hidden') and col.get('values') is not None:
            raise ValueError('Use the visible sample cells as the only source of their values.')


def _selection(chapter, edits):
    blocks = [b for b in chapter['blocks'] if b['kind'] == 'table' and b.get('rows')]
    # Legacy chapters and tests may predate the grid descriptor.
    tables = [b for b in blocks if b.get('sample_grid') or (len(b['rows'][0]) >= 2
              and b['rows'][0][0].strip().casefold() == 'description'
              and re.fullmatch(r'part\s*(?:#|number|no\.?)|p/n', b['rows'][0][1].strip(), re.I))]
    if len(tables) != 1:
        return [], None
    block = tables[0]
    edit = next((e for e in edits if e['id'] == block['id']), {})
    return edit.get('rows') or block['rows'], edit.get('sample_grid') or block.get('sample_grid')


def sample_cells(chapter, edits=()):
    """Index by stable column ID so layout changes do not imply a new sample."""
    rows, grid = _selection(chapter, edits)
    if not grid:
        return {}
    columns = visible(grid)
    return {i: {col['id']: value for col, value in zip(columns, row, strict=True)}
            for i, row in enumerate(rows[1:], 1)}


def sample_ids(chapter, edits=()):
    rows, grid = _selection(chapter, edits)
    values = grid['row_ids'] if grid else [f'r{i}' for i in range(1, len(rows))]
    return dict(enumerate(values, 1))


def sample_rows(chapter, edits=()):
    """Preserve the historical evidence tuple (description, part, remaining cells)."""
    rows, grid = _selection(chapter, edits)
    if not rows:
        return {}
    indexes = list(range(len(rows[0])))
    if grid:
        roles = [col['role'] for col in visible(grid)]
        if 'description' not in roles or 'part' not in roles:
            return {}
        primary = [roles.index('description'), roles.index('part')]
        indexes = primary + [i for i in indexes if i not in primary]
    return {i: [row[j] for j in indexes] for i, row in enumerate(rows[1:], 1)
            if len(row) == len(indexes) and row[indexes[1]].strip()}
