"""Native Word paragraphs for user-authored notes, independent of their spelling."""
from copy import deepcopy
import re

from lxml import etree

from .cell_typography import format_cell_text
from .table_cells import NS, W, _paragraph_text, _write_paragraph

_SCOPE = r'Free|Group|Table|Chapter|G[a-fA-F0-9]{16}|Literal'
_NAME = re.compile(r'CLNote_(' + _SCOPE + r')_[0-9]{1,10}')
_MARKS = etree.XPath('.//w:bookmarkStart | .//w:bookmarkEnd', namespaces=NS)
_UNSAFE = etree.XPath(
    './*[not(self::w:pPr or self::w:r or self::w:proofErr or self::w:bookmarkStart or self::w:bookmarkEnd)]'
    '| ./w:r/*[not(self::w:rPr or self::w:t or self::w:tab or self::w:br or self::w:cr'
    ' or self::w:lastRenderedPageBreak)] | .//w:br[@w:type and @w:type!="textWrapping"]'
    '| .//w:ins | .//w:del | .//w:rPrChange | .//w:pPrChange | .//w:vanish | .//w:webHidden'
    '| .//w:numPr | .//w:pageBreakBefore | .//w:sectPr | .//w:framePr | .//w:outlineLvl',
    namespaces=NS,
)


def managed_scope(paragraph):
    """Only recognize a local matched pair. Word can renumber IDs when saving."""
    if paragraph is None or paragraph.tag != W+'p':
        return None
    start = paragraph.find(W+'bookmarkStart')
    if start is None or not (match := _NAME.fullmatch(start.get(W+'name', ''))):
        return None
    end = paragraph.find(W+'bookmarkEnd')
    if (end is None or not start.get(W+'id', '').isdecimal() or start.get(W+'id') != end.get(W+'id')
            or paragraph.index(start) >= paragraph.index(end)):
        return None
    return match[1]


def editable_note(paragraph):
    if paragraph.tag != W+'p' or _UNSAFE(paragraph):
        return False
    marks = _MARKS(paragraph)
    return not marks or (len(marks) == 2 and managed_scope(paragraph) is not None)


def note_text(paragraph):
    return note_lines(_paragraph_text(paragraph))


def note_lines(text):
    # Older table drafts used the Word soft-break character in their textareas.
    return text.replace('\r\n', '\n').replace('\r', '\n').replace('\u2028', '\n')


def _bookmark(paragraph, scope):
    # A deterministic name keeps the preview and save identical. Do not reuse a
    # name even if Word reassigned the ID or a previous bookmark is incomplete.
    marks = _MARKS(paragraph.getroottree().getroot())
    ids = {node.get(W+'id', '').lstrip('0') for node in marks}
    names = {node.get(W+'name', '').casefold() for node in marks}
    number = 1
    while str(number) in ids or f'clnote_{scope}_{number}'.casefold() in names:
        number += 1
    start = etree.Element(W+'bookmarkStart', {W+'id': str(number), W+'name': f'CLNote_{scope}_{number}'})
    paragraph.insert(1 if paragraph.find(W+'pPr') is not None else 0, start)
    etree.SubElement(paragraph, W+'bookmarkEnd').set(W+'id', str(number))


def _copy_style(paragraph, example):
    if not editable_note(example):
        return
    for source, tag, allowed in (
        ('w:pPr', 'pPr', ('pStyle', 'spacing', 'ind', 'jc')),
        ('w:r/w:rPr', 'rPr', ('rFonts', 'sz', 'szCs')),
    ):
        props = example.find(source, NS)
        if props is None:
            continue
        safe = [prop for prop in props if prop.tag in {W+k for k in allowed}]
        if safe:
            owner = paragraph if tag == 'pPr' else etree.SubElement(paragraph, W+'r')
            etree.SubElement(owner, W+tag).extend(deepcopy(safe))


def write_managed_note(paragraph, text, scope='Free', *, example=None):
    """Call on an attached empty paragraph or update an editable note in place."""
    text = note_lines(text)
    if not re.fullmatch(_SCOPE, scope) or not text.strip() or len(text) > 20000:
        raise ValueError('Enter the note text or remove the note.')
    current = managed_scope(paragraph)
    if not editable_note(paragraph) or current not in (None, scope):
        raise ValueError('Keep this protected note intact in Word.')
    new = not len(paragraph)
    if example is not None and new:
        _copy_style(paragraph, example)
    # One paragraph per note. Manual line breaks cannot turn into extra notes
    # or a second chapter when Word is read again.
    _write_paragraph(paragraph, text.replace('\n', '\u2028'))
    if new:
        format_cell_text(paragraph, fallback=True)
    if note_text(paragraph) != text:
        raise ValueError('Check the Word formatting of this note before saving.')
    if current is None:
        _bookmark(paragraph, scope)


def mark_literal_cell(paragraph):
    """Disambiguate a typed suffix only if an actual footnote uses the same symbol."""
    if not editable_note(paragraph) or _MARKS(paragraph):
        raise ValueError('Review the protected Word cell before changing its note marker.')
    _bookmark(paragraph, 'Literal')


def clear_literal_cell(paragraph):
    if managed_scope(paragraph) == 'Literal' and editable_note(paragraph):
        for item in _MARKS(paragraph):
            paragraph.remove(item)
