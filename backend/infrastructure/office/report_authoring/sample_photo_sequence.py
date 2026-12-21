"""Reconcile reviewed groups against the exact inspected Word drawing slots."""

from itertools import count
from math import lcm

from lxml import etree

from . import sample_photo_layout as layout
from .photo_slots import NS, _image, _relationship_target
from .sample_figures import _NUMBERED, _range
from .sample_photo_numbers import renumber

W = layout.W
R = '{' + NS['r'] + '}'


def _same_positions(old, new):
    return (not any(photo.get('rotation_degrees') for photo in new['photos'])
            and old.view['layout'] == new['layout']
            and [(p['slot_id'], p['caption']) for p in old.view['photos']] ==
                [(p.get('slot_id'), p['caption']) for p in new['photos']])


def _validate(original, groups, edited, *, results):
    if original.ids & edited:
        raise ValueError('Edit the photo labels and captions in Sample photos only.')
    slots = {p['slot_id'] for group in original.groups for p in group.view['photos']}
    seen = set()
    for index, old in enumerate(original.groups):
        if old.view.get('locked') and (index >= len(groups) or not _same_positions(old, groups[index])
                or (results and old.view['caption'] != groups[index]['caption'])):
            raise ValueError('Keep annotated Word photographs and their placement together.')
    for group in groups:
        if not group['photos']:
            raise ValueError('Choose a photo or remove the empty group.')
        for photo in group['photos']:
            if photo.get('rotation_degrees', 0) not in (0, 90, 180, 270):
                raise ValueError('Choose a quarter turn for the photo.')
            if photo.get('slot_id') and photo.get('replaced_slot_id'):
                raise ValueError('Keep or replace a photo, but do not select both.')
            slot = photo.get('slot_id') or photo.get('replaced_slot_id')
            if slot and (slot not in slots or slot in seen):
                raise ValueError('Select each existing photo from this section at most once.')
            if slot:
                seen.add(slot)
            if bool(photo.get('slot_id')) == ('content' in photo):
                raise ValueError('Select the existing photograph or an uploaded replacement.')
            if not photo.get('slot_id') and not photo.get('content'):
                raise ValueError('Provide an image for every position.')
        if group['layout'] not in {'auto', 'first', 'single', 'pairs', 'triples'}:
            raise ValueError('Select an available sample photo layout.')


def _caption(old, group, first, *, results):
    label = group['caption'].strip() or ('Test photos' if results else 'Sample views')
    if _NUMBERED.fullmatch(label) and (not old or old.view['caption'] != group['caption']):
        raise ValueError('Enter only the caption text. The figure number is added automatically.')
    if old and old.prefix and _same_positions(old, group):
        if group['caption'] == old.view['caption']:
            return None
        return old.prefix + label
    return _range(first, first + len(group['photos'])-1) + ': ' + label


def _reuse_group(group, caption, ident, targets):
    from .chapters import _plain, _replace
    if caption is not None:
        if group.title is None:
            raise ValueError('Add a caption to this annotated group in Word first.')
        if not _plain(group.title):
            raise ValueError('Edit this protected caption in Word.')
        _replace(group.title, caption)
    for photo in group.view['photos']:
        yield targets[ident][photo['slot_id']][1]


def _detach_group(group):
    if group.title is not None:
        group.title.getparent().remove(group.title)
    for row in group.rows:
        row.getparent().remove(row)


def _blank(node):
    return (node is not None and node.tag == W+'p' and all(child.tag == W+'pPr' for child in node)
            and not node.xpath('./w:pPr/w:sectPr | ./w:pPr/w:pageBreakBefore | ./w:pPr/w:numPr', namespaces=NS))


def _marker(body, original, following, *, table):
    """Append new groups beside the existing sequence, ahead of trailing space."""
    marker = etree.Element(W+'p')
    if original.groups:
        last = original.groups[-1]
        previous = last.title if last.title is not None else last.rows[-1]
        previous.addnext(marker)
    elif table is not None:
        # Adjacent Word tables can merge. Reuse an empty paragraph or separate
        # the results grid from its photographs without taking over any notes.
        from .managed_notes import managed_scope
        while table.getnext() is not None and (managed_scope(table.getnext()) or '').startswith('G'):
            table = table.getnext()
        space = table.getnext()
        if not _blank(space):
            space = etree.Element(W+'p')
            props = etree.SubElement(space, W+'pPr')
            etree.SubElement(props, W+'keepNext')
            etree.SubElement(props, W+'spacing').attrib.update({
                W+'before': '0', W+'after': '0', W+'line': '120', W+'lineRule': 'exact'})
            table.addnext(space)
        space.addnext(marker)
    elif following:
        following[0].addprevious(marker)
    else:
        body.append(marker)
    return marker


def _new_title(marker, old, caption):
    from .chapters import _plain, _replace
    if old is None:
        return layout.add_group(marker, caption)
    # Leave page breaks, notes and the hand-styled caption in their original
    # positions, even when an earlier group changes its layout or photo count.
    if old.title is None:
        title = layout.add_group(old.rows[0], caption)
    else:
        title = old.title
        if not _plain(title):
            raise ValueError('Check the structured caption in Word before regrouping.')
        _replace(title, caption)
    for node in old.rows:
        node.getparent().remove(node)
    return title


def _render_rows(owner, group, anchor, shape_ids, sizes, *, results):
    rows = layout.row_sizes(len(group['photos']), group['layout'], results=results)
    photos = iter(group['photos'])
    columns = max(2, lcm(*rows))
    for n in rows:
        for cell in layout.row_cells(anchor, n, group['layout'], columns=columns):
            photo = next(photos)
            image = None
            rotation = photo.get('rotation_degrees', 0) * 60000
            if photo.get('slot_id'):
                image = owner.before[photo['slot_id']]
                rotation = (rotation + owner.prior_slots[image].rotation) % (360 * 60000)
                rid = image.get(R+'embed')
                if rid not in sizes:
                    rel = next((r for r in owner.rels if r.get('Id') == rid), None)
                    name = _relationship_target(rel)
                    if not name:
                        raise ValueError('Only embedded photographs can be rearranged.')
                    sizes[rid] = _image(owner.archive.read(name), normalize=False)[1]
                size = sizes[rid]
            else:
                rid, size = owner._media(photo['content'])
            yield layout.place(cell, shape_id=next(shape_ids), rid=rid, size=size, image=image,
                               label=photo['caption'], rows=len(rows), rotation=rotation, results=results)


def replace_groups(owner, ident, groups, edited):
    original = owner.overviews.get(ident)
    if original is None:
        raise ValueError('Review the mixed photo layout in Word before regrouping.')
    table = owner.group_tables.get(ident)
    results = table is not None
    _validate(original, groups, edited, results=results)
    if not original.groups and not groups:
        return []
    owner.figure_changes = renumber(original, groups, edited, root=owner.root, results=results)
    body = owner.root.find('w:body', NS)
    following = () if results else owner.sections[ident][1]
    marker = _marker(body, original, following, table=table)

    retained = {p['slot_id'] for g in groups for p in g['photos'] if p.get('slot_id')}
    for old in original.groups:
        for photo in old.view['photos']:
            if photo['slot_id'] not in retained:
                image = owner.before[photo['slot_id']]
                owner.replaced.add(image)
                owner.replaced_ids.add(image.get(R+'embed'))
    shape_ids = count(max((int(v) for v in owner.root.xpath('//wp:docPr/@id', namespaces=NS)), default=0)+1)
    result, sizes = [], {}
    first = old_first = original.start
    for index, group in enumerate(groups):
        old = original.groups[index] if index < len(original.groups) else None
        same = old is not None and _same_positions(old, group)
        caption = _caption(old if old_first == first else None, group, first, results=results)
        if same and (old.title is not None or old.view.get('locked')):
            if old.title is None and group['caption'] == old.view['caption']:
                caption = None
            result.extend(_reuse_group(old, caption, ident, owner.targets))
        else:
            if results and index and old is None and _blank(marker.getnext()):
                # E-3707 provides blank body paragraphs for successive sets of photos.
                space = marker.getnext()
                spacing = space.find('w:pPr/w:spacing', NS)
                if (spacing is not None and spacing.get(W+'lineRule') == 'auto'
                        and spacing.get(W+'line') == '360'
                        and all(child.tag in {W+'spacing', W+'rPr'} for child in space[0])):
                    # Leave room for a second gallery without squeezing pictures
                    # or disturbing page breaks and authored paragraph styles.
                    spacing.attrib.update({W+'line': '120', W+'lineRule': 'exact'})
                space.addnext(marker)
            title = _new_title(marker, old, caption)
            if results and old is None:
                title.find('w:pPr/w:spacing', NS).attrib.update({W+'before': '0', W+'after': '0'})
            result.extend(_render_rows(owner, group, title, shape_ids, sizes, results=results))
        first += len(group['photos'])
        old_first += old.count if old is not None else 0
    for old in original.groups[len(groups):]:
        _detach_group(old)
    body.remove(marker)
    return result
