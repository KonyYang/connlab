"""Known result-table header variants and unlabelled single-group Chapter 6."""
import re
from backend.infrastructure.office.report_authoring.word_copy import NS, text


def normalize_result_headers(headers):
    aliases = {'recorded result': 'result', 'recordedresult': 'result', 'verdict': 'comment'}
    return [aliases.get(' '.join(h.split()), h) for h in headers]


def single_group_result_rows(root, result, tables):
    target = result['target']
    group = result.get('profile', {}).get('single_group_label')
    if not group or group != target['group_label']:
        return []
    body = root.find('w:body', NS)
    in_section = False
    candidates = []
    indices = {table: i for i, (table, _) in enumerate(tables)}
    for block in body:
        if block.tag == f'{{{NS["w"]}}}p':
            label = ' '.join(text(block).split())
            if re.fullmatch(r'(?:6[.)]?\s+)?test results', label, re.I):
                in_section = True
            elif in_section and re.fullmatch(r'Group\s+.+?\s+Test Results', label, re.I):
                # Explicit group headings are resolved by the grouped layout. An
                # unlabelled table before that heading is not evidence of its group.
                return []
            elif re.match(r'^(?:Appendix\b|[1-9]\d*[.)]\s+\S)', label, re.I):
                in_section = False
            continue
        if not in_section:
            continue
        nested = [block] if block in indices else block.xpath('./w:sdtContent/w:tbl', namespaces=NS)
        for table in nested:
            if table not in indices:
                continue
            rows = table.findall('w:tr', NS)
            if not rows:
                continue
            headers = [text(c).strip().casefold() for c in rows[0].findall('w:tc', NS)]
            headers = normalize_result_headers(headers)
            if headers.count('result') != 1 or headers.count('comment') != 1:
                continue
            step_col = next((i for i,h in enumerate(headers) if h in {'step', 'step no.', 'step no', 'no.', 'no'}), None)
            item_col = next((i for i,h in enumerate(headers) if h in {'test', 'test item'}), None)
            if step_col is None or item_col is None:
                continue
            for ri, row in enumerate(rows[1:], 1):
                cells = row.findall('w:tc', NS)
                if len(cells) > max(step_col, item_col) and text(cells[step_col]).strip() == target['step_token']:
                    candidates.append({'table_index': indices[table], 'row_index': ri,
                        'step': target['step_token'], 'test_item': text(cells[item_col])})
    return candidates



def compatible_result_row(result, word_test_item):
    metric = result.get('data', {}).get('workbook_metric')
    if not metric:
        return True
    from backend.domain.electrical_workbook_blocks import step_families
    return metric in step_families({'test_item': word_test_item})
