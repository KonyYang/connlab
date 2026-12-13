import { useEffect, useRef, useState } from 'react';
import {
  previewWording, saveWording, scenarioLabels, scenariosFor, variableLabels,
  type WordingContext, type WordingPreview as Preview,
} from '../../api/reportWording';
import { ActionBar, ActionButton, IconButton } from '../../components/common/Actions';
import { WordingDifference, WordingPreview, templateParts, type SelectionRange } from './WordingPreview';
import { WordingText } from './WordingText';

type Props = {
  chapter:number; projectId:string; text:string; context:WordingContext;
  close:()=>void; saved:(message:string)=>void;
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

export function SaveWording({chapter,projectId,text,context,close,saved}:Props) {
  const [request,setRequest] = useState({text, scenario:context.scenario});
  const [result,setResult] = useState<Preview>();
  const [name,setName] = useState<string>();
  const [error,setError] = useState('');
  const [checking,setChecking] = useState(true);
  const [busy,setBusy] = useState(false);
  const [version,setVersion] = useState(false);
  const [edit,setEdit] = useState(false);
  const [previous,setPrevious] = useState<string[]>([]);
  const [selection,setSelection] = useState<SelectionRange>();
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

  function check(value:string, scenario:string, remember=true) {
    setError(''); setVersion(false); setChecking(true); setSelection(undefined);
    if (result && remember && result.text !== value) setPrevious(list=>[...list,result.text]);
    setRequest({text:value,scenario});
    if (result) setResult({...result,text:value,scenario});
  }
  const content = result?.text ?? '';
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
  const options = Object.entries(variableLabels).map(([key,label])=><option key={key} value={key}>{label}</option>);
  return <fieldset ref={panel} className="wording-panel" disabled={busy} aria-label="Save as template">
    <div className="wording-row">
      <strong>Save as template</strong><span>Entire {chapter === 1 ? 'Purpose' : 'Conclusions'}</span>
      <IconButton icon="close" label="Close template preview" variant="quiet" onClick={close}/>
    </div>
    {result && <>
      <div className="wording-fields">
        <label>Name<input type="text" maxLength={200} value={title} onChange={event=>setName(event.target.value)}/></label>
        <label>Requires<select value={result.scenario} onChange={event=>check(content,event.target.value)}>
          {scenariosFor(chapter).map(key=><option key={key} value={key}>{scenarioLabels[key]}</option>)}
        </select></label>
      </div>
      <div className="wording-row">
        <b>Reusable wording</b>
        <ActionBar label="Edit reusable wording">
          {selected && <ActionButton size="compact" icon="close"
            onClick={()=>check(removeRange(content,selection!),result.scenario)}>Exclude from template</ActionButton>}
          {!!previous.length && <ActionButton size="compact" variant="quiet" icon="undo" onClick={()=>{
            check(previous.at(-1)!,result.scenario,false); setPrevious(list=>list.slice(0,-1));
          }}>Restore</ActionButton>}
          <ActionButton size="compact" icon="edit" variant="quiet" onClick={()=>{setEdit(!edit); setSelection(undefined);}}>
            {edit?'Preview':'Edit wording'}</ActionButton>
          <select className="cl-select" aria-label="Add variable" value="" onChange={e=>insert('{{'+e.target.value+'}}')}>
            <option value="" disabled>{selected?'Replace with variable':'Add variable'}</option>{options}
          </select>
        </ActionBar>
      </div>
      {edit ? <WordingText text={content} aria-label="Edit reusable wording" onSelect={e=>{
        const input = e.currentTarget;
        setSelection({start:input.selectionStart,end:input.selectionEnd});
      }} onEdit={({start,end,inserted})=>insert(inserted,{start,end})}/> :
        <WordingPreview text={content} values={context.values} onSelect={setSelection}/>}
      {selected && <small>Selection · {content.slice(selection!.start,selection!.end)}</small>}
      {!checking && !!result.warnings.length && <div role="alert">
        {result.warnings.map(message=><p key={message}>{message}</p>)}
        Select the project detail in the preview to exclude it or replace it with a variable.
      </div>}
      {variant && <details open><summary>Similar template · {similar.name} · v{similar.version ?? 1}</summary>
        <WordingDifference before={similar.text} after={content}/>
        <details><summary>Previous wording</summary><WordingPreview text={similar.text}/></details>
      </details>}
      {identical && <small>This wording already exists. Saving links the source without making a duplicate.</small>}
      <details>
        <summary>Variable sources ({variables.length}) and options</summary>
        {variables.map((part,index)=><div className="wording-row" key={part.start}>
          <select className="cl-select" aria-label={'Variable '+(index+1)} value={part.key}
            onChange={e=>insert('{{'+e.target.value+'}}',part)}>{options}</select>
          <span>{context.values[part.key!] || 'Unavailable in this project'}</span>
        </div>)}
        <small>Variables use current project information and applied Section 6 results. Select text to change only the template.</small>
      </details>
    </>}
    {checking && <small role="status">Checking wording…</small>}
    {error && <div role="alert">{error} <ActionButton size="compact" icon="refresh"
      onClick={()=>check(request.text,request.scenario,false)}>Retry</ActionButton></div>}
    {version && variant && <p>Update {similar.name} for future reports? Earlier versions remain available.</p>}
    <ActionBar label="Save template actions" className="wording-end">
      <ActionButton onClick={()=>version ? setVersion(false) : close()}>Cancel</ActionButton>
      {variant && !version && <ActionButton icon="clock" disabled={locked} onClick={()=>setVersion(true)}>
        Save as version {(similar.version ?? 1)+1}…</ActionButton>}
      <ActionButton variant="primary" icon="save" disabled={locked} busy={busy} onClick={()=>void submit()}>
        {busy ? 'Saving…' : version && variant ? 'Confirm update' : variant ? 'Save as variant' : 'Save template'}
      </ActionButton>
    </ActionBar>
  </fieldset>;
}
