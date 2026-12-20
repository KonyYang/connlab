import {useCallback,useContext,useLayoutEffect,useRef,useState} from 'react';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import {getReportChapters,type ReportChapter} from '../../api/reportChapters';
import type {PreviewItem,PreviewRequest,ReportPlan} from '../../api/reportPreview';
import {saveReport,type SaveRequest} from '../../api/reportSave';
import {ApiRequestError} from '../../api/client';
import {PreviewContext,previewRequest,type ScopeReader} from './previewInputs';
import {finishEquipmentDraftImport,readEquipmentDraftForTemplate} from './ReportEquipmentEditor';
import {draftIdentity,type ReportDrafts} from './reportDrafts';
import type {StepLink} from './stepLink';
import {itemLocation,relocateDrafts,retainedDrafts} from './reportReceipt';

type SaveOptions={
  state:ReportAuthoringState; scope:ScopeReader; chapters:ReportChapter[]; drafts:ReportDrafts;
  begin:(receiptOnly?:boolean)=>null|(()=>void); onChanged:(next:ReportAuthoringState,header:boolean)=>void;
  onCreationConflict?:(current:ReportAuthoringState,trigger:HTMLButtonElement)=>Promise<boolean>;
  refreshHeader?:()=>Promise<boolean>;
  navigate:(chapter:string,target?:StepLink)=>void;
};
type Outcome={request:PreviewRequest;plan:ReportPlan;chapters:ReportChapter[];warning?:string;entries:ReportDrafts['entries']};

function summary(plan:ReportPlan) {
  if (plan.excluded.length) return plan.word_changed?'Partially saved.':'No changes written.';
  if (plan.status==='unchanged') return 'No changes to save.';
  if (!plan.word_changed) return plan.status==='verify_only'?'Verified against Word.':'Word unchanged.';
  return plan.action==='create'?'Report created.':'Report saved.';
}

export function useReportSave({state,scope,chapters,drafts,begin,onChanged,navigate,onCreationConflict,refreshHeader}:SaveOptions) {
  const channels=useContext(PreviewContext);
  const [outcome,setOutcome]=useState<Outcome>();
  const [worksheetEdited,setWorksheetEdited]=useState(false);
  const markWorksheetEdit=useCallback(()=>setWorksheetEdited(true),[]);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const plan=useRef('');
  const retry=useRef<SaveRequest|undefined>(undefined);
  const running=useRef(false);
  const active=useRef(true);
  useLayoutEffect(()=>{active.current=true;return ()=>{active.current=false;};},[]);
  const project=state.project_id;

  async function save(trigger:HTMLButtonElement,receiptOnly=false) {
    if (running.current || !channels || channels.worksheet?.().busy) return;
    if (!receiptOnly && state.live?.creation_review && state.live.status==='preparing' &&
        !window.confirm('Project details or the template changed. Create with the content shown here? Cancel to compare and update first.')) return;
    const finish=begin(receiptOnly);
    if (!finish) return;
    const resume=channels.worksheet?.().pause?.();
    const captured=drafts.entries;
    const ids=readEquipmentDraftForTemplate(project,state);
    running.current=true;
    setBusy(true);
    setOutcome(undefined);
    setError('');
    try {
      const {signal}=new AbortController();
      const flush=!receiptOnly && channels.worksheet?.().flush;
      if (flush) await flush(signal);
      if (!active.current) return;
      const request=await previewRequest(state,'save',channels,scope,signal);
      if (!active.current) return;
      if (captured!==drafts.entries || ids?.raw!==readEquipmentDraftForTemplate(project,state)?.raw)
        throw new Error('Input changed. Review your edits and save again.');
      request.plan_id=plan.current;
      const last=retry.current;
      const body={...request,request_id:last?.request_id || crypto.randomUUID()};
      if (receiptOnly && (!last || JSON.stringify(body)!==JSON.stringify(last)))
        throw new Error('Inputs changed. Copy your new edits and reopen the report to verify the earlier save.');
      if (last && !receiptOnly && JSON.stringify(body)!==JSON.stringify(last)) body.request_id=crypto.randomUUID();
      retry.current=body;
      const reply=await saveReport(project,receiptOnly?{...body,receipt_only:true}:body);
      if (!active.current) return;
      const next=reply?.state;
      const verified=reply?.plan;
      if ((receiptOnly && !reply?.replayed) || reply?.request_id!==body.request_id || next?.project_id!==project || next.revision<state.revision ||
          next.context.matrix_id!==state.context.matrix_id || !next.outputs.at(-1) || !next.live ||
          !verified?.plan_id || (body.plan_id && verified.plan_id!==body.plan_id) ||
          (verified.project_id!==undefined && verified.project_id!==project) ||
          (verified.revision!==undefined && verified.revision!==body.expected_revision) ||
          (verified.output_id!==undefined && verified.output_id!==body.output_id) ||
          (verified.matrix_id!==undefined && (verified.matrix_id || null)!==body.matrix_id) ||
          (verified.document_sha256 && verified.document_sha256!==next.outputs.at(-1)?.artifact?.sha256) ||
          !['ready','partial','pending_only','verify_only','unchanged'].includes(verified.status)) {
        throw new Error('Could not verify the save receipt. Check Word and retry with the same inputs.');
      }
      retry.current=undefined;
      plan.current='';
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
      setOutcome({plan:verified,chapters,entries:(drafts.next ?? drafts).entries,request:{...request,worksheet:[],
        chapters:request.chapters.map(({kind,request})=>({kind,request}))},warning});
      if (changed) onChanged(next,verified.applied.some(item=>item.chapter===0 ||
        (item.index!==undefined && request.chapters[item.index]?.request.chapter_id===chapters.find(c=>c.number===0)?.id &&
          request.chapters[item.index]?.kind==='chapter')));
    } catch (cause) {
      const pending=cause instanceof ApiRequestError &&
        (cause.detail as {code?:string}|null)?.code==='report_receipt_pending';
      const rejected=!pending && !receiptOnly && cause instanceof ApiRequestError && cause.status===409;
      if (active.current && rejected && !plan.current && state.live?.status==='preparing' && !drafts.dirty &&
          await onCreationConflict?.(state,trigger).catch(()=>false)) return;
      const refreshed=active.current && rejected && await refreshHeader?.().catch(()=>false);
      const reason=refreshed?'The header sources changed. Your edits are still here. Review the refreshed values and save again.':
        cause instanceof Error?cause.message:'Could not verify this save. Check the report and retry.';
      if (active.current) setError(reason+(rejected && plan.current?' Check the current inputs and preview again before saving.':''));
      if (!pending && cause instanceof ApiRequestError && cause.status<500) retry.current=undefined;
    } finally {
      resume?.();
      finish();
      running.current=false;
      if (active.current) setBusy(false);
    }
  }
  const currentReceipt=!!outcome && !worksheetEdited && outcome.entries===drafts.entries;
  const needsReview=!!(error || (currentReceipt && (outcome.warning || outcome.plan.excluded.length)));
  function location(item:PreviewItem,i:number) {
    if (!outcome) return;
    const input=item.index===undefined?undefined:outcome.request.chapters[item.index];
    const id=item.part && item.part!=='photos'?item.part:input?.request.chapter_id;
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
    {retry.current && <button type="button" className="report-editor-link" disabled={busy}
      onClick={event=>void save(event.currentTarget,true)}>Check receipt</button>}
  </div> : currentReceipt && <div className="report-save-feedback" role="status">
    {summary(outcome.plan)}
    {outcome.warning && <span role="alert">{outcome.warning}</span>}
    {!!outcome.plan.excluded.length && <details>
      <summary>{outcome.plan.excluded.length} not applied · Review</summary>
      {outcome.plan.excluded.map(location)}
    </details>}
    {!!outcome.plan.body_review?.length && <details>
      <summary>Engineering review · {outcome.plan.body_review.length}</summary>
      {outcome.plan.body_review.map(location)}
    </details>}
  </div>;
  return {busy,save,feedback,needsReview,currentReceipt,markWorksheetEdit,worksheetEdited,
    onPlan:(id:string)=>{plan.current=id;setError('');}};
}
