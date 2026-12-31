"""Combine safe chapter changes on disposable files. Never retain photos or attest to a review."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.infrastructure.office.report_authoring.chapters import EDITABLE, WordChapters, ordinary_appendix
from backend.infrastructure.office.report_authoring.sample_photo_numbers import has_changed_reference
from backend.infrastructure.office.report_authoring.word_headers import HEADER_ID

from .chapter_projection import _guard_remaining, _ordered, _project_edit, _validate
from .delivery_scope import step_key
from .group_photos import reviewed_target
from .save_evidence import Publication
from .save_parts import (
    check_captions, cites_photo, gallery, original_photos, owner, retained_photos, sample_selection, table_parts,
    tail_append, text_only, unresolved,
)


def _locations(edit, by_id, counts, context):
    kind, request = edit['kind'], edit['request']
    if kind == 'chapter' and request['chapter_id'] == HEADER_ID:
        return [(0, None)]
    if kind == 'chapter' and (chapter := by_id.get(request['chapter_id'])) and ordinary_appendix(chapter):
        # Multiple appendices share a null number. Resolve the exact retained block.
        return [('appendix', chapter['id'])]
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
    if kind == 'notes':
        from .report_notes import resolve_notes
        resolve_notes(by_id[request['chapter_id']], context, request, generated=edit.get('generated_notes', False))
        edit['note_chapter'] = numbers[0]
        return [(numbers[0], 'notes', request.get('group_id'))]
    if kind == 'group':
        edit['original_plan'] = reviewed_target(by_id[request['chapter_id']], context, request)['photo_plan']
        return [(6, request['group_id'])]
    return [(n, None) for n in numbers]


def _select(service, source, state, context, edits, excluded, retry):
    """Resolve physical identities before filtering any competing claims."""
    chapters = WordChapters().inspect(source)
    by_id = {c['id']: c for c in chapters}
    counts = Counter(c['number'] for c in chapters)
    locations, samples, claims = [], [], Counter()
    queue = [dict(index=i, request=e['request'], kind=e['kind'], files=e.get('files', []),
                  missing_photos=e.get('missing_photos'), photo_issues=dict(e.get('photo_issues', {})))
             for i, e in enumerate(edits)]
    for edit in queue:
        try:
            _validate(state, edit)
            try:
                if edit['kind'] == 'notes':
                    from .report_notes import projects_current_steps
                    edit['generated_notes'] = projects_current_steps(service, state, context)
                targets = _locations(edit, by_id, counts, context)
                if edit['kind'] == 'tables':
                    edit['original_chapters'] = [c['chapter_id'] for c in edit['request']['chapters']]
            except (ValueError, LookupError):
                if edit['kind'] != 'tables' or not (parts := table_parts(edit)):
                    raise
                queue.extend(parts)
                continue
            if targets == [(3, None)]:
                request = edit['request']
                if any(request.get(k) for k in ('review', 'draft_scope', 'method_sources', 'header_source_sha256')):
                    raise Conflict('Use a sample edit without another chapter’s review or sources.')
                edit['original_plan'] = by_id[request['chapter_id']].get('photo_plan')
                samples.append(edit)
                continue
            if edit['kind'] == 'chapter' and edit.get('missing_photos'):
                raise Conflict('Review the missing attachments for this chapter.')
            locations.append((edit, targets))
            claims.update(targets)
        except (ValueError, LookupError) as error:
            excluded.append(dict(owner(edit), status='conflict', reason=str(error)))

    known = original_photos(chapters)
    missing = retry or any(e['photo_issues'] for e in queue)
    retained, stable = retained_photos(known, queue)
    if missing:
        known = retained
        check_captions(queue, known)
    eligible = []
    if samples:
        chapter = by_id[samples[0]['request']['chapter_id']]
        sample = sample_selection(service, state, context, samples, chapter, excluded, missing=missing, stable=stable)
        if sample:
            eligible.append(sample)
    for edit, targets in locations:
        if any(claims[key] != 1 for key in targets):
            parts = table_parts(edit) if edit['kind'] == 'tables' else []
            if parts:
                # Both sections already claimed their own location. Do not count them twice.
                locations.extend((part, [key]) for part, key in zip(parts, targets, strict=True))
            else:
                excluded.append(dict(owner(edit), status='conflict', reason='Duplicate chapter or Group selection.'))
            continue
        if edit['kind'] == 'group':
            chapter = by_id[edit['request']['chapter_id']]
            edit = gallery(service, state, context, edit, chapter, excluded)
        if edit:
            eligible.append(edit)
    ordered = _ordered(source, context, eligible, working=True, chapters=chapters)
    if not missing:
        _defer_tail_citations(ordered, known)
    return ordered, known, stable, missing


def _references_outside(edit, known):
    request = edit['request']
    if edit['kind'] == 'notes':
        return cites_photo(request, known)
    return any(cites_photo(b, known) for s in request.get('chapters', [request]) for b in s['edits'])


def _defer_tail_citations(ordered, known):
    # A pure tail append cannot shift old numbers. Validate draft citations
    # (including lists) against the resulting Word instead of renumbering them.
    layouts = [e for e in ordered if e['kind'] in ('sample', 'group') or
               (e['kind'] == 'tables' and any('figures' in b for s in e['request']['chapters'] for b in s['edits']))]
    if len(layouts) != 1 or layouts[0]['kind'] != 'group' or not tail_append(layouts[0], known):
        return
    for edit in ordered:
        if edit['kind'] in ('chapter', 'tables', 'notes') and _references_outside(edit, ()):
            edit['after_append'] = True
    ordered.sort(key=lambda item: item.get('after_append', False))


def _guard_unsent(context, pending, edits, excluded, moves):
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
    held = {(entry['index'], entry['block_id']) for entry in excluded if 'block_id' in entry}
    held_notes = {item['index'] for item in excluded if item.get('kind') == 'notes'}
    for i, edit in enumerate(edits):
        request = edit['request']
        if i in held_notes:
            _guard_remaining([edit], moves)
        blocks = [b for b in request.get('edits', []) if (i, b['id']) in held]
        if blocks:
            _guard_remaining([dict(request=dict(edits=blocks))], moves)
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


def _missing_photo(excluded):
    return any(e.get('part') == 'photos' or (e['kind'] in ('sample', 'group')
               and e.get('status') != 'unchanged' and 'block_id' not in e) for e in excluded)


def _new_photos(edit):
    if edit['kind'] not in ('sample', 'group'):
        return False
    request = edit['request']
    groups = (request.get('photo_plan') or {}).get('groups', ())
    return bool(request.get('photos')) or any(not p.get('slot_id') for g in groups for p in g['photos'])


def compose_edits(service, state, data, edits, rows, pending, *, review_photos=False):
    """Only committed projections advance the caller's private worksheet rows and later XML targets."""
    if not edits:
        return data, [], [], [], [], Publication()
    original_state = state
    context = service.project_context(state.project_id)
    applied, excluded, warnings = [], [], []
    plans, staged, prior_rows = [], {}, {}
    with TemporaryDirectory(prefix='connlab-save-chapters-') as folder:
        source = Path(folder) / 'start.docx'
        source.write_bytes(data)
        ordered, known, stable, guard = _select(service, source, state, context, edits, excluded, review_photos)
        original = [dict(row) for row in rows]
        unbound = []
        if rows and (guard or any(_new_photos(e) for e in ordered)):
            # Signatures can follow a verified original, but a new upload has
            # no prior identity. Rebuild without rows naming unbound pictures.
            retained, _ = retained_photos(known, ordered)
            unbound = [dict(row) for row in rows
                       if any(unresolved(row[key], retained) for key in ('result', 'comment'))]
            if unbound:
                return data, [], [], [], unbound, Publication()
        after_append = None
        for i, edit in enumerate(ordered):
            owners = edit.get('owners') or [owner(edit)]
            if edit.get('after_append') and after_append is None:
                after_append = original_photos(WordChapters().inspect(source))
            available = after_append if edit.get('after_append') else known
            if (guard or edit.get('after_append')) and edit['kind'] in ('chapter', 'tables', 'notes') and _references_outside(
                    edit, available):
                if edit['kind'] == 'tables' and (parts := table_parts(edit, available)):
                    ordered[i+1:i+1] = _ordered(source, context, parts, working=True)
                    continue
                excluded.extend(dict(o, status='conflict', reason='Check the missing Figure before using this text.')
                                for o in owners)
                continue
            # A writer may adjust both rows and block IDs before a subsequent
            # validation fails. Discard those adjustments along with its private file.
            candidates = [dict(row) for row in rows]
            staged_next = staged.copy()
            remaining = deepcopy(ordered[i+1:])
            target = Path(folder) / f'{i}.docx'
            try:
                proposed, plan, notes = _project_edit(
                    service, state, context, source, target, edit, candidates, remaining,
                    staged_photos=staged_next, prior_rows=prior_rows.values())
                evidence = plan.evidence if plan else {}
                # A missing file doesn't discard its pending caption. Protect the
                # original editor references even when omitted from this projection.
                _guard_unsent(context, pending, edits, excluded, evidence.get('figure_remap'))
            except (ValueError, LookupError, OSError) as error:
                if edit['kind'] == 'tables' and (parts := table_parts(edit)):
                    ordered[i+1:i+1] = _ordered(source, context, parts, working=True)
                    continue
                if edit['kind'] == 'sample' and edit['request']['edits']:
                    excluded.append(dict(owner(edit), part='photos', status='conflict', reason=str(error)))
                    retry = text_only(edit['sample_parts'], excluded, stable)
                    if retry:
                        ordered.insert(i+1, retry)
                    continue
                excluded.extend(dict(item, status='conflict', reason=str(error)) for item in owners)
                continue
            warnings.extend(notes)
            if proposed == source or (proposed.stat().st_size == source.stat().st_size
                                      and proposed.read_bytes() == source.read_bytes()):
                excluded.extend(dict(item, status='unchanged', reason='No Word change.') for item in owners)
                continue
            _follow_gallery(source, proposed, edit, remaining)
            plans.append(plan)
            state, staged = plan.state, staged_next
            for receipts in ('worksheet_rows', 'worksheet_body'):
                prior_rows.update((step_key(row), row) for row in evidence.get(receipts, ()))
            rows[:] = candidates
            ordered[i+1:] = remaining
            source = proposed
            item = dict(owners[0])
            for field in ('chapter', 'affected_chapters', 'block_remap', 'figure_remap', 'figure_result_changes',
                          'photo_slot_remap', 'result_group', 'statistics', 'initial_revision_row'):
                if field in evidence:
                    item[field] = evidence[field]
            if 'chapter' in evidence and evidence['chapter'] is None:
                item.update(chapter_title=evidence['chapter_title'], chapter_id=edit['request']['chapter_id'])
            applied.append(item)
            applied.extend(dict(other, chapter=3) for other in owners[1:])
        # A mismatched sample link or locked layout may only fail in the Word
        # writer, after an earlier narrative or row has already cited the new photo.
        if not guard and _missing_photo(excluded):
            rows[:] = original
            return compose_edits(service, original_state, data, edits, rows, pending, review_photos=True)
        publication = Publication()
        publication.chapters(service, source, plans)
        return source.read_bytes(), applied, excluded, list(dict.fromkeys(warnings)), unbound, publication
