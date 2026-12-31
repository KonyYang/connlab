import {useLayoutEffect, useMemo, useRef, useState} from 'react';
import type {MeasurementBlock, Reading, ResistanceStatistic} from '../../api/measurementImport';
import {ActionBar, IconButton, SearchField} from '../../components/common/Actions';

export const isResistance=(row:MeasurementBlock)=>row.metric==='llcr' || row.metric==='cr';

const quantity=(kind?:string)=>kind==='voltage_drop'?'Voltage drop':
  kind==='absolute'?'R':kind==='delta' || kind==='delta_from_absolute'?'ΔR':kind;
const displayed=(value?:string|null,unit='')=>value==null || value===''?'—':[value,unit].filter(Boolean).join(' ');

const measures=['min','max','average','stdev'] as const;
function StatisticComparison({statistics}:{statistics:ResistanceStatistic[]}) {
  if (!statistics.some(s=>s.values || s.recorded)) return null;
  return <details className="c6m-compare">
    <summary>Compare workbook statistics</summary>
    <div className="c6m-stats" tabIndex={0} role="region" aria-label="Statistics comparison">
      <table aria-label="Workbook statistics">
        <thead><tr>{['Category','Statistic','Workbook','Recalculated'].map(label=>
          <th scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody>{statistics.flatMap((s,index)=>measures.map(key=><tr key={index+key}>
          <td>{s.category} · {quantity(s.quantity)} · {s.unit}</td><td>{key}</td>
          <td>{displayed(s.recorded?.[key])}</td><td>{displayed(s.values?.[key])}</td>
        </tr>))}</tbody>
      </table>
    </div>
  </details>;
}

export function ResistancePreview({row,expected}:{row:MeasurementBlock;expected?:Record<string,string[]>}) {
  const points=Object.entries(row.expected_points ?? expected ?? {});
  const statistics=row.statistics ?? [];
  return <>
    {points.length>0 && <details className="c6m-facts">
      <summary>Matrix points · {points.map(([label,list])=>label+' ('+list.length+')').join(' · ')}</summary>
      <div>{points.map(([label,list])=><span key={label}>{label} · {list.join(' · ')}</span>)}</div>
    </details>}
    <div className="c6m-preview">
      <strong>Section 6 preview</strong>
      <span>{row.preview || row.summary || 'Check the source and mapping.'}</span>
    </div>
    {statistics.length>0 && <div className="c6m-stats" tabIndex={0} role="region" aria-label="Appendix preview">
      <table aria-label="Appendix statistics">
        <caption>Appendix preview · Sample stdev · Limits use unrounded readings</caption>
        <thead><tr>
          {['Category','Quantity','Count','Min','Max','Average','Stdev','Summary source'].map(label=>
            <th key={label} scope="col">{label}</th>)}
        </tr></thead>
        <tbody>{statistics.map((s,index)=><tr key={index}>
          <td>{s.category || '—'}</td><td>{quantity(s.quantity)} · {s.unit}</td><td>{s.count}</td>
          <td>{displayed(s.min)}</td><td>{displayed(s.max)}</td><td>{displayed(s.average)}</td>
          <td>{displayed(s.stdev)}</td><td>{s.source || '—'}</td>
        </tr>)}</tbody>
      </table>
    </div>}
    <StatisticComparison statistics={statistics}/>
  </>;
}

const pageSize=30;
const locator=(row:MeasurementBlock,r:Reading)=>{
  const cell=r.source_cells.value;
  return !cell?'—':cell.includes('!')?cell:(r.sheet_name || row.sheet_name)+'!'+cell;
};

const longDecimal=(value?:string|null)=>!!value && /^-?\d+\.\d{10,}$/.test(value);
// Avoid rounding a threshold in the browser. Only derived values may be abbreviated.
function calculated(value:string|null|undefined,unit:string,full:boolean) {
  if (!value || full || !longDecimal(value)) return displayed(value,unit);
  return <span title={displayed(value,unit)}>{value.slice(0,value.indexOf('.')+9)}… {unit}</span>;
}

function Calculation({r,cr,full}:{r:Reading;cr:boolean;full:boolean}) {
  const cells=r.source_cells;
  return cr?<>
    <td>{displayed(r.specified_current_a,'A')}{r.current_source==='specified' && <small>{cells.current}</small>}</td>
    <td>{r.current_source==='template'?<span className="c6m-issue">Template · {displayed(r.current_a,'A')}</span>:
      r.current_source==='specified'?'—':displayed(r.current_a,'A')}
      {r.current_source!=='specified' && <small>{cells.current}</small>}</td>
  </>:<>
    <td>{calculated(r.bulk_value,r.source_unit,full)}<small>{cells.bulk}</small></td>
    <td>{calculated(r.corrected_value,r.unit,full)}</td>
    <td>{calculated(r.baseline,r.unit,full)}<small>{cells.baseline}</small></td>
  </>;
}

export function ResistanceReadings({row,records}:{row:MeasurementBlock;records:Reading[]}) {
  const [category,select]=useState('');
  const [query,find]=useState('');
  const [page,show]=useState(0);
  const [full,precision]=useState(false);
  const long=useMemo(()=>records.some(r=>[r.bulk_value,r.corrected_value,r.baseline,r.value].some(longDecimal)),[records]);
  const cr=row.metric==='cr';
  const drop=cr && row.statistics?.some(s=>s.quantity==='voltage_drop');
  const columns=['Category','Sample / point','Source cell',drop?'Voltage used':cr?'Raw reading':'Raw R',
    ...(cr?['Specified I','Measured I']:['Bulk R','Corrected R','Initial R']),drop?'Derived R':'Value used'];
  const categories=useMemo(()=>[...new Set(records.map(r=>r.category).filter(Boolean))],[records]);
  const matches=useMemo(()=>{
    const term=query.trim().toLowerCase();
    return records.filter(r=>(!category || r.category===category) && (!term ||
      [r.sample_id,r.pair,locator(row,r),...Object.values(r.source_cells)].some(v=>String(v ?? '').toLowerCase().includes(term))));
  },[category,query,records,row]);
  const grid=useRef<HTMLDivElement>(null);
  useLayoutEffect(()=>{if (grid.current) grid.current.scrollTop=0;},[category,query,page]);
  const start=page*pageSize;
  const end=Math.min(start+pageSize,matches.length);
  return <div className="c6m-inspect">
    <ActionBar label="Browse source readings">
      {categories.length>1 && <select className="cl-select" aria-label="Reading category" value={category}
        onChange={e=>{select(e.target.value);show(0);}}>
        <option value="">All categories</option>{categories.map(c=><option key={c}>{c}</option>)}
      </select>}
      <SearchField label="Find readings" placeholder="Sample, point or cell" value={query}
        onChange={e=>{find(e.target.value);show(0);}}/>
      {long && <label><input type="checkbox" checked={full} onChange={e=>precision(e.target.checked)}/>Full precision</label>}
      <span aria-live="polite">{matches.length?start+1+'–'+end+' of '+matches.length:'No matching readings'}</span>
      {matches.length>pageSize && <>
        <IconButton icon="arrow-left" label="Previous readings" disabled={!start} onClick={()=>show(page-1)}/>
        <IconButton icon="arrow-right" label="Next readings" disabled={end>=matches.length} onClick={()=>show(page+1)}/>
      </>}
    </ActionBar>
    {matches.length>0 && <div ref={grid} className="c6m-readings" tabIndex={0} role="region" aria-label="Source measurements">
      <table aria-label={'Measurements at '+row.sheet_name+'!'+row.anchor}>
        <thead><tr>{columns.map(label=><th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{matches.slice(start,end).map((r,i)=><tr key={start+i}>
          <td>{r.category || '—'}</td>
          <td>{r.sample_id || '—'} / {r.pair || '—'}
            <small>{[r.source_cells.sample,r.source_cells.pair].filter(Boolean).join(' · ')}</small></td>
          <td>{locator(row,r)}</td>
          <td>{displayed(r.raw_value,r.source_unit)}
            {cr && r.bulk_value!=null && <small>Bulk · {calculated(r.bulk_value,r.source_unit,full)} · {r.source_cells.bulk}</small>}</td>
          <Calculation cr={cr} r={r} full={full}/>
          <td>{quantity(r.quantity)} {calculated(r.value,r.unit,full)}<small>{r.source_cells.quantity}</small></td>
        </tr>)}</tbody>
      </table>
    </div>}
  </div>;
}
