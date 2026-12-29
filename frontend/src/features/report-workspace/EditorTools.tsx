import {useEffect, useId, useRef, useState, type ReactNode} from 'react';
import {ActionButton} from '../../components/common/Actions';
import {UiIcon} from '../../components/common/UiIcon';
import './editorTools.css';

// Keep the file, receipt and delivery controls mounted. Their in-flight
// requests (and Ctrl+S) have the same lifetime as the editor, not the menu.
export function EditorTools({children}: {children: ReactNode}) {
  const panel=useRef<HTMLDivElement>(null);
  const button=useRef<HTMLButtonElement>(null);
  const id=useId();
  const [open,setOpen]=useState(false);
  useEffect(()=>{
    if (!open) return;
    function away(event:Event) {
      if (!(event.target instanceof Node) || panel.current?.contains(event.target) ||
          button.current?.contains(event.target) || panel.current?.querySelector('[aria-modal=true]')) return;
      if (!(event.target instanceof Element && event.target.closest('[aria-modal=true]'))) setOpen(false);
    }
    document.addEventListener('pointerdown',away,true);
    document.addEventListener('focusin',away,true);
    return ()=>{
      document.removeEventListener('pointerdown',away,true);
      document.removeEventListener('focusin',away,true);
    };
  },[open]);
  return <div className="current-editor-tools" onKeyDown={event=>{
    if (event.key!=='Escape' || !open || (event.target as Element).closest('[aria-modal=true]')) return;
    event.stopPropagation();
    setOpen(false);
    button.current?.focus();
  }}>
    <ActionButton aria-expanded={open} aria-controls={id} icon="tools" size="compact" ref={button}
      onClick={()=>setOpen(!open)}>More tools <UiIcon name="chevron-down"/></ActionButton>
    <div ref={panel} id={id} className="current-tools-panel" hidden={!open}
      onClick={event=>{
        if ((event.target as Element).closest('.report-section-tools button:enabled')) setOpen(false);
      }}>{children}</div>
  </div>;
}
