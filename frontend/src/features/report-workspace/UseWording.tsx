import { useLayoutEffect, useRef, useState } from 'react';
import type { WordingContext, WordingTemplate } from '../../api/reportWording';
import { scenarioLabels, variableLabels } from '../../api/reportWording';
import { ActionBar, ActionButton, IconButton, SearchField } from '../../components/common/Actions';
import { templateParts, WordingDifference, WordingPreview } from './WordingPreview';

type Props = {
  context:WordingContext; current:string; original:string; protectedBody:boolean;
  selected?:string; disabled:boolean; generatedPrefix?:string;
  apply:(text:string, patternId:string, message:string, generatedPrefix?:string)=>void; manage:()=>void; close:()=>void;
};

const normalized = (text:string)=>text.trim().replace(/\s+/g,' ').toLowerCase();

// A template may already include a paragraph the author wants to keep.
// Remove only the generated duplicate, never the author's text or breaks.
function beforeNote(next:string, note:string) {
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

// The server has already resolved trusted values. In a Purpose draft the
// remaining tokens must never fall back to unverified project information.
function purposeDraft(item:WordingTemplate, values:Record<string,string>) {
  if (item.chapter !== 1 || item.rendered || !item.draft) return;
  const parts = templateParts(item.draft);
  const fields = [...new Set(parts.flatMap(part=>part.key ? [part.key] : []))];
  const text = parts.map(part=>part.key ? (values[part.key]?.trim() || '{{'+part.key+'}}') : part.value).join('');
  return {text,fields};
}

function planFor(item:WordingTemplate, {context,current,original,protectedBody,generatedPrefix}:Props, draft?:string):Plan {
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

function choices(templates:WordingTemplate[], recommended?:string) {
  const recent = templates.filter(t=>t.id !== recommended && t.last_used)
    .sort((a,b)=>b.last_used!.localeCompare(a.last_used!)).slice(0,5);
  const remaining = templates.filter(t=>t.id !== recommended && !recent.includes(t));
  return [
    {label:'Recommended',items:templates.filter(t=>t.id === recommended)},
    {label:'Recently used',items:recent},
    {label:'More templates',items:remaining.filter(t=>t.rendered)},
    {label:'Check requirements',items:remaining.filter(t=>!t.rendered)},
  ].filter(group=>group.items.length);
}

export function UseWording(props:Props) {
  const {context,current,apply,close,manage,disabled,protectedBody} = props;
  const [id,setId] = useState(props.selected || context.selected_id);
  const [query,setQuery] = useState('');
  const [draftValues,setDraftValues] = useState<Record<string,Record<string,string>>>({});
  const [confirm,setConfirm] = useState<{id:string;current:string}>();
  const groups = choices(context.templates.filter(t=>
    [t.name,t.text,t.rendered,scenarioLabels[t.scenario]].some(value=>value?.toLowerCase().includes(query.trim().toLowerCase()))
  ),context.selected_id);
  const templates = groups.flatMap(group=>group.items);
  const selected = templates.find(t=>t.id === id) ?? templates[0];
  const values = draftValues[selected?.id] ?? {};
  const draft = selected && purposeDraft(selected,values);
  const proposed = draft?.text ?? selected?.rendered;
  const plan = selected && planFor(selected,props,draft?.text);
  const reviewing = selected && confirm?.id === selected.id && confirm.current === current;
  const replace = () => setConfirm({id:selected.id,current});
  const selection = useRef<HTMLDivElement>(null);
  const draftId = draft && selected.id;
  useLayoutEffect(()=>{
    // Leave focus on the user's control, but keep the draft actions above
    // the fixed report footer when the comparison expands or a draft opens.
    if (draftId && !document.activeElement?.matches('input[type="search"]')) {
      selection.current?.scrollIntoView?.({block:'nearest'});
    }
  },[draftId,reviewing]);
  return <div className="wording-panel" role="region" aria-label="Choose a template">
    <div className="wording-row">
      <SearchField label="Search templates" placeholder="Search templates" value={query}
        onChange={e=>{setQuery(e.target.value); setConfirm(undefined);}}/>
      <ActionButton icon="library" variant="quiet" onClick={manage}>Manage templates</ActionButton>
      <IconButton icon="close" label="Close template selection" variant="quiet" onClick={close}/>
    </div>
    {!selected ? <p>No matching templates.</p> : <div className="wording-choices">
      <div className="wording-list">
        {groups.map(group=><div key={group.label}>
          <b>{group.label}</b>
          {group.items.map(item=><button type="button" key={item.id} className="wording-option"
            aria-pressed={item.id === selected.id} onClick={()=>{setId(item.id); setConfirm(undefined);}}>
            {item.name}{item.preferred ? ' · Preferred' : ''}
          </button>)}
        </div>)}
      </div>
      <div className="wording-selection" ref={selection}>
        <strong>{draft ? 'Draft for this project' : 'Preview for this project'}</strong>
        {draft ? <>
          <WordingPreview text={draft.text}/>
          {selected.reason && selected.reason !== context.reason && <p>{selected.reason}</p>}
          {draft.fields.length > 0 && <div className="wording-draft-fields">
            {draft.fields.map(key=><label key={key}>{variableLabels[key] ?? key}
              <input type="text" value={values[key] ?? ''} placeholder="Leave blank to fill in the chapter"
                disabled={disabled} onChange={event=>{
                  setDraftValues({...draftValues,[selected.id]:{...values,[key]:event.target.value}});
                  setConfirm(undefined);
                }}/>
            </label>)}
          </div>}
        </> : <WordingPreview text={selected.text} values={context.values} rendered={selected.rendered}/>}
        {'blocked' in plan ? (selected.chapter === 1 && plan.blocked === context.reason ? null :
          <p role="status">{plan.blocked}</p>) : <>
          {reviewing ? <>
            <WordingDifference before={current} after={proposed!}/>
            <p>This replaces the entire chapter, including your manual changes.</p>
          </> : plan.help && <p>{plan.help}</p>}
          <ActionBar className="wording-end" label="Apply template">
            {reviewing && <ActionButton onClick={()=>setConfirm(undefined)}>Cancel</ActionButton>}
            {!reviewing && plan.insert && !protectedBody &&
              <ActionButton variant="quiet" onClick={replace}>Replace all instead…</ActionButton>}
            {!reviewing && plan.insertion && <ActionButton icon="plus" disabled={disabled}
              onClick={()=>apply(plan.insertion!.value,selected.id,'Inserted before your existing text.',plan.insertion!.prefix)}>
              Insert before my text</ActionButton>}
            <ActionButton icon={plan.insert && !reviewing ? 'plus' : 'copy'} variant="primary" disabled={disabled}
              onClick={()=>{
                if (reviewing) apply(proposed!,selected.id,'Chapter wording replaced.');
                else if (plan.review) replace();
                else apply(plan.value,selected.id,plan.message,plan.prefix);
              }}>{reviewing ? 'Replace entire chapter' : plan.label}</ActionButton>
          </ActionBar>
        </>}
      </div>
    </div>}
  </div>;
}
