"""Read and populate the plain paragraphs between the first two body headings."""
from copy import deepcopy
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

from docx.oxml import parse_xml
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from lxml.etree import XMLSyntaxError

from backend.infrastructure.office.office_protected_document_gateway import (
    OfficeProtectedDocumentError, ProtectedWordPackageGateway,
)


def _accepted_text(paragraph):
    # Some historical reports still contain tracked changes. Read insertions and
    # hyperlink labels, skip deletions, and leave the evidence file untouched.
    nodes = paragraph.xpath(
        ".//*[self::w:t or self::w:br or self::w:tab]"
        "[not(ancestor::w:del or ancestor::w:moveFrom or ancestor::w:drawing or ancestor::w:pict)]"
    )
    parts = {qn("w:br"): "\n", qn("w:tab"): "\t"}
    return "".join(parts.get(node.tag, node.text or "") for node in nodes)


def _chapter_body(body):
    headings = []
    for paragraph in body.findall(qn("w:p")):
        styles = paragraph.xpath("w:pPr/w:pStyle/@w:val")
        if (styles and str(styles[0]).lower().startswith("toc")) or paragraph.xpath(".//w:instrText|.//w:fldSimple"):
            continue
        value = re.sub(r"\s+", "", _accepted_text(paragraph)).upper()
        if value in {"1.PURPOSE", "PURPOSE"}:
            headings.append((1, paragraph))
        elif value in {"2.CONCLUSIONS", "2.CONCLUSION", "CONCLUSIONS", "CONCLUSION"}:
            headings.append((2, paragraph))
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
            text = "\n".join(_accepted_text(paragraph) for paragraph in paragraphs).strip()
    except (BadZipFile, OfficeProtectedDocumentError, XMLSyntaxError, KeyError) as exc:
        raise ValueError("The historical Word document could not be read.") from exc
    if not text and not allow_empty:
        raise ValueError("This report's Purpose chapter contains no text.")
    return text


def write_purpose(document, text, set_text):
    nodes, end = _chapter_body(document._element.body)
    structural = (".//w:drawing|.//w:pict|.//w:fldChar|.//w:fldSimple|.//w:sectPr"
                  "|.//w:object|.//w:ins|.//w:del|.//w:hyperlink")
    if any(node.xpath(structural) for node in nodes):
        raise ValueError("Purpose contains embedded content. Edit this section in Word.")
    paragraphs = [Paragraph(node, document._body) for node in nodes]
    anchor = Paragraph(end, document._body)
    # Keep blank spacing and pagination between Chapters 1 and 2.
    while paragraphs and not paragraphs[-1].text.strip():
        anchor = paragraphs.pop()
    lines = text.split("\n")
    while len(paragraphs) < len(lines):
        if paragraphs:
            node = deepcopy(paragraphs[-1]._p)
            anchor._p.addprevious(node)
            paragraphs.append(Paragraph(node, anchor._parent))
        else:
            paragraphs.append(anchor.insert_paragraph_before())
    for paragraph, line in zip(paragraphs, lines):
        set_text(paragraph, line)
    for paragraph in paragraphs[len(lines):]:
        paragraph._p.getparent().remove(paragraph._p)
