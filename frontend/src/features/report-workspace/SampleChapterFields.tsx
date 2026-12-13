import { useState, type ReactNode } from 'react';
import type { ReportSource, SampleChapter, SamplePhotoDraft } from '../../api/reportAuthoring';
import type { ChapterBlock, ChapterEdit } from '../../api/reportChapters';
import { SamplePhotoField, duplicatePhotoNames } from './SamplePhotoField';
import './sampleChapter.css';

type Table = Extract<ChapterBlock,{kind:'table'}>;
type Props = {
  projectId:string; outputId:string; chapter:SampleChapter; sources:ReportSource[];
  edits:Record<string,ChapterEdit>; edit:(id:string,change:Partial<ChapterEdit>) => void;
  photos:SamplePhotoDraft[]; changePhotos:(next:SamplePhotoDraft[]) => void;
  wording:(id:string) => ReactNode;
};

function SampleTable({block,rows,change}: {block:Table; rows:string[][]; change:(rows:string[][]) => void}) {
  const positional = rows.some(row => row.length !== rows[0].length)
    || block.layout.some(row => row.some(cell => cell.span > 1 || cell.merge));
  function rowFields(row:string[], r:number) {
    return <div className="sample-grid">{row.map((cell,c) => {
      const name = positional ? 'Row ' + (r+1) + ', cell ' + (c+1)
        : (r && rows[0]?.[c]?.trim()) || 'Column ' + (c+1);
      return block.editable && block.editable_cells[r]?.[c]
        ? <label key={c}>{name}<textarea rows={1} value={cell} onChange={event =>
          change(rows.map((line,i) => i === r ? line.map((value,j) => j === c ? event.target.value : value) : line))} /></label>
        : <div key={c}><strong>{name}</strong><div>{cell || '—'}</div></div>;
    })}</div>;
  }
  const original = rows !== block.rows && <details><summary>Original Word table</summary>
    <div className="sample-original-table"><table><tbody>{block.rows.map((row,r) =>
      <tr key={r}>{row.map((cell,c) => <td key={c}>{cell}</td>)}</tr>)}</tbody></table></div>
  </details>;
  if (positional) return <section className="sample-table">
    <small>This table has a custom layout. Edit by Word row and cell.</small>
    {rows.map((row,r) => <div key={r}>{rowFields(row,r)}</div>)}
    {original}
  </section>;
  return <section className="sample-table">
    {rows.slice(1).map((row,i) => <fieldset key={i}>
      <legend>{rows.length === 2 ? 'Sample' : 'Sample ' + (i+1)}</legend>{rowFields(row,i+1)}
    </fieldset>)}
    {!!rows.length && (rows.length === 1 ? rowFields(rows[0],0)
      : block.editable && block.editable_cells[0]?.some(Boolean) && <details>
        <summary>Column headings</summary>{rowFields(rows[0],0)}
      </details>)}
    {original}
  </section>;
}

const receipt = /\breceived\b|\breceipt\b|\[RECEIVED SAMPLES DATE\]/i;
const date = /\[RECEIVED SAMPLES DATE\]|\[To be confirmed\]|DDMMMYYYY|\b(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4}|\d{1,2}[-/ .]?[a-z]{3,9}[-/ .]?\d{4}|[a-z]{3,9}(?:\.\s*|\s+)\d{1,2},?\s+\d{4})\b/gi;

function clearDate(value:string) {
  if (/^\[|^DDMMMYYYY$/i.test(value)) return true;
  const ymd = /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/.exec(value);
  const mdy = /^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$/.exec(value);
  const words = /^([a-z]+)[.\s]+(\d{1,2}),?\s+(\d{4})$/i.exec(value);
  const dayFirst = /^(\d{1,2})[-/ .]?([a-z]+)[-/ .]?(\d{4})$/i.exec(value);
  if (mdy && Number(mdy[2]) <= 12 && Number(mdy[1]) !== Number(mdy[2])) return false;
  const name = (words?.[1] ?? dayFirst?.[2] ?? '').toLowerCase();
  const monthNames = 'january february march april may june july august september october november december'.split(' ');
  const month = name ? 1 + monthNames.findIndex(m => m === name || m.slice(0,3) === name) : Number(ymd?.[2] ?? mdy?.[1]);
  const day = Number(ymd?.[3] ?? mdy?.[2] ?? words?.[2] ?? dayFirst?.[1]);
  const year = Number(ymd?.[1] ?? mdy?.[3] ?? words?.[3] ?? dayFirst?.[3]);
  const result = new Date(Date.UTC(year,month-1,day));
  return result.getUTCFullYear() === year && result.getUTCMonth() === month-1 && result.getUTCDate() === day;
}

// Replace only a uniquely identifiable receipt token. Other dates may refer to tests or revisions.
function receiptParts(original:string) {
  const matches = Array.from(original.matchAll(date)).filter(match => {
    const before = original.slice(0,match.index);
    return /^\[RECEIVED SAMPLES DATE\]$/i.test(match[0])
      || /\b(?:received|receipt)\b[^.!?;,\[\]\d\n]{0,80}(?:\bon|\bdated?|:)\s*$/i.test(before);
  });
  if (matches.length !== 1 || !clearDate(matches[0][0])) return;
  const match = matches[0];
  const after = original.slice(match.index! + match[0].length);
  if (!/^\s*(?:$|[.!?]|\n)/.test(after)) return;
  return {before:original.slice(0,match.index),after};
}

const inspection = 'Prior to testing, the samples were examined at low magnification and judged to be acceptable for testing.';

function Receipt({original,text,change}: {original:string;text:string;change:(next:string) => void}) {
  const [full,setFull] = useState(false);
  const parts = receiptParts(text) ?? receiptParts(original);
  const first = parts?.after.match(/^(\s*\.)([\s\S]*)$/);
  const offerInspection = first && clearDate(text.slice(parts!.before.length,text.length-parts!.after.length))
    && !/magnification|unacceptable|rejected|damaged/i.test(text);
  const raw = <label>Receipt text<textarea rows={3} value={text} onChange={event => change(event.target.value)} /></label>;
  const canSplit = parts && text.startsWith(parts.before) && text.endsWith(parts.after)
    && text.length >= parts.before.length + parts.after.length;
  if (full || !canSplit) return <div className="sample-receipt">{raw}
    {canSplit && <button type="button" className="report-editor-link" onClick={() => setFull(false)}>Edit date only</button>}</div>;
  return <div className="sample-receipt">
    <label>Date received<input value={text.slice(parts.before.length,text.length-parts.after.length)}
      onChange={event => change(parts.before + event.target.value + parts.after)} /></label>
    <button type="button" className="report-editor-link" onClick={() => setFull(true)}>Edit full receipt text</button>
    {offerInspection && <button type="button" className="report-editor-link" onClick={() =>
      change(text.slice(0,text.length-parts.after.length) + first[1] + ' ' + inspection + first[2])}>
      Record acceptable low-magnification inspection</button>}
    <p>{text}</p>
  </div>;
}

export function SampleChapterFields({projectId,outputId,chapter,sources,edits,edit,photos,changePhotos,wording}: Props) {
  const [wordingId,setWordingId] = useState('');
  const targets = chapter.sample_photos ?? [];
  const placeholders = new Set(targets.filter(item => item.kind === 'placeholder').map(item => item.id));
  const captions = new Set(targets.filter(item => item.kind === 'insert').map(item => item.id));
  const receipts = chapter.blocks.filter(block => block.kind === 'paragraph' && receipt.test(block.text));
  const tables = chapter.blocks.filter((block): block is Table => block.kind === 'table'
    && /^description$/i.test(block.rows[0]?.[0]?.trim() ?? '')
    && /^(?:part\s*(?:#|number|no\.?)|p\/n)$/i.test(block.rows[0]?.[1]?.trim() ?? ''));
  const table = tables.length === 1 ? tables[0] : undefined;
  const samples = table ? (edits[table.id]?.rows ?? table.rows).slice(1)
    .map((cells,i) => ({row:i+1,part:cells[1]?.trim()})).filter(s => !!s.part) : [];
  const projectPhotos = sources.filter(source => source.role === 'photo');
  let note = 0, caption = 0;
  return <div className="sample-chapter">
    {chapter.blocks.map(block => {
      const draft = edits[block.id];
      if (block.kind === 'table') return <SampleTable key={block.id} block={block} rows={draft?.rows ?? block.rows}
        change={rows => edit(block.id,{rows})} />;
      if (!block.editable) return block.text && <p key={block.id} className="sample-preserved">{block.text}</p>;
      const text = draft?.text ?? block.text;
      const change = (value:string) => edit(block.id,{text:value});
      if (placeholders.has(block.id)) return photos.some(item => item.target_id === block.id) ? null
        : <details key={block.id}><summary>Photo placeholder · {block.text}</summary>
          <label>Placeholder text<textarea rows={1} value={text} onChange={event => change(event.target.value)} /></label>
        </details>;
      const isReceipt = receipt.test(block.text);
      const isCaption = captions.has(block.id) || /^\s*(?:fig(?:ure)?\.?|图)\s*\d/i.test(block.text);
      const label = isReceipt ? 'Receipt text' : isCaption ? 'Figure caption ' + (++caption) : 'Description text ' + (++note);
      return <div key={block.id} className="sample-paragraph">
        {isReceipt && receipts.length === 1 ? <Receipt original={block.text} text={text} change={change} />
          : <label>{label}<textarea rows={isCaption ? 1 : 2} value={text} onChange={event => change(event.target.value)} /></label>}
        <button type="button" className="report-editor-link" aria-expanded={wordingId === block.id}
          aria-label={'Reuse wording for ' + label} onClick={() => setWordingId(wordingId === block.id ? '' : block.id)}>
          {wordingId === block.id ? 'Hide wording' : 'Reuse wording'}
        </button>
        {wordingId === block.id && wording(block.id)}
        {draft && <details><summary>Original Word text</summary><p>{block.text}</p></details>}
      </div>;
    })}
    {!chapter.blocks.length && !targets.length && <p>No editable sample content was found in Word.</p>}
    {targets.length > 0 && <section className="sample-photos">
      <h3>Sample photos</h3>
      {!photos.length && !targets.some(t => t.kind === 'existing') &&
        <small role="status">No sample photo is embedded. Add a photo or keep this as a draft.</small>}
      {chapter.sample_reference_warning && (photos.some(p => targets.some(t => t.id === p.target_id && t.kind !== 'existing'))
        || targets.some(t => t.kind === 'insert' && edits[t.id])) &&
        <p role="status">{chapter.sample_reference_warning}</p>}
      {targets.some(item => item.editable) && <small>PNG or JPEG · 20 MiB per file · Up to 40 photos and 50 MiB per save</small>}
      {duplicatePhotoNames(photos) && <p role="status">Some photos share a file name. Rename different images before saving. The same image can be used more than once.</p>}
      {targets.map(target => <SamplePhotoField key={target.id} projectId={projectId} outputId={outputId}
        chapterId={chapter.id} target={target} samples={samples} sources={projectPhotos} drafts={photos} change={changePhotos}
        textEdited={target.kind === 'placeholder' && !!edits[target.id]} />)}
    </section>}
  </div>;
}
