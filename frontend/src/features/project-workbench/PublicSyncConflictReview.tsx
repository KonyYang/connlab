import { useEffect, useId, useRef, useState } from "react";
import { inspectPublicSyncConflict, recheckPublicSyncConflicts } from "../../api/client";
import type { PublicFolderWorkflowItem, PublicSyncConflictLocation, PublicSyncRestoreOutcome } from "../../api/client";
import type { SyncConflictReview } from "./projectFolderTaskSelectors";

type ReviewLine = {
  file: PublicFolderWorkflowItem;
  state?: PublicSyncRestoreOutcome["status"];
  note?: string;
};

function splitPath(path: string) {
  const parts = path.split(/[\\/]/);
  const name = parts.pop() ?? path;
  return { folder: parts.join("/") || "项目根目录", name };
}

export function PublicSyncConflictReview({ review, disabled }: { review: SyncConflictReview; disabled: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const [rows, setRows] = useState<ReviewLine[]>(() => review.items.map(file => ({file})));
  const [selected, setSelected] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [viewFeedback, setViewFeedback] = useState<{path: string; message: string} | null>(null);
  const active = useRef(true);
  const pending = useRef(false);
  const sectionId = useId();
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);

  const remaining = rows.filter(row => row.state !== "restored" && row.state !== "current");
  const restored = rows.filter(row => row.state === "restored").length;
  const current = rows.filter(row => row.state === "current").length;
  const missing = remaining.filter(row => row.file.reason === "public_missing").length;
  const differs = remaining.filter(row => row.file.reason === "content_differs").length;
  const other = remaining.length - missing - differs;
  const summary = [
    review.summary, missing ? `公共目录缺少 ${missing} 个文件` : "", differs ? `${differs} 个文件内容不同` : "",
    other ? `${other} 个文件需要重新检查` : "",
    restored ? `已补回 ${restored} 个文件` : "", current ? `${current} 个文件两边已一致` : "",
  ].filter(Boolean).join("，");
  const groups = new Map<string, ReviewLine[]>();
  for (const row of remaining) {
    const folder = splitPath(row.file.relative_path).folder;
    if (!groups.has(folder)) groups.set(folder, []);
    groups.get(folder)!.push(row);
  }
  const locked = busy || disabled;
  async function run(action: () => Promise<void>) {
    if (pending.current || disabled) return;
    pending.current = true;
    setBusy(true);
    setError("");
    setViewFeedback(null);
    try {
      await action();
    } catch (cause) {
      if (active.current) setError(cause instanceof Error ? cause.message : "操作失败，请重新检查公共目录。");
    } finally {
      pending.current = false;
      if (active.current) setBusy(false);
    }
  }
  function open(path: string, location: PublicSyncConflictLocation) {
    void run(async () => {
      const response = await inspectPublicSyncConflict(review.projectId, path, location);
      if (active.current) setViewFeedback({path, message: response.message});
    });
  }
  function restore() {
    const items = remaining.flatMap(({file, state}) =>
      file.reason === "public_missing" && file.restore_token && state !== "blocked" && selected.includes(file.relative_path)
        ? [{relative_path: file.relative_path, restore_token: file.restore_token}] : []);
    if (!review.restore || !items.length) return;
    const submit = review.restore;
    void run(async () => {
      const result = await submit(items);
      if (!active.current || !result) return;
      applyOutcomes(result.items, items.map(item => item.relative_path));
    });
  }
  function applyOutcomes(outcomes: PublicSyncRestoreOutcome[], requestedPaths: string[]) {
    const requested = new Set(requestedPaths);
    const byPath = new Map(outcomes.map(outcome => [outcome.relative_path, outcome]));
    setRows(previous => previous.map(row => {
      const path = row.file.relative_path;
      if (!requested.has(path)) return row;
      const outcome = byPath.get(path);
      // Only a fresh missing-file token may authorize another attempt.
      const file = outcome?.item ?? {...row.file, reason: null, restore_token: null};
      return {file, state: outcome?.status ?? "blocked", note: outcome?.message || "这份文件尚未核实，请重新检查。"};
    }));
    setSelected([]);
  }
  function recheck() {
    const paths = remaining.map(row => row.file.relative_path);
    void run(async () => {
      setSelected([]);
      const result = await recheckPublicSyncConflicts(review.projectId, paths);
      if (active.current) applyOutcomes(result.items, paths);
    });
  }
  return <div className="public-sync-conflicts">
    <div className="public-sync-conflict-summary">
      <span role="status">{summary}</span>
      {!!remaining.length && !expanded && <button type="button" aria-expanded={false} aria-controls={sectionId}
        onClick={() => setExpanded(true)}>处理 {remaining.length} 个文件</button>}
    </div>
    {expanded && !!remaining.length && <div className="public-sync-conflict-content" id={sectionId}>
      {missing > 0 && <p>缺少的文件仍在本地，可勾选需要补回的文件。</p>}
      {[...groups].map(([folder, lines]) => {
        const firstMissing = lines.find(row => row.file.reason === "public_missing" && row.file.restore_token);
        return <fieldset key={folder}>
          <legend>{folder}</legend>
          {firstMissing && <div className="public-sync-folder-action">
            <button type="button" disabled={locked} onClick={() => open(firstMissing.file.relative_path, "public_parent")}>打开公共目录中的这个文件夹</button>
          </div>}
          {lines.map(({file, state, note}) => {
            const path = file.relative_path;
            const {name} = splitPath(path);
            const reason = note || (file.reason === "public_missing" && !file.restore_token
              ? file.message || "请打开项目公共目录核对位置，再重新检查。" : "");
            return <div className="public-sync-conflict-file" key={path}>
              {file.reason === "public_missing" ? <label><input type="checkbox" checked={selected.includes(path)}
                disabled={locked || !file.restore_token || !review.restore || state === "blocked"}
                onChange={event => {
                  const checked = event.target.checked;
                  setSelected(previous => checked ? [...previous, path] : previous.filter(p => p !== path));
                }} />{name}</label>
                : <span>{name}</span>}
              {file.reason === "content_differs" && <div className="public-sync-file-actions">
                <button type="button" disabled={locked} onClick={() => open(path, "local_file")}>查看本地文件</button>
                <button type="button" disabled={locked} onClick={() => open(path, "public_file")}>查看公共文件</button>
              </div>}
              {!!reason && <small>{reason}</small>}
              {viewFeedback?.path === path && <small aria-live="polite">{viewFeedback.message}</small>}
            </div>;
          })}
        </fieldset>;
      })}
      <div className="public-sync-file-actions">
        {missing > 0 && <button type="button" disabled={locked || !selected.length || !review.restore}
          onClick={restore} className="public-sync-restore">从本地补回所选文件{selected.length > 0 ? `（${selected.length}）` : ""}</button>}
        <button type="button" disabled={locked} onClick={recheck}>重新检查</button>
        <button type="button" disabled={locked} onClick={() => {setExpanded(false); setSelected([]); setError(""); setViewFeedback(null);}}>暂不处理</button>
      </div>
    </div>}
    {error && <p className="public-sync-conflict-error" role="alert">{error}</p>}
  </div>;
}
