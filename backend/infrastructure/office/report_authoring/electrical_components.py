"""Render independently reviewed workbook quantities into one step result cell."""
import re
from copy import deepcopy
from hashlib import sha256
from zipfile import ZipFile
from lxml import etree
from backend.domain.electrical_workbook_blocks import component_key, step_families
from backend.domain.force_semantics import force_directions
from backend.infrastructure.office.report_authoring.electrical_manual_word import existing_paragraph, split_dwv_note
from backend.infrastructure.office.report_authoring.word_copy import NS, text

W = '{' + NS['w'] + '}'
OUTCOMES = {'pass':'P', 'fail':'F', 'pending':'U', 'not_applicable':'A'}


def _prefix(key):
    return 'CE' + sha256(key.encode()).hexdigest()[:5]


def markers(cell, key=None):
    prefix = _prefix(key) if key else r'CE[a-f0-9]{5}'
    return [m for m in cell.xpath('.//w:bookmarkStart/@w:name', namespaces=NS)
            if re.fullmatch(prefix + r'[PFUA][a-f0-9]{32}', m)]


def region_alias(result):
    target = result['target']
    return f"Group {target['group_label']} / Step {target['step_token']} / {component_key(result)}"


def _prior_region(root, result, cell, tables):
    key = component_key(result)
    candidates = markers(cell, key)
    if len(candidates) > 1:
        raise ValueError('Duplicate Word markers identify this measurement. Review the result cell.')
    if candidates:
        old_id = candidates[0][8:]
        regions = root.xpath('//w:sdt[w:sdtPr/w:tag/@w:val=$tag]', namespaces=NS,
                             tag='connlab-report-result:'+old_id)
    else:
        regions = root.xpath('//w:sdt[w:sdtPr/w:alias/@w:val=$alias and starts-with(w:sdtPr/w:tag/@w:val, "connlab-report-result:")]', namespaces=NS, alias=region_alias(result))
        if not regions:
            return None
    if len(regions) != 1:
        raise ValueError('The source appendix for this Word measurement changed. Review the retained copy.')
    matches = [i for i,(table, _) in enumerate(tables) if regions[0] in table.iterancestors()]
    if len(matches) != 1:
        raise ValueError('Select the unique appendix for the revised measurement.')
    return matches[0]


def existing_appendix(root, result, cell, tables, requested):
    if not component_key(result):
        return requested, None
    prior = _prior_region(root, result, cell, tables)
    if prior is None:
        return requested, None
    if requested is not None and requested != prior:
        raise ValueError('Replace the previous appendix for this measurement component.')
    return prior, text(tables[prior][1])


def complementary(first, second):
    a, b = component_key(first['result']), component_key(second['result'])
    unscoped_overlap = 'llcr' in {a, b} and (a.startswith('llcr:') or b.startswith('llcr:'))
    if not a or not b or a == b or unscoped_overlap:
        return False
    return first['writes'][0] is second['writes'][0]


def overlaps(first, second, predicate):
    left, right = first['writes'], second['writes']
    if complementary(first, second):
        left, right = left[2:], right[2:]
    return any(predicate(a,b) for a in left for b in right)


def dwv_paragraph_text(paragraph, displayed):
    note, _ = split_dwv_note(text(paragraph))
    return note.rstrip() + ' ' + displayed if note else displayed


def preview_dwv_cell(cell, paragraph, displayed):
    lines = [dwv_paragraph_text(child, displayed) if child is paragraph else text(child)
             for child in cell]
    if paragraph is None:
        lines.append(displayed)
    return '\n'.join(line for line in lines if line.strip())


def write_measurement_paragraph(cell, paragraph, displayed, *, dwv):
    from backend.infrastructure.office.report_authoring.results_document import node, set_text
    if paragraph is None:
        paragraph = node('p')
        prototype = cell.find('w:p/w:pPr', NS)
        if prototype is not None:
            properties = node('pPr')
            for prop in prototype:
                if prop.tag in {W+'pStyle', W+'spacing', W+'jc', W+'rPr'} and not any(
                        t.tag in {W+'ins', W+'del', W+'rPrChange'} for t in prop.iter()):
                    properties.append(deepcopy(prop))
            paragraph.append(properties)
        cell.append(paragraph)
    set_text(paragraph, dwv_paragraph_text(paragraph, displayed) if dwv else displayed)
    return paragraph


def _retire_marker(root, paragraph, key):
    """Retire exactly the application's old marker, never a user's bookmark."""
    if paragraph is None or not markers(paragraph, key):
        return
    starts = paragraph.findall('w:bookmarkStart', NS)
    ends = paragraph.findall('w:bookmarkEnd', NS)
    if len(starts) == len(ends) == 1:
        ident = starts[0].get(W+'id', '')
        if (ident.isdigit() and ends[0].get(W+'id') == ident
                and starts[0].get(W+'name') in markers(paragraph, key)
                and all(len(root.findall(f'.//w:{tag}[@w:id="{ident}"]', NS)) == 1
                        for tag in ('bookmarkStart', 'bookmarkEnd'))):
            paragraph.remove(starts[0])
            paragraph.remove(ends[0])
            return
    raise ValueError('Review the measurement bookmarks in Word before updating this paragraph.')


def render(root, result, cell, comment, displayed, *, force_grade=None):
    from backend.infrastructure.office.report_authoring.results_document import node
    key = component_key(result)
    prefix = _prefix(key)
    paragraph = existing_paragraph(result, cell, markers)
    _retire_marker(root, paragraph, key)
    owned = write_measurement_paragraph(cell, paragraph, displayed, dwv=key == 'dwv')
    ids = [int(n) for n in root.xpath('//w:bookmarkStart/@w:id', namespaces=NS) if n.isdigit()]
    start, end = node('bookmarkStart'), node('bookmarkEnd')
    number = str(max(ids, default=0) + 1)
    start.set(W+'id', number)
    start.set(W+'name', prefix + OUTCOMES[result['outcome']] + result['result_id'])
    end.set(W+'id', number)
    owned.extend([start, end])
    ids = markers(cell)
    grades = {m[7] for m in ids}
    required = (step_families(result['target']) & {'ir','dwv'}) | set(result.get('profile', {}).get('required_components', ()))
    complete = all(any(m.startswith(_prefix(k)) for m in ids) for k in required)
    grade = 'Pending' if not complete else 'Fail' if 'F' in grades else 'Pending' if 'U' in grades else 'Pass' if 'P' in grades else 'N/A'
    from backend.infrastructure.office.report_authoring.word_verdicts import write
    write(comment, force_grade or grade, result.get('profile', {}).get('word_verdict_decision'))


def inspect(protected, path, results):
    from backend.infrastructure.office.report_authoring.results_document import _parts, _headers, summary, measurement_table
    if not results:
        return []
    with protected.readable_copy(path) as readable, ZipFile(readable) as doc:
        root = etree.fromstring(doc.read('word/document.xml'))
        entries = []
        for result in results:
            rid, key = result['result_id'], component_key(result)
            tables, rows, _ = _parts(root, result)
            owned = root.xpath('//w:sdt[w:sdtPr/w:tag/@w:val=$tag]', namespaces=NS, tag='connlab-report-result:'+rid)
            if not owned:
                continue
            actual = ''
            if len(rows) == 1:
                indexed = rows[0]
                table = tables[indexed['table_index']][0]
                cell = table.findall('w:tr', NS)[indexed['row_index']].findall('w:tc', NS)[_headers(table).index('result')]
                expected = summary(result)
                exact = [p for p in cell.findall('w:p', NS) if text(p) == expected]
                anchored = [p for p in cell.findall('w:p', NS) if any(m[8:] == rid for m in markers(p, key))]
                paragraph = anchored[0] if len(anchored) == 1 else exact[0] if len(exact) == 1 else None
                if paragraph is None:
                    unknown = [p for p in cell.findall('w:p', NS) if not markers(p)]
                    paragraph = unknown[0] if len(unknown) == 1 else None
                actual = text(paragraph) if paragraph is not None else text(cell)
                if key in {'mating', 'unmating'} and (directions := force_directions(actual)) and key not in directions:
                    actual = ''
                if key == 'dwv' and paragraph is not None:
                    actual = split_dwv_note(actual)[1]
            expected = summary(result)
            def table_values(table):
                return [[text(cell) for cell in row.findall('w:tc', NS)] for row in table.findall('w:tr', NS)]
            appendix_tables = owned[0].xpath('./w:sdtContent/w:tbl', namespaces=NS) if len(owned) == 1 else []
            if (actual or key not in {'mating', 'unmating'}) and (
                    len(appendix_tables) != 1 or table_values(appendix_tables[0]) != table_values(measurement_table(result))):
                actual += ' (source appendix differs)'
            data = result['data']
            entries.append({'result_id':rid, 'direction':key, 'expected':expected, 'actual':actual,
                            'source_cell':data.get('sheet_name', result['profile'].get('sheet_name',''))+'!'+result['profile'].get('anchor',''),
                            'matches':actual == expected and len(rows) == 1})
        return entries
