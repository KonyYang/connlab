import {requestJson} from './client';
import type {WorksheetBase, WorksheetIdentity, WorksheetText} from './resultsWorksheet';

export type PreviewMode = 'working' | 'write';
export type PreviewAction = 'none' | 'create' | 'chapter' | 'worksheet' | 'photos';
export type PreviewChapter = {
  kind: 'chapter' | 'tables' | 'sample' | 'group' | 'equipment' | 'revision';
  request: {expected_revision:number; [key:string]:unknown};
  files?: {name:string; content?:string; content_sha256?:string}[];
};
export type PreviewRow = WorksheetIdentity & WorksheetText & WorksheetBase & {version:number};
export type PreviewRequest = {
  expected_revision:number; output_id:string|null; output_sha256:string|null; matrix_id:string|null;
  mode:PreviewMode; action:PreviewAction; reason:string; chapters:PreviewChapter[]; worksheet:PreviewRow[];
  token:string; plan_id:string; creation_review:string; worksheet_review:string;
};
export type PreviewItem = WorksheetIdentity & {
  reason?:string; status?:string; mode?:string; result?:string; comment?:string;
};
export type ReportPreviewResult = {
  input_id:string; content_base64:string; page_count:number; mode:PreviewMode; action:PreviewAction;
  targets:PreviewItem[]; excluded:PreviewItem[]; warnings:string[]; reason?:string; edits?:string[];
};

const path = (project:string) => '/api/projects/'+encodeURIComponent(project)+'/report-workspace/authoring/preview';
export const previewReport = (project:string, request:PreviewRequest, signal:AbortSignal) =>
  requestJson<ReportPreviewResult>(path(project), {
    method:'POST',body:JSON.stringify(request,(key,value)=>key==='content_sha256'?undefined:value),signal,
  });
export function validationRequest(request:PreviewRequest):PreviewRequest {
  return {...request,chapters:request.chapters.map(part=>!part.files ? part : {...part,
    files:part.files.map(file=>file.content_sha256 ? {name:file.name,content_sha256:file.content_sha256} : file),
  })};
}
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

export async function previewPhotos(kind:'sample'|'group',form:FormData,signal:AbortSignal):Promise<PreviewChapter> {
  const request=JSON.parse(String(form.get('request')));
  const files=await Promise.all(form.getAll('files').map(async file=>{
    if (typeof file==='string') throw new Error('Select the original photo file.');
    const encoded=await encodeFile(file,signal);
    // A file's name, timestamp and length cannot identify a replacement.
    if (!crypto.subtle || !file.arrayBuffer) return encoded;
    signal.throwIfAborted();
    const digest=await crypto.subtle.digest('SHA-256',await file.arrayBuffer());
    return {...encoded,content_sha256:Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,'0')).join('')};
  }));
  return {kind,request,files};
}
