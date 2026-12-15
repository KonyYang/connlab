"""Transfer reviewed wording and formatting onto the approved, clean Word package."""
from copy import deepcopy
import re

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph
from lxml import etree

from backend.application.report_authoring.methods import method_headers
from backend.infrastructure.files.report_chapter_patterns import table_shell
from .chapters import _heading, _plain
from .matrix_fields import protected
from .table_cells import cell_text, editable_cell, visible_rows, write_cell
from .table_objects import linked_markers
from backend.application.report_authoring.purpose_wording import purpose_specification
from .project_word_fields import PENDING, SPEC
from .sample_receipt import DATE

# Only appearance properties travel across packages. Copying historical XML wholesale
# would also bring comments, hidden revisions, links, relationships and adoption markers.
_PROPERTIES = set('pgSz pgMar cols col docGrid tblPr tblGrid gridCol tblLayout tblW tblBorders '
                  'tcBorders top bottom left right insideH insideV tblCellMar tcMar tblInd '
                  'trPr trHeight cantSplit tblHeader tcPr tcW gridSpan vMerge vAlign shd '
                  'pPr jc spacing ind keepNext keepLines pageBreakBefore widowControl '
                  'rPr rFonts sz szCs b i u color caps smallCaps'.split())
_LAYOUT = {qn('w:' + tag) for tag in _PROPERTIES}


def _style(node):
    copy = OxmlElement("w:" + etree.QName(node).localname)
    for key, value in node.attrib.items():
        if key.startswith('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'):
            copy.set(key, value)
    for child in node:
        if child.tag in _LAYOUT:
            copy.append(_style(child))
    return copy


def _transfer(source, target, tags):
    for tag in tags.split():
        original = source.find(qn('w:' + tag))
        if original is None:
            continue
        existing = target.find(original.tag)
        clean = _style(original)
        if existing is None:
            target.insert(0, clean)
        else:
            target.replace(existing, clean)


def sections(document):
    result = {}
    current = None
    for node in document._element.body:
        if node.tag == qn('w:p'):
            p = Paragraph(node, document._body)
            heading = _heading(etree.fromstring(etree.tostring(node)))
            if heading:
                current = heading
                result.setdefault(current, [])
            elif current:
                result[current].append(p)
        elif current and node.tag == qn('w:tbl'):
            result[current].append(Table(node, document._body))
    return result


def _chapter(parts, number):
    return [item for (n, _), content in parts.items() if n == number for item in content]


def _tables(parts, number):
    return [item for item in _chapter(parts, number) if isinstance(item, Table)]


def _paragraphs(parts, number):
    return [item for item in _chapter(parts, number) if isinstance(item, Paragraph) and item.text.strip()]


_VERDICT = re.compile(r'\b(?:pass(?:ed|es)?|fail(?:ed|ure|s)?|compli\w*|met|satisf\w*|'
                      r'conform(?:ed|s)|successful\w*|approved|rejected|accepted|deviation|'
                      r'exceed\w*|measured|observed|nonconform\w*)\b|[≤≥<>%]|\d\s*(?:°|Ω|kgf|mA|V\b|N\b)', re.I)


_OLD_EVIDENCE = re.compile(
    r'\b(?:passed|failed|approved|rejected|signed|accepted|observed|deviations?|DL-[\w-]+)\b'
    r'|\b(?:actual|measured|test)\s+results?\b|(?:^|\s)(?:pass|fail)\s*$'
    r'|[\w.+-]+@[\w.-]+|已批准|测试结果|实测值|签字|签名', re.I)


def reviewable(text, plan):
    if _OLD_EVIDENCE.search(text):
        plan.advise('Previous decisions, results and identifiers were excluded. Check the source if wording is missing.')
        return False
    return True


def _hidden(node):
    flags = node.iter(qn('w:vanish'), qn('w:webHidden'), qn('w:specVanish'))
    return any(flag.get(qn('w:val'), '1').lower() not in ('0', 'false', 'off') for flag in flags)


def visible_plain(paragraph):
    node = paragraph._p
    if protected(node) or _hidden(node) or not _plain(etree.fromstring(etree.tostring(node))):
        return False
    # Copying just the string strips character and paragraph styles. Check inherited
    # hiding before offering text that would become visible in the destination.
    seen = set()
    for style in [paragraph.style, *(run.style for run in paragraph.runs)]:
        while style is not None and style.style_id not in seen:
            seen.add(style.style_id)
            if _hidden(style.element):
                return False
            style = style.base_style
    return not any(_hidden(default) for default in paragraph.part.styles.element.xpath('./w:docDefaults'))


def _safe_wording(paragraph, plan):
    if not paragraph._p.xpath('.//w:t'):
        return ''
    # Some retained reports track even single word insertions. Inspect the complete
    # visible sentence, including inserted runs, without importing revision markup.
    if paragraph._p.xpath('./w:ins'):
        node = deepcopy(paragraph._p)
        for insertion in node.xpath('./w:ins'):
            if any(child.tag != qn('w:r') for child in insertion):
                continue
            for run in list(insertion):
                insertion.addprevious(run)
            node.remove(insertion)
        paragraph = Paragraph(node, paragraph._parent)
        plan.advise('Check wording from tracked insertions. Only the displayed text can be imported.')
    if not visible_plain(paragraph):
        plan.advise('Hidden or structured source paragraphs were excluded. Check the original in Word.')
        return ''
    text = paragraph.text.strip()
    return text if not _VERDICT.search(text) and reviewable(text, plan) else ''


def _wording(text, report, old_product, specification):
    text = re.sub(r'\bDL-[\w-]+(?:\s+Rev\.?\s*\w+)?', lambda _: report.report_number, text, flags=re.I)
    text = SPEC.sub(lambda _: specification or PENDING, text)
    if old_product.strip():
        product = r'\s+'.join(re.escape(word) for word in old_product.split())
        text = re.sub(r'(?<!\w)' + product + r'(?!\w)', lambda _: report.product_name or PENDING, text, flags=re.I)
    return text.strip()


def _unresolved_identity(text):
    if re.search(r'@|\b(?:prepared|requested|tested|reviewed|witnessed|supplied) by\b|\b(?:Mr|Ms|Dr)\.', text, re.I):
        return True
    return bool(re.search(r'\b[A-Z][a-z]+\s+[A-Z][a-z]+\b', text))


def reusable_detail(text):
    # Historical prose and table cells can both contain findings about a past lot.
    return not (DATE.search(text) or _VERDICT.search(text) or _unresolved_identity(text)
                or re.search(r'\b(?:after|before|during|visible|visual|appearance|inspection results?|'
                             r'inspected|observation\w*|damage\w*|crack\w*|defect\w*|broken|'
                             r'fractur\w*|discolor\w*|corrosion|found|showed|exhibited|tested|'
                             r'condition was|results?|acceptable|unacceptable|intact|normal)\b|'
                             r'损伤|损坏|开裂|裂纹|断裂|外观|异常|检查|观察|合格|不良', text, re.I))


def startup_purpose(old, report, plan):
    wording = history_options(old, report, plan)
    if not wording or report.purpose_text.strip() or report.purpose_revision or report.wording_id:
        return wording, False
    # Check only unresolved historical text. Current product and specification
    # numbers were substituted by history_options and can legitimately contain dates.
    remainder = wording
    for value in (report.product_name, report.applicable_specification, PENDING):
        if value:
            remainder = remainder.replace(value, '')
    # A remaining capitalized name or model is ambiguous after the known
    # product/specification substitutions. Leave it for explicit review.
    unknown = re.sub(r'(^|[.!?]\s+)\s*[A-Z][a-z]+\b|\b(?:AFCI|IEC|EIA|ASTM)\b', '', remainder)
    if re.search(r'\d|[A-Z]', unknown) or not reusable_detail(remainder):
        plan.advise('1. Check historical identifiers and observations in Advanced import before reusing Purpose.')
        return wording, False
    wording = re.sub(r'\b(?:qualification|validation|verification|reliability) test(?:ing|s)?\b',
                     lambda _: report.test_description or PENDING, wording, flags=re.I)
    plan.advise('1. Verify the product, test and specification in the historical Purpose.')
    return wording, True


def _copy_appearance(old, new):
    for left, right in zip(old.sections, new.sections):
        _transfer(left._sectPr, right._sectPr, 'pgSz pgMar cols docGrid')
    old_parts, new_parts = sections(old), sections(new)
    for number in range(1, 9):
        for source, target in zip(_paragraphs(old_parts, number), _paragraphs(new_parts, number)):
            _font_and_spacing(source, target)
        for source, target in zip(_tables(old_parts, number), _tables(new_parts, number)):
            if len(source.columns) != len(target.columns) or not source.rows or not target.rows:
                continue
            _transfer(source._tbl, target._tbl, 'tblPr tblGrid')
            for src, dst in zip(source.rows, target.rows):
                if len(src._tr.tc_lst) != len(dst._tr.tc_lst):
                    continue
                for left, right in zip(src.cells, dst.cells):
                    if left._tc.tcPr is not None:
                        _transfer(left._tc.tcPr, right._tc.get_or_add_tcPr(), 'tcBorders tcMar shd vAlign')
                    for a, b in zip(left.paragraphs, right.paragraphs):
                        _font_and_spacing(a, b)


def _font_and_spacing(source, target):
    if source._p.pPr is not None:
        _transfer(source._p.pPr, target._p.get_or_add_pPr(), 'jc spacing ind keepNext keepLines pageBreakBefore')
    if source.runs:
        for run in target.runs:
            _transfer(source.runs[0]._r, run._r, 'rPr')


def _summary_shell(table):
    shell = OxmlElement('w:tbl')
    _transfer(table._tbl, shell, 'tblGrid tblPr')
    rows = [[ ''.join(t.text or '' for t in cell.iter(qn('w:t'))) for cell in row.tc_lst]
            for row in table._tbl.tr_lst]
    labels = table_shell({'rows': rows})
    for original, values in zip(table._tbl.tr_lst, labels):
        row = OxmlElement('w:tr')
        _transfer(original, row, 'trPr')
        shell.append(row)
        for source, value in zip(original.tc_lst, values):
            cell = OxmlElement('w:tc')
            _transfer(source, cell, 'tcPr')
            row.append(cell)
            p = OxmlElement('w:p')
            cell.append(p)
            paragraph = Paragraph(p, None)
            paragraph.add_run('' if value.startswith('{{') else value)
            if source.p_lst:
                _font_and_spacing(Paragraph(source.p_lst[0], None), paragraph)
    return shell


def history_options(old, report, plan):
    parts = sections(old)
    samples = _tables(parts, 3)
    product = samples[0].cell(1, 0).text.strip() if samples and len(samples[0].rows) > 1 else ''
    specification = purpose_specification(report.applicable_specification)
    purpose = '\n'.join(_wording(text, report, product, specification) for p in _chapter(parts, 1)
                        if isinstance(p, Paragraph) and (text := _safe_wording(p, plan)))
    plan.warnings.append('Historical report · Review selected wording and layout. Old results, photos, charts, '
                         'equipment, signatures and revision history are excluded. Add current evidence.')
    for (number, title), blocks in parts.items():
        if number not in range(1, 9):
            plan.warnings.append(f'Historical report · {title} · Excluded historical section. Review the source for any needed layout.')
        elif number in (1, 2, 3, 4, 5, 6):
            for index, block in enumerate(blocks, 1):
                if isinstance(block, Paragraph) and block._p.xpath('.//w:drawing|.//w:pict|.//w:object'):
                    plan.warnings.append(f'Historical report · {title} · Replace historical illustration at block {index}.')
    if not parts:
        plan.warnings.append('Historical report · No recognizable chapters. Check the source manually.')
    return purpose


def reuse_history(old, document, report, plan, proposed_methods, *, same_parts=False):
    parts, fresh = sections(old), sections(document)
    if plan.choose('reuse.layout', 'Page and table layout', 'Approved template',
                   'Historical page geometry, fonts and compatible table widths', default=True) != 'Approved template':
        _copy_appearance(old, document)
    summaries = _tables(parts, 2)
    intro = next((p.text.strip() for p in _paragraphs(parts, 2)
                  if not _VERDICT.search(p.text) and not re.search(r'\d', p.text)
                  and re.search(r'\b(?:following|summar\w*|table|below)\b', p.text, re.I)), '')
    if intro and plan.choose('reuse.intro', '2. Conclusions · Introductory wording', '', intro, default=False):
        paragraphs = _paragraphs(fresh, 2)
        if paragraphs:
            paragraphs[0].insert_paragraph_before(intro)
    if summaries and plan.choose('reuse.summary', '2. Conclusions · Table layout', '',
                                  f'{len(summaries)} blank historical table(s) with merged cells', default=True):
        for table in _tables(fresh, 2):
            table._tbl.getparent().remove(table._tbl)
        next_heading = next((p for p in document.paragraphs if re.match(r'^\s*3[.)]\s*Sample', p.text, re.I)), None)
        if next_heading is None:
            plan.warnings.append('2. Conclusions · Could not locate the end of the chapter for the table layout.')
        else:
            for table in summaries:
                next_heading._p.addprevious(_summary_shell(table))
    _additional_content(parts, document, report, plan, same_parts=same_parts)
    if proposed_methods:
        _method_choices(parts, fresh, proposed_methods, plan)


def method_table_rows(parts, *, markers=None):
    """One unambiguous, final-view method grid, including its original header."""
    candidates = []
    for table in _tables(parts, 5):
        rows = visible_rows(table._tbl)
        if rows and method_headers([cell_text(tc) for tc in rows[0]]):
            candidates.append((table, rows))
    if len(candidates) != 1:
        return []
    table, rows = candidates[0]
    if any(len(row) != 4 or any(tc.xpath("./w:tcPr/w:vMerge|./w:tcPr/w:gridSpan[@w:val!='1']")
                                for tc in row) for row in rows):
        return []
    if markers is not None:
        markers.update(linked_markers(table._tbl))
    return [([_Cell(tc, table) for tc in row], tuple(cell_text(tc).strip() for tc in row))
            for row in rows]


def readable_method(cell):
    # Check inherited visibility on a detached final-view copy. Never import
    # the original XML, hidden text, author details or revision history.
    tc = deepcopy(cell._tc)
    for deleted in tc.xpath(".//w:del|.//w:tcPrChange|.//w:pPrChange|.//w:rPrChange"):
        deleted.getparent().remove(deleted)
    for inserted in tc.xpath(".//w:ins"):
        for child in list(inserted):
            inserted.addprevious(child)
        inserted.getparent().remove(inserted)
    return (not protected(tc) and editable_cell(tc)
            and all(visible_plain(Paragraph(p, cell)) for p in tc.p_lst))


def _method_rows(parts):
    return method_table_rows(parts)[1:]


def _item_key(item):
    return ' '.join(item.casefold().split())


def _matching_methods(parts, proposed_methods, plan):
    methods = {}
    for values in proposed_methods:
        methods.setdefault(_item_key(values[0]), []).append(values)
    history = {}
    for index, (_, values) in enumerate(_method_rows(parts)):
        history.setdefault(_item_key(values[0]), {})[values] = index
    for key in methods:
        if not key or key not in history:
            continue
        targets, references = methods[key], history[key]
        single = len(targets) == len(references) == 1
        for target in targets:
            matches = [old for old in references if single or old[2:] == target[2:]]
            if len(matches) != 1 or sum(t[2:] == target[2:] for t in targets) != 1:
                plan.warnings.append(f'5. Multiple methods for {key}. Compare them in Chapter 5 after creation.')
                continue
            old = matches[0]
            yield target, old, references[old]


def _method_choices(parts, fresh, proposed_methods, plan):
    markers = {}
    rows = method_table_rows(parts, markers=markers)[1:]
    for target, old, index in _matching_methods(parts, proposed_methods, plan):
        item, current, condition, requirement = target
        _, wording, old_condition, old_requirement = old
        if ((index + 1, 1) in markers or not wording or current == wording or _VERDICT.search(wording)
                or not readable_method(rows[index][0][1])):
            continue
        label = f'5. {item} · Review historical method wording'
        if (condition, requirement) != (old_condition, old_requirement):
            label += (f' · Historical condition / requirement ({old_condition} / {old_requirement})'
                      f' · Keep Matrix values ({condition} / {requirement})')
        else:
            label += f' · {condition} / {requirement}'
        compatible = (condition, requirement) == (old_condition, old_requirement)
        automatic = (compatible and current.strip() in ('', PENDING, 'TBD')
                     and reusable_detail(wording) and reviewable(wording, plan)
                     and all(not protected(cell._tc) and all(visible_plain(p) for p in cell.paragraphs)
                             for cell in rows[index][0]))
        if automatic:
            plan.advise(f'5. Verify the historical method for {item} against the current Matrix.')
        else:
            plan.advise(f'5. Keep the current Matrix method for {item}. Compare historical wording in Advanced import.')
        if plan.choose(f'reuse.method.{index}', label, current, wording, default=False, automatic=automatic) == current:
            continue
        matches = [row for row, values in _method_rows(fresh) if values == target]
        if len(matches) != 1:
            raise ValueError(f'5. {item} needs its matching Matrix method row. Select it or clear historical wording.')
        write_cell(matches[0][1]._tc, wording)


_PHYSICAL_DESCRIPTION = re.compile(
    r'(?:the )?(?:samples?|connectors?|terminals?|housings?) '
    r'(?:use|uses|have|has|include|includes|consist of|consists of) (?:a |an )?'
    r'(?:(?:keyed|polarized|shielded|molded|plastic|metal|copper|brass|steel|aluminum|'
    r'gold[- ]plated|tin[- ]plated|silver[- ]plated) )+'
    r'(?:housings?|contacts?|terminals?|shells?|pins?|sockets?|latches?)\.?', re.I)


def _additional_content(parts, document, report, plan, *, wording_only=False, same_parts=False):
    """Offer unrecognized sample and method blocks without importing old evidence."""
    headings = []
    for p in document.paragraphs:
        heading = _heading(etree.fromstring(etree.tostring(p._p)))
        if heading:
            headings.append((heading[0], p))
    existing = {p.text.strip() for p in document.paragraphs}
    captions = [p for p in _paragraphs(sections(document), 3) if re.match(r'^\s*Figure\s+1\b', p.text, re.I)]
    photo_number = 0
    for number in (3, 4, 5):
        # A custom heading or a reordered chapter can intervene before N+1.
        # Only insert immediately before the actual next heading of this exact chapter.
        positions = [i for i, (n, _) in enumerate(headings) if n == number]
        if len(positions) != 1 or positions[0] + 1 == len(headings):
            if _chapter(parts, number):
                plan.advise(f'Chapter {number} has no unique insertion boundary. Review additional wording in Word.')
            continue
        anchor = headings[positions[0] + 1][1]
        tables = _tables(parts, number)
        markers = set()
        for index, block in enumerate(_chapter(parts, number), 1):
            label = f'{number}. Historical block {index}'
            key = f'reuse.extra.{number}.{index}'
            if isinstance(block, Table):
                if number in (4, 5) and visible_rows(block._tbl):
                    markers = set(linked_markers(block._tbl).values())
                if wording_only:
                    continue
                if block is tables[0] or not block.rows:
                    continue
                plan.warnings.append(f'Historical report · {label} contains a custom table. Review its layout.')
                shape = f'Blank table with {len(block.rows)} rows and {len(block.columns)} columns'
                if plan.choose(key, label, '', shape, default=False):
                    anchor._p.addprevious(_summary_shell(block))
                continue
            if number == 3 and not wording_only:
                # Word stores a modern drawing and its legacy fallback in one
                # AlternateContent wrapper. They occupy one visible location.
                alternate = '{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent'
                image_tags = {qn('a:blip'), '{urn:schemas-microsoft-com:vml}imagedata'}
                locations = {next(node.iterancestors(alternate), node)
                             for node in block._p.xpath('.//w:drawing|.//w:pict')
                             if any(child.tag in image_tags for child in node.iter())}
                for position in range(1, len(locations) + 1):
                    photo_number += 1
                    slot = f'Sample photo {photo_number} · {PENDING}'
                    if plan.choose(f'{key}.photo.{position}', label + ' · Illustration position', '', slot, default=True):
                        (captions[0] if len(captions) == 1 else anchor).insert_paragraph_before(slot)
            # A linked footnote cannot travel independently as extra prose.
            if markers and block.text.lstrip().startswith(tuple(markers)):
                continue
            text = _safe_wording(block, plan)
            if not text or text in existing:
                continue
            plan.warnings.append(f'Historical report · {label} requires review in the source.')
            # Existing dates, IDs, acceptance statements and numeric conditions need
            # project evidence. Offer only neutral prose and require an explicit choice.
            if re.search(r'\d|@|receiv|\[|\]', text, re.I):
                continue
            wording = _wording(text, report, '', report.applicable_specification)
            # Only physical descriptions for the exact same set of parts can
            # follow automatically. Receipt and inspection remain project facts.
            automatic = bool(number == 3 and same_parts and _PHYSICAL_DESCRIPTION.fullmatch(wording))
            if plan.choose(key, label + ' · Additional wording', '', wording, default=False, automatic=automatic):
                paragraph = anchor.insert_paragraph_before(wording)
                _font_and_spacing(block, paragraph)
