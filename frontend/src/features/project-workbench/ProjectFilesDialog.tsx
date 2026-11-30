import { useEffect, useRef, useState } from "react";
import type { ProjectFileAction, ProjectFileKey, ProjectFilesPreview } from "../../api/client";
import { UiIcon } from "../../components/common/UiIcon";
import { ProjectManagementDialog } from "../projects-registry/ProjectRegistryManagementDialog";
import { ProjectFileChoices } from "./ProjectFileChoices";
import { ProjectFileProgress, ProjectFileResult } from "./ProjectFileResult";
import { completedTitle, filesLabel, relativeLocation, safeMessage } from "./projectFilePresentation";
import { useProjectFiles } from "./useProjectFiles";
import "./ProjectFilesDialog.css";

type Props = {
  projectId: string; projectNumber?: string | null; initialPreview?: ProjectFilesPreview;
  readonly?: boolean; onClose: () => void;
};

export function ProjectFilesDialog({projectId, projectNumber, initialPreview, readonly = false, onClose}: Props) {
  const model = useProjectFiles(projectId, initialPreview);
  const {preview, operation, result, running, loading, busy} = model;
  const [edits, setEdits] = useState<{preview: ProjectFilesPreview; actions: Partial<Record<ProjectFileKey, ProjectFileAction>>}>();
  const [confirming, setConfirming] = useState<ProjectFilesPreview | null>(null);
  // Approval and selections refer to the same set of file facts, including source tokens.
  const actions: Partial<Record<ProjectFileKey, ProjectFileAction>> = edits && edits.preview === preview ? edits.actions : Object.fromEntries((preview?.items ?? [])
    .map(item => [item.key, item.status === "ready" && item.default_action === "generate_missing" && item.source_token ? "generate_missing" : "skip"]));
  const choices = (preview?.items ?? []).map(item => ({
    key: item.key, source_token: item.source_token, action: actions[item.key] ?? ("skip" as const),
  }));
  const selected = choices.filter(choice => choice.action !== "skip");
  const replacements = (preview?.items ?? []).filter(item => actions[item.key] === "replace_with_backup");
  const additions = selected.length - replacements.length;
  const recovering = Boolean(operation && operation.status !== "completed" && !running);
  const activeBatch = running || recovering;
  const locked = loading || busy || activeBatch || readonly || preview?.status !== "ready";
  const view = activeBatch ? "progress" : result ? "result" : busy ? "starting" : preview && confirming === preview ? "confirm" : "select";
  const title = view === "result" && result ? completedTitle(result)
    : view === "starting" ? "Starting generation…"
    : view === "progress" ? (running ? "Generating files…" : "Saved operation needs recovery")
    : view === "confirm" ? "Back up and replace " + filesLabel(replacements.length) + "?"
    : "Generate project files";
  const safeAction = useRef<HTMLButtonElement>(null);
  const previousView = useRef(view);
  useEffect(() => {
    const button = safeAction.current;
    const dialog = button?.closest('[role="dialog"]');
    if (button && dialog && ((view === "confirm" && previousView.current !== view) ||
      !dialog.contains(document.activeElement) || document.activeElement?.matches(":disabled"))) button.focus();
    previousView.current = view;
  }, [view, locked, loading, busy, preview]);
  useEffect(() => {
    if (view !== "confirm") return;
    const backdrop = safeAction.current?.closest('[role="dialog"]')?.parentElement;
    // The shorter confirmation can put the backdrop under the second click of
    // a double-click. Keep the safe return button focused for Enter and Escape.
    function keepConfirmationFocus(event: MouseEvent) {
      if (event.target === backdrop) event.preventDefault();
    }
    backdrop?.addEventListener("mousedown", keepConfirmationFocus);
    return () => backdrop?.removeEventListener("mousedown", keepConfirmationFocus);
  }, [view]);
  function change(key: ProjectFileKey, action: ProjectFileAction) {
    if (preview) setEdits({preview, actions: {...actions, [key]: action}});
    setConfirming(null);
  }
  function generate() {
    if (locked || !selected.length) return;
    if (replacements.length && confirming !== preview) { setConfirming(preview); return; }
    setConfirming(null);
    void model.submit(choices);
  }
  function cancel() {
    if (view === "confirm") setConfirming(null);
    else onClose();
  }
  return <ProjectManagementDialog title={title} onCancel={cancel}
    className={`project-files-dialog ${view === "result" ? (title === "Generation needs attention" ? "is-result is-partial" : "is-result") : view === "confirm" ? "is-confirming" : ""}`}>
    {(view === "select" || (view === "progress" && recovering)) && <div className="project-files-toolbar"><button type="button" disabled={loading || busy}
      onClick={() => void model.refresh()}><UiIcon name="refresh"/>Refresh</button></div>}
    <div className="project-files-body" key={view}>
      {view !== "select" && projectNumber && <p className="project-files-muted">{projectNumber}</p>}
      {model.error && <p role="alert">{model.error}</p>}
      {view !== "result" && <>
        {readonly && <p role="alert">This project is read-only. File generation is unavailable.</p>}
        {preview?.blockers.map((text, index) => <p role="alert" key={index}>{safeMessage(text)}</p>)}
      </>}
      {view === "select" && <>
        {loading && <p role="status">Checking files…</p>}
        {preview && <ProjectFileChoices items={preview.items} actions={actions} locked={locked} onChange={change}/>}
        {preview?.warnings.map((text, index) => <p className="project-files-note" key={index}>{safeMessage(text)}</p>)}
        {model.latestRunNotice && <p role="status">Check the latest saved run before starting another batch.</p>}
        {operation?.status === "completed" && <details className="project-files-history" open={model.latestRunNotice}>
          <summary>Last run</summary><strong>{completedTitle(operation)}</strong>
          <ProjectFileResult operation={operation}/>
        </details>}
      </>}
      {view === "confirm" && <>
        <p>The current {replacements.length === 1 ? "file will be saved" : "files will be saved"} to History before replacement.</p>
        <ul className="project-files-result-list">{replacements.map(item => <li key={item.key}>
          <UiIcon name="file"/><span><strong>{item.label}</strong><small>{relativeLocation(item.target_path)}</small></span>
        </li>)}</ul>
        {additions > 0 && <p className="project-files-muted">This batch will also generate {filesLabel(additions)}.</p>}
      </>}
      {view === "progress" && operation && <>
        <ProjectFileProgress operation={operation}/>
        {running && <p className="project-files-muted">You can close this dialog. Generation continues in the background.</p>}
      </>}
      {view === "result" && result && <ProjectFileResult operation={result}/>}
    </div>
    <div className="project-files-footer project-management-dialog-actions">
      {view === "select" && <span>{selected.length} selected</span>}
      {view === "result" && <button type="button" className="secondary-action" disabled={busy || loading}
        onClick={model.chooseMore}>Choose more files</button>}
      <button ref={safeAction} type="button" data-dialog-initial-focus className={view === "result" ? "primary-action" : "secondary-action"} onClick={cancel}>
        {view === "select" ? "Cancel" : view === "result" ? "Done" : view === "confirm" ? "Back to selection" : "Close"}
      </button>
      {(view === "select" || view === "confirm") && <button key={view} type="button" className="primary-action" disabled={locked || !selected.length}
        onClick={event => { if (view !== "confirm" || event.detail < 2) generate(); }}>
        {view === "select" ? "Generate " + filesLabel(selected.length) : additions ? "Back up and replace, then generate" : "Back up and replace"}
      </button>}
      {view === "progress" && recovering && <button type="button" className="primary-action"
        disabled={busy || loading || readonly || !operation?.can_resume || operation.status !== "interrupted"} onClick={() => void model.resume()}>Resume saved operation</button>}
    </div>
  </ProjectManagementDialog>;
}
