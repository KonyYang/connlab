"""A shared revision and current-output check for Chapters 4 and 5."""
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.matrix_sync import guard_method_edit
from backend.infrastructure.office.report_authoring.table_document import write_tables
from .chapters import ChapterEdit, _read
from .methods import check_method_sources
from .summary_workspace import chapter_source
from .table_comparison import compare_tables, retained


def _review_changes(chapters, requests, stamps):
    changes, numbers, kept, sources, blocks, patterns = {}, [], [], [], [], {}
    image_bytes = 0
    for entry in requests:
        chapter = next((c for c in chapters if c['id'] == entry['chapter_id']), None)
        if not chapter or chapter['number'] not in (4, 5) or chapter['number'] in numbers:
            raise ValueError('Choose the current description and methods tables once each.')
        numbers.append(chapter['number'])
        edits = entry['edits']
        check_method_sources(chapter, edits, entry['method_sources'])
        sources.extend(entry['method_sources'])
        changes[chapter['id']] = edits
        for edit in edits:
            blocks.append(edit['id'])
            for decision in edit.get('keep', []):
                ident = edit['id'], decision['row'], decision['column']
                if ident not in stamps:
                    raise ReportAuthoringConflict('Review the changed Matrix value before keeping this wording.')
                kept.append(stamps[ident])
            for note in edit.get('notes', []):
                if note.get('pattern_id'):
                    patterns[note['id']] = note['pattern_id']
            image_bytes += sum(len(image.get('content', '')) for figure in edit.get('figures', [])
                               for image in figure['images'])
    if image_bytes > 70_000_000:
        raise ValueError('Choose up to 50 MiB of method images in one save.')
    return changes, dict(chapter=max(numbers), affected_chapters=numbers, target_blocks=blocks,
                         method_sources=sources, wording_templates=patterns, table_wording=kept)


def prepare_tables(service, state, context, output, path, request, *, projected_rows=(), prior_rows=()):
    project_id = state.project_id
    info = service.read_information(project_id, context) if service.read_information else None
    groups = info.report.groups if info else ()
    chapters = WordChapters().inspect(path, table_objects=True)
    ancestors = list(service.document_review._ancestors(state, output))
    stamps = compare_tables(chapters, groups, info and info.table_signature, retained(ancestors))
    changes, evidence = _review_changes(chapters, request['chapters'], stamps)

    def validate():
        if info and service.read_information(project_id, context).signature != info.signature:
            raise ReportAuthoringConflict('Project information changed. Review the current Matrix before saving.')
        for parent in ancestors:
            if parent['operation'] == 'prepare_base':
                original = parent.get('evidence', {})
                if state.live is None and original.get('source_mode') and original.get('source_sha256'):
                    service.sections.read_source(project_id, original['source_sha256'], original['source_mode'])
                break

    projected = ()

    def generate(source, target):
        nonlocal projected
        changed = write_tables(source, target, changes, evidence)
        if changed and evidence.get('figure_remap'):
            from .figure_receipts import record_references
            projected = record_references(service, state, context, source, target, evidence, evidence,
                                          projected_rows=projected_rows, prior_rows=prior_rows)
        if changed and groups and 5 in evidence['affected_chapters']:
            guard_method_edit(source, target, info.report)
        return changed

    validate()
    from .figure_receipts import guard_drafts
    return ChapterEdit(state, evidence, generate, validate,
                       lambda: guard_drafts(service, state, context, evidence, projected=projected))


def save_tables(service, project_id, output_id, request):
    revision = request['expected_revision']
    state, context, output, path = _read(service, project_id, output_id, revision)
    state, base = chapter_source(service, state, context, request)
    plan = prepare_tables(service, state, context, output, base or path, request)

    def generate(source, target):
        return plan.generate(base or source, target)

    return service._updated_copy(state, context, output, 'chapter_update', revision, generate,
                                 plan.revalidate, plan.evidence, before_commit=plan.before_commit)
