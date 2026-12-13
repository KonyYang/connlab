"""Read and populate the plain paragraphs between the first two body headings."""
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

from docx.oxml import parse_xml
from docx.oxml.ns import qn
from lxml import etree
from lxml.etree import XMLSyntaxError

from backend.infrastructure.office.office_protected_document_gateway import (
    OfficeProtectedDocumentError, ProtectedWordPackageGateway,
)
from .report_authoring.narrative import (
    accepted_text as _accepted_text, apply_narrative, final_blocks, historical_paragraphs,
    narrative_block, narrative_edits,
)


class PurposeSectionsAbsent(ValueError):
    """Legacy results report with neither of the two chapter anchors."""


def _chapter_body(body):
    headings = []
    results_heading = False
    for paragraph in body.findall(qn("w:p")):
        styles = paragraph.xpath("w:pPr/w:pStyle/@w:val")
        if (styles and str(styles[0]).lower().startswith("toc")) or paragraph.xpath(".//w:instrText|.//w:fldSimple"):
            continue
        value = re.sub(r"\s+", "", _accepted_text(paragraph)).upper()
        if re.fullmatch(r'(?:6\.?|GROUP[\w-]{1,24})?TESTRESULTS', value):
            results_heading = True
        if value in {"1.PURPOSE", "PURPOSE"}:
            headings.append((1, paragraph))
        elif value in {"2.CONCLUSIONS", "2.CONCLUSION", "CONCLUSIONS", "CONCLUSION"}:
            headings.append((2, paragraph))
    if not headings and results_heading:
        # TOCs, revisions, fields and nested headings still count as hints.
        # Do not mistake a chapter that cannot safely be located for an absent one.
        visible = ''.join(node.text or node.get(qn('w:instr'), '') for node in body.iter(
            qn('w:t'), qn('w:delText'), qn('w:instrText'), qn('w:delInstrText'), qn('w:fldSimple')))
        compact = re.sub(r'\s+', '', visible).casefold()
        if 'purpose' not in compact and 'conclusion' not in compact:
            raise PurposeSectionsAbsent("This results-only report has no Purpose or Conclusions chapters.")
    if [number for number, _ in headings] != [1, 2]:
        raise ValueError("Could not locate a unique Purpose chapter followed by Conclusions.")
    start, end = headings[0][1], headings[1][1]
    nodes = []
    for node in start.itersiblings():
        if node is end:
            break
        if node.tag != qn("w:p"):
            raise ValueError("Purpose contains a table or structured block. Edit this section in Word.")
        nodes.append(node)
    return nodes, end


def read_historical_purpose(path: Path, *, allow_empty=False) -> str:
    try:
        with ProtectedWordPackageGateway().readable_copy(path) as readable, ZipFile(readable) as archive:
            # Only the main XML is needed. Reports with hundreds of photos should
            # not decode image payloads every time the generation preview is checked.
            main = archive.getinfo("word/document.xml")
            if main.file_size > 64 * 1024 * 1024:
                raise ValueError("The main Word document exceeds the expanded size limit.")
            root = parse_xml(archive.read(main))
            body = root.find(qn("w:body"))
            if body is None:
                raise ValueError("The Word document contains no report body.")
            paragraphs, _ = _chapter_body(body)
            blocks = final_blocks([narrative_block(p, str(i), True) for i, p in enumerate(paragraphs)])
            # Conflict comparison uses the operator's actual wording. Only the
            # historical wording picker may discard stray punctuation.
            values = [b['text'] for b in blocks] if allow_empty else historical_paragraphs(blocks)
            text = "\n".join(values).strip()
    except (BadZipFile, OfficeProtectedDocumentError, XMLSyntaxError, KeyError) as exc:
        raise ValueError("The historical Word document could not be read.") from exc
    if not text and not allow_empty:
        raise ValueError("This report's Purpose chapter contains no text.")
    return text


def write_purpose(document, text, set_text=None):
    """Allow structured paragraphs as well as legacy drafts with one line per paragraph.

    Older callers supply a destructive run-rebuilding callback. Keep its argument
    for compatibility, but use the chapter editor's minimal text diff in both paths.
    """
    from .report_authoring.chapters import _heading, _plain, _replace

    nodes, end = _chapter_body(document._element.body)
    # Only materialize the affected nodes. python-docx overrides XPath and run
    # setters, whereas the package writer operates directly on raw lxml elements.
    staged = etree.Element(qn('w:body'))
    originals = {}
    physical = []
    for i, node in enumerate(nodes):
        paragraph = etree.fromstring(etree.tostring(node))
        staged.append(paragraph)
        originals[str(i)] = node
        physical.append(narrative_block(paragraph, str(i), _plain(paragraph)))
    blocks = final_blocks(physical)
    if any(not b['editable'] and not b.get('layout_spacer') for b in blocks):
        raise ValueError("Purpose contains embedded content. Edit this section in Word.")
    if isinstance(text, str) and text == '\n'.join(b['text'] for b in blocks):
        return
    if not blocks:
        etree.SubElement(staged, qn('w:p'))
        blocks = [dict(id='0', kind='paragraph', editable=True, text='')]
    values = [line.replace('\u2028', '\n') for line in text.split('\n')] if isinstance(text, str) else text
    edits = narrative_edits(blocks, values)
    targets = {b['id']: (b, staged[int(b['id'])]) for b in blocks}
    written, _ = apply_narrative(targets, edits, _replace, _heading)
    for ident, replacements in written.items():
        anchor = originals.get(ident, end)
        for paragraph in replacements:
            anchor.addprevious(parse_xml(etree.tostring(paragraph)))
        if anchor is not end:
            anchor.getparent().remove(anchor)
