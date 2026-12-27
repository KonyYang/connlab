"""Read one verified application form for a non-authoritative transfer-time hint."""
from hashlib import sha256
from io import BytesIO
import re
from unicodedata import normalize
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError

from lxml import etree


_W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
_LIMIT = 8 * 1024 * 1024
_TRANSFER = re.compile(
    r'(?:转移时间|transfer time)\s*:?\s*'
    r'(≤|<|<=|不超过|at most)\s*(\d{1,4}(?:\.\d+)?)\s*(?:s(?:ec(?:onds?)?)?|秒)[.。;]?', re.I)


def _limit(match):
    return ('<' if match[1] == '<' else '≤') + match[2] + ' s'


def transfer_limits(text):
    """Structured application text may join table paragraphs. These are review hints only."""
    return tuple(dict.fromkeys(_limit(m) for m in _TRANSFER.finditer(normalize('NFKC', text))))


def _constraint(data):
    # A single plain statement, including one split over runs inside a form
    # control. Never infer a limit from dwell time, instructions or tracked edits.
    with ZipFile(BytesIO(data)) as package:
        name = 'word/document.xml'
        if package.namelist().count(name) != 1 or package.getinfo(name).file_size > _LIMIT:
            return ''
        root = etree.fromstring(package.read(name), etree.XMLParser(resolve_entities=False, no_network=True))
    if root.getroottree().docinfo.doctype:
        return ''
    times = set()
    for paragraph in root.iter(_W + 'p'):
        if any(node.tag in {_W + 'del', _W + 'ins', _W + 'sym'} for node in paragraph.iter()):
            continue
        text = ''.join(node.text or '' for node in paragraph.iter(_W + 't'))
        match = _TRANSFER.fullmatch(' '.join(normalize('NFKC', text).split()))
        if match:
            times.add(_limit(match))
    return next(iter(times)) if len(times) == 1 else ''


def transfer_constraint(original):
    """Only a verified retained original supplies hints. Legacy projects use the general check."""
    if original is None or len(original.data) > _LIMIT or sha256(original.data).hexdigest() != original.sha256:
        return ''
    try:
        return _constraint(original.data)
    except (OSError, ValueError, BadZipFile, CompressionError, RuntimeError, EOFError, etree.XMLSyntaxError):
        return ''
