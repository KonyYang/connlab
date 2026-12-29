"""Bind public approval to the exact reviewed project reports."""
from pathlib import Path

from backend.application.public_folder_binding import PublicFolderBinding
from backend.domain.report_authoring import ReportAuthoringConflict, ReportSource


def _formal(item):
    return (item.get('formal_release') is True and item.get('status') == 'completed'
            and (item.get('scope') or {}).get('kind') != 'interim')


def _current_issues(state, history):
    start = next((i for i in range(len(state.outputs) - 1, -1, -1)
                  if state.outputs[i]['operation'] == 'new_report_revision'), 0)
    previous = {item['output_id'] for item in state.outputs[:start]}
    for item in (state.delivery or {}, *history):
        if not _formal(item):
            continue
        ref = item.get('output_id')
        if ref and ref not in previous:
            yield item
        elif not ref and (not start or item is state.delivery):
            # A portable unkeyed issue must still lock the revision on which it was recorded.
            yield item


def current_issue(state, history):
    """A review, a public-folder lock or an Interim export is not a formal issue.

    External edits and restores do not supersede a release. Only the explicit
    successor operation starts a new, independently writable revision.
    """
    return next(_current_issues(state, history), None) is not None


def formal_report_asset(service, state, output_id, *, role='internal'):
    """Resolve the original bytes actually reviewed for an issued output, if recorded."""
    for issue in (state.delivery or {}, *service.repository.completed_deliveries(state.project_id)):
        id_field = 'output_id' if role == 'internal' else 'customer_output_id'
        reviewed = issue.get(f'reviewed_{role}_asset')
        if not _formal(issue) or issue.get(id_field) != output_id or not reviewed:
            continue
        asset = ReportSource(**reviewed)
        item = next((item for item in issue.get('items', ()) if item['role'] == role), {})
        if asset.role != 'delivery_evidence' or asset.sha256 != item.get('sha256'):
            raise ReportAuthoringConflict('The verified report no longer matches the issue archive.')
        return asset
    return None


def guard_issued_target(state, history, file_name):
    """A new working version may never reuse an issued destination, even with overwrite consent."""
    names = {item.get(key) for item in (state.live or {}).get('imported_issued', ())
             for key in ('file_name', 'logical_name')}
    protected = set()
    for item in (state.delivery or {}, *history):
        if _formal(item):
            protected.update((item.get('output_id'), item.get('customer_output_id')))
            names.update(file.get('file_name') for file in item.get('items', ()))
    for output in (*state.outputs, *state.customer_outputs):
        if output['output_id'] in protected:
            names.add(output['artifact']['file_name'])
        # This also protects unkeyed portable issues after an explicit successor.
        issued = output.get('evidence', {}).get('issued_predecessor') or {}
        names.add(issued.get('file_name'))
        names.add(issued.get('customer_file_name'))
    if any(name and Path(name).name.casefold() == Path(file_name).name.casefold() for name in names):
        raise ReportAuthoringConflict('This filename belongs to an issued report. Choose a new revision or output name.')


def issued_predecessor(service, state):
    """Bind a successor to retained evidence without looking for an externally edited namesake."""
    history = service.repository.completed_deliveries(state.project_id)
    issues = list(_current_issues(state, history))
    if not issues:
        return None
    previous = state.outputs[-1]
    artifact = previous['artifact']
    proof = dict(output_id=previous['output_id'], sha256=artifact['sha256'], file_name=artifact['file_name'],
                 authoring_revision=state.revision)
    for issue in issues:
        checksums = {item['role']: item['sha256'] for item in issue.get('items', ()) if item.get('sha256')}
        reviewed = issue.get('reviewed_internal_asset')
        issued_sha = artifact['sha256']
        if reviewed:
            evidence = ReportSource(**reviewed)
            if evidence.role != 'delivery_evidence' or evidence.file_name != artifact['file_name']:
                raise ReportAuthoringConflict('The verified report does not match the issued revision.')
            service.assets.read(state.project_id, evidence)
            issued_sha = evidence.sha256
            if proof.get('output_sha256') and proof['sha256'] != issued_sha:
                raise ReportAuthoringConflict('The issue archive records different copies of this report.')
            proof.update(sha256=issued_sha, output_sha256=artifact['sha256'])
        if ((issue.get('output_id') and issue['output_id'] != proof['output_id'])
                or (issue.get('output_sha256') and issue['output_sha256'] != artifact['sha256'])
                or (checksums.get('internal') and checksums['internal'] != issued_sha)):
            raise ReportAuthoringConflict('The retained report does not match the issued version. Check the issue archive.')
        if issue.get('customer_output_id') or issue.get('customer_sha256') or checksums.get('customer'):
            customer = next((entry for entry in state.customer_outputs
                             if entry['output_id'] == issue.get('customer_output_id')
                             and entry['parent_output_id'] == proof['output_id']), None)
            if not customer or any(value and value != customer['artifact']['sha256']
                                   for value in (issue.get('customer_sha256'), checksums.get('customer'))):
                raise ReportAuthoringConflict('The retained customer report does not match the issue archive.')
            evidence = formal_report_asset(service, state, customer['output_id'], role='customer')
            service.assets.read(state.project_id, evidence or ReportSource(**customer['artifact']))
            proof.update(customer_output_id=customer['output_id'], customer_sha256=customer['artifact']['sha256'],
                         customer_file_name=customer['artifact']['file_name'])
    # Only carry actual issue metadata. Local delivery checks never supply a signing identity.
    source = issues[0]
    for key in ('operation_id', 'revision_id', 'generation_id', 'issued_at', 'issued_by', 'approved_at', 'approved_by'):
        if source.get(key):
            proof[key] = source[key]
    return proof


def save_metadata(service, state, revision):
    """Evidence-only writes are subject to the same lock as a Word replacement."""
    if getattr(service, 'live', None):
        service.live.require_unlocked(state)
    return service.repository.save(state, revision)


def report_protection(state):
    try:
        binding = PublicFolderBinding._read(state) or {}
    except ValueError as exc:
        return str(exc)
    if state.sync_locked or state.submitted_at or binding.get('location') == 'closed':
        return 'This report has been submitted. Keep the approved files intact and follow the project revision process.'
    if binding.get('pending_submit'):
        return 'Approval is in progress. Finish or recover the public folder submission before changing reports.'
    return ''


def reviewed_pair(service, project_id):
    state, _ = service.state(project_id)
    if not (state.live or {}).get('relative_path'):
        raise ReportAuthoringConflict('Connect the current project report in Report Workbench before submitting.')
    delivery = state.delivery or {}
    if (delivery.get('status') != 'completed' or (delivery.get('scope') or {}).get('kind') != 'final'
            or not all(delivery.get(key) for key in (
                'operation_id', 'output_id', 'output_sha256', 'customer_output_id', 'basis_sha256'))):
        raise ReportAuthoringConflict('Complete final delivery checks in Report Workbench before submitting.')
    checks = service.delivery.preview(project_id, {
        'expected_revision': state.revision, 'output_id': delivery['output_id'],
        'output_sha256': delivery['output_sha256'], 'customer_output_id': delivery['customer_output_id'],
    })
    if not checks['can_save'] or not checks['operation_matches_current']:
        raise ReportAuthoringConflict('The reviewed report pair changed. Repeat final delivery checks and sync the project.')
    files = []
    for item in checks['_workspace']['items']:
        relative = Path(item['target']).name
        if item['role'] == 'internal' and not state.live.get('internal'):
            relative = state.live['relative_path']
        files.append({'relative_path': relative, 'sha256': item['old_sha256']})
    proof = {'operation_id': delivery['operation_id'], 'basis_sha256': delivery['basis_sha256'], 'files': files}
    if state.live.get('internal'):
        proof.update(generation_id=state.live['generation']['id'], output_id=delivery['output_id'],
                     customer_output_id=delivery['customer_output_id'])
    return proof
