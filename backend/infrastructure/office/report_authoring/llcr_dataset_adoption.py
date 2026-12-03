"""Identify retained LLCR measurements and their Appendix A statistics in a returned Word file."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
import re

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from backend.application.report_authoring.llcr_projection import dataset_sha256, entry_id
from backend.infrastructure.office import test_report_document_gateway as gateway


def _name(digest, kind, key):
    identity = json.dumps([digest, kind, key], ensure_ascii=False).encode()
    prefix = 'CLlr' if kind == 'step' else 'CLla'
    return prefix + sha256(identity).hexdigest()[:32]


def _stage(value):
    """A record labelled Final LLCR can have a separate Final ΔR summary."""
    label = re.sub(r'\bLLCR\b|[Δ∆]\s*R|\bdelta\s*r\b', '', value, flags=re.I)
    return ' '.join(label.casefold().split())


def _key(group, stage):
    return gateway._report_group_key(group), gateway._appendix_stage_label(stage).casefold()


def _matches(document, dataset):
    by_group = gateway._result_tables_by_group(document)
    matched = {}
    for entry in dataset.payload.entries:
        rows = [
            row for table in by_group.get(gateway._report_group_key(entry.group_label), ())
            for row in table.rows[1:]
            if len(row.cells) == 6
            and gateway._normalized(row.cells[0].text) == gateway._normalized(entry.matrix_step_token)
            and gateway.is_llcr_test_item(row.cells[1].text)
            and gateway._normalized(row.cells[2].text) == gateway._normalized(entry.requirement)
        ]
        matched[entry.result_id] = rows[0] if len(rows) == 1 else None
    return matched


def _appendix(document, dataset):
    expected = gateway._appendix_a_values(gateway._llcr_summary_rows(dataset))
    expected_rows = {_key(group, stage): values for group, stage, *values in expected[2:]}
    rows = defaultdict(list)
    try:
        _, table = gateway._appendix_a_region(document)
    except ValueError:
        table = None
    if table is not None:
        table_rows = list(table.rows)
        headers = tuple(tuple(c.text for c in row.cells) for row in table_rows[:2])
        if headers == expected[:2]:
            data_rows = table_rows[2:]
        elif headers and headers[0] == ('', '', 'Min', 'Max', 'Avg', 'Stdev'):
            data_rows = table_rows[1:]
        else:
            data_rows = []
        for row in data_rows:
            if len(row.cells) == 6:
                rows[_key(row.cells[0].text, row.cells[1].text)].append(row)
    return expected_rows, rows


def _names(paragraph):
    return paragraph._p.xpath('.//w:bookmarkStart/@w:name')


def stamp(document, dataset):
    """The writer has validated the visible cells. Add only zero-width bookmarks."""
    digest = dataset_sha256(dataset)
    targets = [
        (_name(digest, 'step', result_id), row.cells[0].paragraphs[0])
        for result_id, row in _matches(document, dataset).items() if row is not None
    ]
    expected, actual = _appendix(document, dataset)
    for key in expected:
        rows = actual.get(key, [])
        if len(rows) == 1:
            targets.append((_name(digest, 'summary', key), rows[0].cells[2].paragraphs[0]))

    used_ids = document.element.xpath('//w:bookmarkStart/@w:id | //w:bookmarkEnd/@w:id')
    next_id = max((int(value) for value in used_ids if value.isdigit()), default=0)
    changed = False
    for name, paragraph in targets:
        if name in _names(paragraph):
            continue
        # Only replace our older measurement bookmark at this particular location.
        node = paragraph._p
        for old in list(node.xpath('./w:bookmarkStart')):
            if re.fullmatch(r'CLl[ra][a-f0-9]{32}', old.get(qn('w:name'), '')):
                for end in node.xpath('./w:bookmarkEnd'):
                    if end.get(qn('w:id')) == old.get(qn('w:id')):
                        node.remove(end)
                node.remove(old)
        changed = True
        next_id += 1
        start, end = OxmlElement('w:bookmarkStart'), OxmlElement('w:bookmarkEnd')
        start.set(qn('w:id'), str(next_id))
        start.set(qn('w:name'), name)
        end.set(qn('w:id'), str(next_id))
        node.extend([start, end])
    return changed


def inspect(readable, dataset, *, retained_entry_ids=None):
    document = Document(readable)
    digest = dataset_sha256(dataset)
    counts = Counter(document.element.xpath('//w:bookmarkStart/@w:name'))
    matches = _matches(document, dataset)
    expected, actual = _appendix(document, dataset)

    def bookmarked(paragraph, marker):
        return counts[marker] == 1 and marker in _names(paragraph)

    summary_issues = defaultdict(list)
    for key, values in expected.items():
        rows = actual.get(key, [])
        label = f'Appendix A Group {key[0]} / {key[1]}'
        if len(rows) != 1:
            summary_issues[key].append(f'{label}: summary row identity needs review.')
            continue
        cells = rows[0].cells
        # Exact retained bytes prove the summary for surviving steps. Each step
        # still requires its own identity and every displayed statistic below.
        if not retained_entry_ids and not bookmarked(cells[2].paragraphs[0], _name(digest, 'summary', key)):
            summary_issues[key].append(f'{label}: summary row identity needs review.')
        for field, expected_value, cell in zip(('Min', 'Max', 'Avg', 'Stdev'), values, cells[2:], strict=True):
            if cell.text != expected_value:
                summary_issues[key].append(f'{label} / {field}: expected {expected_value}; found {cell.text}.')

    extra = set(actual) - set(expected)
    entries, represented = [], set()
    for entry in dataset.payload.entries:
        group = gateway._report_group_key(entry.group_label)
        candidates = [key for key in expected if key[0] == group]
        own = [key for key in candidates if _stage(key[1]) == _stage(entry.stage_label)]
        represented.update(own)
        issues = []
        row = matches[entry.result_id]
        label = f'Group {entry.group_label} / Step {entry.matrix_step_token}'
        linked = False
        if row is None:
            issues.append(f'{label}: the LLCR test and requirement do not identify a unique Word result row.')
        else:
            linked = (entry_id(dataset, entry) in retained_entry_ids if retained_entry_ids is not None
                      else bookmarked(row.cells[0].paragraphs[0], _name(digest, 'step', entry.result_id)))
            if not linked:
                issues.append(f'{label}: no verified link to the retained dataset revision. Locate the Word row.')
            for column, field, value in ((4, 'Result', gateway._llcr_report_result(entry)),
                                         (5, 'Comment', gateway._llcr_report_comment(entry))):
                actual_value = row.cells[column].text
                if gateway._normalized(actual_value) != gateway._normalized(value):
                    issues.append(f'{label} / {field}: expected {value!r}; found {actual_value!r}.')
        if len(own) != 1:
            # Ambiguous historical stage names require the entire group's summary to agree.
            own = candidates
        if not own or any(key[0] == group for key in extra):
            issues.append(f'Appendix A Group {entry.group_label} has missing or unassigned summary rows.')
        for key in own:
            issues.extend(summary_issues.get(key, []))
        entries.append({'result_id': entry_id(dataset, entry), 'group': group, 'linked': linked, 'issues': issues})

    # An issue on an unmatched stage still belongs to its Group, if available.
    orphan_issues = []
    for key, messages in summary_issues.items():
        if key in represented:
            continue
        group_entries = [item for item in entries if item['group'] == key[0]]
        if group_entries:
            for item in group_entries:
                item['issues'].extend(msg for msg in messages if msg not in item['issues'])
        else:
            orphan_issues.extend(messages)
    if any(all(item['group'] != key[0] for item in entries) for key in extra):
        orphan_issues.append('Appendix A contains an unassigned Group.')
    anchored = any(counts[_name(digest, 'step', entry.result_id)] for entry in dataset.payload.entries)
    return {'dataset_id': dataset.dataset_id, 'sha256': digest, 'rows': entries,
            'appendix_issues': orphan_issues, 'anchored': anchored}
