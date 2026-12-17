"""Guarded native Word sample table editing. Reuse actual retained rows and cells."""
from copy import deepcopy
from lxml import etree

from backend.application.report_authoring.sample_grid import validate_shape, visible
from .sample_mapping import sample_role, sample_roles, sample_title, ROLE_TITLE
from .cell_typography import format_cell_text
from .word_copy import NS

W = '{' + NS['w'] + '}'


def _ensure(parent, tag, *, first=False, **attrs):
    child = parent.find(W + tag)
    if child is None:
        child = etree.Element(W + tag)
        parent.insert(0 if first else len(parent), child)
    for key, value in attrs.items():
        child.set(W + key, str(value))
    return child


def inspect_grid(node, block):
    from .chapters import _plain, _value

    rows = node.findall(W+'tr')
    if not rows or any(len(row) != len(block['rows'][0]) for row in block['rows']):
        return
    if any(cell['span'] != 1 or cell.get('merge') for row in block['layout'] for cell in row):
        return
    title = node.find('w:tblPr/w:tblCaption', NS)
    values, flags = [], []
    for row in rows:
        data, writable = [], []
        for cell in row.findall(W+'tc'):
            paragraphs = cell.findall(W+'p')
            safe = bool(paragraphs) and all(child.tag in {W+'p', W+'tcPr'} for child in cell)
            safe = safe and all(_plain(p) for p in paragraphs)
            data.append('\n'.join(_value(p) for p in paragraphs) if safe else _value(cell))
            writable.append(safe)
        values.append(data)
        flags.append(writable)
    try:
        roles = sample_roles(values[0], title.get(W+'val') if title is not None else '')
    except ValueError:
        return
    if roles.count('description') != 1 or roles.count('part') != 1:
        return
    columns = [dict(id=f'c{index}', label=label, role=role, width=None, hidden=False)
               for index, (label, role) in enumerate(zip(values[0], roles))]
    grid = dict(columns=columns, row_ids=[f'r{i}' for i in range(1, len(rows))])
    if (not all(all(row) for row in flags)
            or any(c.tag not in {W+'tblPr', W+'tblGrid', W+'tr'} for c in node)
            or any(c.tag not in {W+'trPr', W+'tblPrEx', W+'tc'} for r in rows for c in r)
            or next(node.iter(W+'bookmarkStart', W+'bookmarkEnd', W+'commentRangeStart', W+'hMerge',
                              W+'ins', W+'del', W+'cellIns', W+'cellDel', W+'cellMerge'), None) is not None
            or any(tag.startswith((W+'moveFrom', W+'moveTo')) or tag.endswith('Change')
                   for tag in (element.tag for element in node.iter()) if isinstance(tag, str))):
        grid['locked'] = 'This table contains protected Word content. Edit plain cells here or change its structure in Word.'
    block.update(sample_grid=grid, rows=values, editable_cells=flags, editable=any(any(r) for r in flags))


def _cell_from(source):
    """Copy formatting only; never duplicate manual text, revision IDs or drawings."""
    cell = etree.Element(W+'tc')
    for path in ('w:tcPr', 'w:p/w:pPr', 'w:p/w:r/w:rPr'):
        props = source.find(path, NS)
        if props is None:
            continue
        parent = cell
        for tag in path.split('/')[:-1]:
            parent = _ensure(parent, tag[2:])
        clone = deepcopy(props)
        for change in list(clone.iter()):
            if change.tag.endswith('Change') or change.tag in {W+'numPr', W+'ins', W+'del'}:
                change.getparent().remove(change)
        parent.append(clone)
    paragraph = _ensure(cell, 'p')
    # A new text token must sit in the styled run, not in a bare sibling.
    run = paragraph.find(W+'r')
    if run is not None:
        _ensure(run, 't')
    return cell


def _write_cell(cell, value):
    from .chapters import _replace, _value

    paragraphs = cell.findall(W+'p')
    if '\n'.join(_value(p) for p in paragraphs) == value:
        return
    # Preserve paragraph-level formatting when the operator edits historical multi-paragraph cells.
    lines = value.split('\n', len(paragraphs) - 1)
    for paragraph, part in zip(paragraphs, lines):
        _replace(paragraph, part)
        format_cell_text(paragraph)
    for paragraph in paragraphs[len(lines):]:
        if next(paragraph.iter(W+'bookmarkStart', W+'bookmarkEnd', W+'ins', W+'del'), None) is not None:
            raise ValueError('Keep marked paragraphs in the sample cell or edit them directly in Word.')
        cell.remove(paragraph)


def _available_width(table):
    indentation = table.find('w:tblPr/w:tblInd', NS)
    indent = max(0, int(indentation.get(W+'w', '0'))) if indentation is not None else 0
    for sibling in table.itersiblings():
        props = sibling if sibling.tag == W+'sectPr' else sibling.find('w:pPr/w:sectPr', NS)
        if props is not None:
            page = props.find(W+'pgSz')
            margin = props.find(W+'pgMar')
            if page is not None and margin is not None:
                space = int(page.get(W+'w', 12240)) - sum(int(margin.get(W+side, 0)) for side in ('left', 'right', 'gutter'))
                return space - indent
            break
    return 9000 - indent


def _widths(table, columns, rows):
    available = _available_width(table)
    sizes = [round(c['width'] * 1440 / 25.4) if c.get('width') else 0 for c in columns]
    auto = [i for i, size in enumerate(sizes) if not size]
    free = available - sum(sizes)
    if free < 280 * len(auto):
        raise ValueError('The sample columns exceed the Word page. Reduce widths or set more columns to Auto.')
    if auto:
        weights = []
        for index in auto:
            length = max(len(line) for row in rows for line in row[index].split('\n'))
            weights.append(min(32, max(8, length)) ** .68)
        for i, weight in zip(auto, weights):
            sizes[i] = round(free * weight / sum(weights))
        sizes[auto[-1]] += available - sum(sizes)
    return sizes


def _layout(table, rows, columns, sizes):
    props = _ensure(table, 'tblPr', first=True)
    _ensure(props, 'tblW', type='dxa', w=sum(sizes))
    _ensure(props, 'tblLayout', type='fixed')
    if props.find(W+'tblBorders') is None:
        borders = _ensure(props, 'tblBorders')
        for edge in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
            _ensure(borders, edge, val='single', sz=4, color='auto')
    grid = table.find(W+'tblGrid')
    if grid is None:
        grid = etree.Element(W+'tblGrid')
        table.insert(1, grid)
    for column in grid.findall(W+'gridCol'):
        grid.remove(column)
    for size in sizes:
        etree.SubElement(grid, W+'gridCol').set(W+'w', str(size))
    _row_layout(rows, sizes)
    _write_roles(props, columns)


def _row_layout(rows, sizes=None):
    for index, row in enumerate(rows):
        trpr = _ensure(row, 'trPr', first=True)
        _ensure(trpr, 'cantSplit', val='1')
        if index == 0:
            _ensure(trpr, 'tblHeader', val='1')
        for height in trpr.findall(W+'trHeight'):
            if height.get(W+'hRule') == 'exact':
                height.set(W+'hRule', 'atLeast')
        for j, cell in enumerate(row.findall(W+'tc')):
            tcpr = _ensure(cell, 'tcPr', first=True)
            if sizes is not None:
                _ensure(tcpr, 'tcW', first=True, type='dxa', w=sizes[j])
            for nowrap in tcpr.findall(W+'noWrap'):
                tcpr.remove(nowrap)


def _write_roles(props, columns):
    # The Word table title contains semantic roles only, never private cell data.
    # It lets the standalone customer converter recognize renamed material fields.
    labels, roles = [c['label'] for c in columns], [c['role'] for c in columns]
    if any(sample_role(label) not in {'custom', role} for label, role in zip(labels, roles)):
        raise ValueError('Use the matching standard column for this heading or choose a different label.')
    old = props.find(W+'tblCaption')
    managed = old is not None and old.get(W+'val', '').startswith(ROLE_TITLE)
    title = sample_title(labels, roles)
    if title:
        if old is not None and not managed:
            raise ValueError('Keep standard headings to preserve the existing Word table title.')
        _ensure(props, 'tblCaption', val=title)
    elif managed:
        props.remove(old)


def _rebuild(table, original, current, data):
    before = visible(original)
    columns = visible(current)
    sizes = _widths(table, columns, data)
    prior = table.findall(W+'tr')
    old_rows = dict(zip(['', *original['row_ids']], prior, strict=True))
    old_columns = {c['id']: i for i, c in enumerate(before)}
    source = [row.findall(W+'tc') for row in prior]
    rows = []
    for row_id, line in zip(['', *current['row_ids']], data, strict=True):
        row = old_rows.get(row_id)
        new_row = row is None
        if new_row:
            row = etree.Element(W+'tr')
        cells = row.findall(W+'tc')
        for old in cells:
            row.remove(old)
        for i, (column, value) in enumerate(zip(columns, line, strict=True)):
            pos = old_columns.get(column['id'])
            if not new_row and pos is not None:
                cell = cells[pos]
            else:
                template = source[0 if not row_id or len(source) == 1 else 1]
                cell = _cell_from(template[pos if pos is not None else min(i, len(template) - 1)])
            _write_cell(cell, value)
            row.append(cell)
        rows.append(row)
    for row in prior:
        table.remove(row)
    table.extend(rows)
    _layout(table, rows, columns, sizes)


def write_grid(table, block, edit):
    data = edit.get('rows')
    original = edit.get('_original_grid', block['sample_grid'])
    current = edit.get('sample_grid')
    if not data:
        raise ValueError('Include the visible sample rows.')
    if current is None:
        if [len(r) for r in block['rows']] != [len(r) for r in data]:
            raise ValueError('Use the existing table dimensions to preserve its layout.')
        current = deepcopy(original)
        for col, label in zip(visible(current), data[0]):
            col['label'] = label
    validate_shape(data, current, original)
    structure = (current['row_ids'] != original['row_ids'] or data[0] != block['rows'][0]
                 or [(c['id'], c.get('width')) for c in visible(current)]
                 != [(c['id'], c.get('width')) for c in visible(original)])
    if structure:
        if block['sample_grid'].get('locked'):
            raise ValueError(block['sample_grid']['locked'])
        _rebuild(table, original, current, data)
        return True
    changed = False
    for i, (row, line) in enumerate(zip(table.findall(W+'tr'), data, strict=True)):
        for j, (cell, value) in enumerate(zip(row.findall(W+'tc'), line, strict=True)):
            if block['rows'][i][j] != value:
                if not block['editable_cells'][i][j]:
                    raise ValueError('This Word cell contains fields, images or protected formatting.')
                _write_cell(cell, value)
                changed = True
    if changed and not block['sample_grid'].get('locked'):
        # Respect existing widths on ordinary edits, but don't clip wrapped text.
        _row_layout(table.findall(W+'tr'))
    return changed or current['columns'] != original['columns']
