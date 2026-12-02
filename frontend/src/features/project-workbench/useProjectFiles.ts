import { useEffect, useRef, useState } from "react";
import { previewProjectFiles, startProjectFiles, getProjectFilesOperation, resumeProjectFilesOperation, openProjectFileBackup,
  type ProjectFilesPreview, type ProjectFileOperation, type ProjectFileSelection } from "../../api/client";

export function useProjectFiles(projectId: string, initialPreview?: ProjectFilesPreview) {
  const reviewed = initialPreview?.project_id === projectId ? initialPreview : null;
  const [preview, setPreview] = useState<ProjectFilesPreview | null>(reviewed);
  const [operation, setOperation] = useState<ProjectFileOperation | null>(reviewed?.operation ?? null);
  const [receiptId, setReceiptId] = useState<string | null>(null);
  const [needsFileCheck, setNeedsFileCheck] = useState(false);
  const [loading, setLoading] = useState(!reviewed);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [openingBackup, setOpeningBackup] = useState(false);
  const [backupError, setBackupError] = useState<string | null>(null);
  const backupOpenPending = useRef(false);
  const backupSelectionId = useRef<string | null>(null);
  const epoch = useRef(0);
  const project = useRef(projectId);
  if (project.current !== projectId) { project.current = projectId; epoch.current++; }
  const mounted = useRef(false);
  const changing = useRef(false);
  const request = useRef<{signature: string; id: string; previousOperation?: string} | null>(null);
  const active = (token: number) => mounted.current && token === epoch.current && project.current === projectId;
  const currentPreview = preview?.project_id === projectId ? preview : null;
  const currentOperation = operation?.project_id === projectId ? operation : null;
  const backupAvailable = Boolean(currentPreview?.backup_available || currentOperation?.backup_available);

  async function openBackup() {
    if (!backupAvailable || backupOpenPending.current) return;
    const token = epoch.current;
    const selectionId = currentOperation?.backup_available && (
      currentOperation.status !== "completed" || currentOperation.operation_id === receiptId
      || currentOperation.operation_id === backupSelectionId.current
    ) ? currentOperation.operation_id : undefined;
    backupOpenPending.current = true;
    setOpeningBackup(true);
    setBackupError(null);
    try {
      await openProjectFileBackup(projectId, selectionId);
    } catch {
      if (active(token)) setBackupError("Could not open the backup folder. Check the local project folder and try again.");
    } finally {
      if (active(token)) {
        backupOpenPending.current = false;
        setOpeningBackup(false);
      }
    }
  }

  function observe(next: ProjectFileOperation) {
    setOperation(next);
    if (next.status === "completed") {
      setReceiptId(next.operation_id);
      setNeedsFileCheck(true);
      request.current = null;
    }
  }

  async function refresh(completedId?: string) {
    const token = epoch.current;
    setLoading(true);
    try {
      const next = await previewProjectFiles(projectId);
      if (!active(token)) return;
      if (next.project_id !== projectId) {
        setNeedsFileCheck(true);
        setError("The file list belongs to another project. Refresh this project before generating.");
        return;
      }
      setPreview(next); setOperation(next.operation); setError(null);
      setNeedsFileCheck(false);
      // A preview can contain a previous session's run. Only mark results observed in this dialog.
      const observedId = completedId ?? (operation?.status !== "completed" ? operation?.operation_id : null);
      setReceiptId(next.operation?.status === "completed" && next.operation.operation_id === observedId ? observedId : null);
      if (next.operation?.status === "completed" && request.current?.previousOperation !== next.operation.operation_id) request.current = null;
    } catch {
      if (active(token)) { setNeedsFileCheck(true); setError("Could not check project files. Check the connection and refresh before generating."); }
    } finally { if (active(token)) setLoading(false); }
  }
  useEffect(() => {
    mounted.current = true; changing.current = false; request.current = null;
    backupOpenPending.current = false; backupSelectionId.current = null;
    setOpeningBackup(false); setBackupError(null);
    setReceiptId(null); setNeedsFileCheck(false);
    setPreview(reviewed); setOperation(reviewed?.operation ?? null); setError(null); setBusy(false);
    if (reviewed) setLoading(false);
    else void refresh();
    return () => { mounted.current = false; epoch.current++; };
  }, [projectId, reviewed]);

  const running = operation?.status === "queued" || operation?.status === "running";
  useEffect(() => {
    if (!operation || !running) return;
    const operationId = operation.operation_id;
    const token = epoch.current;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await getProjectFilesOperation(projectId, operationId);
        if (disposed || !active(token) || next.project_id !== projectId) return;
        observe(next); setError(null);
        if (next.status === "completed") {
          // Reload facts before offering another batch; GET never resumes work.
          await refresh(next.operation_id);
        } else if (["queued", "running"].includes(next.status)) timer = setTimeout(poll, 1000);
      } catch {
        if (!disposed && active(token)) {
          setError("Connection interrupted. Generation may still be running. Reconnecting to saved progress.");
          timer = setTimeout(poll, 2000);
        }
      }
    }
    timer = setTimeout(poll, 1000);
    return () => { disposed = true; clearTimeout(timer); };
  }, [projectId, operation?.operation_id, running]);

  async function submit(items: ProjectFileSelection[]) {
    if (!preview || needsFileCheck || loading || preview.project_id !== projectId || preview.status !== "ready" || changing.current || running
      || (operation && operation.status !== "completed")) return;
    const token = epoch.current;
    const signature = JSON.stringify({workspace_token: preview.workspace_token, items});
    if (request.current?.signature !== signature) request.current = {signature, id: crypto.randomUUID(), previousOperation: operation?.operation_id};
    changing.current = true; setBusy(true); setError(null); setReceiptId(null);
    backupSelectionId.current = null;
    try {
      const next = await startProjectFiles(projectId, {request_id: request.current.id, workspace_token: preview.workspace_token, items});
      if (active(token) && next.project_id === projectId) {
        backupSelectionId.current = next.operation_id;
        observe(next);
        if (next.status === "completed") await refresh(next.operation_id);
      }
    } catch {
      if (active(token)) setError("Could not start this batch. Refresh to check saved progress and review the latest file conditions.");
    } finally { if (active(token)) { changing.current = false; setBusy(false); } }
  }
  async function resume() {
    if (!operation?.can_resume || operation.status !== "interrupted" || changing.current || loading || needsFileCheck) return;
    const token = epoch.current; const id = operation.operation_id;
    changing.current = true; setBusy(true); setError(null);
    try {
      const latest = await getProjectFilesOperation(projectId, id);
      if (!active(token)) return;
      if (latest.project_id !== projectId) return;
      if (latest.status !== "interrupted" || !latest.can_resume) {
        observe(latest);
        if (latest.status === "completed") await refresh(latest.operation_id);
        return;
      }
      const next = await resumeProjectFilesOperation(projectId, id);
      if (active(token) && next.project_id === projectId) {
        backupSelectionId.current = next.operation_id;
        observe(next);
        if (next.status === "completed") await refresh(next.operation_id);
      }
    } catch {
      if (active(token)) setError("Could not resume saved progress. Close any open output documents and refresh to check again.");
    } finally { if (active(token)) { changing.current = false; setBusy(false); } }
  }
  return {preview: currentPreview, operation: currentOperation, receiptId, needsFileCheck,
    loading, busy, running, error, refresh, submit, resume, backupAvailable, backupError, openingBackup, openBackup};
}
