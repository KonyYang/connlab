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
type Snapshot=PendingChapter & {token:string};
const key = (project:string) => 'report-pending:'+project;
function snapshots(project:string):Snapshot[] {
  const values=JSON.parse(storage.getItem(key(project)) || '[]');
  return values.filter((value:Snapshot) => value && typeof value.token==='string' &&
    typeof value.output==='string' && typeof value.chapter==='string' && value.edits &&
    Array.isArray(value.photos) && Array.isArray(value.missingPhotos));
}
export function readPending(project:string,output?:string) {
  try {
    const rows=snapshots(project);
    return [...rows].reverse().find(item=>item.output===output) ?? rows.at(-1);
  } catch { return undefined; }
}
export function keepPending(project:string,pending:PendingChapter,previous?:string) {
  const files=pending.photos.filter(item=>item.photo instanceof File);
  const token=crypto.randomUUID?.() ?? Date.now()+'-'+Math.random();
  const value={...pending,token,photos:pending.photos.filter(item=>!(item.photo instanceof File)),
    missingPhotos:[...pending.missingPhotos,...files.map(item=>(item.photo as File).name)]};
  // Replace only the exact snapshot this editor read. Another tab can have newer inputs for the same output.
  const rows=snapshots(project).filter(item=>item.token!==previous);
  storage.setItem(key(project),JSON.stringify([...rows,value]));
  if (!snapshots(project).some(item=>item.token===token)) throw new Error('Storage unavailable');
  return token;
}
export function clearPending(project:string,token?:string) {
  if (!token) return;
  const rows=snapshots(project).filter(item=>item.token!==token);
  if (rows.length) storage.setItem(key(project),JSON.stringify(rows));
  else storage.removeItem(key(project));
}
export function exportChanges(values:unknown) {
  const file = new Blob([JSON.stringify(values,(_key,value) => value instanceof File ? value.name : value,2)],{type:'text/plain;charset=utf-8'});
  const link = document.createElement('a');
  link.href = URL.createObjectURL(file);
  link.download = 'Unsaved chapter changes.txt';
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href),1000);
}
