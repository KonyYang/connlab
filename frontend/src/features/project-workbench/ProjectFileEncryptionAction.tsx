import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactElement, type RefObject } from "react";
import {
  executeProjectFileEncryption, previewProjectFileEncryption,
  type ProjectFileEncryptionItem, type ProjectFileEncryptionResult,
} from "../../api/client";
import { UiIcon } from "../../components/common/UiIcon";
import { ProjectFolderRowHeading } from "./ProjectFolderRowHeading";

type EncryptionActionProps = {
  projectId: string;
  available: boolean;
  folderAvailable?: boolean;
  onFolderUnavailable?: () => void;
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
  projectId, available, folderAvailable, onFolderUnavailable, readonlyReason,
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

  return (
    <>
      <article className="project-file-encryption-action has-folder-shortcut">
        <button ref={encryptButton} type="button"
          className="runtime-console-folder-operation-icon runtime-console-folder-operation-icon-button"
          aria-label="Encrypt files" aria-description={disabledReason ?? undefined} aria-busy={busy || undefined}
          disabled={busy || Boolean(disabledReason)} title={disabledReason ?? (busy ? "Working…" : "Encrypt files")}
          onClick={() => void run("encrypt")}>
          <UiIcon name="lock" />
        </button>
        <div className="runtime-console-folder-operation-copy">
          <ProjectFolderRowHeading title="Encrypt project files" shortcut={{
            label: "Open project files folder", projectId, location: "local", available: Boolean(folderAvailable),
          }} onUnavailable={() => onFolderUnavailable?.()} />
          <p>Encrypt .doc, .docx and .pptx in the project folder and Test results, plus .xls and .xlsx in Test results. Direct files only.</p>
          <small>Originals of encrypted files are kept in Source Book or Source Book/Test results.</small>
          {result && <EncryptionSummary result={result} />}
          {replacement && <EncryptionSummary result={replacement} replaced />}
          {skippedCopies.size > 0 && <small>Skipped originals remain in Test results.</small>}
          {busy && !review && <small role="status">Working…</small>}
          {notice && <small role="status">{notice}</small>}
          {error && <small className="is-danger" role="alert">{error}</small>}
        </div>
        {skippedCopies.size > 0 && (
          <div className="runtime-console-folder-operation-controls">
            <button ref={reviewButton} type="button" disabled={busy} onClick={() => void run("review")}>
              Review skipped copies
            </button>
          </div>
        )}
      </article>
      {review && <ReplacementDialog review={review} busy={busy}
        returnFocus={reviewButton} fallbackFocus={encryptButton}
        onCancel={() => setReview(null)} onReplace={() => void run("replace")} />}
    </>
  );
}

function EncryptionSummary({ result, replaced }: { result: ProjectFileEncryptionResult; replaced?: boolean }): ReactElement {
  const failures = result.items.filter(item => item.status === "failed");
  return <>
    <small role="status" className={result.failed_count ? "is-danger" : "is-success"}>
      {replaced ? "Replaced" : "Encrypted"} {result.encrypted_count} · skipped {result.skipped_count} · failed {result.failed_count}.
    </small>
    {failures.length > 0 && <div role="alert">
      {failures.map(item => <small key={fileKey(item)} className="is-danger">
        {item.location === "test_results" ? "Test results/" : "Project folder/"}{item.file_name} — {item.message}
      </small>)}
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