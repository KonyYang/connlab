import { useEffect, useState } from 'react';
import { saveWording, scenarioLabels, scenariosFor, variableLabels, type WordingTemplate } from '../../api/reportWording';
import { getLibrary, updateTemplate, type LibraryItem } from '../../api/reportWordingLibrary';
import { ActionBar, ActionButton, SearchField } from '../../components/common/Actions';
import { WordingDifference, WordingPreview, templateParts } from './WordingPreview';
import { WordingImport } from './WordingImport';
import { WordingFields, type EditorProps } from './WordingFields';
import './wordingManager.css';

type Props = {
  projectId:string; chapter:number; onClose:()=>void; onChange:()=>void; onPreview?:(id:string)=>void;
};
const statuses = { available:'Available', candidate:'Candidate', archived:'Archived' };
const failure = (error:unknown) => error instanceof Error ? error.message : 'Could not open wording templates. Retry.';

function seedLabel(item:LibraryItem) {
  const seed = [item,...item.history].find(version=>version.id.startsWith('seed-'));
  if (!seed) return '';
  const code = seed.id.slice(5);
  const kind = /interim|retest|exception/.test(code)
    ? 'Proposed wording · no historical source'
    : 'Adapted from reviewed historical reports';
  return 'ConnLab · ' + code.toUpperCase() + ' · ' + kind;
}

function Provenance({item}:{item:LibraryItem}) {
  const variables = Array.from(new Set(templateParts(item.text).flatMap(p=>p.key ? [p.key] : [])));
  return <>
    <details>
      <summary>Variables ({variables.length}) and use conditions</summary>
      <p>{scenarioLabels[item.scenario]} · {variables.map(key=>variableLabels[key]).join(', ') || 'Fixed wording'}</p>
      {item.chapter === 2 && <p>Scope, measurements and decisions require evidence adopted in Section 6.</p>}
    </details>
    <details>
      <summary>Source and version history</summary>
      {!item.history.length && !item.sources.length && !item.events?.length && <p>Initial version</p>}
      {item.sources.map((source,index)=><details key={index}>
        <summary>{source.label}</summary>
        <small>{source.location} {source.source}</small>
        {source.original && <blockquote>{source.original.original}</blockquote>}
      </details>)}
      {item.events?.map((event,index)=><p key={index}>{event.action} · {event.when} UTC</p>)}
      {item.history.map(old=><details key={old.id}>
        <summary>v{old.version} · {old.name} · {scenarioLabels[old.scenario]}</summary>
        <WordingPreview text={old.text} purposeFields={item.chapter===1}/>
        <WordingDifference before={old.text} after={item.text}/>
      </details>)}
    </details>
  </>;
}

export function WordingManager({projectId,chapter,onClose,onChange,onPreview}:Props) {
  const [section,setSection] = useState(chapter);
  const [items,setItems] = useState<LibraryItem[]>([]);
  const [query,setQuery] = useState('');
  const [scenario,setScenario] = useState('');
  const [status,setStatus] = useState('');
  const [order,setOrder] = useState('count');
  const [selected,setSelected] = useState('');
  const [draft,setDraft] = useState<EditorProps['draft']>();
  const [reload,setReload] = useState(0);
  const [loading,setLoading] = useState(true);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [importing,setImporting] = useState(false);

  useEffect(()=>{
    let active = true;
    setLoading(true);
    setError('');
    getLibrary(projectId,section).then(next=>{ if (active) setItems(next); })
      .catch(e=>{if (active) setError(failure(e));})
      .finally(()=>{if (active) setLoading(false);});
    return ()=>{ active = false; };
  },[projectId,section,reload]);

  const locked = busy || !!draft;
  const needle = query.trim().toLowerCase();
  const filtered = items.filter(item=>item.chapter === section && (!status || item.status === status)
    && (!scenario || item.scenario === scenario)
    && [item.name,item.text,item.id,...item.sources.flatMap(s=>[s.label,s.location])].some(t=>t?.toLowerCase().includes(needle)))
    .sort((a,b)=>order === 'count' ? b.uses-a.uses : order === 'recent' ? b.last_used.localeCompare(a.last_used)
      : a.name.localeCompare(b.name));
  const item = filtered.find(entry=>entry.id === selected) ?? filtered[0];
  async function change(request:Promise<WordingTemplate>) {
    setBusy(true);
    setError('');
    try {
      const saved = await request;
      setDraft(undefined);
      setSelected(saved.id);
      setStatus('');
      setReload(i=>i+1);
      onChange();
    } catch (cause) { setError(failure(cause)); }
    finally { setBusy(false); }
  }
  if (importing) return <WordingImport projectId={projectId} onChange={onChange}
    back={()=>{ setImporting(false); setReload(i=>i+1); }}/>;
  return <section className="wm" aria-label="Wording templates">
    <ActionBar label="Manage wording">
      <strong>Wording templates</strong>
      <ActionButton icon="upload" disabled={locked} onClick={()=>setImporting(true)}>Import reports…</ActionButton>
      <ActionButton icon="arrow-left" disabled={locked} onClick={onClose}>Back to draft</ActionButton>
    </ActionBar>
    <div className="wm-filters">
      <SearchField label="Search name, wording or source" placeholder="Search name, wording or source" disabled={locked}
        value={query} onChange={e=>setQuery(e.target.value)}/>
      <select aria-label="Template chapter" disabled={locked} value={section}
        onChange={e=>{setSection(Number(e.target.value)); setScenario('');}}>
        <option value={1}>1. Purpose</option><option value={2}>2. Conclusions</option>
      </select>
      <select aria-label="Filter by scenario" disabled={locked} value={scenario} onChange={e=>setScenario(e.target.value)}>
        <option value="">All scenarios</option>
        {scenariosFor(section).map(key=><option value={key} key={key}>{scenarioLabels[key]}</option>)}
      </select>
      <select aria-label="Filter by status" disabled={locked} value={status} onChange={e=>setStatus(e.target.value)}>
        <option value="">All statuses</option>
        {Object.entries(statuses).map(([key,value])=><option key={key} value={key}>{value}</option>)}
      </select>
    </div>
    {error && <div role="alert">{error} {!locked && <ActionButton icon="refresh" onClick={()=>setReload(i=>i+1)}>Retry</ActionButton>}</div>}
    {loading ? <span role="status">Loading templates…</span> : !item ? <p>No matching templates.</p> :
      <div className="wm-split">
        <div>
          <ActionBar label="Template list"><strong>Templates</strong>
            <select aria-label="Sort templates" value={order} disabled={locked} onChange={e=>setOrder(e.target.value)}>
              <option value="count">Most used</option><option value="recent">Recently used</option><option value="name">Name</option>
            </select>
          </ActionBar>
          <div className="wm-list">
            {filtered.map(candidate=><button type="button" className="wm-item" key={candidate.id} aria-pressed={candidate.id===item.id}
              disabled={locked} onClick={()=>{ setSelected(candidate.id); setError(''); }}>
              {candidate.name}{candidate.preferred && ' · Preferred'}
              <small>{statuses[candidate.status]} · {candidate.uses} reports {candidate.last_used && ' · ' + candidate.last_used.slice(0,10)}</small>
            </button>)}
          </div>
        </div>
        <div className="wm-preview" key={item.id}>
          <strong>{item.name}</strong>
          <small>Used in {item.uses} reports · {item.sources.length} linked sources · v{item.version}</small>
          {seedLabel(item) && <small>{seedLabel(item)}</small>}
          {draft ? <>
            <WordingFields chapter={section} draft={draft} change={setDraft} disabled={busy}/>
            <WordingDifference before={item.text} after={draft.text}/>
            {item.status==='available' && item.scenario!==draft.scenario && <small>Save different conditions as a variant to keep usage separate.</small>}
            <ActionBar label="Save wording changes">
              <ActionButton icon="close" disabled={busy} onClick={()=>{setDraft(undefined);setError('');}}>Cancel</ActionButton>
              <ActionButton icon="copy" disabled={busy} onClick={()=>void change(saveWording(projectId,{...draft,chapter:section}))}>Save as variant</ActionButton>
              <ActionButton icon="save" variant="primary" busy={busy}
                disabled={item.status==='available' && item.scenario!==draft.scenario} onClick={()=>void change(saveWording(projectId,
                {...draft,chapter:section,version_of:item.id}))}>Save as version {item.version+1}</ActionButton>
            </ActionBar>
          </> : <>
            <WordingPreview text={item.text} purposeFields={item.chapter===1}/>
            <Provenance item={item}/>
            {item.legacy && item.status === 'candidate' && <p>Check this earlier template for project details. Edit it to confirm the scenario and variables.</p>}
            <ActionBar label="Manage selected template">
              {item.status !== 'archived' && <ActionButton icon="edit" disabled={busy}
                onClick={()=>setDraft({text:item.text,name:item.name,scenario:item.scenario})}>Edit</ActionButton>}
              <ActionButton icon={item.status === 'archived' ? 'undo' : 'archive'} disabled={busy}
                onClick={()=>void change(updateTemplate(projectId,item,item.status === 'archived' ? 'restore':'archive'))}>
                {item.status === 'archived' ? 'Restore':'Archive'}</ActionButton>
              {item.status === 'candidate' && !item.legacy && <ActionButton variant="primary" icon="save" disabled={busy}
                onClick={()=>void change(updateTemplate(projectId,item,'enable'))}>Make available</ActionButton>}
              {item.status === 'available' && <>
                <ActionButton disabled={busy} icon="settings" onClick={()=>void change(updateTemplate(projectId,item,
                  item.preferred ? 'unprefer':'prefer'))}>{item.preferred ? 'Clear preference':'Set preferred'}</ActionButton>
                {onPreview && chapter === item.chapter && <ActionButton icon="reports" variant="primary" disabled={busy}
                  onClick={()=>onPreview(item.id)}>Preview in project</ActionButton>}
              </>}
            </ActionBar>
          </>}
        </div>
      </div>}
  </section>;
}
