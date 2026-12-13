import { UiIcon } from '../../components/common/UiIcon';
import type { ReportProjectInformation } from '../../api/reportAuthoring';
import { useEffect, useState, type ReactNode } from 'react';
import { ApiRequestError } from '../../api/client';
import { getPurposeDraft, savePurposeDraft, type PurposeDraft } from '../../api/reportPurpose';
import { PurposeWordingLibrary } from './PurposeWordingLibrary';
import { WordingText } from './WordingText';
import './projectPurposeDraft.css';

const purposeLabels:Record<string,string> = {product:'Product',test_item:'Test item',specification:'Specification'};

function PurposeSummary({text,pending}:{text:string;pending:string[]}) {
  const parts = text.split(/(\[To be confirmed\]|\{\{[^{}]+\}\})/gi);
  const matched = pending.length === (parts.length - 1) / 2;
  return <p className="purpose-summary">{parts.map((part,i) => {
    if (!(i % 2)) return part;
    const token = part.startsWith('{{') ? part : matched ? pending[(i-1)/2] : '';
    const label = purposeLabels[token.slice(2,-2)] || 'Pending project value';
    return <mark key={i} title={label} aria-label={label + ' · ' + part}>{part}</mark>;
  })}</p>;
}

type Props = {
  projectId: string;
  disabled?: boolean;
  onDirtyChange?: (dirty: boolean) => void;
  startup?: {
    info?: ReportProjectInformation; onSaved: () => void;
    actions: (save: () => Promise<number | undefined>, locked: boolean, reviewBlank:boolean) => ReactNode;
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
  const reviewBlank = !!startup && typed && !text.trim();
  const cleared = saved?.origin === 'cleared' || (!!saved?.revision && !saved.text.trim());
  const dirty = !!saved && (saved.text !== text || saved.template_id !== templateId || (reviewBlank && !cleared));
  const suggested = !!startup && !text && !saved?.text && !typed && !cleared;
  const input = suggested ? startup?.info?.suggested_purpose || '' : text;
  const tokens = input.match(/\{\{[^{}\r\n]+\}\}/g) || [];
  const fields = [...new Set(tokens)];
  const fieldValue = (token:string) => {
    const field = token.slice(2,-2);
    const value = startup?.info?.fields.find(item => item.label === purposeLabels[field])?.value?.trim();
    if (value !== undefined) return value === '[To be confirmed]' ? '' : value;
    return saved?.confirmed_fields && Object.hasOwn(saved.confirmed_fields,field) ? saved.confirmed_fields[field] : undefined;
  };
  const pending = fields.filter(token => !fieldValue(token));
  const resolved = fields.filter(token => fieldValue(token));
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
    if (!dirty && (!explicit || reviewBlank)) {
      if (explicit) setTyped(false);
      return saved.revision;
    }
    setBusy(true);
    setError('');
    try {
      const result = await savePurposeDraft(projectId, { expected_revision: saved.revision, text:reviewBlank ? '' : input, template_id: reviewBlank ? null : templateId });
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
  const canSave = dirty || (suggested && !!input);
  const display = !dirty && !cleared && saved?.revision === startup?.info?.purpose_revision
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
        {!editor && <PurposeSummary text={display} pending={tokens.filter(token => pending.includes(token))} />}
        {reviewBlank && <p role="status">Purpose will stay empty until you enter or choose wording.</p>}
        {editor && <>
          <label>Project Purpose<WordingText rows={startup ? 3 : 6} disabled={locked} maxLength={40000} text={input}
            onEdit={({start,end,inserted})=>{setTyped(true); setText(input.slice(0,start)+inserted+input.slice(end));}}/></label>
          {pending.length > 0 && <small>Fields to complete · {pending.join(', ')}</small>}
          {resolved.length > 0 && <small>{startup ? 'Available' : 'Confirmed'} project fields · {resolved.map(token => token + ' → ' + fieldValue(token)).join(', ')}</small>}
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
    {startup?.actions(() => save(false),locked || !!conflict,reviewBlank)}
  </>;
}
