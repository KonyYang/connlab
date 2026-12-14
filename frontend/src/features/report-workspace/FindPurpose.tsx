import { useLayoutEffect, useMemo, type ReactNode } from 'react';
import { scenarioLabels, type WordingContext } from '../../api/reportWording';
import { ActionButton, SearchField } from '../../components/common/Actions';
import { UiIcon } from '../../components/common/UiIcon';
import { composePurpose, fieldName, promptFor, purposeChoices, purposeHighlights } from './purposeSearch';
import { usePurposeField } from './purposeSession';
import { displayText } from './wordingBody';
import './findPurpose.css';

type Props = {
  context:WordingContext; current:string; selected?:string; disabled:boolean; protectedBody:boolean;
  apply:(text:string,templateId:string,message:string)=>boolean; manage:()=>void;
};
type Draft = ReturnType<typeof composePurpose>;
const pageSize = 4;

function Highlight({text,query}:{text:string;query:string}):ReactNode {
  return purposeHighlights(text,query).map((part,i)=>part.match ? <mark key={i}>{part.text}</mark> : part.text);
}

function ProjectPreview({draft,fields,change}:{
  draft:Draft; fields:Record<string,string>; change:(key:string,value:string)=>void;
}) {
  return <div className="wording-preview purpose-preview" role="region" aria-label="Current project preview">
    {draft.parts.map((part,i)=>{
      if (!part.key) return part.filled
        ? <mark key={i} data-filled="true" title={[part.label,part.source].filter(Boolean).join(' · ')}>{part.value}</mark>
        : displayText(part.value);
      const key = part.key;
      const label = part.label ?? fieldName(key);
      const prompt = part.prompt ?? promptFor(key);
      return <input key={i} type="text" aria-label={label} placeholder={prompt} value={fields[key] ?? ''}
        data-complete={!!fields[key]?.trim()} size={Math.min(48,Math.max(12,prompt.length,part.value.length)+1)}
        onChange={event=>change(key,event.target.value)}/>;
    })}
  </div>;
}

export function FindPurpose({context,current,selected:previewId,protectedBody,disabled,apply,manage}:Props) {
  const [query,setQuery] = usePurposeField('query','');
  const [id,setId] = usePurposeField('choice',context.selected_id);
  const [requestedPage,setPage] = usePurposeField('catalogPage',1);
  const [manual,setManual] = usePurposeField<Record<string,Record<string,string>>>('manual',{});
  const [applied,setApplied] = usePurposeField<Record<string,string>>('appliedPreview',{});
  const previewPage = useMemo(()=>{
    if (!previewId) return 1;
    const position = purposeChoices(context,'').findIndex(row=>row.item.id===previewId);
    return position < 0 ? 1 : Math.floor(position/pageSize)+1;
  },[context,previewId]);
  useLayoutEffect(()=>{
    if (!previewId) return;
    setId(previewId);
    setQuery('');
    setPage(previewPage);
  },[previewId,previewPage,setId,setQuery,setPage]);

  const rows = useMemo(()=>purposeChoices(context,query),[context,query]);
  const pages = Math.max(1,Math.ceil(rows.length/pageSize));
  const page = Math.min(requestedPage,pages);
  const start = (page-1)*pageSize;
  const pageRows = rows.slice(start,start+pageSize);
  const selected = rows.find(row=>row.item.id===id)?.item ?? rows[0]?.item;
  const fields = selected && manual[selected.id] || {};
  const otherScenario = selected && selected.scenario!=='custom' && selected.scenario!==context.scenario &&
    !context.basis_review && scenarioLabels[selected.scenario];
  const draft = selected && composePurpose(selected,context,fields);
  const previewEdited = !!selected && !!draft && Object.keys(fields).length>0 &&
    current!==draft.text && draft.text!==(applied[selected.id] ?? composePurpose(selected,context,{}).text);
  const blocked = protectedBody ? 'Purpose contains protected Word content. Edit the available text in the report.' :
    draft?.text === current ? 'This wording is already in Purpose.' : '';

  function replace() {
    if (disabled || blocked || !selected || !draft?.text.trim()) return;
    if (apply(draft.text,selected.id,'Replaced Purpose with '+selected.name+'.')) {
      setApplied({...applied,[selected.id]:draft.text});
    }
  }

  return <div className="wording-panel purpose-find" role="region" aria-label="Purpose templates">
    <div className="purpose-columns">
      <div className="purpose-catalog">
        <div className="purpose-search">
          <SearchField label="Search templates" placeholder="Search templates" value={query} maxLength={200}
            onChange={event=>{setQuery(event.target.value);setId(undefined);setPage(1);}}/>
        </div>
        {rows.length ? <div className="wording-list purpose-results" data-paged={pages>1}>
          {pageRows.map(({item,summary})=><button key={item.id} type="button" className="wording-option"
            aria-label={item.name} aria-pressed={item.id===selected?.id}
            title={item.name+'\n'+summary} onClick={()=>setId(item.id)}>
            <UiIcon name="library"/>
            <strong><Highlight text={item.name} query={query}/></strong>
            <span><Highlight text={summary} query={query}/></span>
          </button>)}
        </div> : <p role="status">No matching templates.</p>}
        {pages>1 && <nav className="purpose-pager" aria-label="Template pagination">
          <span role="status">Showing {start+1}–{start+pageRows.length} of {rows.length}</span>
          <div className="purpose-page-controls">
            <ActionButton size="compact" disabled={page===1} onClick={()=>setPage(page-1)}>Prev</ActionButton>
            <span>Page {page} / {pages}</span>
            <ActionButton size="compact" disabled={page===pages} onClick={()=>setPage(page+1)}>Next</ActionButton>
          </div>
        </nav>}
      </div>
      {selected && draft && <div className="purpose-selection">
        <ProjectPreview draft={draft} fields={fields} change={(key,value)=>{
          setId(selected.id);
          setManual({...manual,[selected.id]:{...fields,[key]:value}});
        }}/>
        {otherScenario && <small className="purpose-caution">
          This template is for {otherScenario}. Check the test basis for this project.
        </small>}
        {draft.notes.map(note=><small key={note}>{note}</small>)}
        {(blocked || previewEdited || draft.pending) && <small role="status">
          {previewEdited && <strong>Preview changes not applied. </strong>}
          {blocked || (draft.pending ? 'Fill the marked fields here or after replacing Purpose.' : '')}
        </small>}
      </div>}
    </div>
    <div className="wording-row purpose-template-actions">
      <ActionButton icon="library" variant="quiet" onClick={manage}>Manage templates</ActionButton>
      {selected && draft && <ActionButton variant="primary" disabled={disabled || !!blocked || !draft.text.trim()}
        onClick={replace}>Replace Purpose</ActionButton>}
    </div>
  </div>;
}
