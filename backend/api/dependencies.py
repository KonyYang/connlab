"""FastAPI dependency wiring for ConnLab."""

from __future__ import annotations

from collections.abc import Generator
from datetime import date, datetime, timezone
from functools import lru_cache, partial
from itertools import islice
from pathlib import Path
from threading import RLock

from fastapi import Depends
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.application.exception_workflow_service import ExceptionWorkflowService
from backend.application.external_excel_read_service import ExternalExcelReadService
from backend.application.matrix_method_version_sync_service import (
    MatrixMethodVersionSyncService,
)
from backend.application.local_path_picker_service import LocalPathPickerService
from backend.application.external_resource_service import ExternalResourceService
from backend.application.intake_template_revision import request_revision_warning
from backend.application.frozen_field_revision_request_service import (
    FrozenFieldRevisionRequestService,
)
from backend.application.intake_asset_download_service import (
    IntakeAssetDownloadService,
)
from backend.application.evidence_placement_service import EvidencePlacementService
from backend.application.folder_service import FolderService
from backend.application.direct_word_intake_service import DirectWordIntakeService
from backend.application.duplicate_draft_history_cleanup_service import (
    DuplicateDraftHistoryCleanupService,
)
from backend.application.email_package_application_form_service import (
    EmailPackageApplicationFormService,
)
from backend.application.intake_precheck_service import IntakePrecheckService
from backend.application.application_form_eligibility_service import (
    IntakeAssetApplicationFormEligibilityService,
)
from backend.application.approval_package_service import ApprovalPackageService
from backend.application.intake_asset_preview_service import IntakeAssetPreviewService
from backend.application.intake_case_review_service import IntakeCaseReviewService
from backend.application.intake_confirmation_service import IntakeConfirmationService
from backend.application.intake_form_selection_service import IntakeFormSelectionService
from backend.application.intake_package_query_service import IntakePackageQueryService
from backend.application.ltr_authority import LtrAuthorityPort
from backend.application.ltr_duplicate_resolution_service import (
    LocalLtrDuplicateResolutionService,
)
from backend.application.ltr_excel_authority_adapter import (
    ExcelWorkbookLtrAuthorityAdapter,
)
from backend.application.ltr_local_commit_service import LtrLocalCommitService
from backend.application.ltr_renumber_preview_service import LtrRenumberPreviewService
from backend.application.ltr_registration_preview_service import (
    LtrRegistrationPreviewService,
)
from backend.application.ltr_workbook_write_preview_service import (
    LtrWorkbookWritePreviewService,
)
from backend.application.ltr_workbook_compatibility_service import (
    LtrWorkbookCompatibilityService,
)
from backend.application.ltr_workbook_write_commit_service import (
    LtrWorkbookYearSheetBootstrapPolicy,
    LtrWorkbookWriteCommitService,
)
from backend.application.ltr_workbook_basic_information_sync_service import (
    LtrWorkbookBasicInformationSyncService,
)
from backend.application.ltr_workbook_local_config_service import (
    LtrWorkbookLocalConfigService,
)
from backend.application.ltr_readiness_service import LtrReadinessService
from backend.application.ltr_service import LtrService
from backend.application.lookup_options_service import LookupOptionService
from backend.application.lookup_service import LookupService
from backend.application.manual_intake_service import ManualIntakeService
from backend.application.msg_package_intake_service import MsgPackageIntakeService
from backend.application.new_project_application_draft_service import (
    NewProjectApplicationDraftService,
)
from backend.application.new_project_completion_service import (
    NewProjectCompletionService,
)
from backend.application.specified_ltr_workbook_authority_preview_service import (
    SpecifiedLtrWorkbookAuthorityPreviewService,
)
from backend.application.no_ltr_project_cleanup_service import (
    NoLtrProjectCleanupService,
)
from backend.application.project_creation_draft_lifecycle_service import (
    ProjectCreationDraftLifecycleService,
)
from backend.application.project_creation_draft_query_service import (
    ProjectCreationDraftQueryService,
)
from backend.application.project_lifecycle_service import ProjectLifecycleService
from backend.application.project_lifecycle_management_service import (
    ProjectLifecycleManagementService,
)
from backend.application.project_lifecycle_state_service import (
    ProjectLifecycleStateService,
)
from backend.application.project_lifecycle_write_guard import (
    ProjectLifecycleWriteGuard,
)
from backend.application.project_ltr_cleanup_audit_service import (
    ProjectLtrCleanupAuditService,
)
from backend.application.project_registry_summary_service import (
    ProjectRegistrySummaryService,
)
from backend.application.project_service import ProjectService
from backend.application.project_basic_information_service import (
    ProjectBasicInformationService,
)
from backend.application.project_basic_information_output import (
    ConfirmedBasicInformationSnapshot,
    ProjectBasicInformationSnapshotReader,
)
from backend.application.project_basic_information_output_identity import (
    fee_form_identity,
)
from backend.application.project_test_plan_matrix_preview_service import (
    ProjectTestPlanMatrixPreviewService,
)
from backend.application.matrix_import_commit_service import (
    MatrixImportCommitService,
)
from backend.application.matrix_import_method_authority import (
    CachedStandardResourceStore,
    MatrixImportMethodAuthorityResolver,
)
from backend.application.project_matrix_draft_persistence_service import (
    ProjectMatrixDraftPersistenceService,
)
from backend.application.confirmed_matrix_authority_service import (
    ConfirmedMatrixAuthorityService,
)
from backend.application.confirmed_matrix_runtime_projection_service import (
    ConfirmedMatrixRuntimeProjectionService,
)
from backend.application.confirmed_matrix_test_record_preview_service import (
    ConfirmedMatrixTestRecordPreviewService,
)
from backend.application.confirmed_matrix_llcr_cr_record_generation_service import (
    LlcrCrRecordWorkbookGenerationService,
    MatrixEditorLlcrCrRecordPublicationService,
)
from backend.application.confirmed_matrix_llcr_cr_record_preview_service import (
    LlcrCrRecordWorkbookPreviewService,
)
from backend.application.matrix_editor_llcr_cr_record_generation_service import (
    MatrixEditorLlcrCrRecordGenerationService,
)
from backend.application.confirmed_matrix_fee_draft_service import (
    ConfirmedMatrixFeeDraftService,
)
from backend.application.confirmed_matrix_fee_evaluation_export_service import (
    ExportConfirmedMatrixFeeEvaluationCommand,
    ConfirmedMatrixFeeEvaluationExportService,
)
from backend.application.confirmed_matrix_fee_template_basic_fill_service import (
    ConfirmedMatrixFeeTemplateBasicFillService,
)
from backend.application.confirmed_fee_version_service import (
    ConfirmedFeeVersionService,
)
from backend.application.fee_evaluation_pricing_draft_persistence_service import (
    FeeEvaluationPricingDraftPersistenceService,
    edited_values_from_json,
)
from backend.application.confirmed_fee_pricing_snapshot import (
    edited_values_json_from_confirmed_fee_snapshot,
)
from backend.application.fee_evaluation_template_resource import (
    FeeEvaluationTemplateResourceStore,
    resolve_fee_evaluation_template_path,
)
from backend.application.fee_evaluation_current_pricing_draft_guard import (
    CurrentFeePricingDraftGuard,
)
from backend.application.test_record_template_resource import TestRecordTemplateResourceStore
from backend.application.test_report_draft_service import TestReportDraftService
from backend.application.llcr_result_dataset_service import (
    LlcrImportPreviewRegistry,
    LlcrResultDatasetService,
)
from backend.application.report_workspace_service import ReportWorkspaceService
from backend.application.tools_service import ToolsService
from backend.application.tools_customer_report_job_service import (
    ToolsCustomerReportJobService,
)
from backend.application.current_report_update_service import CurrentReportUpdateService
from backend.application.customer_report_projection_service import (
    CustomerReportProjectionService,
)
from backend.application.equipment_report_update_service import EquipmentReportUpdateService
from backend.application.tools_equipment_report_service import ToolsEquipmentReportService
from backend.application.tools_temperature_service import ToolsTemperatureService
from backend.infrastructure.office.temperature_workbook_gateway import TemperatureWorkbookGateway
from backend.application.test_report_template_resource import (
    TestReportTemplateResourceStore,
)
from backend.application.confirmed_matrix_authority_history_service import (
    ConfirmedMatrixAuthorityHistoryService,
)
from backend.application.confirmed_matrix_test_record_document_generation_service import (
    GenerateConfirmedMatrixTestRecordDocumentCommand,
    ConfirmedMatrixTestRecordDocumentGenerationService,
)
from backend.application.matrix_editor_test_record_document_generation_service import (
    MatrixEditorTestRecordDocumentGenerationService,
)
from backend.application.matrix_editor_test_record_publication_service import (
    MatrixEditorTestRecordPublicationService,
)
from backend.application.matrix_editor_test_record_authority import (
    ConfirmedMatrixTestRecordAuthorityMatcher,
)
from backend.application.fee_form_publication_service import (
    FeeFormPublicationService,
)
from backend.application.matrix_editor_test_status_workbook_generation_service import (
    MatrixEditorTestStatusWorkbookGenerationService,
)
from backend.application.confirmed_matrix_test_status_workbook_generation_service import (
    ConfirmedMatrixTestStatusWorkbookGenerationService,
    GenerateConfirmedMatrixTestStatusWorkbookCommand,
)
from backend.infrastructure.office.test_status_workbook_gateway import TestStatusWorkbookGateway
from backend.infrastructure.office.test_report_document_gateway import (
    TestReportDocumentGateway,
)
from backend.infrastructure.office.equipment_id_document_reader import (
    EquipmentIdDocumentReader,
)
from backend.infrastructure.files.report_publication_gateway import (
    ReportPublicationGateway,
)
from backend.infrastructure.office.customer_report_document_gateway import (
    CustomerReportDocumentGateway,
)
from backend.infrastructure.office.customer_report_subprocess_runner import (
    CustomerReportSubprocessRunner,
)
from backend.infrastructure.office.llcr_result_workbook_gateway import (
    LlcrResultWorkbookGateway,
    LocalLlcrImportSourceStore,
)
from backend.infrastructure.storage.repositories.result_dataset import (
    ResultDatasetRepository,
)
from backend.application.project_section2_sync_service import (
    ProjectSection2SyncService,
)
from backend.application.customer_feedback_form_generation_service import (
    CustomerFeedbackFormGenerationCommand,
    CustomerFeedbackFormGenerationService,
)
from backend.application.customer_feedback_template_discovery import (
    discover_customer_feedback_template,
)
from backend.application.project_folder_required_forms_service import (
    compute_sha256,
    ProjectFolderRequiredFormsService,
)
from backend.application.project_package_preview_service import (
    ProjectPackagePreviewService,
)
from backend.application.official_project_workspace_service import (
    OfficialProjectWorkspaceService,
)
from backend.application.official_folder_relocation_service import OfficialFolderRelocationService
from backend.application.official_project_folder_check_service import (
    OfficialProjectFolderCheckService,
)
from backend.application.public_drive_upload_service import PublicDriveUploadService
from backend.application.public_folder_workflow_service import PublicFolderWorkflowService
from backend.application.project_folder_open_service import ProjectFolderOpenService
from backend.application.project_file_encryption_service import ProjectFileEncryptionService
from backend.application.public_folder_year_resolver import PublicFolderYearResolver
from backend.application.project_request_material_collection_service import (
    ProjectRequestMaterialCollectionService,
)
from backend.infrastructure.files.llcr_cr_specialized_record_artifact_store import (
    LlcrCrSpecializedRecordArtifactStore,
)
from backend.infrastructure.office.llcr_cr_specialized_record_workbook_gateway import (
    LlcrCrSpecializedRecordWorkbookGateway,
)
from backend.application.project_application_form_write_back_service import (
    ProjectApplicationFormWriteBackService,
)
from backend.application.matrix_revision_flow_service import (
    MatrixRevisionFlowService,
)
from backend.application.matrix_editor_session_service import (
    MatrixEditorSessionService,
    _build_signature_from_project_draft,
)
from backend.application.matrix_fee_pending_rebase_service import (
    DefaultMatrixFeePendingRebaseBuilder,
    MatrixFeePendingRebaseService,
)
from backend.application.matrix_fee_draft_rebase_service import MatrixFeeDraftRebaseService
from backend.application.matrix_fee_rebase_promotion_service import (
    MatrixFeeRebasePromotionService,
)
from backend.application.project_test_plan_draft_service import (
    ProjectTestPlanDraftService,
)
from backend.application.source_matrix_import_persistence_service import (
    SourceMatrixImportPersistenceService,
)
from backend.application.project_test_plan_matrix_edit_service import (
    ProjectTestPlanMatrixEditService,
)
from backend.application.project_test_plan_source_candidate_service import (
    ProjectTestPlanSourceCandidateService,
)
from backend.application.project_output_record_service import (
    ProjectOutputRecordService,
)
from backend.application.section2_completion_preview_service import (
    Section2CompletionPreviewService,
)
from backend.application.section2_write_back_service import (
    Section2WriteBackService,
)
from backend.application.test_record_fee_dataset_preview_service import (
    TestRecordFeeDatasetPreviewService,
)
from backend.application.test_record_fee_document_generation_service import (
    TestRecordFeeDocumentGenerationService,
)
from backend.application.runtime_projection_read_only_service import (
    RuntimeProjectionReadOnlyService,
)
from backend.infrastructure.files import IntakeStorage
from backend.infrastructure.files.request_material_copy_gateway import (
    RequestMaterialCopyGateway,
)
from backend.infrastructure.files.official_project_folder_repair_gateway import (
    OfficialProjectFolderRepairGateway,
)
from backend.infrastructure.files.public_drive_upload_gateway import (
    PublicDriveUploadGateway,
)
from backend.infrastructure.files.public_folder_workflow_gateway import (
    PublicFolderWorkflowGateway,
)
from backend.infrastructure.files.local_folder_open_gateway import (
    LocalFolderOpenGateway,
)
from backend.infrastructure.files.project_file_encryption_gateway import (
    LocalProjectFileEncryptionGateway,
)
from backend.infrastructure.files.project_folder_required_forms_gateway import (
    ProjectFolderRequiredFormsFileGateway,
)
from backend.infrastructure.files.test_record_publication_gateway import (
    TestRecordPublicationGateway,
)
from backend.infrastructure.files.windows_path_picker import WindowsPathPicker
from backend.infrastructure.office import (
    ExcelComLtrWorkbookReadonlyOpenGateway,
    ExcelComLTRWorkbookGateway,
    FeeEvaluationWorkbookGateway,
    CustomerFeedbackWorkbookGateway,
    TestRecordDocumentGateway,
    LtrWorkbookWriteConfig,
    LtrWorkbookTransactionConfig,
    LtrWorkbookTransactionGateway,
    OfficeFacade,
)
from backend.infrastructure.office.office_file_password_gateway import (
    OfficeFilePasswordGateway,
)
from backend.infrastructure.storage.database import (
    create_database_engine,
    create_session_factory,
    init_db,
)
from backend.infrastructure.storage.repositories import (
    ApplicationFormRepository,
    ConfirmedFeeAuthorityRepository,
    ConfirmedMatrixAuthorityRepository,
    ExternalResourceRepository,
    FeeEvaluationPricingDraftEditRepository,
    FileAssetRepository,
    FrozenFieldRevisionRequestRepository,
    LtrRecordRepository,
    LtrAssociationEventRepository,
    LtrDuplicateResolutionTokenRepository,
    PrecheckResultRepository,
    ProjectCleanupAuditRecordRepository,
    ProjectBasicInformationRepository,
    ProjectFolderRecordRepository,
    ProjectLifecycleEventRepository,
    ProjectMatrixDraftRepository,
    MatrixFeePendingRebaseRepository,
    ProjectFolderRecordRepository,
    ProjectOfficialWorkspaceRepository,
    ProjectRepository,
    ProjectOutputRecordRepository,
    ProjectTemporaryContextRepository,
    ProjectTestPlanDraftRepository,
    ProjectRequestMaterialCollectionRepository,
    PublicDriveUploadRepository,
    PublicFolderWorkflowRepository,
    SourceMatrixImportRepository,
    SampleInfoRepository,
)
from backend.infrastructure.storage.repositories.lookup_options import (
    LookupOptionRepository,
)
from backend.infrastructure.storage.repositories.intake_package import (
    IntakeAssetRepository,
    IntakeCaseRepository,
    IntakeDraftRepository,
    IntakePackageRepository,
)
from backend.domain import (
    ExternalResourceType,
)
from backend.shared.config import OfficialWorkspaceSettings, Settings


_engine_initialization_lock = RLock()


@lru_cache(maxsize=1)
def _get_initialized_engine() -> Engine:
    engine = create_database_engine()
    try:
        init_db(engine)
    except BaseException:
        engine.dispose()
        raise
    return engine


def get_engine() -> Engine:
    """Return the engine after one completed initialization in this process."""
    # Lock before cache lookup: lru_cache alone permits concurrent cold calls.
    with _engine_initialization_lock:
        return _get_initialized_engine()


def _clear_engine_cache() -> None:
    with _engine_initialization_lock:
        _get_initialized_engine.cache_clear()


# Keep the cache inspection/reset interface used by isolated dependency tests.
get_engine.cache_info = _get_initialized_engine.cache_info
get_engine.cache_clear = _clear_engine_cache


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    """Return the application session factory."""
    return create_session_factory(get_engine())


def get_session() -> Generator[Session, None, None]:
    """Yield a database session for one request."""
    with get_session_factory()() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            for assets in session.info.pop('report_content_assets', ()):
                assets.close()


@lru_cache(maxsize=1)
def get_project_folder_generation_service():
    """Own backend worker/session lifetime independently of browser requests."""
    from backend.api.project_folder_generation_composition import ProjectFolderGenerationRunner
    return ProjectFolderGenerationRunner(get_session_factory(), get_settings()).service()


@lru_cache(maxsize=1)
def get_project_file_generation_service():
    """Cache the worker owner, never tie generation to one HTTP session."""
    from backend.api.project_file_generation_runner import ProjectFileGenerationRunner
    return ProjectFileGenerationRunner(get_session_factory(), get_settings()).service()


def _require_project_files_clear(settings, project_id):
    from backend.application.project_file_generation_guard import require_project_file_generation_clear
    from backend.infrastructure.files.project_file_generation_journal import ProjectFileGenerationJournal
    require_project_file_generation_clear(ProjectFileGenerationJournal(settings.data_dir / "project_file_generation"), project_id)


def _ltr_duplicate_resolution_service(
    session: Session,
    *,
    project_repository: ProjectRepository,
    ltr_repository: LtrRecordRepository,
) -> LocalLtrDuplicateResolutionService:
    """Build the local LTR duplicate resolution service for one request."""
    return LocalLtrDuplicateResolutionService(
        ltr_store=ltr_repository,
        project_store=project_repository,
        token_store=LtrDuplicateResolutionTokenRepository(session),
        event_store=LtrAssociationEventRepository(session),
    )


def get_project_service(session: Session = Depends(get_session)) -> ProjectService:
    """Build a project service for API routes."""
    return ProjectService(
        ProjectRepository(session),
        ProjectTemporaryContextRepository(session),
        application_form_store=ApplicationFormRepository(session), sample_store=SampleInfoRepository(session),
        intake_source=_temporary_project_intake_source(session),
    )


def get_settings() -> Settings:
    """Return application settings."""
    return Settings.load()


def get_project_registry_summary_service(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
) -> ProjectRegistrySummaryService:
    """Build a read-only Project registry summary service."""
    from backend.infrastructure.storage.repositories.project_library import ProjectLibraryRepository

    @lru_cache(maxsize=1)
    def worksheet():
        return get_report_authoring_service(session, settings).worksheet()

    return ProjectRegistrySummaryService(
        project_store=ProjectRepository(session),
        ltr_store=LtrRecordRepository(session),
        temporary_context_store=ProjectTemporaryContextRepository(session),
        basic_information_store=ProjectBasicInformationRepository(session),
        matrix_store=ConfirmedMatrixAuthorityRepository(session),
        group_completion_service=_group_completion(session, worksheet=worksheet if isinstance(settings, Settings) else None),
        project_library_store=ProjectLibraryRepository(session),
    )


def _group_completion(session, detailed=None, *, worksheet=None):
    from backend.application.group_completion_service import GroupCompletionService
    from backend.application.project_lifecycle_write_guard import LifecycleWriteOperation
    from backend.infrastructure.storage.repositories.group_completion import GroupCompletionRepository
    guard = ProjectLifecycleWriteGuard(ProjectRepository(session))
    return GroupCompletionService(ConfirmedMatrixAuthorityRepository(session),
        GroupCompletionRepository(session),
        lambda project_id: guard.require_write_allowed(project_id, LifecycleWriteOperation.MATRIX_EDITOR_CONFIRM),
        lambda: datetime.now(timezone.utc).isoformat(), detailed=detailed, worksheet=worksheet)


def get_project_basic_information_service(
    session: Session = Depends(get_session),
) -> ProjectBasicInformationService:
    """Build Project Basic Information authority service."""
    from backend.application.project_basic_information_source import read_application_specifications

    def specifications(project_id: str) -> str:
        context = ProjectTemporaryContextRepository(session).get_by_project(project_id)
        if context is not None and context.intake_snapshot_json:
            return read_application_specifications(captured_snapshot=context.intake_snapshot_json)
        case = IntakeCaseRepository(session).get_by_confirmed_project(project_id)
        draft = IntakeDraftRepository(session).get_by_case(case.case_id) if case else None
        return read_application_specifications(draft=draft)

    return ProjectBasicInformationService(
        project_store=ProjectRepository(session),
        ltr_store=LtrRecordRepository(session),
        application_form_store=ApplicationFormRepository(session),
        sample_store=SampleInfoRepository(session),
        basic_information_store=ProjectBasicInformationRepository(session),
        clock=lambda: datetime.now(timezone.utc).isoformat(),
        application_specifications=specifications,
        lifecycle_write_guard=ProjectLifecycleWriteGuard(ProjectRepository(session)),
    )


def get_project_lifecycle_write_guard(
    session: Session = Depends(get_session),
) -> ProjectLifecycleWriteGuard:
    """Build a lifecycle write guard using Project lifecycle overlay state."""
    return ProjectLifecycleWriteGuard(ProjectRepository(session))


def get_download_basic_information_reader(session: Session) -> ProjectBasicInformationSnapshotReader:
    """Compose read-only source fallback; formal reads still return confirmed snapshots only."""
    from backend.application.project_basic_information_source import ProjectBasicInformationSourceAssembler
    from backend.application.project_identity import select_registered_ltr, registered_sample_description

    projects = ProjectRepository(session)
    sources = ProjectBasicInformationSourceAssembler(
        ltr_store=LtrRecordRepository(session), application_form_store=ApplicationFormRepository(session),
        sample_store=SampleInfoRepository(session),
    )

    def values(project_id: str) -> dict[str, str]:
        project = projects.get(project_id)
        if project is None:
            return {}
        available = {key: field.source_value for key, field in sources.assemble(project).items()
                     if field.source_value.strip()}
        ltr = select_registered_ltr(LtrRecordRepository(session).list_by_project(project_id))
        if ltr is not None:
            description = registered_sample_description(ltr)
            if description:
                available["product_description"] = description
        return available

    return ProjectBasicInformationSnapshotReader(ProjectBasicInformationRepository(session), download_sources=values)


def get_project_lifecycle_management_service(
    session: Session = Depends(get_session),
) -> ProjectLifecycleManagementService:
    """Build project lifecycle stop/delete management service."""
    return ProjectLifecycleManagementService(
        project_store=ProjectRepository(session),
        temporary_context_store=ProjectTemporaryContextRepository(session),
        ltr_store=LtrRecordRepository(session),
        confirmed_matrix_store=ConfirmedMatrixAuthorityRepository(session),
        official_workspace_store=ProjectOfficialWorkspaceRepository(session),
        folder_store=ProjectFolderRecordRepository(session),
        file_asset_store=FileAssetRepository(session),
        output_store=ProjectOutputRecordRepository(session),
        request_material_store=ProjectRequestMaterialCollectionRepository(session),
        confirmed_fee_store=ConfirmedFeeAuthorityRepository(session),
        matrix_draft_store=ProjectMatrixDraftRepository(session),
        audit_store=ProjectCleanupAuditRecordRepository(session),
    )


def get_project_lifecycle_state_service(
    session: Session = Depends(get_session),
) -> ProjectLifecycleStateService:
    """Build TASK_337A project lifecycle overlay service."""
    return ProjectLifecycleStateService(
        project_store=ProjectRepository(session),
        ltr_store=LtrRecordRepository(session),
        event_store=ProjectLifecycleEventRepository(session),
        output_status_service=ProjectOutputRecordService(
            project_store=ProjectRepository(session),
            draft_store=ProjectTestPlanDraftRepository(session),
            output_store=ProjectOutputRecordRepository(session),
        ),
    )


def get_project_test_plan_matrix_preview_service(
    session: Session = Depends(get_session),
) -> ProjectTestPlanMatrixPreviewService:
    """Build the read-only project test-plan Matrix preview service."""
    from backend.infrastructure.office.connlab_matrix_xlsx_gateway import (
        ConnLabMatrixXlsxGateway,
    )

    return ProjectTestPlanMatrixPreviewService(
        xlsx_gateway=ConnLabMatrixXlsxGateway(),
        basic_information_reader=ProjectBasicInformationSnapshotReader(
            ProjectBasicInformationRepository(session)
        )
    )


def get_project_schedule_service(
    session: Session = Depends(get_session),
):
    """Build the independent Project Schedule authority service."""
    from backend.application.project_basic_information_output import (
        ProjectBasicInformationSnapshotReader,
    )
    from backend.application.project_schedule_service import ProjectScheduleService
    from backend.infrastructure.storage.repositories.project_schedule import (
        ProjectScheduleRepository,
    )

    return ProjectScheduleService(
        repository=ProjectScheduleRepository(session),
        basic_information_reader=ProjectBasicInformationSnapshotReader(
            ProjectBasicInformationRepository(session)
        ),
        confirmed_matrix_store=ConfirmedMatrixAuthorityRepository(session),
        clock=lambda: datetime.now(timezone.utc).isoformat(),
    )


def get_project_schedule_output_reader(session: Session):
    """Build the confirmed schedule read boundary used by formal outputs."""
    from backend.application.project_basic_information_output import (
        ProjectBasicInformationSnapshotReader,
    )
    from backend.application.project_schedule_output import ProjectScheduleOutputReader
    from backend.infrastructure.storage.repositories.project_schedule import (
        ProjectScheduleRepository,
    )

    return ProjectScheduleOutputReader(
        ProjectScheduleRepository(session),
        ProjectBasicInformationSnapshotReader(ProjectBasicInformationRepository(session)),
        ConfirmedMatrixAuthorityRepository(session),
        matrix_drafts=ProjectMatrixDraftRepository(session),
    )


def get_matrix_import_commit_service(
    session: Session = Depends(get_session),
) -> MatrixImportCommitService:
    """Build atomic Import Matrix Replace commit service."""
    source_store = SourceMatrixImportRepository(session)
    resources = CachedStandardResourceStore(ExternalResourceRepository(session))
    return MatrixImportCommitService(
        project_store=ProjectRepository(session),
        source_store=source_store,
        draft_store=ProjectMatrixDraftRepository(session),
        source_persistence_service=SourceMatrixImportPersistenceService(
            store=source_store
        ),
        method_authority=MatrixImportMethodAuthorityResolver(
            resource_store=resources,
            catalog_reader=ExternalExcelReadService(resources),
        ),
        transaction_scope=session.begin_nested,
    )


def get_project_test_plan_draft_service(
    session: Session = Depends(get_session),
) -> ProjectTestPlanDraftService:
    """Build the Project test-plan draft persistence service."""
    return ProjectTestPlanDraftService(
        project_store=ProjectRepository(session),
        draft_store=ProjectTestPlanDraftRepository(session),
        source_matrix_import_persistence_service=SourceMatrixImportPersistenceService(
            store=SourceMatrixImportRepository(session)
        ),
    )


def get_project_matrix_draft_persistence_service(
    session: Session = Depends(get_session),
) -> ProjectMatrixDraftPersistenceService:
    """Build the Project Matrix draft persistence service."""
    return ProjectMatrixDraftPersistenceService(
        project_store=ProjectRepository(session),
        source_store=SourceMatrixImportRepository(session),
        draft_store=ProjectMatrixDraftRepository(session),
    )


def get_confirmed_matrix_authority_service(
    session: Session = Depends(get_session),
) -> ConfirmedMatrixAuthorityService:
    """Build the Confirmed Matrix authority confirmation service."""
    return ConfirmedMatrixAuthorityService(
        project_store=ProjectRepository(session),
        draft_store=ProjectMatrixDraftRepository(session),
        confirmed_store=ConfirmedMatrixAuthorityRepository(session),
    )


def get_confirmed_matrix_runtime_projection_service(
    session: Session = Depends(get_session),
) -> ConfirmedMatrixRuntimeProjectionService:
    """Build confirmed-authority runtime projection read-only service."""
    return ConfirmedMatrixRuntimeProjectionService(
        confirmed_store=ConfirmedMatrixAuthorityRepository(session),
        runtime_projection_service=RuntimeProjectionReadOnlyService(),
    )


def get_confirmed_matrix_test_record_preview_service(
    session: Session = Depends(get_session),
) -> ConfirmedMatrixTestRecordPreviewService:
    """Build confirmed-authority Test Record preview read-only service."""
    return ConfirmedMatrixTestRecordPreviewService(
        confirmed_store=ConfirmedMatrixAuthorityRepository(session),
    )


def get_confirmed_matrix_fee_draft_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(lambda: get_settings()),
) -> ConfirmedMatrixFeeDraftService:
    """Build confirmed-authority Fee Evaluation draft read-only service."""
    return ConfirmedMatrixFeeDraftService(
        confirmed_store=ConfirmedMatrixAuthorityRepository(session),
        contact_measurement_adapter=_confirmed_contact_measurement_consumer_adapter(
            session,
            settings,
        ),
        contact_point_profile_adapter=_confirmed_contact_point_profile_consumer_adapter(
            session,
        ),
    )


def get_confirmed_matrix_fee_evaluation_export_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(lambda: get_settings()),
) -> ConfirmedMatrixFeeEvaluationExportService:
    """Build the in-process native XLSX Fee Evaluation export service."""
    return build_direct_confirmed_matrix_fee_evaluation_export_service(
        session=session,
        settings=settings,
    )


def get_fee_evaluation_pricing_draft_service(
    session: Session = Depends(get_session),
) -> FeeEvaluationPricingDraftPersistenceService:
    """Build the Fee Evaluation pricing draft persistence service."""
    return _build_fee_evaluation_pricing_draft_service(session)


def get_confirmed_fee_version_service(
    session: Session = Depends(get_session),
) -> ConfirmedFeeVersionService:
    """Build the Confirmed Fee authority version service."""
    return ConfirmedFeeVersionService(
        pricing_draft_loader=_build_fee_evaluation_pricing_draft_service(session),
        confirmed_fee_store=ConfirmedFeeAuthorityRepository(session),
    )


def build_direct_confirmed_matrix_fee_evaluation_export_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(lambda: get_settings()),
) -> ConfirmedMatrixFeeEvaluationExportService:
    """Build direct confirmed-authority Fee Evaluation export service."""
    confirmed_store = ConfirmedMatrixAuthorityRepository(session)
    return ConfirmedMatrixFeeEvaluationExportService(
        fee_draft_service=ConfirmedMatrixFeeDraftService(
            confirmed_store=confirmed_store,
            contact_measurement_adapter=_confirmed_contact_measurement_consumer_adapter(
                session,
                settings,
            ),
            contact_point_profile_adapter=_confirmed_contact_point_profile_consumer_adapter(
                session,
            ),
        ),
        confirmed_store=confirmed_store,
        project_output_service=ProjectOutputRecordService(
            project_store=ProjectRepository(session),
            draft_store=ProjectTestPlanDraftRepository(session),
            output_store=ProjectOutputRecordRepository(session),
        ),
        workbook_writer=FeeEvaluationWorkbookGateway(),
        current_pricing_draft_guard=CurrentFeePricingDraftGuard(
            pricing_draft_loader=_build_fee_evaluation_pricing_draft_service(session),
        ),
    )


def get_confirmed_matrix_authority_history_service(
    session: Session = Depends(get_session),
) -> ConfirmedMatrixAuthorityHistoryService:
    """Build confirmed-authority lightweight history read-only service."""
    return ConfirmedMatrixAuthorityHistoryService(
        confirmed_store=ConfirmedMatrixAuthorityRepository(session),
    )


def _record_details(session):
    from backend.application.test_record_details import RecordDetails
    from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository
    return RecordDetails(ConfirmedMatrixAuthorityRepository(session), WorksheetRepository(session))


def get_confirmed_matrix_test_record_document_generation_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ConfirmedMatrixTestRecordDocumentGenerationService:
    """Build confirmed-authority Test Record Word generation service."""
    return ConfirmedMatrixTestRecordDocumentGenerationService(
        record_details=_record_details(session),
        preview_service=ConfirmedMatrixTestRecordPreviewService(
            confirmed_store=ConfirmedMatrixAuthorityRepository(session),
        ),
        project_store=ProjectRepository(session),
        writer=TestRecordDocumentGateway(),
        folder_store=ProjectFolderRecordRepository(session),
        ltr_store=LtrRecordRepository(session),
        intake_case_store=IntakeCaseRepository(session),
        intake_draft_store=IntakeDraftRepository(session),
        application_form_store=ApplicationFormRepository(session),
        basic_information_reader=get_download_basic_information_reader(session),
    )


def get_test_report_draft_service(
    session: Session = Depends(get_session),
) -> TestReportDraftService:
    return _draft_service(session)


def _draft_service(session: Session, wording_root: Path | None = None) -> TestReportDraftService:
    """Build confirmed-authority E-3707_H report draft generation service."""
    from backend.infrastructure.storage.report_purpose_repository import ReportPurposeRepository

    from backend.application.report_authoring.wording_workflow import prepare_report

    return TestReportDraftService(
        prepare_wording=lambda report: prepare_report(report, wording_root),
        purpose_reader=ReportPurposeRepository(session).get,
        preview_service=ConfirmedMatrixTestRecordPreviewService(
            confirmed_store=ConfirmedMatrixAuthorityRepository(session),
        ),
        basic_information_reader=ProjectBasicInformationSnapshotReader(
            ProjectBasicInformationRepository(session)
        ),
        project_schedule_reader=get_project_schedule_output_reader(session),
        writer=TestReportDocumentGateway(),
    )


@lru_cache(maxsize=1)
def get_llcr_import_preview_registry() -> LlcrImportPreviewRegistry:
    """Keep non-authoritative LLCR previews available between inspect and confirm."""
    return LlcrImportPreviewRegistry()


def get_llcr_result_dataset_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(lambda: get_settings()),
) -> LlcrResultDatasetService:
    """Build the LLCR inspect -> confirm ResultDataset module."""
    return LlcrResultDatasetService(
        preview_service=_llcr_cr_record_workbook_preview_service(session),
        workbook_gateway=LlcrResultWorkbookGateway(),
        source_store=LocalLlcrImportSourceStore(
            settings.data_dir / "report_import_previews"
        ),
        preview_registry=get_llcr_import_preview_registry(),
        repository=ResultDatasetRepository(session),
        clock=lambda: datetime.now(timezone.utc).isoformat(),
    )


def get_report_workspace_service(
    session: Session = Depends(get_session),
) -> ReportWorkspaceService:
    """Build Internal Report draft revision orchestration."""
    confirmed_store = ConfirmedMatrixAuthorityRepository(session)

    def archive_revision_location(project_id, previous_path, archive_path):
        from sqlalchemy import select
        from backend.infrastructure.storage.models_result_dataset import ReportDraftRevisionModel
        for row in session.scalars(select(ReportDraftRevisionModel).where(
            ReportDraftRevisionModel.project_id == project_id,
            ReportDraftRevisionModel.file_path == str(previous_path),
        )).all():
            # Authority/lineage stays immutable; the retained artifact location
            # follows its archive so historical download interfaces remain valid.
            row.file_path = str(archive_path)

    return ReportWorkspaceService(
        repository=ResultDatasetRepository(session),
        initial_report_service=get_test_report_draft_service(session),
        llcr_writer=TestReportDocumentGateway(),
        customer_report_writer=CustomerReportDocumentGateway(),
        clock=lambda: datetime.now(timezone.utc).isoformat(),
        basic_information_reader=ProjectBasicInformationSnapshotReader(
            ProjectBasicInformationRepository(session)
        ),
        confirmed_matrix_store=confirmed_store,
        official_workspace_store=ProjectOfficialWorkspaceRepository(session),
        current_report_reader=get_current_report_update_service(session).get_current_report,
        archive_revision_location=archive_revision_location,
        llcr_retest_issue=_llcr_retest_issue(session),
    )


def _read_internal_report_generation_snapshot(session, settings, project_id):
    from backend.application.internal_report_generation_service import InternalReportGenerationError, InternalReportGenerationSnapshot, PurposeComparison
    from backend.infrastructure.office.report_purpose import PurposeSectionsAbsent, read_historical_purpose
    from backend.application.test_report_draft_service import GenerateTestReportDraftCommand
    from backend.application.test_report_template_resource import resolve_test_report_template_path
    from backend.application.project_lifecycle_write_guard import LifecycleWriteOperation
    from backend.infrastructure.files.generation_journal import json_value
    from hashlib import sha256
    import json
    from backend.infrastructure.official_workspace_manifest import OfficialWorkspaceManifestGateway, stable_folder_identity

    get_project_lifecycle_write_guard(session).require_write_allowed(project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE)
    files = ReportPublicationGateway()
    resources = ExternalResourceRepository(session)
    configured_root = _active_resource_path(resources, ExternalResourceType.PROJECT_OUTPUT_ROOT)
    try:
        template = resolve_test_report_template_path(resources)
    except ValueError as exc:
        raise InternalReportGenerationError(f"{exc} Open Settings > External Resources and select the approved template folder, then preview again.") from exc
    basic = ProjectBasicInformationRepository(session).get_latest_confirmed(project_id)
    matrix = ConfirmedMatrixAuthorityRepository(session).get_active_by_project(project_id)
    workspace = ProjectOfficialWorkspaceRepository(session).get_by_project(project_id)
    manifests = OfficialWorkspaceManifestGateway()
    workspace_identity = manifests.verify_report_workspace(workspace, project_id) if workspace is not None else None
    current = get_current_report_update_service(session).get_current_report(project_id)
    if current.status == "ambiguous":
        raise InternalReportGenerationError("Multiple current Internal Reports were found. Keep exactly one in the project folder and preview again.")
    managed_root = settings.data_dir / "generated_test_reports"
    if workspace is not None:
        target_dir, mode = workspace.official_folder_path, "official"
        history = workspace.local_workspace_path / "History" / "Report"
    else:
        target_dir, mode = managed_root, "managed_draft"
        history = current.history_root or managed_root / "History" / "Report"
    if current.mode == "managed_draft" and current.file_path is not None:
        history = current.history_root
    prepared = _draft_service(session, wording_root=settings.data_dir / 'report_authoring_assets').prepare(GenerateTestReportDraftCommand(
        project_id, template, target_dir, "official_current" if workspace is not None else "managed_draft",
    ))
    output_roots = [managed_root]
    if configured_root is not None:
        output_roots.append(configured_root)
    if workspace is not None:
        output_roots.append(workspace.local_workspace_path)
    if any(template.is_relative_to(root) for root in output_roots):
        raise InternalReportGenerationError(f"The approved report template {template} is inside project output storage. Select the original template folder in Settings and preview again.")
    if workspace is None:
        target_dir = prepared.target_dir
        history = current.history_root or target_dir / "History" / "Report"
    elif prepared.report.report_number.casefold() != workspace.dl_number.casefold():
        raise InternalReportGenerationError(f"Confirmed LTR {prepared.report.report_number} differs from {workspace.dl_number} registered at {workspace.local_workspace_path}. Review Basic Information and link the correct folder.")
    paths = [template, target_dir / prepared.file_name, history, settings.data_dir / "internal_report_staging"]
    if current.file_path is not None:
        paths.append(current.file_path)
    manifests.require_unredirected_paths(*paths)
    latest = ResultDatasetRepository(session).latest_report_revision(project_id)
    signature = sha256(json.dumps(json_value({"basic": basic, "matrix": matrix, "workspace": workspace,
        "workspace_identity": workspace_identity, "template_path": template,
        "template_sha256": files.fingerprint(template),
        "wording_version": prepared.report.wording_id, "purpose": prepared.report.rendered_purpose,
        "current_file_identity": stable_folder_identity(current.file_path) if current.file_path else None,
        "managed_folder_identity": stable_folder_identity(target_dir) if current.mode == "managed_draft" and target_dir.is_dir() else None,
        "data_root_identity": stable_folder_identity(settings.data_dir) if settings.data_dir.is_dir() else None,
        "latest_report_revision": latest,
        "project": ProjectRepository(session).get(project_id)}), default=str,
        sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    comparison = None
    draft = prepared.report.rendered_purpose
    if draft is not None and current.status == "ready" and current.file_path:
        try:
            current_word = read_historical_purpose(current.file_path, allow_empty=True)
        except PurposeSectionsAbsent:
            # Nothing to compare for a system-only suggestion in a legacy
            # results document. The existing explicit archive gate still applies.
            report = prepared.report
            if report.purpose_revision or report.purpose_text.strip() or report.reviewed_purpose is not None:
                raise
        else:
            if current_word != draft.strip():
                comparison = PurposeComparison(current_word=current_word, project_draft=draft)
    return InternalReportGenerationSnapshot(prepared, current, target_dir, history, mode, signature, comparison)


def _llcr_retest_issue(session):
    from backend.application.report_authoring.retest_evidence import dataset_issue
    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
    from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository
    store = WorksheetRepository(session)
    datasets = ResultDatasetRepository(session)
    reports = ReportAuthoringRepository(session)
    measurements = get_measurement_store(session)
    return lambda dataset: dataset_issue(store.management_events(dataset.project_id), dataset, datasets,
                                         reports, measurements)


def get_current_report_update_service(
    session: Session = Depends(get_session),
) -> CurrentReportUpdateService:
    """Build safe, region-scoped current Internal Report updates."""
    return CurrentReportUpdateService(
        workspace_store=ProjectOfficialWorkspaceRepository(session),
        report_store=ResultDatasetRepository(session),
        confirmed_matrix_store=ConfirmedMatrixAuthorityRepository(session),
        llcr_writer=TestReportDocumentGateway(),
        equipment_writer=TestReportDocumentGateway(),
        files=ReportPublicationGateway(),
        llcr_retest_issue=_llcr_retest_issue(session),
    )


def get_equipment_report_update_service(
    session: Session = Depends(get_session),
) -> EquipmentReportUpdateService:
    """Build EquipmentID/catalog preview and controlled report update orchestration."""
    resources = ExternalResourceRepository(session)
    return EquipmentReportUpdateService(
        workspace_store=ProjectOfficialWorkspaceRepository(session),
        source_reader=EquipmentIdDocumentReader(),
        catalog_reader=ExternalExcelReadService(resources),
        current_report_updates=get_current_report_update_service(session),
        today=date.today,
    )


def get_matrix_editor_test_record_document_generation_service(
    session: Session = Depends(get_session),
) -> MatrixEditorTestRecordDocumentGenerationService:
    """Build Matrix-Editor-current-state Test Record preview generation service."""
    return MatrixEditorTestRecordDocumentGenerationService(
        record_details=_record_details(session),
        project_store=ProjectRepository(session),
        writer=TestRecordDocumentGateway(),
        ltr_store=LtrRecordRepository(session),
        intake_case_store=IntakeCaseRepository(session),
        intake_draft_store=IntakeDraftRepository(session),
        application_form_store=ApplicationFormRepository(session),
        basic_information_reader=get_download_basic_information_reader(session),
    )


def get_matrix_editor_test_record_publication_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MatrixEditorTestRecordPublicationService:
    """Build direct publication for a current-state Matrix Test Record."""
    return MatrixEditorTestRecordPublicationService(
        record_details=_record_details(session),
        workspace_store=ProjectOfficialWorkspaceRepository(session),
        authority_matcher=ConfirmedMatrixTestRecordAuthorityMatcher(
            ConfirmedMatrixAuthorityRepository(session)
        ),
        basic_information_reader=ProjectBasicInformationSnapshotReader(
            ProjectBasicInformationRepository(session)
        ),
        document_generation_service=(
            get_matrix_editor_test_record_document_generation_service(session)
        ),
        file_gateway=TestRecordPublicationGateway(),
        lifecycle_write_guard=ProjectLifecycleWriteGuard(ProjectRepository(session)),
    )


class _ConfirmedFeeFormPublicationGenerator:
    def __init__(self, fee_export_service, template_resource_store) -> None:
        self._fee_export = fee_export_service
        self._templates = template_resource_store

    def generate(
        self,
        *,
        project_id: str,
        output_dir: Path,
        output_file_name: str,
        confirmed_fee: object,
        basic_information: object,
    ) -> Path:
        edited_values = edited_values_from_json(
            edited_values_json_from_confirmed_fee_snapshot(
                str(getattr(confirmed_fee, "pricing_snapshot_json"))
            )
        )
        result = self._fee_export.export(
            ExportConfirmedMatrixFeeEvaluationCommand(
                project_id=project_id,
                template_path=resolve_fee_evaluation_template_path(self._templates),
                output_dir=output_dir,
                output_file_name=output_file_name,
                overwrite=True,
                allow_review_required=True,
                fill_mode="matrix_basic",
                output_purpose="draft_preview",
                edited_values=edited_values,
                basic_information_values=fee_form_identity(basic_information).as_dict(),
            )
        )
        return result.output_path


def get_fee_form_publication_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(lambda: get_settings()),
) -> FeeFormPublicationService:
    """Build authority-aware direct Fee Form publication."""
    return FeeFormPublicationService(
        workspace_store=ProjectOfficialWorkspaceRepository(session),
        confirmed_fee_reader=get_confirmed_fee_version_service(session),
        basic_information_reader=get_download_basic_information_reader(session),
        generator=_ConfirmedFeeFormPublicationGenerator(
            get_confirmed_matrix_fee_evaluation_export_service(session, settings),
            ExternalResourceRepository(session),
        ),
        file_gateway=TestRecordPublicationGateway(resource_label="Fee Form"),
        lifecycle_write_guard=ProjectLifecycleWriteGuard(ProjectRepository(session)),
    )


def get_matrix_revision_flow_service(
    session: Session = Depends(get_session),
) -> MatrixRevisionFlowService:
    """Build backend Matrix revision flow service."""
    return MatrixRevisionFlowService(
        project_store=ProjectRepository(session),
        draft_store=ProjectMatrixDraftRepository(session),
        confirmed_store=ConfirmedMatrixAuthorityRepository(session),
    )


def get_matrix_editor_session_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(lambda: get_settings()),
) -> MatrixEditorSessionService:
    """Build Matrix Editor temporary session service."""
    confirmed_store = ConfirmedMatrixAuthorityRepository(session)
    matrix_draft_store = ProjectMatrixDraftRepository(session)
    resources = CachedStandardResourceStore(ExternalResourceRepository(session))
    return MatrixEditorSessionService(
        project_store=ProjectRepository(session),
        confirmed_store=confirmed_store,
        source_store=SourceMatrixImportRepository(session),
        draft_store=matrix_draft_store,
        draft_persistence_service=ProjectMatrixDraftPersistenceService(
            project_store=ProjectRepository(session),
            source_store=SourceMatrixImportRepository(session),
            draft_store=matrix_draft_store,
        ),
        matrix_import_commit_service=MatrixImportCommitService(
            project_store=ProjectRepository(session),
            source_store=SourceMatrixImportRepository(session),
            draft_store=matrix_draft_store,
            source_persistence_service=SourceMatrixImportPersistenceService(
                store=SourceMatrixImportRepository(session)
            ),
            method_authority=MatrixImportMethodAuthorityResolver(
                resource_store=resources,
                catalog_reader=ExternalExcelReadService(resources),
            ),
            transaction_scope=session.begin_nested,
        ),
        matrix_revision_flow_service=MatrixRevisionFlowService(
            project_store=ProjectRepository(session),
            draft_store=matrix_draft_store,
            confirmed_store=confirmed_store,
        ),
        confirmed_matrix_authority_service=ConfirmedMatrixAuthorityService(
            project_store=ProjectRepository(session),
            draft_store=matrix_draft_store,
            confirmed_store=confirmed_store,
        ),
        point_profile_adapter=_confirmed_contact_point_profile_consumer_adapter(session),
        pending_fee_rebase_service=MatrixFeePendingRebaseService(
            draft_store=matrix_draft_store,
            pending_store=MatrixFeePendingRebaseRepository(session),
            rebase_builder=DefaultMatrixFeePendingRebaseBuilder(
                basic_fill_service=ConfirmedMatrixFeeTemplateBasicFillService(
                    confirmed_store=confirmed_store,
                ),
                pricing_draft_store=FeeEvaluationPricingDraftEditRepository(session),
            ),
            draft_signature_builder=_build_signature_from_project_draft,
        ),
        fee_rebase_promotion_service=MatrixFeeRebasePromotionService(
            pending_store=MatrixFeePendingRebaseRepository(session),
            pricing_draft_store=FeeEvaluationPricingDraftEditRepository(session),
            confirmed_fee_store=ConfirmedFeeAuthorityRepository(session),
            confirmed_matrix_store=confirmed_store,
            rebase_service=MatrixFeeDraftRebaseService(),
            contact_measurement_adapter=_confirmed_contact_measurement_consumer_adapter(
                session,
                settings,
            ),
            contact_point_profile_adapter=_confirmed_contact_point_profile_consumer_adapter(
                session,
            ),
            pricing_draft_persistence_service=_build_fee_evaluation_pricing_draft_service(
                session
            ),
        ),
        lifecycle_write_guard=ProjectLifecycleWriteGuard(ProjectRepository(session)),
    )


def _build_fee_evaluation_pricing_draft_service(
    session: Session,
) -> FeeEvaluationPricingDraftPersistenceService:
    """Compose V2 pricing drafts from the same confirmed authorities as Fee defaults."""
    confirmed_store = ConfirmedMatrixAuthorityRepository(session)
    point_profile_adapter = _confirmed_contact_point_profile_consumer_adapter(session)
    measurement_plan_adapter = _confirmed_contact_measurement_consumer_adapter(
        session,
        get_settings(),
    )
    return FeeEvaluationPricingDraftPersistenceService(
        basic_fill_service=ConfirmedMatrixFeeTemplateBasicFillService(
            confirmed_store=confirmed_store,
        ),
        draft_store=FeeEvaluationPricingDraftEditRepository(session),
        lifecycle_write_guard=ProjectLifecycleWriteGuard(ProjectRepository(session)),
        automatic_defaults_provider=ConfirmedMatrixFeeDraftService(
            confirmed_store=confirmed_store,
            contact_measurement_adapter=measurement_plan_adapter,
            contact_point_profile_adapter=point_profile_adapter,
        ),
        point_profile_provider=point_profile_adapter,
        measurement_plan_provider=measurement_plan_adapter,
    )


def get_project_test_plan_matrix_edit_service(
    session: Session = Depends(get_session),
) -> ProjectTestPlanMatrixEditService:
    """Build the controlled Matrix edit/validate/confirm service."""
    return ProjectTestPlanMatrixEditService(
        draft_service=ProjectTestPlanDraftService(
            project_store=ProjectRepository(session),
            draft_store=ProjectTestPlanDraftRepository(session),
        )
    )


def get_project_test_plan_source_candidate_service(
    session: Session = Depends(get_session),
) -> ProjectTestPlanSourceCandidateService:
    """Build the Project test-plan source candidate read-model service."""
    return ProjectTestPlanSourceCandidateService(
        project_store=ProjectRepository(session),
        file_asset_store=FileAssetRepository(session),
        official_workspace_store=ProjectOfficialWorkspaceRepository(session),
    )


def get_project_output_record_service(
    session: Session = Depends(get_session),
) -> ProjectOutputRecordService:
    """Build the persisted project output ledger service."""
    return ProjectOutputRecordService(
        project_store=ProjectRepository(session),
        draft_store=ProjectTestPlanDraftRepository(session),
        output_store=ProjectOutputRecordRepository(session),
    )


def get_section2_completion_preview_service(
    session: Session = Depends(get_session),
) -> Section2CompletionPreviewService:
    """Build the read-only Section 2 completion preview service."""
    return Section2CompletionPreviewService(
        project_store=ProjectRepository(session),
        draft_store=ProjectTestPlanDraftRepository(session),
    )


def get_section2_write_back_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Section2WriteBackService:
    """Build the controlled Section 2 write-back service."""
    return Section2WriteBackService(
        application=get_project_application_form_write_back_service(session, settings),
        project_store=ProjectRepository(session),
        draft_store=ProjectTestPlanDraftRepository(session),
    )


def get_project_section2_sync_service(
    session: Session = Depends(get_session),
) -> ProjectSection2SyncService:
    """Build the structured Project Section 2 date sync service."""
    return ProjectSection2SyncService(
        project_store=ProjectRepository(session),
        confirmed_matrix_store=ConfirmedMatrixAuthorityRepository(session),
        project_schedule_reader=get_project_schedule_output_reader(session),
        application_form_store=ApplicationFormRepository(session),
    )


def get_test_record_fee_dataset_preview_service(
    session: Session = Depends(get_session),
) -> TestRecordFeeDatasetPreviewService:
    """Build the read-only test record and fee dataset preview service."""
    return TestRecordFeeDatasetPreviewService(
        project_store=ProjectRepository(session),
        draft_store=ProjectTestPlanDraftRepository(session),
    )


def get_test_record_fee_document_generation_service(
    session: Session = Depends(get_session),
) -> TestRecordFeeDocumentGenerationService:
    """Build the controlled test-record and fee document generation service."""
    return TestRecordFeeDocumentGenerationService(
        dataset_preview_service=TestRecordFeeDatasetPreviewService(
            project_store=ProjectRepository(session),
            draft_store=ProjectTestPlanDraftRepository(session),
        ),
        test_record_writer=TestRecordDocumentGateway(),
        fee_writer=FeeEvaluationWorkbookGateway(),
    )


def get_approval_package_service(
    session: Session = Depends(get_session),
) -> ApprovalPackageService:
    """Build the approval package preview and execute service."""
    project_repository = ProjectRepository(session)
    return ApprovalPackageService(
        project_repository=project_repository,
        lifecycle_guard=ProjectLifecycleService(project_repository),
    )


def get_project_ltr_cleanup_audit_service(
    session: Session = Depends(get_session),
) -> ProjectLtrCleanupAuditService:
    """Build the read-only Project/LTR cleanup audit service."""
    return ProjectLtrCleanupAuditService(
        project_store=ProjectRepository(session),
        ltr_store=LtrRecordRepository(session),
    )


def get_no_ltr_project_cleanup_service(
    session: Session = Depends(get_session),
) -> NoLtrProjectCleanupService:
    """Build the controlled no-LTR project cleanup execution service."""
    return NoLtrProjectCleanupService(
        project_store=ProjectRepository(session),
        ltr_store=LtrRecordRepository(session),
        audit_store=ProjectCleanupAuditRecordRepository(session),
    )


def get_internal_report_generation_service(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
):
    """Compose fresh authority reads independently of the request identity map."""
    from backend.application.internal_report_generation_service import InternalReportGenerationService
    workspace_service = get_report_workspace_service(session)

    def read_snapshot(project_id):
        # Repositories may return cached ORM objects. Independent short read
        # sessions also discard an earlier read transaction before revalidation.
        with Session(bind=session.get_bind()) as fresh:
            return _read_internal_report_generation_snapshot(fresh, settings, project_id)

    def persist(**values):
        from backend.infrastructure.storage.models import ProjectModel
        project = session.get(ProjectModel, values["project_id"], populate_existing=True)
        if project is None:
            raise ValueError("The project disappeared. Restore it and preview generation again.")
        # Publish both report metadata and the ordinary registry invalidation in
        # this rollback-capable commit. The outer registry guard sees the advance
        # and does not enqueue a second registry mutation after file publication.
        project.registry_revision += 1
        workspace_service.register_generated_report(**values)

    return InternalReportGenerationService(
        read_snapshot=read_snapshot, drafts=_draft_service(session, settings.data_dir / 'report_authoring_assets'),
        files=ReportPublicationGateway(),
        persist=persist,
        staging_root=settings.data_dir / "internal_report_staging",
    )


def get_report_draft_workspace(settings):
    from backend.infrastructure.files.report_draft_workspace import ReportDraftWorkspace
    return ReportDraftWorkspace(settings.data_dir / "report_working_drafts")


def get_customer_report_source_reader(session, settings=None):
    from backend.application.customer_report_source_resolver import CustomerReportSourceResolver
    from backend.infrastructure.files.downloaded_internal_report_source import DownloadedInternalReportDrafts
    return CustomerReportSourceResolver(
        current_reports=get_current_report_update_service(session),
        basic_information=ProjectBasicInformationRepository(session),
        workspaces=ProjectOfficialWorkspaceRepository(session),
        downloaded_drafts=DownloadedInternalReportDrafts(),
        working_drafts=get_report_draft_workspace(settings or get_settings()),
    )


@lru_cache(maxsize=1)
def get_customer_download_inputs():
    from backend.application.customer_download_inputs import CustomerDownloadInputs
    from backend.infrastructure.office.customer_content_review import (
        inspect_internal_report, inspect_internal_report_snapshot, prepare_document,
    )
    return CustomerDownloadInputs(inspect_internal_report, prepare_document, inspect_snapshot=inspect_internal_report_snapshot)


def get_customer_report_choices(settings: Settings = Depends(get_settings)):
    from backend.api.runtime_binding import RuntimeBinding
    from backend.infrastructure.files.customer_report_choices import CustomerReportChoices
    return CustomerReportChoices(settings.data_dir / "customer_report_choices" / RuntimeBinding(settings).instance_id)


def get_customer_report_projection_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> CustomerReportProjectionService:
    """Build current-Internal-Report customer projection and publication."""
    return CustomerReportProjectionService(
        current_reports=get_customer_report_source_reader(session, settings),
        files=ReportPublicationGateway(),
        writer=CustomerReportDocumentGateway(),
        generated_root=settings.data_dir / "customer_report_downloads",
    )


def _registered_report_number(session, project_id):
    from backend.application.project_identity import select_registered_ltr
    from backend.domain.enums import LtrStatus

    records = LtrRecordRepository(session).list_by_project(project_id)
    current = select_registered_ltr([r for r in records if r.status == LtrStatus.REGISTERED and r.is_current_owner])
    return current.ltr_number if current else ''


def get_report_authoring_service(session: Session = Depends(get_session), settings: Settings = Depends(get_settings)):
    from backend.application.report_authoring.service import ReportAuthoringService
    from backend.application.report_authoring.sections import WorkingReportSections
    from backend.application.report_tools_package import ReportToolsPackage
    from backend.infrastructure.files.mechanical_summary_folder import analyze_folder
    from backend.api.temperature_schemas import DownloadTemperatureRequest
    from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets, inspect_upload
    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
    from backend.infrastructure.storage.repositories.project import ProjectRepository
    from backend.infrastructure.office.report_authoring.word_copy import ReportCopyWriter
    from backend.infrastructure.office.report_authoring.results_document import ReportResultsDocument
    from backend.infrastructure.office.report_authoring.batch_document import ReportBatchDocument
    from backend.infrastructure.office.report_authoring.document_review import ReportDocumentInspector
    from backend.infrastructure.office.report_authoring.visual_preview import WordReportPreview
    from backend.application.report_authoring.inventory import ReportInventory
    from backend.infrastructure.files.report_evidence_inventory import ReportEvidenceInventory
    from backend.infrastructure.project_library.files import LibraryFiles
    from backend.infrastructure.storage.repositories.project_library import ProjectLibraryRepository
    from backend.infrastructure.office.report_authoring.temperature_chart import insert_temperature_chart
    from backend.infrastructure.office.report_authoring.photo_editor import ReportPhotoEditor
    from backend.infrastructure.office.report_authoring.customer_copy import CustomerReportCopy
    from backend.application.test_report_template_resource import (
        resolve_customer_report_template_path, resolve_test_report_template_path,
    )
    from backend.application.matrix_step_cell_projection import confirmed_cell_values
    from backend.modules.test_plan.matrix_step_sequence_validation import parse_step_tokens
    from backend.application.report_authoring.results import ReportResultReader
    from backend.application.matrix_result_intent import llcr_intents
    from backend.infrastructure.office.report_authoring.linked_region import LinkedReportRegion
    from backend.application.tools_temperature_service import ToolsTemperatureService
    from backend.infrastructure.files.report_delivery_workspace import ReportDeliveryWorkspace
    from backend.infrastructure.files.report_delivery_receipt import ReportDeliveryReceipts
    from backend.infrastructure.office.temperature_workbook_gateway import TemperatureWorkbookGateway

    def context(project_id, *, require_matching_ltr=False):
        project = ProjectRepository(session).get(project_id)
        if project is None:
            raise LookupError("Project not found.")
        basic = ProjectBasicInformationRepository(session).get_latest_confirmed(project_id)
        workspace = ProjectOfficialWorkspaceRepository(session).get_by_project(project_id)
        matrix = ConfirmedMatrixAuthorityRepository(session).get_active_by_project(project_id)
        dl_number = workspace.dl_number if workspace else str((basic.values if basic else {}).get("dl_number") or "")
        if not dl_number:
            dl_number = _registered_report_number(session, project_id)
        if require_matching_ltr:
            from backend.api.report_information_dependencies import check_report_identity
            check_report_identity(dl_number, workspace, _registered_report_number(session, project_id), basic)
        groups = {item.confirmed_group_id: item.group_label for item in matrix.groups} if matrix else {}
        rows = {item.confirmed_row_id: item.test_item for item in matrix.rows} if matrix else {}
        values = confirmed_cell_values(matrix) if matrix else {}
        return {"dl_number": dl_number, "matrix_id": matrix.version.confirmed_matrix_id if matrix else "",
            "llcr_intents": llcr_intents(matrix),
            "steps": [{"group_id": item.confirmed_group_id, "row_id": item.confirmed_row_id,
                "group_label": groups[item.confirmed_group_id], "test_item": rows[item.confirmed_row_id],
                "step_token": str(token.sequence) + (token.suffix_note or "")}
                for item in matrix.cells for token in parse_step_tokens(
                    values[item.confirmed_group_id, item.confirmed_row_id]
                )[0]] if matrix else []}

    delivery_files = ReportPublicationGateway()
    def delivery_metadata(project_id, *, read_only=False):
        from backend.application.project_lifecycle_write_guard import LifecycleWriteOperation
        with Session(bind=session.get_bind()) as fresh:
            if not read_only:
                get_project_lifecycle_write_guard(fresh).require_write_allowed(project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE)
            workspace = ProjectOfficialWorkspaceRepository(fresh).get_by_project(project_id)
            configured = _active_resource_path(ExternalResourceRepository(fresh), ExternalResourceType.PROJECT_OUTPUT_ROOT)
            if read_only:
                return {'workspace': workspace, 'configured_root': configured or settings.projects_dir}
            basic = ProjectBasicInformationRepository(fresh).get_latest_confirmed(project_id)
            matrix = ConfirmedMatrixAuthorityRepository(fresh).get_active_by_project(project_id)
            return {'workspace': workspace, 'configured_root': configured or settings.projects_dir,
                'context': {'basic': str(basic), 'matrix': matrix.version.confirmed_matrix_id if matrix else None}}

    def information(project_id, context):
        from backend.api.report_information_dependencies import read_information
        from backend.infrastructure.storage.local_identity_store import LocalProfileStore
        profile_path = settings.data_dir / 'local_profile.sqlite3'
        profile = LocalProfileStore(profile_path).profile() if profile_path.is_file() else None
        with Session(bind=session.get_bind()) as fresh:
            from backend.application.report_authoring.wording_workflow import attach_suggestion
            info = read_information(fresh, project_id, context,
                basic_reader=get_download_basic_information_reader(fresh),
                basic_information=get_project_basic_information_service(fresh),
                schedule_reader=get_project_schedule_output_reader(fresh),
                registered_number=_registered_report_number(fresh, project_id),
                header_defaults={key: value for key, value in (
                    ('approver_name', settings.report_approver_name),
                    ('approver_title', settings.report_approver_title),
                    ('prepared_title', profile.prepared_title if profile else None),
                ) if value})
            if any(row.source_form_id for row in info.report.sample_rows):
                from backend.application.report_authoring.project_basis import with_application
                info = with_application(info, ApplicationFormRepository(fresh).list_by_project(project_id))
            return attach_suggestion(info, settings.data_dir / 'report_authoring_assets')

    repository = ReportAuthoringRepository(session)

    def approved_template():
        with Session(bind=session.get_bind()) as reader:
            return resolve_test_report_template_path(ExternalResourceRepository(reader)).read_bytes()

    assets = ReportAuthoringAssets(settings.data_dir / "report_authoring_assets",
                                   report_content=repository.report_content, approved_template=approved_template)
    session.info.setdefault('report_content_assets', []).append(assets)
    service = ReportAuthoringService(repository=repository, read_information=information, assets=assets,
        inspect_upload=inspect_upload, project_context=context,
        drafts=get_report_draft_workspace(settings), writer=ReportCopyWriter(),
        sections=WorkingReportSections(sources=get_customer_report_source_reader(session, settings),
            datasets=get_current_report_update_service(session), writer=TestReportDocumentGateway(),
            dataset_store=ResultDatasetRepository(session),
            workspaces=ProjectOfficialWorkspaceRepository(session), drafts=get_report_draft_workspace(settings),
            equipment_reader=EquipmentIdDocumentReader(), equipment_copies=get_tools_equipment_report_service(session)),
        tools_packages=ReportToolsPackage(ToolsTemperatureService(TemperatureWorkbookGateway()), analyze_folder,
            temperature_request_validator=lambda value: DownloadTemperatureRequest.model_validate(value).model_dump()),
        result_writer=ReportResultsDocument(temperature_chart=insert_temperature_chart),
        batch_writer=ReportBatchDocument(temperature_chart=insert_temperature_chart),
        document_inspector=ReportDocumentInspector(),
        visual_renderer=WordReportPreview(),
        delivery_workspace=ReportDeliveryWorkspace(delivery_metadata, delivery_files,
            read_metadata=lambda project_id: delivery_metadata(project_id, read_only=True)),
        delivery_receipts=ReportDeliveryReceipts(settings.data_dir / 'report_delivery'), delivery_files=delivery_files,
        inventory=ReportInventory(ReportEvidenceInventory(LibraryFiles(settings), ProjectLibraryRepository(session))),
        photos=ReportPhotoEditor(),
        customer=CustomerReportCopy(converter=CustomerReportDocumentGateway(),
            template=lambda: resolve_customer_report_template_path(get_test_report_template_resource_store(session))),
        results=ReportResultReader(TemperatureWorkbookGateway(), ToolsTemperatureService(TemperatureWorkbookGateway()), LinkedReportRegion()))

    from backend.application.report_authoring.live import LiveReports
    from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles
    from backend.infrastructure.files.report_revision_archive_receipt import revision_archive_journal
    from backend.infrastructure.office.report_authoring.live_workspace import resolve, official_name
    from backend.infrastructure.office.report_authoring.live_changes import changed_evidence
    from backend.infrastructure.storage.report_purpose_repository import ReportPurposeRepository

    def protection(project_id):
        from backend.application.report_authoring.submission import report_protection
        from backend.application.project_lifecycle_write_guard import LifecycleWriteOperation
        with Session(bind=session.get_bind()) as fresh:
            guard = get_project_lifecycle_write_guard(fresh).check_write_allowed(
                project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE)
            if guard.readonly:
                return guard.message or 'This project is read-only.'
            return report_protection(PublicFolderWorkflowRepository(fresh).get_state(project_id))

    def purpose(project_id):
        draft = ReportPurposeRepository(session).get(project_id)
        return draft.text if draft else ''

    service.live = LiveReports(service, locate=lambda pid: resolve(service.delivery.workspace, pid),
        files=LiveReportFiles(), protection=protection, filename=official_name,
        compare=changed_evidence, purpose=purpose, revision_archive=revision_archive_journal(settings.data_dir))
    assets.customer_output = service.delivery.external_customer_output

    def write_worksheet(data, rows):
        from backend.infrastructure.office.report_authoring.worksheet_writer import write_worksheet
        return write_worksheet(data, rows)

    def expand_worksheet_details(data, expansions, *, numbers=None):
        from backend.infrastructure.office.report_authoring.worksheet_writer import expand_details
        return expand_details(data, expansions, numbers=numbers)

    def report_chapters(data):
        from backend.infrastructure.office.report_authoring.chapters import WordChapters
        return WordChapters().report_outline(None, data)[0]

    service.read_worksheet = get_worksheet_reader().with_context
    service.write_worksheet = write_worksheet
    service.expand_worksheet_details = expand_worksheet_details
    service.report_chapters = report_chapters
    service.measurement_store = get_measurement_store(session)
    from backend.application.report_authoring.project_information import WorkingReportPreparation
    from backend.infrastructure.office.report_authoring.project_word import prepare_word

    service.preparation = WorkingReportPreparation(service, prepare_word)
    service.worksheet = lambda: get_worksheet_drafts(
        session, get_worksheet_matrices(session), service, get_worksheet_reader(), settings)
    return service


def get_worksheet_matrices(session: Session = Depends(get_session)):
    return ConfirmedMatrixAuthorityRepository(session)


class WorksheetReader:
    def __call__(self, data):
        from backend.infrastructure.office.report_authoring.results_worksheet import read_result_tables
        return read_result_tables(data)

    def with_context(self, data):
        from backend.infrastructure.office.report_authoring.worksheet_writer import read_worksheet
        return read_worksheet(data)


def get_worksheet_reader():
    return WorksheetReader()


def get_measurement_store(session: Session = Depends(get_session)):
    from backend.infrastructure.storage.repositories.measurement_import import MeasurementStore
    return MeasurementStore(session)


def get_worksheet_drafts(session: Session = Depends(get_session), matrices=Depends(get_worksheet_matrices),
                         authoring=Depends(get_report_authoring_service), reader=Depends(get_worksheet_reader),
                         settings: Settings = Depends(get_settings)):
    from backend.application.report_authoring.worksheet_drafts import WorksheetDrafts
    from backend.infrastructure.office.report_authoring.measurement_workbook import measurement_tables
    from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository

    def read_profile():
        # Construct the independent settings store only when actually signing.
        from sqlite3 import Error
        from backend.api.routes_local_identity import get_profile_service
        try:
            return get_profile_service(settings).profile()
        except (Error, OSError, RuntimeError) as exc:
            raise OSError('Cannot read the local Project Leader.') from exc

    def read_points(project_id):
        return _confirmed_contact_point_profile_consumer_adapter(session).get_effective(project_id)

    return WorksheetDrafts(WorksheetRepository(session), matrices, authoring, reader, read_profile, read_points,
                           measurement_tables=measurement_tables)


def get_group_completion_service(session: Session = Depends(get_session),
                                 worksheet=Depends(get_worksheet_drafts), measurements=Depends(get_measurement_store)):
    return _group_completion(session, (worksheet, measurements))


def get_report_section_update_service(session: Session = Depends(get_session), settings: Settings = Depends(get_settings)):
    from backend.application.report_section_update_service import ReportSectionUpdateService
    from backend.infrastructure.files.downloaded_internal_report_source import inspect_internal_report
    return ReportSectionUpdateService(
        current_reports=get_current_report_update_service(session),
        sources=get_customer_report_source_reader(session, settings),
        drafts=get_report_draft_workspace(settings), writer=TestReportDocumentGateway(),
        official_equipment=get_equipment_report_update_service(session),
        equipment_copies=get_tools_equipment_report_service(session),
        workspaces=ProjectOfficialWorkspaceRepository(session), equipment_reader=EquipmentIdDocumentReader(),
        inspect_source=inspect_internal_report,
    )


@lru_cache(maxsize=1)
def get_project_customer_report_job_service():
    from concurrent.futures import ThreadPoolExecutor
    import logging
    import threading
    from backend.application.project_customer_report_job_service import ProjectCustomerReportJobService
    from backend.api.project_customer_report_runner import ProjectCustomerReportRunner
    settings = get_settings()
    pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="project-customer-report")
    stopped = threading.Event()
    def shutdown():
        stopped.set()
        pool.shutdown(wait=True, cancel_futures=True)
        sweeper.join(timeout=5)
    service = ProjectCustomerReportJobService(
        root=settings.data_dir / "project_customer_report_jobs",
        generate=ProjectCustomerReportRunner(session_factory=get_session_factory(), settings=settings),
        dispatch=pool.submit,
        shutdown=shutdown,
    )
    def expire_results():
        while not stopped.wait(60):
            try:
                service.prune()
            except OSError:
                logging.getLogger(__name__).exception("Could not clean expired customer-report job files")
    sweeper = threading.Thread(target=expire_results, name="customer-report-retention", daemon=True)
    sweeper.start()
    return service


def get_contact_measurement_plan_projection_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    """Compose the task-scoped read boundary without exposing the feature flag to routes."""
    from backend.application.contact_measurement_plan_projection_service import (
        ContactMeasurementPlanProjectionService,
    )
    from backend.infrastructure.storage.repositories.contact_measurement_plan_authority import (
        ContactMeasurementPlanAuthorityRepository,
    )
    return ContactMeasurementPlanProjectionService(
        ContactMeasurementPlanAuthorityRepository(session),
        settings.contact_measurement_plan_authority_enabled,
        ConfirmedMatrixAuthorityRepository(session),
    )


def get_contact_point_profile_read_service(
    session: Session = Depends(get_session),
):
    """Compose the project-only Point Profile read boundary."""
    from backend.application.contact_point_profile_legacy_suggestion import ContactPointProfileLegacySuggestionService
    from backend.application.contact_point_profile_read_service import ContactPointProfileReadService
    from backend.infrastructure.storage.repositories.contact_measurement_plan_authority import ContactMeasurementPlanAuthorityRepository
    from backend.infrastructure.storage.repositories.contact_point_profile_authority import ContactPointProfileAuthorityRepository
    return ContactPointProfileReadService(
        ContactPointProfileAuthorityRepository(session),
        ContactPointProfileLegacySuggestionService(ContactMeasurementPlanAuthorityRepository(session)),
    )


def get_contact_point_profile_lifecycle_service(
    session: Session = Depends(get_session),
):
    """Compose the narrowly scoped Point Profile lifecycle commands."""
    from datetime import datetime, timezone
    from backend.application.contact_point_profile_lifecycle_service import ContactPointProfileLifecycleService
    from backend.infrastructure.storage.repositories.contact_point_profile_authority import ContactPointProfileAuthorityRepository
    return ContactPointProfileLifecycleService(
        ContactPointProfileAuthorityRepository(session),
        clock=lambda: datetime.now(timezone.utc).isoformat(),
    )


def get_contact_measurement_plan_workspace_read_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    """Compose the narrow TASK_361C read-only operator workspace boundary."""
    from backend.application.contact_measurement_plan_workspace_read_service import (
        ContactMeasurementPlanWorkspaceReadService,
    )
    from backend.infrastructure.storage.repositories.contact_measurement_plan_authority import (
        ContactMeasurementPlanAuthorityRepository,
    )

    return ContactMeasurementPlanWorkspaceReadService(
        repository=ContactMeasurementPlanAuthorityRepository(session),
        confirmed_store=ConfirmedMatrixAuthorityRepository(session),
        enabled=settings.contact_measurement_plan_authority_enabled,
    )


def get_draft_measurement_plan_workbook_artifact_store(
    settings: Settings = Depends(get_settings),
):
    """Compose the isolated TASK_361D derived-artifact root."""
    from backend.infrastructure.files.draft_measurement_plan_workbook_artifact_store import (
        DraftMeasurementPlanWorkbookArtifactStore,
    )
    return DraftMeasurementPlanWorkbookArtifactStore(
        settings.data_dir / "generated_contact_measurement_draft_workbooks"
    )


def get_draft_measurement_plan_workbook_preview_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    """Build the editable-revision-only draft preview service."""
    from backend.application.contact_measurement_plan_workspace_read_service import (
        ContactMeasurementPlanWorkspaceReadService,
    )
    from backend.application.draft_measurement_plan_workbook_preview_service import (
        DraftMeasurementPlanWorkbookPreviewService,
    )
    from backend.infrastructure.storage.repositories.contact_measurement_plan_authority import (
        ContactMeasurementPlanAuthorityRepository,
    )
    workspace = ContactMeasurementPlanWorkspaceReadService(
        repository=ContactMeasurementPlanAuthorityRepository(session),
        confirmed_store=ConfirmedMatrixAuthorityRepository(session),
        enabled=settings.contact_measurement_plan_authority_enabled,
    )
    return DraftMeasurementPlanWorkbookPreviewService(workspace.get_workspace)


def get_draft_measurement_plan_workbook_generation_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    """Compose fingerprint-protected generation without touching confirmed output."""
    from backend.application.draft_measurement_plan_workbook_generation_service import (
        DraftMeasurementPlanWorkbookGenerationService,
    )
    from backend.infrastructure.files.draft_measurement_plan_workbook_artifact_store import (
        DraftMeasurementPlanWorkbookArtifactStore,
    )
    from backend.infrastructure.office.draft_measurement_plan_workbook_gateway import (
        DraftMeasurementPlanWorkbookGateway,
    )
    return DraftMeasurementPlanWorkbookGenerationService(
        preview_service=get_draft_measurement_plan_workbook_preview_service(session, settings),
        workbook_gateway=DraftMeasurementPlanWorkbookGateway(),
        artifact_store=DraftMeasurementPlanWorkbookArtifactStore(
            settings.data_dir / "generated_contact_measurement_draft_workbooks"
        ),
    )


def get_contact_measurement_plan_lifecycle_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    from datetime import datetime, timezone
    from backend.application.contact_measurement_plan_bootstrap_service import ContactMeasurementPlanBootstrapService
    from backend.application.contact_measurement_plan_lifecycle_service import ContactMeasurementPlanLifecycleService
    from backend.infrastructure.storage.repositories import ConfirmedMatrixAuthorityRepository
    from backend.infrastructure.storage.repositories.contact_measurement_plan_authority import ContactMeasurementPlanAuthorityRepository
    repository = ContactMeasurementPlanAuthorityRepository(session)
    clock = lambda: datetime.now(timezone.utc).isoformat()
    return ContactMeasurementPlanLifecycleService(
        repository,
        ConfirmedMatrixAuthorityRepository(session),
        ContactMeasurementPlanBootstrapService(repository, clock),
        clock,
        enabled=settings.contact_measurement_plan_authority_enabled,
    )


def get_llcr_cr_record_workbook_artifact_store(
    settings: Settings = Depends(get_settings),
) -> LlcrCrSpecializedRecordArtifactStore:
    """Build contained local storage for specialized LLCR/CR workbook artifacts."""
    return LlcrCrSpecializedRecordArtifactStore(
        settings.data_dir / "generated_llcr_cr_record_files"
    )


def _llcr_record_results_reader(session: Session, settings: Settings):
    from backend.application.report_authoring.llcr_record_results import read_llcr_record_results

    return _contact_record_results_reader(session, settings, read_llcr_record_results)


def _cr_record_results_reader(session: Session, settings: Settings):
    from backend.application.report_authoring.llcr_record_results import read_cr_record_results

    return _contact_record_results_reader(session, settings, read_cr_record_results)


def _contact_record_results_reader(session: Session, settings: Settings, read_results):
    authoring = None

    def read(project_id: str, matrix_id: str):
        nonlocal authoring
        if authoring is None:
            authoring = get_report_authoring_service(session, settings)
        return read_results(authoring.worksheet(), authoring.measurement_store, project_id, matrix_id)

    return read


def get_llcr_cr_record_workbook_preview_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> LlcrCrRecordWorkbookPreviewService:
    """Build a data-entry workbook preview from the confirmed Matrix."""
    return _llcr_cr_record_workbook_preview_service(session)


def _llcr_cr_record_workbook_preview_service(session: Session):
    return LlcrCrRecordWorkbookPreviewService(
        confirmed_store=ConfirmedMatrixAuthorityRepository(session),
        consumer_adapter=_confirmed_contact_point_profile_consumer_adapter(session),
        basic_information_reader=get_download_basic_information_reader(session),
        ltr_store=LtrRecordRepository(session),
    )


def get_llcr_cr_record_workbook_generation_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> LlcrCrRecordWorkbookGenerationService:
    """Build preview-fingerprint-protected specialized workbook generation."""
    return LlcrCrRecordWorkbookGenerationService(
        preview_service=get_llcr_cr_record_workbook_preview_service(session, settings),
        workbook_gateway=LlcrCrSpecializedRecordWorkbookGateway(),
        artifact_store=LlcrCrSpecializedRecordArtifactStore(
            settings.data_dir / "generated_llcr_cr_record_files"
        ),
    )


def get_matrix_editor_test_status_workbook_generation_service(
    session: Session = Depends(get_session),
) -> MatrixEditorTestStatusWorkbookGenerationService:
    """Build the current Matrix Editor Test Status preview generator."""
    return MatrixEditorTestStatusWorkbookGenerationService(
        project_store=ProjectRepository(session),
        writer=TestStatusWorkbookGateway(),
    )


def get_matrix_editor_llcr_cr_record_generation_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MatrixEditorLlcrCrRecordGenerationService:
    """Build current Matrix Editor draft workbook generation."""
    return MatrixEditorLlcrCrRecordGenerationService(
        point_profile_adapter=_confirmed_contact_point_profile_consumer_adapter(session),
        workbook_gateway=LlcrCrSpecializedRecordWorkbookGateway(),
        artifact_store=LlcrCrSpecializedRecordArtifactStore(
            settings.data_dir / "generated_llcr_cr_record_drafts"
        ),
        ltr_store=LtrRecordRepository(session),
        basic_information_reader=get_download_basic_information_reader(session),
    )


def get_matrix_editor_llcr_cr_record_publication_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MatrixEditorLlcrCrRecordPublicationService:
    """Use a separate recoverable journal for direct LLCR/CR formal publication."""
    from backend.infrastructure.files.generation_journal import GenerationJournal
    from backend.application.project_lifecycle_write_guard import LifecycleWriteOperation

    guard = get_project_lifecycle_write_guard(session)
    return MatrixEditorLlcrCrRecordPublicationService(
        confirmed_store=ConfirmedMatrixAuthorityRepository(session),
        preview_service=get_llcr_cr_record_workbook_preview_service(session, settings),
        workspace_store=ProjectOfficialWorkspaceRepository(session),
        workspace_verifier=_verify_matrix_editor_record_workspace,
        journal=GenerationJournal(settings.data_dir / "llcr_cr_record_publication"),
        folder_generation_journal=GenerationJournal(settings.data_dir / "project_folder_generation"),
        workbook_gateway=LlcrCrSpecializedRecordWorkbookGateway(),
        output_service=get_project_output_record_service(session),
        staging_root=settings.data_dir / "stage" / "llcr_cr_record_publication",
        commit=session.commit,
        write_guard=lambda project_id: (
            _require_project_files_clear(settings, project_id),
            guard.require_write_allowed(project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE),
        ),
    )


def _verify_matrix_editor_record_workspace(workspace) -> bool:
    from backend.infrastructure.official_workspace_manifest import OfficialWorkspaceManifestGateway, stable_folder_identity
    try:
        local, official, manifest_path = (Path(workspace.local_workspace_path), Path(workspace.official_folder_path), Path(workspace.manifest_path))
        paths = (local, official, manifest_path, official / "Test results")
        if (not local.is_dir() or not official.is_dir() or not manifest_path.is_file()
                or not (official / "Test results").is_dir()
                or OfficialWorkspaceManifestGateway.first_redirected_path(
                    *(parent for path in paths for parent in (path, *path.parents))) is not None):
            return False
        manifest = OfficialWorkspaceManifestGateway().read(manifest_path)
        return bool(isinstance(manifest, dict)
                    and manifest.get("project_id") == workspace.project_id
                    and manifest.get("dl_number") == workspace.dl_number
                    and manifest.get("local_workspace_path") == str(local)
                    and manifest.get("official_project_folder_path") == str(official)
                    and (manifest.get("official_folder_identity") is None
                         or manifest["official_folder_identity"] == stable_folder_identity(official)))
    except (OSError, ValueError, TypeError):
        return False


def get_matrix_editor_ir_dwv_record_generation_service(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
):
    from backend.application.matrix_editor_ir_dwv_record_generation_service import MatrixEditorIrDwvRecordGenerationService
    from backend.infrastructure.office.ir_dwv_record_workbook_gateway import IrDwvRecordWorkbookGateway
    from backend.infrastructure.files.ir_dwv_record_artifact_store import IrDwvRecordArtifactStore
    folder = ExternalResourceRepository(session).get_by_type(ExternalResourceType.PROJECT_FOLDER_TEMPLATE)
    return MatrixEditorIrDwvRecordGenerationService(
        confirmed_store=ConfirmedMatrixAuthorityRepository(session),
        basic_information_store=get_download_basic_information_reader(session), ltr_store=LtrRecordRepository(session),
        workbook_gateway=IrDwvRecordWorkbookGateway(
            template_folder=folder.path if folder else None,
            template_folder_active=folder.active if folder else False,
        ),
        artifact_store=IrDwvRecordArtifactStore(settings.data_dir / "generated_ir_dwv_record_drafts"),
    )


def get_matrix_editor_ir_dwv_record_publication_service(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
):
    from backend.infrastructure.files.generation_journal import GenerationJournal
    from backend.application.project_lifecycle_write_guard import LifecycleWriteOperation
    generation = get_matrix_editor_ir_dwv_record_generation_service(session, settings)
    guard = get_project_lifecycle_write_guard(session)
    return MatrixEditorLlcrCrRecordPublicationService(
        confirmed_store=ConfirmedMatrixAuthorityRepository(session), preview_service=generation,
        workspace_store=ProjectOfficialWorkspaceRepository(session), workspace_verifier=_verify_matrix_editor_record_workspace,
        journal=GenerationJournal(settings.data_dir / "ir_dwv_record_publication"),
        folder_generation_journal=GenerationJournal(settings.data_dir / "project_folder_generation"),
        workbook_gateway=generation, draft_projection_builder=generation.build_draft_projection,
        output_service=get_project_output_record_service(session),
        staging_root=settings.data_dir / "stage" / "ir_dwv_record_publication", commit=session.commit,
        write_guard=lambda project_id: (
            _require_project_files_clear(settings, project_id),
            guard.require_write_allowed(project_id, LifecycleWriteOperation.REQUIRED_FORMS_GENERATE),
        ),
    )


def _confirmed_contact_measurement_consumer_adapter(
    session: Session,
    settings: Settings,
):
    """Compose the formal-consumer authority boundary without route exposure."""
    from backend.application.contact_measurement_plan_confirmed_consumer_adapter import (
        ContactMeasurementPlanConfirmedConsumerAdapter,
    )

    return ContactMeasurementPlanConfirmedConsumerAdapter(
        projection_service=get_contact_measurement_plan_projection_service(session, settings),
        confirmed_store=ConfirmedMatrixAuthorityRepository(session),
    )


def _confirmed_contact_point_profile_consumer_adapter(session: Session):
    """Compose the confirmed Point Profile read boundary without route exposure."""
    from backend.application.contact_point_profile_confirmed_consumer_adapter import (
        ContactPointProfileConfirmedConsumerAdapter,
    )
    from backend.infrastructure.storage.repositories.contact_point_profile_authority import (
        ContactPointProfileAuthorityRepository,
    )

    return ContactPointProfileConfirmedConsumerAdapter(
        repository=ContactPointProfileAuthorityRepository(session),
    )


def get_official_project_workspace_service(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
) -> OfficialProjectWorkspaceService:
    """Build the official project workspace service for API routes."""
    settings = settings if isinstance(settings, Settings) else get_settings()
    return _build_official_workspace_service(session, settings, _description_aware_workspace_repository(session, settings))


def _build_official_workspace_service(session, settings, workspaces):
    external_resources = ExternalResourceRepository(session)
    return OfficialProjectWorkspaceService(
        project_repository=ProjectRepository(session),
        workspace_repository=workspaces,
        ltr_repository=LtrRecordRepository(session),
        application_form_repository=ApplicationFormRepository(session),
        basic_information_reader=ProjectBasicInformationSnapshotReader(
            ProjectBasicInformationRepository(session)
        ),
        settings=_official_workspace_settings_from_registry(
            external_resources,
        ),
        default_root=lambda: get_default_storage_locations(session, settings).ensure(ExternalResourceType.PROJECT_OUTPUT_ROOT),
    )


def _description_aware_workspace_repository(session, settings):
    from backend.infrastructure.files.generation_journal import GenerationJournal
    from backend.api.project_folder_write_guard import require_report_delivery_clear

    def check_other_writes(project_id):
        basic = GenerationJournal(settings.data_dir / "basic_project_workspace").read(project_id)
        if basic and basic["status"] != "completed":
            raise ValueError("Basic project folder creation is unfinished. Resume it before resolving a renamed folder.")
        _require_project_files_clear(settings, project_id)
        require_report_delivery_clear(settings, project_id)

    def resolve(record):
        try:
            return get_official_folder_relocation_service(session, settings).recover_description_rename(
                record, writer_journal=GenerationJournal(settings.data_dir / "project_folder_generation"),
                check_other_writes=check_other_writes,
            )
        except (ValueError, OSError) as exc:
            from backend.application.official_project_workspace_service import OfficialWorkspaceCreateError
            raise OfficialWorkspaceCreateError(f"Renamed project folder needs review: {exc}") from exc

    return ProjectOfficialWorkspaceRepository(session, resolve_description_rename=resolve)


def get_default_storage_locations(session, settings):
    from backend.application.default_storage_locations import DefaultStorageLocations
    from backend.infrastructure.files.default_storage_directory import DefaultStorageDirectory
    return DefaultStorageLocations(settings, ExternalResourceRepository(session), DefaultStorageDirectory())


def get_basic_project_workspace_service(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
):
    from backend.application.basic_project_workspace_service import BasicProjectWorkspaceService
    from backend.api.project_folder_write_guard import require_report_delivery_clear
    from backend.infrastructure.files.project_file_generation_journal import ProjectFileGenerationJournal

    materials = get_project_request_material_collection_service(session)
    generation = ProjectFileGenerationJournal(settings.data_dir / "project_file_generation")

    def application_receipts(project_id):
        current = generation.read(project_id)
        if current is not None:
            yield current
        history = generation.project_path(project_id) / "history"
        for path in islice(history.glob("*.json"), 64):
            archived = generation.read_archived(project_id, path.stem)
            if archived is not None:
                yield archived

    return BasicProjectWorkspaceService(
        projects=ProjectRepository(session), workspaces=_description_aware_workspace_repository(session, settings),
        ltrs=LtrRecordRepository(session),
        settings=_official_workspace_settings_from_registry(ExternalResourceRepository(session)),
        default_root=lambda: get_default_storage_locations(session, settings).ensure(ExternalResourceType.PROJECT_OUTPUT_ROOT),
        data_dir=settings.data_dir, collect_materials=materials.collect_available,
        material_issue_view=partial(materials.visible_basic_issues,
                                    list_forms=ApplicationFormRepository(session).list_by_project,
                                    list_outputs=ProjectOutputRecordRepository(session).list_by_project,
                                    file_receipts=application_receipts),
        commit=session.commit,
        check_other_writes=lambda project_id: (
            _require_project_files_clear(settings, project_id),
            require_report_delivery_clear(settings, project_id),
        ),
    )


def get_project_workspace_resolution_service(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings),
):
    from backend.application.project_workspace_resolution import ProjectWorkspaceResolutionService

    resources = ExternalResourceRepository(session)

    def default_root():
        kind = ExternalResourceType.PROJECT_OUTPUT_ROOT
        configured = resources.get_by_type(kind)
        if configured is not None and not configured.active:
            raise ValueError("The project default save location is disabled. Choose another parent folder.")
        return get_default_storage_locations(session, settings).effective(kind)

    return ProjectWorkspaceResolutionService(
        basic=get_basic_project_workspace_service(session, settings),
        workspaces=ProjectOfficialWorkspaceRepository(session),
        default_root=default_root,
    )


def _official_workspace_settings_from_registry(
    resources: ExternalResourceRepository,
) -> OfficialWorkspaceSettings:
    """Return official workspace settings from ordinary Settings locations only."""
    local_workspace_root = _active_resource_path(
        resources,
        ExternalResourceType.PROJECT_OUTPUT_ROOT,
    )
    template_path = _active_resource_path(
        resources,
        ExternalResourceType.PROJECT_FOLDER_TEMPLATE,
    )
    public_drive_root = _active_resource_path(
        resources,
        ExternalResourceType.OFFICIAL_PUBLIC_DRIVE_ROOT,
    )
    return OfficialWorkspaceSettings(
        local_workspace_root=local_workspace_root,
        template_path=template_path,
        public_drive_root=public_drive_root,
    )


def _active_resource_path(
    resources: ExternalResourceRepository,
    resource_type: ExternalResourceType,
):
    """Return an active Settings-page resource path when configured."""
    resource = resources.get_by_type(resource_type)
    if resource is None or not resource.active:
        return None
    return resource.path


def get_customer_feedback_form_generation_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> CustomerFeedbackFormGenerationService:
    """Build the Customer Feedback Form generation service for API routes."""
    return CustomerFeedbackFormGenerationService(
        project_store=ProjectRepository(session),
        external_resource_store=ExternalResourceRepository(session),
        workbook_gateway=CustomerFeedbackWorkbookGateway(),
        generated_root=settings.data_dir / "generated_customer_feedback",
        project_schedule_reader=get_project_schedule_output_reader(session),
    )


def get_project_package_preview_service(
    session: Session = Depends(get_session),
) -> ProjectPackagePreviewService:
    """Build the read-only project package preview service."""
    return ProjectPackagePreviewService(
        project_store=ProjectRepository(session),
        folder_store=ProjectFolderRecordRepository(session),
        confirmed_matrix_store=ConfirmedMatrixAuthorityRepository(session),
        matrix_draft_store=ProjectMatrixDraftRepository(session),
        confirmed_fee_reader=get_confirmed_fee_version_service(session),
        section2_previewer=get_project_section2_sync_service(session),
        external_resource_store=ExternalResourceRepository(session),
        official_workspace_store=ProjectOfficialWorkspaceRepository(session),
    )


def project_has_confirmed_request_without_word(session: Session, project_id: str) -> bool:
    """Use confirmed intake to distinguish manual data from a lost file."""
    from backend.domain import IntakeCaseStatus, IntakePackageSourceType

    case = IntakeCaseRepository(session).get_by_confirmed_project(project_id)
    if case is None or case.status is not IntakeCaseStatus.CONFIRMED:
        return False
    package = IntakePackageRepository(session).get(case.package_id)
    if package is None:
        return False
    if not case.selected_form_asset_id:
        return package.source_type in {IntakePackageSourceType.MANUAL, IntakePackageSourceType.OUTLOOK_MSG}
    if package.source_type is not IntakePackageSourceType.MANUAL:
        return False
    asset = IntakeAssetRepository(session).get(case.selected_form_asset_id)
    return bool(
        asset and asset.package_id == package.package_id
        and asset.stored_path == package.source_stored_path
        and asset.original_name == "manual_intake.json"
        and asset.extension == ".json"
    )


def get_project_request_material_collection_service(
    session: Session = Depends(get_session),
) -> ProjectRequestMaterialCollectionService:
    """Build the request-material collection service for Project Folder routes."""
    return ProjectRequestMaterialCollectionService(
        project_repository=ProjectRepository(session),
        workspace_repository=ProjectOfficialWorkspaceRepository(session),
        file_asset_repository=FileAssetRepository(session),
        collection_repository=ProjectRequestMaterialCollectionRepository(session),
        copy_gateway=RequestMaterialCopyGateway(),
        confirmed_request_without_word=lambda project_id: project_has_confirmed_request_without_word(session, project_id),
    )


def get_project_application_form_write_back_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ProjectApplicationFormWriteBackService:
    """Build the Project Folder Application Form write-back service."""
    from backend.application.basic_project_workspace_service import BasicProjectWorkspaceService
    from backend.application.intake_template_revision import discover_application_form_template
    from backend.application.project_identity import resolve_project_identity

    def verify_workspace(workspace):
        BasicProjectWorkspaceService._verify_record(workspace)
        identity = resolve_project_identity(ProjectRepository(session).get(workspace.project_id),
                                            LtrRecordRepository(session).list_by_project(workspace.project_id))
        if identity.ltr_number != workspace.dl_number:
            raise ValueError("The registered LTR does not match the Application Form project folder.")

    output_service = get_project_output_record_service(session)

    def template_path():
        resource = ExternalResourceRepository(session).get_by_type(ExternalResourceType.PROJECT_FOLDER_TEMPLATE)
        if resource is None or not resource.active:
            raise ValueError("Set Template folder in Settings and place the approved E-3718 DOCX there.")
        return discover_application_form_template(Path(resource.path))

    return ProjectApplicationFormWriteBackService(
        verify_workspace=verify_workspace,
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=ProjectRepository(session),
        workspace_store=ProjectOfficialWorkspaceRepository(session),
        application_form_store=ApplicationFormRepository(session),
        file_asset_store=FileAssetRepository(session),
        request_material_collection_store=ProjectRequestMaterialCollectionRepository(
            session
        ),
        basic_information_reader=ProjectBasicInformationSnapshotReader(
            ProjectBasicInformationRepository(session),
            changed_sources=lambda project_id: get_project_basic_information_service(session).get(project_id).changed_source_fields,
        ),
        project_schedule_reader=get_project_schedule_output_reader(session),
        output_record_service=output_service,
        template_path=template_path,
        manual_intake_reader=lambda project_id: project_has_confirmed_request_without_word(session, project_id),
        samples_reader=SampleInfoRepository(session).list_by_project,
        commit_output=session.commit,
    )


def get_official_project_folder_check_service(
    session: Session = Depends(get_session),
) -> OfficialProjectFolderCheckService:
    """Build the Official project folder check/repair service."""
    return OfficialProjectFolderCheckService(
        project_repository=ProjectRepository(session),
        workspace_repository=ProjectOfficialWorkspaceRepository(session),
        repair_gateway=OfficialProjectFolderRepairGateway(),
        request_material_service=get_project_request_material_collection_service(session),
        output_status_service=get_project_output_record_service(session),
    )


def get_public_drive_upload_service(
    session: Session = Depends(get_session),
) -> PublicDriveUploadService:
    """Build the public-drive Project Folder upload service."""
    resources = ExternalResourceRepository(session)
    return PublicDriveUploadService(
        project_repository=ProjectRepository(session),
        workspace_repository=ProjectOfficialWorkspaceRepository(session),
        public_drive_root=_active_resource_path(
            resources,
            ExternalResourceType.OFFICIAL_PUBLIC_DRIVE_ROOT,
        ),
        folder_check_service=get_official_project_folder_check_service(session),
        upload_repository=PublicDriveUploadRepository(session),
        gateway=PublicDriveUploadGateway(),
    )


def get_public_folder_workflow_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> PublicFolderWorkflowService:
    """Build the workflow with its normal description-rename recovery."""
    workspaces = _description_aware_workspace_repository(session, settings)
    return _build_public_folder_workflow_service(session, settings, workspaces)


def get_public_folder_context_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    browse_only: bool = False,
) -> PublicFolderWorkflowService:
    """Browse saved locations without triggering description-based relocation."""
    if browse_only:
        return _build_public_folder_workflow_service(session, settings, ProjectOfficialWorkspaceRepository(session))
    return get_public_folder_workflow_service(session, settings)


def get_public_folder_conflict_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> PublicFolderWorkflowService:
    """Resolve selected files without relocating or repairing a registered workspace."""
    return get_public_folder_context_service(session, settings, browse_only=True)


def _build_public_folder_workflow_service(session, settings, workspaces) -> PublicFolderWorkflowService:
    resources = ExternalResourceRepository(session)
    project_repository = ProjectRepository(session)
    ltr_repository = LtrRecordRepository(session)
    def validate_workspace(workspace):
        from backend.application.basic_project_workspace_service import BasicProjectWorkspaceService
        from backend.application.project_identity import resolve_project_identity
        BasicProjectWorkspaceService._verify_record(workspace)
        identity = resolve_project_identity(project_repository.get(workspace.project_id), ltr_repository.list_by_project(workspace.project_id))
        if identity.ltr_number != workspace.dl_number:
            raise ValueError("Local project folder registration changed; review its association.")
    def report_submission(project_id, public_folder):
        from backend.application.report_authoring.submission import reviewed_pair
        from backend.application.report_authoring.first_report import untouched
        from backend.application.report_authoring.internal_state import untouched_template
        from backend.domain.report_authoring import ReportAuthoringConflict
        from backend.infrastructure.office.report_authoring.live_workspace import has_project_report
        from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
        with Session(bind=session.get_bind()) as fresh:
            state = ReportAuthoringRepository(fresh).get(project_id)
            initial = untouched_template(state)
            if initial or not (state.live or {}).get('relative_path'):
                workspace = ProjectOfficialWorkspaceRepository(fresh).get_by_project(project_id)
                if ((state.outputs and not (initial or untouched(state))) or state.customer_outputs or state.delivery or
                        (workspace and any(has_project_report(folder, workspace.dl_number)
                                           for folder in (workspace.official_folder_path, public_folder)))):
                    raise ReportAuthoringConflict('Connect and review the project reports in Report Workbench before submitting.')
                return None
            return reviewed_pair(get_report_authoring_service(fresh, settings), project_id)

    return PublicFolderWorkflowService(
        report_submission=report_submission,
        project_repository=project_repository,
        workspace_repository=workspaces,
        year_resolver=PublicFolderYearResolver(
            project_repository=project_repository,
            ltr_repository=ltr_repository,
            workbook_lookup=_readonly_ltr_sheet_lookup(settings),
        ),
        workflow_repository=PublicFolderWorkflowRepository(session),
        folder_check_service=get_official_project_folder_check_service(session),
        public_root=_active_resource_path(
            resources,
            ExternalResourceType.OFFICIAL_PUBLIC_DRIVE_ROOT,
        ),
        gateway=PublicFolderWorkflowGateway(),
        commit=session.commit,
        workspace_validator=validate_workspace,
    )


def get_project_folder_open_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ProjectFolderOpenService:
    """Opening a folder must never repair or relink its saved registration."""
    return ProjectFolderOpenService(
        workflow_service=get_public_folder_context_service(session, settings, browse_only=True),
        gateway=LocalFolderOpenGateway(),
    )


def get_project_file_encryption_service(
    session: Session = Depends(get_session),
) -> ProjectFileEncryptionService:
    """Build trusted-path project-file encryption service."""
    from backend.infrastructure.official_workspace_manifest import OfficialWorkspaceManifestGateway

    protector = OfficeFilePasswordGateway()
    return ProjectFileEncryptionService(
        workspace_repository=ProjectOfficialWorkspaceRepository(session),
        gateway=LocalProjectFileEncryptionGateway(protector),
        is_encrypted=protector.is_encrypted,
        verify_registration=OfficialWorkspaceManifestGateway().verify_report_workspace,
    )


class _ReadonlyLtrSheetLookup:
    """Adapter for exact DL-to-sheet lookup through read-only workbook sessions."""

    def __init__(self, gateway: ExcelComLTRWorkbookGateway) -> None:
        self._gateway = gateway

    def find_sheet_name(self, ltr_number: str) -> str | None:
        """Return the sheet name containing an exact DL number."""
        with self._gateway.open_read_session() as session:
            row = session.find_ltr_number(ltr_number)
        return row.sheet_name if row else None


def _readonly_ltr_sheet_lookup(settings: Settings):
    """Return optional read-only LTR workbook lookup when configured."""
    if settings.ltr_workbook.path is None:
        return None
    return _ReadonlyLtrSheetLookup(
        ExcelComLTRWorkbookGateway(
            OfficeFacade(),
            LtrWorkbookWriteConfig(
                path=settings.ltr_workbook.path,
                write_enabled=False,
                modify_password=None,
            ),
        )
    )


class _ConfirmedMatrixReader:
    """Adapter exposing active Confirmed Matrix snapshots to Required forms."""

    def __init__(self, store: ConfirmedMatrixAuthorityRepository) -> None:
        self._store = store

    def get_active_snapshot(self, project_id: str):
        """Return active Confirmed Matrix snapshot for one project."""
        return self._store.get_active_by_project(project_id)


class _CustomerFeedbackTemplateReader:
    """Adapter for Customer Feedback template discovery."""

    def __init__(self, resources: ExternalResourceRepository) -> None:
        self._resources = resources

    def preview_template(self, project_id: str) -> Path:
        """Return the unique Customer Feedback template path."""
        resource = self._resources.get_by_type(ExternalResourceType.PROJECT_FOLDER_TEMPLATE)
        if resource is None:
            raise ValueError("Template folder is not configured.")
        return discover_customer_feedback_template(Path(resource.path))


class _NoopProjectOutputService:
    """Output service used by staging generators to avoid final output side effects."""

    def __init__(self, real_service: ProjectOutputRecordService) -> None:
        self._real_service = real_service

    def get_status_summary(self, project_id: str):
        """Return the real active draft context."""
        return self._real_service.get_status_summary(project_id)

    def register_output(self, command):
        """Return a no-op record-like object instead of persisting staging output."""
        class _Record:
            output_record_id = None

        return _Record()


class _FeeFormTemplateContextReader:
    """Build template identity for original Fee Form generation."""

    def __init__(self, resource_store: FeeEvaluationTemplateResourceStore) -> None:
        self._resource_store = resource_store

    def preview_template_context(self, project_id: str) -> str:
        """Return a stable Fee Form template context token."""
        template = resolve_fee_evaluation_template_path(self._resource_store)
        return _fee_form_template_context(template)


def _fee_form_template_context(template: Path) -> str:
    """Return a content-bound template identity for Required Forms generation."""
    resolved = template.resolve()
    return f"fee-template:{resolved}@sha256:{compute_sha256(template)}"


from backend.application.project_file_generation_staging import (
    RequiredFormsInputContextReader as _RequiredFormsInputContextReader,
    RequiredFormsStagingGenerator as _RequiredFormsStagingGenerator,
    _rename_staged_file,
)


def get_project_folder_required_forms_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ProjectFolderRequiredFormsService:
    """Build the Project Folder Required forms service."""
    return _build_project_folder_required_forms_service(session, settings)


def _build_project_folder_required_forms_service(session, settings):
    confirmed_store = ConfirmedMatrixAuthorityRepository(session)
    output_service = ProjectOutputRecordService(
        project_store=ProjectRepository(session),
        draft_store=ProjectTestPlanDraftRepository(session),
        output_store=ProjectOutputRecordRepository(session),
    )
    test_record_service = ConfirmedMatrixTestRecordDocumentGenerationService(
        record_details=_record_details(session),
        preview_service=ConfirmedMatrixTestRecordPreviewService(
            confirmed_store=confirmed_store,
        ),
        project_store=ProjectRepository(session),
        writer=TestRecordDocumentGateway(),
        folder_store=None,
        ltr_store=LtrRecordRepository(session),
        intake_case_store=IntakeCaseRepository(session),
        intake_draft_store=IntakeDraftRepository(session),
        application_form_store=ApplicationFormRepository(session),
        basic_information_reader=ProjectBasicInformationSnapshotReader(
            ProjectBasicInformationRepository(session)
        ),
    )
    fee_service = ConfirmedMatrixFeeEvaluationExportService(
        fee_draft_service=ConfirmedMatrixFeeDraftService(
            confirmed_store=confirmed_store,
            contact_measurement_adapter=_confirmed_contact_measurement_consumer_adapter(
                session,
                settings,
            ),
            contact_point_profile_adapter=_confirmed_contact_point_profile_consumer_adapter(
                session,
            ),
        ),
        confirmed_store=confirmed_store,
        project_output_service=_NoopProjectOutputService(output_service),
        workbook_writer=FeeEvaluationWorkbookGateway(),
    )
    return ProjectFolderRequiredFormsService(
        workspace_repository=ProjectOfficialWorkspaceRepository(session),
        folder_check_service=get_official_project_folder_check_service(session),
        confirmed_matrix_reader=_ConfirmedMatrixReader(confirmed_store),
        confirmed_fee_reader=get_confirmed_fee_version_service(session),
        basic_information_reader=ProjectBasicInformationSnapshotReader(
            ProjectBasicInformationRepository(session)
        ),
        customer_feedback_template_reader=_CustomerFeedbackTemplateReader(
            ExternalResourceRepository(session)
        ),
        fee_form_template_context_reader=_FeeFormTemplateContextReader(
            ExternalResourceRepository(session)
        ),
        application_form_reader=ApplicationFormRepository(session),
        generator=_RequiredFormsStagingGenerator(
            settings=settings,
            fee_template_resource_store=ExternalResourceRepository(session),
            test_record_service=test_record_service,
            test_status_service=ConfirmedMatrixTestStatusWorkbookGenerationService(
                confirmed_store=confirmed_store,
                writer=TestStatusWorkbookGateway(),
            ),
            fee_export_service=fee_service,
            customer_feedback_service=get_customer_feedback_form_generation_service(
                session,
                settings,
            ),
        ),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        output_status_service=output_service,
        lifecycle_write_guard=ProjectLifecycleWriteGuard(ProjectRepository(session)),
        file_context_reader=_RequiredFormsInputContextReader(
            ExternalResourceRepository(session),
            get_project_schedule_output_reader(session), test_record_service),
    )


def get_duplicate_draft_history_cleanup_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> DuplicateDraftHistoryCleanupService:
    """Build duplicate draft history cleanup service."""
    return DuplicateDraftHistoryCleanupService(
        package_store=IntakePackageRepository(session),
        asset_store=IntakeAssetRepository(session),
        case_store=IntakeCaseRepository(session),
        draft_store=IntakeDraftRepository(session),
        storage=IntakeStorage(settings.data_dir / "intake"),
    )


def _request_revision_check(session: Session):
    folder = _active_resource_path(ExternalResourceRepository(session), ExternalResourceType.PROJECT_FOLDER_TEMPLATE)
    return partial(request_revision_warning, folder)


def get_intake_precheck_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> IntakePrecheckService:
    """Build an intake/precheck service for API routes."""
    return IntakePrecheckService(
        ltr_repository=LtrRecordRepository(session),
        project_repository=ProjectRepository(session),
        form_repository=ApplicationFormRepository(session),
        sample_repository=SampleInfoRepository(session),
        file_asset_repository=FileAssetRepository(session),
        precheck_repository=PrecheckResultRepository(session),
        settings=settings,
        revision_check=_request_revision_check(session),
    )


def get_exception_workflow_service(
    session: Session = Depends(get_session),
) -> ExceptionWorkflowService:
    """Build an exception workflow service for API routes."""
    return ExceptionWorkflowService(
        package_store=IntakePackageRepository(session),
        asset_store=IntakeAssetRepository(session),
        case_store=IntakeCaseRepository(session),
        draft_store=IntakeDraftRepository(session),
    )


def get_external_resource_service(
    session: Session = Depends(get_session),
) -> ExternalResourceService:
    """Build the external resource registry service."""
    return ExternalResourceService(ExternalResourceRepository(session))


def get_fee_evaluation_template_resource_store(
    session: Session = Depends(get_session),
) -> FeeEvaluationTemplateResourceStore:
    """Build the resource store used to resolve Fee Evaluation templates."""
    return ExternalResourceRepository(session)


def get_test_record_template_resource_store(
    session: Session = Depends(get_session),
) -> TestRecordTemplateResourceStore:
    """Build the resource store used to resolve Test Record templates."""
    return ExternalResourceRepository(session)


def get_test_report_template_resource_store(
    session: Session = Depends(get_session),
) -> TestReportTemplateResourceStore:
    """Build the Settings resource store used to resolve E-3707_H."""
    return ExternalResourceRepository(session)


def get_ltr_workbook_local_config_service() -> LtrWorkbookLocalConfigService:
    """Build the local config synchronizer for LTR workbook settings."""
    return LtrWorkbookLocalConfigService()


def get_external_excel_read_service(
    session: Session = Depends(get_session),
) -> ExternalExcelReadService:
    """Build the read-only external Excel structured read service."""
    return ExternalExcelReadService(ExternalResourceRepository(session))


def get_matrix_method_version_sync_service(
    session: Session = Depends(get_session),
) -> MatrixMethodVersionSyncService:
    """Build the Standard-catalog Matrix Method synchronization service."""
    resources = ExternalResourceRepository(session)
    return MatrixMethodVersionSyncService(
        draft_store=ProjectMatrixDraftRepository(session),
        confirmed_store=ConfirmedMatrixAuthorityRepository(session),
        resource_store=resources,
        catalog_reader=ExternalExcelReadService(resources),
    )


def get_local_path_picker_service() -> LocalPathPickerService:
    """Build the native local path picker service."""
    return LocalPathPickerService(WindowsPathPicker())


def get_tools_temperature_service() -> ToolsTemperatureService:
    return ToolsTemperatureService(TemperatureWorkbookGateway())


def get_tools_service() -> ToolsService:
    """Build project-independent document tools from shared Office adapters."""
    return ToolsService(
        customer_report_writer=CustomerReportDocumentGateway(),
        office_protector=OfficeFilePasswordGateway(),
    )


def get_standalone_report_header():
    from backend.application.report_authoring.standalone_header import StandaloneReportHeader
    from backend.infrastructure.office.report_authoring.word_headers import WordHeaders

    return StandaloneReportHeader(WordHeaders())


def get_tools_equipment_report_service(
    session: Session = Depends(get_session),
) -> ToolsEquipmentReportService:
    return ToolsEquipmentReportService(
        source_reader=EquipmentIdDocumentReader(),
        catalog_reader=ExternalExcelReadService(ExternalResourceRepository(session)),
        report_writer=TestReportDocumentGateway(),
    )


@lru_cache(maxsize=1)
def get_tools_customer_report_job_service() -> ToolsCustomerReportJobService:
    """Own standalone Word-job state independently of one browser request."""
    from concurrent.futures import ThreadPoolExecutor
    from backend.infrastructure.office.customer_report_notices import read_customer_notices

    settings = get_settings()
    pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="tools-customer-report")
    return ToolsCustomerReportJobService(
        generator=ToolsService(
            customer_report_writer=CustomerReportSubprocessRunner(
                output_root=settings.data_dir / "customer_report_subprocess_runs"
            ),
            office_protector=OfficeFilePasswordGateway(),
        ),
        dispatch=pool.submit,
        read_notices=read_customer_notices,
    )


def get_ltr_workbook_compatibility_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> LtrWorkbookCompatibilityService:
    """Build the real-workbook compatibility baseline service."""
    return LtrWorkbookCompatibilityService(
        resource_store=ExternalResourceRepository(session),
        workbook_settings=settings.ltr_workbook,
    )


def get_msg_package_intake_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> MsgPackageIntakeService:
    """Build a manual `.msg` package intake service for API routes."""
    return MsgPackageIntakeService(
        storage=IntakeStorage(settings.data_dir / "intake"),
        package_store=IntakePackageRepository(session),
        asset_store=IntakeAssetRepository(session),
    )


def get_direct_word_intake_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> DirectWordIntakeService:
    """Build a direct Word application-form intake service for API routes."""
    return DirectWordIntakeService(
        storage=IntakeStorage(settings.data_dir / "intake"),
        package_store=IntakePackageRepository(session),
        asset_store=IntakeAssetRepository(session),
    )


def get_email_package_application_form_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> EmailPackageApplicationFormService:
    """Build a service for adding a Word form to an existing email package."""
    package_store = IntakePackageRepository(session)
    asset_store = IntakeAssetRepository(session)
    return EmailPackageApplicationFormService(
        storage=IntakeStorage(settings.data_dir / "intake"),
        package_store=package_store,
        asset_store=asset_store,
        selection_service=IntakeFormSelectionService(
            package_store=package_store,
            asset_store=asset_store,
            case_store=IntakeCaseRepository(session),
            draft_store=IntakeDraftRepository(session),
        ),
    )


def get_intake_package_query_service(
    session: Session = Depends(get_session),
) -> IntakePackageQueryService:
    """Build a read-only intake package detail query service."""
    return IntakePackageQueryService(
        package_store=IntakePackageRepository(session),
        asset_store=IntakeAssetRepository(session),
        case_store=IntakeCaseRepository(session),
    )


def get_intake_asset_download_service(
    session: Session = Depends(get_session),
) -> IntakeAssetDownloadService:
    """Build an intake asset download service for API routes."""
    return IntakeAssetDownloadService(
        asset_store=IntakeAssetRepository(session),
    )


def get_intake_asset_preview_service(
    session: Session = Depends(get_session),
) -> IntakeAssetPreviewService:
    """Build a safe intake asset preview service."""
    return IntakeAssetPreviewService(
        asset_store=IntakeAssetRepository(session),
    )


def get_intake_asset_application_form_eligibility_service(
    session: Session = Depends(get_session),
) -> IntakeAssetApplicationFormEligibilityService:
    """Build the intake asset application-form eligibility service."""
    return IntakeAssetApplicationFormEligibilityService(
        asset_store=IntakeAssetRepository(session),
    )


def get_intake_form_selection_service(
    session: Session = Depends(get_session),
) -> IntakeFormSelectionService:
    """Build an application-form asset selection service."""
    return IntakeFormSelectionService(
        package_store=IntakePackageRepository(session),
        asset_store=IntakeAssetRepository(session),
        case_store=IntakeCaseRepository(session),
        draft_store=IntakeDraftRepository(session),
        ltr_store=LtrRecordRepository(session),
    )


def get_new_project_application_draft_service(
    session: Session = Depends(get_session),
) -> NewProjectApplicationDraftService:
    """Build the New Project single-page application draft service."""
    package_store = IntakePackageRepository(session)
    asset_store = IntakeAssetRepository(session)
    case_store = IntakeCaseRepository(session)
    draft_store = IntakeDraftRepository(session)
    return NewProjectApplicationDraftService(
        package_store=package_store,
        case_store=case_store,
        draft_store=draft_store,
        asset_store=asset_store,
        selection_service=IntakeFormSelectionService(
            package_store=package_store,
            asset_store=asset_store,
            case_store=case_store,
            draft_store=draft_store,
            ltr_store=LtrRecordRepository(session),
        ),
    )


def get_manual_intake_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ManualIntakeService:
    """Build a no-email manual intake service for API routes."""
    return ManualIntakeService(
        storage=IntakeStorage(settings.data_dir / "intake"),
        package_store=IntakePackageRepository(session),
        case_store=IntakeCaseRepository(session),
        draft_store=IntakeDraftRepository(session),
    )


def get_project_creation_draft_lifecycle_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ProjectCreationDraftLifecycleService:
    """Build the New Project creation draft lifecycle service."""
    return ProjectCreationDraftLifecycleService(
        storage=IntakeStorage(settings.data_dir / "intake"),
        package_store=IntakePackageRepository(session),
        asset_store=IntakeAssetRepository(session),
        case_store=IntakeCaseRepository(session),
        draft_store=IntakeDraftRepository(session),
    )


def get_project_creation_draft_query_service(
    session: Session = Depends(get_session),
) -> ProjectCreationDraftQueryService:
    """Build the saved creation draft query service."""
    return ProjectCreationDraftQueryService(
        package_store=IntakePackageRepository(session),
        case_store=IntakeCaseRepository(session),
        draft_store=IntakeDraftRepository(session),
    )


def get_intake_case_review_service(
    session: Session = Depends(get_session),
) -> IntakeCaseReviewService:
    """Build a unified intake case review query service."""
    return IntakeCaseReviewService(
        package_store=IntakePackageRepository(session),
        asset_store=IntakeAssetRepository(session),
        case_store=IntakeCaseRepository(session),
        draft_store=IntakeDraftRepository(session),
        ltr_store=LtrRecordRepository(session),
        revision_check=_request_revision_check(session),
    )


def get_intake_confirmation_service(
    session: Session = Depends(get_session),
) -> IntakeConfirmationService:
    """Build an intake confirmation service for API routes."""
    return IntakeConfirmationService(
        package_store=IntakePackageRepository(session),
        intake_asset_store=IntakeAssetRepository(session),
        intake_case_store=IntakeCaseRepository(session),
        intake_draft_store=IntakeDraftRepository(session),
        project_store=ProjectRepository(session),
        application_form_store=ApplicationFormRepository(session),
        sample_store=SampleInfoRepository(session),
        file_asset_store=FileAssetRepository(session),
    )


def get_frozen_field_revision_request_service(
    session: Session = Depends(get_session),
) -> FrozenFieldRevisionRequestService:
    """Build a frozen-field revision request service for API routes."""
    return FrozenFieldRevisionRequestService(
        request_store=FrozenFieldRevisionRequestRepository(session),
        review_service=get_intake_case_review_service(session),
        ltr_store=LtrRecordRepository(session),
    )


def get_ltr_service(session: Session = Depends(get_session)) -> LtrService:
    """Build an LTR service for API routes."""
    project_repository = ProjectRepository(session)
    ltr_repository = LtrRecordRepository(session)
    return LtrService(
        project_repository=project_repository,
        ltr_repository=ltr_repository,
        lifecycle_guard=ProjectLifecycleService(project_repository),
        duplicate_resolution_service=_ltr_duplicate_resolution_service(
            session,
            project_repository=project_repository,
            ltr_repository=ltr_repository,
        ),
    )


def get_lookup_service(session: Session = Depends(get_session)) -> LookupService:
    """Build a read-only lookup service for API routes."""
    return LookupService(
        project_repository=ProjectRepository(session),
        form_repository=ApplicationFormRepository(session),
        sample_repository=SampleInfoRepository(session),
        ltr_repository=LtrRecordRepository(session),
        file_asset_repository=FileAssetRepository(session),
    )


def get_lookup_option_service(
    session: Session = Depends(get_session),
) -> LookupOptionService:
    """Build a backend-managed lookup option service for API routes."""
    return LookupOptionService(LookupOptionRepository(session))


def get_ltr_readiness_service(
    session: Session = Depends(get_session),
) -> LtrReadinessService:
    """Build an LTR readiness service for API routes."""
    return LtrReadinessService(
        project_repository=ProjectRepository(session),
        form_repository=ApplicationFormRepository(session),
        sample_repository=SampleInfoRepository(session),
        file_asset_repository=FileAssetRepository(session),
    )


def get_ltr_registration_preview_service(
    session: Session = Depends(get_session),
) -> LtrRegistrationPreviewService:
    """Build an LTR registration preview service for API routes."""
    project_repository = ProjectRepository(session)
    readiness_service = LtrReadinessService(
        project_repository=project_repository,
        form_repository=ApplicationFormRepository(session),
        sample_repository=SampleInfoRepository(session),
        file_asset_repository=FileAssetRepository(session),
    )
    return LtrRegistrationPreviewService(
        ltr_repository=LtrRecordRepository(session),
        readiness_service=readiness_service,
        lifecycle_guard=ProjectLifecycleService(project_repository),
    )


def get_ltr_local_commit_service(
    session: Session = Depends(get_session),
) -> LtrLocalCommitService:
    """Build an LTR local commit service for API routes."""
    project_repository = ProjectRepository(session)
    readiness_service = LtrReadinessService(
        project_repository=project_repository,
        form_repository=ApplicationFormRepository(session),
        sample_repository=SampleInfoRepository(session),
        file_asset_repository=FileAssetRepository(session),
    )
    ltr_repository = LtrRecordRepository(session)
    lifecycle_guard = ProjectLifecycleService(project_repository)
    duplicate_resolution_service = _ltr_duplicate_resolution_service(
        session,
        project_repository=project_repository,
        ltr_repository=ltr_repository,
    )
    preview_service = LtrRegistrationPreviewService(
        ltr_repository=ltr_repository,
        readiness_service=readiness_service,
        lifecycle_guard=lifecycle_guard,
    )
    return LtrLocalCommitService(
        preview_service=preview_service,
        ltr_service=LtrService(
            project_repository=project_repository,
            ltr_repository=ltr_repository,
            lifecycle_guard=lifecycle_guard,
            duplicate_resolution_service=duplicate_resolution_service,
        ),
    )


def get_ltr_renumber_preview_service(
    session: Session = Depends(get_session),
) -> LtrRenumberPreviewService:
    """Build an LTR renumber preview service for API routes."""
    return LtrRenumberPreviewService(
        project_repository=ProjectRepository(session),
        ltr_repository=LtrRecordRepository(session),
        folder_repository=ProjectFolderRecordRepository(session),
        file_asset_repository=FileAssetRepository(session),
    )


def get_ltr_workbook_write_preview_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> LtrWorkbookWritePreviewService:
    """Build the no-write LTR workbook mapping preview service."""
    return LtrWorkbookWritePreviewService(
        project_store=ProjectRepository(session),
        application_form_store=ApplicationFormRepository(session),
        sample_store=SampleInfoRepository(session),
        workbook_settings=settings.ltr_workbook,
    )


def get_ltr_workbook_write_commit_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> LtrWorkbookWriteCommitService:
    """Build the external LTR workbook write commit service."""
    project_repository = ProjectRepository(session)
    ltr_repository = LtrRecordRepository(session)
    lifecycle_guard = ProjectLifecycleService(project_repository)
    duplicate_resolution_service = _ltr_duplicate_resolution_service(
        session,
        project_repository=project_repository,
        ltr_repository=ltr_repository,
    )
    preview_service = LtrWorkbookWritePreviewService(
        project_store=project_repository,
        application_form_store=ApplicationFormRepository(session),
        sample_store=SampleInfoRepository(session),
        workbook_settings=settings.ltr_workbook,
    )
    transaction_gateway = LtrWorkbookTransactionGateway(
        OfficeFacade(),
        LtrWorkbookTransactionConfig(
            path=settings.ltr_workbook.path,
            write_enabled=settings.ltr_workbook.write_enabled,
            modify_password=settings.ltr_workbook.modify_password,
            lock_dir=settings.ltr_workbook.lock_dir,
            lock_timeout_seconds=settings.ltr_workbook.lock_timeout_seconds,
            backup_dir=settings.ltr_workbook.backup_dir,
            backup_retention_count=settings.ltr_workbook.backup_retention_count,
            backup_retention_days=settings.ltr_workbook.backup_retention_days,
            backup_retention_max_mb=settings.ltr_workbook.backup_retention_max_mb,
        ),
    )
    return LtrWorkbookWriteCommitService(
        preview_service=preview_service,
        transaction_gateway=transaction_gateway,
        ltr_service=LtrService(
            project_repository=project_repository,
            ltr_repository=ltr_repository,
            lifecycle_guard=lifecycle_guard,
            duplicate_resolution_service=duplicate_resolution_service,
        ),
        ltr_store=ltr_repository,
        project_store=project_repository,
        duplicate_resolution_service=duplicate_resolution_service,
        year_sheet_bootstrap_policy=LtrWorkbookYearSheetBootstrapPolicy(
            allow_system_assisted_create_year_sheet=(
                settings.ltr_workbook.allow_system_assisted_create_year_sheet
            ),
            require_operator_confirmation_for_year_sheet_bootstrap=(
                settings.ltr_workbook.require_operator_confirmation_for_year_sheet_bootstrap
            ),
            template_sheet_name=settings.ltr_workbook.template_sheet_name,
            sheet_bootstrap_clear_start_row=(
                settings.ltr_workbook.sheet_bootstrap_clear_start_row
            ),
        ),
    )


def get_ltr_workbook_basic_information_sync_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> LtrWorkbookBasicInformationSyncService:
    """Build the post-registration LTR workbook Basic Information sync service."""
    transaction_gateway = LtrWorkbookTransactionGateway(
        OfficeFacade(),
        LtrWorkbookTransactionConfig(
            path=settings.ltr_workbook.path,
            write_enabled=settings.ltr_workbook.write_enabled,
            modify_password=settings.ltr_workbook.modify_password,
            lock_dir=settings.ltr_workbook.lock_dir,
            lock_timeout_seconds=settings.ltr_workbook.lock_timeout_seconds,
            backup_dir=settings.ltr_workbook.backup_dir,
            backup_retention_count=settings.ltr_workbook.backup_retention_count,
            backup_retention_days=settings.ltr_workbook.backup_retention_days,
            backup_retention_max_mb=settings.ltr_workbook.backup_retention_max_mb,
        ),
    )
    return LtrWorkbookBasicInformationSyncService(
        ltr_store=LtrRecordRepository(session),
        basic_information_reader=ProjectBasicInformationSnapshotReader(
            ProjectBasicInformationRepository(session)
        ),
        transaction_gateway=transaction_gateway,
        readonly_open_gateway=ExcelComLtrWorkbookReadonlyOpenGateway(
            modify_password=settings.ltr_workbook.modify_password,
        ),
        lifecycle_write_guard=ProjectLifecycleWriteGuard(ProjectRepository(session)),
    )


def get_intake_confirmation_service(
    session: Session = Depends(get_session),
) -> IntakeConfirmationService:
    """Build the shared intake projection/confirmation service."""
    return IntakeConfirmationService(
        package_store=IntakePackageRepository(session),
        intake_asset_store=IntakeAssetRepository(session),
        intake_case_store=IntakeCaseRepository(session),
        intake_draft_store=IntakeDraftRepository(session),
        project_store=ProjectRepository(session),
        application_form_store=ApplicationFormRepository(session),
        sample_store=SampleInfoRepository(session),
        file_asset_store=FileAssetRepository(session),
    )


def get_official_folder_relocation_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> OfficialFolderRelocationService:
    """Build the reviewed local folder-name relocation workflow."""
    from backend.infrastructure.files.generation_journal import GenerationJournal

    return OfficialFolderRelocationService(
        workspace_service=_build_official_workspace_service(session, settings, ProjectOfficialWorkspaceRepository(session)),
        workspace_repository=ProjectOfficialWorkspaceRepository(session),
        journal=GenerationJournal(settings.data_dir / "official_folder_relocation"),
    )


def get_specified_ltr_workbook_authority_preview_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    confirmation_service: IntakeConfirmationService = Depends(
        get_intake_confirmation_service
    ),
    row_preview_service: LtrWorkbookWritePreviewService = Depends(
        get_ltr_workbook_write_preview_service
    ),
) -> SpecifiedLtrWorkbookAuthorityPreviewService:
    """Build the read-only specified LTR workbook authority preview service."""
    transaction_gateway = LtrWorkbookTransactionGateway(
        OfficeFacade(),
        LtrWorkbookTransactionConfig(
            path=settings.ltr_workbook.path,
            write_enabled=False,
            modify_password=settings.ltr_workbook.modify_password,
            lock_dir=settings.ltr_workbook.lock_dir,
            lock_timeout_seconds=settings.ltr_workbook.lock_timeout_seconds,
            backup_dir=settings.ltr_workbook.backup_dir,
            backup_retention_count=settings.ltr_workbook.backup_retention_count,
            backup_retention_days=settings.ltr_workbook.backup_retention_days,
            backup_retention_max_mb=settings.ltr_workbook.backup_retention_max_mb,
        ),
    )
    return SpecifiedLtrWorkbookAuthorityPreviewService(
        transaction_gateway=transaction_gateway,
        intake_confirmation_service=confirmation_service,
        row_preview_service=row_preview_service,
    )


def _temporary_project_intake_source(session):
    from backend.application.temporary_project_intake_source import LinkedIntakeCandidateSource, TemporaryProjectIntakeSource
    return TemporaryProjectIntakeSource(LinkedIntakeCandidateSource(
        assets=IntakeAssetRepository(session), cases=IntakeCaseRepository(session), drafts=IntakeDraftRepository(session),
    ))


def get_temporary_project_registration_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    """Build same-project registration with a durable external-write journal."""
    from backend.application.temporary_project_registration_service import TemporaryProjectRegistrationService
    from backend.infrastructure.files.generation_journal import GenerationJournal

    workbook = LtrWorkbookTransactionGateway(OfficeFacade(), LtrWorkbookTransactionConfig(
        path=settings.ltr_workbook.path, write_enabled=settings.ltr_workbook.write_enabled,
        modify_password=settings.ltr_workbook.modify_password,
        lock_dir=settings.ltr_workbook.lock_dir,
        lock_timeout_seconds=settings.ltr_workbook.lock_timeout_seconds,
        backup_dir=settings.ltr_workbook.backup_dir,
        backup_retention_count=settings.ltr_workbook.backup_retention_count,
        backup_retention_days=settings.ltr_workbook.backup_retention_days,
        backup_retention_max_mb=settings.ltr_workbook.backup_retention_max_mb,
    ))
    return TemporaryProjectRegistrationService(
        projects=ProjectRepository(session), forms=ApplicationFormRepository(session),
        samples=SampleInfoRepository(session), ltrs=LtrRecordRepository(session),
        basic_information=ProjectBasicInformationRepository(session),
        temporary_context=ProjectTemporaryContextRepository(session), workbook=workbook,
        journal=GenerationJournal(settings.data_dir / 'ltr_registration'),
        ltr_service=get_ltr_service(session), commit_local=session.commit,
        intake_source=_temporary_project_intake_source(session),
    )


def get_ltr_authority_service(
    workbook_service: LtrWorkbookWriteCommitService = Depends(
        get_ltr_workbook_write_commit_service
    ),
) -> LtrAuthorityPort:
    """Build the active LTR authority adapter (Excel mode for Phase 10E)."""
    return ExcelWorkbookLtrAuthorityAdapter(workbook_service)


def get_new_project_completion_service(
    session: Session = Depends(get_session),
    ltr_commit_service: LtrAuthorityPort = Depends(
        get_ltr_authority_service
    ),
    specified_ltr_preview_service: SpecifiedLtrWorkbookAuthorityPreviewService = Depends(
        get_specified_ltr_workbook_authority_preview_service
    ),
    confirmation_service: IntakeConfirmationService = Depends(
        get_intake_confirmation_service
    ),
) -> NewProjectCompletionService:
    """Build the New Project single-page completion orchestration service."""
    project_repository = ProjectRepository(session)
    ltr_repository = LtrRecordRepository(session)
    file_asset_repository = FileAssetRepository(session)
    lifecycle_guard = ProjectLifecycleService(project_repository)
    return NewProjectCompletionService(
        intake_case_store=IntakeCaseRepository(session),
        project_store=project_repository,
        ltr_store=ltr_repository,
        application_form_store=ApplicationFormRepository(session),
        confirmation_service=confirmation_service,
        ltr_commit_service=ltr_commit_service,
        specified_ltr_preview_service=specified_ltr_preview_service,
        duplicate_resolution_service=_ltr_duplicate_resolution_service(
            session,
            project_repository=project_repository,
            ltr_repository=ltr_repository,
        ),
    )


def _default_folder_template_path(templates_dir):
    """Return the first configured template directory, or the root as a fallback."""
    if "{" in templates_dir.name and "}" in templates_dir.name:
        return templates_dir
    template_dirs = sorted(path for path in templates_dir.iterdir() if path.is_dir())
    return template_dirs[0] if template_dirs else templates_dir


def get_folder_service(session: Session = Depends(get_session)) -> FolderService:
    """Build a folder service for API routes."""
    project_repository = ProjectRepository(session)
    return FolderService(
        project_repository=project_repository,
        folder_repository=ProjectFolderRecordRepository(session),
        file_asset_repository=FileAssetRepository(session),
        lifecycle_guard=ProjectLifecycleService(project_repository),
    )


def get_evidence_placement_service(
    session: Session = Depends(get_session),
) -> EvidencePlacementService:
    """Build an evidence placement service for API routes."""
    project_repository = ProjectRepository(session)
    return EvidencePlacementService(
        project_repository=project_repository,
        folder_repository=ProjectFolderRecordRepository(session),
        file_asset_repository=FileAssetRepository(session),
        lifecycle_guard=ProjectLifecycleService(project_repository),
    )


def get_project_registry_management_service(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
):
    """Build one atomic registry management unit without starting background workers."""
    from backend.infrastructure.files.report_revision_archive_receipt import require_report_revision_archive_clear
    from backend.application.project_registry_management_service import ProjectRegistryManagementService
    from backend.infrastructure.storage.repositories.project_registry import ProjectRegistryRepository
    from backend.infrastructure.storage.repositories.project_library import ProjectLibraryRepository
    from backend.infrastructure.files.generation_journal import GenerationJournal
    return ProjectRegistryManagementService(
        ProjectRegistryRepository(session), LtrRecordRepository(session),
        GenerationJournal(settings.data_dir / "project_folder_generation"),
        basic_information=ProjectBasicInformationRepository(session),
        temporary_context=ProjectTemporaryContextRepository(session),
        project_library_store=ProjectLibraryRepository(session),
        check_other_writes=lambda project_id: (
            _require_project_files_clear(settings, project_id),
            require_report_revision_archive_clear(settings.data_dir, project_id),
        ),
    )
