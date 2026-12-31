import {createContext, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode} from 'react';
import {retryWorksheetSnapshot} from '../../api/resultsWorksheet';
import {ApiRequestError,getGroupCompletion,type TestGroup} from '../../api/client';
import {beginProgressChange,watchResultChanges} from '../../api/reportEvidenceChanges';
import {getRuntimeEnvironment,runtimeSessionStorage as tab} from '../../runtimeEnvironment';
import {getTested, recordTested, listenTested, publishTested, type TestedCommand, type TestedSnapshot, type TestedRow} from '../../api/tested';
import type {WorksheetGroup} from '../../api/resultsWorksheet';
import {ActionButton} from '../../components/common/Actions';
import {rowKey,sameText,type Row} from './worksheetReplies';
import type {DirectDecision} from './worksheetCurrent';
import {useInternalReport} from './reportContentMode';
import {useWorksheetChoice} from './ReportVisit';
import {groupLabels} from '../project-workbench/matrixProgress';


import {statuses,checkResults,unavailable,type Confirmation} from './testedResults';
import type {QuickStatus} from './worksheetQuick';
import {useCurrentExecution} from './useCurrentExecution';

type ConfirmationNote={message:string;value?:Row;version?:number;revision:number;management?:number};
type Undo={group:string;revision:number;request:string;count:number};
type Problem={message:string;retry?:TestedCommand;backup?:boolean};
type Props={onExecuting?:(pending:boolean)=>void;confirmation?:Confirmation;project:string;matrix:string;
  matrixRevision?:number;onNewerPlan?:(snapshot:TestedSnapshot)=>void;
  group:WorksheetGroup;groups:WorksheetGroup[];exclusions:string;evidence?:string;children:ReactNode};

// The server owns the history. This tab remembers only its own latest command
// so a chapter change cannot turn Undo into a reversal of another user's work.
const lastChange=new Map<string,Undo>();
function savedProblem(scope:string):Problem|undefined {
  try {
    const raw=tab.getItem('tested:'+scope);
    return raw ? JSON.parse(raw) : undefined;
  } catch { return undefined; }
}

const eligibleRow=(row:TestedRow)=>row.eligible ?? (!row.restriction && !row.blocked);
const conflictingTested=(row:TestedRow)=>row.state==='tested' && row.restriction==='conflict' && row.effective_tested===false;

// Legacy decisions change independently of execution. Current Done events
// also change which results contribute to group status and conflict warnings.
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
function testedProgress(groups:WorksheetGroup[],data?:TestedSnapshot,results?:Map<string,TestGroup>|null) {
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
    const checked=eligible.filter(row=>row.state==='tested').length;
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
    // A Tested receipt can resolve an execution conflict without changing the
    // evidence. Count each step once even if both still need attention.
    const review=counts && result ? counts.conflict+counts.incomplete+result.steps.filter(step=>{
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
      issues:{scope,...issues},checked,ordinaryTested,eligible:eligible.length,legacy:!counts}];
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
  const [problem,setProblem]=useState<Problem|undefined>(()=>savedProblem(scope));
  function remember(issue?:Problem) {
    setProblem(issue);
    try {
      if(issue) tab.setItem('tested:'+scope,JSON.stringify(issue));
      else tab.removeItem('tested:'+scope);
    } catch { /* Keep the recovery action in this tab if storage is restricted. */ }
  }
  const [pending,submit]=useState<TestedCommand>();
  const [notice,notify]=useState('');
  useEffect(()=>{
    if (!notice) return;
    const handle=window.setTimeout(()=>notify(''),2500);
    return ()=>window.clearTimeout(handle);
  },[notice]);
  const [attempt,reload]=useState(0);
  const generation=useRef(0);
  const busy=useRef(false);
  const missedRefresh=useRef(false);
  const refresh=()=>reload(n=>n+1);
  useEffect(()=>{
    let read:AbortController|undefined;
    const matches=(value:TestedSnapshot)=>value?.project_id===project && value.matrix_id===matrix &&
      Number.isSafeInteger(value.revision) && Array.isArray(value.rows);
    const update=async()=>{
      if(busy.current) {missedRefresh.current=true;return;}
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
        if (matrixRevision!==undefined && next.current_execution && typeof next.matrix_revision==='number' &&
            Number.isSafeInteger(next.matrix_revision) && next.matrix_revision>matrixRevision) onNewerPlan?.(next);
        setData(old=>newerProgress(old,next));
        setProblem(old=>old?.retry || old?.backup?old:undefined);
      } catch {
        if(id===generation.current && !signal.aborted) {
          setData(undefined);
          setProblem(old=>old?.retry || old?.backup?old:{message:'Cannot load step progress. Check the current Matrix.'});
        }
      } finally {
        if(id===generation.current && !signal.aborted) setVerifying(false);
      }
    };
    const stop=listenTested(next=>{
      if(!matches(next)) return;
      setData(old=>newerProgress(old,next));
      if(busy.current) return;
      setProblem(savedProblem(scope));
      notify('');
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

  async function send(command:TestedCommand) {
    if(busy.current) return;
    busy.current=true;
    generation.current++;
    if(verifying) missedRefresh.current=true;
    submit(command);
    remember({message:'Check pending Tested progress before another change.',retry:command});
    notify('');
    const finish=beginProgressChange(project,command.request_id);
    try {
      const next=await recordTested(project,command);
      if(next?.project_id!==project || next.matrix_id!==matrix || !Number.isInteger(next.changed) ||
        next.revision<command.revision || !Array.isArray(next.rows)) throw new Error();
      setData(old=>newerProgress(old,next));
      if(command.action==='undo') lastChange.delete(scope);
      else if(next.changed && next.revision===command.revision+1) {
        lastChange.set(scope,{group:command.group_id,revision:next.revision,request:command.request_id,count:next.changed});
      }
      notify(command.action==='undo'?'Progress restored':next.changed?'Progress saved':'No progress changes');
      remember(next.snapshot_failed?{message:'Progress recorded. Library backup pending.',backup:true}:undefined);
      publishTested(next);
    } catch(error) {
      const locked=error instanceof ApiRequestError && (error.detail as {code?:string}|null)?.code==='project_registry_busy';
      if(locked) {
        remember({message:'Project busy. Retry this progress change.',retry:command});
      } else if(error instanceof ApiRequestError && error.status<500) {
        remember();
        setProblem({message:'Progress not changed. '+error.message});
      } else {
        remember({message:'Progress not verified. Retry this same request.',retry:command});
      }
    } finally {
      finish();
      busy.current=false;
      submit(undefined);
      if(missedRefresh.current) {missedRefresh.current=false;refresh();}
    }
  }

  async function retryBackup() {
    if(busy.current) return;
    busy.current=true;
    try {
      if(!(await retryWorksheetSnapshot(project)).snapshot_failed) remember(undefined);
    } catch {
      remember({message:'Progress recorded. Retry the library backup.',backup:true});
    } finally { busy.current=false; }
  }

  const direct=useInternalReport();
  const currentExecution=direct && !!(confirmation?.edits.currentExecution ?? data?.current_execution);
  const snapshot=useGroupResults(project,matrix,!!data?.group_counts,
    currentExecution && evidence ? evidence+':'+data?.revision : evidence);
  const execution=useCurrentExecution(scope,project,currentExecution,confirmation,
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
  const behind=direct && data && (data.revision<latest.execution || (data.management_revision ?? 0)<latest.management);
  const results=snapshot===null || outdated?null:snapshot?.groups;
  const progress=useMemo(()=>behind?undefined:testedProgress(groups,data,results),[groups,data,results,behind]);
  const current=progress?.summaries.get(group.id);
  const eligible=current?.eligible ?? 0;
  const [joint,choose]=useWorksheetChoice(JSON.stringify([project,matrix]),'joint');
  const [checking,setChecking]=useState(false);
  const [skipped,report]=useState('');
  const [notes,rememberNotes]=useState(new Map<string,ConfirmationNote>());
  const [needLeader,needIdentity]=useState(false);
  const activity=useRef<AbortController|undefined>(undefined);
  useLayoutEffect(()=>{
    report('');
    rememberNotes(previous=>previous.size?new Map():previous);
    needIdentity(false);
    return ()=>activity.current?.abort();
  },[project,matrix,group.id,confirmation?.edits]);
  // A focus refresh reads execution and evidence separately. Keep existing
  // entries visible, but never combine a newer group with an old Tested row.
  const ready=!!snapshot && !!data && !remoteWrite && !verifying && !pending && !problem?.retry && !checking &&
    snapshot.revision<=data.revision && snapshot.management===data.management_revision;
  // Selection is a pending choice for this worksheet, never an adoption by
  // itself. A changed source must match the fresh token before it can be used.
  const [sourceTokens,chooseSource]=useState(new Map<string,string>());
  const status=statuses(confirmation,data,progress?.items,results,ready,sourceTokens);
  function selectReading(identity:string,token:string) {
    chooseSource(previous=>new Map(previous).set(identity,token));
    rememberNotes(previous=>{
      if (!previous.has(identity)) return previous;
      const next=new Map(previous);
      next.delete(identity);
      return next;
    });
  }
  const held=new Set<string>();
  confirmation?.groups.forEach(({targets})=>targets?.forEach(({signed,key})=>{
    if(signed && status(key).reviewCurrent) held.add(key);
  }));
  const modern=!!(data?.result_confirmation || confirmation?.edits.data.result_confirmation);
  const supported=!!(modern && confirmation?.targets);
  const together=!currentExecution && supported && (direct || joint);
  const issues=new Map<string,string>();
  for (const [identity,note] of notes) {
    const entry=confirmation?.projection.get(identity);
    if ((entry?.value ? !note.value || !sameText(entry.value,note.value) : note.value) ||
        entry?.saved?.version!==note.version || data?.revision!==note.revision ||
        data.management_revision!==note.management) continue;
    issues.set(identity,note.message);
  }
  const checked=together ? confirmation!.targets!.filter(({key})=>{
    const row=progress?.items.get(key);
    return row?.state==='tested' && (!direct || row.effective_tested!==false) && status(key).confirmed;
  }).length : currentExecution ? current?.ordinaryTested ?? 0 : direct?0:current?.checked ?? 0;
  const all=eligible>0 && checked===eligible;
  const partial=checked>0 && !all;
  const disabled=!!(!progress || pending || problem || data?.read_only || checking || together && confirmation?.locked ||
    direct && (currentExecution ? !confirmation || confirmation.locked : !supported || remoteWrite));
  async function confirm(snapshot:TestedSnapshot,view:Confirmation,row?:TestedRow,decision?:DirectDecision) {
    if(busy.current || disabled) return;
    if (direct && !view.signer) {
      needIdentity(true);
      return;
    }
    if (decision) view={...view,exception:undefined};
    const excludedReview=view.targets?.find(target=>target.key===view.exception);
    const reviewNote=excludedReview && (!row || rowKey(row)===view.exception)
      ?'Step '+excludedReview.token+' · Finish or cancel the individual review.':'';
    if(reviewNote && (row || view.targets?.length===1)) {
      report(reviewNote);
      return;
    }
    const control=activity.current=new AbortController();
    busy.current=true;
    generation.current++;
    setChecking(true);
    report('');
    notify('');
    try {
      const receipt=await checkResults(project,group.id,snapshot,view,status,control.signal,row,decision);
      if(receipt.changed) lastChange.set(scope,{group:group.id,revision:receipt.revision,request:receipt.request_id,count:receipt.changed});
      const {confirmed,skipped:excluded,request_id,...execution}=receipt;
      publishTested(execution);
      if(control.signal.aborted) return;
      setData(old=>newerProgress(old,execution));
      if (direct) {
        const next=new Map(notes);
        for (const item of confirmed) next.delete(rowKey(item));
        for (const item of excluded) {
          const key=rowKey(item), entry=view.edits.snapshot.get(key);
          next.set(key,{message:item.reason,value:entry?.value,version:entry?.saved?.version,
            revision:execution.revision,management:execution.management_revision});
        }
        rememberNotes(next);
        report(reviewNote);
      } else {
        report([reviewNote,...excluded.map(item=>'Step '+item.step_token+' · '+item.reason)].filter(Boolean).join(' / '));
        notify(confirmed.length+' confirmed');
      }
    } catch(error) {
      if(!control.signal.aborted) report(error instanceof Error?error.message:'Check current results and progress before retrying.');
    } finally {
      busy.current=false;
      setChecking(false);
      missedRefresh.current=false;
      refresh();
    }
  }
  const last=lastChange.get(scope);
  const undo=!currentExecution && last?.group===group.id && last.revision===data?.revision?last:undefined;

  function recordOnly(row:TestedRow,action:'test'|'clear') {
    if (!data || busy.current || !progress || pending || problem || data.read_only || !eligibleRow(row)) return;
    if ((action==='clear')!==(row.state==='tested') || progress.items.get(rowKey(row))!==row) return;
    void send({matrix_id:matrix,group_id:group.id,revision:data.revision,request_id:crypto.randomUUID(),
      action,row_id:row.row_id,step_token:row.step_token});
  }
  function reviewed(row:TestedRow,decision:DirectDecision) {
    if ((together || currentExecution) && confirmation && data) void confirm(data,confirmation,row,decision);
  }
  function change(row?:TestedRow,revert=false) {
    if(disabled || !data) return;
    const base={matrix_id:matrix,group_id:group.id,revision:data.revision,request_id:crypto.randomUUID()};
    if(revert) {
      if(undo) void send({...base,action:'undo',undo_request_id:undo.request});
      return;
    }
    if (currentExecution) {
      const clearConflict=row && conflictingTested(row);
      if (row && ((!eligibleRow(row) && !clearConflict) || execution.forRow(row))) return;
      const action=clearConflict || (row ? row.effective_tested ?? row.state==='tested' : all)?'clear':'test';
      if (row) execution.change({...base,action,row_id:row.row_id,step_token:row.step_token});
      else if (data.scopes?.[group.id] && !execution.forGroup(group.id))
        execution.change({...base,action,scope:data.scopes[group.id]});
      return;
    }
    const clear=row?row.state==='tested' && (!together || status(rowKey(row)).confirmed):all;
    if (direct && (clear || !together)) return;
    if(together && !clear && confirmation) {
      void confirm(data,confirmation,row);
      return;
    }
    report('');
    if(row && !eligibleRow(row) && !clear) return;
    const action=clear?'clear':'test';
    if(row) void send({...base,action,row_id:row.row_id,step_token:row.step_token});
    else if(data.scopes?.[group.id]) void send({...base,action,scope:data.scopes[group.id]});
  }
  const label=currentExecution?'Done':'Tested';
  const issue=problem ?? (behind ? (verifying?undefined:{message:label+' progress has changed.'})
    : data && !progress?{message:label+' steps do not match this Matrix. Refresh progress.'}:undefined);
  const executionNotice=progress?undefined:issue?label+' unavailable':'Checking '+label+' progress…';
  return {execution,currentExecution,status,held,issues,selectReading,direct,reviewed,recordOnly,needLeader:needLeader && !confirmation?.signer,together,supported,modern,choose,checking,skipped,data,problem:issue,executionNotice,notice,pending,disabled,progress,current,all,partial,undo,change,
    groupReady:!!data?.scopes?.[group.id] && eligible>0 && !execution.forGroup(group.id),
    retry:()=>problem?.backup?void retryBackup():problem?.retry?void send(problem.retry):refresh()};
}

const Progress=createContext<ReturnType<typeof useProgress>|null>(null);
export function TestedProvider(props:Props) {
  const value=useProgress(props);
  return <Progress.Provider value={value}>{props.children}</Progress.Provider>;
}

export function useQuickLookup() {
  const context=useContext(Progress);
  if(!context?.modern) return;
  return context?.status ?? (()=>unavailable);
}

export function useQuickStatus(identity:string):QuickStatus {
  const lookup=useQuickLookup();
  return lookup?lookup(identity):{...unavailable,preview:true};
}

export function useHeldResults() {
  return useContext(Progress)?.held;
}

export function useExecutionNotice() {
  const context=useContext(Progress);
  return context?.direct?context.executionNotice:undefined;
}

export function useCurrentExecutionMode() {
  return useContext(Progress)?.currentExecution;
}

export function CurrentResultLabel({identity,children}:{identity?:string;children:ReactNode}) {
  const held=useHeldResults();
  const notice=useExecutionNotice();
  if(notice) return <>{notice}</>;
  return identity && held?.has(identity)?<>Review again</>:children;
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
  const {current,currentExecution}=useContext(Progress)!;
  if(!current) return null;
  const {tested,total,unknown,conflicts,excluded,na,incomplete,issues}=current;
  return <>
    <span title={currentExecution?'Confirmed entries only. Pending and On-going steps keep the group in progress.':'Execution progress only'}>
      {total?tested+'/'+total+(currentExecution?' done':' tested'):'Not applicable'}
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
  const {progress,pending,currentExecution}=useContext(Progress)!;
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
    disabled={!next || locked || !!pending} onClick={()=>next && go(next.group,next.index)}>
    {currentExecution?'Next unchecked':'Next untested'}
  </ActionButton>;
}

export function useTestedStep(identity:string) {
  const {execution,currentExecution,progress,issues,status,disabled,checking,reviewed,recordOnly,undo,change,selectReading,executionNotice}=useContext(Progress)!;
  const row=progress?.items.get(identity);
  const attempt=row && execution.forRow(row);
  return {row,currentExecution,savingExecution:!!attempt && !attempt.error,
    markDone:currentExecution && row && eligibleRow(row) && !disabled && !attempt &&
      !(row.effective_tested ?? row.state==='tested')?()=>change(row):undefined,
    issue:issues.get(identity),status:status(identity),disabled:disabled || !!attempt,checking,executionNotice,
    selectSource:(token:string)=>selectReading(identity,token),
    record:!currentExecution && row && row.state!=='tested' && eligibleRow(row)?()=>recordOnly(row,'test'):undefined,
    clear:currentExecution ? row && conflictingTested(row)?()=>change(row):undefined :
      row?.state==='tested' && eligibleRow(row)?()=>recordOnly(row,'clear'):undefined,
    review:row && eligibleRow(row)?(decision:DirectDecision)=>reviewed(row,decision):undefined,
    undo:undo?()=>change(undefined,true):undefined};
}

export function TestedFeedback({identityAction}:{identityAction?:ReactNode}={}) {
  const {execution,data,pending,notice,undo,disabled,problem,retry,change,together,supported,choose,checking,skipped,direct,needLeader}=useContext(Progress)!;
  return <>
    {needLeader && identityAction}
    {execution.errors.map(item=><span key={item.command.request_id} className="c6-progress-problem" role="alert">
      {item.command.action!=='undo' && item.command.step_token?'Step '+item.command.step_token+' · ':''}{item.error}
      <ActionButton size="compact" icon="refresh" onClick={()=>execution.retry(item)}>
        {item.refresh?'Refresh progress':'Retry'}</ActionButton>
    </span>)}
    {!direct && supported && <label className="c6-confirm c6-confirm-mode" title="Clear this option to record execution only">
      <input type="checkbox" checked={together} disabled={checking || !!pending}
        onChange={event=>choose(event.target.checked)}/> Confirm current results with Tested
    </label>}
    {!direct && checking && <span role="status">Checking results…</span>}
    {skipped && <span className="c6-progress-problem" role="alert">{skipped}</span>}
    {problem && !pending?<span className="c6-progress-problem" role="alert">{problem.message}
      <ActionButton size="compact" icon="refresh" onClick={retry}>{problem.backup?'Retry backup':problem.retry?'Retry':'Refresh progress'}</ActionButton>
    </span>:direct ? data?.read_only && <span role="alert">{data.read_only}</span>
      :<span role="status" className={pending?'c6-testing':'c6-progress-notice'}>{pending?'Saving progress…':notice || data?.read_only}</span>}
    {!direct && <ActionButton icon="undo" variant="quiet" size="compact" disabled={!undo || disabled}
      title={undo?'Undo last Tested change in this group · '+undo.count:'No Tested change to undo in this group'}
      aria-label="Undo Tested" onClick={()=>change(undefined,true)}>Undo{undo && undo.count>1?' ('+undo.count+')':''}</ActionButton>}
  </>;
}

export function GroupRecordTools() {
  const {undo,disabled,change,current}=useContext(Progress)!;
  return <>
    {undo && <ActionButton icon="undo" variant="quiet" size="compact" disabled={disabled}
      title={'Restore the last execution change in this group · '+undo.count}
      onClick={()=>change(undefined,true)}>Undo Tested</ActionButton>}
    {current?.managed && <span className="c6-progress-reported">{current.managed} · Backfill or correct only</span>}
  </>;
}

export function GroupRestrictions() {
  const {current}=useContext(Progress)!;
  return current?.checkScope || current?.managed
    ? <span className="c6-progress-reported">{current.checkScope?'Check earlier scope in Workbench':
      current.managed+' · Backfill or correct only'}</span> : null;
}

export function TestedHeader({title}:{title:string}) {
  const {all,partial,disabled,groupReady,change,current,together,direct,currentExecution,checking,executionNotice}=useContext(Progress)!;
  const signedMode=direct && !currentExecution;
  const label=currentExecution?'Done':'Tested';
  const locked=disabled || !groupReady || (signedMode && all);
  const hint=executionNotice ?? (!current?.eligible?'No steps available for batch changes':
    signedMode && all?'All applicable results confirmed. Use step details to make a correction.':
    together && !all?'Confirm actual completion and current results for eligible steps in this group':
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

export function TestedCell({identity,token,openReview,decisionPending,excluded,changingApplicability}:{
  identity:string;token:string;openReview?:()=>void;decisionPending?:boolean;excluded?:boolean;changingApplicability?:boolean;
}) {
  const {execution,currentExecution,progress,disabled,change,pending,together,status,direct,executionNotice}=useContext(Progress)!;
  const row=progress?.items.get(identity);
  const current=status(identity);
  const attempt=row && execution.forRow(row);
  const signedMode=direct && !currentExecution;
  const confirmationIssue=direct && together && (current.roundPending?pendingRetestLabel:row?.confirmation_issue);
  const checked=currentExecution ? !!row && !excluded && (row.effective_tested ?? row.state==='tested') :
    row?.state==='tested' && (!direct || together && row.effective_tested!==false) &&
    (!together || current.confirmed);
  const blocked=excluded || changingApplicability || confirmationIssue || (!checked && row && !eligibleRow(row));
  const label=excluded?'Not applicable':confirmationIssue || executionNotice ||
    (currentExecution ? row?.blocked || (checked?'Clear Done and keep results':'Confirm the current entry') :
    openReview?'Review the retest measurement for this step.':signedMode && checked?'Current result confirmed. Use step details to make a correction.':row && !eligibleRow(row) ? [row.blocked,checked?'Previously tested · Clear this record individually':''].filter(Boolean).join(' · ')
    : direct && !checked && decisionPending && row?.state==='tested'
      ? 'Tested · Decision pending. This step was performed. Confirm the result after deciding.'
    : checked?'Tested':together?'Confirm actual completion and current results'+
      (row?.state==='tested'?' · Tested · Review pending':''):row?.state==='unknown'?'No execution record':'Not tested');
  const waiting=pending && pending.group_id===row?.group_id &&
    (pending.action==='undo' || (!pending.row_id ? row && eligibleRow(row) : pending.row_id===row?.row_id && pending.step_token===token));
  return <label className="c6-row-check" data-execution={row?.state} title={label} aria-busy={!!waiting || !!attempt && !attempt.error}>
    <input type="checkbox" hidden={excluded} checked={checked} aria-label={(currentExecution?'Done':'Tested')+' · Step '+token} aria-description={label}
      disabled={!row || disabled || !!attempt || !!blocked || (signedMode && checked)}
      onChange={()=>openReview && signedMode?openReview():change(row)}/>
    {excluded?<span className="c6-progress-review" aria-label={'Not applicable · Step '+token}>–</span>:
      row?.blocked && <span className={row.restriction==='not_applicable'?'c6-progress-review':'c6-progress-reported'}
        aria-hidden="true">{row.restriction==='not_applicable'?'–':'!'}</span>}
  </label>;
}
