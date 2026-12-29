import {useContext,useEffect,useLayoutEffect,useRef,useState} from 'react';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {ReportChapter} from '../../api/reportChapters';
import {watchResultChanges} from '../../api/reportEvidenceChanges';
import {previewReport,validateReportPreview,type PreviewItem,type PreviewMode,type PreviewRequest,type ReportPreviewResult} from '../../api/reportPreview';
import {itemLocation} from './reportReceipt';
import {receiptModel} from './receiptModel';
import {ReceiptDetails,type ReceiptNavigate} from './ReportReceiptDetails';
import {ActionBar,ActionButton} from '../../components/common/Actions';
import {PreviewContext,previewRequest,usePreviewInvalidation,type ScopeReader} from './previewInputs';
import {ReportDialog} from './ReportDialog';
import './reportPreview.css';

type Props = {
  onPlan?:(plan:Omit<ReportPreviewResult,'content_base64'>,request:PreviewRequest)=>void;
  sourceOnly?:boolean; viewActive?:boolean;
  navigate?:ReceiptNavigate; onSave?:(trigger:HTMLButtonElement)=>void;
  state:ReportAuthoringState; disabled:boolean; scope?:ScopeReader; chapters?:ReportChapter[];
};
type DocumentView = {request:PreviewRequest; result:Omit<ReportPreviewResult,'content_base64'>; url:string};
type Session = {abort:AbortController; checking?:boolean; document?:DocumentView};
const actions = {create:'Create report',update:'Save report',none:'No write · Existing content'};
const stale='Preview expired. Check the current inputs and preview again.';
const reasons:Record<string,string>={
  ready:'Confirmed · outside this action',written:'Already in Word · retained',manual:'Manual text retained · review separately',
  conflict:'Word conflict · original retained',outdated:'Confirmation needs review',unconfirmed:'Not confirmed',
  verify:'Matches Word · verify only',write:'Write result',replace_manual:'Replace reviewed text',
};

function Details({view,state,chapters,navigate}:{view:DocumentView;state:ReportAuthoringState;chapters:ReportChapter[];navigate?:ReceiptNavigate}) {
  const {result,request}=view;
  const internal=!!state.live?.internal;
  const labels=internal?{...reasons,written:'Already saved · retained',conflict:'Report conflict · original retained',verify:'Matches the report · verify only'}:reasons;
  const warnings=[...new Set([result.reason,request.reason,...result.warnings].filter(Boolean))];
  const groups=new Map(state.context.steps.map(step=>[step.group_id,step.group_label]));
  const retained=result.retained?.filter(item=>item.status==='written') ?? [];
  const excluded=result.excluded;
  const data=receiptModel(result,request,chapters,state);
  const changed=[...new Set(data.applied.map(item=>item.title))];
  function row(item:PreviewItem,index:number) {
    if (!item.group_id || !item.step_token) return <li key={index}>{itemLocation(item,request,chapters,state)} · {item.reason}</li>;
    const label=groups.get(item.group_id) || item.group_id;
    const location=(/^group\s/i.test(label)?label:'Group '+label)+' · Step '+item.step_token;
    return <li key={index}>{location} · {item.reason || labels[item.status || item.mode || ''] || 'Review required'}
      {item.result && <> · {item.result}</>}{item.comment && <> · {item.comment}</>}</li>;
  }
  const summary=<>{result.page_count} {result.page_count===1?'page':'pages'}</>;
  const details=<>
    <ReceiptDetails data={data} preview state={state} chapters={chapters} navigate={navigate}/>
    {(result.targets.length>0 || result.excluded.length>0) && <details>
      <summary>{result.targets.length} selected · {retained.length} already in {internal?'the report':'Word'} · {excluded.length} excluded · Review scope</summary>
      {!!result.targets.length && <ul aria-label="Result targets">{result.targets.map(row)}</ul>}
      {!!excluded.length && <ul aria-label="Excluded results">{excluded.map(row)}</ul>}
      {!!retained.length && <ul aria-label="Retained results">{retained.map(row)}</ul>}
    </details>}
  </>;
  return <div className="report-preview-details">
    {!!result.body_conflicts?.length && <p className="report-conclusion-alert" role="status">
      Chapter 2 claims success · Fail in Chapter 6 ({result.body_conflicts.map(i=>
        (/^group /i.test(i.group_label)?i.group_label:'Group '+i.group_label)+' · Step '+i.step_token).join(', ')}). Check both entries before release.
    </p>}
    {request.current_content ? <details>
      <summary>{result.working_copy ? 'Draft · Not for release' : 'Current content'} · {summary}
        {warnings.length>0 && <span className="report-preview-warning"> · {warnings.length} to review</span>}
        {' · '}Preview details</summary>
      {warnings.map(note=><div key={note} className="report-preview-warning">{note}</div>)}
      {details}
    </details> : <>
      <div>{actions[result.action]} · {summary}</div>
      {!!changed.length && <div>Included · {changed.join(' · ')}</div>}
      {warnings.map(note=><div key={note} className="report-preview-warning">{note}</div>)}
      {details}
    </>}
  </div>;
}

export function ReportPreview({state,scope,disabled,chapters=[],onPlan,sourceOnly=false,navigate,onSave,viewActive=true}:Props) {
  const mode=sourceOnly?'write':'save';
  const inputs=useContext(PreviewContext);
  usePreviewInvalidation([state,disabled]);
  const [trigger,setTrigger]=useState<HTMLElement>();
  const [documentView,showDocument]=useState<DocumentView>();
  const [checking,setChecking]=useState(false);
  const [error,setError]=useState('');
  const session=useRef<Session|undefined>(undefined);
  const resume=useRef<(()=>void)|undefined>(undefined);
  const button=useRef<HTMLButtonElement>(null);
  const back=useRef<HTMLButtonElement>(null);
  const restoreTarget=useRef<HTMLElement|null>(null);
  const project=state.project_id;

  function release() {
    const current=session.current;
    session.current=undefined;
    current?.abort.abort();
    if (current?.document) URL.revokeObjectURL(current.document.url);
  }
  function expired(message=stale) {
    release();
    showDocument(undefined);
    setChecking(false);
    setError(message);
  }
  function dismiss() {
    release();
    if (inputs) delete inputs.invalidate;
    resume.current?.();
    resume.current=undefined;
    inputs?.onActiveChange(false);
  }
  function close() {
    dismiss();
    setTrigger(undefined);
    showDocument(undefined);
  }
  useLayoutEffect(()=>()=>dismiss(),[inputs]);
  useLayoutEffect(()=>{
    if(!viewActive && trigger)close();
    if(!trigger){
      const target=restoreTarget.current;
      restoreTarget.current=null;
      if(viewActive && target?.isConnected)target.focus({preventScroll:true});
    }
  },[viewActive,trigger]);

  async function render(next:PreviewMode,origin?:HTMLElement) {
    if (disabled || !inputs) return;
    if (origin) {
      if (trigger) return;
      resume.current=inputs.worksheet?.().pause?.();
      setTrigger(origin);
      inputs.onActiveChange(true);
    } else {
      // Mode buttons disable during rendering and Retry disappears. Keep Escape in the dialog.
      back.current?.focus({preventScroll:true});
    }
    release();
    const current:Session={abort:new AbortController()};
    session.current=current;
    const {signal}=current.abort;
    setChecking(false);
    setError('');
    showDocument(undefined);
    try {
      // An in-flight draft may acknowledge an older keystroke first. Only
      // start watching for changes after the final version has been resolved.
      const flush=next==='save' && inputs.worksheet?.().flush;
      if (flush) {
        delete inputs.invalidate;
        await flush(signal);
        signal.throwIfAborted();
      }
      inputs.invalidate=()=>expired();
      const request=await previewRequest(state,next,inputs,scope,signal);
      if (state.live?.internal && next==='save') {
        if (request.worksheet.length) throw new Error('Some edits are not saved. Check the affected steps before previewing.');
        request.current_content=true;
      }
      const {content_base64,...result}=await previewReport(project,request,signal);
      if (signal.aborted) return;
      if (!result.input_id || result.mode!==next || !result.page_count || !content_base64 ||
          (next==='save' && !result.plan_id) || (next==='write' && result.action!=='none')) throw new Error(stale);
      const bytes=Uint8Array.from(atob(content_base64),char=>char.charCodeAt(0));
      const url=URL.createObjectURL(new Blob([bytes],{type:'application/pdf'}));
      current.document={request,result,url};
      if (next==='save' && !request.current_content && onPlan) onPlan(result,request);
      showDocument(current.document);
    } catch (cause) {
      if (!signal.aborted) expired(cause instanceof Error ? cause.message : 'Check the report and retry the preview.');
    }
  }

  useEffect(()=>{
    if (!trigger || !viewActive) return;
    const invalidate=()=>expired();
    const unwatch=watchResultChanges(project,invalidate);
    const check=async (foreground:boolean)=>{
      const current=session.current;
      if (!current?.document || document.hidden) return;
      if (foreground) setChecking(true);
      if (current.checking) return;
      current.checking=true;
      const {request,result}=current.document;
      try {
        const reply=await validateReportPreview(project,request,result.input_id,current.abort.signal);
        if (session.current!==current) return;
        if (!reply.valid) expired();
        else setChecking(false);
      } catch {
        if (session.current===current) expired();
      } finally {current.checking=false;}
    };
    const focus=()=>void check(true);
    const timer=window.setInterval(()=>void check(false),5000);
    window.addEventListener('focus',focus);
    document.addEventListener('visibilitychange',focus);
    return ()=>{
      unwatch?.();
      window.clearInterval(timer);
      window.removeEventListener('focus',focus);
      document.removeEventListener('visibilitychange',focus);
    };
  },[trigger,project,viewActive]);

  useEffect(()=>{
    if (!viewActive || disabled || trigger) return;
    const shortcut=(event:KeyboardEvent)=>{
      if (!event.altKey || event.code!=='KeyP' || event.isComposing || event.repeat ||
        document.querySelector('[role="dialog"],dialog[open]')) return;
      event.preventDefault();
      void render(mode,document.activeElement instanceof HTMLElement ? document.activeElement : button.current!);
    };
    document.addEventListener('keydown',shortcut);
    return ()=>document.removeEventListener('keydown',shortcut);
  });

  const busy=!documentView && !error;
  function returnToEditor(){
    restoreTarget.current=trigger ?? null;
    close();
  }
  const canSubmit=documentView && !documentView.request.current_content && !sourceOnly && !disabled && onSave && !checking &&
    (documentView.result.word_changed || documentView.result.targets.some(t=>t.mode==='verify'));
  return <>
    <ActionButton ref={button} icon="eye" size="compact" title="Preview report · Alt+P"
      aria-keyshortcuts="Alt+P" disabled={disabled || !!trigger} onClick={e=>void render(mode,e.currentTarget)}>
      Preview report
    </ActionButton>
    {viewActive && trigger && <ReportDialog title="Preview report" busy={false} focusHeading returnFocusTarget={null} onClose={returnToEditor}>
      <ActionBar label="Report preview controls" className="report-preview-controls">
        <strong>{sourceOnly?state.live?.internal?'Read-only report · Unsaved changes excluded':'Read-only Word original · Unsaved changes excluded' :documentView?.request.current_content?'Preview only':'Editor preview · Not for release'}</strong>
        <ActionButton ref={back} size="compact" icon="close" onClick={returnToEditor}>Back to editor</ActionButton>
        {canSubmit && <ActionButton size="compact" variant="primary" icon="save"
          onClick={()=>{if(!session.current?.document)return;
            close();onSave(button.current!);}}>
          {documentView.result.action==='create'?'Create report':'Save report'}
        </ActionButton>}
      </ActionBar>
      {busy && <p role="status">Rendering a copy in Word…</p>}
      {error && <div role="alert">{error} <ActionButton size="compact" icon="refresh" disabled={disabled}
        onClick={()=>void render(mode)}>Preview again</ActionButton></div>}
      {checking && <p role="status">Checking the preview against the latest report…</p>}
      {documentView && <div className="report-preview-document" hidden={checking}>
        {!sourceOnly && <Details view={documentView} state={state} chapters={chapters}
          navigate={navigate?(...args)=>{close();navigate(...args);}:undefined}/>}
        <iframe title="Report preview PDF" src={documentView.url+'#view=FitH&navpanes=0'}/>
      </div>}
    </ReportDialog>}
  </>;
}
