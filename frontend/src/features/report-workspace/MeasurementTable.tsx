import {Fragment, useEffect, useLayoutEffect, useRef, useState} from 'react';
import {
  getReadings, type Reading, type MeasurementBlock as Block, type MeasurementReview as Review,
  type MeasurementChoice as Choice, type MeasurementTarget as Target,
} from '../../api/measurementImport';
import {ActionButton} from '../../components/common/Actions';
import {isResistance,ResistancePreview,ResistanceReadings} from './ResistanceMeasurements';

type Props={
  initialChecks:Map<string,string>;
  data:Review; visible:Block[]; edits:Map<string,Choice>; checking:boolean; checkFailed:boolean;
  change:(rows:Block[],patch:Partial<Omit<Choice,'id'>>)=>void;
  locked:boolean; canConfirm:boolean; confirm:(ids:string[])=>void;
};
const targetName=(t:Target)=>t.group_label+' · '+t.step_token;
function confirmation(row:Block) {
  const date=new Date(row.confirmed_at);
  const stamp=Number.isFinite(date.valueOf())?date.toLocaleString(undefined,{dateStyle:'short',timeStyle:'short'}):row.confirmed_at;
  return [row.confirmed_by,stamp,row.reason].filter(Boolean).join(' · ');
}
const address=(r:Block)=>r.sheet_name+'!'+r.anchor;
function status(row:Block) {
  if (row.status==='confirmed') return 'Confirmed · '+row.suggested+(row.retest?' · retest':'');
  if (row.excluded) return 'Excluded';
  if (row.status==='fail') return 'Fail · check';
  if (row.retest) return row.status==='ready'?'Retest · Pass · confirm separately':'Retest · review separately';
  return row.status==='ready'?'Ready · Pass':'Review';
}
export const noBreakdown='No breakdown / flashover / arc-over';
function phaseLabel(raw:string,metric:string) {
  const stage=raw.replace(/^item\s*\/\s*process\s*[:：]\s*/i,'').trim();
  if (metric==='llcr' || metric==='cr') {
    const suffix=' '+metric;
    return stage.toLowerCase().endsWith(suffix)?stage.slice(0,-suffix.length):stage;
  }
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
  if (isResistance(row)) return <ResistanceReadings row={row} records={records}/>;
  return <div className="c6m-readings" tabIndex={0} role="region" aria-label="Source measurements"><table aria-label={'Measurements at '+address(row)}>
    <thead><tr><th scope="col">Sample / point</th><th scope="col">Source cell</th><th scope="col">Raw reading</th><th scope="col">Converted</th><th scope="col">Condition and source</th></tr></thead>
    <tbody>{records.map((r,i)=><tr key={i}><td>{r.sample_id} / {r.pair}</td><td>{r.source_cells.value}</td>
      <td>{r.raw_value} {r.source_unit}</td><td>{r.value==null?'—':(r.comparator ?? '')+r.value+' '+r.unit}</td>
      <td>{r.raw_condition} {Object.entries(r.source_cells).filter(([key,v])=>key!=='value' && v)
        .map(([key,v])=>key+' '+v).join(', ')}</td></tr>)}</tbody>
  </table></div>;
}

function SampleAllocation({row,props}:{row:Block;props:Props}) {
  const {data,visible,edits,change,checking,locked}=props;
  const value=edits.get(row.id) ?? row;
  if (!row.allocations?.length || value.excluded || !value.target_id || value.target_id!==row.target_id) return null;

  // The Matrix order includes step suffixes. Never infer sequence from workbook positions.
  const index=data.targets.findIndex(t=>t.id===row.target_id);
  const later=new Map(data.targets.slice(index+1).map(t=>[t.id,t.step_token]));
  const shareable=index>=0 && row.scope_key && !row.retest && row.allocation &&
    row.allocation===value.allocation && row.specimens.length>0;
  const matches=shareable?visible.filter(r=>{
    const current=edits.get(r.id) ?? r;
    return r.scope_key===row.scope_key && later.has(r.target_id) && current.target_id===r.target_id &&
      !r.retest && !current.excluded && !current.allocation && !current.specimens?.length && r.status!=='confirmed';
  }):[];
  return <div className="c6m-allocation">
    <span>Measured · {row.sample_ids.join(', ') || '—'}</span>
    {row.status!=='confirmed' && <label>Sample allocation
      <select value={value.allocation || 0} disabled={locked} onChange={e=>{
        const allocation=Number(e.target.value);
        change([row],{allocation,specimens:allocation?row.sample_ids:[],verify_scope:false});
      }}>
        <option value="0">Choose a part</option>
        {row.allocations.map((count,i)=><option key={i} value={i+1}>
          Part {i+1} · {count} {count===1?'sample':'samples'}
        </option>)}
      </select>
    </label>}
    {matches.length>0 && <>
      <ActionButton icon="copy" size="compact" disabled={locked || checking}
        onClick={()=>change(matches,{allocation:row.allocation,specimens:row.specimens,verify_scope:false})}>
        Apply allocation to {matches.length} later {matches.length===1?'step':'steps'}
      </ActionButton>
      <small>Visible steps · {matches.map(r=>later.get(r.target_id)).join(', ')}</small>
    </>}
  </div>;
}

function Details({row,target,props}:{row:Block;target?:Target;props:Props}) {
  const {data,locked,canConfirm,confirm,change,edits,checking}=props;
  const patch=(p:Partial<Choice>)=>change([row],p);
  const value=edits.get(row.id) ?? row;
  const candidates=data.targets.filter(t=>row.choices.includes(t.id) || t.id===value.target_id);
  const facts=Object.entries(row.facts ?? {});
  const clearScope:Partial<Choice>={allocation:0,specimens:[],verify_scope:false,observation:'',reason:''};
  const resistance=isResistance(row);
  const initialNeeded=props.initialChecks.has(row.id);
  const pending=(checking || props.checkFailed) && edits.has(row.id);
  const matched=value.target_id===row.target_id;
  const [readings,showReadings]=useState<'initial'|'open'|'closed'>('initial');
  const panel=useRef<HTMLDivElement>(null);
  useLayoutEffect(()=>{
    if (!resistance) return;
    const grid=panel.current?.closest('.c6m-scroll');
    const active=panel.current?.closest('tr')?.previousElementSibling;
    if (grid && active) {
      const top=active.getBoundingClientRect().top-grid.getBoundingClientRect().top;
      grid.scrollTop+=top-(grid.querySelector('thead')?.clientHeight ?? 0);
    }
  },[resistance,row.id]);
  return <div className="c6m-detail" ref={panel}>
    {!resistance && row.stage && <div>Source stage · {row.stage}</div>}
    {target && <div><strong>{target.test_item}</strong> · {target.description} · {target.samples} samples
      <div>Requirement · {target.requirement}</div>
      {target.sample_note && <div>Sample note · {target.sample_note}</div>}
      {target.method && <div>Method · {target.method}</div>}
      {target.pairs?.length ? <div>Matrix pairs · {target.pairs.join(' · ')}</div>:null}
      {target.condition && <div>Condition · {target.condition}</div>}</div>}
    {matched && (row.word_result || row.word_comment) && <div>Original Word · {row.word_result} · {row.word_comment}</div>}
    {matched && (row.draft_result || row.draft_comment) && <div>Draft v{row.draft_version} · {row.draft_result} · {row.draft_comment}</div>}
    {facts.length>0 && <details className="c6m-facts">
      <summary>Source details</summary>
      <div>{facts.map(([cell,text])=><span key={cell}>{cell} · {text}</span>)}</div>
    </details>}
    {row.status!=='confirmed' && <fieldset disabled={locked}>
      <label>Map to
        <select value={value.target_id} disabled={value.excluded}
          onChange={e=>patch({target_id:e.target.value,...clearScope})}>
          <option value="">Unassigned</option>
          {candidates.map(t=><option key={t.id} value={t.id}>
            {targetName(t)} · {t.test_item} · {t.description}
          </option>)}
        </select>
      </label>
      {(row.can_exclude!==false || value.excluded) && <label>
        <input type="checkbox" checked={!!value.excluded} onChange={e=>patch({
          excluded:e.target.checked,...clearScope,
        })}/>Exclude this block
      </label>}
      <SampleAllocation row={row} props={props}/>
      {!value.excluded && (row.needs_scope || value.verify_scope) && <label>
        <input type="checkbox" checked={value.verify_scope} disabled={!!row.allocations?.length && !value.allocation}
          onChange={e=>patch({verify_scope:e.target.checked})}/>
        I verified sample coverage and test conditions
      </label>}
      {!value.excluded && row.metric==='dwv' && <label>DWV observation
        <select value={value.observation} onChange={e=>patch({observation:e.target.value as Choice['observation']})}>
          <option value="">Not recorded</option><option value="no_breakdown">{noBreakdown}</option>
          <option value="breakdown">Breakdown / flashover / arc-over observed</option>
        </select>
      </label>}
      <label className="c6m-reason">Reason
        <input maxLength={4096} value={value.reason} placeholder={row.retest?'Why this retest applies':'Mapping, exclusion or failure'}
          onChange={e=>patch({reason:e.target.value})}/>
      </label>
      {!initialNeeded && row.retest && row.status==='ready' && row.suggested==='pass' && !value.excluded &&
        <ActionButton icon="edit" size="compact" disabled={!canConfirm || !value.reason.trim()}
          onClick={()=>confirm([row.id])}>Confirm retest · {target?targetName(target):address(row)}</ActionButton>}
      {!initialNeeded && row.status==='fail' && !value.excluded &&
        <ActionButton icon="edit" size="compact" variant="risk" disabled={!canConfirm || !value.reason.trim()}
          onClick={()=>confirm([row.id])}>Confirm Fail · {target?targetName(target):address(row)}</ActionButton>}
    </fieldset>}
    {row.status==='confirmed' && <>
      <div title={row.confirmed_at}>{confirmation(row)}</div>
      <SampleAllocation row={row} props={props}/>
    </>}
    {matched && row.notes.map((note,i)=><div key={i}>{note}</div>)}
    {resistance && !pending && !value.excluded && matched && <ResistancePreview row={row} expected={target?.expected_points}/>}
    {resistance && row.count>0 && <ActionButton size="compact" icon="sheet" className="c6m-view"
      aria-expanded={readings==='open'} onClick={()=>showReadings(readings==='open'?'closed':'open')}>
      {readings==='open'?'Hide readings':'View readings'} · {row.count}
    </ActionButton>}
    {(!resistance || readings!=='initial') && <div hidden={readings==='closed'}>
      <Readings data={data} row={row} key={row.id}/>
    </div>}
  </div>;
}

export function MeasurementTable(props:Props) {
  const {data,visible,checking,edits}=props;
  const [expanded,expand]=useState('');
  const targets=new Map(data.targets.map(t=>[t.id,t]));
  const sources=new Map(data.sources.map(s=>[s.id,s]));
  const singleSource=data.sources.filter(s=>s.current).length===1;
  return <div className="c6m-scroll" role="region" aria-label="Measurement review" tabIndex={0}>
    <table aria-label="Measurement review table"><thead><tr>
      <th scope="col">Source</th><th scope="col">Test / phase</th><th scope="col">Group · Step</th><th scope="col">Result / requirement</th><th scope="col">State</th><th scope="col">Details</th>
    </tr></thead>
    <tbody>{visible.map(row=>{
      const value=edits.get(row.id) ?? row;
      const target=targets.get(value.target_id);
      const matched=value.target_id===row.target_id;
      const initial=props.initialChecks.get(row.id);
      const waiting=initial && row.status==='ready';
      const checkingEdits=(checking || props.checkFailed) && edits.has(row.id);
      const source=sources.get(row.source_id);
      const observations=Object.entries(row.breakdown_sources ?? {});
      const phase=phaseLabel(row.stage,row.metric);
      const open=expanded===row.id;
      const issues=!open && isResistance(row)?row.issues.slice(0,1):row.issues;
      return <Fragment key={row.id}>
        <tr className={open?'c6m-active':''}>
          <td><span className="c6m-anchor">{row.metric.toUpperCase()} · {target?targetName(target):'Unmapped'}</span>
            {singleSource && source?.current ? <>{address(row)}<small>{row.count} readings</small></> :
            <>{source?.name} · v{source?.version}<small>{address(row)} · {row.count} readings</small></>}</td>
          <td><strong>{row.metric.toUpperCase()}</strong>{phase && ' · '+phase}<small>{groupLabel(row)}</small></td>
          <td>{target?targetName(target):'Unmapped'}<small>{target?.description}</small>
            {row.needs_scope && target && <small>{target.samples} samples · {target.condition}</small>}
            {!!value.allocation && <small>Part {value.allocation} · {value.specimens.join(', ')}</small>}</td>
          <td><span className="c6m-summary">{matched && row.summary || '—'}</span><small>{target?.requirement}</small>
            {observations.map(([cell,entry])=><small key={cell}>Source · {row.sheet_name}!{cell} · {entry.raw}</small>)}
            {value.observation && <small>Observation · {value.observation==='no_breakdown'?noBreakdown:'Breakdown / flashover / arc-over observed'}</small>}
          </td>
          <td><strong data-state={checkingEdits || waiting?'review':row.status==='confirmed' && row.suggested==='fail'?'fail':
            row.retest && row.status==='ready'?'review':row.status}>{checkingEdits?(checking?'Checking…':'Review needed'):waiting?'Initial required':status(row)}</strong>
            {matched && initial && <small className="c6m-issue">{initial}</small>}
            {matched && row.limit_warning && <small className="c6m-risk">{row.limit_warning}</small>}
            {value.reason && row.needs_mapping_reason && <small>{value.reason}</small>}
            {row.verify_scope && value.verify_scope && <small>Scope verified</small>}
            {matched && issues.length>0 && <div className={issues.length>2?'c6m-issues':undefined}>
              {issues.map((issue,i)=><small className="c6m-issue" key={i}>{issue}</small>)}
            </div>}
            {matched && issues.length<row.issues.length && <small className="c6m-issue">+{row.issues.length-issues.length} more</small>}</td>
          <td><ActionButton icon={open?'close':'list'} size="compact" aria-expanded={open}
            aria-label={(open?'Close ':'Review ')+row.metric.toUpperCase()+' · '+address(row)+' · '+source?.name+' v'+source?.version} onClick={()=>expand(open?'':row.id)}>
            {open?'Close':'Review'}</ActionButton></td>
        </tr>
        {open && <tr><td colSpan={6}><Details row={row} target={target} props={props}/></td></tr>}
      </Fragment>;
    })}</tbody></table>
  </div>;
}
