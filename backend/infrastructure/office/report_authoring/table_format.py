"""Opt-in, previewable repair of missing direct type in retained laboratory reports."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from lxml import etree

from backend.infrastructure.office.office_file_password_gateway import OfficeFilePasswordError
from backend.infrastructure.office.office_protected_document_gateway import (
    OfficeProtectedDocumentError, ProtectedWordPackageGateway,
)
from .cell_typography import format_cell_text
from .chapters import PART, W, _heading, _root
from .pagination import keep_closing_note
from .project_word import _save_package
from .table_cells import editable_cell
from .worksheet_writer import _check_package

_HEADERS = {
    3: ('Description', 'Part #'),
    4: ('Test Items', 'Test Sequence'),
    5: ('Item', 'Test Method', 'Condition', 'Requirement'),
    6: ('Step', 'Test', 'Requirement', 'Step Description', 'Result', 'Comment'),
}


def _targets(body):
    """Only top-level, identifiable tables in unambiguous report chapters."""
    chapters = {}
    current = None
    for child in body:
        heading = _heading(child)
        if heading:
            current = heading[0]
            if current in _HEADERS:
                chapters[current] = None if current in chapters else []
        elif child.tag == W + 'tbl' and chapters.get(current) is not None:
            header = child.find(W + 'tr')
            if header is None:
                continue
            names = tuple(' '.join(''.join(t.text or '' for t in c.iter(W + 't')).split())
                          for c in header.findall(W + 'tc'))
            if (names[:2] if current == 3 else names) == _HEADERS[current]:
                chapters[current].append(child)
    for chapter, tables in chapters.items():
        if not tables or (chapter != 6 and len(tables) != 1):
            continue
        for table in tables:
            if (table.find(W+'tblPr/'+W+'tblStyle') is not None
                    or any(n.tag.endswith('Change') for n in table.iter() if isinstance(n.tag, str))
                    or next(table.iter(W+'sdt', W+'del', W+'ins', W+'moveFrom', W+'moveTo'), None) is not None):
                continue
            for i, row in enumerate(table.findall(W+'tr')):
                # Chapter 4 alone reconstructs its fixed heading and a second group row.
                if not i and chapter != 4:
                    continue
                for j, cell in enumerate(row.findall(W+'tc')):
                    yield cell, chapter == 6 and j == 0, chapter == 4 and i == 0


def _repair(cell, step, heading):
    if not editable_cell(cell) or len(cell.findall(W+'p')) != 1:
        return False
    p = cell.find(W+'p')
    props = p.find(W+'pPr')
    if props is None or p.find(W+'pPr/'+W+'rPr') is None:
        return False
    if any(n.tag not in {W+'r', W+'pPr', W+'proofErr'} for n in p):
        return False
    mark = props.find(W+'rPr')
    fonts = mark.find(W+'rFonts')
    size = mark.find(W+'sz')
    if (fonts is None or fonts.get(W+'ascii') != 'Arial' or fonts.get(W+'hAnsi') != 'Arial'
            or any('theme' in k.lower() for k in fonts.attrib)
            or size is None or size.get(W+'val') not in (('21', '22') if step else ('22',))
            or props.find(W+'numPr') is not None):
        return False
    # Match the missing-run signature of old generated cells only. Never
    # reconstruct alignment, or override deliberately styled or split runs.
    for path in (W+'tcPr/'+W+'vAlign', W+'p/'+W+'pPr/'+W+'jc'):
        align = cell.find(path)
        if align is None or align.get(W+'val') != 'center':
            return False
    runs = [r for r in p.findall(W+'r') if r.find(W+'t') is not None]
    if len(runs) != 1:
        return False
    direct = runs[0].find(W+'rPr')
    if direct is not None and len(direct):
        if not heading or len(direct) != 1 or direct[0].tag != W+'rFonts':
            return False
        if any(value != 'Arial' for value in direct[0].attrib.values()):
            return False
    return format_cell_text(p, result_step=step)


def repair_table_format(source: Path, target: Path | None = None) -> int:
    """Return distinct eligible cells. Only write to an empty, separate output on apply."""
    if target is not None and (target.resolve() == source.resolve()
                               or (target.exists() and target.stat().st_size)):
        raise ValueError('Choose a separate empty destination for the repaired report.')
    gateway = ProtectedWordPackageGateway()
    try:
        with TemporaryDirectory(prefix='report-table-format-') as folder:
            copy = Path(folder) / 'source.docx'
            protection = gateway.stage_editable_copy(source, copy)
            with ZipFile(copy) as archive:
                _check_package(archive)
                root = _root(archive)
            count = sum(_repair(*item) for item in _targets(root.find(W+'body')))
            if target is not None and count:
                keep_closing_note(root.find(W+'body'))
                _save_package(copy, target, {PART: root})
                gateway.restore_password_protection(target, protection)
            return count
    except (OfficeProtectedDocumentError, OfficeFilePasswordError, BadZipFile, KeyError,
            etree.XMLSyntaxError) as exc:
        raise ValueError('Cannot safely read the report. Check the original in Word.') from exc
