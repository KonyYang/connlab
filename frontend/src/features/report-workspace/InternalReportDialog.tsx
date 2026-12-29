import {useEffect, useId, useRef, useState} from 'react';
import {ApiRequestError} from '../../api/client';
import {downloadReportVersion, type ReportAuthoringState} from '../../api/reportAuthoring';
import {
  generateReport, importPublishedReport, inspectReportOutput, migrateReport, previewPublishedReport,
  previewReportMigration, restoreInternalVersion, type ExistingReportAction, type GenerationRequest, type OutputInspection,
  type ReportCandidateFile, type ReportChoice, type ReportReview,
} from '../../api/internalReport';
import {runtimeSessionStorage} from '../../runtimeEnvironment';
import {ActionBar, ActionButton} from '../../components/common/Actions';
import {ReportDialog} from './ReportDialog';
import {downloadBlob} from './downloadBlob';
import './internalReport.css';

const titles={
  generate:'Generate Report',history:'History',import:'Import published report',migration:'Review previous report',
  startTemplate:'Start from approved template',
};
export type InternalAction=keyof typeof titles;
export type InternalDialog={action:InternalAction;trigger:HTMLElement};
type Common={
  state:ReportAuthoringState; busy:boolean; locked:boolean;
  run:(label:string,task:()=>Promise<void>)=>void;
  install:(next:ReportAuthoringState)=>void;
};

type PanelProps={
  dialog:InternalDialog;state:ReportAuthoringState;locked:boolean;
  close:()=>void;begin:()=>null|(()=>void);commit:(next:ReportAuthoringState)=>void;
};

export function InternalReportDialog({dialog,state,locked,begin,close,commit}:PanelProps) {
  const [progress,setProgress]=useState('');
  const [error,setError]=useState('');
  const active=useRef(true);
  useEffect(()=>{active.current=true;return ()=>{active.current=false;};},[]);
  const busy=!!progress;
  function run(label:string,task:()=>Promise<void>) {
    if (busy) return;
    const release=begin();
    if (!release) return;
    setError('');
    setProgress(label);
    void task().catch(cause=>{
      if (active.current) setError(cause instanceof Error ? cause.message : 'Unable to complete this action. Check the report and try again.');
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
  return <ReportDialog title={titles[dialog.action]} busy={busy} focusHeading compact
    returnFocusTarget={dialog.trigger} onClose={close}>
    <div className="internal-report-operation">
      <strong>{state.context.dl_number} · Internal version {state.revision}</strong>
      {dialog.action==='generate' && <Generate {...common}/>}
      {dialog.action==='history' && <History {...common}/>}
      {dialog.action==='import' && <Import {...common}/>}
      {dialog.action==='migration' && <Migration {...common}/>}
      {dialog.action==='startTemplate' && <Migration {...common} templateOnly/>}
      {busy && <p role="status">{progress}</p>}
      {error && <p role="alert">{error}</p>}
      <ActionBar label="Return to report">
        <ActionButton size="compact" disabled={busy} onClick={close}>{dialog.action==='history'?'Close':'Cancel'}</ActionButton>
      </ActionBar>
    </div>
  </ReportDialog>;
}

function savedRequest(key:string):GenerationRequest|undefined {
  try {
    const data=JSON.parse(runtimeSessionStorage.getItem(key) || 'null');
    if (Number.isInteger(data?.expected_revision) && typeof data?.request_id==='string' &&
        typeof data?.replace_sha256==='string') return data;
  } catch { /* A blocked tab store still allows the current dialog to check a receipt. */ }
}

function Generate({state,busy,locked,run,install}:Common) {
  const {project_id:project,revision}=state;
  const [target,setTarget]=useState<OutputInspection>();
  const key='report-generation:'+project;
  const [pending,setPending]=useState(()=>savedRequest(key));
  const [storageError,setStorageError]=useState(false);
  const started=useRef(false);
  function inspect() {
    setTarget(undefined);
    run('Checking output location…',async()=>setTarget(await inspectReportOutput(project,revision)));
  }
  useEffect(()=>{
    if(!pending && !started.current) {
      started.current=true;
      inspect();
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
  function write(request:GenerationRequest,check=false) {
    run(check?'Checking the original request…':'Generating Word report…',async()=>{
      if(!check)remember(request);
      try {
        const next=await generateReport(project,check?{...request,receipt_only:true}:request);
        if(next.project_id!==project || (next.live?.generation_id!==request.request_id &&
           !(check && next.live?.checked_generation_id===request.request_id)))
          throw new Error('The reply does not match this request. Check the receipt.');
        remember();
        install(next);
      } catch(cause) {
        // A lost reply may follow a completed replacement. Only the original
        // receipt or a definite rejection allows a fresh decision.
        const code=cause instanceof ApiRequestError && cause.status===409 ?
          (cause.detail as {code?:string})?.code:undefined;
        if(cause instanceof ApiRequestError && ((!check && [400,403,404,409,422].includes(cause.status)) ||
           code==='report_generation_missing' || code==='report_generation_review')) {
          remember();
          setTarget(undefined);
          if (code==='report_generation_review')
            throw new Error(cause.message+' Review the current report and check the output location again. Cancel to return to the report.');
        }
        throw cause;
      }
    });
  }
  if(pending)return <div role="alert">
    <p>Check the original request before generating another report.</p>
    <p>Version {pending.expected_revision} · Request {pending.request_id}</p>
    {storageError && <strong>Keep this dialog open until the receipt is verified.</strong>}
    <ActionButton icon="refresh" disabled={busy} onClick={()=>write(pending,true)}>Check receipt</ActionButton>
  </div>;
  if(!target)return busy?null:<ActionButton icon="refresh" onClick={inspect}>Check output location</ActionButton>;
  const replace=target.exists;
  const blocked=replace && (!target.replace_allowed || !target.sha256);
  const disabled=busy || locked || blocked || !target.file_name;
  function generate(action?:ExistingReportAction) {
    if (!target) return;
    write({expected_revision:revision,request_id:crypto.randomUUID(),target_review:target.target_review,
      replace_sha256:replace?target.sha256:'',existing_file_action:action});
  }
  return <>
    <p>Generate a Word copy from this saved version. This does not issue the report.</p>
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
  </>;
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
          onChange={()=>{setReplace(value);setReview(undefined);}}/>{value?'Replace Current Draft':'Create New Draft'}
      </label>)}
    </fieldset>
    {replace && <p role="alert">The current draft will be backed up in History before replacement.</p>}
    {!review ? <ActionButton icon="eye" disabled={busy || locked || !file || !/\.docx$/i.test(file.name)}
      onClick={()=>file && run('Reviewing imported report…',async()=>setReview(await previewPublishedReport(project,revision,file,replace)))}>
      Review import</ActionButton> : <>
      <Review value={review}/>
      <ActionButton variant={replace?'risk':'primary'} icon="upload" disabled={busy || locked || !file || !review.review}
        onClick={()=>file && run('Importing report…',async()=>install(await importPublishedReport(project,revision,file,replace,review.review)))}>
        {replace?'Back up and replace draft':'Import report'}</ActionButton>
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
      ? <p>Build a new draft from the approved template and current project information. Keep earlier report records and worksheet drafts.</p>
      : <p>Choose the starting content for this project. Review differences before adoption. The original files remain unchanged.</p>}
    {!templateOnly && <fieldset disabled={busy || locked}>
      {(state.live?.has_retained || state.live?.content_migration_available) && <label>
        <input type="radio" name="source" checked={choice?.choice==='retained'} onChange={()=>choose({choice:'retained'})}/>
        {state.live?.content_migration_available?'Currently saved report':'Saved internal copy'}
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
        {templateOnly?'Start new draft':'Use selected report'}</ActionButton>
    </>)}
  </>;
}

function History({state,busy,locked,run,install}:Common) {
  const [selected,select]=useState<number>();
  const history=state.live?.history ?? [];
  return <>
    <p>Restoring creates a new internal version. Existing Word files and issued archives stay unchanged.</p>
    {locked && <p>{state.live?.protection_reason || 'Save or resolve pending changes before restoring an editable version.'}</p>}
    {!history.length && <p>No earlier versions are available.</p>}
    <ol className="report-history-list">{history.map((version,index)=>
      <li key={index}>
        <div>
          <strong>Version {version.revision} · {version.file_name}{version.issued?' · Issued · Protected':''}</strong>
          <small>{version.label} · {state.sources.find(row=>row.source_id===version.source)?.file_name || 'Internal report'} · {version.sha256.slice(0,12)}</small>
          {version.created_at && <small>{version.created_at}</small>}
        </div>
        {version.output_id && <ActionButton size="compact" icon="download" disabled={busy}
          aria-label={'Download version '+version.revision}
          onClick={()=>run('Downloading saved version…',async()=>{
            const response=await downloadReportVersion(state.project_id,version.output_id!);
            downloadBlob(response.blob,version.file_name);
          })}>Download</ActionButton>}
        {!version.issued && version.can_restore && (selected===version.revision ?
          <ActionButton variant="risk" disabled={busy || locked}
            onClick={()=>run('Restoring internal report…',async()=>install(await restoreInternalVersion(state.project_id,state.revision,version.revision)))}>
            Restore as new version</ActionButton> :
          <ActionButton size="compact" icon="clock" disabled={busy || locked}
            onClick={()=>select(version.revision)}>Restore…</ActionButton>)}
      </li>)}</ol>
  </>;
}
