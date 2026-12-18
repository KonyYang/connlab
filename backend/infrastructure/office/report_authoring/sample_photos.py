"""Locate and write only explicitly selected sample or results group photographs."""
from collections import defaultdict
from hashlib import sha256
import re

from lxml import etree

from . import sample_photo_layout as layout
from .sample_photo_groups import read_groups
from .sample_photo_media import prune
from .sample_photo_sequence import replace_groups
from .sample_figures import figure_groups, reference_warning
from .photo_slots import NS, RELS, TYPES, _image, _relationship_target, _xml, archive_slot_nodes, photo_occurrences

W = '{' + NS['w'] + '}'
R = '{' + NS['r'] + '}'
PLACEHOLDER = re.compile(r'Sample photo(?:\s+\d+)?\s*·\s*\[To be confirmed\]', re.I)
FIGURE = re.compile(r'^(?:Fig(?:ure)?\.?\s*\d+|图\s*\d+)(?!\w)', re.I)


def _has_image_effects(node):
    # Word commonly adds useLocalDpi even to an ordinary embedded JPEG.
    allowed = {'{'+NS['a']+'}extLst', '{'+NS['a']+'}ext',
               '{http://schemas.microsoft.com/office/drawing/2010/main}useLocalDpi'}
    return any(child.tag not in allowed for child in node.iterdescendants())


def _unsupported(slot, node):
    if not slot.supported:
        return slot.reason
    shape = node.xpath('ancestor::wp:inline', namespaces=NS)
    table = node.xpath('ancestor::w:tbl[1]', namespaces=NS)
    managed_turn = table and layout.is_photo_table(table[0]) and slot.rotation % (90 * 60000) == 0
    if (not shape or (slot.rotation and not managed_turn) or slot.flip_horizontal or slot.flip_vertical
            or min(slot.width_emu, slot.height_emu) <= 0
            or node.xpath('ancestor::w:sdt|ancestor::w:object|ancestor::w:ins|ancestor::w:txbxContent'
                          '|ancestor::w:hyperlink|ancestor::*[local-name()="AlternateContent"]', namespaces=NS)
            or len(shape[0].xpath('.//pic:pic/pic:spPr/a:xfrm/a:ext', namespaces=NS)) != 1
            or len(shape[0].xpath('.//a:blip', namespaces=NS)) != 1
            or not node.xpath('parent::pic:blipFill', namespaces=NS)
            or node.get(R+'link') or _has_image_effects(node)
            or any(value not in ('0', '0%') for value in node.xpath('../a:srcRect/@*', namespaces=NS))):
        return 'Replace this transformed or complex drawing in Word.'
    return None


def _index(ident):
    return int(ident.removeprefix('after-').split('-')[0])


class SamplePhotos:
    def __init__(self, archive, root, chapters):
        self.root = root
        self.archive = archive
        self.targets = {}
        self.overviews = {}
        self.sections = {}
        self.group_tables = {}
        self.figure_changes = {}
        self.before = photo_occurrences(root)
        self.prior_slots = {}
        self.paragraphs = root.xpath("//w:p", namespaces=NS)
        self.replaced = set()
        self.replaced_ids = set()
        self.removed = set()
        self.parts = {}
        body = root.find('w:body', NS)
        images = defaultdict(list)
        if self.before:
            for slot, node, _ in archive_slot_nodes(archive, root):
                self.prior_slots[node] = slot
                parent = node
                while parent is not None and parent.getparent() is not body:
                    parent = parent.getparent()
                images[parent].append((slot, node))
        for index, chapter in enumerate(chapters):
            if chapter['number'] not in (3, 6):
                continue
            stop = _index(chapters[index+1]['id']) if index+1 < len(chapters) else len(body)
            if stop == len(body) and len(body) and body[-1].tag == W+'sectPr':
                stop -= 1
            if chapter['number'] == 3:
                self._chapter(chapter, body, stop, images)
            else:
                from .group_photos import result_photos
                result_photos(self, chapter, body, stop, images, _unsupported)

    def _chapter(self, chapter, body, stop, images):
        targets = self.targets[chapter['id']] = {}
        options = chapter['sample_photos'] = []
        self.sections[chapter['id']] = (body[_index(chapter['id'])+1:stop], body[stop:])
        if warning := reference_warning(body[stop:]):
            chapter['sample_reference_warning'] = warning
        blocks = {_index(b['id']):b for b in chapter['blocks'] if b['kind']=='paragraph'}

        def add(ident, kind, label, node, reason=None):
            option = dict(id=ident, kind=kind, label=label, editable=not reason)
            if reason:
                option['reason'] = reason
            if kind == 'existing':
                option['slot_id'] = ident
            options.append(option)
            targets[ident] = (option, node)

        for i in range(_index(chapter['id'])+1, stop):
            node = body[i]
            for slot, image in images[node]:
                add(slot.slot_id, 'existing', slot.caption, image, _unsupported(slot, image))
            if i not in blocks:
                continue
            block = blocks[i]
            label = block['text'].strip()
            if PLACEHOLDER.fullmatch(label):
                unsafe = (not block['editable'] or node.xpath('.//w:bookmarkStart|.//w:bookmarkEnd'
                          '|.//w:ins|.//w:del|./w:pPr/w:sectPr', namespaces=NS))
                add(block['id'], 'placeholder', label, node,
                    'Review this protected placeholder in Word.' if unsafe else None)
            elif label and not images[node] and (FIGURE.match(label) or node.xpath(
                    './w:pPr/w:pStyle[@w:val="Caption"]', namespaces=NS)):
                add(block['id'], 'insert', label, node)
        if not any(o['kind']=='insert' for o in options):
            add('append-'+chapter['id'], 'insert', 'End of Sample description',
                body[stop] if stop < len(body) else None)
        try:
            overview = read_groups(chapter, body, _index(chapter['id'])+1, stop, images, targets)
        except ValueError as exc:
            chapter['photo_plan_warning'] = str(exc)
        else:
            self.overviews[chapter['id']] = overview
            chapter['photo_plan'] = overview.public()

    def _media(self, content):
        data, size, mime = _image(content, normalize=True)
        key = sha256(data).hexdigest()[:32]
        extension = 'png' if mime == 'image/png' else 'jpeg'
        path = f'word/media/sample-{key}.{extension}'
        rid = 'rIdSample' + key
        if path in self.archive.namelist():
            if self.archive.read(path) != data:
                raise ValueError('A different Word image uses the same media name.')
        else:
            self.parts[path] = data
        rel = next((r for r in self.rels if r.get('Id') == rid), None)
        if rel is None:
            etree.SubElement(self.rels, '{'+NS['pr']+'}Relationship', Id=rid,
                             Type=NS['r']+'/image', Target=path.removeprefix('word/'))
        elif _relationship_target(rel) != path:
            raise ValueError('The Word image relationship is already in use.')
        if not any(t.get('Extension') == extension and t.get('ContentType') == mime for t in self.types):
            if not any(t.get('PartName') == '/'+path for t in self.types):
                etree.SubElement(self.types, '{'+NS['ct']+'}Override', PartName='/'+path, ContentType=mime)
        return rid, size

    def _replace(self, node, rid, size, caption):
        shape = node.xpath('ancestor::wp:inline', namespaces=NS)[0]
        frame = shape.find('wp:extent', NS)
        box = tuple(int(frame.get(k)) for k in ('cx','cy'))
        width, height = layout.fit(size, box)
        for extent in (frame, shape.find('.//pic:spPr/a:xfrm/a:ext', NS)):
            extent.set('cx', str(width))
            extent.set('cy', str(height))
        self.replaced_ids.add(node.get(R+'embed'))
        node.set(R+'embed', rid)
        if caption:
            layout.replace_caption(node, caption)
        self.replaced.add(node)
        return node

    def write(self, chapter_id, requests, edited):
        self.rels = _xml(self.archive.read(RELS))
        self.types = _xml(self.archive.read(TYPES))
        if isinstance(requests, dict):
            if 'group_label' in requests:
                chapter_id = (chapter_id, requests['group_label'])
                if chapter_id not in self.group_tables:
                    raise ValueError('Select one unambiguous Group in the current Word report.')
            written = replace_groups(self, chapter_id, requests['groups'], edited)
            if self.group_tables:
                from .group_photos import protect_result_openings
                protect_result_openings(self.group_tables.values())
        else:
            written = self._write_targets(chapter_id, requests, edited)
        return self._result(written)

    def _write_targets(self, chapter_id, requests, edited):
        targets = self.targets.get(chapter_id, {})
        groups = defaultdict(list)
        for index, request in enumerate(requests):
            ident = request['target_id']
            if ident not in targets:
                raise ValueError('Select a photo position in the current Sample description chapter.')
            option, _ = targets[ident]
            if not option['editable']:
                raise ValueError(option['reason'])
            if option['kind']=='placeholder' and ident in edited:
                raise ValueError('Fill the sample photo placeholder or edit its text separately.')
            groups[ident].append((index, request))
        shape_id = max((int(v) for v in self.root.xpath('//wp:docPr/@id', namespaces=NS)), default=0)
        written = {}
        for ident in targets:
            if ident not in groups:
                continue
            items = groups[ident]
            option, anchor = targets[ident]
            if ident.startswith('append-'):
                fresh = not any(t['kind'] in ('existing', 'placeholder') for t, _ in targets.values())
                batches, numbered = figure_groups(items, *self.sections[chapter_id], fresh)
            else:
                if any((r.get('group_caption') or '').strip() for _, r in items):
                    raise ValueError('Edit the existing figure title in its chapter paragraph.')
                batches, numbered = [('', items)], False
            if option['kind']=='existing' and len(items)>1:
                raise ValueError('Select each existing sample photo only once.')
            end = None
            if anchor is None:
                end = anchor = etree.SubElement(self.root.find('w:body', NS), W+'p')
            for title, batch in batches:
                position = layout.add_group(anchor, title) if title else anchor
                for ordinal, (index, request) in enumerate(batch, 1):
                    rid, size = self._media(request['content'])
                    caption = (request.get('caption') or '').strip()
                    if option['kind']=='existing':
                        written[index] = self._replace(position, rid, size, caption)
                    else:
                        shape_id += 1
                        single = numbered and ordinal == len(batch) and ordinal % 2 == 1
                        written[index] = layout.insert(position, shape_id, rid, size, caption, single=single)
            if option['kind']=='placeholder':
                anchor.getparent().remove(anchor)
            if end is not None:
                end.getparent().remove(end)
        return [written[i] for i in range(len(requests))]

    def _result(self, written):
        self.removed = prune(self.archive, self.root, self.rels, self.types, self.replaced_ids)
        for name, part in ((RELS,self.rels), (TYPES,self.types)):
            if etree.tostring(part) != etree.tostring(_xml(self.archive.read(name))):
                self.parts[name] = etree.tostring(part, xml_declaration=True, encoding='UTF-8', standalone=True)
        after = {node:ident for ident,node in photo_occurrences(self.root).items()}
        positions = {p:i for i,p in enumerate(self.root.xpath('//w:p', namespaces=NS))}
        moved = {str(i):positions.get(p) for i,p in enumerate(self.paragraphs) if positions.get(p) != i}
        result = {'paragraph_remap': moved, 'slot_ids': [after[node] for node in written],
                  'remap': {old: after[node] for old, node in self.before.items() if node not in self.replaced}}
        if changes := self._slot_changes():
            result['slot_changes'] = changes
        result.update(self.figure_changes)
        return result

    def _slot_changes(self):
        # Capture presentation changes on the same drawing object, including
        # requested quarter turns. Never substitute media or source hashes.
        changes = {}
        if not self.prior_slots:
            return changes
        for current, node, _ in archive_slot_nodes(self.archive, self.root):
            before = self.prior_slots.get(node)
            if not before or node in self.replaced:
                continue
            delta = {key: [getattr(before, key), getattr(current, key)]
                     for key in ('width_emu', 'height_emu', 'caption', 'rotation')
                     if getattr(before, key) != getattr(current, key)}
            if delta:
                changes[before.slot_id] = delta
        return changes
