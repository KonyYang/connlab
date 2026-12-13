"""Read just the two narrative chapters of an operator-selected historical report."""
from io import BytesIO
import re
from zipfile import ZipFile

from lxml import etree

from backend.infrastructure.files.report_authoring_assets import _inspect_office, readable_word_bytes
from .chapters import _directory, _heading, _root
from .narrative import accepted_text, historical_paragraphs
from .word_copy import NS


PROJECT = re.compile(r'\bDL-\d{4}-\d\d-\d{3}(?:[AB](?![A-Z]))?', re.I)


def _header(archive):
    names = [n for n in archive.namelist() if re.fullmatch(r'word/header\d+\.xml', n)]
    headers = (etree.fromstring(archive.read(n), parser=etree.XMLParser(resolve_entities=False, no_network=True))
               for n in names)
    header = '\n'.join(accepted_text(p) for part in headers for p in part.iterfind('.//w:p', NS))
    projects = sorted(set(key.upper() for key in PROJECT.findall(header)))
    kind = ('Customer' if re.search(r'customer\s+test\s+report', header, re.I)
            else 'Internal' if re.search(r'laboratory\s+test\s+report', header, re.I) else '')
    rev = re.search(r'DL-\d{4}-\d\d-\d{3}(?:[A-Z]|-?CR)?[ \t]+Rev[. _-]+([a-z0-9]{1,3})\b', header, re.I)
    return dict(project=projects[0] if len(projects) == 1 else '', edition=kind,
                revision=rev[1].upper() if rev else '')


def _physical_paragraphs(body, chapter):
    paragraphs = []
    for block in chapter['blocks']:
        if block['kind'] == 'paragraph':
            for source in block.get('source_ids', [block['id']]):
                if not source.startswith('after-'):
                    text = accepted_text(body[int(source.partition('-')[0])])
                    if text.strip():
                        paragraphs.append(dict(id=source, text=text))
    return paragraphs


def read_history(content):
    # Inspect structure before parsing any payload. Never extract or open an embedded attachment.
    with readable_word_bytes(content) as data:
        _inspect_office(data, '.docx', 'evidence', '')
        with ZipFile(BytesIO(data)) as archive:
            body = _root(archive).find('w:body', NS)
            identity = _header(archive)
    if body is None:
        return None
    headings = {}
    for index, node in enumerate(body):
        heading = _heading(node)
        if heading:
            headings.setdefault(heading[0], index)
            if heading[0] == 6:
                break
    if not (headings.get(1, -1) >= 0 and headings[1] < headings.get(2, -1) < headings.get(3, -1)):
        return None
    if 6 not in headings and not identity['edition']:
        return None
    sections = _directory(body[:headings[3]])
    chapters = []
    for section in sections:
        n = section['number']
        if n not in (1, 2):
            continue
        blocks = section['blocks']
        paragraphs = _physical_paragraphs(body, section)
        final = '\n'.join(p.replace('\n', '\u2028') for p in historical_paragraphs(blocks)).strip()
        if len(final) > 20000 or sum(len(p['text']) for p in paragraphs) > 40000:
            raise ValueError('The chapter exceeds the supported length. Review the source in Word.')
        warnings = []
        non_empty = {p['id'] for p in paragraphs}
        if any(len(non_empty.intersection(b.get('source_ids', []))) > 1 for b in blocks):
            warnings.append('Deleted paragraph mark. Check the joined text.')
        if any(re.fullmatch(r'[.。．]+', p['text'].strip()) for p in paragraphs):
            warnings.append('Isolated punctuation removed.')
        if any(b['kind'] != 'paragraph' or not (b['editable'] or b.get('tracked') or b.get('layout_spacer'))
               for b in blocks):
            warnings.append('Protected content or table excluded. Check the source in Word.')
        if n == 2 and 6 in headings and 'met the specified requirements' in final.lower():
            if any((node.text or '').strip().lower() in {'review', 'fail', 'failed'}
                   for block in body[headings[6]+1:] for node in block.iterfind('.//w:t', NS)):
                warnings.append('Check the historical verdict against unresolved results.')
        if not final:
            warnings.append('No reusable text found.')
        if 6 not in headings or not re.search('purpose' if n == 1 else 'conclusion', section['title'], re.I):
            warnings.append('Check the source report headings.')
        chapters.append(dict(chapter=n, original=final, paragraphs=paragraphs, warnings=warnings))
    if [s['chapter'] for s in chapters] != [1, 2]:
        raise ValueError('The report needs one Purpose and one Conclusions section.')
    return dict(**identity, chapters=chapters)
