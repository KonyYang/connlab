"""Edit table-owned notes and method figures at their existing Word anchors."""
from collections import defaultdict
import re

from lxml import etree

from .photo_slots import NS
from .table_cells import _paragraph_text, _write_paragraph, cell_text, visible_rows
from .table_objects_figures import FigureReader, write_figures

_W = '{' + NS['w'] + '}'
_MARK = r'(?:\*{1,2}|#{1,2}|\^{1,2})'
_PREFIX = re.compile(r'^\s*(?P<mark>' + _MARK + r')\.?[ \t]*')
_SUFFIX = re.compile(r'(?<![*#^])(' + _MARK + r')\s*$')
_PROTECTED = etree.XPath(
    './/w:bookmarkStart | .//w:bookmarkEnd | .//w:ins | .//w:del | .//w:pPrChange'
    ' | .//w:rPrChange | .//w:vanish | .//w:numPr | .//w:pageBreakBefore | .//w:sectPr',
    namespaces=NS,
)


def _index(ident):
    return int(ident.removeprefix('after-').split('-')[0])


def _locations(rows):
    result = defaultdict(list)
    for row, values in enumerate(rows):
        for column, value in enumerate(values):
            if match := _SUFFIX.search(value):
                result[match[1]].append({'row': row, 'column': column})
    return result


def linked_markers(table):
    """Recognize annotations on the current table only, including python-docx CT_Tbl."""
    locations = _locations([[cell_text(c) for c in row] for row in visible_rows(table)])
    marked = {}
    for paragraph in table.itersiblings():
        if paragraph.tag == _W+'tbl' and not visible_rows(paragraph):
            continue
        if paragraph.tag != _W+'p':
            break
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
    value = _paragraph_text(paragraph)
    match = _PREFIX.match(value)
    marker = match['mark'] if match else ''
    text = value[match.end():] if match else value
    safe = block['editable'] and not _PROTECTED(paragraph) and text.strip()
    return dict(id=block['id'], marker=marker, text=text,
                editable=bool(safe), links=links.get(marker, []))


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
                    links = _locations(table['rows'])
                    if number == 5:
                        table['figures'] = []
                        figures.reset()
                continue
            if table is None or node.tag != _W+'p':
                continue
            if number == 5 and figures.consume(table, node, block):
                continue
            if block and block['kind'] == 'paragraph' and _paragraph_text(node).strip():
                table['notes'].append(_read_note(block, node, links))


def _verify_marks(block, edit, notes):
    """Reject only introduced mismatches. Old unpaired symbols can be literal text."""
    original = block['notes']
    old = _locations(block['rows'])
    new = _locations(edit.get('rows') if edit.get('rows') is not None else block['rows'])
    existing = {n['id']: n for n in original}
    seen = set()
    for note in notes:
        marker = note.get('marker') or ''
        if not marker:
            if note.get('links'):
                raise ValueError('Choose a marker for the linked note.')
            continue
        if not re.fullmatch(_MARK, marker):
            raise ValueError('Choose a supported note marker.')
        prior = existing.get(note['id'])
        preserved = prior and prior.get('marker') == marker
        if marker in seen and not preserved:
            raise ValueError('Choose a different marker for this note.')
        seen.add(marker)
        if (new[marker] != (note.get('links') or [])
                or (not new[marker] and not preserved)):
            raise ValueError(f'Check the table cells linked to note marker {marker}.')
    for marker in set(new) - seen:
        if new[marker] and (new[marker] != old[marker] or
                            any(n.get('marker') == marker for n in original)):
            raise ValueError(f'Add a note for marker {marker} or remove the marker from the table.')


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
        lines = note['text'].split('\n')
        if not lines[0].strip() or len(note['text']) > 20000:
            raise ValueError('Enter the note text or remove the note.')
        if not note.get('marker') and _PREFIX.match(lines[0]):
            raise ValueError('Add the marker from the linked table cell.')
        from .chapters import _heading
        for line in lines:
            p = etree.Element(_W+'p')
            _write_paragraph(p, line)
            if _heading(p):
                raise ValueError('A table note cannot start a new Word chapter.')
    for prior in old:
        if not prior['editable']:
            saved = next((n for n in notes if n['id'] == prior['id']), None)
            if (not saved or prior['text'] != saved['text']
                    or prior['marker'] != (saved.get('marker') or '')
                    or prior['links'] != (saved.get('links') or [])):
                raise ValueError('Keep this protected note and its marker intact in Word.')


def _append_note(anchor, text):
    paragraph = etree.Element(_W+'p')
    _write_paragraph(paragraph, text)
    anchor.addnext(paragraph)
    return paragraph


def _write_notes(table, edit, nodes):
    old = table['notes']
    notes = edit.get('notes')
    _verify_marks(table, edit, old if notes is None else notes)
    if notes is None or notes == old:
        return False
    _validate_notes(old, notes)
    by_id = {n['id']: n for n in notes}
    anchor = nodes[table['id']]
    changed = False
    for prior in old:
        ident = prior['id']
        paragraph = nodes[ident]
        if ident not in by_id:
            paragraph.getparent().remove(paragraph)
            changed = True
            continue
        anchor = paragraph
        note = by_id[ident]
        marker = note.get('marker') or ''
        if note['text'] == prior['text'] and marker == prior['marker']:
            continue
        prefix = marker + ' ' if marker else ''
        if marker and marker == prior['marker']:
            prefix = _PREFIX.match(_paragraph_text(paragraph))[0]
        first, *extra = note['text'].split('\n')
        _write_paragraph(paragraph, prefix + first)
        for line in extra:
            anchor = _append_note(anchor, line)
        changed = True
    for note in notes:
        if note['id'].startswith('local-'):
            marker = note.get('marker')
            prefix = marker + ' ' if marker else ''
            for line in (prefix + note['text']).split('\n'):
                anchor = _append_note(anchor, line)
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
            if direct and direct.get('text') is not None and (item.get('marker') or 'caption' in item):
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
