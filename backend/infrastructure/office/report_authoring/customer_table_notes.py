"""Customer copy review of table notes that use the internal disclosure prefix."""
from hashlib import sha256
import re
from zipfile import ZipFile

from lxml import etree

from backend.infrastructure.office.customer_report_document_gateway import _INTERNAL_DISCLOSURE_PATTERNS
from .chapters import NS, PART, W, _heading, _root
from .table_cells import _paragraph_text
from .table_objects import linked_markers

PREFIX = 'table-note-'
_DISCLOSURE = re.compile(r'^\s*([*#])\s*[.:]\s*(.+)$', re.S)


def _linked(root):
    # Only a matching marker on the immediately preceding table qualifies.
    # Standalone disclosures and references to internal-only data stay in the normal filter.
    number, markers, table = None, set(), 0
    for node in root.find('w:body', NS):
        if heading := _heading(node):
            number, markers = heading[0], set()
        elif number in (4, 5) and node.tag == W+'tbl':
            table += 1
            markers = set(linked_markers(node).values())
        elif markers and node.tag == W+'p':
            match = _DISCLOSURE.match(_paragraph_text(node).strip())
            if not match or match[1] not in markers:
                continue
            text = match[1] + ' ' + match[2]
            if any(rule.search(' '.join(text.split())) for rule in _INTERNAL_DISCLOSURE_PATTERNS):
                raise ValueError(f'Chapter {number} has a linked note with internal references. Review it in Word.')
            if node.xpath('.//w:drawing|.//w:pict|.//w:object|.//w:fldChar|.//w:fldSimple|.//w:hyperlink'
                          '|.//w:sectPr|.//w:sdt|.//w:vanish|.//w:footnoteReference|.//w:commentReference',
                          namespaces=NS):
                raise ValueError(f'Review the structured Chapter {number} note in Word before conversion.')
            ident = sha256(f'{number}:{table}:{text}'.encode()).hexdigest()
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
            run = etree.SubElement(paragraph, W+'r')
            etree.SubElement(run, W+'t').text = field['text']
            node.getparent().replace(node, paragraph)
        with ZipFile(target, 'x') as result:
            result.comment = package.comment
            for item in package.infolist():
                result.writestr(item, etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
                                if item.filename == PART else package.read(item))
        return target
