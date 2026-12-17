import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactElement, type RefObject } from "react";
import {
  executeProjectFileEncryption, previewProjectFileEncryption,
  type ProjectFileEncryptionItem, type ProjectFileEncryptionResult,
} from "../../api/client";
import { ActionButton } from "../../components/common/Actions";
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
  const active = useRef(false);
  const encryptButton = useRef<HTMLButtonElement>(null);
  const reviewButton = useRef<HTMLButtonElement>(null);
  const disabledReason = readonlyReason ??
    (!available ? "Create the local project folder before encrypting project files." : null);
  useLayoutEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);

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
  const routineSuccess = current && !current.failed_count && !current.skipped_count && !skippedCopies.size && !error;
  const showDetails = !routineSuccess && (current || skippedCopies.size > 0 || (busy && !review) || notice || error);
  return (
    <>
      <span className="folder-action-button-slot" title={tooltip}>
        <ActionButton ref={encryptButton} size="compact" icon="lock" aria-description={tooltip} title={tooltip}
          busy={busy} disabled={Boolean(disabledReason)} onClick={() => void run("encrypt")}>
          Encrypt project files
        </ActionButton>
      </span>
      {routineSuccess && <span className="folder-action-announcement" role="status">
        {encryptionSummary(current, Boolean(replacement))}
      </span>}
      {showDetails && (
        <div className="folder-action-feedback">
          <strong>Encrypt project files</strong>
          {current && <EncryptionSummary result={current} replaced={Boolean(replacement)} />}
          {skippedCopies.size > 0 && <p>Skipped originals remain in Test results.</p>}
          {busy && !review && <p role="status">Working…</p>}
          {notice && <p role="status">{notice}</p>}
          {error && <p role="alert">{error}</p>}
          {skippedCopies.size > 0 && (
            <ActionButton ref={reviewButton} size="compact" disabled={busy} onClick={() => void run("review")}>
              Review skipped copies
            </ActionButton>
          )}
        </div>
      )}
      {review && <ReplacementDialog review={review} busy={busy}
        returnFocus={reviewButton} fallbackFocus={encryptButton}
        onCancel={() => setReview(null)} onReplace={() => void run("replace")} />}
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

function ReplacementDialog({ review, busy, returnFocus, fallbackFocus, onCancel, onReplace }: {
  review: ReplacementReview;
  busy: boolean;
  returnFocus: RefObject<HTMLButtonElement | null>;
  fallbackFocus: RefObject<HTMLButtonElement | null>;
  onCancel: () => void;
  onReplace: () => void;
}): ReactElement {
  const dialog = useRef<HTMLDialogElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    cancel.current?.focus();
    return () => { element.close(); (returnFocus.current ?? fallbackFocus.current)?.focus(); };
  }, [returnFocus, fallbackFocus]);
  return <dialog ref={dialog} className="runtime-console-conflict-dialog project-file-encryption-dialog"
    aria-labelledby={titleId} onCancel={event => { event.preventDefault(); if (!busy) onCancel(); }}>
    <header>
      <h2 id={titleId}>Replace secured copies?</h2>
      <p>Replace these files in Test results with newly encrypted copies?</p>
    </header>
    <ul className="project-file-encryption-preview-list">
      {review.copies.map(item => <li key={fileKey(item)}><span>{item.target_file_name}</span></li>)}
    </ul>
    <div className="runtime-console-conflict-actions">
      <button ref={cancel} type="button" disabled={busy} onClick={onCancel}>Cancel</button>
      <button type="button" disabled={busy} onClick={onReplace}>{busy ? "Replacing…" : "Replace copies"}</button>
    </div>
  </dialog>;
}