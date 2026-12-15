import {memo, useLayoutEffect, useRef, useState, type KeyboardEvent} from 'react';
import type {Outcome, WorksheetIdentity, WorksheetWord} from '../../api/resultsWorksheet';
import {ActionButton, IconButton} from '../../components/common/Actions';
import type {compareGroup} from './worksheetComparison';
import {rowKey, type Entry, type Row, type WorksheetEdits} from './worksheetEdits';

type Match = ReturnType<typeof compareGroup>['rows'][number];
export function identify(group:string,match:Match):WorksheetIdentity {
  return {group_id:group,row_id:match.step.row_id,step_token:match.step.token};
}
export function original(group:string,match:Match,word?:WorksheetWord):Row {
  const [result,comment]=match.values.slice(4);
  return {...identify(group,match),basis:word?.basis ?? '',base_result:result,base_comment:comment,
    result,comment,observation:''};
}
const labels:Record<Outcome,string>={pass:'Pass',fail:'Fail',not_applicable:'N/A',pending:'Pending'};
function localTime(iso:string) {
  const date=new Date(iso);
  return Number.isFinite(date.valueOf()) ? date.toLocaleString(undefined,{dateStyle:'short',timeStyle:'short'}) : iso;
}
function baseIsWord(word?:WorksheetWord) {
  return !!word?.basis && word.basis!=='none';
}
function outcome(entry?:Entry) {
  if (entry?.status) return entry.saved?.decision ? 'Review again' : '';
  return entry?.saved?.decision ? labels[entry.saved.decision.outcome] : '';
}
type Common = {
  match:Match; group:string; word?:WorksheetWord; edits?:WorksheetEdits; disabled?:boolean;
  entry?:Entry; blocked:boolean;
};
function context({match,group,word,edits,disabled,entry,blocked}:Common) {
  const base=original(group,match,word);
  const value=entry?.value ?? base;
  const stale=!!entry && (value.basis!==base.basis || value.base_result!==base.result || value.base_comment!==base.comment);
  const allowed=!!(edits?.data.editable && !disabled && word?.basis && word.status!=='unavailable' && !match.unmatched);
  const locked=entry?.needsRefresh || stale || entry?.status==='confirming' || entry?.status==='conflict';
  const review=!word?.basis || stale || blocked || match.unmatched || match.differences.includes(2);
  return {base,value,stale,allowed,locked,review,key:rowKey(base)};
}
function move(event:KeyboardEvent<HTMLTextAreaElement>,column:string,composing:boolean) {
  if (composing || event.nativeEvent.isComposing || event.keyCode===229) return;
  const input=event.currentTarget;
  const table=input.closest('tbody');
  if (!table) return;
  const vertical=event.key==='Enter' && !event.shiftKey && !event.altKey;
  if (!vertical && event.key!=='Tab') return;
  const cells=Array.from(table.querySelectorAll<HTMLTextAreaElement>(vertical?
    'textarea[data-field="'+column+'"]:enabled':'textarea[data-field]:enabled'));
  const next=cells[cells.indexOf(input)+(event.shiftKey?-1:1)];
  if (!next && !vertical) return;
  event.preventDefault();
  if (next) next.focus();
  else input.blur();
}

type Field='result'|'comment';
function CellInput({field,value,edits,locked}:{field:Field;value:Row;edits:WorksheetEdits;locked:boolean}) {
  const input=useRef<HTMLTextAreaElement>(null);
  const composing=useRef(false);
  const key=rowKey(value);
  useLayoutEffect(()=>{
    const node=input.current;
    if (!node) return;
    const resize=()=>{
      node.style.height='auto';
      node.style.height=(node.scrollHeight+2)+'px';
    };
    resize();
    window.addEventListener('resize',resize);
    return ()=>window.removeEventListener('resize',resize);
  },[value[field]]);
  return <textarea ref={input} data-field={field} disabled={locked} rows={1} maxLength={16384}
    aria-label={'Step '+value.step_token+(field==='result'?' Result':' Comment')}
    value={value[field]}
    onChange={event=>edits.change({...value,[field]:event.target.value})}
    onCompositionStart={()=>{composing.current=true;edits.compose(key,true);}}
    onCompositionEnd={()=>{composing.current=false;edits.compose(key,false);}}
    onKeyDown={event=>move(event,field,composing.current)}
    onBlur={()=>{composing.current=false;edits.compose(key,false);edits.flush(key);}}/>;
}
export const WorksheetRow=memo(function WorksheetRow(props:Common & {
  selected:boolean; select:(match:Match)=>void;
}) {
  const {match,selected,edits,entry}=props;
  const {step,values,baseline,differences,unmatched}=match;
  const {value,allowed,locked,review,stale}=context(props);
  const decision=entry?.saved?.decision;
  const verdict=review ? (decision?'Review again':'') : outcome(entry);
  return <tr className={selected?'is-target':undefined} onFocus={()=>props.select(match)}>
    {values.map((text,i)=>{
      const field=i===4?'result':i===5?'comment':undefined;
      const showInput=field && edits && allowed;
      return <td key={i} data-result={i===4?'':undefined} className={showInput?'c6-entry':undefined}
        tabIndex={i===4?-1:undefined}
        aria-label={i===4?'Step '+step.token+' Result':undefined}
        onClick={event=>{if (event.target===event.currentTarget) props.select(match);}}>
        {field && edits && allowed ? <CellInput field={field} value={value} edits={edits} locked={locked}/> :
          field && entry && !unmatched ? value[field] : text}
        {field && entry && !unmatched && baseIsWord(props.word) && (text!==value[field] || stale) &&
          <details className="c6-note"><summary>Word original</summary>{text || '(blank)'}</details>}
        {i===4 && unmatched && <span className="c6-difference">Unmatched</span>}
        {i===5 && verdict && <span className="c6-verdict" data-outcome={verdict}
          title={decision ? decision.confirmed_by+' · '+decision.confirmed_at : undefined}>{verdict==='Review again'?verdict:'Decision · '+verdict}</span>}
        {differences.includes(i) && <details className="c6-difference"><summary>Matrix differs</summary>
          <span>{baseline[i] || '(blank)'}</span></details>}
      </td>;
    })}
  </tr>;
});

export function WorksheetTools(props:Common) {
  const {edits,entry,match,blocked}=props;
  const {value,key,base,locked,review,allowed,stale}=context(props);
  const [expanded,expand]=useState(false);
  const [operator,setOperator]=useState('');
  const [choice,choose]=useState<Outcome|''>('');
  const [shortcut,remember]=useState<{field:Field;before:string;after:string}>();
  function replace(field:Field,text:string) {
    if (!text || !edits || value[field]===text) return;
    remember({field,before:value[field],after:text});
    edits.change({...value,[field]:text});
  }
  const pending=entry?.status;
  const confirming=pending==='confirming';
  const decision=entry?.saved?.decision;
  const ready=allowed && !locked && !review && match.step.qualitative;
  const status=entry?.status;
  const latest=entry?.latest;
  const note=blocked?'Professional data linked. Check the source in the full report.':
    match.differences.includes(2)?'Requirements differ. Check the Matrix and Word before confirming.':'';
  if (!edits) return null;
  return <>
    <div className="c6-tools">
      <span className="c6-step-name"><strong>Step {match.step.token}</strong> · {match.step.test}</span>
      {allowed && !locked && shortcut && value[shortcut.field]===shortcut.after &&
        <IconButton label="Undo quick selection" icon="undo" onClick={()=>{
          edits.change({...value,[shortcut.field]:shortcut.before});
          remember(undefined);
        }}/>}
      {ready && <select aria-label="Insert observation wording" value="" onChange={event=>{
        replace('result',event.target.value);
      }}>
        <option value="">Insert wording…</option>
        {(match.step.wordings ?? ['No detriment','No damage','No visible damage']).map(text=>
          <option key={text}>{text}</option>)}
      </select>}
      {allowed && !locked && <select aria-label="Set report comment" value="" onChange={event=>{
        replace('comment',event.target.value);
      }}>
        <option value="">Comment…</option><option>Pass</option><option>Fail</option><option>N/A</option>
      </select>}
      {allowed && match.step.qualitative && !review &&
        <ActionButton icon="edit" size="compact" variant={expanded?'secondary':'primary'}
          aria-expanded={expanded} disabled={locked} onClick={()=>expand(!expanded)}>
          {expanded?'Close review':'Confirm result'}
        </ActionButton>}
    </div>
    {note && <div className="c6-note">{note}</div>}
    {decision && !pending && !review && <div className="c6-note">
      {labels[decision.outcome]} · {decision.confirmed_by} · {localTime(decision.confirmed_at)} · {value.observation}
    </div>}
    {expanded && allowed && !review && <div className="c6-review">
      <div className="c6-criteria">
        <strong>Requirement</strong> {match.step.requirement || 'Not specified'}
        {match.step.condition && <> · <strong>Condition</strong> {match.step.condition}</>}
      </div>
      <label>Actual observation
        <textarea aria-label="Actual observation" rows={2} value={value.observation} disabled={locked} maxLength={16384}
          onChange={event=>edits.change({...value,observation:event.target.value})}
          onCompositionStart={()=>edits.compose(key,true)} onCompositionEnd={()=>edits.compose(key,false)}
          onBlur={()=>{edits.compose(key,false);edits.flush(key);}}/>
      </label>
      <ActionButton icon="copy" size="compact" disabled={locked || !value.result.trim()}
        onClick={()=>edits.change({...value,observation:value.result})}>Use Result</ActionButton>
      <label>Decision<select aria-label="Decision" value={choice} disabled={locked}
        onChange={event=>choose(event.target.value as Outcome|'')}>
        <option value="">Select…</option>
        {Object.entries(labels).map(([id,label])=><option key={id} value={id}>{label}</option>)}
      </select></label>
      <label>Engineer<input aria-label="Engineer" value={operator} disabled={locked} maxLength={120}
        onChange={event=>setOperator(event.target.value)}/></label>
      <ActionButton icon="save" variant="primary" size="compact" busy={confirming}
        disabled={!ready || !choice || !operator.trim() || !value.observation.trim() ||
          status==='failed' || status==='saving' || (!status && decision?.outcome===choice)}
        onClick={()=>{if (choice) {edits.confirm(value,choice,operator.trim());choose('');}}}>Confirm observation</ActionButton>
    </div>}
    {stale && <div className="c6-warning" role="alert">
      Word has changed. Compare both versions before using the draft. No decision is carried over.
      <div>Previous Word · {value.base_result || '(blank)'} · {value.base_comment || '(blank)'}</div>
      <div>Current Word · {base.result || '(blank)'} · {base.comment || '(blank)'}</div>
      <div>Draft · {value.result} · {value.comment} · {value.observation}</div>
      {allowed && !entry?.needsRefresh && (!status || status==='failed') && <ActionButton icon="file" size="compact" onClick={()=>edits.change(base)}>
        Use current Word</ActionButton>}
      {allowed && !entry?.needsRefresh && (!status || status==='failed') && <ActionButton icon="refresh" size="compact" onClick={()=>
        edits.change({...base,result:value.result,comment:value.comment,observation:value.observation})}>
        Keep draft against this Word</ActionButton>}
    </div>}
    {entry && (status==='conflict' || status==='failed' || status==='rejected') && <div role="alert" className="c6-warning">
      {entry.message}
      {latest && <>
        <div>My input · {value.result} · {value.comment} · {value.observation}</div>
        <div>Latest v{latest.version} · {latest.result} · {latest.comment} · {latest.observation} {latest.decision && '· '+labels[latest.decision.outcome]+' · '+latest.decision.confirmed_by}</div>
        <ActionButton size="compact" icon="refresh" onClick={()=>edits.discard(key)}>Use latest</ActionButton>
        {latest.basis===value.basis && !stale && allowed &&
          <ActionButton size="compact" icon="save" onClick={()=>edits.keepMine(key)}>Save mine as new draft</ActionButton>}
      </>}
      {status==='failed' && allowed && !stale && <ActionButton icon="refresh" size="compact"
        onClick={()=>edits.retry(key)}>{entry.retry && 'outcome' in entry.retry?'Retry confirmation':'Retry save'}</ActionButton>}
      {!latest && <ActionButton size="compact" icon="undo" onClick={()=>edits.discard(key)}>Discard local changes</ActionButton>}
    </div>}
  </>;
}
