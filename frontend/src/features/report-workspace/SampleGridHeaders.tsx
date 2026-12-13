import { useLayoutEffect, useRef, useState, type DragEvent, type KeyboardEvent, type MouseEvent, type RefObject } from 'react';
import { IconButton } from '../../components/common/Actions';
import type { SampleColumn } from '../../api/reportChapters';
import type { Heading, MenuAnchor } from './SampleGridMenu';
import { columnChange, move, moveColumn, type Sheet } from './sampleGridModel';

type HeaderProps = {
  heading:Heading; label:string; selected:boolean; expanded:boolean;
  select:(h:Heading)=>void; open:(m:MenuAnchor)=>void; rename?:()=>void;
  start:()=>void; end:()=>void;
};

export function SampleHeading({heading,label,selected,expanded,select,open,rename,start,end}:HeaderProps) {
  const row=heading.axis==='row';
  const name=row?'sample row '+label:label+' column';
  const button=useRef<HTMLButtonElement>(null);
  function menu(event?:MouseEvent) {
    event?.preventDefault();
    select(heading);
    open({heading,origin:button.current!,x:event?.clientX});
  }
  return <div className="sg-heading" onContextMenu={menu}>
    <button ref={button} type="button" className="sg-trigger" aria-label={'Edit '+name}
      title={'Right-click or press Shift+F10 for actions. Drag to move'+(row?'.':'. Double-click to rename.')}
      aria-pressed={selected} aria-expanded={expanded} aria-haspopup="menu" draggable
      onClick={()=>select(heading)} onDoubleClick={rename}
      onKeyDown={e=>{
        if (e.key==='ContextMenu' || (e.key==='F10' && e.shiftKey)) {
          e.preventDefault(); menu();
        }
      }}
      onDragStart={e=>{
        e.dataTransfer.effectAllowed='move';
        e.dataTransfer.setData('application/x-connlab-sample',heading.axis);
        start();
      }} onDragEnd={end}>{label}</button>
    <IconButton icon="more" variant="quiet" className="sg-more" tabIndex={-1} label={'Actions for '+name}
      aria-haspopup="menu" onClick={()=>menu()}/>
  </div>;
}

// Chrome on Windows may consume Alt+Enter without a native textarea input event.
export function insertLineBreak(e:KeyboardEvent<HTMLTextAreaElement>,change:(value:string)=>void) {
  const input=e.currentTarget;
  e.preventDefault();
  if (input.value.length-input.selectionEnd+input.selectionStart>=input.maxLength) return;
  input.setRangeText('\n',input.selectionStart,input.selectionEnd,'end');
  change(input.value);
}

export function HeadingEditor({value,change,finish,cancel}:{
  value:string; change:(label:string)=>void; finish:(restoreFocus:boolean)=>void; cancel:()=>void;
}) {
  const input=useRef<HTMLTextAreaElement>(null);
  const done=useRef(false);
  useLayoutEffect(()=>{ input.current?.focus(); input.current?.select(); },[]);
  function end(action:()=>void) {
    if (done.current) return;
    done.current=true;
    action();
  }
  return <div className="sg-field" data-value={value}>
    <textarea rows={1} aria-label="Column heading" ref={input} value={value} maxLength={500}
      onChange={e=>change(e.target.value)} onBlur={()=>end(()=>finish(false))}
      onKeyDown={e=>{
        if (e.nativeEvent.isComposing) return;
        if (e.key==='Enter' && e.altKey) { insertLineBreak(e,change); return; }
        if (e.key==='Escape') { e.preventDefault(); e.stopPropagation(); end(cancel); }
        if (e.key==='Enter' && !e.altKey && !e.shiftKey) { e.preventDefault(); end(()=>finish(true)); }
      }}/>
  </div>;
}

export function useHeadingDrag(sheet:Sheet,apply:(next:Sheet,h:Heading)=>void) {
  const [from,setFrom]=useState<Heading>();
  const [over,setOver]=useState<Heading>();
  const end=()=>{setFrom(undefined);setOver(undefined);};
  function dropTarget(heading:Heading) {
    const {id,axis}=heading;
    if (!from || from.axis!==axis || from.id===id) return {};
    const items=axis==='row'?sheet.lines:sheet.columns;
    const source=items.findIndex(x=>x.id===from.id);
    const target=items.findIndex(x=>x.id===id);
    if (source<0 || target<0) return {};
    return {
      'data-drop':over?.id===id ? (source<target?'after':'before') : undefined,
      onDragOver:(e:DragEvent)=>{
        e.preventDefault();
        e.dataTransfer.dropEffect='move';
        if (over?.id!==id) setOver(heading);
      },
      onDrop:(e:DragEvent)=>{
        e.preventDefault();
        end();
        apply(axis==='row'?{...sheet,lines:move(sheet.lines,source,target)}:moveColumn(sheet,source,target),from);
      },
    };
  }
  return {start:setFrom,end,dropTarget};
}

export const rowNumberWidth=44;

// Scale the drag gesture to the current viewport. Word determines the actual
// printable area and distributes the remaining width among automatic columns.
export function useSampleWidths(body:RefObject<HTMLTableElement|null>,columns:SampleColumn[]) {
  const [space,setSpace]=useState(0);
  useLayoutEffect(()=>{
    const area=body.current?.parentElement;
    if (!area || typeof ResizeObserver==='undefined') return;
    const watch=new ResizeObserver(()=>setSpace(area.clientWidth-rowNumberWidth));
    watch.observe(area);
    return ()=>watch.disconnect();
  },[body]);
  const preferred=columns.map(c=>c.role==='description'?140:c.role==='part'?116:c.role==='lot'?56:82);
  const total=preferred.reduce((sum,w)=>sum+w,0);
  const pxPerMm=Math.max(space,total)/160;
  const fixed=columns.map(c=>c.width===null?0:Math.max(44,Math.round(c.width*pxPerMm)));
  const free=space-fixed.reduce((sum,w)=>sum+w,0);
  const auto=preferred.reduce((sum,w,i)=>sum+(fixed[i]?0:w),0);
  const scale=auto?Math.max(1,free/auto):1;
  const widths=preferred.map((w,i)=>fixed[i]||w*scale);
  const width=rowNumberWidth+widths.reduce((sum,w)=>sum+w,0);
  return {pxPerMm,widths,width};
}

export function ColumnEdge({sheet,column,pxPerMm,commit}:{
  sheet:Sheet; column:SampleColumn; pxPerMm:number; commit:(next:Sheet)=>void;
}) {
  const drag=useRef<{x:number; start:number; width?:number}|undefined>(undefined);
  const [hint,setHint]=useState<{mm:number;offset:number}>();
  function reset() { drag.current=undefined; setHint(undefined); }
  function update(width:number|null) {
    if (width!==column.width) commit(columnChange(sheet,sheet.columns.indexOf(column),{width}));
  }
  return <span className="sg-edge" aria-hidden="true" title="Drag to set Word width. Double-click for Auto."
    onDoubleClick={()=>update(null)}
    onPointerDown={e=>{
      if (e.button!==0 || e.currentTarget.closest('fieldset:disabled')) return;
      e.preventDefault();
      e.currentTarget.setPointerCapture(e.pointerId);
      drag.current={x:e.clientX,start:column.width ?? e.currentTarget.parentElement!.offsetWidth/pxPerMm};
    }}
    onPointerMove={e=>{
      const current=drag.current;
      if (!current) return;
      const delta=e.clientX-current.x;
      if (Math.abs(delta)<3 && current.width===undefined) return;
      const mm=Math.max(5,Math.min(500,Math.round((current.start+delta/pxPerMm)*2)/2));
      current.width=mm;
      setHint({mm,offset:(mm-current.start)*pxPerMm});
    }}
    onPointerUp={()=>{
      const width=drag.current?.width;
      reset();
      if (width!==undefined) update(width);
    }}
    onLostPointerCapture={reset}>
    {hint && <span style={{left:hint.offset}}>{hint.mm} mm</span>}
  </span>;
}
