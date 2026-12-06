import {useRef,useState} from 'react';
import {UiIcon} from '../../components/common/UiIcon';
import {readDate,readRange,testerNames,testerSeparator,wordDate,wordRange} from './wordHeaderValues';

type TextInput={value:string;change:(text:string)=>void};

export function HeaderDate({value,change,range}:TextInput & {range:boolean}) {
  const [adjust,setAdjust]=useState(false);
  const dates=range?readRange(value):null;
  const date=range?null:readDate(value);
  const legacy=dates===null && date===null;
  const [wordText]=useState(legacy);
  if (wordText && !adjust) return <div className="report-header-field">
    <label>{range?'Dates tested':'Date of report'}<textarea value={value} onChange={event=>change(event.target.value)}/></label>
    <button type="button" className="report-editor-link" onClick={()=>setAdjust(true)}>Use {range?'a single test period':'a date picker'}</button>
  </div>;
  const [start,end]=dates ?? ['',''];
  return <>
    {legacy && <p>Choosing a date will replace the Word text “{value}”.{' '}
      <button type="button" className="report-editor-link" onClick={()=>setAdjust(false)}>Keep original text</button></p>}
    {range ? <>
      <label className="report-header-field"><span>Test start</span>
        <input type="date" value={start} max={end || undefined} onChange={e=>change(wordRange(e.target.value,end))}/></label>
      <label className="report-header-field"><span>Test end</span>
        <input type="date" value={end} min={start || undefined} onChange={e=>change(wordRange(start,e.target.value))}/></label>
    </> : <label className="report-header-field"><span>Date of report</span>
      <input type="date" value={date ?? ''} onChange={e=>change(wordDate(e.target.value))}/></label>}
  </>;
}

export function Testers({value,change,original}:TextInput & {original:string}) {
  const group=useRef<HTMLDivElement>(null);
  const rows=(text:string)=>{
    const names=testerNames(text);
    return names.length?names:[''];
  };
  const [names,setNames]=useState(()=>rows(value));
  function update(next:string[]) {
    setNames(next.length?next:['']);
    const clean=testerNames(next.join('\n'));
    change(JSON.stringify(clean)===JSON.stringify(testerNames(original)) ? original : clean.join(testerSeparator(original)));
  }
  function focusTester(index:number) {
    window.requestAnimationFrame(()=>group.current?.querySelectorAll('input')[index]?.focus());
  }
  return <div ref={group} className="report-header-testers" role="group" aria-label="Tested by"
    onBlur={e=>{if (!e.currentTarget.contains(e.relatedTarget)) setNames(rows(value));}}>
    <div className="report-header-heading">
      <strong>Tested by</strong>
      <button type="button" className="report-editor-link" onClick={()=>{
        const blank=names.findIndex(name=>!name.trim());
        if (blank===-1) setNames([...names,'']);
        focusTester(blank===-1?names.length:blank);
      }}>Add tester</button>
    </div>
    {names.map((name,i)=><div className="report-header-tester-row" key={i}>
      <input aria-label={'Tester '+(i+1)} value={name} placeholder="Tester name"
        onChange={e=>update(names.map((old,index)=>index===i?e.target.value:old))}/>
      {(names.length>1 || !!name.trim()) && <button type="button" className="report-editor-link report-header-remove"
        aria-label={'Remove tester '+(i+1)} title="Remove tester" onClick={()=>{
          update(names.filter((_,index)=>index!==i));
          focusTester(Math.max(0,Math.min(i,names.length-2)));
        }}><UiIcon name="trash" /></button>}
    </div>)}
  </div>;
}

export function PreparedTitle({value,change}:TextInput) {
  const titles=['Engineer','Technician'];
  const title=/^(?:\[To be (?:assigned|confirmed)\]|TBD)$/i.test(value.trim()) ? '' : value;
  const [other,setOther]=useState(!!title.trim() && !titles.includes(title));
  return <div className="report-header-field">
    <label><span>Prepared by title</span>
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
