"""Transfer reviewed wording and formatting onto the approved, clean Word package."""
from copy import deepcopy
import re

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from lxml import etree

from backend.application.report_authoring.methods import method_headers
from backend.infrastructure.files.report_chapter_patterns import table_shell
from .chapters import _heading, _plain
from .matrix_fields import protected
from backend.infrastructure.office.test_report_document_gateway import _set_cell_text
from .project_word_fields import PENDING, SPEC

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


def _wording(text, report, old_product):
    text = re.sub(r'\bDL-[\w-]+(?:\s+Rev\.?\s*\w+)?', lambda _: report.report_number, text, flags=re.I)
    text = SPEC.sub(lambda _: report.applicable_specification or PENDING, text)
    if old_product.strip():
        product = r'\s+'.join(re.escape(word) for word in old_product.split())
        text = re.sub(r'(?<!\w)' + product + r'(?!\w)', lambda _: report.product_name or PENDING, text, flags=re.I)
    return text.strip()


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
    purpose = '\n'.join(_wording(text, report, product) for p in _chapter(parts, 1)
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


def reuse_history(old, document, report, plan, proposed_methods):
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
    _additional_content(parts, document, report, plan)
    if proposed_methods:
        _method_choices(parts, fresh, proposed_methods, plan)


def _method_rows(parts):
    for table in _tables(parts, 5):
        if not table.rows or not method_headers([c.text for c in table.rows[0].cells]):
            continue
        for row in table.rows[1:]:
            if len(row.cells) == 4 and len(row._tr.tc_lst) == 4:
                yield row, tuple(cell.text.strip() for cell in row.cells)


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
    for target, old, index in _matching_methods(parts, proposed_methods, plan):
        item, current, condition, requirement = target
        _, wording, old_condition, old_requirement = old
        if not wording or current == wording or _VERDICT.search(wording):
            continue
        label = f'5. {item} · Review historical method wording'
        if (condition, requirement) != (old_condition, old_requirement):
            label += (f' · Historical condition / requirement ({old_condition} / {old_requirement})'
                      f' · Keep Matrix values ({condition} / {requirement})')
        else:
            label += f' · {condition} / {requirement}'
        if plan.choose(f'reuse.method.{index}', label, current, wording, default=False) == current:
            continue
        matches = [row for row, values in _method_rows(fresh) if values == target]
        if len(matches) != 1:
            raise ValueError(f'5. {item} needs its matching Matrix method row. Select it or clear historical wording.')
        _set_cell_text(matches[0].cells[1], wording)


def _additional_content(parts, document, report, plan, *, wording_only=False):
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
        for index, block in enumerate(_chapter(parts, number), 1):
            label = f'{number}. Historical block {index}'
            key = f'reuse.extra.{number}.{index}'
            if isinstance(block, Table):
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
            text = _safe_wording(block, plan)
            if not text or text in existing:
                continue
            plan.warnings.append(f'Historical report · {label} requires review in the source.')
            # Existing dates, IDs, acceptance statements and numeric conditions need
            # project evidence. Offer only neutral prose and require an explicit choice.
            if re.search(r'\d|@|receiv|\[|\]', text, re.I):
                continue
            wording = _wording(text, report, '')
            if plan.choose(key, label + ' · Additional wording', '', wording, default=False):
                paragraph = anchor.insert_paragraph_before(wording)
                _font_and_spacing(block, paragraph)
