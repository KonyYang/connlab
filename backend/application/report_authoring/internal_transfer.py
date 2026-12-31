"""User-initiated, review-bound one-time transfers. Never synchronize a source on read."""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from backend.domain.report_authoring import (
    ReportAuthoringConflict as Conflict,
    ReportContentExtractionError,
    ReportTemplateContentConflict,
)
from backend.shared.office_trace import event
from .internal_state import (
    initial, is_internal, legacy_adoptable, legacy_template_allowed, persist, require_revision, uses_report_content,
)
from .live import latest
from .photo_evidence import photo_dependencies
from .project_information import digest
from .submission import formal_report_asset


class SavedDraftUnavailable(Conflict):
    """The exact saved draft cannot become an independent working report."""


def _draft_unavailable(live, state, detail=''):
    if detail:
        action = f'{detail} Review the retained report in Recover or import.'
    elif legacy_template_allowed(state, live.release(state)):
        action = 'Check the approved template in Settings or review the retained report in Recover or import.'
    else:
        action = 'Check the approved template in Settings or use the report revision workflow.'
    return SavedDraftUnavailable('The saved editor version could not be opened as independent report content. ' + action)


def _summary(data):
    from backend.infrastructure.office.report_authoring.internal_inventory import inventory
    return inventory(data)


def _material(live, state, choice, file_name, checksum, upload):
    project = state.project_id
    if choice == 'retained':
        if not state.outputs:
            raise Conflict('There is no retained report in this project.')
        item = latest(state)
        return item.file_name, live.service.assets.read(project, item)
    if choice == 'project':
        found, _ = live._discover(live._location(state))
        for path, data in found:
            if path.name == file_name and sha256(data).hexdigest() == checksum:
                return path.name, data
        raise Conflict('The selected project report changed. Review the source again.')
    if choice != 'published' or not file_name or Path(file_name).name != file_name or ':' in file_name:
        raise ValueError('Select a report file, not a folder or a path.')
    return file_name, upload


def _differences(earlier, later):
    """Compare chapter identity including appendix position, not just a display number."""
    def keys(items):
        return {(i, block['title']):digest(block) for i, block in enumerate(items)}
    a, b = keys(earlier), keys(later)
    return [title for i, title in sorted(set(a)|set(b)) if a.get((i, title)) != b.get((i, title))]


def _inputs(service, project):
    context = service.project_context(project)
    matrix = context.get('matrix_id')
    if not matrix:
        return context, [], digest(context)
    store = service.worksheet().store
    rows = store.rows(project, matrix)
    return context, rows, digest([context, rows, store.management_events(project)])


def _retain_issued_proof(live, state, artifact):
    """Use existing issued bytes or bind the verified old asset to its exact receipt."""
    if not live.release(state)['issued']:
        return state.delivery
    service = live.service
    existing = formal_report_asset(service, state, artifact.source_id)
    if existing:
        service.assets.read(state.project_id, existing)
        return state.delivery
    delivery = state.delivery or {}
    item = next((item for item in delivery.get('items', ()) if item['role'] == 'internal'), {})
    if (delivery.get('status') != 'completed' or delivery.get('formal_release') is not True
            or (delivery.get('scope') or {}).get('kind') == 'interim'
            or delivery.get('output_id') != artifact.source_id or delivery.get('output_sha256') != artifact.sha256
            or item.get('sha256') != artifact.sha256 or item.get('file_name') != artifact.file_name):
        raise Conflict('The issued copy needs an exact delivery receipt before its working content can be migrated.')
    return {**delivery, 'reviewed_internal_asset': asdict(replace(artifact, role='delivery_evidence'))}


def _retained_layout_origin(live, state):
    if live.release(state)['issued']:
        return None
    origin = next((source for source in state.sources if source.source_id == state.base_source_id), None)
    if origin is None or origin.role not in {'original', 'layout_reference'}:
        return None
    actual_sources = {item.source_id for item in state.mappings}
    actual_sources.update(item['source_id'] for item in state.results if item.get('source_id'))
    ancestors = tuple(live.service.document_review._ancestors(state, state.outputs[-1]))
    actual_sources.update(photo_dependencies(ancestors))
    actual_sources.update(decision['source_id'] for item in ancestors for decision in item.get('region_decisions', ()))
    if origin.source_id in actual_sources:
        return None
    imported = (state.live or {}).get('imported_issued', ())
    if any(item['source_id'] == origin.source_id or item.get('sha256') == origin.sha256 for item in imported):
        return None
    for issue in live.repo.completed_deliveries(state.project_id):
        if issue.get('formal_release') is True and (
                issue.get('output_sha256') == origin.sha256
                or any(item.get('sha256') == origin.sha256 for item in issue.get('items', ()))):
            return None
    return origin


def _review(live, state, choice, name, data, replacing, inputs):
    service = live.service
    project = state.project_id
    ctx, rows, basis = inputs
    details, warnings = [], []
    if data is not None:
        service.inspect_upload(name, data, 'original', ctx['dl_number'])
        outline, details, warnings = _summary(data)
        details.insert(0, name + ' · ' + sha256(data).hexdigest()[:12])
        if state.outputs and latest(state).sha256 != sha256(data).hexdigest():
            source = latest(state)
            old = service.assets.read(project, source)
            previous, _, _ = _summary(old)
            changed = _differences(previous, outline)
            warnings.append('Selected content differs from the retained version. Both versions will be kept.')
            if changed:
                details.append('Changed sections: ' + ', '.join(changed))
    else:
        details.append('Start a new editor version from the approved template and current ConnLab project information and Matrix.')
    if rows:
        label = 'entry' if len(rows) == 1 else 'entries'
        details.append(f'{len(rows)} worksheet {label} kept separately. Tested and previous decisions are retained.')
        warnings.append('Check worksheet differences before applying any result. Blanks are not instructions to clear a cell.')
        for row in rows:
            if 'clear' in (row.get('body_fields') or {}).values():
                details.append('Explicit clearing kept in the worksheet · Step ' + str(row['step_token']))
    if state.outputs:
        details.append('Earlier content remains in History. The project files will not be changed.')
    if choice == 'published':
        warnings.append('Use Add revision before generating the revised report. The issued copy cannot be replaced.')
        details.append('Replace current draft with a recoverable version.' if replacing else
                       'Create a separate revision draft. The issued source is kept read-only.')
    if live.release(state)['issued'] and choice != 'retained':
        raise Conflict('Create a new revision of the issued internal report first.')
    token = digest([project, state.revision, choice, name, sha256(data).hexdigest() if data else '',
                    replacing, basis, details, warnings])
    return dict(review=token, details=details, warnings=warnings)


def _start_from_template(preparation, state, review, preview):
    service = preparation.authoring
    live = service.live
    live.require_write(state, migrating_content=True)
    if not legacy_template_allowed(state, live.release(state)):
        raise Conflict('This report has an existing revision or published source. '
                       'Open the saved editor version or use the report revision workflow.')
    project, revision = state.project_id, state.revision
    facts = _inputs(service, project)
    prepared = preparation._initial_inputs(project, revision, preserve_legacy=state)
    preparation._initial_plan(prepared)
    result = _review(live, state, 'template', '', None, False, facts)
    result['details'].insert(0, prepared.information.template.name)
    result['review'] = digest([result['review'], prepared.identity])
    if preview:
        return result
    if not review or review != result['review']:
        raise Conflict('The approved template, project or worksheet changed. Review the new editor version again.')

    def check():
        live.require_write(state, migrating_content=True)
        current = preparation._initial_inputs(project, revision, preserve_legacy=state)
        if current.identity != prepared.identity or _inputs(service, project)[2] != facts[2]:
            raise Conflict('The approved template, project or worksheet changed. Review the new editor version again.')

    return initial(preparation, state, inputs=prepared, check=check, review=review)


def transfer(preparation, project, expected_revision, choice, *, file_name='', sha256='', upload=None,
             review='', replacing=False, preview=False, resume=False):
    live = preparation.authoring.live
    service = live.service
    state = require_revision(live, project, expected_revision)
    structured = uses_report_content(state)
    if resume and structured:
        return state
    if (state.live or {}).get('current_workspace'):
        raise Conflict('Edit the current information in ConnLab. Generated files cannot replace it.')
    migrate_retained = choice == 'retained' and not structured
    restart_from_template = choice == 'template' and not structured
    if (choice != 'published' and is_internal(state) and not (migrate_retained or restart_from_template)
            and not (choice == 'project' and legacy_adoptable(state))):
        raise Conflict('This project has already been migrated. Review History before importing another copy.')
    if choice == 'published' and not upload:
        raise ValueError('Select a complete DOCX report.')
    from .save_inputs import _check_recovery
    _check_recovery(service, state)
    if choice == 'template':
        return _start_from_template(preparation, state, review, preview)
    if resume:
        live.require_write(state, migrating_content=True)
    inputs = _inputs(service, project)
    try:
        name, data = _material(live, state, choice, file_name, sha256, upload)
        result = _review(live, state, choice, name, data, replacing, inputs)
    except (LookupError, ValueError, OSError) as exc:
        if resume:
            event('report_saved_draft_check', status='failed', reason='retained_draft_unavailable',
                  error_type=type(exc).__name__)
            raise _draft_unavailable(live, state) from exc
        raise
    capture_content = service.assets.supports_content and (
        choice == 'project' or choice == 'published' and not uses_report_content(state))
    captured = None
    retained_regions = None
    compatibility_reason = ''
    delivery = state.delivery
    if migrate_retained:
        try:
            if not service.assets.supports_content:
                raise Conflict('The saved content store is unavailable.')
            delivery = _retain_issued_proof(live, state, latest(state))
            retained_regions = service.assets.capture_report(data, allow_legacy_statistics=True)
        except (ValueError, OSError) as exc:
            if resume:
                reason = 'independent_content_unavailable'
                detail = ''
                if isinstance(exc, ReportContentExtractionError):
                    reason, detail = exc.reason, str(exc)
                elif isinstance(exc, ReportTemplateContentConflict):
                    reason, detail = 'report_template_content_conflict', str(exc)
                event('report_saved_draft_check', status='failed', reason=reason, error_type=type(exc).__name__)
                raise _draft_unavailable(live, state, detail) from exc
            if is_internal(state):
                raise
            compatibility_reason = str(exc)
            result['warnings'].extend([
                'This report will open in compatibility mode using the existing retained Word copy.',
                compatibility_reason,
            ])
            result['review'] = digest([result['review'], compatibility_reason])
    if capture_content or (choice == 'published' and uses_report_content(state)):
        stored = service.assets.capture_report(data)
        captured = digest(stored)
    elif retained_regions is not None:
        captured = digest(retained_regions)
    if captured is not None:
        result['details'].append('Preserve the accepted report content independently of its Word source.')
        result['review'] = digest([result['review'], captured])
    if preview:
        return result
    if resume:
        review = result['review']
    elif not review or review != result['review']:
        raise Conflict('The source, worksheet or project changed. Review the import again.')
    def check():
        # The draft and group event streams have their own revision counters.
        # Revalidate them while the report transaction holds the writer reservation.
        if _inputs(service, project)[2] != inputs[2]:
            raise Conflict('The worksheet or project changed. Review the selected content again.')
        if choice == 'project' and _material(live, previous, choice, file_name, sha256, upload)[1] != data:
            raise Conflict('The reviewed project report changed during adoption.')
        if captured is not None:
            current_content = service.assets.capture_report(data, allow_legacy_statistics=migrate_retained)
            if digest(current_content) != captured:
                raise Conflict('The approved template changed during adoption. Review the selected content again.')

    previous = state
    marker = dict(state.live or {})
    if choice != 'published':
        marker['migration'] = dict(revision=state.revision, choice=choice, review=review,
                                   prepared_placeholder=bool(marker.get('preparing')),
                                   previous_id=latest(state).source_id if state.outputs else '')
    if choice == 'retained':
        # Do not attach any output, not even when the retained file has a matching name.
        if retained_regions is None:
            marker['migration']['compatibility_reason'] = compatibility_reason
            return persist(live, previous, replace(state, live=marker), 'Opened retained copy in compatibility mode',
                           adoption=True, check=check)
        from .internal_content import project_content
        artifact = latest(state)
        origin = _retained_layout_origin(live, state)
        if origin:
            marker['migration']['layout_origin'] = {'source_id': origin.source_id, 'sha256': origin.sha256}
        alias = (origin.source_id if origin and origin.role == 'original' and origin.sha256 == artifact.sha256
                 else None)
        retained_content = dict(source_id=artifact.source_id, source_sha256=artifact.sha256, regions=retained_regions,
                                accepted_content_source_id=alias)
        projection = project_content(service, state, artifact, data)
        return persist(live, previous, replace(state, live=marker, delivery=delivery), 'Migrated saved report content',
                       adoption=True, check=check, content_storage=True, saved_projection=(projection, retained_content))
    context = service.project_context(project)
    live.require_write(state, migrating_content=capture_content)
    artifact = live._artifact(state, Path(name), data, content_storage=capture_content)
    source = replace(artifact, source_id=uuid4().hex, role='original')
    marker['origin'] = asdict(source)
    if choice == 'published':
        if capture_content or uses_report_content(state):
            # A published import remains authority for its existing revision and must retain exact bytes.
            service.assets.retain(project, source, data)
        issued = dict(file_name=name, sha256=source.sha256, source_id=source.source_id,
                      imported_at=source.created_at)
        marker['imported_issued'] = [*marker.get('imported_issued', []), issued]
        if not replacing:
            marker['draft_id'] = uuid4().hex
        from .revision import imported_name
        target = imported_name(service, context, name, data)
        issued['logical_name'] = target
        artifact = replace(artifact, file_name=target)
    state = replace(state, sources=(*state.sources, source), live=marker)
    record = service._base_record(state, context, source, artifact, [])
    record['evidence'] = {**record.get('evidence', {}), 'internal_import':dict(
        review=review, source_id=source.source_id, choice=choice, replacing=replacing)}
    updated = replace(state, base_source_id=source.source_id, outputs=(*state.outputs, record), assembly_plan=None)
    return persist(live, previous, updated, 'Imported published report' if choice == 'published' else 'Migrated project report',
                   check=check, content_storage=capture_content,
                   accepted_content_source_id=source.source_id if choice == 'project' and capture_content else None)
