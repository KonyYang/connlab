import { useRef, useState, type ClipboardEvent, type KeyboardEvent, type ReactNode } from 'react';
import { ActionBar, ActionButton, IconButton } from '../../components/common/Actions';
import type { ChapterEdit } from '../../api/reportChapters';
import {
  addRow, clipboardRows, columnChange, copyRange, pasteRange, readSheet, sampleLabels, serializeSheet,
  visibleColumns, type Sheet, type Cell, type Table,
} from './sampleGridModel';
import { SampleGridMenu, type Destination, type Heading, type MenuAnchor } from './SampleGridMenu';
import { ColumnEdge, HeadingEditor, insertLineBreak, rowNumberWidth, SampleHeading, useHeadingDrag, useSampleWidths } from './SampleGridHeaders';
import './sampleGrid.css';

type Props = {
  block:Table; draft?:ChapterEdit; change:(next:Partial<ChapterEdit>)=>void;
  toolbar?:ReactNode; dates?:ReactNode; disabled?:boolean; differences:Record<string,string>;
};

function contains(a:Cell,b:Cell,{r,c}:Cell) {
  return r>=Math.min(a.r,b.r) && r<=Math.max(a.r,b.r) && c>=Math.min(a.c,b.c) && c<=Math.max(a.c,b.c);
}

export function SampleGrid({block,draft,change,toolbar,dates,differences,disabled}:Props) {
  const [selected,select]=useState<Heading>();
  const [menu,open]=useState<MenuAnchor>();
  const [editing,edit]=useState<{id:string; before:Sheet}>();
  const [history,remember]=useState<{before:Sheet; after:string[][]}>();
  const [selection,setSelection]=useState<[Cell,Cell]|null>(null);
  const [error,setError]=useState('');
  const body=useRef<HTMLTableElement>(null);
  const anchor=useRef<Cell|null>(null);
  const sheet=readSheet(block,draft);
  const columns=visibleColumns(sheet);
  const {width,widths,pxPerMm}=useSampleWidths(body,columns);
  const drag=useHeadingDrag(sheet,apply);
  // The source comparison is keyed to the last saved Word coordinates.
  const originalRows=new Map(block.sample_grid?.row_ids.map((id,i)=>[id,i+1]));
  const originalCols=new Map(block.sample_grid?.columns.filter(col=>!col.hidden).map((col,i)=>[col.id,i]));
  const locked=block.sample_grid?.locked;
  const canEdit=(r:number,c:number) => !locked || !!block.editable_cells[r+1]?.[c];
  // A later cell edit, external refresh, discard or save invalidates the single undo step.
  const undo=history && history.after===draft?.rows && !editing ? history.before : undefined;

  function commit(next:Sheet,before?:Sheet) {
    const update=serializeSheet(next);
    if (JSON.stringify(update.rows)===JSON.stringify(block.rows)
        && JSON.stringify(update.sample_grid)===JSON.stringify(serializeSheet(readSheet(block)).sample_grid)) {
      update.sample_grid=block.sample_grid;
    }
    remember(before && update.rows ? {before,after:update.rows} : undefined);
    change(update);
    setError(''); setSelection(null); anchor.current=null;
  }
  function focus({r,c}:Cell) {
    body.current?.querySelector<HTMLTextAreaElement>('textarea[data-cell="'+r+'.'+c+'"]')?.focus();
  }
  function close(restore:boolean) {
    open(undefined);
    if (restore) menu?.origin.focus({preventScroll:true});
  }
  function focusHeading(h:Heading) {
    const entries=body.current?.querySelectorAll<HTMLButtonElement>(h.axis==='row'?'tbody .sg-trigger':'thead .sg-trigger');
    Array.from(entries??[]).find(b=>b.closest('th')?.dataset.id===h.id)?.focus();
  }
  function apply(next:Sheet,destination?:Destination) {
    commit(next,sheet);
    close(false);
    if (destination && 'rename' in destination) {
      edit({id:destination.rename,before:sheet});
      select({id:destination.rename,axis:'column'});
    } else if (destination && 'axis' in destination) {
      select(destination);
      requestAnimationFrame(()=>focusHeading(destination));
    } else {
      select(undefined);
      requestAnimationFrame(()=>{
        if (!next.lines.length) body.current?.parentElement?.focus();
        else focus({r:Math.max(0,destination?.row??0),c:0});
      });
    }
  }
  function rename(id:string) {
    close(false);
    select({axis:'column',id});
    edit({id,before:sheet});
  }
  function finishName(cancel:boolean,restoreFocus:boolean) {
    if (!editing) return;
    const labels=sampleLabels(sheet);
    const invalid=labels.includes('') || new Set(labels).size!==labels.length;
    if (cancel || invalid) {
      commit(editing.before);
      if (invalid && !cancel) setError('Heading unchanged. Use a nonempty name different from all visible and hidden columns.');
    }
    edit(undefined);
    if (restoreFocus) requestAnimationFrame(()=>{
      if (editing.before.columns.some(c=>c.id===editing.id) || !(cancel || invalid)) {
        focusHeading({axis:'column',id:editing.id});
      } else body.current?.parentElement?.focus();
    });
  }
  function heading(h:Heading,label:string) {
    return <SampleHeading heading={h} label={label} selected={selected?.axis===h.axis && selected.id===h.id}
      expanded={menu?.heading?.id===h.id} open={open} select={item=>{select(item);setSelection(null);anchor.current=null;}}
      start={()=>{select(h);setSelection(null);drag.start(h);}} end={drag.end}
      rename={h.axis==='column'?()=>rename(h.id):undefined}/>;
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
    function update(text:string) {
      const lines=sheet.lines.slice(), cells=lines[r].cells.slice();
      cells[index]=text;
      lines[r]={...lines[r],cells};
      commit({...sheet,lines});
    }
    return <td key={column.id} className={hint?'sg-difference':undefined} title={hint}
      data-selected={selected ? (selected.axis==='row'?selected.id===sheet.lines[r].id:selected.id===column.id)
        : !!selection && contains(...selection, cell)}
      onMouseEnter={e=>{if (e.buttons===1 && anchor.current) setSelection([anchor.current,cell]);}}>
      {canEdit(r,c)?<div className="sg-field" data-value={value}>
        <textarea rows={1} maxLength={20000} value={value} aria-label={label} aria-description={hint}
          data-cell={r+'.'+c} onChange={e=>update(e.target.value)}
          onFocus={()=>{setSelection(null);select(undefined);}}
          onMouseDown={e=>{
            if (e.shiftKey && anchor.current) {e.preventDefault();setSelection([anchor.current,cell]);}
            else {anchor.current=cell;setSelection(null);}
          }}
          onKeyDown={e=>{
            if (e.key==='Enter' && e.altKey && !e.nativeEvent.isComposing) insertLineBreak(e,update);
            else key(e,cell);
          }}
          onCopy={e=>{
            if (!selection && e.currentTarget.selectionStart!==e.currentTarget.selectionEnd) return;
            e.preventDefault();
            e.clipboardData.setData('text/plain',copyRange(sheet,selection?.[0] ?? cell,selection?.[1] ?? cell));
          }}
          onPaste={e=>pasted(e,cell)} />
      </div>:<span className="sg-readonly">{value}</span>}
    </td>;
  }
  function copyHeading(e:ClipboardEvent<HTMLTableElement>) {
    if (!selected || !sheet.lines.length || !(e.target as HTMLElement).matches('.sg-trigger[aria-pressed=true]')) return;
    const r=sheet.lines.findIndex(line=>line.id===selected.id);
    const c=columns.findIndex(column=>column.id===selected.id);
    const isRow=selected.axis==='row';
    if ((isRow?r:c)<0) return;
    e.preventDefault();
    e.clipboardData.setData('text/plain',isRow
      ? copyRange(sheet,{r,c:0},{r,c:columns.length-1})
      : copyRange(sheet,{r:0,c},{r:sheet.lines.length-1,c}));
  }
  function undoChange() {
    if (!undo) return;
    commit(undo);
    select(undefined);
    body.current?.parentElement?.focus();
  }
  return <>
  <section className="sg-editor" aria-label="Samples" onKeyDown={e=>{
    if (e.key==='Escape' && !menu) select(undefined);
    if (undo && !menu && !disabled && (e.ctrlKey||e.metaKey) && e.key.toLowerCase()==='z' &&
        !e.shiftKey && !(e.target as HTMLElement).closest('input,textarea,[contenteditable]')) {
      e.preventDefault(); undoChange();
    }
  }}>
    <ActionBar label="Sample controls" className="sg-toolbar">
      <h3>Samples</h3>
      {dates}
      <div className="sg-actions">
        {toolbar}
        {undo && <IconButton icon="undo" variant="quiet" label="Undo table change" onClick={undoChange}/>}
        {!locked && <>
          <ActionButton size="compact" icon="plus" disabled={sheet.lines.length>=249}
            onClick={()=>apply(addRow(sheet),{row:sheet.lines.length})}>Add row</ActionButton>
          <ActionButton size="compact" icon="plus" aria-haspopup="menu" aria-expanded={!!menu && !menu.heading}
            disabled={sheet.columns.length>=63 && columns.length===sheet.columns.length}
            onClick={e=>open(menu && !menu.heading?undefined:{origin:e.currentTarget})}>Add column</ActionButton>
        </>}
      </div>
    </ActionBar>
    {locked && <small>{locked}</small>}
    {block.sample_grid?.warning && <p role="alert">{block.sample_grid.warning}</p>}
    {error && <p role="alert">{error}</p>}
    <div className="sg-scroll" role="region" aria-label="Sample table" tabIndex={0}>
      <table ref={body} onCopy={copyHeading} style={{width}}>
        <colgroup><col style={{width:rowNumberWidth}}/>{columns.map((c,i)=>
          <col key={c.id} style={{width:widths[i]}}/>)}</colgroup>
        <thead><tr><th scope="col">No.</th>{columns.map(column=>{
          const h:Heading={axis:'column',id:column.id};
          const index=sheet.columns.indexOf(column);
          return <th scope="col" key={column.id} data-id={column.id} {...drag.dropTarget(h)}>
            {locked?column.label:editing?.id===column.id?
              <HeadingEditor value={column.label} change={label=>commit(columnChange(sheet,index,{label}),editing.before)}
                finish={restore=>finishName(false,restore)} cancel={()=>finishName(true,true)}/>:
              <>{heading(h,column.label)}
                {!disabled && <ColumnEdge sheet={sheet} column={column} pxPerMm={pxPerMm}
                  commit={next=>commit(next,sheet)}/>}</>}
          </th>;
        })}</tr></thead>
        <tbody>{sheet.lines.map((line,r)=>{
          const h:Heading={axis:'row',id:line.id};
          return <tr key={line.id} {...drag.dropTarget(h)}>
            <th scope="row" data-id={line.id}>{locked?r+1:heading(h,String(r+1))}</th>
            {columns.map((_,c)=>field(r,c))}
          </tr>;
        })}</tbody>
      </table>
    </div>
  </section>
    {menu && !disabled && !locked && <SampleGridMenu key={menu.heading?.id ?? 'add'}
      anchor={menu} sheet={sheet} close={close} apply={apply} rename={rename}/>}
  </>;
}
