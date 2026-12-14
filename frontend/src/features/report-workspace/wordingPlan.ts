import type { WordingContext, WordingTemplate } from '../../api/reportWording';

export type WordingProps = {
  context:WordingContext; current:string; original:string; protectedBody:boolean;
  selected?:string; disabled:boolean; generatedPrefix?:string;
  apply:(text:string, patternId:string, message:string, generatedPrefix?:string)=>void; manage:()=>void; close:()=>void;
};

const normalized = (text:string)=>text.trim().replace(/\s+/g,' ').toLowerCase();

// A template may already include a paragraph the author wants to keep.
// Remove only the generated duplicate, never the author's text or breaks.
export function beforeNote(next:string, note:string) {
  const kept = new Set(note.split('\n').map(normalized).filter(Boolean));
  const prefix = next.split('\n').filter(line=>!kept.has(normalized(line))).join('\n');
  return {value:prefix+note,prefix};
}

function isNote(text:string) {
  return /^(?:only\b|notes?\b|retain\b|remarks?\b|(?:the )?samples? from (?:lot|batch)\b|(?:lot|batch|scope)\s*[:#]|备注|说明|仅限)/i.test(text.trim());
}

type Plan = {blocked:string} | {
  label:string; value:string; message:string; help?:string; prefix?:string;
  insert?:boolean; review?:boolean; insertion?:ReturnType<typeof beforeNote>;
};

export function planFor(item:WordingTemplate, {context,current,original,protectedBody,generatedPrefix}:WordingProps, draft?:string):Plan {
  const next = draft ?? item.rendered;
  if (!next || (!draft && (context.reason || item.reason))) {
    return {blocked:context.reason || item.reason || 'Check project information before using this wording.'};
  }
  if (normalized(current).includes(normalized(next))) return {blocked:'This wording is already in the chapter.'};
  const clean = current === original;
  if (!protectedBody && (!current.trim() || (clean && context.origin === 'placeholder'))) {
    return {label:'Apply template', value:next, message:'Template applied.'};
  }
  const known = generatedPrefix && current.startsWith(generatedPrefix) ? generatedPrefix :
    clean && context.origin === 'system' ? original :
    context.origin === 'system' && current.startsWith(original) && /\s/.test(current.charAt(original.length)) ? original : '';
  if (known && !protectedBody) {
    const note = current.slice(known.length);
    const replacement = beforeNote(next,note);
    if (!replacement.prefix.trim() || replacement.value === current) return {blocked:'This wording is already in the chapter.'};
    return {label:'Replace system wording', ...replacement, message:'System wording replaced.',
      help:note ? 'Your additional text will remain.' : 'Only the generated wording will change.'};
  }
  const insertion = beforeNote(next,'\n'+current);
  if (!insertion.prefix.trim()) return {blocked:'This wording is already in the chapter.'};
  if (!protectedBody && !isNote(current)) {
    return {label:'Review replacement', value:next, review:true, insertion, message:'Chapter wording replaced.'};
  }
  return {label:'Insert before my text',...insertion,message:'Inserted before your existing text.',
    help:protectedBody ? 'Insert at the first editable paragraph. Protected Word content will stay in place.'
      : 'Your existing text will stay below the new wording.', insert:true};
}
