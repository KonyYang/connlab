"""Compose a fresh read of project authority for each preview and write check."""
from dataclasses import replace

from backend.application.confirmed_matrix_test_record_preview_service import project_confirmed_matrix
from backend.application.report_authoring.project_information import ProjectInformation
from backend.application.report_authoring.plan_review import specification_review
from backend.infrastructure.storage.repositories.records import FileAssetRepository
from backend.infrastructure.storage.repositories.source_matrix_import import SourceMatrixImportRepository
from backend.application.test_report_draft_service import project_report_data
from backend.application.test_report_template_resource import resolve_test_report_template_path
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.storage.report_purpose_repository import ReportPurposeRepository
from backend.infrastructure.storage.repositories import (
    ConfirmedMatrixAuthorityRepository, ExternalResourceRepository,
)
from backend.infrastructure.storage.repositories.official_workspace import ProjectOfficialWorkspaceRepository


def check_report_identity(expected, workspace, registered_number, confirmed):
    identities = {value.strip().upper() for value in (
        workspace.dl_number if workspace else '', registered_number,
        confirmed.values.get('dl_number') if confirmed else '',
    ) if value}
    if identities != ({expected.upper()} if expected else set()):
        raise ReportAuthoringConflict('The registered LTR and project report number differ. Check the project identity.')


def read_information(session, project_id, context, *, basic_reader, basic_information,
                     schedule_reader, registered_number, header_defaults):
    basic = basic_information.get(project_id)
    confirmed = basic.latest_confirmed
    warnings = []
    if confirmed:
        values, samples = confirmed.values, confirmed.sample_rows
    else:
        available = basic_reader.get_download_snapshot(project_id)
        values = available.values if available else {}
        samples = basic.draft.sample_rows
        warnings.append('Basic Information is pending. Check these preliminary details after confirmation.')

    workspace = ProjectOfficialWorkspaceRepository(session).get_by_project(project_id)
    check_report_identity(context['dl_number'], workspace, registered_number, confirmed)

    matrix = ConfirmedMatrixAuthorityRepository(session)
    current = matrix.get_active_by_project(project_id)
    if (current.version.confirmed_matrix_id if current else '') != context['matrix_id']:
        raise ReportAuthoringConflict('The active Matrix changed. Reload the report.')
    groups = ()
    if current:
        groups = project_confirmed_matrix(current).groups
        if matrix.is_current_copy(context['matrix_id']):
            groups = tuple(replace(g, scoped_methods=True) for g in groups)
    if not groups:
        warnings.append('Update project information after confirming the Matrix to fill chapters 4–6.')
    schedule = schedule_reader.get_latest_confirmed(project_id)
    if schedule:
        warnings.append('Check planned test and report dates against actual dates before delivery.')
    purpose = ReportPurposeRepository(session).get(project_id)
    report = project_report_data(project_id, context['dl_number'], values, samples, schedule,
                                 context['matrix_id'], groups, purpose)
    imported = (SourceMatrixImportRepository(session).get_import(current.version.source_import_id)
                if current and current.version.source_import_id else None)
    matrix_conflict = imported and specification_review(
        report.applicable_specification, imported.source_spec_number, imported.source_spec_revision, ())
    basis_review = matrix_conflict or specification_review(
        report.applicable_specification, None, None,
        (asset.original_name for asset in FileAssetRepository(session).list_by_project(project_id)
         if asset.source_role == 'supporting_attachment'),
    )
    if basis_review:
        warnings.append(basis_review)
    template_error = None
    try:
        template = resolve_test_report_template_path(ExternalResourceRepository(session))
    except (ValueError, OSError) as exc:
        template, template_error = None, str(exc)
    return ProjectInformation(report, bool(confirmed), template, template_error, tuple(warnings),
                              matrix_revision=current.version.confirmed_revision if current else None,
                              schedule=schedule, basis_review=basis_review,
                              matrix_basis_conflict=bool(matrix_conflict), **header_defaults)
