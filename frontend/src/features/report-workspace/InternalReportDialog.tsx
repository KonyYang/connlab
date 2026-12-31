import {useEffect, useRef, useState, type ReactNode} from 'react';
import {ApiRequestError} from '../../api/client';
import type {LiveReport, ReportAuthoringState} from '../../api/reportAuthoring';
import {
  generateReport, inspectReportOutput, migrateReport, previewReportMigration,
  type ExistingReportAction, type GenerationRequest, type OutputInspection,
  type ReportChoice, type ReportReview, type CurrentContent,
} from '../../api/internalReport';
import {runtimeSessionStorage} from '../../runtimeEnvironment';
import {ActionBar, ActionButton} from '../../components/common/Actions';
import {ReportDialog} from './ReportDialog';
import type {StepLink} from './stepLink';
import './internalReport.css';

const titles={
  generate:'Generate Report',recovery:'Recovery options',
};
export type InternalAction=keyof typeof titles;
export type CurrentOutput=CurrentContent & {expected_revision:number};
export type InternalDialog={action:InternalAction;trigger:HTMLElement;content?:CurrentOutput};
type Common={
  state:ReportAuthoringState; busy:boolean; locked:boolean;
  run:(label:string,task:()=>Promise<void>)=>void;
  install:(next:ReportAuthoringState)=>void;
};

type PanelProps={
  dialog:InternalDialog;state:ReportAuthoringState;locked:boolean;
  close:()=>void;begin:()=>null|(()=>void);commit:(next:ReportAuthoringState)=>void;
  reviewStep?:(step:StepLink)=>boolean;
};

function outputStep(error:Error|undefined,state:ReportAuthoringState):StepLink|undefined {
  if (!(error instanceof ApiRequestError) || error.status!==409) return;
  const d=error.detail as Record<string,unknown>|null;
  if (d?.code!=='report_step_review' || d.project_id!==state.project_id ||
      !state.context.matrix_id || d.matrix_id!==state.context.matrix_id) return;
  const {group_id:group,row_id:row,step_token:token}=d;
  if (typeof group==='string' && group.trim() && typeof row==='string' && row.trim() &&
      typeof token==='string' && token.trim())
    return {projectId:state.project_id,matrix:state.context.matrix_id,group,row,token};
}

export function InternalReportDialog({dialog,state,locked,begin,close,commit,reviewStep}:PanelProps) {
  const [progress,setProgress]=useState('');
  const [failure,setFailure]=useState<Error>();
  const error=failure?.message ?? '';
  const focus=useRef<HTMLElement|null>(dialog.trigger);
  const step=dialog.content?.expected_revision===state.revision ? outputStep(failure,state) : undefined;
  const active=useRef(true);
  useEffect(()=>{active.current=true;return ()=>{active.current=false;};},[]);
  const busy=!!progress;
  function run(label:string,task:()=>Promise<void>) {
    if (busy) return;
    const release=begin();
    if (!release) return;
    setFailure(undefined);
    setProgress(label);
    void task().catch(cause=>{
      if (active.current) setFailure(cause instanceof Error ? cause : new Error('Unable to complete this action. Check the report and try again.'));
    }).finally(()=>{
      release();
      if (active.current) setProgress('');
    });
  }
  function install(next:ReportAuthoringState) {
    if(!active.current)return;
    if(next.project_id!==state.project_id || next.revision<state.revision || !next.live?.internal ||
       !next.outputs.at(-1) || next.context.matrix_id!==state.context.matrix_id)
      throw new Error('Unable to verify the saved content. Reopen the project to check your changes.');
    commit(next);
  }
  const common={state,locked,busy,run,install};
  if (dialog.action==='generate') return <Generate {...common} content={dialog.content}
    render={(body,backOnly)=><ReportDialog title={titles.generate} busy={busy} focusHeading compact
      returnFocusTarget={focus} onClose={close}>
      <div className="internal-report-operation">
        {body}
        {busy && <p role="status">{progress}</p>}
        {error && <p role="alert">{error}</p>}
        {backOnly && step && reviewStep && <ActionButton size="compact" variant="primary" disabled={busy || locked}
          onClick={()=>{
            if (!reviewStep(step)) return;
            // The verified worksheet cell now owns focus, not Generate Report.
            focus.current=null;
            close();
          }}>Review step</ActionButton>}
        <ActionButton size="compact" disabled={busy} onClick={close}>{backOnly?'Back to editor':'Cancel'}</ActionButton>
      </div>
    </ReportDialog>} error={error}/>;
  return <ReportDialog title={titles[dialog.action]} busy={busy} focusHeading compact
    returnFocusTarget={dialog.trigger} onClose={close}>
    <div className="internal-report-operation">
      <strong>{state.context.dl_number}</strong>
      <Recovery {...common}/>
      {busy && <p role="status">{progress}</p>}
      {error && <p role="alert">{error}</p>}
      <ActionBar label="Return to report">
        <ActionButton size="compact" disabled={busy} onClick={close}>Cancel</ActionButton>
      </ActionBar>
    </div>
  </ReportDialog>;
}

export function recoveryOptions(live?:LiveReport) {
  const available=!!live && !live.current_workspace && (live.migration_required || live.content_migration_available);
  return {
    retained:available && (live.has_retained || live.content_migration_available),
    template:available && !live.issued && !live.protected && !live.template_unavailable && live.legacy_template_allowed!==false,
  };
}

function Recovery(props:Common) {
  const {state,busy,locked}=props;
  const [choice,choose]=useState<ReportChoice>();
  const {retained,template}=recoveryOptions(state.live);
  if (!choice) return <ActionBar label="Recovery options">
    {retained && <ActionButton icon="file" disabled={busy || locked}
      onClick={()=>choose({choice:'retained'})}>Recover saved content…</ActionButton>}
    {template && <ActionButton icon="templates" disabled={busy || locked}
      onClick={()=>choose({choice:'template'})}>Start from approved template…</ActionButton>}
  </ActionBar>;
  return <>
    <Migration {...props} choice={choice}/>
    <ActionButton size="compact" disabled={busy} onClick={()=>choose(undefined)}>Recovery options</ActionButton>
  </>;
}

function savedRequest(key:string):GenerationRequest|undefined {
  try {
    const data=JSON.parse(runtimeSessionStorage.getItem(key) || 'null');
    if (Number.isInteger(data?.expected_revision) && typeof data?.request_id==='string' &&
        typeof data?.replace_sha256==='string') return data;
  } catch { /* A blocked tab store still allows the current dialog to check a receipt. */ }
}

export function hasPendingGeneration(project:string) {
  return !!savedRequest('report-generation:'+project);
}

function Generate({state,busy,locked,run,install,content,render,error}:Common & {
  content?:CurrentOutput; render:(body:ReactNode,backOnly?:boolean)=>ReactNode; error:string;
}) {
  const {project_id:project,revision}=state;
  const [target,setTarget]=useState<OutputInspection>();
  const key='report-generation:'+project;
  const [pending,setPending]=useState(()=>savedRequest(key));
  const [storageError,setStorageError]=useState(false);
  const started=useRef(false);
  const [decision,showDecision]=useState(!!pending);
  // An interrupted request is a receipt lookup, never a second authorization
  // to render an earlier revision. Only the editor can collect a fresh view.
  const [returnToEditor,requireFreshView]=useState(!content);
  function inspect(direct=false) {
    if (!content || returnToEditor) return;
    setTarget(undefined);
    run('Checking output location…',async()=>{
      if (content.expected_revision!==revision) throw new Error('The report changed. Return to the editor and generate from the current content.');
      const review=await inspectReportOutput(project,revision,content);
      if (direct && review.exists===false) {
        if (!review.target_review || !review.file_name || review.sha256 || typeof review.working_copy!=='boolean')
          throw new Error('Could not verify the current content or output location. No file was written.');
        await submit({...content,target_review:review.target_review,
          request_id:crypto.randomUUID(),replace_sha256:''});
      } else {
        setTarget(review);
        showDecision(true);
      }
    });
  }
  useEffect(()=>{
    if(!pending && !started.current) {
      started.current=true;
      inspect(true);
    }
  },[]);
  function remember(request?:GenerationRequest) {
    setPending(request);
    try {
      if(request)runtimeSessionStorage.setItem(key,JSON.stringify(request));
      else runtimeSessionStorage.removeItem(key);
      setStorageError(false);
    } catch {setStorageError(true);}
  }
  async function submit(request:GenerationRequest,check=false) {
      if(!check)remember(request);
      try {
        const next=await generateReport(project,check?{...request,receipt_only:true}:request).catch(cause=>{
          if (check || !request.current_content || !(cause instanceof TypeError || cause instanceof SyntaxError)) throw cause;
          check=true;
          return generateReport(project,{...request,receipt_only:true});
        });
        if(next.project_id!==project || (next.live?.generation_id!==request.request_id &&
           !(check && next.live?.checked_generation_id===request.request_id)))
          throw new Error('The reply does not match this request. Check the receipt.');
        install(next);
        remember();
      } catch(cause) {
        // A lost reply may follow a completed replacement. Only the original
        // receipt or a definite rejection allows a fresh decision.
        const code=cause instanceof ApiRequestError && cause.status===409 ?
          (cause.detail as {code?:string})?.code:undefined;
        if(cause instanceof ApiRequestError && ((!check && [400,403,404,409,422].includes(cause.status)) ||
           (check && cause.status===409 && !code) ||
           code==='report_generation_missing' || code==='report_generation_review')) {
          remember();
          setTarget(undefined);
          if (check || code==='report_generation_review') requireFreshView(true);
        }
        throw cause;
      }
  }
  function write(request:GenerationRequest,check=false) {
    run(check?'Checking the original request…':'Generating Word report…',()=>submit(request,check));
  }
  if (!pending && (returnToEditor || !content)) return render(
    <p>Check the current inputs in the editor, then use Generate Report again.</p>,true);
  if (!decision && !error) return null;
  if(pending)return render(<div role="alert">
    <p>Check the original request before generating another report.</p>
    <p>Request {pending.request_id}</p>
    {storageError && <strong>Keep this dialog open until the receipt is verified.</strong>}
    <ActionButton icon="refresh" disabled={busy} onClick={()=>write(pending,true)}>Check receipt</ActionButton>
  </div>);
  // A rejected first inspection may concern the content itself. Let the
  // editor collect fresh inputs instead of retrying a frozen snapshot.
  if(!target && !decision)return render(null,true);
  if(!target)return render(busy?null:<ActionButton icon="refresh" onClick={()=>inspect()}>Check output location</ActionButton>);
  const replace=target.exists;
  const blocked=replace && (!target.replace_allowed || !target.sha256);
  const disabled=busy || locked || blocked || !target.file_name || !!(content && content.expected_revision!==revision);
  function generate(action?:ExistingReportAction) {
    if (!target || !content || returnToEditor) return;
    write({...content,request_id:crypto.randomUUID(),target_review:target.target_review,
      replace_sha256:replace?target.sha256:'',existing_file_action:action});
  }
  return render(<>
    <p>{target.working_copy?'Generate a marked working copy. It cannot be issued.':
      'Generate a Word file from the current entries. This does not issue the report.'}</p>
    <strong>Output · {target.file_name}</strong>
    {target.reason && <p role={blocked?'alert':'status'}>{target.reason}</p>}
    {replace && !blocked && <p role="alert">A file with this name already exists. Overwrite keeps a recovery copy. Move to History keeps the original file and its name.</p>}
    {blocked && !target.reason && <p role="alert">This file cannot be replaced. Check the target and try again.</p>}
    <ActionBar label="Word output">
      {replace ? <>
        <ActionButton variant="risk" disabled={disabled} onClick={()=>generate('overwrite')}>Overwrite</ActionButton>
        <ActionButton icon="file-export" disabled={disabled} onClick={()=>generate('archive')}>Move existing file to History and generate</ActionButton>
      </> : <ActionButton icon="file-export" variant="primary" disabled={disabled} onClick={()=>generate()}>
        Generate Word copy
      </ActionButton>}
    </ActionBar>
  </>);
}

function Review({value}:{value:ReportReview}) {
  return <section aria-label="Review details">
    <ul>{value.details.map((line,i)=><li key={i}>{line}</li>)}</ul>
    {!!value.warnings.length && <ul role="alert">{value.warnings.map((line,i)=><li key={i}>{line}</li>)}</ul>}
    <p>Existing worksheet drafts stay separate. No new Tested records or engineering confirmations are created.</p>
  </section>;
}

function Migration({state,busy,locked,run,install,choice}:Common & {choice:ReportChoice}) {
  const {project_id:project,revision}=state;
  const templateOnly=choice.choice==='template';
  const [review,setReview]=useState<ReportReview>();
  return <>
    {templateOnly
      ? <p>Start from the approved template and current project information. Retained records stay intact.</p>
      : <p>Recover the content stored in this project. Existing Word files stay unchanged.</p>}
    {!review ?
      <ActionButton icon="eye" disabled={busy || locked}
        onClick={()=>run(templateOnly?'Checking the template and project information…':'Checking saved content…',
          async()=>setReview(await previewReportMigration(project,revision,choice)))}>
        {templateOnly?'Review template start':'Preview migration'}</ActionButton> : <>
      <Review value={review}/>
      <ActionButton icon="file" variant="primary" disabled={busy || locked || !review.review}
        onClick={()=>run('Saving project content…',async()=>{
          try {
            install(await migrateReport(project,revision,choice,review.review));
          } catch (cause) {
            if (cause instanceof ApiRequestError && cause.status===409) setReview(undefined);
            throw cause;
          }
        })}>
        {templateOnly?'Start report':'Use saved content'}</ActionButton>
    </>}
  </>;
}
