import { useEffect, useState } from 'react';
import { WordVerdictDifference, type EvidenceActions } from './WordVerdictDifference';
import { getReportCoverage, type ReportCoverage } from '../../api/reportAuthoringBatch';
import type { TemperatureCheck } from '../../api/resultsWorksheet';
import type { ReportAuthoringState } from '../../api/reportAuthoring';

import {stepQuery, type StepLink} from './stepLink';
export type LocateEvidence = (tool:'force'|'electrical'|'llcr'|'results'|'sources',resultId?:string) => void;
export {readStepLink, type StepLink} from './stepLink';

const labels = { missing: 'No confirmed evidence linked', ready: 'Evidence ready for reporting',
  needs_review: 'Evidence needs review', not_applicable: 'Not applicable' };

// Only sources explicitly returned for the same measurement and current round
// compete. Attachments and the other components in coverage remain independent.
export function TemperatureSources({check,disabled,choose}:{
  check:TemperatureCheck;disabled:boolean;choose:(token:string)=>void;
}) {
  if (!check.options?.length) return null;
  const tokens=check.options.map(item=>item.source_token);
  const unknown=tokens.some(token=>!token) || new Set(tokens).size!==tokens.length;
  return <fieldset className="c6-reading-sources" disabled={disabled || unknown}>
    <legend>Temperature rise · Step {check.step_token}</legend>
    {unknown && <div role="alert">Check the source identities before confirming this step.</div>}
    {check.options.map((source,index)=><label key={index}>
      <input type="radio" name={'temperature-source-'+check.group_id+'-'+check.row_id}
        checked={!unknown && check.source_token===source.source_token} onChange={()=>choose(source.source_token)}/>
      <strong>{source.max_rise}{check.unit && ' '+check.unit}</strong>
      <span>{[source.source,source.locator].filter(Boolean).join(' · ')}</span>
    </label>)}
  </fieldset>;
}

export function StepReportEvidence({ projectId, step, report }: {
  projectId: string; step: StepLink; report?: ReportAuthoringState;
}) {
  const [attempt, setAttempt] = useState(0);
  // Coverage describes the entire confirmed Matrix. Selecting another cell must not reread all sources.
  const owner = JSON.stringify([projectId, step.matrix, report?.revision, attempt]);
  const [read, setRead] = useState<{ owner: string; data?: ReportCoverage; error?: string }>();
  useEffect(() => {
    let active = true;
    if (projectId === step.projectId) void getReportCoverage(projectId, report?.revision).then(
      data => { if (active) setRead({ owner, data }); },
      cause => { if (active) setRead({ owner, error: cause instanceof Error ? cause.message : 'Check storage access.' }); }
    );
    return () => { active = false; };
  }, [owner, projectId, step.projectId]);
  if (step.projectId !== projectId || (report && report.project_id !== projectId)) return null;
  if (read?.owner !== owner) return <p role="status">Checking report evidence…</p>;
  if (!read.data) return <p role="alert">Unable to read report evidence: {read.error} <button type="button" onClick={() => setAttempt(value => value + 1)}>Retry</button></p>;
  if (read.data.matrix_id !== step.matrix || (report && report.context.matrix_id !== step.matrix))
    return <p role="alert">The confirmed Matrix has changed. Reopen the step in Workbench.</p>;
  const matches = read.data.rows.filter(r => r.group_id === step.group && r.row_id === step.row && r.step_token === step.token);
  if (matches.length !== 1) return <p role="alert">Cannot uniquely locate this step. Check the confirmed Matrix.</p>;
  return <StepEvidenceDetail coverage={read.data} entry={matches[0]} projectId={projectId} report={report} />;
}

export function StepEvidenceDetail({ coverage, entry, projectId, report, onLocate, ...actions }: EvidenceActions & {
  onLocate?: LocateEvidence; coverage: ReportCoverage; entry: ReportCoverage['rows'][number]; projectId: string; report?: ReportAuthoringState;
}) {
  const internal=!!report?.live?.internal;
  const dataset = coverage.llcr_dataset;
  const step = { matrix: coverage.matrix_id, group: entry.group_id, row: entry.row_id, token: entry.step_token };
  const params = stepQuery({...step, projectId});
  const href = '/projects/' + encodeURIComponent(projectId) + '/report-workspace?' + params;
  const pending = coverage.pending_mappings.filter(m => m.matrix_id === step.matrix && m.group_id === step.group && m.row_id === step.row && m.step_token === step.token);
  return <section aria-label="Selected step report evidence">
    <strong>{report ? entry.group_label + ' / ' + step.token + ': ' + entry.test_item : 'Report evidence'}</strong>
    <p>{labels[entry.status]}</p>
    {entry.reasons.map(reason => <p key={reason}>{reason}</p>)}
    {entry.word_differences?.map(difference => <div key={difference.result_id}><p>
      {difference.direction} · {difference.source_cell}: {difference.expected} in the confirmed record, {difference.actual || '(empty)'} in {internal?'the report':'Word'}{difference.resolution && ` (${difference.resolution === 'keep_word' ? internal?'report wording accepted':'Word wording accepted' : 'source restored'})`}.
    </p>{difference.direction === 'verdict' && report && actions.onChanged && !difference.resolution &&
      <WordVerdictDifference report={report} id={difference.result_id} actual={difference.actual} expected={difference.expected} {...actions} />}
    </div>)}
    {pending.map(m => <p key={m.mapping_id}>Pending mapping: {m.label}{m.reason && ' — ' + m.reason}</p>)}
    {entry.evidence && entry.evidence.length > 0 && <ul className="step-components">
      {entry.evidence.map((item,index) => {
        const result = report?.results?.find(value => value.result_id === item.result_id);
        const llcr = dataset?.entries.some(value => value.entry_id === item.result_id);
        return <li key={index}>
          <strong>{item.component} · {{applied:internal?'In report':'In Word',available:internal?'Available':'Pending write',stale:internal?'Review required':'Stale'}[item.status]}</strong>
          <span>{item.source || 'Source unavailable'}</span><span>{item.locator}</span>
          {item.outcome && <span>Outcome · {item.outcome}</span>}
          {item.reason && <span>{item.reason}</span>}
          {onLocate && item.status !== 'stale' && (result || llcr) &&
            <button type="button" className="report-editor-link" disabled={actions.disabled}
              onClick={() => llcr ? onLocate('llcr') : onLocate('results',item.result_id)}>Open {item.component} result</button>}
        </li>;
      })}
    </ul>}
    {onLocate && !internal && <details className="step-tools"><summary>Import or review evidence</summary>
      <div className="report-workspace-action-row">
        {([['force','Force workbook'],['electrical','Electrical workbook'],['llcr','LLCR readings'],
          ['results','Other results'],['sources','Sources and decisions']] as const).map(([tool,label]) =>
          <button key={tool} type="button" disabled={actions.disabled} onClick={() => onLocate(tool)}>{label}</button>)}
      </div>
    </details>}
    {!entry.evidence && entry.result_ids.length > 0 && <p>{entry.applied_result_ids.length
      ? 'Used in the current report: ' + entry.applied_result_ids.length + ' of ' + entry.result_ids.length
      : entry.usable_result_ids.length ? 'Not used in the current report' : 'No verified evidence in the current report'}</p>}
    {!entry.evidence && report && entry.result_ids.length > 0 && <ul>{entry.result_ids.map(id => {
      const result = report.results?.find(r => r.result_id === id);
      const source = report.sources.find(s => s.source_id === result?.source_id);
      const llcr = dataset?.entries.find(e => e.entry_id === id);
      return <li key={id}>{source?.file_name || (llcr && dataset?.source_file_name) || 'Source unavailable'}
        {result?.data.sheet_name && ' / ' + result.data.sheet_name}{llcr && ' / ' + llcr.stage_label}
        {entry.applied_result_ids.includes(id) && ' — used in report'}</li>;
    })}</ul>}
    {!report && <a href={href}>View this step in Report Workspace</a>}
  </section>;
}
