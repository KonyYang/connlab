import { useEffect, useRef, useState } from "react";
import type { ProjectFileKey, ProjectFileSelection, ProjectFilesPreview } from "../../api/client";
import { UiIcon } from "../../components/common/UiIcon";
import { ProjectManagementDialog } from "../projects-registry/ProjectRegistryManagementDialog";
import { ProjectFileChoices } from "./ProjectFileChoices";
import { ProjectFileResult } from "./ProjectFileResult";
import { completedTitle, relativeLocation, safeMessage } from "./projectFilePresentation";
import { useProjectFiles } from "./useProjectFiles";
import "./ProjectFilesDialog.css";

type Props = {
  projectId: string; projectNumber?: string | null; initialPreview?: ProjectFilesPreview;
  readonly?: boolean; onClose: () => void;
};

export function ProjectFilesDialog(props: Props) {
  return <ProjectFilesReview key={props.projectId} {...props}/>;
}

function ProjectFilesReview({projectId, projectNumber, initialPreview, readonly = false, onClose}: Props) {
  const model = useProjectFiles(projectId, initialPreview);
  const {preview, operation, result, running, loading, busy} = model;
  const [selections, setSelections] = useState<Partial<Record<ProjectFileKey, boolean>>>({});
  const [replacement, setReplacement] = useState<{preview: ProjectFilesPreview; key: ProjectFileKey} | null>(null);
  const items = preview?.items ?? [];
  const selectedKeys = new Set(items.filter(item => item.status === "ready" && item.source_token &&
    (selections[item.key] ?? (item.default_action === "generate_missing"))).map(item => item.key));
  const target = replacement && replacement.preview === preview
    ? items.find(item => item.key === replacement.key && item.status === "exists" && item.source_token)
    : undefined;
  const activeBatch = operation && operation.status !== "completed" ? operation : null;
  const recovering = Boolean(activeBatch && !running);
  const locked = readonly || model.checkFailed || loading || busy || Boolean(activeBatch) || preview?.status !== "ready";
  const receipt = result && (!operation || operation.operation_id === result.operation_id) ? result : null;
  const activity = activeBatch ?? receipt;
  const history = !receipt && operation?.status === "completed" ? operation : null;
  const safeAction = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const button = safeAction.current;
    const dialog = button?.closest('[role="dialog"]');
    if (button && dialog && (target || !dialog.contains(document.activeElement) || document.activeElement?.matches(":disabled"))) {
      button.focus();
    }
  }, [target, locked, loading, busy, preview]);

  useEffect(() => {
    if (!target) return;
    // A rapid second click may land on the backdrop after the confirmation is shown.
    const backdrop = safeAction.current?.closest('[role="dialog"]')?.parentElement;
    function keepConfirmationFocus(event: MouseEvent) {
      if (event.target === backdrop) event.preventDefault();
    }
    backdrop?.addEventListener("mousedown", keepConfirmationFocus);
    return () => backdrop?.removeEventListener("mousedown", keepConfirmationFocus);
  }, [target]);

  function submit() {
    if (locked || (!target && !selectedKeys.size)) return;
    const choices: ProjectFileSelection[] = items.map(item => {
      let action: ProjectFileSelection["action"] = "skip";
      if (target) {
        if (item.key === target.key) action = "replace_with_backup";
      } else if (selectedKeys.has(item.key)) {
        action = "generate_missing";
      }
      return {key: item.key, source_token: item.source_token, action};
    });
    setReplacement(null);
    void model.submit(choices);
  }
  function cancel() {
    if (target) setReplacement(null);
    else onClose();
  }

  const showReceipt = receipt && !activeBatch && !loading && !busy;
  const needsAttention = receipt?.outcome === "partial" || receipt?.items.some(item => item.status === "failed" || item.status === "needs_input");
  const footerStatus = running ? "Generating files…" : recovering ? "Saved operation needs recovery"
    : busy ? "Starting generation…" : loading ? "Checking files…" : receipt ? completedTitle(receipt) : `${selectedKeys.size} selected`;
  return <ProjectManagementDialog title={target ? "Back up and replace 1 file?" : "Generate project files"}
    onCancel={cancel} className={`project-files-dialog${target ? " is-confirming" : ""}`}>
    {!target && <div className="project-files-toolbar"><button type="button" disabled={loading || busy || running}
      onClick={() => void model.refresh(true)}><UiIcon name="refresh"/>Refresh</button></div>}
    <div className="project-files-body">
      {model.error && <p role="alert">{model.error}</p>}
      {readonly && <p role="alert">This project is read-only. File generation is unavailable.</p>}
      {preview?.blockers.map((text, index) => <p role="alert" key={index}>{safeMessage(text)}</p>)}
      {target ? <>
        {projectNumber && <p className="project-files-muted">{projectNumber}</p>}
        <p>The current file will be saved to History before replacement.</p>
        <ul className="project-files-result-list"><li><UiIcon name="file"/><span><strong>{target.label}</strong>
          <small>{relativeLocation(target.target_path)}</small></span></li></ul>
      </> : <>
        {preview && <ProjectFileChoices items={items} selectedKeys={selectedKeys} locked={locked} activity={activity}
          awaitingFileCheck={Boolean(activeBatch) || model.receiptAwaitingCheck}
          onSelect={(key, checked) => setSelections(previous => ({...previous, [key]: checked}))}
          onReplace={key => setReplacement({preview, key})}/>}
        {activity?.message && <p className="project-files-note">{safeMessage(activity.message)}</p>}
        {[...new Set([...(preview?.warnings ?? []), ...(activity?.warnings ?? [])])].map(text =>
          <p className="project-files-note" key={text}>{safeMessage(text)}</p>)}
        {model.latestRunNotice && <p role="status">Check the latest saved run before starting another batch.</p>}
        {history && <details className="project-files-history" open={model.latestRunNotice}>
          <summary>Last run</summary><strong>{completedTitle(history)}</strong>
          <ProjectFileResult operation={history}/>
        </details>}
      </>}
    </div>
    <div className="project-files-footer project-management-dialog-actions">
      {!target && <span className={`project-files-summary${showReceipt ? needsAttention ? " is-warning" : " is-success" : ""}`}
        role="status">{footerStatus}</span>}
      <button ref={safeAction} type="button" data-dialog-initial-focus className="secondary-action" onClick={cancel}>
        {target ? "Back to selection" : "Close"}
      </button>
      {recovering ? <button type="button" className="primary-action"
        disabled={busy || loading || model.checkFailed || readonly || !activeBatch?.can_resume || activeBatch.status !== "interrupted"}
        onClick={() => void model.resume()}>Resume saved operation</button>
        : <button key={target ? "replace" : "generate"} type="button" className="primary-action"
            disabled={locked || (!target && !selectedKeys.size)}
            onClick={event => { if (!target || event.detail < 2) submit(); }}>
            {target ? "Back up and replace" : "Generate selected files"}
          </button>}
    </div>
  </ProjectManagementDialog>;
}
