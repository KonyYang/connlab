"""Store edited report regions and local assets separately from the approved Word template."""
from base64 import b64decode, b64encode
from copy import copy
from difflib import SequenceMatcher
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
import posixpath
import re
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo

from lxml import etree
from backend.domain.report_authoring import ReportContentExtractionError, ReportTemplateContentConflict

from .linked_region import P, W, relationship_target, serialized, xml


_XML_PART = re.compile(
    r"(?:\[Content_Types\]\.xml|word/(?:document|header\d+|footer\d+|styles|numbering|settings)\.xml"
    r"|word/_rels/(?:document|header\d+|footer\d+)\.xml\.rels)"
)
_LOCAL_ASSET = re.compile(
    r"word/(?:media/|charts/|embeddings/|connlab-adopted/[a-f0-9]{16}/word/(?:media/|charts/|embeddings/))"
    r"(?:_rels/)?[A-Za-z0-9._-]+\.(?:png|jpe?g|tiff?|gif|bmp|emf|wmf|xml|rels|xlsx)",
    re.IGNORECASE,
)
_MAX_UNCOMPRESSED = 150 * 1024 * 1024
_EXTENDED_PROPERTIES = 'docProps/app.xml'
_EXTENDED_NS = 'http://schemas.openxmlformats.org/officeDocument/2006/extended-properties'
_WORD_STATISTICS = frozenset({'Pages', 'Words', 'Characters', 'CharactersWithSpaces', 'Lines', 'Paragraphs', 'TotalTime'})
_STATISTIC_TAGS = {f'{{{_EXTENDED_NS}}}{name}': name.lower() for name in _WORD_STATISTICS}
_WORD_STORY_PART = re.compile(r'word/(?:document|header\d+|footer\d+|footnotes|endnotes|comments)\.xml')
_DOCUMENT_PROPERTY_FIELD = re.compile(r'\bDOCPROPERTY\s+(?:"([^"]+)"|([^\s\\]+))', re.IGNORECASE)
_INCOMPATIBLE = 'The current report template has a different structure. Review the saved report regions before generating.'
_UNANCHORED = 'A saved report change has no template anchors. Review and adopt its source again before generating.'


def _package(data):
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if len(set(names)) != len(names) or sum(entry.file_size for entry in entries) > _MAX_UNCOMPRESSED:
            raise ReportContentExtractionError('ambiguous_or_oversized_report_package',
                                               'The report package contains ambiguous entries or exceeds supported size.')
        for name in names:
            path = PurePosixPath(name)
            if path.is_absolute() or '..' in path.parts or '\\' in name or ':' in name:
                raise ReportContentExtractionError('invalid_report_part_location',
                                                   'The report package has an invalid part location.')
        return {entry.filename: archive.read(entry) for entry in entries}, entries


def _hash(data):
    return sha256(data).hexdigest()


def _fingerprint(node):
    return _hash(etree.tostring(node, method='c14n', exclusive=True, with_comments=True))


def _changed_word_statistics(original, current):
    # Compare the whole extended-properties part after masking only unique numeric Word counters.
    trees = [xml(original), xml(current)]
    statistics = []
    for root in trees:
        if root.tag != f'{{{_EXTENDED_NS}}}Properties':
            return None
        values = {}
        for child in root:
            name = _STATISTIC_TAGS.get(child.tag)
            if name is None:
                continue
            if name in values or child.attrib or len(child) or not re.fullmatch('[0-9]+', child.text or ''):
                return None
            values[name] = child.text
            child.text = '0'
        statistics.append(values)
    before, after = (etree.tostring(root.getroottree(), method='c14n', exclusive=True, with_comments=True)
                     for root in trees)
    if before != after:
        return None
    original_values, current_values = statistics
    return {name for name, value in original_values.items() if value != current_values[name]}


def _uses_word_statistics_fields(parts, changed_statistics):
    if 'totaltime' in changed_statistics:
        changed_statistics = changed_statistics | {'totaleditingtime', 'editingtime'}
    for name, data in parts.items():
        if not _WORD_STORY_PART.fullmatch(name):
            continue
        root = xml(data)
        instructions = root.xpath('.//w:fldSimple/@w:instr', namespaces={'w': W})
        instructions.extend(
            ''.join(paragraph.xpath('.//w:instrText/text()', namespaces={'w': W}))
            for paragraph in root.iter(f'{{{W}}}p')
        )
        for instruction in instructions:
            for quoted, unquoted in _DOCUMENT_PROPERTY_FIELD.findall(instruction):
                property_name = re.sub(r'[^a-z]', '', (quoted or unquoted).lower()).removeprefix('numberof')
                if property_name in changed_statistics:
                    return True
    return False


def _container(root, part):
    if part == 'word/document.xml':
        body = root.find(f'{{{W}}}body')
        if body is None or len(root) != 1:
            raise ReportContentExtractionError('report_part_structure_changed',
                                               'The report document body has an unsupported structure.')
        return body
    return root


def _properties(node):
    return [node.tag, sorted(node.attrib.items()), node.text, node.tail]


def _structure(node):
    tag, attributes, text, tail = _properties(node)
    return _hash(repr([tag, attributes, text, tail, [child.tag for child in node]]).encode())


def _headings(container):
    if container.tag != f'{{{W}}}body':
        return None
    from .chapters import _heading

    headings = []
    for index, node in enumerate(container):
        if detected := _heading(node):
            number, title = detected
            headings.append([index, number, ' '.join(title.split()).casefold()])
    return headings


def _section_anchor(headings, position):
    """Distinguish a section from a similarly shaped region at the same position."""
    owner = next((entry for entry in reversed(headings) if entry[0] < position), None)
    if owner is not None:
        return {'after_heading': owner}
    return {'before_heading': headings[0] if headings else None}


def _neighbors(fingerprints, start, stop):
    preceding = fingerprints[start - 1] if start else None
    following = fingerprints[stop] if stop < len(fingerprints) else None
    return [preceding, following]


def _node_edits(before, after):
    """Persist only changed element ranges, retaining the unchanged template structure."""
    old = [_fingerprint(child) for child in before]
    current = [_fingerprint(child) for child in after]
    headings = _headings(before)
    changes = []
    for action, start, stop, first, last in SequenceMatcher(None, old, current, autojunk=False).get_opcodes():
        if action == 'equal':
            continue
        section = {'section': _section_anchor(headings, start)} if headings is not None else {}
        # A changed paragraph/table can retain its original nested formatting and row identities.
        if stop - start == last - first == 1 and _properties(before[start]) == _properties(after[first]):
            nested = _node_edits(before[start], after[first])
            if nested:
                changes.append(dict(index=start, fingerprint=old[start], edits=nested, **section))
                continue
        changes.append(dict(index=start, prior=old[start:stop], fragments=[
            etree.tostring(node, encoding='unicode', with_tail=False) for node in after[first:last]
        ], **section, **({'neighbors': _neighbors(old, start, stop)} if start == stop else {})))
    return changes


def _apply_edits(target, edits):
    headings = _headings(target)
    fingerprints = [_fingerprint(child) for child in target]
    for edit in edits:
        index = edit['index']
        if index < 0 or index > len(fingerprints):
            raise ReportTemplateContentConflict(_INCOMPATIBLE)
        if headings is not None:
            if 'section' not in edit:
                raise ReportTemplateContentConflict(_UNANCHORED)
            if edit['section'] != _section_anchor(headings, index):
                raise ReportTemplateContentConflict(_INCOMPATIBLE)
        if 'edits' in edit:
            if index >= len(fingerprints) or fingerprints[index] != edit['fingerprint']:
                raise ReportTemplateContentConflict(_INCOMPATIBLE)
            continue
        prior = edit['prior']
        if not prior:
            if 'neighbors' not in edit:
                raise ReportTemplateContentConflict(_UNANCHORED)
            if edit['neighbors'] != _neighbors(fingerprints, index, index):
                raise ReportTemplateContentConflict(_INCOMPATIBLE)
        if fingerprints[index:index + len(prior)] != prior:
            raise ReportTemplateContentConflict(_INCOMPATIBLE)
    for edit in reversed(edits):
        index = edit['index']
        if 'edits' in edit:
            _apply_edits(target[index], edit['edits'])
            continue
        prior = target[index:index + len(edit['prior'])]
        for node in prior:
            target.remove(node)
        for offset, fragment in enumerate(edit['fragments']):
            target.insert(index + offset, xml(fragment.encode()))


def _xml_edits(before, after, part):
    old = xml(before)
    current = xml(after)
    base = _container(old, part)
    target = _container(current, part)
    if _properties(old) != _properties(current) or _properties(base) != _properties(target):
        raise ReportContentExtractionError('report_part_structure_changed',
                                           f'The report changed the structure of {part}. Review the document before migration.')
    changes = _node_edits(base, target)
    return dict(structure=_structure(base), changes=changes)


def _check_links(original, parts):
    for name, data in parts.items():
        if not name.endswith('.rels') or original.get(name) == data:
            continue
        folder, leaf = name.rsplit('/_rels/', 1)
        owner = f'{folder}/{leaf.removesuffix(".rels")}'
        previously = original.get(name)
        present = {tuple(sorted(node.attrib.items())) for node in xml(previously)} if previously else set()
        for node in xml(data).iter(f'{{{P}}}Relationship'):
            if tuple(sorted(node.attrib.items())) in present:
                continue
            relation = node.get('Type', '').rsplit('/', 1)[-1]
            if node.get('TargetMode') == 'External' or relation not in {
                    'image', 'chart', 'package', 'styles', 'numbering', 'settings', 'header', 'footer',
                    'chartStyle', 'chartColorStyle'}:
                raise ReportContentExtractionError('unsupported_report_relationship',
                                                   'The edited report depends on an unsupported or external relationship.')
            value = node.get('Target', '')
            linked = posixpath.normpath(value.lstrip('/')) if value.startswith('/') else relationship_target(owner, value)
            if linked not in parts:
                raise ReportContentExtractionError('missing_report_relationship_target',
                                                   'The edited report has a missing relationship target.')


def _editable_blocks(document_xml):
    from .chapters import _directory, ordinary_appendix
    from .revision import is_revision_history_table

    body = _container(xml(document_xml), 'word/document.xml')
    headings = _headings(body)
    blocks = {}
    for chapter in _directory(body):
        if chapter['number'] not in (1, 2, 3, 8) and not ordinary_appendix(chapter):
            continue
        for block in chapter['blocks']:
            identity = block['id']
            if block['kind'] not in {'paragraph', 'table'} or not block['editable'] or identity.startswith('after-'):
                continue
            if block.get('source_ids', [identity]) != [identity]:
                continue
            if block['kind'] == 'table' and (block.get('sample_grid') or
                    chapter['number'] == 8 and is_revision_history_table(block['rows'])):
                continue
            index = int(identity.split('-', 1)[0])
            node = body[index]
            blocks[identity] = dict(chapter_id=chapter['id'], index=index, original=_fingerprint(node),
                                    section=_section_anchor(headings, index),
                                    xml=etree.tostring(node, encoding='unicode', with_tail=False), edited=False,
                                    editable_cells=block.get('editable_cells'))
    return blocks


def _edit_table_cells(node, rows, flags):
    from .chapters import _cells, _replace, _value

    cells = _cells(node)
    if (node.tag != f'{{{W}}}tbl' or not flags or len(cells) != len(rows)
            or any(len(existing) != len(edited) for existing, edited in zip(cells, rows))):
        raise ValueError('Restore the approved template to change this table structure.')
    for row, values, allowed in zip(cells, rows, flags, strict=True):
        for cell, value, editable in zip(row, values, allowed, strict=True):
            if _value(cell) == value:
                continue
            if not editable:
                raise ValueError('This report cell contains protected fields, images or formatting.')
            _replace(cell.find(f'{{{W}}}p'), value, in_cell=True)


def edit_report_block(content, chapter_id, block_id, *, text=None, rows=None):
    """Save plain paragraphs and exact existing cells without rendering a Word document."""
    from .chapters import _heading, _id, _plain, _replace

    blocks = content.get('editable_blocks', content.get('narrative', {}))
    record = blocks.get(block_id)
    if not record or record['chapter_id'] != chapter_id:
        raise ValueError('Restore the template to edit this report block.')
    node = xml(record['xml'].encode())
    if rows is not None:
        _edit_table_cells(node, rows, record.get('editable_cells'))
    else:
        if node.tag != f'{{{W}}}p' or not _plain(node):
            raise ValueError('The saved report paragraph has protected formatting.')
        _replace(node, text)
        if _heading(node):
            raise ValueError('This change would create a new report heading. Restore the approved template to review the structure.')
    identity = _id(record['index'], node)
    if identity == block_id:
        return content, identity
    updated = dict(record, xml=etree.tostring(node, encoding='unicode', with_tail=False), edited=True)
    remaining = {key: block for key, block in blocks.items() if key != block_id}
    return dict(content, editable_blocks={**remaining, identity: updated}), identity


def capture_report_content(template, report, *, allow_legacy_statistics=False):
    """Extract a validated semantic patch, not an editable or portable DOCX copy."""
    try:
        before, _ = _package(template)
        after, _ = _package(report)
        if 'word/document.xml' not in before or 'word/document.xml' not in after:
            raise ReportContentExtractionError('missing_report_document', 'Choose a valid Word report and approved template.')
        regions, assets, removed = {}, {}, {}
        for name, data in after.items():
            original = before.get(name)
            if original == data:
                continue
            if allow_legacy_statistics and name == _EXTENDED_PROPERTIES and original is not None:
                changed_statistics = _changed_word_statistics(original, data)
                if changed_statistics is not None:
                    if changed_statistics and _uses_word_statistics_fields(after, changed_statistics):
                        raise ReportContentExtractionError(
                            'referenced_word_statistics',
                            'The report reads changed Word statistics through a document property field.'
                        )
                    # Use the approved counters for extraction and replay without changing the retained DOCX.
                    after[name] = original
                    continue
            if original is not None and _XML_PART.fullmatch(name):
                regions[name] = _xml_edits(original, data, name)
            elif _LOCAL_ASSET.fullmatch(name):
                assets[name] = dict(previous=_hash(original) if original else None,
                                    content=b64encode(data).decode())
            else:
                reason = 'unsupported_word_extended_properties' if name == _EXTENDED_PROPERTIES else 'unsupported_package_part'
                raise ReportContentExtractionError(reason, f'The report has an unsupported changed package part ({name}).')
        for name in before.keys() - after.keys():
            if not _LOCAL_ASSET.fullmatch(name):
                raise ReportContentExtractionError('missing_template_part',
                                                   f'The report is missing an approved template part ({name}).')
            removed[name] = _hash(before[name])
        _check_links(before, after)
        content = dict(schema=1, regions=regions, assets=assets, removed=removed,
                       editable_blocks=_editable_blocks(after['word/document.xml']))
        rendered = _apply_content(before, content)
        for name, data in after.items():
            if name in regions:
                # Namespace declaration placement and XML declaration whitespace do not add business content.
                if _fingerprint(xml(data)) != _fingerprint(xml(rendered[name])):
                    raise ReportContentExtractionError('report_region_not_reproduced',
                                                       f'The saved report region differs from its source ({name}).')
            elif rendered[name] != data:
                raise ReportContentExtractionError('report_asset_not_reproduced',
                                                   f'The saved report asset differs from its source ({name}).')
        return content
    except (BadZipFile, etree.LxmlError) as exc:
        raise ReportContentExtractionError('unreadable_report_package',
                                           'The report or approved template is damaged or not readable as DOCX.') from exc


def _apply_content(original, content):
    if content.get('schema') != 1:
        raise ValueError('The saved report content format is not supported.')
    parts = original.copy()
    for name, region in content['regions'].items():
        if not _XML_PART.fullmatch(name) or name not in original:
            raise ReportTemplateContentConflict(_INCOMPATIBLE)
        root = xml(original[name])
        base = _container(root, name)
        if _structure(base) != region['structure']:
            raise ReportTemplateContentConflict(_INCOMPATIBLE)
        _apply_edits(base, region['changes'])
        parts[name] = serialized(root)
    for name, asset in content['assets'].items():
        if not _LOCAL_ASSET.fullmatch(name) or asset['previous'] != (_hash(parts[name]) if name in parts else None):
            raise ReportTemplateContentConflict(_INCOMPATIBLE)
        parts[name] = b64decode(asset['content'], validate=True)
    for name, fingerprint in content['removed'].items():
        if not _LOCAL_ASSET.fullmatch(name) or name not in parts or _hash(parts[name]) != fingerprint:
            raise ReportTemplateContentConflict(_INCOMPATIBLE)
        del parts[name]
    editable = content.get('editable_blocks', content.get('narrative', {}))
    edited = [node for node in editable.values() if node['edited']]
    if edited:
        root = xml(parts['word/document.xml'])
        body = _container(root, 'word/document.xml')
        headings = _headings(body)
        for saved in edited:
            index = saved['index']
            if 'section' not in saved:
                raise ReportTemplateContentConflict(_UNANCHORED)
            if (index >= len(body) or _fingerprint(body[index]) != saved['original']
                    or saved['section'] != _section_anchor(headings, index)):
                raise ReportTemplateContentConflict(_INCOMPATIBLE)
            body.replace(body[index], xml(saved['xml'].encode()))
        parts['word/document.xml'] = serialized(root)
    _check_links(original, parts)
    return parts


def compose_report_content(template, content):
    """Materialize a fresh Word package using the active standard template."""
    try:
        before, entries = _package(template)
        _container(xml(before['word/document.xml']), 'word/document.xml')
    except (BadZipFile, KeyError, ValueError, etree.LxmlError) as exc:
        raise ReportTemplateContentConflict(
            'The approved report template is damaged or is not a readable DOCX. Restore the approved template.'
        ) from exc
    try:
        after = _apply_content(before, content)
        stream = BytesIO()
        with ZipFile(stream, 'w', ZIP_DEFLATED) as output:
            for entry in entries:
                if entry.filename in after:
                    output.writestr(copy(entry), after.pop(entry.filename))
            for name, data in after.items():
                entry = ZipInfo(name)
                entry.compress_type = ZIP_DEFLATED
                output.writestr(entry, data)
        return stream.getvalue()
    except (BadZipFile, etree.LxmlError) as exc:
        raise ValueError('The saved report content is damaged.') from exc
