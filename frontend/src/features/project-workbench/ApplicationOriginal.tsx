import {useEffect, useRef, useState} from "react";
import {requestJson} from "../../api/client";
import {boundResourceUrl} from "../../api/runtime";

type Inventory = {
  project_id: string; product: string; ltr: string;
  forms: {form_id: string; form_no: string; revision: string; requester: string; project_number: string | null}[];
  versions: {form_id: string; revision: number; source_name: string; output_name: string; sha256: string; imported_at: string}[];
};
type Review = {
  project_id: string; review_token: string; sha256: string; source_name: string; output_name: string;
  form_no: string; form_revision: string; requester: string; document_ltr: string;
  project_number: string; sample_count: number; unchanged: boolean;
};

type OriginalProps = {
  projectId: string; disabled: boolean; onImported: () => void; inline?: boolean;
};

export function ApplicationOriginal(props: OriginalProps) {
  const [expanded, setExpanded] = useState(false);
  const selection = <OriginalSelection key={props.projectId} {...props} />;
  if (props.inline) return selection;
  return <details className="application-original" onToggle={e => setExpanded(e.currentTarget.open)}>
    <summary>Application Form originals</summary>
    {expanded && selection}
  </details>;
}

function OriginalSelection({projectId, disabled, onImported, inline}: OriginalProps) {
  const path = `/api/projects/${encodeURIComponent(projectId)}/project-folder/application-form/originals`;
  const input = useRef<HTMLInputElement>(null);
  const [inventory, setInventory] = useState<Inventory>();
  const [form, setForm] = useState("");
  const [review, setReview] = useState<{file: File; details: Review}>();
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [reload, setReload] = useState(0);
  const generation = useRef(0);
  const current = inventory?.versions[0];
  const locked = disabled || saving || !inventory || Boolean(inventory.forms.length && !form);

  useEffect(() => {
    const number = ++generation.current;
    setError(""); setInventory(undefined); setReview(undefined);
    void requestJson<Inventory>(path).then(value => {
      if (number !== generation.current) return;
      if (value.project_id !== projectId) throw new Error("Check the selected project.");
      setInventory(value);
      setForm(value.versions[0]?.form_id ?? (value.forms.length === 1 ? value.forms[0].form_id : ""));
    }).catch(() => {
      if (number === generation.current) setError("Could not load the imported versions. Check the project and try again.");
    });
    return () => { generation.current++; };
  }, [path, projectId, reload]);

  async function submit(file: File, confirmation?: Review) {
    if (locked) return;
    const number = ++generation.current;
    setSaving(true); setError("");
    if (!confirmation) setReview(undefined);
    const body = new FormData();
    body.append("file", file);
    if (form) body.append("form_id", form);
    if (confirmation) body.append("review_token", confirmation.review_token);
    try {
      const response = await requestJson<Review>(confirmation ? path : path + "/preview", {method: "POST", body});
      if (number !== generation.current) return;
      if (response.project_id !== projectId || (confirmation && response.sha256 !== confirmation.sha256)) {
        throw new Error("The project or file changed. Check the imported versions.");
      }
      if (confirmation) {
        setReview(undefined); setReload(value => value + 1); onImported();
      } else setReview({file, details: response});
    } catch (cause) {
      if (number !== generation.current) return;
      setReview(undefined);
      setError(cause instanceof Error && !(cause instanceof TypeError)
        ? cause.message : "The request was interrupted. Reload the imported versions before trying again.");
    } finally {
      if (number === generation.current) setSaving(false);
    }
  }

  return <div className="application-original-body">
    {inline && !inventory && !error && <p role="status">Checking imported versions…</p>}
    {error && <p role="alert">{error}</p>}
    {error && <button type="button" onClick={() => setReload(value => value + 1)}>Reload versions</button>}
    {inventory && <>
      {(!inline || review || current) && <strong>{inventory.ltr || "No registered LTR"} · {inventory.product}</strong>}
      {inventory.versions.length ? inventory.versions.map(item => <div key={item.revision}>
        <a href={boundResourceUrl(path + "/" + item.revision)} download={item.source_name}>
          Download v{item.revision} · {item.source_name}
        </a> {item === current && "(current)"} <time>{item.imported_at.slice(0, 10)}</time>
      </div>) : !inline && <p>No original retained. Select a copy of the original E-3718 to review it before importing.</p>}
      {inventory.forms.length > 1 && <label>Registered request
        <select value={form} disabled={Boolean(current) || disabled || saving} onChange={e => {
          setForm(e.target.value); setReview(undefined);
        }}>
          <option value="">Select a request</option>
          {inventory.forms.map(item => <option key={item.form_id} value={item.form_id}>
            {item.form_no} {item.revision} · {item.requester} · {item.project_number || item.form_id}
          </option>)}
        </select>
      </label>}
      <input ref={input} type="file" accept=".docx" hidden aria-label="Application Form DOCX" onChange={e => {
        const file = e.target.files?.[0];
        e.target.value = "";
        if (file) void submit(file);
      }} />
      <button type="button" className="secondary-action" disabled={locked} onClick={() => input.current?.click()}>
        {current ? "Re-import Application Form" : "Import Application Form"}
      </button>
    </>}
    {saving && <p role="status">{review ? "Saving the imported version…" : "Reading the selected document…"}</p>}
    {review && <>
      <strong>{review.details.source_name} · {review.details.form_no} {review.details.form_revision}</strong>
      <p>Requestor · {review.details.requester || "Unknown"}<br />
        Project number · {review.details.project_number || "Unknown"}<br />
        Samples · {review.details.sample_count}<br />
        Output · Submitted Material/{review.details.output_name}</p>
      {review.details.unchanged ? <p role="status">This original is already current.</p> : <>
        {!review.details.document_ltr && <p className="project-files-status-warning" role="alert">
          No LTR was found in this file. Verify the project and requestor before importing.
        </p>}
        <p>The selected original supplies the layout and content outside the confirmed fields.
          Project data, previous versions and existing files are kept. No Word file will be generated.</p>
        <div>
          <button type="button" disabled={saving} onClick={() => setReview(undefined)}>Cancel import</button>
          <button type="button" disabled={locked} onClick={() => void submit(review.file, review.details)}>Confirm import</button>
        </div>
      </>}
    </>}
  </div>;
}
