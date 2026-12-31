"""Chapter-scoped edits reuse the authoring revision, retained bytes and working-copy chain."""
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from hashlib import sha256
import json
import re

from .submission import save_metadata
from backend.domain.report_authoring import ReportAuthoringConflict, ReportAuthoringState, ReportSource
from backend.application.report_authoring.llcr_projection import applied_dataset_evidence
from .sample_photos import prepare_photos, show_sample_links, record_sample_links, record_sample_photos
from .sample_grid import restore_grid, record_grid
from .group_photos import show_sources, reviewed_target, prepare_group, verify_group
from .conclusion_draft import conclusion_draft
from .purpose_wording import purpose_suggestions
from .internal_state import imported_revision
from .summary_workspace import chapter_source, current_summary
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
    return _checked_output(service, project_id, output_id, revision)[:4]


def _checked_output(service, project_id, output_id, revision):
    state, context = service._editable(project_id, revision)
    output = service._current_output(state, output_id)
    source = ReportSource(**output['artifact'])
    data = service.assets.read(project_id, source)
    return state, context, output, service.assets.path(project_id, source), data


def _original_outcomes(service, project_id, context, path, rows):
    # The public coverage model intentionally contains only step identities.
    # Look up the approved conditions only if the conclusion needs an original.
    if context.get('matrix_id') and getattr(service, 'worksheet', None):
        plan = service.worksheet()._plan(project_id, context['matrix_id'])
        by_step = {(group['id'], row['row_id'], row['token']): row
                   for group in plan['groups'] for row in group['rows']}
        rows = [dict(row, inspection_plan=by_step.get(_key(row))) for row in rows]
    return historical_step_outcomes(path, rows)


def preview_conclusion(service, project_id, output_id, revision, scope, details=None):
    from .wording_scope import evidence_details, selected_rows
    from .wording_workflow import describe
    state, context, output, path = _read(service, project_id, output_id, revision)
    base = service._source(state, output['base_source_id'])
    read_word = partial(_original_outcomes, service, project_id, context, path)
    warnings = []
    coverage = service.working_coverage(state,context)
    rows = selected_rows(coverage, scope)
    checked = evidence_details(service,state,rows,details)
    text = conclusion_draft(coverage['rows'], scope, warnings=warnings,
                            read_word_outcomes=read_word if base.role == 'original' else None)
    options = {}
    if service.read_information:
        chapter = next((c for c in WordChapters().inspect(path) if c['number']==2),None)
        if chapter:
            info = service.read_information(project_id,context)
            wording = describe(service,state,context,output,chapter,info,scope=scope,details=checked,coverage=coverage)
            options['wording'] = wording
            if wording.get('suggestion'):
                text = wording['suggestion']
            elif wording.get('mismatched_result'):
                text = 'The selected measurements require review against the Matrix.'
            elif (checked.get('kind') == 'measurement' and set(checked) == {'kind', 'result_id'}
                  and wording.get('values', {}).get('max_rise')):
                # Release review can inspect one applied reading without a matching
                # sentence. Retain the reason and never substitute a generic claim.
                text = ''
            elif checked or 'omits a failure' in wording.get('reason', ''):
                raise ValueError(wording.get('reason') or 'Review the selected scope before drafting.')
    service._editable(project_id, revision)
    if warnings:
        options['warnings'] = warnings
    return {'text': text, **options}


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


def _snapshot(service, state, context, scope, source_ids, version=2, *, coverage=None, info=None):
    coverage = coverage or service.working_coverage(state, context)
    rows = {_key(row): row for row in coverage['rows']}
    results = {r['result_id']: r for r in state.results}
    evidence, missing = [], []
    receipt = applied_dataset_evidence(state.outputs) or {}
    for step in sorted({_key(step) for step in scope}):
        row = rows.get(step, {})
        applied = row.get('applied_result_ids', [])
        if version == 1:
            ids = row.get('usable_result_ids', []) or applied
            evidence.append([step, row.get('status'), sorted(ids), sorted(applied),
                             [_hash(results[i]) for i in sorted(ids) if i in results], row.get('reasons', []),
                             row.get('word_differences', [])])
        else:
            # LLCR reconciliation adds location and import metadata to a dataset receipt.
            # Only the verified dataset identity and content describe the observation.
            adopted = [_hash(results[i]) if i in results else _hash(i) if i.startswith('worksheet:') else
                       _hash([i, receipt.get('dataset_id'), receipt.get('sha256')]) for i in sorted(applied)]
            evidence.append([step,row.get('status'),adopted,row.get('word_differences',[]),
                             row.get('test_item'),row.get('requirement')])
        if row.get('status') not in {'ready', 'not_applicable'} or (version != 1 and not applied):
            missing.append(dict(zip(KEYS, step)))
    refs = []
    for ident in sorted(set(source_ids)):
        source = service._source(state, ident)
        if source.role == 'layout_reference':
            raise ValueError('Choose current project evidence for Conclusions. A historical layout cannot support a result.')
        latest = next(s for s in reversed(state.sources) if service._source_family(s) == service._source_family(source))
        service.assets.read(state.project_id, source)
        refs.append([ident, source.sha256, latest.source_id])
    if version != 1 and service.read_information:
        info = info or service.read_information(state.project_id,context)
        from .wording_evidence import matrix_rules
        rules = matrix_rules(info)
        evidence.append([rules.get(key) for key in sorted({_key(step) for step in scope})])
        evidence.append([info.report.product_name,info.report.test_description,
                         info.report.applicable_specification,info.basis_review])
    return _hash([context['matrix_id'], evidence, refs]), missing


def _word_contents(chapter, edits=()):
    edits = {edit['id']: edit for edit in edits}
    contents = []
    for block in chapter['blocks']:
        change = edits.get(block['id'], {})
        value = (change.get('text') if block['kind'] == 'paragraph' else change.get('rows'))
        if value is None:
            value = block.get('text', block.get('rows'))
        if change.get('paragraphs') is not None:
            contents.extend(('paragraph', p) for p in change['paragraphs'] if p.strip())
        elif value:
            contents.append((block['kind'], value))
        if change.get('table_after'):
            contents.append(('table', change['table_after']))
    return contents


def _word_snapshot(chapter, edits=(), version=2):
    contents = _word_contents(chapter, edits)
    if version == 1:
        return _hash(contents)
    # Normalizing whitespace keeps line wrapping or paragraph formatting out of the review.
    normalized = []
    for kind, value in contents:
        if kind == 'paragraph':
            value = ' '.join(value.split())
            if not value:
                continue
            if normalized and normalized[-1][0] == 'paragraph':
                normalized[-1][1] += ' ' + value
                continue
        normalized.append([kind, value])
    return _hash(normalized)


def unfilled_variables(text):
    # Also catch a partially deleted tag left by a manual edit.
    return set(re.findall(r'\{\{[^{}]*\}\}|\{\{|\}\}|\[\s*Enter\b[^\[\]\n]*\]?|\bEnter\s+[\w -]+\]', text, re.I))


def _unfilled(chapter, edits=()):
    contents = _word_contents(chapter, edits)
    values = [text for kind, value in contents for text in
              ([value] if kind == 'paragraph' else [cell for row in value for cell in row])]
    return sorted({field for value in values for field in unfilled_variables(value)})


def _conclusion_text(chapter, edits=()):
    # Some legacy reports have Group ... Test Results without a numbered Chapter 6.
    # Requirements and per-row verdict labels are not narrative. Keep claims,
    # including protected cells, in the claim check and leave the fingerprint intact.
    from backend.infrastructure.office.report_authoring.results_worksheet import is_group_result_grid
    from backend.modules.test_plan.matrix_step_sequence_validation import parse_step_tokens
    parts = []
    heading = ''
    for kind, value in _word_contents(chapter, edits):
        if kind == 'paragraph':
            parts.append(value)
            heading = value.strip()
            continue
        grid = is_group_result_grid(heading, value)
        for index, row in enumerate(value):
            if grid and index and row[1].strip():
                tokens, problems = parse_step_tokens(row[0], normalize_editor_suffix=True)
                if len(tokens) == 1 and not problems:
                    # The requirement may itself say "approved" or "must pass".
                    comment = '' if row[5].strip().casefold() == 'pass' else row[5]
                    row = [row[0], row[1], row[3], row[4], comment]
            parts.extend(row)
        heading = ''
    return ' '.join(parts)


def conclusion_status(service, state, context, output, chapter=None, *, coverage=None, info=None,
                      chapter_resolved=False):
    review = _review_record(state, output)
    if chapter is None and not chapter_resolved and output.get('artifact', {}).get('file_name','').lower().endswith('.docx'):
        source = ReportSource(**output['artifact'])
        service.assets.read(state.project_id, source)
        matches = [c for c in WordChapters().inspect(service.assets.path(state.project_id, source)) if c['number'] == 2]
        if len(matches) > 1:
            return dict(status='stale', conflict='Multiple Conclusions sections require review.')
        chapter = next(iter(matches), None)
    if chapter:
        from .conclusion_consistency import conflict
        coverage = coverage or service.working_coverage(state, context)
        if info is None and service.read_information:
            info = service.read_information(state.project_id, context)
    result = _review_status(service, state, context, chapter, review, coverage, info)
    if chapter:
        # Review lineage and semantic validity are independent. A current
        # legacy fingerprint alone cannot clear an evidence conflict.
        result['conflict'] = conflict(_conclusion_text(chapter), coverage, state, context, info, result)
    return result


def _review_status(service, state, context, chapter, review, coverage, info):
    fields = _unfilled(chapter) if chapter else []
    if not review:
        return {'status': 'unreviewed', 'scope': [], 'source_ids': [], 'note': '', 'unfilled_fields':fields}
    try:
        fingerprint, missing = _snapshot(service, state, context, review['scope'], review['source_ids'],
                                         review.get('fingerprint_version',1), coverage=coverage, info=info)
    except (OSError, ValueError, LookupError):
        fingerprint, missing = None, review['scope']
    same = (not review.get('needs_recheck') and chapter and review.get('word_fingerprint') ==
            _word_snapshot(chapter, version=review.get('fingerprint_version', 1))
            and review['fingerprint'] == fingerprint)
    return {**review, 'status': 'current' if same else 'stale', 'unfilled_fields':fields,
            'steps_without_reviewed_measurements': missing}


def directory(service, project_id, output_id, revision):
    state, context = service.state(project_id)
    if state.revision != revision:
        raise ReportAuthoringConflict('Report sources changed. Reload the current chapters.')
    output = service._current_output(state, output_id)
    if (state.live or {}).get('internal'):
        from .internal_content import chapters as internal_chapters
        chapters, numbers = internal_chapters(state)
    else:
        _, _, _, path, data = _checked_output(service, project_id, output_id, revision)
        chapters, numbers = WordChapters().report_outline(path, data)
    information = (service.read_information(project_id, context) if service.read_information
                   and any(chapter['number'] in (0, 1, 2, 4, 5) for chapter in chapters) else None)
    if information and any(c['number'] in (4, 5) for c in chapters):
        from .table_comparison import compare_tables, retained
        if base := current_summary(service, state, context, information=information):
            tables = {c['number']: c for c in base.chapters if c['number'] in (4, 5)}
            chapters = [tables.get(c['number'], c) for c in chapters]
        compare_tables(chapters, information.report.groups, information.table_signature,
                       retained(service.document_review._ancestors(state, output)))
        for table_chapter in chapters:
            if table_chapter['number'] in (4, 5) and information.matrix_revision:
                table_chapter.update(matrix_id=information.report.confirmed_matrix_id,
                                     matrix_revision=information.matrix_revision)
    for chapter in chapters:
        if chapter['number'] == 6:
            from .report_notes import check_note_groups, projects_current_steps
            check_note_groups(chapter, context, generated=projects_current_steps(service, state, context))
        if chapter['number'] in (3, 6):
            show_sources(service, state, output, chapter)
        if chapter['number'] == 5:
            from .methods import method_search_aliases
            for table in chapter['blocks']:
                if table['kind'] == 'table':
                    table['method_aliases'] = method_search_aliases()
        if chapter['number'] == 3:
            ancestors = list(service.document_review._ancestors(state, output))
            restore_grid(chapter, ancestors)
            show_sample_links(chapter, ancestors)
        if chapter['number'] == 0 and information:
            chapter['header'] = header_view(information, chapter)
            if imported_revision(state):
                chapter['header'].update(pending=False, word_values={})
            if state.live is not None:
                for field in chapter['blocks']:
                    if field.get('report_number_alias'):
                        field['editable'] = False
        if chapter['number'] == 2:
            from .conclusion_body import body_conflicts
            from .conclusion_consistency import result_issues
            from .wording_workflow import describe
            coverage = service.working_coverage(state, context)
            review = conclusion_status(service, state, context, output, chapter, coverage=coverage, info=information)
            chapter['conclusion_conflict'] = review.pop('conflict', '')
            chapter['body_conflicts'] = body_conflicts(_conclusion_text(chapter), chapters, coverage, review)
            chapter['review'] = review
            if information:
                chapter['wording'] = describe(service, state, context, output, chapter, information, coverage=coverage)
            scope = review['scope'] if review['status'] == 'current' else None
            chapter['result_issues'] = list(result_issues(coverage, state, information, scope))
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
    if information:
        from .wording_workflow import describe, purpose_conditions
        for chapter in chapters:
            if chapter['number'] == 1:
                chapter['wording'] = describe(service, state, context, output, chapter, information,
                                              conditions=purpose_conditions(chapters))
    if information:
        from .report_facts import add_chapter_facts
        add_chapter_facts(chapters, information, numbers)
    from .revision import initial_details
    initial = initial_details(service, state, output, chapters)
    if initial:
        chapter, details = initial
        chapter['initial_revision'] = details
    from .revision_archive import show_removable_row
    show_removable_row(service, state, chapters)
    result = {'output_id': output_id, 'revision': revision, 'chapters': chapters}
    if information:
        result['information'] = information.summary(state)
    return result


@dataclass(frozen=True)
class ChapterEdit:
    """The copy writer and checks are shared. Only the save path retains new assets."""
    state: ReportAuthoringState
    evidence: dict
    generate: Callable | None
    revalidate: Callable
    before_commit: Callable | None = None
    retain: Callable | None = None


def prepare_chapter(service, state, context, output, path, request, *, files=(), projected_rows=(),
                    staged_photos=None, prior_rows=()):
    project_id = state.project_id
    if request['chapter_id'] == HEADER_ID:
        writer = WordHeaders()
        chapter = writer.inspect(path)
    else:
        writer = WordChapters()
        chapter = next((c for c in writer.inspect(path) if c['id'] == request['chapter_id']), None)
    if not chapter:
        raise ReportAuthoringConflict('The Word chapter changed. Reload its current contents.')
    edits = request.get('edits', [])
    if chapter['number'] not in (1,2) and any(e.get('paragraphs') is not None for e in edits):
        raise ValueError('Natural paragraphs are only available for Purpose and Conclusions.')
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
        edits = apply_header_source(service.read_information(project_id, context), chapter, header_token, edits,
                                    auto_fill=not imported_revision(state))
    record = None
    input_review = request.get('review')
    draft = request.get('draft_scope')
    if draft and (chapter['number'] != 2 or input_review or not edits):
        raise ValueError('Save the draft scope with an unreviewed conclusion edit.')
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
        coverage = service.working_coverage(state, context)
        info = service.read_information(state.project_id, context) if service.read_information else None
        fingerprint, missing = _snapshot(service, state, context, scope, source_ids, coverage=coverage, info=info)
        note = input_review['note'].strip()
        from .wording_scope import evidence_details, selected_rows, check_review
        rows = selected_rows(coverage, scope)
        checked = evidence_details(service, state, rows, input_review.get('details'))
        body = _conclusion_text(chapter, edits)
        from .conclusion_basis import review_basis
        from .wording_evidence import matrix_rules
        measured = check_review(body, coverage, rows, checked, state, context,
                                rules=matrix_rules(info) if info else {},
                                basis=review_basis(info) if info else None,
                                product=info.report.product_name if info else '')
        if checked.get('source_id') and checked['source_id'] not in source_ids:
            raise ValueError('Include the current supporting source in this review.')
        if missing and not measured and (not source_ids or not note):
            raise ValueError('For a scope without reviewed measurements, cite the supporting report and explain its coverage.')
        record = {'matrix_id': context['matrix_id'], 'scope': scope, 'source_ids': source_ids, 'note': note,
                  'fingerprint': fingerprint, 'fingerprint_version': 2, 'word_fingerprint': _word_snapshot(chapter, edits)}
        if checked:
            record['details'] = checked
    photos = request.get('photo_plan') or request.get('photos', [])
    group = reviewed_target(chapter, context, request) if request.get('group_id') else None
    if photos and chapter['number'] != 3 and not group:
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
    if chapter['number'] in (1,2) and edits:
        from .wording_workflow import changed_origin
        evidence['wording'] = {str(chapter['number']): changed_origin(chapter,edits,record)}
    if draft:
        from .wording_scope import evidence_details, selected_rows
        coverage = service.working_coverage(state, context)
        scope = draft['scope']
        details = evidence_details(service, state, selected_rows(coverage, scope), draft.get('details'))
        sources = [details['source_id']] if details.get('source_id') else []
        stamp, _ = _snapshot(service, state, context, scope, sources, coverage=coverage)
        evidence['wording']['2']['draft_scope'] = dict(
            scope=scope, details=details, source_ids=sources, fingerprint=stamp)
    if chapter['number'] == 1:
        evidence['purpose_matrix_id'] = context['matrix_id']
    if request.get('method_sources'):
        from .methods import check_method_sources
        check_method_sources(chapter, edits, request['method_sources'])
        evidence['method_sources'] = request['method_sources']
    if record is not None:
        evidence['conclusion_review'] = record
    elif chapter['number'] == 2 and edits:
        evidence['conclusion_edited'] = _word_snapshot(chapter) != _word_snapshot(chapter, edits)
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
        if group:
            prepared = prepare_group(service, state, context, output, group, photos, files,
                                     staged_photos=staged_photos)
            if prepared is None:
                return None
            state, images, assignments, retain_and_check = prepared
            evidence['result_group'] = dict(group_id=group['group_id'], group_label=group['group_label'],
                                            matrix_id=context['matrix_id'])
        else:
            state, images, assignments, retain_and_check = prepare_photos(
                service, state, context, output, photos, files, chapter, edits, staged_photos=staged_photos)

        projected = ()

        def generate(source, target):
            nonlocal projected
            result = {}
            changed = writer.apply(source, target, chapter['id'], edits,
                                   sample_photos=images, photo_result=result)
            if group:
                verify_group(writer, target, group, images, result)
                evidence['result_group']['slot_ids'] = result['slot_ids']
            record_sample_photos(evidence, assignments, result, group=bool(group))
            from .figure_receipts import record_references
            projected = record_references(service, state, context, source, target, result, evidence,
                                          projected_rows=projected_rows, prior_rows=prior_rows)
            return changed

        from .figure_receipts import guard_drafts
        return ChapterEdit(state, evidence, generate, revalidate,
                           lambda: guard_drafts(service, state, context, evidence, projected=projected), retain_and_check)

    if edits:
        revalidate()
        def write(source, target):
            if chapter['number'] in (1,2,3):
                changed = writer.apply(source, target, chapter['id'], edits, photo_result=evidence)
                if record and changed:
                    actual = next(c for c in writer.inspect(target) if c['number']==2)
                    record['word_fingerprint'] = _word_snapshot(actual)
                return changed
            tracking = {'photo_result': evidence} if chapter['number'] is None else {}
            changed = writer.apply(source, target, chapter['id'], edits, **tracking)
            if changed and information and information.report.groups:
                from backend.infrastructure.office.report_authoring.matrix_sync import guard_method_edit
                guard_method_edit(source, target, information.report)
            return changed

        return ChapterEdit(state, evidence, write, revalidate, validate_header if header_token else None)
    return ChapterEdit(state, evidence, None, revalidate)


def save_chapter(service, project_id, output_id, request, *, files=()):
    rev = request['expected_revision']
    state, context, output, path = _read(service, project_id, output_id, rev)
    state, base = chapter_source(service, state, context, request)
    plan = prepare_chapter(service, state, context, output, base or path, request, files=files)
    if plan is None:
        return state
    evidence = plan.evidence
    if plan.generate:
        def generate(source, target):
            changed = plan.generate(base or source, target)
            if plan.retain:
                plan.retain()
            return changed

        updated = service._updated_copy(plan.state, context, output, 'chapter_update', rev,
            generate, plan.revalidate, evidence, before_commit=plan.before_commit)
        if updated.revision != rev:
            if evidence['chapter'] in (1,2) and updated.live is None:
                from .wording_workflow import record_selection
                record_selection(service,updated,evidence['wording_templates'].values())
            return updated
    record = evidence.get('conclusion_review')
    prior = _review_record(state, output) if record else None
    if record and (not prior or prior.get('needs_recheck') or prior.get('details') != record.get('details')
                   or any(prior.get(k) != v for k, v in record.items())):
        plan.revalidate()
        # Attestation is metadata on these exact bytes; do not generate an identical Word file.
        return save_metadata(service, replace(state, outputs=(*state.outputs[:-1],
            {**output, 'conclusion_review': record})), rev)
    return state
