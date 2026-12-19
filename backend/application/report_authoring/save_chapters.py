"""Combine safe chapter changes on disposable files. Never retain photos or attest to a review."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.infrastructure.office.report_authoring.chapters import EDITABLE, WordChapters
from backend.infrastructure.office.report_authoring.sample_photo_numbers import has_changed_reference
from backend.infrastructure.office.report_authoring.word_headers import HEADER_ID

from .chapter_projection import _ordered, _project_edit, _validate
from .group_photos import reviewed_target


def _locations(edit, by_id, counts, context):
    kind, request = edit['kind'], edit['request']
    if kind == 'chapter' and request['chapter_id'] == HEADER_ID:
        return [(0, None)]
    if kind in ('equipment', 'revision'):
        numbers = [7 if kind == 'equipment' else 8]
    else:
        sections = request['chapters'] if kind == 'tables' else [request]
        numbers = [by_id.get(c['chapter_id'], {}).get('number') for c in sections]
    if not numbers or any(n is None or counts[n] != 1 for n in numbers):
        raise Conflict('The Word chapter is missing or ambiguous. Check the chapter headings.')
    if kind in ('chapter', 'sample', 'group', 'tables'):
        allowed = {'chapter': EDITABLE, 'sample': {3}, 'group': {6}, 'tables': {4, 5}}
        if not set(numbers) <= allowed[kind] or len(numbers) != len(set(numbers)):
            raise Conflict('Select the appropriate chapter once for this edit.')
    if kind == 'group':
        reviewed_target(by_id[request['chapter_id']], context, request)
        return [(6, request['group_id'])]
    return [(n, None) for n in numbers]


def _select(source, state, context, edits, excluded):
    """Reject every claim on a repeated location, not just the last request."""
    chapters = WordChapters().inspect(source)
    by_id = {c['id']: c for c in chapters}
    counts = Counter(c['number'] for c in chapters)
    locations, claims = {}, Counter()
    for i, edit in enumerate(edits):
        try:
            _validate(state, edit)
            locations[i] = _locations(edit, by_id, counts, context)
            claims.update(locations[i])
        except (ValueError, LookupError) as error:
            excluded.append(dict(index=i, kind=edit['kind'], status='conflict', reason=str(error)))

    eligible = []
    for i, targets in locations.items():
        if any(claims[key] != 1 for key in targets):
            excluded.append(dict(index=i, kind=edits[i]['kind'], status='conflict',
                                 reason='Duplicate chapter or Group selection.'))
        else:
            eligible.append(dict(edits[i], index=i))
    return _ordered(source, context, eligible, working=True, chapters=chapters) if eligible else []


def _guard_unsent(context, pending, edits, moves):
    # record_references already checks saved worksheet drafts. A newer editor value
    # can still mention a moving picture before the draft request reaches the store.
    if not moves:
        return
    labels = {step['group_id']: step['group_label'] for step in context.get('steps', [])}
    for row in pending:
        if any(has_changed_reference(row[field], moves) for field in ('result', 'comment')):
            label = labels.get(row['group_id'], row['group_id'])
            raise Conflict(f"Group {label} Step {row['step_token']} has an unsaved Figure reference. "
                           "Review that reference before moving photos.")
    # These captions are written after renumbering. They have no XML anchor yet.
    for edit in edits:
        request = edit['request']
        groups = (request.get('photo_plan') or {}).get('groups', [])
        photos = [photo for group in groups for photo in group['photos']]
        for item in [*groups, *photos, *request.get('photos', [])]:
            if any(has_changed_reference(item.get(k), moves) for k in ('caption', 'group_caption')):
                raise Conflict('Review the pending photo caption that names a moved Figure.')


def _follow_gallery(source, target, edit, remaining):
    # Adding a gallery can change the XML identity of the Chapter 6 heading.
    # Only follow a previously verified sibling in this very same private edit.
    siblings = [e['request'] for e in remaining if e['kind'] == 'group']
    if edit['kind'] != 'group' or not siblings:
        return
    before, after = ([c for c in WordChapters().inspect(path) if c['number'] == 6]
                     for path in (source, target))
    if len(before) != 1 or len(after) != 1:
        return
    old, new = before[0], after[0]
    if old['title'] != new['title'] or old['id'].split('-')[0] != new['id'].split('-')[0]:
        return
    for request in siblings:
        if request['chapter_id'] == old['id']:
            request['chapter_id'] = new['id']


def compose_edits(service, state, data, edits, rows, pending):
    """Only committed projections advance the caller's private worksheet rows and later XML targets."""
    if not edits:
        return data, [], [], []
    context = service.project_context(state.project_id)
    applied, excluded, warnings = [], [], []
    with TemporaryDirectory(prefix='connlab-save-chapters-') as folder:
        source = Path(folder) / 'start.docx'
        source.write_bytes(data)
        ordered = _select(source, state, context, edits, excluded)
        for i, edit in enumerate(ordered):
            item = dict(index=edit['index'], kind=edit['kind'])
            # A writer may adjust both rows and block IDs before a subsequent
            # validation fails. Discard those adjustments along with its private file.
            candidates = [dict(row) for row in rows]
            remaining = deepcopy(ordered[i+1:])
            target = Path(folder) / f'{i}.docx'
            try:
                proposed, evidence, notes = _project_edit(
                    service, state, context, source, target, edit, candidates, remaining)
                _guard_unsent(context, pending, [edit, *remaining], evidence.get('figure_remap'))
            except (ValueError, LookupError, OSError) as error:
                excluded.append(dict(item, status='conflict', reason=str(error)))
                continue
            warnings.extend(notes)
            if proposed == source or (proposed.stat().st_size == source.stat().st_size
                                      and proposed.read_bytes() == source.read_bytes()):
                excluded.append(dict(item, status='unchanged', reason='No Word change.'))
                continue
            _follow_gallery(source, proposed, edit, remaining)
            rows[:] = candidates
            ordered[i+1:] = remaining
            source = proposed
            for field in ('chapter', 'affected_chapters', 'figure_remap', 'figure_result_changes',
                          'photo_slot_remap', 'result_group', 'statistics', 'initial_revision_row'):
                if field in evidence:
                    item[field] = evidence[field]
            applied.append(item)
        return source.read_bytes(), applied, excluded, list(dict.fromkeys(warnings))
