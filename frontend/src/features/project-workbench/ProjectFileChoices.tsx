import type { ProjectFileKey, ProjectFileOperation, ProjectFilesPreview } from "../../api/client";
import { relativeLocation, safeMessage } from "./projectFilePresentation";

type FileItem = ProjectFilesPreview["items"][number];
type BatchItem = ProjectFileOperation["items"][number];
type ChoiceProps = {
  items: FileItem[];
  selectedKeys: ReadonlySet<ProjectFileKey>;
  activity: ProjectFileOperation | null;
  awaitingFileCheck: boolean;
  locked: boolean;
  onSelect: (key: ProjectFileKey, checked: boolean) => void;
  onReplace: (key: ProjectFileKey) => void;
};

function LabFields({fields}: {fields: Record<string, string>}) {
  return <details className="project-files-lab-fields">
    <summary>View lab fields</summary>
    <dl>{Object.entries(fields).map(([label, value]) =>
      <div key={label}>
        <dt>{label}</dt>
        <dd>{value || (label === "Estimated Completion Date"
          ? "Confirm plan dates in Matrix Editor."
          : "Complete and confirm Basic Information.")}</dd>
      </div>
    )}</dl>
  </details>;
}

function FileStatus({item, batch, operationStatus, showSaved}: {
  item: FileItem; batch?: BatchItem; operationStatus?: ProjectFileOperation["status"]; showSaved: boolean;
}) {
  if (batch && batch.action !== "skip") {
    if (batch.status === "failed" || batch.status === "needs_input") {
      return <span className={batch.status === "failed" ? "project-files-row-error" : "project-files-note"}>
        <strong>{batch.status === "failed" ? "Failed" : "Needs input"}</strong>
        {batch.message && <> · <span>{safeMessage(batch.message)}</span></>}
      </span>;
    }
    if (batch.status === "published") return <>Saved, registration pending</>;
    if (batch.status === "generating" || batch.status === "pending") {
      if (operationStatus === "interrupted" || operationStatus === "blocked") return <span className="project-files-note">
        {batch.message ? safeMessage(batch.message) : "Waiting for recovery"}
      </span>;
      return <>{batch.status === "generating" ? "Generating…" : "Queued"}</>;
    }
    if (showSaved) {
      const backup = relativeLocation(batch.backup_path ?? null);
      return <span className="project-files-saved">
        <span aria-hidden="true">✓ </span><span>{batch.outcome === "replaced" ? "Replaced with backup" : "Generated"}</span>
        {backup && <small>Backup: {backup}</small>}
      </span>;
    }
  }
  if (item.status === "not_applicable") return <span className="project-files-muted"
    title={item.message ? safeMessage(item.message) : undefined}>Not required for this project</span>;
  if (item.status === "exists") return <span className="project-files-muted">Already exists</span>;
  if (item.status === "ready" && item.source_token) return <>Ready to generate</>;
  return <span className="project-files-note">
    {item.message ? safeMessage(item.message) : "Check the required inputs, then refresh."}
  </span>;
}

function FileRow({item, batch, activity, awaitingFileCheck, selectedKeys, locked, onSelect, onReplace}:
  {item: FileItem; batch?: BatchItem} & Omit<ChoiceProps, "items">) {
  // Until the next successful file check, the receipt is newer than the displayed preview.
  const showSaved = batch?.status === "completed" && batch.action !== "skip" && Boolean(batch.outcome) &&
    batch.target_path === item.target_path && (awaitingFileCheck || item.status === "exists");
  const selectable = !showSaved && item.status === "ready" && Boolean(item.source_token);
  const replaceable = item.status === "exists" && Boolean(item.source_token);
  const location = relativeLocation(item.target_path);
  const warnings = item.warnings.map(safeMessage);
  const hasIssue = batch?.status === "failed" || batch?.status === "needs_input";
  if (item.message && (item.status === "exists" && !replaceable || item.status === "blocked" && hasIssue)) {
    const reason = safeMessage(item.message);
    if ((!batch?.message || reason !== safeMessage(batch.message)) && !warnings.includes(reason)) warnings.unshift(reason);
  }
  return <tr>
    <th scope="row" title={location ?? undefined}>
      {selectable ? <label className="project-files-choice">
        <input type="checkbox" checked={selectedKeys.has(item.key)} disabled={locked}
          onChange={event => onSelect(item.key, event.target.checked)}/>
        <span>{item.label}</span>
      </label> : <span className="project-files-name">{item.label}</span>}
    </th>
    <td>
      <div className="project-files-row-content">
        <span><FileStatus item={item} batch={batch} operationStatus={activity?.status} showSaved={showSaved}/></span>
        {replaceable && <button type="button" className="project-files-replace" disabled={locked}
          aria-label={`Replace ${item.label}`} onClick={() => onReplace(item.key)}>Replace…</button>}
      </div>
      {warnings.map((text, index) => <p className="project-files-note" key={index}>{text}</p>)}
      {item.application_fields && Object.keys(item.application_fields).length > 0 && <LabFields fields={item.application_fields}/>}
    </td>
  </tr>;
}

export function ProjectFileChoices({items, ...props}: ChoiceProps) {
  if (!items.length) return <p className="project-files-muted">No project files are available.</p>;
  return <table className="project-files-table" aria-label="Project files">
    <thead><tr><th scope="col">File</th><th scope="col">Status</th></tr></thead>
    <tbody>{items.map(item => <FileRow key={item.key} item={item}
      batch={props.activity?.items.find(batch => batch.key === item.key)} {...props}/>)}</tbody>
  </table>;
}
