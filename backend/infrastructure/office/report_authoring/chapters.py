"""Locate chapter boundaries and edit selected native Word text in a retained copy."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import re
from zipfile import ZipFile, is_zipfile

from lxml import etree

from .narrative import (
    accepted_text, apply_narrative, final_blocks, historical_paragraphs, narrative_block, narrative_edits,
)
from .sample_photos import SamplePhotos
from .word_projection import LastWordProjection
from .cell_typography import empty_cell_run
from .table_cells import _paragraph_text, _write_paragraph, cell_protection, cell_text, editable_cell, run_fragments, visible_rows, write_rows
from .managed_notes import managed_scope
from .sample_grid import inspect_grid, write_grid
from .sample_photo_layout import is_photo_table

from backend.infrastructure.office.equipment_report_table import current_equipment_table_xml
from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway
from backend.infrastructure.office.report_authoring.word_copy import NS, text


W = '{' + NS['w'] + '}'
PART = 'word/document.xml'
SPACE = '{http://www.w3.org/XML/1998/namespace}space'
NUMBERED = re.compile(r'^(\d{1,2})(?:[.)]\s*(?!\d)|\s+)([^\d].*)$')
NAMES = {
    'purpose': 1, 'conclusion': 2, 'conclusions': 2, 'sample description': 3,
    'test description': 4, 'test methods/requirements': 5, 'test results': 6,
    'equipments': 7, 'test equipment': 7, 'equipment': 7, 'revision record': 8,
}
EDITABLE = {1, 2, 3, 4, 5, 8}
_TEXT_EDITABLE = EDITABLE | {'appendix'}


def _id(index, element):
    return f'{index}-{sha256(etree.tostring(element, method="c14n")).hexdigest()[:24]}'


def _heading(p):
    if p.tag != W + 'p' or managed_scope(p):
        return None
    value = (accepted_text(p) if p.xpath('.//w:moveFrom | .//w:del', namespaces=NS) else text(p)).strip()
    if not value or len(value) > 120:
        return None
    # A table of contents entry has a tab/field pointing at a page number.
    if p.xpath('.//w:instrText | .//w:fldSimple', namespaces=NS):
        return None
    style = p.xpath('w:pPr/w:pStyle/@w:val', namespaces=NS)
    first_level = (bool(style and style[0].lower().replace(' ', '') in {'heading1', '1', '标题1'})
                   or bool(p.xpath('w:pPr/w:outlineLvl[@w:val="0"]', namespaces=NS)))
    matched = NUMBERED.match(value)
    if matched and (first_level or matched[2].isupper() or matched[2].strip().casefold() in NAMES):
        return int(matched[1]), value
    if value.casefold() in NAMES and (first_level or value.isupper()):
        return NAMES[value.casefold()], value
    if first_level or re.match(r'^appendix(?:\s+[A-Z0-9]+)?(?:$|\s*[:.\-–])', value, re.I):
        return None, value
    return None


def _plain(p):
    allowed = {W+n for n in ('pPr', 'r', 'proofErr', 'bookmarkStart', 'bookmarkEnd', 'ins', 'del')}
    runs = p.xpath('./w:r | ./w:ins/w:r', namespaces=NS)
    return (p.tag == W+'p' and all(x.tag in allowed for x in p)
            and all(x.tag in {W+'r', W+'del'} for ins in p.findall('w:ins', NS) for x in ins)
            and all(x.tag in {W+'rPr', W+'t', W+'tab', W+'br', W+'lastRenderedPageBreak'} for run in runs for x in run)
            and not p.xpath('./w:pPr/w:sectPr | .//w:del//w:t | .//w:br[@w:type and @w:type!="textWrapping"]', namespaces=NS))


def _tokens(p):
    return [node for run in p.xpath('./w:r | ./w:ins/w:r', namespaces=NS) for node in run
            if node.tag in {W+'t', W+'br', W+'tab'}]


def _token_value(node):
    return '\n' if node.tag == W+'br' else '\t' if node.tag == W+'tab' else node.text or ''


def _value(node):
    if node.tag == W+'tc':
        paragraphs = node.findall('w:p', NS)
        if len(paragraphs) == 1 and len(node.xpath('.//w:p', namespaces=NS)) == 1:
            node = paragraphs[0]
    if node.tag == W+'p' and _plain(node):
        return ''.join(_token_value(t) for t in _tokens(node))
    return text(node)


def _cells(tbl):
    rows = [row.findall('w:tc', NS) for row in tbl.findall('w:tr', NS)]
    return rows


def _layout(rows):
    result = []
    for row in rows:
        cells = []
        for cell in row:
            span = cell.find('w:tcPr/w:gridSpan', NS)
            merge = cell.find('w:tcPr/w:vMerge', NS)
            cells.append(dict(span=int(span.get(W+'val', '1')) if span is not None else 1,
                              merge=merge.get(W+'val', 'continue') if merge is not None else None))
        result.append(cells)
    return result


def _protected_conclusion_table(table, ident):
    # SDT/custom XML can introduce physical rows or cells outside the direct
    # writer's coordinate system. Project the final view without flattening it.
    rows = []
    for row in table.xpath('.//w:tr[not(ancestor::w:tr or w:trPr/w:del or w:trPr/w:moveFrom)]', namespaces=NS):
        cells = row.xpath('.//w:tc[not(ancestor::w:tc or w:tcPr/w:cellDel)]', namespaces=NS)
        if cells:
            rows.append(cells)
    values = [['\n'.join(accepted_text(p) for p in cell.iter(W + 'p')) for cell in row] for row in rows]
    return dict(id=ident, kind='table', rows=values, layout=_layout(rows),
                editable_cells=[[False] * len(row) for row in rows], editable=False)


def _block(node, index, number):
    ident = _id(index, node)
    if number in (1, 2) and node.tag not in (W+'tbl', W+'sectPr'):
        return narrative_block(node, ident, _plain(node))
    if node.tag == W + 'p':
        if number in (3, 6, 7) and managed_scope(node):
            return None
        value = _paragraph_text(node).replace('\u2028', '\n') if number in (4, 5) else _value(node)
        if not value.strip():
            return None
        editable = number in _TEXT_EDITABLE and _plain(node)
        if number in (4, 5) and node.xpath('.//w:ins | .//w:del | .//w:vanish | .//w:pPrChange | .//w:rPrChange', namespaces=NS):
            editable = False
        return dict(id=ident, kind='paragraph', text=value, editable=editable)
    if node.tag == W + 'tbl':
        if number == 2 and node.xpath('.//w:tr[not(parent::w:tbl)] | .//w:tc[not(parent::w:tr)]'
                                      ' | .//w:trPr/w:del | .//w:trPr/w:moveFrom | .//w:tcPr/w:cellDel', namespaces=NS):
            return _protected_conclusion_table(node, ident)
        if number in (3, 6) and is_photo_table(node):
            return None
        if number in (4, 5):
            rows = visible_rows(node)
            if not rows:
                return None
            reasons = [[cell_protection(cell) for cell in row] for row in rows]
            flags = [[reason is None for reason in row] for row in reasons]
            block = dict(id=ident, kind='table', rows=[[cell_text(c) for c in row] for row in rows],
                         layout=_layout(rows), editable_cells=flags, editable=any(any(row) for row in flags))
            if any(any(row) for row in reasons):
                block['protection'] = reasons
            return block
        rows = _cells(current_equipment_table_xml(node) if number == 7 else node)
        flags = [[number in _TEXT_EDITABLE and all(x.tag in {W+'tcPr', W+'p'} for x in c)
                  and len(c.findall('w:p', NS)) == 1 and _plain(c.find('w:p', NS))
                  and not c.xpath('./w:tcPr/w:vMerge[not(@w:val) or @w:val="continue"]', namespaces=NS)
                  for c in row] for row in rows]
        block = dict(id=ident, kind='table', rows=[[_value(c) for c in row] for row in rows],
                     layout=_layout(rows), editable_cells=flags, editable=any(any(row) for row in flags))
        if number == 3:
            inspect_grid(node, block)
        return block
    return None


def ordinary_appendix(chapter):
    # Unnumbered top-level headings can also be instruments' managed appendices.
    title = chapter['title']
    return (chapter['number'] is None and re.match(r'^appendix\b', title, re.I)
            and not re.search(r'\b(?:LLCR|measurement|temperature rise|resistance)\b', title, re.I))


def _directory(body):
    chapters = []
    empty_targets = {}
    for index, node in enumerate(body):
        heading = _heading(node)
        if heading and chapters and heading[0] is not None and chapters[-1]['number'] == heading[0] and not NUMBERED.match(heading[1]):
            heading = None
        if heading:
            number, title = heading
            chapters.append(dict(id=_id(index, node), number=number, title=title, blocks=[]))
        elif chapters:
            chapter = chapters[-1]
            number = chapter['number']
            if (ordinary_appendix(chapter) and not managed_scope(node) and not is_photo_table(node)
                    and not node.xpath('.//w:ins | .//w:del | .//w:vanish | .//w:fldSimple | .//w:instrText'
                                       ' | .//w:drawing | .//w:sdt | .//w:object', namespaces=NS)):
                number = 'appendix'
            block = _block(node, index, number)
            if block:
                chapters[-1]['blocks'].append(block)
            elif node.tag == W+'p' and _plain(node):
                empty_targets.setdefault(chapters[-1]['id'], _id(index, node))
    for chapter in chapters:
        if chapter['number'] in (1, 2):
            chapter['blocks'] = final_blocks(chapter['blocks'])
        if not chapter['blocks'] and chapter['number'] in EDITABLE:
            target = empty_targets.get(chapter['id'], 'after-' + chapter['id'])
            chapter['blocks'].append(dict(id=target, kind='paragraph', text='', editable=True))
    return chapters


def _readable_insertion(tc):
    # An inserted run may be copied as visible text without editing the
    # original author's revision. All other cell safety checks still apply.
    if tc.find('.//w:ins', NS) is None:
        return False
    cell = deepcopy(tc)
    for old in cell.xpath('.//w:del|.//w:tcPrChange|.//w:pPrChange|.//w:rPrChange', namespaces=NS):
        old.getparent().remove(old)
    for insertion in cell.findall('.//w:ins', NS):
        for child in list(insertion):
            insertion.addprevious(child)
        insertion.getparent().remove(insertion)
    return editable_cell(cell)


def _method_sources(body, chapters):
    from .table_objects import linked_markers

    for chapter in chapters:
        if chapter['number'] != 5:
            continue
        for block in chapter['blocks']:
            if block['kind'] != 'table':
                continue
            table = body[int(block['id'].split('-')[0])]
            marks = linked_markers(table)
            block['reusable_cells'] = [
                [(i, j) not in marks and (block['editable_cells'][i][j] or _readable_insertion(cell))
                 for j, cell in enumerate(row)]
                for i, row in enumerate(visible_rows(table))
            ]


def _root(archive):
    return _parse_body(archive.read(PART))


def _parse_body(xml):
    return etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False, no_network=True))


def _replace(p, value, *, in_cell=False):
    old = _value(p)
    if old == value:
        return
    nodes = _tokens(p)
    if not nodes:
        parent = p.getparent()
        run = (empty_cell_run(p) if in_cell or (parent is not None and parent.tag == W+'tc')
               else etree.SubElement(p, W+'r'))
        nodes = [etree.SubElement(run, W+'t')]
    # Keep all unchanged text in the original styled runs. Insertions inherit the
    # nearest run's format; no runs, bookmarks, numbering or styles are recreated.
    fragments = run_fragments([_token_value(node) for node in nodes], value)
    for node, fragment in zip(nodes, fragments):
        if fragment == _token_value(node):
            continue
        run = node.getparent()
        index = run.index(node)
        run.remove(node)
        for item in re.split(r'([\t\n])', fragment):
            if not item:
                continue
            tag = 'tab' if item == '\t' else 'br' if item == '\n' else 't'
            token = etree.Element(W+tag)
            if tag == 't':
                token.text = item
                token.set(SPACE, 'preserve')
            run.insert(index, token)
            index += 1


def _new_table(values, layout):
    tbl = etree.Element(W+'tbl')
    props = etree.SubElement(tbl, W+'tblPr')
    etree.SubElement(props, W+'tblStyle').set(W+'val', 'TableGrid')
    grid = etree.SubElement(tbl, W+'tblGrid')
    for _ in range(max(sum(cell['span'] for cell in row) for row in layout)):
        etree.SubElement(grid, W+'gridCol')
    for values_row, layout_row in zip(values, layout):
        row = etree.SubElement(tbl, W+'tr')
        for value, spec in zip(values_row, layout_row):
            cell = etree.SubElement(row, W+'tc')
            props = etree.SubElement(cell, W+'tcPr')
            if spec['span'] > 1:
                etree.SubElement(props, W+'gridSpan').set(W+'val', str(spec['span']))
            if spec.get('merge'):
                etree.SubElement(props, W+'vMerge').set(W+'val', spec['merge'])
            p = etree.SubElement(cell, W+'p')
            _replace(p, value)
    return tbl


def _block_remap(body, originals, written):
    # Track identity in this XML tree. Equal text in another location isn't an anchor.
    positions = {node: i for i, node in enumerate(body)}
    remap = {}
    for ident, node in originals.items():
        if ident in written:
            remap[ident] = [_id(positions[p], p) for p in written[ident]]
        elif node not in positions:
            remap[ident] = []
        else:
            prefix = 'after-' if ident.startswith('after-') else ''
            current = prefix + _id(positions[node], node)
            if current != ident:
                remap[ident] = [current]
    return remap


_body_directory = LastWordProjection()
_report_outline = LastWordProjection()


def _annotate_tables(archive, root, chapters, table_objects, method_sources=False):
    if any(c['number'] in (3, 6) for c in chapters):
        SamplePhotos(archive, root, chapters)
    from .report_notes import inspect_notes
    inspect_notes(root, chapters)
    if method_sources:
        _method_sources(root.find('w:body', NS), chapters)
    if table_objects:
        from .table_objects import inspect_objects
        inspect_objects(archive, root, chapters)


class WordChapters:
    def __init__(self, protected=None):
        self.protected = protected or ProtectedWordPackageGateway()

    def report_outline(self, source, data):
        """Only project verified package bytes. Recompute all business annotations afterwards."""
        from .word_headers import WordHeaders

        stream = BytesIO(data)
        if not is_zipfile(stream):
            # The protected reader owns decryption. Never retain its projection here.
            numbers = []
            return self.inspect(source, header_reader=WordHeaders(numbers=numbers), table_objects=True), numbers
        with ZipFile(stream) as archive:
            def project():
                numbers = []
                root = _root(archive)
                chapters = _directory(root.find('w:body', NS))
                _annotate_tables(archive, root, chapters, True)
                chapters.insert(0, WordHeaders(numbers=numbers).inspect_archive(archive, document=root))
                return chapters, numbers

            # All package parts matter here, including headers, images and relationships.
            if sum(part.file_size for part in archive.infolist()) > 8 * 1024 * 1024:
                return project()
            return _report_outline.read(data, project)

    def inspect(self, source, *, header_reader=None, table_objects=False, method_sources=False):
        with self.protected.readable_copy(source) as readable, ZipFile(readable) as archive:
            xml = archive.read(PART)
            root = _parse_body(xml)

            def project():
                return _directory(root.find('w:body', NS))

            # A decrypted temporary copy must never populate the shared projection.
            chapters = _body_directory.read(xml, project) if readable == source else project()
            _annotate_tables(archive, root, chapters, table_objects, method_sources)
            if header_reader is not None:
                chapters.insert(0, header_reader.inspect_archive(archive))
            return chapters

    def apply(self, source, target, chapter_id, edits, *, sample_photos=None, photo_result=None):
        protection = self.protected.stage_editable_copy(source, target)
        with ZipFile(target) as archive:
            root = _root(archive)
            body = root.find('w:body', NS)
            chapters = _directory(body)
            photos = SamplePhotos(archive, root, chapters) if sample_photos else None
            chapter = next((c for c in chapters if c['id'] == chapter_id), None)
            result_photos = isinstance(sample_photos, dict) and 'group_label' in sample_photos
            if result_photos:
                if not chapter or chapter['number'] != 6 or edits:
                    raise ValueError('Only Group photos can be saved in Chapter 6 through this editor.')
            elif (not chapter or (chapter['number'] not in EDITABLE and not ordinary_appendix(chapter))
                  or (photos and chapter['number'] != 3)):
                raise ValueError('Select an editable chapter from the current Word copy.')
            if chapter['number'] in (4, 5):
                from .table_objects import inspect_objects, write_objects
                if any(e.get('notes') is not None or e.get('figures') is not None for e in edits):
                    raise ValueError('Use the table editor to save linked notes and method illustrations.')
                inspect_objects(archive, root, chapters, previews=False)
            structured = any(e.get('paragraphs') is not None for e in edits)
            if structured and chapter['number'] not in (1, 2):
                raise ValueError('Only Purpose and Conclusions support paragraph boundaries.')
            structured |= chapter['number'] in (1, 2) and any(
                e['id'].startswith('after-') and e.get('text') for e in edits)
            track_structure = structured or any(e.get('rows') or e.get('table_after') for e in edits)
            track = photos is None and photo_result is not None and track_structure
            paragraphs = root.xpath('//w:p', namespaces=NS) if track else []
            if (track and structured) or (photos is not None and photo_result is not None):
                originals = {ident: body[int(ident.removeprefix('after-').split('-')[0])]
                             for c in chapters for b in [c, *c['blocks']]
                             for ident in b.get('source_ids', [b['id']])}
            blocks = {b['id']: (b, body[int(b['id'].removeprefix('after-').split('-')[0])]) for b in chapter['blocks']}
            seen = set()
            written, changed = apply_narrative(blocks, edits, _replace, _heading) if structured else ({}, False)
            for edit in edits:
                ident = edit['id']
                if ident not in blocks or ident in seen:
                    raise ValueError('The selected Word block changed or was selected twice.')
                seen.add(ident)
                block, node = blocks[ident]
                if not block['editable']:
                    raise ValueError('This block contains protected Word formatting or fields.')
                if ident in written:
                    if edit.get('table_after') is not None:
                        if chapter['number'] != 2 or not written[ident]:
                            raise ValueError('Choose a conclusion paragraph for the new summary table.')
                        written[ident][-1].addnext(_new_table(edit['table_after'], edit['layout']))
                        changed = True
                    continue
                if edit.get('sample_grid') is not None or (block.get('sample_grid') and edit.get('rows') is not None):
                    if chapter['number'] != 3 or not block.get('sample_grid') or edit.get('text') is not None or edit.get('table_after') is not None:
                        raise ValueError('Select the current sample table to change its structure.')
                    changed |= write_grid(node, block, edit)
                    continue
                if ident.startswith('after-'):
                    if not edit.get('text') and not edit.get('table_after'):
                        continue
                    paragraph = etree.Element(W+'p')
                    node.addnext(paragraph)
                    node = paragraph
                    changed = True
                if 'table_after' in edit and edit['table_after'] is not None:
                    if chapter['number'] != 2 or block['kind'] != 'paragraph':
                        raise ValueError('Choose a conclusion paragraph for the new summary table.')
                    node.addnext(_new_table(edit['table_after'], edit['layout']))
                    changed = True
                if edit.get('text') is not None:
                    if block['kind'] != 'paragraph':
                        raise ValueError('The selected block is not a paragraph.')
                    if chapter['number'] in (4, 5):
                        value = edit['text'].replace('\n', '\u2028')
                        if _paragraph_text(node) != value:
                            _write_paragraph(node, value)
                            changed = True
                    else:
                        changed |= _value(node) != edit['text']
                        _replace(node, edit['text'])
                if edit.get('rows') is not None:
                    if chapter['number'] in (4, 5) and block['kind'] == 'table':
                        changed |= write_rows(node, edit['rows'])
                        continue
                    rows, new = _cells(node), edit['rows']
                    if block['kind'] != 'table' or len(rows) != len(new) or any(len(a) != len(b) for a,b in zip(rows,new)):
                        raise ValueError('Use the existing table dimensions to preserve its layout.')
                    for cells, values, flags in zip(rows, new, block['editable_cells']):
                        for cell, value, editable in zip(cells, values, flags):
                            if _value(cell) == value:
                                continue
                            if not editable:
                                raise ValueError('This Word cell contains fields, images or protected formatting.')
                            p = cell.find('w:p', NS)
                            changed |= _value(p) != value
                            _replace(p, value)
            parts = {}
            if chapter['number'] in (4, 5):
                nodes = {ident: node for ident, (_, node) in blocks.items()}
                changed |= write_objects(archive, root, chapter, edits, nodes, parts, set())
            if paragraphs:
                positions = {p: i for i, p in enumerate(root.xpath('//w:p', namespaces=NS))}
                photo_result['paragraph_remap'] = {
                    str(i): positions.get(p) for i, p in enumerate(paragraphs) if positions.get(p) != i
                }
                if structured:
                    photo_result['block_remap'] = _block_remap(body, originals, written)
            if changed and not structured and photos is None and photo_result is not None:
                # A text edit changes the content-derived block ID even when
                # the paragraph stays put. Bind later input to the same node.
                edited = {key: blocks[key][1] for key in seen if blocks[key][0]['kind'] == 'paragraph'}
                if edited:
                    photo_result['block_remap'] = _block_remap(body, edited, {})
            if photos is not None:
                result = photos.write(chapter_id, sample_photos, seen)
                if photo_result is not None:
                    result['block_remap'] = _block_remap(body, originals, written)
                parts.update(photos.parts)
                changed = True
            if changed:
                payload = BytesIO()
                with ZipFile(payload, 'w') as out:
                    out.comment = archive.comment
                    parts[PART] = etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
                    for info in archive.infolist():
                        if photos is not None and info.filename in photos.removed:
                            continue
                        data = parts.pop(info.filename) if info.filename in parts else archive.read(info)
                        out.writestr(info, data)
                    for name, data in parts.items():
                        out.writestr(name, data)
        if changed:
            target.write_bytes(payload.getvalue())
        self.protected.restore_password_protection(target, protection)
        if photos is not None and photo_result is not None:
            photo_result.update(result)
        return changed
