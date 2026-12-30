import {useEffect, useId, useRef, useState, type ReactNode} from 'react';
import {ApiRequestError} from '../../api/client';
import {downloadReportVersion, type ReportAuthoringState} from '../../api/reportAuthoring';
import {
  compareWorkingVersion, generateReport, importPublishedReport, inspectReportOutput, migrateReport, previewPublishedReport,
  previewReportMigration, restoreInternalVersion, type ExistingReportAction, type GenerationRequest, type OutputInspection,
  type ReportCandidateFile, type ReportChoice, type ReportReview, type WorkingVersionComparison, type CurrentContent,
} from '../../api/internalReport';
import {runtimeSessionStorage} from '../../runtimeEnvironment';
import {ActionBar, ActionButton} from '../../components/common/Actions';
import {ReportDialog} from './ReportDialog';
import type {StepLink} from './stepLink';
import {downloadBlob} from './downloadBlob';
import './internalReport.css';

const titles={
  generate:'Generate Report',history:'Editor versions',recovery:'Recover or import report',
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
  openHistorical?:()=>void;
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

export function InternalReportDialog({dialog,state,locked,begin,close,commit,openHistorical,reviewStep}:PanelProps) {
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
      throw new Error('Unable to verify the internal report. Reopen the project to check the current version.');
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
      <strong>{state.context.dl_number} · Internal version {state.revision}</strong>
      {dialog.action==='history' && <History {...common}/>}
      {dialog.action==='recovery' && <Recovery {...common} openHistorical={openHistorical}/>}
      {busy && <p role="status">{progress}</p>}
      {error && <p role="alert">{error}</p>}
      <ActionBar label="Return to report">
        <ActionButton size="compact" disabled={busy} onClick={close}>{dialog.action==='history'?'Close':'Cancel'}</ActionButton>
      </ActionBar>
    </div>
  </ReportDialog>;
}

function Recovery(props:Common & {openHistorical?:()=>void}) {
  const {state,busy,locked,openHistorical}=props;
  const [mode,setMode]=useState<'previous'|'template'|'published'>();
  const live=state.live;
  const reviewPrevious=live?.migration_required || live?.content_migration_available || live?.legacy_adoptable;
  const startFromTemplate=(live?.migration_required || live?.content_migration_available) &&
    !live.issued && !live.protected && !live.template_unavailable && live.legacy_template_allowed!==false;
  if (!mode) return <ActionBar label="Recovery and import options">
    {reviewPrevious && <ActionButton icon="file" disabled={busy || locked}
      onClick={()=>setMode('previous')}>Review previous report…</ActionButton>}
    {startFromTemplate && <ActionButton icon="templates" disabled={busy || locked}
      onClick={()=>setMode('template')}>Start from approved template…</ActionButton>}
    {openHistorical && <ActionButton icon="upload" disabled={busy || locked}
      onClick={openHistorical}>Import historical content…</ActionButton>}
    {!live?.protected && <ActionButton icon="upload" disabled={busy || locked}
      onClick={()=>setMode('published')}>Import published report…</ActionButton>}
  </ActionBar>;
  return <>
    {mode==='published' && <Import {...props}/>}
    {mode==='previous' && <Migration {...props}/>}
    {mode==='template' && <Migration {...props} templateOnly/>}
    <ActionButton size="compact" disabled={busy} onClick={()=>setMode(undefined)}>Recovery options</ActionButton>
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
    <p>Version {pending.expected_revision} · Request {pending.request_id}</p>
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
    <p>{target.working_copy?'Generate a working draft. Unconfirmed results are not approved for release.':
      'Generate a Word copy from this saved version. This does not issue the report.'}</p>
    <strong>Output · {target.file_name}</strong>
    {target.reason && <p role={blocked?'alert':'status'}>{target.reason}</p>}
    {replace && !blocked && <p role="alert">A file with this name already exists. Edits made in Word will not be merged. Overwrite keeps a recovery copy. Move to History keeps the original report with its name.</p>}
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

function Import({state,busy,locked,run,install}:Common) {
  const {project_id:project,revision}=state;
  const picker=useRef<HTMLInputElement>(null);
  const fieldId=useId();
  const [file,setFile]=useState<File>();
  const [replace,setReplace]=useState(false);
  const [review,setReview]=useState<ReportReview>();
  return <>
    <p>Load all chapters, photos, tables and appendices once. Protected objects remain in place. Later changes to the source require a new import.</p>
    <fieldset disabled={busy || locked}>
      <div className="internal-report-file">
        <span id={fieldId}>Published report (.docx)</span>
        <ActionButton icon="folder" size="compact" aria-describedby={fieldId+' '+fieldId+'-name'}
          onClick={()=>picker.current?.click()}>Choose file</ActionButton>
        <input ref={picker} hidden aria-labelledby={fieldId} type="file" accept=".docx" onChange={e=>{
          const selected=e.currentTarget.files?.[0];
          if (!selected) return;
          setFile(selected);
          setReview(undefined);
          e.currentTarget.value='';
        }}/>
        <span id={fieldId+'-name'} aria-live="polite">{file?.name ?? 'No file selected'}</span>
      </div>
      {(state.outputs.length?[false,true]:[false]).map(value=><label key={String(value)}>
        <input type="radio" name="report-import" checked={replace===value}
          onChange={()=>{setReplace(value);setReview(undefined);}}/>{value?'Replace current editor version':'Create new editor version'}
      </label>)}
    </fieldset>
    {replace && <p role="alert">The current report stays in Editor versions.</p>}
    {!review ? <ActionButton icon="eye" disabled={busy || locked || !file || !/\.docx$/i.test(file.name)}
      onClick={()=>file && run('Reviewing imported report…',async()=>setReview(await previewPublishedReport(project,revision,file,replace)))}>
      Review import</ActionButton> : <>
      <Review value={review}/>
      <ActionButton variant={replace?'risk':'primary'} icon="upload" disabled={busy || locked || !file || !review.review}
        onClick={()=>file && run('Importing report…',async()=>install(await importPublishedReport(project,revision,file,replace,review.review)))}>
        {replace?'Back up and replace editor version':'Import report'}</ActionButton>
    </>}
  </>;
}

function Migration({state,busy,locked,run,install,templateOnly=false}:Common & {templateOnly?:boolean}) {
  const {project_id:project,revision}=state;
  const [files,setFiles]=useState<ReportCandidateFile[]>();
  const [inspectionNote,setInspectionNote]=useState('');
  const [choice,setChoice]=useState<ReportChoice|undefined>(templateOnly?{choice:'template'}:undefined);
  const [review,setReview]=useState<ReportReview>();
  function choose(value?:ReportChoice) {setChoice(value);setReview(undefined);}
  return <>
    {templateOnly
      ? <p>Start a report from the approved template and current project information. Earlier report records and worksheet drafts stay available.</p>
      : <p>Choose the starting content for this project. Review differences before adoption. The original files remain unchanged.</p>}
    {!templateOnly && <fieldset disabled={busy || locked}>
      {(state.live?.has_retained || state.live?.content_migration_available) && <label>
        <input type="radio" name="source" checked={choice?.choice==='retained'} onChange={()=>choose({choice:'retained'})}/>
        Saved editor version
      </label>}
      {!state.live?.issued && (!state.live?.content_migration_available || state.live?.legacy_adoptable) && <>
      <ActionButton size="compact" icon="folder" onClick={()=>{
        choose();setFiles(undefined);
        setInspectionNote('');
        run('Looking for project reports…',async()=>{
          const found=await inspectReportOutput(project,revision);
          setFiles(found.candidates);
          setInspectionNote(found.reason);
        });
      }}>Find project reports</ActionButton>
      {inspectionNote && <p role="alert">{inspectionNote}</p>}
      {files?.length===0 && <p>No matching Word reports found in this project.</p>}
      {files?.map(file=><label key={file.file_name}>
        <input type="radio" name="source" checked={choice?.choice==='project' && choice.file_name===file.file_name}
          onChange={()=>choose({choice:'project',file_name:file.file_name,sha256:file.sha256})}/>
        {file.file_name} · {file.sha256.slice(0,12)}</label>)}
      </>}
    </fieldset>}
    {choice && (!review ?
      <ActionButton icon="eye" disabled={busy || locked}
        onClick={()=>run(templateOnly?'Checking the template and project information…':'Comparing saved versions…',
          async()=>setReview(await previewReportMigration(project,revision,choice)))}>
        {templateOnly?'Review template start':'Preview migration'}</ActionButton> : <>
      <Review value={review}/>
      <ActionButton icon="file" variant="primary" disabled={busy || locked || !review.review}
        onClick={()=>run('Creating internal report…',async()=>{
          try {
            install(await migrateReport(project,revision,choice,review.review));
          } catch (cause) {
            if (templateOnly && cause instanceof ApiRequestError && cause.status===409) setReview(undefined);
            throw cause;
          }
        })}>
        {templateOnly?'Start report':'Use selected report'}</ActionButton>
    </>)}
  </>;
}

function History({state,busy,locked,run,install}:Common) {
  const [comparison,setComparison]=useState<WorkingVersionComparison>();
  const [restoreReview,setRestoreReview]=useState<{currentRevision:number;revision:number}>();
  const reviewHeading=useRef<HTMLHeadingElement>(null);
  useEffect(()=>{ reviewHeading.current?.focus(); },[comparison,restoreReview]);
  const seen=new Set<string|number>([state.outputs.at(-1)?.output_id ?? state.revision]);
  const versions=state.live?.history ?? [];
  for (const version of versions) {
    if (version.issued && version.output_id) seen.add(version.output_id);
  }
  const history=versions.filter(version=>{
    const identity=version.output_id ?? version.revision;
    if (version.issued || seen.has(identity)) return false;
    seen.add(identity);
    return true;
  });
  const selection=comparison?.current_revision===state.revision
    ? history.find(version=>version.revision===comparison.revision) : undefined;
  const restoreSelection=restoreReview?.currentRevision===state.revision
    ? history.find(version=>version.revision===restoreReview.revision && version.can_restore) : undefined;
  function restore(revision:number) {
    run('Restoring report…',async()=>{
      install(await restoreInternalVersion(state.project_id,state.revision,revision));
    });
  }
  return <>
    <p>Compare an earlier editor version with the current saved version. Restoring creates a new editor version.</p>
    {locked && <p>{state.live?.protection_reason || 'Save or resolve pending changes before restoring an editable version.'}</p>}
    {!history.length && <p>No earlier editor versions are available.</p>}
    <ol className="report-history-list">{history.map(version=>
      <li key={version.output_id ?? version.revision}>
        <div>
          <strong>Version {version.revision} · {version.file_name}</strong>
          <small>{version.label} · {state.sources.find(row=>row.source_id===version.source)?.file_name || 'Report Editor'} · {version.sha256.slice(0,12)}</small>
          {version.created_at && <small>{version.created_at}</small>}
        </div>
        <ActionBar label={'Version '+version.revision+' actions'}>
          {version.output_id && <ActionButton size="compact" icon="download" disabled={busy}
            aria-label={'Download version '+version.revision}
            onClick={()=>run('Downloading saved version…',async()=>{
              const response=await downloadReportVersion(state.project_id,version.output_id!);
              downloadBlob(response.blob,version.file_name);
            })}>Download</ActionButton>}
          {version.can_compare && <ActionButton size="compact" icon="eye" disabled={busy}
            aria-label={'Compare version '+version.revision} onClick={()=>{
              setComparison(undefined);
              setRestoreReview(undefined);
              run('Comparing saved editor versions…',async()=>{
                const result=await compareWorkingVersion(state.project_id,state.revision,version.revision);
                if (result.current_revision!==state.revision || result.revision!==version.revision) {
                  throw new Error('Reload the report before comparing versions.');
                }
                setComparison(result);
              });
            }}>Compare</ActionButton>}
          {version.can_restore && !version.can_compare && <ActionButton icon="clock" size="compact" disabled={busy || locked}
            aria-label={'Review restore of version '+version.revision} onClick={()=>{
              setComparison(undefined);
              setRestoreReview({currentRevision:state.revision,revision:version.revision});
            }}>Review restore…</ActionButton>}
        </ActionBar>
      </li>)}</ol>
    {selection && comparison && <section className="report-version-comparison" aria-label="Editor version comparison">
      <h3 ref={reviewHeading} tabIndex={-1}>Version {comparison.revision} and current version {comparison.current_revision}</h3>
      {!comparison.sections.length && !comparison.other_changes && <p>The saved content is the same.</p>}
      {comparison.sections.map(section=><details key={section.id}>
        <summary>{section.title} · {section.change}</summary>
        <div className="report-version-comparison-values">
          <section><h4>Earlier version</h4><p>{section.before || 'No saved text'}</p></section>
          <section><h4>Current version</h4><p>{section.after || 'No saved text'}</p></section>
        </div>
      </details>)}
      {comparison.other_changes && <p>Layout, attachments or other saved content also differ.</p>}
      {selection.can_restore && <ActionButton icon="clock" disabled={busy || locked}
        onClick={()=>restore(selection.revision)}>Restore as new editor version</ActionButton>}
    </section>}
    {restoreSelection && <section className="report-version-comparison" aria-label="Restore review">
      <h3 ref={reviewHeading} tabIndex={-1}>Restore version {restoreSelection.revision}</h3>
      <p>Section comparison is unavailable. Restoring keeps the current report in Editor versions and creates a new version.</p>
      <ActionButton icon="clock" disabled={busy || locked} onClick={()=>restore(restoreSelection.revision)}>
        Restore as new editor version
      </ActionButton>
    </section>}
  </>;
}
