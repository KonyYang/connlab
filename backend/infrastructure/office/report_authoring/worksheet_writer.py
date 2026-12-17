"""Surgical Chapter 6 updates to an isolated DOCX package. No publication or signing."""
from contextlib import nullcontext
from copy import copy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from lxml import etree

from backend.infrastructure.files.report_authoring_assets import readable_word_bytes
from backend.infrastructure.office.office_file_password_gateway import OfficeFilePasswordError
from backend.infrastructure.office.office_protected_document_gateway import (
    OfficeProtectedDocumentError, ProtectedWordPackageGateway,
)
from .chapters import PART, W, _root
from .results_worksheet import _groups, read_result_tables
from .table_cells import visible_rows, write_cell
from .word_copy import NS
from .worksheet_context import group_key, step_context


def read_worksheet(content: bytes) -> tuple[list, dict]:
    """Return the existing final-view projection and per-step basis in one read."""
    clear = nullcontext(content) if content.startswith(b'PK') else readable_word_bytes(content)
    try:
        with clear as package, ZipFile(BytesIO(package)) as archive:
            root = _root(archive)
            groups = _groups(root)
            return groups, step_context(root, groups)
    except (BadZipFile, KeyError, etree.XMLSyntaxError) as exc:
        raise ValueError('Cannot read the Word document.') from exc


def read_step_context(content: bytes) -> dict:
    return read_worksheet(content)[1]


def _check_package(archive):
    names = archive.namelist()
    if len(set(names)) != len(names) or any(n.lower().startswith('_xmlsignatures/') for n in names):
        raise ValueError('A signed or ambiguous Word package cannot be edited.')
    if 'word/settings.xml' in names:
        settings = etree.fromstring(archive.read('word/settings.xml'),
                                    parser=etree.XMLParser(resolve_entities=False, no_network=True))
        protection = settings.find('w:documentProtection', NS)
        if protection is not None and protection.get(W + 'enforcement') in {'1', 'true', 'on'}:
            raise ValueError('The Word document is restricted. Check it in Word.')


def _physical_row(table, rows, index, cells=None):
    if cells is None:
        cells = visible_rows(table)
    if (table.getparent().tag != W + 'body' or len(cells) != len(rows) + 1
            or any(len(row) != 6 for row in cells)):
        raise ValueError('A controlled Word results table requires manual review.')
    selected = cells[index + 1]
    physical = selected[0].getparent()
    if physical.xpath('.//w:ins | .//w:del | .//w:moveFrom | .//w:moveTo | .//w:cellDel | .//w:sdt',
                      namespaces=NS):
        raise ValueError('Resolve tracked changes or controls in this Word row before writing.')
    return selected


def _text_style(run):
    # The paragraph mark's font is not inherited by a new text run in Word.
    properties = run.find('w:rPr', NS)
    if properties is None:
        properties = etree.Element(W + 'rPr')
        run.insert(0, properties)
    fonts = properties.find('w:rFonts', NS)
    if fonts is None:
        fonts = etree.Element(W + 'rFonts')
        properties.insert(int(properties.find('w:rStyle', NS) is not None), fonts)
    for attribute in ('asciiTheme', 'hAnsiTheme', 'eastAsiaTheme', 'cstheme'):
        fonts.attrib.pop(W + attribute, None)
    for attribute in ('ascii', 'hAnsi', 'eastAsia', 'cs'):
        fonts.set(W + attribute, 'Arial')
    for tag in ('sz', 'szCs'):
        size = properties.find(W + tag)
        if size is None:
            size = etree.SubElement(properties, W + tag)
        size.set(W + 'val', '22')


def _update(group, table, row, cells):
    token = row['step_token']
    matches = [i for i, values in enumerate(group['rows']) if values[0].strip() == token]
    if not token or len(matches) != 1:
        raise ValueError('The Word step is missing or ambiguous.')
    index = matches[0]
    values = group['rows'][index]
    if (' '.join(values[1].lower().split()) != ' '.join(row['test'].lower().split())
            or values[2].strip() != row['requirement'].strip()
            or values[3].strip() != row['description'].strip()):
        raise ValueError('The original Word test, requirement or step description differs.')
    if values[4:] != [row['base_result'], row['base_comment']]:
        raise ValueError('The original Word Result or Comment changed. Check it before saving.')
    if values[4:] == [row['result'], row['comment']]:
        return False
    physical = _physical_row(table, group['rows'], index, cells)
    for col, name in ((4, 'result'), (5, 'comment')):
        value = row[name]
        if values[col] == value:
            continue
        cell = physical[col]
        if cell.xpath('.//w:bookmarkStart | .//w:bookmarkEnd | .//w:numPr', namespaces=NS):
            raise ValueError('Keep bookmarks or numbering intact. Update this cell in Word.')
        write_cell(cell, value)
        for run in cell.findall('w:p/w:r', NS):
            if run.find('w:t', NS) is not None:
                _text_style(run)
        values[col] = value
    return True


def _edit(clear, rows):
    with ZipFile(BytesIO(clear)) as archive:
        _check_package(archive)
        root, tables = _root(archive), []
        groups = _groups(root, physical_tables=tables)
        seen, changed, tables_by_index = set(), False, {}
        for row in rows:
            key = group_key(row['group_label']), row['step_token']
            indices = [i for i, group in enumerate(groups) if group_key(group['label']) == key[0]]
            if not key[0] or len(indices) != 1 or key in seen:
                raise ValueError('The Word group is missing, ambiguous or targeted twice.')
            seen.add(key)
            index = indices[0]
            if index not in tables_by_index:
                tables_by_index[index] = visible_rows(tables[index])
            if _update(groups[index], tables[index], row, tables_by_index[index]):
                changed = True
        if not changed:
            return clear, groups
        xml = etree.tostring(root, xml_declaration=True, standalone=True, encoding='UTF-8')
        output = BytesIO()
        with ZipFile(output, 'w') as result:
            result.comment = archive.comment
            for part in archive.infolist():
                result.writestr(copy(part), xml if part.filename == PART else archive.read(part))
    return output.getvalue(), groups


def _edit_protected(content, rows):
    gateway = ProtectedWordPackageGateway()
    with TemporaryDirectory(prefix='connlab-worksheet-') as directory:
        source, copy_path = Path(directory) / 'source.docx', Path(directory) / 'copy.docx'
        source.write_bytes(content)
        state = gateway.stage_editable_copy(source, copy_path)
        clear = copy_path.read_bytes()
        changed, expected = _edit(clear, rows)
        if changed == clear:
            return content, expected
        copy_path.write_bytes(changed)
        gateway.restore_password_protection(copy_path, state)
        return copy_path.read_bytes(), expected


def write_worksheet(content: bytes, rows: list[dict]) -> bytes:
    """Apply only caller-authorized, unique rows with exact original values, then verify all groups."""
    if not rows:
        return content
    try:
        edit = _edit if content.startswith(b'PK') else _edit_protected
        output, expected = edit(content, rows)
        if output != content and read_result_tables(output) != expected:
            raise ValueError('The Word results failed verification. The original was not changed.')
        return output
    except (BadZipFile, KeyError, etree.XMLSyntaxError, OfficeFilePasswordError,
            OfficeProtectedDocumentError) as exc:
        raise ValueError('Cannot safely update the Word results. Check the original document.') from exc
