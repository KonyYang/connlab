import { useImperativeHandle, useLayoutEffect, useRef, type Ref, type TextareaHTMLAttributes } from 'react';
import { displayText, typedRange } from './wordingBody';
import { inlinePurposeField } from './purposeSearch';

type Props = Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, 'onChange'|'value'> & {
  text:string;
  purpose?:boolean;
  templateMarks?:{start:number;end:number}[];
  ref?:Ref<HTMLTextAreaElement>;
  onEdit:(change:ReturnType<typeof typedRange>)=>void;
};

function highlights(text:string) {
  return text.split(inlinePurposeField).map((piece,i)=>i%2 ? <mark key={i}>{piece}</mark> : piece);
}

function templateHighlights(text:string, marks:NonNullable<Props['templateMarks']>) {
  let start = 0;
  const highlighted = marks.map(mark=>{
    const before = text.slice(start,mark.start);
    start = mark.end;
    return <span key={mark.start}>{before}<mark>{text.slice(mark.start,mark.end)}</mark></span>;
  });
  return <>{highlighted}{text.slice(start)}{'\n'}</>;
}

export function WordingText({text, onEdit, ref, purpose, templateMarks, ...props}:Props) {
  const mirror = useRef<HTMLDivElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  useImperativeHandle(ref,()=>field.current!,[]);
  const soft = useRef(false);
  useLayoutEffect(() => {
    const area = field.current!;
    const resize = () => {
      area.style.height = 'auto';
      area.style.height = (area.scrollHeight + 2) + 'px';
      if (templateMarks && mirror.current) {
        // Match the usable text width when a long template needs a scrollbar.
        mirror.current.style.inlineSize = (area.clientWidth + 2) + 'px';
      }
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
  },[text,templateMarks]);
  const visible = displayText(text);
  const control = <textarea ref={field} rows={2} className="wording-text" title="Enter for a paragraph · Shift+Enter for a line break"
    {...props} value={visible}
    onScroll={event=>{if (mirror.current) mirror.current.scrollTop=event.currentTarget.scrollTop;}}
    onClick={event=>{
      const area=event.currentTarget;
      if (!purpose || area.selectionStart!==area.selectionEnd) return;
      for (const match of visible.matchAll(inlinePurposeField)) {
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
  if (!purpose && !templateMarks) return control;
  return <div className={templateMarks ? "purpose-body purpose-template-text" : "purpose-body"}>
    <div className="purpose-marks" ref={mirror} aria-hidden="true">
      {templateMarks ? templateHighlights(visible,templateMarks) : highlights(visible)}
    </div>
    {control}
  </div>;
}
