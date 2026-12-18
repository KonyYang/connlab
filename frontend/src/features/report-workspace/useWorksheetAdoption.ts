import {matchesPublication} from './worksheetState';
import {useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {ApiRequestError} from '../../api/client';
import {getReportAuthoring, type ReportAuthoringState} from '../../api/reportAuthoring';
import {
  applyWorksheetResults, getWorksheetDrafts, type WorksheetAdoption, type WorksheetApply, type WorksheetDrafts,
} from '../../api/resultsWorksheet';
import {rowKey, type Entry, type WorksheetEdits} from './worksheetEdits';
import {readPending} from './pendingChapter';
import {sameText} from './worksheetReplies';

type View=Map<string,Entry>;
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
    if (old?.saved?.decision || old?.saved?.word_state || current?.saved?.decision ||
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
export type ReportSave={
  reloadReport?:()=>void;
  slot:HTMLElement|null; blocked?:string;
  onApplied?:(state:ReportAuthoringState)=>void;
  onReview?:(token:string,coverage?:string,rechecking?:boolean)=>void;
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
  const [checked,setChecked]=useState<Check>();
  const [problem,setProblem]=useState('');
  const [conflict,setConflict]=useState(false);
  const [applied,setApplied]=useState(false);
  const request=useRef<WorksheetApply | undefined>(undefined);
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
  useLayoutEffect(()=>{mounted.current=true;return ()=>{mounted.current=false;};},[]);
  useLayoutEffect(()=>{
    if (active) notifying?.(approval?.worksheet_review || '',approval?.evidence_token ?? approval?.token,refresh);
  },[active,approval,notifying,refresh]);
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
        {view,issue:'The saved results or Word file changed. Recheck before saving.'});
    },cause=>{
      if (!signal.aborted) setChecked({view,issue:'Could not verify saved results. '+String(cause)});
    });
    return ()=>abort.abort();
  },[data,refresh,view]);
  async function save() {
    if (data && readPending(data.project_id,undefined,-1)) {
      setProblem('Check unsaved chapter changes in this project before saving Word.');
      return;
    }
    if (conflict || !approval?.can_save || !approval.token || !edits || !data || report?.blocked || !edits.beginApply(view)) return;
    const {project_id,matrix_id}=data;
    if (request.current?.token!==approval.token) request.current={matrix_id,token:approval.token,request_id:crypto.randomUUID()};
    setProblem('');
    let responded=false;
    let snapshot:boolean|undefined;
    try {
      const receipt=await applyWorksheetResults(project_id,request.current);
      responded=true;
      snapshot=receipt?.snapshot_failed;
      if (!receipt?.plan_id || !receipt.output_id || receipt.token!==approval.token) {
        if (mounted.current) setApplied(true);
        throw new Error('Check the latest report in this project.');
      }
      if (!mounted.current) return;
      setApplied(true);
      if (report?.onApplied) {
        const next=await getReportAuthoring(project_id);
        if (!mounted.current) return;
        if (!next.live || next.live.status!=='current' || !matchesPublication(receipt,next,project_id,approval.token)) {
          throw new Error('Check the latest report in this project.');
        }
        report.onApplied(next);
      }
      reload();
    } catch (cause) {
      if (!mounted.current) return;
      if (cause instanceof ApiRequestError && cause.status===409) setConflict(true);
      setProblem((responded?'Could not verify the Word receipt. Reload Report before editing. ':'')+
        (cause instanceof Error?cause.message:'Could not verify the save. Check Word and retry.'));
    } finally {
      edits.finishApply(snapshot);
    }
  }
  const projection=current?.projection ?? view;
  return {save,approval,projection,refresh,applied,issue:problem || current?.issue,stale:conflict || !!current?.issue};
}
