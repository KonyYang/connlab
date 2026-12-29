import { ActionButton, IconButton } from "../../components/common/Actions";
import { ProjectManagementDialog } from "../projects-registry/ProjectRegistryManagementDialog";
import { useEffect, useRef, useState, type ReactElement, type ReactNode } from "react";
import type {
  ProjectFolderRequiredFormsPreview,
  PublicFolderWorkflowOperationType,
  PublicDriveUploadPreview,
  RequestMaterialPreview,
} from "../../api/client";
import { PublicSyncConflictReview } from "./PublicSyncConflictReview";
import { PublicSyncBackupHistory, PublicSyncReview, SyncPlanClose } from "./PublicSyncReview";
import { PublicClosedArchiveDialog } from "./PublicClosedArchiveDialog";
import { openProjectFolderAfterAction, ProjectFolderRowHeading } from "./ProjectFolderRowHeading";
import { UiIcon } from "../../components/common/UiIcon";
import {
  PUBLIC_FOLDER_SYNC_LABEL,
  type DockFolderShortcut,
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
  onTaskConfirm?: (operation: PublicFolderWorkflowOperationType) => void;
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
  label = "Folder Actions",
  compact = false,
}: {
  tasks: ProjectFolderTaskRow[];
  headerAction?: ProjectFolderHeaderAction;
  onTaskAction?: (actionTarget: ProjectFolderTaskActionTarget) => void;
  onTaskConfirm?: (operation: PublicFolderWorkflowOperationType, replacePaths?: string[]) => void;
  onTaskCancel?: (operation: PublicFolderWorkflowOperationType) => void;

  readonlyReason?: string;
  label?: string;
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
    <section className="runtime-console-folder-actions" aria-label={label}>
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
          />
        ))}
      </div>
      {headerAction?.feedback && <p className="runtime-console-folder-actions-blocker"
        role={headerAction.feedback.isError ? "alert" : "status"}>{headerAction.feedback.message}</p>}
      {panelBlocker ? (
        <p className="runtime-console-folder-actions-blocker" role={isMissingDirectory(panelBlocker) ? "alert" : undefined} style={isMissingDirectory(panelBlocker) ? { color: "var(--color-danger)" } : undefined}>{panelBlocker}</p>
      ) : null}
    </section>
  );
}

type FolderDialogControls = {
  visible: boolean;
  selected: boolean;
  canShowShortcutError: boolean;
  open: () => void;
  close: () => void;
};

export function WorkspaceFolderActions({
  tasks, dialogOperation, dialogSuspended, onOpenDialog, onCloseDialog, onTaskAction, onTaskConfirm,
  onReviewSubmitMaterials, onArchiveChange, readonlyReason, children,
}: {
  tasks: ProjectFolderTaskRow[];
  dialogOperation: PublicFolderWorkflowOperationType | null;
  dialogSuspended: boolean;
  onOpenDialog: (operation: PublicFolderWorkflowOperationType) => void;
  onCloseDialog: (operation: PublicFolderWorkflowOperationType) => void;
  onTaskAction: (target: ProjectFolderTaskActionTarget) => void;
  onTaskConfirm: (operation: PublicFolderWorkflowOperationType, replacePaths?: string[]) => void;
  onReviewSubmitMaterials?: (selectedPaths: string[]) => void;
  readonlyReason?: string;
  onArchiveChange?: () => void;
  children?: ReactNode;
}): ReactElement {
  return (
    <div role="group" aria-label="Folder Actions" className="workspace-folder-actions">
      {tasks.map(task => {
        const operation = task.operation;
        if (!operation) return null;
        const selected = dialogOperation === operation;
        const close = () => onCloseDialog(operation);
        return (
          <FolderOperation key={task.key} task={task} readonlyReason={readonlyReason}
            onTaskAction={onTaskAction} onTaskConfirm={onTaskConfirm} onTaskCancel={close}
            onReviewSubmitMaterials={onReviewSubmitMaterials}
            onArchiveChange={onArchiveChange} dialog={{
              visible: selected && !dialogSuspended,
              selected,
              canShowShortcutError: !dialogOperation && !dialogSuspended,
              open: () => onOpenDialog(operation),
              close,
            }} />
        );
      })}
      {children}
    </div>
  );
}

function OpenPublicFolderShortcut({ shortcut, canShowError, onCheckArchive }: {
  shortcut: DockFolderShortcut;
  canShowError: boolean;
  onCheckArchive?: () => void;
}): ReactElement {
  const trigger = useRef<HTMLButtonElement>(null);
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function openFolder() {
    setOpening(true);
    const failure = shortcut.projectId
      ? await openProjectFolderAfterAction(shortcut.location, shortcut.projectId)
      : "The public folder location is not available yet.";
    setOpening(false);
    setError(failure);
  }

  function closeError() {
    setError(null);
    requestAnimationFrame(() => trigger.current?.focus());
  }

  return (
    <>
      <IconButton ref={trigger} label={shortcut.label} icon="folder" busy={opening}
        disabled={Boolean(shortcut.unavailableHint)}
        style={shortcut.unavailableHint ? {pointerEvents: "auto"} : undefined}
        title={[shortcut.label, shortcut.unavailableHint ?? shortcut.path].filter(Boolean).join("\n")}
        onClick={() => void openFolder()} />
      {error && canShowError && (
        <ProjectManagementDialog title="Could not open public folder" onCancel={closeError}>
          <div className="folder-action-feedback">
            <p role="alert">{error}</p>
            {shortcut.path && <p>{shortcut.path}</p>}
            <p>Check the public drive connection and the project folder link, then try again.</p>
          </div>
          <div className="sync-plan-actions">
            <ActionButton size="compact" onClick={closeError}>Close</ActionButton>
            {onCheckArchive && <ActionButton size="compact" onClick={() => {
              setError(null);
              onCheckArchive();
            }}>Check Closed archive</ActionButton>}
          </div>
        </ProjectManagementDialog>
      )}
    </>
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
  onReviewSubmitMaterials,
  readonlyReason,
  onArchiveChange,
  dialog,
}: {
  task: ProjectFolderTaskRow;
  onTaskAction?: (actionTarget: ProjectFolderTaskActionTarget) => void;
  onTaskConfirm?: (operation: PublicFolderWorkflowOperationType, replacePaths?: string[]) => void;
  onTaskCancel?: (operation: PublicFolderWorkflowOperationType) => void;
  onReviewSubmitMaterials?: (selectedPaths: string[]) => void;

  readonlyReason?: string;
  dialog?: FolderDialogControls;
  onArchiveChange?: () => void;
}): ReactElement {
  const [archiveProjectId, setArchiveProjectId] = useState<string | null>(null);
  const [materialDraft, setMaterialDraft] = useState<{
    candidates: NonNullable<ProjectFolderTaskRow["submitMaterials"]>["candidates"];
    paths: string[];
  } | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const restoreFocus = useRef(false);
  const dialogBody = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Preview completion can replace the focused control or leave focus on the page body.
    const modal = dialogBody.current?.closest<HTMLElement>('[role="dialog"]');
    const focused = document.activeElement;
    if (modal && (!modal.contains(focused) || focused === modal || focused?.matches(":disabled"))) {
      (modal.querySelector<HTMLElement>("[data-folder-dialog-dismiss]:not(:disabled)") ?? modal).focus();
    }
  }, [dialog?.visible, task.busy, task.confirming, task.confirmationBusy]);
  useEffect(() => {
    if (dialog?.selected) restoreFocus.current = true;
    else if (restoreFocus.current) {
      restoreFocus.current = false;
      trigger.current?.focus();
    }
  }, [dialog?.selected]);
  function closeDialog() {
    if (!dialog) return;
    setMaterialDraft(null);
    dialog.close();
  }
  const blocker = readonlyReason || task.blockers[0] || null;
  const disabled = Boolean(readonlyReason || !task.actionTarget);
  const isSync = task.operation === "sync";
  function activateTaskAction(): void {
    if (!disabled && task.actionTarget) {
      onTaskAction?.(task.actionTarget);
    }
  }

  const plan = task.syncPlan;
  const materials = task.submitMaterials;
  const selectedPaths = materialDraft && materialDraft.candidates === materials?.candidates
    ? materialDraft.paths : materials?.selectedPaths ?? [];
  const selectionChanged = Boolean(materials && (selectedPaths.length !== materials.selectedPaths.length
    || selectedPaths.some(path => !materials.selectedPaths.includes(path))));
  const materialReview = materials && onReviewSubmitMaterials && (
    <fieldset className="folder-submit-materials" disabled={task.confirmationBusy || !!readonlyReason}>
      <legend>Materials for this submission</legend>
      {materials.candidates.map(candidate => (
        <label key={candidate.relative_path}>
          <input type="checkbox" checked={selectedPaths.includes(candidate.relative_path)} onChange={event => {
            const path = candidate.relative_path;
            const paths = event.target.checked ? [...selectedPaths, path] : selectedPaths.filter(selected => selected !== path);
            setMaterialDraft({candidates: materials.candidates, paths});
          }} />
          <span>{candidate.label}<small>{candidate.relative_path}</small></span>
        </label>
      ))}
      <ActionButton size="compact" icon="refresh" disabled={!selectionChanged}
        onClick={() => onReviewSubmitMaterials(selectedPaths)}>Review selection</ActionButton>
    </fieldset>
  );
  const controls = (
      <div className="runtime-console-folder-operation-controls">
        {task.confirming && task.operation ? (
          <div className="runtime-console-folder-operation-confirmation">
            <button
              type="button"
              disabled={task.confirmationBusy || selectionChanged || !!readonlyReason}
              onClick={() => onTaskConfirm?.(task.operation as PublicFolderWorkflowOperationType)}
            >
              {task.confirmLabel ?? "Confirm"}
            </button>
            <button
              type="button"
              disabled={task.confirmationBusy}
              data-folder-dialog-dismiss={dialog ? true : undefined}
              onClick={() => dialog ? closeDialog() : onTaskCancel?.(task.operation as PublicFolderWorkflowOperationType)}
            >
              Cancel
            </button>
          </div>
        ) : null}
      </div>
  );
  const review = task.syncReview && (
    <PublicSyncConflictReview key={task.syncReview.version + "/" + Boolean(readonlyReason)} review={task.syncReview}
      disabled={!!readonlyReason || !!task.confirmationBusy || !task.actionTarget} />
  );
  const technicalDetails = Boolean(task.technicalMessages?.length) && (
    <details>
      <summary>Technical details</summary>
      <ul>{task.technicalMessages?.map(message => <li key={message}>{message}</li>)}</ul>
    </details>
  );
  if (dialog) {
    const issue = task.error ?? blocker;
    const busy = Boolean(task.busy);
    const messages = (task.detailMessages ?? []).filter(message => message !== issue && message !== "Working...");
    const tooltip = task.dockActionDisabledReason
      ?? [task.tooltip || task.context, blocker].filter(Boolean).join("\n");
    const publicShortcut = task.dockFolderShortcut;
    return (
      <>
        <span className={publicShortcut ? "folder-action-button-slot has-public-folder-shortcut" : "folder-action-button-slot"}
          title={tooltip}>
          <ActionButton ref={trigger} size="compact" icon={task.iconName} title={tooltip}
            aria-description={tooltip || undefined} aria-haspopup="dialog"
            busy={busy} disabled={task.confirmationBusy || Boolean(task.dockActionDisabledReason)} onClick={() => {
              dialog.open();
              activateTaskAction();
            }}>
            {task.title}
          </ActionButton>
          {publicShortcut?.canReviewArchive && publicShortcut.projectId ? (
            <IconButton label="Check Closed archive" icon="folder" aria-haspopup="dialog"
              title="Check the Closed archive and available recovery options"
              onClick={() => setArchiveProjectId(publicShortcut.projectId ?? null)} />
          ) : publicShortcut && (
            <OpenPublicFolderShortcut key={publicShortcut.projectId + ":" + publicShortcut.location}
              shortcut={publicShortcut} canShowError={dialog.canShowShortcutError}
              onCheckArchive={publicShortcut.location === "closed" ? () => setArchiveProjectId(publicShortcut.projectId ?? null) : undefined} />
          )}
        </span>
        {archiveProjectId && archiveProjectId === publicShortcut?.projectId && <PublicClosedArchiveDialog key={archiveProjectId}
          projectId={archiveProjectId} onCancel={() => setArchiveProjectId(null)}
          onChange={() => onArchiveChange?.()} />}
        {dialog.visible && (
          <ProjectManagementDialog title={task.title} onCancel={closeDialog} busy={busy}
            className={plan ? "public-sync-operation-dialog" : undefined}>
            {plan ? <div className="sync-plan-frame" ref={dialogBody}>
              <SyncPlanClose busy={busy} onCancel={closeDialog} />
              <PublicSyncReview key={plan.projectId + "/" + plan.previewHash} plan={plan}
                busy={Boolean(task.confirmationBusy || readonlyReason)} historyProjectId={task.syncHistoryProjectId}
                onApply={paths => onTaskConfirm?.("sync", paths)} onCancel={closeDialog}>
                {busy && <p role="status">Working…</p>}
                {issue && <p role="alert">{issue}</p>}
                {review}
                {messages.length > 0 && <ul>{messages.map(message => <li key={message}>{message}</li>)}</ul>}
              </PublicSyncReview>
            </div> : <>
            <div ref={dialogBody} className="folder-action-feedback" aria-live="polite">
              {busy && <p role="status">Working…</p>}
              {issue && <p role="alert">{issue}</p>}
              {task.confirming && task.context && !plan && <p>{task.context}</p>}
              {review}
              {messages.length > 2 && !task.confirming && !technicalDetails ? (
                <details>
                  <summary>{messages[0]} · View details</summary>
                  <ul>{messages.slice(1).map(message => <li key={message}>{message}</li>)}</ul>
                </details>
              ) : messages.length > 0 && (
                <ul>{messages.map(message => <li key={message}>{message}</li>)}</ul>
              )}
              {technicalDetails}
              {!busy && !issue && !task.confirming && !messages.length && !review && (
                <p role="status">{task.completedWithoutIssues ? "Completed." : "No changes are needed."}</p>
              )}
            </div>
            {materialReview}
            {task.syncHistoryProjectId && !busy && <PublicSyncBackupHistory projectId={task.syncHistoryProjectId} />}
            {task.confirming ? controls : (
              <ActionButton size="compact" onClick={closeDialog} disabled={busy} data-folder-dialog-dismiss>
                Close
              </ActionButton>
            )}
            </>}
          </ProjectManagementDialog>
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
        {task.context && !plan ? <small>{task.context}</small> : null}
        {review}
        {task.syncHistoryProjectId && <PublicSyncBackupHistory projectId={task.syncHistoryProjectId} />}
        {task.detailMessages && task.detailMessages.length > 0 ? (
          <ul className="runtime-console-folder-operation-details" aria-live={task.operation === "sync" ? "polite" : undefined}>
            {task.detailMessages.map((message) => (
              <li key={message} role={isMissingDirectory(message) ? "alert" : undefined} style={isMissingDirectory(message) ? { color: "var(--color-danger)" } : undefined}>{message}</li>
            ))}
          </ul>
        ) : null}
        {technicalDetails}
      </div>
      {plan ? <PublicSyncReview key={plan.projectId + "/" + plan.previewHash} plan={plan}
        busy={Boolean(task.confirmationBusy || readonlyReason)}
        onApply={paths => onTaskConfirm?.("sync", paths)} onCancel={() => onTaskCancel?.("sync")} /> : controls}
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
