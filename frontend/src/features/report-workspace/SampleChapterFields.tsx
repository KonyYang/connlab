import { SampleGrid } from './SampleGrid';
import { sampleRows } from './sampleGridModel';
import { SampleGallery } from './SampleGallery';
import { SampleDates, SampleInspection, SampleWording } from './SampleWording';
import { fixedNote, parseReceipt, receiptLine } from './sampleReceipt';
import { useSampleDifferences } from './useSampleDifferences';
import type { PhotoPlan } from '../../api/sampleGallery';
import type { ReactNode } from 'react';
import type { ReportSource, SampleChapter, SamplePhotoDraft } from '../../api/reportAuthoring';
import type { ChapterBlock, ChapterEdit } from '../../api/reportChapters';
import { SamplePhotoField, duplicatePhotoNames } from './SamplePhotoField';
import './sampleChapter.css';

type Table = Extract<ChapterBlock,{kind:'table'}>;
type Props = {
  projectId:string; outputId:string; chapter:SampleChapter; sources:ReportSource[];
  edits:Record<string,ChapterEdit>; edit:(id:string,change:Partial<ChapterEdit>) => void;
  photos:SamplePhotoDraft[]; changePhotos:(next:SamplePhotoDraft[]) => void;
  disabled:boolean; revision:number; compare?:()=>void; compareDisabled?:boolean;
  plan?:PhotoPlan; changePlan:(next:PhotoPlan)=>void;
  notesEditor?:ReactNode;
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

export function SampleChapterFields(props: Props) {
  const {projectId,outputId,chapter,sources,edits,edit,photos,changePhotos,wording,revision,
    plan,changePlan,disabled,compare,compareDisabled} = props;
  const targets = chapter.sample_photos ?? [];
  const paragraphs = chapter.blocks.filter(block => block.kind === 'paragraph');
  const receipts = paragraphs.filter(block => receiptLine.test(block.text) && parseReceipt(block.text));
  const tables = chapter.blocks.filter((b):b is Table => b.kind === 'table');
  const grids = tables.filter(b => b.sample_grid);
  const grid = grids.length === 1 ? grids[0] : undefined;
  const samples = sampleRows(grid, grid && edits[grid.id]);
  const fallback = tables.find(b => /^description$/i.test(b.rows[0]?.[0]?.trim() ?? '')
    && /^(?:part\s*(?:#|number|no\.?)|p\/n)$/i.test(b.rows[0]?.[1]?.trim() ?? ''));
  const legacyRows = fallback ? (edits[fallback.id]?.rows ?? fallback.rows).slice(1)
    .map((cells,i) => ({row:i+1,part:cells[1]?.trim()})).filter(s => !!s.part) : [];
  const projectPhotos = sources.filter(source => source.role === 'photo');
  const {toolbar,differences} = useSampleDifferences(projectId,outputId,revision,compare,compareDisabled);
  const group = plan ?? chapter.photo_plan;
  const captions = new Set(group?.caption_ids);
  const placeholders = new Set(targets.filter(item => item.kind === 'placeholder').map(item => item.id));
  const notes = paragraphs.filter(b => b.text.trim() === fixedNote && !edits[b.id]);
  const wordingBlocks = paragraphs.filter(b => !captions.has(b.id) && !placeholders.has(b.id));
  const dates = receipts.map(block => block.editable && <SampleDates key={block.id}
    text={edits[block.id]?.text ?? block.text} change={text => edit(block.id,{text})} />);
  return <div className="sample-chapter">
    {!grid && dates}
    {!grid && toolbar}
    {tables.map(block => block.sample_grid
      ? <SampleGrid key={block.id} block={block} disabled={disabled} dates={block === grid ? dates : undefined} draft={edits[block.id]} change={change=>edit(block.id,change)}
        differences={block === grid ? differences : {}} toolbar={block === grid ? toolbar : undefined}/>
      : <SampleTable key={block.id} block={block} rows={edits[block.id]?.rows ?? block.rows}
        change={rows => edit(block.id,{rows})}/>)}
    {props.notesEditor}
    <SampleInspection blocks={wordingBlocks} edits={edits} edit={edit} suggestion={chapter.inspection_suggestion}/>
    {notes.map(block => <p key={block.id} className="sample-fixed-note">{block.text}</p>)}
    {!chapter.blocks.length && !targets.length && !group && <p>No editable sample content was found in Word.</p>}
    {chapter.photo_plan_warning && <p role="status">{chapter.photo_plan_warning}</p>}
    {group && !photos.length ? <SampleGallery projectId={projectId} outputId={outputId} plan={group}
      change={changePlan} sources={sources} samples={samples} disabled={disabled}/> : <>
      {paragraphs.filter(b=>placeholders.has(b.id) && !photos.some(p=>p.target_id === b.id)).map(b=>
        <details key={b.id}><summary>Photo placeholder · {b.text}</summary>
          <label>Placeholder text<textarea rows={1} disabled={!b.editable} value={edits[b.id]?.text ?? b.text}
            onChange={event=>edit(b.id,{text:event.target.value})}/></label>
        </details>)}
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
        chapterId={chapter.id} target={target} samples={grid ? samples : legacyRows} sources={projectPhotos} drafts={photos} change={changePhotos}
        textEdited={target.kind === 'placeholder' && !!edits[target.id]} />)}
    </section>}
    </>}
    <SampleWording blocks={wordingBlocks}
      plan={plan} edits={edits} edit={edit} wording={wording}/>
  </div>;
}
