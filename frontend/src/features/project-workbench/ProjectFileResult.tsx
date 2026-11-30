import { UiIcon } from "../../components/common/UiIcon";
import type { ProjectFileOperation } from "../../api/client";
import { relativeLocation, safeMessage } from "./projectFilePresentation";

export function ProjectFileResult({operation}: {operation: ProjectFileOperation}) {
  const saved = operation.items.filter(item => item.status === "completed" && item.outcome);
  const skipped = operation.items.filter(item => item.status === "skipped");
  const issues = operation.items.filter(item => !saved.includes(item) && item.status !== "skipped");
  const skippedCount = operation.summary?.skipped ?? skipped.length;
  const mixed = saved.some(item => item.outcome === "generated") && saved.some(item => item.outcome === "replaced");
  return <>
    {issues.length > 0 && <section className="project-files-issues" aria-label="Files needing attention">
      <ul className="project-files-result-list">{issues.map(item => <li key={item.key}>
        <span><strong>{item.label}</strong>
          <small><strong>{item.status === "failed" ? "Failed" : "Needs input"}</strong> · {item.message
            ? safeMessage(item.message) : "Review the file requirements and check again."}</small>
        </span>
      </li>)}</ul>
    </section>}
    {operation.message && <p className="project-files-note">{safeMessage(operation.message)}</p>}
    {saved.length > 0 && <ul className="project-files-result-list" aria-label="Saved files">
      {saved.map(item => <li key={item.key}>
        <UiIcon name="file"/><span>{relativeLocation(item.target_path) ?? item.label}
          {(mixed || issues.length > 0) && <small>{item.outcome === "replaced" ? "Replaced with backup" : "Generated"}</small>}
          {relativeLocation(item.backup_path ?? null) && <small>Backup: {relativeLocation(item.backup_path ?? null)}</small>}
        </span>
      </li>)}
    </ul>}
    {skippedCount > 0 && <details className="project-files-skipped">
      <summary>{skippedCount} skipped</summary>
      <ul>{skipped.map(item => <li key={item.key}>{item.label}</li>)}</ul>
    </details>}
    {operation.warnings.map((warning, index) => <p className="project-files-note" key={index}>{safeMessage(warning)}</p>)}
  </>;
}

export function ProjectFileProgress({operation}: {operation: ProjectFileOperation}) {
  const interrupted = operation.status === "interrupted" || operation.status === "blocked";
  const finished = operation.items.filter(item => ["completed", "skipped", "failed", "needs_input"].includes(item.status));
  const active = operation.items.filter(item => item.status === "generating" || item.status === "published");
  return <section aria-label="File generation progress" aria-live="polite">
    {operation.items.length > 0 && <p>{finished.length} of {operation.items.length} processed</p>}
    {active.map(item => <p key={item.key}>{item.label} · {item.status === "published" ? "Saved, registration pending" : interrupted ? "Interrupted" : "Generating…"}
      {interrupted && item.message && <small> — {safeMessage(item.message)}</small>}</p>)}
    {operation.message && <p className="project-files-note">{safeMessage(operation.message)}</p>}
    {finished.filter(item => item.status === "failed" || item.status === "needs_input").map(item =>
      <p className="project-files-note" key={item.key}>{item.label} · {safeMessage(item.message || "Review file requirements.")}</p>)}
    {operation.warnings.map((warning, index) => <p className="project-files-note" key={index}>{safeMessage(warning)}</p>)}
  </section>;
}
