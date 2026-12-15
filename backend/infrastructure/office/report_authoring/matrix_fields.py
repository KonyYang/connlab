"""Match individual Matrix cells only when both Word tables have the same identities."""
from collections import Counter
import re

from docx.oxml import parse_xml
from lxml import etree

from .chapters import _plain, _replace
from .table_cells import editable_cell, visible_rows, write_cell


def protected(node):
    """Never rebuild over embedded evidence, fields, annotations or tracked changes."""
    return bool(node.xpath(
        ".//w:drawing|.//w:pict|.//w:object|.//w:sdt|.//w:hyperlink|.//w:fldChar|.//w:fldSimple"
        "|.//w:ins|.//w:del|.//w:moveFrom|.//w:moveTo|.//w:sectPr|.//w:commentRangeStart"
        "|.//w:commentReference|.//w:footnoteReference|.//w:endnoteReference|.//w:altChunk"
        "|.//w:tbl|.//w:customXml|.//w:subDoc|.//w:cellDel|.//w:cellIns|.//w:cellMerge"
        "|.//w:pPrChange|.//w:rPrChange|.//w:tblPrChange|.//w:tcPrChange|.//w:trPrChange"
    ))


def normalized(value):
    # Preserve case and units. Whitespace and list separator spacing are cosmetic.
    return re.sub(r"\s*([,;])\s*", r"\1", " ".join(value.split()))


def _matching_rows(number, old, new):
    start = 2 if number == 4 else 1
    if len(old) != len(new) or old[:start] != new[:start]:
        return False
    if any(len(a) != len(b) or not a or a[0] != b[0] for a,b in zip(old[start:], new[start:])):
        return False
    items = Counter(row[0].casefold() for row in old[start:])
    if number == 4:
        groups = [v.casefold() for v in old[1][1:]]
        return bool(all(groups) and len(set(groups)) == len(groups) and max(items.values(), default=0) == 1)
    # Multiple alternatives for one item have no Group column. A positional
    # match is meaningful only while their method and condition stay identical.
    return all(items[a[0].casefold()] == 1 or a[1:3] == b[1:3] for a,b in zip(old[1:],new[1:]))


def _grid(table):
    return [[(cell.xpath("./w:tcPr/w:gridSpan/@w:val"),
              cell.xpath("./w:tcPr/w:vMerge/@w:val"), bool(cell.xpath("./w:tcPr/w:vMerge")))
             for cell in row] for row in visible_rows(table)]


def editable(cell):
    if len(cell.p_lst) != 1 or protected(cell):
        return False
    return _plain(etree.fromstring(etree.tostring(cell.p_lst[0])))


def change_text(cell, value):
    """Retain native run formatting and bookmarks, including split styled text."""
    previous = cell.p_lst[0]
    paragraph = etree.fromstring(etree.tostring(previous))
    _replace(paragraph, value)
    cell.replace(previous, parse_xml(etree.tostring(paragraph)))


def details(plan, number, table, fresh, old, new):
    if not _matching_rows(number, old, new) or _grid(table) != _grid(fresh):
        return None
    fields = []
    rows = visible_rows(table)
    for i, (before, after) in enumerate(zip(old, new)):
        for j, (current, proposed) in enumerate(zip(before, after)):
            if current == proposed:
                continue
            column = "Group " + new[1][j] if number == 4 else new[0][j]
            label = f"{number}. {before[0]} · {column}"
            if number == 5 and sum(row[0] == before[0] for row in new) > 1:
                label += f" ({before[1]}, {before[2]})"
            cell = rows[i][j]
            if not editable_cell(cell) or protected(cell):
                plan.issue(number, f"{label} contains structured Word content. Review it in Word.")
                continue
            ident = f"matrix:{number}:r{i}:c{j}"
            blocking = number == 4 and normalized(current) != normalized(proposed)
            fields.append(dict(id=ident, label=label, current=current, proposed=proposed,
                               default=False, blocking=blocking))
            if number == 5:
                plan.field_items[ident] = (" ".join(before[0].split()).casefold(), j)
            if plan.selected and (ident in plan.selected or f"matrix:{number}" in plan.selected):
                write_cell(cell, proposed)
    return fields
