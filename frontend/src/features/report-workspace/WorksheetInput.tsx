import {useId,useLayoutEffect,useRef,useState,type KeyboardEvent} from 'react';
import {createPortal} from 'react-dom';
import {IconButton} from '../../components/common/Actions';
import {rowKey,type Row,type WorksheetEdits} from './worksheetEdits';
import type {Field} from './worksheetQuick';
import type {QuickFillSource} from '../../api/resultsWorksheet';
import './worksheetInput.css';

export const comments=['Pass','Fail','N/A','Pending','Failed','Refer','Acceptable'];

function CommentMenu({anchor,id,index,select}:{anchor:HTMLTextAreaElement;id:string;index:number;select:(text:string)=>void}) {
  const menu=useRef<HTMLDivElement>(null);
  // Portal out of the scroll grid. Keep keyboard ownership in the original
  // textarea so opening the list cannot flush a draft or move the active row.
  useLayoutEffect(()=>{
    const list=menu.current!;
    const position=()=>{
      const rect=anchor.getBoundingClientRect();
      const below=window.innerHeight-rect.bottom;
      const above=below<list.scrollHeight+12 && rect.top>below;
      const width=Math.min(window.innerWidth-16,Math.max(152,rect.width));
      list.style.width=width+'px';
      list.style.left=Math.max(8,Math.min(rect.left,window.innerWidth-width-8))+'px';
      list.style.maxHeight=Math.max(40,(above?rect.top:below)-12)+'px';
      list.style.top=(above?rect.top-list.offsetHeight-4:rect.bottom+4)+'px';
    };
    position();
    window.addEventListener('resize',position);
    window.addEventListener('scroll',position,true);
    return ()=>{
      window.removeEventListener('resize',position);
      window.removeEventListener('scroll',position,true);
    };
  },[anchor]);
  useLayoutEffect(()=>{
    const list=menu.current!;
    const active=list.children[index] as HTMLElement;
    if (active.offsetTop<list.scrollTop) list.scrollTop=active.offsetTop;
    else if (active.offsetTop+active.offsetHeight>list.scrollTop+list.clientHeight)
      list.scrollTop=active.offsetTop+active.offsetHeight-list.clientHeight;
  },[index]);
  return createPortal(<div className="c6-comments" ref={menu} id={id} role="listbox"
    aria-label="Comment options" onMouseDown={event=>event.preventDefault()}>
    {comments.map((text,i)=><div key={text} role="option" aria-selected={i===index} id={id+'-'+i}
      onClick={()=>select(text)}>{text}</div>)}
  </div>,document.body);
}

function move(event:KeyboardEvent<HTMLTextAreaElement>,column:Field) {
  const input=event.currentTarget;
  const table=input.closest('tbody');
  if (!table) return;
  const vertical=event.key==='Enter' && !event.shiftKey && !event.altKey;
  if (!vertical && event.key!=='Tab') return;
  const cells=Array.from(table.querySelectorAll<HTMLTextAreaElement>(vertical?
    'textarea[data-field="'+column+'"]:enabled':'textarea[data-field]:enabled'));
  const next=cells[cells.indexOf(input)+(event.shiftKey?-1:1)];
  if (!next && !vertical) return;
  event.preventDefault();
  if (next) next.focus();
  else input.blur();
}

type Props={
  field:Field;hint?:string;value:Row;edits:WorksheetEdits;locked:boolean;
  quick:boolean;source?:QuickFillSource;withdraw:boolean;
};
export function CellInput({field,value,edits,locked,hint,quick,source,withdraw}:Props) {
  const input=useRef<HTMLTextAreaElement>(null);
  const composing=useRef(false);
  const [skip,setSkip]=useState(false);
  const listId=useId();
  const [active,setActive]=useState<number>();
  const key=rowKey(value);
  const opened=active!==undefined && !locked;
  const accepting=quick && source && hint && !opened && !skip;
  const comment=field==='comment';
  const open=()=>setActive(Math.max(0,comments.indexOf(value.comment)));
  const select=(text:string)=>{
    setActive(undefined);
    edits.editCell(value,'comment',text,{menu:true});
  };
  useLayoutEffect(()=>{
    const node=input.current;
    if (!node || window.CSS?.supports?.('field-sizing','content')) return;
    const resize=()=>{
      node.style.height='auto';
      node.style.height=(node.scrollHeight+2)+'px';
    };
    resize();
    window.addEventListener('resize',resize);
    return ()=>window.removeEventListener('resize',resize);
  },[value[field],hint]);

  function keyDown(event:KeyboardEvent<HTMLTextAreaElement>) {
    if (composing.current || event.nativeEvent.isComposing || event.keyCode===229 || locked) return;
    if (comment && event.key==='ArrowDown' && event.altKey) {
      event.preventDefault();
      if(!event.repeat) open();
      return;
    }
    if (opened) {
      const {key}=event;
      if (key==='Tab') {
        setActive(undefined);
        if (event.repeat) event.preventDefault();
        else move(event,field);
        return;
      }
      if (key==='Enter' || key==='Escape' || key==='ArrowDown' || key==='ArrowUp') {
        event.preventDefault();
        event.stopPropagation();
        if (key==='Escape') setActive(undefined);
        else if (key==='Enter') select(comments[active]);
        else setActive((active+(key==='ArrowDown'?1:-1)+comments.length)%comments.length);
        return;
      }
    }
    if ((event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase()==='z') {
      const prior=edits.undoCell(value.group_id);
      if (prior) {
        event.preventDefault();
        const cells=event.currentTarget.closest('tbody')?.querySelectorAll<HTMLTextAreaElement>('textarea[data-field]:enabled');
        const target=Array.from(cells??[]).find(cell=>cell.dataset.field===prior.field && cell.dataset.editKey===rowKey(prior.before));
        target?.focus();
      }
      return;
    }
    if (quick && event.key==='Escape' && hint) {
      setSkip(true);
      event.stopPropagation();
      event.preventDefault();
      return;
    }
    if (quick && event.key==='Tab' && !event.shiftKey && !event.altKey && !event.ctrlKey && !event.metaKey) {
      if (event.repeat) { event.preventDefault(); return; }
      if (!skip && hint && source && !value[field]) {
        if (comment) void edits.checkComment(value,source);
        else edits.editCell(value,field,hint,{source});
      }
      setSkip(false);
    }
    move(event,field);
  }
  const name='Step '+value.step_token+' '+(comment?'Comment':'Result');
  const textarea=<textarea ref={input} data-field={field} data-edit-key={key} disabled={locked} rows={1} maxLength={16384}
    aria-label={name} aria-keyshortcuts={comment?'Alt+ArrowDown':undefined}
    data-quick={accepting?true:undefined}
    aria-description={accepting?'Press Tab to accept '+hint+'. Press Esc before Tab to skip.':undefined}
    aria-autocomplete={comment?'list':undefined} aria-controls={opened?listId:undefined}
    aria-activedescendant={opened?listId+'-'+active:undefined}
    value={value[field]} placeholder={skip?undefined:hint}
    onChange={event=>{
      setActive(undefined);
      edits.editCell(value,field,event.target.value,{withdraw:!comment && withdraw});
    }}
    onCompositionStart={()=>{composing.current=true;edits.compose(key,true);}}
    onCompositionEnd={()=>{composing.current=false;edits.compose(key,false);}}
    onKeyDown={keyDown}
    onBlur={()=>{setActive(undefined);setSkip(false);composing.current=false;edits.compose(key,false);edits.flush(key);}}/>;
  if (!comment) return textarea;
  return <div className="c6-comment-field">
    {textarea}
    <IconButton icon="chevron-down" className="c6-comment-trigger" tabIndex={-1} variant="quiet"
      label={'Show comment options for step '+value.step_token} title="Comment options · Alt+↓"
      aria-haspopup="listbox" aria-expanded={opened} aria-controls={opened?listId:undefined} disabled={locked}
      onMouseDown={event=>event.preventDefault()} onClick={()=>{
        if (composing.current) return;
        input.current?.focus();
        if (opened) setActive(undefined);
        else open();
      }}/>
    {opened && input.current && <CommentMenu anchor={input.current} id={listId} index={active} select={select}/>}
  </div>;
}
