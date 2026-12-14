import { useEffect, useState } from 'react';
import { getLibrary, updateTemplate, type LibraryItem } from '../../api/reportWordingLibrary';
import { SaveWording } from './SaveWording';
import { ActionButton } from '../../components/common/Actions';
import { WordingPreview } from './WordingPreview';
import './wordingManager.css';

export function ArchivedPurposeTemplates({projectId,changed}:{projectId:string;changed:()=>void}) {
  const [items,setItems] = useState<LibraryItem[]>();
  const [busy,setBusy] = useState(false);
  const [editing,setEditing] = useState<{item:LibraryItem;trigger:HTMLButtonElement}>();
  const [error,setError] = useState('');
  const [retry,setRetry] = useState(0);
  useEffect(()=>{
    let active = true;
    getLibrary(projectId,1).then(templates=>{
      if (active) setItems(templates.filter(item=>item.status!=='available'));
    }).catch(cause=>{if (active) setError(cause instanceof Error ? cause.message : 'Unable to load templates.');});
    return ()=>{active = false;};
  },[projectId,retry]);

  async function change(item:LibraryItem,action:'restore'|'enable') {
    setBusy(true);setError('');
    try {
      await updateTemplate(projectId,item,action);
      setRetry(i=>i+1);
      changed();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to restore the template. Try again.');
    } finally {setBusy(false);}
  }
  return <section className="wm" aria-label="Archived Purpose templates">
    <strong>Archived Purpose templates</strong>
    {error && <p role="alert">{error}</p>}
    {!items && (error ? <ActionButton size="compact" icon="refresh" onClick={()=>{setError('');setRetry(i=>i+1);}}>Retry</ActionButton>
      : <p role="status">Loading templates…</p>)}
    {items?.length===0 && <p>No archived or earlier Purpose templates to review.</p>}
    {items?.map(item=><details key={item.id}>
      <summary>{item.name}</summary>
      <WordingPreview text={item.text} purposeFields/>
      {item.status==='archived' ? <ActionButton size="compact" icon="undo" disabled={busy}
        onClick={()=>void change(item,'restore')}>Restore {item.name}</ActionButton> : item.legacy
        ? <ActionButton size="compact" icon="edit" disabled={busy}
          onClick={event=>setEditing({item,trigger:event.currentTarget})}>Review {item.name}</ActionButton>
        : <ActionButton size="compact" disabled={busy}
          onClick={()=>void change(item,'enable')}>Make {item.name} available</ActionButton>}
    </details>)}
    {editing && <SaveWording chapter={1} projectId={projectId} text={editing.item.text} target={editing.item}
      context={{values:{},origin:'blank',scenario:editing.item.scenario,templates:[]}}
      returnFocusTarget={editing.trigger} useExisting={()=>undefined} close={()=>setEditing(undefined)}
      saved={()=>{setEditing(undefined);setRetry(i=>i+1);changed();}}/>}
  </section>;
}
