"""Chapter-scoped edits reuse the authoring revision, retained bytes and working-copy chain."""
from dataclasses import replace
from functools import partial
from hashlib import sha256
import json
import re

from backend.domain.report_authoring import ReportAuthoringConflict, ReportSource
from backend.application.report_authoring.llcr_projection import applied_dataset_evidence
from .sample_photos import prepare_photos, show_sample_links, record_sample_links, record_sample_photos
from .sample_grid import restore_grid, record_grid
from .conclusion_draft import conclusion_draft
from .purpose_wording import purpose_suggestions
from .header import apply_header_source, check_header_source, header_view
from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.interim_scope import historical_step_outcomes
from backend.infrastructure.office.report_authoring.word_headers import HEADER_ID, WordHeaders
from backend.infrastructure.office.report_authoring.revision import is_revision_history_table

KEYS = ('group_id', 'row_id', 'step_token')


def _key(step):
    return tuple(step[key] for key in KEYS)


def _hash(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _read(service, project_id, output_id, revision):
    state, context = service._editable(project_id, revision)
    output = service._current_output(state, output_id)
    source = ReportSource(**output['artifact'])
    service.assets.read(project_id, source)
    return state, context, output, service.assets.path(project_id, source)


def preview_conclusion(service, project_id, output_id, revision, scope):
    state, _, output, path = _read(service, project_id, output_id, revision)
    base = service._source(state, output['base_source_id'])
    read_word = partial(historical_step_outcomes, path) if base.role == 'original' else None
    warnings = []
    text = conclusion_draft(service.coverage(project_id)['rows'], scope, read_word_outcomes=read_word,
                            warnings=warnings)
    service._editable(project_id, revision)
    return {'text': text, 'warnings': warnings} if warnings else {'text': text}


def _anchors(output):
    evidence = output.get('evidence', {})
    # Inspectors only return rows located through our stored manifest or bookmark.
    # The text may have changed even when its marker still proves ownership.
    markers = {row['result_id'] for group in ('force_reconciliation', 'electrical_reconciliation')
               for row in evidence.get(group, []) if row.get('result_id')}
    dataset = applied_dataset_evidence([output])
    if dataset and dataset.get('dataset_id') and dataset.get('sha256'):
        # A reconciliation can report missing links for every row of an unrelated
        # Word. Only verified origins identify a branch, even if its values changed.
        if output['operation'] != 'prepare_base' or any(
            row.get('linked', dataset.get('anchored') and row.get('issues') == [])
            for row in dataset.get('rows', [])
        ):
            markers.add((dataset['dataset_id'], dataset['sha256']))
    return markers


def _linked_bases(base, previous):
    fingerprint = base.get('artifact', {}).get('sha256')
    if fingerprint:
        identical = next((o for o in reversed(previous) if o.get('artifact', {}).get('sha256') == fingerprint), None)
        if identical:
            return [identical]
    markers = _anchors(base)
    if not markers:
        return []
    candidates = {}
    branch_id, owned = None, set()
    for item in previous:
        operation = item['operation']
        evidence = item.get('evidence', {})
        if operation == 'prepare_base':
            owned = _anchors(item)
            # A re-import with identified bookmarks continues the matching branch.
            if not owned or not markers <= owned or len(candidates) != 1:
                branch_id = item['output_id']
            else:
                branch_id = next(iter(candidates))
        elif operation == 'result_update':
            owned.add(evidence['result_id'])
        elif operation in {'force_update', 'batch_assembly'}:
            owned.update(evidence.get('result_ids', []))
        if operation in {'llcr_update', 'batch_assembly'}:
            owned.update(_anchors(item))
        if branch_id and markers <= owned:
            candidates[branch_id] = item
    return list(candidates.values())


def _review_record(state, output):
    positions = {item['output_id']: i for i, item in enumerate(state.outputs)}
    layout_sources = {s.source_id for s in state.sources if s.role == 'layout_reference'}
    pending = [(output, False, False)]
    seen = set()
    while pending:
        output, dirty, ambiguous = pending.pop()
        if not output or output['output_id'] in seen:
            continue
        seen.add(output['output_id'])
        evidence = output.get('evidence', {})
        record = output.get('conclusion_review') or evidence.get('conclusion_review')
        if record:
            if ambiguous:
                # Independent reports can use the same measurements but review
                # different scopes. A fresh decision must select its own sources.
                return {'needs_recheck': True, 'scope': [], 'source_ids': [],
                        'note': 'Several prior reports used these measurements. Review the conclusion for this copy.'}
            return {**record, 'reviewed_output_id':output['output_id'], **({'needs_recheck':True} if dirty else {})}
        # Earlier drafts stored null for this same edit. Keep the previous scope
        # and review as evidence while requiring a new decision on the changed text.
        dirty |= bool(evidence.get('conclusion_edited') or
                      ('conclusion_review' in evidence and not evidence['conclusion_review']))
        if output['operation'] == 'prepare_base':
            if output.get('base_source_id') in layout_sources:
                continue
            origins = _linked_bases(output, state.outputs[:positions[output['output_id']]])
            pending.extend((origin, dirty, ambiguous or len(origins) > 1) for origin in origins)
        else:
            index = positions.get(output.get('parent_output_id'))
            if index is not None:
                pending.append((state.outputs[index], dirty, ambiguous))
    return None


def _snapshot(service, state, context, scope, source_ids):
    coverage = service.coverage(state.project_id)
    rows = {_key(row): row for row in coverage['rows']}
    results = {r['result_id']: r for r in state.results}
    evidence, missing = [], []
    for step in sorted({_key(step) for step in scope}):
        row = rows.get(step, {})
        applied = row.get('applied_result_ids', [])
        ids = row.get('usable_result_ids', []) or applied
        # Source or review selection changes matter even before a new Word copy exists.
        evidence.append([step, row.get('status'), sorted(ids), sorted(applied),
                         [_hash(results[i]) for i in sorted(ids) if i in results], row.get('reasons', []),
                         row.get('word_differences', [])])
        if row.get('status') not in {'ready', 'not_applicable'}:
            missing.append(dict(zip(KEYS, step)))
    refs = []
    for ident in sorted(set(source_ids)):
        source = service._source(state, ident)
        if source.role == 'layout_reference':
            raise ValueError('Choose current project evidence for Conclusions. A historical layout cannot support a result.')
        latest = next(s for s in reversed(state.sources) if service._source_family(s) == service._source_family(source))
        service.assets.read(state.project_id, source)
        refs.append([ident, source.sha256, latest.source_id])
    return _hash([context['matrix_id'], evidence, refs]), missing


def _word_contents(chapter, edits=()):
    edits = {edit['id']: edit for edit in edits}
    contents = []
    for block in chapter['blocks']:
        change = edits.get(block['id'], {})
        value = (change.get('text') if block['kind'] == 'paragraph' else change.get('rows'))
        if value is None:
            value = block.get('text', block.get('rows'))
        if value:
            contents.append((block['kind'], value))
        if change.get('table_after'):
            contents.append(('table', change['table_after']))
    return contents


def _word_snapshot(chapter, edits=()):
    return _hash(_word_contents(chapter, edits))


def _unfilled(chapter, edits=()):
    contents = _word_contents(chapter, edits)
    values = [text for kind, value in contents for text in
              ([value] if kind == 'paragraph' else [cell for row in value for cell in row])]
    return sorted({field for value in values for field in re.findall(r'\{\{[^{}]*\}\}', value)})


def conclusion_status(service, state, context, output, chapter=None):
    review = _review_record(state, output)
    if chapter is None and output.get('artifact', {}).get('file_name','').lower().endswith('.docx'):
        source = ReportSource(**output['artifact'])
        service.assets.read(state.project_id, source)
        chapter = next((c for c in WordChapters().inspect(service.assets.path(state.project_id, source)) if c['number'] == 2), None)
    fields = _unfilled(chapter) if chapter else []
    if not review:
        return {'status': 'unreviewed', 'scope': [], 'source_ids': [], 'note': '', 'unfilled_fields':fields}
    try:
        fingerprint, missing = _snapshot(service, state, context, review['scope'], review['source_ids'])
    except (OSError, ValueError, LookupError):
        fingerprint, missing = None, review['scope']
    same = (not review.get('needs_recheck') and chapter and review.get('word_fingerprint') == _word_snapshot(chapter)
            and review['fingerprint'] == fingerprint)
    return {**review, 'status': 'current' if same else 'stale', 'unfilled_fields':fields,
            'steps_without_reviewed_measurements': missing}


def directory(service, project_id, output_id, revision):
    state, context, output, path = _read(service, project_id, output_id, revision)
    chapters = WordChapters().inspect(path, header_reader=WordHeaders())
    information = (service.read_information(project_id, context) if service.read_information
                   and any(chapter['number'] in (0, 1) for chapter in chapters) else None)
    for chapter in chapters:
        if chapter['number'] == 3:
            ancestors = list(service.document_review._ancestors(state, output))
            restore_grid(chapter, ancestors)
            show_sample_links(chapter, ancestors)
        if chapter['number'] == 0 and information:
            chapter['header'] = header_view(information, chapter)
            if state.live is not None:
                for field in chapter['blocks']:
                    if field.get('report_number_alias'):
                        field['editable'] = False
        if chapter['number'] == 2:
            chapter['review'] = conclusion_status(service, state, context, output, chapter)
        if chapter['number'] == 1:
            if information:
                original = next((block['text'] for block in chapter['blocks']
                                 if block['kind'] == 'paragraph' and block['editable']), '')
                chapter['purpose_suggestions'] = purpose_suggestions(information.report, original)
            for previous in service.document_review._ancestors(state, output):
                evidence = previous.get('evidence', {})
                if 'purpose_matrix_id' in evidence:
                    chapter['plan_changed'] = evidence['purpose_matrix_id'] != context['matrix_id']
                    break
    from .revision import initial_details
    initial = initial_details(service, state, output, chapters)
    if initial:
        chapter, details = initial
        chapter['initial_revision'] = details
    return {'output_id': output_id, 'revision': revision, 'chapters': chapters}


def save_chapter(service, project_id, output_id, request, *, files=()):
    rev = request['expected_revision']
    state, context, output, path = _read(service, project_id, output_id, rev)
    if request['chapter_id'] == HEADER_ID:
        writer = WordHeaders()
        chapter = writer.inspect(path)
    else:
        writer = WordChapters()
        chapter = next((c for c in writer.inspect(path) if c['id'] == request['chapter_id']), None)
    if not chapter:
        raise ReportAuthoringConflict('The Word chapter changed. Reload its current contents.')
    edits = request.get('edits', [])
    if chapter['number'] == 8 and state.live and (state.live.get('relative_path') or state.live.get('preparing')):
        protected = {block['id'] for block in chapter['blocks'] if is_revision_history_table(block.get('rows'))}
        if any(edit['id'] in protected for edit in edits):
            raise ReportAuthoringConflict('Use the revision actions in Chapter 8 to edit the revision record.')
    header_token = request.get('header_source_sha256')
    if chapter['number'] == 0 and state.live is not None and service.read_information and not header_token:
        raise ReportAuthoringConflict('Reload the report to review the current project header before saving.')
    if header_token:
        if chapter['number'] != 0 or not service.read_information:
            raise ValueError('Choose the current project header.')
        edits = apply_header_source(service.read_information(project_id, context), chapter, header_token, edits)
    record = None
    input_review = request.get('review')
    if input_review is not None:
        if chapter['number'] != 2:
            raise ValueError('Result references belong to Conclusions.')
        fields = _unfilled(chapter, edits)
        if fields:
            raise ValueError('Complete the conclusion fields before confirming its evidence: ' + ', '.join(fields))
        scope = input_review['scope']
        keys = {_key(s) for s in scope}
        if not keys or len(keys) != len(scope) or not keys <= {_key(s) for s in context['steps']}:
            raise ValueError('Choose the current Matrix steps covered by this conclusion.')
        source_ids = list(dict.fromkeys(input_review['source_ids']))
        fingerprint, missing = _snapshot(service, state, context, scope, source_ids)
        note = input_review['note'].strip()
        if missing and (not source_ids or not note):
            raise ValueError('For a scope without reviewed measurements, cite the supporting report and explain its coverage.')
        record = {'matrix_id': context['matrix_id'], 'scope': scope, 'source_ids': source_ids, 'note': note,
                  'fingerprint': fingerprint, 'word_fingerprint': _word_snapshot(chapter, edits)}
    photos = request.get('photo_plan') or request.get('photos', [])
    if photos and chapter['number'] != 3:
        raise ValueError('Choose a photo location in Sample description.')
    if not edits and not photos and record is None and not header_token:
        raise ValueError('Choose a chapter edit or confirm the conclusion scope.')
    evidence = {'chapter': chapter['number'], 'chapter_title': chapter['title'],
                'target_blocks': [e['id'] for e in edits],
                'wording_templates': {e['id']:e['pattern_id'] for e in edits if e.get('pattern_id')}}
    if chapter['number'] == 3:
        ancestors = list(service.document_review._ancestors(state, output))
        restore_grid(chapter, ancestors)
        record_grid(chapter, edits, evidence)
        record_sample_links(evidence, chapter, edits, ancestors)
    elif any(edit.get('sample_grid') is not None for edit in edits):
        raise ValueError('Only Sample description supports sample table changes.')
    if chapter['number'] == 1:
        evidence['purpose_matrix_id'] = context['matrix_id']
    if request.get('method_sources'):
        from .methods import check_method_sources
        check_method_sources(chapter, edits, request['method_sources'])
        evidence['method_sources'] = request['method_sources']
    if record is not None:
        evidence['conclusion_review'] = record
    elif chapter['number'] == 2 and edits:
        evidence['conclusion_edited'] = True
        evidence['unfilled_fields'] = _unfilled(chapter, edits)

    information = service.read_information(project_id, context) if chapter['number'] == 5 and service.read_information else None

    def validate_header():
        check_header_source(service.read_information(project_id, context), chapter, header_token)

    def revalidate():
        if header_token:
            validate_header()
        if information and service.read_information(project_id, context).signature != information.signature:
            raise ReportAuthoringConflict('The project methods changed. Review the current Matrix before saving.')
        for ancestor in service.document_review._ancestors(state, output):
            if ancestor['operation'] == 'prepare_base':
                base = ancestor.get('evidence', {})
                if state.live is None and base.get('source_mode') and base.get('source_sha256'):
                    service.sections.read_source(project_id, base['source_sha256'], base['source_mode'])
                break
        if record and _snapshot(service, state, context, record['scope'], record['source_ids'])[0] != record['fingerprint']:
            raise ReportAuthoringConflict('Referenced result evidence changed while saving the conclusion.')

    if photos:
        state, images, assignments, retain_and_check = prepare_photos(
            service, state, context, output, photos, files, chapter, edits)

        def generate(source, target):
            result = {}
            changed = writer.apply(source, target, chapter['id'], edits,
                                   sample_photos=images, photo_result=result)
            record_sample_photos(evidence, assignments, result)
            retain_and_check()
            return changed

        return service._updated_copy(state, context, output, 'chapter_update', rev, generate, revalidate, evidence)

    if edits:
        revalidate()
        def write(source, target):
            if chapter['number'] == 3:
                return writer.apply(source, target, chapter['id'], edits, photo_result=evidence)
            changed = writer.apply(source, target, chapter['id'], edits)
            if changed and information and information.report.groups:
                from backend.infrastructure.office.report_authoring.matrix_sync import guard_method_edit
                guard_method_edit(source, target, information.report)
            return changed

        updated = service._updated_copy(state, context, output, 'chapter_update', rev,
            write, revalidate, evidence, before_commit=validate_header if header_token else None)
        if updated.revision != rev:
            return updated
    prior = _review_record(state, output) if record else None
    if record and (not prior or prior.get('needs_recheck') or any(prior.get(k) != v for k, v in record.items())):
        revalidate()
        # Attestation is metadata on these exact bytes; do not generate an identical Word file.
        return service.repository.save(replace(state, outputs=(*state.outputs[:-1],
            {**output, 'conclusion_review': record})), rev)
    return state
