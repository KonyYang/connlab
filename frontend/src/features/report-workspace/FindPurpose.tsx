import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { scenarioLabels, type WordingContext, type WordingTemplate } from '../../api/reportWording';
import { updateTemplate } from '../../api/reportWordingLibrary';
import { ActionBar, ActionButton, IconButton, SearchField } from '../../components/common/Actions';
import { UiIcon } from '../../components/common/UiIcon';
import { composePurpose, fieldName, promptFor, purposeChoices, purposeHighlights } from './purposeSearch';
import { usePurposeField } from './purposeSession';
import { ReportDialog } from './ReportDialog';
import { displayText } from './wordingBody';
import './findPurpose.css';

type Props = {
  context:WordingContext; current:string; selected?:string; disabled:boolean; protectedBody:boolean;
  apply:(text:string,templateId:string,message:string)=>boolean;
  projectId:string; edit:(item:WordingTemplate,button:HTMLButtonElement)=>void;
  refresh:()=>Promise<void>; libraryBusy:boolean;
};
type Draft = ReturnType<typeof composePurpose>;
const pageSize = 8;

function Highlight({text,query}:{text:string;query:string}):ReactNode {
  return purposeHighlights(text,query).map((part,i)=>part.match ? <mark key={i}>{part.text}</mark> : part.text);
}

function ProjectPreview({draft,fields,change,children}:{
  draft:Draft; fields:Record<string,string>; change:(key:string,value:string)=>void; children?:ReactNode;
}) {
  return <div className="wording-preview purpose-preview" role="region" aria-label="Current project preview">
    <div>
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
    </div>
    {children}
  </div>;
}

export function FindPurpose({context,current,selected:previewId,protectedBody,disabled,apply,
  projectId,edit,refresh,libraryBusy}:Props) {
  const [query,setQuery] = usePurposeField('query','');
  const [id,setId] = usePurposeField('choice',context.selected_id);
  const [requestedPage,setPage] = usePurposeField('catalogPage',1);
  const [manual,setManual] = usePurposeField<Record<string,Record<string,string>>>('manual',{});
  const [applied,setApplied] = usePurposeField<Record<string,string>>('appliedPreview',{});
  const [removed,setRemoved] = useState<WordingTemplate[]>([]);
  const [lastRemoved,setLastRemoved] = useState<WordingTemplate>();
  const [removal,setRemoval] = useState<{item:WordingTemplate;trigger:HTMLButtonElement}>();
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const handledPreview = useRef<string|undefined>(undefined);
  const search = useRef<HTMLDivElement>(null);
  const rows = useMemo(()=>purposeChoices(context,query).filter(row=>!removed.some(item=>item.id===row.item.id)),
    [context,query,removed]);
  useLayoutEffect(()=>{
    if (!previewId) {handledPreview.current=undefined;return;}
    if (libraryBusy || handledPreview.current === previewId) return;
    const position = rows.findIndex(row=>row.item.id===previewId);
    if (position>=0) {
      handledPreview.current = previewId;
      setId(previewId);
      setPage(Math.floor(position/pageSize)+1);
      search.current?.querySelector('input')?.focus();
    } else if (query && context.templates.some(item=>item.id===previewId)) {
      setQuery('');
    }
  },[previewId,rows,query,context.templates,libraryBusy,setId,setQuery,setPage]);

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
  const canReplace = !disabled && !busy && !protectedBody && !!draft?.text.trim() && draft.text !== current;

  function cancelRemoval() {
    setRemoval(undefined);
    setError('');
  }

  async function changeAvailability(item:WordingTemplate,action:'archive'|'undo_archive') {
    setError('');setBusy(true);
    try {
      await updateTemplate(projectId,item,action);
      setRemoved(items=>action==='archive' ? [...items,item] : items.filter(removed=>removed.id!==item.id));
      setLastRemoved(action==='archive' ? item : undefined);
      setRemoval(undefined);
      search.current?.querySelector('input')?.focus();
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to update the template. Try again.');
    } finally { setBusy(false); }
  }

  function replace() {
    if (!canReplace || !selected || !draft) return;
    if (apply(draft.text,selected.id,'Replaced Purpose with '+selected.name+'.')) {
      setApplied({...applied,[selected.id]:draft.text});
    }
  }

  return <div className="wording-panel purpose-find" role="region" aria-label="Purpose templates">
    <div className="purpose-columns">
      <div className="purpose-catalog">
        <div className="purpose-search" ref={search}>
          <SearchField label="Search templates" placeholder="Search templates" value={query} maxLength={200}
            onChange={event=>{setQuery(event.target.value);setId(undefined);setPage(1);}}/>
        </div>
        {rows.length ? <div className="wording-list purpose-results" data-paged={pages>1}>
          {pageRows.map(({item,summary})=><div key={item.series ?? item.id} className="purpose-template-row" data-selected={item.id===selected?.id}>
            <button type="button" className="wording-option"
            aria-label={item.name} aria-pressed={item.id===selected?.id}
            title={item.name+'\n'+summary} onClick={()=>setId(item.id)}>
            <UiIcon name="library"/>
            <strong><Highlight text={item.name} query={query}/></strong>
            <span><Highlight text={summary} query={query}/></span>
            </button>
            <div className="purpose-row-actions">
              <IconButton icon="edit" variant="quiet" label={'Edit '+item.name} aria-haspopup="dialog"
                disabled={busy || libraryBusy} onClick={event=>edit(item,event.currentTarget)}/>
              <IconButton icon="trash" variant="quiet" className="purpose-remove-template" label={'Remove '+item.name}
                aria-haspopup="dialog" disabled={busy || libraryBusy} onClick={event=>{
                  setError('');
                  setRemoval({item,trigger:event.currentTarget});
                }}/>
            </div>
          </div>)}
        </div> : <p role="status">No matching templates.</p>}
      </div>
      {selected && draft && <div className="purpose-selection">
        <ProjectPreview draft={draft} fields={fields} change={(key,value)=>{
          setId(selected.id);
          setManual({...manual,[selected.id]:{...fields,[key]:value}});
        }}>
          {otherScenario && <small className="purpose-caution">
            This template is for {otherScenario}. Check the test basis for this project.
          </small>}
          {draft.notes.map(note=><small key={note}>{note}</small>)}
          {(protectedBody || previewEdited) && <small role="status">
            {previewEdited && <strong>Preview changes not applied. </strong>}
            {protectedBody && 'Purpose contains protected Word content. Edit the available text in the report.'}
          </small>}
        </ProjectPreview>
      </div>}
    </div>
    {draft && <div className="purpose-template-actions">
      {pages>1 && <nav className="purpose-pager" aria-label="Template pagination">
        <span role="status">Showing {start+1}–{start+pageRows.length} of {rows.length}</span>
        <div className="purpose-page-controls">
          <ActionButton size="compact" disabled={page===1} onClick={()=>setPage(page-1)}>Prev</ActionButton>
          <span>Page {page} / {pages}</span>
          <ActionButton size="compact" disabled={page===pages} onClick={()=>setPage(page+1)}>Next</ActionButton>
        </div>
      </nav>}
      <ActionButton variant="primary" size="compact" disabled={!canReplace}
        onClick={replace}>Replace Purpose</ActionButton>
    </div>}
    {/* While both buttons are disabled, keep keyboard focus in the dialog. */}
    {removal && <ReportDialog title={'Remove “'+removal.item.name+'”?'} compact busy={busy} focusHeading={busy}
      returnFocusTarget={removal.trigger} onClose={cancelRemoval}>
      <p>This template will be removed from the Purpose list for all projects. Existing reports will stay unchanged.</p>
      {error && <p role="alert">{error}</p>}
      <ActionBar label="Remove template" className="report-workspace-action-row">
        <ActionButton disabled={busy} onClick={cancelRemoval}>Cancel</ActionButton>
        <ActionButton variant="risk" icon="trash" busy={busy} disabled={libraryBusy}
          onClick={()=>void changeAvailability(removal.item,'archive')}>Remove</ActionButton>
      </ActionBar>
    </ReportDialog>}
    {!removal && (lastRemoved || error) && <div className="purpose-template-feedback">
      {lastRemoved && <div role="status" className="wording-row wording-success">
        {lastRemoved.name} removed.
        <ActionButton icon="undo" variant="quiet" size="compact" disabled={busy || libraryBusy}
          onClick={()=>void changeAvailability(lastRemoved,'undo_archive')}>Undo removal</ActionButton>
      </div>}
      {error && <span role="alert">{error}</span>}
    </div>}
  </div>;
}
