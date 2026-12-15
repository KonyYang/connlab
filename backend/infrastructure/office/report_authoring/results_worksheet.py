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


def _result_table(headers, *, follows_group):
    values = normalize_result_headers([' '.join(text.lower().split()) for text in headers])
    step = re.sub(r'[^a-z]', '', values[0]) in {'step', 'stepno', 'no'}
    if (len(values) == 6 and step and values[1] in {'test', 'test item'}
            and values[2] in {'requirement', 'requirements'}
            and values[3:] == ['step description', 'result', 'comment']):
        return True
    # Skipping a modified results header could make an earlier conflicting verdict
    # look unique. Ordinary measurement summaries and photo tables can still follow.
    markers = {'test', 'test item', 'requirement', 'requirements', 'step description',
               'result', 'results', 'comment', 'comments'}.intersection(values)
    if follows_group or len(markers) >= 3 or (step and len(markers) >= 2):
        raise ValueError('Unrecognized results table requires Word review.')
    return False


def _groups(root):
    groups, label, active, seen = [], '', False, False
    for block in root.xpath('./w:body/* | ./w:body/w:sdt/w:sdtContent/*', namespaces=NS):
        if block.tag == W + 'p':
            value = ' '.join(accepted_text(block).split())
            if not value:
                continue
            # A heading owns only the next table. Never carry its identity across
            # an intervening manual heading, even when Word uses a different style.
            label = ''
            if active and (group := _GROUP_HEADING.fullmatch(value)):
                label = group[1].strip()
                continue
            if active and re.match(r'^(?:[\d.()]+\s+)?group\b', value, re.I):
                continue
            heading = _heading(block)
            if heading:
                active = heading[0] == 6
                if active and seen:
                    raise ValueError('Multiple results chapters require Word review.')
                seen |= active
            continue
        if not active or block.tag != W + 'tbl':
            continue
        rows = visible_rows(block)
        if not rows:
            continue
        headers = [cell_text(cell).strip() for cell in rows[0]]
        if not _result_table(headers, follows_group=bool(label)):
            continue
        if (not label or any(len(row) != 6 for row in rows)
                or block.xpath('./w:tr/w:tc/w:tcPr/*[self::w:vMerge or self::w:hMerge '
                               'or self::w:gridSpan[@w:val!="1"]]', namespaces=NS)):
            raise ValueError('Unidentified or merged result rows require Word review.')
        # Preserve duplicate labels and rows. Only a unique identity can be reconciled.
        groups.append(dict(label=label, headers=headers,
                           rows=[[cell_text(cell) for cell in row] for row in rows[1:]]))
        label = ''
    return groups


def read_result_tables(content):
    try:
        with readable_word_bytes(content) as clear, ZipFile(BytesIO(clear)) as archive:
            return _groups(_root(archive))
    except (BadZipFile, KeyError, etree.XMLSyntaxError) as exc:
        raise ValueError('Cannot read the Word document.') from exc
