"""Copy only reviewed text into recognized locations in the current Word package."""
import re
from zipfile import ZipFile

from docx.text.paragraph import Paragraph

from backend.application.report_authoring.purpose_wording import generated_purpose
from backend.infrastructure.office.report_purpose import _chapter_body, write_purpose
from backend.infrastructure.office.test_report_document_gateway import _validate_template_contract
from .historical_layout import (
    _additional_content, _matching_methods, _tables, history_options, method_table_rows, readable_method,
    reusable_detail, reviewable, sections, visible_plain,
)
from .matrix_fields import change_text, editable, protected
from .matrix_sync import _chapters, _insert_end, _Plan, _summary, sync_matrix
from .sample_mapping import sample_roles, table_title
from .sample_content import repeat_header
from .table_cells import cell_text, editable_cell, write_cell
from .project_word_fields import PENDING, replace_text, update_headers, update_narrative, update_samples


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
    def headings(table):
        headers = [c.text for c in table.rows[0].cells]
        return sample_roles(headers, table_title(table._tbl)) if number == 3 else headers

    tables = [t for t in _tables(parts, number) if t.rows and accepts(headings(t))]
    if len(tables) != 1:
        return None
    table = tables[0]
    if any(len(row._tr.tc_lst) != len(table.columns)
           or row._tr.xpath('.//w:gridSpan|.//w:vMerge') for row in table.rows):
        return None
    return table


def _readable(cell):
    # Multiple plain source paragraphs can become line breaks in one editable target cell.
    return not protected(cell._tc) and all(visible_plain(p) for p in cell.paragraphs)


def _choose_cell(plan, key, label, current, reference, *, automatic=False, **metadata):
    proposed = reference.text.strip()
    if not proposed or current.text == proposed or not reviewable(proposed, plan):
        return
    if not editable(current._tc) or not _readable(reference):
        plan.warnings.append(f'{label} · Check structured text in Word.')
        return
    if plan.choose(key, label, current.text, proposed, default=False, automatic=automatic) != current.text:
        change_text(current._tc, proposed)
    plan.changes[-1].update(metadata)


def startup_samples(old, current, plan):
    return _samples(sections(old), sections(current), plan, matching_only=True)


def _samples(old, current, plan, *, matching_only=False):
    def sample(roles):
        return roles.count('description') == roles.count('part') == 1

    source, target = (_simple_table(parts, 3, sample) for parts in (old, current))
    if source is None or target is None:
        plan.warnings.append('3. Match the sample tables manually in Word.')
        return False
    headers, roles = [sample_roles([c.text for c in t.rows[0].cells], table_title(t._tbl)) for t in (source, target)]
    source_part, target_part = headers.index('part'), roles.index('part')
    columns = []
    for j, key in enumerate(roles):
        if key in {'description', 'base', 'plating', 'lubricant', 'housing'} and headers.count(key) == 1:
            columns.append((j, headers.index(key), target.rows[0].cells[j].text))

    def label(number, cells, fields):
        desc, part = (cells[fields.index(key)].text.strip() for key in ('description','part'))
        return ' · '.join(x for x in (f'Row {number}', desc, part) if x)

    # Part numbers disambiguate matching rows. If they differ, require an explicit
    # source choice. The part number and lot themselves stay with the current project.
    rows = [row.cells for row in source.rows[1:]]
    target_parts = [row.cells[target_part].text.strip().casefold() for row in target.rows[1:]]
    all_matched = bool(rows) and len(rows) == len(target_parts)
    for i, row in enumerate(target.rows[1:], 1):
        cells = row.cells
        target_label = label(i, cells, roles)
        part = cells[target_part].text.strip().casefold()
        matches = [(n, old) for n, old in enumerate(rows, 1) if part and old[source_part].text.strip().casefold() == part]
        if matching_only and (len(matches) != 1 or target_parts.count(part) != 1
                              or part in (PENDING.casefold(), 'tbd', '-', 'n/a', 'na')
                              or not _readable(matches[0][1][source_part])):
            plan.advise(f'3. Sample {i} has no unique matching part number. Choose the source row in Advanced import.')
            all_matched = False
            continue
        for n, old in matches or enumerate(rows, 1):
            source_label = label(n, old, headers)
            for j, k, title in columns:
                if matching_only and cells[j].text.strip() not in ('', PENDING, 'TBD'):
                    continue
                automatic = matching_only and reusable_detail(old[k].text)
                _choose_cell(plan, f'reuse.sample.{i}.{n}.{j}', f'3. Sample {i} · {title}',
                             cells[j], old[k], automatic=automatic, sample_target=i, sample_source=n,
                             sample_label=source_label, sample_target_label=target_label)
        if matching_only:
            plan.advise(f'3. Verify any reused details for sample {i} against the current part and lot.')
    return all_matched


def _methods(document, old, current, plan):
    source_marks, target_marks = {}, {}
    source = method_table_rows(old, markers=source_marks)
    target = method_table_rows(current, markers=target_marks)
    if not source:
        plan.warnings.append('5. No unique compatible source methods table. Check methods manually.')
        return
    if not target:
        chapter = _chapters(document.element.body, (5,)).get(5)
        if not chapter or _tables(current, 5):
            plan.warnings.append('5. Review the current methods table in Word before importing.')
            return
        # Early projects can lack a confirmed Matrix. Only explicit rows of plain method
        # text may populate the empty chapter. Later Matrix comparison remains mandatory.
        selected = []
        for i, (cells, values) in enumerate(source[1:], 1):
            if (any(row == i for row, _ in source_marks)
                    or not values[0] or not all(readable_method(c) for c in cells)
                    or not all(reviewable(value, plan) for value in values)):
                continue
            if plan.choose(f'reuse.method.row.{i}', f'5. Add method · {values[0]}', '',
                           ' | '.join(values), default=False):
                selected.append(values)
        if selected:
            table = document.add_table(rows=0, cols=4)
            for values in [['Item', 'Test Method', 'Condition', 'Requirement'], *selected]:
                for cell, text in zip(table.add_row().cells, values):
                    write_cell(cell._tc, text)
            repeat_header(table)
            _insert_end(chapter, [table._tbl])
        return
    rows = [values for _, values in target[1:]]
    for values, old_values, source_index in _matching_methods(old, rows, plan):
        i = rows.index(values) + 1
        for j in range(1, 4):
            proposed = old_values[j]
            current_cell = target[i][0][j]._tc
            before = cell_text(current_cell)
            if not proposed or proposed == before or not reviewable(proposed, plan):
                continue
            label = f'5. {values[0]} · {target[0][1][j]} · row {i}'
            if (source_index + 1, j) in source_marks or (i, j) in target_marks:
                plan.warnings.append(f'{label} · Keep this field with its linked footnote.')
                continue
            if (not editable_cell(current_cell) or protected(current_cell)
                    or not readable_method(source[source_index + 1][0][j])):
                plan.warnings.append(f'{label} · Check structured text in Word.')
                continue
            if plan.choose(f'reuse.method.{i}.{j}', label, before, proposed, default=False) != before:
                write_cell(current_cell, proposed)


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
        wording = history_options(reference, report, plan)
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
