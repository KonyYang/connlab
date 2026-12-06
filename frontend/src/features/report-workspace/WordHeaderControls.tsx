import {useRef,useState} from 'react';
import {UiIcon} from '../../components/common/UiIcon';
import {readDate,readPeriods,wordDate,wordRange,type TestPeriod} from './wordHeaderValues';

type TextInput={value:string;change:(text:string)=>void};

export function HeaderDate({value,change,range,original}:TextInput & {range:boolean;original:string}) {
  const [adjust,setAdjust]=useState(false);
  const periods=range?readPeriods(value):null;
  const date=range?null:readDate(value);
  const legacy=periods===null && date===null;
  const [wordText]=useState(legacy);
  return <div className={range?'report-header-periods':'report-header-field'}>
    {wordText && !adjust ? <>
      <label>{range?'Dates tested':'Date of report'}<textarea value={value} onChange={event=>change(event.target.value)}/></label>
      <button type="button" className="report-editor-link" onClick={()=>setAdjust(true)}>Use {range?'date pickers':'a date picker'}</button>
    </> : <>
      {legacy && <p>Choosing a date will replace the Word text “{value}”.{' '}
        <button type="button" className="report-editor-link" onClick={()=>setAdjust(false)}>Keep original text</button></p>}
      {range ? <PeriodRows periods={periods ?? [['','']]} original={original} change={change}/> :
        <label className="report-header-field"><span>Date of report</span>
          <input type="date" value={date ?? ''} onChange={e=>change(wordDate(e.target.value))}/></label>}
    </>}
  </div>;
}

function PeriodRows({periods,original,change}:{periods:TestPeriod[];original:string;change:(text:string)=>void}) {
  const group=useRef<HTMLDivElement>(null);
  // An unused extra row is only a UI affordance. As soon as either date is entered,
  // persist the partial pair through the same draft path as every other Word edit.
  const [adding,setAdding]=useState(false);
  const rows:TestPeriod[]=adding?[...periods,['','']]:periods;
  function focusDate(index:number,side=0) {
    window.requestAnimationFrame(()=>group.current?.querySelectorAll('input')[index*2+side]?.focus());
  }
  function add() {
    const incomplete=rows.findIndex(([start,end])=>!start || !end);
    if (incomplete!==-1) {
      focusDate(incomplete,rows[incomplete][0]?1:0);
      return;
    }
    setAdding(true);
    focusDate(rows.length);
  }
  function write(next:TestPeriod[]) {
    const unchanged=JSON.stringify(next)===JSON.stringify(readPeriods(original));
    change(unchanged?original:next.map(([start,end])=>wordRange(start,end)).join('\n'));
  }
  function edit(index:number,period:TestPeriod) {
    const next=periods.slice();
    next[index]=period;
    if (index===periods.length) setAdding(false);
    write(next);
  }
  function remove(index:number) {
    setAdding(false);
    const next=periods.filter((_,i)=>i!==index);
    if (index<periods.length) write(next.length?next:[['','']]);
    focusDate(Math.max(0,Math.min(index,next.length-1)));
  }
  return <div ref={group} className="report-header-period-list">
    {rows.map(([start,end],index)=><div className="report-header-period" key={index}>
      <label className="report-header-field"><span>Test start{index?' '+(index+1):''}</span>
        <input type="date" value={start} max={end || undefined} onChange={e=>edit(index,[e.target.value,end])}/></label>
      <label className="report-header-field"><span>Test end{index?' '+(index+1):''}</span>
        <input type="date" value={end} min={start || undefined} onChange={e=>edit(index,[start,e.target.value])}/></label>
      {rows.length>1 && <button type="button" className="report-editor-link report-header-remove"
        aria-label={'Remove test period '+(index+1)} title="Remove test period" onClick={()=>remove(index)}>
        <UiIcon name="trash"/>
      </button>}
    </div>)}
    <button type="button" className="report-editor-link" onClick={add}>Add test period</button>
  </div>;
}

export function RoleTitleLabel({role}:{role:'Prepared by'|'Approved by'}) {
  return <span className="report-header-role-title">
    <span className="report-header-role-prefix">{role} </span>title
  </span>;
}

export function PreparedTitle({value,change}:TextInput) {
  const titles=['Engineer','Technician'];
  const title=/^(?:\[To be (?:assigned|confirmed)\]|TBD)$/i.test(value.trim()) ? '' : value;
  const [other,setOther]=useState(!!title.trim() && !titles.includes(title));
  return <div className="report-header-field">
    <label><RoleTitleLabel role="Prepared by"/>
      <select value={other?'Other':title} onChange={e=>{
        const selected=e.target.value;
        setOther(selected==='Other');
        if (selected!=='Other') change(selected);
      }}>
        <option value="">Choose title</option>
        {[...titles,'Other'].map(title=><option key={title}>{title}</option>)}
      </select>
    </label>
    {other && <input aria-label="Other prepared title" value={title} onChange={e=>change(e.target.value)}/>}
  </div>;
}
