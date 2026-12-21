import {groupPhotoForm,sampleForm,type ReportAuthoringState} from '../../api/reportAuthoring';
import type {ReportChapter} from '../../api/reportChapters';
import {previewPhotos,type PreviewChapter,type PreviewRequest} from '../../api/reportPreview';
import {alignPhotoPlan,type PhotoPlan} from '../../api/sampleGallery';
import {readEquipmentDraftForTemplate,retainedEquipmentPreview} from './ReportEquipmentEditor';
import {effectiveTestDates} from './wordHeaderValues';
import {methodSources} from './MethodTable';
import {sampleRows} from './sampleGridModel';
import type {Draft,ReportDrafts} from './reportDrafts';
import type {ScopeReader} from './previewInputs';

type Editor = {
  state:ReportAuthoringState; chapters:ReportChapter[]; drafts:ReportDrafts;
  equipment?:boolean; equipmentRaw:string|null; worksheetReview:()=>string|undefined;
  worksheetVersions?:()=>PreviewRequest['worksheet_versions'];
};
function tableChanges(entries:Draft[]) {
  const changes=entries.map(({chapter,edits,methodCells})=>({
    chapter_id:chapter,edits:Object.values(edits),method_sources:methodSources(methodCells,edits),
  }));
  return JSON.parse(JSON.stringify(changes,(key,value)=>key==='preview'?undefined:value));
}

function uploadPositions(plan:PhotoPlan,missing:Set<number>) {
  let index=0;
  return {...plan,groups:plan.groups.map(group=>({...group,photos:group.photos.map(photo=>{
    if (photo.missing_file) {
      missing.add(index++);
      return {...photo,missing_file:undefined,file:new File([],photo.missing_file)};
    }
    if (photo.file) index++;
    return photo;
  })}))};
}

async function chapterInput(d:Draft, chapter:ReportChapter|undefined, signal:AbortSignal):Promise<PreviewChapter> {
  const {chapter:chapter_id,revision:expected_revision,output:output_id,edits,photoGroup,initial}=d;
  if (d.notes) {
    const {group_id,matrix_id,items}=d.notes;
    return {kind:'notes',request:{chapter_id,expected_revision,group_id,matrix_id,
      notes:items.map(({id,text})=>({id,text}))}};
  }
  if (initial) return {kind:'revision',state:initial.description.trim() && initial.date ? 'current':'missing',
    request:{expected_revision,output_id,mode:'initial',description:initial.description.trim(),revision_date:initial.date}};
  const request={expected_revision,chapter_id,edits:Object.values(edits)};
  if (d.missingPhotos.length) return {kind:'chapter',missing_photos:true,request};
  if (d.photoPlan || d.photos.length) {
    const missing=new Set<number>();
    try {
      let plan=d.photoPlan && uploadPositions(d.photoPlan,missing);
      if (plan && !photoGroup) {
        const table=chapter?.blocks.find(block=>block.kind==='table' && block.sample_grid);
        plan=alignPhotoPlan(plan,table?.kind==='table'?sampleRows(table,edits[table.id]):[]);
      }
      if (photoGroup && plan) return await previewPhotos('group',
        groupPhotoForm(expected_revision,chapter_id,photoGroup.matrix,photoGroup.id,plan),signal,missing);
      return await previewPhotos('sample',sampleForm(expected_revision,chapter_id,request.edits,d.photos,plan),signal,missing);
    } catch {
      signal.throwIfAborted();
      // A caption without a file, or an unresolved link, must never turn into a deletion.
      if (photoGroup) return {kind:'group',state:'missing',request:{...request,
        group_id:photoGroup.id,matrix_id:photoGroup.matrix,photo_plan:{groups:[]}}};
      return {kind:'chapter',missing_photos:true,request};
    }
  }
  const methods=methodSources(d.methodCells,edits);
  return {kind:'chapter',state:d.invalid?'missing':undefined,request:{...request,
    header_source_sha256:d.headerSource,method_sources:methods.length?methods:undefined,
    draft_scope:d.scope?.length?{scope:d.scope,details:d.details}:undefined}};
}

// Selection and ordering are independent of the active chapter. Both commands
// use this reader. Only the server resolves safety and dependencies.
export function editorPreviewScope({state,chapters,drafts,equipment,equipmentRaw,worksheetReview,worksheetVersions}:Editor):ScopeReader {
  return ()=>({action:'none',worksheetReview:worksheetReview(),worksheetVersions:worksheetVersions?.(),async chapters(signal,read) {
    if (!drafts.check()) throw new Error(drafts.problem);
    const expected_revision=state.revision;
    const entries=Object.values(drafts.entries);
    const tables=entries.filter(item=>item.table);
    const result:PreviewChapter[]=[];
    const header=chapters.find(item=>item.number===0);
    if (header?.header?.pending && !drafts.chapter(header.id)) result.push({kind:'chapter',request:{
      expected_revision,chapter_id:header.id,edits:[],header_source_sha256:header.header.source_sha256}});
    if (tables.length) result.push({kind:'tables',request:{expected_revision,chapters:tableChanges(tables)}});
    for (const draft of entries) {
      if (!draft.table) result.push(await chapterInput(draft,chapters.find(c=>c.id===draft.chapter),signal));
    }
    if (!equipment && (readEquipmentDraftForTemplate(state.project_id,state)?.raw ?? null)!==equipmentRaw)
      throw new Error('The equipment list changed in another window. Review Chapter 7 before saving.');
    const ids=equipment ? await read?.(signal) : retainedEquipmentPreview(state);
    if (ids) {
      // The editor may have been unmounted since adoption. Recheck both active
      // and retained rows before preview/save, including an incomplete header.
      const dates=header && effectiveTestDates(header,drafts.chapter(header.id)?.edits);
      const reviewed=ids.request.catalog_period;
      result.push(dates!==undefined && typeof reviewed==='string' && dates!==reviewed
        ? {...ids,state:'stale'} : ids);
    }
    if (!drafts.check()) throw new Error(drafts.problem);
    return result;
  }});
}
