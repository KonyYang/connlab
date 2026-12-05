"""Prepare editable chapters in retained storage until the user creates the project Word."""
from dataclasses import dataclass, replace
from hashlib import sha256

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from .project_information import digest, last_sync


def preparing(state):
    return bool((state.live or {}).get('preparing'))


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
    preview = preparation.preview(project_id, request)
    selected = initialization_choices(preview)
    apply = replace(request, selected=tuple(selected), preview_sha256=preview['preview_sha256'])
    preparation.apply(project_id, apply, defer_creation=True)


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


def needs_confirmation(live, inputs):
    state = inputs.state
    live.require_write(state)
    if preparing(state):
        status = live.status(state)
        if not status.get('can_create'):
            raise Conflict(status['message'] or 'Check the project folder before initializing.')
    elif not (state.live or {}).get('relative_path'):
        raise Conflict('Connect the current project report before initializing.')
    report = inputs.information.report
    return not untouched(state) or bool(report.purpose_revision or report.purpose_text.strip())


def remember(live, previous, updated):
    """The initial activation is distinct from migration of historical retained reports."""
    live.require_write(previous)
    location = live._location(previous)
    if not preparing(previous):
        if previous.outputs or previous.live is None:
            raise Conflict('Choose how to continue the existing report first.')
        live._new_path(previous, location)
        marker = dict(preparing=True, folder_identity=location.identity, dl_number=location.number,
                      initial_output=updated.outputs[-1]['output_id'])
    else:
        check_folder(previous, location)
        marker = previous.live
    # Assets are addressed by digest. Keep temporary generator names out of previews and exports.
    context = live.service.project_context(previous.project_id)
    name = live.filename(live.service.read_information(previous.project_id, context).report)
    output = updated.outputs[-1]
    named = {**output, 'artifact': {**output['artifact'], 'file_name': name}}
    return live.repo.save(replace(updated, live=marker, outputs=(*updated.outputs[:-1], named)), previous.revision)


def check_folder(state, location):
    if state.live['folder_identity'] != location.identity or state.live['dl_number'] != location.number:
        raise Conflict('The project folder or report number changed. Check the original registration before creating.')


def readiness(live, state, location, *, include_file_digest=False):
    check_folder(state, location)
    context = live.service.project_context(state.project_id)
    info = live.service.read_information(state.project_id, context)
    name = live.filename(info.report)
    result = dict(status='preparing', file_name=name, can_create=False, creation_review='', message='')
    found, uncertain = live._discover(location)
    accepted = state.live.get('selected_legacy')
    if accepted and accepted['name'] in uncertain:
        original = location.path(accepted['name'])
        if sha256(live.files.read(original)).hexdigest() == accepted['sha256']:
            uncertain.remove(accepted['name'])
        else:
            return dict(result, message='The selected earlier report changed in Word. Review and select it again before creating.')
    target = location.path(name)
    replacement = ''
    if len(found) == 1 and not uncertain and found[0][0] == target:
        replacement = sha256(found[0][1]).hexdigest()
    elif found or uncertain or target.exists():
        return dict(result, message='A report appeared in the project folder. Your edits are retained. '
                    'Select … → Advanced import → Project folder, or check the folder and retry.')
    previous = last_sync(state)
    review = ''
    if previous or replacement:
        current = info.summary(state)
        actual = (info.signature, current['template_sha256'], context['matrix_id'])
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
