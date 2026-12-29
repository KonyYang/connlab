import type {
  OfficialFolderCheckPreview,
  ProjectFolderRequiredFormsPreview,
  PublicFolderWorkflowContext,
  PublicFolderWorkflowItem,
  PublicSyncRestoreResult,
  PublicSyncRestoreSelection,
  PublicFolderWorkflowOperationType,
  PublicFolderWorkflowPreview,
  PublicFolderWorkflowResult,
  RequestMaterialPreview,
} from "../../api/client";
import type { ProjectFolderShortcut } from "./ProjectFolderRowHeading";
import type { WorkbenchVersionStatus } from "./projectWorkbenchVersionSelectors";
import type { ProjectRuntimeConsoleModel } from "./useProjectRuntimeConsoleModel";

export const PUBLIC_FOLDER_SYNC_LABEL = "同步到公共目录";

export type ProjectFolderTaskKey =
  | "project_folder"
  | "public_working_copy"
  | "approval_package"
  | "approved_folder";

export type ProjectFolderTaskStatus = "neutral" | "blocked";

export type ProjectFolderTaskIconName =
  | "folder"
  | "cloud-sync"
  | "folder-move"
  | "download";

export type ProjectFolderTaskActionTarget =
  | "folder"
  | "project_folder_open"
  | "folder_availability_refresh"
  | "request_material"
  | "fee"
  | "required_forms_generate"
  | "required_forms_refresh"
  | "official_folder_repair"
  | "official_folder_refresh"
  | "public_folder_workflow_sync"
  | "public_folder_workflow_submit"
  | "public_folder_workflow_pull"
  | null;

export type ProjectFolderWorkflowOperationMap<T> = Record<
  PublicFolderWorkflowOperationType,
  T
>;

export type SyncConflictReview = {
  projectId: string;
  version: string;
  summary: string;
  items: PublicFolderWorkflowItem[];
  restore?: (items: PublicSyncRestoreSelection[]) => Promise<PublicSyncRestoreResult | null>;
};

export type DockFolderShortcut = ProjectFolderShortcut & {
  unavailableHint?: string;
  canReviewArchive?: boolean;
};

export type PublicSyncPlan = {
  projectId: string;
  previewHash: string;
  targetPath: string | null;
  createsFolder: boolean;
  additions: string[];
  replacements: PublicFolderWorkflowItem[];
};

export type ProjectFolderTaskRow = {
  key: ProjectFolderTaskKey;
  title: string;
  iconName: ProjectFolderTaskIconName;
  statusLabel: string;
  status: ProjectFolderTaskStatus;
  summary: string;
  context: string;
  tooltip?: string;
  error?: string;
  completedWithoutIssues?: boolean;
  actionLabel?: string;
  actionTarget?: ProjectFolderTaskActionTarget;
  blockers: string[];
  warnings: string[];
  operation?: PublicFolderWorkflowOperationType;
  confirming?: boolean;
  busy?: boolean;
  confirmationBusy?: boolean;
  confirmLabel?: string;
  syncPlan?: PublicSyncPlan;
  syncHistoryProjectId?: string;
  submitMaterials?: {
    candidates: NonNullable<PublicFolderWorkflowPreview["material_candidates"]>;
    selectedPaths: string[];
  };
  detailMessages?: string[];
  technicalMessages?: string[];
  folderShortcut?: ProjectFolderShortcut;
  dockFolderShortcut?: DockFolderShortcut;
  dockActionDisabledReason?: string;
  syncReview?: SyncConflictReview;
};

export type ProjectFolderTaskSelectorInput = {
  folderReady: boolean;
  matrixAuthorityReady: boolean;
  officialFolderCheckPreview: OfficialFolderCheckPreview | null;
  requestMaterialPreview: RequestMaterialPreview | null;
  requestMaterialError: string | null;
  publicFolderWorkflowContext: PublicFolderWorkflowContext | null;
  publicFolderWorkflowContextLoading: boolean;
  publicFolderWorkflowContextError: string | null;
  publicFolderWorkflowPreviews: ProjectFolderWorkflowOperationMap<
    PublicFolderWorkflowPreview | null
  >;
  publicFolderWorkflowResults: ProjectFolderWorkflowOperationMap<
    PublicFolderWorkflowResult | null
  >;
  publicFolderWorkflowBusyOperation: PublicFolderWorkflowOperationType | null;
  publicFolderWorkflowConfirmingOperation: PublicFolderWorkflowOperationType | null;
  publicFolderWorkflowFeedbackOperation?: PublicFolderWorkflowOperationType | null;
  publicFolderWorkflowError: string | null;
  publicFolderWorkflowMessage: string | null;
  requiredFormsPreview: ProjectFolderRequiredFormsPreview | null;
  requiredFormsError: string | null;
  section2SyncPreview: ProjectRuntimeConsoleModel["section2SyncPreview"];
  versionStatus: WorkbenchVersionStatus;
  confirmedFeeAuthorityStatus: "missing" | "confirmed" | "stale" | "unknown";
  lifecycleReadonlyReason?: string | null;
  restoreSyncMissing?: SyncConflictReview["restore"];
};

export function deriveProjectFolderTasks(
  input: ProjectFolderTaskSelectorInput
): ProjectFolderTaskRow[] {
  const contextBlocker = selectContextBlocker(input);
  const localProjectFolderPath =
    input.publicFolderWorkflowContext?.local_official_folder_path?.trim() ?? "";
  const projectFolderOpenAvailable = Boolean(
    localProjectFolderPath &&
      input.publicFolderWorkflowContext?.local_official_folder_available
  );
  const projectFolderUnavailableBlocker = projectFolderOpenAvailable
    ? null
    : "Project folder is not available yet.";
  return [
    {
      key: "project_folder",
      title: "Project folder",
      iconName: "folder",
      statusLabel: "Open",
      status: projectFolderOpenAvailable ? "neutral" : "blocked",
      summary: "",
      context: projectFolderOpenAvailable
        ? localProjectFolderPath
        : "Project folder is not available yet.",
      actionLabel: "Open",
      actionTarget: projectFolderOpenAvailable ? "project_folder_open" : null,
      blockers: projectFolderOpenAvailable
        ? []
        : ["Project folder is not available yet."],
      warnings: [],
    },
    deriveWorkflowTask(input, contextBlocker, projectFolderUnavailableBlocker, "sync"),
    deriveWorkflowTask(input, contextBlocker, projectFolderUnavailableBlocker, "submit"),
    deriveWorkflowTask(input, contextBlocker, projectFolderUnavailableBlocker, "pull"),
  ];
}

export function selectCurrentProjectFolderTaskKey(
  tasks: ProjectFolderTaskRow[]
): ProjectFolderTaskKey {
  return tasks[0]?.key ?? "project_folder";
}

export function selectProjectFolderOneClickBlocker(
  tasks: ProjectFolderTaskRow[],
  folderReady: boolean
): string | null {
  if (!folderReady) {
    return null;
  }
  for (const task of tasks) {
    const blocker = [...task.blockers, ...task.warnings].find(
      isBasicInformationRequiredFormsBlocker
    );
    if (blocker) {
      return blocker;
    }
  }
  return null;
}

function isBasicInformationRequiredFormsBlocker(message: string): boolean {
  return (
    message.includes("Basic Information") &&
    (message.includes("Confirm") || message.includes("confirm"))
  );
}

function deriveWorkflowTask(
  input: ProjectFolderTaskSelectorInput,
  contextBlocker: string | null,
  projectFolderBlocker: string | null,
  operation: PublicFolderWorkflowOperationType
): ProjectFolderTaskRow {
  const preview = input.publicFolderWorkflowPreviews?.[operation] ?? null;
  const result = input.publicFolderWorkflowResults?.[operation] ?? null;
  const issue = selectPreviewIssue(preview);
  const busy = input.publicFolderWorkflowBusyOperation === operation;
  const confirming = input.publicFolderWorkflowConfirmingOperation === operation;
  const readonlyReason = input.lifecycleReadonlyReason ?? null;
  const submitResume = operation === "submit" && input.publicFolderWorkflowContext?.submit_resume_available;
  const operationContextBlocker = submitResume ? null : contextBlocker;
  const blocker = readonlyReason ?? projectFolderBlocker ?? operationContextBlocker ?? issue;
  const definition = workflowDefinition(operation);
  const canRun = !readonlyReason && !projectFolderBlocker && !operationContextBlocker &&
    Boolean(input.publicFolderWorkflowContext) && !input.publicFolderWorkflowBusyOperation;
  const syncPlan = operation === "sync" && confirming && preview?.preview_hash ? {
    projectId: preview.project_id,
    previewHash: preview.preview_hash,
    targetPath: preview.public_open_path,
    createsFolder: preview.items.some(item => item.kind === "directory" && item.action === "add" && item.relative_path === "."),
    additions: preview.items.filter(item => item.kind === "file" && item.action === "add").map(item => item.relative_path),
    replacements: preview.items.filter(item => item.kind === "file" &&
      (item.action === "update" || item.reason === "content_differs")),
  } : undefined;
  const syncReview = operation === "sync" ? selectConflictReview(input, preview, result, Boolean(syncPlan)) : undefined;
  const submitMaterials = operation === "submit" && preview?.project_id === input.publicFolderWorkflowContext?.project_id
    && preview?.material_candidates?.length ? {
      candidates: preview.material_candidates,
      selectedPaths: preview.selected_material_paths ?? [],
    } : undefined;
  const displayedConflicts = new Set([
    ...syncReview?.items.map(item => item.relative_path) ?? [],
    ...syncPlan?.replacements.map(item => item.relative_path) ?? [],
    ...submitMaterials?.candidates.map(item => item.relative_path) ?? [],
  ]);
  const detailMessages = [...new Set([
    ...(preview && !result ? selectPreviewDetailMessages(preview, displayedConflicts, Boolean(syncPlan)) : []),
    ...(result ? selectResultDetailMessages(result, displayedConflicts) : []),
    ...selectOperationFeedback(input, operation),
  ])];
  const technicalMessages = result?.operation_type === "sync"
    ? [...new Set(result.errors)].filter(error => !result.items?.some(item =>
        item.status === "conflict" && error === `${item.relative_path}: ${item.message}`))
    : undefined;

  let context = workflowContextCopy(input, operation);
  if (confirming && operation === "sync" && preview?.public_open_path) {
    context = preview.public_open_path;
  }
  if (confirming && operation === "submit") {
    context = submitResume ? "Finish recording the package already moved to Closed." : "Move the project from Public Open to Closed.";
  }
  if (confirming && operation === "pull" && preview?.target_path) {
    context = "Save to " + preview.target_path;
  }

  const resultError = result?.errors[0];
  const syncStatus = result?.status === "failed" ? "Sync failed." : "Sync completed with issues.";
  const errorSummary = operation === "sync" && resultError
    ? `${syncStatus} Review the file details before retrying.`
    : resultError;
  return {
    key: definition.key,
    title: definition.title,
    iconName: definition.iconName,
    statusLabel: definition.statusLabel,
    status: blocker ? "blocked" : "neutral",
    summary: definition.summary,
    context,
    tooltip: [submitResume ? "Finish recording the existing move to Closed." : definition.summary,
      operation === "pull" ? "Copy to local history after confirmation." : null,
      operation === "sync"
      ? input.publicFolderWorkflowContext?.public_open_path : input.publicFolderWorkflowContext?.public_closed_path]
      .filter(Boolean).join("\n"),
    completedWithoutIssues: result?.status === "completed" && !result.errors.length &&
      !preview?.warnings.length && !syncReview &&
      !result.items?.some(item => item.status === "unconfirmed" || item.status === "conflict"),
    error: input.publicFolderWorkflowFeedbackOperation === operation
      ? input.publicFolderWorkflowError ?? errorSummary : errorSummary,
    actionLabel: busy ? definition.busyLabel : definition.actionLabel,
    actionTarget: canRun ? definition.actionTarget : null,
    blockers: blocker ? [blocker] : [],
    warnings: [...(input.publicFolderWorkflowContext?.warnings ?? []), ...(preview?.warnings ?? [])],
    operation,
    confirming,
    busy,
    confirmationBusy: Boolean(input.publicFolderWorkflowBusyOperation),
    confirmLabel: submitResume ? "Finish Move" : definition.confirmLabel,
    syncPlan,
    syncHistoryProjectId: operation === "sync" && input.publicFolderWorkflowContext?.local_official_folder_available
      ? input.publicFolderWorkflowContext.project_id : undefined,
    detailMessages,
    technicalMessages,
    syncReview,
    submitMaterials,
    folderShortcut: workflowFolderShortcut(operation, input.publicFolderWorkflowContext),
    dockFolderShortcut: workflowDockFolderShortcut(operation, input.publicFolderWorkflowContext),
    dockActionDisabledReason: operation !== "pull" && !submitResume && input.publicFolderWorkflowContext?.sync_locked
      ? input.publicFolderWorkflowContext.closed_archive_status === "blocked"
        ? "Closed could not be verified. Use the Closed folder shortcut to check the archive."
        : "Already submitted. Use the Closed folder shortcut to view the archived package."
      : undefined,
  };
}

function workflowDockFolderShortcut(
  operation: PublicFolderWorkflowOperationType,
  context: PublicFolderWorkflowContext | null
): DockFolderShortcut | undefined {
  if (operation === "pull") return undefined;
  if (operation === "sync") {
    const shortcut = workflowFolderShortcut(operation, context, "open");
    return {
      ...shortcut,
      unavailableHint: shortcut.available && !context?.sync_locked
        ? undefined : "The public Open folder does not exist or is unavailable.",
    };
  }
  const shortcut = workflowFolderShortcut(operation, context, "closed");
  const canReviewArchive = Boolean(context?.sync_locked && !shortcut.available && context.closed_archive_status);
  return {
    ...shortcut,
    canReviewArchive,
    unavailableHint: context?.sync_locked ? undefined : "You can open Closed after submitting for approval.",
  };
}

function workflowFolderShortcut(
  operation: PublicFolderWorkflowOperationType,
  context: PublicFolderWorkflowContext | null,
  location?: "open" | "closed"
): ProjectFolderShortcut {
  const closed = location ? location === "closed" : operation === "pull" || context?.sync_locked === true;
  const labels = {
    sync: "Open public folder",
    submit: closed ? "Open Closed Folder" : "Open approval package folder",
    pull: "Open Closed Folder",
  };
  return {
    label: labels[operation],
    location: closed ? "closed" : "open",
    projectId: context?.project_id,
    path: closed ? context?.public_closed_path : context?.public_open_path,
    available: Boolean(closed ? context?.public_closed_folder_available : context?.public_open_folder_available),
  };
}

function workflowDefinition(operation: PublicFolderWorkflowOperationType): {
  key: ProjectFolderTaskKey;
  title: string;
  iconName: ProjectFolderTaskIconName;
  statusLabel: string;
  summary: string;
  actionLabel: string;
  busyLabel: string;
  confirmLabel: string;
  actionTarget: ProjectFolderTaskActionTarget;
} {
  if (operation === "sync") {
    return {
      key: "public_working_copy",
      title: "Sync to Open",
      iconName: "cloud-sync",
      statusLabel: "Sync",
      summary: "",
      actionLabel: PUBLIC_FOLDER_SYNC_LABEL,
      busyLabel: "正在同步…",
      confirmLabel: "确认同步",
      actionTarget: "public_folder_workflow_sync",
    };
  }
  if (operation === "submit") {
    return {
      key: "approval_package",
      title: "Move to Closed",
      iconName: "folder-move",
      statusLabel: "Submit",
      summary: "Moves Open package to Closed after confirmation.",
      actionLabel: "Submit",
      busyLabel: "Checking...",
      confirmLabel: "Submit",
      actionTarget: "public_folder_workflow_submit",
    };
  }
  return {
    key: "approved_folder",
    title: "Backup Closed",
    iconName: "download",
    statusLabel: "Pull",
    summary: "",
    actionLabel: "Pull",
    busyLabel: "Checking...",
    confirmLabel: "Save Local Copy",
    actionTarget: "public_folder_workflow_pull",
  };
}

function workflowContextCopy(
  input: ProjectFolderTaskSelectorInput,
  operation: PublicFolderWorkflowOperationType
): string {
  const context = input.publicFolderWorkflowContext;
  if (!context) {
    return input.publicFolderWorkflowContextLoading
      ? "Loading workflow state."
      : "Workflow state is unavailable.";
  }
  if (operation === "sync") {
    if (context.sync_locked) {
      return "Submitted package is locked.";
    }
    return context.public_open_path
      ? context.public_open_path
      : "Public Open location will be prepared after preview.";
  }
  if (operation === "submit") {
    if (context.sync_locked) {
      return "Approval package has already been submitted.";
    }
    return "Preview required before moving the package.";
  }
  return context.public_closed_path
    ? `${context.public_closed_path} · keep local history`
    : "Closed output is available after approval package submission.";
}

function selectContextBlocker(input: ProjectFolderTaskSelectorInput): string | null {
  if (input.publicFolderWorkflowContextError) {
    return input.publicFolderWorkflowContextError;
  }
  const context = input.publicFolderWorkflowContext;
  if (!context) {
    return input.publicFolderWorkflowContextLoading
      ? "Workflow state is loading."
      : "Public folder workflow is unavailable.";
  }
  return context.blockers[0] ?? null;
}

function selectPreviewIssue(
  preview: PublicFolderWorkflowPreview | null
): string | null {
  if (!preview) {
    return null;
  }
  const reviewable = preview.operation_type === "sync" && (
    preview.status === "partial" || preview.items?.some(isReviewableConflict)
  );
  return preview.blockers[0] ?? (reviewable ? null : preview.conflicts[0]) ?? null;
}

function isReviewableConflict(item: PublicFolderWorkflowItem): boolean {
  return item.kind === "file" && item.status === "conflict" &&
    (item.reason === "public_missing" || item.reason === "content_differs");
}

function selectConflictReview(input: ProjectFolderTaskSelectorInput, preview: PublicFolderWorkflowPreview | null, result: PublicFolderWorkflowResult | null, missingOnly: boolean): SyncConflictReview | undefined {
  const latest = preview ?? result?.preview;
  const projectId = input.publicFolderWorkflowContext?.project_id;
  if (!projectId || latest?.project_id !== projectId || (result && result.project_id !== projectId)) return;
  if (latest.blockers?.length) return;
  const items = latest.items?.filter(item => isReviewableConflict(item) && (!missingOnly || item.reason === "public_missing")) ?? [];
  if (!items.length) return;
  const counts = result?.counts ?? latest.counts ?? {};
  const parts: string[] = [];
  if (counts.add) parts.push(`${counts.add} ${result ? "added" : "new"}`);
  if (counts.update) parts.push(`${counts.update} ${result ? "updated" : "changed"}`);
  const unchanged = (result?.items ?? latest.items).filter(item => item.kind === "file" && item.status === "current").length;
  if (unchanged) parts.push(`${unchanged} unchanged`);
  return {
    projectId, version: `${projectId}/${result?.operation_id ?? ""}/${latest.preview_hash}/${Boolean(input.lifecycleReadonlyReason)}`,
    items, summary: parts.join(" · "), restore: input.restoreSyncMissing,
  };
}

function selectPreviewDetailMessages(preview: PublicFolderWorkflowPreview, displayedConflicts: ReadonlySet<string>, hasPlan: boolean): string[] {
  if (preview.operation_type === "sync") {
    let missingDirectoryShown = false;
    const blockers = preview.blockers.filter((message) => {
      if (!message.startsWith("Required public directory is missing or not a folder:")) return true;
      if (missingDirectoryShown) return false;
      missingDirectoryShown = true;
      return true;
    });
    const files = preview.items.filter(item => item.kind === "file");
    const conflicts = preview.items.filter(item => item.status === "conflict");
    if (preview.status === "current") return [`Already up to date. ${files.length} files unchanged.`];
    return [...new Set([
      ...(!hasPlan && preview.required_confirmations.includes("confirm_existing_public_folder") ? [`Review the existing public folder: ${preview.public_open_path}`] : []),
      ...blockers,
      ...conflicts.filter(item => !displayedConflicts.has(item.relative_path)).map(item => `Skipped ${item.relative_path} · ${item.message || "Check this path before retrying."}`),
      ...preview.warnings,
    ])];
  }
  if (preview.status === "ready") {
    return preview.operation_type === "submit"
      ? preview.items.filter(item => item.kind === "file" && item.status === "ready" && !displayedConflicts.has(item.relative_path))
        .map(item => `Included · ${item.relative_path}`)
      : [];
  }
  const conflictingFiles = preview.operation_type === "submit"
    ? preview.items.filter(item => item.kind === "file" && item.status === "conflict" && !displayedConflicts.has(item.relative_path))
    : [];
  return [
    ...preview.blockers.slice(0, 1),
    ...preview.conflicts.slice(0, 1),
    ...conflictingFiles.map(item => item.relative_path),
    ...preview.warnings.slice(0, 1),
  ];
}

function selectResultDetailMessages(result: PublicFolderWorkflowResult, displayedConflicts: ReadonlySet<string>): string[] {
  if (result.operation_type === "sync") {
    const items = result.items ?? [];
    const conflicts = (result.counts.conflict ?? 0) + (result.counts.directory_conflict ?? 0);
    const pending = items.filter(item => item.status === "unconfirmed");
    const unchanged = items.filter(item => item.kind === "file" && item.status === "current").length;
    const label = result.status === "failed" ? "Sync failed" : "Sync result";
    const issues = items.filter(item => item.status === "conflict" && (
      !displayedConflicts.has(item.relative_path) || result.errors.some(error => error.startsWith(`${item.relative_path}: `))
    ));
    return [...new Set([
      `${label} · ${result.counts.add ?? 0} added · ${result.counts.update ?? 0} replaced · ${unchanged} unchanged${conflicts ? ` · ${conflicts} conflicts` : ""}.`,
      ...((result.counts.update ?? 0) > 0 ? ["Previous public versions saved to local History\\Sync backups."] : []),
      ...pending.map(item => `Kept public version: ${item.relative_path}`),
      ...issues.map(item => `Skipped ${item.relative_path} · ${item.message || "Check this path before retrying."}`),
    ])];
  }
  if (result.status === "completed") {
    return [`${operationLabel(result.operation_type)} completed.`];
  }
  return result.errors.length ? result.errors.slice(0, 1) : [operationLabel(result.operation_type) + " " + result.status + "."];
}

function selectOperationFeedback(
  input: ProjectFolderTaskSelectorInput,
  operation: PublicFolderWorkflowOperationType
): string[] {
  if (input.publicFolderWorkflowBusyOperation === operation) {
    return ["Working..."];
  }
  if (input.publicFolderWorkflowConfirmingOperation === operation) {
    return [];
  }
  if (input.publicFolderWorkflowFeedbackOperation !== undefined &&
      input.publicFolderWorkflowFeedbackOperation !== operation) return [];
  const feedback = input.publicFolderWorkflowError ?? input.publicFolderWorkflowMessage;
  if (feedback?.startsWith("Required public directory is missing or not a folder:") && Object.values(input.publicFolderWorkflowPreviews).some(
    (preview) => preview?.blockers.includes(feedback)
  )) return [];
  if (input.publicFolderWorkflowError) {
    return [input.publicFolderWorkflowError];
  }
  if (input.publicFolderWorkflowMessage) {
    return [input.publicFolderWorkflowMessage];
  }
  return [];
}

function operationLabel(operation: PublicFolderWorkflowOperationType): string {
  if (operation === "sync") {
    return "Sync";
  }
  if (operation === "submit") {
    return "Submit";
  }
  return "Pull";
}
