import { useEffect, useLayoutEffect, useRef, useState, type ReactElement } from "react";
import {
  executeProjectFileEncryption, previewProjectFileEncryption,
  type ProjectFileEncryptionItem, type ProjectFileEncryptionResult,
} from "../../api/client";
import { ActionButton } from "../../components/common/Actions";
import { ProjectManagementDialog } from "../projects-registry/ProjectRegistryManagementDialog";
import { openProjectFolderAfterAction } from "./ProjectFolderRowHeading";

type EncryptionActionProps = {
  projectId: string;
  available: boolean;
  folderPath?: string | null;
  readonlyReason?: string;
};
type ReplacementReview = { token: string; copies: ProjectFileEncryptionItem[] };

export function ProjectFileEncryptionAction(props: EncryptionActionProps): ReactElement {
  const writable = props.available && !props.readonlyReason;
  return <EncryptionAction key={`${props.projectId}:${writable}`} {...props} />;
}

function fileKey(item: Pick<ProjectFileEncryptionItem, "location" | "file_name">): string {
  return `${item.location}/${item.file_name}`;
}

function EncryptionAction({
  projectId, available, folderPath, readonlyReason,
}: EncryptionActionProps): ReactElement {
  const [result, setResult] = useState<ProjectFileEncryptionResult | null>(null);
  const [replacement, setReplacement] = useState<ProjectFileEncryptionResult | null>(null);
  const [skippedCopies, setSkippedCopies] = useState<Set<string>>(new Set());
  const [review, setReview] = useState<ReplacementReview | null>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const active = useRef(false);
  const encryptButton = useRef<HTMLButtonElement>(null);
  const reviewButton = useRef<HTMLButtonElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const cancelReplacement = useRef<HTMLButtonElement>(null);
  const wasReviewing = useRef(false);
  const restoreFocus = useRef(false);
  const disabledReason = readonlyReason ??
    (!available ? "Create the local project folder before encrypting project files." : null);
  useLayoutEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);

  useEffect(() => {
    if (review) cancelReplacement.current?.focus();
    else if (wasReviewing.current) (reviewButton.current ?? closeButton.current)?.focus();
    wasReviewing.current = Boolean(review);
  }, [review]);

  useEffect(() => {
    if (!dialogOpen && restoreFocus.current) {
      restoreFocus.current = false;
      encryptButton.current?.focus();
    }
  }, [dialogOpen]);

  function dismiss() {
    if (busy) return;
    if (review) setReview(null);
    else {
      restoreFocus.current = true;
      setDialogOpen(false);
    }
  }

  useEffect(() => {
    if (!dialogOpen || review) return;
    const close = closeButton.current;
    const modal = close?.closest<HTMLElement>('[role="dialog"]');
    const focused = document.activeElement;
    if (close && modal && (!modal.contains(focused) || focused === modal || focused?.matches(":disabled"))) {
      (close.disabled ? modal : close).focus();
    }
  }, [dialogOpen, busy, review]);

  async function run(action: "encrypt" | "review" | "replace"): Promise<void> {
    if (busy || disabledReason) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (action === "replace") {
        if (!review) return;
        const response = await executeProjectFileEncryption(projectId, {
          expected_plan_token: review.token, conflict_action: "overwrite", conflicts_only: true,
        });
        if (!active.current) return;
        setReplacement(response);
        setSkippedCopies(new Set());
        await openEncryptedFolder(response);
        return;
      }
      if (action === "encrypt") {
        setResult(null);
        setReplacement(null);
        setSkippedCopies(new Set());
      }
      const plan = await previewProjectFileEncryption(projectId);
      // An automatic execution must still belong to the project and writable view that started it.
      if (!active.current) return;
      if (plan.status === "blocked") {
        setError(plan.blockers.join(" ") || "The project folders are unavailable. Check them and try again.");
        return;
      }
      const conflicts = plan.items.filter(item => item.conflict);
      if (action === "review") {
        if (conflicts.some(item => !skippedCopies.has(fileKey(item)))) {
          setNotice("The secured copies have changed. Select the lock button to check the current files again.");
          setSkippedCopies(new Set());
        } else if (!conflicts.length) {
          setNotice("There are no skipped copies left to replace.");
          setSkippedCopies(new Set());
        } else {
          setReview({ token: plan.plan_token, copies: conflicts });
        }
        return;
      }
      if (plan.status === "empty") {
        setNotice("No eligible files were found in the project folder or Test results.");
        return;
      }
      const response = await executeProjectFileEncryption(projectId, {
        expected_plan_token: plan.plan_token, conflict_action: "skip",
      });
      if (!active.current) return;
      const skipped = new Set(response.items.filter(item => item.status === "skipped").map(fileKey));
      setSkippedCopies(new Set(conflicts.map(fileKey).filter(key => skipped.has(key))));
      setResult(response);
      await openEncryptedFolder(response);
    } catch (err) {
      if (active.current) {
        setError(err instanceof Error ? err.message : "Could not complete encryption. Check the project files and try again.");
      }
    } finally {
      if (active.current) {
        if (action === "replace") setReview(null);
        setBusy(false);
      }
    }
  }

  async function openEncryptedFolder(response: ProjectFileEncryptionResult): Promise<void> {
    if (response.project_id !== projectId || !response.encrypted_count || response.failed_count) return;
    const issue = await openProjectFolderAfterAction("local", projectId);
    if (issue && active.current) setError("Files were encrypted, but the folder could not be opened. " + issue);
  }

  const tooltip = [folderPath, disabledReason ??
    "Encrypt supported files at the project root and in Test results. Originals are retained in Source Book."]
    .filter(Boolean).join("\n");

  const current = replacement ?? result;
  return (
    <>
      <span className="folder-action-button-slot" title={tooltip}>
        <ActionButton ref={encryptButton} size="compact" icon="lock" aria-description={tooltip} title={tooltip}
          busy={busy} aria-haspopup="dialog" onClick={() => {
            setDialogOpen(true);
            void run("encrypt");
          }}>
          Encrypt project files
        </ActionButton>
      </span>
      {dialogOpen && (
        <ProjectManagementDialog title={review ? "Replace secured copies?" : "Encrypt project files"}
          onCancel={dismiss} busy={busy}>
          {review ? (
            <>
              <p>Replace these files in Test results with newly encrypted copies?</p>
              <ul className="project-file-encryption-preview-list">
                {review.copies.map(item => <li key={fileKey(item)}>{item.target_file_name}</li>)}
              </ul>
              <div className="project-management-dialog-actions">
                <ActionButton ref={cancelReplacement} size="compact" onClick={dismiss} disabled={busy}>Cancel</ActionButton>
                <ActionButton size="compact" variant="primary" disabled={busy} onClick={() => void run("replace")}>
                  {busy ? "Replacing…" : "Replace copies"}
                </ActionButton>
              </div>
            </>
          ) : (
            <>
              <div className="folder-action-feedback">
                {disabledReason && <p role="alert">{disabledReason}</p>}
                {busy && <p role="status">Working…</p>}
                {current && <EncryptionSummary result={current} replaced={Boolean(replacement)} />}
                {skippedCopies.size > 0 && <p>Skipped originals remain in Test results.</p>}
                {notice && <p role="status">{notice}</p>}
                {error && <p role="alert">{error}</p>}
              </div>
              <div className="project-management-dialog-actions">
                {skippedCopies.size > 0 && (
                  <ActionButton ref={reviewButton} size="compact" disabled={busy} onClick={() => void run("review")}>
                    Review skipped copies
                  </ActionButton>
                )}
                <ActionButton ref={closeButton} size="compact" onClick={dismiss} disabled={busy}>
                  Close
                </ActionButton>
              </div>
            </>
          )}
        </ProjectManagementDialog>
      )}
    </>
  );
}

function encryptionSummary(result: ProjectFileEncryptionResult, replaced: boolean): string {
  return (replaced ? "Replaced " : "Encrypted ") + result.encrypted_count +
    " · skipped " + result.skipped_count + " · failed " + result.failed_count + ".";
}

function EncryptionSummary({ result, replaced = false }: { result: ProjectFileEncryptionResult; replaced?: boolean }): ReactElement {
  const failures = result.items.filter(item => item.status === "failed");
  const [first, ...remaining] = failures;
  function failureMessage(item: ProjectFileEncryptionResult["items"][number]): ReactElement {
    return <small key={fileKey(item)} className="is-danger">
      {item.location === "test_results" ? "Test results/" : "Project folder/"}{item.file_name} — {item.message}
    </small>;
  }
  return <>
    <small role="status">{encryptionSummary(result, replaced)}</small>
    {first && <div role="alert">
      {failureMessage(first)}
      {remaining.length > 0 && (
        <details>
          <summary>View remaining failures ({remaining.length})</summary>
          {remaining.map(failureMessage)}
        </details>
      )}
    </div>}
  </>;
}
