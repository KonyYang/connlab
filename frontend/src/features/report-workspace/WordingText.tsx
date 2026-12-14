import { useImperativeHandle, useLayoutEffect, useRef, type Ref, type TextareaHTMLAttributes } from 'react';
import { displayText, typedRange, type changedRange } from './wordingBody';

type Props = Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, 'onChange'|'value'> & {
  text:string;
  ref?:Ref<HTMLTextAreaElement>;
  onEdit:(change:ReturnType<typeof changedRange>)=>void;
};

export function WordingText({text, onEdit, ref, ...props}:Props) {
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
    const observer = new ResizeObserver(() => {
      if (area.offsetWidth === width) return;
      width = area.offsetWidth;
      resize();
    });
    observer.observe(area);
    return () => observer.disconnect();
  },[text]);
  return <textarea ref={field} rows={2} className="wording-text" title="Enter for a paragraph · Shift+Enter for a line break"
    {...props} value={displayText(text)}
    onKeyDown={e=>{soft.current = e.key === 'Enter' && e.shiftKey && !e.nativeEvent.isComposing;}}
    onKeyUp={()=>{soft.current = false;}}
    onChange={e=>{
      onEdit(typedRange(text, e.currentTarget.value, e.currentTarget.selectionStart, soft.current));
      soft.current = false;
    }}/>;
}
