import {useId,useLayoutEffect,useRef,useState,type ReactNode} from 'react';
import './reportSteps.css';

// Chapter 6 expands in the worksheet. In Chapters 4 and 5 the selected
// column can be very narrow, so open a panel beside the originating cell.
export function StepPanel({anchor,title,busy,close,children,wide=false}:{
  anchor:HTMLElement;title:string;busy:boolean;close:()=>void;children:ReactNode;wide?:boolean;
}) {
  const ref=useRef<HTMLDialogElement>(null);
  const [inline]=useState(()=>!!anchor.closest('.c6-grid'));
  const label=useId();
  useLayoutEffect(()=>{
    const panel=ref.current!;
    if (inline) {
      panel.scrollIntoView?.({block:'nearest',inline:'nearest'});
      return ()=>{ if (anchor.isConnected) anchor.focus({preventScroll:true}); };
    }
    const arrange=()=>{
      const rect=(anchor.closest('tr') ?? anchor).getBoundingClientRect();
      const height=panel.offsetHeight;
      const top=rect.bottom+3;
      const above=rect.top-height-3;
      const preferred=top+height<=window.innerHeight-10?top:above>=10?above:(window.innerHeight-height)/2;
      panel.style.top=Math.max(10,preferred)+'px';
    };
    if (panel.showModal) panel.showModal();
    else panel.setAttribute('open','');
    arrange();
    const observer=typeof ResizeObserver==='function'?new ResizeObserver(arrange):undefined;
    observer?.observe(panel);
    window.addEventListener('resize',arrange);
    return ()=>{
      observer?.disconnect();
      window.removeEventListener('resize',arrange);
      panel.close?.();
      if (anchor.isConnected) anchor.focus({preventScroll:true});
    };
  },[anchor,inline]);
  return <dialog ref={ref} open={inline || undefined} aria-modal={!inline || undefined}
    aria-labelledby={label} className="rs-panel" data-wide={wide} data-inline={inline}
    onCancel={event=>{event.preventDefault();if(!busy) close();}}
    onKeyDown={event=>{
      if (event.key==='Escape' && !event.nativeEvent.isComposing && !event.defaultPrevented &&
          (event.target as HTMLElement).closest('dialog')===event.currentTarget) {
        event.preventDefault();event.stopPropagation();
        if (!busy) close();
      }
    }}>
    <h3 id={label}>{title}</h3>
    {children}
  </dialog>;
}
