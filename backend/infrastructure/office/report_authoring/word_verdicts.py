"""Read or restore only the Comment cell of one identified results row."""
from io import BytesIO
from copy import deepcopy
import re
from zipfile import ZipFile
from lxml import etree
from backend.infrastructure.office.report_authoring.results_document import NS, text, _parts, _headers, set_text, node


def _comment(root, result):
    tables, rows, _ = _parts(root, result)
    if len(rows) != 1:
        return None
    row = rows[0]
    table = tables[row['table_index']][0]
    return table.findall('w:tr', NS)[row['row_index']].findall('w:tc', NS)[_headers(table).index('comment')]


def _paragraphs(cell):
    return cell.findall('w:p', NS)


def _recognized(paragraph):
    value = text(paragraph).strip()
    return bool(re.fullmatch(r'Pass|Passed|Fail|Failed|Pending|N/A|Not applicable|Not determined', value, re.I))


def validate(cell):
    known = [p for p in _paragraphs(cell) if _recognized(p)]
    if len(known) > 1 or any(re.match(r'^(?:pass|fail|pending)\b', text(p).strip(), re.I)
                             and not _recognized(p) for p in _paragraphs(cell)):
        raise ValueError('Word contains multiple verdicts or a verdict qualified by a manual note. Review the Comment paragraphs.')


def read(cell):
    known = [p for p in _paragraphs(cell) if _recognized(p)]
    if known:
        return ' / '.join(text(p).strip() for p in known)
    return ''


def write(cell, value, decision=None):
    """Use a separate verdict paragraph and preserve engineering notes in the same cell."""
    if decision:
        if decision['expected'].casefold() != value.casefold():
            raise ValueError('The new measurements change a manually reviewed Word verdict. Restore the prior verdict before applying this update.')
        return
    known = [p for p in _paragraphs(cell) if _recognized(p)]
    if len(known) > 1:
        raise ValueError('Several verdicts appear in this Word row. Review the conflicting Comment paragraphs.')
    if known:
        paragraph = known[0]
    else:
        paragraph = next((p for p in _paragraphs(cell) if not text(p).strip()), None)
        if paragraph is None:
            if any(re.match(r'^(?:pass|fail|pending)\b', text(p).strip(), re.I) for p in _paragraphs(cell)):
                raise ValueError('A Word verdict includes a manual qualification. Separate the verdict and note before updating this row.')
            paragraph = node('p')
            previous = _paragraphs(cell)
            if previous:
                properties = previous[-1].find('w:pPr', NS)
                if properties is not None:
                    paragraph.append(deepcopy(properties))
            cell.append(paragraph)
    if text(paragraph) != value:
        set_text(paragraph, value)


def inspect(protected, path, representatives):
    with protected.readable_copy(path) as readable, ZipFile(readable) as package:
        root = etree.fromstring(package.read('word/document.xml'))
        values = {}
        for key, result in representatives.items():
            cell = _comment(root, result)
            values[key] = read(cell) if cell is not None else ''
        return values


def restore(protected, source, output, result, actual, expected):
    with protected.readable_copy(source) as readable, ZipFile(readable) as package:
        root = etree.fromstring(package.read('word/document.xml'))
        cell = _comment(root, result)
        if cell is None or read(cell) != actual:
            raise ValueError('The Word verdict row or its wording changed. Review the current working copy.')
        write(cell, expected)
        buffer = BytesIO()
        with ZipFile(buffer, 'w') as updated:
            for info in package.infolist():
                updated.writestr(info, etree.tostring(root, encoding='UTF-8', xml_declaration=True, standalone=True)
                    if info.filename == 'word/document.xml' else package.read(info))
    protection = protected.stage_editable_copy(source, output)
    output.write_bytes(buffer.getvalue())
    protected.restore_password_protection(output, protection)
