"""Read and update the visible, section-linked native Word header parts."""
from collections import defaultdict
from dataclasses import dataclass, field
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from posixpath import join, normpath
import re
from shutil import copyfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from lxml import etree

from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway
from backend.infrastructure.office.report_authoring.chapters import W, SPACE, _plain, _replace, _value
from backend.infrastructure.office.report_authoring.word_copy import NS


HEADER_ID = 'header'
_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_NAMES = {
    'report_number': 'Report no.', 'report_date': 'Date of report', 'dates_tested': 'Dates tested',
    'tested_by': 'Tested by', 'requestor': 'Requestor', 'title': 'Title',
    'prepared_by': 'Prepared by', 'prepared_title': 'Prepared by · Title',
    'approved_by': 'Approved by', 'approved_title': 'Approved by · Title',
}
_LABELS = {
    'report no': 'report_number', 'report number': 'report_number', 'date of report': 'report_date',
    'dates tested': 'dates_tested', 'tested by': 'tested_by', 'requestor': 'requestor',
    'requester': 'requestor', 'title': 'title', 'prepared by': 'prepared_by',
    'prepared by title': 'prepared_by', 'approved by': 'approved_by', 'approved by title': 'approved_by',
}
_KINDS = {'first': 'First page', 'default': 'Default header', 'even': 'Even pages'}
_NUMBER_PREFIX = re.compile(r'\breport\s*(?:no\.?|number|#)\s*[:：]?\s*$', re.I)
_TEMPLATE_NUMBERS = ('WW-XXXX-YY-ZZZ', 'XX-YY-ZZZ')
_NUMBER_ALIAS = re.compile(r'DL-\d{4}-\d{2}-\d{3}[A-Za-z0-9]*(?:\s+Rev(?:ision)?\.?\s*[\w.-]+)?|'
                           + '|'.join(map(re.escape, _TEMPLATE_NUMBERS)), re.I)
# A following revision or customer suffix is part of another identifier. Only
# known page labels or separators may share the report-number text fragment.
_PAGE_SUFFIX = re.compile(r'(?:\s*|\s*[|,;·]\s*(?:page\b.*)?|\s+(?:[-/]\s+)?page\b.*)', re.I | re.S)


def _xml(archive, name):
    return etree.fromstring(archive.read(name), parser=etree.XMLParser(resolve_entities=False, no_network=True))


def _label_text(value):
    return _LABELS.get(' '.join(re.findall(r'[a-z0-9]+', value.casefold())))


def _label(node):
    # CT_Tbl from python-docx and an lxml package element both support iter().
    return _label_text(' '.join(''.join(t.text or '' for t in p.iter(W+'t')) for p in node.findall('w:p', NS)))


def _grid(row):
    before = row.find('w:trPr/w:gridBefore', NS)
    start = int(before.get(W+'val', 0)) if before is not None else 0
    cells = {}
    for cell in row.findall('w:tc', NS):
        span = cell.find('w:tcPr/w:gridSpan', NS)
        end = start + (int(span.get(W+'val', 1)) if span is not None else 1)
        cells[start, end] = cell
        start = end
    return cells


def header_value_cells(table):
    """Yield labeled physical cells in native Word's alternating label/value rows."""
    grids = [_grid(row) for row in table.findall('w:tr', NS)]
    consumed = -1
    for index, (labels, values) in enumerate(zip(grids, grids[1:])):
        if index == consumed:
            continue
        fields = [(key, values[pos]) for pos, cell in labels.items() if (key := _label(cell)) and pos in values]
        if fields and not all(_label(cell) for cell in values.values()):
            yield from fields
            consumed = index + 1


def _form_fields(table):
    path = './w:p | ./w:sdt/w:sdtContent/w:p'
    fields = [(key, cell.xpath(path, namespaces=NS)) for key, cell in header_value_cells(table)]
    for cell in table.xpath('./w:tr/w:tc', namespaces=NS):
        paragraphs = cell.xpath(path, namespaces=NS)
        if len(paragraphs) > 1:
            key = _label_text(_value(paragraphs[0]))
            if key and not any(_label_text(_value(p)) for p in paragraphs[1:]):
                fields.append((key, paragraphs[1:]))
    return fields


def _on(node):
    return node is not None and node.get(W+'val', 'true').lower() not in {'0', 'false', 'off'}


def _header_parts(archive, *, include_inactive=False, part_type='header', document=None):
    doc = document if document is not None else _xml(archive, 'word/document.xml')
    if 'word/_rels/document.xml.rels' not in archive.namelist():
        return {}, None
    rels = _xml(archive, 'word/_rels/document.xml.rels')
    names = set(archive.namelist())
    paths = {}
    for rel in rels:
        if rel.get('Type') == _REL+'/'+part_type and rel.get('TargetMode') != 'External':
            name = normpath(join('word', rel.get('Target', ''))).lstrip('/')
            if name in names and name.startswith('word/'):
                paths[rel.get('Id')] = name
    even = ('word/settings.xml' in names and
            _on(_xml(archive, 'word/settings.xml').find('w:evenAndOddHeaders', NS)))
    usages = defaultdict(list)
    inherited = {}
    cover = None
    for number, section in enumerate(doc.xpath(
            'w:body//w:p/w:pPr/w:sectPr[not(ancestor::w:del)] | w:body/w:sectPr', namespaces=NS), 1):
        for ref in section.findall(f'w:{part_type}Reference', NS):
            inherited[ref.get(W+'type')] = paths.get(ref.get('{'+_REL+'}id'))
        if number == 1:
            cover = inherited.get('first' if _on(section.find('w:titlePg', NS)) else 'default')
        for kind in _KINDS:
            if not include_inactive and (kind == 'first' and not _on(section.find('w:titlePg', NS))
                                         or kind == 'even' and not even):
                continue
            if inherited.get(kind):
                usages[inherited[kind]].append((number, kind))
    return usages, cover


def _variant(usages):
    labels = []
    for kind, label in _KINDS.items():
        numbers = [str(n) for n, k in usages if k == kind]
        if numbers:
            group = 'Section ' if len(numbers) == 1 else 'Sections '
            labels.append(f"{group}{', '.join(numbers)} · {label}")
    return ' / '.join(labels)


def _editable(p):
    if not _plain(p):
        return False
    for control in p.iterancestors(W+'sdt'):
        props = control.find('w:sdtPr', NS)
        if props is not None and any(props.find('w:'+tag, NS) is not None for tag in
                                     ('lock', 'dataBinding', 'dropDownList', 'date', 'picture', 'checkBox')):
            return False
    return True


@dataclass
class _Block:
    part: str
    node: object
    key: str
    view: dict
    mirrors: list = field(default_factory=list)


def header_literal_groups(p):
    """Keep literal number runs separate from page fields, drawings and control text."""
    groups, group = [], []
    depth = 0
    for child in p:
        if child.tag in {W+'del', W+'proofErr', W+'bookmarkStart', W+'bookmarkEnd', W+'pPr'}:
            continue
        runs = child.findall('w:r', NS) if child.tag == W+'ins' else [child]
        for run in runs:
            nodes = list(run) if run.tag == W+'r' else [run]
            for node in nodes:
                if node.tag == W+'rPr':
                    continue
                if node.tag == W+'fldChar':
                    flag = node.get(W+'fldCharType')
                    if flag == 'begin':
                        depth += 1
                    elif flag == 'end':
                        depth = max(0, depth-1)
                if node.tag == W+'t' and depth == 0:
                    group.append(node)
                elif group:
                    groups.append(group)
                    group = []
    return [*groups, group] if group else groups


def _number_occurrence(p, number):
    if not number or any(ch in number for ch in '\r\n\t'):
        return None
    visible = _value(p)
    if visible.count(number) == 1 and re.match(r'^\s*(?:[-_./][\w]|rev(?:ision)?\b)',
                                               visible.partition(number)[2], re.I):
        return None
    matches = []
    for nodes in header_literal_groups(p):
        value = ''.join(node.text or '' for node in nodes)
        if value.count(number) != 1:
            continue
        start = value.index(number)
        before, after = value[:start], value[start+len(number):]
        if value.strip() == number or (_NUMBER_PREFIX.search(before) and _PAGE_SUFFIX.fullmatch(after)):
            matches.append((nodes, start, number))
    return matches[0] if len(matches) == 1 else None


def _is_number_alias(text):
    for match in _NUMBER_ALIAS.finditer(text):
        before = text[:match.start()].strip()
        if (not before or _NUMBER_PREFIX.fullmatch(before)) and _PAGE_SUFFIX.fullmatch(text[match.end():]):
            return True
    return False


def replace_header_literal(match, value):
    """Replace one range of literal text across runs, leaving adjacent fields intact."""
    nodes, start, original = match
    end = start + len(original)
    cursor, pos = 0, 0
    for node in nodes:
        old = node.text or ''
        left, right = max(start-cursor, 0), min(end-cursor, len(old))
        cursor += len(old)
        if left >= right:
            continue
        stop = len(value) if cursor >= end else min(pos+right-left, len(value))
        updated = old[:left] + value[pos:stop] + old[right:]
        if updated != old:
            node.text = updated
            if updated != updated.strip():
                node.set(SPACE, 'preserve')
        pos = stop


class _Headers:
    def __init__(self, archive, document=None):
        usages, cover = _header_parts(archive, document=document)
        self.roots = {}
        self.blocks = []
        self.links = defaultdict(list)
        for part, uses in usages.items():
            root = _xml(archive, part)
            if root.tag != W+'hdr':
                continue
            self.roots[part] = root
            seen = set()
            fields = [entry for tbl in root.findall('w:tbl', NS) for entry in _form_fields(tbl)]
            first = any(kind == 'first' for _, kind in uses) or (part == cover and bool(fields))
            area = 'first' if first else 'continuation'
            variant = _variant(uses)
            for key, paragraphs in fields:
                for index, p in enumerate(paragraphs):
                    actual = (key.replace('_by', '_title') if index == 1 and key in ('prepared_by', 'approved_by') else key)
                    label = _NAMES[actual]
                    if index and actual == key:
                        label += f' ({index+1})'
                    self.add(part, p, actual, label, area, variant)
                    seen.add(p)
            for p in root.xpath('.//w:p[not(ancestor::w:p or ancestor::w:del)]', namespaces=NS):
                if p in seen or not _value(p).strip():
                    continue
                if fields and (first or _label_text(_value(p))):
                    continue  # The label rows, lab identity and artwork are part of the approved form.
                self.add(part, p, 'header_text', 'Header text', area, variant)
        self.blocks.sort(key=lambda b: b.view['header_area'] != 'first')
        self._link_numbers(usages)

    def add(self, part, p, key, label, area, variant):
        ident = 'h-'+sha256(f'{part}:{variant}:{key}:{len(self.blocks)}'.encode() + etree.tostring(p, method='c14n')).hexdigest()[:32]
        text = _value(p)
        view = dict(id=ident, kind='paragraph', text=text, editable=_editable(p), field_key=key,
                    label=label, header_area=area, header_variant=variant)
        if key == 'header_text' and _is_number_alias(text):
            # Template reconciliation can still fill the literal; the live editor locks it.
            view.update(report_number_alias=True, label='Report no.')
        self.blocks.append(_Block(part, p, key, view))

    def _link_numbers(self, usages):
        owners = {}
        section_numbers = defaultdict(set)
        for item in self.blocks:
            if item.view['header_area'] != 'first' or item.key != 'report_number' or not item.view['editable']:
                continue
            number = item.view['text'].strip()
            for section, _ in usages[item.part]:
                section_numbers[section].add(number)
            if number and number in owners:
                owners[number].mirrors.append(item)
                item.view.update(editable=False, field_key='linked_report_number', linked_field_id=owners[number].view['id'],
                                 linked_prefix='', linked_suffix='')
            else:
                owners[number] = item
        for block in self.blocks:
            if block.view['header_area'] != 'continuation' or block.key not in {'header_text', 'report_number'}:
                continue
            local_numbers = {number for n, _ in usages[block.part] for number in section_numbers[n]}
            candidates = [(owner, _number_occurrence(block.node, token)) for number, owner in owners.items()
                          for token in dict.fromkeys((number, *_TEMPLATE_NUMBERS) if local_numbers == {number}
                                                     or number in _TEMPLATE_NUMBERS else (number,))]
            matches = [(owner, match) for owner, match in candidates if match is not None]
            if len(matches) != 1:
                if owners and (block.key == 'report_number' or re.match(r'^\s*report\s*(?:no\b|number\b|#)',block.view['text'],re.I)):
                    block.view['label'] = 'Report no. (review this value)'
                continue
            owner, match = matches[0]
            if local_numbers - {owner.view['text'].strip()}:
                block.view['label'] = 'Report no. (shared across different report numbers)'
                continue
            if any(p.find('w:sdtPr/w:lock', NS) is not None or p.find('w:sdtPr/w:dataBinding', NS) is not None
                   for p in block.node.iterancestors(W+'sdt')):
                continue
            before, _, after = block.view['text'].partition(match[2])
            block.view.update(editable=False, field_key='linked_report_number', label='Report no.',
                              linked_field_id=owner.view['id'], linked_prefix=before, linked_suffix=after)
            self.links[owner.view['id']].append((block.part, match))

    def chapter(self):
        return dict(id=HEADER_ID, number=0, title='0. Header', blocks=[b.view for b in self.blocks])

    def edit(self, edits):
        by_id = {b.view['id']: b for b in self.blocks}
        selected, changed = set(), set()
        for edit in edits:
            ident, value = edit.get('id'), edit.get('text')
            if ident not in by_id or ident in selected:
                raise ValueError('The selected header field changed or was selected twice. Reload the report.')
            selected.add(ident)
            block = by_id[ident]
            if (not block.view['editable'] or not isinstance(value, str) or
                    any(v is not None for k,v in edit.items() if k not in {'id','text'})):
                raise ValueError('Choose an editable header field from the current Word report.')
            if value == block.view['text']:
                continue
            if block.key == 'report_number' and (not value.strip() or any(c in value for c in '\r\n\t')):
                raise ValueError('Enter one nonempty report number.')
            for location in (block, *block.mirrors):
                _replace(location.node, value)
                for control in location.node.iterancestors(W+'sdt'):
                    placeholder = control.find('w:sdtPr/w:showingPlcHdr', NS)
                    if placeholder is not None:
                        placeholder.getparent().remove(placeholder)
                changed.add(location.part)
            for part, occurrence in self.links[ident]:
                replace_header_literal(occurrence, value.strip())
                changed.add(part)
        return changed


def report_numbers(archive, document=None):
    """Inspect only active Word stories, joining split runs within the same paragraph."""
    numbers = set()
    if document is None:
        document = _xml(archive, 'word/document.xml')
    for kind in ('header', 'footer'):
        parts, _ = _header_parts(archive, part_type=kind, document=document)
        for name in parts:
            root = _xml(archive, name)
            for p in root.iter(W + 'p'):
                text = ''.join(p.xpath(
                    './/w:t[not(ancestor::w:del or ancestor::w:moveFrom)]/text()', namespaces=NS))
                if re.search(r'\b(?:related|reference|previous|supersedes)\b', text, re.I):
                    continue
                for value in re.findall(r'\bDL-\d{4}-\d{2}-\d{3,}\b', text, re.I):
                    numbers.add(value.upper())
    return sorted(numbers)


def document_numbers(path):
    with ProtectedWordPackageGateway().readable_copy(path) as src, ZipFile(src) as archive:
        return report_numbers(archive)


class WordHeaders:
    def __init__(self, protected=None, *, numbers=None):
        self.numbers = numbers
        self.protected = protected or ProtectedWordPackageGateway()

    def inspect_archive(self, archive, *, document=None):
        if document is None:
            document = _xml(archive, 'word/document.xml')
        if self.numbers is not None:
            self.numbers.extend(report_numbers(archive, document))
        return _Headers(archive, document).chapter()

    def inspect(self, source):
        with self.protected.readable_copy(source) as src, ZipFile(src) as archive:
            return self.inspect_archive(archive)

    def apply(self, source, target, chapter_id, edits):
        target = Path(target)
        if chapter_id != HEADER_ID or target.resolve() == Path(source).resolve():
            raise ValueError('Choose the header of a separate Word working copy.')
        with TemporaryDirectory(dir=target.parent) as folder:
            stage = Path(folder)/'header.docx'
            protection = self.protected.stage_editable_copy(source, stage)
            with ZipFile(stage) as archive:
                header = _Headers(archive)
                changed = header.edit(edits)
                if changed:
                    buffer = BytesIO()
                    with ZipFile(buffer, 'w') as out:
                        out.comment = archive.comment
                        for info in archive.infolist():
                            data = (etree.tostring(header.roots[info.filename], xml_declaration=True,
                                    encoding='UTF-8', standalone=True) if info.filename in changed else archive.read(info))
                            out.writestr(info, data)
            if changed:
                stage.write_bytes(buffer.getvalue())
                self.protected.restore_password_protection(stage, protection)
            else:
                copyfile(source, stage)
            stage.replace(target)
        return bool(changed)
