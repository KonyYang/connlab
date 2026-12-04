import {useState} from 'react';
import type {ReportCandidate,ReportSource} from '../../api/reportAuthoring';
import {ReportDialog} from './ReportDialog';
import {ReportCandidates} from './ReportCandidates';

export type ImportKind = 'standard'|'historical';
type Location = 'library'|'project'|'local';
export type ImportSource = {kind:'standard'} | {kind:'local';file:File} |
  {kind:'library'|'project';candidate:ReportCandidate} | {kind:'retained';source:ReportSource};
export type ImportMode = 'fields'|'replace'|'original';
const labels = {standard:'Standard template',historical:'Historical report'};
export function ImportActions({disabled,open}:{disabled:boolean;open:(kind:ImportKind)=>void}) {
  return <div className="report-workspace-action-row">{(Object.keys(labels) as ImportKind[]).map(kind=>
    <button key={kind} type="button" disabled={disabled} onClick={()=>open(kind)}>{labels[kind]}…</button>)}</div>;
}

export function ReportImport({projectId,kind,template,sources,busy,close,proceed,error,trigger}:{
  projectId:string;kind:ImportKind;template?:string|null;sources:ReportSource[];busy:boolean;close:()=>void;
  proceed:(source:ImportSource,mode:ImportMode)=>void;error:string|null;trigger:HTMLElement|null;
}) {
  const [source,setSource]=useState<ImportSource|undefined>(kind==='standard'?{kind}:undefined);
  const [mode,setMode]=useState<ImportMode>('fields');
  const [location,setLocation]=useState<Location>('library');
  const available=sources.filter(item=>item.role==='layout_reference' || item.role==='original');
  const isOriginal=source?.kind==='retained' ? source.source.role==='original' : source?.kind==='project';
  function select(value?:ImportSource) {setSource(value);setMode('fields');}
  return <ReportDialog title={labels[kind]} focusHeading busy={busy} onClose={close} returnFocusTarget={trigger}>
    <div className="report-import">
      {kind==='standard' && <strong>{template || 'Standard template'}</strong>}
      {kind==='historical' && <label>Report source{' '}
        <select value={location} disabled={busy} onChange={event=>{
          setLocation(event.target.value as Location);
          select();
        }}>
          <option value="library">Library</option>
          <option value="project">Project folder</option>
          <option value="local">Local Word file</option>
        </select>
      </label>}
      {kind==='historical' && location!=='local' && <ReportCandidates key={location} projectId={projectId} scope={location} disabled={busy}
        select={candidate=>select({kind:location,candidate})}/>}
      {kind==='historical' && location==='local' && <label>Choose a local Word file
        <input type="file" accept=".docx" disabled={busy} onChange={event=>{
          const file=event.target.files?.[0];event.target.value='';
          if(file) select({kind:'local',file});
        }}/></label>}
      {kind!=='standard' && available.length>0 && <details><summary>Previously selected files</summary>
        {available.map(item=><button type="button" className="report-editor-link" key={item.source_id} disabled={busy}
          onClick={()=>select({kind:'retained',source:item})}>{item.file_name} · {item.sha256.slice(0,8)}</button>)}
      </details>}
      {source && source.kind!=='standard' && <strong>Selected · {source.kind==='local'?source.file.name:
        source.kind==='retained'?source.source.file_name:source.candidate.relative_path}</strong>}
      {source && <fieldset disabled={busy}><legend>How to use this report</legend>
        <label><input type="radio" name="report-import" checked={mode==='fields'} onChange={()=>setMode('fields')}/>Update selected content</label>
        {!isOriginal && <label><input type="radio" name="report-import" checked={mode==='replace'}
          onChange={()=>setMode('replace')}/>Replace the entire report</label>}
        {(isOriginal || source?.kind==='local') && <label><input type="radio" name="report-import" checked={mode==='original'}
          onChange={()=>setMode('original')}/>Use the complete report for this project</label>}
      </fieldset>}
      {source && <p>{mode==='fields'?'Compare supported chapters and choose the fields to update. Other content stays in place.':
        mode==='original'?'The report number must match. The entire document, including its results, will be used. The previous version stays in history.':
        'Rebuild using the approved template. Review the reusable content before replacing the entire report. The previous version stays in history.'}</p>}
      {error && <p role="alert">{error}</p>}
      <div className="report-workspace-action-row">
        <button type="button" disabled={busy} onClick={close}>Cancel</button>
        <button type="button" className="ui-primary-action" disabled={busy || !source} onClick={()=>source && proceed(source,mode)}>
          {mode==='fields'?'Compare content':mode==='original'?'Use complete report…':'Review replacement'}
        </button>
      </div>
    </div>
  </ReportDialog>;
}
