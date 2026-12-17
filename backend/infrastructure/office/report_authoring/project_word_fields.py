"""Preview and apply project information at recognized Word locations."""
from collections import Counter
import json
import re

from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from backend.application.report_authoring.header import project_header_fields, report_number_matches, structured_value
from backend.application.report_authoring.purpose_wording import PENDING, generated_purpose, purpose_specification
from backend.domain.local_identity import DEFAULT_LAB_TEST_TITLE

from backend.infrastructure.office.report_purpose import _accepted_text, _chapter_body, write_purpose
from backend.infrastructure.office.test_report_document_gateway import (
    _display_test_date_range,
)
from .word_headers import _Headers, header_literal_groups, replace_header_literal

from .sample_content import add_sample_row, initialize_samples, repeat_header, sample_paragraphs, sample_values
from .cell_typography import empty_cell_run, format_cell_text
from .matrix_sync import _chapters
from .sample_mapping import sample_columns, sample_roles, sample_locations, table_title
from .sample_receipt import receipt_date, receipt_matches

SPEC = re.compile(r'\[GS-XX-XXXX \(Rev.X, DATE\)\]|\bGS[- ]\d[\w.-]*\d'
                  r'(?:\s*\(Rev[^)]*\)|\s+Rev(?:ision)?\.?\s*[\w-]+)?', re.I)


class FieldPlan:
    def __init__(self, mode, selected, baseline):
        self.initial = mode != 'update'
        self.similar = mode == 'similar'
        self.selected = selected
        self.baseline = dict(baseline)
        self.changes = []
        self.warnings = []
        self.advisories = []

    def advise(self, message):
        self.advisories.append(message)
        self.warnings.append(message)

    def choose(self, key, label, current, proposed, *, fallback=None, default=None, automatic=None):
        if current == proposed:
            if self.initial:
                self.baseline[key] = proposed
            return current
        if default is None:
            default = (self.initial or current == self.baseline.get(key)
                       or current.strip() in ('', PENDING, '[To be assigned]', 'TBD'))
        self.changes.append(dict(id=key, label=label, current=current, proposed=proposed, default=default))
        if automatic is not None or (self.similar and key.startswith('reuse.')):
            # Manual preview defaults remain independent of unattended reuse.
            self.changes[-1]['automatic'] = bool(automatic)
        use = default if self.selected is None else key in self.selected
        if use:
            self.baseline[key] = proposed
            return proposed
        self.baseline.pop(key, None)
        return current if fallback is None else fallback


def header_values(report):
    return {
        **project_header_fields(report),
        'report_date': report.generated_on.strftime('%d/%b/%Y') if report.generated_on else '',
        'dates_tested': _display_test_date_range(report.start_test_date, report.finish_test_date)
        if report.start_test_date and report.finish_test_date else '',
        'tested_by': report.tested_by or report.project_leader,
        'prepared_by': report.prepared_by,
        'approved_by': report.approved_by,
    }


_PLACEHOLDERS = {'WW-XXXX-YY-ZZZ': 'report_number', 'XX-YY-ZZZ': 'report_number',
                 'DDMMMYYYY': 'report_date', 'DDMMMYYYY-DDMMMYYYY': 'dates_tested',
                 'Name(s)': 'tested_by', 'NAME': 'requestor', 'PRODUCT NAME/TEST DESCRIPTION': 'title',
                 'Name': 'prepared_by', '(s)': 'approved_by'}


def update_headers(archive, template_archive, report, plan, *, approver=None, prepared_title=None):
    headers = _Headers(archive)
    reference = _Headers(template_archive) if template_archive else None
    values = header_values(report)
    if plan.initial:
        values.update(prepared_title=prepared_title or DEFAULT_LAB_TEST_TITLE, approved_title='')
        if approver and (not values['approved_by'] or values['approved_by'] == approver[0]):
            values['approved_by'], values['approved_title'] = approver
    else:
        # Once a report exists, its title, requestor, dates and people belong to section 0.
        values = {'report_number': report.report_number}
    first_page_keys = Counter(b.view['field_key'] for b in headers.blocks if b.view['header_area'] == 'first')
    edits = []
    identified = set()
    for index, block in enumerate(headers.blocks):
        info = block.view
        key, old = block.key, info['text']
        if info.get('linked_field_id'):
            continue
        prefix = ''
        if key == 'header_text':
            # Some older approved forms contain placeholder-only rows without labels.
            hint = old.strip()
            if reference and len(reference.blocks) == len(headers.blocks):
                original = reference.blocks[index]
                if (original.part == block.part and original.key == 'header_text'
                        and original.node.getroottree().getpath(original.node)
                        == block.node.getroottree().getpath(block.node)):
                    hint = original.view['text'].strip()
            prefix_match = re.match(r'^(Report\s*(?:No\.?|Number)\s*[:：]?\s*)', old, re.I)
            prefix = prefix_match.group() if prefix_match else ''
            hint = re.sub(r'^Report\s*(?:No\.?|Number)\s*[:：]?\s*', '', hint, flags=re.I)
            key = _PLACEHOLDERS.get(hint)
            if not key and re.fullmatch(r'DL-[\w-]+(?:\s+Rev\.?\s*\w+)?', old[len(prefix):].strip(), re.I):
                key = 'report_number'
        if key not in values:
            continue
        identified.add(key)
        label = key.replace('_', ' ').capitalize() if block.key == 'header_text' else info['label']
        if not plan.initial and (first_page_keys[key] > 1 or structured_value(old)):
            plan.warnings.append(f'Header · {label} has several Word values. Check it in Word.')
            continue
        if not info['editable']:
            plan.warnings.append(f'Header · {label} is controlled by Word. Check it in the preview.')
            continue
        value = values[key]
        inferred_tester = key == 'tested_by' and not report.tested_by and bool(value)
        if not plan.initial and key == 'report_number' and report_number_matches(old[len(prefix):], value):
            continue
        if plan.initial and (not value or inferred_tester) and old.strip() not in _PLACEHOLDERS:
            # Named rows in approved forms sometimes contain a previous example
            # or a blank title. Keep manual defaults but clear unverified values at startup.
            updated = plan.choose(f'reuse.header.{index}', 'Header · Confirm ' + label, old, PENDING,
                                  default=False, automatic=True)
            if updated != old:
                edits.append({'id': info['id'], 'text': updated})
            continue
        if not value:
            if not plan.initial or old.strip() not in _PLACEHOLDERS:
                continue
            value = PENDING
        ident = f'header.{index}.{key}'
        if plan.initial and key == 'report_number':
            updated = prefix + value
            plan.baseline[ident] = updated
        else:
            updated = plan.choose(ident, 'Header · ' + label, old, prefix + value,
                                  fallback=PENDING if plan.initial else None,
                                  automatic=False if inferred_tester else None)
            if inferred_tester:
                plan.advise('Header · Confirm who performed the tests. The project leader is only a suggestion.')
        if updated != old:
            edits.append({'id': info['id'], 'text': updated})
    if 'report_number' not in identified:
        if plan.initial:
            raise ValueError('The approved Word template has no recognizable report number.')
        plan.warnings.append('Header · Check the report number manually.')
    changed = headers.edit(edits)
    return {part: headers.roots[part] for part in changed}


def update_purpose(document, report, plan, historical=None, *, automatic=False):
    try:
        nodes, _ = _chapter_body(document._element.body)
    except ValueError as exc:
        plan.warnings.append(f'1. Purpose · {exc}')
        return
    current = '\n'.join(Paragraph(node, document._body).text for node in nodes).strip()
    proposed = generated_purpose(report)
    if not plan.initial and not report.purpose_text.strip() and current != plan.baseline.get('purpose'):
        specification = purpose_specification(report.applicable_specification)
        proposed = SPEC.sub(lambda _: specification, current) if specification else current
    updated = plan.choose('purpose', '1. Purpose · Project wording', current, proposed,
                          fallback=PENDING if plan.initial else None,
                          default=plan.initial or ('purpose' in plan.baseline and current == plan.baseline['purpose']))
    if historical:
        updated = plan.choose('reuse.purpose', '1. Purpose · Use reviewed historical wording instead',
                              proposed, historical, fallback=updated, default=False, automatic=automatic)
        if updated == historical:
            plan.baseline.pop('purpose', None)
    if current == updated:
        return
    if any(node.xpath('.//w:drawing|.//w:pict|.//w:fldChar|.//w:fldSimple|.//w:sectPr'
                      '|.//w:object|.//w:ins|.//w:del|.//w:hyperlink') for node in nodes):
        plan.warnings.append('1. Purpose · Edit embedded content directly in Word.')
        plan.baseline.pop('purpose', None)
        return
    write_purpose(document, updated, replace_text)


def _replace_paragraph(node, old, new):
    if old == new:
        return
    matches = []
    for group in header_literal_groups(node):
        text = ''.join(part.text or '' for part in group)
        matches.extend((group, match.start(), old) for match in re.finditer(re.escape(old), text))
    for match in reversed(matches):
        replace_header_literal(match, new)
    if not matches:
        raise ValueError('A Word field or embedded object needs manual editing.')


def replace_text(paragraph, value, *, previous=None):
    if previous is None:
        previous = paragraph.text
    if previous == value:
        return
    if previous:
        _replace_paragraph(paragraph._p, previous, value)
    elif paragraph._p.getparent().tag == qn('w:tc'):
        Run(empty_cell_run(paragraph._p), paragraph).text = value
    else:
        paragraph.add_run(value)


def _discover_fields(text, index, plan):
    fields = []
    for key, pattern in (('product', re.compile(r'\[PRODUCT NAME\]')),
                         ('test', re.compile(r'\[TEST DESCRIPTION\]')), ('standard', SPEC)):
        fields.extend((m.start(), m.end(), key, False) for m in pattern.finditer(text))
    if re.search(r'receiv|receipt', text, re.I):
        for match in receipt_matches(text):
            if not any(start < match.end() and end > match.start() for start, end, *_ in fields):
                fields.append((*match.span(), 'received', False))
        if not any(key == 'received' for _, _, key, _ in fields):
            plan.warnings.append(f'3. Sample description · Check the receipt date in paragraph {index}.')
    if text.count(PENDING) > sum(text[a:b] == PENDING for a, b, *_ in fields):
        plan.warnings.append(f'3. Sample description · Identify unresolved placeholders in paragraph {index}.')
    return sorted(fields)


def _write_fields(paragraph, index, fields, values, allow_date, plan):
    # Offsets refer to the complete visible text. Avoid guessing across Word controls.
    text = _accepted_text(paragraph._p)
    groups = header_literal_groups(paragraph._p)
    if len(groups) != 1 or ''.join(t.text or '' for t in groups[0]) != text:
        plan.warnings.append(f'3. Sample description · Review structured text in paragraph {index} in Word.')
        return fields
    edits, tracked = [], []
    shift = 0
    for start, end, key, owned in fields:
        old = chosen = text[start:end]
        proposed = receipt_date(values[key], old) if key == 'received' else values[key]
        if (key != 'received' or allow_date) and (proposed or plan.initial):
            ident = 'received' if key == 'received' else f'narrative.{index}.{start}.{key}'
            label = '3. Samples received' if key == 'received' else f'3. Sample description · {key}, paragraph {index}'
            chosen = plan.choose(ident, label, old, proposed or PENDING,
                                 fallback=PENDING if plan.initial else None,
                                 default=plan.initial or owned or old.startswith('['))
            # The paragraph record owns the baseline. Per-offset IDs are preview choices only.
            plan.baseline.pop(ident, None)
            owned = plan.initial or chosen != old or owned
        if chosen != old:
            edits.append(((groups[0], start, old), chosen))
        tracked.append((start + shift, start + shift + len(chosen), key, owned))
        shift += len(chosen) - len(old)
    for match, chosen in reversed(edits):
        replace_header_literal(match, chosen)
    return tracked


def update_narrative(document, report, plan, *, paragraphs=None):
    if plan.initial and initialize_samples(document, replace_text, report.sample_condition):
        plan.advise('3. Sample description · The template inspection statement was removed. '
                    'Record the actual sample condition after inspection.')
    values = {'product': report.product_name, 'test': report.test_description,
              'standard': report.applicable_specification,
              'received': report.received_samples_date}
    if values['received'] and not receipt_date(values['received']):
        plan.warnings.append('3. Sample description · Check the receipt date in Basic Information.')
    if paragraphs is None:
        paragraphs = dict(sample_paragraphs(document))
    # Match the entire previous paragraph, even after insertions. Remember the exact
    # spans because several different fields can display the same pending marker.
    visible = {index: _accepted_text(p._p) for index, p in paragraphs.items()}
    previous = json.loads(plan.baseline.get('narrative.locations', '{}'))
    located, retained = {}, {}
    for text, fields in previous.items():
        matches = [i for i, current in visible.items() if current == text]
        if len(matches) != 1:
            names = ', '.join(sorted({key for _, _, key, _ in fields}))
            plan.warnings.append(f'3. Sample description · Could not uniquely relocate {names}. '
                                 f'Check the previously saved paragraph in Word ({text[:80]}).')
            retained[text] = fields
            for index in matches:
                located[index] = fields
        else:
            located[matches[0]] = fields
    for index, text in visible.items():
        if index not in located:
            located[index] = _discover_fields(text, index, plan)
    # Revalidate spans saved by older versions that matched only the last batch.
    for i, fields in located.items():
        valid = {m.span() for m in receipt_matches(visible[i])}
        located[i] = [f for f in fields if f[2] != 'received' or tuple(f[:2]) in valid]
    dates = [i for i, fields in located.items() for _, _, key, _ in fields if key == 'received']
    if len(dates) > 1:
        locations = ', '.join(map(str, sorted(set(dates))))
        plan.warnings.append(f'3. Sample description · Found multiple receipt dates in paragraph(s) {locations}. '
                             'Dates were left unchanged. Check each batch in Word.')
    elif dates and not values['received'] and not plan.initial:
        plan.warnings.append('3. Samples · No receipt date in Basic Information. The Word text was preserved.')
    elif not dates and values['received'] and not any('Check the receipt date' in w for w in plan.warnings):
        plan.warnings.append('3. Sample description · Locate the sample receipt date in Word.')
    ambiguous = set(retained)
    for index, paragraph in paragraphs.items():
        if fields := located[index]:
            if visible[index] in ambiguous:
                continue
            updated = _write_fields(paragraph, index, fields, values, len(dates) == 1, plan)
            retained[_accepted_text(paragraph._p)] = updated
    plan.baseline['narrative.locations'] = json.dumps(retained, ensure_ascii=False)


def _sample_text(cell):
    # python-docx omits inserted runs from cell.text. Use the same final text as Word.
    return '\n'.join(_accepted_text(p._p) for p in cell.paragraphs)


def _editable_sample_cell(cell, current):
    if len(cell.paragraphs) != 1 or cell._tc.xpath(
            './/w:drawing|.//w:pict|.//w:object|.//w:sdt|.//w:tbl|.//w:gridSpan|.//w:vMerge|.//w:fldChar|.//w:fldSimple'):
        return False
    groups = header_literal_groups(cell.paragraphs[0]._p)
    return (not current and not groups) or (
        len(groups) == 1 and ''.join(t.text or '' for t in groups[0]) == current)


def update_samples(document, report, plan, *, tables=None):
    if tables is None:
        nodes = _chapters(document.element.body, (3,)).get(3, ())
        tables = [Table(node, document._body) for node in nodes if node.tag == qn('w:tbl')]
    tables = [t for t in tables if t.rows and len(t.columns) >= 2
              and {'description', 'part'} <= set(sample_roles(
                  [_sample_text(c) for c in t.rows[0].cells], table_title(t._tbl)))]
    if len(tables) != 1:
        plan.warnings.append('3. Sample description · Select the sample table manually in Word.')
        return
    table = tables[0]
    headings = [_sample_text(cell) for cell in table.rows[0].cells]
    columns = sample_columns(headings, plan, title=table_title(table._tbl))
    if not {0, 1} <= set(columns.values()) or any(len(r.cells) != len(headings) for r in table.rows):
        plan.warnings.append('3. Sample description · Check the structure of the sample table in Word.')
        return
    part_column = next(j for j, role in columns.items() if role == 1)
    rows = sample_values(report)
    if plan.initial:
        repeat_header(table)
        for row in reversed(table.rows[len(rows)+1:]):
            if row._tr.xpath('.//w:drawing|.//w:pict|.//w:sdt|.//w:object|.//w:fldChar|.//w:bookmarkStart|.//w:vMerge'
                             '|.//w:ins|.//w:del|.//w:tbl') or any(_sample_text(c).strip() for c in row.cells):
                break
            table._tbl.remove(row._tr)
    existing = [[_sample_text(c) for c in r.cells] for r in table.rows[1:]]
    locations = (((i, v, 'normal') for i, v in enumerate(rows, 1)) if plan.initial
                 else sample_locations(rows, existing, columns, plan))
    for i, values, policy in locations:
        label = f'3. Sample {i}'
        if not plan.initial and values[1] is None:
            label += f' · Part # {existing[i-1][part_column].strip()}'
        elif not plan.initial and values[1]:
            label += f' · Part # {values[1].strip()}'
        for j, field in columns.items():
            if field >= len(values):
                continue
            value = values[field]
            if not value and not plan.initial:
                continue
            cell = table.cell(i, j) if i < len(table.rows) else None
            old = _sample_text(cell) if cell is not None else ''
            if cell is not None and not _editable_sample_cell(cell, old):
                plan.warnings.append(f'{label} · {headings[j]} (column {j+1}) · Review the structured cell in Word.')
                continue
            chosen = value if policy == 'add' else plan.choose(
                f'sample.{i}.{j}', f'{label} · {headings[j]}', old, value or '',
                default=False if policy == 'review' else None, fallback='' if plan.initial else None)
            if chosen != old:
                while i >= len(table.rows):
                    add_sample_row(table)
                paragraph = table.cell(i, j).paragraphs[0]
                replace_text(paragraph, chosen, previous=old)
                format_cell_text(paragraph._p)
    if report.sample_rows and len(table.rows) > len(rows)+1:
        extra = table.rows[len(rows)+1:]
        if any(_sample_text(cell).strip() or cell._tc.xpath('.//w:drawing|.//w:pict|.//w:object|.//w:tbl')
               for row in extra for cell in row.cells):
            plan.warnings.append(f'3. Sample description · Check extra Word sample rows after sample {len(rows)}.')
