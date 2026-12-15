import { useEffect, useMemo, useState } from 'react';
import { ActionButton } from '../../components/common/Actions';
import { getReportChapters, previewConclusion, saveWordChapter, type ReportChapter, type ScopeStep } from '../../api/reportChapters';
import type { ReportAuthoringState } from '../../api/reportAuthoring';
import { EvidenceTable, SpecialConditions, resultStatus, stepKey } from './ConclusionEvidence';

type Props = {
  projectId:string; state:ReportAuthoringState; outputId:string; steps:ScopeStep[];
  disabled:boolean; interim:boolean; reviewRequired:boolean; edit?:()=>void; viewResults?:()=>void;
  confirm:(save? : ()=>Promise<ReportAuthoringState>)=>void;
};

// The button attests the saved Word content for the exact delivery scope, never
// the current template preview or a selection parked in another chapter.
export function ReleaseConclusion(props:Props) {
  const {projectId,outputId,state,reviewRequired} = props;
  const [chapter,setChapter] = useState<ReportChapter>();
  const [error,setError] = useState('');
  useEffect(()=>{
    if (!reviewRequired) return;
    let current = true;
    getReportChapters(projectId,outputId,state.revision).then(result=>{
      if (!current) return;
      const matches = result.chapters.filter(item=>item.number===2);
      if (result.output_id!==outputId || result.revision!==state.revision || matches.length!==1) {
        setError('Check Chapter 2 in the saved Word file and refresh delivery checks.');
      } else setChapter(matches[0]);
    }).catch(reason=>{ if (current) setError(reason instanceof Error ? reason.message : 'Refresh the saved conclusion.'); });
    return ()=>{current=false;};
  },[projectId,outputId,state.revision,reviewRequired]);
  if (!reviewRequired) return <ActionButton type="button" size="compact" icon="reports"
    disabled={props.disabled} onClick={()=>props.confirm()}>Confirm both conclusions</ActionButton>;
  if (error) return <p role="alert">{error}</p>;
  if (!chapter) return <p role="status">Reading the saved conclusion…</p>;
  return <ReviewForm {...props} chapter={chapter}/>;
}

// Resolve an explicit choice independently of the saved sentence. Never
// present a peak from one run as the evidence for another run.
function useMeasurement(projectId:string,outputId:string,revision:number,scope:ScopeStep[],id?:string) {
  const [reading,setReading] = useState<{id:string;value?:string;error?:string}>();
  useEffect(()=>{
    if (!id) return;
    let active=true;
    previewConclusion(projectId,outputId,revision,scope,{kind:'measurement',result_id:id}).then(result=>{
      if (!active) return;
      const values=result.wording?.values;
      if (!values?.max_rise) {
        setReading({id,error:result.wording?.reason || 'Check this measurement in Section 6.'});
        return;
      }
      const value=[values.confirmed_scope,'Maximum rise '+values.max_rise,values.current,
        values.ambient && 'Measured ambient '+values.ambient].filter(Boolean).join(' · ');
      setReading({id,value});
    }).catch(error=>{
      if (active) setReading({id,error:error instanceof Error ? error.message : 'Check this measurement in Section 6.'});
    });
    return ()=>{active=false;};
  },[projectId,outputId,revision,scope,id]);
  if (id) return reading?.id===id ? reading : {pending:true};
}

function ReviewForm({projectId,outputId,state,steps,chapter,interim,confirm,disabled,edit,viewResults}:Props & {chapter:ReportChapter}) {
  const scope = useMemo(()=>steps.map(({group_id,row_id,step_token})=>({group_id,row_id,step_token})),[steps]);
  const selected = new Set(scope.map(stepKey));
  const sources = state.sources.filter(source=>!['template','layout_reference','specification'].includes(source.role));
  const all = chapter.wording?.coverage?.rows ?? [];
  const rows = all.filter(row=>selected.has(stepKey(row)));
  const previous = chapter.review;
  const sameScope = (list?:ScopeStep[])=>list?.length===selected.size && list.every(s=>selected.has(stepKey(s)));
  const context = sameScope(chapter.wording?.scope) && !chapter.wording?.draft_stale ? chapter.wording : undefined;
  const status = resultStatus(rows,all,state,previous?.status==='stale' || !!chapter.wording?.draft_stale);
  const text = chapter.blocks.flatMap(block=>block.kind==='paragraph' ? [block.text] : []).join('\n');
  const reviewed = previous?.status==='current' && !chapter.wording?.draft_stale && sameScope(previous.scope);
  const [details,setDetails] = useState(()=>reviewed ? previous.details : context?.details);
  const measurementId = details?.kind==='measurement' ? details.result_id : undefined;
  const reading = useMeasurement(projectId,outputId,state.revision,scope,
    measurementId && measurementId!==context?.details?.result_id ? measurementId : undefined);
  const [ids,setIds] = useState(()=>reviewed
    ? sources.filter(s=>previous.source_ids.includes(s.source_id)).map(s=>s.source_id) : []);
  const [note,setNote] = useState(()=>sameScope(previous?.scope) ? previous?.note ?? '' : '');
  function record() {
    const source_ids = [...new Set(details?.source_id ? [...ids,details.source_id] : ids)];
    confirm(()=>saveWordChapter(projectId,outputId,state.revision,chapter.id,[],
      {scope,source_ids,note,...(details?.kind ? {details} : {})}));
  }
  return <fieldset disabled={disabled} className="wording-evidence">
    <legend>Conclusions · {scope.length} {scope.length===1?'step':'steps'}</legend>
    {chapter.blocks.map(block=>block.kind==='paragraph' && block.text.trim()
      ? <p key={block.id}>{block.text}</p> : null)}
    {chapter.blocks.some(block=>block.kind==='table') && <p>Check the existing conclusion table in Word.</p>}
    {!rows.length && status.message && <p role="status" className="wording-result-status">{status.message}</p>}
    {!!rows.length && <details><summary><span>Test results</span>{status.message &&
      <span role="status" className="wording-result-status" data-failed={status.failed}>{status.message}</span>}</summary>
      <EvidenceTable rows={rows} state={state} context={reading ? undefined : context}/>
    </details>}
    <details><summary><span>Supporting source reports</span> · Special conditions</summary>
      <SpecialConditions state={state} rows={rows} details={details} text={text} change={setDetails}/>
      {reading && ('pending' in reading ? <p role="status">Reading the selected result…</p> :
        reading.error ? <p role="alert">{reading.error}</p> : <p>{reading.value}</p>)}
      {sources.map(source=><label key={source.source_id}><input type="checkbox"
        checked={ids.includes(source.source_id) || details?.source_id===source.source_id}
        disabled={details?.source_id===source.source_id}
        onChange={event=>setIds(event.target.checked ? [...ids,source.source_id] : ids.filter(id=>id!==source.source_id))}/>
        {source.file_name}</label>)}
      <label>Evidence scope and exceptions<textarea value={note} rows={2} onChange={event=>setNote(event.target.value)}/></label>
    </details>
    <div className="wording-row">
      {edit && <ActionButton type="button" variant="quiet" size="compact" icon="edit" onClick={edit}>Edit Conclusions</ActionButton>}
      {viewResults && (status.message || reading && 'error' in reading && reading.error) &&
        <ActionButton type="button" variant="quiet" size="compact" icon="reports" onClick={viewResults}>View results</ActionButton>}
      <ActionButton type="button" icon="reports" size="compact" disabled={!scope.length || !!reading && 'pending' in reading}
        onClick={record}>{interim?'Confirm both conclusions':'Confirm conclusion'}</ActionButton>
    </div>
  </fieldset>;
}
