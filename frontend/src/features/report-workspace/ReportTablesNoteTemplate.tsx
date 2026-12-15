import { useEffect, useState } from 'react';
import { getChapterPatterns, inspectChapterPatterns, saveChapterPattern, type ChapterPattern } from '../../api/reportChapters';
import { ActionButton, SearchField } from '../../components/common/Actions';
import { ReportDialog } from './ReportDialog';
import { displayText } from './wordingBody';
import { updatedText, type TableDraft } from './reportTables';

type Props = {
  draft:TableDraft; trigger:HTMLElement; save:boolean; text:string;
  use:(value:string,id?:string)=>void; close:()=>void;
};

function wording(pattern:ChapterPattern) {
  // The destination table owns its footnote markers. Historical group assignments stay in the preview.
  return pattern.text.replace(/^\s*[*#^]{1,2}\s*[:.)-]?\s*/,'').trim();
}

export function ReportTablesNoteTemplate({draft,trigger,save,text,use,close}:Props) {
  const {chapter,projectId,source}=draft;
  const number=chapter.number!;
  const [items,setItems]=useState<ChapterPattern[]>([]);
  const [uploaded,setUploaded]=useState<ChapterPattern[]>([]);
  const [selected,select]=useState<ChapterPattern>();
  const [query,setQuery]=useState('');
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [preview,setPreview]=useState(save ? text : '');
  const [libraryError,setLibraryError]=useState('');
  const [loading,setLoading]=useState(!save);
  useEffect(()=>{
    if (save) return;
    let active=true;
    getChapterPatterns(projectId,number).then(
      result=>{ if (active) setItems(result); },
      ()=>{ if (active) setLibraryError('Saved notes are unavailable. Reopen to retry or select a Word report.'); }
    ).finally(()=>{ if (active) setLoading(false); });
    return ()=>{ active=false; };
  },[projectId,number,save]);

  const templates=[...uploaded,...items].filter(item=>item.kind!=='method_table' && wording(item) &&
    [item.name,item.text,item.source_name,item.conditions].some(v=>v.toLowerCase().includes(query.trim().toLowerCase())));
  async function read(files:File[]) {
    if (!files.length) return;
    setError('');setBusy(true);select(undefined);setUploaded([]);setQuery('');setPreview('');
    try {
      const result=await inspectChapterPatterns(projectId,number,files);
      const matches=result.filter(item=>item.kind!=='method_table' && wording(item));
      setUploaded(matches);
      if (!matches.length) setError('No reusable notes in this chapter. Choose another Word report.');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not read the notes. Choose another Word report.');
    } finally { setBusy(false); }
  }
  async function saveTemplate() {
    if (!source?.source_name || !source.source_sha256) {
      setError('The source Word file could not be identified. Reopen the report before saving a template.');
      return;
    }
    setError('');setBusy(true);
    try {
      await saveChapterPattern(projectId,{...source,chapter:number, source_title:chapter.title, name:preview.trim().slice(0,64),
        text:preview.trim(), conditions:'', rows:null,layout:null});
      close();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save this template. Check the wording and retry.');
    } finally { setBusy(false); }
  }
  return <ReportDialog title={save ? 'Save as template' : 'Use template'} busy={busy}
    returnFocusTarget={trigger} onClose={close}>
    <div className="rt-template">
      {!save && <>
        <SearchField label="Search notes" placeholder="Search notes or source" value={query}
          onChange={event=>{setQuery(event.target.value);select(undefined);setPreview('');}}/>
        {libraryError && <div role="alert">{libraryError}</div>}
        <div className="rt-candidates">
          {templates.map((item,i)=><button type="button" className="rt-candidate" key={i} disabled={busy}
            aria-pressed={selected===item} onClick={()=>{select(item);setPreview(wording(item));}}>
            <span>{displayText(wording(item))}</span><small>{item.source_name}</small>
          </button>)}
          {loading && <div role="status">Loading saved notes…</div>}
          {!loading && !templates.length && !libraryError && <span>No matching notes.</span>}
        </div>
        <label>Historical Word reports<input type="file" accept=".docx" multiple disabled={busy} onChange={event=>{
          void read(Array.from(event.currentTarget.files ?? []));event.currentTarget.value='';
        }}/></label>
      </>}
      {(save || selected) && <>
        {!save && <small>Check quantities, groups and decisions against this project before use.</small>}
        <label>{save ? 'Template wording' : 'Note for this report'}
          <textarea value={displayText(preview)} rows={4} onChange={event=>setPreview(updatedText(preview,event.currentTarget))}/>
        </label>
      </>}
      {error && <div role="alert">{error}</div>}
      <div className="rt-controls">
        <ActionButton disabled={busy} onClick={close}>Cancel</ActionButton>
        <ActionButton variant="primary" icon={save?'save':'copy'} busy={busy} disabled={!preview.trim()}
          onClick={()=>save ? void saveTemplate() : use(preview.trim(),selected?.id)}>
          {save ? 'Save template' : text ? 'Replace note' : 'Use wording'}
        </ActionButton>
      </div>
    </div>
  </ReportDialog>;
}
