import type {ForceStatistic, MeasurementBlock, MeasurementChoice} from '../../api/measurementImport';
import {holdLabels,partLabels} from './forceChoices';

const directions:Record<string,string>={
  mating:'Mating',unmating:'Withdrawal',retention:'Retention',hold:'Hold',pull:'Pull',
  torsion:'Torsion',polarisation:'Polarisation',
};
export const directionLabel=(name:string)=>Object.hasOwn(directions,name)?directions[name]:name;
export const forceLabel=(row:MeasurementBlock)=>row.directions?.map(directionLabel).join(' / ') ||
  (row.kind?directionLabel(row.kind):'Force');

function observationHint(row:MeasurementBlock) {
  if (row.kind==='polarisation') return 'Force, time, voltage and engagement observed';
  if (row.kind==='torsion') return 'Applied torque and observed condition';
  if (row.kind==='pull') return 'Applied load and observed condition';
  if (row.kind==='hold' || row.directions?.includes('hold')) return 'Hold time and observed condition';
  return 'Describe what you observed';
}

type InputProps={row:MeasurementBlock;value:MeasurementChoice;patch:(edit:Partial<MeasurementChoice>)=>void};
export function ForceInputs({row,value,patch}:InputProps) {
  const samples=value.sample_map ?? {};
  const curves=[...new Set([...(row.curves ?? []),...Object.keys(samples)])];
  function assign(curve:string,sn:string) {
    const next={...samples,[curve]:sn};
    if (!sn) delete next[curve];
    patch({sample_map:next,allocation:0,specimens:[],verify_scope:false});
  }
  return <>
    {!!curves.length && <div className="c6m-curves">
      {curves.map(curve=><label key={curve}>Curve {curve}
        <input aria-label={'SN for curve '+curve} placeholder="SN" maxLength={256}
          value={Object.hasOwn(samples,curve)?samples[curve]:''} onChange={e=>assign(curve,e.target.value)}/>
      </label>)}
    </div>}
    {(row.needs_button || value.button) && <label>Button state
      <select value={value.button ?? ''} onChange={e=>patch({button:e.target.value as MeasurementChoice['button'],verify_scope:false})}>
        <option value="">Not recorded</option><option value="pressed">Pressed</option><option value="released">Released</option>
      </select>
    </label>}
    {(row.needs_magnitude || value.magnitude) && <label>
      <input type="checkbox" checked={!!value.magnitude} onChange={e=>patch({magnitude:e.target.checked})}/>
      Use magnitude for negative withdrawal readings
    </label>}
    {(row.needs_assignment || value.part_assignment) && <label>Peak / hold ends
      <select value={value.part_assignment ?? ''} onChange={e=>patch({
        part_assignment:e.target.value as MeasurementChoice['part_assignment'],verify_scope:false,
      })}>
        <option value="">Choose ends</option><option value="peak_board">{partLabels.peak_board}</option>
        <option value="peak_cable">{partLabels.peak_cable}</option>
      </select>
    </label>}
    {row.needs_hold_field && <label>Hold reading
      <select value={value.hold_field ?? ''} onChange={e=>patch({
        hold_field:e.target.value as MeasurementChoice['hold_field'],verify_scope:false,
      })}>
        <option value="">Choose a field</option><option value="end">{holdLabels.end}</option>
        <option value="end1">{holdLabels.end1}</option>
      </select>
    </label>}
    {(row.needs_force_observation || value.force_observation) && <label className="c6m-observation">Actual observation
      <input maxLength={4096} value={value.force_observation ?? ''} placeholder={observationHint(row)}
        onChange={e=>patch({force_observation:e.target.value})}/>
    </label>}
  </>;
}

// Only descriptive statistics use a shortened display. Keep the exact server text
// available to touch and keyboard users and never round limits or extrema.
function descriptiveValue(raw:string|null) {
  if (!raw || raw.length<=9) return raw || '—';
  const value=Number(raw);
  if (!Number.isFinite(value) || value===0) return raw;
  return <details>
    <summary title={raw}>≈{Number(value.toPrecision(6))}</summary>
    <span>{raw}</span>
  </details>;
}

function limit({comparison,limit,unit}:ForceStatistic) {
  if (limit==null || limit==='' || !comparison) return '—';
  const operator=comparison==='<='?'≤':comparison==='>='?'≥':comparison;
  return [operator,limit,unit].join(' ');
}

// The review supplies both the report wording and the unrounded comparisons.
// A compact summary is not a substitute for missing report text.
export function ForcePreview({row}:{row:MeasurementBlock}) {
  const statistics=row.force_summary ?? [];
  return <>
    {row.preview && <div className="c6m-preview">
      <strong>Section 6 preview</strong>
      <span>{row.preview}</span>
    </div>}
    {!!statistics.length && <div className="c6m-stats c6m-force-stats" tabIndex={0} role="region" aria-label="Force by direction">
      <table aria-label="Force statistics">
        <thead><tr>
          {['Direction','Unit','Count','Min','Max','Average','Stdev','Requirement','Outcome','Source'].map(label=>
            <th key={label} scope="col">{label}</th>)}
        </tr></thead>
        <tbody>{statistics.map((s,index)=><tr key={index}>
          <td>{directionLabel(s.direction)}</td><td>{s.unit || '—'}</td><td>{s.count}</td>
          <td>{s.min || '—'}</td><td>{s.max || '—'}</td><td>{descriptiveValue(s.average)}</td><td>{descriptiveValue(s.stdev)}</td>
          <td>{limit(s)}</td>
          <td><strong data-state={s.outcome==='pending'?'review':s.outcome}>
            {s.outcome==='pass'?'Pass':s.outcome==='fail'?'Fail':'Pending'}
          </strong></td>
          <td>{s.locator || '—'}</td>
        </tr>)}</tbody>
      </table>
    </div>}
  </>;
}
