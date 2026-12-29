"""Explicit Word output boundary. Never use target status to admit an editor operation."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from backend.domain.report_authoring import ReportAuthoringConflict as Conflict
from backend.shared.office_trace import event, phase
from .internal_state import filename_review, is_internal, legacy_adoptable, require_revision, uses_report_content
from .live import latest, ReceiptPending
from .submission import guard_issued_target


class GenerationReview(Conflict):
    """Superseded request without an installed file or an outstanding publication."""


class GenerationMissing(Conflict):
    """No install and original target still verified."""


def _hash(data):
    return sha256(data).hexdigest()


def _target(live, state):
    if not is_internal(state):
        raise Conflict('Save an internal report before generating Word.')
    if filename_review(state):
        raise Conflict('Edit the proposed filename before generating Word.')
    location = live._location(state)
    path = location.path(latest(state).file_name)
    guard_issued_target(state, live.repo.completed_deliveries(state.project_id), path.name)
    return location, path


def _read(live, path):
    try:
        return live.files.read(path)
    except FileNotFoundError:
        return None


def _destination_review(project, revision, location, path, previous, identity):
    from .project_information import digest
    # A folder may be rebound to a different directory with identical files
    # between the operator's inspection and the actual replacement.
    return digest([project, revision, str(path), location.binding(path), previous, identity])


def _target_identity(live, path, expected):
    if not expected:
        return None
    try:
        facts = live.files.archive_facts(path)
    except FileNotFoundError as exc:
        raise GenerationReview('The reviewed report disappeared. Check the destination again.') from exc
    if facts['sha256'] != expected:
        raise GenerationReview('The destination changed. Review the existing file before replacing it.')
    return facts['identity']


def inspect(live, project, expected):
    state = require_revision(live, project, expected)
    live.require_migrated_content(state)
    candidates = []
    if not is_internal(state) or legacy_adoptable(state):
        found, uncertain = live._discover(live._location(state))
        candidates = [dict(file_name=p.name, sha256=_hash(data)) for p, data in found]
    if not is_internal(state):
        return dict(file_name='', exists=False, replace_allowed=False, sha256='',
                    candidates=candidates,
                    reason='Check unreadable or ambiguous files: ' + ', '.join(uncertain) if uncertain else '')
    location, path = _target(live, state)
    data = _read(live, path)
    reason = ''
    identity = None
    checksum = _hash(data) if data is not None else ''
    if data is not None:
        try:
            live.service.inspect_upload(path.name, data, 'original', location.number)
            if live.files.busy(path):
                reason = 'The output is in use. Close it before replacing this file.'
            else:
                identity = _target_identity(live, path, checksum)
        except GenerationReview as exc:
            reason = str(exc)
        except ValueError:
            reason = 'Cannot identify this existing file as a report for this project. Keep it and review the destination.'
    return dict(file_name=path.name, exists=data is not None, replace_allowed=not reason,
                target_review=_destination_review(project, expected, location, path, checksum, identity),
                sha256=checksum, reason=reason, candidates=candidates)


def verify_output(live, state):
    """Only delivery and explicit file actions may validate a generated copy."""
    receipt = state.live.get('generation') or {}
    current = latest(state)
    if (receipt.get('output_id') != current.source_id
            or receipt.get('source_sha256', receipt.get('sha256')) != current.sha256):
        raise Conflict('Generate Report from the saved version before using its output.')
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


def _historical_receipt(live, state, journal, expected, request_id, replaced, existing_file_action):
    proof = journal.read()
    if not proof:
        raise GenerationReview('The saved version changed. No installation was recorded. Review the destination.')
    record = proof['output']
    if (record['id'], record['expected_revision'], record['replaced'], record.get('existing_file_action')) != (
            request_id, expected, replaced, existing_file_action):
        raise Conflict('The saved generation request does not match the pending receipt.')
    artifact = next((o['artifact'] for o in state.outputs if o['output_id'] == record['output_id']), None)
    if (not artifact or record.get('source_sha256', record['sha256']) != artifact['sha256']
            or record['file_name'] != artifact['file_name']):
        raise Conflict('Cannot verify the original generation. Keep both files for review.')

    def verify():
        path = live._location(state).bound(record['binding'])
        if (path.name != record['file_name'] or not journal.installed(path, proof)
                or _hash(_read(live, path) or b'') != record['sha256']):
            raise Conflict('Cannot verify the original installation. Keep both files for review.')

    # Reconcile a completed installation without publishing again, or declaring
    # that the *current* draft matches an earlier Word output.
    record = dict(record, created_at=live.service._now())
    marker = dict(state.live, generations=[*state.live.get('generations', []), record])
    live.repo.save_with_file(replace(state, live=marker), state.revision, verify)
    journal.clear()
    return record


def generate(live, project, expected, request_id, replace_sha256='', receipt_only=False, target_review='',
             existing_file_action=None):
    state = live.repo.get(project)
    if not is_internal(state):
        raise Conflict('Save an internal report first.')
    for record in reversed(state.live.get('generations', [])):
        if record['id'] != request_id:
            continue
        if (record['expected_revision'] != expected or record['replaced'] != replace_sha256 or
                record.get('existing_file_action') != existing_file_action or
                (not receipt_only and state.live.get('generation') != record)):
            raise Conflict('This request belongs to a different generation. Review History.')
        return record
    journal = live.service.assets.worksheet_publication(project, 'generation:' + request_id)
    if state.revision != expected:
        if receipt_only:
            return _historical_receipt(live, state, journal, expected, request_id, replace_sha256, existing_file_action)
        raise Conflict('This internal version changed. Verify the original request in History.')
    live.require_write(state)
    location, path = _target(live, state)
    source = latest(state)
    # An installation can succeed before the SQL commit. Never infer its identity
    # from identical bytes, or treat a receipt query as permission to publish.
    proof = journal.read()
    record = dict(id=request_id, expected_revision=expected, replaced=replace_sha256,
                  output_id=source.source_id, file_name=path.name, sha256=source.sha256,
                  binding=location.binding(path))
    if uses_report_content(state):
        record['source_sha256'] = source.sha256
    if existing_file_action:
        if not replace_sha256:
            raise GenerationReview('Check the current file before choosing how to replace it.')
        record['existing_file_action'] = existing_file_action
    current = _read(live, path)
    identity = None
    approved_template_sha = None
    if proof:
        if uses_report_content(state) and current is not None:
            record['sha256'] = _hash(current)
        if (proof.get('output') != record or not journal.installed(path, proof)
                or current is None or _hash(current) != record['sha256']):
            raise Conflict('Cannot verify the original generation. Keep the current file and download the internal version from History. Review both before any replacement.')
    else:
        if ('' if current is None else _hash(current)) != replace_sha256:
            if receipt_only:
                raise GenerationReview('The destination changed. No installation was recorded. Check the existing file.')
            raise Conflict('The destination changed. Review the existing file before replacing it.')
        identity = _target_identity(live, path, replace_sha256)
        if target_review != _destination_review(project, expected, location, path, replace_sha256, identity):
            raise GenerationReview('The output location changed. Review the destination again.')
        if receipt_only:
            raise GenerationMissing('No generation was recorded. The destination is unchanged.')
        if current is not None:
            live.service.inspect_upload(path.name, current, 'original', location.number)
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
    marker = dict(state.live, generation=record, generations=[*state.live.get('generations', []), record])
    updated = replace(state, live=marker)
    def write():
        live.require_write(state)
        if _target(live, state) != (location, path):
            raise Conflict('The output folder changed. Check the destination.')
        if not proof:
            if approved_template_sha is not None and _hash(live.service.assets.approved_template()) != approved_template_sha:
                raise GenerationReview('The approved template changed. Check the report and generate it again.')
            intent = {k:v for k, v in record.items() if k != 'created_at'}
            history = location.history
            if existing_file_action == 'overwrite':
                history = live.service.assets.generation_recovery(project, request_id)
            options = {'preserve_history_name': True} if existing_file_action == 'archive' else {}
            if identity is not None:
                options['expected_target_identity'] = identity
            with phase('publish'):
                live.files.publish(path, content, replace_sha256 or None, history,
                                   on_staged=lambda stage: journal.stage(stage, dict(output=intent)), **options)
        with phase('published_verify'):
            verify_output(live, updated)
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
        _expire_overwrite_backups(live.service.assets, project, state.live.get('generations', ()))
    return record
