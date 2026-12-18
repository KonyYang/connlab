import { useEffect, useState } from "react";
import { previewPublicClosedArchive, recoverPublicClosedArchive, type PublicClosedArchiveReview } from "../../api/client";
import { ActionButton } from "../../components/common/Actions";
import { ProjectManagementDialog } from "../projects-registry/ProjectRegistryManagementDialog";
import { openProjectFolderAfterAction } from "./ProjectFolderRowHeading";

export function PublicClosedArchiveDialog({ projectId, onCancel, onChange }: {
  projectId: string;
  onCancel: () => void;
  onChange: () => void;
}) {
  const [review, setReview] = useState<PublicClosedArchiveReview | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    previewPublicClosedArchive(projectId).then(value => {
      if (active) setReview(value);
    }).catch(err => {
      if (active) setError(err instanceof Error ? err.message : "Could not check Closed.");
    }).finally(() => {
      if (active) setBusy(false);
    });
    return () => { active = false; };
  }, [projectId, attempt]);

  function recheck() {
    setBusy(true);
    setError(null);
    setReview(null);
    setAttempt(value => value + 1);
  }

  async function restoreArchive() {
    if (review?.status !== "recoverable" || !review.preview_hash) return;
    setBusy(true);
    setError(null);
    try {
      setReview(await recoverPublicClosedArchive(projectId, review.preview_hash));
      onChange();
    } catch (err) {
      setReview(null);
      setError(err instanceof Error ? err.message : "Could not restore the Closed archive.");
    } finally {
      setBusy(false);
    }
  }

  async function openArchive() {
    setBusy(true);
    setError(null);
    try {
      setError(await openProjectFolderAfterAction("closed", projectId));
    } finally {
      setBusy(false);
    }
  }

  return (
    <ProjectManagementDialog title="Closed Archive" busy={busy} onCancel={onCancel}>
      <div className="folder-action-feedback" aria-live="polite">
        {busy && <p role="status">Checking Closed…</p>}
        {error && <p role="alert">{error}</p>}
        {review && <p>{review.message}</p>}
        {!!review?.paths.length && <ul>{review.paths.map(path => <li key={path}>{path}</li>)}</ul>}
        {review?.status === "recoverable" && <>
          {!review.resume && <p>Local verified copy: {review.source_path}</p>}
          <p>{review.resume ? "Archive:" : "Restore to:"} {review.target_path}</p>
        </>}
      </div>
      <div className="sync-plan-actions">
        <ActionButton size="compact" disabled={busy} onClick={onCancel}>Close</ActionButton>
        {review?.status !== "found" && <ActionButton size="compact" disabled={busy} onClick={recheck}>Check again</ActionButton>}
        {review?.status === "found" && <ActionButton size="compact" icon="folder" disabled={busy}
          onClick={() => void openArchive()}>Open Closed folder</ActionButton>}
        {review?.status === "recoverable" && review.preview_hash && <ActionButton size="compact" variant="primary"
          disabled={busy} onClick={() => void restoreArchive()}>{review.resume ? "Finish Recovery" : "Restore to Closed"}</ActionButton>}
      </div>
    </ProjectManagementDialog>
  );
}
