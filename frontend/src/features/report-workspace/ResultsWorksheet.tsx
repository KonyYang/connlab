import {CurrentResultLabel,TestedProvider,RetestTarget,TestedCount,TestedHeader,TestedFeedback,NextUntested,GroupRestrictions} from './TestedProgress';
import {worksheetAction} from './worksheetState';
import {useReportVisit} from './ReportVisit';
import {useWorksheetResume} from './useWorksheetResume';
import {Fragment, useCallback, useContext, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type RefObject} from 'react';
import {createPortal} from 'react-dom';
import {useWorksheetAdoption, type ReportSave} from './useWorksheetAdoption';
import {useWorksheetLeader,WorksheetLeader} from './WorksheetLeader';
import {worksheetProgress,worksheetComparisons} from './worksheetProgress';
import {ManualWorksheetReview} from './ManualWorksheetReview';
import {GroupNavigation} from './WorksheetConfirm';
import {ReadingPeerChapter,useInternalReport} from './reportContentMode';
import type {Outcome, WorksheetGroup, WorksheetRow as Step, WordGroup} from '../../api/resultsWorksheet';
import {ActionBar, ActionButton} from '../../components/common/Actions';
import {UiIcon} from '../../components/common/UiIcon';
import {followStepLink,type StepLink} from './stepLink';
import type {TestedSnapshot} from '../../api/tested';
import {columnNames,locateTarget} from './worksheetComparison';
import {initialStep, rememberStep, useWorksheet, useWorksheetFlush} from './useWorksheet';
import {VerifiedReadContext} from './verifiedRead';
import {rowKey,rowValues, type Entry} from './worksheetEdits';
import {usePreviewReader} from './previewInputs';
import {WorksheetAttention} from './WorksheetAttention';
import {WorksheetDirectRow} from './WorksheetDirectRow';
import {ExecutionDetailRows,RetainedDetails} from './ExecutionDetailRows';
import {PlanActions,protectedDetailReason,WorksheetStepEditor,type StepActions,type StepOperation} from './WorksheetStepActions';
import {WorksheetStepDetails} from './WorksheetStepDetails';
import {useWorksheetImport,WorksheetImportSlot} from './WorksheetImportHost';
import {context, identify} from './WorksheetCells';
import {ReportNotes} from './ReportNotes';
import {ResultPhotos, type ResultPhotoEditor} from './ResultPhotos';
import {MeasurementImport} from './MeasurementImport';
import './resultsWorksheet.css';

const currentColumns=columnNames.map((name,i)=>i===4?'Results':name);

type Props = {
  projectId:string; target:StepLink|null; reportSave?:ReportSave; reportRevision?:number|string; matrixId?:string; disabled?:boolean;
  onPendingChange?:(pending:boolean)=>void; onStepChange?:(step:StepLink, group:WorksheetGroup)=>void;
  startAtTarget?:boolean;
  photoEditor?:ResultPhotoEditor;
  openEvidence?:()=>void;
  sources?:(step:StepLink)=>ReactNode;
  onDataTools?:(step:StepLink)=>void;
};
type ScrollPosition = {top:number;left:number};
type WorksheetField = 'result' | 'comment';
type ImportPosition = ScrollPosition & {step:StepLink;wide:boolean;field:WorksheetField};

export default function ResultsWorksheet(props:Props) {
  const [attempt,retry]=useState(0);
  const [warning,warn]=useState('');
  const [move,follow]=useState<{scope:string;step:StepLink;revision?:number}>();
  const restoredImport=useRef<ImportPosition | undefined>(undefined);
  const scope=JSON.stringify([props.projectId,props.matrixId,props.target,props.reportRevision]);
  const destination=move?.scope===scope?move.step:undefined;
  const onMatrixMove=props.reportSave?.onMatrixMove;
  const onMove=useCallback((step:StepLink,revision?:number,notice?:string,edited=false)=>{
    warn(notice || '');
    follow({scope,step,revision});
    onMatrixMove?.(edited);
  },[scope,onMatrixMove]);
  const sheet=<Sheet key={JSON.stringify([scope,destination,move?.revision,attempt])}
    {...props} target={destination ?? props.target} onMove={onMove}
    retry={()=>retry(n=>n+1)} restoredImport={restoredImport}/>;
  // A previously staged read still contains the old step numbers.
  return destination?<VerifiedReadContext.Provider value={undefined}>
    {warning && <div role="alert" className="c6-warning">{warning}</div>}
    {sheet}</VerifiedReadContext.Provider>:sheet;
}
const decisionStatus: Record<Outcome,string> = {
  pass:'Result confirmed',fail:'Result confirmed',pending:'Pending review',not_applicable:'Not applicable',
};
function statusOf(entries:Map<string,Entry>,outcome?:Outcome) {
  const issues=Array.from(entries.values()).filter(e=>e.status);
  const problem=issues.find(e=>e.status==='conflict' || e.status==='failed' || e.status==='rejected');
  const label=problem?.status==='conflict'?'Conflict':problem?.status==='rejected'?'Check observation':
    problem?'Save failed':issues.length?'Saving…':
    outcome?decisionStatus[outcome]:Array.from(entries.values()).some(e=>e.saved)?'Draft saved':'';
  return {problem,label,pending:issues.length>0};
}
function stepActionBlocker(state:ReturnType<typeof context>,entry?:Entry) {
  if (entry?.detachedDetail) return 'Review the unsent details from the previous plan first.';
  if (!state.allowed || state.stale || entry?.needsRefresh) return 'Check this step against the current report in Details.';
  const failed=entry?.status==='failed' || entry?.status==='rejected' || entry?.status==='conflict';
  // Rejected detail input can be corrected by reopening its own structure.
  if (entry?.uncertainWrite || failed && (!entry?.detailWrite || state.locked))
    return 'Resolve the unsaved changes on this step first.';
  if (state.locked || entry?.detailWrite && !failed) return 'Wait for this step to finish saving, then try again.';
}
function focusedCell(table:HTMLElement|null,step:StepLink):import('./ReportVisit').EditedCell | undefined {
  const input=document.activeElement;
  if (!(input instanceof HTMLTextAreaElement) || !table?.contains(input) || !input.closest('tr.is-target')) return;
  const field=input.dataset.field;
  if (field==='result' || field==='comment') return {step,field,selection:{
    text:input.value,start:input.selectionStart,end:input.selectionEnd,direction:input.selectionDirection,
  }};
}
function worksheetScrollRegion(grid: HTMLDivElement) {
  const chapter = grid.closest<HTMLElement>('[data-chapter-viewport="6"] .report-editor-detail');
  return chapter && getComputedStyle(chapter).overflowY === 'auto' ? chapter : grid;
}

function restoreImportPosition(grid: HTMLDivElement, saved: ImportPosition) {
  worksheetScrollRegion(grid).scrollTop=saved.top;
  grid.scrollLeft=saved.left;
  const row=grid.querySelector('tr.is-target');
  const field=row?.querySelector<HTMLTextAreaElement>('textarea[data-field="'+saved.field+'"]:enabled');
  (field ?? row?.querySelector<HTMLElement>('td[data-result]'))?.focus({preventScroll:true});
}

function Sheet({projectId,matrixId,target,startAtTarget,retry,onMove,onStepChange,onPendingChange,disabled,reportSave,photoEditor,
  openEvidence,sources,onDataTools,restoredImport}: Props & {retry:()=>void;
    onMove:(step:StepLink,revision?:number,notice?:string,edited?:boolean)=>void;restoredImport:RefObject<ImportPosition | undefined>}) {
  const visible=useReportVisit()?.active ?? true;
  const [origin]=useState(target);
  const internal=useInternalReport();
  const readingPeer=useContext(ReadingPeerChapter);
  // The sheet key changes with the saved body. Generating the same body
  // advances only its receipt, not the source verified at this mount.
  const [expectedOnOpen]=useState(reportSave?.expectedWord);
  const {plan,word,error,edits,entries,peerIssue}=useWorksheet(projectId,origin,matrixId,
    internal ? expectedOnOpen : reportSave?.expectedWord);
  // Accepted suggestions, list selections and undo don't emit a native change.
  // Track them for the same save, resume and recovery route as typed text.
  useLayoutEffect(()=>{
    if (!edits || !plan || !reportSave?.onCellEdit) return;
    edits.onCellAction=(value,field,latest=true)=>{
      const step={projectId,matrix:plan.matrix_id,group:value.group_id,row:value.row_id,token:value.step_token};
      reportSave.recordInput?.({step,field},value[field]);
      if (latest) reportSave.onCellEdit?.(step,field);
    };
    return ()=>{edits.onCellAction=undefined;};
  },[edits,plan,projectId,reportSave]);
  const [chosen,choose]=useState<StepLink | undefined>(()=>restoredImport.current?.step);
  const [restorePhotos]=useState(photoEditor?.photos.draft?.id);
  // An explicit chapter issue jump takes precedence over an earlier visit to the same link.
  const initial=useMemo(()=>{
    if (!plan) return;
    if (origin?.basis || origin?.panel) return origin;
    const previous=startAtTarget && origin ? origin : initialStep(plan,origin);
    const restored=restorePhotos && restorePhotos!==previous?.group && plan.groups.find(item=>item.id===restorePhotos);
    if (!restored || !restored.rows.length) return previous;
    const row=restored.rows[0];
    return {projectId,matrix:plan.matrix_id,group:restored.id,row:row.row_id,token:row.token};
  },[plan,origin,startAtTarget,restorePhotos,projectId]);
  const selected=chosen ?? initial;
  const location=useMemo(()=>plan && locateTarget(plan,selected ?? null),[plan,selected]);
  const group=location?.group;
  const comparisons=useMemo(()=>plan && worksheetComparisons(plan,word),[plan,word]);
  const comparison=group && comparisons?.byGroup.get(group.id);
  const headers=internal ? currentColumns : comparison?.headers ?? currentColumns;
  const active=comparison?.rows.find(row=>row.step===location?.row);
  const activeKey=group && active && rowKey(identify(group.id,active));
  const current=activeKey?entries.get(activeKey):undefined;
  const confirmed=current?.saved?.word_state!=='conflict' && !!current?.saved?.decision && !!word?.basis && current.value.basis===word.basis &&
    !!active && !active.unmatched && !active.differences.includes(2) &&
    current.value.base_result===active.values[4] && current.value.base_comment===active.values[5];
  const {pending:dirtyRows,problem,label}=statusOf(entries,confirmed ? current.saved?.decision?.outcome : undefined);
  const unsaved=dirtyRows;
  const exclusions=useMemo(()=>JSON.stringify(Array.from(entries)
    .filter(([,entry])=>entry.saved?.excluded_from_execution || entry.saved?.decision?.outcome==='not_applicable')
    .map(([key,entry])=>[key,entry.saved?.version])),[entries]);
  const evidence=useMemo(()=>!word?undefined:JSON.stringify([word.basis,edits?.data.review_token,
    Array.from(entries).flatMap(([key,entry])=>entry.saved?[[key,entry.saved.version]]:[])]),
    [word?.basis,edits?.data.review_token,entries]);
  const [importMode,openImport]=useState<'step'|'all'>();
  const hosted=useWorksheetImport();
  const tool=internal?hosted:undefined;
  const importing=!!importMode || !!(tool?.session && !tool.session.minimized);
  const blocked=useMemo(()=>new Set(edits?.data.blocked?.map(rowKey)),[edits]);
  const retestReviews=useMemo(()=>new Set(edits?.data.retest_reviews?.map(rowKey)),[edits]);
  const writeLocked=!!importMode || !!tool?.writing || !!(edits?.applying || edits?.snapshotBusy);
  const moved=!!edits?.matrixMoved;
  const adoption=useWorksheetAdoption(edits,entries,unsaved || writeLocked || moved,retry,reportSave);
  const {approval,projection}=adoption;
  const leader=useWorksheetLeader();
  const progress=useMemo(()=>plan && worksheetProgress(plan,word,edits?.data,projection,blocked,comparisons),
    [plan,word,edits,projection,blocked,comparisons]);
  const targets=group && progress?.groups.get(group.id)?.targets;
  const [executing,setExecuting]=useState(false);
  const [peerPlan,setPeerPlan]=useState<TestedSnapshot>();
  const [operation,launch]=useState<StepOperation>();
  const pending=executing || unsaved || writeLocked || adoption.refresh || !!edits?.composingInput;
  useLayoutEffect(()=>{
    // Remount only after every queued edit has its own receipt. Never apply a moved result to the old grid.
    if (!plan || !edits || pending || operation || importing || !visible) return;
    let step=edits.renumberedStep;
    if (!step && peerPlan && edits.canRefreshRows && selected && group) {
      const matches=peerPlan.rows.filter(item=>item.group_id===group.id && item.row_id===selected.row);
      if (matches.length===1 && group.rows.filter(item=>item.row_id===selected.row).length===1)
        step=matches[0];
    }
    if (!step?.step_token) return;
    const next={projectId,matrix:plan.matrix_id,group:step.group_id,row:step.row_id,token:step.step_token};
    followStepLink(origin,next);
    onMove(next,peerPlan?.matrix_revision);
  },[edits,entries,pending,operation,importing,plan,onMove,projectId,visible,selected,group,origin,peerPlan]);
  const writing=executing || writeLocked;
  const {flush,flushForExecution}=useWorksheetFlush(edits,entries,adoption.refresh);
  const onAuthored=reportSave?.onAuthored;
  useLayoutEffect(()=>{
    if (!edits) return;
    edits.onAuthored=onAuthored;
    return ()=>{edits.onAuthored=undefined;};
  },[edits,onAuthored]);
  const onEdit=reportSave?.onEdit;
  const queued=useRef<{owner:typeof edits;entries:typeof entries} | undefined>(undefined);
  useLayoutEffect(()=>{
    if (!edits || !onEdit) return;
    const before=queued.current;
    const items=Array.from(entries.values());
    if (items.some(e=>e.status==='saving')) {
      queued.current=undefined;
      onEdit('changed');
    } else if (items.some(e=>e.status==='pending')) {
      if (before?.owner!==edits) queued.current={owner:edits,entries};
      onEdit('queued');
    } else if (before?.owner===edits) {
      queued.current=undefined;
      // An immediate undo may remove a queued edit before any request left the
      // worksheet. Never carry a receipt across a new row version or remount.
      const same=!items.some(e=>e.status || e.needsRefresh) && entries.size===before.entries.size &&
        [...before.entries].every(([key,e])=>e.saved && entries.get(key)?.saved===e.saved);
      onEdit(same?'restored':'changed');
    }
  },[entries,edits,onEdit]);
  const onBusy=reportSave?.onBusy;
  useLayoutEffect(()=>{
    onBusy?.(writing || !!(reportSave?.expectedWord && !word && !error));
    return ()=>onBusy?.(false);
  },[onBusy,writing,reportSave?.expectedWord?.basis,word,error]);
  const [detail,setDetail]=useState<{key:string;showReason?:boolean;sources?:boolean} | undefined>(()=>
    origin?.panel && !restoredImport.current ? {
      key:rowKey({group_id:origin.group,row_id:origin.row,step_token:origin.token}),sources:origin.panel==='sources',
    } : undefined);
  useLayoutEffect(()=>{
    if (detail?.showReason && current?.saved?.excluded_from_execution) setDetail({...detail,showReason:false});
  },[detail,current?.saved?.excluded_from_execution]);
  const [wide,setWide]=useState(()=>restoredImport.current?.wide ?? false);
  const positions=useRef(new Map<string,{row:Step;top:number;left:number}>());
  const focusNext=useRef(false);
  const table=useRef<HTMLDivElement>(null);
  const lastWorksheetInput=useRef<HTMLTextAreaElement | null>(null);
  const importPosition=useRef<ImportPosition | undefined>(undefined);
  const state=error?'unavailable':word?.status ?? 'loading';
  const onReadError=reportSave?.onReadError;
  const unreadable=moved || !!error || state==='unavailable' || state==='changed' || state==='unbound';
  useLayoutEffect(()=>{
    onReadError?.(unreadable);
    return ()=>onReadError?.(false);
  },[unreadable,onReadError]);
  const callbacks=useRef({onPendingChange,onStepChange});
  callbacks.current={onPendingChange,onStepChange};
  useLayoutEffect(()=>{callbacks.current.onPendingChange?.(pending || !!operation);},[pending,operation]);
  useLayoutEffect(()=>()=>callbacks.current.onPendingChange?.(false),[]);
  useLayoutEffect(()=>{
    if (!visible || !plan || !selected || !group) return;
    rememberStep(plan,origin,selected);
    callbacks.current.onStepChange?.(selected,group);
  },[plan,selected,origin,group,visible]);
  const selectStep=useCallback((next:WorksheetGroup,row:Step)=>{
    setDetail(undefined);
    if (plan) choose({projectId,matrix:plan.matrix_id,group:next.id,row:row.row_id,token:row.token});
  },[plan,projectId]);
  const select=useCallback(({step}:{step:Step})=>{
    if (group && location?.row!==step) selectStep(group,step);
  },[group,location,selectStep]);
  useLayoutEffect(()=>{
    if (!group || !visible || reportSave?.uncertain || document.querySelector('[aria-modal="true"],dialog[open]')) return;
    if (restoredImport.current || reportSave?.onResume) return;
    const previous=positions.current.get(group.id);
    if (previous && table.current && !focusNext.current) {
      worksheetScrollRegion(table.current).scrollTop=previous.top;
      table.current.scrollLeft=previous.left;
      return;
    }
    const cell=table.current?.querySelector<HTMLElement>('tr.is-target td[data-result]');
    if (!chosen && origin?.panel && !restoredImport.current) return;
    if (!chosen || focusNext.current) {
      (cell?.querySelector<HTMLTextAreaElement>('textarea:enabled') ?? cell)?.focus({preventScroll:true});
      focusNext.current=false;
    }
    cell?.scrollIntoView?.({block:'nearest',inline:'nearest'});
  },[group,restoredImport]);
  useLayoutEffect(()=>{
    const grid=table.current;
    const saved=restoredImport.current;
    if (importing || !saved || !grid || !edits) return;
    restoredImport.current=undefined;
    restoreImportPosition(grid,saved);
  },[edits,importing,restoredImport]);
  useLayoutEffect(()=>{
    // A late read can enable the requested field but must never reclaim focus.
    const cell=table.current?.querySelector<HTMLElement>('tr.is-target td[data-result]');
    if (visible && !reportSave?.uncertain && word && cell && document.activeElement===cell &&
        !document.querySelector('[aria-modal="true"],dialog[open]')) {
      cell.querySelector<HTMLTextAreaElement>('textarea:enabled')?.focus({preventScroll:true});
      cell.scrollIntoView?.({block:'nearest',inline:'nearest'});
    }
  },[word,disabled]);
  useWorksheetResume({grid:table,plan,group,activeKey,selectStep,requested:reportSave?.resumeCell,
    onResume:reportSave?.onResume,loaded:!!(edits && word),
    canResume:!!(visible && edits && !disabled && !writeLocked && !unreadable &&
      !reportSave?.uncertain && !adoption.applied && !photoEditor?.photos.dirty)});
  function navigate(next:WorksheetGroup,index?:number) {
    if (!group || !location || !table.current || (next!==group && photoEditor?.photos.dirty)) return;
    positions.current.set(group.id,{row:location.row,top:worksheetScrollRegion(table.current).scrollTop,left:table.current.scrollLeft});
    const step=index===undefined ? positions.current.get(next.id)?.row ?? next.rows[0] : next.rows[index];
    if (!step) return;
    selectStep(next,step);
    if (index===undefined) return;
    if (next!==group) {focusNext.current=true;return;}
    const row=table.current.querySelectorAll('tbody tr[data-step-row]')[index];
    // The Result cell reserves space for both the sticky header and the report footer.
    const cell=row?.querySelector<HTMLElement>('td[data-result]');
    (cell?.querySelector<HTMLTextAreaElement>('textarea:enabled') ?? cell)?.focus({preventScroll:true});
    cell?.scrollIntoView?.({block:'nearest',inline:'nearest'});
  }
  function startImport(mode:'step'|'all',step=selected) {
    const grid=table.current;
    const input=lastWorksheetInput.current;
    if (grid && step) {
      // The import button takes focus before click. Use the last editor if it is still in the selected row.
      const field=step===selected && input && grid.contains(input) && input.closest('tr.is-target') &&
        input.dataset.field==='comment' ? 'comment' : 'result';
      importPosition.current={step:step,wide,field,top:worksheetScrollRegion(grid).scrollTop,left:grid.scrollLeft};
    }
    if (tool && step) tool.launch(step,mode==='step');
    else openImport(mode);
  }
  function closeImport(reload:boolean) {
    restoredImport.current=importPosition.current;
    importPosition.current=undefined;
    openImport(undefined);
    if (reload) retry();
  }
  const importAvailable=group?.rows.some(row=>row.metrics?.length) ||
    edits?.data.measurements?.some(item=>item.group_id===group?.id);
  const readOnly=word && (moved || adoption.applied || !word.basis || !edits?.data.editable || disabled);
  const stepBlocker=moved || peerIssue || reportSave?.uncertain ? 'Recheck the current Matrix and report before editing.' :
    readOnly || readingPeer ? edits?.data.reason || 'This worksheet is read only. Open the current report to edit.' :
    reportSave?.generating || writeLocked || operation ? 'Finish the current operation before editing this step.' : undefined;
  const groupTitle=group && (/^group\s/i.test(group.label)?group.label:'Group '+group.label);
  const inspect=useCallback((index:number,showReason=false)=>{
    if (!group || !comparison) return;
    const key=rowKey(identify(group.id,comparison.rows[index]));
    if (group.rows[index]!==location?.row) selectStep(group,group.rows[index]);
    setDetail(old=>!showReason && old?.key===key ? undefined : {key,showReason});
  },[group,comparison,location,selectStep]);
  const open=detail && detail.key===activeKey ? detail : undefined;
  const targetRow=targets?.find(t=>t.key===activeKey);
  const closeInline=useCallback(()=>{
    setDetail(undefined);
    const row=table.current?.querySelector('tr.is-target');
    const last=lastWorksheetInput.current;
    const editor=last && row?.contains(last) && !last.disabled ? last :
      row?.querySelector<HTMLElement>('textarea:enabled,button.c6-step-open');
    editor?.focus({preventScroll:true});
    editor?.scrollIntoView?.({block:'nearest',inline:'nearest'});
  },[]);
  const needsWord=state==='none' || state==='preparing';
  const publication=worksheetAction(approval,word?.status,!!(readOnly || pending || adoption.stale || reportSave?.blocked));
  const saveBlocked=publication.action!=='write';
  const saveButton=<ActionButton icon="save" aria-label="Save report" type="button"
    disabled={saveBlocked} variant={saveBlocked?'secondary':'primary'} busy={edits?.applying}
    title={reportSave?.blocked || approval?.message || 'Write results to Word'}
    onClick={()=>{if (!saveBlocked) void adoption.save();}}>Save report</ActionButton>;
  const feedback=reportSave?.blocked || (adoption.refresh?'Checking results…':publication.feedback);
  usePreviewReader('worksheet',()=>({
    outputFromRows:internal && (word?.generated_layout ||
      Array.from(entries.values()).some(entry=>entry.saved?.execution_details?.length)),
    pending:edits?Array.from(entries.values()).filter(entry=>entry.status)
      .map(entry=>({...rowValues(entry.value),version:entry.saved?.version ?? 0})):undefined,
    peer:internal && selected && edits && !importing && !detail && !reportSave?.uncertain && !readOnly ?
      {edits,step:selected,cell:focusedCell(table.current,selected),canInstall:reportSave?.canInstallPeer} : undefined,
    token:approval?.token,
    versions:adoption.versions,
    persistCells:internal && edits && !readOnly && !writeLocked ? ()=>edits.flushForReport() : undefined,
    flush,
    busy:writing,
    blocked:saveBlocked ? (unsaved ? internal?'Unsent results cannot be saved.':'Unsent results cannot be written to Word.' : feedback || 'Check the worksheet first.') : undefined,
    pause:edits ? ()=>edits.pauseForPreview() : undefined,
  }),[entries,approval,word,saveBlocked,feedback,internal,edits,readOnly,writeLocked,flush,writing]);
  // A local decision can still be excluded by the server's Word comparison.
  // Announce the same validity that the active row and report totals show.
  const checkingDecision=confirmed && !unsaved && current.saved?.decision?.outcome!=='pending' &&
    (adoption.refresh || adoption.stale || (targetRow && !targetRow.signed));
  const readback=activeKey && progress ? progress.readbacks.get(activeKey) : undefined;
  const savedRow=activeKey ? projection.get(activeKey) : undefined;
  const written=!!(targetRow?.bodyWritten || readback?.written || targetRow?.signed && savedRow?.saved?.word_state==='written');
  const basisReview=readback?.body_basis_review || savedRow?.saved?.body_basis_review || active?.differences.includes(2);
  const workingDraft=!disabled && !reportSave?.uncertain && !unreadable && !written &&
    (needsWord || (savedRow?.saved && savedRow.saved.word_state!=='conflict' && !adoption.stale &&
      (savedRow.value.result!==savedRow.value.base_result || savedRow.value.comment!==savedRow.value.base_comment)));
  const visibleStatus=label==='Draft saved' && !workingDraft ? '' : label;
  const overview=word && progress && <div className="c6-summary">
    {written && !reportSave?.uncertain && <span className="c6-written">{internal?'Saved in report':'Written to Word'}</span>}
    {!readOnly && edits?.data.adoption && !reportSave?.onBusy && <span>{feedback}</span>}
    {checkingDecision ? <span className="c6-assist" role="status">{adoption.refresh?'Checking results…':'Review again'}</span> :
      visibleStatus && <span className={confirmed && !unsaved ? "c6-assist" : "c6-status"} role="status" data-error={!!problem}>
        {label==='Draft saved'?<><span>Draft saved</span> · Worksheet only</>:label==='Result confirmed'
          ?<CurrentResultLabel identity={activeKey}>{label}</CurrentResultLabel>:label}</span>}
  </div>;
  return <section className="c6-page" data-direct="true" aria-label="Chapter 6 · Test Results">
    <div className="c6-sheet" data-worksheet="" data-word-state={state}>
      {word && <div className="c6-title">
        {readOnly && <span className="c6-readonly"><UiIcon name="lock"/>Read only</span>}
        {!internal && needsWord && !reportSave && <span>{state==='none'?'No project Word report':'No published Word report'}</span>}
        {!internal && !readOnly && !reportSave && edits?.data.adoption && !needsWord && saveButton}
        {approval?.ready && !approval.can_save && state==='current' ?
          <ActionButton icon="refresh" size="compact" disabled={pending} onClick={retry}>{internal?'Recheck report':'Recheck Word'}</ActionButton> : null}
      </div>}
      {!internal && reportSave?.slot && word && createPortal(saveButton,reportSave.slot)}
      {!internal && !reportSave?.onBusy && approval && approval.ready>0 && approval.can_save && (approval.outdated>0 || approval.conflicts>0) &&
        <div className="c6-warning" role="status">Only confirmed results will be written to Word.
          {' '}{approval.outdated+approval.conflicts} steps need review. Existing Word text will be kept.</div>}
      {state==='changed' && edits?.data.adoption && <div className="c6-warning" role="alert">
        {internal?'The report changed. Check the current version before saving.':'Word changed outside ConnLab. Check the current Word file before saving.'}
      </div>}
      {moved && <div className="c6-warning" role="alert">{pending ?
        'Matrix updated. Check outstanding changes before reopening the project.' :
        'Saved in the updated Matrix. Reopen the project from Workbench.'}</div>}
      {!moved && !readingPeer && (adoption.issue || peerIssue) && <div className="c6-warning" role="alert">{adoption.issue ||
        'The draft from another window could not be verified. Recheck the project before saving.'}
        {adoption.retryManual && <ActionButton size="compact" icon="refresh" disabled={pending || !!disabled || !!reportSave?.blocked}
          onClick={adoption.retryManual}>Retry {internal?'report':'Word'} replacement</ActionButton>}
        {adoption.applied && reportSave?.reloadReport && <ActionButton icon="refresh" size="compact"
          disabled={pending} onClick={reportSave.reloadReport}>Reload report</ActionButton>}
        {!adoption.applied && <ActionButton icon="refresh" size="compact" disabled={pending} onClick={retry}>Recheck project</ActionButton>}
      </div>}
      {error && <div role="alert" className="c6-warning">{error}
        <ActionButton size="compact" icon="refresh" onClick={retry}>Retry</ActionButton></div>}
      {!plan && !error && <div role="status">Loading test results…</div>}
      {plan && progress && group && comparison && active && activeKey && <TestedProvider key={JSON.stringify([projectId,plan.matrix_id])}
        matrixRevision={plan.revision} onNewerPlan={setPeerPlan}
        onExecuting={setExecuting} project={projectId} matrix={plan.matrix_id} group={group} groups={plan.groups} exclusions={exclusions+edits?.progressEpoch} evidence={evidence && evidence+edits?.progressEpoch}
        confirmation={edits && word ? {edits,word,projection,comparison,targets,groups:progress.groups,signer:leader.signer,
          flush:flushForExecution,onEdit,
          locked:!!(operation || readingPeer || readOnly || writeLocked || adoption.stale || peerIssue || reportSave?.generating)} : undefined}>
        {selected?.retest && <RetestTarget id={selected.retest} identity={activeKey}/>}
        {state==='loading' && <div role="status" className="c6-note">Matrix plan · Checking {internal?'report':'Word'} and drafts…</div>}
        {word?.notice && (!internal || unreadable) && <div className={state==='changed'||state==='unavailable'||state==='unbound'?'c6-warning':'c6-note'}>{word.notice}</div>}
        {edits?.snapshotFailed && <div className="c6-warning" role="alert">
          Saved in the project. The project library snapshot failed.
          <ActionButton size="compact" icon="refresh" busy={edits.snapshotBusy}
            disabled={unsaved || importing || edits.applying} onClick={()=>void edits.retrySnapshot()}>Retry snapshot</ActionButton>
        </div>}
        {current?.needsRefresh && (!internal || !current.status) && <div className="c6-warning" role="alert">
          The project changed. Recheck {internal?'the report':'Word'} and the current Matrix before editing.
          <ActionButton size="compact" icon="refresh" disabled={pending} onClick={retry}>Recheck project</ActionButton>
        </div>}
        {edits?.data.reason && <div className="c6-warning">{edits.data.reason}</div>}
        {problem && edits?.canRecheckInput && <div role="alert" className="c6-warning">
          Review the project again. Unsent text will stay in this tab for you to check.
          <ActionButton size="compact" icon="refresh" onClick={()=>{ if (edits.canRecheckInput) retry(); }}>
            Recheck and keep input
          </ActionButton>
        </div>}
        {edits && Array.from(entries).map(([key,entry])=>entry.detachedDetail &&
          <RetainedDetails key={key} edits={edits} entry={entry}/>)}
        {problem && !problem.detachedDetail && problem!==current && (!internal || problem.value.group_id!==group.id) && <div role="alert" className="c6-warning">
          <ActionButton icon="edit" size="compact" onClick={()=>{
            const local=problem.value;
            choose({projectId,matrix:plan.matrix_id,group:local.group_id,row:local.row_id,token:local.step_token});
          }}>Review unsaved step {problem.value.step_token}</ActionButton>
        </div>}
        {!importing && <ActionBar label="Result groups" className="c6-label">
          <GroupNavigation groups={plan.groups} group={group} progress={progress}
            locked={!!photoEditor?.photos.dirty || !!operation} go={navigate}/>
          <GroupRestrictions/>
          <WorksheetAttention grid={table} group={group.id} go={index=>navigate(group,index)}/>
          <TestedFeedback identityAction={<WorksheetLeader leader={leader} locked={pending}/>}/>
          {tool?.session && <>
            <span>{tool.session.stepOnly?
              (plan.groups.find(g=>g.id===tool.session?.step.group)?.label || 'Earlier group')+
              ' · Step '+tool.session.step.token:'All steps'} · Import in progress</span>
            <ActionButton size="compact" icon="tray-import" disabled={pending}
              onClick={()=>startImport('all')}>Resume import</ActionButton>
            <ActionButton size="compact" variant="quiet" icon="close" disabled={tool.writing}
              onClick={tool.cancel}>Cancel import</ActionButton>
          </>}
          <span className="c6-space"/>
          {!readOnly && !writeLocked && !executing && !operation && !reportSave?.generating &&
            edits?.canUndoCell(group.id) && <ActionButton icon="undo" size="compact" variant="quiet"
              title="Undo last Results or Comment edit in this group" onClick={()=>edits.undoCell(group.id)}>Undo</ActionButton>}
          <GroupTools key={group.id} direct={internal}>
            <div className="cl-bar c6-group-actions">
              <ActionButton size="compact" icon="list" variant="quiet" aria-pressed={wide}
                onClick={()=>setWide(value=>!value)}>{wide?'Compact table':'Full table'}</ActionButton>
              <TestedCount key={group.id} locate={index=>navigate(group,index)}/>
              {plan.groups.length>1 && <NextUntested activeKey={activeKey} locked={!!photoEditor?.photos.dirty} go={navigate}/>}
              {word && !readOnly && importAvailable && !tool?.session &&
                <ActionButton icon="tray-import" size="compact" disabled={pending} onClick={()=>startImport('all')}>Import data</ActionButton>}
            </div>
          </GroupTools>
        </ActionBar>}
        {comparison.uncertain && <div className="c6-warning" role="alert">{internal?'Report':'Word'} rows differ or cannot be matched uniquely. Unmatched steps show the plan only.</div>}
        {tool && edits && <WorksheetImportSlot close={closeImport}
          snapshot={failed=>edits.importSnapshot(failed)} disabled={!!disabled || edits.snapshotBusy}/>}
        {importMode && selected && edits && <MeasurementImport project={projectId} matrix={plan.matrix_id}
          step={selected} stepOnly={importMode==='step'} close={closeImport}
          snapshot={failed=>edits.importSnapshot(failed)} disabled={!!disabled || edits.snapshotBusy}/>}
        <div hidden={importing} className="c6-editor">
        <div className="c6-scroll c6-grid" ref={table} key={group.id} data-full={wide} data-description="true"
          role="region" aria-label="Group test results" tabIndex={0}
          onChangeCapture={event=>{
            const input=event.target;
            if (!(input instanceof HTMLTextAreaElement) || !reportSave?.onCellEdit) return;
            // The cell reports the actual text after expanding or discarding its preview.
            if (input.dataset.template) return;
            const field=input.dataset.field;
            const index=input.closest<HTMLElement>('tr[data-step-index]')?.dataset.stepIndex;
            const row=index===undefined?undefined:group.rows[Number(index)];
            if (row && (field==='result' || field==='comment')) {
              const step={projectId,matrix:plan.matrix_id,group:group.id,row:row.row_id,token:row.token};
              reportSave.recordInput?.({step,field},input.value);
              reportSave.onCellEdit(step,field);
            }
          }}
          onBlurCapture={event=>{
            const input=event.target;
            if (!reportSave?.onCellLeave || !(input instanceof HTMLTextAreaElement)) return;
            const field=input.dataset.field;
            const row=group.rows[Number(input.closest<HTMLElement>('tr[data-step-index]')?.dataset.stepIndex)];
            if (row && (field==='result' || field==='comment')) reportSave.onCellLeave({
              step:{projectId,matrix:plan.matrix_id,group:group.id,row:row.row_id,token:row.token},field,
              selection:{start:input.selectionStart,end:input.selectionEnd,direction:input.selectionDirection,text:input.value}
            });
          }}
          onFocusCapture={event=>{
            const input=event.target;
            if (!(input instanceof HTMLTextAreaElement) || !input.dataset.field) return;
            lastWorksheetInput.current=input;
            const field=input.dataset.field;
            const row=group.rows[Number(input.closest<HTMLElement>('tr[data-step-index]')?.dataset.stepIndex)];
            if (row && (field==='result' || field==='comment')) reportSave?.onCellFocus?.({
              step:{projectId,matrix:plan.matrix_id,group:group.id,row:row.row_id,token:row.token},field,
            });
          }}>
          <table aria-label={'Test results for '+group.label}>
            <thead><tr>{headers.map((label,i)=><th key={i} scope="col">{label}</th>)}
              <th scope="col"><TestedHeader title={groupTitle!}/></th>
            </tr></thead>
            <tbody>{comparison.rows.map((match,index)=>{
              const key=rowKey(identify(group.id,match));
              const record=projection.get(key);
              const entry=record?.detachedDetail?undefined:record;
              const saved=entry?.saved;
              const restoring=saved?.current_execution && saved.excluded_from_execution;
              const applicability=!!(match.step.current_applicability &&
                (restoring || !progress.reserved.has(key)) && !retestReviews.has(key) &&
                !saved?.measurement_id && !saved?.temperature_basis &&
                !saved?.decision && !saved?.retest_review);
              const common={match,group:group.id,word,edits,entry,measurements:progress.measurementFor(key),
                blocked:progress.reserved.has(key),disabled:disabled,
                writeLocked:moved || writeLocked || adoption.applied || !!operation || !!record?.detachedDetail,
                readback:progress.readbacks.get(key)};
              const state=context(common);
              const blockedStep=stepBlocker || stepActionBlocker(state,record);
              const detailBlock=edits?.data.detail_blocks?.find(item=>rowKey(item)===key)?.reason || protectedDetailReason(saved);
              const openStep:StepActions|undefined=edits ? {
                group:groupTitle!,number:index+1,total:group.rows.length,
                nextDetail:1+(entry?.detailWrite?.execution_details?.length ?? saved?.execution_details?.length ?? 0),
                planBlocked:blockedStep || edits.planBlocked,
                detailsBlocked:stepBlocker || edits.detailsBlocked || detailBlock || blockedStep ||
                  (common.measurements?'Review the linked measurement in Details before adding execution details.':undefined),
                launch:(action,anchor,options)=>{
                  select(match);
                  launch({action,anchor,step:match.step,value:state.value,...options});
                  if (unsaved && !edits.composingInput) edits.flushForReport();
                },
              }:undefined;
              const panel=operation && edits && rowKey(operation.value)===key &&
                <tr className="c6-detail-row rs-panel-row"><td colSpan={7}>
                  <WorksheetStepEditor {...{operation,plan,edits}} flush={flushForExecution} close={()=>launch(undefined)}
                    blocked={reportSave?.planBlocked} report={reportSave?.planReport} applied={(step,next,report)=>{
                      followStepLink(origin,step);
                      if (report && reportSave?.applyPlan) reportSave.applyPlan(next,report,step);
                      else onMove(step,next.revision,next.warning,true);
                    }}/>
                </td></tr>;
              if (edits && entry && (entry.detailWrite && !panel || saved?.execution_details?.length)) {
                return <Fragment key={key}><ExecutionDetailRows headers={headers} index={index}
                  edits={edits} entry={entry} value={state.value} step={match.step} revision={plan.revision}
                  locked={!!(state.locked || !state.allowed || stepBlocker || entry.uncertainWrite || edits.detailsBlocked || detailBlock)}
                  openData={onDataTools && selected && match===active && !readOnly && !pending ? ()=>onDataTools(selected) : undefined}
                  open={openStep} full selected={match===active} select={()=>select(match)}
                  initialPanel={open && key===activeKey?(open.sources?'sources':'details'):undefined}
                  sources={sources && selected && match===active ? ()=>sources(selected):undefined}/>{panel}</Fragment>;
              }
              const openMeasurement=!readOnly && !pending && importAvailable && !tool?.session ? ()=>{
                select(match);
                startImport('step',match===active?selected:{projectId,matrix:plan.matrix_id,group:group.id,row:match.step.row_id,token:match.step.token});
              } : undefined;
              const detail=open && key===activeKey && selected && edits ?
                <WorksheetStepDetails key={key} step={match.step} link={selected} entry={entry} base={state.base}
                  planActions={openStep && <PlanActions open={openStep}/>}
                  value={state.value} edits={edits} signed={!!targetRow?.signed} stale={state.stale}
                  editable={state.allowed && !state.locked} measurement={common.measurements} applicability={applicability}
                  showReason={open.showReason} showSources={open.sources}
                  close={closeInline}
                  sources={sources} openEvidence={openEvidence} openData={onDataTools}
                  openMeasurement={openMeasurement}
                  onReviewBasis={basisReview && !pending?reportSave?.onReviewBasis:undefined}
                  manualReview={internal && <ManualWorksheetReview adoption={adoption} entry={entry}
                    disabled={!!(readOnly || pending || importing || adoption.stale || reportSave?.blocked)}/>}/> : undefined;
              return <Fragment key={key}><WorksheetDirectRow {...common} headers={headers} index={index} openStep={openStep}
                selected={match===active} signed={targets?.[index]?.signed} suggest={!!targets?.[index]?.proposal}
                select={select} detail={detail} applicability={applicability} openMeasurement={openMeasurement}
                toggle={(i,showReason)=>detail && !showReason?closeInline():inspect(i,showReason)}/>{panel}</Fragment>;
            })}</tbody>
          </table>
        </div>
        {!internal && <>
        {basisReview && reportSave?.onReviewBasis && !importing &&
          <div className="c6-basis-link">
            <span>Check Chapter 5 against the Matrix · {groupTitle} · Step {active.step.token}</span>
            <ActionButton icon="arrow-right" variant="quiet" size="compact" disabled={pending || !!disabled}
              onClick={reportSave.onReviewBasis}>Go to Chapter 5</ActionButton>
          </div>}
        <ManualWorksheetReview adoption={adoption} entry={projection.get(activeKey)}
          disabled={!!(readOnly || pending || importing || adoption.stale || reportSave?.blocked)}/>
        {reportSave?.progressSlot ? createPortal(overview,reportSave.progressSlot) : overview}
        </>}
        {photoEditor && <GroupAttachments key={'attachments:'+group.id} direct={internal} group={group} caption={groupTitle}
          editor={photoEditor} showPhotos={!!word}
          locked={!!(pending || readOnly || adoption.stale || !['current','preparing'].includes(state))}/>}
        {comparison.uncertain && <OriginalTables key={'source:'+group.id} groups={comparison.sources}/>}
        {comparison.extra.length>0 && <details className="c6-original c6-warning">
          <summary>{internal?'Report':'Word'} tables outside this Matrix · {comparison.extra.length}</summary>
          <OriginalTables groups={comparison.extra}/>
        </details>}
        </div>
      </TestedProvider>}
    </div>
  </section>;
}

function GroupAttachments({editor,group,caption,showPhotos,direct,locked}:{
  editor:ResultPhotoEditor;group:WorksheetGroup;caption?:string;showPhotos:boolean;direct:boolean;locked:boolean;
}) {
  const {chapter,photos}=editor;
  const sources=chapter.result_photos?.filter(item=>item.group_id===group.id);
  const source=sources?.length===1?sources[0]:undefined;
  const pending=photos.drafts?.group(group.id);
  const count=source?.photo_plan?.groups.reduce((n,item)=>n+item.photos.length,0) ?? 0;
  // Fold only the original gallery. New files, unsaved changes and matching
  // problems always stay in sight. Never unmount an active photo editor.
  const [expanded,expand]=useState(false);
  const folded=direct && count>0 && !pending && !photos.dirty && !chapter.result_photos_warning &&
    !source?.issue && !expanded;
  const notes=<ReportNotes chapter={chapter} group={group.id} caption={caption}
    drafts={photos.drafts} disabled={editor.disabled}/>;
  const gallery=showPhotos && (folded?
    <ActionButton icon="chevron-down" variant="quiet" size="compact" onClick={()=>expand(true)}>
      Result photos ({count})
    </ActionButton>:<ResultPhotos editor={editor} group={group} locked={locked}/>);
  return direct?<div className="c6-attachments">{notes}{gallery}</div>:<>{notes}{gallery}</>;
}

function GroupTools({direct,children}:{direct:boolean;children:ReactNode}) {
  const [open,setOpen]=useState(false);
  if(!direct) return children;
  return <details className="c6-group-tools" onToggle={event=>setOpen(event.currentTarget.open)} onClick={event=>{
    if((event.target as HTMLElement).closest('button')) event.currentTarget.open=false;
  }}>
    <summary>Group tools</summary>
    {open && children}
  </details>;
}

function OriginalTables({groups}: {groups: WordGroup[]}) {
  const internal=useInternalReport();
  return <>{groups.map((source,index) =>
    <details key={index} className="c6-original"><summary>Original {internal?'report':'Word'} table · {source.label} · {index+1}</summary>
      <div className="c6-scroll"><table><TableHeader headers={source.headers}/>
        <tbody>{source.rows.map((row,j) => <tr key={j}>{row.map((value,k) => <td key={k}>{value}</td>)}</tr>)}</tbody>
      </table></div>
    </details>)}</>;
}

function TableHeader({headers}: {headers: string[]}) {
  return <thead><tr>{headers.map((label,i) => <th key={i} scope="col">{label}</th>)}</tr></thead>;
}
