"""Resolve subtargets of a single Word section before invoking the existing chapter writers."""
from collections import Counter
from copy import deepcopy
import re

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.infrastructure.office.report_authoring.figure_references import (
    REFERENCE, ambiguous_reference, external_reference,
)
from backend.infrastructure.office.report_authoring.sample_photo_numbers import has_changed_reference

from .group_photos import reviewed_target
from .sample_photos import show_sample_links


def original_photos(chapters):
    """Use the original numbered Word slots, never a template caption or a newly assigned number."""
    numbered = []
    for chapter in chapters:
        for target in [chapter, *chapter.get('result_photos', [])]:
            plan = target.get('photo_plan')
            if plan:
                groups = plan['groups']
                if chapter['number'] == 3:
                    # Sample galleries may end in an unnumbered row. An image
                    # occurrence alone cannot establish a numbered reference.
                    titled = sum(1 for b in chapter['blocks'] if b['id'] in plan['caption_ids']
                                 and REFERENCE.match((b.get('text') or '').strip()))
                    groups = groups[:titled]
                photos = [p for group in groups for p in group['photos']]
                numbered.extend((i, p['slot_id']) for i, p in enumerate(photos, plan['start']) if p.get('slot_id'))
    numbers = Counter(n for n, _ in numbered)
    slots = Counter(slot for _, slot in numbered)
    return {n for n, slot in numbered if numbers[n] == slots[slot] == 1}


def _identities(plan):
    # A replacement inherits the position, not the original image identity.
    return [p.get('slot_id') if not p.get('replaced_slot_id') else None
            for group in plan['groups'] for p in group['photos']]


def retained_photos(known, edits):
    """Word anchors can follow a unique original slot. Pending sample text needs it in place."""
    retained, stable = set(known), set(known)
    for edit in edits:
        if edit['kind'] not in ('sample', 'group') and not edit.get('missing_photos'):
            continue
        before, after = edit.get('original_plan'), edit['request'].get('photo_plan')
        if not before or not after:
            stable.clear()
            continue
        old, new = _identities(before), _identities(after)
        counts = Counter(new)
        start = before['start']
        for i, slot in enumerate(old):
            if not slot or counts[slot] != 1:
                retained.discard(start + i)
            if i >= len(new) or new[i] != slot:
                stable.discard(start + i)
        if len(new) != len(old):
            stable = {n for n in stable if n < start + len(old)}
    return retained, stable & retained


def tail_append(edit, known):
    """Only a pure append after the last verified slot can supply a new, unshifted number."""
    before, after = edit.get('original_plan'), edit['request'].get('photo_plan')
    if not before or not after or not known:
        return False
    old, new = _identities(before), _identities(after)
    return (before['start'] + len(old) == max(known) + 1 and len(new) > len(old)
            and all(n in known for n in range(before['start'], before['start'] + len(old)))
            and new[:len(old)] == old and not any(new[len(old):]))


def unresolved(text, known=()):
    if not text or not REFERENCE.search(text):
        return False
    if any(not external_reference(m) and ambiguous_reference(m) for m in REFERENCE.finditer(text)):
        return True
    # Let the Word reference guard handle lists, ranges and external citations.
    # Any gap inside a range starts immediately after a known number. Include
    # that boundary rather than expanding a potentially huge range from Word.
    try:
        numbers = {int(token) for token in re.findall(r'\d+', text)}
        numbers.update(n + 1 for n in known)
        missing = {str(n): None for n in numbers if n not in known}
        return has_changed_reference(text, missing)
    except ValueError:
        return True  # An unparseable number cannot establish photo identity.


def cites_photo(block, known=()):
    return (unresolved(block.get('text'), known) or any(unresolved(p, known) for p in block.get('paragraphs') or [])
            or any(unresolved(cell, known) for key in ('rows', 'table_after')
                   for row in block.get(key) or [] for cell in row)
            or any(unresolved(n['text'], known) for n in block.get('notes') or [])
            or any(unresolved(f['caption'], known) for f in block.get('figures') or []))


def table_parts(edit, known=()):
    """Only retry separately when at least one section is independent of unresolved Figures."""
    sections = edit['request']['chapters']
    if (len(sections) != 2 or len({s['chapter_id'] for s in sections}) != 2
            or all(any('figures' in b or cites_photo(b, known) for b in s['edits']) for s in sections)):
        return []
    # Receipts refer to the input, not intermediate XML positions after earlier note insertions.
    ids = edit.get('original_chapters') or [s['chapter_id'] for s in sections]
    return [dict(edit, request=dict(edit['request'], chapters=[s]), part=original)
            for s, original in zip(sections, ids, strict=True)]


def owner(edit):
    item = dict(index=edit['index'], kind=edit['kind'])
    if 'part' in edit:
        item['part'] = edit['part']
    return item


def _hold(excluded, edit, reason, **fields):
    excluded.append(dict(owner(edit), status='conflict', reason=reason, **fields))


def _slots(group):
    return tuple(p.get('slot_id') or p.get('replaced_slot_id') for p in group['photos'])


def _compact(edit, groups):
    # Keep original indices until the full set of accepted groups is known.
    plan = deepcopy(groups)
    files, mapped = [], {}
    for group in plan:
        for photo in group['photos']:
            pos = photo.get('file_index')
            if pos is not None:
                if pos not in mapped:
                    mapped[pos] = len(files)
                    files.append(edit['files'][pos])
                photo['file_index'] = mapped[pos]
    return dict(edit, files=files, request=dict(edit['request'], photo_plan=dict(groups=plan)))


def _recover_gallery(edit, target):
    """Never turn a broken selection into a delete or scatter a linked row of photos."""
    issues, plan = edit['photo_issues'], edit['request'].get('photo_plan')
    original = target.get('photo_plan')
    if None in issues or not plan or not original:
        raise Conflict(next(iter(issues.values())))
    before = {_slots(group): group for group in original['groups']}
    old = [slot for ids in before for slot in ids]
    requested = [slot for g in plan['groups'] for slot in _slots(g) if slot]
    if set(requested) != set(old) or len(requested) != len(old):
        raise Conflict('Review removals and replacements together with the missing photos.')
    ready = []
    for i, group in enumerate(plan['groups']):
        if i not in issues:
            ready.append(group)
            continue
        slots = _slots(group)
        if not any(slots):
            continue  # Entirely new group. Preserve the adjacent complete groups.
        if slots not in before or requested.index(slots[0]) != old.index(slots[0]):
            raise Conflict('Restore the original photo group before splitting or moving its pictures.')
        retained = before[slots]
        if any(p.get('sample_rows') or p.get('links_changed') for p in retained['photos']):
            raise Conflict('Review the existing photo links with the sample table before changing this gallery.')
        ready.append(retained)
    if len(issues) == len(plan['groups']) or not ready:
        return None
    return _compact(edit, ready)


def check_captions(edits, known):
    """Don't attach a reference to an unrelated surviving photo from another gallery."""
    for edit in edits:
        request = edit['request']
        for i, group in enumerate((request.get('photo_plan') or {}).get('groups', [])):
            if any(unresolved(p.get('caption'), known) for p in [group, *group['photos']]):
                edit['photo_issues'].setdefault(i, 'Review this caption with the missing photos before numbering.')
        if any(unresolved(p.get(key), known) for p in request.get('photos', [])
               for key in ('group_caption', 'caption')):
            edit['photo_issues'].setdefault(None, 'Review the missing Figure before using these captions.')


def gallery(service, state, context, edit, chapter, excluded):
    if not edit['photo_issues']:
        return edit
    issues = dict(edit['photo_issues'])
    try:
        if edit['kind'] == 'group':
            target = reviewed_target(chapter, context, edit['request'])
        else:
            target = deepcopy(chapter)
            show_sample_links(target, service.document_review._ancestors(state, state.outputs[-1]))
        result = _recover_gallery(dict(edit, photo_issues=issues), target)
    except (ValueError, LookupError) as error:
        _hold(excluded, edit, str(error), part='photos')
        return None
    for i, reason in issues.items():
        _hold(excluded, edit, reason, part='photos', photo_group=i+1)
    return result


def _photo_blocks(chapter):
    # A text-only retry cannot bypass the photo writer's ownership of captions and placeholders.
    ids = set((chapter.get('photo_plan') or {}).get('caption_ids', ()))
    ids.update(p['id'] for p in chapter.get('sample_photos', ()) if p['kind'] in ('insert', 'placeholder'))
    return ids


def _sample_content(parts, excluded, allowed):
    blocks, owners = [], []
    for edit, block in parts:
        if allowed is not None and cites_photo(block, allowed):
            _hold(excluded, edit, 'Check this Figure reference against the missing or changed photos.',
                  block_id=block['id'])
            continue
        blocks.append(block)
        if owner(edit) not in owners:
            owners.append(owner(edit))
    return blocks, owners


def text_only(parts, excluded, allowed):
    blocks, owners = _sample_content(parts, excluded, allowed)
    if blocks:
        request = dict(parts[0][0]['request'], edits=blocks, photos=[], photo_plan=None)
        return dict(kind='chapter', request=request, index=owners[0]['index'], owners=owners)


def sample_selection(service, state, context, edits, chapter, excluded, *, missing, stable):
    """A sample gallery owns its layout, not every paragraph or table in Chapter 3."""
    photos = [e for e in edits if e['kind'] == 'sample' or e.get('missing_photos')]
    counts = Counter(b['id'] for e in edits for b in e['request']['edits'])
    protected = _photo_blocks(chapter)
    known = {b['id']: b for b in chapter['blocks']}
    parts, lost_grid = [], False
    for edit in edits:
        for block in edit['request']['edits']:
            key = block['id']
            if key in protected:
                reason = 'Change the photo caption or placeholder in Sample photos.'
            elif key not in known:
                reason = 'The original sample block is missing. Check the current Word.'
            elif not known[key].get('editable'):
                reason = 'Preserve the protected Word block.'
            elif counts[key] > 1:
                reason = 'Duplicate sample paragraph or table. Reconcile the two edits.'
            elif (known[key]['kind'] == 'paragraph' and block.get('text') == known[key].get('text')
                  and block.get('rows') is None and block.get('table_after') is None):
                excluded.append(dict(owner(edit), block_id=key, status='unchanged', reason='No Word change.'))
                continue
            else:
                parts.append((edit, block))
                continue
            _hold(excluded, edit, reason, block_id=key)
            lost_grid |= block.get('rows') is not None
    if len(photos) > 1:
        for edit in photos:
            _hold(excluded, edit, 'Duplicate sample photo plans. Choose one layout.', part='photos')
    elif photos:
        selected = gallery(service, state, context, photos[0], chapter, excluded)
        if selected:
            blocks, owners = _sample_content(parts, excluded, stable if missing or selected['photo_issues'] else None)
            lost_grid |= any(b.get('rows') is not None and b not in blocks for _, b in parts)
            if not lost_grid:
                request = dict(selected['request'], edits=blocks)
                claim = owner(selected)
                return dict(selected, request=request, owners=[claim, *(o for o in owners if o != claim)],
                            sample_parts=[(o, b) for o, b in parts if b in blocks])
            _hold(excluded, selected, 'Resolve the sample table before replacing its photo links.', part='photos')
            parts = [(e, b) for e, b in parts if b in blocks]
    return text_only(parts, excluded, stable if missing or photos else None)
