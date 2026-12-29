import {runtimeLocalStorage} from '../../runtimeEnvironment';
import { type RefObject, useEffect, useLayoutEffect, useState } from 'react';
import { getReportCoverage, type ReportCoverage } from '../../api/reportAuthoringBatch';
import type { ReportAuthoringState } from '../../api/reportAuthoring';
import { StepEvidenceDetail, type LocateEvidence, type StepLink } from './StepReportEvidence';
import type { EvidenceActions } from './WordVerdictDifference';

type Row = ReportCoverage['rows'][number];
const rowKey = (row: Row) => JSON.stringify([row.group_id, row.row_id, row.step_token]);
function statusText(row: Row,internal?:boolean) {
  if (row.evidence?.length) {
    const count = (status:string) => row.evidence!.filter(item => item.status === status).length;
    return [count('applied') + (internal?' in report':' in Word'),count('available') + ' pending',count('stale') + ' stale',
      ...(row.status === 'needs_review' ? ['Needs review'] : [])].join(' · ');
  }
  if (row.status === 'needs_review') return 'Needs review';
  if (row.status === 'not_applicable') return 'Not applicable';
  if (row.evidence || !row.result_ids.length) return 'Missing evidence';
  return row.applied_result_ids.length + ' of ' + row.result_ids.length + (internal?' used in report':' used in Word');
}

export type EvidencePosition = RefObject<{scope:string; destination?:string; selection:string} | null>;

export function ReportGroupSteps({ projectId, state, step, coverageToken, position, inline, ...actions }: EvidenceActions & {
  inline?:boolean;
  position?: EvidencePosition;
  projectId: string; state: ReportAuthoringState; coverageToken?:string; step?: StepLink | null; onLocate?: LocateEvidence;
}) {
  const [attempt, setAttempt] = useState(0);
  const key = JSON.stringify([projectId, state.context.matrix_id, state.revision, attempt, coverageToken]);
  const [reading, setReading] = useState<{key: string; data?: ReportCoverage; error?: string}>();
  const storageKey=JSON.stringify(['report-step',projectId,state.context.matrix_id,state.base_source_id]);
  const destination=step ? JSON.stringify([step.group,step.row,step.token]) : undefined;
  // A manual evidence selection lasts until worksheet focus changes. Do not
  // remount or reread coverage when moving between rows.
  const [selected,setSelected]=useState<string>();
  useLayoutEffect(()=>{
    // Restoring table focus on chapter re-entry is not a new selection.
    const saved = position?.current;
    if (saved?.scope === storageKey && saved.destination === destination) {
      setSelected(saved.selection);
      return;
    }
    if (position && !inline) position.current = null;
    if (destination) { setSelected(undefined); return; }
    try { setSelected(runtimeLocalStorage.getItem(storageKey) || undefined); }
    catch { setSelected(undefined); }
  },[destination,storageKey,position,inline]);
  useEffect(()=>{
    if (inline || !step || step.projectId!==projectId || step.matrix!==state.context.matrix_id) return;
    if (reading?.data?.matrix_id!==step.matrix || selected || !destination) return;
    if (reading.data.rows.filter(item=>rowKey(item)===destination).length===1) {
      try {runtimeLocalStorage.setItem(storageKey,destination);} catch { /* Navigation remains available. */ }
    }
  },[destination,projectId,reading,selected,state.context.matrix_id,step,storageKey,inline]);
  function choose(value:string) {
    if (position) position.current = {scope:storageKey,destination,selection:value};
    setSelected(value);
    try {runtimeLocalStorage.setItem(storageKey,value);} catch { /* Navigation remains available. */ }
  }
  useEffect(() => {
    let live = true;
    getReportCoverage(projectId, state.revision).then(
      data => { if (live) setReading({ key, data }); },
      cause => { if (live) setReading({ key, error: cause instanceof Error ? cause.message : 'Unable to read the confirmed Matrix.' }); }
    );
    return () => { live = false; };
  }, [key, projectId]);
  if (reading?.key !== key) return <p role="status">Loading Group and Step results…</p>;
  const data = reading.data;
  if (!data) return <p role="alert">{reading.error} <button type="button" onClick={() => setAttempt(value => value + 1)}>Retry step results</button></p>;
  if (!data.has_confirmed_matrix) return <p>Confirm a Matrix to link results to its steps.</p>;
  if (data.matrix_id !== state.context.matrix_id) return <p role="alert">The confirmed Matrix changed. Reopen the report to load its current steps.</p>;
  const groups = new Map<string, Row[]>();
  for (const row of data.rows) {
    const group = groups.get(row.group_id);
    if (group) group.push(row);
    else groups.set(row.group_id, [row]);
  }
  const matches = step?.projectId === projectId && step.matrix === data.matrix_id
    ? data.rows.filter(row => row.group_id === step.group && row.row_id === step.row && row.step_token === step.token)
    : [];
  const linked = matches.length === 1 ? matches[0] : undefined;
  if (inline) return linked ? <StepEvidenceDetail projectId={projectId} report={state} coverage={data} entry={linked} {...actions}/>
    : <p role="alert">Cannot uniquely locate this step. Check the confirmed Matrix.</p>;
  const current = selected || (linked && rowKey(linked));
  return <section aria-label="Group and Step results" className="report-group-steps">
    <h3>Group and Step results</h3>
    {state.live?.status==='preparing' && <p>Matrix counts linked results after you create the project report.</p>}
    {step && !linked && <p role="alert">The linked step is no longer in the confirmed Matrix. Select its current Group and Step.</p>}
    {Array.from(groups, ([id, rows]) => <details key={id} open={rows.some(row=>rowKey(row)===current) || undefined}>
      <summary>{rows[0].group_label} · {rows.length} {rows.length === 1 ? 'step' : 'steps'}</summary>
      {rows.map(row => <div key={rowKey(row)}>
        <button type="button" aria-expanded={current === rowKey(row)} onClick={() => choose(current === rowKey(row) ? '-' : rowKey(row))}>
          Step {row.step_token} · {row.test_item}<small>{statusText(row,state.live?.internal)}</small>
        </button>
        {current === rowKey(row) && <StepEvidenceDetail projectId={projectId} report={state} coverage={data} entry={row} {...actions} />}
      </div>)}
    </details>)}
  </section>;
}
