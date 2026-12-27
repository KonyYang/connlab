"""Prepare editable chapters in retained storage until the user creates the project Word."""
from dataclasses import dataclass, replace
from hashlib import sha256

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.domain.report_naming import FileNameReview, file_words, named_report
from .project_information import digest, last_sync


def preparing(state):
    return bool((state.live or {}).get('preparing'))


def proposed_name(live, state, report):
    custom = (state.live or {}).get('draft_file_title')
    return named_report(report.report_number, custom) if custom else live.filename(report)


def retained_name(live, state, report):
    """An oversized proposal must not prevent editing the draft, or become a publication target."""
    try:
        return proposed_name(live, state, report)
    except FileNameReview:
        return f'{report.report_number} Report_Rev_A.docx'


def set_draft_name(service, project_id, revision, output_id, title):
    state, _ = service._editable(project_id, revision)
    output = service._current_output(state, output_id)
    if (state.live or {}).get('internal'):
        from .internal_state import name_draft
        return name_draft(service, state, title)
    if not preparing(state) or state.live.get('replacement') or state.live.get('relative_path'):
        raise Conflict('Only an uncreated report can be named here. Keep existing Word files in their original location.')
    live = service.live
    live.require_write(state)
    location = live._location(state)
    check_folder(state, location)
    title = ' '.join(title.split())
    if not title or title != file_words(title):
        raise ValueError('Enter a plain filename description without a path or special characters.')
    name = named_report(location.number, title)
    if state.live.get('draft_file_title') == title:
        return
    if location.path(name).exists():
        raise Conflict('This report filename is already in use. Review the existing Word file before continuing.')
    # No file operation, new Word version, or result signature. Creation rechecks
    # the actual folder, target and project facts under the existing write guard.
    named = {**output, 'artifact': {**output['artifact'], 'file_name': name}}
    updated = replace(state, live={**state.live, 'draft_file_title': title},
                      outputs=(*state.outputs[:-1], named))
    live.repo.save(updated, revision)


def untouched(state):
    return preparing(state) and state.live.get('initial_output') == state.outputs[-1]['output_id']


def begin(preparation, project_id, request):
    service = preparation.authoring
    state, _ = service.state(project_id)
    if preparing(state):
        return
    if state.live is None or state.revision != request.expected_revision or state.outputs:
        raise Conflict('Refresh Report Workbench before starting a report.')
    service.live.require_write(state)
    if service.live.status(state)['status'] != 'new':
        raise Conflict('Check the project folder and any existing reports before starting.')
    preparation.apply(project_id, request, defer_creation=True)


@dataclass(frozen=True)
class ReportStart:
    expected_revision: int
    mode: str = 'standard'
    output_id: str | None = None
    source_id: str | None = None
    selected: tuple = ()
    preview_sha256: str = ''
    confirm_replace: bool = False
    initialize: bool = False


def initialization_choices(preview):
    return [field['id'] for change in preview['changes']
            for field in (change.get('fields') or [change])
            if field.get('automatic', field['default'])]


def check_template_import(live, inputs):
    state = inputs.state
    live.require_write(state)
    if preparing(state):
        check_folder(state, live._location(state))
        if not state.live.get('replacement'):
            status = live.status(state)
            if not status.get('can_create'):
                raise Conflict(status['message'] or 'Check the project folder before importing a template.')
    elif not (state.live or {}).get('relative_path'):
        raise Conflict('Connect the current project report before importing a template.')
    else:
        live.ensure_current(state)


def remember(live, previous, updated, *, replacing=False, before_commit=None):
    """The initial activation is distinct from migration of historical retained reports."""
    live.require_write(previous)
    location = live._location(previous)
    if preparing(previous):
        check_folder(previous, location)
        marker = previous.live
    elif replacing and previous.live and previous.live.get('relative_path'):
        path = live.ensure_current(previous)
        official = previous.outputs[-1]
        marker = dict(preparing=True, folder_identity=location.identity, dl_number=location.number,
                      replacement=dict(binding=location.binding(path), output_id=official['output_id'],
                                       sha256=official['artifact']['sha256']))
        if 'backups' in previous.live:
            marker['backups'] = previous.live['backups']
    else:
        if previous.outputs or previous.live is None:
            raise Conflict('Choose how to continue the existing report first.')
        live._check_available(location)
        marker = dict(preparing=True, folder_identity=location.identity, dl_number=location.number,
                      initial_output=updated.outputs[-1]['output_id'])
    # Assets are addressed by digest. Keep temporary generator names out of previews and exports.
    context = live.service.project_context(previous.project_id)
    replacement = marker.get('replacement')
    name = (replacement['binding']['relative_path'] if replacement else
            retained_name(live, previous, live.service.read_information(previous.project_id, context).report))
    output = updated.outputs[-1]
    named = {**output, 'artifact': {**output['artifact'], 'file_name': name}}
    prepared = replace(updated, live=marker, outputs=(*updated.outputs[:-1], named))
    if before_commit:
        # Use the same revision reservation as Word publication; the draft has no project file yet.
        return live.repo.save_with_file(prepared, previous.revision, before_commit)
    return live.repo.save(prepared, previous.revision)


def check_folder(state, location):
    if state.live['folder_identity'] != location.identity or state.live['dl_number'] != location.number:
        raise Conflict('The project folder or report number changed. Check the original registration before creating.')


def readiness(live, state, location, *, include_file_digest=False, context=None):
    check_folder(state, location)
    if context is None:
        context = live.service.project_context(state.project_id)
    info = live.service.read_information(state.project_id, context)
    pending = state.live.get('replacement')
    try:
        target = location.bound(pending['binding']) if pending else location.path(proposed_name(live, state, info.report))
    except FileNameReview as exc:
        return dict(status='preparing', file_name=exc.proposed, can_create=False, creation_review='', message=str(exc))
    name = target.name
    result = dict(status='preparing', file_name=name, can_create=False, creation_review='', message='')
    replacement = ''
    if pending:
        result['replacement_pending'] = True
        try:
            data = live.files.read(target)
            replacement = sha256(data).hexdigest()
            if replacement != pending['sha256']:
                live.service.inspect_upload(name, data, 'original', location.number)
                result['replacement_changed'] = True
            if live.files.busy(target):
                return dict(result, message='Save and close the existing report in Word before replacing it.')
        except (OSError, ValueError):
            return dict(result, message='The existing project report is unavailable or cannot be verified. '
                        'Check the original Word file before saving this draft.')

    accepted = state.live.get('selected_legacy')
    if not pending:
        found, uncertain = live._discover(location)
        if accepted and accepted['name'] in uncertain:
            original = location.path(accepted['name'])
            if sha256(live.files.read(original)).hexdigest() != accepted['sha256']:
                return dict(result, message='The selected earlier report changed in Word. Review and select it again before creating.')
            uncertain.remove(accepted['name'])
        if len(found) == 1 and not uncertain and found[0][0] == target:
            replacement = sha256(found[0][1]).hexdigest()
        elif found or uncertain or target.exists():
            return dict(result, message='A report appeared in the project folder. Your edits are retained. '
                        'Select More tools → Advanced import → Project folder, or check the folder and retry.')
    previous = last_sync(state)
    review = ''
    if previous or replacement:
        checksum, _ = info.template_identity()
        actual = (info.signature, checksum, context['matrix_id'])
    if previous:
        baseline = (previous.get('signature'), (previous.get('template') or {}).get('sha256'), previous.get('matrix_id'))
        if baseline != actual:
            review = digest([state.revision, name, actual])
    notices = []
    if accepted and location.path(accepted['name']).exists():
        notices.append('The earlier file will be preserved. Keep it outside the approval folder before submission.')
    if review:
        notices.append('Project details or the template changed. Compare project information or create with the current edits.')
    if replacement:
        if not pending:
            notices.append('An internal report with this filename already exists. Review it before replacing.')
        if include_file_digest:
            result['replacement_file_sha256'] = replacement
        replacement = digest([state.revision, location.identity, name, actual, replacement])
    return dict(result, can_create=True, creation_review=review, creation_replace_sha256=replacement,
                message=' '.join(notices))


def verify_create(live, state, location, review, replace_sha256=''):
    if not preparing(state):
        raise Conflict('Refresh and check the current project report before creating.')
    ready = readiness(live, state, location, include_file_digest=True)
    if not ready['can_create']:
        raise Conflict(ready['message'])
    if ready['creation_review'] != review:
        raise Conflict('Project details or the template changed. Refresh and review the current edits before creating.')
    if ready['creation_replace_sha256'] != replace_sha256:
        raise Conflict('Check the existing report and confirm keeping the previous version before replacing.')
    return location.path(ready['file_name']), ready.get('replacement_file_sha256')
