"""Read visible six-column Group results without mutating the native Word package."""
from copy import deepcopy
from io import BytesIO
import re
from zipfile import BadZipFile, ZipFile

from lxml import etree

from backend.infrastructure.files.report_authoring_assets import readable_word_bytes
from .chapters import W, _heading, _readable_insertion, _root
from .electrical_result_layout import normalize_result_headers
from .managed_notes import managed_scope
from .interim_scope import _GROUP_HEADING
from .narrative import accepted_text
from .table_cells import cell_protection, cell_text, visible_rows
from .word_copy import NS


# Symbol font byte codes in Word's F0xx / 00xx notation. Never infer a glyph
# from the low byte of a different font or from an arbitrary private-use code.
_SYMBOL = {
    '2D': '−', '3C': '<', '3D': '=', '3E': '>', '44': 'Δ', '57': 'Ω', '6D': 'μ',
    'A3': '≤', 'A5': '∞', 'B0': '°', 'B1': '±', 'B3': '≥', 'B4': '×', 'B8': '÷', 'B9': '≠',
}


def _control_content(node):
    if node.tag == W + 'customXml':
        return node
    if node.tag == W + 'sdt' and node.find('w:sdtPr/w:showingPlcHdr', NS) is None:
        parts = node.findall('w:sdtContent', NS)
        if len(parts) == 1:
            return parts[0]
    return None


def _blocks(parent):
    # Keep table boundaries. A nested table inside a result cell is not a Group.
    for node in parent:
        content = _control_content(node)
        if content is None:
            yield node
        else:
            yield from _blocks(content)


def _expose_controls(parent, tag):
    """Expose structural controls only in this disposable XML tree, never in an editor."""
    for node in list(parent):
        if node.tag == tag:
            continue
        container = _control_content(node)
        if container is None:
            if node.tag == W + 'sdt' or node.find('.//' + tag) is not None:
                raise ValueError('Unrecognized Word table container.')
            continue
        _expose_controls(container, tag)
        for child in list(container):
            if child.tag != W + 'customXmlPr':
                node.addprevious(child)
        parent.remove(node)


def _result_text(cell):
    # The legacy editor's guard deliberately treats symbols as non-editable.
    # Only project unambiguous visible glyphs into the read-only view.
    for sym in cell.findall('.//w:sym', NS):
        if any(ancestor.tag in (W + 'del', W + 'moveFrom') for ancestor in sym.iterancestors()):
            sym.getparent().remove(sym)
            continue
        code = sym.get(W + 'char', '').upper()
        font = sym.get(W + 'font', '').strip().casefold()
        if font != 'symbol' or not re.fullmatch(r'(?:F0|00)[0-9A-F]{2}', code) or code[2:] not in _SYMBOL:
            raise ValueError('Unknown Word symbol.')
        sym.tag, sym.text = W + 't', _SYMBOL[code[2:]]
    if cell_protection(cell) and not _readable_insertion(cell):
        raise ValueError('A result cell cannot be represented as final text.')
    return cell_text(cell)


def _visible_table(table):
    _expose_controls(table, W + 'tr')
    for row in table.findall('w:tr', NS):
        if row.find('w:trPr/w:del', NS) is not None or row.find('w:trPr/w:moveFrom', NS) is not None:
            continue
        _expose_controls(row, W + 'tc')
        # New rows are visible in the final view. Clear only their edit guard here.
        for marker in row.findall('w:trPr/w:ins', NS):
            marker.getparent().remove(marker)
    return visible_rows(table)


def is_group_result_grid(heading, rows):
    """Classify a contiguous, unambiguous grid without suppressing uncertain content."""
    if not _GROUP_HEADING.fullmatch(heading) or len(rows) < 2 or any(len(row) != 6 for row in rows):
        return False
    try:
        return _result_table(rows[0], follows_group=True)
    except ValueError:
        return False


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


def _result_grids(root, *, copy_tables=True):
    """Locate verified headings and grids without interpreting individual results."""
    heading_node, label, active, seen = None, '', False, False
    body = root.find('w:body', NS)
    if body is None:
        raise ValueError('Missing Word body.')
    for block in _blocks(body):
        if block.tag == W + 'p':
            if managed_scope(block):
                continue
            value = ' '.join(accepted_text(block).split())
            if not value:
                continue
            # A heading owns only the next table. Never carry its identity across
            # an intervening manual heading, even when Word uses a different style.
            label = ''
            if active and (group := _GROUP_HEADING.fullmatch(value)):
                if block.find('.//w:sym', NS) is not None:
                    raise ValueError('Cannot verify the Group identity.')
                heading_node, label = block, group[1].strip()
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
        if not active:
            continue
        if block.tag != W + 'tbl':
            if block.find('.//w:tbl', NS) is not None or block.tag == W + 'sdt':
                raise ValueError('Unrecognized Word results container.')
            continue
        # Project symbols and revisions on a disposable copy for writers. Keep a
        # reference to the untouched table; never save a flattened read projection.
        original = block
        if copy_tables:
            block = deepcopy(block)
        rows = _visible_table(block)
        if not rows:
            continue
        headers = [cell_text(cell).strip() for cell in rows[0]]
        if not _result_table(headers, follows_group=bool(label)):
            continue
        if (not label or any(len(row) != 6 for row in rows)
                or block.xpath('./w:tr/w:tc/w:tcPr/*[self::w:vMerge or self::w:hMerge '
                               'or self::w:gridSpan[@w:val!="1"]]', namespaces=NS)):
            raise ValueError('Unidentified or merged result rows require Word review.')
        yield label, heading_node, original, rows
        label = ''


def _groups(root, *, physical_tables=None):
    groups = []
    for label, _, original, rows in _result_grids(root, copy_tables=physical_tables is not None):
        headers = [_result_text(cell).strip() for cell in rows[0]]
        # Preserve duplicate labels and rows. Only a unique identity can be reconciled.
        if physical_tables is not None:
            physical_tables.append(original)
        groups.append(dict(label=label, headers=headers,
                           rows=[[_result_text(cell) for cell in row] for row in rows[1:]]))
    return groups


def read_result_tables(content):
    try:
        with readable_word_bytes(content) as clear, ZipFile(BytesIO(clear)) as archive:
            return _groups(_root(archive))
    except (BadZipFile, KeyError, etree.XMLSyntaxError) as exc:
        raise ValueError('Cannot read the Word document.') from exc
