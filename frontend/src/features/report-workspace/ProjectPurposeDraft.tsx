import { UiIcon } from '../../components/common/UiIcon';
import type { ReportProjectInformation } from '../../api/reportAuthoring';
import { useEffect, useState, type ReactNode } from 'react';
import { ApiRequestError } from '../../api/client';
import { getPurposeDraft, savePurposeDraft, type PurposeDraft } from '../../api/reportPurpose';
import { PurposeWordingLibrary } from './PurposeWordingLibrary';
import './projectPurposeDraft.css';

type Props = {
  projectId: string;
  disabled?: boolean;
  onDirtyChange?: (dirty: boolean) => void;
  startup?: {
    info?: ReportProjectInformation; onSaved: () => void;
    actions: (save: () => Promise<number | undefined>, locked: boolean) => ReactNode;
  };
};

export function ProjectPurposeDraft(props: Props) {
  return <PurposeEditor key={props.projectId} {...props} />;
}

function PurposeEditor({ projectId, disabled = false, onDirtyChange, startup }: Props) {
  const [saved, setSaved] = useState<PurposeDraft | null>(null);
  const [text, setText] = useState('');
  const [templateId, setTemplateId] = useState<string | null>(null);
  const [editing,setEditing] = useState(false);
  const [typed,setTyped] = useState(false);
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

  async function save(explicit: boolean) {
    if (!saved || disabled || busy || conflict) return;
    if (!dirty && !explicit) return saved.revision;
    setBusy(true);
    setError('');
    try {
      const result = await savePurposeDraft(projectId, { expected_revision: saved.revision, text:input, template_id: templateId });
      setSaved(result);
      setText(result.text);
      setTemplateId(result.template_id);
      setTyped(false);
      startup?.onSaved();
      return result.revision;
    } catch (cause) {
      setEditing(true);
      if (cause instanceof ApiRequestError && cause.status === 409) {
        try { setConflict(await getPurposeDraft(projectId)); }
        catch { setError('Another editor saved Purpose. Your text is here. Retry to load their version.'); }
      } else {
        setError(cause instanceof Error ? cause.message : 'Could not save this draft.');
      }
    } finally { setBusy(false); }
  }

  const locked = disabled || busy || !saved;
  const suggested = !!startup && !text && !saved?.text && !typed;
  const input = suggested ? startup?.info?.suggested_purpose || '' : text;
  const canSave = dirty || (suggested && !!input);
  const display = !dirty && saved?.revision === startup?.info?.purpose_revision
    ? startup?.info?.resolved_purpose || input : input;
  const editor = !startup || editing || !!conflict;
  return <>
    <section className="project-purpose" aria-label="Chapter 1 Purpose">
      <header><h3>{startup ? '1. Purpose' : '1 · Purpose'}</h3>
        <small role="status">{busy ? 'Saving…' : dirty ? 'Unsaved changes' : suggested ? 'Suggested'
          : saved?.revision ? 'Saved to project' : saved ? 'Project draft' : ''}</small>
        {startup && <button type="button" className="report-editor-link" disabled={locked || !!conflict}
          aria-expanded={editor} aria-label={editor ? 'Collapse Purpose' : 'Edit Purpose'} onClick={() => setEditing(!editing)}>
          <UiIcon name="edit" />{editor ? 'Collapse' : 'Edit'}
        </button>}
      </header>
      {!saved && !error && <p>Loading project draft…</p>}
      {error && <p role="alert">{error} {!saved && <button type="button" onClick={() => setReload(n => n + 1)}>Retry loading draft</button>}</p>}
      {saved && <>
        {!startup && <p>Write the test purpose now. The saved wording will be used when you create the internal Word report.</p>}
        {!editor && <p className="purpose-summary">{display.split(/(\[To be confirmed\]|\{\{[^{}]+\}\})/gi)
          .map((part,i) => i % 2 ? <mark key={i}>{part}</mark> : part)}</p>}
        {editor && <>
          <label>Project Purpose<textarea rows={startup ? 3 : 6} disabled={locked} maxLength={40000} value={input}
            onChange={event => { setTyped(true); setText(event.target.value); }} /></label>
          {pending.length > 0 && <small>Fields to complete · {pending.join(', ')}</small>}
          {resolved.length > 0 && <small>Confirmed project fields · {resolved.map(token => token + ' → ' + confirmedValue(token)).join(', ')}</small>}
          <details><summary>Project fields</summary>
            <small>Use <code>{'{{product}}'}</code>, <code>{'{{test_item}}'}</code> or <code>{'{{specification}}'}</code> for details to fill from confirmed project information.</small>
          </details>
        </>}
        <button className={startup ? 'report-editor-link' : 'purpose-library-toggle'} type="button" disabled={locked}
          aria-expanded={libraryOpen} onClick={() => setLibraryOpen(open => !open)}>
          {startup && <UiIcon name="clock" />}
          {libraryOpen ? 'Hide historical wording' : startup ? 'Reuse historical wording' : 'Choose historical wording'}
        </button>
        {libraryOpen && <PurposeWordingLibrary text={input} templateId={templateId} disabled={locked} onUse={item => {
          setText(item.text); setTemplateId(item.id); setLibraryOpen(false); setEditing(true); setTyped(true); setError('');
        }} />}
        {conflict && <div className="purpose-conflict" role="alert">
          <strong>Another editor saved a newer Purpose.</strong>
          <p>Compare their saved wording with your draft above before saving.</p>
          <blockquote>{conflict.text || '(Empty draft)'}</blockquote>
          <button type="button" disabled={locked} onClick={() => { setSaved(conflict); setConflict(null); }}>
            Keep my edited text
          </button>
          <button type="button" disabled={locked} onClick={() => {
            setSaved(conflict); setText(conflict.text); setTemplateId(conflict.template_id); setTyped(false); setConflict(null);
            startup?.onSaved();
          }}>Use saved version</button>
        </div>}
        {(editor || dirty) && <button type="button" className={startup ? 'ui-secondary-action' : undefined}
          disabled={locked || !canSave || !!conflict} onClick={() => void save(true)}>Save project Purpose</button>}
      </>}
    </section>
    {startup?.actions(() => save(false),locked || !!conflict)}
  </>;
}
