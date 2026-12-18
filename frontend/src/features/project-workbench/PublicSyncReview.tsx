import { useState } from "react";
import { inspectPublicSyncConflict, openPublicSyncBackups } from "../../api/client";
import { ActionButton } from "../../components/common/Actions";
import type { PublicSyncPlan } from "./projectFolderTaskSelectors";

export function PublicSyncBackupHistory({ projectId }: { projectId: string }) {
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
      <ActionButton size="compact" icon="folder" busy={opening} onClick={() => void openHistory()}>
        Backup History
      </ActionButton>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

export function PublicSyncReview({ plan, busy, onApply, onCancel }: {
  plan: PublicSyncPlan;
  busy: boolean;
  onApply: (paths: string[]) => void;
  onCancel: () => void;
}) {
  const [selectedPaths, setSelectedPaths] = useState<string[]>([]);
  const newCount = plan.additions.length;
  const selectedCount = selectedPaths.length;
  const copyLabel = newCount > 0 ? `Copy ${newCount} new` : "";
  const replaceLabel = selectedCount > 0 ? `Replace ${selectedCount}` : "";
  const applyLabel = [copyLabel, replaceLabel].filter(Boolean).join(" and ") || "Apply Sync";
  const targetName = plan.targetPath?.split(/[\\/]/).filter(Boolean).at(-1);

  function selectPath(path: string, checked: boolean) {
    setSelectedPaths(paths => checked ? [...paths, path] : paths.filter(item => item !== path));
  }

  return (
    <div className="sync-plan">
      {targetName && <p className="sync-plan-target" title={plan.targetPath ?? undefined}>
        Open <span aria-hidden="true">›</span> {targetName}
      </p>}
      {plan.createsFolder && <p>The Open project folder will be created.</p>}
      {newCount > 0 && <details>
        <summary>{newCount} new {newCount === 1 ? "file" : "files"}</summary>
        <ul>{plan.additions.map(path => <li key={path}>{path}</li>)}</ul>
      </details>}
      {plan.replacements.length > 0 && <section className="sync-plan-changes" aria-label="Changed files">
        <p><strong>{plan.replacements.length} changed {plan.replacements.length === 1 ? "file" : "files"}</strong></p>
        <p>Select the files to replace. Unselected public versions are kept.</p>
        <ul>
          {plan.replacements.map(item => <SyncReplacementRow key={item.relative_path} projectId={plan.projectId}
            path={item.relative_path} comparisonRequired={item.reason === "content_differs"} busy={busy}
            checked={selectedPaths.includes(item.relative_path)} onChange={selectPath} />)}
        </ul>
        <p>Previous public versions go to local <strong>History\Sync backups</strong>.</p>
      </section>}
      <div className="sync-plan-actions">
        <ActionButton size="compact" disabled={busy} data-folder-dialog-dismiss onClick={onCancel}>Cancel</ActionButton>
        <ActionButton size="compact" variant="primary" busy={busy}
          disabled={!selectedCount && !newCount && !plan.createsFolder}
          onClick={() => onApply(selectedPaths)}>{applyLabel}</ActionButton>
      </div>
    </div>
  );
}

type ComparisonVersion = "local_file" | "public_file";

function SyncReplacementRow({ projectId, path, comparisonRequired, busy, checked, onChange }: {
  projectId: string;
  path: string;
  comparisonRequired: boolean;
  busy: boolean;
  checked: boolean;
  onChange: (path: string, checked: boolean) => void;
}) {
  const [opened, setOpened] = useState<Partial<Record<ComparisonVersion, string>>>({});
  const [opening, setOpening] = useState<ComparisonVersion | null>(null);
  const [error, setError] = useState<string | null>(null);
  const readyToReplace = !comparisonRequired || (opened.local_file !== undefined && opened.public_file !== undefined);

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
    <li className="sync-plan-change">
      <div className="sync-plan-file">
        <strong>{path}</strong>
        <label className="sync-plan-replace">
          <input type="checkbox" aria-label={`Replace ${path}`} checked={checked}
            disabled={busy || !readyToReplace || opening !== null}
            onChange={event => onChange(path, event.currentTarget.checked)} />
          Replace
        </label>
      </div>
      <details>
        <summary>{comparisonRequired && !readyToReplace ? "Compare before replacing" : "Compare versions"}</summary>
        {comparisonRequired && !readyToReplace && <small>View both copies before selecting Replace.</small>}
        <div className="sync-plan-compare">
          <ActionButton size="compact" disabled={busy || opening !== null} busy={opening === "local_file"}
            onClick={() => void openVersion("local_file")}>View local copy</ActionButton>
          <ActionButton size="compact" disabled={busy || opening !== null} busy={opening === "public_file"}
            onClick={() => void openVersion("public_file")}>View public copy</ActionButton>
        </div>
        {[...new Set(Object.values(opened))].filter(Boolean).map(message => <small key={message}>{message}</small>)}
        {error && <p role="alert">{error}</p>}
      </details>
    </li>
  );
}
