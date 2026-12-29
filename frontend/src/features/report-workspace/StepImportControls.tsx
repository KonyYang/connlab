import {useRef} from 'react';
import type {ReportMatrixStep} from '../../api/reportAuthoring';
import {useImportStep} from './ReportStepTools';

export function PriorMeasurements({entries}:{entries:string[]}) {
  return entries.length ? <div role="alert">The evidence or destination changed. Earlier entries are for reference only.
    <ul>{[...new Set(entries)].map(item=><li key={item}>{item}</li>)}</ul></div> : null;
}

export function WorkbookUpload({label,upload}:{label:string;upload:(file:File)=>void}) {
  const input=useRef<HTMLInputElement>(null);
  return <>
    <button type="button" onClick={()=>input.current?.click()}>{label}</button>
    <input aria-label={label} type="file" ref={input} hidden accept=".xlsx" onChange={event=>{
      const file=event.currentTarget.files?.[0];
      event.currentTarget.value='';
      if (file) upload(file);
    }}/>
  </>;
}

// Put the originating step within reach without resolving an ambiguous
// stage. Preserve the actual candidate indexes sent by the workbook reader.
export function WorkbookTargets({steps,candidates,value,label}:{
  steps:ReportMatrixStep[];candidates:ReportMatrixStep[];
  value:(step:ReportMatrixStep,index:number)=>string|number;label:(step:ReportMatrixStep)=>string;
}) {
  const pinned=useImportStep();
  const current=pinned===undefined ? undefined : steps[pinned];
  const options=candidates.map((step,index)=>({step,index}));
  const option=({step,index}:typeof options[number])=><option key={index} value={value(step,index)}>{label(step)}</option>;
  if (!current || options.length<2) return <>{options.map(option)}</>;
  const matches=options.filter(({step})=>step.group_id===current.group_id && step.row_id===current.row_id &&
    step.step_token===current.step_token);
  if (matches.length!==1) return <>{options.map(option)}</>;
  const others=options.filter(item=>item!==matches[0]).sort(({step:a},{step:b})=>
    a.group_label.localeCompare(b.group_label,'en',{numeric:true}) || a.step_token.localeCompare(b.step_token,'en',{numeric:true}));
  return <>
    <optgroup label="Current step">{matches.map(option)}</optgroup>
    <optgroup label="Other steps">{others.map(option)}</optgroup>
  </>;
}
