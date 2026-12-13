import { useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react';
import { ActionButton } from '../../components/common/Actions';
import type { UiIconName } from '../../components/common/UiIcon';
import {
  addColumn, addRow, columnChange, move, moveColumn, nextHeading, presets, required,
  sampleLabels, visibleColumns, type Sheet,
} from './sampleGridModel';

export type Heading = {axis:'row'|'column'; id:string};
export type MenuAnchor = {heading?:Heading; origin:HTMLElement; x?:number; y?:number};
export type Destination = Heading | {row:number} | {rename:string};

type Props = {
  sheet:Sheet; anchor:MenuAnchor; close:(restore:boolean)=>void;
  apply:(next:Sheet, destination?:Destination)=>void; rename:(id:string)=>void;
};

type Page = 'actions'|'add'|'left'|'right'|'width'|'confirm';

function navigate(event:KeyboardEvent, close:Props['close']) {
  const {key,currentTarget}=event;
  if (event.nativeEvent.isComposing) return;
  if (key==='Escape' || (key==='Tab' && currentTarget.getAttribute('role')==='menu')) {
    event.stopPropagation();
    if (key==='Escape') event.preventDefault();
    close(true);
    return;
  }
  if (!['ArrowDown','ArrowUp','Home','End'].includes(key) || currentTarget.getAttribute('role')!=='menu') return;
  const items=[...currentTarget.querySelectorAll<HTMLButtonElement>('button:enabled')];
  const index=items.indexOf(document.activeElement as HTMLButtonElement);
  const next=key==='Home'?0:key==='End'?items.length-1:index+(key==='ArrowDown'?1:-1);
  event.preventDefault();
  items[(next+items.length)%items.length]?.focus();
}

function useMenuPosition(anchor:MenuAnchor,page:Page,close:Props['close']) {
  const panel=useRef<HTMLDivElement>(null);
  useLayoutEffect(()=>{
    const box=panel.current;
    if (!box) return;
    const bounds=(anchor.origin.closest('th') ?? anchor.origin).getBoundingClientRect();
    const viewport=Math.min(document.body.clientWidth,document.documentElement.clientWidth);
    const right=viewport-box.offsetWidth-8;
    const bottom=document.documentElement.clientHeight-box.offsetHeight-8;
    const isRow=anchor.heading?.axis==='row';
    const x=isRow?bounds.right+3:anchor.x ?? (anchor.heading?bounds.left:bounds.right-box.offsetWidth);
    const below=bounds.bottom+3;
    const above=bounds.top-box.offsetHeight-3;
    const y=below>bottom && above>=8 ? above : below;
    box.style.left=Math.max(8,Math.min(x,right))+'px';
    box.style.top=Math.max(8,Math.min(y,bottom))+'px';
    box.scrollTop=0;
    box.querySelector<HTMLElement>('button:enabled,input')?.focus({preventScroll:true});
  },[anchor,page]);

  useLayoutEffect(()=>{
    function dismiss(e:Event) {
      if (e.target instanceof Node && panel.current?.contains(e.target)) return;
      if (!anchor.heading && e.target instanceof Node && anchor.origin.contains(e.target)) return;
      close(false);
    }
    document.addEventListener('focusin',dismiss,true);
    document.addEventListener('pointerdown',dismiss,true);
    document.addEventListener('scroll',dismiss,true);
    window.addEventListener('resize',dismiss);
    return ()=>{
      document.removeEventListener('focusin',dismiss,true);
      document.removeEventListener('pointerdown',dismiss,true);
      document.removeEventListener('scroll',dismiss,true);
      window.removeEventListener('resize',dismiss);
    };
  },[anchor,close]);
  return panel;
}

export function SampleGridMenu({sheet,anchor,close,apply,rename}:Props) {
  const {heading}=anchor;
  const [page,show]=useState<Page>(heading?'actions':'add');
  const panel=useMenuPosition(anchor,page,close);
  const {columns,lines}=sheet;
  const row=lines.findIndex(r=>r.id===heading?.id);
  const index=columns.findIndex(c=>c.id===heading?.id);
  const column=columns[index];
  const isRow=heading?.axis==='row';
  const dialog=page==='confirm'||page==='width';
  const full=columns.length>=63;
  const hidden=columns.filter(c=>c.hidden);
  if (heading && (isRow ? row<0 : !column || column.hidden)) return null;

  function item(label:string,icon:UiIconName,act:()=>void,disabled=false,risk=false) {
    return <ActionButton role="menuitem" size="compact" variant={risk?'risk':'quiet'}
      icon={icon} key={label} disabled={disabled} onClick={act}>{label}</ActionButton>;
  }
  function removeColumn(next:Sheet) {
    const visible=visibleColumns(sheet);
    const at=visible.indexOf(column);
    const neighbor=visible[at+1] ?? visible[at-1];
    apply(next,{axis:'column',id:neighbor.id});
  }
  function remove() {
    const populated=isRow ? lines[row].cells.some(Boolean) : lines.some(line=>line.cells[index]);
    if (populated && page!=='confirm') { show('confirm'); return; }
    if (isRow) apply({...sheet,lines:move(lines,row,null)},{row:Math.min(row,lines.length-2)});
    else removeColumn(moveColumn(sheet,index,null));
  }
  function rows() {
    const limit=lines.length>=249;
    const insert=(at:number,source?:number)=>apply(addRow(sheet,at,source),{row:at});
    const shift=(to:number)=>apply({...sheet,lines:move(lines,row,to)},heading);
    return <>
      {item('Insert above','insert',()=>insert(row),limit)}
      {item('Insert below','insert',()=>insert(row+1),limit)}
      {item('Duplicate row','copy',()=>insert(row+1,row),limit)}
      <hr/>
      {item('Move up','arrow-up',()=>shift(row-1),row===0)}
      {item('Move down','arrow-down',()=>shift(row+1),row===lines.length-1)}
      <hr/>
      {item('Delete row','trash',remove,false,true)}
    </>;
  }
  function columnActions() {
    const visible=visibleColumns(sheet);
    const i=visible.indexOf(column);
    const shift=(to:number)=>apply(moveColumn(sheet,index,columns.indexOf(visible[to])),heading);
    const noSpace=full && !hidden.length;
    return <>
      {item('Insert left','insert',()=>show('left'),noSpace)}
      {item('Insert right','insert',()=>show('right'),noSpace)}
      {item('Rename','edit',()=>rename(column.id))}
      <hr/>
      {item('Move left','arrow-left',()=>shift(i-1),i===0)}
      {item('Move right','arrow-right',()=>shift(i+1),i===visible.length-1)}
      <hr/>
      {item('Column width…','column-width',()=>show('width'))}
      {!required(column) && <>
        {item('Hide column','eye-off',()=>removeColumn(columnChange(sheet,index,{hidden:true})))}
        <hr/>
        {item('Delete column','trash',remove,false,true)}
      </>}
    </>;
  }
  function choices() {
    const labels=sampleLabels(sheet);
    const available=presets.filter(([role,name])=>!columns.some(c=>c.role===role) && !labels.includes(name.toLowerCase()));
    function insert(next:Sheet,from:number,custom=false) {
      const id=next.columns[from].id;
      // An explicit insertion is relative to the clicked heading even when the source was hidden on its left.
      const to=page==='add'?from:index+Number(page==='right')-Number(from<index);
      apply(from===to?next:moveColumn(next,from,to),custom?{rename:id}:{axis:'column',id});
    }
    return <>
      {item('Custom column','plus',()=>insert(addColumn(sheet,nextHeading(sheet)),columns.length,true),full)}
      {!!available.length && !full && <><hr/><small>Available columns</small>
        {available.map(([role,label])=>item(label,'plus',()=>insert(addColumn(sheet,label,role),columns.length)))}
      </>}
      {!!hidden.length && <><hr/><small>Hidden columns</small>
        {hidden.map(c=>item(c.label,'undo',()=>{
          const i=columns.indexOf(c);
          insert(columnChange(sheet,i,{hidden:false}),i);
        }))}
      </>}
    </>;
  }
  const subject=isRow?'row':'column';
  const width=(value:number|null)=>apply(columnChange(sheet,index,{width:value}),heading);
  // Keep width inputs inside the Word chapter so the workspace treats them as chapter edits.
  return <div ref={panel} className="sg-menu" role={dialog?'dialog':'menu'}
    aria-label={page==='width'?'Column width':page==='confirm'?'Confirm deletion':
      page!=='actions'?'Add column':isRow?'Sample row '+(row+1):column.label+' column'}
    onKeyDown={e=>navigate(e,close)} onContextMenu={e=>e.preventDefault()}>
    {page==='actions' ? (isRow?rows():columnActions()) : page==='width' ?
      <form onSubmit={e=>{
        e.preventDefault();
        const value=new FormData(e.currentTarget).get('width');
        width(value?Number(value):null);
      }}>
        <label>Width (mm)<input type="number" name="width" min={5} max={500} step="any" placeholder="Auto"
          defaultValue={column.width ?? ''} onFocus={e=>e.target.select()}/></label>
        <ActionButton size="compact" onClick={()=>width(null)}>Auto</ActionButton>
        <ActionButton size="compact" type="submit" variant="primary">Apply</ActionButton>
      </form> : page==='confirm' ? <>
        <strong>Delete {isRow?'row '+(row+1):column.label}?</strong>
        <ActionButton size="compact" onClick={()=>close(true)}>Cancel</ActionButton>
        <ActionButton size="compact" icon="trash" variant="risk" onClick={remove}>Delete {subject} and data</ActionButton>
      </> : choices()}
  </div>;
}
