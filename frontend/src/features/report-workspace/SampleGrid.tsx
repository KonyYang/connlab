import { useRef, useState, type ClipboardEvent, type KeyboardEvent, type ReactNode } from 'react';
import { ActionBar, ActionButton, IconButton } from '../../components/common/Actions';
import { UiIcon } from '../../components/common/UiIcon';
import type { ChapterEdit } from '../../api/reportChapters';
import {
  addRow, clipboardRows, copyRange, move, pasteRange, readSheet, serializeSheet,
  visibleColumns, type Sheet, type Cell, type Table,
} from './sampleGridModel';
import { SampleGridColumns } from './SampleGridColumns';
import './sampleGrid.css';

type Props = {
  block:Table; draft?:ChapterEdit; change:(next:Partial<ChapterEdit>)=>void;
  toolbar?:ReactNode; differences:Record<string,string>;
};

function contains(a:Cell,b:Cell,{r,c}:Cell) {
  return r>=Math.min(a.r,b.r) && r<=Math.max(a.r,b.r) && c>=Math.min(a.c,b.c) && c<=Math.max(a.c,b.c);
}

export function SampleGrid({block,draft,change,toolbar,differences}:Props) {
  const [column,setColumn]=useState<number|null>(null);
  const [selected,setSelected]=useState<number|null>(null);
  const [removing,setRemoving]=useState(false);
  const [selection,setSelection]=useState<[Cell,Cell]|null>(null);
  const [error,setError]=useState('');
  const body=useRef<HTMLTableElement>(null);
  const anchor=useRef<Cell|null>(null);
  const sheet=readSheet(block,draft);
  const columns=visibleColumns(sheet);
  // The source comparison is keyed to the last saved Word coordinates.
  const originalRows=new Map(block.sample_grid?.row_ids.map((id,i)=>[id,i+1]));
  const originalCols=new Map(block.sample_grid?.columns.filter(col=>!col.hidden).map((col,i)=>[col.id,i]));
  const locked=block.sample_grid?.locked;
  const canEdit=(r:number,c:number) => !locked || !!block.editable_cells[r+1]?.[c];

  function commit(next:Sheet) {
    const update=serializeSheet(next);
    // In-memory metadata can differ in key order and nullable fields after an API round trip.
    if (JSON.stringify(update.rows)===JSON.stringify(block.rows)
        && JSON.stringify(update.sample_grid)===JSON.stringify(serializeSheet(readSheet(block)).sample_grid)) {
      update.sample_grid=block.sample_grid;
    }
    change(update);
    setError(''); setSelection(null); anchor.current=null;
  }
  function setRow(row:number|null) {setSelected(row);setRemoving(false);setColumn(null);}
  function setCol(col:number|null) {setSelected(null);setColumn(col);}
  function close() {
    if (column!==null) {
      const buttons=body.current?.querySelectorAll<HTMLButtonElement>('thead button');
      const index=columns.findIndex(c=>c.id===sheet.columns[column]?.id);
      buttons?.[Math.max(0,index)]?.focus();
    }
    else if (selected!==null) body.current?.querySelectorAll<HTMLButtonElement>('tbody th button')[selected]?.focus();
    setRow(null);
  }
  function focus({r,c}:Cell) {
    body.current?.querySelector<HTMLTextAreaElement>('textarea[data-cell="'+r+'.'+c+'"]')?.focus();
  }
  function moveRow(to:number|null) {
    if (selected===null) return;
    if (to===null && !removing && sheet.lines[selected].cells.some(Boolean)) {setRemoving(true);return;}
    commit({...sheet,lines:move(sheet.lines,selected,to)});
    setRow(to);
    if (to===null) requestAnimationFrame(()=>focus({r:Math.min(selected,sheet.lines.length-2),c:0}));
  }
  function pasted(e:ClipboardEvent<HTMLTextAreaElement>,cell:Cell) {
    const text=e.clipboardData.getData('text/plain');
    if (!selection && !/[\n\r\t]/.test(text)) return;
    e.preventDefault();
    try {
      const data=clipboardRows(text);
      const start=selection ? {r:Math.min(selection[0].r,selection[1].r),c:Math.min(selection[0].c,selection[1].c)} : cell;
      commit(pasteRange(sheet,start,data,canEdit));
      setSelection([start,{r:start.r+data.length-1,c:start.c+data[0].length-1}]);
    } catch (err) {setError((err as Error).message);}
  }
  function key(e:KeyboardEvent<HTMLTextAreaElement>,cell:Cell) {
    if (e.nativeEvent.isComposing) return;
    if (e.key==='Escape') {setSelection(null);return;}
    const input=e.currentTarget;
    const {selectionStart,selectionEnd,value}=input;
    const arrow=e.key.startsWith('Arrow');
    if (!arrow && (e.key!=='Enter' || e.shiftKey || e.altKey)) return;
    if (!e.shiftKey && arrow && (selectionStart!==selectionEnd ||
        (['ArrowLeft','ArrowUp'].includes(e.key)?selectionStart!==0:selectionEnd!==value.length))) return;
    const active=selection?.[1] ?? cell;
    const target={
      r:active.r+Number(['Enter','ArrowDown'].includes(e.key))-Number(e.key==='ArrowUp'),
      c:active.c+Number(e.key==='ArrowRight')-Number(e.key==='ArrowLeft')
    };
    e.preventDefault();
    if (target.r<0 || target.r>=sheet.lines.length || target.c<0 || target.c>=columns.length) return;
    if (e.shiftKey) setSelection([selection?.[0] ?? cell,target]);
    else { setSelection(null); focus(target); }
  }
  function field(r:number,c:number) {
    const column=columns[c], index=sheet.columns.indexOf(column);
    const value=sheet.lines[r].cells[index], cell={r,c};
    const label=column.label+', sample '+(r+1);
    const proposed=differences[originalRows.get(sheet.lines[r].id)+'.'+originalCols.get(column.id)];
    const hint=proposed!==undefined && proposed!==value?'Basic Information: '+proposed:undefined;
    return <td key={column.id} className={hint?'sg-difference':undefined} title={hint}
      data-selected={!!selection && contains(...selection, cell)}
      onMouseEnter={e=>{if (e.buttons===1 && anchor.current) setSelection([anchor.current,cell]);}}>
      {canEdit(r,c)?<div className="sg-field" data-value={value}>
        <textarea rows={1} maxLength={20000} value={value} aria-label={label} aria-description={hint}
          data-cell={r+'.'+c} onChange={e=>{
            const lines=sheet.lines.slice(), cells=lines[r].cells.slice();
            cells[index]=e.target.value;
            lines[r]={...lines[r],cells};
            commit({...sheet,lines});
          }}
          onFocus={()=>{setSelection(null);setRow(null);}}
          onMouseDown={e=>{
            if (e.shiftKey && anchor.current) {e.preventDefault();setSelection([anchor.current,cell]);}
            else {anchor.current=cell;setSelection(null);}
          }}
          onKeyDown={e=>key(e,cell)}
          onCopy={e=>{
            if (!selection && e.currentTarget.selectionStart!==e.currentTarget.selectionEnd) return;
            e.preventDefault();
            e.clipboardData.setData('text/plain',copyRange(sheet,selection?.[0] ?? cell,selection?.[1] ?? cell));
          }}
          onPaste={e=>pasted(e,cell)} />
      </div>:<span className="sg-readonly">{value}</span>}
    </td>;
  }
  return <section className="sg-editor" aria-label="Samples" onKeyDown={e=>{
    if (e.key==='Escape' && (column!==null || selected!==null)) {e.stopPropagation();close();}
  }}>
    <ActionBar label="Sample controls" className="sg-toolbar">
      <h3>Samples</h3>
      {toolbar}
      {!locked && <>
        <ActionButton size="compact" icon="plus" disabled={sheet.lines.length>=249}
          onClick={()=>{commit(addRow(sheet));setRow(null);requestAnimationFrame(()=>focus({r:sheet.lines.length,c:0}));}}>Add row</ActionButton>
        <ActionButton size="compact" icon="columns" aria-expanded={column!==null}
          onClick={()=>setCol(column!==null?null:0)}>Columns ({columns.length})<UiIcon name="chevron-down"/></ActionButton>
      </>}
    </ActionBar>
    {locked && <small>{locked}</small>}
    {block.sample_grid?.warning && <p role="alert">{block.sample_grid.warning}</p>}
    {column!==null && sheet.columns[column] && <SampleGridColumns sheet={sheet} current={column}
      commit={commit} select={setCol} close={close}/>}
    {selected!==null && sheet.lines[selected] && <ActionBar label="Edit sample row" className="sg-row-controls">
      <strong>Row {selected+1}</strong>
      <IconButton icon="arrow-up" label="Move row up" disabled={selected===0} onClick={()=>moveRow(selected-1)}/>
      <IconButton icon="arrow-down" label="Move row down" disabled={selected===sheet.lines.length-1} onClick={()=>moveRow(selected+1)}/>
      <ActionButton size="compact" icon="trash" variant={removing?'risk':'quiet'} onClick={()=>moveRow(null)}>
        {removing?'Delete row and data':'Delete row'}
      </ActionButton>
      <IconButton variant="quiet" icon="close" label="Close row settings" onClick={close}/>
    </ActionBar>}
    {error && <p role="alert">{error}</p>}
    <div className="sg-scroll" role="region" aria-label="Sample table" tabIndex={0}>
      <table ref={body} style={{minWidth:44+columns.length*100}}>
        <colgroup><col style={{width:44}}/>{columns.map(c=><col key={c.id}
          style={c.role==='description' && columns.length<=8 ? {width:columns.length>6?'20%':'24%'} :
            c.role==='lot' && columns.length<=7 ? {width:'11%'} : undefined}/>)}</colgroup>
        <thead><tr><th scope="col">#</th>{columns.map(c=>{
          const index=sheet.columns.indexOf(c);
          return <th scope="col" key={c.id}>{locked?c.label:
            <button type="button" className="sg-trigger" aria-label={'Edit '+c.label+' column'} aria-expanded={column===index}
              onClick={()=>setCol(column===index?null:index)}>{c.label}<UiIcon name="chevron-down"/></button>}
          </th>;
        })}</tr></thead>
        <tbody>{sheet.lines.map((line,r)=><tr key={line.id} data-current={selected===r}>
          <th scope="row">{locked?r+1:<button type="button" className="sg-trigger" aria-expanded={selected===r}
            title={'Edit sample row '+(r+1)} aria-label={'Edit sample row '+(r+1)}
            onClick={()=>setRow(selected===r?null:r)}>{r+1}<UiIcon name="chevron-down"/></button>}</th>
          {columns.map((_,c)=>field(r,c))}
        </tr>)}</tbody>
      </table>
    </div>
  </section>;
}
