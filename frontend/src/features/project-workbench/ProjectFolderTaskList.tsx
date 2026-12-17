import { ActionButton } from "../../components/common/Actions";
import type { ReactElement, ReactNode } from "react";
import type {
  ProjectFolderRequiredFormsPreview,
  PublicFolderWorkflowOperationType,
  PublicDriveUploadPreview,
  RequestMaterialPreview,
} from "../../api/client";
import { PublicSyncConflictReview } from "./PublicSyncConflictReview";
import { ProjectFolderRowHeading } from "./ProjectFolderRowHeading";
import { UiIcon } from "../../components/common/UiIcon";
import {
  PUBLIC_FOLDER_SYNC_LABEL,
  type ProjectFolderTaskActionTarget,
  type ProjectFolderTaskKey,
  type ProjectFolderTaskRow,
} from "./projectFolderTaskSelectors";

export type ProjectFolderHeaderAction = {
  shortcutInTitle?: boolean;
  feedback?: {message: string; isError: boolean};
  resolution?: {registeredPath: string; recheckDisabled: boolean; onRecheck: () => void};
  materialArchive?: {
    issues: string[];
    retry?: {disabled: boolean; onClick: () => void};
  };
  hidePrimary?: boolean;
  preparing?: boolean;
  label: string;
  disabled: boolean;
  title?: string;
  onClick: () => void;
};

export function ProjectFolderTaskList({
  tasks,
  onTaskAction,
  onTaskConfirm,
  onTaskCancel,
}: {
  tasks: ProjectFolderTaskRow[];
  currentTaskKey: ProjectFolderTaskKey;
  selectedTaskKey: ProjectFolderTaskKey;
  onSelectTask: (taskKey: ProjectFolderTaskKey) => void;
  onTaskAction: (actionTarget: ProjectFolderTaskActionTarget) => void;
  onTaskConfirm?: (operation: PublicFolderWorkflowOperationType, approveUpdates?: boolean) => void;
  onTaskCancel?: (operation: PublicFolderWorkflowOperationType) => void;

  requestMaterialPreview: RequestMaterialPreview | null;
  requestMaterialError: string | null;
  requestMaterialLoading: boolean;
  requiredFormsPreview: ProjectFolderRequiredFormsPreview | null;
  requiredFormsError: string | null;
  requiredFormsLoading: boolean;
  publicDriveUploadPreview: PublicDriveUploadPreview | null;
  publicDriveUploadError: string | null;
  publicDriveUploadLoading: boolean;
}): ReactElement {
  return (
    <ProjectFolderActionsSurface
      tasks={tasks}
      onTaskAction={onTaskAction}
      onTaskConfirm={onTaskConfirm}
      onTaskCancel={onTaskCancel}
    />
  );
}

export function ProjectFolderActionsSurface({
  tasks,
  headerAction,
  onTaskAction,
  onTaskConfirm,
  onTaskCancel,
  readonlyReason,
  footerAction,
  compact = false,
}: {
  tasks: ProjectFolderTaskRow[];
  headerAction?: ProjectFolderHeaderAction;
  onTaskAction?: (actionTarget: ProjectFolderTaskActionTarget) => void;
  onTaskConfirm?: (operation: PublicFolderWorkflowOperationType, approveUpdates?: boolean) => void;
  onTaskCancel?: (operation: PublicFolderWorkflowOperationType) => void;

  readonlyReason?: string;
  footerAction?: ReactNode;
  compact?: boolean;
}): ReactElement {
  const resolving = Boolean(headerAction?.resolution);
  const workflowTasks = tasks.filter(task => task.key !== "project_folder");
  const commonBlocker = workflowTasks[0]?.blockers[0];
  const localBlocker = resolving ? undefined : tasks.find(task => task.key === "project_folder")?.blockers[0];
  const sharedBlocker = commonBlocker && workflowTasks.every(task => task.blockers[0] === commonBlocker)
    ? commonBlocker : undefined;
  const panelBlocker = readonlyReason ?? (compact
    ? localBlocker ?? sharedBlocker : selectPanelBlocker(tasks, resolving));
  const showHeader = !compact || headerAction?.preparing || (headerAction && !resolving && !headerAction.hidePrimary);
  return (
    <section className="runtime-console-folder-actions" aria-label="Folder Actions">
      {showHeader && <header className="runtime-console-folder-actions-header">
        <p className="eyebrow">Folder Actions</p>
        {headerAction ? (
          <div className="runtime-console-folder-header-actions">
          {headerAction.preparing ? <span role="status">Preparing project folder…</span> : null}
          {!headerAction.resolution && !headerAction.hidePrimary && <button
            className="runtime-console-folder-header-action is-primary"
            type="button"
            disabled={headerAction.disabled}
            title={headerAction.title}
            onClick={headerAction.onClick}
          >
            {headerAction.label}
          </button>}
          </div>
        ) : null}
      </header>}
      <div className={compact ? "runtime-console-folder-operation-list is-compact" : "runtime-console-folder-operation-list"}>
        {tasks.map((task) => task.key === "project_folder" ? (
          <ProjectFolderOperation key={task.key} task={task} headerAction={headerAction}
            onTaskAction={onTaskAction} />
        ) : (
          <FolderOperation
            key={task.key}
            task={task}
            onTaskAction={onTaskAction}
            onTaskConfirm={onTaskConfirm}
            onTaskCancel={onTaskCancel}
            readonlyReason={readonlyReason}
            compact={compact}
            sharedBlocker={panelBlocker ?? undefined}
          />
        ))}
        {compact && footerAction}
      </div>
      {!compact && footerAction}
      {headerAction?.feedback && <p className="runtime-console-folder-actions-blocker"
        role={headerAction.feedback.isError ? "alert" : "status"}>{headerAction.feedback.message}</p>}
      {panelBlocker ? (
        <p className="runtime-console-folder-actions-blocker" role={isMissingDirectory(panelBlocker) ? "alert" : undefined} style={isMissingDirectory(panelBlocker) ? { color: "var(--color-danger)" } : undefined}>{panelBlocker}</p>
      ) : null}
    </section>
  );
}

function ProjectFolderOperation({ task, headerAction, onTaskAction }: {
  task: ProjectFolderTaskRow;
  headerAction?: ProjectFolderHeaderAction;
  onTaskAction?: (action: ProjectFolderTaskActionTarget) => void;
}): ReactElement | null {
  const resolution = headerAction?.resolution;
  const materialArchive = headerAction?.materialArchive;
  const showShortcut = !headerAction?.shortcutInTitle;
  if (!showShortcut && !resolution && !materialArchive) return null;
  const canOpen = task.actionTarget === "project_folder_open" && !resolution;
  return (
    <article className="runtime-console-folder-operation has-folder-shortcut">
      <span className="runtime-console-folder-operation-icon" aria-hidden="true" />
      <div className="runtime-console-folder-operation-copy">
        <div className="runtime-console-folder-operation-title">
          <h3>{task.title}</h3>
          {showShortcut && <button className="runtime-console-folder-operation-icon runtime-console-folder-operation-icon-button"
            type="button" aria-label="Open" title={task.blockers[0] ?? (resolution ? "Project folder is not available yet." : undefined)}
            disabled={!canOpen} onClick={() => onTaskAction?.("project_folder_open")}>
            <UiIcon name="folder" />
          </button>}
        </div>
        {resolution && headerAction ? (
          <>
            <p>The registered folder is unavailable. Reconnect its drive or resolve the folder location.</p>
            <small className="project-basic-folder-path">{resolution.registeredPath}</small>
            <div className="project-folder-resolution-actions">
              <button className="runtime-console-folder-header-action is-primary" type="button"
                disabled={headerAction.disabled} title={headerAction.title} onClick={headerAction.onClick}>{headerAction.label}</button>
              <button className="runtime-console-folder-header-action" type="button"
                disabled={resolution.recheckDisabled} onClick={resolution.onRecheck}>Recheck</button>
            </div>
          </>
        ) : showShortcut && (
          <>
            {task.summary && <p>{task.summary}</p>}
            {task.context && <small>{task.context}</small>}
          </>
        )}
        {materialArchive && <>
          <div role="status">
            <p><strong>Review request materials</strong></p>
            <ul className="runtime-console-folder-operation-details">
              {materialArchive.issues.map((issue, index) => <li key={index}>{issue}</li>)}
            </ul>
            {materialArchive.retry && <p>Open the project folder to review the files. After fixing the issue, retry archiving.</p>}
          </div>
          {materialArchive.retry && <div className="project-folder-resolution-actions">
            <button className="secondary-action ui-secondary-action" type="button"
              disabled={materialArchive.retry.disabled} onClick={materialArchive.retry.onClick}>
              Retry archiving materials
            </button>
          </div>}
        </>}
      </div>
    </article>
  );
}

function FolderOperation({
  task,
  onTaskAction,
  onTaskConfirm,
  onTaskCancel,
  readonlyReason,
  compact,
  sharedBlocker,
}: {
  task: ProjectFolderTaskRow;
  onTaskAction?: (actionTarget: ProjectFolderTaskActionTarget) => void;
  onTaskConfirm?: (operation: PublicFolderWorkflowOperationType, approveUpdates?: boolean) => void;
  onTaskCancel?: (operation: PublicFolderWorkflowOperationType) => void;

  readonlyReason?: string;
  compact: boolean;
  sharedBlocker?: string;
}): ReactElement {
  const blocker = readonlyReason || task.blockers[0] || null;
  const disabled = Boolean(readonlyReason || !task.actionTarget);
  const isSync = task.operation === "sync";
  function activateTaskAction(): void {
    if (!disabled && task.actionTarget) {
      onTaskAction?.(task.actionTarget);
    }
  }

  const controls = (
      <div className="runtime-console-folder-operation-controls">
        {task.confirming && task.operation ? (
          <div className="runtime-console-folder-operation-confirmation">
            <button
              type="button"
              disabled={task.confirmationBusy}
              onClick={() => task.confirmUpdates ? onTaskConfirm?.("sync", true) : onTaskConfirm?.(task.operation as PublicFolderWorkflowOperationType)}
            >
              {task.confirmLabel ?? "Confirm"}
            </button>
            {task.allowAddOnly && (
              <button type="button" disabled={task.confirmationBusy} onClick={() => onTaskConfirm?.("sync", false)}>
                仅复制新增
              </button>
            )}
            <button
              type="button"
              disabled={task.confirmationBusy}
              onClick={() => onTaskCancel?.(task.operation as PublicFolderWorkflowOperationType)}
            >
              {task.cancelLabel ?? "Cancel"}
            </button>
          </div>
        ) : null}
      </div>
  );
  const review = task.syncReview && (
    <PublicSyncConflictReview key={task.syncReview.version + "/" + Boolean(readonlyReason)} review={task.syncReview}
      disabled={!!readonlyReason || !!task.confirmationBusy || !task.actionTarget} />
  );
  if (compact) {
    const issue = task.error ?? (blocker === sharedBlocker ? undefined : blocker);
    const messages = (task.completedWithoutIssues && !task.confirming ? [] : task.detailMessages ?? []).filter(message =>
      message !== issue && message !== sharedBlocker && message !== "Working...");
    const tooltip = [task.tooltip || task.context, blocker].filter(Boolean).join("\n");
    return (
      <>
        <span className="folder-action-button-slot" title={tooltip}>
          <ActionButton size="compact" icon={task.iconName} title={tooltip}
            aria-description={tooltip || undefined} aria-expanded={task.confirming || undefined}
            busy={task.busy} disabled={disabled || task.confirming} onClick={activateTaskAction}>
            {task.title}
          </ActionButton>
        </span>
        {(issue || messages.length > 0 || task.confirming || review) && (
          <div className="folder-action-feedback">
            <strong>{task.title}</strong>
            {issue && <p role="alert">{issue}</p>}
            {review}
            {messages.length > 2 && !task.confirming ? (
              <details>
                <summary>{messages[0]} · View details</summary>
                <ul>{messages.slice(1).map(message => <li key={message}>{message}</li>)}</ul>
              </details>
            ) : messages.length > 0 && (
              <ul aria-live="polite">{messages.map(message => <li key={message}>{message}</li>)}</ul>
            )}
            {task.confirming && controls}
          </div>
        )}
      </>
    );
  }
  return (
    <article className={task.folderShortcut ? "runtime-console-folder-operation has-folder-shortcut" : "runtime-console-folder-operation"}>
      {task.actionLabel ? (
        <button
          className="runtime-console-folder-operation-icon runtime-console-folder-operation-icon-button"
          type="button"
          aria-label={isSync ? PUBLIC_FOLDER_SYNC_LABEL : task.actionLabel}
          aria-description={isSync ? blocker ?? undefined : undefined}
          aria-busy={isSync && task.confirmationBusy ? true : undefined}
          disabled={disabled || (isSync && task.confirming)}
          title={isSync ? PUBLIC_FOLDER_SYNC_LABEL : blocker ?? undefined}
          onClick={activateTaskAction}
        >
          <UiIcon name={task.iconName} />
        </button>
      ) : (
        <span className="runtime-console-folder-operation-icon" aria-hidden="true">
          <UiIcon name={task.iconName} />
        </span>
      )}
      <div className="runtime-console-folder-operation-copy">
        <ProjectFolderRowHeading title={task.title} shortcut={task.folderShortcut}
          onUnavailable={() => onTaskAction?.("folder_availability_refresh")} />
        {task.summary ? <p>{task.summary}</p> : null}
        {task.context ? <small>{task.context}</small> : null}
        {review}
        {task.detailMessages && task.detailMessages.length > 0 ? (
          <ul className="runtime-console-folder-operation-details" aria-live={task.operation === "sync" ? "polite" : undefined}>
            {task.detailMessages.map((message) => (
              <li key={message} role={isMissingDirectory(message) ? "alert" : undefined} style={isMissingDirectory(message) ? { color: "var(--color-danger)" } : undefined}>{message}</li>
            ))}
          </ul>
        ) : null}
      </div>
      {controls}
    </article>
  );
}

function selectPanelBlocker(tasks: ProjectFolderTaskRow[], resolving: boolean): string | null {
  const directBlocker = tasks.flatMap((task) => task.blockers).find(
    (message) => !(resolving && message === "Project folder is not available yet.") &&
      (!message.startsWith("Required public directory is missing or not a folder:") ||
      !tasks.some((task) => task.detailMessages?.includes(message)))
  );
  return directBlocker ?? null;
}

function isMissingDirectory(message: string): boolean {
  return message.startsWith("Required public directory is missing or not a folder:");
}
