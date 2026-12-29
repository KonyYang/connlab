import {useLayoutEffect,useRef,useState} from 'react';
import type {MeasurementBlock,MeasurementReview} from '../../api/measurementImport';
import {ActionBar,ActionButton} from '../../components/common/Actions';
import {isResistance} from './ResistanceMeasurements';
import {MeasurementSources} from './MeasurementSources';
import {MeasurementTable,noBreakdown} from './MeasurementTable';
import type {StepLink} from './stepLink';
import {WorksheetLeader,useWorksheetLeader} from './WorksheetLeader';
import {useMeasurementReview} from './useMeasurementReview';
import './measurementImport.css';

type Props={
  project:string;matrix:string;step:StepLink;stepOnly:boolean;
  minimize?:(reload:boolean)=>void;changed?:boolean;onWrite?:(writing:boolean)=>void;
  close:(reload:boolean)=>void;snapshot:(failed:boolean)=>void;disabled:boolean;
};
type Session=ReturnType<typeof useMeasurementReview>;
type Filters={stepOnly:boolean;group:string;metric:string;status:string};
const batchable=(r:MeasurementBlock)=>!r.excluded && !r.retest && !!r.target_id &&
  r.status==='ready' && r.suggested==='pass';

// ΔR refers to the exact source block. A hidden or individually reviewed initial
// cannot be silently added to the engineer's selected confirmation scope.
function initialChecks(data:MeasurementReview,scoped:MeasurementBlock[]) {
  const rows=new Map(data.rows.map(r=>[r.id,r]));
  const targets=new Map(data.targets.map(t=>[t.id,t]));
  const batch=new Set(scoped.filter(r=>batchable(r) && !r.baseline_id).map(r=>r.id));
  const checks=new Map<string,string>();
  for (const row of scoped) {
    if (!row.baseline_id || row.excluded || row.status==='confirmed') continue;
    const initial=rows.get(row.baseline_id);
    if (initial?.status==='confirmed' || batchable(row) && batch.has(row.baseline_id)) continue;
    if (row.status==='review' && initial && batchable(initial)) continue;
    const target=initial && targets.get(initial.target_id);
    const location=target?target.group_label+' · '+target.step_token+' · ':'';
    const address=initial?location+initial.sheet_name+'!'+initial.anchor:'source missing';
    const instruction=batchable(row) && initial && batchable(initial)?
      'Switch to All steps to confirm both.':'Review and confirm the initial step first.';
    checks.set(row.id,'Initial · '+address+' · '+instruction);
  }
  return checks;
}

function matchesStatus(row:MeasurementBlock,status:string,waiting:boolean) {
  if (!status) return true;
  const individual=waiting || row.retest && row.status!=='confirmed';
  if (status==='issues') return row.excluded || individual || row.status==='review' || row.status==='fail';
  return !row.excluded && !individual && row.status===status;
}
function scope(data:MeasurementReview,step:StepLink,filter:Filters) {
  const current=data.targets.find(t=>t.group_id===step.group && t.row_id===step.row && t.step_token===step.token);
  const groups=new Map(data.targets.map(t=>[t.id,t.group_label]));
  const groupOf=(r:MeasurementReview['rows'][number])=>groups.get(r.target_id) || r.group || r.sheet_group;
  const options=[...new Set(data.rows.map(groupOf).filter(Boolean))];
  const scoped=data.rows.filter(r=>
    (!filter.stepOnly || current && r.target_id===current.id) &&
    (!filter.group || groupOf(r)===filter.group) &&
    (!filter.metric || r.metric===filter.metric));
  const checks=initialChecks(data,scoped);
  const exception=(r:MeasurementBlock)=>matchesStatus(r,'issues',checks.has(r.id));
  const visible=scoped.filter(r=>matchesStatus(r,filter.status,checks.has(r.id)));
  // During review retain the relative order of the stages within each state.
  if (visible.some(row=>isResistance(row) || row.metric==='force'))
    visible.sort((a,b)=>Number(exception(b))-Number(exception(a)));
  const eligible=visible.filter(r=>!r.excluded && !r.retest && r.status!=='confirmed' && !!r.target_id);
  const ready=visible.filter(r=>batchable(r) && !checks.has(r.id));
  const verification=eligible.filter(r=>r.can_verify && r.needs_scope && !r.verify_scope);
  const observation=eligible.filter(r=>r.metric==='dwv' && r.can_declare && r.needs_observation && !r.observation && r.suggested!=='fail');
  const reasons=eligible.filter(r=>r.needs_mapping_reason && !r.reason && r.suggested!=='fail' &&
    !r.word_result && !r.word_comment && !r.draft_result && !r.draft_comment);
  const done=visible.filter(r=>r.status==='confirmed');
  return {current,options,visible,checks,ready,verification,observation,reasons,done};
}

function ReviewRows({data,step,stepOnly,session,locked}:{
  data:MeasurementReview;step:StepLink;stepOnly:boolean;session:Session;locked:boolean;
}) {
  const {dirty,error,edits,checking,change,submit}=session;
  const leader=useWorksheetLeader(error);
  const [filter,set]=useState<Filters>({group:'',status:'',metric:'',stepOnly});
  const [shared,explain]=useState('');
  const {current,options,visible,checks,ready,verification,observation,reasons,done}=scope(data,step,filter);
  const staleLeader=!!leader.signer && leader.signer!==data.leader;
  const missingReason=[...edits.values()].some(edit=>edit.excluded && !edit.reason.trim());
  const canSave=!locked && !checking && !error && !missingReason;
  const canConfirm=!!leader.signer && !staleLeader && canSave;
  return <>
    <ActionBar label="Review scope">
      {(current || filter.stepOnly) && <select className="cl-select" aria-label="Step scope" value={filter.stepOnly?'step':'all'}
        onChange={e=>set({...filter,stepOnly:e.target.value==='step',group:''})}>
        <option value="all">All steps</option>
        <option value="step" disabled={!current}>Only {current?.group_label} · {step.token}</option>
      </select>}
      {!filter.stepOnly && <select className="cl-select" aria-label="Measurement group" value={filter.group}
        onChange={e=>set({...filter,group:e.target.value})}>
        <option value="">All groups</option>{options.map(g=><option key={g}>{g}</option>)}
      </select>}
      <select className="cl-select" aria-label="Measurement test" value={filter.metric} onChange={e=>set({...filter,metric:e.target.value})}>
        <option value="">All tests</option><option value="llcr">LLCR</option><option value="cr">CR</option>
        <option value="ir">IR</option><option value="dwv">DWV</option><option value="force">Mechanical force</option>
      </select>
      <select className="cl-select" aria-label="Measurement status" value={filter.status} onChange={e=>set({...filter,status:e.target.value})}>
        <option value="">All states</option><option value="issues">Exceptions</option>
        <option value="ready">Ready</option><option value="confirmed">Confirmed</option>
      </select>
      <span>{visible.length} of {data.rows.length} blocks · {ready.length} ready · {done.length} confirmed · {visible.length-ready.length-done.length} other</span>
    </ActionBar>
    {reasons.length>1 && <ActionBar label="Shared mapping reason">
      <label className="c6m-reason">Mapping reason
        <input value={shared} disabled={locked} onChange={e=>explain(e.target.value)}
          placeholder="Explain the selected step mappings"/>
      </label>
      <ActionButton icon="edit" size="compact" disabled={locked || checking || !shared.trim()}
        onClick={()=>{change(reasons,{reason:shared.trim()});explain('');}}>
        Apply to {reasons.length} visible mappings</ActionButton>
    </ActionBar>}
    {verification.length>0 && <div className="c6m-assumptions">
      <strong>Before verifying · </strong>{[...new Set(verification.flatMap(r=>r.notes))].map((note,i)=><span key={i}>{note} </span>)}
    </div>}
    {(verification.length>0 || observation.length>0) && <ActionBar label="Apply to visible measurements">
      {!!verification.length && <ActionButton icon="list" size="compact" disabled={locked || checking}
        onClick={()=>change(verification,{verify_scope:true})}>
        Verified sample coverage and test conditions · {verification.length}</ActionButton>}
      {!!observation.length && <ActionButton icon="edit" size="compact" disabled={locked || checking}
        onClick={()=>change(observation,{observation:'no_breakdown'})}>
        DWV · {noBreakdown} · {observation.length}</ActionButton>}
    </ActionBar>}
    {visible.length?<MeasurementTable data={data} visible={visible} initialChecks={checks} edits={edits} checking={checking} checkFailed={!!error}
      change={change} locked={locked} canConfirm={canConfirm} confirm={submit}
      conflict={session.conflict} sourceChanged={session.sourceChanged}/>:
      <div className="c6-note">{filter.status==='ready' && checks.size?
        'Check Exceptions for steps waiting on initial measurements.':'No matching blocks. Check all steps for unmapped data.'}</div>}
    <ActionBar label="Measurement confirmation">
      <WorksheetLeader leader={leader} locked={locked}/>
      {staleLeader && <span role="alert">Project Leader changed. Reload and check the scope again.</span>}
      {missingReason && <span role="alert">Give a reason for every excluded block before saving.</span>}
      {dirty && <span>{edits.size} changes across all filters</span>}
      <ActionButton size="compact" icon="save" disabled={!canSave || !dirty}
        onClick={()=>submit()}>Save for later</ActionButton>
      {ready.length>0 && <ActionButton variant="primary" size="compact" icon="edit" disabled={!canConfirm}
        onClick={()=>submit(ready.map(r=>r.id))}>Confirm {ready.length} ready</ActionButton>}
    </ActionBar>
  </>;
}
export function MeasurementImport({project,matrix,step,stepOnly,close,snapshot,disabled,minimize,changed,onWrite}:Props) {
  const session=useMeasurementReview(project,matrix,snapshot);
  const {data,busy,error,dirty,conflict,checking,reset,receipt,retry,wrote}=session;
  const [selected,pending]=useState(false);
  const panel=useRef<HTMLElement>(null);
  useLayoutEffect(()=>{
    panel.current?.focus({preventScroll:true});
    panel.current?.scrollIntoView?.({block:'nearest'});
  },[]);
  const working=!!busy && busy!=='Loading measurements…';
  const pendingInput=!!(selected || dirty || retry || working);
  useLayoutEffect(()=>{onWrite?.(working || !!retry);},[working,!!retry,onWrite]);
  useLayoutEffect(()=>{
    if (!pendingInput || !minimize) return;
    const warn=(event:BeforeUnloadEvent)=>{event.preventDefault();event.returnValue=true;};
    window.addEventListener('beforeunload',warn);
    return ()=>window.removeEventListener('beforeunload',warn);
  },[pendingInput,!!minimize]);
  const locked=!!busy || !!retry || conflict || disabled;
  const messages=[...new Set([...(data?.warnings ?? []),...session.skipped,
    ...(data?.sources.filter(s=>s.current).flatMap(s=>s.warnings.map(w=>s.name+' · '+w)) ?? [])])];
  return <section className="c6m" tabIndex={-1} ref={panel} aria-label="Import data">
    <ActionBar label="Import actions">
      {minimize && !retry ? <>
        <ActionButton size="compact" icon="arrow-left" disabled={working}
          onClick={()=>minimize(wrote || conflict)}>Minimize import</ActionButton>
        <ActionButton size="compact" icon="close" disabled={working}
          onClick={()=>close(wrote || conflict)}>{selected || dirty?'Cancel import':'Back to results'}</ActionButton>
      </>:<ActionButton size="compact" icon="arrow-left" disabled={!!busy || dirty || !!retry || selected}
        onClick={()=>close(wrote || conflict)}>Back to results</ActionButton>}
      <strong>Measurements</strong>
      <span role="status">{busy || (checking?'Checking changes…':receipt)}</span>
      {receipt && data && (data.saved>0 || session.skipped.length>0) &&
        <span>{data.saved} saved · {session.skipped.length} skipped</span>}
      {retry && <ActionButton size="compact" icon="refresh" disabled={!!busy} onClick={retry}>Retry same request</ActionButton>}
      {dirty && !conflict && error && !retry && <ActionButton size="compact" icon="refresh" onClick={session.recheck}>Check again</ActionButton>}
      {!busy && (!selected || conflict || retry) && (data || error) &&
        <ActionButton icon="refresh" size="compact" variant="quiet" onClick={()=>{pending(false);reset();}}>
          {retry?'Reload saved state':dirty?'Discard changes and reload':'Reload'}</ActionButton>}
    </ActionBar>
    {changed && <div role="alert" className="c6-warning">
      This import belongs to an earlier Matrix. Check your input before closing it.
    </div>}
    {error && <div role="alert" className="c6-warning">{error}
      {conflict && ' Review the latest project version before continuing.'}
      {retry && ' The request may have been saved. Retry with the same ID or reload saved data.'}
    </div>}
    {data && <>
      <MeasurementSources key={session.sourceRevision} data={data} locked={locked || dirty} retain={session.retain} onPending={pending}/>
      {messages.length>0 && <div className="c6-warning c6m-list" role="alert">
        {messages.map(m=><div key={m}>{m}</div>)}</div>}
      {data.rows.length>0 && <ReviewRows data={data} step={step} stepOnly={stepOnly}
        session={session} locked={locked || selected}/>}
    </>}
  </section>;
}
