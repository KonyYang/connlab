import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { ActionButton, IconButton, SearchField } from '../../components/common/Actions';
import { UiIcon } from '../../components/common/UiIcon';
import { beforeNote, planFor, type WordingProps } from './wordingPlan';
import { choiceCaption, composePurpose, fieldName, filters, promptFor, purposeChoices, purposeHighlights, type Filter } from './purposeSearch';
import { usePurposeField } from './purposeSession';
import { usePurposeHistory } from './usePurposeHistory';
import { displayText } from './wordingBody';
import './findPurpose.css';

type Props = Omit<WordingProps,'apply'> & {
  projectId:string; compare:(proposed?:string)=>void;
  apply:(...args:Parameters<WordingProps['apply']>)=>boolean;
};

function Highlight({text,query}:{text:string;query:string}):ReactNode {
  return purposeHighlights(text,query).map((part,i)=>part.match ? <mark key={i}>{part.text}</mark> : part.text);
}

function ProjectPreview({draft,fields,change}:{
  draft:ReturnType<typeof composePurpose>; fields:Record<string,string>; change:(key:string,value:string)=>void;
}) {
  return <div className="wording-preview purpose-preview" role="region" aria-label="Current project preview">
    {draft.parts.map((part,i)=>{
      if (!part.key) return part.filled
        ? <mark key={i} data-filled="true" title={part.source}>{part.value}</mark>
        : displayText(part.value);
      const key = part.key;
      const label = part.label ?? fieldName(key);
      const prompt = part.prompt ?? promptFor(key);
      return <input type="text" key={i} aria-label={label} placeholder={prompt} value={fields[key] ?? ''}
        data-complete={!!fields[key]?.trim()}
        style={{width:Math.max(prompt.length,part.value.length)+3+'ch'}}
        onChange={e=>change(key,e.target.value)}/>;
    })}
  </div>;
}

function ApplyOptions({disabled,insert,append,replace}:{
  disabled:boolean; insert:()=>void; append:()=>void; replace?:(()=>void);
}) {
  const [open,setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  return <div className="purpose-options" onBlur={e=>{
    if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false);
  }} onKeyDown={e=>{
    if (open && e.key==='Escape') {e.stopPropagation();setOpen(false);trigger.current?.focus();}
  }}>
    <IconButton icon="chevron-down" variant="primary" label="More apply options" size="standard"
      ref={trigger} disabled={disabled} aria-expanded={open} onClick={()=>setOpen(!open)}/>
    {open && <div role="group" aria-label="Apply options">
      <ActionButton variant="quiet" icon="arrow-up" onClick={insert}>Insert before</ActionButton>
      <ActionButton variant="quiet" icon="arrow-down" onClick={append}>Append after</ActionButton>
      {replace && <ActionButton variant="quiet" icon="copy" onClick={replace}>Replace text…</ActionButton>}
    </div>}
  </div>;
}

export function FindPurpose(props:Props) {
  const {context,apply,projectId,manage,disabled,current,protectedBody,compare} = props;
  const [query,setQuery] = usePurposeField('query','');
  const [filter,setFilter] = usePurposeField<Filter>('filter','All');
  const [id,setId] = usePurposeField('choice',context.selected_id);
  const [original,setOriginal] = usePurposeField('original',false);
  const [manual,setManual] = usePurposeField<Record<string,Record<string,string>>>('manual',{});
  const [applied,setApplied] = usePurposeField<Record<string,string>>('appliedPreview',{});
  // Explicitly previewing a template from the library takes priority over the last search.
  useLayoutEffect(()=>{
    if (!props.selected) return;
    setId(props.selected); setFilter('All'); setQuery(''); setOriginal(false);
  },[props.selected,setId,setFilter,setQuery,setOriginal]);
  const [confirmation,setConfirmation] = useState<{id:string;before:string;after:string}>();
  const file = useRef<HTMLInputElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const history = usePurposeHistory(projectId,query.trim(),filter!=='Templates',id);
  const rows = useMemo(()=>purposeChoices(context,history.items,filter,query,id),[context,history.items,filter,query,id]);
  const selected = rows.find(row=>row.item.id===id)?.item ?? rows[0]?.item;
  const source = selected?.source;
  const fields = selected && manual[selected.id] || {};
  const draft = selected && composePurpose(selected,context,fields);
  const proposed = draft?.text;
  const valueSources = [...new Set(draft?.parts.flatMap(part=>part.source ? [part.source] : []))];
  const plan = selected && planFor(selected,props,proposed);
  const reviewing = !!confirmation && confirmation.id===selected?.id && confirmation.before===current &&
    confirmation.after===proposed;
  const label = selected && (source ? selected.name+' · '+choiceCaption(selected) : selected.name);
  const message = 'Applied from '+label;
  const previewEdited = !!selected && !!proposed && Object.keys(fields).length>0 &&
    !current.includes(proposed) && proposed!==(applied[selected.id] ?? composePurpose(selected,context,{}).text);
  const explanation = source?.warnings.join(' ') || (selected?.reason!==context.reason && !context.basis_review && selected?.reason);
  const help = draft?.pending ? 'Fill in now or edit after applying.' :
    !source && selected?.scenario!==context.scenario && !context.reason && !explanation ? 'Check the test purpose and basis for this project.' : '';

  useEffect(()=>{
    compare(reviewing ? proposed : undefined);
    return ()=>compare(undefined);
  },[reviewing,proposed,compare]);
  useLayoutEffect(()=>{
    if (!reviewing) return;
    panel.current?.querySelector<HTMLButtonElement>('.purpose-main-action > button')?.focus({preventScroll:true});
  },[reviewing]);
  useLayoutEffect(()=>{
    const list = panel.current?.querySelector<HTMLElement>('.purpose-results');
    const active = list?.querySelector<HTMLElement>('[aria-pressed=true]');
    if (!list || !active) return;
    const top = active.getBoundingClientRect().top - list.getBoundingClientRect().top;
    if (top<0 || top+active.offsetHeight>list.clientHeight) list.scrollTop+=top;
  },[selected?.id,query,filter,reviewing]);

  // Reflow after selecting long text, and after switching a docked window
  // from side-by-side to stacked. Never scroll away from a search being typed.
  useLayoutEffect(()=>{
    if (typeof ResizeObserver==='undefined') return;
    const root = panel.current!;
    const reveal = () => {
      if (!root.contains(document.activeElement) || document.activeElement?.matches('input[type=search]')) return;
      if (document.activeElement?.closest('.purpose-original')) return;
      const apply = root.querySelector<HTMLElement>('.purpose-apply');
      if (apply && apply.getBoundingClientRect().bottom > window.innerHeight-100) {
        apply.scrollIntoView({block:'nearest'});
      }
    };
    const observer = new ResizeObserver(reveal);
    observer.observe(root);
    reveal();
    return ()=>observer.disconnect();
  },[selected?.id,reviewing,id]);

  function reset(next?:string) {
    history.cancelFile();
    setId(next); setOriginal(false); setConfirmation(undefined);
  }
  function review() {
    setId(selected!.id);
    setConfirmation({id:selected!.id,before:current,after:proposed!});
  }
  function activate() {
    if (!selected || !plan || 'blocked' in plan || !proposed) return;
    if (!reviewing && plan.review) {review();return;}
    usePreview(reviewing ? proposed : plan.value, reviewing ? undefined : plan.prefix);
  }
  function insert(after:boolean) {
    const {prefix,value} = beforeNote(proposed!,'\n'+current);
    if (!prefix.trim()) return;
    usePreview(after ? current+'\n'+prefix : value,after ? undefined : prefix);
  }
  function usePreview(value:string,prefix?:string) {
    if (!selected || !proposed || !apply(value,selected.id,message,prefix)) return;
    setId(selected.id);setConfirmation(undefined);
    setApplied({...applied,[selected.id]:proposed});
  }

  return <div ref={panel} className="wording-panel purpose-find" role="region" aria-label="Find wording"
    onKeyDown={e=>{
      if (e.key==='Escape' && reviewing) {e.stopPropagation(); setConfirmation(undefined);}
    }}>
    {!reviewing && <>
      <div className="wording-row purpose-search">
        <SearchField label="Search wording" placeholder="Project, product, test, specification or wording"
          value={query} maxLength={200} onChange={e=>{setQuery(e.target.value);reset();}}/>
        <ActionButton icon="library" variant="quiet" onClick={manage}>Manage templates</ActionButton>
      </div>
      <div className="purpose-filters" role="group" aria-label="Filter wording">
        {filters.map(name=><ActionButton key={name} size="compact" variant="quiet" aria-pressed={name===filter}
          onClick={()=>{setFilter(name);reset();}}>{name}</ActionButton>)}
        <input hidden type="file" ref={file} aria-label="Read Word file" accept=".docx" onChange={async e=>{
          const doc = e.currentTarget.files?.[0];
          e.currentTarget.value='';
          if (!doc) return;
          const result = await history.inspect(doc);
          if (result) {setFilter('All');setQuery('');reset(result.id);}
        }}/>
        <ActionButton variant="quiet" size="compact" icon="folder" busy={history.busy} onClick={()=>file.current?.click()}>
          {history.busy ? 'Reading Word…' : 'From Word file…'}</ActionButton>
      </div>
      {history.fileError && <p role="alert">{history.fileError}</p>}
      {history.error && filter!=='Templates' && <div className="wording-row">
        <span role="alert">{history.error}</span>
        <ActionButton icon="refresh" size="compact" onClick={history.retry}>Retry history</ActionButton>
      </div>}
    </>}
    <div className={reviewing ? 'purpose-review' : 'wording-choices purpose-split'}>
      {!reviewing && <div className="wording-list purpose-results">
        {rows.map(({item,summary,detail})=><button type="button" className="wording-option" key={item.id}
          aria-label={item.source ? [item.name,choiceCaption(item),detail].filter(Boolean).join(' · ') : item.name}
          aria-pressed={item.id===selected?.id} title={item.source?.location || summary} onClick={()=>{reset(item.id);panel.current?.querySelector('.purpose-apply')?.scrollIntoView?.({block:'nearest'});}}>
          <UiIcon name={item.source ? 'file' : 'library'}/>
          <strong><Highlight text={item.name} query={query}/></strong>
          <small><Highlight text={choiceCaption(item)} query={query}/></small>
          {detail && <span className="purpose-result-detail"><Highlight text={detail} query={query}/></span>}
          <span><Highlight text={summary} query={query}/></span>
        </button>)}
        {!selected && !history.loading && <p>No matching wording.</p>}
        {history.loading && <small role="status">Reading report sources…</small>}
        {!!history.skipped && <small>{history.skipped} unreadable or unsupported reports skipped.</small>}
        {history.more && <ActionButton variant="quiet" size="compact" onClick={history.more}>Search more reports</ActionButton>}
      </div>}
      {selected && draft && plan && <div className="purpose-selection" onFocus={()=>setId(selected.id)}>
        <div className="wording-row">
          <strong>{reviewing ? 'Replace your edited text?' : 'Preview for this project'}</strong>
          {reviewing && <small>{label}</small>}
        </div>
        <ProjectPreview draft={draft} fields={fields} change={(key,value)=>{
          setId(selected.id);
          setManual({...manual,[selected.id]:{...fields,[key]:value}});setConfirmation(undefined);
        }}/>
        {!!valueSources.length && <ul className="purpose-preview-notes" aria-label="Project sources">
          {valueSources.map(label=><li key={label}>{label}</li>)}
        </ul>}
        {draft.notes.map(note=><small key={note}>{note}</small>)}
        {explanation && <small className="purpose-caution">{explanation}</small>}
        <div className="purpose-apply">
          <small role="status">
            {previewEdited && <strong>Preview changes not applied. </strong>}
            {'blocked' in plan ? plan.blocked : reviewing ? 'Replace the current text with this preview?' :
              help || (plan.review ? 'Review before replacing your edits.' :
                plan.insert || plan.prefix && current!==props.original ? plan.help : '')}
          </small>
          {reviewing && <ActionButton onClick={()=>setConfirmation(undefined)}>Cancel</ActionButton>}
          <div className="purpose-main-action">
            <ActionButton variant="primary" disabled={disabled || history.busy || 'blocked' in plan}
              onClick={activate}>{reviewing ? 'Replace text' : 'Apply to Purpose'}</ActionButton>
            {!reviewing && current.trim() && !protectedBody && <ApplyOptions key={selected.id}
              disabled={disabled || history.busy || 'blocked' in plan} insert={()=>insert(false)}
              append={()=>insert(true)} replace={'insert' in plan && plan.insert ? review : undefined}/>}
          </div>
        </div>
        {source && !reviewing && <details className="purpose-original" open={original}>
          <summary onClick={e=>{e.preventDefault();setOriginal(!original);}}>Historical original</summary>
          <div className="wording-preview purpose-preview" role="region" aria-label="Historical original"
            tabIndex={0}>{displayText(source.original)}</div>
          <small>{source.location}</small>
          {selected.copies?.map(copy=><small key={copy.id}>Same wording · {copy.location}</small>)}
        </details>}
      </div>}
    </div>
  </div>;
}
