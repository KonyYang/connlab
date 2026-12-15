"""Read visible six-column Group results without mutating the native Word package."""
from io import BytesIO
import re
from zipfile import BadZipFile, ZipFile

from lxml import etree

from backend.infrastructure.files.report_authoring_assets import readable_word_bytes
from .chapters import W, _heading, _root
from .electrical_result_layout import normalize_result_headers
from .interim_scope import _GROUP_HEADING
from .narrative import accepted_text
from .table_cells import cell_text, visible_rows
from .word_copy import NS


def _six_columns(headers):
    values = normalize_result_headers([' '.join(text.lower().split()) for text in headers])
    return (len(values) == 6
            and re.sub(r'[^a-z]', '', values[0]) in {'step', 'stepno', 'no'}
            and values[1] in {'test', 'test item'}
            and values[2] in {'requirement', 'requirements'}
            and values[3] == 'step description'
            and values[4:] == ['result', 'comment'])


def _groups(root):
    groups, label, active, seen = [], '', False, False
    for block in root.xpath('./w:body/*', namespaces=NS):
        if block.tag == W + 'p':
            value = ' '.join(accepted_text(block).split())
            group = _GROUP_HEADING.match(value)
            if active and group:
                label = group[1].strip() if group.end() == len(value) else ''
                continue
            heading = _heading(block)
            if heading:
                active = heading[0] == 6
                if active and seen:
                    raise ValueError('Multiple results chapters require Word review.')
                seen |= active
                label = ''
            continue
        if not active:
            continue
        for table in block.xpath('self::w:tbl | ./w:sdtContent/w:tbl', namespaces=NS):
            rows = visible_rows(table)
            if not rows:
                continue
            headers = [cell_text(cell).strip() for cell in rows[0]]
            if not _six_columns(headers):
                continue
            if (not label or any(len(row) != 6 for row in rows)
                    or table.xpath('./w:tr/w:tc/w:tcPr/*[self::w:vMerge or self::w:hMerge '
                                   'or self::w:gridSpan[@w:val!="1"]]', namespaces=NS)):
                raise ValueError('Unidentified or merged result rows require Word review.')
            # Preserve duplicate labels and rows. Only a unique identity can be reconciled.
            groups.append(dict(label=label, headers=headers,
                               rows=[[cell_text(cell) for cell in row] for row in rows[1:]]))
    return groups


def read_result_tables(content):
    try:
        with readable_word_bytes(content) as clear, ZipFile(BytesIO(clear)) as archive:
            return _groups(_root(archive))
    except (BadZipFile, KeyError, etree.XMLSyntaxError) as exc:
        raise ValueError('Cannot read the Word document.') from exc
