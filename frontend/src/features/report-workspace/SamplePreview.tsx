import { useEffect, useRef, useState } from 'react';
import { ActionBar, ActionButton } from '../../components/common/Actions';
import type { ChapterHandle } from './WordChapterEditor';
import { ReportDialog } from './ReportDialog';

type Props = {disabled:boolean; getEditor:()=>ChapterHandle|null};
export function SamplePreview({disabled,getEditor}:Props) {
  const [trigger,setTrigger] = useState<HTMLButtonElement|null>(null);
  const [pdf,setPdf] = useState<{url:string;page:number}>();
  const [error,setError] = useState('');
  const sequence = useRef(0);
  useEffect(()=>()=>{ sequence.current++; },[]);
  useEffect(()=>()=>{ if (pdf) URL.revokeObjectURL(pdf.url); },[pdf]);
  function close() {
    sequence.current++;
    setTrigger(null);
    setPdf(undefined);
    setError('');
  }
  async function preview(button:HTMLButtonElement) {
    const render = getEditor()?.previewSamples;
    if (!render || trigger) return;
    const id = ++sequence.current;
    setTrigger(button);
    try {
      const result = await render();
      if (id !== sequence.current) return;
      const page = Number(result.fileName?.match(/page-(\d+)\.pdf/)?.[1] ?? 0);
      setPdf({url:URL.createObjectURL(result.blob),page});
    } catch (cause) {
      if (id === sequence.current) setError(cause instanceof Error ? cause.message : 'Check Word and try the preview again.');
    }
  }
  const source = pdf && pdf.url+'#page='+(pdf.page || 1)+'&view=Fit';
  return <>
    <ActionButton icon="file" disabled={disabled || !!trigger} onClick={e=>void preview(e.currentTarget)}>Preview Word</ActionButton>
    {trigger && <ReportDialog title="Sample description · Word preview" busy={false} onClose={close} returnFocusTarget={trigger}>
      <div className="sample-preview-body">
        <ActionBar label="Word preview controls">
          {pdf ? <a href={source} target="_blank" rel="noreferrer">Open full PDF{pdf.page ? ' · Page '+pdf.page : ''}</a>
            : !error && <p role="status">Rendering a copy in Word…</p>}
          <ActionButton icon="close" onClick={close}>Close</ActionButton>
        </ActionBar>
        {error && <p role="alert">{error}</p>}
        {pdf && !pdf.page && <p role="status">Chapter heading not found. Search for Sample description in the PDF.</p>}
        {pdf && <iframe title="Sample description pages" src={source}/>}
      </div>
    </ReportDialog>}
  </>;
}
