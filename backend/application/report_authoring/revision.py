"""Create a distinct, bound internal report revision from the exact current Word."""
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from .delivery import digest
from .first_report import preparing
from .live import bound, latest
from backend.domain.report_authoring import ReportAuthoringConflict, report_file_at_revision, report_file_revision
from backend.infrastructure.office.report_authoring.revision import WordReportRevision


_MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


def _next_level(level):
    for index in range(len(level) - 1, -1, -1):
        if level[index] != 'Z':
            return level[:index] + chr(ord(level[index]) + 1) + 'A' * (len(level) - index - 1)
    return 'A' * (len(level) + 1)


def _next_destination(service, project_id, target):
    snapshot = service.delivery.workspace.live_snapshot(project_id, target.name)
    if any(item['current'] for item in snapshot['items']):
        existing = next(item for item in snapshot['items'] if item['current'])
        raise ReportAuthoringConflict(f'{Path(existing["target"]).name} already exists. '
                                      'Keep the existing files and review the project folder before retrying.')
    return snapshot


def _plan(service, project_id, revision, output_id, *, revision_level=None):
    state, _ = service._editable(project_id, revision)
    output = service._current_output(state, output_id)
    live = service.live
    if not bound(state) or preparing(state):
        raise ReportAuthoringConflict('Connect and save the current Internal Report before creating a revision.')
    live.require_write(state)
    location = live._location(state)
    current = location.bound(state.live)
    current_level = report_file_revision(current.name)
    if not current_level:
        raise ValueError('The Internal Report filename must end in _Rev_A.docx or its current revision.')
    next_level = revision_level.upper() if revision_level is not None else _next_level(current_level)
    if (len(next_level), next_level) <= (len(current_level), current_level):
        raise ValueError(f'Choose a report revision later than Rev. {current_level}.')
    target = location.path(report_file_at_revision(current.name, next_level))
    destination = _next_destination(service, project_id, target)
    retained = latest(state)
    service.assets.read(project_id, retained)
    source = service.assets.path(project_id, retained)
    dates_tested = WordReportRevision().inspect_dates(source, location.number, current_level)
    customer_name = service.delivery._customer_destination(destination)['file_name']
    details = {'current_level': current_level, 'next_level': next_level,
               'source_file_name': current.name, 'target_file_name': target.name,
               'customer_file_name': customer_name, 'dates_tested': dates_tested}
    token = digest([project_id, revision, output_id, retained.sha256, location.binding(current), destination, details])
    return state, output, location, source, target, destination, {**details, 'preview_sha256': token}


def preview(service, project_id, expected_revision, output_id, *, revision_level=None):
    return _plan(service, project_id, expected_revision, output_id, revision_level=revision_level)[-1]


def create(service, project_id, request):
    revision, output_id = request['expected_revision'], request['output_id']
    state, output, location, source, target, destination, details = _plan(
        service, project_id, revision, output_id, revision_level=request.get('revision_level'))
    if request['preview_sha256'] != details['preview_sha256']:
        raise ReportAuthoringConflict('The report or destination changed. Cancel the new row and choose Add revision to review the current report.')
    issue_date = request['revision_date']
    entry = (details['next_level'], request['affected_pages'], request['description'],
             f'{issue_date.day:02d}/{_MONTHS[issue_date.month - 1]}/{issue_date.year:04d}')
    with TemporaryDirectory(prefix='connlab-revision-') as directory:
        draft = Path(directory) / 'report.docx'
        WordReportRevision().create(source, draft, location.number, details['current_level'], entry, request['dates_tested'])
        content = draft.read_bytes()

    live = service.live
    artifact = live._artifact(state, target, content)
    record = {'output_id': artifact.source_id, 'artifact': asdict(artifact), 'base_source_id': state.base_source_id,
              'parent_output_id': output['output_id'], 'operation': 'new_report_revision',
              'status': 'needs_review', 'issues': output['issues'],
              'live_reason': f'Created report revision {details["next_level"]}',
              'evidence': {'chapter': 8, 'previous_revision': details['current_level'],
                           'new_revision': details['next_level']}}
    updated = replace(state, live={**state.live, **location.binding(target)}, outputs=(*state.outputs, record))

    def publish():
        live.require_write(state)
        if live._location(state) != location or _next_destination(service, project_id, target) != destination:
            raise ReportAuthoringConflict('The report location changed. Cancel the new row and choose Add revision again.')
        live.ensure_current(state)
        service.assets.read(project_id, latest(state))
        # New versions are installed exclusively. The old bound file stays in place
        # even if file publication succeeds but the database commit is interrupted.
        live.files.publish(target, content, None, None)
        live.ensure_current(state)

    return service.repository.save_with_file(updated, revision, publish)
