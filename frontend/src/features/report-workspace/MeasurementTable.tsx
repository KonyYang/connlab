import {Fragment, useEffect, useState} from 'react';
import {
  getReadings, type Reading, type MeasurementBlock as Block, type MeasurementReview as Review,
  type MeasurementChoice as Choice, type MeasurementTarget as Target,
} from '../../api/measurementImport';
import {ActionButton} from '../../components/common/Actions';

type Props={
  data:Review; visible:Block[]; edits:Map<string,Choice>; checking:boolean;
  change:(rows:Block[],patch:Partial<Omit<Choice,'id'>>)=>void;
  locked:boolean; canConfirm:boolean; confirm:(ids:string[])=>void;
};
const targetName=(t:Target)=>t.group_label+' · '+t.step_token;
const address=(r:Block)=>r.sheet_name+'!'+r.anchor;
const status=(r:Block)=>r.status==='confirmed'?'Confirmed · '+r.suggested:r.excluded?'Excluded':
  r.status==='fail'?'Fail · check':r.status==='ready'?'Ready · Pass':'Review';
export const noBreakdown='No breakdown / flashover / arc-over';
function phaseLabel(raw:string) {
  const stage=raw.replace(/^item\s*\/\s*process\s*[:：]\s*/i,'').trim();
  return /^(?:ir\s+dwv|ir|dwv)\s+testing$/i.test(stage)?'':stage;
}
function groupLabel(row:Block) {
  const group=(row.group || row.sheet_group || '').trim();
  return !group || /^group\s/i.test(group)?group:'Group '+group;
}
function Readings({row,data}:{row:Block;data:Review}) {
  const [records,setRecords]=useState<Reading[]>();
  const [error,report]=useState('');
  const [attempt,retry]=useState(0);
  useEffect(()=>{
    const request=new AbortController();
    void getReadings(data.project_id,data.matrix_id,row.id,request.signal).then(result=>{
      if (!request.signal.aborted) setRecords(result.records);
    }).catch(e=>{if (!request.signal.aborted) report(e instanceof Error?e.message:'Cannot read measurements.');});
    return ()=>request.abort();
  },[row.id,data.project_id,data.matrix_id,attempt]);
  if (error) return <div role="alert" className="c6-warning">{error}
    <ActionButton icon="refresh" size="compact" onClick={()=>{report('');retry(n=>n+1);}}>Retry readings</ActionButton>
  </div>;
  if (!records) return <span role="status">Reading measurements…</span>;
  return <div className="c6m-readings"><table aria-label={'Measurements at '+address(row)}>
    <thead><tr><th>Sample / point</th><th>Source cell</th><th>Raw reading</th><th>Converted</th><th>Condition and source</th></tr></thead>
    <tbody>{records.map((r,i)=><tr key={i}><td>{r.sample_id} / {r.pair}</td><td>{r.source_cells.value}</td>
      <td>{r.raw_value} {r.source_unit}</td><td>{r.value==null?'—':(r.comparator ?? '')+r.value+' '+r.unit}</td>
      <td>{r.raw_condition} {Object.entries(r.source_cells).filter(([key,v])=>key!=='value' && v)
        .map(([key,v])=>key+' '+v).join(', ')}</td></tr>)}</tbody>
  </table></div>;
}

function Details({row,target,props}:{row:Block;target?:Target;props:Props}) {
  const {data,locked,canConfirm,confirm,change,edits}=props;
  const patch=(p:Partial<Choice>)=>change([row],p);
  const value=edits.get(row.id) ?? row;
  const candidates=data.targets.filter(t=>row.choices.includes(t.id) || t.id===value.target_id);
  return <div className="c6m-detail">
    {row.stage && <div>Source stage · {row.stage}</div>}
    {target && <div><strong>{target.test_item}</strong> · {target.description} · {target.samples} samples
      <div>Requirement · {target.requirement}</div>
      {target.sample_note && <div>Sample note · {target.sample_note}</div>}
      {target.method && <div>Method · {target.method}</div>}
      {target.pairs?.length ? <div>Matrix pairs · {target.pairs.join(' · ')}</div>:null}
      {target.condition && <div>Condition · {target.condition}</div>}</div>}
    {(row.word_result || row.word_comment) && <div>Original Word · {row.word_result} · {row.word_comment}</div>}
    {(row.draft_result || row.draft_comment) && <div>Draft v{row.draft_version} · {row.draft_result} · {row.draft_comment}</div>}
    {row.status!=='confirmed' && <fieldset disabled={locked}>
      <label>Map to
        <select value={value.target_id} disabled={value.excluded}
          onChange={e=>patch({target_id:e.target.value,verify_scope:false,observation:'',reason:''})}>
          <option value="">Unassigned</option>
          {candidates.map(t=><option key={t.id} value={t.id}>
            {targetName(t)} · {t.test_item} · {t.description}
          </option>)}
        </select>
      </label>
      {(row.can_exclude!==false || value.excluded) && <label>
        <input type="checkbox" checked={!!value.excluded} onChange={e=>patch({
          excluded:e.target.checked,verify_scope:false,observation:'',reason:'',
        })}/>Exclude this block
      </label>}
      {!value.excluded && (row.needs_scope || value.verify_scope) && <label>
        <input type="checkbox" checked={value.verify_scope} onChange={e=>patch({verify_scope:e.target.checked})}/>
        I verified sample coverage and test conditions
      </label>}
      {!value.excluded && row.metric==='dwv' && <label>DWV observation
        <select value={value.observation} onChange={e=>patch({observation:e.target.value as Choice['observation']})}>
          <option value="">Not recorded</option><option value="no_breakdown">{noBreakdown}</option>
          <option value="breakdown">Breakdown / flashover / arc-over observed</option>
        </select>
      </label>}
      <label className="c6m-reason">Reason
        <input maxLength={4096} value={value.reason} placeholder="Mapping, exclusion or failure" onChange={e=>patch({reason:e.target.value})}/>
      </label>
      {row.status==='fail' && !value.excluded &&
        <ActionButton icon="edit" size="compact" variant="risk" disabled={!canConfirm || !value.reason.trim()}
          onClick={()=>confirm([row.id])}>Confirm Fail · {target?targetName(target):address(row)}</ActionButton>}
    </fieldset>}
    {row.status==='confirmed' && <div>{row.confirmed_by} · {row.confirmed_at} · {row.reason}</div>}
    {row.notes.map((note,i)=><div key={i}>{note}</div>)}
    <Readings data={data} row={row}/>
  </div>;
}

export function MeasurementTable(props:Props) {
  const {data,visible,checking,edits}=props;
  const [expanded,expand]=useState('');
  const targets=new Map(data.targets.map(t=>[t.id,t]));
  const sources=new Map(data.sources.map(s=>[s.id,s]));
  const singleSource=data.sources.filter(s=>s.current).length===1;
  return <div className="c6m-scroll" role="region" aria-label="Measurement review" tabIndex={0}>
    <table aria-label="IR and DWV review"><thead><tr>
      <th>Source</th><th>Test / phase</th><th>Group · Step</th><th>Result / requirement</th><th>State</th><th>Details</th>
    </tr></thead>
    <tbody>{visible.map(row=>{
      const value=edits.get(row.id) ?? row;
      const target=targets.get(value.target_id);
      const source=sources.get(row.source_id);
      const observations=Object.entries(row.breakdown_sources ?? {});
      const phase=phaseLabel(row.stage);
      const open=expanded===row.id;
      return <Fragment key={row.id}>
        <tr className={open?'c6m-active':''}>
          <td><span className="c6m-anchor">{row.metric.toUpperCase()} · {target?targetName(target):'Unmapped'}</span>
            {singleSource && source?.current ? <>{address(row)}<small>{row.count} readings</small></> :
            <>{source?.name} · v{source?.version}<small>{address(row)} · {row.count} readings</small></>}</td>
          <td><strong>{row.metric.toUpperCase()}</strong>{phase && ' · '+phase}<small>{groupLabel(row)}</small></td>
          <td>{target?targetName(target):'Unmapped'}<small>{target?.description}</small>
            {row.needs_scope && target && <small>{target.samples} samples · {target.condition}</small>}</td>
          <td>{row.summary || '—'}<small>{target?.requirement}</small>
            {observations.map(([cell,entry])=><small key={cell}>Source · {row.sheet_name}!{cell} · {entry.raw}</small>)}
            {value.observation && <small>Observation · {value.observation==='no_breakdown'?noBreakdown:'Breakdown / flashover / arc-over observed'}</small>}
          </td>
          <td><strong data-state={row.status==='confirmed' && row.suggested==='fail'?'fail':row.status}>{checking && edits.has(row.id)?'Checking…':status(row)}</strong>
            {value.reason && row.needs_mapping_reason && <small>{value.reason}</small>}
            {row.verify_scope && <small>Scope verified</small>}
            {row.issues.map((issue,i)=><small className="c6m-issue" key={i}>{issue}</small>)}</td>
          <td><ActionButton icon={open?'close':'list'} size="compact" aria-expanded={open}
            aria-label={(open?'Close ':'Review ')+row.metric.toUpperCase()+' · '+address(row)+' · '+source?.name+' v'+source?.version} onClick={()=>expand(open?'':row.id)}>
            {open?'Close':'Review'}</ActionButton></td>
        </tr>
        {open && <tr><td colSpan={6}><Details row={row} target={target} props={props}/></td></tr>}
      </Fragment>;
    })}</tbody></table>
  </div>;
}
