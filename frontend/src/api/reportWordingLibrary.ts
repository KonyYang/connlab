import { requestBlobResponse, requestJson } from './client';
import type { WordingInput, WordingTemplate } from './reportWording';

type Paragraph = { id:string; text:string };
export type ChapterSource = Pick<WordingInput,'chapter'|'text'|'name'|'scenario'> & {
  original:string; warnings:string[]; paragraphs:Paragraph[]; reviewed:boolean;
};
export type ReportSource = {
  digest:string; location:string; label:string; chapters:ChapterSource[]; reused:boolean; purpose_linked?:boolean;
};
export type LibraryItem = WordingTemplate & {
  version:number; uses:number; last_used:string; legacy?:boolean;
  status:'available'|'candidate'|'archived'; history:WordingTemplate[];
  events?:{action:string; when:string}[];
  sources:{label:string; source:string; location?:string; original?:ChapterSource}[];
};
type FileResult = ReportSource | {location:string; error:string} | {location:string; skipped:true};
type Action = 'archive'|'restore'|'prefer'|'unprefer'|'enable';

const path = (projectId:string) => '/api/projects/' + encodeURIComponent(projectId) + '/report-workspace/authoring/wording';
const post = (body:unknown) => ({ method:'POST', body:JSON.stringify(body) });
export const getLibrary = (projectId:string, chapter:number) =>
  requestJson<LibraryItem[]>(path(projectId) + '/manage?chapter=' + chapter);
export const updateTemplate = (projectId:string, item:Pick<WordingTemplate,'id'|'chapter'>, action:Action) =>
  requestJson<WordingTemplate>(path(projectId) + '/' + encodeURIComponent(item.id) + '/status', post({ chapter:item.chapter, action }));
export const reviewSource = (projectId:string, chapter:number, digests:string[],
  candidate:Pick<WordingInput,'name'|'text'|'scenario'> | null) =>
  requestJson<WordingTemplate|null>(path(projectId) + '/review', post({chapter, digests, candidate}));

export type PurposeImportPreview = {
  token:string; new_templates:Pick<WordingTemplate,'name'|'text'|'scenario'>[]; skipped:number; errors:string[];
};

function packageUpload(file:File,token?:string) {
  const body=new FormData();
  body.append('file',file);
  if (token) body.append('token',token);
  return {method:'POST',body};
}
function templateTransfer(kind:'purpose'|'conclusion') {
  const endpoint = (projectId:string) => path(projectId) + '/' + kind + '-templates';
  return {
    download:(projectId:string)=>requestBlobResponse(endpoint(projectId) + '/export'),
    preview:(projectId:string,file:File)=>
      requestJson<PurposeImportPreview>(endpoint(projectId) + '/preview',packageUpload(file)),
    upload:(projectId:string,file:File,token:string)=>
      requestJson<{imported:number;skipped:number}>(endpoint(projectId) + '/import',packageUpload(file,token)),
  };
}
export const {download:exportPurposeTemplates,preview:previewPurposeTemplates,upload:importPurposeTemplates} =
  templateTransfer('purpose');
export const conclusionTemplates = templateTransfer('conclusion');

type Selected = { file:File; location:string };
export type Progress = { reports:ReportSource[]; failures:string[]; skipped:number; processed:number; total:number };
const MiB = 1024 ** 2;

function eligible(file:File) {
  return /\.docx$/i.test(file.name) &&
    !/^(?:~)|application[ _-]*form|appendi[xc]|test[ _-]*records?|matrix|申请表|测试记录|附录/i.test(file.name);
}

async function fingerprint(file:File) {
  const bytes = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
  return Array.from(new Uint8Array(bytes), b=>b.toString(16).padStart(2,'0')).join('');
}

async function inspectBatch(projectId:string, batch:Selected[], signal:AbortSignal):Promise<FileResult[]> {
  const pending:Selected[] = [];
  const results:FileResult[] = [];
  if (globalThis.crypto?.subtle) {
    const snapshots = [];
    const readable:Selected[] = [];
    for (const item of batch) {
      signal.throwIfAborted();
      try {
        snapshots.push({location:item.location, digest:await fingerprint(item.file)});
        readable.push(item);
      } catch {
        results.push({location:item.location, error:'Cannot read this file.'});
      }
    }
    if (snapshots.length) {
      const cached = await requestJson<(FileResult|null)[]>(path(projectId) + '/scan', {...post(snapshots), signal});
      cached.forEach((result,index)=>result ? results.push(result) : pending.push(readable[index]));
    }
  } else pending.push(...batch);
  if (pending.length) {
    const body = new FormData();
    for (const item of pending) {
      body.append('files',item.file);
      body.append('locations',item.location);
    }
    results.push(...await requestJson<FileResult[]>(path(projectId) + '/inspect', {method:'POST',body,signal}));
  }
  return results;
}

export async function scanReports(projectId:string, files:File[], signal:AbortSignal, report:(state:Progress)=>void) {
  const reports = new Map<string,ReportSource>();
  const failures:string[] = [];
  const queue:Selected[] = [];
  let processed = 0, skipped = 0;
  for (const file of files) {
    if (!eligible(file)) skipped++;
    else if (!file.size || file.size > 50 * MiB) failures.push(file.name + ' · Choose a non-empty Word report up to 50 MB.');
    else queue.push({file,location:file.webkitRelativePath || file.name});
  }
  const total = queue.length;
  const send = () => report({ reports:[...reports.values()], failures:[...failures], skipped, processed, total });
  send();
  while (queue.length && !signal.aborted) {
    const batch:Selected[] = [];
    let size = 0;
    while (queue.length && batch.length < 20 && size + queue[0].file.size <= 120 * MiB) {
      const next = queue.shift()!;
      size += next.file.size;
      batch.push(next);
    }
    try {
      for (const result of await inspectBatch(projectId,batch,signal)) {
        if ('error' in result) failures.push(result.location + ' · ' + result.error);
        else if ('skipped' in result || reports.has(result.digest)) skipped++;
        else reports.set(result.digest,result);
      }
    } catch (error) {
      if (signal.aborted) return;
      const reason = error instanceof Error ? error.message : 'Retry this batch.';
      failures.push(...batch.map(item=>item.location + ' · ' + reason));
    }
    processed += batch.length;
    if (!signal.aborted) send();
  }
}
