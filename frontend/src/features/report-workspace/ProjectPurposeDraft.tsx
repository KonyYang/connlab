import { useEffect, useState } from 'react';
import { ApiRequestError } from '../../api/client';
import { getPurposeDraft, savePurposeDraft, type PurposeDraft } from '../../api/reportPurpose';
import { PurposeWordingLibrary } from './PurposeWordingLibrary';
import './projectPurposeDraft.css';

type Props = {
  projectId: string;
  disabled?: boolean;
  onDirtyChange?: (dirty: boolean) => void;
};

export function ProjectPurposeDraft(props: Props) {
  return <PurposeEditor key={props.projectId} {...props} />;
}

function PurposeEditor({ projectId, disabled = false, onDirtyChange }: Props) {
  const [saved, setSaved] = useState<PurposeDraft | null>(null);
  const [text, setText] = useState('');
  const [templateId, setTemplateId] = useState<string | null>(null);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [conflict, setConflict] = useState<PurposeDraft | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);
  const dirty = !!saved && (saved.text !== text || saved.template_id !== templateId);
  const fields = [...new Set(text.match(/\{\{[^{}\r\n]+\}\}/g) || [])];
  const confirmedValue = (token: string) => {
    const field = token.slice(2, -2);
    return saved?.confirmed_fields && Object.hasOwn(saved.confirmed_fields, field) ? saved.confirmed_fields[field] : undefined;
  };
  const pending = fields.filter(token => !confirmedValue(token));
  const resolved = fields.filter(token => confirmedValue(token));
  useEffect(() => {
    let current = true;
    setError('');
    getPurposeDraft(projectId).then(draft => {
      if (current) {
        setSaved(draft);
        setText(draft.text);
        setTemplateId(draft.template_id);
      }
    }).catch(cause => {
      if (current) setError(cause instanceof Error ? cause.message : 'Could not load the project Purpose.');
    });
    return () => { current = false; };
  }, [projectId, reload]);

  useEffect(() => { onDirtyChange?.(dirty); }, [dirty, onDirtyChange]);
  useEffect(() => () => { onDirtyChange?.(false); }, [onDirtyChange]);

  async function save() {
    if (!saved || !dirty || disabled || busy || conflict) return;
    setBusy(true);
    setError('');
    try {
      const result = await savePurposeDraft(projectId, { expected_revision: saved.revision, text, template_id: templateId });
      setSaved(result);
      setText(result.text);
      setTemplateId(result.template_id);
    } catch (cause) {
      if (cause instanceof ApiRequestError && cause.status === 409) {
        try { setConflict(await getPurposeDraft(projectId)); }
        catch { setError('Another editor saved Purpose. Your text is here. Retry to load their version.'); }
      } else {
        setError(cause instanceof Error ? cause.message : 'Could not save this draft.');
      }
    } finally { setBusy(false); }
  }

  const locked = disabled || busy || !saved;
  return <section className="project-purpose" aria-label="Chapter 1 Purpose">
    <header><h3>1 · Purpose</h3><small role="status">
      {busy ? 'Saving…' : dirty ? 'Unsaved changes' : saved?.revision ? 'Saved to project' : saved ? 'Project draft' : ''}
    </small></header>
    {!saved && !error && <p>Loading project draft…</p>}
    {error && <p role="alert">{error} {!saved && <button type="button" onClick={() => setReload(n => n + 1)}>Retry loading draft</button>}</p>}
    {saved && <>
      <p>Write the test purpose now. The saved wording will be used when you create the internal Word report.</p>
      <button className="purpose-library-toggle" type="button" aria-expanded={libraryOpen} onClick={() => setLibraryOpen(open => !open)}>
        {libraryOpen ? 'Hide historical wording' : 'Choose historical wording'}
      </button>
      {libraryOpen && <PurposeWordingLibrary text={text} templateId={templateId} disabled={locked} onUse={item => {
        setText(item.text); setTemplateId(item.id); setLibraryOpen(false); setError('');
      }} />}
      <label>Project Purpose<textarea rows={6} disabled={locked} maxLength={40000} value={text}
        onChange={event => setText(event.target.value)} /></label>
      {pending.length > 0 && <small>Fields to complete · {pending.join(', ')}</small>}
      {resolved.length > 0 && <small>Confirmed project fields · {resolved.map(token => token + ' → ' + confirmedValue(token)).join(', ')}</small>}
      <details><summary>Project fields</summary>
        <small>Use <code>{'{{product}}'}</code>, <code>{'{{test_item}}'}</code> or <code>{'{{specification}}'}</code> for details to fill from confirmed project information.</small>
      </details>
      {conflict && <div className="purpose-conflict" role="alert">
        <strong>Another editor saved a newer Purpose.</strong>
        <p>Compare their saved wording with your draft above before saving.</p>
        <blockquote>{conflict.text || '(Empty draft)'}</blockquote>
        <button type="button" disabled={locked} onClick={() => { setSaved(conflict); setConflict(null); }}>
          Keep my edited text
        </button>
        <button type="button" disabled={locked} onClick={() => {
          setSaved(conflict); setText(conflict.text); setTemplateId(conflict.template_id); setConflict(null);
        }}>Use saved version</button>
      </div>}
      <button type="button" disabled={locked || !dirty || !!conflict} onClick={() => void save()}>Save project Purpose</button>
    </>}
  </section>;
}
