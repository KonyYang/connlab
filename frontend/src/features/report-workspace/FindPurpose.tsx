import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { scenarioLabels, type WordingContext, type WordingTemplate } from '../../api/reportWording';
import { updateTemplate } from '../../api/reportWordingLibrary';
import { ActionBar, ActionButton, IconButton, SearchField } from '../../components/common/Actions';
import { UiIcon } from '../../components/common/UiIcon';
import { composeWording, fieldName, promptFor, wordingChoices, purposeHighlights, withoutUnit } from './purposeSearch';
import { usePurposeField } from './purposeSession';
import { LibraryTransfer } from './PurposeLibraryTransfer';
import { ReportDialog } from './ReportDialog';
import { displayText } from './wordingBody';
import './findPurpose.css';

type Props = {
  chapter:1|2; context:WordingContext; current:string; selected?:string; disabled:boolean; protectedBody:boolean;
  inPlaceOnly?:boolean; draftOnly?:boolean;
  apply:(text:string,templateId:string,message:string)=>boolean;
  projectId:string; edit:(item:WordingTemplate,button:HTMLButtonElement)=>void;
  refresh:()=>Promise<void>; libraryBusy:boolean;
};
type Draft = ReturnType<typeof composeWording>;
const pageSize = 8;

function Highlight({text,query}:{text:string;query:string}):ReactNode {
  return purposeHighlights(text,query).map((part,i)=>part.match ? <mark key={i}>{part.text}</mark> : part.text);
}

const measurementPrompts:Record<string,string> = {max_rise:'Rise',current:'Current',ambient:'Ambient',airflow_limit:'Airflow'};

function ProjectPreview({draft,fields,change,children}:{
  draft:Draft; fields:Record<string,string>; change:(key:string,value:string)=>void; children?:ReactNode;
}) {
  return <div className="wording-preview purpose-preview" role="region" aria-label="Current project preview">
    <div>
      {draft.parts.map((part,i)=>{
        if (!part.key) {
          if (!part.filled) return displayText(part.value);
          const marked = <mark key={i} data-filled="true" title={[part.label,part.source].filter(Boolean).join(' · ')}>{part.value}</mark>;
          return part.unit ? <span key={i} className="wording-reading">{marked}{part.punctuation}</span> : marked;
        }
        const key = part.key;
        const label = part.label ?? fieldName(key);
        const prompt = part.prompt ?? promptFor(key);
        if (part.unit) {
          const value = withoutUnit(fields[key] ?? '',part.unit);
          const hint = measurementPrompts[key];
          return <span key={i} className="wording-reading">
            <input type="text" aria-label={label} title={label+' ('+part.unit+')'} placeholder={hint} value={value}
              data-complete={!!value.trim()} size={(value || hint).length+1}
              onChange={event=>change(key,event.target.value)}/>{part.showUnit!==false && ' '+part.unit}{part.punctuation}
          </span>;
        }
        const input = <input key={i} type="text" aria-label={label} placeholder={prompt} value={fields[key] ?? ''}
          data-complete={!!fields[key]?.trim()} size={Math.min(48,Math.max(12,prompt.length,part.value.length)+1)}
          onChange={event=>change(key,event.target.value)}/>;
        return part.punctuation
          ? <span key={i} className="wording-inline-field">{input}{part.punctuation}</span>
          : input;
      })}
    </div>
    {children}
  </div>;
}

export function FindWording({chapter,context,current,selected:previewId,protectedBody:protectedRange,inPlaceOnly,disabled,apply,
  projectId,edit,refresh,libraryBusy,draftOnly}:Props) {
  const label=chapter===1 ? 'Purpose' : 'Conclusions';
  const [query,setQuery] = usePurposeField('query','');
  const [id,setId] = usePurposeField('choice',context.selected_id);
  const [requestedPage,setPage] = usePurposeField('catalogPage',()=>{
    if (chapter===1 || query || !id) return 1;
    // An existing Interim or exception draft can point beyond the common eight.
    const position=context.templates.filter(item=>item.chapter===2).findIndex(item=>item.id===id);
    return position<0 ? 1 : Math.floor(position/pageSize)+1;
  });
  const [manual,setManual] = usePurposeField<Record<string,Record<string,string>>>('manual',{});
  const [applied,setApplied] = usePurposeField<Record<string,string>>('appliedPreview',{});
  const [removed,setRemoved] = useState<WordingTemplate[]>([]);
  const [removal,setRemoval] = useState<{item:WordingTemplate;trigger:HTMLButtonElement}>();
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const handledPreview = useRef<string|undefined>(undefined);
  const search = useRef<HTMLDivElement>(null);
  const rows = useMemo(()=>wordingChoices(context,query,chapter).filter(row=>!removed.some(item=>item.id===row.item.id)),
    [context,query,chapter,removed]);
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
  // Do not carry a typed value across a different run, cut-off or sample scope.
  // Returning to the original scope restores that scope's uncommitted preview.
  const manualKey=chapter===1 ? selected?.id : JSON.stringify([
    selected?.id,context.scope,context.details,!!context.draft_stale,
  ]);
  const fields = manualKey && manual[manualKey] || {};
  const otherScenario = chapter===1 && selected && selected.scenario!=='custom' && selected.scenario!==context.scenario &&
    !context.basis_review && scenarioLabels[selected.scenario];
  const draft = selected && composeWording(selected,context,fields);
  const protectedBody = protectedRange && (!inPlaceOnly || !!draft?.text.includes('\n'));
  const previewEdited = !!selected && !!draft && Object.keys(fields).length>0 &&
    current!==draft.text && draft.text!==(applied[selected.id] ?? composeWording(selected,context,{}).text);
  const canReplace = !disabled && !busy && !protectedBody && !!draft?.text.trim() && draft.text !== current;

  function cancelRemoval() {
    setRemoval(undefined);
    setError('');
  }

  async function removeTemplate(item:WordingTemplate) {
    setError('');setBusy(true);
    try {
      await updateTemplate(projectId,item,'archive');
      setRemoved(items=>[...items,item]);
      setRemoval(undefined);
      search.current?.querySelector('input')?.focus();
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to update the template. Try again.');
    } finally { setBusy(false); }
  }

  function replace() {
    if (!canReplace || !selected || !draft) return;
    if (apply(draft.text,selected.id,'Replaced '+label+' with '+selected.name+'.')) {
      setApplied({...applied,[selected.id]:draft.text});
    }
  }

  return <div className="wording-panel purpose-find" role="region" aria-label={label+' templates'}>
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
          if (manualKey) setManual({...manual,[manualKey]:{...fields,[key]:value}});
        }}>
          {draftOnly && <small className="purpose-caution">Template only. Check current results before release.</small>}
          {otherScenario && <small className="purpose-caution">
            This template is for {otherScenario}. Check the test basis for this project.
          </small>}
          {draft.notes.map(note=><small key={note}>{note}</small>)}
          {(protectedBody || previewEdited) && <small role="status">
            {previewEdited && <strong>Preview changes not applied. </strong>}
            {protectedBody && label+' contains protected Word content. Edit the available text in the report.'}
          </small>}
        </ProjectPreview>
      </div>}
    </div>
    <div className="purpose-template-actions">
      <LibraryTransfer chapter={chapter} projectId={projectId} disabled={busy || libraryBusy || disabled} refresh={refresh}/>
      {pages>1 && <nav className="purpose-pager" aria-label="Template pagination">
        <span role="status">Showing {start+1}–{start+pageRows.length} of {rows.length}</span>
        <div className="purpose-page-controls">
          <ActionButton size="compact" disabled={page===1} onClick={()=>setPage(page-1)}>Prev</ActionButton>
          <span>Page {page} / {pages}</span>
          <ActionButton size="compact" disabled={page===pages} onClick={()=>setPage(page+1)}>Next</ActionButton>
        </div>
      </nav>}
      {draft && <ActionButton variant={draftOnly?'secondary':'primary'} size="compact" disabled={!canReplace}
        onClick={replace}>Replace {label}</ActionButton>}
    </div>
    {/* While both buttons are disabled, keep keyboard focus in the dialog. */}
    {removal && <ReportDialog title={'Remove “'+removal.item.name+'”?'} compact busy={busy} focusHeading={busy}
      returnFocusTarget={removal.trigger} onClose={cancelRemoval}>
      <p>This template will be removed from the {label} list for all projects. Existing reports will stay unchanged.</p>
      {error && <p role="alert">{error}</p>}
      <ActionBar label="Remove template" className="report-workspace-action-row">
        <ActionButton disabled={busy} onClick={cancelRemoval}>Cancel</ActionButton>
        <ActionButton variant="risk" icon="trash" busy={busy} disabled={libraryBusy}
          onClick={()=>void removeTemplate(removal.item)}>Remove</ActionButton>
      </ActionBar>
    </ReportDialog>}
  </div>;
}
