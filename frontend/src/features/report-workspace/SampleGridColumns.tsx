import { useState } from 'react';
import { ActionBar, ActionButton, IconButton } from '../../components/common/Actions';
import { addColumn, columnChange, moveColumn, presets, required, sampleLabels, type Sheet } from './sampleGridModel';

type Props = {
  sheet:Sheet; current:number; select:(index:number)=>void; close:()=>void;
  commit:(next:Sheet)=>void;
};

export function SampleGridColumns({sheet,current,select,close,commit}:Props) {
  const {columns} = sheet;
  const [name,setName] = useState('');
  const [confirm,setConfirm] = useState('');
  const [error,setError] = useState('');
  const active = columns[current];
  function move(to:number|null) {
    if (to === null && confirm !== active.id && sheet.lines.some(row=>row.cells[current])) {
      setConfirm(active.id);
      return;
    }
    commit(moveColumn(sheet,current,to));
    setConfirm('');
    select(to ?? Math.min(current,columns.length-2));
  }
  function add() {
    const label=name.trim();
    if (!label) return;
    if (sampleLabels(sheet).includes(label.toLowerCase())) {
      setError('This heading already exists. Enable its checkbox or enter a different name.');
      return;
    }
    commit(addColumn(sheet,label));
    setName(''); setError(''); select(columns.length);
  }
  return <div className="sg-options" role="group" aria-label="Word columns">
    <ActionBar label="Show columns in Word">
      <strong>Columns in Word</strong>
      {columns.map((c,index)=><label key={c.id}>
        <input type="checkbox" checked={!c.hidden} disabled={required(c)}
          onChange={()=>{commit(columnChange(sheet,index,{hidden:!c.hidden}));select(index);}} />
        {c.label || 'Unnamed column'}
      </label>)}
      {presets.filter(([role])=>!columns.some(c=>c.role===role)).map(([role,label])=>
        <label key={role}><input type="checkbox" checked={false} disabled={columns.length>=63}
          onChange={()=>{commit(addColumn(sheet,label,role));select(columns.length);}} />{label}</label>)}
      <IconButton icon="close" label="Close column settings" variant="quiet" onClick={close}/>
    </ActionBar>
    <ActionBar label="Edit a Word column">
      <select className="cl-select" aria-label="Column" value={current} onChange={e=>select(Number(e.target.value))}>
        {columns.map((c,i)=><option value={i} key={c.id}>{c.label || 'Unnamed column'}{c.hidden?' (hidden)':''}</option>)}
      </select>
      <label>Heading<textarea rows={1} maxLength={500} value={active.label} onChange={e=>
        commit(columnChange(sheet,current,{label:e.target.value}))}/></label>
      <label>Width (mm)<input key={active.id} type="number" min={5} max={500} step={0.5} placeholder="Auto"
        value={active.width ?? ''} onChange={e=>commit(columnChange(sheet,current,
          {width:e.target.value ? Number(e.target.value) : null}))}/></label>
      <IconButton icon="arrow-left" label="Move column left" disabled={current===0} onClick={()=>move(current-1)}/>
      <IconButton icon="arrow-right" label="Move column right" disabled={current===columns.length-1} onClick={()=>move(current+1)}/>
      {!required(active) && (confirm===active.id
        ? <><ActionButton size="compact" variant="risk" icon="trash" onClick={()=>move(null)}>Delete column and data</ActionButton>
          <ActionButton size="compact" onClick={()=>setConfirm('')}>Cancel</ActionButton></>
        : <IconButton icon="trash" label="Delete column" variant="quiet" onClick={()=>move(null)}/>)}
    </ActionBar>
    <ActionBar label="Add a Word column">
      <input aria-label="New column name" type="text" value={name} maxLength={500} placeholder="New column name"
        onChange={e=>{setName(e.target.value);setError('');}}
        onKeyDown={e=>{if (e.key==='Enter' && !e.nativeEvent.isComposing) {e.preventDefault();add();}}}/>
      <ActionButton icon="plus" size="compact" disabled={!name.trim() || columns.length>=63} onClick={add}>Add custom column</ActionButton>
      <small>Uncheck a column to keep its data out of Word without deleting it.</small>
    </ActionBar>
    {error && <p role="alert">{error}</p>}
  </div>;
}
