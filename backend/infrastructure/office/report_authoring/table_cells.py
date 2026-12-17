"""Final-view cells for report chapters 4–5, shared by the editor and Matrix comparison."""
from bisect import bisect_right
from copy import deepcopy
from difflib import SequenceMatcher
import re

from lxml import etree

from .cell_typography import empty_cell_run, format_cell_text
from .narrative import _VISIBLE
from .word_copy import NS

W = "{" + NS["w"] + "}"
_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
_SOFT = "\u2028"
_BREAKS = {W+"br": _SOFT, W+"cr": _SOFT, W+"tab": "\t"}
_SCRIPTS = {
    "superscript": dict(zip("0123456789+-=()in", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁱⁿ")),
    "subscript": dict(zip("0123456789+-=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")),
}
_PLAIN = {letter: char for mapping in _SCRIPTS.values() for char, letter in mapping.items()}
_MARKERS = " *#^"
_PROTECTED = etree.XPath(
    "./*[not(self::w:tcPr or self::w:p)] | ./w:tcPr/w:vMerge[not(@w:val='restart')]"
    "| ./w:p/*[not(self::w:pPr or self::w:r or self::w:proofErr or self::w:bookmarkStart"
    " or self::w:bookmarkEnd or self::w:ins or self::w:del)]"
    "| ./w:p/w:ins/*[not(self::w:r)]"
    "| .//w:r/*[not(self::w:rPr or self::w:t or self::w:delText or self::w:br or self::w:cr"
    " or self::w:tab or self::w:lastRenderedPageBreak)]"
    "| .//w:br[@w:type and @w:type!='textWrapping'] | .//w:vanish | .//w:sectPr"
    "| ../w:trPr/w:ins | ./w:tcPr/w:cellIns | ./w:tcPr/w:cellMerge | ./w:tcPr/w:tcPrChange"
    "| .//w:rPrChange | .//w:pPrChange | .//w:pPr/w:rPr/w:del | .//w:sdt | .//w:moveFrom | .//w:moveTo",
    namespaces=NS,
)
_ANCHORS = etree.XPath(
    ".//w:bookmarkStart | .//w:bookmarkEnd | .//w:ins | .//w:del | .//w:numPr | .//w:pageBreakBefore",
    namespaces=NS,
)


def visible_rows(tbl):
    """Retain references to the physical cells. Never accept revisions in the source."""
    rows = []
    for row in tbl.findall("w:tr", NS):
        if row.find("w:trPr/w:del", NS) is not None or row.find("w:trPr/w:moveFrom", NS) is not None:
            continue
        cells = [tc for tc in row.findall("w:tc", NS) if tc.find("w:tcPr/w:cellDel", NS) is None]
        if cells:
            rows.append(cells)
    return rows


def _script(token):
    align = token.getparent().find("w:rPr/w:vertAlign", NS)
    return _SCRIPTS.get(align.get(W+"val")) if align is not None else None


def _representable(value, mapping):
    return all(c in mapping or c in _MARKERS for c in value)


def _visible(token):
    if token.tag in _BREAKS:
        return _BREAKS[token.tag]
    value = token.text or ""
    mapping = _script(token)
    if not mapping:
        return value
    if not _representable(value, mapping):
        prefix = "^" if mapping is _SCRIPTS["superscript"] else "_"
        return prefix + "{" + value + "}"
    return "".join(mapping.get(c, c) for c in value)


def _paragraph_text(p):
    return "".join(map(_visible, _VISIBLE(p)))


def cell_text(tc):
    # Deleted paragraph marks join in Word's final view. Keep real paragraphs
    # distinct from soft line breaks even in cells with multiple stages.
    paragraphs = list(tc.iter(W+"p"))
    parts = []
    for i, paragraph in enumerate(paragraphs):
        if i and paragraphs[i-1].find("w:pPr/w:rPr/w:del", NS) is None:
            parts.append("\n")
        parts.append(_paragraph_text(paragraph))
    return "".join(parts)


def _inserted(token):
    return token.getparent().getparent().tag == W+"ins"


_REVISION_TAGS = {W+name for name in (
    "ins", "del", "moveFrom", "moveTo", "cellIns", "cellMerge", "tcPrChange", "pPrChange", "rPrChange",
)}
_REASON = {W+tag: reason for tag, reason in {
    "vMerge": "merge", "tbl": "nested", "drawing": "object", "object": "object", "pict": "object",
    "fldChar": "field", "fldSimple": "field", "instrText": "field", "hyperlink": "field",
    "sym": "symbol", "vanish": "hidden", "br": "break", "sectPr": "break", "sdt": "control",
}.items()}


def cell_protection(tc):
    """Describe exactly the edit guard used by the writer, including parent row revisions."""
    protected = _PROTECTED(tc)
    if any(node.tag in _REVISION_TAGS for node in protected):
        return "revision"
    if protected:
        return next((_REASON[node.tag] for node in protected if node.tag in _REASON), "structure")
    if tc.find("w:p", NS) is None:
        return "structure"
    tokens = _VISIBLE(tc)
    if tokens and all(_inserted(t) for t in tokens):
        return "revision"
    if any((script := _script(t)) and not _representable(t.text or "", script) for t in tokens):
        return "script"
    return None


def editable_cell(tc):
    return cell_protection(tc) is None



def run_fragments(parts, value):
    # Retain the source run of each equal character, including native scripts.
    old = "".join(parts)
    ends, total = [], 0
    for part in parts:
        total += len(part)
        ends.append(total)
    fragments = [""] * len(parts)
    for op, start, stop, a, b in SequenceMatcher(None, old, value, autojunk=False).get_opcodes():
        i = min(bisect_right(ends, start), len(parts)-1)
        if op == "equal":
            while start < stop:
                end = min(ends[i], stop)
                fragments[i] += old[start:end]
                start = end
                i += 1
        elif op != "delete":
            fragments[i] += value[a:b]
    return fragments


def _replace_token(token, fragment):
    if _inserted(token):
        raise ValueError("This text contains a tracked change. Resolve it in Word before editing it.")
    run = token.getparent()
    script = _script(token)
    if script and fragment:
        decoded = "".join(_PLAIN.get(c, c) for c in fragment)
        if not _representable(decoded, script) or "".join(script.get(c, c) for c in decoded) != fragment:
            raise ValueError("Keep the Word superscript or subscript intact, or change the formatting in Word.")
        fragment = decoded
    index = run.index(token)
    run.remove(token)
    for item in re.split("([\t\u2028])", fragment):
        if not item:
            continue
        tag = "br" if item == _SOFT else "tab" if item == "\t" else "t"
        node = etree.Element(W+tag)
        if tag == "t":
            node.text = item
            node.set(_SPACE, "preserve")
        run.insert(index, node)
        index += 1


def _write_paragraph(p, value):
    tokens = _VISIBLE(p)
    if not tokens:
        tokens = [etree.SubElement(empty_cell_run(p), W+"t")]
    parts = list(map(_visible, tokens))
    for node, before, after in zip(tokens, parts, run_fragments(parts, value)):
        if before != after:
            _replace_token(node, after)
    format_cell_text(p)


def _new_paragraph(example, value):
    p = etree.Element(W+"p")
    properties = example.find("w:pPr", NS)
    if properties is not None:
        p.append(deepcopy(properties))
    first = example.find("w:r/w:rPr", NS)
    if first is not None:
        run = etree.SubElement(p, W+"r")
        props = deepcopy(first)
        for align in props.findall("w:vertAlign", NS):
            props.remove(align)
        run.append(props)
        etree.SubElement(run, W+"t")
    _write_paragraph(p, value)
    return p


def write_cell(tc, value):
    if cell_text(tc) == value:
        return False
    if not editable_cell(tc):
        raise ValueError("This Word cell contains fields, images or protected formatting.")
    paragraphs = tc.findall("w:p", NS)
    before = list(map(_paragraph_text, paragraphs))
    after = value.split("\n")
    if len(before) != len(after) and _ANCHORS(tc):
        raise ValueError("Keep paragraph boundaries around Word bookmarks, numbering and tracked changes.")
    # Preserve styles at their positions on in-place edits. On structural changes,
    # hold unchanged paragraphs as anchors instead of restyling the following rows.
    edits = ([("replace", 0, len(before), 0, len(after))] if len(before) == len(after) else
             SequenceMatcher(None, before, after, autojunk=False).get_opcodes())
    for op, i, j, a, b in reversed(edits):
        if op == "equal":
            continue
        for paragraph, text, old in zip(paragraphs[i:j], after[a:b], before[i:j]):
            if old != text:
                _write_paragraph(paragraph, text)
        shared = min(j-i, b-a)
        for paragraph in paragraphs[i+shared:j]:
            tc.remove(paragraph)
        for text in after[a+shared:b]:
            p = _new_paragraph(paragraphs[max(0, j-1)], text)
            if j < len(paragraphs):
                paragraphs[j].addprevious(p)
            else:
                tc.append(p)
    if cell_text(tc) != value:
        raise ValueError("This edit would change the visible Word formatting. Check the cell in Word.")
    return True


def write_rows(tbl, rows):
    cells = visible_rows(tbl)
    if len(cells) != len(rows) or any(len(a) != len(b) for a, b in zip(cells, rows)):
        raise ValueError("Use the existing table dimensions to preserve its layout.")
    changed = False
    for row, values in zip(cells, rows):
        for cell, value in zip(row, values):
            changed |= write_cell(cell, value)
    return changed
