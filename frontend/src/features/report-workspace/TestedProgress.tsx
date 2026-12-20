import {createContext, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode} from 'react';
import {retryWorksheetSnapshot} from '../../api/resultsWorksheet';
import {ApiRequestError} from '../../api/client';
import {getRuntimeEnvironment} from '../../runtimeEnvironment';
import {getTested, recordTested, listenTested, publishTested, type TestedCommand, type TestedSnapshot, type TestedRow} from '../../api/tested';
import type {WorksheetGroup} from '../../api/resultsWorksheet';
import {ActionButton} from '../../components/common/Actions';
import {rowKey} from './worksheetReplies';


type Undo={group:string;revision:number;request:string;count:number};
type Problem={message:string;retry?:TestedCommand;backup?:boolean};
type Props={project:string;matrix:string;group:WorksheetGroup;children:ReactNode};

// The server owns the history. This tab remembers only its own latest command
// so a chapter change cannot turn Undo into a reversal of another user's work.
const lastChange=new Map<string,Undo>();
function useProgress({project,matrix,group}:Props) {
  const env=getRuntimeEnvironment();
  const scope=JSON.stringify([env?.environment,env?.instance_id,project,matrix]);
  const [data,setData]=useState<TestedSnapshot>();
  const [problem,alert]=useState<Problem>();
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
  const refresh=()=>reload(n=>n+1);
  useEffect(()=>{

    const matches=(value:TestedSnapshot)=>value?.project_id===project && value.matrix_id===matrix;
    const update=async()=>{
      if(busy.current) return;
      const id=++generation.current;
      try {
        const next=await getTested(project,matrix);
        if(id!==generation.current) return;
        if(!matches(next) || !Array.isArray(next.rows) || !Number.isSafeInteger(next.revision)) throw new Error();
        setData(old=>old && old.revision>next.revision?old:next);
        alert(old=>old?.retry || old?.backup?old:undefined);
      } catch {
        if(id===generation.current) {
          setData(undefined);
          alert(old=>old?.retry || old?.backup?old:{message:'Cannot load Tested progress. Check the current Matrix.'});
        }
      }
    };
    const stop=listenTested(next=>{
      if(!matches(next) || busy.current) return;
      setData(old=>!old || old.revision<next.revision?next:old);
      notify('');
    });
    window.addEventListener('focus',update);
    void update();
    return ()=>{
      generation.current++;
      stop();
    };
  },[project,matrix,attempt]);

  async function send(command:TestedCommand) {
    if(busy.current) return;
    busy.current=true;
    generation.current++;
    submit(command);
    alert(undefined);
    notify('');
    try {
      const next=await recordTested(project,command);
      if(next?.project_id!==project || next.matrix_id!==matrix || !Number.isInteger(next.changed) ||
        next.revision<command.revision || !Array.isArray(next.rows)) throw new Error();
      setData(next);
      if(command.action==='undo') lastChange.delete(scope);
      else if(next.changed && next.revision===command.revision+1) {
        lastChange.set(scope,{group:command.group_id,revision:next.revision,request:command.request_id,count:next.changed});
      }
      notify(command.action==='undo'?'Progress restored':next.changed?'Progress saved':'No progress changes');
      if(next.snapshot_failed) alert({message:'Progress recorded. Library backup pending.',backup:true});
      publishTested(next);
    } catch(error) {
      if(error instanceof ApiRequestError && error.status<500) {
        alert({message:'Progress not changed. '+error.message});
      } else {
        alert({message:'Progress not verified. Retry this same request.',retry:command});
      }
    } finally {
      busy.current=false;
      submit(undefined);
    }
  }

  async function retryBackup() {
    if(busy.current) return;
    busy.current=true;
    try {
      if(!(await retryWorksheetSnapshot(project)).snapshot_failed) alert(undefined);
    } catch {
      alert({message:'Progress recorded. Retry the library backup.',backup:true});
    } finally { busy.current=false; }
  }

  const items=useMemo(()=>{
    const map=new Map<string,TestedRow>();
    for(const row of data?.rows ?? []) {
      if(row.group_id===group.id) map.set(rowKey(row),row);
    }
    return map;
  },[data,group]);
  const rows=group.rows.map(step=>items.get(rowKey({group_id:group.id,row_id:step.row_id,step_token:step.token})));
  const eligible=rows.filter(row=>row && (!row.blocked || row.state==='tested'));
  const tested=eligible.filter(row=>row?.state==='tested').length;
  const unknown=rows.filter(row=>row?.state==='unknown').length;
  const all=tested>0 && tested===eligible.length;
  const partial=tested>0 && !all;
  const disabled=!!(!data || pending || problem || data.read_only);
  const last=lastChange.get(scope);
  const undo=last?.group===group.id && last.revision===data?.revision?last:undefined;

  function change(row?:TestedRow,revert=false) {
    if(disabled || !data) return;
    const base={matrix_id:matrix,group_id:group.id,revision:data.revision,request_id:crypto.randomUUID()};
    if(revert) {
      if(undo) void send({...base,action:'undo',undo_request_id:undo.request});
      return;
    }
    const clear=row?row.state==='tested':all;
    if(row?.blocked && !clear) return;
    void send({...base,action:clear?'clear':'test',...(row?{row_id:row.row_id,step_token:row.step_token}:{})});
  }
  return {data,problem,notice,pending,disabled,items,tested,unknown,all,partial,undo,change,
    groupReady:eligible.length>0 && rows.every(Boolean) && items.size===rows.length,
    retry:()=>problem?.backup?void retryBackup():problem?.retry?void send(problem.retry):refresh()};
}

const Progress=createContext<ReturnType<typeof useProgress>|null>(null);
export function TestedProvider(props:Props) {
  const value=useProgress(props);
  return <Progress.Provider value={value}>{props.children}</Progress.Provider>;
}

export function TestedCount({total}:{total:number}) {
  const {data,tested,unknown}=useContext(Progress)!;
  return data?<span title="Execution progress only">{tested}/{total} tested{unknown>0 && <small> · {unknown} unknown</small>}</span>:null;
}

export function TestedFeedback() {
  const {data,pending,notice,undo,disabled,problem,retry,change}=useContext(Progress)!;
  return <>
    {problem?<span className="c6-progress-problem" role="alert">{problem.message}
      <ActionButton size="compact" icon="refresh" onClick={retry}>{problem.backup?'Retry backup':problem.retry?'Retry':'Refresh progress'}</ActionButton>
    </span>:<span role="status" className={pending?'c6-testing':'c6-progress-notice'}>{pending?'Saving progress…':notice || data?.read_only}</span>}
    <ActionButton icon="undo" variant="quiet" size="compact" disabled={!undo || disabled}
      title={undo?'Undo last Tested change in this group · '+undo.count:'No Tested change to undo in this group'}
      aria-label="Undo Tested" onClick={()=>change(undefined,true)}>Undo{undo && undo.count>1?' ('+undo.count+')':''}</ActionButton>
  </>;
}

export function TestedHeader({title}:{title:string}) {
  const {all,partial,disabled,groupReady,change}=useContext(Progress)!;
  const ref=useRef<HTMLInputElement>(null);
  useLayoutEffect(()=>{if(ref.current) ref.current.indeterminate=partial;});
  return <label className="c6-confirm" data-state={disabled?'locked':all?'complete':'available'}
    title={all?'Clear Tested for this group':'Mark all applicable steps in this group as tested'}>
    Tested
    <input ref={ref} type="checkbox" aria-label={'Tested · '+title} disabled={disabled || !groupReady}
      checked={all} onChange={()=>change()}/>
  </label>;
}

export function TestedCell({identity,token}:{identity:string;token:string}) {
  const {items,disabled,change,pending}=useContext(Progress)!;
  const row=items.get(identity);
  const checked=row?.state==='tested';
  const blocked=!checked && row?.blocked;
  const label=row?.blocked || (checked?'Tested':row?.state==='unknown'?'No execution record':'Not tested');
  const waiting=pending && pending.group_id===row?.group_id &&
    (pending.action==='undo' || !pending.row_id || (pending.row_id===row?.row_id && pending.step_token===token));
  return <label className="c6-row-check" data-execution={row?.state} title={label} aria-busy={!!waiting}>
    <input type="checkbox" checked={checked} aria-label={'Tested · Step '+token} aria-description={label}
      disabled={!row || disabled || !!blocked} onChange={()=>change(row)}/>
    {row?.blocked && <span className="c6-progress-problem" aria-hidden="true">!</span>}
  </label>;
}
