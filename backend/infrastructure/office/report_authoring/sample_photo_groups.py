"""Recognize photo rows without guessing ownership of mixed Word material."""

from dataclasses import dataclass
import re

from .photo_slots import NS
from .sample_photo_layout import W, is_photo_table

_TITLE = re.compile(
    r'^(?P<prefix>\s*(?:fig(?:ure)?s?\.?|图)\s*(?P<first>\d+)'
    r'(?:\s*(?:[~～–—&至-]|and|to)\s*(?P<last>\d+))?\s*[:：]\s*)(?P<caption>.*)$', re.I | re.S)


@dataclass
class Group:
    rows: list
    title: object | None
    prefix: str
    count: int
    view: dict


@dataclass
class Overview:
    start: int
    groups: list[Group]
    ids: set[str]
    body_ids: dict

    def public(self):
        return dict(start=self.start, groups=[group.view for group in self.groups], caption_ids=sorted(self.ids))


def _node_labels(node, images):
    # Read only the DrawingML versions of Word text boxes, not their duplicate VML fallbacks.
    labels = [''.join(box.xpath('.//w:t/text()', namespaces=NS)).strip()
              for box in node.xpath('.//wp:anchor', namespaces=NS)]
    labels = [label for label in labels if label]
    if len(images) == 1 and labels:
        return [' & '.join(labels)]
    if len(labels) == len(images):
        return labels
    result = []
    for _, image in images:
        inline = image.xpath('ancestor::wp:inline', namespaces=NS)
        name = ''
        if inline:
            props = inline[0].find('wp:docPr', NS)
            name = props.get('descr', '') if props is not None else ''
            parent = image.xpath('ancestor::w:p[1]', namespaces=NS)[0]
            names = parent.xpath('./w:bookmarkStart[starts-with(@w:name,"_ConnLabSampleLabel")]'
                                 '/following-sibling::w:r[1]/w:t/text()', namespaces=NS)
            if len(names) == 1:
                name = names[0]
        result.append(name)
    return result


def _protected_row(node, images, targets):
    if any(not targets[slot.slot_id][0]['editable'] for slot, _ in images):
        return True
    if node.tag != W+'p' and not is_photo_table(node):
        return True
    if node.xpath('.//w:object|.//w:pict|.//wp:anchor|.//w:sdt|.//w:ins|.//w:del|.//w:sectPr|.//w:hyperlink'
                  '|.//w:fldChar|.//w:fldSimple|.//w:commentRangeStart|.//w:commentRangeEnd|.//w:commentReference'
                  '|.//w:bookmarkStart[not(starts-with(@w:name,"_ConnLabSampleLabel"))]'
                  '|.//w:pageBreakBefore|.//w:br[@w:type]|.//*[local-name()="AlternateContent"]',
                  namespaces=NS):
        return True
    # Reflow moves the drawing, not arbitrary neighbouring run contents.
    # Preserve symbols, footnotes, tracked moves and unknown Word extensions.
    if node.xpath('descendant-or-self::w:p/*[not(self::w:pPr or self::w:r or self::w:proofErr)]'
                  '|.//w:r/*[not(self::w:rPr or self::w:t or self::w:drawing or self::w:lastRenderedPageBreak)]'
                  '|.//w:tc/*[not(self::w:tcPr or self::w:p)]'
                  '|.//w:tr/*[not(self::w:trPr or self::w:tc or self::w:tblPrEx)]'
                  '|.//w:pPrChange|.//w:rPrChange|.//w:tcPrChange|.//w:trPrChange|.//w:tblPrChange',
                  namespaces=NS):
        return True
    if len(node.xpath('.//w:drawing', namespaces=NS)) != len(images):
        return True
    # Legacy ConnLab labels are bookmarked text below an individual image. Keep
    # those labels visible, never silently turn them into alt text on regroup.
    return bool(node.xpath('.//w:t[normalize-space()] | .//w:bookmarkEnd', namespaces=NS))


def _layout(rows, sizes):
    if rows and is_photo_table(rows[0]):
        recorded = rows[0].find('w:tblPr/w:tblDescription', NS)
        if recorded is not None and recorded.get(W+'val') in ('auto', 'first', 'pairs', 'single', 'triples'):
            return recorded.get(W+'val')
    if sizes == [3]:
        return 'triples'
    if len(sizes) <= 1:
        return 'auto'
    if set(sizes) == {1}:
        return 'single'
    return 'first' if sizes[0] == 1 else 'pairs'


def _group(rows, title, match, images, targets, locked):
    sizes, photos = [], []
    for row in rows:
        if not images[row]:
            continue
        sizes.append(len(images[row]))
        locked |= _protected_row(row, images[row], targets)
        labels = _node_labels(row, images[row])
        for (slot, _), label in zip(images[row], labels, strict=True):
            photo = dict(slot_id=slot.slot_id, caption=label[:500])
            if not slot.supported:
                photo['preview_unavailable'] = True
            if slot.rotation or slot.flip_horizontal or slot.flip_vertical:
                photo.update(rotation=slot.rotation, flip_horizontal=slot.flip_horizontal,
                             flip_vertical=slot.flip_vertical)
            photos.append(photo)
    if title is not None:
        from .chapters import _plain
        locked |= not _plain(title)
        locked |= bool(title.xpath('.//w:ins|.//w:del|.//w:bookmarkStart|.//w:bookmarkEnd|.//w:sectPr'
                                   '|.//w:hyperlink|.//w:fldChar|.//w:fldSimple|.//w:sdt', namespaces=NS))
    count = len(photos)
    if match:
        count = int(match['last'] or match['first']) - int(match['first']) + 1
        if count < 1 or count > 40 or (photos and count != len(photos)):
            raise ValueError('Keep this manually numbered composite figure together in Word.')
    view = dict(caption=match['caption'] if match else '', layout=_layout(rows, sizes), photos=photos)
    if locked:
        view['locked'] = True
    return Group(rows, title, match['prefix'] if match else '', count, view)


def read_groups(chapter, body, start, stop, images, targets, *, blocks=None):
    if blocks is None:
        blocks = {body[int(b['id'].removeprefix('after-').split('-')[0])]: b for b in chapter['blocks']}
    ids, rows, groups = set(), [], []
    first, number = None, None
    locked = False
    for node in body[start:stop]:
        block = blocks.get(node, {})
        key = block.get('id')
        option = targets[key][0] if key in targets else {}
        text = block.get('text', '')
        if images[node] or option.get('kind') == 'placeholder':
            if option and not option['editable']:
                raise ValueError(option['reason'])
            if key:
                ids.add(key)
            rows.append(node)
            continue
        match = _TITLE.fullmatch(text)
        if not match:
            if option.get('kind') == 'insert':
                raise ValueError('Check the unnumbered or special photo caption in Word.')
            if rows and (key or node.xpath('.//w:sectPr|.//w:br[@w:type]|.//w:bookmarkStart', namespaces=NS)):
                locked = True
            continue
        if first is None:
            number = first = int(match['first'])
        if number != int(match['first']):
            raise ValueError('Check the sequence of figure numbers in Word before changing the photo layout.')
        group = _group(rows, node, match, images, targets, locked)
        if group.view.get('locked') and not group.view['photos']:
            raise ValueError('Review the protected empty figure in Word before inserting photos.')
        groups.append(group)
        ids.add(key)
        rows, locked = [], False
        number += group.count
    if rows:
        groups.append(_group(rows, None, None, images, targets, locked))
    if any(not g.view['photos'] for g in groups) and any(g.view['photos'] for g in groups):
        raise ValueError('Review the unfilled photo placeholders in Word before regrouping.')
    if sum(len(g.view['photos']) for g in groups) > 40:
        raise ValueError('Review this chapter with more than 40 photos in Word.')
    # Do not move an earlier group across a floating shape or an external bookmark.
    for index in reversed(range(len(groups))):
        if groups[index].view.get('locked'):
            for group in groups[:index]:
                group.view['locked'] = True
            break
    return Overview(first or 1, groups, ids, {node: block['id'] for node, block in blocks.items()})
