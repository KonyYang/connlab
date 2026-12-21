"""Customer copy review of table notes that use the internal disclosure prefix."""
from hashlib import sha256
import re
from zipfile import ZipFile

from lxml import etree

from backend.infrastructure.office.customer_report_document_gateway import _internal_reference
from .chapters import NS, PART, W, _heading, _root
from .managed_notes import editable_note, managed_scope, note_text
from .table_cells import _write_paragraph, visible_rows
from .table_objects import _PREFIX, linked_markers

PREFIX = 'table-note-'
_DISCLOSURE = re.compile(r'^\s*([*#])\s*[.:]\s*(.*)$')


def _review_text(node, number, markers):
    """Distinguish a literal symbol from a legacy disclosure prefix on any line."""
    value = note_text(node)
    managed = managed_scope(node)
    # A linked note normally starts with "* text", not the legacy "*.".
    # Use the table's actual linkage for eligibility, not disclosure syntax.
    prefix = _PREFIX.match(value)
    if not managed and (not prefix or prefix['mark'] not in markers):
        return None
    lines = value.split('\n')
    # Manual breaks stay inside a single Word paragraph. A real internal
    # reference after the first line cannot be waived by a prefix decision.
    if _internal_reference(lines):
        raise ValueError(f'Chapter {number} has a note with internal references. Review it in Word.')
    # Word's paragraph-level filter cannot see a disclosure after w:br.
    # Require one decision bound to all final lines, including unmarked ones.
    proposed = []
    for line in lines:
        if match := _DISCLOSURE.match(line):
            line = match[1] + ' ' + match[2]
            if not match[2].strip() or _DISCLOSURE.match(line):
                raise ValueError(f'Review the ambiguous Chapter {number} note in Word before conversion.')
        proposed.append(line)
    if proposed == lines:
        return None
    if managed and not editable_note(node):
        raise ValueError(f'Review the structured Chapter {number} note in Word before conversion.')
    return '\n'.join(proposed)


def _linked(root):
    # Leave unrelated historical disclosures to the normal converter filter.
    number, markers, table = None, set(), 0
    for node in root.find('w:body', NS):
        if heading := _heading(node):
            number, markers = heading[0], set()
        elif number in (4, 5) and node.tag == W+'tbl' and visible_rows(node):
            table += 1
            markers = set(linked_markers(node).values())
        elif node.tag == W+'p' and (markers or managed_scope(node)):
            text = _review_text(node, number, markers)
            if text is None:
                continue
            if node.xpath('.//w:drawing|.//w:pict|.//w:object|.//w:fldChar|.//w:fldSimple|.//w:hyperlink'
                          '|.//w:sectPr|.//w:sdt|.//w:vanish|.//w:footnoteReference|.//w:commentReference',
                          namespaces=NS):
                raise ValueError(f'Review the structured Chapter {number} note in Word before conversion.')
            bookmark = node.find(W+'bookmarkStart') if managed_scope(node) else None
            slot = bookmark.get(W+'name') if bookmark is not None else table
            ident = sha256(f'{number}:{slot}:{text}'.encode()).hexdigest()
            yield dict(id=PREFIX + ident, chapter=number, text=text), node


def inspect_linked_notes(source, protected):
    with protected.readable_copy(source) as readable, ZipFile(readable) as package:
        return [field for field, _ in _linked(_root(package))]


def reviewed_table_notes(source, target, choices):
    with ZipFile(source) as package:
        root = _root(package)
        notes = list(_linked(root))
        if {field['id']: 'include' for field, _ in notes} != choices:
            raise ValueError('Check the linked table notes for this customer copy before converting.')
        if not notes:
            return source
        # Use only the approved final text, with the same "* text" form as new notes.
        # Never transfer deleted revisions, their authors or annotations to the customer.
        for field, node in notes:
            paragraph = etree.Element(W+'p')
            props = node.find(W+'pPr')
            if props is not None:
                style = etree.SubElement(paragraph, W+'pPr')
                for child in list(props):
                    if child.tag in {W+'pStyle', W+'jc', W+'spacing', W+'ind', W+'keepLines'}:
                        style.append(child)
            _write_paragraph(paragraph, field['text'].replace('\n', '\u2028'))
            node.getparent().replace(node, paragraph)
        with ZipFile(target, 'x') as result:
            result.comment = package.comment
            for item in package.infolist():
                result.writestr(item, etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
                                if item.filename == PART else package.read(item))
        return target
