import { useState, type ReactNode } from 'react';
import type { ChapterBlock, ChapterEdit } from '../../api/reportChapters';
import type { PhotoPlan } from '../../api/sampleGallery';
import { ActionBar, ActionButton, IconButton } from '../../components/common/Actions';
import { fixedNote, inspection, parseReceipt, previewLead, receiptLine, setDates } from './sampleReceipt';

export function SampleDates({text,change}:{text:string;change:(text:string)=>void}) {
  const parts = parseReceipt(text);
  if (!parts) return null;
  const values = parts.dates.map(item => item.iso);
  return <ActionBar label="Receipt dates" className="sample-dates">
    <span className="sample-date-label">Date received</span>
    {values.map((iso,i) => <div className="sample-day" key={i}>
      <input type="date" aria-label={values.length === 1 ? 'Date received' : 'Date received '+(i+1)}
        value={iso} min="1000-01-01" max="9999-12-31" onChange={event=>{
          if (!event.target.validity.valid) return;
          change(setDates(parts,values.map((v,k)=>k===i?event.target.value:v)));
        }} />
      {(iso || values.length>1) && <IconButton variant="quiet" icon="close" label={'Remove date '+(i+1)}
        onClick={()=>change(setDates(parts,values.filter((_,k)=>k!==i)))}/>}
    </div>)}
    <ActionButton size="compact" icon="plus" variant="quiet" title="Add date" aria-label="Add date" disabled={values.includes('')}
      onClick={event=>{
        const bar = event.currentTarget.parentElement;
        change(setDates(parts,[...values,'']));
        requestAnimationFrame(()=>bar?.querySelectorAll('input')[values.length]?.focus());
      }}><span>Add date</span></ActionButton>
  </ActionBar>;
}

type Props = {
  blocks: Extract<ChapterBlock,{kind:'paragraph'}>[]; plan?:PhotoPlan;
  edits:Record<string,ChapterEdit>; edit:(id:string,change:Partial<ChapterEdit>)=>void;
  wording:(id:string)=>ReactNode;
};

export function SampleInspection({blocks,edits,edit,suggestion=inspection}: Pick<Props,'blocks'|'edits'|'edit'> & {suggestion?:string}) {
  const wording = suggestion.trim();
  const lines = blocks.map(block=>({block,text:edits[block.id]?.text ?? block.text}));
  const receipts = lines.filter(({block})=>receiptLine.test(block.text));
  if (!wording || receipts.length !== 1 || !receipts[0].block.editable) return null;
  const {block,text} = receipts[0];
  const parts = parseReceipt(text);
  if (!parts?.dates.length || !parts.dates.every(d=>d.iso) || !/^\s*\./.test(parts.after)) return null;
  if (lines.some(line=>line.text.includes(wording) ||
      /magnification|unacceptable|rejected|damaged|inspection|examined|not acceptable/i.test(line.text))) return null;
  // Insert into the saved paragraph, never the preview with provisional figure numbers.
  const updated = text.slice(0,-parts.after.length)+parts.after.replace(/^(\s*\.)/,match=>match+' '+wording);
  return <div className="chapter-suggestion">
    <span>{wording}</span>
    <ActionButton size="compact" variant="quiet" icon="reports" onClick={()=>edit(block.id,{text:updated})}>
      Record acceptable low-magnification inspection</ActionButton>
  </div>;
}

export function SampleWording({blocks,edits,edit,plan,wording}:Props) {
  const [wordingId,setWordingId] = useState('');
  const [manual,setManual] = useState('');
  let caption = 0, note = 0;
  const count = plan?.groups.reduce((n,g)=>n+g.photos.length,0);
  if (!blocks.length) return null;
  const unresolved = blocks.some(b => receiptLine.test(b.text) && !parseReceipt(edits[b.id]?.text ?? b.text));
  return <>
    {unresolved && <p role="status">Check the original receipt under Report wording. Its dates are not clear.</p>}
    <details className="sample-wording">
      <summary>Report wording</summary>
      {blocks.map(block=>{
        const draft = edits[block.id];
        const raw = draft?.text ?? block.text;
        const text = count !== undefined ? previewLead(raw,plan?.start ?? 1,count,block.text) : raw;
        const isReceipt = receiptLine.test(block.text);
        const isCaption = /^\s*(?:fig(?:ure)?\.?|图)\s*\d/i.test(block.text);
        const label = isReceipt ? 'Receipt text' : isCaption ? 'Figure caption '+(++caption)
          : block.text.trim() === fixedNote ? 'Requestor statement' : 'Description text '+(++note);
        const parts = isReceipt ? parseReceipt(text) : undefined;
        const change = (value:string) => edit(block.id,{text:value});
        const editing = block.editable && (manual===block.id || (isReceipt && !parts));
        return <div key={block.id} className="sample-paragraph">
          {editing ? <label>{label}<textarea rows={isCaption ? 1 : 3} value={raw}
            onChange={event=>change(event.target.value)} /></label> : <p className="sample-preserved">{text}</p>}
          {block.editable && <ActionBar label={label+' actions'}>
            {(!isReceipt || parts) && <ActionButton icon={editing?'file':'edit'} variant="quiet" size="compact"
              aria-label={(editing?'Preview ':'Edit ')+label}
              onClick={()=>setManual(editing?'':block.id)}>{editing?'Preview':'Edit'}</ActionButton>}
            <ActionButton icon="library" size="compact" variant="quiet" aria-expanded={wordingId===block.id}
              aria-label={'Reuse wording for '+label} onClick={()=>{
                setManual(block.id); setWordingId(wordingId===block.id?'':block.id);
              }}>{wordingId===block.id?'Hide wording':'Reuse wording'}</ActionButton>
          </ActionBar>}
          {wordingId === block.id && wording(block.id)}
          {draft && <details><summary>Original Word text</summary><p>{block.text}</p></details>}
        </div>;
      })}
    </details>
  </>;
}
