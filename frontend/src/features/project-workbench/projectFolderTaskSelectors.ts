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

export type DockFolderShortcut = ProjectFolderShortcut & { unavailableHint?: string };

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
  confirmUpdates?: boolean;
  allowAddOnly?: boolean;
  cancelLabel?: string;
  detailMessages?: string[];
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
  const blocker = readonlyReason ?? projectFolderBlocker ?? contextBlocker ?? issue;
  const definition = workflowDefinition(operation);
  const canRun = !readonlyReason && !projectFolderBlocker && !contextBlocker && Boolean(input.publicFolderWorkflowContext) && !input.publicFolderWorkflowBusyOperation;
  const needsUpdateConsent = operation === "sync" && !!preview?.required_confirmations.includes("confirm_updates");
  const createsPublicFolder = operation === "sync" && preview?.items.some(
    item => item.kind === "directory" && item.action === "add" && item.relative_path === "."
  );
  const syncReview = operation === "sync" ? selectConflictReview(input, preview, result) : undefined;
  const displayedConflicts = new Set(syncReview?.items.map(item => item.relative_path));
  const detailMessages = [...new Set([
    ...(preview && !result ? selectPreviewDetailMessages(preview, displayedConflicts) : []),
    ...(result ? selectResultDetailMessages(result, displayedConflicts) : []),
    ...selectOperationFeedback(input, operation),
  ])];
  let context = workflowContextCopy(input, operation);
  if (confirming && operation === "sync" && preview?.public_open_path) {
    context = preview.public_open_path;
  }
  if (confirming && operation === "submit") {
    context = "Move the project from Public Open to Closed.";
  }
  if (confirming && operation === "pull" && preview?.target_path) {
    context = "Save to " + preview.target_path;
  }

  return {
    key: definition.key,
    title: definition.title,
    iconName: definition.iconName,
    statusLabel: definition.statusLabel,
    status: blocker ? "blocked" : "neutral",
    summary: definition.summary,
    context,
    tooltip: [definition.summary,
      operation === "pull" ? "Copy to local history after confirmation." : null,
      operation === "sync"
      ? input.publicFolderWorkflowContext?.public_open_path : input.publicFolderWorkflowContext?.public_closed_path]
      .filter(Boolean).join("\n"),
    completedWithoutIssues: result?.status === "completed" && !result.errors.length &&
      !preview?.warnings.length && !syncReview &&
      !result.items?.some(item => item.status === "unconfirmed" || item.status === "conflict"),
    error: input.publicFolderWorkflowFeedbackOperation === operation
      ? input.publicFolderWorkflowError ?? result?.errors[0] : result?.errors[0],
    actionLabel: busy ? definition.busyLabel : definition.actionLabel,
    actionTarget: canRun ? definition.actionTarget : null,
    blockers: blocker ? [blocker] : [],
    warnings: [...(input.publicFolderWorkflowContext?.warnings ?? []), ...(preview?.warnings ?? [])],
    operation,
    confirming,
    busy,
    confirmationBusy: Boolean(input.publicFolderWorkflowBusyOperation),
    confirmLabel: needsUpdateConsent ? "备份并更新" : createsPublicFolder ? "创建目录并复制" : definition.confirmLabel,
    confirmUpdates: needsUpdateConsent,
    allowAddOnly: needsUpdateConsent && preview?.items.some(item => item.kind === "file" && item.action === "add"),
    cancelLabel: operation === "sync" ? "取消" : "Cancel",
    detailMessages,
    syncReview,
    folderShortcut: workflowFolderShortcut(operation, input.publicFolderWorkflowContext),
    dockFolderShortcut: workflowDockFolderShortcut(operation, input.publicFolderWorkflowContext),
    dockActionDisabledReason: operation !== "pull" && input.publicFolderWorkflowContext?.sync_locked
      ? "Already submitted. Use the Closed folder shortcut to view the archived package."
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
  return {
    ...workflowFolderShortcut(operation, context, "closed"),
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
      title: "Sync to Public Drive",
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
      title: "Submit for Approval",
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
    title: "Save Closed Copy",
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

function selectConflictReview(input: ProjectFolderTaskSelectorInput, preview: PublicFolderWorkflowPreview | null, result: PublicFolderWorkflowResult | null): SyncConflictReview | undefined {
  const latest = preview ?? result?.preview;
  const projectId = input.publicFolderWorkflowContext?.project_id;
  if (!projectId || latest?.project_id !== projectId || (result && result.project_id !== projectId)) return;
  if (latest.blockers?.length) return;
  const items = latest.items?.filter(isReviewableConflict) ?? [];
  if (!items.length) return;
  const counts = result?.counts ?? latest.counts ?? {};
  const parts: string[] = [];
  if (counts.add) parts.push(`${result ? "已新增" : "待新增"} ${counts.add} 个`);
  if (counts.update) parts.push(`${result ? "已更新" : "待更新"} ${counts.update} 个`);
  const unchanged = (result?.items ?? latest.items).filter(item => item.kind === "file" && item.status === "current").length;
  if (unchanged) parts.push(`${unchanged} 个未变`);
  return {
    projectId, version: `${projectId}/${result?.operation_id ?? ""}/${latest.preview_hash}/${Boolean(input.lifecycleReadonlyReason)}`,
    items, summary: parts.join("，"), restore: input.restoreSyncMissing,
  };
}

function selectPreviewDetailMessages(preview: PublicFolderWorkflowPreview, displayedConflicts: ReadonlySet<string>): string[] {
  if (preview.operation_type === "sync") {
    let missingDirectoryShown = false;
    const blockers = preview.blockers.filter((message) => {
      if (!message.startsWith("Required public directory is missing or not a folder:")) return true;
      if (missingDirectoryShown) return false;
      missingDirectoryShown = true;
      return true;
    });
    const files = preview.items.filter(item => item.kind === "file");
    const added = files.filter(item => item.action === "add").length;
    const updates = files.filter(item => item.action === "update");
    const conflicts = preview.items.filter(item => item.status === "conflict");
    if (preview.status === "current") return [`已是最新，${files.length} 个文件无需复制。`];
    const summary = blockers.length || displayedConflicts.size ? [] : [`待新增 ${added} 个文件，待更新 ${updates.length} 个文件，冲突 ${conflicts.length} 项。`];
    return [...new Set([
      ...summary,
      ...(preview.required_confirmations.includes("confirm_existing_public_folder") ? [`请核对现有公共目录 ${preview.public_open_path}。`] : []),
      ...updates.map(item => `将先备份公共旧版，再更新 ${item.relative_path}`),
      ...blockers,
      ...conflicts.filter(item => !displayedConflicts.has(item.relative_path)).map(item => `跳过 ${item.relative_path} · ${item.message || "请检查这个路径后重试。"}`),
      ...preview.warnings,
    ])];
  }
  if (preview.status === "ready") {
    return [];
  }
  const conflictingFiles = preview.operation_type === "submit"
    ? preview.items.filter(item => item.kind === "file" && item.status === "conflict")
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
    const label = result.status === "failed" ? "同步失败" : "本次同步";
    return [...new Set([
      ...(displayedConflicts.size ? [] : [`${label} · 新增 ${result.counts.add ?? 0}，更新 ${result.counts.update ?? 0}，未变 ${unchanged}，冲突 ${conflicts}。`]),
      ...items.filter(item => item.action === "update" && item.status === "completed")
        .map(item => `已更新 ${item.relative_path} · ${item.message ?? "已备份公共旧版"}`),
      ...pending.map(item => `未更新 ${item.relative_path} · 再次同步并选择“备份并更新”。`),
      ...items.filter(item => item.status === "conflict" && !displayedConflicts.has(item.relative_path)).map(item => `跳过 ${item.relative_path} · ${item.message || "请检查这个路径后重试。"}`),
      ...result.errors.filter(error => !items.some(item => item.status === "conflict" && error === `${item.relative_path}: ${item.message}`)),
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
