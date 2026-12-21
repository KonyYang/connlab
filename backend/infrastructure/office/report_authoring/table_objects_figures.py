"""Method illustrations remain ordinary inline drawings in the shared report sequence."""
import base64
from collections import defaultdict
from io import BytesIO
import re

from docx.oxml.shape import CT_Inline
from lxml import etree
from PIL import Image, ImageOps

from . import sample_photo_layout as layout
from .managed_notes import editable_note, managed_scope
from .photo_slots import NS, RELS, TYPES, _xml, archive_slot_nodes
from .figure_references import REFERENCE, external_reference, ambiguous_reference
from .sample_photo_numbers import figure_spans, reference_location, renumber_methods
from .sample_photos import SamplePhotos, _unsupported
from .table_cells import _paragraph_text, _write_paragraph

_W = '{' + NS['w'] + '}'
_CAPTION = re.compile(r'^\s*(?:fig(?:ure)?s?\.?\s*\d+|图\s*\d+)\b', re.I)
_PROTECTED = etree.XPath(
    './/w:ins | .//w:del | .//w:moveTo | .//w:moveFrom | .//w:fldChar | .//w:fldSimple'
    ' | .//w:instrText | .//w:bookmarkStart | .//w:bookmarkEnd | .//w:hyperlink'
    ' | .//w:sdt | .//w:object | .//w:pict | .//w:vanish | .//w:commentRangeStart'
    ' | .//w:commentRangeEnd | .//w:commentReference | .//w:sectPr | .//w:pageBreakBefore'
    ' | .//w:br[@w:type="page"] | .//w:pPrChange | .//w:rPrChange', namespaces=NS,
)
_UNSAFE_ROW = etree.XPath(
    './*[not(self::w:pPr or self::w:r or self::w:proofErr)]'
    ' | ./w:r/*[not(self::w:rPr or self::w:t or self::w:drawing or self::w:lastRenderedPageBreak)]'
    ' | .//w:drawing[not(wp:inline) or count(.//a:blip)!=1]', namespaces=NS,
)


def _preview(archive, path):
    if not path or path not in archive.namelist() or archive.getinfo(path).file_size > 20 * 1024**2:
        return None
    try:
        with Image.open(BytesIO(archive.read(path)), formats=('PNG', 'JPEG', 'WMF')) as image:
            # On Windows Pillow can rasterize a Word EMF for display. Never change the source part.
            if image.width * image.height > 40_000_000:
                return None
            image.thumbnail((680, 400))
            output = BytesIO()
            if image.format == 'JPEG':
                ImageOps.exif_transpose(image).convert('RGB').save(output, format='JPEG', quality=90)
                return 'data:image/jpeg;base64,' + base64.b64encode(output.getvalue()).decode('ascii')
            ImageOps.exif_transpose(image).convert('RGBA').save(output, format='PNG')
            return 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii')
    except (OSError, ValueError, SyntaxError, NotImplementedError, Image.DecompressionBombError):
        return None


class FigureReader:
    def __init__(self, archive, root, previews):
        self.archive = archive
        self.previews = previews
        self.by_row = defaultdict(list)
        if RELS in archive.namelist():
            for slot, image, path in archive_slot_nodes(archive, root):
                paragraphs = image.xpath('ancestor::w:p[parent::w:body]', namespaces=NS)
                if paragraphs:
                    self.by_row[paragraphs[0]].append((slot, image, path))
        self.reset()

    def reset(self):
        self.group = None
        self.row = 0

    def consume(self, table, paragraph, block):
        images = self.by_row.get(paragraph)
        value = _paragraph_text(paragraph)
        if images:
            if self.group is None:
                self.group = dict(id='drawing-' + images[0][0].slot_id, caption='', images=[], editable=False)
                table['figures'].append(self.group)
            for slot, node, path in images:
                editable = (not value.strip() and not _PROTECTED(paragraph)
                            and not _UNSAFE_ROW(paragraph) and not _unsupported(slot, node))
                item = dict(id=slot.slot_id, row=self.row, editable=editable)
                if self.previews and (thumbnail := _preview(self.archive, path)):
                    item['preview'] = thumbnail
                self.group['images'].append(item)
            self.row += 1
            return not value.strip()
        if not self.group:
            return False
        if not value.strip():
            return True
        reference = REFERENCE.match(value.lstrip())
        if reference and (external_reference(reference) or ambiguous_reference(reference)):
            self.reset()
            return False
        recognized = block and (_CAPTION.match(value) or
                                paragraph.xpath('./w:pPr/w:pStyle[@w:val="Caption"]', namespaces=NS))
        if recognized:
            safe = block['editable'] and _CAPTION.match(value) and not _PROTECTED(paragraph)
            self.group.update(id=block['id'], caption=value, editable=bool(safe) and
                              all(i['editable'] for i in self.group['images']))
        self.reset()
        return bool(recognized)


_ITEM = re.compile(r'(\d+)(?:\s*(?:[~～–—-]|to|至)\s*(\d+))?', re.I)
_NEXT = re.compile(r'\s*(?:[,，、;；/]\s*(?:and\s+|&\s*)?|and\s+|[&和及]\s*)', re.I)


def _numbers(text):
    # Ranges and lists have different meanings. Use the same set for deletion and numbering.
    for match in REFERENCE.finditer(text):
        if external_reference(match):
            continue
        pos = match.start('first')
        while item := _ITEM.match(text, pos):
            first = int(item[1])
            last = int(item[2] or first)
            if last < first or last - first > 5000:
                raise ValueError('Review this complex figure range in Word before adding or removing illustrations.')
            yield from range(first, last+1)
            separator = _NEXT.match(text, item.end())
            if not separator:
                break
            pos = separator.end()


def _remove_group(group, nodes, media):
    if not group['editable']:
        raise ValueError('Keep the protected method illustration in Word.')
    caption = nodes[group['id']]
    numbers = set(_numbers(group['caption']))
    for p in media.root.iter(_W+'p'):
        if p is not caption and numbers.intersection(_numbers(_paragraph_text(p))):
            raise ValueError(f'{reference_location(p)}. This method figure is still referenced. '
                             'Update the reference in Word before removing it.')
    paragraphs = set()
    for item in group['images']:
        node = media.before[item['id']]
        paragraphs.add(node.xpath('ancestor::w:p[1]', namespaces=NS)[0])
        media.replaced.add(node)
        media.replaced_ids.add(node.get('{' + NS['r'] + '}embed'))
    for p in (*paragraphs, caption):
        p.getparent().remove(p)


def _media_id(media, content):
    match = re.fullmatch(r'data:image/(?:png|jpeg);base64,([A-Za-z0-9+/=]+)', content or '')
    if not match or len(match[1]) > 28 * 1024**2:
        raise ValueError('Choose a PNG or JPEG method image up to 20 MiB.')
    try:
        data = base64.b64decode(match[1], validate=True)
    except ValueError as exc:
        raise ValueError('Choose a valid PNG or JPEG method image.') from exc
    return media._media(data)


def _replace_group(original, updated, nodes, media):
    if [i['id'] for i in updated['images']] != [i['id'] for i in original['images']]:
        raise ValueError('Keep the original image order and shared caption. Replace the individual picture instead.')
    caption = updated['caption']
    changed = False
    if caption != original['caption']:
        if not original['editable'] or not caption.strip() or '\n' in caption:
            raise ValueError('Keep the protected figure caption in Word.')
        if list(_numbers(caption)) != list(_numbers(original['caption'])) or not _CAPTION.match(caption):
            raise ValueError('Keep the original figure numbers and edit only the description.')
        _write_paragraph(nodes[original['id']], caption)
        changed = True
    for old, item in zip(original['images'], updated['images']):
        if not item.get('content'):
            continue
        if not old['editable']:
            raise ValueError('Replace this protected drawing in Word.')
        rid, size = _media_id(media, item['content'])
        media._replace(media.before[old['id']], rid, size, None)
        changed = True
    return changed


def _add_group(after, group, media, added):
    pictures = group['images']
    if not pictures or any(not i['id'].startswith('local-') for i in pictures):
        raise ValueError('Choose one or more local pictures for this method illustration.')
    caption = group['caption'].strip()
    if '\n' in caption or _CAPTION.match(caption):
        raise ValueError('Enter a single description without a figure number.')
    marker = etree.Element(_W+'p')
    after.addnext(marker)
    shape_id = max(map(int, media.root.xpath('//wp:docPr/@id', namespaces=NS)), default=0)
    width = max(240, layout._width(marker) - 300) * 635
    for index, item in enumerate(pictures):
        if index % 2 == 0:
            count = min(2, len(pictures)-index)
            p = layout._paragraph(etree.Element('temporary'))
            marker.addprevious(p)
        rid, size = _media_id(media, item.get('content'))
        cx, cy = layout.fit(size, (width // count, 2200000))
        shape_id += 1
        inline = CT_Inline.new_pic_inline(shape_id, rid, f'Method {shape_id}', cx, cy)
        drawing = etree.SubElement(etree.SubElement(p, _W+'r'), _W+'drawing')
        drawing.append(etree.fromstring(etree.tostring(inline)))
    title = layout.add_group(marker, 'Figure')
    added[title] = f': {caption}' if caption else ''
    marker.getparent().remove(marker)
    return title


def _apply_table(table, groups, nodes, media, added):
    existing = {g['id']: g for g in table['figures']}
    wanted = {g['id']: g for g in groups}
    if (len(groups) != len(wanted) or
            [i for i in existing if i in wanted] != [i for i in wanted if not i.startswith('local-')]):
        raise ValueError('Select each method figure once in its original order.')
    changed = False
    anchor = nodes[table['id']]
    for ident, group in existing.items():
        if ident in wanted:
            changed |= _replace_group(group, wanted[ident], nodes, media)
            anchor = nodes.get(ident)
        else:
            _remove_group(group, nodes, media)
            changed = True
    for ident, group in wanted.items():
        if ident.startswith('local-'):
            if anchor is None:
                raise ValueError('Keep this complex layout and add the illustration in Word.')
            if anchor is nodes[table['id']]:
                from .chapters import _heading
                for p in anchor.itersiblings():
                    if p.tag != _W+'p' or _heading(p) or not _paragraph_text(p).strip():
                        break
                    if _PROTECTED(p) and not (managed_scope(p) == 'Free' and editable_note(p)):
                        break
                    anchor = p
            anchor = _add_group(anchor, group, media, added)
            changed = True
    return changed


def write_figures(archive, root, edits, nodes, parts, removed, photo_result):
    uploads = [i['content'] for _, groups in edits for g in groups for i in g['images'] if i.get('content')]
    if len(uploads) > 40 or sum(len(i) for i in uploads) > 50 * 1024**2 * 4 // 3 + 1200:
        raise ValueError('Upload up to 40 images and 50 MiB at a time.')
    media = SamplePhotos(archive, root, [])
    media.rels = _xml(archive.read(RELS))
    media.types = _xml(archive.read(TYPES))
    structural = any([f['id'] for f in table['figures']] != [f['id'] for f in groups]
                     for table, groups in edits)
    captions = figure_spans(root) if structural else {}
    changed, added = False, {}
    for table, groups in edits:
        changed |= _apply_table(table, groups, nodes, media, added)
    if changed:
        changes = renumber_methods(root, captions, added)
        result = media._result([])
        if photo_result is not None:
            photo_result.update(changes)
            photo_result['photo_slot_remap'] = result['remap']
            if result.get('slot_changes'):
                photo_result['sample_slot_changes'] = result['slot_changes']
        parts.update(media.parts)
        removed.update(media.removed)
    return changed
