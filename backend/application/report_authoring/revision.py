"""Build successors from the retained report, publishing only on the legacy bound path."""
from dataclasses import asdict, dataclass, replace
from datetime import date
from pathlib import Path
import re
import unicodedata
from tempfile import TemporaryDirectory

from .delivery import digest
from .first_report import preparing
from .live import bound, latest
from .submission import issued_predecessor
from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.domain.report_authoring import (
    ReportAuthoringConflict, ReportSource, customer_report_file_name, report_draft_file_name,
    report_file_at_revision, report_file_revision,
)
from backend.domain.report_naming import FileNameReview, file_words, named_report, naming_issues
from backend.domain.report_revision import matches_report_number
from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.revision import WordReportRevision, is_revision_history_table
from backend.infrastructure.office.report_authoring.word_headers import WordHeaders


_MONTHS = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')
_DRAFT_PLACEHOLDERS = {'initial draft', 'initial draft - not released'}
_DRAFT_DESCRIPTIONS = _DRAFT_PLACEHOLDERS | {
    'draft', 'temporary version', '临时版', '临时版本', '草稿', '草稿版',
    '[description]', '[to be confirmed]', '[to be assigned]',
}


_STATUS = re.compile(
    r'(?P<unissued>not (?:yet )?(?:formally )?(?:released|issued)|unreleased|unissued|(?:尚|暂)?未(?:正式)?发行)'
    r'|(?P<draft>(?:initial )?draft(?: version| report)?|草稿版?|初稿)'
    r'|(?P<interim>interim(?: report| release| version)?|临时版(?:本)?|中期报告)'
)


def _revision_marker(text):
    # Parse only a complete status, never an explanation that mentions a prior draft.
    normalized = unicodedata.normalize('NFKC', text).casefold()
    marker = re.sub(r'\s*[-–—]\s*', ' - ', ' '.join(normalized.split())).strip(' .。')
    if marker in _DRAFT_DESCRIPTIONS:
        return marker
    words = re.sub(r'[\s()\[\]\-:,;]+', ' ', marker).strip()
    words = re.sub(r'^(?:original release |首次发行 ?)', '', words)
    statuses = set()
    offset = 0
    while offset < len(words):
        match = _STATUS.match(words, offset)
        if not match:
            return marker
        statuses.add(match.lastgroup)
        offset = match.end()
        if words.startswith(' ', offset):
            offset += 1
    # An explicit non-issue qualifier takes precedence even on an Interim draft.
    if statuses & {'draft', 'unissued'}:
        return 'draft'
    return 'original release interim' if 'interim' in statuses else marker


def _display_date(issue_date):
    return f'{issue_date.day:02d}/{_MONTHS[issue_date.month - 1]}/{issue_date.year:04d}'


def _iso_report_date(value):
    try:
        if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
            return date.fromisoformat(value).isoformat()
        match = re.fullmatch(r'([0-9]{1,2})[ /-]([A-Za-z]{3})[ /-]([0-9]{4})', value)
        if match:
            day, month, year = match.groups()
            return date(int(year), _MONTHS.index(month.title()) + 1, int(day)).isoformat()
    except ValueError:
        pass  # Unknown or invalid Word dates require explicit user input.
    return ''


def _require_initial_writable(service, state):
    service.live.require_write(state)
    receipts = service.delivery.receipts
    if receipts and receipts.active(state.project_id):
        raise ReportAuthoringConflict('Finish the interrupted delivery before editing the revision record.')


def _first_page_values(chapters, field):
    return [block['text'].strip() for header in chapters if header['number'] == 0
            for block in header['blocks'] if block['header_area'] == 'first' and block['field_key'] == field]


def _initial_target(service, state, output, chapters):
    if not service.live or not (bound(state) or preparing(state)):
        return None
    if any(item.get('source_id') == state.base_source_id for item in state.live.get('imported_issued', ())):
        return None
    name = output['artifact']['file_name']
    if report_file_revision(name) != 'A' or (bound(state) and state.live['relative_path'] != name):
        return None
    registered = state.live.get('dl_number')
    numbers = _first_page_values(chapters, 'report_number')
    if not registered:
        return None
    if (numbers or bound(state)) and (len(numbers) != 1 or not matches_report_number(numbers[0], registered, 'A')):
        return None
    revision_chapters = [chapter for chapter in chapters if chapter['number'] == 8]
    if len(revision_chapters) != 1:
        return None
    chapter = revision_chapters[0]
    tables = [block for block in chapter['blocks'] if is_revision_history_table(block.get('rows'))]
    if len(tables) != 1:
        return None
    table = tables[0]
    rows = table['rows']
    if (len(rows) < 2 or len(rows[1]) != 4 or not all(table['editable_cells'][1])
            or any(cell.strip() for row in rows[2:] for cell in row)
            or any(cell['merge'] is not None or cell['span'] != 1 for cell in table['layout'][1])):
        return None
    level, _, description, release_date = (value.strip() for value in rows[1])
    if level.upper() not in ('', 'A'):
        return None
    marked_draft = (preparing(state) or not (description or release_date)
                    or _revision_marker(description) in _DRAFT_DESCRIPTIONS)
    if not marked_draft and not any(
            ancestor['operation'] in ('initial_report_revision', 'incremental_save')
            and ancestor.get('evidence', {}).get('initial_revision_row') == rows[1]
            for ancestor in service.document_review._ancestors(state, output)):
        return None
    return chapter, table


def initial_details(service, state, output, chapters):
    target = _initial_target(service, state, output, chapters)
    if not target:
        return None
    try:
        _require_initial_writable(service, state)
    except (ReportAuthoringConflict, CurrentReportFileConflictError, OSError, LookupError):
        return None
    chapter, table = target
    _, _, description, release_date = (value.strip() for value in table['rows'][1])
    dates = _first_page_values(chapters, 'report_date')
    chapter['cover_date'] = _iso_report_date(dates[0]) if len(dates) == 1 else ''
    if not description or (not release_date and _revision_marker(description) in _DRAFT_PLACEHOLDERS):
        description = 'Original Release'
    if not release_date:
        release_date = chapter['cover_date']
    return chapter, {'table_id': table['id'], 'row_index': 1, 'description': description,
                     'release_date': _iso_report_date(release_date)}


def prepare_initial(service, state, output, path, request):
    from .chapters import ChapterEdit

    writer = WordChapters()
    chapters = writer.inspect(path, header_reader=WordHeaders())
    target = _initial_target(service, state, output, chapters)
    if not target:
        raise ReportAuthoringConflict('Only the initial record of an unpublished A revision can be edited here.')
    _require_initial_writable(service, state)
    chapter, table = target
    previous = table['rows'][1]
    row = ['A', previous[1] if previous[1].strip() else 'All', request['description'],
           _display_date(request['revision_date'])]
    if row == previous:
        return None
    rows = [table['rows'][0], row, *table['rows'][2:]]

    def generate(source, target):
        return writer.apply(source, target, chapter['id'], [{'id': table['id'], 'rows': rows}])

    def verify_unpublished():
        _require_initial_writable(service, state)

    return ChapterEdit(state, {'chapter': 8, 'initial_revision_row': row}, generate, verify_unpublished,
                       verify_unpublished)


def update_initial(service, project_id, request):
    revision = request['expected_revision']
    state, context = service._editable(project_id, revision)
    output = service._current_output(state, request['output_id'])
    artifact = latest(state)
    service.assets.read(project_id, artifact)
    plan = prepare_initial(service, state, output, service.assets.path(project_id, artifact), request)
    if plan is None:
        return state
    return service._updated_copy(state, context, output, 'initial_report_revision', revision, plan.generate,
                                 plan.revalidate, plan.evidence, before_commit=plan.before_commit)


def download_draft(service, project_id, expected_revision, output_id):
    from backend.infrastructure.office.report_authoring.report_watermark import WordReportWatermark

    state, _ = service._editable(project_id, expected_revision)
    if not (bound(state) or preparing(state)) or not state.outputs:
        raise ReportAuthoringConflict('Connect or prepare the project report before exporting a Draft.')
    current = state.outputs[-1]
    customer = state.customer_outputs[-1] if state.customer_outputs else None
    if (customer and customer['output_id'] == output_id
            and customer['parent_output_id'] == current['output_id']):
        service.delivery.current_customer_path(state, customer)
        output = customer
    else:
        output = service._current_output(state, output_id)

    artifact = ReportSource(**output['artifact'])
    name = report_draft_file_name(artifact.file_name)
    with TemporaryDirectory(prefix='connlab-report-draft-') as directory:
        source, target = Path(directory) / 'source.docx', Path(directory) / 'draft.docx'
        source.write_bytes(service.assets.read(project_id, artifact))
        WordReportWatermark().apply(source, target, 'draft')
        refreshed, _ = service._editable(project_id, expected_revision)
        if output is customer:
            service.delivery.current_customer_path(refreshed, customer)
        return name, target.read_bytes()


def _next_level(level):
    for index in range(len(level) - 1, -1, -1):
        if level[index] != 'Z':
            return level[:index] + chr(ord(level[index]) + 1) + 'A' * (len(level) - index - 1)
    return 'A' * (len(level) + 1)


def imported_name(service, context, file_name, data):
    """Keep the source level until Add revision writes the actual successor header and Chapter 8 row."""
    from .release_consistency import ReleaseCopy

    number = context['dl_number']
    level = report_file_revision(file_name)
    if (level and file_words(file_name) == file_name and file_name.casefold().startswith(number.casefold() + ' ')
            and re.search(r' Report_Rev_[A-Z]+\.docx$', file_name, re.IGNORECASE | re.ASCII)
            and not naming_issues(file_name, number, level)):
        return file_name
    # Only the already-validated DOCX package is consulted. Never open the original path.
    chapters, _ = WordChapters().report_outline(Path('source.docx'), data)
    copy = ReleaseCopy(file_name, chapters)
    rows = copy.history
    candidate = rows[-1][0].upper() if rows and len(rows[-1]) == 4 else ''
    if not re.fullmatch('[A-Z]+', candidate) or not matches_report_number(copy.first('report_number'), number, candidate):
        return f'{number} Imported Report.docx'
    try:
        proposed = named_report(number, file_words(copy.first('title')))
    except FileNameReview:
        # An invalid title must not become a path. Preserve all text in the retained document.
        proposed = named_report(number, '')
    return report_file_at_revision(proposed, candidate)


def _next_destination(service, project_id, target):
    snapshot = service.delivery.workspace.live_snapshot(project_id, target.name)
    if any(item['current'] for item in snapshot['items']):
        existing = next(item for item in snapshot['items'] if item['current'])
        raise ReportAuthoringConflict(f'{Path(existing["target"]).name} already exists. '
                                      'Keep the existing files and review the project folder before retrying.')
    return snapshot


@dataclass(frozen=True)
class _RetainedReport:
    number: str


def _plan(service, project_id, revision, output_id, *, revision_level=None):
    from .internal_state import filename_review, is_internal

    state, context = service._editable(project_id, revision)
    output = service._current_output(state, output_id)
    live = service.live
    if not bound(state) or preparing(state):
        raise ReportAuthoringConflict('Connect and save the current Internal Report before creating a revision.')
    live.require_write(state, new_revision=True)
    internal = is_internal(state)
    if filename_review(state):
        raise ReportAuthoringConflict('Edit the proposed filename before adding a revision.')
    if internal:
        location = _RetainedReport(context['dl_number'])
        current = Path(state.live['relative_path'])
        if (current.name != latest(state).file_name or current.name != state.live['relative_path']
                or state.live.get('dl_number') != location.number):
            raise ReportAuthoringConflict('The retained report identity does not match the project.')
    else:
        location = live._location(state)
        current = location.bound(state.live)
    current_level = report_file_revision(current.name)
    if not current_level:
        if internal:
            raise ReportAuthoringConflict('Check the source cover and Chapter 8 revision history. '
                                          'Re-import a verifiable report before creating a revision.')
        raise ValueError('The Internal Report filename must end in _Rev_A.docx or its current revision.')
    next_level = revision_level.upper() if revision_level is not None else _next_level(current_level)
    if (len(next_level), next_level) <= (len(current_level), current_level):
        raise ValueError(f'Choose a report revision later than Rev. {current_level}.')
    name = report_file_at_revision(current.name, next_level)
    if internal:
        # The draft name is logical. Existing external destinations are reviewed at Generate Report.
        target = Path(name)
        destination = {'issued_predecessor': issued_predecessor(service, state)}
        identity = {'number': location.number, 'internal': True}
        customer_name = customer_report_file_name(name)
    else:
        target = location.path(name)
        destination = _next_destination(service, project_id, target)
        identity = location.binding(current)
        customer_name = service.delivery._customer_destination(destination)['file_name']
    retained = latest(state)
    service.assets.read(project_id, retained)
    source = service.assets.path(project_id, retained)
    dates_tested = WordReportRevision().inspect_dates(source, location.number, current_level)
    details = {'current_level': current_level, 'next_level': next_level,
               'source_file_name': current.name, 'target_file_name': target.name,
               'customer_file_name': customer_name, 'dates_tested': dates_tested}
    token = digest([project_id, revision, output_id, retained.sha256, identity, destination, details])
    return state, output, location, source, target, destination, {**details, 'preview_sha256': token}


def preview(service, project_id, expected_revision, output_id, *, revision_level=None):
    return _plan(service, project_id, expected_revision, output_id, revision_level=revision_level)[-1]


def reviewed_revision(service, project_id, request):
    revision, output_id = request['expected_revision'], request['output_id']
    plan = _plan(service, project_id, revision, output_id, revision_level=request.get('revision_level'))
    details = plan[-1]
    if request['preview_sha256'] != details['preview_sha256']:
        raise ReportAuthoringConflict('The report or destination changed. Cancel the new row and choose Add revision to review the current report.')
    return plan


def build_revision(source, draft, location, details, request):
    entry = (details['next_level'], request['affected_pages'], request['description'],
             _display_date(request['revision_date']))
    WordReportRevision().create(source, draft, location.number, details['current_level'], entry, request.get('dates_tested'))


def create(service, project_id, request):
    revision = request['expected_revision']
    state, output, location, source, target, destination, details = reviewed_revision(service, project_id, request)
    with TemporaryDirectory(prefix='connlab-revision-') as directory:
        draft = Path(directory) / 'report.docx'
        build_revision(source, draft, location, details, request)
        content = draft.read_bytes()

    live = service.live
    artifact = live._artifact(state, target, content)
    record = {'output_id': artifact.source_id, 'artifact': asdict(artifact), 'base_source_id': state.base_source_id,
              'parent_output_id': output['output_id'], 'operation': 'new_report_revision',
              'status': 'needs_review', 'issues': output['issues'],
              'live_reason': f'Created report revision {details["next_level"]}',
              'evidence': {'chapter': 8, 'previous_revision': details['current_level'],
                           'new_revision': details['next_level']}}
    if isinstance(location, _RetainedReport):
        from .internal_state import persist

        record['evidence'].update(description=request['description'], affected_pages=request['affected_pages'],
                                  revision_date=request['revision_date'].isoformat())
        if destination['issued_predecessor']:
            record['evidence']['issued_predecessor'] = destination['issued_predecessor']
        imported = next((item for item in state.live.get('imported_issued', ())
                         if item['source_id'] == state.base_source_id), None)
        if imported:
            record['evidence']['imported_origin'] = dict(imported)
        binding = {**state.live, 'relative_path': target.name}
        binding.pop('generation', None)
        updated = replace(state, live=binding, outputs=(*state.outputs, record), delivery=None, assembly_plan=None)

        def verify_retained():
            live.require_write(state, new_revision=True)
            live.ensure_current(state)

        return persist(live, state, updated, record['live_reason'], new_revision=True, check=verify_retained)

    # A portable legacy issue with no output ID otherwise follows the new
    # output forever. Retain the old receipt on its immutable predecessor.
    prior = state.delivery or {}
    retire_unkeyed = prior.get('formal_release') is True and not prior.get('output_id')
    updated = replace(state, live={**state.live, **location.binding(target)}, outputs=(*state.outputs, record),
                      delivery=None if retire_unkeyed else state.delivery)

    def publish():
        live.require_write(state, new_revision=True)
        if live._location(state) != location or _next_destination(service, project_id, target) != destination:
            raise ReportAuthoringConflict('The report location changed. Cancel the new row and choose Add revision again.')
        live.ensure_current(state)
        service.assets.read(project_id, latest(state))
        # New versions are installed exclusively. The old bound file stays in place
        # even if file publication succeeds but the database commit is interrupted.
        live.files.publish(target, content, None, None)
        live.ensure_current(state)

    return service.repository.save_with_file(updated, revision, publish)
