import { useEffect, useRef, useState } from 'react';
import { scenarioLabels } from '../../api/reportWording';
import { reviewSource, scanReports, type Progress, type ChapterSource, type ReportSource } from '../../api/reportWordingLibrary';
import { ActionBar, ActionButton } from '../../components/common/Actions';
import { WordingFields, type EditorProps } from './WordingFields';
import { WordingPreview } from './WordingPreview';

type Props = {projectId:string; onChange:()=>void; back:()=>void; backLabel?:string; onCandidateDone?:()=>void};
type Entry = {report:ReportSource; source:ChapterSource};
const ids = (entry:Entry) => entry.report.digest + ':' + entry.source.chapter;
const label = (chapter:number) => chapter===1 ? '1. Purpose':'2. Conclusions';

function reviewGroups(entries:Entry[]) {
  const groups = new Map<string,Entry[]>();
  for (const entry of entries) {
    const {chapter,warnings,text,scenario} = entry.source;
    const key = warnings.length ? ids(entry) : JSON.stringify([chapter,scenario,text.toLowerCase().replace(/[ \t]+/g,' ')]);
    const group = groups.get(key) ?? [];
    group.push(entry);
    groups.set(key, group);
  }
  return Array.from(groups.values()).sort((a,b)=>Number(!!b[0].source.warnings.length)-Number(!!a[0].source.warnings.length));
}

function HistoryText({entry}:{entry:Entry}) {
  const {report,source} = entry;
  return <>
    <small>{report.location}</small>
    <blockquote>{source.original}</blockquote>
    <details>
      <summary>Original Word paragraphs ({source.paragraphs.length})</summary>
      {source.paragraphs.map(p=><p key={p.id}>{p.text}</p>)}
      <small>SHA-256 · {report.digest}</small>
    </details>
    {source.warnings.length > 0 && <p role="alert">{source.warnings.join(' ')}</p>}
  </>;
}

export function WordingImport({projectId, onChange, back, backLabel='Templates', onCandidateDone}:Props) {
  const files = useRef<HTMLInputElement>(null);
  const folder = useRef<HTMLInputElement>(null);
  const controller = useRef<AbortController|null>(null);
  const [progress,setProgress] = useState<Progress>();
  const [scanning,setScanning] = useState(false);
  const [chapter,setChapter] = useState(0);
  const [reviewed,setReviewed] = useState<string[]>([]);
  const [selected,setSelected] = useState('');
  const [draft,setDraft] = useState<EditorProps['draft']>();
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  useEffect(()=>()=>controller.current?.abort(),[]);
  const reports = progress?.reports ?? [];
  const linked = reports.filter(report=>report.purpose_linked).length;
  const all = reports.flatMap(report=>report.chapters.map(source=>({report,source})));
  const pending = all.filter(e=>!e.source.reviewed && !reviewed.includes(ids(e)) && (!chapter || chapter===e.source.chapter));
  const groups = reviewGroups(pending);
  const group = groups.find(list=>ids(list[0]) === selected) ?? groups[0];
  const entry = group?.[0];
  const locked = busy || !!draft || scanning;
  async function inspect(input:HTMLInputElement) {
    const files = Array.from(input.files ?? []);
    input.value = '';
    if (!files.length) return;
    const scan = new AbortController();
    controller.current = scan;
    setScanning(true); setError(''); setReviewed([]); setSelected('');
    let linkedPurpose = false;
    try {
      await scanReports(projectId,files,scan.signal,next=>{
        linkedPurpose ||= next.reports.some(report=>report.purpose_linked);
        setProgress(next);
      });
    } catch (e) { if (!scan.signal.aborted) setError(e instanceof Error ? e.message : 'Retry scanning reports.'); }
    finally {
      setScanning(false);
      if (linkedPurpose && !scan.signal.aborted) onChange();
    }
  }
  async function review(skip=false) {
    setBusy(true); setError('');
    const {chapter,text,name,scenario} = entry.source;
    const batch = draft || skip ? [entry] : group;
    try {
      await reviewSource(projectId,chapter,batch.map(e=>e.report.digest),skip ? null : draft ?? {text,name,scenario});
      setReviewed(previous=>[...previous,...batch.map(ids)]);
      setDraft(undefined);
      if (draft) onCandidateDone?.();
      if (!skip) onChange();
    } catch (e) { setError(e instanceof Error ? e.message : 'Retry reviewing the source.'); }
    finally { setBusy(false); }
  }
  return <section className="wm" aria-label="Import from Word reports">
    <ActionBar label="Choose Word reports">
      <strong>Import from Word reports</strong>
      <input type="file" multiple hidden data-wording-scan aria-label="Reports to scan" accept=".docx" ref={files} onChange={e=>void inspect(e.target)}/>
      <input type="file" multiple hidden data-wording-scan aria-label="Report folder to scan" {...{webkitdirectory:''}} ref={folder} onChange={e=>void inspect(e.target)}/>
      <ActionButton icon="plus" disabled={locked} onClick={()=>files.current?.click()}>Add files…</ActionButton>
      <ActionButton icon="folder" disabled={locked} onClick={()=>folder.current?.click()}>Import folder</ActionButton>
      {scanning ? <ActionButton icon="close" onClick={()=>controller.current?.abort()}>Stop scan</ActionButton> :
        <ActionButton icon="arrow-left" disabled={locked} onClick={back}>{backLabel}</ActionButton>}
    </ActionBar>
    {!progress && <p>Choose Word reports or a folder. Only the selected reports’ chapter text and source details are retained locally for review.</p>}
    {progress && <>
      <ActionBar label="Scan results">
        <strong role="status">{scanning && 'Scanning ' + progress.processed + ' of ' + progress.total + ' · '}
          {reports.length} reports · {all.length} chapter texts · {all.reduce((count,e)=>count+e.source.paragraphs.length,0)} non-empty paragraphs</strong>
        <select aria-label="Filter review queue" disabled={locked} value={chapter} onChange={e=>setChapter(Number(e.target.value))}>
          <option value={0}>Purpose + Conclusions</option><option value={1}>Purpose</option><option value={2}>Conclusions</option>
        </select>
      </ActionBar>
      <small>{reports.filter(r=>r.reused).length} unchanged · {progress.skipped} skipped · {pending.length} to review
        {linked > 0 && ' · '+linked+' linked to existing Purpose templates'}</small>
      {progress.failures.length>0 && <details><summary role="alert">{progress.failures.length} files could not be read</summary>
        {progress.failures.map((f,i)=><p key={i}>{f}</p>)}</details>}
    </>}
    {error && <p role="alert">{error}</p>}
    {entry && <div className="wm-split">
      <div>
        <strong>Review queue</strong>
        <div className="wm-list">
          {groups.map(list=><button type="button" className="wm-item" key={ids(list[0])} disabled={locked} aria-pressed={list === group}
            onClick={()=>{ setSelected(ids(list[0])); setError(''); }}>
            {list[0].report.label} · {label(list[0].source.chapter)}
            <small>{list[0].source.warnings[0] || scenarioLabels[list[0].source.scenario]}
              {list.length>1 && ' · ' + list.length + ' sources'}</small>
          </button>)}
        </div>
      </div>
      <div className="wm-preview" key={ids(entry)}>
        <strong>Final text in Word</strong>
        <HistoryText entry={entry}/>
        {group.length>1 && <details><summary>Other matching sources ({group.length-1})</summary>
          {group.slice(1).map(other=><HistoryText key={ids(other)} entry={other}/>)}</details>}
        <strong>Reusable text · {scenarioLabels[entry.source.scenario]}</strong>
        {draft ? <WordingFields chapter={entry.source.chapter} draft={draft} change={setDraft} disabled={busy}/>
          : <WordingPreview text={entry.source.text} purposeFields={entry.source.chapter === 1}/>}
        <small>Matching templates gain a source. New candidates require review before use.</small>
        <ActionBar label="Review extracted wording">
          {draft ? <ActionButton icon="close" disabled={busy} onClick={()=>{setDraft(undefined);setError('');onCandidateDone?.();}}>Cancel</ActionButton> : <>
            <ActionButton icon="arrow-right" disabled={locked} onClick={()=>void review(true)}>Skip source</ActionButton>
            <ActionButton icon="edit" disabled={locked} onClick={()=>setDraft({
              text:entry.source.text,name:entry.source.name,scenario:entry.source.scenario
            })}>Edit this source</ActionButton>
          </>}
          <ActionButton variant="primary" icon="save" disabled={scanning} busy={busy} onClick={()=>void review()}>
            {!draft && group.length>1 ? 'Keep ' + group.length + ' matching sources':'Keep as a candidate'}</ActionButton>
        </ActionBar>
      </div>
    </div>}
  </section>;
}
