import {PriorMeasurements,WorkbookTargets,WorkbookUpload} from './StepImportControls';
import {useImportApplied} from './ReportStepTools';
import { useEffect, useRef, useState } from 'react';
import {previewWhenReady} from '../../api/reportPreviewRead';
import { requestJson } from '../../api/client';
import { getReportCoverage, previewReportAssembly, applyReportAssembly } from '../../api/reportAuthoringBatch';
import { getReportResultTargets, type ResultTargets, uploadReportSource, type ReportAuthoringState, type ReportResult } from '../../api/reportAuthoring';

import {restoreElectricalReview,reviewText,type Block,type Choice,type Preview} from './electricalReview';
import {useImportRecheck} from './useImportRecheck';

type Props = {
  projectId: string; state: ReportAuthoringState; onChanged: (state: ReportAuthoringState) => void;
  disabled?: boolean; beginOperation?: () => (() => void) | null;
};

export function ElectricalWorkbookImport({ projectId, state, onChanged, disabled, beginOperation }: Props) {
  const savedReview=useImportApplied('electrical',true);
  const [source, setSource] = useState('');
  const [preview, setPreview] = useState<Preview | null>(null);
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const [operator, setOperator] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [reviewRevision, setReviewRevision] = useState(-1);
  const lock = useRef(false);
  const active = useRef(true);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  const base = '/api/projects/' + encodeURIComponent(projectId) + '/report-workspace/authoring/electrical-workbook';
  const sources = state.sources.filter(s => (s.role === 'evidence' || s.role === 'cr') && /\.xlsx$/i.test(s.file_name));
  const [earlier,setEarlier]=useState<string[]>([]);
  const [reassigned,setReassigned]=useState<string[]>([]);
  const review=preview;
  const stale=!!review && reviewRevision!==state.revision;
  const checked = review?.blocks.filter(b => choices[b.block_id]?.checked) || [];

  async function run(action: () => Promise<void>) {
    if (lock.current || disabled) return;
    const finish = beginOperation?.();
    if (beginOperation && !finish) return;
    lock.current = true;
    setBusy(true);
    setError('');
    try { await action(); } catch (e) {
      if (active.current) setError(e instanceof Error ? e.message : String(e));
    } finally {
      lock.current = false;
      if (active.current) setBusy(false);
      finish?.();
    }
  }
  function read(id:string,revision:number) {
    return previewWhenReady(()=>requestJson<Preview>(base + '/preview', {
      method:'POST',body:JSON.stringify({source_id:id,expected_revision:revision}),
    }));
  }
  function received(next:Preview,id:string,revision:number,saved:string[]=[]) {
    if (next.source_id!==id) throw new Error('This workbook changed. Select the intended source again.');
    const restored=restoreElectricalReview(preview,choices,next,saved);
    setChoices(restored.choices);
    if (restored.earlier.length) setEarlier(old=>[...new Set([...old,...restored.earlier])]);
    setPreview(next);
    setReviewRevision(revision);
    setError('');
  }
  async function inspect(id:string,revision:number,saved:string[]=[]) {
    const next=await read(id,revision);
    if (active.current) received(next,id,revision,saved);
  }
  useImportRecheck(stale && reviewRevision<state.revision && !busy && source ? JSON.stringify([projectId,source,state.revision]) : undefined,
    ()=>read(source,state.revision),next=>received(next,source,state.revision),
    message=>setError(message+' Earlier entries are kept. Use Read workbook to retry.'));
  function edit(id: string, changes: Partial<Choice>) {
    const current=choices[id];
    const moved=changes.target!==undefined && changes.target!==current.target;
    const differentReading=(changes.observation!==undefined && changes.observation!==current.observation) ||
      (changes.statistic!==undefined && changes.statistic!==current.statistic);
    if (moved || differentReading) {
      const block=preview?.blocks.find(item=>item.block_id===id);
      if (block && (current.reason || current.outcome!=='pending' || (moved && (current.mapping || current.observation)))) {
        setReassigned(old=>[...old,reviewText(block,current)]);
      }
      changes={...changes,outcome:'pending',reason:''};
      if (moved) changes={...changes,mapping:'',statistic:'maximum',observation:''};
    }
    setChoices(prev => ({ ...prev, [id]: { ...prev[id], ...changes, edited:true } }));
  }
  function selectSource(id:string) {
    if (id===source) return;
    const entries=preview?.blocks.filter(b=>choices[b.block_id]?.edited).map(b=>reviewText(b,choices[b.block_id]));
    if (entries?.length) setReassigned(old=>[...old,...entries]);
    setSource(id);
    setPreview(null);
  }
  async function save() {
    if (!review || stale) return;
    const blocks = checked.map(b => {
      const choice = choices[b.block_id];
      const step = b.candidates[choice.target];
      return { block_id: b.block_id, group_id: step.group_id, row_id: step.row_id, step_token: step.step_token,
        outcome: choice.outcome, statistic: choice.statistic, breakdown_cell: choice.observation, mapping_reason: choice.mapping, acceptance_reason: choice.reason };
    });
    const updated = await requestJson<ReportAuthoringState>(base + '/confirm', {
      method: 'POST', body: JSON.stringify({ source_id: review.source_id, expected_revision: state.revision,
        preview_sha256: review.preview_sha256, confirmed_by: operator.trim(), blocks }),
    });
    if (!active.current) return;
    onChanged(updated);
    const confirmed=checked.map(b=>b.block_id);
    if (!earlier.length && !Object.values(choices).some(c=>c.edited && !c.checked)) savedReview();
    await inspect(review.source_id, updated.revision,confirmed);
  }
  const invalid = checked.some(b => {
    const c = choices[b.block_id], target = b.candidates[c.target];
    return !target || ((target.row_id !== b.target?.row_id || target.group_id !== b.target?.group_id || target.step_token !== b.target?.step_token) && !c.mapping.trim())
      || (c.outcome !== 'pending' && !c.reason.trim());
  });

  return <details>
    <summary>Import LLCR, CR or IR/DWV workbook</summary>
    <fieldset disabled={busy || disabled}>
      <label>Electrical workbook <select value={source} onChange={e => selectSource(e.target.value)}>
        <option value="">Select retained workbook</option>
        {sources.map(s => <option key={s.source_id} value={s.source_id}>{s.file_name} · {s.sha256.slice(0, 8)}</option>)}
      </select></label>
      <button type="button" disabled={!source} onClick={() => void run(() => inspect(source, state.revision))}>Read workbook</button>
      <WorkbookUpload label="Upload and read" upload={file=>{
        void run(async () => {
          const next = await uploadReportSource(projectId, file, 'evidence', state.revision);
          if (!active.current) return;
          onChanged(next);
          const item = [...next.sources].reverse().find(s => s.role === 'evidence' && s.file_name.toLowerCase() === file.name.toLowerCase());
          if (!item) throw new Error('The workbook source could not be located.');
          selectSource(item.source_id);
          await inspect(item.source_id, next.revision);
        });
      }} />
      <PriorMeasurements entries={[...earlier,...reassigned]}/>
      {review?.blocks.length === 0 && <p>No supported measurement blocks found. Use the source-cell import for this layout.</p>}
      {review?.blocks.map(b => {
        const c = choices[b.block_id];
        const missing = b.missing && (!c.observation || b.other_gaps);
        return <div className="measurement-block" key={b.block_id}>
          <label><input type="checkbox" checked={c.checked} disabled={!!b.issues.length || !b.candidates.length}
            onChange={e => edit(b.block_id, { checked: e.target.checked })} />
            {b.sheet_name}!{b.anchor} · {b.metric.toUpperCase()} · {b.stage}</label>
          <p>{b.statistics?.[c.statistic] || b.summary}{b.confirmed.length > 0 && ' · Reviewed'}{missing && ' · Incomplete observations'}</p>
          {b.reason && <p>{b.reason}</p>}
          {b.issues.length > 0 && <p>{b.issues.join(' ')}</p>}
          {b.candidates.length > 0 && !b.issues.length && <label>Target step <select value={c.target}
            onChange={e => edit(b.block_id, { target: Number(e.target.value), checked: Number(e.target.value) >= 0 })}>
            <option value={-1}>Choose Group and Step</option>
            <WorkbookTargets steps={state.context.steps} candidates={b.candidates} value={(_,i)=>i}
              label={s=>'Group '+s.group_label+' · Step '+s.step_token+' · '+s.test_item}/>
          </select></label>}
          {c.checked && <>
            {(!b.target || b.candidates[c.target]?.row_id !== b.target.row_id || b.candidates[c.target]?.group_id !== b.target.group_id ||
              b.candidates[c.target]?.step_token !== b.target.step_token) &&
              <label>Basis for this assignment <input value={c.mapping} onChange={e => edit(b.block_id, { mapping: e.target.value })} /></label>}
            {!!b.statistics && Object.keys(b.statistics).length > 0 && <label>Report statistic <select value={c.statistic}
              onChange={e => edit(b.block_id, { statistic: e.target.value })}>
              {Object.keys(b.statistics).map(k => <option key={k} value={k}>{k}</option>)}
            </select></label>}
            {b.breakdown_sources && Object.keys(b.breakdown_sources).length > 0 && <label>Common breakdown observation for all selected samples
              <select value={c.observation} onChange={e => edit(b.block_id,{ observation:e.target.value, outcome:'pending' })}>
                <option value="">Unrecorded</option>{Object.entries(b.breakdown_sources).map(([cell,note]) =>
                  <option key={cell} value={cell}>{cell} · {note.raw}</option>)}
              </select></label>}
            <label>Project decision <select value={c.outcome} onChange={e => edit(b.block_id, { outcome: e.target.value })}>
              <option value="pending">Pending</option>
              <option disabled={missing || b.breakdown_sources?.[c.observation]?.observation === 'breakdown'} value="pass">Pass</option><option disabled={missing} value="fail">Fail</option>
            </select></label>
            {c.outcome !== 'pending' && <label>Project acceptance evidence <input value={c.reason}
              onChange={e => edit(b.block_id, { reason: e.target.value })} /></label>}
          </>}
          <SourceReadings block={b} />
        </div>;
      })}
      {!!review?.blocks.length && <><label>Reviewed by <input value={operator} onChange={e => setOperator(e.target.value)} /></label>
        <button type="button" disabled={stale || !operator.trim() || !checked.length || invalid} onClick={() => void run(save)}>Confirm selected blocks ({checked.length})</button></>}
      {source && <ElectricalWordBatch key={JSON.stringify([projectId,state.context.matrix_id,source])} projectId={projectId} state={state} source={source} onChanged={onChanged} run={run} />}
    </fieldset>
    {error && <p role="alert">{error}</p>}
  </details>;
}

type BatchProps = {
  projectId: string; state: ReportAuthoringState; source: string; onChanged: Props['onChanged'];
  run: (action: () => Promise<void>) => Promise<void>;
};
function ElectricalWordBatch({ projectId, state, source, onChanged, run }: BatchProps) {
  const savedSelection=useImportApplied('electricalSelection');
  const [selection, setSelection] = useState<Record<string, boolean>>({});
  const [locations, setLocations] = useState<Record<string, ResultTargets>>({});
  const [targets, setTargets] = useState<Record<string, number>>({});
  const destination=state.outputs.at(-1);
  useEffect(()=>{
    setLocations({});
    setTargets({});
  },[destination?.output_id,destination?.artifact?.sha256]);
  const [differences, setDifferences] = useState<Record<string,{ actual:string; expected:string; source_cell:string }>>({});
  const output = state.outputs.at(-1);
  useEffect(() => {
    let current = true;
    setDifferences({});
    const base = [...state.outputs].reverse().find(item => item.operation === 'prepare_base');
    if (output && base?.evidence && 'electrical_reconciliation' in base.evidence) {
      getReportCoverage(projectId, state.revision).then(coverage => {
        if (current) setDifferences(Object.fromEntries(coverage.rows.flatMap(row => row.word_differences || [])
          .filter(item => !item.resolution && ['ir','dwv','cr','llcr','llcr:power','llcr:signal'].includes(item.direction))
          .map(item => [item.result_id,item])));
      }).catch(() => { /* The Group and Step coverage view exposes read/retry status. */ });
    }
    return () => { current = false; };
  }, [projectId, state.revision, output?.output_id]);
  const all = (state.results || []).filter(r => r.result_id && r.profile && 'workbook_block' in r.profile &&
    r.matrix_id === state.context.matrix_id);
  const results = all.filter(r => r.source_id === source && !state.applied_result_ids?.includes(r.result_id!));
  function component(r: ReportResult) {
    const data = r.data as ReportResult['data'] & { workbook_component?: string; workbook_metric?: string };
    return data.workbook_component || data.workbook_metric || r.kind;
  }
  function competes(a: ReportResult, b: ReportResult) {
    const left = component(a), right = component(b);
    const overlaps = left === right || (left === 'llcr' && right.startsWith('llcr:')) ||
      (right === 'llcr' && left.startsWith('llcr:'));
    return a.result_id !== b.result_id && a.target.group_id === b.target.group_id &&
      a.target.row_id === b.target.row_id && a.target.step_token === b.target.step_token && overlaps;
  }
  function alternatives(r: ReportResult) { return all.filter(other => competes(r, other)); }
  const selected = results.filter(r => selection[r.result_id!] ?? !alternatives(r).length);
  const competing = selected.some(r => selected.some(other => competes(r, other)));
  const plan = state.assembly_plan;
  const reviewed = plan?.status === 'prepared' && plan.base_output_id === output?.output_id &&
    plan.request.results.length === selected.length && selected.length > 0 &&
    plan.request.results.every(item => {
      const row = locations[item.result_id]?.result_rows[targets[item.result_id] ?? -1];
      return selected.some(r => r.result_id === item.result_id) && (!row ||
        (item.result_table === row.table_index && item.result_row === row.row_index));
    }) &&
    !plan.request.mapping_ids.length && !plan.request.assignments.length && !plan.request.llcr_dataset_id &&
    !plan.request.photo_plan_id && !plan.request.renumber_figures;
  if (!output?.artifact?.sha256 || !results.length) return null;

  async function prepare() {
    if (!output?.artifact?.sha256) return;
    const next = await previewReportAssembly(projectId, {
      expected_revision: state.revision, output_id: output.output_id, output_sha256: output.artifact.sha256,
      results: selected.map(r => {
        const id = r.result_id!, row = locations[id]?.result_rows[targets[id] ?? -1];
        return row ? { result_id: id, result_table: row.table_index, result_row: row.row_index } : { result_id: id };
      }), mapping_ids: [], assignments: [],
    });
    onChanged(next);
    const unresolved = next.assembly_plan?.document_plan?.results.filter(r => !r.target);
    if (!unresolved?.length) { setLocations({}); return; }
    const found: Record<string, ResultTargets> = {};
    for (const item of unresolved) {
      found[item.result_id] = await getReportResultTargets(projectId, output.output_id, item.result_id, next.revision);
    }
    setLocations(found);
  }
  const internal=!!state.live?.internal;
  return <section data-import-part="electricalSelection" aria-label={internal?'Electrical results for report':'Electrical results for Word'}>
    <h4>Write reviewed measurements to Chapter 6</h4>
    {results.map(r => {
      const id = r.result_id!;
      return <div key={id}><label><input type="checkbox" checked={selected.some(x => x.result_id === id)}
        onChange={e => setSelection(p => ({ ...p, [id]: e.target.checked }))} />
        Group {r.target.group_label} · Step {r.target.step_token} · {r.target.test_item} · {r.data.sheet_name} · {r.outcome}</label>
        {differences[id] && <div>
          <p>{differences[id].source_cell} · Reviewed value {differences[id].expected} · {internal?'Report':'Word'} value {differences[id].actual}</p>
          <button type="button" onClick={() => void run(async () => {
            const next = await requestJson<ReportAuthoringState>('/api/projects/' + encodeURIComponent(projectId) +
              '/report-workspace/authoring/word-reconciliation/keep', { method:'POST', body:JSON.stringify({
                expected_revision:state.revision, expected_sha256:output.artifact?.sha256, result_id:id, actual:differences[id].actual }) });
            onChanged(next);
          })}>Keep {internal?'report':'Word'} wording</button>
        </div>}
        {alternatives(r).map(other => <p key={other.result_id}>Alternative evidence for this measurement · {
          state.sources.find(item => item.source_id === other.source_id)?.file_name
        } · {other.source_sha256?.slice(0,8)} · {other.data.sheet_name} · {other.outcome}
          {state.applied_result_ids?.includes(other.result_id!) && (internal?' · Adopted in report':' · Adopted in Word')}</p>)}
        {locations[id] && <label>{internal?'Report':'Word'} row <select value={targets[id] ?? -1} onChange={e =>
          setTargets(p => ({ ...p, [id]: Number(e.target.value) }))}>
          <option value="-1">Select a row</option>
          {locations[id].result_rows.map((row,i) => <option key={i} value={i}>Table {row.table_index + 1},
            row {row.row_index + 1} · {row.test_item}</option>)}
        </select></label>}
      </div>;
    })}
    <button type="button" disabled={!selected.length || competing} onClick={() => void run(prepare)}>Preview Chapter 6 updates</button>
    {reviewed && <>{plan.issues.map(issue => <p key={issue}>{issue}</p>)}
      {plan.document_plan?.results.map(r => <p key={r.result_id}>
        {r.current_result || '(empty)'} → {r.new_result} {r.new_comment}</p>)}
      <button type="button" disabled={!plan.can_apply} onClick={() => void run(async () => {
        const next = await applyReportAssembly(projectId, { expected_revision: state.revision,
          plan_id: plan.plan_id, preview_sha256: plan.preview_sha256 });
        onChanged(next);
        savedSelection();
      })}>{internal?'Save selected results in report':'Write selected results to Word'}</button></>}
  </section>;
}

function SourceReadings({ block: b }: { block: Block }) {
  const [open, setOpen] = useState(false);
  return <details onToggle={e => setOpen(e.currentTarget.open)}><summary>{b.record_count} source readings</summary>
            {open && <table><thead><tr><th>Sample / point</th><th>Source cell</th><th>Reading</th><th>Result</th><th>Basis</th></tr></thead>
              <tbody>{b.records.map((r,i) => <tr key={i}><td>{r.sample_id} / {r.pair}</td>
                <td>{r.source_cells.value}</td><td>{r.raw_value} {r.source_unit}</td>
                <td>{r.comparator}{r.value ?? 'Missing'} {r.unit}</td>
                <td>{r.raw_condition} {Object.entries(r.source_cells).filter(([key,v]) => key !== 'value' && v).map(([key,v]) => key + ' ' + v).join(', ')}</td>
              </tr>)}</tbody></table>}</details>;
}
