import {runtimeLocalStorage as storage} from '../../runtimeEnvironment';
import type {ChapterEdit,ScopeStep} from '../../api/reportChapters';
import type {SamplePhotoDraft} from '../../api/reportAuthoring';
import type {MethodCell} from './MethodTable';

export type PendingChapter = {
  output:string; chapter:string; title:string; targetId:string;
  edits:Record<string,ChapterEdit>; methodCells:MethodCell[];
  photos:SamplePhotoDraft[]; missingPhotos:string[];
  review:boolean; scope:ScopeStep[]; sourceIds:string[]; note:string;
};
const key = (project:string) => 'report-pending:'+project;
export function readPending(project:string):PendingChapter|undefined {
  try {
    const value=JSON.parse(storage.getItem(key(project)) || 'null');
    if (value && typeof value.output==='string' && typeof value.chapter==='string' &&
        value.edits && Array.isArray(value.photos) && Array.isArray(value.missingPhotos)) return value;
  } catch { /* Storage may be unavailable. Keep the live editor usable. */ }
}
export function keepPending(project:string, pending:PendingChapter) {
  const files=pending.photos.filter(item=>item.photo instanceof File);
  const value=JSON.stringify({...pending,photos:pending.photos.filter(item=>!(item.photo instanceof File)),
    missingPhotos:[...pending.missingPhotos,...files.map(item=>(item.photo as File).name)]});
  storage.setItem(key(project),value);
  if (storage.getItem(key(project))!==value) throw new Error('Storage unavailable');
}
export function clearPending(project:string, output:string) {
  if (readPending(project)?.output===output) storage.removeItem(key(project));
}
export function exportChanges(values:unknown) {
  const file = new Blob([JSON.stringify(values,(_key,value) => value instanceof File ? value.name : value,2)],{type:'text/plain;charset=utf-8'});
  const link = document.createElement('a');
  link.href = URL.createObjectURL(file);
  link.download = 'Unsaved chapter changes.txt';
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href),1000);
}
