import type {StepLink} from './stepLink';
import {useInternalReport} from './reportContentMode';
import {matchesPublication} from './worksheetState';
import {useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {ApiRequestError} from '../../api/client';
import {getReportAuthoring, type ReportAuthoringState} from '../../api/reportAuthoring';
import type {PreviewRequest} from '../../api/reportPreview';
import {
  applyWorksheetResults, getWorksheetDrafts, type WorksheetAdoption, type WorksheetApply, type WorksheetDrafts,
} from '../../api/resultsWorksheet';
import {rowKey, type Entry, type WorksheetEdits} from './worksheetEdits';
import {readPending} from './pendingChapter';
import {sameText} from './worksheetReplies';

type View=Map<string,Entry>;
type ManualWrite = {manual_review:string; plan_id:string; output_id:string; revision:number};
type Publication = {body:WorksheetApply; original?:ManualWrite};
type Check={view:View; approval?:WorksheetAdoption; issue?:string; projection?:View};

// The token binds decisions, managed Word rows and conflicts. Typing a new,
// unsigned draft does not change that set or require another Word read.
function reuse(previous:Check,view:View) {
  if (previous.view===view) return previous;
  if (previous.issue) return;
  const projection=new Map(view);
  for (const key of new Set([...view.keys(),...previous.view.keys()])) {
    const current=view.get(key);
    const old=previous.projection?.get(key) ?? previous.view.get(key);
    if (current===previous.view.get(key)) {
      if (old) projection.set(key,old);
      continue;
    }
    if (old?.saved?.decision || old?.saved?.word_state || old?.saved?.body_written || current?.saved?.decision ||
        current?.saved?.base_result || current?.saved?.base_comment ||
        current?.saved?.word_state || current?.saved?.revocation) return;
  }
  return {...previous,view,projection};
}
function project(view:View,remote:Approved):Check {
  const projection=new Map(view);
  for (const saved of remote.rows) {
    const key=rowKey(saved);
    const here=view.get(key);
    if (here) projection.set(key,{...here,saved});
  }
  return {view,approval:remote.adoption,projection};
}
type Approved=WorksheetDrafts & {adoption:WorksheetAdoption};
export type WorksheetCell=import('./ReportVisit').EditedCell;
export type ReportSave={
  planBlocked?:string;
  planReport?:import('../../api/reportStepPlan').ReportEdition;
  applyPlan?:(plan:import('../../api/reportStepPlan').ReportStepPlan,report:ReportAuthoringState,target:StepLink)=>void;
  generating?:boolean;
  canInstallPeer?:()=>boolean;
  onCellFocus?:(cell:WorksheetCell)=>void;
  onCellLeave?:(cell:WorksheetCell)=>void;
  recordInput?:(cell:WorksheetCell,value:string)=>void;
  onCellEdit?:(step:StepLink,field:WorksheetCell['field'])=>void;
  resumeCell?:WorksheetCell;
  onResume?:(cell:WorksheetCell)=>void;
  uncertain?:boolean;
  onReviewBasis?:()=>void;
  onMatrixMove?:(edited?:boolean)=>void;
  expectedWord?:{basis:string;file:string};
  onReadError?:(failed:boolean)=>void;
  onBusy?:(busy:boolean)=>void;
  onEdit?:(phase:'queued'|'changed'|'restored')=>void;
  onAuthored?:WorksheetEdits['onAuthored'];
  progressSlot?:HTMLElement|null;
  reloadReport?:()=>void;
  slot:HTMLElement|null; blocked?:string;
  onApplied?:(state:ReportAuthoringState)=>void;
  onReview?:(token:string,coverage?:string,rechecking?:boolean,versions?:PreviewRequest['worksheet_versions'],merge?:string)=>void;
};

// A newer approval must never authorize rows that aren't shown in this editor.
// Keep local input, even if another window has a perfectly valid newer result.
function verifies(remote:WorksheetDrafts,view:View,base:Approved):remote is Approved {
  if (!remote.editable || remote.review_token!==base.review_token || remote.project_id!==base.project_id || remote.matrix_id!==base.matrix_id ||
      remote.adoption?.basis!==base.adoption.basis || remote.rows.length!==view.size) return false;
  const keys=new Set<string>();
  return remote.rows.every(r=>{
    const key=rowKey(r);
    const here=view.get(key)?.saved;
    if (!here || keys.has(key)) return false;
    keys.add(key);
    return here.version===r.version && sameText(here,r) && here.decision?.outcome===r.decision?.outcome &&
      here.decision?.confirmed_at===r.decision?.confirmed_at && here.decision?.confirmed_by===r.decision?.confirmed_by;
  });
}
export function useWorksheetAdoption(edits:WorksheetEdits|undefined,view:View,pending:boolean,reload:()=>void,report?:ReportSave) {
  const internal=useInternalReport();
  const [checked,setChecked]=useState<Check>();
  const [problem,setProblem]=useState('');
  const [conflict,setConflict]=useState(false);
  const [applied,setApplied]=useState(false);
  const request=useRef<WorksheetApply | undefined>(undefined);
  const [uncertain,setUncertain]=useState<Publication>();
  const initial=useRef<View | undefined>(undefined);
  const mounted=useRef(false);
  const data=edits?.data;
  if (data && !initial.current) initial.current=view;
  const active=!!data?.adoption && data.editable;
  const current=useMemo(()=>{
    if (!active || pending || !initial.current) return;
    return reuse(checked ?? {view:initial.current,approval:data?.adoption},view);
  },[active,checked,data,pending,view]);
  const approval=pending || applied?undefined:current?.approval;
  const refresh=active && !pending && !applied && !current;
  const notifying=report?.onReview;
  const versions=useMemo(()=>data && Array.from(view.values()).flatMap(({saved})=>{
    if (!saved) return [];
    const {group_id,row_id,step_token,version}=saved;
    return [{group_id,row_id,step_token,version}];
  }),[data,view]);
  useLayoutEffect(()=>{mounted.current=true;return ()=>{mounted.current=false;};},[]);
  useLayoutEffect(()=>{
    if (data && !pending) notifying?.(approval?.worksheet_review || '',approval?.evidence_token ?? approval?.token,refresh,versions,data.merge_token);
  },[data,approval,notifying,refresh,pending,versions]);
  useEffect(()=>{
    if (!refresh || !data?.adoption) return;
    const abort=new AbortController();
    const {signal}=abort;
    const base={...data,adoption:data.adoption};
    void getWorksheetDrafts(data.project_id,data.matrix_id,signal).then(next=>{
      if (signal.aborted) return;
      const latest=!next.adoption && !base.adoption.token && base.adoption.basis==='none'
        ? {...next,adoption:base.adoption}:next;
      setChecked(verifies(latest,view,base)?project(view,latest):
        {view,issue:internal?'The saved results or report changed. Recheck before saving.':'The saved results or Word file changed. Recheck before saving.'});
    },cause=>{
      if (!signal.aborted) setChecked({view,issue:'Could not verify saved results. '+String(cause)});
    });
    return ()=>abort.abort();
  },[data,refresh,view]);
  function save() {
    if (!data || !approval?.can_save || !approval.token) return;
    if (request.current?.token!==approval.token) {
      request.current={matrix_id:data.matrix_id,token:approval.token,request_id:crypto.randomUUID()};
    }
    return submit({body:request.current});
  }

  // can_save applies only to the ordinary ready rows. A manual change needs
  // its own scoped plan, even when those rows are empty or separately writable.
  const manual=active && approval?.token && !approval.write_blocker && !conflict && !report?.blocked ? {
    project:data.project_id, matrix:data.matrix_id, token:approval.token,
    replace:(original:ManualWrite)=>submit({original,body:{
      matrix_id:data.matrix_id,token:approval.token,request_id:crypto.randomUUID(),
      manual_review:original.manual_review,plan_id:original.plan_id,
    }}),
  }:undefined;

  async function submit(publication:Publication) {
    const {body,original}=publication;
    if (!edits || !data || conflict || report?.blocked || pending || (applied && uncertain!==publication)) return;
    if (readPending(data.project_id,undefined,-1)) {
      setProblem('Check unsaved chapter changes in this project before saving.');
      return;
    }
    if (!edits.beginApply(view)) return;
    const {project_id}=data;
    setUncertain(undefined);
    setProblem('');
    let responded=false;
    let snapshot:boolean|undefined;
    try {
      const receipt=await applyWorksheetResults(project_id,body);
      responded=true;
      snapshot=receipt?.snapshot_failed;
      const oneRow=receipt?.saved===1 || (receipt?.saved===0 && publication===uncertain);
      if (!receipt?.plan_id || !receipt.output_id || receipt.token!==body.token ||
          (original && (!oneRow || receipt.plan_id!==original.plan_id || !Number.isSafeInteger(receipt.revision) ||
            receipt.revision<=original.revision || receipt.output_id===original.output_id))) {
        if (mounted.current) setApplied(true);
        throw new Error('Check the latest report in this project.');
      }
      if (!mounted.current) return;
      setApplied(true);
      if (report?.onApplied || original) {
        const next=await getReportAuthoring(project_id);
        if (!mounted.current) return;
        if (!next.live || next.live.status!=='current' || !matchesPublication(receipt,next,project_id,body.token)) {
          throw new Error('Check the latest report in this project.');
        }
        report?.onApplied?.(next);
      }
      reload();
    } catch (cause) {
      if (!mounted.current) return;
      if (cause instanceof ApiRequestError && cause.status===409) setConflict(true);
      // A lost manual receipt may mean Word already changed. Block all other
      // edits and retry only that same authorization and request id.
      else if (original && !responded && (!(cause instanceof ApiRequestError) || cause.status>=500)) {
        setApplied(true);
        setUncertain(publication);
      }
      setProblem((responded?internal?'Could not verify the save receipt. Reload Report before editing. ':'Could not verify the Word receipt. Reload Report before editing. ':'')+
        (cause instanceof Error?cause.message:'Could not verify the save. Check the report and retry.'));
    } finally {
      edits.finishApply(snapshot);
    }
  }
  const projection=current?.projection ?? view;
  const retryManual=uncertain ? ()=>submit(uncertain) : undefined;
  return {save,manual,retryManual,approval,projection,versions,refresh,applied,issue:problem || current?.issue,stale:conflict || !!current?.issue};
}
