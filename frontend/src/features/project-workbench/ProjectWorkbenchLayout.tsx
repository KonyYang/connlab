import { ReportHandoff } from "../report-workspace/ReportVisit";
import { ProjectFileEncryptionAction } from "./ProjectFileEncryptionAction";
import { ProjectFolderActionsSurface, WorkspaceFolderActions } from "./ProjectFolderTaskList";
import { useEffect, useRef, useState, type ReactElement } from "react";
import { GroupEditGuard } from "./groupEditGuard";
import { createPortal } from "react-dom";
import { useTopBarActionsRoot } from "../../components/layout/TopBarActionsContext";
import {
  deleteTemporaryProject,
  previewTemporaryProjectDelete,
  type PublicFolderWorkflowOperationType,
  type ProjectCloseReasonCategory,
  type Project,
  type TemporaryProjectDeletePreview,
} from "../../api/client";
import { ProjectManagementDialog } from "../projects-registry/ProjectRegistryManagementDialog";
import { ProjectFilesAction } from "./ProjectFilesAction";
import { canPrepareAutomatically } from "./useBasicProjectWorkspace";
import { ProjectFolderResolutionDialog } from "./ProjectFolderResolutionDialog";
import { ProjectPublicFolderBindingDialog } from "./ProjectPublicFolderBindingDialog";
import { ProjectFolderButton } from "../../components/layout/ProjectFolderAction";
import { PageBack } from "../../components/layout/PageBack";
import { ActionBar, ActionButton } from "../../components/common/Actions";
import {
  ProjectWorkbenchActiveMatrixWorkspace,
} from "./ProjectWorkbenchActiveMatrixWorkspace";
import {
  NoMatrixWorkspaceEmptyState,
  ProjectLifecycleManagementPanel,
} from "./ProjectWorkbenchLifecycleSections";
import {
  deriveProjectFolderTasks,
  type ProjectFolderTaskActionTarget,
} from "./projectFolderTaskSelectors";
import {
  deriveProjectWorkbenchLifecycle,
  deriveProjectWorkbenchLifecycleActions,
} from "./projectWorkbenchLifecycleSelectors";
import {
  deriveProjectWorkbenchShellModel,
} from "./projectWorkbenchShellModel";
import { deriveProjectLifecycleReadonlyView } from "../project-lifecycle/projectLifecycleReadonlyModel";
import {
  buildProjectIdentityLine,
  deriveRegisteredProjectReference,
} from "../projectIdentity";
import type { ProjectRuntimeConsoleModel } from "./useProjectRuntimeConsoleModel";
import { TestReportDraftButton } from "./TestReportDraftButton";
import { TemporaryProjectRegistrationDialog } from "./TemporaryProjectRegistrationDialog";
import { LtrWorkbookAction } from "../project-basic-information/ProjectBasicInformationSummaryCard";

type ProjectWorkbenchLayoutProps = {
  runtimeModel: ProjectRuntimeConsoleModel;
  project: Project;
  onBack: () => void;
  onOpenMatrixEditor: () => void;
  onOpenFeeEvaluation: () => void;
  onOpenBasicInformation: (reviewField?: string) => void;
  onOpenReportWorkspace: () => void;
  onOpenSettings: () => void;
};

export function ProjectWorkbenchLayout({
  runtimeModel,
  project,
  onBack,
  onOpenMatrixEditor,
  onOpenFeeEvaluation,
  onOpenBasicInformation,
  onOpenReportWorkspace,
  onOpenSettings,
}: ProjectWorkbenchLayoutProps): ReactElement {
  const groupEditGuard = useRef<(() => boolean) | null>(null);
  const [deletePreview, setDeletePreview] =
    useState<TemporaryProjectDeletePreview | null>(null);
  const [lifecycleBusy, setLifecycleBusy] = useState(false);
  const [lifecycleError, setLifecycleError] = useState<string | null>(null);
  const [showBasicFolderReview, setShowBasicFolderReview] = useState(false);
  const [resolutionProject, setResolutionProject] = useState<string | null>(null);
  const [folderStatusProject, setFolderStatusProject] = useState<string | null>(null);
  const [folderRechecked, setFolderRechecked] = useState(false);
  const [showRegistration, setShowRegistration] = useState(false);
  const [recoveryPreviewCheckedProject, setRecoveryPreviewCheckedProject] = useState<string | null>(null);
  const [folderDialog, setFolderDialog] = useState<{projectId: string; operation: PublicFolderWorkflowOperationType} | null>(null);
  const topBarActionsRoot = useTopBarActionsRoot();

  const {
    basicWorkspace,
    legacyWorkspaceCompletion,
    publicFolderBinding,
    activeMatrixPreview,
    folderReady,
    folderResources,
    latestLtr,
    matrixCandidateDraft,
    matrixDraft,
    matrixEditorDraft,
    packagePreview,
    packagePreviewError,
    officialWorkspaceCreating,
    officialWorkspaceCanRestart,
    onRefreshOfficialWorkspacePreview,
    officialWorkspaceProgressLabel,
    officialWorkspaceError,
    officialFolderCheckPreview,
    officialFolderCheckError,
    onRefreshOfficialFolderCheck,
    onRepairOfficialFolderStructure,
    publicDriveUploadPreview,
    publicDriveUploadLoading,
    publicDriveUploading,
    publicDriveUploadError,
    publicFolderWorkflowContext,
    publicFolderWorkflowContextLoading,
    publicFolderWorkflowContextError,
    publicFolderWorkflowPreviews,
    publicFolderWorkflowResults,
    publicFolderWorkflowBusyOperation,
    publicFolderWorkflowConfirmingOperation,
    publicFolderWorkflowFeedbackOperation,
    publicFolderWorkflowError,
    publicFolderWorkflowMessage,
    publicFolderWorkflowAutoSyncBusy,
    onOpenLocalProjectFolder,
    onPreviewPublicFolderWorkflowOperation,
    onConfirmPublicFolderWorkflowOperation,
    onRestorePublicSyncMissing,
    onCancelPublicFolderWorkflowOperation,
    onActivateLifecycle,
    onCloseLifecycle,
    outputStatusSummary,
    requestMaterialPreview,
    requestMaterialLoading,
    requestMaterialCollecting,
    requestMaterialError,
    onCollectRequestMaterial,
    requiredFormsPreview,
    requiredFormsLoading,
    requiredFormsGenerating,
    requiredFormsError,
    onRefreshRequiredForms,
    onGenerateRequiredForms,
    section2SyncPreview,
    confirmedFeeLatest,
  } = runtimeModel;
  const refreshOfficialWorkspacePreview = useRef(onRefreshOfficialWorkspacePreview);
  refreshOfficialWorkspacePreview.current = onRefreshOfficialWorkspacePreview;

  useEffect(() => {
    let active = true;
    setRecoveryPreviewCheckedProject(null);
    if (!officialWorkspaceCanRestart) {
      return () => {
        active = false;
      };
    }
    void refreshOfficialWorkspacePreview.current()
      .catch(() => { /* The model retains the preview error for the operator. */ })
      .finally(() => {
        if (active) setRecoveryPreviewCheckedProject(project.project_id);
      });
    return () => {
      active = false;
    };
  }, [officialWorkspaceCanRestart, project.project_id]);

  const projectNumber = deriveRegisteredProjectReference(latestLtr, project.project_no);
  const currentLifecycle = runtimeModel.lifecycle?.project_id === project.project_id ? runtimeModel.lifecycle : null;
  const knownView = deriveProjectLifecycleReadonlyView(currentLifecycle);
  // The plan may be ready before lifecycle verification. Keep it browsable without enabling writes.
  const lifecycleReadonlyView = currentLifecycle ? knownView : {
    ...knownView,
    readonly: true,
    canClose: false,
    canWriteBusinessData: false,
    title: "Project status unavailable",
    message: runtimeModel.lifecycleLoading ? "Checking project status…" : "Reload the project to verify its status before making changes.",
  };
  const activeMatrixAuthorityReady = Boolean(activeMatrixPreview);
  const hasCandidateMatrix = Boolean(matrixEditorDraft ?? matrixCandidateDraft ?? matrixDraft);
  const effectiveFolderReady =
    basicWorkspace?.directoryAvailable ?? folderReady;
  const titleParts = [buildProjectIdentityLine({ project, latestLtr, projectId: project.project_id })];
  const lifecycle = deriveProjectWorkbenchLifecycle(
    {
      hasLtr: Boolean(projectNumber),
      isCancelled: project.status === "cancelled",
      hasActiveMatrix: activeMatrixAuthorityReady,
      hasCandidateMatrix,
      folderReady: effectiveFolderReady,
      folderTemplateReady: deriveFolderTemplateReady(folderResources.template),
      packageStatus: packagePreview?.status ?? null,
      packageBlockers: packagePreview?.blockers ?? [],
      packageWarnings: packagePreview?.warnings ?? [],
      requestMaterialStatus: requestMaterialPreview?.status ?? null,
      requestMaterialBlockers: requestMaterialPreview?.blockers ?? [],
      requestMaterialWarnings: requestMaterialPreview?.warnings ?? [],
      hasRequestMaterialPreviewError: Boolean(requestMaterialError),
      officialFolderCheckStatus: officialFolderCheckPreview?.status ?? null,
      officialFolderCheckBlockers: officialFolderCheckPreview?.blockers ?? [],
      officialFolderCheckWarnings: officialFolderCheckPreview?.warnings ?? [],
      hasOfficialFolderCheckError: Boolean(officialFolderCheckError),
      publicDrivePreviewStatus: publicDriveUploadPreview?.status ?? null,
      publicDrivePreviewBlockers: publicDriveUploadPreview?.blockers ?? [],
      publicDrivePreviewWarnings: publicDriveUploadPreview?.warnings ?? [],
      hasPublicDrivePreviewError: Boolean(publicDriveUploadError),
      section2Status: section2SyncPreview?.status ?? null,
      hasPackagePreviewError: Boolean(packagePreviewError),
      lifecycleReadonlyView,
    }
  );
  const lifecycleActions = deriveProjectWorkbenchLifecycleActions(
    currentLifecycle,
    lifecycleReadonlyView,
    { hasRegisteredProject: Boolean(projectNumber) }
  );
  const currentFolderContext = publicFolderWorkflowContext?.project_id === project.project_id ? publicFolderWorkflowContext : null;
  const projectFolderWorkflowTasks = deriveProjectFolderTasks({
    folderReady: effectiveFolderReady,
    matrixAuthorityReady: Boolean(projectNumber) && activeMatrixAuthorityReady,
    officialFolderCheckPreview,
    requestMaterialPreview,
    requestMaterialError,
    publicFolderWorkflowContext: currentFolderContext,
    publicFolderWorkflowContextLoading,
    publicFolderWorkflowContextError,
    publicFolderWorkflowPreviews,
    publicFolderWorkflowResults,
    restoreSyncMissing: onRestorePublicSyncMissing,
    publicFolderWorkflowBusyOperation,
    publicFolderWorkflowConfirmingOperation,
    publicFolderWorkflowFeedbackOperation,
    publicFolderWorkflowError,
    publicFolderWorkflowMessage,
    requiredFormsPreview,
    requiredFormsError,
    section2SyncPreview,
    versionStatus: runtimeModel.versionStatus,
    confirmedFeeAuthorityStatus: deriveConfirmedFeeAuthorityStatus(confirmedFeeLatest),
    lifecycleReadonlyReason: lifecycleReadonlyView.readonly
      ? lifecycleReadonlyView.message
      : null,
  });
  const shellModel = deriveProjectWorkbenchShellModel({
    projectIdentity: titleParts.join(" "),
    hasRegisteredProject: Boolean(projectNumber),
    latestLtr: projectNumber,
    hasActiveMatrix: activeMatrixAuthorityReady,
    hasCandidateMatrix,
    folderReady: effectiveFolderReady,
    basicInformationStatus: deriveBasicInformationShellStatus(
      runtimeModel.basicInformation
    ),
    packageStatus: packagePreview?.status ?? null,
    requiredFormsStatus: requiredFormsPreview?.status ?? null,
    confirmedFeeStatus: confirmedFeeLatest?.status ?? null,
    publicDriveStatus: publicDriveUploadPreview?.status ?? null,
    lifecycle: currentLifecycle,
    lifecycleReadonlyView,
  });
  const feeEvaluationButtonState = deriveFeeEvaluationButtonState(confirmedFeeLatest);
  const legacyRecovery = Boolean(runtimeModel.officialWorkspaceCanResume);
  const checkingRecoveryPreview = Boolean(legacyRecovery && officialWorkspaceCanRestart && recoveryPreviewCheckedProject !== project.project_id);
  const basicPreview = basicWorkspace?.preview;
  const registeredPath = basicPreview?.project_id === project.project_id && !legacyRecovery &&
    (basicPreview.resolution_required || basicPreview.resolution_operation_id)
    ? basicPreview.registered_folder_path : null;
  useEffect(() => {
    if (!registeredPath) setFolderStatusProject(null);
  }, [registeredPath]);
  const displayedOfficialWorkspaceError = (registeredPath ? null : basicWorkspace?.error)
    ?? (!registeredPath && !lifecycleReadonlyView.readonly &&
        (basicPreview?.status === "blocked" || basicPreview?.status === "recovery_required")
      ? basicPreview.blockers.join("\n") : null)
    ?? (legacyRecovery ? officialWorkspaceError : null);
  const folderAlert = deriveProjectFolderAlert(displayedOfficialWorkspaceError ?? "");
  const hasMatrixDraftForPlanning =
    activeMatrixAuthorityReady || Boolean(matrixCandidateDraft ?? matrixDraft);
  const visibleFeeEvaluationButtonState =
    lifecycleReadonlyView.readonly
      ? {
          className: feeEvaluationButtonState.className,
          disabled: true,
          title: lifecycleReadonlyView.message,
        }
      : !hasMatrixDraftForPlanning
      ? {
          className: feeEvaluationButtonState.className,
          disabled: true,
          title: matrixEditorDraft ? "Confirm the Matrix before opening Fee Evaluation."
            : "Create or import a Matrix draft before opening Fee Evaluation.",
        }
      : {
          ...feeEvaluationButtonState,
          disabled: false,
        };
  const projectFolderTasks = projectFolderWorkflowTasks;
  const basicBlocked = basicPreview?.status === "blocked";
  const basicRecovery = basicPreview?.status === "recovery_required";
  const archiveIssues = basicPreview?.material_issues ?? basicWorkspace?.result?.issues ?? [];
  const lifecycleVerified = Boolean(currentLifecycle) && !runtimeModel.lifecycleLoading && !runtimeModel.lifecycleError;
  const allowTemporaryDelete = lifecycleVerified && !lifecycleReadonlyView.readonly &&
    !runtimeModel.activeConfirmedMatrixLoading && !runtimeModel.activeConfirmedMatrixError &&
    !activeMatrixAuthorityReady && lifecycle.mode === "temporary_planning";
  const canPrepareFolder = Boolean(lifecycleVerified && projectNumber &&
    !lifecycleReadonlyView.readonly && !registeredPath && !legacyRecovery);
  const preparingBasicFolder = canPrepareFolder && canPrepareAutomatically(basicPreview) &&
    basicPreview.project_id === project.project_id && !basicWorkspace?.directoryAvailable && !basicWorkspace?.error;
  const retryBasicFolder = Boolean(canPrepareFolder && !basicWorkspace?.directoryAvailable &&
    (!basicPreview ? basicWorkspace?.error : basicPreview.auto_prepare && (basicBlocked || basicWorkspace?.error)));
  const canRetryArchiving = canPrepareFolder && Boolean(basicPreview) && !basicBlocked && !basicRecovery;
  useEffect(() => {
    if (preparingBasicFolder) void basicWorkspace?.prepareAutomatically();
  }, [basicWorkspace, preparingBasicFolder]);
  const folderWriteBusy = Boolean(officialWorkspaceCreating || basicWorkspace?.busy || publicFolderWorkflowBusyOperation
    || publicFolderWorkflowConfirmingOperation || publicFolderWorkflowAutoSyncBusy || runtimeModel.officialFolderCheckRepairing
    || publicDriveUploading || requestMaterialCollecting || requiredFormsGenerating || runtimeModel.section2SyncSyncing);
  const folderFeedback = publicFolderWorkflowError ?? publicFolderWorkflowMessage;
  const projectFolderHeaderAction = {
    shortcutInTitle: true,
    feedback: !publicFolderWorkflowFeedbackOperation && folderFeedback
      ? {message: folderFeedback, isError: Boolean(publicFolderWorkflowError)} : undefined,
    preparing: preparingBasicFolder,
    hidePrimary: preparingBasicFolder ||
      Boolean(basicWorkspace?.loading && !basicPreview && !basicWorkspace.error && !legacyRecovery) ||
      (Boolean(basicWorkspace?.directoryAvailable) && !legacyRecovery && !basicRecovery),
    materialArchive: basicWorkspace?.directoryAvailable && archiveIssues.length ? {
      issues: archiveIssues,
      retry: canRetryArchiving ? {
        disabled: folderWriteBusy || basicWorkspace.loading,
        onClick: handleProjectFolderCreateClick,
      } : undefined,
    } : undefined,
    resolution: registeredPath ? {registeredPath, recheckDisabled: Boolean(basicWorkspace?.loading || folderWriteBusy),
      onRecheck: () => { void recheckProjectFolder(); }} : undefined,
    label: registeredPath ? (basicPreview?.resolution_operation_id ? "Resume folder change…" : "Resolve folder…")
      : legacyRecovery ? "Resume folder operation"
      : basicRecovery ? "Resume folder preparation"
      : basicPreview?.status === "review_required" ? "Review existing folder"
      : retryBasicFolder ? "Retry folder preparation"
      : "Create folder",
    disabled: !lifecycleVerified || lifecycleReadonlyView.readonly || officialWorkspaceCreating || checkingRecoveryPreview
      || Boolean(basicWorkspace?.busy || basicWorkspace?.loading)
      || (registeredPath ? folderWriteBusy : !legacyRecovery && (!projectNumber || (!retryBasicFolder && (!basicPreview || basicBlocked)))),
    title: lifecycleReadonlyView.readonly ? lifecycleReadonlyView.message
      : registeredPath ? undefined : !projectNumber ? "LTR registration is required before creating a project folder."
      : basicRecovery ? "Continue the saved folder preparation."
      : basicBlocked ? basicWorkspace?.preview?.blockers.join("\n") : undefined,
    onClick: registeredPath ? () => setResolutionProject(project.project_id) : handleProjectFolderCreateClick,
  };

  useEffect(() => {
    let cancelled = false;
    if (project.status === "cancelled" || projectNumber) {
      setDeletePreview(null);
      return;
    }
    previewTemporaryProjectDelete(project.project_id)
      .then((preview) => {
        if (!cancelled) {
          setDeletePreview(preview);
          setLifecycleError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setDeletePreview(null);
          setLifecycleError((err as Error).message);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [project.project_id, project.status, projectNumber]);

  async function handleActivateProject(reason: string): Promise<void> {
    if (lifecycleBusy) return;
    setLifecycleBusy(true);
    try {
      await onActivateLifecycle(reason);
      setLifecycleError(null);
    } catch (err) {
      setLifecycleError((err as Error).message);
    } finally {
      setLifecycleBusy(false);
    }
  }

  async function handleCloseProject(
    reasonCategory: ProjectCloseReasonCategory,
    note: string
  ): Promise<void> {
    setLifecycleBusy(true);
    try {
      await onCloseLifecycle(reasonCategory, note);
      setLifecycleError(null);
    } catch (err) {
      setLifecycleError((err as Error).message);
    } finally {
      setLifecycleBusy(false);
    }
  }

  async function handleDeleteTemporaryProject(): Promise<void> {
    if (!deletePreview?.can_delete) {
      return;
    }
    if (
      !window.confirm(
        "Delete this mistaken temporary project from ConnLab? This does not touch public-drive files or LTR workbooks."
      )
    ) {
      return;
    }
    setLifecycleBusy(true);
    try {
      await deleteTemporaryProject(project.project_id);
      setLifecycleError(null);
      onBack();
    } catch (err) {
      setLifecycleError((err as Error).message);
    } finally {
      setLifecycleBusy(false);
    }
  }

  function handleProjectFolderTaskAction(
    actionTarget: ProjectFolderTaskActionTarget
  ): void {
    if (lifecycleReadonlyView.readonly && isProjectFolderWriteAction(actionTarget)) {
      setLifecycleError(lifecycleReadonlyView.message);
      return;
    }
    if (actionTarget === "folder") {
      handleProjectFolderCreateClick();
      return;
    }
    if (actionTarget === "project_folder_open") {
      void onOpenLocalProjectFolder();
      return;
    }
    if (actionTarget === "folder_availability_refresh") {
      void runtimeModel.onRefreshPublicFolderWorkflowContext("browse_only");
      return;
    }
    if (actionTarget === "request_material") {
      void onCollectRequestMaterial();
      return;
    }
    if (actionTarget === "fee") {
      onOpenFeeEvaluation();
      return;
    }
    if (actionTarget === "required_forms_generate") {
      void onGenerateRequiredForms();
      return;
    }
    if (actionTarget === "required_forms_refresh") {
      void onRefreshRequiredForms();
      return;
    }
    if (actionTarget === "official_folder_repair") {
      void onRepairOfficialFolderStructure();
      return;
    }
    if (actionTarget === "official_folder_refresh") {
      void onRefreshOfficialFolderCheck();
      return;
    }
    if (actionTarget === "public_folder_workflow_sync") {
      void onPreviewPublicFolderWorkflowOperation("sync");
      return;
    }
    if (actionTarget === "public_folder_workflow_submit") {
      void onPreviewPublicFolderWorkflowOperation("submit");
      return;
    }
    if (actionTarget === "public_folder_workflow_pull") {
      void onPreviewPublicFolderWorkflowOperation("pull");
    }
  }

  function handleProjectFolderTaskConfirm(
    operation: PublicFolderWorkflowOperationType, replacePaths?: string[]
  ): void {
    void onConfirmPublicFolderWorkflowOperation(operation, replacePaths);
  }

  function handleProjectFolderTaskCancel(
    operation: PublicFolderWorkflowOperationType
  ): void {
    onCancelPublicFolderWorkflowOperation(operation);
  }

  function handleProjectFolderCreateClick(): void {
    if (lifecycleReadonlyView.readonly) {
      setLifecycleError(lifecycleReadonlyView.message);
      return;
    }
    if (legacyRecovery) {
      void runtimeModel.onResumeLegacyWorkspace?.();
    } else if (basicWorkspace?.preview?.status === "review_required") {
      setShowBasicFolderReview(true);
    } else if (retryBasicFolder && !basicRecovery) {
      void basicWorkspace?.retryPreparation();
    } else {
      void basicWorkspace?.create();
    }
  }

  async function recheckProjectFolder() {
    await basicWorkspace?.refresh();
    await runtimeModel.onRefreshPublicFolderWorkflowContext();
  }

  function finishFolderResolution() {
    if (currentFolderProject.current !== project.project_id) return;
    setResolutionProject(null);
    void Promise.all([recheckProjectFolder(), onRefreshOfficialWorkspacePreview()]);
  }

  const currentFolderProject = useRef(project.project_id);
  currentFolderProject.current = project.project_id;
  useEffect(() => {
    setShowBasicFolderReview(false);
    setResolutionProject(null);
    setFolderStatusProject(null);
    setShowRegistration(false);
  }, [project.project_id]);

  const { basicInformation, basicInformationLoading, basicInformationError } = runtimeModel;
  const reviewFields = !basicInformationLoading && !basicInformationError &&
    basicInformation?.project_id === project.project_id && basicInformation.status === "needs_review"
    ? basicInformation.changed_source_fields
    : [];
  const firstReviewField = reviewFields[0];
  const reviewCount = reviewFields.length;
  const reviewTooltip = reviewCount > 0
    ? (reviewCount === 1 ? "1 field needs review." : `${reviewCount} fields need review.`)
      + " Click to go to the first changed field."
    : undefined;

  const folderTask = projectFolderTasks.find(task => task.key === "project_folder");
  const canOpenFolder = folderTask?.actionTarget === "project_folder_open" && !registeredPath;
  const folderButton = registeredPath ? (
    <ActionButton icon="bell" size="compact" aria-label="Project folder unavailable" className="wb-folder-unavailable"
      title="Project folder unavailable. Check or resolve the registered project folder."
      aria-haspopup="dialog" onClick={() => {
        setFolderRechecked(false);
        setFolderStatusProject(project.project_id);
      }}>
      Folder
    </ActionButton>
  ) : (
    <ProjectFolderButton
      title={canOpenFolder ? `Open project folder\n${folderTask.context}` : "Project folder is not available yet."}
      disabled={!canOpenFolder}
      onClick={() => handleProjectFolderTaskAction("project_folder_open")}
    />
  );
  const titleSlot = topBarActionsRoot?.parentElement?.querySelector(".top-bar-title-slot");
  const showFolderSetup = (!registeredPath && (!projectFolderHeaderAction.hidePrimary || projectFolderHeaderAction.preparing))
    || projectFolderHeaderAction.materialArchive || projectFolderHeaderAction.feedback;
  const workbenchFolderAction = registeredPath
    ? {...projectFolderHeaderAction, hidePrimary: true, resolution: undefined}
    : projectFolderHeaderAction;
  const folderDialogOperation = folderDialog?.projectId === project.project_id
    ? folderDialog.operation : null;
  const runtimeConsoleTopbar = (
    <div className="runtime-console-topbar wb-topbar">
      <PageBack to="Projects" label="Back to projects" onBack={onBack} />
      <section className="wb-identity" aria-label="Project State">
        {titleSlot ? createPortal(folderButton, titleSlot) : folderButton}
        <h2>{shellModel.projectIdentity}</h2>
      </section>
      <ActionBar className="wb-commands" label="Project Workbench actions">
        {lifecycle.mode === "temporary_planning" && !lifecycleReadonlyView.readonly ? (
          <ActionButton size="compact" icon="file" title="Apply a formal LTR number and keep this project's data"
            onClick={() => setShowRegistration(true)}>
            Apply LTR Number
          </ActionButton>
        ) : null}
        {!lifecycleReadonlyView.readonly ? (
          <ActionButton size="compact" icon="grid" onClick={onOpenMatrixEditor}
            variant={!activeMatrixAuthorityReady && !runtimeModel.activeConfirmedMatrixLoading &&
              !runtimeModel.activeConfirmedMatrixError ? "primary" : "secondary"}>
            Matrix
          </ActionButton>
        ) : null}
        <ActionButton size="compact" icon={visibleFeeEvaluationButtonState.className ? "bell" : "yuan"}
          className={visibleFeeEvaluationButtonState.className}
          disabled={visibleFeeEvaluationButtonState.disabled}
          title={visibleFeeEvaluationButtonState.title}
          onClick={onOpenFeeEvaluation}
        >
          Fee
        </ActionButton>
        <ActionButton
          size="compact"
          icon={firstReviewField ? "bell" : "file"}
          className={firstReviewField ? "source-review-action" : undefined}
          title={reviewTooltip}
          aria-description={reviewTooltip}
          onClick={() => firstReviewField ? onOpenBasicInformation(firstReviewField) : onOpenBasicInformation()}
        >
          Project Info
        </ActionButton>
        <ProjectFilesAction key={project.project_id} projectId={project.project_id}
          readonly={lifecycleReadonlyView.readonly}
          disabled={lifecycleReadonlyView.readonly || !basicWorkspace?.directoryAvailable || basicRecovery ||
            Boolean(basicWorkspace?.busy || basicWorkspace?.loading) || legacyRecovery || officialWorkspaceCreating}
          title={lifecycleReadonlyView.readonly ? lifecycleReadonlyView.message
            : basicRecovery ? "Resume folder preparation before generating files."
            : !basicWorkspace?.directoryAvailable ? "Create or link the project folder before generating files." : undefined} />
        <TestReportDraftButton primary={activeMatrixAuthorityReady && !lifecycleReadonlyView.readonly}
          onOpen={onOpenReportWorkspace} />
        {projectNumber && (
          <LtrWorkbookAction key={"ltr-" + project.project_id}
            projectId={project.project_id}
            basicInformation={basicInformation}
            registeredLtrNumber={projectNumber}
            loading={basicInformationLoading || !currentLifecycle}
            error={basicInformationError}
            readonlyReason={lifecycleReadonlyView.readonly ? lifecycleReadonlyView.message : undefined}
          />
        )}
      </ActionBar>
    </div>
  );

  return (
    <section className="runtime-console-shell wb-overview" aria-label="Project runtime console">
      {showRegistration ? <TemporaryProjectRegistrationDialog key={project.project_id} projectId={project.project_id}
        onClose={() => setShowRegistration(false)} onRegistered={async () => {
          await runtimeModel.onRefreshLifecycle(true);
          setShowRegistration(false);
          void basicWorkspace?.refresh();
        }} /> : null}
      {topBarActionsRoot ? createPortal(runtimeConsoleTopbar, topBarActionsRoot) : runtimeConsoleTopbar}
      <ReportHandoff open={onOpenReportWorkspace} />
      {project.former_ltr_numbers?.length ? (
        <div className="runtime-console-workflow-alert">
          <span>Former LTR (transferred) — {project.former_ltr_numbers.join(", ")}</span>
        </div>
      ) : null}

      {checkingRecoveryPreview ? (
        <div className="runtime-console-workflow-alert" role="status" aria-busy="true">
          <strong>Project folder workflow</strong>
          <span>Checking project folder generation status...</span>
        </div>
      ) : displayedOfficialWorkspaceError ? (
        <div
          className="runtime-console-workflow-alert is-danger"
          role="alert"
        >
          <strong>Project folder workflow</strong>
          <span>{folderAlert.guidance}</span>
          {folderAlert.diagnostic ? <details><summary>Diagnostic details</summary><span>{folderAlert.diagnostic}</span></details> : null}
          <span>After resolving the issue, use the project folder action in Folder Actions.</span>
        </div>
      ) : null}

      {legacyWorkspaceCompletion && (legacyWorkspaceCompletion.error || legacyWorkspaceCompletion.issues.length > 0) ? (
        <div className="runtime-console-workflow-alert is-danger" role="alert">
          <strong>Previous folder generation needs attention.</strong>
          {legacyWorkspaceCompletion.error ? <span>{legacyWorkspaceCompletion.error}</span> : null}
          {legacyWorkspaceCompletion.issues.length > 0 ? <>
            <ul>{legacyWorkspaceCompletion.issues.map((issue, index) => (
              <li key={`${issue.key}-${index}`}><strong>{issue.label}:</strong> {issue.message}</li>
            ))}</ul>
            <span>Other files have been kept. Add the missing files manually.</span>
          </> : null}
        </div>
      ) : null}

      {showBasicFolderReview && basicWorkspace?.preview?.project_id === project.project_id && basicWorkspace.preview.status === "review_required" ? <ProjectManagementDialog title="Use existing project folder" busy={basicWorkspace.busy} onCancel={() => setShowBasicFolderReview(false)}>
        <p className="project-basic-folder-path">{basicWorkspace.folderPath}</p>
        <p>Confirm this is this project's folder. Existing files will be kept.</p>
        <div className="project-management-dialog-actions">
          <button className="secondary-action ui-secondary-action" type="button" disabled={basicWorkspace.busy} onClick={() => setShowBasicFolderReview(false)}>Cancel</button>
          <button className="primary-action ui-primary-action" type="button" disabled={basicWorkspace.busy} onClick={() => { setShowBasicFolderReview(false); void basicWorkspace.create(true); }}>Use this folder</button>
        </div>
      </ProjectManagementDialog> : null}
      {registeredPath && folderStatusProject === project.project_id && (
        <ProjectManagementDialog title="Project folder unavailable" onCancel={() => setFolderStatusProject(null)}>
          <p>Reconnect the drive, or resolve the registered folder location.</p>
          <div className="project-management-record">
            <strong>Registered folder</strong>
            <span className="project-basic-folder-path">{registeredPath}</span>
          </div>
          {folderRechecked && (
            basicWorkspace?.loading ? <p role="status">Checking project folder…</p>
              : basicWorkspace?.error ? <p role="alert">{basicWorkspace.error}</p>
              : <p role="status">The registered folder is still unavailable.</p>
          )}
          <div className="project-management-dialog-actions">
            <ActionButton disabled={projectFolderHeaderAction.resolution?.recheckDisabled} onClick={() => {
              setFolderRechecked(true);
              void recheckProjectFolder();
            }}>Recheck</ActionButton>
            <ActionButton variant="primary" disabled={projectFolderHeaderAction.disabled} onClick={() => {
              setFolderStatusProject(null);
              projectFolderHeaderAction.onClick();
            }}>{projectFolderHeaderAction.label}</ActionButton>
            <ActionButton onClick={() => setFolderStatusProject(null)}>Close</ActionButton>
          </div>
        </ProjectManagementDialog>
      )}
      {resolutionProject === project.project_id && registeredPath && !lifecycleReadonlyView.readonly && !folderWriteBusy ?
        <ProjectFolderResolutionDialog key={project.project_id + registeredPath} projectId={project.project_id} registeredPath={registeredPath}
          pendingOperation={basicPreview?.resolution_operation_id ?? null} onCancel={() => setResolutionProject(null)}
          onRecheck={recheckProjectFolder} onResolved={finishFolderResolution} /> : null}
      {publicFolderBinding?.preview ? <ProjectPublicFolderBindingDialog key={`${project.project_id}:${publicFolderBinding.preview.expected_context}`}
        preview={publicFolderBinding.preview} busy={publicFolderBinding.busy} error={publicFolderBinding.error}
        onConfirm={publicFolderBinding.onConfirm} onCancel={() => { setFolderDialog(null); publicFolderBinding.onCancel(); }} /> : null}

      <GroupEditGuard.Provider value={groupEditGuard}>
      <section
        className={`runtime-console-shell-primary workspace-${shellModel.primaryWorkspace}`}
        aria-label="Matrix"
      >
        {lifecycleReadonlyView.readonly && (currentLifecycle || !runtimeModel.lifecycleLoading) && (
          <div className="wb-readonly" role={currentLifecycle ? "status" : "alert"}>
            <strong>{lifecycleReadonlyView.title}</strong>
            {shellModel.primaryWorkspace === "readonly_archive" && <span>Read-only project</span>}
            <span>{lifecycleReadonlyView.message}</span>
          </div>
        )}
        {activeMatrixPreview ? (
          <ProjectWorkbenchActiveMatrixWorkspace
            projectId={project.project_id}
            preview={activeMatrixPreview}
            lifecycle={lifecycleBusy || runtimeModel.lifecycleLoading ? null : currentLifecycle}
          />
        ) : (
          <NoMatrixWorkspaceEmptyState
            key={project.project_id}
            loading={runtimeModel.activeConfirmedMatrixLoading || runtimeModel.matrixDraftLoading}
            error={runtimeModel.activeConfirmedMatrixError ||
              (runtimeModel.matrixDraftError ? "Unable to load the Matrix draft. Reload the project to retry." : null)}
            matrixDraft={matrixCandidateDraft ?? matrixDraft ?? null}
            matrixEditorDraft={matrixEditorDraft}
            readonlyReason={lifecycleReadonlyView.readonly ? lifecycleReadonlyView.message : undefined}
          />
        )}
        {showFolderSetup && (
          <div className="wb-management">
            <ProjectFolderActionsSurface compact label="Project folder setup"
              tasks={projectFolderTasks.filter(task => task.key === "project_folder")}
              headerAction={workbenchFolderAction} onTaskAction={handleProjectFolderTaskAction} />
          </div>
        )}
      </section>
      <ProjectLifecycleManagementPanel
        allowDelete={allowTemporaryDelete}
        compactBottom
        folderActions={
          <WorkspaceFolderActions
            tasks={projectFolderTasks}
            dialogOperation={folderDialogOperation}
            dialogSuspended={Boolean(publicFolderBinding?.preview)}
            onOpenDialog={operation => setFolderDialog({projectId: project.project_id, operation})}
            onCloseDialog={operation => {
              if (operation === "submit" || operation === publicFolderWorkflowConfirmingOperation) handleProjectFolderTaskCancel(operation);
              setFolderDialog(null);
            }}
            onTaskAction={handleProjectFolderTaskAction}
            onTaskConfirm={handleProjectFolderTaskConfirm}
            onReviewSubmitMaterials={paths => void onPreviewPublicFolderWorkflowOperation("submit", {selectedMaterialPaths: paths})}
            onArchiveChange={() => { void runtimeModel.onRefreshPublicFolderWorkflowContext("browse_only"); }}
            readonlyReason={lifecycleReadonlyView.readonly ? lifecycleReadonlyView.message : undefined}
          >
            {activeMatrixPreview && (
              <ProjectFileEncryptionAction projectId={project.project_id} available={effectiveFolderReady}
                folderPath={currentFolderContext?.local_official_folder_path ?? basicWorkspace?.folderPath ?? null}
                readonlyReason={lifecycleReadonlyView.readonly ? lifecycleReadonlyView.message : undefined} />
            )}
          </WorkspaceFolderActions>
        }
        deletePreview={allowTemporaryDelete ? deletePreview : null}
        lifecycleActions={lifecycleActions}
        lifecycleBusy={lifecycleBusy}
        lifecycleError={lifecycleError}
        outputStatusSummary={outputStatusSummary}
        onDeleteTemporaryProject={() => {
          if (allowTemporaryDelete) void handleDeleteTemporaryProject();
        }}
        onActivateProject={(reason) => void handleActivateProject(reason)}
        onCloseProject={(reasonCategory, note) => void handleCloseProject(reasonCategory, note)}
        projectIdentity={titleParts.join(" ")}
        projectReference={projectNumber}
      />
      </GroupEditGuard.Provider>

      {officialWorkspaceCreating ? (
        <ProjectFolderProgressDialog currentStep={officialWorkspaceProgressLabel} />
      ) : null}
    </section>
  );
}

function deriveProjectFolderAlert(message: string): { guidance: string; diagnostic: string | null } {
  // Only the backend's complete diagnostic suffix is metadata. Other bracketed
  // operator guidance remains part of the primary message.
  const suffix = message.match(/\s*(\[(?:(?:Windows error|Office HRESULT): -?\d+; )?Stage: [A-Za-z0-9_-]+; Diagnostic ID: [A-Za-z0-9_-]+\])$/);
  const primary = suffix ? message.slice(0, suffix.index).trim() : message;
  const legacyArchiveMessage = "Windows denied access to the existing project folder. "
    + "Check permissions or file locks, then resume, or start a new generation and "
    + "choose a rebuild option after resolving file access.";
  return {
    guidance: primary === legacyArchiveMessage
      ? "The existing project folder could not be moved to History. "
        + "Close documents opened from this folder and File Explorer windows or tabs "
        + "viewing this folder or its subfolders, then click Create folder again. "
        + "If it still fails, check your permission to move the folder."
      : primary,
    diagnostic: suffix?.[1] ?? null,
  };
}

function isProjectFolderWriteAction(actionTarget: ProjectFolderTaskActionTarget): boolean {
  if (!actionTarget) {
    return false;
  }
  return [
    "folder",
    "request_material",
    "required_forms_generate",
    "official_folder_repair",
    "public_folder_workflow_sync",
    "public_folder_workflow_submit",
    "public_folder_workflow_pull",
  ].includes(actionTarget);
}

function deriveBasicInformationShellStatus(
  basicInformation: ProjectRuntimeConsoleModel["basicInformation"]
): "confirmed" | "draft" | "missing" | "unknown" {
  if (!basicInformation) {
    return "missing";
  }
  if (basicInformation.latest_confirmed) {
    return "confirmed";
  }
  if (basicInformation.draft) {
    return "draft";
  }
  return "unknown";
}

function deriveFeeEvaluationButtonState(
  confirmedFeeLatest: ProjectRuntimeConsoleModel["confirmedFeeLatest"]
): {
  className?: string;
  title?: string;
} {
  const reviewCount = confirmedFeeLatest?.fee_review_required_count ?? 0;
  if (reviewCount <= 0) {
    return {};
  }
  return {
    className: "is-review-required",
    title: `${reviewCount} Fee Evaluation row${reviewCount === 1 ? "" : "s"} need pricing review.`,
  };
}

function ProjectFolderProgressDialog({
  currentStep,
}: {
  currentStep: string | null;
}): ReactElement {
  const visibleStep = currentStep ?? "Preparing project folder files";
  return (
    <div className="runtime-console-modal-backdrop">
      <section
        aria-label="Project folder update in progress"
        aria-live="polite"
        className="runtime-console-conflict-dialog runtime-console-progress-dialog"
        role="dialog"
      >
        <div className="runtime-console-progress-dialog-indicator" aria-hidden="true" />
        <dl className="runtime-console-progress-dialog-step">
          <div>
            <dt>Current step</dt>
            <dd>{visibleStep}</dd>
          </div>
        </dl>
      </section>
    </div>
  );
}

function deriveFolderTemplateReady(
  template: ProjectRuntimeConsoleModel["folderResources"]["template"]
): boolean {
  if (!template) {
    return false;
  }
  return template.active && template.validation_status === "valid";
}

function deriveConfirmedFeeAuthorityStatus(
  confirmedFeeLatest: ProjectRuntimeConsoleModel["confirmedFeeLatest"]
): "missing" | "confirmed" | "stale" | "unknown" {
  if (!confirmedFeeLatest) {
    return "unknown";
  }
  if (confirmedFeeLatest.status === "current") {
    return "confirmed";
  }
  if (confirmedFeeLatest.status === "stale") {
    return "stale";
  }
  return "missing";
}
