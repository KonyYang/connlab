import {requestJson} from './client';
import type {WorksheetBase, WorksheetIdentity, WorksheetText} from './resultsWorksheet';

// 'write' with no edits is the existing isolated read-only original path.
export type PreviewMode = 'save' | 'write';
export type PreviewAction = 'none' | 'create' | 'chapter' | 'worksheet' | 'photos';
export type PreviewChapter = {
  kind: 'chapter' | 'tables' | 'sample' | 'group' | 'equipment' | 'revision' | 'notes';
  request: {expected_revision:number; [key:string]:unknown};
  missing_photos?:boolean; state?:'current'|'retained'|'stale'|'inflight'|'missing';
  files?: {name:string; content?:string; content_sha256?:string}[];
};
export type PreviewRow = WorksheetIdentity & WorksheetText & WorksheetBase & {version:number};
export type PreviewRequest = {
  current_content?:true;
  expected_revision:number; output_id:string|null; output_sha256:string|null; matrix_id:string|null;
  mode:PreviewMode; action:PreviewAction; reason:string; chapters:PreviewChapter[]; worksheet:PreviewRow[];
  worksheet_versions?:(WorksheetIdentity & {version:number})[];
  token:string; plan_id:string; creation_review:string; worksheet_review:string;
};
export type PreviewItem = Partial<WorksheetIdentity> & {
  base_result?:string; base_comment?:string; previous_confirmation?:boolean;
  word_value?:Pick<WorksheetText,'result'|'comment'>; draft_value?:Pick<WorksheetText,'result'|'comment'>;
  affected_chapters?:number[]; final_slot_ids?:string[]; result_group?:{group_id:string;group_label:string};
  index?:number; kind?:string; part?:string; block_id?:string; photo_group?:number; chapter?:number|null;
  chapter_id?:string; chapter_title?:string;
  block_remap?:Record<string,string[]>; photo_slot_remap?:Record<string,string>;
  reason?:string; status?:string; mode?:string; body_only?:boolean; result?:string; comment?:string;
};
export type BodyConflict = WorksheetIdentity & {group_label:string; reason:string};
export type DraftReceipt = WorksheetIdentity & {version:number;request_id:string};
export type Replan = {plan_id:string;guard:string;edits:DraftReceipt[]};
export type ReportPlan = {
  save_guard?:string; replaces_plan_id?:string; body_conflicts?:BodyConflict[]; content_only?:boolean;
  project_id?:string; revision?:number; matrix_id?:string|null; output_id?:string|null; document_sha256?:string;
  plan_id:string; input_id:string; status:string; action:'create'|'update'|'none'; word_changed:boolean;
  body_review?:PreviewItem[];
  applied:PreviewItem[]; retained:PreviewItem[];
  targets:PreviewItem[]; excluded:PreviewItem[]; warnings:string[]; reason?:string; edits?:string[];
};

export type ReportPreviewResult = ReportPlan & {content_base64:string;page_count:number;mode:PreviewMode;working_copy?:boolean};

const path = (project:string) => '/api/projects/'+encodeURIComponent(project)+'/report-workspace/authoring/preview';
export const previewReport = (project:string, request:PreviewRequest, signal:AbortSignal) =>
  requestJson<ReportPreviewResult>(path(project), {
    method:'POST',body:JSON.stringify(request,(key,value)=>key==='content_sha256'?undefined:value),signal,
  });
export const validateReportPreview = (project:string, request:PreviewRequest, input_id:string, signal:AbortSignal) =>
  requestJson<{valid:boolean}>(path(project)+'/validate', {method:'POST',body:JSON.stringify({...request,input_id}),signal});

// Match the save form's file order, including mixed local and project images.
// Local file bytes live only for this preview, never in the recovery stores.
function encodeFile(file:File, signal:AbortSignal) {
  return new Promise<{name:string;content:string}>((resolve,reject)=>{
    signal.throwIfAborted();
    const reader=new FileReader();
    const abort=()=>reader.abort();
    signal.addEventListener('abort',abort,{once:true});
    reader.onloadend=()=>{
      signal.removeEventListener('abort',abort);
      if (typeof reader.result!=='string') reject(new Error('Could not read '+file.name+'. Reselect the photo and retry.'));
      else resolve({name:file.name,content:reader.result.slice(reader.result.indexOf(',')+1)});
    };
    reader.readAsDataURL(file);
  });
}

export async function previewPhotos(kind:'sample'|'group',form:FormData,signal:AbortSignal,
    missing=new Set<number>()):Promise<PreviewChapter> {
  const request=JSON.parse(String(form.get('request')));
  const files=await Promise.all(form.getAll('files').map(async (file,index)=>{
    if (typeof file==='string') throw new Error('Select the original photo file.');
    if (!missing.has(index)) {
      try {return await encodeFile(file,signal);}
      catch {signal.throwIfAborted();}
    }
    // Preserve the index. Never shift later files into the missing position.
    return {name:file.name};
  }));
  return {kind,request,files};
}
