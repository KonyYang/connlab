import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { ActionButton, IconButton, SearchField } from '../../components/common/Actions';
import { UiIcon } from '../../components/common/UiIcon';
import { beforeNote, planFor, type WordingProps } from './wordingPlan';
import { choiceCaption, composePurpose, fieldName, filters, promptFor, purposeChoices, type Filter } from './purposeSearch';
import { usePurposeField } from './purposeSession';
import { usePurposeHistory } from './usePurposeHistory';
import { displayText } from './wordingBody';
import './findPurpose.css';

type Props = WordingProps & {projectId:string; saveTemplate:ReactNode; compare:(proposed?:string)=>void};

function ProjectPreview({draft,fields,change}:{
  draft:ReturnType<typeof composePurpose>; fields:Record<string,string>; change:(key:string,value:string)=>void;
}) {
  return <div className="wording-preview purpose-preview">
    {draft.parts.map((part,i)=>part.key ? <input type="text" key={i}
      aria-label={fieldName(part.key)} placeholder={promptFor(part.key)} value={fields[part.key] ?? ''}
      style={{width:Math.max(promptFor(part.key).length,part.value.length)+3+'ch'}}
      onChange={e=>change(part.key!,e.target.value)}/> :
      part.filled ? <mark key={i} data-filled="true">{part.value}</mark> : displayText(part.value))}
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
  const {context,apply,projectId,saveTemplate,manage,disabled,current,protectedBody,compare} = props;
  const [query,setQuery] = usePurposeField('query','');
  const [filter,setFilter] = usePurposeField<Filter>('filter','All');
  const [id,setId] = usePurposeField('choice',context.selected_id);
  const [original,setOriginal] = usePurposeField('original',false);
  const [manual,setManual] = usePurposeField<Record<string,Record<string,string>>>('manual',{});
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
  const plan = selected && planFor(selected,props,proposed);
  const reviewing = !!confirmation && confirmation.id===selected?.id && confirmation.before===current &&
    confirmation.after===proposed;
  const label = selected && (source ? selected.name+' · '+choiceCaption(selected) : selected.name);
  const message = 'Applied from '+label;
  const isOriginal = original && !!source;
  const explanation = source?.warnings.join(' ') || (selected?.reason!==context.reason && !context.basis_review && selected?.reason);
  const help = draft?.pending ? 'Fill in now or edit after applying.' :
    selected?.scenario!==context.scenario && !context.reason && !explanation ? 'Check the test purpose and basis for this project.' : '';

  useEffect(()=>{
    compare(reviewing ? proposed : undefined);
    return ()=>compare(undefined);
  },[reviewing,proposed,compare]);
  useLayoutEffect(()=>{
    if (!reviewing) return;
    panel.current?.querySelector<HTMLButtonElement>('.purpose-apply > button')?.focus({preventScroll:true});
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
      const apply = root.querySelector<HTMLElement>('.purpose-apply');
      if (apply && apply.getBoundingClientRect().bottom > window.innerHeight-100) {
        apply.scrollIntoView({block:'nearest'});
      }
    };
    const observer = new ResizeObserver(reveal);
    observer.observe(root);
    reveal();
    return ()=>observer.disconnect();
  },[selected?.id,reviewing,isOriginal,id]);

  function reset(next?:string) {
    history.cancelFile();
    setId(next); setOriginal(false); setConfirmation(undefined);
  }
  function review() {
    setOriginal(false);
    setId(selected!.id);
    setConfirmation({id:selected!.id,before:current,after:proposed!});
  }
  function activate() {
    if (!selected || !plan || 'blocked' in plan || !proposed) return;
    setId(selected.id); setOriginal(false); setConfirmation(undefined);
    if (reviewing) apply(proposed,selected.id,message);
    else if (plan.review) review();
    else apply(plan.value,selected.id,message,plan.prefix);
  }
  function insert(after:boolean) {
    const {prefix,value} = beforeNote(proposed!,'\n'+current);
    if (!prefix.trim()) return;
    setId(selected!.id); setOriginal(false); setConfirmation(undefined);
    if (after) apply(current+'\n'+prefix,selected!.id,message);
    else apply(value,selected!.id,message,prefix);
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
        {saveTemplate}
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
        {rows.map(({item,summary})=><button type="button" className="wording-option" key={item.id}
          aria-label={item.source ? item.name+' · '+choiceCaption(item) : item.name}
          aria-pressed={item.id===selected?.id} title={item.source?.location || summary} onClick={()=>{reset(item.id);panel.current?.querySelector('.purpose-apply')?.scrollIntoView?.({block:'nearest'});}}>
          <UiIcon name={item.source ? 'file' : 'library'}/>
          <strong>{item.name}</strong><small>{choiceCaption(item)}</small>
          <span>{summary}</span>
        </button>)}
        {!selected && !history.loading && <p>No matching wording.</p>}
        {history.loading && <small role="status">Reading report sources…</small>}
        {!!history.skipped && <small>{history.skipped} unreadable or unsupported reports skipped.</small>}
        {history.more && <ActionButton variant="quiet" size="compact" onClick={history.more}>Search more reports</ActionButton>}
      </div>}
      {selected && draft && plan && <div className="purpose-selection" onFocus={()=>setId(selected.id)}>
        <div className="wording-row">
          <strong>{reviewing ? 'Replace your edited text?' : isOriginal ? 'Original wording' : 'Preview for this project'}</strong>
          {reviewing ? <small>{label}</small> : source && <ActionButton size="compact" variant="quiet"
            icon={isOriginal ? 'arrow-left' : 'file'} onClick={()=>{setId(selected.id);setOriginal(!original);}}>
            {isOriginal ? 'Back to preview' : 'View original'}</ActionButton>}
        </div>
        {source && isOriginal ? <>
          <div className="wording-preview purpose-preview">{displayText(source.original)}</div>
          <small>{source.location}</small>
          {selected.copies?.map(copy=><small key={copy.id}>Same wording · {copy.location}</small>)}
        </> : <ProjectPreview draft={draft} fields={fields} change={(key,value)=>{
          setId(selected.id);
          setManual({...manual,[selected.id]:{...fields,[key]:value}});setConfirmation(undefined);
        }}/>}
        {explanation && <small className="purpose-caution">{explanation}</small>}
        <div className="purpose-apply">
          <small role="status">{'blocked' in plan ? plan.blocked : reviewing ? 'Replace the current text with this wording?' :
            isOriginal ? 'Apply uses this project’s values.' : help || (plan.review ? 'Review before replacing your edits.' :
              plan.insert || plan.prefix && current!==props.original ? plan.help : '')}</small>
          {reviewing && <ActionButton onClick={()=>setConfirmation(undefined)}>Cancel</ActionButton>}
          <div className="purpose-main-action">
            <ActionButton variant="primary" disabled={disabled || history.busy || 'blocked' in plan}
              onClick={activate}>{reviewing ? 'Replace text' : 'Apply'}</ActionButton>
            {!reviewing && current.trim() && !protectedBody && <ApplyOptions key={selected.id}
              disabled={disabled || history.busy || 'blocked' in plan} insert={()=>insert(false)}
              append={()=>insert(true)} replace={'insert' in plan && plan.insert ? review : undefined}/>}
          </div>
        </div>
      </div>}
    </div>
  </div>;
}
