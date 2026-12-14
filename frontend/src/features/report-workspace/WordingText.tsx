import { useImperativeHandle, useLayoutEffect, useRef, type Ref, type TextareaHTMLAttributes } from 'react';
import { changedRange, displayText, typedRange } from './wordingBody';

type Props = Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, 'onChange'|'value'> & {
  text:string;
  purpose?:boolean;
  highlightChanges?:string;
  ref?:Ref<HTMLTextAreaElement>;
  onEdit:(change:ReturnType<typeof changedRange>)=>void;
};

const pending = /\[Enter [^\]\n]+\]/g;

function highlights(text:string, replacement?:string) {
  if (replacement) {
    const {start,end} = changedRange(text,replacement);
    return <>{text.slice(0,start)}<mark>{text.slice(start,end)}</mark>{text.slice(end)}</>;
  }
  return text.split(/(\[Enter [^\]\n]+\])/g).map((piece,i)=>i%2 ? <mark key={i}>{piece}</mark> : piece);
}

export function WordingText({text, onEdit, ref, purpose, highlightChanges, ...props}:Props) {
  const mirror = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  useImperativeHandle(ref,()=>field.current!,[]);
  const soft = useRef(false);
  useLayoutEffect(() => {
    const area = field.current!;
    const resize = () => {
      area.style.height = 'auto';
      area.style.height = (area.scrollHeight + 2) + 'px';
    };
    resize();
    if (typeof ResizeObserver === 'undefined') return;
    let width = area.offsetWidth;
    let frame: number | undefined;
    const observer = new ResizeObserver(() => {
      if (area.offsetWidth === width || frame !== undefined) return;
      // Writing the observed height synchronously would cause a second
      // notification in the same layout pass when the text wraps.
      frame = requestAnimationFrame(() => {
        frame = undefined;
        width = area.offsetWidth;
        resize();
      });
    });
    observer.observe(area);
    return () => {
      observer.disconnect();
      if (frame !== undefined) cancelAnimationFrame(frame);
    };
  },[text]);
  const visible = displayText(text);
  const control = <textarea ref={field} rows={2} className="wording-text" title="Enter for a paragraph · Shift+Enter for a line break"
    {...props} value={visible}
    onScroll={event=>{if (mirror.current) mirror.current.scrollTop=event.currentTarget.scrollTop;}}
    onClick={event=>{
      const area=event.currentTarget;
      if (!purpose || area.selectionStart!==area.selectionEnd) return;
      for (const match of visible.matchAll(pending)) {
        if (area.selectionStart>=match.index! && area.selectionStart<match.index!+match[0].length) {
          area.setSelectionRange(match.index!,match.index!+match[0].length);
          break;
        }
      }
    }}
    onKeyDown={e=>{soft.current = e.key === 'Enter' && e.shiftKey && !e.nativeEvent.isComposing;}}
    onKeyUp={()=>{soft.current = false;}}
    onChange={e=>{
      onEdit(typedRange(text, e.currentTarget.value, e.currentTarget.selectionStart, soft.current));
      soft.current = false;
    }}/>;
  if (!purpose) return control;
  return <div className="purpose-body">
    <div className="purpose-marks" ref={mirror} aria-hidden="true" data-compare={!!highlightChanges}>
      {highlights(visible,highlightChanges && displayText(highlightChanges))}
    </div>
    {control}
  </div>;
}
