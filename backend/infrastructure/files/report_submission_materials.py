"""Identify technical files and laboratory reports without treating every attachment as a report."""
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

from lxml import etree

from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway


def is_technical(path: Path) -> bool:
    name = path.name.casefold()
    if (name in {'.connlab', 'history', 'backup', 'backups', 'cache', 'recovery'}
            or name.startswith(('~$', '.report-', '.cl-'))
            or path.suffix.casefold() in {'.bak', '.tmp', '.stage', '.wbk', '.asd'}):
        return True
    if path.suffix.casefold() != '.docx':
        return False
    # "Temp cycling" is a laboratory test. Only explicit filename markers denote a temporary copy.
    return bool(re.search(r'(?:^|_)temp(?:[\W_]|$)|[\W_]temp$'
                          r'|(?:^|[\W_])(?:draft|working[\s_-]*copy|backup|back-up|recovery)(?:[\W_]|$)'
                          r'|备份|副本|草稿|临时', path.stem, re.I))


def is_lab_report(path: Path) -> bool:
    if path.suffix.casefold() != '.docx':
        return False
    name = path.stem.casefold()
    if ((name.startswith('dl-') and 'report' in name and 'test record' not in name)
            or re.search(r'(?:^|[\W_])(?:internal|customer)[\s_-]+(?:test[\s_-]+)?report(?:[\W_]|$)', name)):
        return True
    # Only inspect footer parts. Ordinary evidence can cite a report or a form code in its body.
    with ProtectedWordPackageGateway().readable_copy(path) as readable:
        try:
            with ZipFile(readable) as package:
                remaining = 16 * 1024 * 1024
                for part in package.infolist():
                    if not re.fullmatch(r'word/footer[^/]*\.xml', part.filename, re.I):
                        continue
                    remaining -= part.file_size
                    if remaining < 0:
                        raise ValueError(f'Check the unusually large Word footer before Submit. See {path}.')
                    footer = etree.fromstring(package.read(part), etree.XMLParser(resolve_entities=False, no_network=True))
                    for paragraph in footer.iter('{*}p'):
                        text = ''.join(node.text or '' for node in paragraph.iter('{*}t'))
                        if re.search(r'(?<![A-Z0-9])E-(3707|4515)(?![A-Z0-9])', text, re.I):
                            return True
        except BadZipFile:
            # A non-Office attachment with a DOCX extension has no recognizable form.
            return False
        except etree.XMLSyntaxError as exc:
            raise ValueError(f'Check the unreadable Word footer before Submit. See {path}.') from exc
    return False
