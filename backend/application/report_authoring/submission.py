"""Bind public approval to the exact reviewed project reports."""
from pathlib import Path

from backend.application.public_folder_binding import PublicFolderBinding
from backend.domain.report_authoring import ReportAuthoringConflict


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
    if getattr(state, 'live', None) is None:
        return None
    if not state.live.get('relative_path'):
        raise ReportAuthoringConflict('Connect the current project report in Report Workbench before submitting.')
    delivery = state.delivery or {}
    if delivery.get('status') != 'completed' or (delivery.get('scope') or {}).get('kind') != 'final':
        raise ReportAuthoringConflict('Complete final delivery checks in Report Workbench before submitting.')
    checks = service.delivery.preview(project_id, {
        'expected_revision': state.revision, 'output_id': delivery['output_id'],
        'output_sha256': delivery['output_sha256'], 'customer_output_id': delivery['customer_output_id'],
    })
    if not checks['can_save'] or not checks['operation_matches_current']:
        raise ReportAuthoringConflict('The reviewed report pair changed. Repeat final delivery checks and sync the project.')
    return {'operation_id': delivery['operation_id'], 'basis_sha256': delivery['basis_sha256'],
            'files': [{'relative_path': state.live['relative_path'] if item['role'] == 'internal'
                       else Path(item['target']).name, 'sha256': item['old_sha256']}
                      for item in checks['_workspace']['items']]}
