import { useEffect, useRef, useState } from 'react';
import {
  previewWording, saveWording, variableLabels,
  type WordingContext, type WordingPreview as Preview, type WordingTemplate,
} from '../../api/reportWording';
import { ActionBar, ActionButton } from '../../components/common/Actions';
import { projectIdentifier, templateParts, type SelectionRange } from './WordingPreview';
import { ReportDialog } from './ReportDialog';
import { WordingText } from './WordingText';
import './saveWording.css';

export type TemplateDraft = {
  request:{text:string;scenario:string}; name?:string; target?:WordingTemplate;
  previous:{text:string}[];
};

type Props = {
  draft?:TemplateDraft; onDraft?:(draft:TemplateDraft)=>void;
  chapter:number; projectId:string; text:string; context:WordingContext;
  close:()=>void; saved:(message:string,template:WordingTemplate)=>void;
  target?:WordingTemplate; applied?:WordingTemplate; returnFocusTarget?:HTMLElement|null;
};

function errorMessage(cause:unknown) {
  return cause instanceof Error ? cause.message : 'Unable to check this template. Try again.';
}

function reviewMessages(text:string, warnings:string[]) {
  const identifiers = [...new Set(Array.from(text.matchAll(projectIdentifier),match=>match[1]))];
  const details = /^(Replace project numbers|Remove the product, lot or part identifier)/;
  const highlight = !!identifiers.length && warnings.some(message=>details.test(message));
  const messages = [...new Set(warnings)];
  if (!highlight) return messages;
  return [
    'Check project-specific details including '+identifiers.join(', ')+'. Exclude them or replace them with variables.',
    ...messages.filter(message=>!details.test(message)),
  ];
}

// Keep labels readable even when editing a template. A range touching a
// variable replaces that variable as a whole, never part of its storage key.
function editorContent(text:string) {
  const parts = templateParts(text).map(part=>({...part, label:part.key ? '['+part.value+']' : part.value}));
  function offset(index:number, right:boolean) {
    for (const part of parts) {
      if (index === 0) return part.start;
      if (index < part.label.length) {
        return part.key ? (right ? part.end : part.start) : part.start + index;
      }
      index -= part.label.length;
    }
    return text.length;
  }
  let position = 0;
  const marks = parts.flatMap(part=>{
    const start = position;
    position += part.label.length;
    return part.key ? [{start,end:position}] : [];
  });
  return {
    marks, text:parts.map(part=>part.label).join(''),
    range:(start:number,end:number)=>({start:offset(start,false),end:offset(end,start !== end)}),
  };
}

const purposeVariables = ['product','test_item','group_scope','specification','section','test_standard','test_name',
  'preconditioning','ambient','airflow_limit','cutoff_date','retest_scope','change'];

const conclusionVariables = ['product','specification','section','test_item','test_name','max_rise',
  'current','ambient','airflow_limit','preconditioning','cutoff_date','retest_scope','change'];

export function SaveWording({chapter,projectId,text,context,close,saved,draft,onDraft,target,applied,returnFocusTarget}:Props) {
  const purpose = chapter === 1;
  const source = draft?.target ?? target;
  const variables = purpose ? purposeVariables : conclusionVariables;
  // A new conclusion is classified from the actual sentence. Only an existing
  // evidence statement retains its required interim, retest or exception type.
  function inferScenario(value:string) {
    if (purpose) return source?.scenario ?? (Object.keys(context.values).length ? 'auto' : 'custom');
    return value.includes('{{statement}}') ? (source ?? applied)?.scenario ?? 'auto' : 'auto';
  }
  const [request,setRequest] = useState(draft?.request ?? {
    text:source?.text ?? text, scenario:inferScenario(source?.text ?? text),
  });
  const original = !source && applied && (request.text === text || request.text === applied.text) ? applied : undefined;
  const [result,setResult] = useState<Preview>();
  const [error,setError] = useState('');
  const [checking,setChecking] = useState(true);
  const [busy,setBusy] = useState(false);
  const [previous,setPrevious] = useState(draft?.previous ?? []);
  const [selection,setSelection] = useState<SelectionRange>();
  // Resume only editable inputs. Re-run validation against the current library.
  useEffect(()=>{
    onDraft?.({request,target:source,previous});
  },[onDraft,request,source,previous]);
  const active = useRef(true);
  useEffect(()=>{active.current = true; return ()=>{active.current=false;};},[]);
  useEffect(()=>{
    if (!request.text.trim()) {
      setChecking(false);
      setResult(undefined);
      return;
    }
    let live = true;
    const timer = window.setTimeout(()=>{
      const proposal = original ? {text:original.text,scenario:original.scenario,values:{}}
        : {...request,values:source ? {} : context.values};
      previewWording(projectId,{chapter,...proposal,...(source ? {version_of:source.id} : {})}).then(data=>{
        if (live) setResult(data);
      }).catch(reason=>{if (live) setError(errorMessage(reason));})
        .finally(()=>{if (live) setChecking(false);});
    },previous.length ? 200 : 0);
    return ()=>{live = false; window.clearTimeout(timer);};
  },[projectId,chapter,request,context.values,previous.length,source,original]);

  function check(value:string, remember=true) {
    setError(''); setChecking(true); setSelection(undefined);
    if (result && remember && result.text !== value) setPrevious([{text:result.text}]);
    setRequest({text:value,scenario:inferScenario(value)});
    if (result) setResult({...result,text:value});
  }
  const content = result?.text ?? request.text;
  const editable = editorContent(content);
  const messages = reviewMessages(content,result?.warnings ?? []);
  const selected = !!selection && selection.end > selection.start;
  const title = result?.name ?? '';
  const locked = busy || checking || !!error || !result || !title.trim() || !content.trim() || !!result.warnings.length;
  function insert(value:string) {
    const {start,end} = selection ?? {start:content.length,end:content.length};
    check(content.slice(0,start)+value+content.slice(end));
  }
  async function submit() {
    if (!result || locked) return;
    setBusy(true); setError('');
    try {
      const versionOf = source?.id;
      const template = await saveWording(projectId,{chapter,name:title.trim(),scenario:result.scenario,text:content,
        auto_name:true, ...(versionOf ? {version_of:versionOf} : {})});
      const count = content.split('\n').filter(value=>value.trim()).length;
      if (!active.current) return;
      if (template.reused) saved('Already saved as '+template.name+'.',template);
      else if (template.saved_variant) saved('Scope changed. Saved separately as '+template.name+'.',template);
      else if (source) saved('Template updated.',template);
      else saved('Template saved with '+count+(count===1 ? ' paragraph.' : ' paragraphs.'),template);
    } catch (reason) {
      if (active.current) { setBusy(false); setError(errorMessage(reason)); }
    }
  }
  const restore = result && previous.length > 0 && <ActionButton size="compact" variant="quiet" icon="undo" onClick={()=>{
    check(previous.at(-1)!.text,false); setPrevious(list=>list.slice(0,-1));
  }}>Restore</ActionButton>;
  return <ReportDialog title={source ? 'Edit template' : 'Save as template'} busy={busy}
    onClose={close} returnFocusTarget={returnFocusTarget ?? null}>
    <fieldset className="purpose-template-editor" disabled={busy}>
      <WordingText text={editable.text} templateMarks={editable.marks} aria-label="Wording"
        onSelect={event=>{
          const input = event.currentTarget;
          setSelection(editable.range(input.selectionStart,input.selectionEnd));
        }}
        onEdit={({start,end,inserted})=>{
          const range = editable.range(start,end);
          const next = content.slice(0,range.start)+inserted+content.slice(range.end);
          check(next);
        }}/>
      <ActionBar label="Edit wording" className="purpose-variable-tools">
        <select className="cl-select" aria-label="Set replacement field" value="" disabled={!selected || !result}
          onChange={event=>insert('{{'+event.target.value+'}}')}>
          <option value="" disabled>Set replacement field</option>
          {variables.map(key=><option key={key} value={key}>{variableLabels[key]}</option>)}
        </select>
        {restore}
      </ActionBar>
      {checking && !result && <small role="status">Preparing template…</small>}
      {!checking && messages.length>0 && <p role="alert">{messages.join(' ')}</p>}
      {error && <div role="alert">{error} <ActionButton size="compact" icon="refresh"
        onClick={()=>check(request.text,false)}>Retry check</ActionButton></div>}
      <ActionBar label="Save template actions" className="purpose-template-dialog-actions">
        <ActionButton onClick={close}>Cancel</ActionButton>
        <ActionButton variant="primary" icon="save" disabled={locked} busy={busy} onClick={()=>void submit()}>
          Save template
        </ActionButton>
      </ActionBar>
    </fieldset>
  </ReportDialog>;
}
