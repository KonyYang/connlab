"""Withdraw the current unissued revision without rewriting its predecessor."""

from dataclasses import replace
from pathlib import Path

from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.domain.report_authoring import ReportAuthoringConflict, ReportSource, report_file_revision
from backend.infrastructure.files.generation_journal import fingerprint
from backend.infrastructure.files.report_revision_archive_receipt import begin_revision_archive, pending_revision_archive
from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.revision import is_revision_history_table
from backend.infrastructure.office.report_authoring.word_headers import WordHeaders

from .first_report import preparing
from .live import bound, latest


def archived_outputs(state):
    for entry in (state.live or {}).get('archived_revisions', ()):
        yield from entry['outputs']


def _branch(service, state):
    live = service.live
    if not live or not bound(state) or preparing(state):
        raise ReportAuthoringConflict('Connect the current project Word report first.')
    live.require_write(state)
    position = next((index for index in range(len(state.outputs) - 1, 0, -1)
                     if state.outputs[index]['operation'] == 'new_report_revision'), None)
    if position is None:
        raise ReportAuthoringConflict('The current revision has no verified predecessor.')
    current = state.outputs[position:]
    prior = state.outputs[position - 1]
    origin = current[0]
    level = origin.get('evidence', {}).get('new_revision')
    previous_level = report_file_revision(prior['artifact']['file_name'])
    names = {item['artifact']['file_name'] for item in current}
    if (not level or not previous_level or previous_level == level
            or report_file_revision(latest(state).file_name) != level or len(names) != 1
            or origin.get('parent_output_id') != prior['output_id']
            or any(child.get('parent_output_id') != parent['output_id']
                   for parent, child in zip(current, current[1:]))):
        raise ReportAuthoringConflict('The current report does not have a verified predecessor in this project.')
    current_ids = {item['output_id'] for item in current}
    if any(entry.get('prior_output_id') in current_ids for entry in (state.live or {}).get('archived_revisions', ())):
        raise ReportAuthoringConflict('This revision has a retained successor and cannot be archived.')
    customers = tuple(item for item in state.customer_outputs if item.get('parent_output_id') in current_ids)
    return position, level, previous_level, prior, current, customers


def _row(chapters, level, previous_level):
    revisions = [chapter for chapter in chapters if chapter['number'] == 8]
    if len(revisions) != 1:
        raise ReportAuthoringConflict('Check that the Word report has one Chapter 8 revision record.')
    chapter = revisions[0]
    tables = [block for block in chapter['blocks'] if is_revision_history_table(block.get('rows'))]
    if len(tables) != 1:
        raise ReportAuthoringConflict('Check the Chapter 8 revision table before removing a saved row.')
    table = tables[0]
    rows = [(index, row[0].strip().upper()) for index, row in enumerate(table['rows'][1:], 1)
            if any(cell.strip() for cell in row)]
    if len(rows) < 2 or [value for _, value in rows[-2:]] != [previous_level, level]:
        raise ReportAuthoringConflict('Only the last saved revision with its verified preceding row can be archived.')
    return chapter, table['id'], rows[-1][0]


def show_removable_row(service, state, chapters):
    if not any(chapter['number'] == 8 for chapter in chapters):
        return
    try:
        _, level, previous_level, _, _, _ = _branch(service, state)
        chapter, table_id, row = _row(chapters, level, previous_level)
    except (OSError, ValueError, LookupError, CurrentReportFileConflictError):
        return
    chapter['archive_revision'] = {'table_id': table_id, 'row_index': row, 'revision_level': level}


def _file_facts(live, path, expected_sha256):
    facts = live.files.archive_facts(path)
    if facts['sha256'] != expected_sha256:
        raise ReportAuthoringConflict('A report file changed. Keep the Word files and refresh before archiving.')
    return facts


def _final_receipts(service, project_id, outputs):
    """Only move reviewed Finals when their existing history still proves the files."""
    receipts = service.delivery.receipts
    if receipts is None:
        raise ReportAuthoringConflict('Report delivery history storage is unavailable.')
    records = {item['operation_id']: item for item in receipts.records(project_id)}
    related = []
    for projection in service.repository.completed_deliveries(project_id):
        if (projection.get('scope') or {}).get('kind', 'final') != 'final':
            continue
        if not outputs.intersection((projection.get('output_id'), projection.get('customer_output_id'))):
            continue
        record = records.get(projection['operation_id'])
        if record is None or record['status'] != 'completed':
            raise ReportAuthoringConflict('The reviewed Final has no local receipt. Keep its files to preserve delivery history.')
        related.append(record)
    for record in records.values():
        context = record['context']
        request = context.get('request', {})
        if (record['status'] == 'completed' and (context.get('scope') or {}).get('kind', 'final') == 'final'
                and outputs.intersection((request.get('output_id'), request.get('customer_output_id')))
                and record not in related):
            related.append(record)
    return related


def _verify_deliveries(service, project_id, records):
    for record in records:
        for item in record['items']:
            service.delivery.workspace.issued_file(project_id, record, item)


def _plan(service, state, requested_level):
    from .internal_state import is_internal, uses_report_content

    index, level, previous_level, previous, current, customers = _branch(service, state)
    if requested_level != level:
        raise ReportAuthoringConflict('The selected revision is no longer current.')
    live = service.live
    project_id = state.project_id
    artifact = latest(state)
    if uses_report_content(state):
        from .internal_content import chapters as read_chapters
        chapters, _ = read_chapters(state)
    else:
        service.assets.read(project_id, artifact)
        chapters = WordChapters().inspect(service.assets.path(project_id, artifact), header_reader=WordHeaders())
    _row(chapters, level, previous_level)

    prior_snapshot = service.repository.before_output(project_id, current[0]['output_id'])
    if not prior_snapshot or not prior_snapshot['outputs'] or prior_snapshot['outputs'][-1]['output_id'] != previous['output_id']:
        raise ReportAuthoringConflict('The preceding saved report record could not be verified. Keep both revisions for review.')
    before = ReportSource(**previous['artifact'])
    predecessor_content = (prior_snapshot.get('live') or {}).get('document_content')
    if predecessor_content is None:
        service.assets.read(project_id, before)
    elif (predecessor_content.get('source_sha256') != before.sha256
          or predecessor_content.get('source_id') != before.source_id):
        raise ReportAuthoringConflict('The preceding report content does not match its saved revision.')
    if is_internal(state):
        if before.sha256 != prior_snapshot['outputs'][-1]['artifact']['sha256']:
            raise ReportAuthoringConflict('Check the retained predecessor before switching revisions.')
        plan = {'internal': True, 'expected_revision': state.revision, 'output_id': state.outputs[-1]['output_id'],
                'prior_output_id': previous['output_id'], 'prior_file_name': before.file_name, 'files': [],
                'revision_level': level, 'prior_level': previous_level, 'index': index,
                'prior_generation': (prior_snapshot.get('live') or {}).get('generation'),
                'retained_sha256': artifact.sha256, 'prior_sha256': before.sha256}
        plan['preview_sha256'] = fingerprint(plan)
        return plan, [], prior_snapshot.get('delivery')

    location = live._location(state)
    active = location.bound(state.live)
    if active.name != artifact.file_name:
        raise ReportAuthoringConflict('The current report binding changed. Review the project Word files.')
    prior_path = location.path(before.file_name)
    try:
        prior_facts = _file_facts(live, prior_path, before.sha256)
    except FileNotFoundError as exc:
        raise ReportAuthoringConflict('The preceding Word file is missing. Restore it before archiving this revision.') from exc
    snapshot = service.delivery.workspace.live_snapshot(project_id, active.name)
    internal, customer = snapshot['items']
    files = [{'role': 'internal', 'file_name': active.name, **_file_facts(live, active, artifact.sha256)}]
    if internal['current'] != str(active):
        raise ReportAuthoringConflict('The current Word file cannot be located for archiving.')
    if customer['current']:
        customer_path = Path(customer['current'])
        owned = [item for item in customers if item['artifact']['file_name'] == customer_path.name
                 and item['artifact']['sha256'] == customer['old_sha256']]
        if customer_path != location.path(customer_path.name) or not owned:
            raise ReportAuthoringConflict('The customer Word file could not be verified as part of this revision. Keep both files and review.')
        files.append({'role': 'customer', 'file_name': customer_path.name,
                      **_file_facts(live, customer_path, customer['old_sha256'])})
    records = _final_receipts(service, project_id, {item['output_id'] for item in (*current, *customers)})
    _verify_deliveries(service, project_id, records)
    plan = {'expected_revision': state.revision, 'output_id': state.outputs[-1]['output_id'],
            'prior_output_id': previous['output_id'], 'prior_file_name': before.file_name, 'prior_facts': prior_facts,
            'revision_level': level, 'prior_level': previous_level, 'binding': location.binding(active),
            'authority_sha256': snapshot['authority_sha256'], 'files': files, 'index': index,
            'receipts': sorted(record['operation_id'] for record in records)}
    token = fingerprint(plan)
    plan['preview_sha256'] = token
    return plan, records, prior_snapshot.get('delivery')


def _public_plan(plan):
    return {'preview_sha256': plan['preview_sha256'], 'revision_level': plan['revision_level'],
            'prior_level': plan['prior_level'], 'prior_file_name': plan['prior_file_name'],
            **({'internal': True} if plan.get('internal') else {}),
            'files': [item['file_name'] for item in plan['files']]}


def preview(service, project_id, expected_revision, output_id, revision_level):
    state = service.repository.get(project_id)
    if pending_revision_archive(service.live.revision_archive, project_id):
        raise ReportAuthoringConflict('Reload the report workspace to recover the unfinished revision archive.')
    if state.revision != expected_revision:
        raise ReportAuthoringConflict('The report changed. Refresh before archiving.')
    service._current_output(state, output_id)
    return _public_plan(_plan(service, state, revision_level)[0])


def _paths(location, plan, item):
    source = location.path(item['file_name'])
    suffix = '-CR' if item['role'] == 'customer' else ''
    name = f"{location.number}{suffix} Report_Rev_{plan['revision_level']} archived-{plan['preview_sha256'][:24]}.docx"
    return source, location.history / name


def _facts_or_missing(live, path):
    try:
        return live.files.archive_facts(path)
    except FileNotFoundError:
        return None


def _effect(item):
    return {'sha256': item['sha256'], 'identity': item['identity']}


def recover(live, state):
    """Rollback only a known uncommitted move, or verify the committed destination."""
    record = pending_revision_archive(live.revision_archive, state.project_id)
    if not record:
        return
    plan = record['plan']
    location = live._location(state)
    live.service.delivery.workspace.revalidate(state.project_id, plan)
    if location.bound(plan['binding']).name != plan['files'][0]['file_name']:
        raise ReportAuthoringConflict('The archive intent no longer matches the registered project file.')
    committed = any(entry['operation_id'] == record['operation_id']
                    for entry in (state.live or {}).get('archived_revisions', ()))
    if not committed and (state.revision != plan['expected_revision']
                          or not state.outputs or state.outputs[-1]['output_id'] != plan['output_id']
                          or location.binding(location.bound(state.live)) != plan['binding']):
        raise ReportAuthoringConflict('The report changed during archive recovery. Keep both locations for review.')
    for item in reversed(plan['files']):
        source, target = _paths(location, plan, item)
        source_facts, target_facts = _facts_or_missing(live, source), _facts_or_missing(live, target)
        expected = _effect(item)
        if committed and source_facts is None and target_facts == expected:
            continue
        if not committed and source_facts == expected and target_facts != expected:
            continue
        if not committed and source_facts is None and target_facts == expected:
            live.files.move_archive(target, source, expected)
            continue
        raise ReportAuthoringConflict('Cannot safely recover the revision archive. Keep both paths and review History/Report.')
    live.revision_archive.save({**record, 'status': 'completed'})


def _restored_state(state, plan, location, record, prior_delivery):
    retained = state.outputs[:plan['index']]
    removed = state.outputs[plan['index']:]
    removed_ids = {item['output_id'] for item in removed}
    remaining_customers = tuple(item for item in state.customer_outputs if item.get('parent_output_id') not in removed_ids)
    removed_customers = [item for item in state.customer_outputs if item.get('parent_output_id') in removed_ids]
    archived = {'operation_id': record['operation_id'], 'preview_sha256': plan['preview_sha256'],
                'prior_output_id': plan['prior_output_id'],
                'outputs': [
                    {key: item[key] for key in ('output_id', 'artifact', 'content_storage') if key in item}
                    for item in (*removed, *removed_customers)
                ],
                'files': [{'file_name': item['file_name'], 'archive_name': _paths(location, plan, item)[1].name}
                          for item in plan['files']]}
    live = {**state.live, 'archived_revisions': [*(state.live.get('archived_revisions') or ()), archived]}
    if plan.get('internal'):
        live['relative_path'] = plan['prior_file_name']
        live.pop('generation', None)
        if plan['prior_generation']:
            live['generation'] = plan['prior_generation']
    else:
        live.update(location.binding(location.path(plan['prior_file_name'])))
    return replace(state, live=live, outputs=retained, customer_outputs=remaining_customers,
                   base_source_id=retained[-1]['base_source_id'], assembly_plan=None, delivery=prior_delivery)


def archive(service, project_id, request):
    live = service.live
    state = service.repository.get(project_id)
    recover(live, state)
    if state.revision != request['expected_revision']:
        if (state.revision == request['expected_revision'] + 1
                and any(entry['preview_sha256'] == request['preview_sha256']
                        and entry['prior_output_id'] == state.outputs[-1]['output_id']
                        for entry in (state.live or {}).get('archived_revisions', ()))):
            return state  # The exact confirmed operation committed before its reply.
        raise ReportAuthoringConflict('The report changed. Refresh before archiving.')
    service._current_output(state, request['output_id'])
    plan, receipts, prior_delivery = _plan(service, state, request['revision_level'])
    if plan['preview_sha256'] != request['preview_sha256']:
        raise ReportAuthoringConflict('The verified files or project authority changed. Review the archive again.')
    if plan.get('internal'):
        from .internal_state import persist
        retained = _restored_state(state, plan, None, {'operation_id': plan['preview_sha256'][:32]}, prior_delivery)
        prior_snapshot = service.repository.before_output(project_id, state.outputs[plan['index']]['output_id'])
        prior_live = (prior_snapshot or {}).get('live') or {}
        document_content = prior_live.get('document_content')
        prior_projection = (prior_live['content'], document_content) if document_content else None
        return persist(live, state, retained, f"Withdrew revision {plan['revision_level']}",
                       check=lambda: live.require_write(state), saved_projection=prior_projection)

    location = live._location(state)
    record = {'version': 1, 'project_id': project_id, 'operation_id': plan['preview_sha256'][:32],
              'kind': 'report_revision_archive', 'status': 'moving', 'effects': {}, 'plan': plan}
    updated = _restored_state(state, plan, location, record, prior_delivery)

    def move_files():
        service.delivery.workspace.revalidate(project_id, plan)
        live.require_write(state)
        if live._location(state) != location or live.files.archive_facts(location.path(plan['prior_file_name'])) != plan['prior_facts']:
            raise ReportAuthoringConflict('The preceding Word file changed. Review the report before archiving.')
        for item in plan['files']:
            source, target = _paths(location, plan, item)
            if target.exists() or live.files.archive_facts(source) != _effect(item):
                raise ReportAuthoringConflict('A report file or archive destination changed. No file was overwritten.')
        begin_revision_archive(live.revision_archive, record)
        location.history.mkdir(parents=True, exist_ok=True)
        for item in plan['files']:
            source, target = _paths(location, plan, item)
            live.files.move_archive(source, target, _effect(item))
        if live.files.archive_facts(location.path(plan['prior_file_name'])) != plan['prior_facts']:
            raise ReportAuthoringConflict('The preceding Word file changed during archival.')
        _verify_deliveries(service, project_id, receipts)

    try:
        committed = service.repository.save_with_file(updated, state.revision, move_files)
    except Exception:
        recover(live, service.repository.get(project_id))
        raise
    recover(live, committed)
    return committed
