"""Retain one native package and one identity map throughout a two-chapter edit."""
from io import BytesIO
from zipfile import ZipFile

from lxml import etree

from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway
from .chapters import NS, PART, _block_remap, _directory, _heading, _root
from .table_cells import _paragraph_text, _write_paragraph, write_rows
from .table_objects import inspect_objects, write_objects


def _pack(archive, root, parts, removed):
    payload = BytesIO()
    parts[PART] = etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
    with ZipFile(payload, 'w') as out:
        out.comment = archive.comment
        for info in archive.infolist():
            if info.filename not in removed:
                out.writestr(info, parts.pop(info.filename) if info.filename in parts else archive.read(info))
        for name, data in parts.items():
            out.writestr(name, data)
    return payload.getvalue()


def _apply_table(archive, root, chapter, edits, nodes, parts, removed, evidence):
    tables = {b['id']: b for b in chapter['blocks'] if b['kind'] == 'table'}
    prose = {b['id']: b for b in chapter['blocks'] if b['kind'] == 'paragraph' and b['editable']}
    for table in tables.values():
        for child in table.get('notes', []) + table.get('figures', []):
            prose.pop(child['id'], None)
    seen = set()
    changed = False
    for edit in edits:
        ident = edit['id']
        if 'text' in edit:
            if ident not in prose or ident in seen or set(edit) - {'id','text','keep'}:
                raise ValueError('Select a plain report paragraph or use the linked note.')
            seen.add(ident)
            if edit['text'] != prose[ident]['text']:
                expected = edit['text'].replace('\n', '\u2028')
                _write_paragraph(nodes[ident], expected)
                if _paragraph_text(nodes[ident]) != expected:
                    raise ValueError('Keep the original Word formatting and edit this paragraph in Word.')
                if _heading(nodes[ident]):
                    raise ValueError('Keep the chapter boundaries of the original report.')
                changed = True
            continue
        if ident not in tables or ident in seen:
            raise ValueError('Select each current Word table only once.')
        seen.add(ident)
        for key in ('notes', 'figures'):
            if key in edit and key not in tables[ident]:
                raise ValueError('This layout is protected. Review it in Word.')
        if 'rows' in edit:
            changed |= write_rows(nodes[ident], edit['rows'])
    photos = {}
    changed |= write_objects(archive, root, chapter, edits, nodes, parts, removed, photos)
    evidence.update(photos)
    return changed


def write_tables(source, target, changes, evidence):
    gateway = ProtectedWordPackageGateway()
    protection = gateway.stage_editable_copy(source, target)
    with ZipFile(target) as archive:
        root = _root(archive)
        body = root.find('w:body', NS)
        chapters = _directory(body)
        # Resolve both original anchors before inserting any notes or pictures.
        nodes = {ident: body[int(ident.removeprefix('after-').split('-')[0])]
                 for c in chapters for block in [c, *c['blocks']]
                 for ident in block.get('source_ids', [block['id']])}
        paragraphs = root.xpath('//w:p', namespaces=NS)
        inspect_objects(archive, root, chapters, previews=False)
        by_id = {c['id']: c for c in chapters if c['number'] in (4, 5)}
        if not changes.keys() <= by_id.keys():
            raise ValueError('The Word tables have changed. Reload the report.')
        parts, removed, changed = {}, set(), False
        # Resolve Method illustration numbers after all Description edits, including unchanged cell text.
        for chapter in sorted(by_id.values(), key=lambda c: c['number']):
            if chapter['id'] in changes:
                changed |= _apply_table(archive, root, chapter, changes[chapter['id']], nodes, parts, removed, evidence)
        if changed:
            positions = {p: i for i, p in enumerate(root.xpath('//w:p', namespaces=NS))}
            evidence['paragraph_remap'] = {
                str(i): positions.get(p) for i, p in enumerate(paragraphs) if positions.get(p) != i}
            evidence['block_remap'] = _block_remap(body, nodes, {})
            payload = _pack(archive, root, parts, removed)
    if changed:
        target.write_bytes(payload)
    gateway.restore_password_protection(target, protection)
    return changed
