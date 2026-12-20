import {useCallback,useContext,useLayoutEffect,useRef,useState} from 'react';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import {getReportChapters,type ReportChapter} from '../../api/reportChapters';
import type {DraftReceipt,PreviewItem,PreviewRequest,ReportPlan} from '../../api/reportPreview';
import {saveReport,type SaveRequest} from '../../api/reportSave';
import {ApiRequestError} from '../../api/client';
import {PreviewContext,previewRequest,type ScopeReader} from './previewInputs';
import {finishEquipmentDraftImport,readEquipmentDraftForTemplate} from './ReportEquipmentEditor';
import {draftIdentity,type ReportDrafts} from './reportDrafts';
import type {StepLink} from './stepLink';
import {itemChapter,itemLocation,relocateDrafts,retainedDrafts} from './reportReceipt';

type SaveOptions={
  state:ReportAuthoringState; scope:ScopeReader; chapters:ReportChapter[]; drafts:ReportDrafts;
  begin:(receiptOnly?:boolean)=>null|(()=>void); onChanged:(next:ReportAuthoringState,header:boolean)=>void;
  onCreationConflict?:(current:ReportAuthoringState,trigger:HTMLButtonElement)=>Promise<boolean>;
  refreshHeader?:()=>Promise<boolean>;
  navigate:(chapter:string,target?:StepLink)=>void;
};
type Outcome={request:PreviewRequest;plan:ReportPlan;chapters:ReportChapter[];warning?:string;equipmentRaw?:string;entries:ReportDrafts['entries']};

function chapterIntent(request:PreviewRequest) {
  // Do not keep uploaded image bytes alive after closing the PDF. Source hashes
  // and changes of the actual photo set are rechecked by the server.
  return JSON.stringify(request.chapters,(key,value)=>key==='content' && typeof value==='string'?value.length:value);
}

function summary(plan:ReportPlan) {
  if (plan.excluded.length) return plan.word_changed?'Partially saved.':'No changes written.';
  if (plan.status==='unchanged') return 'No changes written.';
  if (!plan.word_changed) return plan.status==='verify_only'?'Verified against Word.':'Word unchanged.';
  return plan.action==='create'?'Report created.':'Report saved.';
}

export function useReportSave({state,scope,chapters,drafts,begin,onChanged,navigate,onCreationConflict,refreshHeader}:SaveOptions) {
  const channels=useContext(PreviewContext);
  const [outcome,setOutcome]=useState<Outcome>();
  const [worksheetEdited,setWorksheetEdited]=useState(false);
  const newWorksheetInput=useRef(false);
  const markWorksheetEdit=useCallback(()=>{
    newWorksheetInput.current=true;
    setWorksheetEdited(true);
  },[]);
  const [error,setError]=useState('');
  const [detail,setDetail]=useState('');
  const [busy,setBusy]=useState(false);
  const plan=useRef<{id:string;guard?:string;chapters:string;edits:DraftReceipt[]}|undefined>(undefined);
  const recordAuthored=useCallback((receipt:DraftReceipt)=>{plan.current?.edits.push(receipt);},[]);
  const retriedEntries=useRef<ReportDrafts['entries']|undefined>(undefined);
  const priorEquipment=useRef<ReturnType<typeof readEquipmentDraftForTemplate>>(null);
  const retry=useRef<SaveRequest|undefined>(undefined);
  const running=useRef(false);
  const active=useRef(true);
  useLayoutEffect(()=>{active.current=true;return ()=>{active.current=false;};},[]);
  const project=state.project_id;

  async function save(trigger:HTMLButtonElement,receiptOnly=false) {
    if (running.current || !channels || channels.worksheet?.().busy || (retry.current && !receiptOnly)) return;
    if (!receiptOnly && state.live?.creation_review && state.live.status==='preparing' &&
        !window.confirm('Project details or the template changed. Create with the content shown here? Cancel to compare and update first.')) return;
    const finish=begin(receiptOnly);
    if (!finish) return;
    const resume=channels.worksheet?.().pause?.();
    const captured=drafts.entries;
    const ids=receiptOnly ? priorEquipment.current : readEquipmentDraftForTemplate(project,state);
    running.current=true;
    setBusy(true);
    setOutcome(undefined);
    if (!receiptOnly) setError('');
    try {
      const {signal}=new AbortController();
      const flush=!receiptOnly && channels.worksheet?.().flush;
      if (flush) await flush(signal);
      if (!active.current) return;
      const prior=plan.current;
      const request=receiptOnly && retry.current ? retry.current : await previewRequest(state,'save',channels,scope,signal);
      if (!active.current) return;
      if (!receiptOnly && (captured!==drafts.entries || ids?.raw!==readEquipmentDraftForTemplate(project,state)?.raw))
        throw new Error('Input changed. Review your edits and save again.');
      let body:SaveRequest;
      if (receiptOnly) {
        if (!retry.current) return;
        body=retry.current;
      } else {
        body={...request,request_id:crypto.randomUUID()};
        // A navigation, poll or lookup never supplies an edit receipt. Unchanged
        // inputs still require the exact reviewed plan. Never retry a 409 here.
        if (prior?.guard && (prior.edits.length || prior.chapters!==chapterIntent(request))) {
          body.replan={guard:prior.guard,plan_id:prior.id,edits:[...prior.edits]};
        } else if (prior) body.plan_id=prior.id;
        newWorksheetInput.current=false;
        retry.current=body;
        retriedEntries.current=captured;
        priorEquipment.current=ids;
      }
      const reply=await saveReport(project,receiptOnly?{...body,receipt_only:true}:body);
      if (!active.current) return;
      const next=reply?.state;
      const verified=reply?.plan;
      if ((receiptOnly && !reply?.replayed) || reply?.request_id!==body.request_id || next?.project_id!==project || next.revision<state.revision ||
          next.context.matrix_id!==state.context.matrix_id || !next.outputs.at(-1) || !next.live ||
          !verified?.plan_id || (body.plan_id && verified.plan_id!==body.plan_id) ||
          verified.replaces_plan_id!==body.replan?.plan_id ||
          (verified.project_id!==undefined && verified.project_id!==project) ||
          (verified.revision!==undefined && verified.revision!==body.expected_revision) ||
          (verified.output_id!==undefined && verified.output_id!==body.output_id) ||
          (verified.matrix_id!==undefined && (verified.matrix_id || null)!==body.matrix_id) ||
          (verified.document_sha256 && verified.document_sha256!==next.outputs.at(-1)?.artifact?.sha256) ||
          !['ready','partial','pending_only','verify_only','unchanged'].includes(verified.status)) {
        throw new Error('Could not verify the save receipt. Check Word and retry with the same inputs.');
      }
      retry.current=undefined;
      plan.current=undefined;
      setError('');
      if ((receiptOnly && (retriedEntries.current!==captured || newWorksheetInput.current)) ||
          ids?.raw!==readEquipmentDraftForTemplate(project,state)?.raw) {
        setError('Earlier save verified. New edits are still here. Copy them before reloading the updated report.');
        return;
      }
      retriedEntries.current=undefined;
      const changed=draftIdentity(next)!==draftIdentity(state);
      let warning='';
      if (captured!==drafts.entries || !drafts.check()) {
        warning='Edits changed while saving. Review the retained input before using it.';
      } else if (changed) {
        const remaining=retainedDrafts(captured,request,verified);
        try {
          if (Object.keys(remaining).length) {
            const output=next.outputs.at(-1)!;
            const fresh=await getReportChapters(project,output.output_id,next.revision);
            if (fresh.output_id!==output.output_id || fresh.revision!==next.revision) throw new Error();
            const moved=relocateDrafts(remaining,next,chapters,fresh.chapters,verified);
            if (!drafts.advance(next,moved)) throw new Error();
          } else if (!drafts.advance(next,{})) throw new Error();
        } catch {
          warning='Check the earlier draft. Some edits could not be matched safely to the new Word version.';
        }
        const index=request.chapters.findIndex(p=>p.kind==='equipment');
        finishEquipmentDraftImport(project,ids,next,index>=0 && !verified.excluded.some(i=>i.index===index) &&
          [...verified.applied,...verified.retained].some(i=>i.index===index));
      }
      if (!active.current) return;
      setWorksheetEdited(false);
      setOutcome({plan:verified,chapters,equipmentRaw:readEquipmentDraftForTemplate(project,next)?.raw,
        entries:(drafts.next ?? drafts).entries,request:{...request,worksheet:[],
        chapters:request.chapters.map(({kind,request})=>({kind,request}))},warning});
      if (changed) onChanged(next,verified.applied.some(item=>item.chapter===0 ||
        (item.index!==undefined && request.chapters[item.index]?.request.chapter_id===chapters.find(c=>c.number===0)?.id &&
          request.chapters[item.index]?.kind==='chapter')));
    } catch (cause) {
      const code=cause instanceof ApiRequestError ? (cause.detail as {code?:string}|null)?.code : undefined;
      const pending=code==='report_receipt_pending';
      if (active.current && receiptOnly && !pending && cause instanceof ApiRequestError && cause.status===409) {
        if (code==='report_receipt_missing') {
          retry.current=undefined;
          retriedEntries.current=undefined;
          setError('No save receipt was found. Word is unchanged. Review your edits and save again.');
        } else {
          setError('Could not verify this save. Your edits are still here. Copy them before reloading. Reopen the report to compare versions.');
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
      if (!unknown) retry.current=undefined;
      const action=refreshed ? 'Review the refreshed header and save again.' :
        /occupied|in use|locked|close .*word/i.test(message) ? 'Close the open file and save again.' :
        rejected ? 'Compare the current report and drafts before saving again.' : 'Review the highlighted edit and try again.';
      if (active.current) setError(unknown ?
        'Check save status. Word may have changed. Your inputs are retained. Check the receipt before saving again.' :
        'Save failed. No Word update was confirmed. Your edits are still here. '+action);
      setDetail(message);
    } finally {
      resume?.();
      finish();
      running.current=false;
      if (active.current) setBusy(false);
    }
  }
  const currentReceipt=!!outcome && !worksheetEdited && outcome.entries===drafts.entries &&
    outcome.equipmentRaw===readEquipmentDraftForTemplate(project,state)?.raw;
  const needsReview=!!(error || (currentReceipt && (outcome.warning || outcome.plan.excluded.length)));
  const conflicts=(currentReceipt ? outcome.plan.body_conflicts : undefined) ?? chapters.find(c=>c.number===2)?.body_conflicts;
  const conclusion=chapters.find(c=>c.number===2);
  const results=chapters.find(c=>c.number===6);
  const conflictNotice=!!conflicts?.length && <div role="status" className="report-conclusion-alert">
    <button type="button" className="report-editor-link" onClick={()=>conclusion && navigate(conclusion.id)}
      disabled={!conclusion || busy}>Chapter 2</button> claims success · Fail in {conflicts.map((item,i)=>
      <span key={JSON.stringify([item.group_id,item.row_id,item.step_token])}>{i>0?', ':''}
        <button type="button" className="report-editor-link" disabled={!results || busy}
          onClick={()=>results && navigate(results.id,{projectId:project,matrix:state.context.matrix_id,
            group:item.group_id,row:item.row_id,token:item.step_token})}>
          {/^group /i.test(item.group_label)?item.group_label:'Group '+item.group_label} · Step {item.step_token}
        </button></span>)}. Check the wording and evidence before release.
  </div>;
  function location(item:PreviewItem,i:number) {
    if (!outcome) return;
    const id=itemChapter(item,outcome.request);
    const number=item.kind==='worksheet' || item.step_token?6:item.kind==='equipment'?7:item.kind==='revision'?8:
      outcome.chapters.find(ch=>ch.id===id)?.number;
    const target=chapters.find(ch=>ch.number===number);
    const label=itemLocation(item,outcome.request,outcome.chapters,state);
    const step=item.step_token && item.group_id && item.row_id ?{projectId:project,matrix:state.context.matrix_id,
      group:item.group_id,row:item.row_id,token:item.step_token}:undefined;
    return <div key={i}>{target?<button type="button" className="report-editor-link"
      onClick={()=>navigate(target.id,step)}>{label}</button>:label} · {item.reason}</div>;
  }
  const feedback=error ? <div className="report-save-feedback" role="alert"><span>{error}</span>
    {detail && <details><summary>Details</summary><span>{detail}</span></details>}
    {retry.current && <button type="button" className="report-editor-link" disabled={busy}
      onClick={event=>void save(event.currentTarget,true)}>Check receipt</button>}
  </div> : currentReceipt && <div className="report-save-feedback" role="status">
    {summary(outcome.plan)}
    {outcome.warning && <span role="alert">{outcome.warning}</span>}
    {!!outcome.plan.excluded.length && !!outcome.plan.targets.length && <span> · {outcome.plan.targets.filter(i=>i.mode!=='verify').length} results written to Word</span>}
    {!!outcome.plan.excluded.length && <details open>
      <summary>{outcome.plan.excluded.length} not applied · Review</summary>
      {outcome.plan.excluded.map(location)}
    </details>}
    {!!outcome.plan.body_review?.length && <details>
      <summary>Engineering review · {outcome.plan.body_review.length}</summary>
      {outcome.plan.body_review.map(location)}
    </details>}
  </div>;
  return {busy,save,feedback,conflictNotice,needsReview,currentReceipt,markWorksheetEdit,worksheetEdited,recordAuthored,
    checkReceipt:!!retry.current && !!error,
    onPlan:(value:ReportPlan,request:PreviewRequest)=>{
      if (!retry.current) {
        plan.current={id:value.plan_id,guard:value.save_guard,chapters:chapterIntent(request),edits:[]};
        setError('');
      }
    }};
}
