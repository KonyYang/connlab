import { useState } from 'react';
import type { ReportAuthoringState } from '../../api/reportAuthoring';
import type { ReportCoverage } from '../../api/reportAuthoringBatch';
import type { ConclusionDetails, ConclusionReview, ReportChapter, ScopeStep, previewConclusion } from '../../api/reportChapters';
import type { WordingContext } from '../../api/reportWording';
import { ActionButton } from '../../components/common/Actions';
import { StepEvidenceDetail } from './StepReportEvidence';
import { WordingDifference } from './WordingPreview';
import { displayText } from './wordingBody';

export const stepKey = (step: ScopeStep) => JSON.stringify([step.group_id, step.row_id, step.step_token]);
const scopeStep = ({group_id,row_id,step_token}:ScopeStep) => ({group_id,row_id,step_token});
type Row = ReportCoverage['rows'][number];
type Preview = Awaited<ReturnType<typeof previewConclusion>>;
type Props = {
  projectId:string; state:ReportAuthoringState; chapter:ReportChapter; current:string;
  coverage:ReportCoverage|null; coverageError:string; editable:boolean; busy:boolean;
  review:ConclusionReview; update:(next:Partial<ConclusionReview>)=>void;
  preview:()=>void; proposal?:Preview; apply:(text:string,pattern?:string)=>void;
  viewResults?:()=>void; pending:boolean;
};

function outcomes(row:Row, state:ReportAuthoringState) {
  const values = (row.evidence ?? []).filter(item=>item.status === 'applied' && row.applied_result_ids.includes(item.result_id)).map(item=>item.outcome);
  if (!values.length) {
    values.push(...(state.results ?? []).filter(item=>item.result_id && row.applied_result_ids.includes(item.result_id))
      .map(item=>item.outcome));
  }
  return [...new Set(values.filter(Boolean))].join(', ') || '—';
}

function resultStatus(rows:Row[],failed:Row[],hasResults:boolean) {
  const issues:string[] = [];
  function describe(group:Row[],label:string,action:string) {
    if (!group.length) return;
    const where = group.slice(0,2).map(row=>row.group_label+' / '+row.step_token).join(', ');
    issues.push(group.length+' '+label+' · '+where+(group.length>2 ? ' +'+(group.length-2) : '')+' · '+action);
  }
  // Coverage counts steps. A step can have several measurements and still
  // need one adoption, or be ready for assembly with a failing verdict.
  const outstanding = rows.filter(row=>!failed.includes(row));
  const missing = outstanding.filter(row=>row.status==='missing');
  const unapplied = outstanding.filter(row=>['ready','not_applicable'].includes(row.status) && !row.applied_result_ids.length);
  const unresolved = outstanding.filter(row=>row.status==='needs_review');
  const changed = unresolved.filter(row=>row.evidence?.some(entry=>entry.status==='stale'));
  const review = unresolved.filter(row=>!changed.includes(row));
  describe(failed,failed.length===1 ? 'failed step' : 'failed steps','Review exceptions');
  describe(missing,hasResults ? (missing.length===1 ? 'missing result' : 'missing results') :
    (missing.length===1 ? 'step awaiting results' : 'steps awaiting results'),'Record in Section 6');
  describe(unapplied,unapplied.length===1 ? 'unapplied result' : 'unapplied results','Apply in Section 6');
  describe(changed,changed.length===1 ? 'step' : 'steps','Review in Section 6');
  describe(review,review.length===1 ? 'step needs review' : 'steps need review','Review in Section 6');
  return {issues,changed:changed.length>0};
}

function ResultLabel({value}:{value:string}) {
  if (!/^(pass|fail)$/i.test(value)) return <>{value}</>;
  return <span className="wording-outcome" data-result={value.toLowerCase()}>
    {value.charAt(0).toUpperCase()+value.slice(1).toLowerCase()}
  </span>;
}

export function EvidenceTable({rows,state,context}:{rows:Row[];state:ReportAuthoringState;context?:WordingContext}) {
  const values = context?.values;
  const measured = !!values?.max_rise && rows.length === 1;
  return <div className="wording-evidence-table" tabIndex={0} role="region" aria-label="Selected results">
    <table>
      <thead><tr>
        <th scope="col">Group / Step</th><th scope="col">Test item</th>
        {measured ? <><th scope="col">Maximum rise</th><th scope="col">Current</th>
          <th scope="col">Measured ambient</th><th scope="col">Airflow limit</th></> : <th scope="col">Section 6 result</th>}
        <th scope="col">Evidence</th>
      </tr></thead>
      <tbody>{rows.map(row=><tr key={stepKey(row)}>
        <th scope="row">{row.group_label} / {row.step_token}</th><td>{row.test_item}</td>
        {measured ? <><td><b>{values.max_rise}</b></td><td>{values.current || '—'}</td>
          <td>{values.ambient || '—'}</td><td>{values.airflow_limit || '—'}</td></>
          : <td><ResultLabel value={outcomes(row,state)}/></td>}
        <td>{row.applied_result_ids.length ? 'Applied' : row.status.replaceAll('_',' ')}
          {!!row.reasons.length && <small>{row.reasons.join(' ')}</small>}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

export function SpecialConditions({details,rows,state,change}:{details?:ConclusionDetails;rows:Row[];state:ReportAuthoringState;
  change:(next?:ConclusionDetails)=>void}) {
  const sources = state.sources.filter(source=>!['template','layout_reference','specification'].includes(source.role));
  const results = (state.results ?? []).filter(result=>result.kind === 'temperature' && !!result.result_id &&
    rows.some(row=>row.applied_result_ids.includes(result.result_id!)));
  const samples = results.find(item=>item.result_id===details?.result_id)?.data.sample_ids ?? [];
  const receiptSource = sources.some(item=>item.source_id===details?.source_id && ['original','evidence'].includes(item.role));
  const resetReceipt = {preconditioning_origin:undefined,sample_ids:undefined,received_samples_confirmed:undefined};
  const input = (key:'cutoff_date'|'retest_scope'|'change'|'airflow_limit'|'preconditioning'|'locator', label:string, placeholder?:string) =>
    <label>{label}<input type={key === 'cutoff_date' ? 'date' : 'text'} value={details?.[key] || ''} placeholder={placeholder}
      onChange={e=>change({...details,...(key==='preconditioning'||key==='locator' ? resetReceipt : {}),
        [key]:e.target.value || undefined})}/></label>;
  return <div className="wording-fields">
    <label>Conclusion type<select value={details?.kind || ''} onChange={e=>{
      const kind = e.target.value as ConclusionDetails['kind'];
      change(!kind ? undefined : kind === 'measurement' && results.length === 1
        ? {kind,result_id:results[0].result_id} : {kind});
    }}>
      <option value="">From the selected results</option>
      <option value="interim">Interim</option><option value="retest">Retest</option>
      {!!results.length && <option value="measurement">Add measured temperature conditions</option>}
    </select></label>
    {details?.kind === 'interim' && input('cutoff_date','Cut-off date')}
    {details?.kind === 'retest' && <>{input('retest_scope','Retest scope')}{input('change','Change before retest')}</>}
    {details?.kind === 'measurement' && <>
      {(results.length!==1 || details.result_id!==results[0].result_id) && <label>Applied temperature result<select value={details.result_id ?? ''}
        onChange={e=>change({kind:'measurement',result_id:e.target.value || undefined})}>
        <option value="">Select the same sample range and conditions</option>
        {results.map(item=><option value={item.result_id} key={item.result_id}>
          {item.target.group_label} / {item.target.step_token} · {item.data.sheet_name} · {item.data.sample_ids?.join(', ')}
        </option>)}
      </select></label>}
      <label>Recorded rise relation<select value={details.rise_relation ?? ''}
        onChange={e=>change({...details,rise_relation:e.target.value as '≤'|'<' || undefined})}>
        <option value="">Measured value</option><option value="≤">≤ Upper bound</option><option value="<">&lt; Strict upper bound</option>
      </select></label>
      {input('airflow_limit','Confirmed airflow strictly below','Value in m/s, if recorded')}
      {input('preconditioning','Completed preconditioning','Check the Matrix and execution record')}
    </>}
    {(details?.kind === 'retest' || (details?.kind === 'measurement' &&
      !!(details.airflow_limit || details.preconditioning || details.rise_relation || details.source_id))) && <>
      <label>Supporting record<select value={details.source_id ?? ''} onChange={e=>change({...details,...resetReceipt,
        source_id:e.target.value || undefined,locator:undefined})}>
        <option value="">Select a current project record</option>
        {sources.map(source=><option key={source.source_id} value={source.source_id}>{source.file_name}</option>)}
      </select></label>
      {input('locator','Location in supporting record','Page, sheet or row')}
      {details.kind==='measurement' && !!details.preconditioning?.trim() && <label>
        <input type="checkbox" disabled={!samples.length || !receiptSource || !details.locator?.trim()}
          checked={!!details.received_samples_confirmed && details.preconditioning_origin==='received' &&
            JSON.stringify(samples)===JSON.stringify(details.sample_ids)}
          onChange={e=>change({...details,...(e.target.checked
            ? {preconditioning_origin:'received' as const,sample_ids:samples,received_samples_confirmed:true}
            : resetReceipt)})}/>
        Received after treatment · {samples.join(', ') || 'Check sample IDs'}
        {!receiptSource && <small>Choose an original report or evidence file for the incoming samples.</small>}
      </label>}
      {details.kind === 'measurement' && <small>Link the record for the same samples and conditions. Choose “From the selected results” if no extra conditions are recorded.</small>}
    </>}
  </div>;
}

export function ConclusionEvidence(props:Props) {
  const {projectId,state,chapter,coverage,coverageError,review,update,current,proposal} = props;
  const {scope,details} = review;
  const steps = state.context.steps;
  const selected = new Set(scope.map(stepKey));
  const rows = coverage?.rows.filter(row=>selected.has(stepKey(row))) ?? [];
  const context = proposal?.wording ?? (!props.pending ? chapter.wording : undefined);
  const advanced = !!chapter.wording;
  const all = coverage?.rows ?? [];
  const failed = all.filter(row=>/fail/i.test(outcomes(row,state)));
  const {issues,changed} = resultStatus(selected.size ? rows : all,failed,all.some(row=>row.result_ids.length>0));
  const stale = changed || chapter.review?.status==='stale' || (props.pending && chapter.wording?.draft_stale);
  if (stale) issues.unshift(changed ? 'Evidence changed' :
    props.pending ? 'Evidence changed · Update preview' : 'Evidence changed · Recheck before release');
  else if (props.pending) issues.push('Conditions changed · Update preview');
  const status = issues.join(' • ') || context?.reason || coverageError;
  const exceptional = !!status ||
    ['interim','exception','retest','measured','measured_airflow','post_treatment'].includes(context?.scenario ?? '');
  const [expanded,setExpanded] = useState(false);
  const [scopeExpanded,setScopeExpanded] = useState(!scope.length || !!details);
  const draft = context?.reason || (advanced && !context && props.pending) ? undefined :
    proposal?.text ?? (advanced && exceptional ? context?.suggestion : undefined);
  const passedSummary = rows.some(row=>row.status === 'not_applicable')
    ? 'All applicable items passed' : 'All selected items passed';
  const summary = context?.scenario === 'all_pass' || context?.scenario === 'tested_pass' ? passedSummary :
    context?.scenario === 'interim' ? 'Interim' : context?.values.max_rise ? 'Measured temperature rise' : '';
  const evidence = <>
    {coverageError && (!advanced || coverageError!==status) && <p role="status">{coverageError}</p>}
    {advanced && !!rows.length && <EvidenceTable rows={rows} state={state} context={context}/>}
    {context?.reason && context.reason!==status && <p className="wording-warning">{context.reason}</p>}
    {props.viewResults && <ActionButton icon="reports" size="compact" variant="quiet" onClick={props.viewResults}>
      View results</ActionButton>}
    {coverage && <details><summary>Current test results and exceptions</summary>
      {(selected.size ? rows : coverage.rows).map(row=>
        <details key={stepKey(row)}><summary>{row.group_label} · {row.step_token} · {row.test_item} · {row.status.replaceAll('_',' ')}</summary>
          <StepEvidenceDetail coverage={coverage} entry={row} projectId={projectId} report={state}/>
          {state.results?.filter(r=>r.result_id && row.usable_result_ids.includes(r.result_id)).map(r=>
            <p key={r.result_id}>{r.outcome} · {r.acceptance_reason}</p>)}
        </details>)}
    </details>}
  </>;
  const controls = <div className="wording-scope">
    <ActionButton icon="list" size="compact" onClick={()=>update({scope:steps.map(scopeStep),details:undefined})}>
      Select all Matrix steps</ActionButton>
    {steps.map(step=><label key={stepKey(step)}><input type="checkbox" checked={selected.has(stepKey(step))}
      onChange={e=>update({scope:e.target.checked ? [...scope,scopeStep(step)] :
        scope.filter(s=>stepKey(s)!==stepKey(step)),details:undefined})}/>{step.group_label} · {step.step_token} · {step.test_item}</label>)}
    {advanced && <SpecialConditions details={details} rows={rows} state={state} change={next=>update({details:next})}/>}
    {props.editable && <ActionButton icon="reports" size="compact" disabled={props.busy || !scope.length}
      onClick={props.preview}>Update preview</ActionButton>}
  </div>;
  return <div className="wording-evidence">
    <details open={expanded} onToggle={event=>setExpanded(event.currentTarget.open)}>
      <summary><span>Test results</span>{' '}{advanced && status &&
        <span role="status" className="wording-result-status" data-failed={!!failed.length}>{status}</span>}</summary>
      {advanced && <p>{scope.length} of {steps.length} steps in scope{summary && ' · '+summary}</p>}
      {evidence}
      {advanced ? <details open={scopeExpanded} onToggle={event=>setScopeExpanded(event.currentTarget.open)}>
        <summary>Scope and special conditions</summary>{controls}</details>
        : controls}
      {!!proposal?.warnings?.length && <ul role="alert">
        {proposal.warnings.map((warning,i)=><li key={i}>{warning}</li>)}</ul>}
      {expanded && props.editable && draft && draft !== current && <div className="wording-warning">
        {advanced && !!failed.length && <strong role="alert">
          Review failures before release · {failed.map(row=>row.group_label+' / '+row.step_token+' · '+row.test_item).join(', ')}
        </strong>}
        {advanced && current && !!failed.length && <div className="wording-difference">
          <span>Replacing entire conclusion</span><del>{displayText(current)}</del>
          <span>Proposed</span><ins>{displayText(draft)}</ins>
        </div>}
        {(!advanced || !current || !failed.length) && <p>{displayText(draft)}</p>}
        {advanced && current && !failed.length && <WordingDifference before={current} after={draft}/>}
        {/* Keep the evidence-only fallback for a revision with no matching template. */}
        {!context?.templates.some(item=>item.id===context.selected_id && item.rendered===draft) &&
          <ActionButton icon="copy" size="compact" onClick={()=>props.apply(draft,context?.selected_id)}>
            {advanced ? 'Use revision' : 'Use in selected paragraph'}</ActionButton>}
      </div>}
    </details>
    {/* Confirmation and supporting citations belong to ReleaseConclusion for the saved Word version. */}
  </div>;
}
