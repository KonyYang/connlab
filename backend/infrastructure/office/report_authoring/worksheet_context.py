"""Resolve only the Chapter 4–5 facts relevant to each Chapter 6 step."""
from collections import Counter, defaultdict
import re

from docx.oxml import parse_xml
from lxml import etree
from backend.application.matrix_step_output_fields import scoped_requirements

from backend.application.report_authoring.methods import (
    SAMPLE_QUANTITY, method_headers, method_item_key, sequence_item_key,
)
from .chapters import W, _heading
from .matrix_sync import _sequence_header
from .results_worksheet import _blocks, _result_text, _visible_table
from .table_cells import cell_text
from .word_copy import NS


def group_key(label: str) -> str:
    return re.sub(r'^(?:group\s+)?#?', '', ' '.join(label.lower().split()))


def _tables(root):
    tables = {4: [], 5: []}
    chapter = None
    for block in _blocks(root.find('w:body', NS)):
        heading = _heading(block)
        if heading:
            chapter = heading[0]
        elif block.tag == W + 'tbl' and chapter in tables:
            tables[chapter].append(block)
    return tables


def _fact(cell):
    if cell.xpath('./w:tcPr/*[self::w:vMerge or self::w:hMerge or self::w:gridSpan[@w:val!="1"]]', namespaces=NS):
        return None
    try:
        return _result_text(cell).strip()
    except ValueError:
        return None


def _sequences(tables, sole_group):
    """A physical column represents one group. Never guess it from the step ordinal."""
    columns, samples, items = Counter(), defaultdict(list), defaultdict(list)
    for table in tables:
        rows = _visible_table(table)
        if not rows:
            continue
        # The Matrix synchronizer expects python-docx elements for its header XPath.
        header = _sequence_header(parse_xml(etree.tostring(table)), sole_group)
        if not header:
            continue
        start, labels = header
        for column, (label, _) in enumerate(labels, 1):
            group = group_key(label)
            columns[group] += 1
            for row in rows[start:]:
                if len(row) != len(labels) + 1:
                    columns[group] += 1
                    break
                item, steps = _fact(row[0]), _fact(row[column])
                if not item or steps is None:
                    columns[group] += 1
                    break
                key = sequence_item_key(item)
                if key == SAMPLE_QUANTITY:
                    samples[group].append(steps)
                else:
                    for token in re.split('[,，、;；\n\u2028]', steps):
                        if token.strip():
                            items[group, token.strip()].append(key)
    return columns, samples, items


def _methods(tables):
    by_test = defaultdict(list)
    for table in tables:
        rows = _visible_table(table)
        if not rows or not method_headers([cell_text(cell) for cell in rows[0]]):
            continue
        for row in rows[1:]:
            title = _fact(row[0])
            if title:
                by_test[method_item_key(title)].append([_fact(cell) for cell in row[1:]])
    return by_test


def step_context(root, groups):
    tables = _tables(root)
    labels = Counter(group_key(g['label']) for g in groups)
    sole = groups[0]['label'] if len(groups) == 1 else None
    columns, sizes, items = _sequences(tables[4], sole)
    methods = _methods(tables[5])
    result = {}
    for group in groups:
        label = group_key(group['label'])
        for token, test, *_ in group['rows']:
            key = label, token.strip()
            # Missing chapters in historical files differ from an existing table with a cleared field.
            method = condition = requirement = samples = None
            problems = []
            if key in result or labels[label] != 1 or not all(key):
                problems.append('Chapter 6 step is ambiguous.')
            if tables[4]:
                if (columns[label] != 1 or len(sizes[label]) != 1
                        or items[key] != [sequence_item_key(test)]):
                    problems.append('Check Chapter 4 test sequence and samples.')
                else:
                    samples = sizes[label][0]
            if tables[5]:
                candidates = []
                for fields in methods[method_item_key(test)]:
                    scoped = scoped_requirements(fields[2]) if len(fields) == 3 else None
                    if scoped is None:
                        candidates.append(fields)
                    elif key in scoped:
                        candidates.append([*fields[:2], scoped[key]])
                if len(candidates) != 1 or len(candidates[0]) != 3 or None in candidates[0]:
                    problems.append('Check Chapter 5 method, condition and requirement.')
                else:
                    method, condition, requirement = candidates[0]
            result[key] = dict(test=test.strip(), method=method, condition=condition,
                               requirement=requirement, samples=samples, issue=' '.join(problems))
    return result
