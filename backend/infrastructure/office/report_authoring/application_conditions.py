"""Read one verified application form for a non-authoritative transfer-time hint."""
from hashlib import sha256
from io import BytesIO
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError

from lxml import etree

from backend.modules.intake.application_transfer_hint import transfer_time_hint

_LIMIT = 8 * 1024 * 1024


def _constraint(data):
    # A single plain statement, including one split over runs inside a form
    # control. Never infer a limit from dwell time, instructions or tracked edits.
    with ZipFile(BytesIO(data)) as package:
        name = 'word/document.xml'
        if package.namelist().count(name) != 1 or package.getinfo(name).file_size > _LIMIT:
            return ''
        root = etree.fromstring(package.read(name), etree.XMLParser(resolve_entities=False, no_network=True))
    return transfer_time_hint(root)


def legacy_transfer_time_hint(original):
    """Read a verified historical copy only for explicit metadata migration."""
    if original is None or len(original.data) > _LIMIT or sha256(original.data).hexdigest() != original.sha256:
        return ''
    try:
        return _constraint(original.data)
    except (OSError, ValueError, BadZipFile, CompressionError, RuntimeError, EOFError, etree.XMLSyntaxError):
        return ''
