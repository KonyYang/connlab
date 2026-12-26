import {useRef} from 'react';
import type {Drafts} from './reportDrafts';
import type {ReportMatrixStep} from '../../api/reportAuthoring';
import type {EditedCell} from './ReportVisit';

import type {ReportChapter} from '../../api/reportChapters';
import type {EquipmentRow} from './equipmentRows';

type Item={title:string;values:string[]};
export type LocalReview={equipment?:EquipmentRow[];targets:EditedCell['step'][];chapters:ReportChapter[];items:Item[];revision:number;entries:Drafts;change:number};

export function describeCell(steps:ReportMatrixStep[],{step,field}:EditedCell) {
  const row=steps.find(item=>item.group_id===step.group && item.row_id===step.row && item.step_token===step.token);
  if (!row) return;
  const label=/^group\s/i.test(row.group_label) ? row.group_label : 'Group '+row.group_label;
  return label+' · Step '+row.step_token+' · '+(field==='result'?'Result':'Comment');
}

// A selective copy for the engineer to inspect. Never used to re-create a save.
export function reviewItems(entries:Drafts,steps:ReportMatrixStep[],revision:number,cells:Map<string,string>,change:number,targets:EditedCell['step'][],equipment?:EquipmentRow[],chapters:ReportChapter[]=[]):LocalReview {
  const items=Object.values(entries).map(entry=>{
    const groupId=entry.photoGroup?.id ?? entry.notes?.group_id;
    const group=groupId && steps.find(step=>step.group_id===groupId)?.group_label;
    const values=[
      ...Object.values(entry.edits).flatMap(edit=>[edit.text,...edit.paragraphs ?? [],
        ...(edit.rows ?? edit.table_after ?? []).map(row=>row.join(' | ')),
        ...edit.notes?.map(item=>item.text) ?? [],...edit.figures?.map(item=>item.caption) ?? []]),
      ...entry.methodCells.map(cell=>cell.value),
      ...entry.notes?.items.map(item=>item.text) ?? [],
      ...entry.photos.flatMap(item=>[item.photo instanceof File ? item.photo.name : item.photo.file_name,
        item.caption,item.group_caption]),
      ...entry.missingPhotos,
      ...entry.photoPlan?.groups.flatMap(group=>[group.caption,...group.photos.flatMap(item=>
        [item.file?.name ?? item.missing_file,item.caption])]) ?? [],
    ].filter((value):value is string=>typeof value==='string' && value!=='');
    return {title:[entry.title,group,entry.notes && 'Notes'].filter(Boolean).join(' · '),values};
  });
  for (const [title,value] of cells) items.push({title,values:[value || 'Cleared']});
  if (equipment) items.push({title:'7. Equipment',values:equipment.map((row,i)=>
    (i+1)+'. '+row.id+(row.values ? ' · '+row.values.fields.join(' | ') : ''))});
  return {items,entries,revision,change,targets,chapters,equipment};
}

export function LocalEdits({review}:{review:LocalReview}) {
  const dialog=useRef<HTMLDialogElement>(null);
  if (!review.items.length) return null;
  return <>
    <button className="report-editor-link" type="button" onClick={()=>dialog.current?.showModal()}>Review local edits</button>
    <dialog ref={dialog} aria-label="Local edits" className="report-local-edits">
      <header><strong>Local edits · Revision {review.revision}</strong>
        <button type="button" className="report-editor-link" onClick={()=>dialog.current?.close()}>Close</button></header>
      <p>Copy anything you need before reloading. Saved worksheet drafts are kept separately.</p>
      {review.equipment && <p>Saved equipment drafts are kept separately. Review earlier IDs before use.</p>}
      {review.items.map(({title,values},i)=><section key={i}>
        <strong>{title}</strong><div>{values.join('\n') || 'Review the current selection or cleared content.'}</div>
      </section>)}
    </dialog>
  </>;
}
