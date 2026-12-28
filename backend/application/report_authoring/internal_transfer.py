"""User-initiated, review-bound one-time transfers. Never synchronize a source on read."""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from backend.domain.report_authoring import (
    ReportAuthoringConflict as Conflict,
)
from .internal_state import initial, is_internal, legacy_adoptable, persist, require_revision
from .live import latest
from .project_information import digest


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
    if choice == 'template':
        if state.outputs:
            raise Conflict('Keep the retained report first. Import another version separately.')
        return '', None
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
        details.append('Start from the approved template. No existing project file will be replaced.')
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


def transfer(preparation, project, expected_revision, choice, *, file_name='', sha256='', upload=None,
             review='', replacing=False, preview=False):
    live = preparation.authoring.live
    service = live.service
    state = require_revision(live, project, expected_revision)
    if choice != 'published' and is_internal(state) and not (choice == 'project' and legacy_adoptable(state)):
        raise Conflict('This project has already been migrated. Review History before importing another copy.')
    if choice == 'published' and not upload:
        raise ValueError('Select a complete DOCX report.')
    from .save_inputs import _check_recovery
    _check_recovery(service, state)
    name, data = _material(live, state, choice, file_name, sha256, upload)
    inputs = _inputs(service, project)
    result = _review(live, state, choice, name, data, replacing, inputs)
    if preview:
        return result
    if not review or review != result['review']:
        raise Conflict('The source, worksheet or project changed. Review the import again.')
    def check():
        # The draft and group event streams have their own revision counters.
        # Revalidate them while the report transaction holds the writer reservation.
        if _inputs(service, project)[2] != inputs[2]:
            raise Conflict('The worksheet or project changed. Review the selected content again.')

    if choice == 'template':
        return initial(preparation, state, check=check)
    previous = state
    marker = dict(state.live or {})
    if choice != 'published':
        marker['migration'] = dict(revision=state.revision, choice=choice, review=review,
                                   prepared_placeholder=bool(marker.get('preparing')),
                                   previous_id=latest(state).source_id if state.outputs else '')
    if choice == 'retained':
        # Do not attach any output, not even when the retained file has a matching name.
        return persist(live, previous, replace(state, live=marker), 'Adopted retained copy', adoption=True, check=check)
    context = service.project_context(project)
    artifact = live._artifact(state, Path(name), data)
    source = replace(artifact, source_id=uuid4().hex, role='original')
    marker['origin'] = asdict(source)
    if choice == 'published':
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
    return persist(live, previous, updated, 'Imported published report' if choice == 'published' else 'Migrated project report', check=check)
