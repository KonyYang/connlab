import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { previewProjectFiles, type ProjectFilesPreview } from "../../api/client";
import { ProjectFilesDialog } from "./ProjectFilesDialog";
import { safeMessage } from "./projectFilePresentation";

type FileCheck =
  | {state: "idle" | "checking" | "slow"}
  | {state: "error"; reason: string}
  | {state: "review"; preview: ProjectFilesPreview};

export function ProjectFilesAction({projectId, projectNumber, disabled, readonly, title}: {
  projectId: string; projectNumber?: string | null; disabled: boolean; readonly: boolean; title?: string;
}) {
  const [check, setCheck] = useState<FileCheck>({state: "idle"});
  const pending = useRef<symbol | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const returnFocus = useRef(false);
  const checking = check.state === "checking" || check.state === "slow";

  useLayoutEffect(() => {
    if (disabled) setCheck(previous => previous.state === "review" ? previous : {state: "idle"});
    // A folder refresh, project switch or navigation can invalidate an outstanding check.
    return () => { pending.current = null; };
  }, [disabled, projectId]);
  useEffect(() => {
    if (check.state !== "checking") return;
    const request = pending.current;
    const timer = setTimeout(() => {
      if (request && pending.current === request) setCheck({state: "slow"});
    }, 250);
    return () => clearTimeout(timer);
  }, [check.state]);
  useEffect(() => {
    if (check.state === "idle" && returnFocus.current) {
      returnFocus.current = false;
      trigger.current?.focus();
    }
  }, [check.state]);

  async function checkFiles() {
    if (disabled || pending.current) return;
    const request = Symbol();
    pending.current = request;
    setCheck({state: "checking"});
    try {
      const preview = await previewProjectFiles(projectId);
      if (pending.current !== request) return;
      if (preview.project_id !== projectId) {
        setCheck({state: "error", reason: "The file list belongs to another project. Check this project again."});
      } else if (preview.status === "blocked" && (!preview.operation || preview.operation.status === "completed")) {
        setCheck({state: "error", reason: preview.blockers.map(safeMessage).join(" ") || "Review the project folder before generating files."});
      } else {
        setCheck({state: "review", preview});
      }
    } catch (error) {
      if (pending.current === request) setCheck({state: "error", reason: checkFailureReason(error)});
    } finally {
      if (pending.current === request) pending.current = null;
    }
  }

  return <>
    <button ref={trigger} className="runtime-console-folder-header-action" type="button" title={title}
      disabled={disabled || checking} aria-busy={checking} aria-haspopup="dialog" onClick={checkFiles}>
      {check.state === "slow" ? "Checking…" : "Generate files"}
    </button>
    {check.state === "error" && <div className="project-files-check-error">
      <span role="alert">{check.reason}</span>
      <button type="button" className="runtime-console-folder-header-action" onClick={checkFiles} disabled={disabled}>Retry</button>
    </div>}
    {check.state === "review" && <ProjectFilesDialog projectId={projectId} projectNumber={projectNumber} initialPreview={check.preview}
      readonly={readonly} onClose={() => { returnFocus.current = true; setCheck({state: "idle"}); }} />}
  </>;
}

function checkFailureReason(error: unknown) {
  if (error instanceof TypeError) return "Could not reach ConnLab. Check the connection and retry.";
  if (error instanceof Error && error.message && !/^\s*[<[{]|traceback|\n\s+at /i.test(error.message)) {
    return safeMessage(error.message);
  }
  return "ConnLab could not read the project file list. Try checking again.";
}
