import type { ReportAuthoringState } from '../../api/reportAuthoring';
import type { ReportCoverage } from '../../api/reportAuthoringBatch';
import type { ConclusionDetails, ScopeStep } from '../../api/reportChapters';
import type { WordingContext } from '../../api/reportWording';

export const stepKey = (step: ScopeStep) => JSON.stringify([step.group_id, step.row_id, step.step_token]);
type Row = ReportCoverage['rows'][number];

function outcomes(row:Row, state:ReportAuthoringState) {
  const values = (row.evidence ?? []).filter(item=>item.status === 'applied' && row.applied_result_ids.includes(item.result_id)).map(item=>item.outcome);
  if (!values.length) {
    values.push(...(state.results ?? []).filter(item=>item.result_id && row.applied_result_ids.includes(item.result_id))
      .map(item=>item.outcome));
  }
  return [...new Set(values.filter(Boolean))].join(', ') || '—';
}

export function resultStatus(rows:Row[],all:Row[],state:ReportAuthoringState,stale:boolean) {
  const failed = all.filter(row=>/fail/i.test(outcomes(row,state)));
  const hasResults = all.some(row=>row.result_ids.length>0);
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
  if (stale || changed.length) issues.unshift('Evidence changed · Recheck this scope');
  return {message:issues.join(' • '),failed:failed.length>0};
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

// Suggest only the literal wording in this saved Chapter 2. The user must
// still select the condition and cite the applicable supporting record.
function savedConditions(kind:ConclusionDetails['kind'],text:string):ConclusionDetails {
  const result:ConclusionDetails={kind};
  const unique=(pattern:RegExp)=>{
    const matches=[...text.matchAll(pattern)];
    const value=matches.length===1 ? matches[0][1]?.trim() : undefined;
    return value && !/[\[\]{}]/.test(value) ? value : undefined;
  };
  if (kind==='interim') result.cutoff_date=unique(/\bas of\s+(\d{4}-\d{2}-\d{2})\b/gi);
  if (kind==='retest') {
    result.retest_scope=unique(/\bresults for ([^.\n]+?) after [^\n]+? are presented in Section 6\b/gi);
    result.change=unique(/\bresults for [^.\n]+? after ([^\n]+?) are presented in Section 6\b/gi);
  }
  if (kind==='measurement') {
    result.airflow_limit=unique(/\bair\s*flow\s+(?:below|less than|<)\s*(\d+(?:\.\d+)?\s*m\/s)\b/gi);
    result.preconditioning=unique(/\bafter ([^,\n]+?)(?=,\s*the maximum (?:temperature )?rise| exposure were energized)/gi);
    const relation=unique(/\b(?:temperature )?rise\b[^.,\n]*?(≤|<)\s*\d+(?:\.\d+)?\s*°C\b/gi);
    if (relation==='≤' || relation==='<') result.rise_relation=relation;
  }
  return result;
}

export function SpecialConditions({details,rows,state,change,text}:{details?:ConclusionDetails;rows:Row[];state:ReportAuthoringState;
  text:string;change:(next?:ConclusionDetails)=>void}) {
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
      if (!kind) return change(undefined);
      const next = savedConditions(kind,text);
      if (kind==='measurement' && results.length===1) next.result_id=results[0].result_id;
      change(next);
    }}>
      <option value="">From the selected results</option>
      <option value="interim">Interim</option><option value="retest">Retest</option>
      {!!results.length && <option value="measurement">Add measured temperature conditions</option>}
    </select></label>
    {details?.kind === 'interim' && input('cutoff_date','Cut-off date')}
    {details?.kind === 'retest' && <>{input('retest_scope','Retest scope')}{input('change','Change before retest')}</>}
    {details?.kind === 'measurement' && <>
      {(results.length!==1 || details.result_id!==results[0].result_id) && <label>Applied temperature result<select value={details.result_id ?? ''}
        onChange={e=>change({...savedConditions('measurement',text),result_id:e.target.value || undefined})}>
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
