import {useCallback,useContext,useLayoutEffect,useRef,useState} from 'react';
import {bindIndependentText,changedWorksheet} from './chapterPeers';
import {getLiveStatus,type ReportAuthoringState} from '../../api/reportAuthoring';
import {getReportChapters,type ReportChapter} from '../../api/reportChapters';
import type {DraftReceipt,PreviewRequest,ReportPlan} from '../../api/reportPreview';
import {saveReport,type SaveRequest} from '../../api/reportSave';
import {ApiRequestError} from '../../api/client';
import {PreviewContext,previewRequest,type ScopeReader} from './previewInputs';
import {finishEquipmentDraftImport,readEquipmentDraftForTemplate} from './ReportEquipmentEditor';
import {draftIdentity,type ReportDrafts} from './reportDrafts';
import type {ReceiptNavigate} from './useReceiptNavigation';
import {relocateDrafts,retainedDrafts} from './reportReceipt';
import {continueTyping,resumeText,sameTypingScope,type ContinuedText} from './chapterTyping';

import {receiptModel,receiptSummary} from './receiptModel';
import {ReportReceiptFeedback,type Receipt} from './ReportReceiptFeedback';

type SaveOptions={
  independentText?:string; worksheetScope?:string;
  editorLocked?:boolean; viewActive?:boolean; expired?:boolean; chaptersReady?:boolean; reloadReport?:()=>void; navigationBusy?:boolean;
  state:ReportAuthoringState; scope:ScopeReader; chapters:ReportChapter[]; drafts:ReportDrafts;
  begin:(receiptOnly?:boolean)=>null|(()=>void); onChanged:(next:ReportAuthoringState,header:boolean,fresh?:ReportChapter[])=>void;
  onCreationConflict?:(current:ReportAuthoringState,trigger:HTMLButtonElement)=>Promise<boolean>;
  refreshHeader?:()=>Promise<boolean>;
  navigate:ReceiptNavigate;
};
type Origin={entries:ReportDrafts['entries']; equipmentRaw?:string};
type Readback={next:ReportAuthoringState; request:PreviewRequest; verified:ReportPlan;
  origin:Origin; previous:ReportChapter[]; typing?:ContinuedText};

function partialKey(data:Receipt['data']) {
  return JSON.stringify(data.excluded.map(row=>[row.chapter,row.target,row.title,row.description,row.input,row.before,row.content]));
}

function chapterIntent(request:PreviewRequest) {
  // Do not keep uploaded image bytes alive after closing the PDF. Source hashes
  // and changes of the actual photo set are rechecked by the server.
  return JSON.stringify(request.chapters,(key,value)=>key==='content' && typeof value==='string'?value.length:value);
}

function summary(plan:ReportPlan,internal=false) {
  if (internal) {
    if (plan.excluded.length) return plan.word_changed?'Partially saved.':'No changes saved.';
    return plan.word_changed?'Report saved.':'No changes to save.';
  }
  if (plan.excluded.length) return plan.word_changed?'Partially saved.':'No changes written.';
  if (plan.status==='unchanged') return 'No changes written.';
  if (!plan.word_changed) return plan.status==='verify_only'?'Verified against Word.':'Word unchanged.';
  return plan.action==='create'?'Report created.':'Report saved.';
}

// Remounting the chapter republishes its immutable inputs while selecting the
// initial block. Treat that as navigation only. The write guard still requires
// the original object and the storage check, including across window changes.
function sameDisplayedInputs(a:Origin['entries'],b:Origin['entries']) {
  if(a===b)return true;
  if(Object.keys(a).length!==Object.keys(b).length)return false;
  return Object.entries(a).every(([key,left])=>{
    const right=b[key];
    if(!right || left===right)return left===right;
    const fields=new Set([...Object.keys(left),...Object.keys(right)] as (keyof typeof left)[]);
    return [...fields].every(k=>k==='targetId' || k==='title' || left[k]===right[k]);
  });
}

export function useReportSave({independentText,worksheetScope,editorLocked=false,viewActive=true,expired=false,chaptersReady=true,reloadReport,navigationBusy=false,state,scope,chapters,drafts,begin,onChanged,navigate,onCreationConflict,refreshHeader}:SaveOptions) {
  const channels=useContext(PreviewContext);
  const [history,setHistory]=useState<Receipt[]>([]);
  const lastReceipt=history[0];
  const [binding,bind]=useState<(Origin & {identity:string})>();
  const [autoOpen,setAutoOpen]=useState<string>();
  const [readback,waitForRead]=useState<Readback>();
  const rereadRequired=!!readback;
  const [worksheetChange,setWorksheetChange]=useState<'queued'|'changed'>();
  const worksheetEdited=!!worksheetChange;
  const newWorksheetInput=useRef(false);
  const markWorksheetEdit=useCallback((phase:'queued'|'changed'|'restored')=>{
    newWorksheetInput.current=true;
    setWorksheetChange(previous=>previous==='changed'?previous:phase==='restored'?undefined:phase);
  },[]);
  const [superseded,setSuperseded]=useState<string>();
  const [error,setError]=useState('');
  const [detail,setDetail]=useState('');
  const [busy,setBusy]=useState(false);
  const [automatic,setAutomatic]=useState<'idle'|'typing'>();
  const resumeTyping=useRef<ReturnType<typeof resumeText>>(undefined);
  const activeTyping=useRef<ContinuedText>(undefined);
  useLayoutEffect(()=>{
    if (!busy && !editorLocked && resumeTyping.current) {
      resumeTyping.current();
      resumeTyping.current=undefined;
    }
  },[busy,editorLocked]);
  useLayoutEffect(()=>()=>activeTyping.current?.release(),[]);
  const plan=useRef<{id:string;guard?:string;chapters:string;edits:DraftReceipt[]}|undefined>(undefined);
  const recordAuthored=useCallback((receipt:DraftReceipt)=>{plan.current?.edits.push(receipt);},[]);
  const retriedEntries=useRef<ReportDrafts['entries']|undefined>(undefined);
  const priorEquipment=useRef<ReturnType<typeof readEquipmentDraftForTemplate>>(null);
  const retry=useRef<SaveRequest|undefined>(undefined);
  const running=useRef(false);
  const active=useRef(true);
  useLayoutEffect(()=>{active.current=true;return ()=>{active.current=false;};},[]);
  const project=state.project_id;
  const internal=!!state.live?.internal;

  function unchanged(origin:Origin,typing?:ContinuedText){
    return (!!typing || origin.entries===drafts.entries) && !newWorksheetInput.current &&
      origin.equipmentRaw===readEquipmentDraftForTemplate(project,state)?.raw && drafts.check();
  }

  // Never issue another save to repair a successful reply. Keep the previous editor
  // and its File handles until the matching version can take over the excluded inputs.
  async function install(task:Readback,again=false) {
    const {next,request,verified,origin,previous,typing}=task;
    let refreshed:ReportChapter[]|undefined;
    const changed=draftIdentity(next)!==draftIdentity(state);
    const conflict='Earlier save verified. New edits are still here. Copy them before reloading the updated report.';
    function hold(message:string){
      if(active.current){waitForRead(task);setError(message);setDetail('');}
    }
    if(!unchanged(origin,typing))return hold(conflict);
    if(changed){
      try {
        let remaining=retainedDrafts(origin.entries,request,verified);
        let moved=remaining;
        if (typing || again || Object.keys(remaining).length) {
          const output=next.outputs.at(-1)!;
          const fresh=await getReportChapters(project,output.output_id,next.revision);
          if (!active.current)return;
          if (fresh.output_id!==output.output_id || fresh.revision!==next.revision)throw new Error();
          if(again){
            const status=await getLiveStatus(project);
            if(!active.current)return;
            if(status.revision!==next.revision || status.status!==next.live?.status || status.busy ||
                (status.file_name!==undefined && status.file_name!==next.live.file_name)) {
              return hold('Report saved. The report changed during reload. Check the current version before continuing.');
            }
          }
          if (typing) {
            await typing.waitForInput();
            if (!active.current) return;
            const continued=continueTyping(typing,origin.entries,drafts.entries,previous,remaining);
            if (!continued) return hold(conflict);
            remaining=continued;
            refreshed=fresh.chapters;
          }
          moved=relocateDrafts(remaining,next,previous,fresh.chapters,verified);
        }
        if(!unchanged(origin,typing) || !drafts.advance(next,moved))return hold(conflict);
        if (typing) resumeTyping.current=resumeText(typing);
      } catch {
        return hold(internal?'Saved content changed. Keep your unsaved inputs and check the highlighted edits.':
          'Report saved. Check the earlier draft. Some edits could not be matched safely to the new report version.');
      }
      const index=request.chapters.findIndex(p=>p.kind==='equipment');
      finishEquipmentDraftImport(project,priorEquipment.current,next,index>=0 && !verified.excluded.some(i=>i.index===index) &&
        [...verified.applied,...verified.retained].some(i=>i.index===index));
    }
    waitForRead(undefined);
    priorEquipment.current=null;
    retriedEntries.current=undefined;
    setError('');
    setDetail('');
    setWorksheetChange(undefined);
    bind(typing && origin.entries!==drafts.entries ? undefined : {identity:draftIdentity(next),entries:(drafts.next ?? drafts).entries,
      equipmentRaw:readEquipmentDraftForTemplate(project,next)?.raw});
    if (changed)onChanged(next,verified.applied.some(item=>item.chapter===0 ||
      (item.index!==undefined && request.chapters[item.index]?.request.chapter_id===previous.find(c=>c.number===0)?.id &&
        request.chapters[item.index]?.kind==='chapter')),refreshed);
    return task;
  }
  async function retryRead(){
    if(!readback || running.current || !viewActive)return;
    const finish=begin(true);
    if(!finish)return;
    running.current=true;
    setBusy(true);
    try {await install(readback,true);}
    finally {finish();running.current=false;if(active.current)setBusy(false);}
  }

  async function save(trigger:HTMLButtonElement,receiptOnly=false,background?:ContinuedText|'idle') {
    if (!viewActive || readback || running.current || !channels || channels.worksheet?.().busy || (retry.current && !receiptOnly)) return;
    if (!receiptOnly && state.live?.creation_review && state.live.status==='preparing' &&
        !window.confirm('Project details or the template changed. Create with the content shown here? Cancel to compare and update first.')) return;
    const finish=begin(receiptOnly);
    if (!finish) return;
    const resume=channels.worksheet?.().pause?.();
    const typing=background && background!=='idle' ? background : undefined;
    activeTyping.current=typing;
    setAutomatic(typing?'typing':background?'idle':undefined);
    const captured=drafts.entries;
    const ids=receiptOnly ? priorEquipment.current : readEquipmentDraftForTemplate(project,state);
    running.current=true;
    setBusy(true);
    setAutoOpen(undefined);
    setSuperseded(undefined);
    if (!receiptOnly) setError('');
    try {
      const {signal}=new AbortController();
      const flush=!receiptOnly && channels.worksheet?.().flush;
      if (flush) await flush(signal);
      if (!active.current) return;
      const prior=plan.current;
      const request=receiptOnly && retry.current ? retry.current : await previewRequest(state,'save',channels,scope,signal);
      const freshText=!!(background && !prior && !receiptOnly && independentText && !worksheetEdited);
      if (active.current && freshText) {
        await bindIndependentText(state,request,independentText,worksheetScope,signal);
      }
      if (!active.current) return;
      if (!receiptOnly) {
        const sameIds=ids?.raw===readEquipmentDraftForTemplate(project,state)?.raw;
        if (!sameIds || captured!==drafts.entries) {
          // Reading photos can outlive the debounce. Nothing was sent yet.
          // Discard just this stale preparation and let the next input settle.
          // A queued worksheet edit may already have been flushed. It still
          // belongs to the next snapshot and cannot make this one a receipt.
          if (typing && sameIds && sameTypingScope(typing,captured,drafts.entries) && drafts.check()) return;
          throw new Error('Input changed. Review your edits and save again.');
        }
      }
      let body:SaveRequest;
      if (receiptOnly) {
        if (!retry.current) return;
        body=retry.current;
      } else {
        body={...request,request_id:crypto.randomUUID()};
        // A navigation, poll or lookup never supplies an edit receipt. Unchanged
        // inputs still require the exact reviewed plan.
        if (prior?.guard && (prior.edits.length || prior.chapters!==chapterIntent(request))) {
          body.replan={guard:prior.guard,plan_id:prior.id,edits:[...prior.edits]};
        } else if (prior) body.plan_id=prior.id;
        newWorksheetInput.current=false;
        retry.current=body;
        retriedEntries.current=captured;
        priorEquipment.current=ids;
      }
      const send=()=>saveReport(project,receiptOnly?{...body,receipt_only:true}:body).catch(cause=>{
        // A missing or truncated response only permits an original-request lookup.
        if (!internal || !active.current || receiptOnly || !(cause instanceof TypeError || cause instanceof SyntaxError)) throw cause;
        receiptOnly=true;
        return saveReport(project,{...body,receipt_only:true});
      });
      const reply=await send().catch(async cause=>{
        if (!active.current || !freshText || receiptOnly || !changedWorksheet(cause)) throw cause;
        // A row advanced in the gap after the read. The rejected request
        // cannot have written. Prepare at most one new guarded text save.
        retry.current=undefined;
        if (!await bindIndependentText(state,request,independentText,worksheetScope,signal) || !active.current) throw cause;
        if (!unchanged({entries:captured,equipmentRaw:ids?.raw})) {
          // Never submit an older paragraph over an ongoing edit or undo.
          if (typing && captured!==drafts.entries && sameTypingScope(typing,captured,drafts.entries) &&
              drafts.check() && !newWorksheetInput.current) return 'superseded' as const;
          throw cause;
        }
        body={...request,request_id:crypto.randomUUID()};
        retry.current=body;
        return send();
      });
      if (!active.current || reply==='superseded') return;
      const next=reply?.state;
      const verified=reply?.plan;
      if ((receiptOnly && !reply?.replayed) || reply?.request_id!==body.request_id || next?.project_id!==project || next.revision<state.revision ||
          next.context.matrix_id!==state.context.matrix_id || !next.outputs.at(-1) || !next.live || (internal && !next.live.internal) ||
          !verified?.plan_id || (body.plan_id && verified.plan_id!==body.plan_id) ||
          verified.replaces_plan_id!==body.replan?.plan_id ||
          (verified.project_id!==undefined && verified.project_id!==project) ||
          (verified.revision!==undefined && verified.revision!==body.expected_revision) ||
          (verified.output_id!==undefined && verified.output_id!==body.output_id) ||
          (verified.matrix_id!==undefined && (verified.matrix_id || null)!==body.matrix_id) ||
          (verified.document_sha256 && verified.document_sha256!==next.outputs.at(-1)?.artifact?.sha256) ||
          !['ready','partial','pending_only','verify_only','unchanged'].includes(verified.status)) {
        throw new Error('Could not verify the save receipt. Check the original request before saving again.');
      }
      // Save scope, submitted text and source labels are immutable once verified.
      // Ordinary editing needs only the receipt for the current save.
      const data=receiptModel(verified,request,chapters,state);
      const status=summary(verified,internal),stats=receiptSummary(data);
      const requestId=body.request_id;
      const receipt={plan:verified,data,status,stats,summary:[status,stats].filter(Boolean).join(' '),
        revision:next.revision,requestId};
      setHistory(previous=>internal?[receipt]:[receipt,...previous.slice(0,9)]);
      if (!internal && data.missing && (!lastReceipt || partialKey(data)!==partialKey(lastReceipt.data)))setAutoOpen(requestId);
      retry.current=undefined;
      plan.current=undefined;
      bind(undefined);
      setError('');
      const origin={entries:retriedEntries.current ?? captured,equipmentRaw:ids?.raw};
      return await install({next,request,verified,origin,previous:chapters,typing});
    } catch (cause) {
      const code=cause instanceof ApiRequestError ? (cause.detail as {code?:string}|null)?.code : undefined;
      const pending=code==='report_receipt_pending';
      if (active.current && receiptOnly && !pending && cause instanceof ApiRequestError && cause.status===409) {
        if (code==='report_receipt_missing') {
          retry.current=undefined;
          retriedEntries.current=undefined;
          setError(internal?'No save receipt was found. The internal report is unchanged. Review your edits and save again.':
            'No save receipt was found. Word is unchanged. Review your edits and save again.');
        } else {
          setSuperseded(retry.current?.request_id);
          setError('Could not verify this save. Your edits are still here. Copy them first. Reopen the report to check the saved content.');
        }
        setDetail(cause.message);
        return;
      }
      const rejected=!pending && !receiptOnly && cause instanceof ApiRequestError && cause.status===409;
      if (active.current && rejected && !plan.current && state.live?.status==='preparing' && !drafts.dirty &&
          await onCreationConflict?.(state,trigger).catch(()=>false)) {
        retry.current=undefined;
        return;
      }
      const refreshed=active.current && rejected && await refreshHeader?.().catch(()=>false);
      const message=cause instanceof Error ? cause.message : 'Review the report before continuing.';
      const unknown=!!retry.current && (pending || receiptOnly || !(cause instanceof ApiRequestError) || cause.status>=500);
      if (!unknown) {
        retry.current=undefined;
        retriedEntries.current=undefined;
        priorEquipment.current=null;
      }
      const action=refreshed ? 'Review the refreshed header and save again.' :
        !internal && /occupied|in use|locked|close .*word|word is using/i.test(message) ? 'Close the open file and save again.' :
        rejected && !internal ? 'Compare the current report and drafts before saving again.' : 'Review the highlighted edit and try again.';
      if (active.current) setError(receiptOnly && pending ?
        'The original request is still pending. Check the receipt again.' : receiptOnly && unknown ?
        'Connection lost again. The save has not been verified. Check the receipt before saving again.' : unknown ?
        (internal?'Check save status. Your inputs are retained. Check the receipt before saving again.':
          'Check save status. Word may have changed. Your inputs are retained. Check the receipt before saving again.') :
        (internal?'Save failed. Your edits are still here. ':'Save failed. No Word update was confirmed. Your edits are still here. ')+action);
      setDetail(message);
    } finally {
      resume?.();
      activeTyping.current=undefined;
      if(active.current)setAutomatic(undefined);
      finish();
      running.current=false;
      if (active.current) setBusy(false);
    }
  }
  const currentReceipt=!!lastReceipt && !error && !expired && !worksheetEdited && !!binding &&
    binding.identity===draftIdentity(state) && sameDisplayedInputs(binding.entries,drafts.entries) &&
    binding.equipmentRaw===readEquipmentDraftForTemplate(project,state)?.raw;
  const needsReview=!!(error || (currentReceipt && lastReceipt?.data.missing));
  const conflicts=(currentReceipt ? lastReceipt.plan.body_conflicts : undefined) ?? chapters.find(c=>c.number===2)?.body_conflicts;
  const conclusion=chapters.find(c=>c.number===2);
  const results=chapters.find(c=>c.number===6);
  const conflictLinks=conflicts?.map(item=>
    <button key={JSON.stringify([item.group_id,item.row_id,item.step_token])}
      type="button" className="report-editor-link" disabled={!results || busy}
      onClick={event=>{
        event.currentTarget.closest('details')?.removeAttribute('open');
        if (results) navigate(results.id,{projectId:project,matrix:state.context.matrix_id,
          group:item.group_id,row:item.row_id,token:item.step_token});
      }}>
      {/^group /i.test(item.group_label)?item.group_label:'Group '+item.group_label} · Step {item.step_token}
    </button>);
  const conflictNotice=!!conflictLinks?.length && <div role="status" className="report-conclusion-alert">
    <button type="button" className="report-editor-link" onClick={()=>conclusion && navigate(conclusion.id)}
      disabled={!conclusion || busy}>Chapter 2</button> claims success · Fail in {conflictLinks[0]}.
    {' '}Check the wording and evidence before release.
    {conflictLinks.length>1 && <details>
      <summary>{conflictLinks.length-1} more {conflictLinks.length===2?'step':'steps'}</summary>
      <div>{conflictLinks.slice(1)}</div>
    </details>}
  </div>;
  const pendingRequestId=retry.current?.request_id;
  const feedback=<>
    {!!error && <div className="report-save-feedback" role="alert">
      <span>{error}</span>
      {pendingRequestId && <small>{!internal && <>Revision {retry.current?.expected_revision} · </>}Request {pendingRequestId}</small>}
      {internal && !pendingRequestId && !rereadRequired && <button type="button" className="report-editor-link"
        disabled={busy || navigationBusy} onClick={e=>void save(e.currentTarget)}>Retry save</button>}
      {detail && <details><summary>Details</summary><span>{detail}</span></details>}
      {pendingRequestId && <button type="button" className="report-editor-link" disabled={busy || navigationBusy}
        onClick={event=>void save(event.currentTarget,true)}>Check receipt</button>}
      {pendingRequestId && pendingRequestId===superseded && reloadReport &&
        <button type="button" className="report-editor-link" disabled={busy || navigationBusy}
          onClick={reloadReport}>Reload and discard edits…</button>}
      {rereadRequired && <button type="button" className="report-editor-link" disabled={busy || navigationBusy}
        onClick={()=>void retryRead()}>Reload report</button>}
    </div>}
    {currentReceipt && internal && lastReceipt.plan.excluded.some(item=>item.kind!=='worksheet') &&
      <button type="button" className="report-editor-link" onClick={()=>setAutoOpen(lastReceipt.requestId)}>
        Some edits could not be applied. Review edits</button>}
  </>;
  const receiptFeedback=<ReportReceiptFeedback current={currentReceipt} state={state} chapters={chapters} navigate={navigate}
    history={history} active={viewActive} ready={chaptersReady} autoOpen={autoOpen} dismiss={()=>setAutoOpen(undefined)}/>;
  return {busy,automatic,save,feedback,receiptFeedback,error,conflictNotice,needsReview,currentReceipt,markWorksheetEdit,worksheetEdited,recordAuthored,
    checkReceipt:!!retry.current && !!error,lastReceipt,pendingRequestId,rereadRequired,retryRead,
    onPlan:(value:ReportPlan,request:PreviewRequest)=>{
      if (!retry.current && !readback) {
        plan.current={id:value.plan_id,guard:value.save_guard,chapters:chapterIntent(request),edits:[]};
        setError('');
      }
    }};
}
