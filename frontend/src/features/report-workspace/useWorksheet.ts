import {flushSync} from 'react-dom';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import {VerifiedReadContext} from './verifiedRead';
import {useContext,useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore} from 'react';
import {ApiRequestError} from '../../api/client';
import {DraftListener,useInternalReport} from './reportContentMode';
import {getWorksheet, checkWorksheet,getWorksheetDrafts, type WorksheetPlan, type WorksheetWord} from '../../api/resultsWorksheet';
import {runtimeLocalStorage as storage, storageNamespace} from '../../runtimeEnvironment';
import type {StepLink} from './stepLink';
import {compareGroup,locateTarget} from './worksheetComparison';
import {rowKey,WorksheetEdits, type Entry} from './worksheetEdits';

type Read = {plan?: WorksheetPlan; word?: WorksheetWord; edits?: WorksheetEdits; error?: string};
const empty=new Map<string,Entry>();
const idle=()=>()=>{};

function useRemoteDrafts(edits:WorksheetEdits|undefined,entries:Map<string,Entry>) {
  const listener=useContext(DraftListener);
  const [change,signal]=useState(0);
  const [unverified,mark]=useState(false);
  const applied=useRef(0);
  useLayoutEffect(()=>{
    if (!listener || !edits) return;
    const receive=()=>signal(n=>n+1);
    listener.current=receive;
    return ()=>{if (listener.current===receive) listener.current=undefined;};
  },[listener,edits]);
  useEffect(()=>{
    if (!edits?.canRefreshRows || !listener || change===applied.current) return;
    const stop=new AbortController();
    const {project_id,matrix_id}=edits.data;
    const done=(verified:boolean)=>{applied.current=change;mark(!verified);};
    void getWorksheetDrafts(project_id,matrix_id,stop.signal).then(remote=>{
      if (stop.signal.aborted || edits.snapshot!==entries || !edits.canRefreshRows) return;
      done(edits.refreshRows(remote));
    }).catch(()=>{if (!stop.signal.aborted && edits.snapshot===entries) done(false);});
    return ()=>stop.abort();
  },[change,entries,listener,edits]);
  return unverified;
}
// Wait for the *rendered* acknowledgement too. If the edit superseded a
// decision, adoption may need a fresh ticket after the draft response.
export function useWorksheetFlush(edits:WorksheetEdits|undefined, entries:Map<string,Entry>, refreshing:boolean) {
  const waiting=useRef<((error?:Error)=>void)|undefined>(undefined);
  const flushing=refreshing || Array.from(entries.values()).some(e=>e.status==='pending' || e.status==='saving');
  useLayoutEffect(()=>{
    if (!waiting.current) return;
    if (!flushing) waiting.current();
    else if (Array.from(entries.values()).some(e=>e.status==='pending')) {
      try { edits?.flushForReport(); } catch (error) { waiting.current(error as Error); }
    }
  },[flushing,edits,entries]);
  useLayoutEffect(()=>()=>waiting.current?.(new Error('The worksheet changed. Check Chapter 6 and try again.')),[edits]);
  // A menu choice starts a new draft and requests Done in the same event,
  // before the next render can expose a pending save to report previews.
  const flushForExecution=!edits?undefined:(signal:AbortSignal)=>new Promise<void>((resolve,reject)=>{
    signal.throwIfAborted();
    if (!flushing && !Array.from(edits.snapshot.values()).some(e=>e.status==='pending' || e.status==='saving')) return resolve();
    if (waiting.current) throw new Error('Wait for the current draft save to finish.');
    const cancel=()=>finish(signal.reason);
    const finish=(error?:Error)=>{
      waiting.current=undefined;
      signal.removeEventListener('abort',cancel);
      if (error) reject(error);
      else resolve();
    };
    waiting.current=finish;
    signal.addEventListener('abort',cancel,{once:true});
    try { edits.flushForReport(); } catch (error) { finish(error as Error); }
  });
  return {flush:flushing?flushForExecution:undefined,flushForExecution};
}

const positionKey=(plan:WorksheetPlan)=>'worksheet-step:'+JSON.stringify([plan.project_id,plan.matrix_id]);
export function rememberStep(plan:WorksheetPlan,origin:StepLink|null,step:StepLink) {
  try {
    storage.setItem(positionKey(plan),JSON.stringify(step));
    const scope=storageNamespace(positionKey(plan));
    window.history.replaceState({...window.history.state,
      connlabWorksheetPosition:{scope,origin,step}},'');
  } catch { /* The server draft does not depend on browser storage. */ }
}
export function initialStep(plan:WorksheetPlan,target:StepLink|null):StepLink|undefined {
  try {
    const saved=window.history.state?.connlabWorksheetPosition;
    if (target && saved?.scope===storageNamespace(positionKey(plan)) &&
        JSON.stringify(saved.origin)===JSON.stringify(target) && locateTarget(plan,saved.step)) return saved.step;
    if (!target) {
      const last=JSON.parse(storage.getItem(positionKey(plan)) || 'null');
      if (locateTarget(plan,last)) return last;
    }
  } catch { /* Continue with the explicit link or first current plan row. */ }
  if (target) return target;
  const group=plan.groups.find(item=>item.rows.length);
  const row=group?.rows[0];
  if (row && group) return {projectId:plan.project_id,matrix:plan.matrix_id,group:group.id,row:row.row_id,token:row.token};
}

// Discard is irreversible. Validate the content returned by the worksheet endpoints
// against the synchronized document before the caller can drop local input.
export async function loadVerifiedWorksheet(state:ReportAuthoringState,
    signal:AbortSignal=new AbortController().signal, target?:StepLink|StepLink[]|null) {
  const {project_id:project,context:{matrix_id:matrix},live}=state;
  const [plan,{word,drafts}]=await Promise.all([getWorksheet(project,signal),checkWorksheet(project,matrix,signal)]);
  const targets=Array.isArray(target) ? target : target ? [target] : [];
  const selected=locateTarget(plan,targets[0] ?? initialStep(plan,null) ?? null);
  if (!selected || [plan,word,drafts].some(item=>item.project_id!==project || item.matrix_id!==matrix))
    throw new Error('The Matrix or result step changed during the read. Check the current step.');
  const output=state.outputs.at(-1);
  const current=live?.status==='current' && word.status==='current' && word.groups.length>0 &&
    !!word.basis && word.basis===output?.artifact?.sha256 && word.file_name===live.file_name;
  const preparing=live?.status==='preparing' && word.basis==='none' &&
    (word.status==='preparing' || word.status==='none');
  if ((!current && !preparing) || (drafts.adoption && drafts.adoption.basis!==word.basis) || !Array.isArray(drafts.rows))
    throw new Error(live?.internal?'The report changed or results could not be verified. Reload the current version.':'Word changed or the results could not be verified. Check the current file and retry.');
  for (const step of targets) {
    const found=locateTarget(plan,step);
    if (!found || (current && !compareGroup(plan,found.group,word).rows.some(
      match=>match.step===found.row && !match.unmatched))) {
      throw new Error('The edited step could not be matched to the current report table. Review your local input.');
    }
  }
  return {plan,word,drafts};
}

export function useWorksheet(projectId:string, target:StepLink|null, matrixId?:string, expected?:{basis:string;file:string}) {
  const internal=useInternalReport();
  const basis=expected?.basis, file=expected?.file;
  const [read,setRead]=useState<Read>({});
  // Only this mount may adopt the exact snapshot from the verified read.
  const verified=useContext(VerifiedReadContext)?.worksheet;
  // A staged peer update has already been read and verified. Install it in
  // the same layout pass so a character cannot fall into a transient body.
  useLayoutEffect(()=>{
    const controller=new AbortController();
    const {signal}=controller;
    let edits:WorksheetEdits|undefined;
    async function load() {
      let plan: WorksheetPlan|undefined;
      try {
        // The full report has already synchronized and resolved its Word headings.
        // Both reads can start now. Neither response by itself authorizes editing.
        const reading=verified ? undefined : getWorksheet(projectId,signal);
        const checking=!verified && matrixId && (!target || target.matrix===matrixId)
          ? checkWorksheet(projectId,matrixId,signal).then(value=>({value}),error=>({error}))
          : undefined;
        plan=verified?.plan ?? await reading!;
        if (signal.aborted) return;
        if (matrixId && plan.matrix_id!==matrixId) {
          setRead({error:'The Matrix changed during the check. Reopen this step from Workbench.'});
          return;
        }
        if (plan.project_id!==projectId || !locateTarget(plan,initialStep(plan,target) ?? null) ||
            (target && !locateTarget(plan,target))) {
          setRead({error:'This step is no longer unique in the current Matrix. Return to Workbench and select a current step.'});
          return;
        }
        setRead({plan});
        const checked=verified ? {value:verified} : await checking;
        if (checked && 'error' in checked) throw checked.error;
        const {word,drafts}=checked?.value ?? await checkWorksheet(projectId,plan.matrix_id,signal);
        if (signal.aborted) return;
        if ([word,drafts].some(data=>data.project_id!==projectId || data.matrix_id!==plan?.matrix_id)) {
          setRead({error:'The Matrix changed during the check. Reopen this step from Workbench.'});
          return;
        }
        if ((basis && (word.status!=='current' || word.basis!==basis || word.file_name!==file || !word.groups.length)) ||
            (drafts.adoption && drafts.adoption.basis!==word.basis)) {
          setRead({plan,error:internal?'The report changed while opening this worksheet. Reload the current version.':'Word changed while opening this worksheet. Retry to check the current file.'});
          return;
        }
        // The empty-state API skips the adoption read when there is no
        // project file or no stored row yet. It still returns a scope token.
        const empty=word.status!=='saved_content' && !drafts.adoption && drafts.review_token && word.basis &&
          (!drafts.rows.length || word.status==='none');
        const detailBasis=word.generated_layout || word.status==='current' && drafts.details_editable ? word.basis : undefined;
        edits=new WorksheetEdits(empty?{...drafts,adoption:{
          token:'',basis:word.basis,ready:0,written:0,outdated:0,conflicts:0,can_save:false,
          message:word.status==='none'?'Prepare a report to create Word.':'Enter a result first.',
        }}:drafts,plan.revision,detailBasis);
        // Use the verified plan's wording for editable rows without changing the shared Matrix.
        if (drafts.editable) {
          // An ordinary wording suggestion cannot authorize a qualitative retest review.
          const retests=new Set(drafts.retest_reviews?.map(rowKey));
          plan={...plan,groups:plan.groups.map(group=>({...group,rows:group.rows.map(step=>
            step.current_normal_result && !step.metrics?.length && !step.execution_issue &&
            !retests.has(rowKey({group_id:group.id,row_id:step.row_id,step_token:step.token}))
              ? {...step,qualitative:true,normal_result:step.current_normal_result} : step)}))};
        }
        // Commit an async read and the external store subscription together. A change
        // between mounting a cell and subscribing can otherwise restore stale text.
        // Verified reads already run synchronously in this layout effect.
        const install=()=>setRead({plan,word,edits});
        if (verified) install();
        else flushSync(install);
      } catch (cause) {
        if (signal.aborted) return;
        if (cause instanceof ApiRequestError && cause.status===409) {
          setRead({error:'The Matrix or report changed. Reopen this step from Workbench.'});
        } else {
          setRead({plan,error:(plan?internal?'Report or drafts could not be verified. Only the Matrix plan is shown. ':'Word or drafts could not be verified. Only the Matrix plan is shown. ':
            'Could not load this Matrix step. ')+(cause as Error).message});
        }
      }
    }
    void load();
    return ()=>{controller.abort();edits?.stop();};
  },[projectId,target,matrixId,basis,file,internal]);
  const entries=useSyncExternalStore(read.edits?.subscribe ?? idle,()=>read.edits?.snapshot ?? empty);
  const peerIssue=useRemoteDrafts(read.edits,entries);
  return {...read,entries,peerIssue};
}
