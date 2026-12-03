"""Locate and compare the two force readings independently in a Group result row."""
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile
import re
import json
from lxml import etree

from backend.infrastructure.office.report_authoring.results_document import NS, node, text, _parts, _headers, set_text

from backend.infrastructure.office.report_authoring.force_word_fields import locate

W = '{' + NS['w'] + '}'


def _normal(value):
    return ' '.join(value.split())


def _row(root, result):
    tables, matches, _ = _parts(root, result)
    if len(matches) != 1:
        return None
    match = matches[0]
    direction = result['data']['force_component']
    force_label = match['test_item']
    is_unmating = re.search(r'un[\s-]*mating|withdraw|unplug|拔出', force_label, re.I)
    is_mating = re.search(r'\bmating\b|insert|插入', re.sub(r'un[\s-]*mating', '', force_label, flags=re.I), re.I)
    if not (is_mating if direction == 'mating' else is_unmating):
        return None
    table = tables[match['table_index']][0]
    cells = table.findall('w:tr', NS)[match['row_index']].findall('w:tc', NS)
    headers = _headers(table)
    step = next(i for i, header in enumerate(headers) if re.sub(r'[^a-z]', '', header) in {'step','stepno','no'})
    return cells[step], cells[headers.index('result')], cells[headers.index('comment')]


def _marker(result):
    direction = 'M' if result['data']['force_component'] == 'mating' else 'U'
    verdict = 'P' if result['outcome'] == 'pass' else 'F'
    return 'CL' + direction + verdict + '_' + result['result_id']


def _manifest(package):
    if 'word/settings.xml' not in package.namelist():
        return None, {}
    settings = etree.fromstring(package.read('word/settings.xml'))
    stored = settings.xpath('./w:docVars/w:docVar[@w:name="ConnLabStepForces"]/@w:val', namespaces=NS)
    try:
        data = json.loads(stored[0]) if len(stored) == 1 else {}
    except ValueError:
        data = {}
    return settings, data if isinstance(data, dict) else {}


def _key(result):
    target = result['target']
    return json.dumps([target['group_label'], target['step_token'], result['data']['force_component']], ensure_ascii=True)


def _persist(settings, manifest):
    variables = settings.find('w:docVars', NS)
    if variables is None:
        variables = node('docVars')
        # docVars precedes revision IDs, math and compatibility-extension settings.
        later = next((c for c in settings if etree.QName(c).localname in
                      {'rsids','mathPr','uiCompat97To2003','attachedSchema','themeFontLang','clrSchemeMapping','shapeDefaults'}), None)
        settings.insert(settings.index(later) if later is not None else len(settings), variables)
    names = variables.xpath('./w:docVar[@w:name="ConnLabStepForces"]', namespaces=NS)
    item = names[0] if names else node('docVar')
    if not names:
        variables.append(item)
    item.set(W+'name', 'ConnLabStepForces')
    item.set(W+'val', json.dumps(manifest, separators=(',',':'), sort_keys=True))


def retire_force_links(document, steps):
    """Removing visible bookmarks alone leaves a second ownership marker in Word settings."""
    from backend.application.report_authoring.matrix_evidence import word_step

    variables = document.settings.element.xpath('./w:docVars/w:docVar[@w:name="ConnLabStepForces"]')
    for variable in variables:
        try:
            manifest = json.loads(variable.get(W+'val', ''))
            if not isinstance(manifest, dict):
                raise ValueError
            retained = {}
            for key, value in manifest.items():
                group, token, _ = json.loads(key)
                if word_step(group, token) not in steps:
                    retained[key] = value
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("The Word force result links are malformed. Review the working copy before replacing rows.") from exc
        if retained != manifest:
            variable.set(W+'val', json.dumps(retained, separators=(',', ':'), sort_keys=True))


def _check(root, results, manifest):
    assessments = []
    for result in results:
        cells = _row(root, result)
        owned = manifest.get(_key(result)) == result['result_id']
        if cells is None:
            if not owned:
                continue
            actual = ''
        else:
            identity, cell, _ = cells
            if not owned and _marker(result) not in identity.xpath('.//w:bookmarkStart/@w:name', namespaces=NS):
                continue
            try:
                field = locate(cell, result)
                actual = field.value if field is not None else text(cell)
            except ValueError:
                actual = text(cell)
        data = result['data']
        expected = data['display']
        assessments.append({'result_id': result['result_id'], 'direction': data['force_component'],
            'expected': expected, 'actual': actual, 'source_cell': data['sheet_name']+'!'+data['source_cell'],
            'matches': _normal(actual) == _normal(expected)})
    return assessments


def inspect_force(protected, source, results):
    if not results:
        return []
    with protected.readable_copy(source) as readable, ZipFile(readable) as package:
        return _check(etree.fromstring(package.read('word/document.xml')), results, _manifest(package)[1])


def write_force(protected, source, output, results):
    with protected.readable_copy(source) as readable, ZipFile(readable) as package:
        root = etree.fromstring(package.read('word/document.xml'))
        settings, manifest = _manifest(package)
        ids = [int(n) for n in root.xpath('//w:bookmarkStart/@w:id', namespaces=NS) if n.isdigit()]
        bookmark_id = max(ids, default=0)
        for result in results:
            cells = _row(root, result)
            if cells is None:
                raise ValueError('The Group and Step must identify one result row in the current report.')
            identity, cell, comment = cells
            data = result['data']
            field = locate(cell, result)
            if field is not None:
                field.replace(data['display'])
            else:
                paragraphs = cell.findall('w:p', NS)
                paragraph = next((p for p in paragraphs if not text(p).strip()), None)
                if paragraph is None:
                    paragraph = node('p')
                    properties = paragraphs[-1].find('w:pPr', NS) if paragraphs else None
                    if properties is not None:
                        paragraph.append(deepcopy(properties))
                    cell.append(paragraph)
                set_text(paragraph, data['display'])
            manifest[_key(result)] = result['result_id']
            anchor = identity.find('w:p', NS)
            prefix = _marker(result)[:3]
            for start in list(anchor.findall('w:bookmarkStart', NS)):
                if re.fullmatch(prefix + '[PF]_[a-f0-9]{32}', start.get(W+'name', '')):
                    old = start.get(W+'id')
                    for end in anchor.findall('w:bookmarkEnd', NS):
                        if end.get(W+'id') == old:
                            anchor.remove(end)
                    anchor.remove(start)
            bookmark_id += 1
            start, end = node('bookmarkStart'), node('bookmarkEnd')
            start.set(W+'id', str(bookmark_id))
            start.set(W+'name', _marker(result))
            end.set(W+'id', str(bookmark_id))
            anchor.extend([start, end])
            # Only claim an overall outcome when all required directions are present.
            applied_names = identity.xpath('.//w:bookmarkStart/@w:name', namespaces=NS)
            force_markers = [m for m in applied_names if re.fullmatch(r'CL[MU][PF]_[a-f0-9]{32}', m)]
            overall = 'Fail' if any(m[3] == 'F' for m in force_markers) else 'Pass'
            required = {'M', 'U'} if re.search(r'\bmating\b.*un[\s/-]*mating', result['target']['test_item'], re.I) else {_marker(result)[2]}
            from backend.infrastructure.office.report_authoring.word_verdicts import write
            write(comment, overall if required <= {m[2] for m in force_markers} else 'Pending', result.get('profile', {}).get('word_verdict_decision'))
        if settings is not None:
            _persist(settings, manifest)
        buffer = BytesIO()
        with ZipFile(buffer, 'w') as updated:
            for part in package.infolist():
                content = etree.tostring(root, encoding='UTF-8', xml_declaration=True, standalone=True) if part.filename == 'word/document.xml' else package.read(part)
                if part.filename == 'word/settings.xml':
                    content = etree.tostring(settings, encoding='UTF-8', xml_declaration=True, standalone=True)
                updated.writestr(part, content)
    protection = protected.stage_editable_copy(source, output)
    output.write_bytes(buffer.getvalue())
    protected.restore_password_protection(output, protection)
