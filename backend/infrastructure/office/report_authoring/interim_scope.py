"""Read scoped Word results for conclusion drafts and Interim delivery checks."""
from collections import defaultdict
from zipfile import ZipFile
import re
from unicodedata import normalize

from lxml import etree
from backend.application.report_authoring.matrix_evidence import word_step
from backend.domain.force_observations import observed_force_verdict
from backend.domain.force_semantics import force_directions
from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway
from backend.infrastructure.office.report_authoring.chapters import W, _heading, _plain, _value
from backend.infrastructure.office.report_authoring.electrical_manual_word import DWV_OBSERVATION
from backend.infrastructure.office.report_authoring.results_document import _headers
from backend.infrastructure.office.report_authoring.word_copy import NS, text


def normalized(value):
    return ' '.join(value.casefold().split())


_INCOMPLETE = re.compile(r'(?:[-–—/\s]*|pending|not tested|not started|to be tested|on[- ]?going|in progress)\.?', re.I)


_GROUP_HEADING = re.compile(r'(?:\d+(?:\.\d+)*[.)]?\s+)?Group\s+(.+?)\s+Test Results', re.I)


def _document_body(path):
    with ProtectedWordPackageGateway().readable_copy(path) as readable, ZipFile(readable) as archive:
        info = archive.getinfo('word/document.xml')
        if info.file_size > 64 * 1024 * 1024:
            raise ValueError('Word scope exceeds the readable document size.')
        root = etree.fromstring(archive.read(info), parser=etree.XMLParser(resolve_entities=False, no_network=True))
    return root.find('w:body', NS)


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


_WORD_STATUSES = {
    'pass': 'pass', 'passed': 'pass', 'fail': 'fail', 'failed': 'fail',
    'n/a': 'not_applicable', 'not applicable': 'not_applicable',
    'on-going': 'ongoing', 'ongoing': 'ongoing', 'on going': 'ongoing', 'in progress': 'ongoing',
    'failure': 'fail', 'not determined': 'pending',
}


_UNRESOLVED_RESULT = re.compile(
    r'\b(?:pass(?:ed)?|fail(?:ed)?|pending|on[ -]?going|in progress|incomplete|'
    r'not (?:yet )?(?:completed?|tested|started|determined)|to be tested)\b')
_PLACEHOLDER = re.compile(
    r'\b(?:t[\s._‐–—-]*b[\s._‐–—-]*[cd]|to[\s_‐–—-]+be[\s_‐–—-]+'
    r'(?:confirmed|determined|defined|decided|verified|tested|assigned)|'
    r'awaiting (?:confirmation|results?)|not (?:yet )?(?:confirmed|available|performed|conducted|measured|recorded)|'
    r'no (?:results?|data|observations? recorded)|unconfirmed|unknown)\b'
    r'|待确认|待定|待测|未完成|未测试|未确认|[≤≥=<>]\s*_|_{2,}')
_DEFECT = (r'(?:failures?|damage[ds]?|detriment|cracks?|cracked|(?:insulation )?breakdowns?|'
           r'flash[- ]?overs?|arc[- ]?overs?|arcing|defects?|deformation|corrosion|'
           r'scratches|scratched|fractures?|abnormalities|broken)')
# A comma can introduce a separate adverse observation. Only consume it as a
# list separator in the established DWV wording, followed by a clause boundary.
_ABSENT_DEFECT = re.compile(
    rf'\b(?:{DWV_OBSERVATION})(?=\s*[,;.]|$)'
    r'|\b(?:no|without)\s+(?:any )?(?:(?:signs?|evidence) of )?(?:(?:visible|obvious|mechanical|physical)\s+)*'
    + _DEFECT + r'(?:\s*(?:/|\band\b|\bor\b)\s*' + _DEFECT + r')*\b'
    r'|\b' + _DEFECT + r' (?:was |were |is |are |did )?not (?:observed|detected|found|present|seen|occur)\b'
    r'|(?:未见|未发现|未发生|没有|未|无)(?:击穿|闪络|损伤|裂纹|异常)', re.I)
_ADVERSE_RESULT = re.compile(
    r'\b(?:' + _DEFECT + r'|n\.?g|(?:did|does|do) not (?:meet|satisfy|comply)|not (?:ok|met|acceptable|compliant)|'
    r'out of (?:spec(?:ification)?|tolerance|range)|below minimum|above maximum|exceeds? (?:the )?limit)\b'
    r'|不合格|不符合|未通过|超标|击穿|闪络|损伤|裂纹|异常')


def _simple_cell_lines(cell):
    paragraphs = cell.findall('w:p', NS)
    if (not paragraphs or any(child.tag not in {W+'p', W+'tcPr'} for child in cell)
            or not all(_plain(p) for p in paragraphs)
            or cell.xpath('.//w:ins | .//w:del | .//w:vanish | .//w:strike | .//w:dstrike', namespaces=NS)):
        return None
    return [value for p in paragraphs for line in _value(p).splitlines() if (value := normalized(line))]


def _word_outcome(result, comment):
    if result is None or comment is None or len(comment) > 1:
        return None
    # Old initial drafts could contain a literal Pass next to an empty field
    # or a threshold placeholder. Neither is an observed project result.
    if _PLACEHOLDER.search(normalize('NFKC', ' '.join(result))):
        return None
    statuses = set()
    observations = []
    for field, lines in (('result', result), ('comment', comment)):
        for line in lines:
            value = normalize('NFKC', line).rstrip('.。').replace('‐', '-')
            if re.fullmatch(r'[-–—/\s]*', value):
                continue
            status = value.strip('[]() .!。:;')
            if status == 'n.a':
                status = 'n/a'
            if status in _WORD_STATUSES:
                statuses.add(_WORD_STATUSES[status])
            elif field == 'comment' or _UNRESOLVED_RESULT.search(value):
                return None
            else:
                observations.append(value)
    if len(statuses) != 1 or 'pending' in statuses:
        return None
    outcome = statuses.pop()
    observed = '; '.join(observations)
    remaining, absent = _ABSENT_DEFECT.subn(' ', observed)
    adverse = _ADVERSE_RESULT.search(remaining)
    if outcome == 'pass' and (not any(c.isalnum() for c in observed) or adverse):
        return None
    if outcome == 'fail' and absent and not adverse:
        return None
    return outcome


def _historical_table_rows(table):
    headers = _headers(table)
    step_cols = [i for i, h in enumerate(headers) if re.sub(r'[^a-z]', '', h) in {'step', 'stepno', 'no'}]
    item_cols = [i for i, h in enumerate(headers) if h in {'test item', 'test'}]
    requirement_cols = [i for i, h in enumerate(headers) if h in {'requirement', 'requirements'}]
    if len(step_cols) != 1 or len(item_cols) > 1 or headers.count('result') != 1 or headers.count('comment') != 1:
        return
    for row in table.findall('w:tr', NS)[1:]:
        cells = row.findall('w:tc', NS)
        if step_cols[0] >= len(cells):
            continue
        token = normalized(text(cells[step_cols[0]]))
        if (len(cells) != len(headers) or _simple_cell_lines(cells[step_cols[0]]) != [token]
                or row.xpath('./w:tc/w:tcPr/w:gridSpan[@w:val!="1"] | ./w:tc/w:tcPr/w:vMerge', namespaces=NS)):
            yield token, None, None
            continue
        if item_cols:
            item = _simple_cell_lines(cells[item_cols[0]])
            if not item:
                yield token, None, None
                continue
            item = ' '.join(item)
        else:
            item = ''
        limits = _simple_cell_lines(cells[requirement_cols[0]]) if requirement_cols else []
        if len(requirement_cols) > 1:
            limits = None
        yield token, item, (_simple_cell_lines(cells[headers.index('result')]),
                            _simple_cell_lines(cells[headers.index('comment')]), limits)


def _matched_outcome(row, fields, initial_draft):
    result, comment, limits = fields
    outcome = _word_outcome(result, comment)
    if initial_draft and outcome == 'pass':
        # Old drafts copied the requirement as the observation, without any measurement.
        observed = ' '.join(result)
        if limits is None or observed == 'no detriment' or observed == ' '.join(limits):
            return None
    required = force_directions(row['test_item'])
    if len(required) > 1 and outcome in {'pass', 'fail'}:
        if observed_force_verdict(required, result, limits or []).lower() != outcome:
            return None
    return outcome


def historical_step_outcomes(path, matrix_rows):
    """Map explicit verdicts in unique Chapter 6 rows to the full Matrix step identities."""
    chapter, group, chapter_count = None, '', 0
    named_groups = False
    locations = defaultdict(list)
    body = _document_body(path)
    initial_draft = any(normalized(text(p)) == 'initial draft - not released'
                        for p in body.iter(W+'p'))
    for block in body:
        if block.tag == W+'p':
            title = text(block).strip()
            group_heading = _GROUP_HEADING.match(title)
            if chapter == 6 and group_heading:
                # A qualified or unfamiliar Group heading still ends the previous Group.
                group = group_heading[1] if group_heading.end() == len(title) else ''
                named_groups = True
            elif heading := _heading(block):
                chapter, group = heading[0], ''
                chapter_count += chapter == 6
            continue
        if chapter == 6:
            tables = [block] if block.tag == W+'tbl' else block.xpath('./w:sdtContent/w:tbl', namespaces=NS)
            for table in tables:
                for token, item, fields in _historical_table_rows(table):
                    locations[word_step(group, token)].append((item, fields))
    if chapter_count != 1:
        return {}

    by_location = defaultdict(list)
    groups = defaultdict(set)
    for row in matrix_rows:
        label, token = word_step(row['group_label'], row['step_token'])
        groups[label].add(row['group_id'])
        by_location[label, token].append(row)

    outcomes = {}
    for (label, token), records in locations.items():
        if not label and len(groups) == 1 and not named_groups:
            label = next(iter(groups))
        if not label or len(groups.get(label, ())) != 1 or len(records) != 1:
            continue
        item, fields = records[0]
        candidates = by_location.get((label, token), ())
        if item:
            candidates = [row for row in candidates if normalized(row['test_item']) == item]
        if fields and len(candidates) == 1:
            row = candidates[0]
            if outcome := _matched_outcome(row, fields, initial_draft):
                outcomes[row['group_id'], row['row_id'], row['step_token']] = outcome
    return outcomes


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
    for block in _document_body(path):
        value = text(block).strip()
        if block.tag == '{' + NS['w'] + '}p':
            heading = _heading(block)
            group_heading = _GROUP_HEADING.fullmatch(value)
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
