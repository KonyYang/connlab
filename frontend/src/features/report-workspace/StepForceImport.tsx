import {PriorMeasurements,WorkbookTargets,WorkbookUpload} from './StepImportControls';
import {previewWhenReady} from '../../api/reportPreviewRead';
import {useImportApplied} from './ReportStepTools';
import { useEffect, useRef, useState } from "react";
import { requestJson } from "../../api/client";
import { uploadReportSource, type ReportAuthoringState, type ReportMatrixStep } from "../../api/reportAuthoring";
import { getReportCoverage, type ReportCoverage } from "../../api/reportAuthoringBatch";

type Component = { key: string; stage: string; group: string; direction: "mating" | "unmating";
  sheet_name: string; extreme: string; source_cell: string; unit: string; rows: {sample_id:string; value:string; cell:string}[];
  missing: string[]; candidates: ReportMatrixStep[] };
type Preview = { source_id: string; preview_sha256: string; components: Component[] };
type Selection = { step: string; limit: string; include: boolean; edited?:boolean; reviewed?:boolean; ownBasis?:string };
type Props = { projectId: string; state: ReportAuthoringState; disabled: boolean;
  onChanged: (state: ReportAuthoringState) => void; beginOperation?: () => (() => void) | null };
const stepKey = (s: ReportMatrixStep) => JSON.stringify([s.group_id, s.row_id, s.step_token]);
const label = (s: ReportMatrixStep) => `Group ${s.group_label} · Step ${s.step_token} · ${s.test_item}`;

function reviewText(c:Component,s:Selection,basis:string) {
  const target=c.candidates.find(step=>stepKey(step)===s.step);
  return [c.sheet_name+'!'+c.source_cell,c.stage,c.direction,target && label(target),
    s.include?'Selected':'Excluded',s.limit && s.limit+' '+c.unit,s.ownBasis ?? basis].filter(Boolean).join(' · ');
}

export function StepForceImport({ projectId, state, disabled, onChanged, beginOperation }: Props) {
  const [source, setSource] = useState("");
  const savedReview=useImportApplied('force',true);
  const savedSelection=useImportApplied('forceSelection');
  const [preview, setPreview] = useState<Preview | null>(null);
  const [selections, setSelections] = useState<Record<string, Selection>>({});
  const [earlier,setEarlier] = useState<string[]>([]);
  const [basis, setBasis] = useState("");
  const [bounded, setBounded] = useState(false);
  const [precision, setPrecision] = useState(1);
  const [checked, setChecked] = useState<string[]>([]);
  const manualSelection=useRef(false);
  const [coverage, setCoverage] = useState<ReportCoverage | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const owner = useRef(projectId);
  const inFlight = useRef(false);
  owner.current = projectId;
  useEffect(() => {
    owner.current = projectId;
    manualSelection.current=false;
    setPreview(null); setSource(""); setSelections({}); setChecked([]); setBasis(""); setMessage(""); setCoverage(null); setEarlier([]);
    return () => { owner.current = ""; };
  }, [projectId]);
  const publish = (next: ReportAuthoringState,done?:()=>void) => {
    if (owner.current !== projectId || next.project_id !== projectId) return;
    onChanged(next);
    done?.();
  };
  const internal=!!state.live?.internal;
  const force = (state.results || []).filter(r => r.result_id && "force_component" in r.data);
  const forceCount = force.length;
  const applied = state.applied_result_ids || [];
  const working = state.outputs[state.outputs.length - 1];
  const root = `/api/projects/${encodeURIComponent(projectId)}/report-workspace/authoring/force-workbook/`;
  const post = <T,>(path: string, body: object) => requestJson<T>(root + path,
    { method: "POST", body: JSON.stringify(body) });
  const differences = coverage?.rows.flatMap(r => (r.word_differences || []).filter(d => d.direction === 'mating' || d.direction === 'unmating')) || [];

  useEffect(() => {
    let active = true;
    if (forceCount) getReportCoverage(projectId, state.revision).then(c => { if (active) setCoverage(c); })
      .catch(e => { if (active) setMessage(String(e)); });
    return () => { active = false; };
  }, [projectId, state.revision, forceCount]);
  async function perform(action: () => Promise<void>) {
    if (inFlight.current || disabled) return;
    const release = beginOperation ? beginOperation() : () => undefined;
    if (!release) return;
    inFlight.current = true; setBusy(true); setMessage("");
    try { await action(); } catch (e) { setMessage(e instanceof Error ? e.message : String(e)); }
    finally { inFlight.current = false; setBusy(false); release(); }
  }
  async function inspect(source_id: string, revision: number) {
    const data = await previewWhenReady(()=>post<Preview>("preview", { source_id, expected_revision: revision }));
    if (owner.current !== projectId) return;
    if (data.source_id!==source_id) throw Error("This workbook changed. Select the intended source again.");
    // The preview fingerprint includes the source, Matrix and component candidates.
    if (preview?.source_id===data.source_id && data.preview_sha256 && data.preview_sha256===preview.preview_sha256) return;
    const changed=preview?.source_id===data.source_id;
    if (changed) rememberEntries();
    setPreview(data); setSelections(Object.fromEntries(data.components.map(c => [c.key, {
      step: c.candidates.length === 1 ? stepKey(c.candidates[0]) : "", limit: "", include: !changed && !!c.candidates.length && !c.missing.length }])));
  }
  function rememberEntries() {
    const entries=preview?.components.filter(c=>!selections[c.key].reviewed && (selections[c.key].edited || basis))
      .map(c=>reviewText(c,selections[c.key],basis));
    if (entries?.length) setEarlier(old=>[...old,...entries]);
    setBasis("");
  }
  function chooseSource(id:string) {
    if (id===source) return;
    rememberEntries();
    setSource(id); setPreview(null); setSelections({});
  }
  async function confirm() {
    if (!preview || preview.source_id!==source) return;
    const rows = preview.components.filter(c => selections[c.key].include && !selections[c.key].reviewed).map(c => {
      const selected = selections[c.key];
      const step = c.candidates.find(s => stepKey(s) === selected.step);
      const requirement=(selected.ownBasis ?? basis).trim();
      if (!step || !selected.limit.trim() || !requirement) throw Error("Select a target step and enter the project limit and its source.");
      return { key:c.key, group_id:step.group_id, row_id:step.row_id, step_token:step.step_token,
        limit:selected.limit.trim(), basis:requirement, precision, bounded };
    });
    const next = await post<ReportAuthoringState>("confirm", { expected_revision:state.revision,
      source_id:preview.source_id, preview_sha256:preview.preview_sha256, selections:rows });
    if (owner.current !== projectId || next.project_id!==projectId) return;
    const remaining={...selections};
    for (const {key} of rows) remaining[key]={...remaining[key],include:false,reviewed:true,edited:false};
    setSelections(remaining);
    publish(next,Object.values(remaining).some(s=>s.edited)?undefined:savedReview);
    const newest = [...(next.results || [])].reverse();
    const selected = rows.flatMap(row => {
      const result = newest.find(r => r.source_id === preview.source_id &&
        stepKey(r.target) === JSON.stringify([row.group_id, row.row_id, row.step_token]) &&
        (r.profile as unknown as {key?: string}).key === row.key);
      return result?.result_id && !(next.applied_result_ids || []).includes(result.result_id) ? [result.result_id] : [];
    });
    if (!manualSelection.current) setChecked(selected);
    setMessage("Saved the reviewed step measurements.");
  }
  async function write(ids: string[],finishSelection=false) {
    const next = await post<ReportAuthoringState>("write", { expected_revision:state.revision,
      expected_sha256:working?.artifact?.sha256, result_ids:ids });
    publish(next,finishSelection?savedSelection:undefined);
    if (finishSelection) manualSelection.current=false;
    setChecked(old=>old.filter(id=>!ids.includes(id))); setMessage(internal?"Saved the selected measurements in the report.":"Wrote the selected measurements to the internal Word copy.");
  }
  function change(component:Component, edit: Partial<Selection>) {
    const key=component.key;
    const old=selections[key];
    if (edit.step!==undefined && old.step && old.step!==edit.step && (old.limit || old.ownBasis || basis)) {
      setEarlier(previous=>[...previous,reviewText(component,old,basis)]);
      edit={...edit,limit:"",ownBasis:""};
    }
    setSelections(previous => ({ ...previous, [key]: { ...previous[key], ...edit,edited:true } }));
  }
  const remaining=preview?.components.filter(c=>!selections[c.key].reviewed) ?? [];
  return <fieldset disabled={disabled || busy}><legend>Mating and un-mating force</legend>
    <label>Retained force workbook <select value={source} onChange={e => chooseSource(e.target.value)}>
      <option value="">Select a workbook</option>{state.sources.filter(s => ["mechanical","evidence"].includes(s.role) && /\.xlsx$/i.test(s.file_name))
        .map(s => <option key={s.source_id} value={s.source_id}>{s.file_name}</option>)}</select></label>
    <button type="button" disabled={!source} onClick={() => void perform(() => inspect(source, state.revision))}>Read workbook</button>
    <WorkbookUpload label="Upload a force workbook" upload={file=>{
      void perform(async () => { const updated = await uploadReportSource(projectId, file, "mechanical", state.revision);
        publish(updated); const saved = [...updated.sources].reverse().find(s => s.file_name === file.name && s.role === "mechanical");
        if (saved) { chooseSource(saved.source_id); await inspect(saved.source_id, updated.revision); } });
    }} />
    <PriorMeasurements entries={earlier}/>
    {!!remaining.length && <div><table className="force-import-table"><thead><tr><th>Include</th><th>Stage and raw extreme</th><th>Target step</th><th>Project limit</th></tr></thead>
      <tbody>{remaining.map(c => <tr key={c.key}>
        <td><input type="checkbox" aria-label={`Include ${c.key}`} checked={selections[c.key]?.include || false}
          disabled={!c.candidates.length || !!c.missing.length} onChange={e => change(c, {include:e.target.checked})}/></td>
        <td>{c.stage} · {c.direction === "mating" ? "Maximum mating force" : "Minimum un-mating force"} {c.extreme} {c.unit}
          <details><summary>{c.sheet_name}!{c.source_cell} · {c.rows.length} samples</summary>
            {c.rows.map(row => <div key={row.cell}>{row.sample_id} · {row.cell} · {row.value} {c.unit}</div>)}
            {!!c.missing.length && <p>Cells requiring review {c.missing.join(", ")}</p>}</details></td>
        <td><select disabled={!c.candidates.length} aria-label={`${c.key} Target step`} value={selections[c.key]?.step || ""}
          onChange={e => change(c, {step:e.target.value})}><option value="">Select Group / Step</option>
          <WorkbookTargets steps={state.context.steps} candidates={c.candidates} value={stepKey} label={label}/></select>
          {!c.candidates.length && <p>No matching force step. Check the group and direction.</p>}</td>
        <td><label>{c.direction === "mating" ? "≤" : "≥"} <input size={5} disabled={!c.candidates.length} aria-label={`${c.key} limit`}
          value={selections[c.key]?.limit || ""} onChange={e => change(c, {limit:e.target.value})}/> {c.unit}</label>
          {selections[c.key].ownBasis!==undefined && <label>Requirement source for this step
            <input aria-label={c.key+' requirement source'} value={selections[c.key].ownBasis}
              onChange={e=>change(c,{ownBasis:e.target.value})}/></label>}</td>
      </tr>)}</tbody></table>
      {remaining.some(c=>selections[c.key].ownBasis===undefined) &&
        <label>Project requirement source <input value={basis} onChange={e => setBasis(e.target.value)}/></label>}
      <label>Report decimal places <input type="number" min={0} max={8} value={precision} onChange={e => setPrecision(Number(e.target.value))}/></label>
      <label><input type="checkbox" checked={bounded} onChange={e => setBounded(e.target.checked)}/>Show inclusive bounds (round upper bounds up and lower bounds down)</label>
      <button type="button" disabled={!remaining.some(c => selections[c.key].include)} onClick={() => void perform(confirm)}>Confirm selected measurements</button></div>}
    {force.length > 0 && <div data-import-part="forceSelection">{force.map(r => {
      const id = r.result_id!; const data = r.data as typeof r.data & {display:string; source_cell:string};
      const diff = differences.find(d => d.result_id === id);
      return <div key={id}><label><input type="checkbox" checked={checked.includes(id)} onChange={e =>{
        manualSelection.current=true;
        const include=e.target.checked;
        setChecked(old => include ? [...old, id] : old.filter(i => i !== id));
      }}/>{label(r.target)} · {data.display}
        · {r.outcome} · {data.sheet_name}!{data.source_cell} · {diff ? ((internal?"Report":"Word")+(diff.resolution?" wording retained":" wording differs")) : applied.includes(id) ? internal?"Saved in report":"Written to Word" : "Reviewed"}</label>
        {diff && !diff.resolution && <div>Current {internal?'report':'Word'} wording {diff.actual || "(empty)"}
          <button type="button" onClick={() => void perform(async () => publish(await post<ReportAuthoringState>("keep-word", {
            expected_revision:state.revision, expected_sha256:working?.artifact?.sha256, result_id:id, actual:diff.actual
          })))}>Keep {internal?'report':'Word'} wording</button><button type="button" onClick={() => void perform(() => write([id]))}>Restore source reading</button></div>}</div>;
    })}<button type="button" disabled={!working || !checked.length} onClick={() => void perform(() => write(checked,true))}>{internal?'Save selected measurements in report':'Write selected measurements to Word'}</button></div>}
    {message && <p role="status">{message}</p>}
  </fieldset>;
}
