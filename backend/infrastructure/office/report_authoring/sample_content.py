"""Common E-3707 sample facts for new drafts and the chapter editor."""
from copy import deepcopy
import re

from docx.oxml import OxmlElement
from docx.oxml.ns import qn

INSPECTION = ('Prior to testing, the samples were examined at low magnification '
              'and judged to be acceptable for testing.')
TABLE_LEAD = 'Details of the submitted samples are given in the table below'
FIGURE_LEAD = TABLE_LEAD + ' and illustrated in Figure 1.'
_EXAMPLE = re.compile(r' *' + r'\s+'.join(map(re.escape, INSPECTION.split())), re.I)


def sample_paragraphs(document):
    chapter = None
    for index, paragraph in enumerate(document.paragraphs, 1):
        heading = re.match(r'^\s*(\d+)[.)]\s*[A-Za-z]', paragraph.text)
        if heading:
            chapter = int(heading.group(1))
        elif chapter == 3:
            yield index, paragraph


def initialize_samples(document, replace_text, condition):
    """Only the approved empty form owns the example finding and vacant figure."""
    inspection = ' '.join((condition or '').split()).casefold() == INSPECTION.casefold()
    paragraphs = [p for _, p in sample_paragraphs(document)]
    removed = False
    for p in paragraphs:
        match = _EXAMPLE.search(p.text)
        if match and not inspection:
            replace_text(p, p.text[:match.start()] + p.text[match.end():])
            removed = True
    lead = [p for p in paragraphs if p.text.strip() == FIGURE_LEAD]
    captions = [p for p in paragraphs if p.text.strip() == 'Figure 1:']
    if len(lead) == len(captions) == 1:
        caption = captions[0]
        if not any(p._p.xpath('.//w:drawing|.//w:pict|.//w:object') for p in paragraphs) and not caption._p.xpath(
                './/w:fldChar|.//w:bookmarkStart|.//w:bookmarkEnd|.//w:sdt|.//w:sectPr|.//w:ins|.//w:del'):
            replace_text(lead[0], TABLE_LEAD + '.')
            _remove_vacant_space(caption._p)
    return removed


def _remove_vacant_space(caption):
    # Remove only the empty photo reserved area of a known blank E-3707 form.
    for neighbor in (caption.getprevious, caption.getnext):
        while (node := neighbor()) is not None and node.tag == qn('w:p'):
            if any(x.tag != qn('w:pPr') for x in node) or node.xpath(
                    './/w:sectPr|.//w:pageBreakBefore|.//w:numPr|.//w:pPrChange'):
                break
            node.getparent().remove(node)
    caption.getparent().remove(caption)


def sample_values(report):
    rows = []
    for sample in report.sample_rows:
        values = [sample.product_name, sample.part_number, sample.lot_or_traceability, sample.material,
                  sample.plating, sample.lubricant, sample.housing_material]
        # Unused E-3718 rows may already have slashes in Lot and Lubricant.
        if (getattr(sample, 'quantity', None) is None and not getattr(sample, 'revision', '')
                and not any((values[i] or '').strip() for i in (0, 1, 3, 4, 6))
                and all((values[i] or '').strip() in ('', '/') for i in (2, 5))):
            continue
        rows.append(values)
    return rows or [[report.product_name, report.description_part_number, '', '', '', '', '']]


def add_sample_row(table):
    # Copy formatting only. A previous row can contain codes, photos and manual annotations.
    previous = table.rows[-1] if len(table.rows) > 1 else None
    new = table.add_row()
    new._tr.get_or_add_trPr().append(OxmlElement('w:cantSplit'))
    if previous is None or len(previous.cells) != len(new.cells):
        return
    for old, cell in zip(previous.cells, new.cells):
        if old._tc.xpath('./w:tcPr/w:gridSpan|./w:tcPr/w:vMerge'):
            continue
        for style in old._tc.xpath('./w:tcPr/w:tcBorders|./w:tcPr/w:vAlign|./w:tcPr/w:tcMar'):
            cell._tc.get_or_add_tcPr().append(deepcopy(style))
        for props in old._tc.xpath('./w:p[1]/w:pPr'):
            if not props.xpath('./w:sectPr|./w:pPrChange|./w:numPr'):
                cell.paragraphs[0]._p.insert(0, deepcopy(props))


def repeat_header(table):
    for row in table.rows[1:]:
        props = row._tr.get_or_add_trPr()
        if props.find(qn('w:cantSplit')) is None:
            props.append(OxmlElement('w:cantSplit'))
    properties = table.rows[0]._tr.get_or_add_trPr()
    if properties.find(qn('w:tblHeader')) is None:
        properties.append(OxmlElement('w:tblHeader'))
