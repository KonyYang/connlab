"""Bind one reviewed gallery to a unique current Matrix group and its actual Word table."""
from collections import Counter, defaultdict

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from .worksheet_drafts import _label


def _key(label):
    return _label({'label': label})


def bind_groups(chapter, context):
    labels = defaultdict(set)
    for step in context.get('steps', []):
        labels[_key(step['group_label'])].add(step['group_id'])
    entries = chapter.get('result_photos', [])
    counts = Counter(_key(item['group_label']) for item in entries)
    for item in entries:
        label = _key(item['group_label'])
        if not label or counts[label] != 1 or len(labels[label]) != 1:
            item['issue'] = 'Match the Group heading to one current Matrix group before adding photos.'
        else:
            item['group_id'], = labels[label]


def reviewed_target(chapter, context, request):
    if (chapter['number'] != 6 or not context.get('matrix_id')
            or request['matrix_id'] != context['matrix_id']):
        raise Conflict('Open the current Matrix and Chapter 6 before saving Group photos.')
    bind_groups(chapter, context)
    matches = [entry for entry in chapter.get('result_photos', []) if entry.get('group_id') == request['group_id']]
    if len(matches) != 1 or chapter.get('result_photos_warning'):
        raise Conflict(chapter.get('result_photos_warning') or 'Check the Group headings and current Matrix.')
    target, = matches
    if target.get('issue') or not target.get('photo_plan'):
        raise Conflict(target.get('issue') or 'Check this Group’s photo layout in Word.')
    return target


def _photos(plan):
    return [p for g in plan['groups'] for p in g['photos']]


def _same_layout(previous, desired):
    if len(previous['groups']) != len(desired['groups']):
        return False
    for before, after in zip(previous['groups'], desired['groups'], strict=True):
        if (before['caption'] != after['caption'] or before['layout'] != after['layout']
                or len(before['photos']) != len(after['photos'])):
            return False
        for old, new in zip(before['photos'], after['photos'], strict=True):
            if (old.get('slot_id') != new.get('slot_id') or new.get('rotation_degrees')
                    or old.get('caption', '') != new['caption']):
                return False
    return True


def _tracked(service, state, output):
    from .photo_evidence import active_photos

    # A manual edit may have moved drawings outside ConnLab. Do not label
    # them by position using evidence from before the manual edit.
    chain = []
    for entry in service.document_review._ancestors(state, output):
        if entry.get('operation') == 'external_edit':
            break
        chain.append(entry)
    return active_photos(chain)


def show_sources(service, state, output, chapter):
    plans = [entry['photo_plan'] for entry in chapter.get('result_photos', []) if entry.get('photo_plan')] \
        if chapter['number'] == 6 else [chapter.get('photo_plan')]
    photos = [photo for plan in plans if plan for photo in _photos(plan)]
    if photos:
        tracked = _tracked(service, state, output)
        for photo in photos:
            if record := tracked.get(photo['slot_id']):
                photo['linked_source_id'] = record[0]['source_id']


def _validate_sources(service, state, output, plan, assignments):
    existing = _tracked(service, state, output)
    kept = {existing[p['slot_id']][0]['source_sha256'] for p in _photos(plan)
            if p.get('slot_id') in existing and existing[p['slot_id']][0].get('source_sha256')}
    for assignment in assignments:
        if digest := assignment.get('source_sha256'):
            if digest in kept:
                raise ValueError('This photo is already in this Group. Move the existing image or select a new one.')
            kept.add(digest)


def prepare_group(service, state, context, output, target, plan, files, *, staged_photos=None):
    from .sample_photos import prepare_photos

    original = target['photo_plan']
    retained = _photos(original)
    slots = {p['slot_id'] for p in retained}
    for p in _photos(plan):
        if p.get('sample_rows'):
            raise ValueError('Link samples in Chapter 3. Results photographs belong to the Group.')
        key = p.get('slot_id') or p.get('replaced_slot_id')
        if key and key not in slots:
            raise Conflict('A selected photograph does not belong to this Group. Reopen the current report.')
    if not files and _same_layout(original, plan):
        return None
    local = dict(blocks=[], photo_plan=original, sample_photos=retained)
    state, images, assignments, check = prepare_photos(service, state, context, output, plan, files, local, [],
                                                       staged_photos=staged_photos)
    _validate_sources(service, state, output, plan, assignments)
    images['group_label'] = target['group_label']
    for assignment in assignments:
        if 'source_id' in assignment:
            assignment.update(scope='result_group', group_id=target['group_id'], group_label=target['group_label'])
            assignment.pop('sample_rows', None)
            assignment.pop('linked_values', None)
    return state, images, assignments, check


def check_media(slots, group_slots, selected):
    # After an external edit the old source-to-slot map is untrusted. Compare
    # the actual embedded media, without rejecting historical duplicates.
    counts = Counter(s['media_sha256'] for s in slots if s['slot_id'] in group_slots)
    for slot in slots:
        if slot['slot_id'] in selected and counts[slot['media_sha256']] > 1:
            raise ValueError('This image is already in this Group. Check the existing Word photos.')


def verify_group(writer, path, target, images, result):
    """Verify placement and order before installing a newly produced document."""
    sections = [c for c in writer.inspect(path) if c['number'] == 6]
    entries = [item for c in sections for item in c.get('result_photos', [])
               if item['group_label'] == target['group_label']]
    if len(sections) != 1 or len(entries) != 1 or not entries[0].get('photo_plan') or entries[0].get('issue'):
        raise Conflict('Cannot verify the updated Group in Word. The original report was kept.')
    plan = entries[0]['photo_plan']
    if ([p['slot_id'] for p in _photos(plan)] != result['slot_ids']
            or [len(g['photos']) for g in plan['groups']] != [len(g['photos']) for g in images['groups']]):
        raise Conflict('Group photo order changed during readback. The original report was kept.')
