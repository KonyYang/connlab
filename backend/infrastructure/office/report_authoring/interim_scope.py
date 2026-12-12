"""Compare the reviewed Interim Word content with the exact Matrix scope."""
from collections import defaultdict
from zipfile import ZipFile
import re

from lxml import etree
from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway
from backend.infrastructure.office.report_authoring.chapters import _heading
from backend.infrastructure.office.report_authoring.results_document import _headers
from backend.infrastructure.office.report_authoring.word_copy import NS, text


def normalized(value):
    return ' '.join(value.casefold().split())


_INCOMPLETE = re.compile(r'(?:[-–—/\s]*|pending|not tested|not started|to be tested|on[- ]?going|in progress)\.?', re.I)


def _mentions(paragraph, allowed, all_groups, partial):
    findings = []
    for label in re.findall(r'\bgroups?\s+((?:[a-z]?\d+[a-z]?|[a-z]\b)(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*)(?:[a-z]?\d+[a-z]?|[a-z]\b))*)', paragraph, re.I):
        labels = set(re.split(r'\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*', normalized(label)))
        extra = sorted(labels - allowed)
        if extra:
            findings.append(f"Chapter 2 mentions Group {', '.join(extra)} outside this scope. Align the conclusion with the selected steps.")
    if allowed != all_groups and re.search(r'\b(?:all|every)\s+(?:of\s+the\s+)?(?:test\s+)?groups?\b', paragraph, re.I):
        findings.append('Chapter 2 claims all groups in a partial Interim delivery.')
    if partial and re.search(r'\b(?:all|every)\s+(?:of\s+the\s+)?(?:applicable\s+)?(?:tests?|steps?)\b', paragraph, re.I):
        findings.append('Chapter 2 claims all tests or steps while the delivery selects only part of a Group.')
    return findings


def interim_word_issues(path, matrix_rows, scope):
    by_location = defaultdict(list)
    selected = {(s['group_id'], s['row_id'], s['step_token']) for s in scope['steps']}
    allowed_groups = {normalized(step['group_label']) for step in scope['steps']}
    all_groups = {normalized(row['group_label']) for row in matrix_rows}
    partial_groups = any(normalized(row['group_label']) in allowed_groups
        and (row['group_id'], row['row_id'], row['step_token']) not in selected for row in matrix_rows)
    has_conclusion = False
    for row in matrix_rows:
        by_location[normalized(row['group_label']), normalized(row['step_token'])].append(row)
    findings, seen = [], set()
    chapter, group = None, ''
    with ProtectedWordPackageGateway().readable_copy(path) as readable, ZipFile(readable) as archive:
        info = archive.getinfo('word/document.xml')
        if info.file_size > 64 * 1024 * 1024:
            raise ValueError('Word scope exceeds the readable document size.')
        root = etree.fromstring(archive.read(info), parser=etree.XMLParser(resolve_entities=False, no_network=True))
    for block in root.find('w:body', NS):
        value = text(block).strip()
        if block.tag == '{' + NS['w'] + '}p':
            heading = _heading(block)
            group_heading = re.fullmatch(r'(?:\d+(?:\.\d+)*[.)]?\s+)?Group\s+(.+?)\s+Test Results', value, re.I)
            if group_heading:
                chapter, group = 6, normalized(group_heading[1])
                continue
            if heading:
                chapter, group = heading[0], ''
                continue
        if chapter == 2:
            for paragraph in ([block] if block.tag == '{' + NS['w'] + '}p' else block.xpath('.//w:p', namespaces=NS)):
                wording = text(paragraph).strip()
                if wording:
                    has_conclusion = True
                    findings.extend(_mentions(wording, allowed_groups, all_groups, partial_groups))
        if chapter != 6:
            continue
        for table in ([block] if block.tag == '{' + NS['w'] + '}tbl' else block.xpath('./w:sdtContent/w:tbl', namespaces=NS)):
            headers = _headers(table)
            step_col = next((i for i, h in enumerate(headers) if re.sub(r'[^a-z]', '', h) in {'step', 'stepno', 'no'}), None)
            if step_col is None or 'result' not in headers or 'comment' not in headers:
                continue
            item_col = next((i for i, h in enumerate(headers) if h in {'test item', 'test'}), None)
            result_cols = [headers.index('result'), headers.index('comment')]
            for row in table.findall('w:tr', NS)[1:]:
                cells = row.findall('w:tc', NS)
                if len(cells) <= max(step_col, *result_cols):
                    continue
                if all(_INCOMPLETE.fullmatch(normalized(text(cells[i]))) for i in result_cols):
                    continue
                token = normalized(text(cells[step_col]))
                label = group or (next(iter(all_groups)) if len(all_groups) == 1 else '')
                candidates = by_location.get((label, token), [])
                if len(candidates) > 1 and item_col is not None and item_col < len(cells):
                    candidates = [item for item in candidates if normalized(item['test_item']) == normalized(text(cells[item_col]))]
                key = (candidates[0]['group_id'], candidates[0]['row_id'], candidates[0]['step_token']) if len(candidates) == 1 else None
                if key not in selected:
                    findings.append(f"Chapter 6 contains a result outside the selected steps or without a unique Matrix match: Group {label or '?'} / Step {token or '?'}.")
                elif key in seen:
                    findings.append(f'Chapter 6 repeats the result for Group {label} / Step {token}.')
                else:
                    seen.add(key)
    if not has_conclusion:
        findings.append('Chapter 2 has no identifiable conclusion for this Interim scope.')
    for group_id, row_id, token in sorted(selected - seen):
        label = next(step['group_label'] for step in scope['steps'] if (step['group_id'], step['row_id'], step['step_token']) == (group_id, row_id, token))
        findings.append(f'Chapter 6 has no matching populated result for Group {label} / Step {token}.')
    return list(dict.fromkeys(findings))
