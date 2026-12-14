import { useRef, type ReactNode } from 'react';
import { variableLabels } from '../../api/reportWording';
import { changedRange, displayText } from './wordingBody';

export type SelectionRange = {start:number; end:number};

export function templateParts(text:string) {
  const parts:{value:string; key?:string; start:number; end:number}[] = [];
  let start = 0;
  for (const match of text.matchAll(/\{\{([a-z_][a-z_0-9]*)\}\}/gi)) {
    const index = match.index!;
    if (index > start) parts.push({value:text.slice(start,index),start,end:index});
    const key = match[1];
    start = index+match[0].length;
    parts.push({key, value:variableLabels[key] ?? key, start:index, end:start});
  }
  if (start < text.length) parts.push({value:text.slice(start),start,end:text.length});
  return parts;
}

type Props = {
  text:string; values?:Record<string,string>; rendered?:string;
  onSelect?:(range:SelectionRange)=>void; highlightIds?:boolean; selectionLabel?:string; purposeFields?:boolean;
};

export const projectIdentifier = /\b(?:lot|batch|serial|part(?:[ \t]+(?:number|no\.?))?)[ \t]+([\w-]*\d[\w-]*)\b/gi;

// Keep the displayed text identical so the selection offsets below still
// point at the original template, including ranges crossing a highlight.
function highlightedText(text:string) {
  const result:ReactNode[] = [];
  let start=0;
  for (const match of text.matchAll(projectIdentifier)) {
    const end=match.index!+match[0].length;
    result.push(displayText(text.slice(start,end-match[1].length)),
      <mark key={end} className="wording-identifier">{match[1]}</mark>);
    start=end;
  }
  return [...result,displayText(text.slice(start))];
}

export function WordingPreview({text,values,rendered,onSelect,highlightIds,selectionLabel,purposeFields}:Props) {
  const ref = useRef<HTMLDivElement>(null);
  const parts = templateParts(text);
  // Never reconstruct a decision or change a unit to produce highlighting.
  // The authoritative project rendering must match the marked copy exactly.
  if (rendered && parts.map(p=>p.key ? values?.[p.key] : p.value).join('') !== rendered) {
    return <div className="wording-preview">{displayText(rendered)}</div>;
  }
  function readRange() {
    const root = ref.current;
    const selection = window.getSelection();
    if (!root || !onSelect || !selection?.rangeCount) return;
    const range = selection.getRangeAt(0);
    if (!root.contains(range.commonAncestorContainer)) return;
    const prefix = range.cloneRange();
    prefix.selectNodeContents(root);
    prefix.setEnd(range.startContainer, range.startOffset);
    const left = prefix.toString().length;
    const right = left + range.toString().length;
    function offset(position:number, end:boolean) {
      for (const part of parts) {
        if (!position) return part.start;
        if (position < part.value.length) {
          if (part.key) return end ? part.end : part.start;
          return part.start+position;
        }
        position -= part.value.length;
      }
      return text.length;
    }
    onSelect({start:offset(left,false),end:offset(right,true)});
  }
  return <div className="wording-preview" ref={ref} onMouseUp={readRange} onKeyUp={readRange}
    aria-label={onSelect ? selectionLabel ?? 'Reusable wording' : undefined} tabIndex={onSelect ? 0 : undefined}>
    {parts.map(p => p.key ? <mark key={p.start} data-filled={!!rendered || (purposeFields && Object.hasOwn(variableLabels,p.key))} title={values?.[p.key]}>
      {rendered ? values?.[p.key] : p.value}</mark> : highlightIds ? highlightedText(p.value) : displayText(p.value))}
  </div>;
}

export function WordingDifference({before,after}:{before:string;after:string}) {
  const previous = templateParts(before).map(p=>p.value).join('');
  const next = templateParts(after).map(p=>p.value).join('');
  const {start,end,inserted} = changedRange(previous,next);
  if (!inserted && start === end) return null;
  const left = previous.slice(0,start).search(/\S*$/);
  const right = previous.slice(end).match(/^\S*/)?.[0] ?? '';
  return <div className="wording-difference">
    <span>Previous</span><del>{displayText(previous.slice(left,end)+right) || '(empty)'}</del>
    <span>Proposed</span><ins>{displayText(previous.slice(left,start)+inserted+right) || '(empty)'}</ins>
  </div>;
}
