"""Copy only reviewed text into recognized locations in the current Word package."""
import re
from zipfile import ZipFile

from docx.text.paragraph import Paragraph
from lxml import etree

from backend.application.report_authoring.methods import method_headers
from backend.application.report_authoring.purpose_wording import generated_purpose
from backend.infrastructure.office.report_purpose import _chapter_body, write_purpose
from backend.infrastructure.office.test_report_document_gateway import _validate_template_contract
from .chapters import _plain
from .historical_layout import _additional_content, _matching_methods, _tables, history_options, sections
from .matrix_fields import change_text, editable, protected
from .matrix_sync import _chapters, _insert_end, _Plan, _summary, sync_matrix
from .project_word_fields import replace_text, update_headers, update_narrative, update_samples


_OLD_EVIDENCE = re.compile(
    r'\b(?:passed|failed|approved|rejected|signed|accepted|observed|deviations?|DL-[\w-]+)\b'
    r'|\b(?:actual|measured|test)\s+results?\b|(?:^|\s)(?:pass|fail)\s*$'
    r'|[\w.+-]+@[\w.-]+|已批准|测试结果|实测值', re.I)


def _reviewable(text, plan):
    if _OLD_EVIDENCE.search(text):
        plan.advise('Previous decisions, results and identifiers were excluded. Check the source if wording is missing.')
        return False
    return True


def _purpose(document, wording, plan):
    if not wording:
        return
    try:
        nodes, _ = _chapter_body(document._element.body)
    except ValueError as exc:
        plan.warnings.append(f'1. Purpose · {exc}')
        return
    if any(protected(node) or node.xpath('.//w:bookmarkStart|.//w:bookmarkEnd') for node in nodes):
        plan.warnings.append('1. Purpose · Keep the structured text and review it in Word.')
        return
    current = '\n'.join(Paragraph(node, document._body).text for node in nodes).strip()
    if plan.choose('reuse.purpose', '1. Purpose · Replace wording', current, wording, default=False) != current:
        write_purpose(document, wording, replace_text)


def _simple_table(parts, number, accepts):
    tables = [t for t in _tables(parts, number) if t.rows and accepts([c.text for c in t.rows[0].cells])]
    if len(tables) != 1:
        return None
    table = tables[0]
    if any(len(row._tr.tc_lst) != len(table.columns)
           or row._tr.xpath('.//w:gridSpan|.//w:vMerge') for row in table.rows):
        return None
    return table


def _readable(cell):
    # Multiple plain source paragraphs can become line breaks in one editable target cell.
    return (not protected(cell) and not cell.xpath('.//w:vanish|.//w:webHidden')
            and all(_plain(etree.fromstring(etree.tostring(p))) for p in cell.p_lst))


def _choose_cell(plan, key, label, current, reference, **metadata):
    proposed = reference.text.strip()
    if not proposed or current.text == proposed or not _reviewable(proposed, plan):
        return
    if not editable(current._tc) or not _readable(reference._tc):
        plan.warnings.append(f'{label} · Check structured text in Word.')
        return
    if plan.choose(key, label, current.text, proposed, default=False) != current.text:
        change_text(current._tc, proposed)
    plan.changes[-1].update(metadata)


def _sample_key(value):
    key = re.sub(r"[\s.’']", '', value.casefold())
    return {'basematl': 'basematerial', 'contactplating': 'plating',
            'contactlubricant': 'lubricant'}.get(key, key)


def _samples(old, current, plan):
    def sample(headers):
        return (len(headers) >= 2 and _sample_key(headers[0]) == 'description'
                and _sample_key(headers[1]) in {'part#', 'partnumber', 'partno', 'p/n'})

    source, target = (_simple_table(parts, 3, sample) for parts in (old, current))
    if source is None or target is None:
        plan.warnings.append('3. Match the sample tables manually in Word.')
        return
    headers = [_sample_key(c.text) for c in source.rows[0].cells]
    columns = []
    for j, header in enumerate(target.rows[0].cells):
        key = _sample_key(header.text)
        if key in {'description', 'basematerial', 'plating', 'lubricant', 'housingmaterial'} and headers.count(key) == 1:
            columns.append((j, headers.index(key), header.text))

    def label(number, cells):
        return ' · '.join(x for x in (f'Row {number}', cells[0].text.strip(), cells[1].text.strip()) if x)

    # Part numbers disambiguate matching rows. If they differ, require an explicit
    # source choice. The part number and lot themselves stay with the current project.
    rows = [row.cells for row in source.rows[1:]]
    for i, row in enumerate(target.rows[1:], 1):
        cells = row.cells
        target_label = label(i, cells)
        part = cells[1].text.strip().casefold()
        matches = [(n, old) for n, old in enumerate(rows, 1) if part and old[1].text.strip().casefold() == part]
        for n, old in matches or enumerate(rows, 1):
            source_label = label(n, old)
            for j, k, title in columns:
                _choose_cell(plan, f'reuse.sample.{i}.{n}.{j}', f'3. Sample {i} · {title}',
                             cells[j], old[k], sample_target=i, sample_source=n,
                             sample_label=source_label, sample_target_label=target_label)


def _methods(document, old, current, plan):
    source = _simple_table(old, 5, method_headers)
    target = _simple_table(current, 5, method_headers)
    if source is None:
        plan.warnings.append('5. No unique compatible source methods table. Check methods manually.')
        return
    if target is None:
        chapter = _chapters(document.element.body, (5,)).get(5)
        if not chapter or _tables(current, 5):
            plan.warnings.append('5. Review the current methods table in Word before importing.')
            return
        # Early projects can lack a confirmed Matrix. Only explicit rows of plain method
        # text may populate the empty chapter. Later Matrix comparison remains mandatory.
        selected = []
        for i, row in enumerate(source.rows[1:], 1):
            values = [cell.text.strip() for cell in row.cells]
            if (not values[0] or not all(_readable(cell._tc) for cell in row.cells)
                    or not all(_reviewable(value, plan) for value in values)):
                continue
            if plan.choose(f'reuse.method.row.{i}', f'5. Add method · {values[0]}', '',
                           ' | '.join(values), default=False):
                selected.append(values)
        if selected:
            table = document.add_table(rows=0, cols=4)
            for values in [['Item', 'Test Method', 'Condition', 'Requirement'], *selected]:
                for cell, text in zip(table.add_row().cells, values):
                    cell.text = text
            _insert_end(chapter, [table._tbl])
        return
    rows = [tuple(c.text.strip() for c in row.cells) for row in target.rows[1:]]
    for values, _, source_index in _matching_methods(old, rows, plan):
        i = rows.index(values) + 1
        for j in range(1, 4):
            label = f'5. {values[0]} · {target.cell(0, j).text} · row {i}'
            _choose_cell(plan, f'reuse.method.{i}.{j}', label,
                         target.cell(i, j), source.cell(source_index + 1, j))


def _sequence(document, template, report, plan):
    if not report.groups or template is None:
        plan.warnings.append('4. Confirm Matrix and select the approved template to populate the test sequence.')
        return
    try:
        anchors = _validate_template_contract(template)
    except ValueError as exc:
        plan.warnings.append(f'4. Check the approved template. {exc}')
        return
    matrix = _Plan(plan.selected)
    _summary(matrix, _chapters(document.element.body).get(4), 4, anchors.description_table, report)
    for change in matrix.changes:
        change['label'] += ' · Current Matrix'
    plan.changes.extend(matrix.changes)
    plan.warnings.extend(matrix.warnings)


def _standard(document, base, pristine, approved, report, plan):
    with ZipFile(base) as archive, ZipFile(approved) as template:
        replacements = update_headers(archive, template, report, plan)
    _purpose(document, generated_purpose(report), plan)
    update_narrative(document, report, plan)
    update_samples(document, report, plan)
    changes, _ = sync_matrix(document, pristine, report, plan.selected)
    for change in changes:
        if change['id'] not in ('matrix:4', 'matrix:5'):
            continue
        if change.get('requires'):
            plan.warnings.append('5. Review dependent results in Compare with Matrix before changing these methods.')
            continue
        plan.changes.append(change)
    return replacements


def import_sections(document, base, pristine, approved, reference, report, plan):
    for origin, word in [('current report', document), ('source report', reference)]:
        if word is not None:
            for number, blocks in _chapters(word.element.body, range(1, 7)).items():
                if not blocks:
                    raise ValueError(f'Chapter {number} appears more than once in the {origin}. '
                                     'Check the headings before importing.')
    if reference is None:
        replacements = _standard(document, base, pristine, approved, report, plan)
    else:
        replacements = {}
        plan.warnings.append('Check product, material and method wording against this project. '
                             'Test sequence follows the current Matrix. Review changed methods and related results.')
        wording = history_options(reference, report, plan, allow_wording=lambda text: _reviewable(text, plan))
        _purpose(document, wording, plan)
        old, current = sections(reference), sections(document)
        _samples(old, current, plan)
        _sequence(document, pristine, report, plan)
        _methods(document, old, current, plan)
        _additional_content(old, document, report, plan, wording_only=True)
    for item in plan.changes:
        item['default'] = False
        for field in item.get('fields', []):
            field['default'] = False
    return replacements
