"""Materialize the type of a Word table paragraph mark on its generated text.

A paragraph mark describes text typed into an empty cell in Word. It is not
a character style inherited by an arbitrary new OOXML run. Never transplant
the mark wholesale: template hints can include red placeholders or revisions.
"""
from copy import deepcopy

from lxml import etree

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
_MARK = W + 'pPr/' + W + 'rPr'
_FONT = W + 'rFonts'
_SIZE = W + 'sz'
_VAL = W + 'val'
_SCRIPT = W + 'vertAlign'
# Character properties in schema order. New properties must precede later
# existing properties such as lang, vertAlign and rPrChange.
_ORDER = {W + key: i for i, key in enumerate(
    'rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof '
    'snapToGrid vanish webHidden color spacing w kern position sz szCs highlight u effect bdr shd '
    'fitText vertAlign rtl cs em lang eastAsianLayout specVanish oMath rPrChange'.split()
)}


def _insert(props, prop):
    index = next((i for i, item in enumerate(props)
                  if _ORDER.get(item.tag, 99) > _ORDER[prop.tag]), len(props))
    props.insert(index, prop)


def _type(mark):
    if mark is None:
        return None, None
    fonts = mark.find(_FONT)
    size = mark.find(_SIZE)
    return (fonts.get(W + 'ascii') if fonts is not None else None,
            size.get(_VAL) if size is not None else None)


def _standard_step(p, mark):
    # E-3707_H leaves a 10.5 pt mark in Step only. Use the 11 pt
    # row specification only for that profile, never for an authored run.
    if _type(mark) != ('Arial', '21'):
        return False
    tc = p.getparent()
    row = tc.getparent() if tc is not None else None
    if row is None:
        return False
    cells = row.findall(W + 'tc')
    return (len(cells) == 6 and cells[0] is tc
            and all(_type(c.find(W + 'p/' + _MARK)) == ('Arial', '22') for c in cells[1:]))


def _properties(p, *, result_step, fallback):
    mark = p.find(_MARK)
    if mark is not None:
        normal_step = result_step and _standard_step(p, mark)
        for prop in mark:
            if prop.tag not in {_FONT, _SIZE, W + 'szCs'}:
                continue
            new = deepcopy(prop)
            if normal_step and prop.tag in {_SIZE, W + 'szCs'} and prop.get(_VAL) == '21':
                new.set(_VAL, '22')
            yield new
    if fallback and (mark is None or (mark.find(_FONT) is None and mark.find(_SIZE) is None)):
        # Compatibility for newly authored R1 Result/Comment in a bare table.
        fonts = etree.Element(_FONT)
        for attr in ('ascii', 'hAnsi', 'cs', 'eastAsia'):
            fonts.set(W + attr, 'Arial')
        yield fonts
        for key in ('sz', 'szCs'):
            yield etree.Element(W + key, {_VAL: '22'})


def empty_cell_run(p):
    """Word can store the intended type on a run with no text token at all."""
    candidates = [r for r in p.findall(W+'r') if len(r) == 1 and r[0].tag == W+'rPr'
                  and len(r[0]) and not any(r[0].find(W+key) is not None
                                            for key in ('rPrChange', 'vertAlign', 'vanish'))]
    if len(candidates) == 1:
        return candidates[0]
    return etree.SubElement(p, W+'r')


def format_cell_text(p, *, result_step=False, fallback=False):
    """Fill only missing typography; keep alignment, spacing and all text intact."""
    if p.find(W + 'pPr/' + W + 'pStyle') is not None:
        return False
    table = next(p.iterancestors(W + 'tbl'), None)
    if table is not None and table.find(W + 'tblPr/' + W + 'tblStyle') is not None:
        return False
    properties = list(_properties(p, result_step=result_step, fallback=fallback))
    if not properties:
        return False
    changed = False
    for run in p.findall(W + 'r'):
        if not any(token.text for token in run.findall(W + 't')):
            continue
        props = run.find(W + 'rPr')
        if props is None:
            props = etree.Element(W + 'rPr')
            run.insert(0, props)
        elif any(props.find(key) is not None for key in (_SCRIPT, W+'rStyle', W+'rPrChange')):
            continue
        # An existing explicit face or size, including theme fonts, is stronger
        # than the local paragraph mark. Avoid introducing a conflicting CS size.
        has_size = props.find(_SIZE) is not None
        for prop in properties:
            if props.find(prop.tag) is None and not (has_size and prop.tag == W+'szCs'):
                _insert(props, deepcopy(prop))
                changed = True
    return changed
