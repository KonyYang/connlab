import { useEffect, useRef, useState } from "react";
import type {
  ApplicationFormReviewApproval, ProjectFileAction, ProjectFileKey, ProjectFileOperation, ProjectFileSelection, ProjectFilesPreview,
} from "../../api/client";
import { ProjectManagementDialog } from "../projects-registry/ProjectRegistryManagementDialog";
import { useProjectFiles } from "./useProjectFiles";
import { ApplicationFormReviewPanel } from "./ApplicationFormReview";
import { ApplicationFormResult } from "./ApplicationFormResultDetails";
import "./ProjectFilesDialog.css";

const refreshFileListLabel = "Refresh file list";

export function ProjectFilesDialog({projectId, initialPreview, readonly = false, onClose}: {
  projectId: string; initialPreview?: ProjectFilesPreview; readonly?: boolean; onClose: () => void;
}) {
  const model = useProjectFiles(projectId, initialPreview);
  const {preview, operation, loading, busy, running} = model;
  const [actions, setActions] = useState<Partial<Record<ProjectFileKey, ProjectFileAction>>>({});
  const [confirmReplacement, setConfirmReplacement] = useState(false);
  const [reviewApplication, setReviewApplication] = useState(false);
  const [applicationApproval, setApplicationApproval] = useState<ApplicationFormReviewApproval>();
  const closeButton = useRef<HTMLButtonElement>(null);
  const generateButton = useRef<HTMLButtonElement>(null);
  const applicationReviewButton = useRef<HTMLButtonElement>(null);
  const returnToApplicationReview = useRef(false);
  const replacementPanel = useRef<HTMLElement>(null);
  const returnToGenerate = useRef(false);
  useEffect(() => {
    if (confirmReplacement) replacementPanel.current?.focus();
    else if (returnToGenerate.current) {
      returnToGenerate.current = false;
      generateButton.current?.focus();
    }
  }, [confirmReplacement]);
  useEffect(() => {
    if (!reviewApplication && returnToApplicationReview.current) {
      returnToApplicationReview.current = false;
      applicationReviewButton.current?.focus();
    }
  }, [reviewApplication]);
  useEffect(() => {
    setActions(Object.fromEntries((preview?.items ?? []).map(item => [item.key,
      item.status === "ready" && item.default_action === "generate_missing" && item.source_token ? "generate_missing" : "skip"])));
    setConfirmReplacement(false);
    setApplicationApproval(undefined);
    setReviewApplication(false);
  }, [preview]);
  const recovering = Boolean(operation && operation.status !== "completed" && !running);
  const locked = loading || model.needsFileCheck || busy || running || recovering || readonly || preview?.status !== "ready";
  const batch = operation && (operation.status !== "completed" || operation.operation_id === model.receiptId) ? operation : null;
  const savedForm = !batch && operation?.status === "completed" ? operation.items.find(item =>
    item.key === "application_form" && (item.application_details || item.application_backfill?.needs_review)) : undefined;
  const checkedAfterBatch = batch?.status === "completed" && preview?.operation?.status === "completed"
    && preview.operation.operation_id === batch.operation_id;
  useEffect(() => {
    const close = closeButton.current;
    const dialog = close?.closest('[role="dialog"]');
    const focused = document.activeElement;
    // Disabling the active control can send native focus to the document body.
    // Keep Escape and Tab inside this modal without moving a still-valid focus.
    if (close && dialog && (!dialog.contains(focused) || focused?.matches(":disabled"))) close.focus();
  }, [locked, loading, busy, running, recovering, preview, confirmReplacement]);
  const selections: ProjectFileSelection[] = (preview?.items ?? []).map(item => {
    if (item.application_review_required) {
      return applicationApproval ? {key: item.key, source_token: null, application_review: applicationApproval,
        action: applicationApproval.create ? "generate_missing" : "replace_with_backup"} :
        {key: item.key, source_token: null, action: "skip"};
    }
    return {key: item.key, source_token: item.source_token, action: actions[item.key] ?? "skip"};
  });
  const replacements = selections.filter(item => item.action === "replace_with_backup");
  const replacingApplicationForm = replacements.some(item => item.key === "application_form");
  const choosingApplicationReplacement = confirmReplacement && replacingApplicationForm;
  const selected = selections.filter(item => item.action !== "skip");
  const warnings = [...new Set([...(preview?.warnings ?? []), ...(batch?.warnings ?? [])].map(fileListMessage))];
  function change(key: ProjectFileKey, action: ProjectFileAction) {
    setActions(previous => ({...previous, [key]: action})); setConfirmReplacement(false);
  }
  function cancelReplacement() {
    returnToGenerate.current = true;
    setConfirmReplacement(false);
  }
  function submitApplicationReplacement(clickCount: number) {
    if (locked || !choosingApplicationReplacement || clickCount > 1) return;
    setConfirmReplacement(false);
    void model.submit(selections);
  }
  return <ProjectManagementDialog title="Generate project files" onCancel={onClose} className="project-files-dialog">
    <div className="project-files-body">
      {loading ? <p role="status">Checking files…</p> : null}
      {model.error ? <p role="alert">{model.error}</p> : null}
      {readonly ? <p role="alert">This project is read-only. File generation is unavailable.</p> : null}
      {preview?.blockers.map((text, i) => <p role="alert" key={i}>{fileListMessage(text)}</p>)}
      {batch ? <section className="project-files-progress" aria-label="File generation progress" aria-live="polite">
        <strong>{running ? "Generating files…" : recovering ? "Saved operation needs recovery" : batchSummary(batch)}</strong>
        {batch.message ? <p>{fileListMessage(batch.message)}</p> : null}
        {recovering ? <button type="button" className="secondary-action" disabled={loading || model.needsFileCheck || busy || readonly || !batch.can_resume || batch.status !== "interrupted"} onClick={() => void model.resume()}>Resume saved operation</button> : null}
        {running ? <p>You can close this dialog. Generation continues in the background.</p> : null}
      </section> : null}
      {warnings.length > 0 && <div className="project-files-progress project-files-status-warning" role="status">
        {warnings.map(message => <p key={message}>{message}</p>)}
      </div>}
      {preview ? <div className="project-files-list" aria-label="Project files">
        {preview.items.map(item => {
          const reviewedApplication = Boolean(item.application_review_required);
          const action = selections.find(selection => selection.key === item.key)?.action ?? "skip";
          const canSelect = (item.status === "ready" || item.status === "exists") && Boolean(item.source_token);
          const unavailable = locked || !canSelect;
          const location = relativeLocation(item.target_path);
          const stateId = `file-state-${item.key}`;
          // Once rechecked, current file conditions replace the batch's missing-input notice.
          const result = batch?.items.find(file => file.key === item.key && file.action !== "skip" &&
            !(checkedAfterBatch && file.status === "needs_input")) ??
            (item.key === "application_form" && item.status === "exists" && savedForm?.target_path === item.target_path
              ? savedForm : undefined);
          const state = fileState(item, canSelect, result, checkedAfterBatch, recovering);
          const replacing = !unavailable && action === "replace_with_backup";
          const statusLabel = replacing ? "Back up and replace" : state.label;
          const tone = replacing ? "warning" : state.tone;
          const backfill = result?.status === "completed" && result.target_path === item.target_path
            ? result.application_backfill : undefined;
          const details = result?.target_path === item.target_path ? result?.application_details : undefined;
          const verifyingSubmittedFile = details?.verification_source === "submitted_material";
          const pendingRecovery = verifyingSubmittedFile && result?.status !== "completed";
          const applicationIssues = ((result?.status === "failed" || result?.status === "needs_input" || pendingRecovery
            ? result?.application_issues ?? item.application_issues
            : backfill ? result?.application_issues : !result ? item.application_issues : undefined) ?? [])
            .map(issue => ({...issue, next_step: fileListMessage(issue.next_step)}));
          const hasApplicationIssues = applicationIssues.length > 0;
          const message = hasApplicationIssues && !verifyingSubmittedFile
            ? undefined : state.message;
          const guidance = !reviewedApplication && !hasApplicationIssues && !canSelect && item.message ? fileListMessage(item.message) : null;
          const needsInput = item.status !== "not_applicable" &&
            (!canSelect || result?.status === "needs_input");
          const showRefreshHint = !reviewedApplication && preview.status === "ready" && !readonly && needsInput &&
            ![message, guidance, ...applicationIssues.map(issue => issue.next_step)]
              .some(text => text?.includes(refreshFileListLabel));
          const fileWarnings = [...new Set([...item.warnings, ...(result?.warnings ?? [])].map(fileListMessage))];
          const showState = Boolean(statusLabel || message || guidance || showRefreshHint || fileWarnings.length || hasApplicationIssues || details);
          const existingDescriptionId = statusLabel ? undefined : `${stateId}-existing`;
          const descriptionIds = [existingDescriptionId, showState ? stateId : undefined].filter(Boolean).join(" ");
          return <section className="project-files-row" key={item.key}>
            {reviewedApplication ? <div className="project-files-choice"><span><strong>{item.label}</strong>{location && <small>{location}</small>}</span></div> :
            <label className="project-files-choice"><input type="checkbox" aria-label={item.label} aria-describedby={descriptionIds} checked={action !== "skip" && !(locked && state.tone === "success")} disabled={unavailable}
              onChange={event => change(item.key, event.target.checked ? item.status === "exists" ? "replace_with_backup" : "generate_missing" : "skip")} />
              <span><strong>{item.label}</strong>{location ? <small>{location}</small> : null}</span>
              {existingDescriptionId && <span id={existingDescriptionId} hidden>Existing file</span>}
            </label>}
            {(showState || item.key === "application_form") && <div className="project-files-state">
              <div id={stateId}>
                {statusLabel && <strong className={tone ? `project-files-status-${tone}` : undefined}>
                  {tone === "success" && <span aria-hidden="true">✓ </span>}
                  {statusLabel}
                </strong>}
                {message && (!reviewedApplication || result) && <p>{message}</p>}
                {guidance && guidance !== message && <p>{guidance}</p>}
                {details && <ApplicationFormResult details={details} />}
                {backfill && !details && <p>{backfill.updated} updated · {backfill.unchanged} already matched · {backfill.needs_review} to review</p>}
                {hasApplicationIssues && (backfill
                  ? <details><summary>{details ? `${backfill.needs_review} to review` : "Items to review"}</summary><ApplicationIssues issues={applicationIssues} /></details>
                  : <ApplicationIssues issues={applicationIssues} />)}
                {showRefreshHint && <p>After correcting this, choose {refreshFileListLabel}.</p>}
                {fileWarnings.map(warning => <p key={warning}>{warning}</p>)}
              </div>
              {reviewedApplication && !confirmReplacement && !reviewApplication && <div className="project-files-review-actions">
                <button ref={applicationReviewButton} className="ui-secondary-action" type="button" disabled={locked} onClick={() => {
                  setApplicationApproval(undefined); setReviewApplication(true);
                }}>{applicationApproval ? "Review again" : "Review Application Form"}</button>
                {applicationApproval && <>
                  <span>{applicationApproval.create ? "Creation confirmed" : `${applicationApproval.fields.length} updates selected`}</span>
                  <button className="ui-secondary-action" type="button" disabled={locked} onClick={() => setApplicationApproval(undefined)}>Remove from batch</button>
                </>}
              </div>}
            </div>}
          </section>;
        })}
      </div> : null}
      {reviewApplication && <ApplicationFormReviewPanel projectId={projectId} disabled={locked}
        sanitizeMessage={fileListMessage}
        onApprove={approval => {
          setApplicationApproval(approval);
          returnToApplicationReview.current = true;
          setReviewApplication(false);
        }}
        onCancel={() => {returnToApplicationReview.current = true; setReviewApplication(false);}} />}
      {confirmReplacement ? <section ref={replacementPanel} tabIndex={-1} className="project-files-replacement" aria-label="Confirm replacements">
        <strong>{choosingApplicationReplacement ? "Replace the existing Application Form?" : (
          <>Back up and replace {replacements.length} existing file{replacements.length === 1 ? "" : "s"}?</>
        )}</strong>
        <ul>{preview?.items.filter(item => replacements.some(selectedItem => selectedItem.key === item.key)).map(item => <li key={item.key}>{item.label} — {relativeLocation(item.target_path)}</li>)}</ul>
        {choosingApplicationReplacement ? <>
          <p>Apply the confirmed changes to the reviewed work file. Back up keeps the previous form in <code>History</code>.</p>
          {replacements.length > 1 && <p>Other selected replacements back up to <code>History</code>.</p>}
        </> : <>
          <p>Originals are backed up in a dated folder under <code>History</code> in the local project workspace.</p>
          <button type="button" disabled={locked} onClick={cancelReplacement}>Back to selection</button>
        </>}
      </section> : null}
    </div>
    <div className="project-files-actions" role="group" aria-label="File generation actions">
      {model.backupError && <p role="alert" className="project-files-backup-error project-files-status-error">{model.backupError}</p>}
      {!choosingApplicationReplacement && model.backupAvailable && <button type="button" className="ui-secondary-action project-files-backup"
        aria-disabled={model.openingBackup} onClick={() => void model.openBackup()}>Open backup</button>}
      <div className="project-files-main-actions">
        {!choosingApplicationReplacement && <>
          <button ref={closeButton} type="button" className="ui-secondary-action" onClick={onClose}>Close</button>
          <button type="button" className="ui-secondary-action" disabled={loading || busy || running} onClick={() => void model.refresh()}>{refreshFileListLabel}</button>
        </>}
        {choosingApplicationReplacement ? <>
          <button type="button" className="ui-secondary-action" onClick={cancelReplacement}>Cancel</button>
          <button type="button" className="ui-primary-action" disabled={locked}
            onClick={event => submitApplicationReplacement(event.detail)}>Back up</button>
        </> : <button ref={generateButton} type="button" className="ui-primary-action" disabled={locked || !selected.length} onClick={event => {
          if (replacements.length && !confirmReplacement) {setConfirmReplacement(true); return;}
          // The button stays under the pointer when it changes from generate to confirm.
          if (confirmReplacement && event.detail > 1) {
            replacementPanel.current?.focus();
            return;
          }
          setConfirmReplacement(false); void model.submit(selections);
        }}>{confirmReplacement ? "Confirm backup and generate" : "Generate selected files"}</button>}
      </div>
    </div>
  </ProjectManagementDialog>;
}
function ApplicationIssues({issues}: {
  issues: NonNullable<ProjectFileOperation["items"][number]["application_issues"]>;
}) {
  return <dl className="project-files-lab-fields">
    {issues.map(issue => <div key={`${issue.section ?? ""}/${issue.field}/${issue.row ?? ""}`}>
      <dt><strong>{[issue.section, issue.field, issue.row && `Row ${issue.row}`].filter(Boolean).join(" · ")}</strong></dt>
      <dd>
        <p>{issue.reason}</p>
        {issue.expected_value && <p>Expected value — {issue.expected_value}</p>}
        <p>{issue.next_step}</p>
      </dd>
    </div>)}
  </dl>;
}

function relativeLocation(value: string | null) {
  if (!value || /^[a-z]:|^[/\\]/i.test(value) || value.split(/[/\\]/).includes("..")) return null;
  return value;
}
function fileListMessage(value: string) {
  // Preview messages and saved results can still refer to the old button label.
  return safeMessage(value).replace(/\bchoose Refresh files\b/gi, `choose ${refreshFileListLabel}`);
}
export function safeMessage(value: string) {
  // Keep diagnostic identifiers, native stacks and local paths out of the operator guidance.
  return value.replace(/(?:[a-z]:[\\/]|\\\\)[^\n]*|Traceback[\s\S]*|\[(?:Windows error|Office HRESULT|Stage:|Diagnostic ID:)[\s\S]*/gi, "").trim() || "Review file conditions and try again.";
}
function batchSummary(batch: ProjectFileOperation) {
  const counts = batch.summary ?? {generated: 0, replaced: 0, skipped: 0, needs_input: 0, failed: 0};
  if (!batch.summary) {
    for (const item of batch.items) {
      if (item.status === "completed" && item.outcome) counts[item.outcome]++;
      else if (item.status === "failed" || item.status === "needs_input" || item.status === "skipped") counts[item.status]++;
    }
  }
  const labels = {generated: "generated", replaced: "replaced", skipped: "skipped", needs_input: "need input", failed: "failed"} as const;
  return (Object.keys(labels) as (keyof typeof labels)[]).filter(key => counts[key] > 0)
    .map(key => `${counts[key]} ${labels[key]}`).join(" · ") || "Batch completed";
}

function fileState(item: ProjectFilesPreview["items"][number], selectable: boolean,
  result: ProjectFileOperation["items"][number] | undefined, checkedAfterBatch: boolean, recovering: boolean
): {label?: string; tone?: "success" | "warning" | "error"; message?: string} {
  if (result?.status === "completed" && result.outcome && result.target_path === item.target_path
    && (!checkedAfterBatch || item.status === "exists")) {
    if (result.application_backfill?.needs_review) return {label: "Saved · partial backfill", tone: "warning"};
    if (result.outcome === "generated") return {label: "Generated", tone: "success"};
    return {label: result.action === "overwrite" ? "Overwritten" : "Replaced with backup", tone: "success"};
  }
  if (result?.status === "failed" || result?.status === "needs_input") {
    return {label: result.status === "failed" ? "Failed" : "Action needed", tone: result.status === "failed" ? "error" : "warning",
      message: result.message ? fileListMessage(result.message) : "Review the file requirements and refresh before trying again."};
  }
  if (result?.status === "published") {
    return {
      label: result.output_record_id ? "Output saved; cleanup pending" : "Output saved; registration pending",
      tone: recovering ? "warning" : undefined,
      message: recovering && result.message ? fileListMessage(result.message) : undefined,
    };
  }
  if (result?.status === "pending" || result?.status === "generating") {
    if (recovering) return {label: "Waiting for recovery", tone: "warning", message: result.message ? fileListMessage(result.message) : undefined};
    return {label: result.status === "pending" ? "Pending" : "Generating…"};
  }
  if (item.status === "not_applicable") return {label: "Not needed for this project"};
  if (item.status === "exists") return selectable ? {} : {label: "Existing file · cannot update", tone: "warning"};
  return selectable ? {label: "Ready to generate"} : {label: "Action needed", tone: "warning"};
}
