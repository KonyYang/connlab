import {useLayoutEffect,useMemo,useRef,useState} from 'react';
import type {ForceReading,MeasurementBlock,MeasurementChoice} from '../../api/measurementImport';
import {ActionBar,IconButton,SearchField} from '../../components/common/Actions';
import {directionLabel} from './ForceMeasurements';
import {holdLabels} from './forceChoices';

type Props={records:ForceReading[];row:MeasurementBlock;value:MeasurementChoice;current:boolean};
const pageSize=30;
const locator=(sheet:string,cell:string)=>!cell?'—':cell.includes('!')?cell:sheet+'!'+cell;

function entry(r:ForceReading,value:MeasurementChoice,violations:Set<string>) {
  const sn=r.sample_id || (value.sample_map && Object.hasOwn(value.sample_map,r.curve)?value.sample_map[r.curve]:'');
  const candidates=r.end!==undefined || r.end1!==undefined;
  const field=candidates && value.hold_field;
  const source=locator(r.sheet_name,field?r.source_cells[field]:r.source_cells.value);
  const outside=(!candidates || !!field) && violations.has(source);
  const measured=field?r[field]:r.value;
  return {r,sn,source,outside,missing:r.missing || measured==null || measured==='',candidates,field};
}

function RawRow({item}:{item:ReturnType<typeof entry>}) {
  const {r,sn,source,outside,missing,candidates,field}=item;
  const details=[r.duration_s && r.duration_s+' s',r.observation,r.peak && 'Peak '+r.peak+' '+r.unit,
    r.displacement && 'Displacement '+r.displacement+' mm'].filter(Boolean);
  return <tr>
    <td>{directionLabel(r.direction)}</td>
    <td>{sn || '—'}{sn && !r.sample_id && <small>Assigned SN</small>}
      {r.curve && <small>Curve {r.curve}</small>}</td>
    <td>{[r.colour,r.part,r.position].filter(Boolean).join(' · ') || '—'}</td>
    <td>{candidates?(['end','end1'] as const).map(key=><div key={key}>
      <small>{holdLabels[key]}</small>{r[key]?r[key]+' '+r.unit:'—'}
    </div>):<span className="c6m-summary">{r.raw_value?r.raw_value+' '+r.unit:'—'}</span>}
      {missing && <small className="c6m-issue">Missing or invalid</small>}
      {outside && <small className="c6m-risk">Outside limit</small>}</td>
    <td>{details.join(' · ') || '—'}</td>
    <td>{r.source_name && <small>{r.source_name}</small>}
      {field && <strong>Selected · {holdLabels[field]}</strong>}
      <div>{candidates && !field?r.sheet_name:source}</div></td>
  </tr>;
}

export function ForceReadings({records,row,value,current}:Props) {
  const [query,find]=useState('');
  const [direction,select]=useState('');
  const [exceptions,restrict]=useState(false);
  const [page,show]=useState(0);
  const grid=useRef<HTMLDivElement>(null);
  const directions=useMemo(()=>[...new Set(records.map(r=>r.direction))],[records]);
  const matches=useMemo(()=>{
    const term=query.trim().toLowerCase();
    const violations=new Set(current?row.force_violations:[]);
    return records.filter(r=>!direction || r.direction===direction)
      .map(r=>entry(r,value,violations)).filter(({r,sn,source,outside,missing})=>
        (!exceptions || missing || outside) && (!term ||
          [sn,r.colour,r.part,r.position,r.curve,r.source_name,source].some(s=>s?.toLowerCase().includes(term))));
  },[records,direction,value,current,row.force_violations,exceptions,query]);
  const start=Math.min(page,Math.max(0,Math.ceil(matches.length/pageSize)-1))*pageSize;
  const end=Math.min(start+pageSize,matches.length);
  useLayoutEffect(()=>{if (grid.current) grid.current.scrollTop=0;},[direction,query,exceptions,start]);
  return <div className="c6m-inspect">
    <ActionBar label="Browse force readings">
      {directions.length>1 && <select className="cl-select" aria-label="Reading direction" value={direction}
        onChange={e=>{select(e.target.value);show(0);}}>
        <option value="">All directions</option>
        {directions.map(d=><option key={d} value={d}>{directionLabel(d)}</option>)}
      </select>}
      <SearchField label="Find readings" placeholder="SN, colour, part or curve" value={query}
        onChange={e=>{find(e.target.value);show(0);}}/>
      <label><input type="checkbox" checked={exceptions} onChange={e=>{restrict(e.target.checked);show(0);}}/>
        Exceptions only</label>
      <span aria-live="polite">{matches.length?start+1+'–'+end+' of '+matches.length:'No matching readings'}</span>
      {matches.length>pageSize && <>
        <IconButton icon="arrow-left" label="Previous readings" disabled={!start} onClick={()=>show(start/pageSize-1)}/>
        <IconButton icon="arrow-right" label="Next readings" disabled={end>=matches.length} onClick={()=>show(start/pageSize+1)}/>
      </>}
    </ActionBar>
    {!!matches.length && <div ref={grid} className="c6m-readings" tabIndex={0} role="region" aria-label="Source measurements">
      <table aria-label={'Measurements at '+row.sheet_name+'!'+row.anchor}>
        <thead><tr>
          {['Direction','SN / curve','Colour / part / position','Raw reading','Duration / observation','Source'].map(label=>
            <th key={label} scope="col">{label}</th>)}
        </tr></thead>
        <tbody>{matches.slice(start,end).map((item,i)=><RawRow key={start+i} item={item}/>)}</tbody>
      </table>
    </div>}
  </div>;
}
