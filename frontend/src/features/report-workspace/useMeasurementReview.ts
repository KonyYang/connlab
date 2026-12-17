import {useCallback, useEffect, useRef, useState} from 'react';
import {ApiRequestError} from '../../api/client';
import {
  getMeasurementReview, importSources, submitMeasurements,
  type ImportSelection, type MeasurementBlock, type MeasurementChoice, type MeasurementReview,
} from '../../api/measurementImport';
import {forceDeclarations,forceInputs} from './forceChoices';

type PendingWrite={action:'sources'|'review'|'confirm'; run:()=>Promise<MeasurementReview>};
type Changes=Map<string,MeasurementChoice>;
const message=(e:unknown)=>e instanceof Error?e.message:'Unable to check measurements.';
function choice(row:MeasurementBlock):MeasurementChoice {
  const {id,target_id,reason,verify_scope,observation,excluded,allocation=0,specimens=[]}=row;
  return {id,target_id,reason,verify_scope,observation,excluded:!!excluded,allocation,specimens,
    ...(row.metric==='force'?forceInputs(row):{})};
}

function transient(error:unknown) {
  if (!(error instanceof ApiRequestError) || !error.status || error.status>=500) return true;
  return !!error.detail && typeof error.detail==='object' && 'code' in error.detail &&
    error.detail.code==='project_registry_busy';
}

function skippedInput(data:MeasurementReview,changes:Changes,message:string) {
  const row=data.rows.find(r=>message.startsWith(r.id+' · '));
  if (!row) return message;
  const input=changes.get(row.id);
  const target=data.targets.find(t=>t.id===(input?.target_id ?? row.target_id));
  const location=[target && target.group_label+' · '+target.step_token,row.metric.toUpperCase(),
    data.sources.find(s=>s.id===row.source_id)?.name,row.sheet_name+'!'+row.anchor].filter(Boolean).join(' · ');
  const previous=input && [input.excluded?'Excluded':'',input.reason,
    row.metric==='force' && forceDeclarations(input),
    input.allocation?'Part '+input.allocation+' · '+input.specimens.join(', '):'',
    input.verify_scope?'Verified sample coverage and test conditions':'',
    input.observation==='no_breakdown'?'No breakdown / flashover / arc-over':
      input.observation==='breakdown'?'Breakdown / flashover / arc-over observed':''].filter(Boolean).join(' · ');
  return 'Skipped · '+location+message.slice(row.id.length)+(previous?' Previous input · '+previous:'');
}

// Concurrent changes can still prevent a valid pair from signing. Preserve the
// dependent input only if the row itself remains the exact same review version.
function pendingDeltaEdits(data:MeasurementReview|undefined,next:MeasurementReview,edits:Changes) {
  const retained:Changes=new Map();
  if (!data || data.leader!==next.leader || !edits.size || !next.skipped.length) return retained;
  const skipped=new Set(next.skipped.map(message=>message.split(' · ',1)[0]));
  const previous=new Map(data.rows.map(row=>[row.id,row]));
  for (const row of next.rows) {
    if (!row.baseline_id || row.status==='confirmed' || !skipped.has(row.id)) continue;
    const before=previous.get(row.id);
    const edit=edits.get(row.id);
    if (edit && before && row.version!==undefined && before.version===row.version &&
        before.source_id===row.source_id && before.source_fingerprint===row.source_fingerprint &&
        before.baseline_id===row.baseline_id &&
        before.target_id===row.target_id && before.word_basis===row.word_basis &&
        before.draft_version===row.draft_version) {
      retained.set(row.id,edit);
    }
  }
  return retained;
}

export function useMeasurementReview(project:string,matrix:string,onSnapshot:(failed:boolean)=>void) {
  const [data,show]=useState<MeasurementReview>();
  const [edits,setEdits]=useState<Changes>(new Map());
  const [retry,setRetry]=useState<PendingWrite>();
  const [busy,setBusy]=useState('Loading measurements…');
  const [error,report]=useState('');
  const [receipt,notify]=useState('');
  const [skipped,setSkipped]=useState<string[]>([]);
  const [generation,reload]=useState(0);
  const [checking,check]=useState(false);
  const [conflict,block]=useState(false);
  const [sourceRevision,setSourceRevision]=useState(0);
  const revision=useRef(0);
  const wrote=useRef(false);
  const posting=useRef(false);
  const latest=useRef(data);
  const dirty=!!edits.size;
  const sourceChanged=useCallback(()=>{
    block(true);
    report('Sources changed. Reload and check the paired readings again.');
  },[]);
  function receive(next:MeasurementReview) {
    if (next.project_id!==project || next.matrix_id!==matrix || !next.token)
      throw new Error('Project or Matrix changed. Reopen the worksheet.');
    latest.current=next;
    show(next);
  }
  function reset() {
    if (posting.current) return;
    revision.current++;
    setRetry(undefined);
    setEdits(new Map());
    block(false);
    setSkipped([]);
    notify('');
    report('');
    check(false);
    setBusy('Loading measurements…');
    show(undefined);
    reload(n=>n+1);
  }
  useEffect(()=>{
    const request=new AbortController();
    void getMeasurementReview(project,matrix,request.signal).then(result=>{
      if (!request.signal.aborted) receive(result);
    }).catch(e=>{if (!request.signal.aborted) report(message(e));})
      .finally(()=>{if (!request.signal.aborted) setBusy('');});
    return ()=>{request.abort();revision.current++;};
  },[project,matrix,generation]);

  function change(rows:MeasurementBlock[],patch:Partial<Omit<MeasurementChoice,'id'>>) {
    if (!rows.length || posting.current || retry || conflict) return;
    revision.current++;
    check(true);
    report('');
    notify('');
    setEdits(previous=>{
      const next=new Map(previous);
      for (const row of rows) if (row.status!=='confirmed') {
        // A reassignment or exclusion never inherits the previous step's declarations.
        const reset=row.metric==='force' && ('target_id' in patch || 'excluded' in patch);
        next.set(row.id,{...(next.get(row.id) ?? choice(row)),...patch,...(reset?forceInputs():{})});
      }
      return next;
    });
  }

  // A preview is advisory. Only its own edits and the corresponding token can be submitted.
  useEffect(()=>{
    const base=latest.current;
    if (!base || !edits.size) return;
    const request=new AbortController();
    const stamp=revision.current;
    const current=()=>stamp===revision.current && !request.signal.aborted;
    const timeout=window.setTimeout(()=>{
      const command={matrix_id:matrix,token:base.token,leader:base.leader,request_id:crypto.randomUUID(),
        rows:[...edits.values()],selected:[]};
      void submitMeasurements(project,'preview',command,request.signal).then(result=>{
        if (current()) receive(result);
      }).catch(e=>{
        if (!current()) return;
        report(message(e));
        block(e instanceof ApiRequestError && e.status===409 && !transient(e));
      }).finally(()=>{if (current()) check(false);});
    },200);
    return ()=>{window.clearTimeout(timeout);request.abort();};
  },[project,matrix,edits]);

  async function send(write:PendingWrite) {
    if (posting.current || checking || conflict) return;
    posting.current=true;
    const stamp=revision.current;
    const {action}=write;
    setBusy(action==='sources'?'Retaining and reading files…':action==='confirm'?'Confirming measurements…':'Saving review…');
    report('');
    notify('');
    try {
      const response=await write.run();
      if (stamp!==revision.current) return;
      receive(response);
      setSkipped(response.skipped.map(item=>skippedInput(data ?? response,edits,item)));
      wrote.current=true;
      setRetry(undefined);
      const retained=pendingDeltaEdits(data,response,edits);
      check(retained.size>0);
      setEdits(retained);
      if (action==='sources') setSourceRevision(n=>n+1);
      if (response.snapshot_failed!=null) onSnapshot(!!response.snapshot_failed);
      notify(action==='sources'?'Import checked':action==='review' && !response.skipped.length?'Review saved':
        action==='review'?'Review checked':'Confirmation processed');
    } catch (e) {
      if (stamp!==revision.current) return;
      report(message(e));
      if (e instanceof ApiRequestError && !transient(e)) {
        setRetry(undefined);
        block(e.status===409);
      } else {
        // A lost response may mean the database already committed. Retry only this exact request.
        wrote.current=true;
        setRetry(write);
      }
    } finally {
      posting.current=false;
      if (stamp===revision.current) setBusy('');
    }
  }
  function retain(files:File[],selection:ImportSelection) {
    if (dirty || busy || retry || !data) return;
    const id=crypto.randomUUID();
    void send({action:'sources',run:()=>importSources(project,matrix,id,files,selection)});
  }
  function submit(selected:string[]=[]) {
    if (!data || busy || checking || retry || (dirty && error)) return;
    const action=selected.length?'confirm':'review';
    const command={matrix_id:matrix,token:data.token,request_id:crypto.randomUUID(),leader:data.leader,
      rows:[...edits.values()],selected};
    void send({action,run:()=>submitMeasurements(project,action,command)});
  }
  return {data,dirty,busy,retry:retry?()=>void send(retry):undefined,error,receipt,skipped,sourceRevision,conflict,
    checking,reset,change,edits,retain,submit,sourceChanged,wrote:wrote.current,
    recheck:()=>{report('');check(true);setEdits(new Map(edits));}};
}
