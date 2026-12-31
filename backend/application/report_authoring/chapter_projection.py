"""Build unsaved chapter edits on private files. No retention, review or publication."""
from base64 import b64decode
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.sample_photo_numbers import has_changed_reference
from backend.infrastructure.office.report_authoring.word_headers import HEADER_ID

from . import equipment_review, revision
from .chapters import ChapterEdit, prepare_chapter
from .group_photos import bind_groups
from .live import latest
from .project_information import digest
from .sample_photos import MAX_BATCH_BYTES, MAX_PHOTO_BYTES
from .tables import prepare_tables
from .worksheet_adoption import _compatible, _index, _key


def _successor(edit):
    return edit['kind'] == 'revision' and edit['request']['mode'] == 'successor'


def _validate(state, edit):
    request = edit['request']
    if not state.outputs or request['expected_revision'] != state.revision:
        raise Conflict('The chapter draft belongs to another report revision. Reload the current report.')
    output = state.outputs[-1]
    if edit['kind'] == 'revision' and request['output_id'] != output['output_id']:
        raise Conflict('Select the current Word revision.')
    if edit['kind'] == 'equipment' and request['expected_sha256'] != output['artifact']['sha256']:
        raise Conflict('The selected working copy changed. Reload before updating equipment.')
    if edit['kind'] == 'sample' and (request.get('review') is not None or
            bool(request.get('photos')) == (request.get('photo_plan') is not None)):
        raise ValueError('Submit only sample edits and one set of selected images.')


def chapter_inputs(service, state, edits):
    """Re-read external dependencies before and after Word. The request itself is hashed by the caller."""
    if not edits:
        return None
    signatures, source_ids = [], set()
    for edit in edits:
        _validate(state, edit)
        request = edit['request']
        if edit['kind'] == 'equipment' and equipment_review.needs_catalog(
            request['report_ids'], request.get('equipment_rows')
        ):
            _, checksum, today = service.sections.equipment_copies.catalog_for_review()
            signatures.append((checksum, today))
        if _successor(edit):
            plan = revision.reviewed_revision(service, state.project_id, request)
            signatures.append(plan[-1]['preview_sha256'])
        elif edit['kind'] == 'revision':
            revision._require_initial_writable(service, state)
        if edit['kind'] in ('sample', 'group'):
            photos = [photo for group in (request.get('photo_plan') or {}).get('groups', [])
                      for photo in group['photos']]
            source_ids.update(p['source_id'] for p in photos + request.get('photos', []) if p.get('source_id'))
    for ident in sorted(source_ids):
        source = service._source(state, ident)
        if source.role != 'photo':
            raise ValueError('Choose a retained project photo.')
        service.assets.read(state.project_id, source)
        signatures.append((ident, source.sha256))
    if service.read_information and any(e['kind'] in ('chapter', 'tables') for e in edits):
        info = service.read_information(state.project_id, service.project_context(state.project_id))
        signatures.append((info.signature, info.prepared_title))
    return digest(signatures)


def _files(edit):
    uploads, remaining = [], MAX_BATCH_BYTES
    for file in edit.get('files', []):
        try:
            content = b64decode(file['content'], validate=True)
        except ValueError as error:
            raise ValueError('Choose the original JPEG or PNG again.') from error
        if not content or len(content) > min(MAX_PHOTO_BYTES, remaining):
            raise ValueError('Use photos up to 20 MB each and 50 MB in total.')
        uploads.append((file['name'], content))
        remaining -= len(content)
    return uploads


def _ordered(source, context, edits, working, *, chapters=None):
    # Apply wording before renumbering, so a new citation follows the same
    # photograph. Within a stage, later positions go first to keep earlier
    # body indices and drawing slots stable.
    # Insert independent note paragraphs before content writers so Figure
    # references participate in their normal relocation and protection.
    if any(e['kind'] == 'notes' for e in edits):
        if not working or any('note_chapter' not in e for e in edits if e['kind'] == 'notes'):
            raise Conflict('Use the unified save plan for report notes.')
        notes = [deepcopy(e) for e in edits if e['kind'] == 'notes']
        others = [e for e in edits if e['kind'] != 'notes']
        return notes + (_ordered(source, context, others, working, chapters=chapters) if others else [])
    if len(edits) == 1:
        return edits
    if chapters is None:
        chapters = WordChapters().inspect(source)
    positions = {c['id']: i for i, c in enumerate(chapters)}
    numbers = {c['number']: i for i, c in enumerate(chapters)}
    seen, ordered = set(), []
    for edit in edits:
        kind, request = edit['kind'], edit['request']
        index = 0
        if kind == 'chapter' and request['chapter_id'] == HEADER_ID:
            if not working and request.get('edits'):
                raise Conflict('Only automatic pending header fields may accompany another chapter action.')
            targets = [-1]
        elif kind in ('chapter', 'sample', 'group'):
            targets = [positions.get(request['chapter_id'])]
            if kind == 'group' and targets[0] is not None:
                chapter = chapters[targets[0]]
                bind_groups(chapter, context)
                index = next((i for i, g in enumerate(chapter.get('result_photos', ()), 1)
                              if g.get('group_id') == request['group_id']), 0)
        elif kind == 'tables':
            targets = [positions.get(c['chapter_id']) for c in request['chapters']]
        else:
            targets = [numbers.get(7 if kind == 'equipment' else 8)]
        if any(t is None or (t, index) in seen for t in targets):
            raise Conflict('Check the current chapter and remove duplicate selections before previewing.')
        seen.update((t, index) for t in targets)
        wording = kind == 'chapter'
        plain = (kind == 'tables' and not any('figures' in block for c in request['chapters']
                                              for block in c['edits']))
        early = working and (wording or plain)
        ordered.append(((early, max(targets), index), edit))
    if not working and (len(edits) != 2 or (-1, 0) not in seen):
        raise ValueError('Preview one chapter action and its pending header at a time.')
    return [deepcopy(edit) for _, edit in sorted(ordered, reverse=True, key=lambda entry: entry[0])]


def _follow_blocks(value, remap):
    """Follow the writer's exact XML node map, never matching text or guessing offsets."""
    if isinstance(value, list):
        for child in value:
            _follow_blocks(child, remap)
    elif isinstance(value, dict):
        for key, child in value.items():
            if key in ('chapter_id', 'id', 'target_id', 'block_id') and isinstance(child, str):
                ident = child.removeprefix('append-') if key == 'target_id' else child
                if ident in remap:
                    if len(remap[ident]) != 1:
                        raise Conflict('An edited paragraph has moved or split. Review the changed chapter.')
                    value[key] = child.removesuffix(ident) + remap[ident][0]
            else:
                _follow_blocks(child, remap)


def _guard_remaining(edits, moves):
    """Later mixed photo/text requests have no independent Word anchor for a new citation."""
    for edit in edits:
        request = edit['request']
        for section in request.get('chapters', [request]):
            for block in [*section.get('edits', []), *section.get('notes', [])]:
                texts = [block.get('text')]
                for key in ('rows', 'table_after'):
                    texts.extend(cell for row in block.get(key) or [] for cell in row)
                texts.extend(note['text'] for note in block.get('notes') or [])
                texts.extend(figure['caption'] for figure in block.get('figures') or [])
                if any(has_changed_reference(text, moves) for text in texts):
                    raise Conflict('A pending chapter edit refers to a moved Figure. Check the text and photos separately.')


def _check_conditions(service, state, context, source, target):
    """A preview may show a result, but an edit to its basis can invalidate the decision."""
    if not context.get('matrix_id'):
        return
    before = _index(*service.read_worksheet(source.read_bytes()))
    if not any(entry and any(entry[2]) for entry in before.values()):
        return
    after = _index(*service.read_worksheet(target.read_bytes()))
    plan = service.worksheet()._plan(state.project_id, context['matrix_id'])
    for group in plan['groups']:
        for row in group['rows']:
            key = _key(group, row)
            old = before.get(key)
            if old and any(old[2]) and _compatible(row, old) and not _compatible(row, after.get(key)):
                yield (f"Group {group['label']} · Step {row['token']} · The edited sample or test conditions "
                       "differ from the Matrix. Recheck the displayed result before relying on it.")


def _prepare(service, state, context, source, edit, projected_rows, staged_photos, prior_rows):
    kind, request = edit['kind'], edit['request']
    output = state.outputs[-1]
    if kind == 'notes':
        from .report_notes import prepare_notes
        return prepare_notes(state, context, request, edit['note_chapter'], generated=edit.get('generated_notes', False))
    if kind in ('chapter', 'sample', 'group'):
        return prepare_chapter(service, state, context, output, source, request, files=_files(edit),
                               projected_rows=projected_rows, staged_photos=staged_photos, prior_rows=prior_rows)
    if kind == 'tables':
        return prepare_tables(service, state, context, output, source, request, projected_rows=projected_rows,
                              prior_rows=prior_rows)
    if kind == 'equipment':
        rows = request.get('equipment_rows')
        ids = request['report_ids']
        generate, revalidate, evidence = service.sections.equipment(
            state.project_id, report_ids=tuple(ids) if rows is not None else service.equipment_ids(ids),
            equipment_rows=rows, catalog_period=request.get('catalog_period'),
            catalog_sha256=request.get('catalog_sha256'), replace_reviewed=request.get('replace_reviewed', False))
        return ChapterEdit(state, evidence, generate, revalidate)
    if kind == 'revision' and request['mode'] == 'initial':
        return revision.prepare_initial(service, state, output, source, request)
    raise ValueError('Choose an editable report chapter.')


def _notes(evidence):
    if evidence.get('figure_remap'):
        yield 'Figure references follow the photo order in this preview only. Check them before saving.'
    if evidence.get('conclusion_review'):
        yield 'The preview does not confirm the conclusion or its supporting evidence.'
    stats = evidence.get('statistics', {})
    for ident, message in stats.get('calibration_notes', {}).items():
        yield f'{ident} · {message}'
    for issue in ('unmatched', 'incomplete', 'expired'):
        if stats.get(issue):
            yield f"Equipment {issue} · {', '.join(stats[issue])}"


def _project_edit(service, state, context, source, target, edit, rows, remaining, *,
                  staged_photos=None, prior_rows=()):
    """One disposable Word update shared by the preview and the isolated save plan."""
    plan = _prepare(service, state, context, source, edit, rows, staged_photos, prior_rows)
    if not plan:
        return source, None, []
    warnings = []
    if plan.generate:
        changed = plan.generate(source, target)
        service.check_photo_slots(target, plan.evidence)
        if changed is not False:
            if plan.evidence.get('chapter') in (4, 5):
                warnings.extend(_check_conditions(service, state, context, source, target))
            if remap := plan.evidence.get('block_remap'):
                _follow_blocks(remaining, remap)
            if moves := plan.evidence.get('figure_remap'):
                _guard_remaining(remaining, moves)
            source = target
    plan.revalidate()
    warnings.extend(_notes(plan.evidence))
    return source, plan, warnings


def project_chapters(service, state, data, edits, *, working, projected_rows=()):
    """Apply validated chapter requests only. Worksheet scope and creation belong to the caller."""
    if not edits:
        return data, []
    for edit in edits:
        _validate(state, edit)
    if not working and sha256(data).hexdigest() != latest(state).sha256:
        raise Conflict('The Word source changed. Reload the report before previewing the write.')
    context = service.project_context(state.project_id)
    rows = [dict(row) for row in projected_rows] if working else []
    warnings = []
    with TemporaryDirectory(prefix='connlab-chapters-') as folder:
        source = Path(folder) / 'start.docx'
        source.write_bytes(data)
        if any(_successor(edit) for edit in edits):
            if len(edits) != 1 or sha256(data).hexdigest() != latest(state).sha256:
                raise Conflict('Preview the next revision separately from pending chapter or result edits.')
            request = edits[0]['request']
            _, _, location, _, _, _, details = revision.reviewed_revision(service, state.project_id, request)
            target = Path(folder) / 'successor.docx'
            revision.build_revision(source, target, location, details, request)
            return target.read_bytes(), ['This preview does not create a new revision.']
        ordered = _ordered(source, context, edits, working)
        for i, edit in enumerate(ordered):
            target = Path(folder) / f'{i}.docx'
            source, _, notes = _project_edit(service, state, context, source, target, edit, rows, ordered[i+1:])
            warnings.extend(notes)
        return source.read_bytes(), list(dict.fromkeys(warnings))
