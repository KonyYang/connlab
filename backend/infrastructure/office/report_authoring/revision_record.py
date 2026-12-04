"""Read revision evidence without modifying the project Word package."""
from io import BytesIO
import re
from zipfile import BadZipFile, ZipFile

from lxml import etree

from backend.infrastructure.files.report_authoring_assets import readable_word_bytes
from backend.infrastructure.office.test_report_document_gateway import _REVISION_HEADERS
from .chapters import NS, PART, W, _heading, _plain, _value


_HEADERS = tuple(label.casefold() for label in _REVISION_HEADERS)
_LEVEL = re.compile(r'(?:REV\.?\s*)?([A-Z])', re.ASCII | re.I)
_EMPTY = {'', '-', '—', 'tbd', '[to be confirmed]', '[to be assigned]'}


def _body(content):
    if not 0 < len(content) <= 50 * 1024 * 1024:
        raise ValueError('Choose a non-empty Word report up to 50 MB.')
    try:
        with readable_word_bytes(content) as readable, ZipFile(BytesIO(readable)) as archive:
            items = archive.infolist()
            if (len(items) > 5000 or sum(item.file_size for item in items) > 200 * 1024 * 1024
                    or len(set(archive.namelist())) != len(items)):
                raise ValueError('The Word package is too large or contains duplicate parts.')
            root = etree.fromstring(archive.read(PART), etree.XMLParser(resolve_entities=False, no_network=True))
    except (BadZipFile, KeyError, etree.XMLSyntaxError) as exc:
        raise ValueError('Cannot read the Word revision record.') from exc
    body = root.find(W + 'body')
    if root.getroottree().docinfo.doctype or root.tag != W + 'document' or body is None:
        raise ValueError('The Word document body is invalid.')
    return body


def _label(cell):
    paragraphs = cell.findall(W + 'p')
    hidden = cell.xpath('.//w:vanish|.//w:webHidden|.//w:specVanish', namespaces=NS)
    if (any(child.tag not in (W + 'tcPr', W + 'p') for child in cell)
            or not all(_plain(p) for p in paragraphs)
            or any(flag.get(W + 'val') not in ('0', 'false', 'off') for flag in hidden)
            or cell.xpath('.//w:ins|.//w:del', namespaces=NS)):
        return None
    return ' '.join(' '.join(_value(p) for p in paragraphs).casefold().split())


def _revision_table(body):
    chapters = 0
    active = False
    candidates = []
    for node in body:
        if node.tag == W + 'p' and _value(node).strip(' *\r\n\t').casefold() == 'end of report':
            break
        heading = _heading(node)
        if heading:
            number, title = heading
            chapters += number == 8
            active = number == 8 and bool(re.fullmatch(r'(?:8[.)]?\s*)?revision\s+record', title, re.I))
        elif active and node.tag == W + 'tbl':
            first = node.find(W + 'tr')
            if first is not None and tuple(map(_label, first.findall(W + 'tc'))) == _HEADERS:
                candidates.append(node)
    return candidates[0] if chapters == len(candidates) == 1 else None


def read_revision_record(content: bytes) -> tuple[str, ...]:
    """Return levels in document order, or no evidence for absent or ambiguous records."""
    table = _revision_table(_body(content))
    if table is None or table.xpath('.//w:gridSpan|.//w:vMerge|.//w:hMerge|./w:sdt|'
                                    './w:tr/w:trPr/w:del|./w:tr/w:trPr/w:ins', namespaces=NS):
        return ()
    levels = []
    for row in table.findall(W + 'tr')[1:]:
        cells = row.findall(W + 'tc')
        if len(cells) != len(_HEADERS):
            return ()
        value = _label(cells[0])
        if value in _EMPTY and all(_label(cell) in _EMPTY for cell in cells[1:]):
            continue
        match = _LEVEL.fullmatch(value or '')
        if not match or match[1].upper() in levels:
            return ()
        levels.append(match[1].upper())
    return tuple(levels)
