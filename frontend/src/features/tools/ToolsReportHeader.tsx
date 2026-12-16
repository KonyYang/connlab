import { catalog, ToolLabel } from "./ToolLabel";
import {useRef,useState} from 'react';
import {inspectStandaloneReportHeader,saveStandaloneReportHeader,
  type ChapterEdit,type StandaloneReportHeader} from '../../api/reportChapters';
import {ReportDialog} from '../report-workspace/ReportDialog';
import {WordHeaderFields} from '../report-workspace/WordHeaderFields';
import {headerDateFeedback,isHeaderField} from '../report-workspace/wordHeaderValues';
import '../report-workspace/reportContentEditor.css';
import {ToolsFeedback} from './ToolsFeedback';

export function ToolsReportHeader() {
  const picker=useRef<HTMLInputElement>(null);
  const launch=useRef<HTMLButtonElement>(null);
  const [file,setFile]=useState<File>();
  const [view,setView]=useState<StandaloneReportHeader>();
  const [edits,setEdits]=useState<Record<string,ChapterEdit>>({});
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [downloaded,setDownloaded]=useState('');
  const changes=Object.values(edits);
  const blocks=view?.chapter.blocks ?? [];
  const feedback=headerDateFeedback(blocks,edits);
  const number=blocks.filter(isHeaderField).find(field=>field.field_key==='report_number' && field.editable);
  const editedNumber=number && edits[number.id]?.text;
  const invalidNumber=editedNumber!==undefined && (!editedNumber.trim() || /[\r\n\t]/.test(editedNumber));

  async function open(selected:File) {
    setFile(selected);
    setView(undefined);
    setEdits({});
    setDownloaded('');
    setError('');
    setBusy(true);
    try {
      setView(await inspectStandaloneReportHeader(selected));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'ConnLab could not read the Word header.');
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!file || !view || busy || !changes.length || feedback.error || invalidNumber) return;
    setError('');
    setBusy(true);
    try {
      const result=await saveStandaloneReportHeader(file,view.source_sha256,changes);
      const name=result.fileName ?? file.name.replace(/\.docx$/i,'')+'_HeaderUpdated.docx';
      const url=URL.createObjectURL(result.blob);
      const anchor=document.createElement('a');
      anchor.href=url;
      anchor.download=name;
      document.body.append(anchor);
      try { anchor.click(); }
      finally {
        anchor.remove();
        window.setTimeout(()=>URL.revokeObjectURL(url),0);
      }
      setDownloaded(name);
      setFile(undefined);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'ConnLab could not save a copy.');
    } finally {
      setBusy(false);
    }
  }

  return <article className="tools-action-group" aria-label="Edit Report">
    <input type="file" accept=".docx" hidden aria-label="Word report to edit" ref={picker} onChange={event=>{
      const selected=event.target.files?.[0];
      event.target.value='';
      if (selected && !busy) void open(selected);
    }}/>
    <button ref={launch} type="button" className="tool-row" aria-label={catalog.header.title} disabled={!!file}
      onClick={()=>picker.current?.click()}><ToolLabel id="header" /></button>
    {file && <ReportDialog title="Edit report header" busy={busy} focusHeading
      returnFocusTarget={launch.current} onClose={()=>setFile(undefined)}>
      <div className="report-word-chapter tools-report-header">
        <p className="tools-report-header-name">{file.name}</p>
        {view && <fieldset disabled={busy} aria-label="Word header">
          <WordHeaderFields standalone blocks={blocks} edits={edits} feedback={feedback} onEdit={(id,change)=>{
            setEdits(previous=>{
              const block=blocks.find(item=>item.id===id);
              if (block?.kind==='paragraph' && block.text!==change.text) {
                return {...previous,[id]:{id,...change}};
              }
              const next={...previous};
              delete next[id];
              return next;
            });
          }}/>
          {invalidNumber && <p role="alert">Enter one nonempty report number.</p>}
        </fieldset>}
        {!view && busy && <p role="status">Reading the Word header…</p>}
        {error && <p className="tools-feedback tools-feedback-error" role="alert">{error}</p>}
        <div className="report-chapter-actions">
          <button type="button" className="ui-secondary-action" disabled={busy} onClick={()=>setFile(undefined)}>Close</button>
          <button type="button" className="ui-primary-action" disabled={!view || !changes.length || busy || !!feedback.error || invalidNumber}
            onClick={()=>void save()}>{busy && view?'Saving copy…':'Save a copy'}</button>
        </div>
      </div>
    </ReportDialog>}
    {downloaded && <ToolsFeedback><p className="tools-feedback tools-feedback-success" role="status">Downloaded {downloaded}</p></ToolsFeedback>}
  </article>;
}
