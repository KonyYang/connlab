"""Explicit Word output boundary. Never use target status to admit an editor operation."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict, report_draft_file_name
from backend.shared.office_trace import event, phase
from .internal_state import (
    filename_review, generated_current, is_internal, legacy_adoptable, require_revision, uses_report_content,
)
from .live import latest, ReceiptPending
from .submission import guard_issued_target


class GenerationReview(Conflict):
    """Superseded request without an installed file or an outstanding publication."""


class GenerationMissing(Conflict):
    """No install and original target still verified."""


def _hash(data):
    return sha256(data).hexdigest()


def _name(filename, working):
    return report_draft_file_name(filename) if working else filename


def _target(live, state, working=False):
    if not is_internal(state):
        raise Conflict('Save an internal report before generating Word.')
    if filename_review(state):
        raise Conflict('Edit the proposed filename before generating Word.')
    location = live._location(state)
    path = location.path(_name(latest(state).file_name, working))
    guard_issued_target(state, live.repo.completed_deliveries(state.project_id), path.name)
    return location, path


def _read(live, path):
    try:
        return live.files.read(path)
    except FileNotFoundError:
        return None


def _destination_review(project, revision, location, path, previous, identity, view_id=None):
    from .project_information import digest
    # A folder may be rebound to a different directory with identical files
    # between the operator's inspection and the actual replacement.
    inputs = [project, revision, str(path), location.binding(path), previous, identity]
    if view_id:
        inputs.append(view_id)
    return digest(inputs)


def _destination_facts(live, path):
    """A namesake is operator-owned. Bind the choice to its bytes and identity only."""
    try:
        if live.files.busy(path):
            raise GenerationReview('The output is in use or read-only. Close it and check write access.')
    except FileNotFoundError:
        return '', None
    try:
        facts = live.files.archive_facts(path)
    except FileNotFoundError as exc:
        raise GenerationReview('The reviewed report disappeared. Check the destination again.') from exc
    return facts['sha256'], facts['identity']


def _require_current_view(live, project):
    """Legacy generation has no worksheet inputs and cannot evaluate current results."""
    matrix = live.service.project_context(project).get('matrix_id')
    if not matrix:
        return
    store = live.service.worksheet().store
    # A Tested measurement can legitimately have no result row yet.
    if (any(row.get('current_execution') for row in store.rows(project, matrix))
            or any(state != 'unknown' for state in store.progress_states(project, matrix).values())):
        raise Conflict('Reopen Chapter 6 and generate from the current results.')


def inspect(live, project, expected, *, view=None):
    state = require_revision(live, project, expected)
    live.require_migrated_content(state)
    if not view and is_internal(state):
        _require_current_view(live, project)
    candidates = []
    if view:
        live.require_write(state)
        if not is_internal(state):
            raise Conflict('Open the current draft in Report Editor first.')
    elif not is_internal(state) or legacy_adoptable(state):
        found, uncertain = live._discover(live._location(state))
        candidates = [dict(file_name=p.name, sha256=_hash(data)) for p, data in found]
    if not is_internal(state):
        return dict(file_name='', exists=False, replace_allowed=False, sha256='',
                    candidates=candidates,
                    reason='Check unreadable or ambiguous files: ' + ', '.join(uncertain) if uncertain else '')
    info = view.render(project, expected)[1] if view else {}
    location, path = _target(live, state, info.get('working_copy'))
    target = dict(file_name=path.name, candidates=candidates)
    if view:
        target['working_copy'] = info['working_copy']
    try:
        checksum, identity = _destination_facts(live, path)
    except GenerationReview as exc:
        return dict(target, exists=True, replace_allowed=False, target_review='', sha256='', reason=str(exc))
    review = _destination_review(project, expected, location, path, checksum, identity, info.get('input_id'))
    return dict(target, exists=bool(checksum), replace_allowed=True, target_review=review, sha256=checksum, reason='')


def verify_output(live, state, *, allow_working_copy=False):
    """Only delivery and explicit file actions may validate a generated copy."""
    receipt = state.live.get('generation') or {}
    if receipt.get('working_copy') and not allow_working_copy:
        raise Conflict('The working copy cannot be released. Check the outstanding results and generate the report again.')
    if receipt.get('projection_only') and not allow_working_copy:
        raise Conflict('Save the current results in Report Editor and generate the report before delivery.')
    if receipt and not allow_working_copy and 'result_stamp' not in receipt:
        _require_current_view(live, state.project_id)
    if not generated_current(live, state):
        raise Conflict('Generate Report from the saved version before using its output.')
    return _verify_file(live, state, receipt)


def _verify_file(live, state, receipt):
    path = live._location(state).bound(receipt['binding'])
    data = _read(live, path)
    if data is None or _hash(data) != receipt.get('sha256'):
        raise Conflict('The generated file is missing or changed. Review the destination before generating again.')
    return path


def _expire_overwrite_backups(assets, project, completed):
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    for record in completed:
        if record.get('existing_file_action') != 'overwrite':
            continue
        try:
            if datetime.fromisoformat(record['created_at']) <= cutoff:
                if assets.clear_completed_generation_backup(project, record['id'], record['replaced']):
                    event('recovery_cleanup', status='passed')
        except (OSError, ValueError):
            # Unknown or modified backups are recovery evidence until reviewed.
            event('recovery_cleanup', status='failed')


def _receipts(state):
    if state.live.get('current_workspace'):
        current = state.live.get('generation')
        return (current,) if current else ()
    return state.live.get('generations', ())


def _historical_receipt(live, state, journal, expected, request_id, replaced, existing_file_action, content_request):
    from .project_information import digest
    request = (request_id, expected, replaced, existing_file_action, content_request)
    checked = digest([state.project_id, *request])
    if state.live.get('current_workspace') and state.live.get('checked_installation') == checked:
        return dict(id=request_id)
    proof = journal.read()
    if not proof:
        raise GenerationReview('The saved version changed. No installation was recorded. Review the destination.')
    record = proof['output']
    if (record['id'], record['expected_revision'], record['replaced'], record.get('existing_file_action'),
            record.get('content_request')) != request:
        raise GenerationReview('This request does not match the installation receipt. Check the output location.')
    artifact = next((o['artifact'] for o in state.outputs if o['output_id'] == record['output_id']), None)
    # A newer edit replaces the sole working document. The local journal
    # binds the original reviewed request to its actual installed file.
    replaced_content = (not artifact and state.live.get('current_workspace') and content_request
                        and record.get('source_sha256') and record.get('result_stamp'))
    if not replaced_content and (not artifact or record.get('source_sha256', record['sha256']) != artifact['sha256']
            or record['file_name'] != _name(artifact['file_name'], record.get('working_copy'))):
        raise GenerationReview('Cannot verify the original output. Keep the file and check the destination again.')

    def verify():
        path = live._location(state).bound(record['binding'])
        if (path.name != record['file_name'] or not journal.installed(path, proof)
                or _hash(_read(live, path) or b'') != record['sha256']):
            raise GenerationReview('The original output could not be verified. Keep the existing file and check the destination again.')

    # Reconcile a completed installation without publishing again, or declaring
    # that the *current* draft matches an earlier Word output.
    record = dict(record, created_at=live.service._now())
    marker = dict(state.live)
    if marker.get('current_workspace'):
        marker['checked_installation'] = checked
    else:
        marker['generations'] = [*_receipts(state), record]
    live.repo.save_with_file(replace(state, live=marker), state.revision, verify)
    journal.clear()
    return record


def _review_destination(live, state, location, path, record, target_review, input_id, receipt_only):
    previous = record['replaced']
    checksum, identity = _destination_facts(live, path)
    if checksum != previous:
        if receipt_only:
            raise GenerationReview('The destination changed. No installation was recorded. Check the existing file.')
        raise Conflict('The destination changed. Review the existing file before replacing it.')
    review = _destination_review(state.project_id, state.revision, location, path, previous, identity, input_id)
    if target_review != review:
        raise GenerationReview('The report or destination changed. Review the current content and destination again.'
                               if input_id else 'The output location changed. Review the destination again.')
    if receipt_only:
        raise GenerationMissing('No generation was recorded. The destination is unchanged.')
    if previous and record.get('existing_file_action') not in ('archive', 'overwrite'):
        raise GenerationReview('Choose how to preserve the current file before replacing it.')
    return identity


def _publish(live, project, location, path, record, content, journal, identity):
    intent = {key: value for key, value in record.items() if key != 'created_at'}
    action = record.get('existing_file_action')
    history = (live.service.assets.generation_recovery(project, record['id'])
               if action == 'overwrite' else location.history)
    options = {'preserve_history_name': True} if action == 'archive' else {}
    if identity is not None:
        options['expected_target_identity'] = identity
    with phase('publish'):
        live.files.publish(path, content, record['replaced'] or None, history,
                           on_staged=lambda stage: journal.stage(stage, dict(output=intent)), **options)


def _current_content(view, project, expected, proof, receipt_only):
    if not view:
        return None, {}
    if proof:
        # Reconcile the original installation, not a newly rendered candidate.
        return None, proof['output']
    try:
        with phase('compose'):
            return view.render(project, expected)
    except (ValueError, LookupError, OSError) as exc:
        # No journal and no committed receipt. A changed worksheet or missing
        # template cannot require the user to keep querying the same request.
        if receipt_only:
            raise GenerationReview('No installation was recorded. Check the current report and destination.') from exc
        raise


def generate(live, project, expected, request_id, replace_sha256='', receipt_only=False, target_review='',
             existing_file_action=None, *, view=None):
    state = live.repo.get(project)
    if not is_internal(state):
        raise Conflict('Save an internal report first.')
    content_request = view.request(target_review) if view else None
    for record in reversed(_receipts(state)):
        if record['id'] != request_id:
            continue
        if (record['expected_revision'] != expected or record['replaced'] != replace_sha256 or
                record.get('existing_file_action') != existing_file_action or record.get('content_request') != content_request or
                (not receipt_only and state.live.get('generation') != record)):
            raise Conflict('This request belongs to a different output. Check the destination and try again.')
        return record
    journal = live.service.assets.worksheet_publication(project, 'generation:' + request_id)
    if state.revision != expected:
        if receipt_only:
            return _historical_receipt(live, state, journal, expected, request_id, replace_sha256,
                                       existing_file_action, content_request)
        raise Conflict('The current information changed. Check the destination before generating again.')
    live.require_write(state)
    source = latest(state)
    # An installation can succeed before the SQL commit. Never infer its identity
    # from identical bytes, or treat a receipt query as permission to publish.
    proof = journal.read()
    if not view and not proof and not receipt_only:
        _require_current_view(live, project)
    content, info = _current_content(view, project, expected, proof, receipt_only)
    working = bool(info.get('working_copy'))
    location, path = _target(live, state, working)
    record = dict(id=request_id, expected_revision=expected, replaced=replace_sha256,
                  output_id=source.source_id, file_name=path.name, sha256=source.sha256,
                  binding=location.binding(path))
    if view or uses_report_content(state):
        record['source_sha256'] = source.sha256
    if view:
        if not info.get('result_stamp'):
            raise Conflict('This request belongs to another output. Check the original generation receipt.')
        record.update(content_request=content_request, working_copy=working, result_stamp=info['result_stamp'])
        # The direct editor can preview saved worksheet rows before the body
        # receipt is complete. An output is not an internal adoption receipt.
        if info.get('word_changed') or info.get('projection_only'):
            record['projection_only'] = True
    if existing_file_action:
        if not replace_sha256:
            raise GenerationReview('Check the current file before choosing how to replace it.')
        record['existing_file_action'] = existing_file_action
    identity = None
    approved_template_sha = None
    if proof:
        current = _read(live, path)
        if (view or uses_report_content(state)) and current is not None:
            record['sha256'] = _hash(current)
        if (proof.get('output') != record or not journal.installed(path, proof)
                or current is None or _hash(current) != record['sha256']):
            raise Conflict('Cannot verify the original generation. Keep the existing file and check the destination.')
    else:
        identity = _review_destination(live, state, location, path, record, target_review,
                                       info.get('input_id'), receipt_only)
        if view:
            if _hash(content) != info['document_sha256']:
                raise GenerationReview('The current report could not be verified. Check the results before generating.')
        else:
            with phase('compose'):
                if uses_report_content(state):
                    template = live.service.assets.approved_template()
                    approved_template_sha = _hash(template)
                    content = live.service.assets.compose_report(state.live['document_content'], template_bytes=template)
                else:
                    content = live.service.assets.read(project, source)
        live.service.inspect_upload(path.name, content, 'original', location.number)
        record['sha256'] = _hash(content)
    record = dict(record, created_at=live.service._now())
    marker = dict(state.live, generation=record)
    if not marker.get('current_workspace'):
        marker['generations'] = [*_receipts(state), record]
    updated = replace(state, live=marker)
    def write():
        live.require_write(state)
        if _target(live, state, working) != (location, path):
            raise Conflict('The output folder changed. Check the destination.')
        if not proof:
            if view:
                view.verify(project, expected, info['input_id'])
            if approved_template_sha is not None and _hash(live.service.assets.approved_template()) != approved_template_sha:
                raise GenerationReview('The approved template changed. Check the report and generate it again.')
            _publish(live, project, location, path, record, content, journal, identity)
        with phase('published_verify'):
            _verify_file(live, updated, record)
    try:
        live.repo.save_with_file(updated, expected, write)
    except (ValueError, OSError) as exc:
        if not proof:
            journal.discard_uninstalled(path)
        if journal.read():
            raise ReceiptPending('Check the original generation receipt before retrying.') from exc
        raise
    journal.clear()
    if not receipt_only:
        _expire_overwrite_backups(live.service.assets, project, _receipts(state))
    return record
