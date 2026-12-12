"""Preview and apply project information at recognized Word locations."""
from collections import Counter
import json
import re

from docx.text.paragraph import Paragraph
from backend.application.report_authoring.header import project_header_fields, report_number_matches, structured_value
from backend.application.report_authoring.purpose_wording import PENDING, generated_purpose, purpose_specification
from backend.domain.local_identity import DEFAULT_LAB_TEST_TITLE

from backend.infrastructure.office.report_purpose import _accepted_text, _chapter_body, write_purpose
from backend.infrastructure.office.test_report_document_gateway import (
    _display_date, _display_test_date_range,
)
from .word_headers import _Headers, header_literal_groups, replace_header_literal

DATE = re.compile(
    r'\[RECEIVED SAMPLES DATE\]|\[To be confirmed\]|DDMMMYYYY|'
    r'\b(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4}|'
    r'\d{1,2}[-/ .]?[A-Za-z]{3,9}[-/ .]?\d{4}|'
    r'[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})\b', re.I)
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
                          fallback=PENDING if plan.initial else None)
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
    else:
        paragraph.add_run(value)


def _sample_paragraphs(document):
    chapter = None
    for index, paragraph in enumerate(document.paragraphs, 1):
        heading = re.match(r'^\s*(\d+)[.)]\s*[A-Za-z]', paragraph.text)
        if heading:
            chapter = int(heading.group(1))
        elif chapter == 3:
            yield index, paragraph


def _discover_fields(text, index, plan):
    fields = []
    for key, pattern in (('product', re.compile(r'\[PRODUCT NAME\]')),
                         ('test', re.compile(r'\[TEST DESCRIPTION\]')), ('standard', SPEC)):
        fields.extend((m.start(), m.end(), key, False) for m in pattern.finditer(text))
    if re.search(r'receiv|receipt', text, re.I):
        for match in DATE.finditer(text):
            if match.group() == PENDING and not re.search(
                    r'(?:receiv\w*|receipt)\b[^.!?;\[\]]{0,80}(?:\bon\s*|:\s*)$', text[:match.start()], re.I):
                continue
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
        proposed = values[key]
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
    if plan.initial:
        # The approved form's example inspection is not a finding for a new lot.
        example = re.compile(r'Prior to\s+testing,\s+the samples were examined at low magnification\s+'
                             r'and judged to be acceptable for testing\.', re.I)
        for _, paragraph in _sample_paragraphs(document):
            match = example.search(paragraph.text)
            if match:
                _replace_paragraph(paragraph._p, match.group(), '')
                plan.advise('3. Sample description · The template inspection statement was removed. '
                                     'Record the actual sample condition after inspection.')
    values = {'product': report.product_name, 'test': report.test_description,
              'standard': report.applicable_specification,
              'received': _display_date(report.received_samples_date) if report.received_samples_date else ''}
    if paragraphs is None:
        paragraphs = dict(_sample_paragraphs(document))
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
    dates = [i for i, fields in located.items() for _, _, key, _ in fields if key == 'received']
    if len(dates) > 1:
        locations = ', '.join(map(str, sorted(set(dates))))
        plan.warnings.append(f'3. Sample description · Found multiple receipt dates in paragraph(s) {locations}. '
                             'Dates were left unchanged. Check each batch in Word.')
    elif not dates and values['received']:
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


def _sample_locations(rows, table, plan):
    def part_key(value):
        clean = (value or '').strip().casefold()
        return '' if clean in {'tbd', PENDING.casefold(), '[part #]', '[part number]'} else clean

    word_parts = [part_key(_sample_text(row.cells[1])) for row in table.rows[1:]]
    source_parts = [part_key(row[1]) for row in rows]
    counts = Counter(source_parts)
    for index, (number, values) in enumerate(zip(source_parts, rows), 1):
        matches = [i for i, part in enumerate(word_parts, 1) if number and part == number]
        if number and (counts[number] > 1 or len(matches) > 1):
            plan.warnings.append(f'3. Sample {index} · Part {values[1]} is repeated. Match the sample and lot manually.')
        elif matches:
            yield matches[0], values
        elif index <= len(word_parts) and word_parts[index - 1]:
            plan.warnings.append(f'3. Sample {index} · Check part {values[1] or "(missing)"} against the Word sample table.')
        else:
            yield index, values


def update_samples(document, report, plan, *, tables=None):
    chapter_only = tables is not None
    tables = [t for t in (document.tables if tables is None else tables) if t.rows and len(t.columns) >= 2
              and _sample_text(t.cell(0, 0)).strip().casefold() == 'description'
              and _sample_text(t.cell(0, 1)).strip().casefold() in ('part #', 'part number', 'part no.', 'p/n')]
    if len(tables) != 1:
        plan.warnings.append('3. Sample description · Select the sample table manually in Word.')
        return
    table = tables[0]
    aliases = {'lot#': 2, 'lotno': 2, 'lotnumber': 2, 'basematl': 3, 'basematerial': 3,
               'contactplating': 4, 'plating': 4, 'contactlubricant': 5, 'lubricant': 5,
               'housingmaterial': 6}
    columns = {0: 0, 1: 1}
    headings = [_sample_text(cell) for cell in table.rows[0].cells]
    for j, heading in enumerate(headings[2:], 2):
        field = aliases.get(re.sub(r"[\s.’']+", '', heading.casefold()))
        if field is None:
            plan.warnings.append(f'3. Sample description · Check unrecognized column {j+1} ({heading}) in Word.')
        else:
            columns[j] = field
    rows = [[s.product_name, s.part_number, s.lot_or_traceability, s.material,
             s.plating, s.lubricant, s.housing_material] for s in report.sample_rows]
    if not rows:
        rows = [[report.product_name, report.description_part_number]]
    locations = _sample_locations(rows, table, plan) if chapter_only else enumerate(rows, 1)
    for i, values in locations:
        label = f'3. Sample {i}'
        if chapter_only and values[1]:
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
            chosen = plan.choose(f'sample.{i}.{j}', f'{label} · {headings[j]}', old, value or '',
                                 fallback='' if plan.initial else None)
            if chosen != old:
                while i >= len(table.rows):
                    table.add_row()
                replace_text(table.cell(i, j).paragraphs[0], chosen, previous=old)
    if report.sample_rows and len(table.rows) > len(rows)+1:
        extra = table.rows[len(rows)+1:]
        if any(_sample_text(cell).strip() or cell._tc.xpath('.//w:drawing|.//w:pict|.//w:object|.//w:tbl')
               for row in extra for cell in row.cells):
            plan.warnings.append(f'3. Sample description · Check extra Word sample rows after sample {len(rows)}.')
