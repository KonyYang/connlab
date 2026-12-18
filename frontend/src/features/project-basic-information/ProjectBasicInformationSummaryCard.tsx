import { useContext, useEffect, useRef, useState, type ReactElement } from "react";
import {
  commitLtrWorkbookBasicInformationSync,
  openLtrWorkbookBasicInformationSyncReadonly,
  previewLtrWorkbookBasicInformationSync,
  type LtrWorkbookBasicInformationSyncCommit,
  type LtrWorkbookBasicInformationSyncPreview,
  type ProjectBasicInformationResponse,
} from "../../api/client";
import { ActionButton } from "../../components/common/Actions";
import { AppNavigationContext } from "../../components/layout/AppNavigationContext";
import { ProjectManagementDialog } from "../projects-registry/ProjectRegistryManagementDialog";

type LtrWorkbookActionProps = {
  projectId: string;
  basicInformation: ProjectBasicInformationResponse | null;
  registeredLtrNumber?: string | null;
  loading: boolean;
  error: string | null;
  readonlyReason?: string;
};

export function LtrWorkbookAction({
  projectId,
  basicInformation,
  registeredLtrNumber = null,
  loading,
  error,
  readonlyReason,
}: LtrWorkbookActionProps): ReactElement {
  const navigate = useContext(AppNavigationContext);
  const [dialogOpen, setDialogOpen] = useState(false);
  const pendingPreview = useRef<symbol | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const restoreFocus = useRef(false);
  const [ltrPreview, setLtrPreview] =
    useState<LtrWorkbookBasicInformationSyncPreview | null>(null);
  const [ltrPreviewLoading, setLtrPreviewLoading] = useState(false);
  const [ltrCommitLoading, setLtrCommitLoading] = useState(false);
  const [ltrOpenLoading, setLtrOpenLoading] = useState(false);
  const [ltrSyncError, setLtrSyncError] = useState<string | null>(null);
  const [ltrSyncResult, setLtrSyncResult] =
    useState<LtrWorkbookBasicInformationSyncCommit | null>(null);
  const hasConfirmed = Boolean(basicInformation?.latest_confirmed);
  const hasRegisteredLtr = Boolean(registeredLtrNumber);
  const canUpdateLtr = basicInformation?.status === "confirmed" && hasConfirmed;
  const canPreviewLtr = canUpdateLtr || hasRegisteredLtr;
  const hasLtrPreviewChanges = Boolean(
    ltrPreview?.comparison_values.some((value) => value.changed)
  );
  const canCommitLtrPreview =
    !readonlyReason && !loading && !error &&
    ltrPreview?.status === "ready" &&
    ltrPreview.confirmed_basic_information_version !== null &&
    ltrPreview.confirmed_basic_information_source_signature_hash !== null &&
    hasLtrPreviewChanges;

  async function handlePreviewLtrSync(): Promise<void> {
    if (!canPreviewLtr || loading || error || pendingPreview.current) {
      return;
    }
    const request = Symbol();
    pendingPreview.current = request;
    setDialogOpen(true);
    setLtrPreviewLoading(true);
    setLtrSyncError(null);
    setLtrSyncResult(null);
    try {
      const preview = await previewLtrWorkbookBasicInformationSync(projectId);
      if (pendingPreview.current !== request) return;
      if (preview.project_id !== projectId) {
        setLtrSyncError("The workbook preview belongs to another project. Close the preview and try again.");
        return;
      }
      setLtrPreview(preview);
    } catch (previewError) {
      if (pendingPreview.current !== request) return;
      setLtrPreview(null);
      setLtrSyncError(toLtrSyncOperatorMessage(previewError));
    } finally {
      if (pendingPreview.current === request) {
        pendingPreview.current = null;
        setLtrPreviewLoading(false);
      }
    }
  }

  async function handleCommitLtrSync(): Promise<void> {
    if (!canCommitLtrPreview || !ltrPreview || ltrCommitLoading) {
      return;
    }
    const expectedVersion = ltrPreview.confirmed_basic_information_version;
    const expectedSourceHash = ltrPreview.confirmed_basic_information_source_signature_hash;
    if (expectedVersion === null || expectedSourceHash === null) {
      return;
    }
    setLtrCommitLoading(true);
    setLtrSyncError(null);
    setLtrSyncResult(null);
    try {
      const result = await commitLtrWorkbookBasicInformationSync(projectId, {
        operator_confirmed: true,
        preview_acknowledged: true,
        expected_confirmed_basic_information_version: expectedVersion,
        expected_confirmed_basic_information_source_signature_hash: expectedSourceHash,
      });
      setLtrSyncResult(result);
      setLtrPreview(null);
    } catch (commitError) {
      setLtrSyncError(toLtrSyncOperatorMessage(commitError));
    } finally {
      setLtrCommitLoading(false);
    }
  }

  async function handleOpenLtrWorkbookReadonly(): Promise<void> {
    if (ltrPreview?.status !== "ready" || !ltrPreview.workbook_path) {
      return;
    }
    setLtrOpenLoading(true);
    setLtrSyncError(null);
    try {
      await openLtrWorkbookBasicInformationSyncReadonly(projectId);
    } catch (openError) {
      setLtrSyncError(toLtrSyncOperatorMessage(openError));
    } finally {
      setLtrOpenLoading(false);
    }
  }

  useEffect(() => {
    if (!dialogOpen && restoreFocus.current) {
      restoreFocus.current = false;
      trigger.current?.focus();
    }
  }, [dialogOpen]);

  function closePreview() {
    if (ltrCommitLoading || ltrOpenLoading) return;
    pendingPreview.current = null;
    restoreFocus.current = true;
    setDialogOpen(false);
    setLtrPreviewLoading(false);
    setLtrPreview(null);
    setLtrSyncError(null);
    setLtrSyncResult(null);
  }

  function openBasicInformation() {
    if (!navigate || ltrCommitLoading || ltrOpenLoading) return;
    closePreview();
    navigate(`/projects/${encodeURIComponent(projectId)}/basic-information`);
  }

  return (
    <>
      <ActionButton ref={trigger} size="compact" icon="list" aria-haspopup="dialog"
        disabled={!canPreviewLtr || loading || Boolean(error)}
        title={error ?? (loading
          ? "Checking project information…"
          : canPreviewLtr ? "Preview LTR update" : "Registered LTR is required before previewing LTR.")}
        onClick={handlePreviewLtrSync}>
        LTR
      </ActionButton>
      {error && <span role="alert" className="ltr-workbook-action-error">{error}</span>}
      {dialogOpen && (
        <ProjectManagementDialog title="LTR update preview" showTitle={false} onCancel={closePreview}
          busy={ltrCommitLoading || ltrOpenLoading}>
          <section className="runtime-console-basic-information" aria-label="LTR Information">
            {readonlyReason && <p role="status">{readonlyReason}</p>}
            <LtrWorkbookSyncPanel
              preview={ltrPreview}
              previewLoading={ltrPreviewLoading}
              commitLoading={ltrCommitLoading}
              openLoading={ltrOpenLoading}
              error={ltrSyncError}
              result={ltrSyncResult}
              canCommit={canCommitLtrPreview}
              onCommit={handleCommitLtrSync}
              onOpenWorkbook={handleOpenLtrWorkbookReadonly}
              onOpenBasicInformation={navigate ? openBasicInformation : undefined}
              onCancel={closePreview}
            />
          </section>
        </ProjectManagementDialog>
      )}
    </>
  );
}

type LtrWorkbookSyncPanelProps = {
  preview: LtrWorkbookBasicInformationSyncPreview | null;
  previewLoading: boolean;
  commitLoading: boolean;
  openLoading: boolean;
  error: string | null;
  result: LtrWorkbookBasicInformationSyncCommit | null;
  canCommit: boolean;
  onCommit: () => void;
  onOpenWorkbook: () => void;
  onOpenBasicInformation?: () => void;
  onCancel: () => void;
};

function LtrWorkbookSyncPanel({
  preview,
  previewLoading,
  commitLoading,
  openLoading,
  error,
  result,
  canCommit,
  onCommit,
  onOpenWorkbook,
  onOpenBasicInformation,
  onCancel,
}: LtrWorkbookSyncPanelProps): ReactElement {

  const closeButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const close = closeButton.current;
    const dialog = close?.closest<HTMLElement>('[role="dialog"]');
    const focused = document.activeElement;
    // The focused action may disappear after an update or become disabled while waiting for Excel.
    if (close && dialog && (!dialog.contains(focused) || focused === dialog || focused?.matches(":disabled"))) {
      if (close.disabled) dialog.focus();
      else close.focus();
    }
  }, [preview, commitLoading, openLoading]);

  const isBlocked = preview?.status !== "ready";
  const canOpenWorkbook = preview?.status === "ready" && Boolean(preview.workbook_path);

  return (
    <div className="runtime-console-ltr-sync-panel" aria-live="polite">
      {previewLoading ? <p>Loading LTR workbook preview...</p> : null}
      {error ? (
        <p className="runtime-console-ltr-sync-error" role="alert">
          {error}
        </p>
      ) : null}
      {result ? (
        <div className="runtime-console-ltr-sync-result">
          <p>
            LTR workbook updated: {result.sheet_name} row {result.row_number}. Backup retained
            automatically.
          </p>
        </div>
      ) : null}
      {preview && !previewLoading ? (
        <>
          <div className="runtime-console-ltr-sync-heading">
            <strong>{preview.ltr_number}</strong>
            {preview.target_sheet && preview.target_row !== null && (
              <span>{preview.target_sheet} · Row {preview.target_row}</span>
            )}
          </div>
          {preview.blockers.length > 0 ? (
            <ul className="runtime-console-ltr-sync-list is-blocked">
              {preview.blockers.map((blocker) => (
                <li key={blocker}>{blocker}</li>
              ))}
            </ul>
          ) : null}
          {preview.warnings.length > 0 ? (
            <ul className="runtime-console-ltr-sync-list">
              {preview.warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          ) : null}
          {!isBlocked ? (
            <>
              <table className="runtime-console-ltr-sync-comparison">
                <thead>
                  <tr>
                    <th scope="col">Field</th>
                    <th scope="col">
                      <ActionButton
                        size="compact"
                        icon="sheet"
                        className="runtime-console-ltr-sync-header-button"
                        onClick={onOpenWorkbook}
                        disabled={!canOpenWorkbook || commitLoading}
                        busy={openLoading}
                        title={preview.workbook_path
                          ? `Open the LTR workbook read-only and select this DL row.\n${preview.workbook_path}`
                          : "LTR workbook path is unavailable."}
                      >
                        {openLoading ? "Opening read-only..." : "LTR workbook"}
                      </ActionButton>
                    </th>
                    <th scope="col">
                      {onOpenBasicInformation ? (
                        <ActionButton
                          size="compact"
                          icon="file"
                          className="runtime-console-ltr-sync-header-button"
                          onClick={onOpenBasicInformation}
                          disabled={commitLoading || openLoading}
                          title="Open Basic Information for this project."
                        >
                          LTR of Basic Info
                        </ActionButton>
                      ) : "LTR of Basic Info"}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {preview.comparison_values.map((value) => (
                    <tr
                      key={value.field_name}
                      className={value.changed ? "is-changed" : undefined}
                    >
                      <th scope="row">{value.label}</th>
                      <td>{formatPreviewValue(value.current_value)}</td>
                      <td>{formatPreviewValue(value.pending_value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          ) : null}
        </>
      ) : null}
      <div className="runtime-console-ltr-sync-actions">
        {preview && !previewLoading && !isBlocked && (
          <ActionButton variant="primary" size="compact" onClick={onCommit}
            disabled={!canCommit || openLoading} busy={commitLoading}>
            {commitLoading ? "Updating..." : "Confirm update"}
          </ActionButton>
        )}
        <ActionButton ref={closeButton} size="compact" onClick={onCancel} disabled={commitLoading || openLoading}
          data-dialog-initial-focus>
          Close preview
        </ActionButton>
      </div>
    </div>
  );
}

function formatPreviewValue(value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "-";
  }
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  return JSON.stringify(value);
}

function toLtrSyncOperatorMessage(error: unknown): string {
  const rawMessage = error instanceof Error ? error.message : String(error);
  const message = rawMessage.toLowerCase();

  if (message.includes("excel automation is not available")) {
    return "Excel automation is not available on this workstation.";
  }
  if (
    message.includes("read-only prompt") ||
    message.includes("password") ||
    message.includes("could not open") ||
    message.includes("unable to open")
  ) {
    return (
      "Excel could not open the LTR workbook read-only. Confirm any Excel read-only prompt, " +
      "then retry. Check the setup workbook path and password if it still fails."
    );
  }
  if (
    message.includes("changed after preview") ||
    message.includes("stale") ||
    message.includes("source signature") ||
    message.includes("version")
  ) {
    return "Basic Information changed after preview. Refresh before updating LTR.";
  }
  if (
    message.includes("locked") ||
    message.includes("already open") ||
    message.includes("unable to verify") ||
    message.includes("excel automation") ||
    message.includes("permission denied") ||
    message.includes("being used") ||
    message.includes("access is denied")
  ) {
    return "The LTR workbook cannot be opened safely. Close Excel copies of the workbook and retry.";
  }
  if (message.includes("not found") || message.includes("registered ltr row")) {
    return "The registered LTR row was not found in the configured workbook.";
  }
  if (message.includes("already up to date")) {
    return "LTR workbook is already up to date.";
  }
  return "Unable to update the LTR workbook. Check the setup path and try again.";
}
