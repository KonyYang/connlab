import { useId, useState, type ReactNode } from "react";
import { inspectPublicSyncConflict, openPublicSyncBackups, type PublicFolderWorkflowItem } from "../../api/client";
import { ActionButton, IconButton } from "../../components/common/Actions";
import { UiIcon } from "../../components/common/UiIcon";
import type { PublicSyncPlan } from "./projectFolderTaskSelectors";

export function PublicSyncBackupHistory({ projectId, quiet = false }: { projectId: string; quiet?: boolean }) {
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function openHistory() {
    setOpening(true);
    setError(null);
    try {
      await openPublicSyncBackups(projectId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open local sync backups.");
    } finally {
      setOpening(false);
    }
  }

  return (
    <div className="sync-plan-history">
      <ActionButton size="compact" variant={quiet ? "quiet" : "secondary"} icon="folder-clock"
        busy={opening} onClick={() => void openHistory()}>Backup History</ActionButton>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

export function PublicSyncReview({ plan, busy, historyProjectId, onApply, onCancel, children }: {
  plan: PublicSyncPlan;
  busy: boolean;
  historyProjectId?: string;
  onApply: (paths: string[]) => void;
  onCancel: () => void;
  children?: ReactNode;
}) {
  const [selectedPaths, setSelectedPaths] = useState<string[]>([]);
  const newCount = plan.additions.length;
  const selectedCount = selectedPaths.length;
  const copyLabel = newCount > 0 ? `Copy ${newCount}` : "";
  const replaceLabel = selectedCount > 0 ? `Replace ${selectedCount}` : "";
  const applyLabel = selectedCount ? [copyLabel, replaceLabel].filter(Boolean).join(" & ")
    : newCount ? `${copyLabel} New ${newCount === 1 ? "File" : "Files"}` : "Apply Sync";
  const parts = plan.targetPath?.split(/[\\/]/).filter(Boolean) ?? [];
  const targetName = parts.at(-1);
  const year = parts.at(-2);
  const projectNumber = targetName?.match(/^DL-\d{4}-\d{2}-\d{3}(?:[A-Z][A-Z0-9]*)?(?=\s|$)/i)?.[0] ?? targetName;
  const fileNames = plan.replacements.map(item => displayFileName(item.relative_path).toLowerCase());

  function selectPath(path: string, checked: boolean) {
    setSelectedPaths(paths => checked ? [...paths, path] : paths.filter(item => item !== path));
  }

  return (
    <div className="sync-plan">
      <div className="sync-plan-content">
        {targetName && <p className="sync-plan-target" title={plan.targetPath ?? undefined}>
          <UiIcon name="folder" />
          <span>Public drive <span aria-hidden="true">›</span> Open
            {year && <> <span aria-hidden="true">›</span> {year}</>}
            {" "}<span aria-hidden="true">›</span> {projectNumber}
          </span>
        </p>}
        {newCount > 0 && <details className="sync-plan-additions">
          <summary><UiIcon name="chevron-down" />{newCount} new {newCount === 1 ? "file" : "files"} will be copied</summary>
          <ul>{plan.additions.map(path => <li key={path}>{path}</li>)}</ul>
        </details>}
        {plan.createsFolder && <p className="sync-plan-note">The Open project folder will be created.</p>}
        {plan.replacements.length > 0 && <section className="sync-plan-changes" aria-label="Changed files">
          <h3>Which public files should be replaced?</h3>
          <ul>
            {plan.replacements.map((item, index) => <SyncReplacementRow key={item.relative_path} projectId={plan.projectId}
              item={item} showLocation={fileNames.indexOf(fileNames[index]) !== fileNames.lastIndexOf(fileNames[index])}
              busy={busy} checked={selectedPaths.includes(item.relative_path)} onChange={selectPath} />)}
          </ul>
          <p className="sync-plan-backup"><UiIcon name="lock" />
            <span>Previous versions are backed up locally in <strong>History\Sync backups</strong>.</span>
          </p>
        </section>}
        {children}
      </div>
      <div className="sync-plan-actions">
        {historyProjectId && <PublicSyncBackupHistory projectId={historyProjectId} quiet />}
        <div className="sync-plan-execute">
          <ActionButton size="compact" disabled={busy} data-folder-dialog-dismiss onClick={onCancel}>Cancel</ActionButton>
          <ActionButton size="compact" variant="primary" busy={busy}
            disabled={!selectedCount && !newCount && !plan.createsFolder}
            onClick={() => onApply(selectedPaths)}>{applyLabel}</ActionButton>
        </div>
      </div>
    </div>
  );
}

type ComparisonVersion = "local_file" | "public_file";

const descriptions = {
  local_only: "Only the local copy changed.",
  public_only: "The public copy changed.",
  both_changed: "Both copies changed.",
  unknown: "No verified common version.",
};

function SyncReplacementRow({ projectId, item, showLocation, busy, checked, onChange }: {
  projectId: string;
  item: PublicFolderWorkflowItem;
  showLocation: boolean;
  busy: boolean;
  checked: boolean;
  onChange: (path: string, checked: boolean) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [opened, setOpened] = useState<Partial<Record<ComparisonVersion, string>>>({});
  const [opening, setOpening] = useState<ComparisonVersion | null>(null);
  const [error, setError] = useState<string | null>(null);
  const comparisonId = useId();
  const path = item.relative_path;
  const name = displayFileName(path);
  const sheet = /\.(?:xlsx?|xlsm|csv)$/i.test(name);
  const comparisonRequired = item.reason === "content_differs";
  const readyToReplace = !comparisonRequired || (opened.local_file !== undefined && opened.public_file !== undefined);
  const description = descriptions[item.change_kind ?? "unknown"];

  async function openVersion(version: ComparisonVersion) {
    setError(null);
    setOpening(version);
    try {
      const result = await inspectPublicSyncConflict(projectId, path, version);
      setOpened(versions => ({ ...versions, [version]: result.message }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open this version.");
    } finally {
      setOpening(null);
    }
  }

  return (
    <li className="sync-plan-change" data-selected={checked}>
      <span className={sheet ? "sync-plan-file-icon is-sheet" : "sync-plan-file-icon"}>
        <UiIcon name={sheet ? "sheet" : /\.(?:png|jpe?g|tiff?|bmp)$/i.test(name) ? "image" : "file"} />
      </span>
      <div className="sync-plan-file">
        <strong title={path}>{name}</strong>
        {showLocation && <small>{path}</small>}
        <div className="sync-plan-caption">
          <span className={comparisonRequired ? "sync-plan-warning" : undefined}>
            {comparisonRequired && <UiIcon name="warning" />}{description}
          </span>
          {comparisonRequired && <button type="button" className="sync-plan-link"
            aria-controls={comparisonId} aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>
            {expanded ? "Hide comparison" : readyToReplace ? "Compare copies" : "Compare first"}
          </button>}
        </div>
      </div>
      <label className="sync-plan-replace" title={!readyToReplace ? "Open both copies before replacing." : undefined}>
        <input type="checkbox" aria-label={`Replace ${path}`} checked={checked}
          disabled={busy || !readyToReplace || opening !== null}
          onChange={event => onChange(path, event.currentTarget.checked)} />
        <span>Replace</span>
      </label>
      {comparisonRequired && <div id={comparisonId} className="sync-plan-compare" hidden={!expanded}>
        <div>
          <strong>Local copy</strong>
          <p>{displayFileDetails(item.local_modified_at, item.local_size_bytes)}</p>
          <button type="button" className="sync-plan-link" disabled={busy || opening !== null}
            onClick={() => void openVersion("local_file")}>Open local file</button>
        </div>
        <div>
          <strong>Public copy</strong>
          <p>{displayFileDetails(item.public_modified_at, item.public_size_bytes)}</p>
          <button type="button" className="sync-plan-link" disabled={busy || opening !== null}
            onClick={() => void openVersion("public_file")}>Open public file</button>
        </div>
        <div className="sync-plan-compare-feedback" aria-live="polite">
          {!readyToReplace && <small>Open both copies to enable Replace.</small>}
          {opening && <small>Opening…</small>}
          {[...new Set(Object.values(opened))].filter(Boolean).map(message => <small key={message}>{message}</small>)}
          {error && <p role="alert">{error}</p>}
        </div>
      </div>}
    </li>
  );
}

function displayFileName(path: string): string {
  return path.split(/[\\/]/).at(-1) || path;
}

const displayDate = new Intl.DateTimeFormat("en", {
  year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const displayNumber = new Intl.NumberFormat("en", { maximumFractionDigits: 1 });

function displayFileDetails(modified: string | null | undefined, size: number | null | undefined): string {
  const date = modified ? new Date(modified) : null;
  const timeLabel = date && !Number.isNaN(date.getTime()) ? displayDate.format(date) : "Modified time unavailable";
  const sizeLabel = typeof size !== "number" ? "Size unavailable" : size < 1024 ? `${size} B`
    : size < 1024 ** 2 ? `${displayNumber.format(size / 1024)} KB` : `${displayNumber.format(size / 1024 ** 2)} MB`;
  return `${timeLabel} · ${sizeLabel}`;
}

export function SyncPlanClose({ busy, onCancel }: { busy: boolean; onCancel: () => void }) {
  return <IconButton className="sync-plan-close" label="Close" icon="close" variant="quiet"
    disabled={busy} data-dialog-initial-focus onClick={onCancel} />;
}
