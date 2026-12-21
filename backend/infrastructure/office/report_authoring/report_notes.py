"""Independent table notes in samples, group results and equipment, plus the Chapter 6 tail."""
from zipfile import ZipFile

from lxml import etree

from backend.infrastructure.office.equipment_report_table import HEADERS
from .chapters import NS, PART, W, WordChapters, _block_remap, _directory, _id, _root
from .managed_notes import editable_note, managed_scope, note_lines, note_text, write_managed_note
from .sample_photos import SamplePhotos


def _position(item):
    return int(item['id'].split('-')[0])


def _primary_table(chapter):
    def eligible(block):
        if chapter['number'] == 3:
            return bool(block.get('sample_grid'))
        return block['rows'] and [x.strip().lower() for x in block['rows'][0]] == [x.lower() for x in HEADERS]

    tables = [b for b in chapter['blocks'] if b['kind'] == 'table' and eligible(b)]
    if len(tables) == 1:
        return _position(tables[0])


def _name(node):
    return node.find(W+'bookmarkStart').get(W+'name')


def inspect_notes(root, chapters):
    """Expose only contiguous, owned paragraphs. Never claim text from a neighbouring photo or table."""
    body = root.find(W+'body')
    anchors = {}
    for i, chapter in enumerate(chapters):
        number = chapter['number']
        if number not in (3, 6, 7):
            continue
        stop = _position(chapters[i+1]) if i+1 < len(chapters) else len(body)
        start = _position(chapter)
        owned = {j: scope for j in range(start+1, stop) if (scope := managed_scope(body[j]))}

        def attach(area, index, scope):
            notes = area['report_notes'] = []
            anchors[id(area)] = (body[index], [])
            while owned.get(index+1) == scope:
                index += 1
                owned.pop(index)
                p = body[index]
                notes.append(dict(id=_name(p), text=note_text(p), editable=editable_note(p)))
                anchors[id(area)][1].append(p)
            if not all(n['editable'] for n in notes) or len({n['id'] for n in notes}) != len(notes):
                area['notes_issue'] = 'Keep the special formatting of this note in Word.'

        if number == 6:
            for group in chapter.get('result_photos', []):
                grid = group['grid_index']
                scope = owned.get(grid+1, '')
                if scope.startswith('G'):
                    group['note_scope'] = scope
                attach(group, grid, group.get('note_scope', 'Group'))
            # Preserve section breaks and spacing that introduce the next heading.
            index = stop - 1
            while index > start:
                node = body[index]
                if owned.get(index) == 'Chapter':
                    index -= 1
                elif node.tag == W+'sectPr' or (node.tag == W+'p' and not note_text(node).strip()
                                                and not node.xpath('.//w:drawing|.//w:pict|.//w:object', namespaces=NS)):
                    index -= 1
                else:
                    break
            attach(chapter, index, 'Chapter')
        elif (index := _primary_table(chapter)) is not None:
            attach(chapter, index, 'Table')
        if owned:
            chapter['notes_issue'] = 'Check the position of notes moved in Word before rearranging them.'
            for group in chapter.get('result_photos', []):
                if group.get('note_scope') in owned.values():
                    group['notes_issue'] = chapter['notes_issue']
    return anchors


def write_notes(source, target, chapter_id, resolve, notes, evidence):
    """Resolve the same physical scope again after any preceding isolated Word changes."""
    gateway = WordChapters().protected
    protection = gateway.stage_editable_copy(source, target)
    with ZipFile(target) as archive:
        root = _root(archive)
        body = root.find(W+'body')
        chapters = _directory(body)
        SamplePhotos(archive, root, chapters)
        anchors = inspect_notes(root, chapters)
        chapter, = [c for c in chapters if c['id'] == chapter_id]
        area, scope = resolve(chapter)
        anchor, old = anchors[id(area)]
        notes = [dict(note, text=note_lines(note['text'])) for note in notes]
        by_name = {_name(p): p for p in old}
        if len({n['id'] for n in notes}) != len(notes) or any(
                not n['id'].startswith('local-') and n['id'] not in by_name for n in notes):
            raise ValueError('Notes changed in Word. Check this table before saving.')
        if [(n['id'], n['text']) for n in notes] == [(_name(p), note_text(p)) for p in old]:
            return False
        blocks = {_id(i, p): p for i, p in enumerate(body)}
        paragraphs = list(root.iter(W+'p'))
        # Leave other bookmarks in the tree while allocating new IDs, even
        # when a newly inserted note is moved ahead of an existing note.
        for note in notes:
            p = by_name.get(note['id'])
            if p is None:
                p = etree.Element(W+'p')
            anchor.addnext(p)
            if note_text(p) != note['text'] or not managed_scope(p):
                write_managed_note(p, note['text'], scope)
            anchor = p
        keep = {n['id'] for n in notes}
        for p in old:
            if _name(p) not in keep:
                body.remove(p)
        positions = {p: i for i, p in enumerate(root.iter(W+'p'))}
        evidence['paragraph_remap'] = {str(i): positions.get(p) for i, p in enumerate(paragraphs)
                                       if positions.get(p) != i}
        evidence['block_remap'] = _block_remap(body, blocks, {})
        xml = etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
        parts = [(entry, xml if entry.filename == PART else archive.read(entry)) for entry in archive.infolist()]
    with ZipFile(target, 'w') as out:
        out.comment = archive.comment
        for entry, data in parts:
            out.writestr(entry, data)
    gateway.restore_password_protection(target, protection)
    reopened, = [c for c in WordChapters().inspect(target) if c['id'] == chapter_id]
    actual, _ = resolve(reopened)
    if [n['text'] for n in actual['report_notes']] != [n['text'] for n in notes]:
        raise ValueError('Notes could not be verified in the saved report.')
    return True
