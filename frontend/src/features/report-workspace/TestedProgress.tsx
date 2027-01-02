import {createContext, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode} from 'react';
import {getGroupCompletion,type TestGroup} from '../../api/client';
import {watchResultChanges} from '../../api/reportEvidenceChanges';
import {getRuntimeEnvironment} from '../../runtimeEnvironment';
import {getTested, listenTested, publishTested, type TestedSnapshot, type TestedRow, type ReviewOutcome} from '../../api/tested';
import type {WorksheetGroup} from '../../api/resultsWorksheet';
import {ActionButton} from '../../components/common/Actions';
import {rowKey} from './worksheetReplies';
import {groupLabels} from '../project-workbench/matrixProgress';
import {statuses,checkProfessionalResult,type Confirmation} from './testedResults';
import {useCurrentExecution} from './useCurrentExecution';

type Props={onExecuting?:(pending:boolean)=>void;confirmation?:Confirmation;project:string;matrix:string;
  matrixRevision?:number;onNewerPlan?:(snapshot:TestedSnapshot)=>void;
  group:WorksheetGroup;groups:WorksheetGroup[];exclusions:string;evidence?:string;children:ReactNode};

const eligibleRow=(row:TestedRow)=>row.eligible ?? (!row.restriction && !row.blocked);
const conflictingTested=(row:TestedRow)=>row.state==='tested' && row.restriction==='conflict' && row.effective_tested===false;

function useGroupResults(project:string,matrix:string,enabled:boolean,source?:string) {
  const [snapshot,setGroups]=useState<{groups:Map<string,TestGroup>;revision:number;management?:number}|null>();
  useEffect(()=>{
    if(!enabled || !source) return;
    let current:AbortController|undefined;
    const refresh=(invalidate=true)=>{
      current?.abort();
      const {signal}=current=new AbortController();
      if(invalidate) setGroups(undefined);
      void getGroupCompletion(project,signal).then(data=>{
        if(signal.aborted) return;
        setGroups(data?.project_id===project && data.confirmed_matrix_id===matrix
          ? {groups:new Map(data.groups.map(item=>[item.group_id,item])),revision:data.revision,
            management:data.management_revision} : null);
      }).catch(()=>{if(!signal.aborted) setGroups(null);});
    };
    refresh(false);
    const invalidate=()=>refresh();
    const stop=watchResultChanges(project,invalidate,'progress');
    window.addEventListener('focus',invalidate);
    return ()=>{current?.abort(); stop?.(); window.removeEventListener('focus',invalidate);};
  },[project,matrix,enabled,source]);
  return enabled && source?snapshot:undefined;
}

// One snapshot, ordered by the Matrix rather than by response or signing order.
function testedProgress(groups:WorksheetGroup[],data?:TestedSnapshot,results?:Map<string,TestGroup>|null,
  evidenceCurrent=false) {
  if(!data) return;
  const items=new Map(data.rows.map(row=>[rowKey(row),row]));
  const byGroup=groups.map(group=>group.rows.map((step,index)=>({
    group,index,key:rowKey({group_id:group.id,row_id:step.row_id,step_token:step.token}),
  })));
  const ordered=byGroup.flat();
  if(items.size!==data.rows.length || items.size!==ordered.length ||
    ordered.some(({key})=>!items.has(key)) || new Set(ordered.map(item=>item.key)).size!==ordered.length) return;
  const summaries=new Map(groups.map((group,i)=>{
    const rows=byGroup[i].map(({key})=>items.get(key)!);
    const counts=data.group_counts?.[group.id];
    const excluded=rows.flatMap((row,index)=>eligibleRow(row)?[]:[{row,index}]);
    const conflicts=rows.filter(row=>row.restriction==='conflict').map(row=>row.step_token);
    const eligible=rows.filter(row=>eligibleRow(row) && !row.detail_summary);
    const ordinaryTested=eligible.filter(row=>row.effective_tested ?? row.state==='tested').length;
    // Older receipts lack counts. A block without a structured N/A stays applicable.
    const na=counts?.not_applicable ?? rows.filter(row=>row.restriction==='not_applicable').length;
    const tested=counts?.tested ?? rows.filter(row=>row.effective_tested ?? (eligibleRow(row) && row.state==='tested')).length;
    const unknown=counts?.unknown ?? eligible.filter(row=>row.state==='unknown').length;
    const total=counts?.applicable ?? rows.length-na;
    const incomplete=counts?.incomplete ?? rows.filter(row=>row.restriction==='incomplete').length;
    const result=results?.get(group.id);
    const evidence=result?.summary;
    const status=result?.status;
    const managed=status==='on_hold' || status==='stopped' ? groupLabels[status] : '';
    const retests=result?.steps.flatMap(step=>{
      if (!step.retest_review && !step.retest_id) return [];
      const index=byGroup[i].findIndex(item=>item.key===rowKey(step));
      return index<0 ? [] : [{index,step}];
    }) ?? [];
    // Current outcomes include measurement issues and omit On-going and cleared Done.
    // Reconcile older or lagging evidence with the latest execution receipt.
    const resolved=evidenceCurrent && result?.steps.some(step=>step.outcome);
    const review=resolved ? evidence?.review_required : counts && result ? counts.conflict+counts.incomplete+result.steps.filter(step=>{
      if(!step.evidence_review_required) return false;
      const current=items.get(rowKey(step));
      return current && current.restriction!=='conflict' && current.restriction!=='incomplete';
    }).length : evidence?.review_required;
    const issues={
      failed:evidence?.verified_fail?evidence.verified_fail+' failed':'',
      reported:evidence?.reported_fail?evidence.reported_fail+' reported':'',
      review:review?review+' to review':
        results!==undefined && !evidence?'Review unavailable':'',
    };
    // Group Test Status combines execution and evidence issues. Engineering
    // review lists steps excluded from normal confirmation independently.
    const scope=Object.values(issues).some(Boolean)?'Test Status':'';
    return [group.id,{tested,total,unknown,excluded,conflicts,na,incomplete,managed,retests,retestsKnown:!!result,
      checkScope:result?.management?.review,
      issues:{scope,...issues},ordinaryTested,eligible:eligible.length,legacy:!counts}];
  }));
  return {items,ordered,summaries};
}

// A delayed Tested receipt may predate a hold even when its execution revision
// matches. Keep both sequence numbers monotonic.
function newerProgress(old:TestedSnapshot|undefined,next:TestedSnapshot) {
  return old && (old.revision>next.revision || (old.management_revision ?? 0)>(next.management_revision ?? 0))
    ?old:next;
}

// Refresh clears the displayed snapshots independently. Retain only the
// observed revision numbers, never a decision or an execution record.
function useProgressRevisions(project:string,matrix:string,data?:TestedSnapshot,groups?:ReturnType<typeof useGroupResults>) {
  const [seen,remember]=useState({project,matrix,execution:0,management:0});
  const same=seen.project===project && seen.matrix===matrix;
  const execution=Math.max(same?seen.execution:0,data?.revision ?? 0,groups?.revision ?? 0);
  const management=Math.max(same?seen.management:0,data?.management_revision ?? 0,groups?.management ?? 0);
  useLayoutEffect(()=>{
    if (!same || seen.execution!==execution || seen.management!==management)
      remember({project,matrix,execution,management});
  },[project,matrix,same,seen,execution,management]);
  return {execution,management};
}

function useProgress({onExecuting,project,matrix,matrixRevision,onNewerPlan,group,groups,exclusions,evidence,confirmation}:Props) {
  const env=getRuntimeEnvironment();
  const scope=JSON.stringify([env?.environment,env?.instance_id,project,matrix]);
  const [data,setData]=useState<TestedSnapshot>();
  const [verifying,setVerifying]=useState(false);
  const [remoteWrite,setRemoteWrite]=useState(false);
  const [problem,setProblem]=useState<{message:string}>();
  const [attempt,reload]=useState(0);
  const generation=useRef(0);
  const busy=useRef(false);
  const refresh=()=>reload(n=>n+1);
  useEffect(()=>{
    let read:AbortController|undefined;
    const matches=(value:TestedSnapshot)=>value?.project_id===project && value.matrix_id===matrix &&
      Number.isSafeInteger(value.revision) && Array.isArray(value.rows);
    const update=async()=>{
      if(busy.current) return;
      read?.abort();
      read=new AbortController();
      const {signal}=read;
      const id=++generation.current;
      setVerifying(true);
      try {
        const next=await getTested(project,matrix,signal);
        if(id!==generation.current || signal.aborted) return;
        if(!matches(next)) throw new Error();
        // A notification is only a hint. Only a fresh response from this project's API can move the sheet.
        if (matrixRevision!==undefined && typeof next.matrix_revision==='number' &&
            Number.isSafeInteger(next.matrix_revision) && next.matrix_revision>matrixRevision) onNewerPlan?.(next);
        setData(old=>newerProgress(old,next));
        setProblem(undefined);
      } catch {
        if(id===generation.current && !signal.aborted) {
          setData(undefined);
          setProblem({message:'Cannot load step progress. Check the current Matrix.'});
        }
      } finally {
        if(id===generation.current && !signal.aborted) setVerifying(false);
      }
    };
    const stop=listenTested(next=>{
      if(!matches(next)) return;
      setData(old=>newerProgress(old,next));
      if(busy.current) return;
      setProblem(undefined);
    });
    const stopResults=watchResultChanges(project,update,'progress',setRemoteWrite);
    window.addEventListener('focus',update);
    void update();
    return ()=>{
      generation.current++;
      read?.abort();
      window.removeEventListener('focus',update);
      stop();
      stopResults?.();
    };
  },[project,matrix,attempt,exclusions,matrixRevision,onNewerPlan]);
  const snapshot=useGroupResults(project,matrix,!!data?.group_counts,
    evidence ? evidence+':'+data?.revision : evidence);
  const execution=useCurrentExecution(scope,project,!!confirmation,confirmation,
    value=>setData(old=>newerProgress(old,value)),refresh);
  useLayoutEffect(()=>{
    if (!execution.pending || !onExecuting) return;
    onExecuting(true);
    return ()=>onExecuting(false);
  },[onExecuting,execution.pending]);
  const latest=useProgressRevisions(project,matrix,data,snapshot);
  // A new retest can advance group management without changing Tested.
  // Never let a late pre-retest read revive the previous decision.
  const outdated=snapshot && (snapshot.management ?? 0)<latest.management;
  const behind=data && (data.revision<latest.execution || (data.management_revision ?? 0)<latest.management);
  const results=snapshot===null || outdated?null:snapshot?.groups;
  const evidenceCurrent=!!(data && snapshot && snapshot.revision===data.revision &&
    (snapshot.management ?? 0)===(data.management_revision ?? 0));
  const progress=useMemo(()=>behind?undefined:testedProgress(groups,data,results,evidenceCurrent),
    [groups,data,results,evidenceCurrent,behind]);
  const current=progress?.summaries.get(group.id);
  const eligible=current?.eligible ?? 0;
  const [checking,setChecking]=useState(false);
  const [skipped,report]=useState('');
  const [needLeader,needIdentity]=useState(false);
  const activity=useRef<AbortController|undefined>(undefined);
  useLayoutEffect(()=>{
    report('');
    needIdentity(false);
    return ()=>activity.current?.abort();
  },[project,matrix,group.id,confirmation?.edits]);
  // A focus refresh reads execution and evidence separately. Keep existing
  // entries visible, but never combine a newer group with an old Tested row.
  const ready=!!snapshot && !!data && !remoteWrite && !verifying && !checking &&
    snapshot.revision<=data.revision && snapshot.management===data.management_revision;
  // Selection is a pending choice for this worksheet, never an adoption by
  // itself. A changed source must match the fresh token before it can be used.
  const [sourceTokens,chooseSource]=useState(new Map<string,string>());
  const status=statuses(confirmation,data,progress?.items,results,ready,sourceTokens);
  function selectReading(identity:string,token:string) {
    chooseSource(previous=>new Map(previous).set(identity,token));
    report('');
  }
  const checked=current?.ordinaryTested ?? 0;
  const all=eligible>0 && checked===eligible;
  const partial=checked>0 && !all;
  const disabled=!!(!progress || problem || data?.read_only || checking || !confirmation || confirmation.locked);
  async function confirm(snapshot:TestedSnapshot,view:Confirmation,row:TestedRow,decision:ReviewOutcome) {
    if(busy.current || disabled) return;
    if (!view.signer) {
      needIdentity(true);
      return;
    }
    const control=activity.current=new AbortController();
    busy.current=true;
    generation.current++;
    setChecking(true);
    report('');
    try {
      const receipt=await checkProfessionalResult(project,group.id,snapshot,view,status,control.signal,row,decision);
      const {confirmed,skipped:excluded,request_id,...execution}=receipt;
      publishTested(execution);
      if(control.signal.aborted) return;
      setData(old=>newerProgress(old,execution));
      report(excluded.map(item=>'Step '+item.step_token+' · '+item.reason).join(' / '));
    } catch(error) {
      if(!control.signal.aborted) report(error instanceof Error?error.message:'Check current results and progress before retrying.');
    } finally {
      busy.current=false;
      setChecking(false);
      refresh();
    }
  }
  function reviewed(row:TestedRow,decision:ReviewOutcome) {
    if (confirmation && data) void confirm(data,confirmation,row,decision);
  }
  function change(row?:TestedRow) {
    if(disabled || !data) return;
    const base={matrix_id:matrix,group_id:group.id,revision:data.revision,request_id:crypto.randomUUID()};
    const clearConflict=row && conflictingTested(row);
    if (row && ((!eligibleRow(row) && !clearConflict) || execution.forRow(row))) return;
    const action=clearConflict || (row ? row.effective_tested ?? row.state==='tested' : all)?'clear':'test';
    if (row) execution.change({...base,action,row_id:row.row_id,step_token:row.step_token});
    else if (data.scopes?.[group.id] && !execution.forGroup(group.id))
      execution.change({...base,action,scope:data.scopes[group.id]});
  }
  const label='Done';
  const issue=problem ?? (behind ? (verifying?undefined:{message:label+' progress has changed.'})
    : data && !progress?{message:label+' steps do not match this Matrix. Refresh progress.'}:undefined);
  const executionNotice=progress?undefined:issue?label+' unavailable':'Checking '+label+' progress…';
  return {execution,status,selectReading,reviewed,needLeader:needLeader && !confirmation?.signer,
    checking,skipped,data,problem:issue,executionNotice,disabled,progress,current,all,partial,change,
    groupReady:!!data?.scopes?.[group.id] && eligible>0 && !execution.forGroup(group.id),
    retry:refresh};
}

const Progress=createContext<ReturnType<typeof useProgress>|null>(null);
export function TestedProvider(props:Props) {
  const value=useProgress(props);
  return <Progress.Provider value={value}>{props.children}</Progress.Provider>;
}

export function CurrentResultLabel({identity,children}:{identity?:string;children:ReactNode}) {
  const progress=useContext(Progress);
  if (progress?.executionNotice) return <>{progress.executionNotice}</>;
  return identity && progress?.status(identity).reviewCurrent?<>Review again</>:children;
}

export function useTestedGroups() {
  return useContext(Progress)!.progress?.summaries;
}

// Old Workbench links include the specific retest round. Never present a
// replacement round as the requested one, even for an identical step.
export function RetestTarget({id,identity}:{id:string;identity:string}) {
  const {current}=useContext(Progress)!;
  if (!current?.retestsKnown) return null;
  if (current.retests.some(({step})=>rowKey(step)===identity && step.retest_id===id)) return null;
  return <div className="c6-warning" role="alert">This retest has changed. Open the current request in Workspace.</div>;
}

export function TestedCount({locate}:{locate:(index:number)=>void}) {
  const {current}=useContext(Progress)!;
  if(!current) return null;
  const {tested,total,unknown,conflicts,excluded,na,incomplete,issues}=current;
  return <>
    <span title="Confirmed entries only. Pending and On-going steps keep the group in progress.">
      {total?tested+'/'+total+' done':'Not applicable'}
      {unknown>0 && <small> · {unknown} unknown</small>}
      {na>0 && <small> · {na} N/A</small>}
      {incomplete>0 && <small> · {incomplete} incomplete</small>}
      {conflicts.length>0 && <small className="c6-progress-problem"> · Check execution · {conflicts.join(', ')}</small>}
    </span>
    {issues.scope && <span>
      {issues.scope} ·
      {issues.failed && <span className="c6-progress-problem">{issues.failed}</span>}
      {issues.reported && <span className="c6-progress-reported">{issues.reported}</span>}
      {issues.review && <span className="c6-progress-review">{issues.review}</span>}
    </span>}
    {current.managed && <span className="c6-progress-reported">{current.managed} · Backfill or correct only</span>}
    {current.checkScope && <span className="c6-progress-reported">Check earlier scope in Workspace</span>}
    {current.retests.length>0 && <details className="c6-excluded">
      <summary>{current.retests.some(({step})=>step.retest_id)?'Retest required':'Review after retest'} · {current.retests.length}</summary>
      {current.retests.map(({step,index})=><ActionButton key={rowKey(step)} icon="arrow-right" size="compact" variant="quiet"
        onClick={()=>locate(index)}>Step {step.step_token} · {step.retest_id?'Manage in Workspace':'Recheck engineering evidence'}</ActionButton>)}
    </details>}
    {excluded.length>0 && <details className="c6-excluded">
      <summary>{excluded.length} excluded from batch</summary>
      {excluded.map(({row,index})=><ActionButton key={rowKey(row)} icon="arrow-right" size="compact" variant="quiet"
        onClick={()=>locate(index)}>Step {row.step_token} · {row.blocked}</ActionButton>)}
    </details>}
  </>;
}

export function NextUntested({activeKey,locked,go}:{
  activeKey:string;locked:boolean;go:(group:WorksheetGroup,index:number)=>void;
}) {
  const {progress}=useContext(Progress)!;
  const rows=progress?.ordered ?? [];
  const start=rows.findIndex(row=>row.key===activeKey);
  let next:typeof rows[number]|undefined;
  for(let offset=1;start>=0 && offset<rows.length;offset++) {
    const target=rows[(start+offset)%rows.length];
    const row=progress?.items.get(target.key);
    if(row && !row.skip_next && eligibleRow(row) && (row.state==='unknown' || row.state==='not_tested')) {
      next=target;
      break;
    }
  }
  return <ActionButton icon="arrow-right" variant="quiet" size="compact"
    disabled={!next || locked} onClick={()=>next && go(next.group,next.index)}>
    Next unchecked
  </ActionButton>;
}

export function useTestedStep(identity:string) {
  const {execution,progress,status,disabled,reviewed,change,selectReading,executionNotice}=useContext(Progress)!;
  const row=progress?.items.get(identity);
  const attempt=row && execution.forRow(row);
  return {row,savingExecution:!!attempt && !attempt.error,
    markDone:row && eligibleRow(row) && !disabled && !attempt &&
      !(row.effective_tested ?? row.state==='tested')?()=>change(row):undefined,
    status:status(identity),disabled:disabled || !!attempt,executionNotice,
    selectSource:(token:string)=>selectReading(identity,token),
    clear:row && conflictingTested(row)?()=>change(row):undefined,
    review:row && eligibleRow(row)?(decision:ReviewOutcome)=>reviewed(row,decision):undefined};
}

export function TestedFeedback({identityAction}:{identityAction?:ReactNode}={}) {
  const {execution,data,problem,retry,checking,skipped,needLeader}=useContext(Progress)!;
  return <>
    {needLeader && identityAction}
    {execution.errors.map(item=><span key={item.command.request_id} className="c6-progress-problem" role="alert">
      {item.command.action!=='undo' && item.command.step_token?'Step '+item.command.step_token+' · ':''}{item.error}
      <ActionButton size="compact" icon="refresh" onClick={()=>execution.retry(item)}>
        {item.refresh?'Refresh progress':'Retry'}</ActionButton>
    </span>)}
    {checking && <span role="status">Checking evidence…</span>}
    {skipped && <span className="c6-progress-problem" role="alert">{skipped}</span>}
    {problem?<span className="c6-progress-problem" role="alert">{problem.message}
      <ActionButton size="compact" icon="refresh" onClick={retry}>Refresh progress</ActionButton>
    </span>:data?.read_only && <span role="alert">{data.read_only}</span>}
  </>;
}

export function GroupRestrictions() {
  const {current}=useContext(Progress)!;
  return current?.checkScope || current?.managed
    ? <span className="c6-progress-reported">{current.checkScope?'Check earlier scope in Workbench':
      current.managed+' · Backfill or correct only'}</span> : null;
}

export function TestedHeader({title}:{title:string}) {
  const {all,partial,disabled,groupReady,change,current,checking,executionNotice}=useContext(Progress)!;
  const label='Done';
  const locked=disabled || !groupReady;
  const hint=executionNotice ?? (!current?.eligible?'No steps available for batch changes':
    (all?'Clear ':'Mark ')+label+' for '+current.eligible+' eligible steps in this group');
  const ref=useRef<HTMLInputElement>(null);
  useLayoutEffect(()=>{if(ref.current) ref.current.indeterminate=partial;});
  return <label className="c6-confirm c6-tested" data-state={locked?'locked':all?'complete':'available'} title={hint}>
    {label}
    <input ref={ref} aria-busy={checking} type="checkbox" aria-label={label+' · '+title} disabled={locked}
      checked={all} onChange={()=>change()}/>
  </label>;
}

export const pendingRetestLabel='Retest required · Manage in Workspace';

export function TestedCell({identity,token,excluded,changingApplicability}:{
  identity:string;token:string;excluded?:boolean;changingApplicability?:boolean;
}) {
  const {execution,progress,disabled,change,executionNotice}=useContext(Progress)!;
  const row=progress?.items.get(identity);
  const attempt=row && execution.forRow(row);
  const checked=!!row && !excluded && (row.effective_tested ?? row.state==='tested');
  const blocked=excluded || changingApplicability || (!checked && row && !eligibleRow(row));
  const label=excluded?'Not applicable':executionNotice || row?.blocked ||
    (checked?'Clear Done and keep results':'Confirm the current entry');
  return <label className="c6-row-check" data-execution={row?.state} title={label} aria-busy={!!attempt && !attempt.error}>
    <input type="checkbox" hidden={excluded} checked={checked} aria-label={'Done · Step '+token} aria-description={label}
      disabled={!row || disabled || !!attempt || !!blocked} onChange={()=>change(row)}/>
    {excluded?<span className="c6-progress-review" aria-label={'Not applicable · Step '+token}>–</span>:
      row?.blocked && <span className={row.restriction==='not_applicable'?'c6-progress-review':'c6-progress-reported'}
        aria-hidden="true">{row.restriction==='not_applicable'?'–':'!'}</span>}
  </label>;
}
