import {useLayoutEffect, useMemo, useRef, useState} from 'react';
import type {WorksheetGroup, WorksheetPlan, WorksheetReviewAction, WorksheetWord} from '../../api/resultsWorksheet';
import {ActionBar, ActionButton, IconButton} from '../../components/common/Actions';
import {rowKey,type WorksheetEdits} from './worksheetEdits';
import {WorksheetLeader, useWorksheetLeader} from './WorksheetLeader';
import {useQuickLookup} from './TestedProgress';
import {scopeReason,useInternalReport} from './reportContentMode';
import {
  previousSuggestions, previewRows, worksheetCandidates,
  type Filter, type Preview, type Review,
} from './worksheetScope';

type Props={
  plan:WorksheetPlan; group:WorksheetGroup; word:WorksheetWord; blocked:Set<string>; edits:WorksheetEdits;
  pending:boolean; initial:'fill'|'review'; close:(message?:string)=>void;
};

function label(group:WorksheetGroup) {
  return group.label.replace(/^group\s+/i,'');
}

// The row and the group confirmation controls live outside the bulk dialog.
// Bind all three to the same execution snapshot while this sheet is mounted.
export function WorksheetTestingGuard({edits}:{edits:WorksheetEdits}) {
  const lookup=useQuickLookup();
  useLayoutEffect(()=>{
    edits.testing=lookup;
    return ()=>{edits.testing=undefined;};
  },[edits,lookup]);
  return null;
}
const count=(n:number,noun:string)=>n+' '+noun+(n===1?'':'s');
function tally(labels:string[]) {
  const counts=new Map<string,number>();
  for (const name of labels) counts.set(name,(counts.get(name) ?? 0)+1);
  return [...counts].map(([name,n])=>name+' × '+n).join(' · ');
}

function ScopeControls({plan,filter,change,locked}:{
  plan:WorksheetPlan;filter:Filter;change:(value:Filter)=>void;locked:boolean;
}) {
  const {groups,picked}=filter;
  const fields=plan.groups.flatMap(g=>g.rows).filter(r=>r.normal_result);
  return <>
    <ActionBar label="Completed test scope" className="c6-scope">
      <strong>Completed tests</strong>
      {(['current','pick','all'] as const).map(scope=><ActionButton key={scope} size="compact"
        disabled={locked} aria-pressed={groups===scope} variant={groups===scope?'secondary':'quiet'}
        onClick={()=>change({...filter,groups:scope})}>
        {{current:'Current group',pick:'Choose groups',all:'All groups'}[scope]}
      </ActionButton>)}
      {(['category','phase'] as const).map(field=>
        <select key={field} aria-label={'Test '+field} disabled={locked} value={filter[field]}
          onChange={event=>change({...filter,[field]:event.target.value})}>
          <option value="">{field==='phase'?'All phases':'All categories'}</option>
          {[...new Set(fields.map(row=>row[field]).filter(Boolean))].map(item=>
            <option key={item} value={item}>{item}</option>)}
        </select>)}
    </ActionBar>
    {groups==='pick' && <div className="c6-pick">{plan.groups.map(g=>
      <label key={g.id}><input type="checkbox" aria-label={'Include group '+label(g)}
        disabled={locked} checked={picked.includes(g.id)}
        onChange={event=>change({...filter,picked:event.target.checked?
          [...picked,g.id]:picked.filter(id=>id!==g.id)})}/>{label(g)}</label>)}</div>}
  </>;
}

function ScopeSummary({included,rows}:{included:Preview[];rows:Preview[]}) {
  const internal=useInternalReport();
  const excluded=rows.filter(row=>row.reason);
  const groups=[...new Set(included.map(row=>label(row.group)))];
  const samples=[...new Set(included.map(row=>row.step.samples).filter(Boolean))];
  const notes=[...new Set(included.filter(r=>r.step.sample_note).map(r=>label(r.group)+' · '+r.step.sample_note))];
  return <div className="c6-counts" aria-live="polite">
    <strong>{included.length} selected</strong>
    {groups.length>0 && <span>{count(groups.length,'group')} · {groups.join(', ')}</span>}
    {included.length>0 && <span>{tally(included.map(({step})=>step.phase || 'Unspecified'))}</span>}
    {samples.length>0 && <span>Samples · {samples.join(', ')}</span>}
    {notes.map(note=><span key={note}>{note}</span>)}
    <strong>{excluded.length} excluded</strong>
    {excluded.length>0 && <span>{tally(excluded.map(row=>scopeReason(row.reason,internal)))}</span>}
  </div>;
}

function ScopeDetails({rows,review,locked,toggle}:{
  rows:Preview[];review:boolean;locked:boolean;toggle:(row:Preview)=>void;
}) {
  const internal=useInternalReport();
  const [open,setOpen]=useState(false);
  return <details className="c6-details" onToggle={event=>setOpen(event.currentTarget.open)}>
    <summary>Review steps</summary>
    {open && <div className="c6-items">
      {rows.map((row,i)=>{
        const {step,group,value,reason}=row;
        const name=label(group)+' · '+step.token;
        const include=reason==='Excluded by you';
        return <div key={row.key+i} className="c6-item" data-excluded={!!reason}>
          <strong>{name}</strong>
          <span>{step.test} · {step.phase || 'Unspecified'}<br/>Samples · {step.samples || 'Not specified'}{step.sample_note && <><br/>{step.sample_note}</>}</span>
          <span>{step.requirement || 'Check requirement'}{step.condition && <><br/>{step.condition}</>}
            {step.execution_issue && <><br/>{step.description}{step.method && <><br/>{step.method}</>}</>}
          </span>
          <span>{reason==='Incomplete testing'?step.execution_issue:scopeReason(reason,internal) || value.result}</span>
          {(!reason || include) && <ActionButton size="compact" icon={include?'plus':'close'} variant="quiet"
            disabled={locked} aria-label={(include?'Include ':'Exclude ')+name}
            title={review && !value.base_result?'Remove this unsigned suggestion':undefined} onClick={()=>toggle(row)}>
            {include?'Include':'Exclude'}
          </ActionButton>}
        </div>;
      })}
    </div>}
  </details>;
}

function ConfirmScope({included,locked,busy,confirm,issue,fresh}:{
  fresh:boolean;
  included:Preview[];locked:boolean;busy:boolean;confirm:(signer:string)=>void;issue:string;
}) {
  const leader=useWorksheetLeader(issue);
  // The new button can occupy Fill's screen position. A double-click must
  // not turn an unsigned suggestion into an engineering decision.
  const [armed,arm]=useState(!fresh);
  useLayoutEffect(()=>{
    if (!fresh) return;
    const timer=window.setTimeout(()=>arm(true),600);
    return ()=>window.clearTimeout(timer);
  },[fresh]);
  return <>
    <WorksheetLeader leader={leader} locked={locked}/>
    <ActionButton size="compact" icon="save" variant="primary" busy={busy}
      disabled={!armed || locked || !included.length || !leader.signer}
      onClick={()=>confirm(leader.signer)}>Confirm {count(included.length,'result')}</ActionButton>
  </>;
}

export function WorksheetBatch({plan,group,word,blocked,edits,pending,initial,close}:Props) {
  const entries=edits.snapshot;
  const lookup=useQuickLookup();
  const retests=edits.data.retest_reviews;
  const candidates=useMemo(()=>worksheetCandidates(plan,word,blocked,new Set(retests?.map(rowKey))),
    [plan,word,blocked,retests]);
  const [previous]=useState(()=>previousSuggestions(entries));
  const [review,setReview]=useState<Review|undefined>(()=>{
    if (initial==='fill') return;
    const active=[...previous].find(([,keys])=>candidates.some(r=>r.group===group && keys.has(r.key)));
    const first=active ?? [...previous][0];
    if (!first) return;
    const [id,keys]=first;
    return {id,keys};
  });
  const [filter,change]=useState<Filter>({groups:'current',picked:[group.id],category:'',phase:''});
  const [except,setExcept]=useState(new Set<string>());
  const rows=previewRows(candidates,entries,group.id,filter,except,review).map(row=>
    lookup && !row.reason && !lookup(row.key).eligible ? {...row,reason:'Check Tested and group status'} : row);
  const included=rows.filter(row=>!row.reason);
  const removable=included.filter(row=>!row.base.result && !row.base.comment);
  const locked=pending || edits.batchBusy || edits.batchRetryable || edits.snapshotBusy;
  const action=useRef<{type:WorksheetReviewAction;keys:Set<string>}|undefined>(undefined);
  const response=edits.lastBatch;
  useLayoutEffect(()=>{
    const sent=action.current;
    if (!sent || !response) return;
    action.current=undefined;
    const n=response.rows.length;
    if (sent.type==='suggest' && n) setReview({id:response.batch_id,keys:sent.keys});
    if (sent.type==='confirm') close(n ? count(n,'result')+' confirmed' : undefined);
    if (sent.type==='remove' && n && !included.length) close(count(n,'suggestion')+' removed');
  },[response,close,included.length]);
  function submit(type:WorksheetReviewAction,selection:Preview[],leader?:string) {
    if (locked || !selection.length) return;
    action.current={type,keys:new Set(rows.map(r=>r.key))};
    void edits.batch(type,selection.map(row=>row.value),leader);
  }
  function toggle(row:Preview) {
    if (review && !row.base.result && !row.base.comment) return submit('remove',[row]);
    const next=new Set(except);
    if (next.has(row.key)) next.delete(row.key);
    else next.add(row.key);
    setExcept(next);
  }
  return <section className="c6-batch" aria-label="Normal qualitative results">
    <div className="c6-scope-header">
      {!review ? <ScopeControls plan={plan} filter={filter} change={change} locked={locked}/> :
        <div className="c6-scope">
          <strong>Review Pass drafts</strong>
          {initial==='review' && previous.size>1 &&
            <select disabled={locked} aria-label="Draft batch" value={review.id} onChange={event=>{
              const id=event.target.value;
              setReview({id,keys:previous.get(id)!});
            }}>
              {[...previous].map(([id,keys],i)=><option key={id} value={id}>
                Batch {i+1} · {count(keys.size,'draft')}
              </option>)}
            </select>}
          <span>{tally(included.map(row=>row.value.result))}</span>
        </div>}
      <IconButton label="Close batch" icon="close" variant="quiet" disabled={locked} onClick={()=>close()}/>
    </div>
    <ScopeSummary included={included} rows={rows}/>
    <ScopeDetails rows={rows} review={!!review} locked={locked} toggle={toggle}/>
    <div className="c6-submit">
      <span className="c6-intent">{review ?
        'I completed these tests under the stated conditions, covered all assigned samples and observed these results.' :
        'Fill adds text to the internal report. Confirm separately after testing.'}</span>
      {review ? <>
        {removable.length>0 && <ActionButton icon="undo" size="compact" disabled={locked}
          onClick={()=>submit('remove',removable)}>Undo suggestions</ActionButton>}
        <ConfirmScope fresh={initial==='fill'} included={included} locked={locked} issue={edits.batchIssue}
          busy={edits.batchBusy && action.current?.type==='confirm'} confirm={signer=>submit('confirm',included,signer)}/>
      </> : <ActionButton size="compact" variant="primary" icon="insert" busy={edits.batchBusy}
        disabled={locked || !included.length} onClick={()=>submit('suggest',included)}>
        Fill {count(included.length,'draft')}
      </ActionButton>}
    </div>
  </section>;
}

export function BatchNotice({edits,plan,unsaved,retry}:{
  edits:WorksheetEdits;plan:WorksheetPlan;unsaved:boolean;retry:()=>void;
}) {
  return <>
    {edits.batchIssue && <div className="c6-warning" role="alert">
      {edits.batchIssue}
      {edits.batchRetryable && <ActionButton size="compact" icon="refresh" busy={edits.batchBusy}
        onClick={()=>void edits.retryBatch()}>Retry batch</ActionButton>}
      <ActionButton size="compact" icon="refresh" disabled={unsaved || edits.batchBusy || edits.snapshotBusy}
        onClick={retry}>Recheck project</ActionButton>
      {edits.batchSkipped.length>0 && <details>
        <summary>Skipped steps</summary>
        {edits.batchSkipped.map((item,i)=><div key={i}>
          {plan.groups.find(group=>group.id===item.group_id)?.label} · {item.step_token} · {item.reason}
        </div>)}
      </details>}
    </div>}
    {edits.snapshotFailed && <div className="c6-warning" role="alert">
      Saved in the project. The project library snapshot failed.
      <ActionButton size="compact" icon="refresh" disabled={unsaved || edits.batchBusy || edits.batchRetryable}
        busy={edits.snapshotBusy} onClick={()=>void edits.retrySnapshot()}>Retry snapshot</ActionButton>
    </div>}
  </>;
}
