"""Compare only unambiguous report cells with the confirmed execution plan."""
from collections import Counter, defaultdict
import re

from backend.application.matrix_step_output_fields import (
    _test_sequence_group_label, report_methods, report_sequences,
)
from .methods import SAMPLE_QUANTITY, method_headers, method_item_key, preserve_marker, sequence_item_key
from .project_information import digest
from .summary_values import same_sequence_value


def _normalized(text):
    return re.sub(r'\s*([,;])\s*', r'\1', ' '.join(text.split())).strip()


def _key(text):
    return _normalized(text).casefold()


def _wording(text):
    # Deliberately narrow. Keep unit case, inequalities, stage, AC/DC and exponents.
    text = re.sub(r'\s+(?=[,.:])', '', _normalized(text)).rstrip('.')
    text = re.sub(r'(?<=\d) +(?=(?:mA|A|V|°C|mΩ|Hz|nA)\b)', '', text)
    return re.sub(r'\b(?:in accordance with|according to|as per)\b', 'per', text, flags=re.I)


def _position_key(number, row, col):
    return f'matrix:{number}:r{row}:c{col}'


def _stamp(matrix_id, key, current, proposed):
    return digest([matrix_id, key, current.strip(), proposed.strip()])


def _method_cells(rows, groups):
    plan = defaultdict(list)
    for (name, method, condition), requirement in report_methods(groups).items():
        plan[method_item_key(name)].append((method, condition, requirement))
    counts = Counter(method_item_key(row[0]) for row in rows[1:] if row)
    if counts != Counter({name: len(values) for name, values in plan.items()}):
        yield None
    seen = set()
    for i, row in enumerate(rows[1:], 1):
        if len(row) != 4:
            yield None
            continue
        name = method_item_key(row[0])
        candidates = plan.get(name, [])
        if len(candidates) > 1 or counts[name] > 1:
            candidates = [option for option in candidates if
                          tuple(map(_normalized, option[:2])) == tuple(map(_normalized, row[1:3]))]
        if len(candidates) != 1 or (name, candidates[0]) in seen:
            yield None
            continue
        seen.add((name, candidates[0]))
        for j, text in enumerate(candidates[0], 1):
            yield i, j, text


def _sequence_cells(rows, groups):
    plan = {}
    for group in groups:
        label = _key(_test_sequence_group_label(group.group_label))
        sequence = report_sequences(group)
        values = {sequence_item_key(name): text for name, text in sequence.items()}
        if label in plan or len(sequence) != len(values):
            yield None
            return
        plan[label] = values, group.sample_quantity_expression
    labels = [_key(_test_sequence_group_label(
        re.sub(r'(?i)^(Group\s+\S+)\s+Test\s+Sequence$', r'\1', label.strip()))) for label in rows[0][1:]]
    start = 1
    if labels == ['test sequence']:
        if len(rows[1]) > 1 and not rows[1][0].strip():
            labels = [_key(_test_sequence_group_label(label)) for label in rows[1][1:]]
            start = 2
        elif len(groups) == 1:
            labels = list(plan)
    if list(plan) != labels:
        yield None
    if len(set(labels)) != len(labels):
        return
    names = Counter(sequence_item_key(row[0]) for row in rows[start:] if row)
    expected = {key for items, _ in plan.values() for key in items}
    if expected - names.keys():
        yield None
    for i, row in enumerate(rows[start:], start):
        name = sequence_item_key(row[0]) if row else ''
        size = name == SAMPLE_QUANTITY
        if len(row) != len(labels)+1 or names[name] > 1 or not (size or name in expected):
            yield None
            continue
        for j, label in enumerate(labels, 1):
            if label in plan:
                seq, count = plan[label]
                yield i, j, count if size else seq.get(name, '')


def primary_tables(chapter):
    for block in chapter['blocks']:
        rows = block.get('rows')
        if not rows or len(rows) < 2 or not rows[0]:
            continue
        if chapter['number'] == 5 and method_headers(rows[0]):
            yield block
        if chapter['number'] == 4 and _key(rows[0][0]) in {'test', 'test item', 'test items'}:
            yield block


def retained(ancestors):
    return {key for a in ancestors for key in a.get('evidence', {}).get('table_wording', [])}


def compare_tables(chapters, groups, matrix_id, kept):
    """Return the exact allowed keep decisions, computed server-side."""
    stamps = {}
    if not groups:
        return stamps
    for chapter in chapters:
        number = chapter['number']
        if number not in (4, 5):
            continue
        blocks = list(primary_tables(chapter))
        if len(blocks) != 1 or sum(c['number'] == number for c in chapters) > 1:
            chapter['table_notice'] = 'Check the table layout against the Matrix in Word.'
            continue
        block, = blocks
        rows = [list(row) for row in block['rows']]
        marks = {}
        for note in block.get('notes', []):
            if not note.get('marker') or ('text' in note and not note['text'].strip()):
                continue
            for link in note['links']:
                pos = i, j = link['row'], link['column']
                marks[pos] = note['marker']
                rows[i][j] = rows[i][j].rstrip().removesuffix(note['marker']).rstrip()
        if number == 4 and sum(sequence_item_key(r[0]) == SAMPLE_QUANTITY for r in rows[1:] if r) != 1:
            chapter['table_notice'] = 'Table structure differs from the Matrix. Check the sample quantity row.'
        cells = _method_cells if number == 5 else _sequence_cells
        differences = []
        for cell in cells(rows, groups):
            if cell is None:
                chapter.setdefault('table_notice', 'Table structure differs from the Matrix. Check the item and group mapping.')
                continue
            i, j, value = cell
            old, value = rows[i][j], str(value or '')
            current = block['rows'][i][j].strip()
            value = value.strip()
            if current == value or _normalized(old) == _normalized(value):
                continue
            if (number == 4 and sequence_item_key(rows[i][0]) == SAMPLE_QUANTITY
                    and same_sequence_value(rows[i][0], old, value)):
                continue
            proposed = preserve_marker(current, value, marks.get((i, j)))
            item = dict(row=i, column=j, proposed=value if proposed is None else proposed,
                        protected=not block['editable_cells'][i][j] or not proposed)
            if proposed is None or number == 4 or _wording(old) != _wording(value):
                item['impact'] = 'Check the test plan and Chapter 6 results before release.'
            else:
                stamp = _stamp(matrix_id, _position_key(number, i, j), current, proposed)
                if stamp in kept:
                    continue
                stamps[block['id'], i, j] = stamp
            differences.append(item)
        if differences:
            block['differences'] = differences
    return stamps


def retained_wording(item, matrix_id, kept):
    return (item['chapter'] == 5 and not item['blocking']
            and _stamp(matrix_id, item['id'], item['current'], item['proposed']) in kept)
