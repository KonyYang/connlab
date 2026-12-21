"""Edit table-owned notes and method figures at their existing Word anchors."""
from collections import defaultdict
import re

from lxml import etree

from .managed_notes import (
    clear_literal_cell, editable_note, managed_scope, mark_literal_cell, note_lines, note_text, write_managed_note,
)
from .photo_slots import NS
from .table_cells import _paragraph_text, _write_paragraph, cell_text, visible_rows
from .table_objects_figures import FigureReader, write_figures

_W = '{' + NS['w'] + '}'
_MARK = r'(?:\*{1,2}|#{1,2}|\^{1,2})'
_PREFIX = re.compile(r'^\s*(?P<mark>' + _MARK + r')\.?[ \t]*')
_SUFFIX = re.compile(r'(?<![*#^])(' + _MARK + r')\s*$')


def _index(ident):
    return int(ident.removeprefix('after-').split('-')[0])


def _locations(rows, cells):
    result = defaultdict(list)
    for row, values in enumerate(rows):
        for column, value in enumerate(values):
            if match := _SUFFIX.search(value):
                if any(managed_scope(p) == 'Literal' for p in cells[row][column].findall(_W+'p')):
                    continue
                result[match[1]].append({'row': row, 'column': column})
    return result


def linked_markers(table):
    """Recognize annotations on the current table only, including python-docx CT_Tbl."""
    cells = visible_rows(table)
    locations = _locations([[cell_text(c) for c in row] for row in cells], cells)
    marked = {}
    for paragraph in table.itersiblings():
        if paragraph.tag == _W+'tbl' and not visible_rows(paragraph):
            continue
        if paragraph.tag != _W+'p':
            break
        if managed_scope(paragraph):
            continue
        text = _paragraph_text(paragraph)
        prefix = _PREFIX.match(text)
        if not prefix:
            style = paragraph.find('w:pPr/w:pStyle', NS)
            if (style is not None and style.get(_W+'val', '').casefold() in ('heading1', '1', '标题1')
                    or re.match(r'^\s*(?:\d+[.)]\s*)?test (?:methods?|results|description)\b', text, re.I)):
                break
            continue
        if text[prefix.end():].strip():
            marker = prefix['mark']
            for cell in locations[marker]:
                marked[(cell['row'], cell['column'])] = marker
    return marked


def _read_note(block, paragraph, links):
    value = note_text(paragraph)
    marker = ''
    scope = managed_scope(paragraph)
    # Preserve a matching historical footnote. An unpaired prefix is part of
    # the actual prose, even when somebody later types a similar cell suffix.
    match = _PREFIX.match(value) if not scope else None
    if match and links.get(match['mark']) and value[match.end():].strip():
        marker, value = match['mark'], value[match.end():]
    safe = block['editable'] and scope in (None, 'Free') and editable_note(paragraph)
    return dict(id=block['id'], marker=marker, text=value, editable=safe, links=links.get(marker, []))


def inspect_objects(archive, root, chapters, *, previews=True):
    """Keep paragraph IDs available for legacy consumers and anchor remapping."""
    body = root.find('w:body', NS)
    figures = None
    for position, chapter in enumerate(chapters):
        number = chapter['number']
        if number not in (4, 5):
            continue
        blocks = {_index(b['id']): b for b in chapter['blocks']}
        stop = _index(chapters[position+1]['id']) if position+1 < len(chapters) else len(body)
        if number == 5:
            figures = figures or FigureReader(archive, root, previews)
        table = None
        for i in range(_index(chapter['id'])+1, stop):
            node, block = body[i], blocks.get(i)
            if node.tag == _W+'tbl':
                if block is None and not visible_rows(node):
                    continue
                table = block if block and block['kind'] == 'table' else None
                if table is not None:
                    table['notes'] = []
                    links = _locations(table['rows'], visible_rows(node))
                    if number == 5:
                        table['figures'] = []
                        figures.reset()
                continue
            if table is None or node.tag != _W+'p':
                continue
            if number == 5 and not managed_scope(node) and figures.consume(table, node, block):
                continue
            if block and block['kind'] == 'paragraph' and _paragraph_text(node).strip():
                table['notes'].append(_read_note(block, node, links))


def _updated_locations(block, edit, cells):
    rows = edit.get('rows') or block['rows']
    for row, values in enumerate(block['rows']):
        for column, value in enumerate(values):
            if value == rows[row][column] or not (previous := _SUFFIX.search(value)):
                continue
            current = _SUFFIX.search(rows[row][column])
            if not current or current[1] != previous[1]:
                for p in cells[row][column].findall(_W+'p'):
                    clear_literal_cell(p)
    return _locations(rows, cells)


def _verify_marks(block, edit, notes, nodes):
    """Only enforce selected associations. A literal suffix never requires a note."""
    original = block['notes']
    cells = visible_rows(nodes[block['id']])
    new = _updated_locations(block, edit, cells)
    existing = {n['id']: n for n in original}
    linked = {}
    ambiguous = set()
    for note in notes:
        marker = note.get('marker') or ''
        prior = existing.get(note['id'])
        links = note.get('links') or []
        if prior and (marker != prior['marker'] or links != prior['links']):
            raise ValueError('Keep the original note marker and its linked cells together.')
        if not marker:
            if links:
                raise ValueError('Choose a marker for the linked note.')
            if (prior and note['text'] == prior['text'] and not managed_scope(nodes[note['id']])
                    and (prefix := _PREFIX.match(note['text'])) and note['text'][prefix.end():].strip()):
                ambiguous.add(prefix['mark'])
            continue
        if not re.fullmatch(_MARK, marker):
            raise ValueError('Choose a supported note marker.')
        if not prior and (marker in linked or any(n['marker'] == marker for n in original)):
            raise ValueError('Choose a different marker for this note.')
        if not links or links != [cell for cell in new[marker] if cell in links]:
            raise ValueError(f'Check the table cells linked to note marker {marker}.')
        linked[marker] = links
    for prior in original:
        marker = prior['marker']
        if marker and marker not in linked and any(pos in new[marker] for pos in prior['links']):
            raise ValueError(f'Remove the linked marker {marker} from its table cell with the note.')
    # Preserve the difference between a deliberate link and a typed symbol
    # sharing the same spelling. Mark only the actual collision in its own cell.
    if ambiguous & linked.keys():
        raise ValueError('Choose a different marker to preserve the existing note text.')
    changed = False
    for marker in sorted(ambiguous | linked.keys()):
        for pos in new[marker]:
            if pos in linked.get(marker, ()):
                continue
            row, column = pos['row'], pos['column']
            if not edit.get('rows') or block['rows'][row][column] == edit['rows'][row][column]:
                raise ValueError('Choose a different marker to preserve the existing Word cell.')
            mark_literal_cell(cells[row][column].findall(_W+'p')[-1])
            changed = True
    return changed


def _validate_notes(old, notes):
    if len(notes) > 250:
        raise ValueError('Save up to 250 notes per table.')
    seen = set()
    original = {n['id']: n for n in old}
    for note in notes:
        ident = note['id']
        if ident in seen or (ident not in original and not ident.startswith('local-')):
            raise ValueError('Choose each note once from the current table.')
        seen.add(ident)
        prior = original.get(ident)
        if prior and prior['text'] == note['text'] and prior['marker'] == (note.get('marker') or ''):
            continue
        if (note.get('marker') and not note['text'].strip()) or len(note['text']) > 20000:
            raise ValueError('Enter the note text or remove the note.')
    for prior in old:
        if not prior['editable']:
            saved = next((n for n in notes if n['id'] == prior['id']), None)
            if (not saved or prior['text'] != saved['text']
                    or prior['marker'] != (saved.get('marker') or '')
                    or prior['links'] != (saved.get('links') or [])):
                raise ValueError('Keep this protected note and its marker intact in Word.')


def _order_notes(old, notes, nodes):
    """Reuse the original slots, leaving drawings and intervening layout in place."""
    wanted = {note['id'] for note in notes}
    before = [note['id'] for note in old if note['id'] in wanted]
    after = [note['id'] for note in notes if note['id'] in nodes]
    for note in old:
        if not note['editable']:
            pos = before.index(note['id'])
            if after[pos] != note['id'] or set(before[:pos]) != set(after[:pos]):
                raise ValueError('Keep the protected note in its original position in Word.')
    for note in old:
        if note['id'] not in wanted:
            paragraph = nodes[note['id']]
            paragraph.getparent().remove(paragraph)
    moves = []
    for current, target in zip(before, after):
        if current != target:
            slot = etree.Element(_W+'p')
            nodes[current].getparent().replace(nodes[current], slot)
            moves.append((slot, nodes[target]))
    for slot, paragraph in moves:
        slot.getparent().replace(slot, paragraph)
    return bool(moves) or len(before) != len(old)


def _write_linked(paragraph, note, prior):
    prefix = _PREFIX.match(_paragraph_text(paragraph))[0] if prior else note['marker'] + ' '
    value = prefix + note_lines(note['text'])
    _write_paragraph(paragraph, value.replace('\n', '\u2028'))
    if note_text(paragraph) != value:
        raise ValueError('Check the Word formatting of this linked note before saving.')


def _write_notes(table, edit, nodes):
    old = table['notes']
    notes = edit.get('notes')
    if notes is not None:
        _validate_notes(old, notes)
        notes = [n for n in notes if n['text'].strip() or n.get('links')]
    changed = _verify_marks(table, edit, old if notes is None else notes, nodes)
    if notes is None or notes == old:
        return changed
    by_id = {n['id']: n for n in old}
    changed |= _order_notes(old, notes, nodes)
    anchor = nodes[table['id']]
    example = next((nodes[n['id']] for n in old if n['editable']), None)
    for note in notes:
        prior = by_id.get(note['id'])
        if prior:
            anchor = nodes[note['id']]
            if note['text'] == prior['text']:
                continue
        else:
            paragraph = etree.Element(_W+'p')
            anchor.addnext(paragraph)
            anchor = paragraph
        if note.get('marker'):
            _write_linked(anchor, note, prior)
        else:
            write_managed_note(anchor, note['text'], example=example)
        changed = True
    return changed


def write_objects(archive, root, chapter, edits, nodes, parts, removed, photo_result=None):
    """Run after row writes, before serializing, using IDs from the untouched document."""
    if chapter['number'] not in (4, 5):
        return False
    tables = {b['id']: b for b in chapter['blocks'] if b['kind'] == 'table'}
    by_id = {e['id']: e for e in edits}
    changed = False
    figures = []
    for ident, table in tables.items():
        for item in table.get('notes', []) + table.get('figures', []):
            direct = by_id.get(item['id'])
            if direct and direct.get('text') is not None and (
                    item.get('marker') or 'caption' in item or managed_scope(nodes[item['id']])):
                raise ValueError('Use the linked note or method figure to edit this Word paragraph.')
        edit = by_id.get(ident)
        if not edit:
            continue
        if 'notes' in table:
            changed |= _write_notes(table, edit, nodes)
        elif edit.get('notes') is not None:
            raise ValueError('Choose a suitable table before adding notes.')
        if edit.get('figures') is not None:
            if chapter['number'] != 5 or 'figures' not in table:
                raise ValueError('Choose a methods table to edit illustrations.')
            figures.append((table, edit['figures']))
    if figures:
        changed |= write_figures(archive, root, figures, nodes, parts, removed, photo_result)
    return changed
