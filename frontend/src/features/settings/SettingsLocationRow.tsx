import { useEffect, useRef, useState } from "react";
import { ActionButton, IconButton } from "../../components/common/Actions";
import { UiIcon, type UiIconName } from "../../components/common/UiIcon";
import { useWorksheetOptions } from "./useWorksheetOptions";

export type EditorControls = {editing: boolean; open: () => void; close: () => void};
type Draft = {path: string; sheet: string};
type Props = EditorControls & {
  label: string; icon: UiIconName; folder: boolean; path: string; worksheet?: string | null;
  warning?: string | null; disabled?: boolean; checking: boolean;
  onBrowse: () => Promise<string | null>;
  onSave: (value: Draft) => Promise<void>;
  onRetry: () => void;
  onChange?: () => void;
  onCancel?: () => void;
};

function CopyPath({path, label}: {path: string; label: string}) {
  const [state, setState] = useState<"idle" | "copied" | "manual">("idle");
  useEffect(() => {
    if (state !== "copied") return;
    const timer = window.setTimeout(() => setState("idle"), 1800);
    return () => window.clearTimeout(timer);
  }, [state]);
  async function copy() {
    try { await navigator.clipboard.writeText(path); setState("copied"); }
    catch { setState("manual"); }
  }
  return <>
    {state === "copied" && <span role="status" className="setting-status">Copied</span>}
    {state === "manual" && <label className="setting-copy-fallback">Copy manually
      <input autoFocus readOnly value={path} aria-label={"Copy manually: " + label}
        onFocus={event => event.currentTarget.select()} onBlur={() => setState("idle")} />
    </label>}
    <IconButton variant="quiet" label={"Copy path: " + label} icon="copy" onClick={() => void copy()} />
  </>;
}

function WorksheetField({draft, update, busy}: {busy: boolean; draft: Draft; update: (draft: Draft) => void}) {
  const options = useWorksheetOptions(draft.path);
  const sheet = draft.sheet.trim() || "认可标准";
  const warning = options?.warning || (options && !options.names.includes(sheet)
    ? "Worksheet not found. Select a listed sheet or check the name." : "");
  function select(sheet: string) { update({...draft, sheet}); }
  return <>
    <label htmlFor="settings-sheet-name">Worksheet</label>
    <div className="setting-worksheet">
      <input disabled={busy} id="settings-sheet-name" placeholder="认可标准" value={draft.sheet}
        onChange={event => select(event.target.value)} />
      <select aria-label="Choose worksheet" disabled={busy || !options?.names.length} value=""
        onChange={event => select(event.target.value)}>
        <option hidden disabled value="" />
        {options?.names.map(name => <option key={name} value={name}>{name}</option>)}
      </select>
    </div>
    {warning && <span className="setting-warning" role="status">{warning}</span>}
    {draft.path.trim() && !options && <span className="setting-status">Checking…</span>}
  </>;
}

export function SettingsLocationRow(props: Props) {
  const {label, folder, path, worksheet, editing, warning} = props;
  const [draft, setDraft] = useState<Draft>();
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState<"browse" | "save">();
  const pending = useRef(false);
  const editButton = useRef<HTMLButtonElement>(null);
  const active = useRef(false);
  const value = draft ?? {path, sheet: worksheet ?? ""};
  const unsaved = value.path !== path || value.sheet !== (worksheet ?? "");
  const problem = failure || (!unsaved && warning);
  const title = label + " path";
  const split = folder ? -1 : Math.max(path.lastIndexOf("\\"), path.lastIndexOf("/"));
  const browseLabel = folder ? "Browse folder" : "Browse file";

  function update(next: Draft) {
    setFailure("");
    if (next.path === path && next.sheet === (worksheet ?? "")) {
      setDraft(undefined);
      props.onCancel?.();
      return;
    }
    setDraft(next);
    props.onChange?.();
  }
  function close() {
    setFailure("");
    setDraft(undefined);
    props.close();
    if (active.current) window.requestAnimationFrame(() => editButton.current?.focus());
  }
  useEffect(() => { active.current = editing; }, [editing]);

  async function browse() {
    if (pending.current) return;
    pending.current = true;
    setBusy("browse");
    try {
      const selected = await props.onBrowse();
      if (selected) update({...value, path: selected});
    } catch (cause) { setFailure((cause as Error).message + " You can also paste the path."); }
    finally { pending.current = false; setBusy(undefined); }
  }
  async function save() {
    if (pending.current) return;
    const candidate = {path: value.path.trim(), sheet: value.sheet.trim()};
    if (!candidate.path) { setFailure("Please enter a path."); return; }
    pending.current = true;
    setBusy("save");
    try {
      await props.onSave(candidate);
      close();
    } catch (cause) { setFailure((cause as Error).message); }
    finally { pending.current = false; setBusy(undefined); }
  }
  function cancel() {
    if (pending.current) return;
    props.onCancel?.();
    close();
  }

  const actions = <div className="setting-actions">
    <ActionButton disabled={!!busy} onClick={cancel}>Cancel</ActionButton>
    <ActionButton variant="primary" icon="check" type="submit" busy={busy === "save"} disabled={!!busy}>Save</ActionButton>
  </div>;
  const alert = problem && <span role="alert" className="setting-warning"><UiIcon name="warning" />{problem}</span>;
  return <article className={"setting-row" + (editing ? " is-editing" : "") + (problem ? " has-error" : "")}>
    <span className="setting-symbol"><UiIcon name={props.icon} /></span>
    <strong className="setting-title">{label}</strong>
    {editing ? <form className="setting-form" onSubmit={event => {event.preventDefault(); void save();}}
      onKeyDown={event => {
        if (event.nativeEvent.isComposing) return;
        if (event.key === "Escape") { event.preventDefault(); cancel(); }
        if (event.key === "Enter" && ["TEXTAREA", "INPUT"].includes((event.target as Element).tagName)) {
          event.preventDefault(); void save();
        }
      }}>
      <div className="setting-field">
        <textarea autoFocus rows={1} disabled={!!busy} spellCheck={false} aria-label={title}
          placeholder="Paste path" value={value.path} aria-invalid={!!problem}
          onChange={event => update({...value, path: event.target.value})} />
        <ActionButton icon="folder" aria-label={browseLabel} disabled={!!busy} onClick={() => void browse()}>Browse…</ActionButton>
        {worksheet == null && actions}
      </div>
      {worksheet != null && <div className="setting-field">
        <WorksheetField draft={value} update={update} busy={!!busy} />
        {actions}
      </div>}
      {alert}
    </form> : <>
      <div className="setting-value">
        <button className="setting-display" disabled={props.disabled || !!busy} type="button" title={path || "Set path"} aria-description={path}
          aria-label={title} aria-invalid={!!problem} onClick={props.open}>
          <span className="setting-file">{path.slice(split + 1) || (props.checking ? "" : "Not configured")}</span>
          {split >= 0 && <span className="setting-path">{path.slice(0, split + 1)}</span>}
        </button>
        {worksheet != null && path && <span className="setting-sheet"><UiIcon name="sheet" />{worksheet}</span>}
        {unsaved && <span className="setting-status">Unsaved</span>}
        {props.checking && !unsaved && <span className="setting-status">Checking…</span>}
        {alert}
      </div>
      <div className="setting-actions">
        {warning && !unsaved && <ActionButton icon="refresh" variant="quiet" disabled={props.checking}
          aria-label={"Retry " + label} onClick={props.onRetry}>Retry</ActionButton>}
        {path && <CopyPath key={path} path={path} label={label} />}
        {warning && !unsaved && !props.disabled
          ? <ActionButton icon="folder" disabled={!!busy} onClick={() => {props.open(); void browse();}}>
            {folder ? "Change folder…" : "Choose file…"}
          </ActionButton>
          : <IconButton ref={editButton} label={"Edit " + label} variant="quiet" icon="edit" disabled={props.disabled || !!busy} onClick={props.open} />}
      </div>
    </>}
  </article>;
}
