import { useEffect, useRef, useState } from 'react';
import {
  previewWording, saveWording, scenarioLabels, scenariosFor, variableLabels,
  type WordingContext, type WordingPreview as Preview,
} from '../../api/reportWording';
import { ActionBar, ActionButton, IconButton } from '../../components/common/Actions';
import { WordingDifference, WordingPreview, projectIdentifier, templateParts, type SelectionRange } from './WordingPreview';
import { WordingText } from './WordingText';
import './saveWording.css';

export type TemplateDraft = {
  request:{text:string;scenario:string}; name?:string; advanced:boolean; edit:boolean;
  previous:{text:string;excluded:boolean}[];
};

type Props = {
  draft?:TemplateDraft; onDraft?:(draft:TemplateDraft)=>void;
  chapter:number; projectId:string; text:string; context:WordingContext;
  close:()=>void; saved:(message:string)=>void; useExisting:(id:string)=>void;
};

function errorMessage(cause:unknown) {
  return cause instanceof Error ? cause.message : 'Unable to check this template. Try again.';
}

function removeRange(text:string, range:SelectionRange) {
  let {start,end} = range;
  // Removing an entire paragraph also removes its separator. An inline
  // exclusion leaves unrelated paragraphs and soft breaks untouched.
  if ((!start || text[start-1] === '\n') && (text[end] === '\n' || end === text.length)) {
    if (text[end] === '\n') end++;
    else if (start) start--;
  } else if (text[start-1] === ' ' && /[ .,!?:]/.test(text[end] ?? '')) start--;
  return text.slice(0,start) + text.slice(end);
}

function reviewMessages(text:string, warnings:string[]) {
  const identifiers = [...new Set(Array.from(text.matchAll(projectIdentifier),match=>match[1]))];
  const details = /^(Replace project numbers|Remove the product, lot or part identifier)/;
  const highlight = !!identifiers.length && warnings.some(message=>details.test(message));
  const messages = [...new Set(warnings)];
  if (!highlight) return {messages,highlight};
  return {highlight,messages:[
    'Check project-specific details including '+identifiers.join(', ')+'. Exclude them or replace them with variables.',
    ...messages.filter(message=>!details.test(message)),
  ]};
}

function TemplatePreview({values,content,highlight,select,exclude,purpose}:{
  values:WordingContext['values']; content:string; highlight:boolean; purpose:boolean; select:(range:SelectionRange)=>void; exclude:(range:SelectionRange)=>void;
}) {
  const paragraphs = content.split('\n');
  if (paragraphs.length === 1) return <WordingPreview text={content} purposeFields={purpose} values={values} highlightIds={highlight} onSelect={select}/>;
  let offset = 0;
  return <div className="wording-paragraphs" role="group" aria-label="Reusable wording">
    {paragraphs.map((text,i)=>{
      const start = offset, end = start + text.length;
      offset = end+1;
      return <div className="wording-paragraph" key={i}>
        <WordingPreview text={text} purposeFields={purpose} values={values} highlightIds={highlight} selectionLabel={'Reusable paragraph '+(i+1)} onSelect={range=>
          select({start:start+range.start,end:start+range.end})}/>
        {text.trim() && <ActionButton icon="close" size="compact" onClick={()=>exclude({start,end})}>
          Exclude paragraph {i+1}</ActionButton>}
      </div>;
    })}
  </div>;
}

// Keep labels readable even when editing a template. A range touching a
// variable replaces that variable as a whole, never part of its storage key.
function editorContent(text:string, purpose:boolean) {
  if (!purpose) return {text, range:(start:number,end:number)=>({start,end})};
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
  return {
    text:parts.map(part=>part.label).join(''),
    range:(start:number,end:number)=>({start:offset(start,false),end:offset(end,start !== end)}),
  };
}

export function SaveWording({chapter,projectId,text,context,close,saved,useExisting,draft,onDraft}:Props) {
  const purpose = chapter === 1;
  const [advanced,setAdvanced] = useState(draft?.advanced ?? false);
  const [request,setRequest] = useState(draft?.request ?? {text, scenario:context.scenario});
  const [result,setResult] = useState<Preview>();
  const [name,setName] = useState(draft?.name);
  const [error,setError] = useState('');
  const [checking,setChecking] = useState(true);
  const [busy,setBusy] = useState(false);
  const [version,setVersion] = useState(false);
  const [edit,setEdit] = useState(draft?.edit ?? false);
  const [previous,setPrevious] = useState(draft?.previous ?? []);
  const [selection,setSelection] = useState<SelectionRange>();
  // Resume only the editable inputs. Refresh the preview and require a fresh version choice.
  useEffect(()=>{onDraft?.({request,name,advanced,edit,previous});},[onDraft,request,name,advanced,edit,previous]);
  const panel = useRef<HTMLFieldSetElement>(null);
  const active = useRef(true);
  useEffect(()=>{active.current = true; return ()=>{active.current=false;};},[]);
  const ready = !!result;
  useEffect(()=>{if (ready) panel.current?.scrollIntoView?.({block:'nearest'});},[ready]);
  useEffect(()=>{
    let live = true;
    const timer = window.setTimeout(()=>{
      previewWording(projectId,{chapter,...request,values:context.values}).then(data=>{
        if (live) setResult(data);
      }).catch(reason=>{if (live) setError(errorMessage(reason));})
        .finally(()=>{if (live) setChecking(false);});
    },previous.length ? 200 : 0);
    return ()=>{live = false; window.clearTimeout(timer);};
  },[projectId,chapter,request,context.values,previous.length]);

  function check(value:string, scenario:string, remember=true, excluded=false) {
    setError(''); setVersion(false); setChecking(true); setSelection(undefined);
    if (result && remember && result.text !== value) setPrevious(list=>[...list,{text:result.text,excluded}]);
    setRequest({text:value,scenario});
    if (result) setResult({...result,text:value,scenario});
  }
  const content = result?.text ?? '';
  const fields = purpose ? context.draft_values ?? context.values : context.values;
  const editable = editorContent(content,purpose);
  const {messages,highlight} = reviewMessages(content,result?.warnings ?? []);
  const selected = !!selection && selection.end > selection.start;
  const variables = templateParts(content).filter(part=>part.key);
  const similar = !checking && result?.similar;
  const identical = !!similar && similar.text.trim().replace(/\s+/g,' ') === content.trim().replace(/\s+/g,' ');
  const variant = similar && !identical;
  const title = name ?? result?.name ?? '';
  const locked = busy || checking || !!error || !result || !title.trim() || !content.trim() || !!result.warnings.length;
  function insert(value:string, range = selection) {
    const {start,end} = range ?? {start:content.length,end:content.length};
    check(content.slice(0,start)+value+content.slice(end),result!.scenario);
  }
  async function submit() {
    if (!result || locked) return;
    setBusy(true); setError('');
    try {
      await saveWording(projectId,{chapter,name:title.trim(),scenario:result.scenario,text:content,
        ...(version && variant ? {version_of:similar.id} : {})});
      const count = content.split('\n').filter(value=>value.trim()).length;
      if (active.current) saved(identical ? 'Linked this report to the existing template.'
        : 'Template saved with '+count+(count===1 ? ' paragraph.' : ' paragraphs.')+' Report text unchanged.');
    } catch (reason) {
      if (active.current) { setBusy(false); setError(errorMessage(reason)); }
    }
  }
  function exclude(range:SelectionRange) {
    check(removeRange(content,range),result!.scenario,true,true);
  }
  const options = Object.entries(variableLabels).map(([key,label])=><option key={key} value={key}>{label}</option>);
  const nameField = <label className={purpose?'save-purpose-name':undefined}>
    {purpose?'Template name':'Name'}
    <input aria-label="Name" type="text" maxLength={200} value={title} onChange={event=>setName(event.target.value)}/>
  </label>;
  const conditions = result && <label>Requires
    <select className="cl-select" value={result.scenario} onChange={event=>check(content,event.target.value)}>
      {scenariosFor(chapter).map(key=><option key={key} value={key}>{scenarioLabels[key]}</option>)}
    </select>
  </label>;
  const addVariable = <select className="cl-select" aria-label="Add variable" value=""
    onChange={e=>insert('{{'+e.target.value+'}}')}>
    <option value="" disabled>{selected?'Replace with variable':'Add variable'}</option>{options}
  </select>;
  const editButton = <ActionButton size="compact" icon="edit" variant="quiet"
    onClick={()=>{setEdit(!edit); setSelection(undefined);}}>{edit?'Preview':'Edit wording'}</ActionButton>;
  const restore = result && previous.length > 0 && <ActionButton size="compact" variant="quiet" icon="undo" onClick={()=>{
    check(previous.at(-1)!.text,result.scenario,false); setPrevious(list=>list.slice(0,-1));
  }}>Restore</ActionButton>;
  const sources = variables.map((part,index)=><div className="wording-row" key={part.start}>
    <select className="cl-select" aria-label={'Variable '+(index+1)} value={part.key}
      onChange={e=>insert('{{'+e.target.value+'}}',part)}>{options}</select>
    <span>{fields[part.key!] || 'Unavailable in this project'}</span>
  </div>);
  return <fieldset ref={panel} className={'wording-panel'+(purpose?' save-purpose':'')} disabled={busy} aria-label="Save as template">
    <div className="wording-row">
      {purpose ? result && nameField : <><strong>Save as template</strong><span>Entire Conclusions</span></>}
      <IconButton icon="close" label="Close template preview" variant="quiet" onClick={close}/>
    </div>
    {result && <>
      {!purpose && <div className="wording-fields">{nameField}{conditions}</div>}
      <div className="wording-row">
        <b>{purpose?'Template preview':'Reusable wording'}</b>
        {(selected || !purpose) && <ActionBar label="Edit reusable wording">
          {selected && <ActionButton size="compact" icon="close" variant={purpose?'quiet':'secondary'}
            onClick={()=>exclude(selection!)}>{purpose?'Exclude selection':'Exclude from template'}</ActionButton>}
          {!purpose && <>{restore}{editButton}</>}
          {addVariable}
        </ActionBar>}
      </div>
      {edit ? <WordingText text={editable.text} aria-label="Edit reusable wording" onSelect={e=>{
        const input = e.currentTarget;
        setSelection(editable.range(input.selectionStart,input.selectionEnd));
      }} onEdit={({start,end,inserted})=>insert(inserted,editable.range(start,end))}/> :
        <TemplatePreview purpose={purpose} values={fields} content={content} select={setSelection} highlight={highlight} exclude={exclude}/>}
      {purpose && (selected || restore) && <div className="save-purpose-feedback">
        {selected ? <small>Exclude or replace this selection in the template only.</small>
          : previous.at(-1)?.excluded && <small>Excluded from template only.</small>}
        {restore}
      </div>}
      {!purpose && selected && <small>Selection · {content.slice(selection!.start,selection!.end)}</small>}
      {!checking && !!result.warnings.length && <div role="alert">
        {messages.map(message=><p key={message}>{message}</p>)}
      </div>}
      {variant && <details open><summary>Similar template · {similar.name} · v{similar.version ?? 1}</summary>
        <WordingDifference before={similar.text} after={content}/>
        <details><summary>Previous wording</summary><WordingPreview text={similar.text} purposeFields={purpose}/></details>
      </details>}
      {identical && <small>This wording already exists. Saving links the source without making a duplicate.</small>}
      {purpose ? advanced && <div className="save-purpose-options">
        <div className="wording-row">{conditions}{editButton}{!selected && addVariable}</div>
        {sources}
      </div> : <details>
        <summary>Variable sources ({variables.length}) and options</summary>
        {sources}
        <small>Variables use current project information and applied Section 6 results. Select text to change only the template.</small>
      </details>}
    </>}
    {checking && <small role="status">Checking wording…</small>}
    {error && <div role="alert">{error} <ActionButton size="compact" icon="refresh"
      onClick={()=>check(request.text,request.scenario,false)}>Retry</ActionButton></div>}
    {version && variant && <p>Update {similar.name} for future reports? Earlier versions remain available.</p>}
    <ActionBar label="Save template actions" className="wording-end">
      {purpose && result && <ActionButton icon="chevron-down" variant="quiet" aria-expanded={advanced}
        onClick={()=>{setAdvanced(!advanced); if (advanced) {setEdit(false); setSelection(undefined);}}}>
        Advanced options</ActionButton>}
      {variant && !version && (!purpose || advanced) && context.templates.some(item=>item.id === similar.id && item.text === similar.text) &&
        <ActionButton icon="library" variant="quiet" onClick={()=>useExisting(similar.id)}>
          Use existing v{similar.version ?? 1}</ActionButton>}
      <ActionButton onClick={()=>version ? setVersion(false) : close()}>Cancel</ActionButton>
      {variant && !version && (!purpose || advanced) && <ActionButton icon="clock" disabled={locked} onClick={()=>setVersion(true)}>
        Save as version {(similar.version ?? 1)+1}…</ActionButton>}
      <ActionButton variant="primary" icon="save" disabled={locked} busy={busy} onClick={()=>void submit()}>
        {busy ? 'Saving…' : version && variant ? 'Confirm update' : variant ? 'Save as variant' : 'Save template'}
      </ActionButton>
    </ActionBar>
  </fieldset>;
}
