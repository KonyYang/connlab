import {runtimeLocalStorage as storage,storageNamespace} from '../../runtimeEnvironment';
import type {ChapterEdit,ConclusionDetails,ScopeStep} from '../../api/reportChapters';
import type {SamplePhotoDraft} from '../../api/reportAuthoring';
import {pendingPhotoPlan,type PhotoPlan} from '../../api/sampleGallery';
import type {MethodCell} from './MethodTable';

export type PendingChapter = {
  revision:number; output:string; chapter:string; title:string; targetId:string;
  edits:Record<string,ChapterEdit>; methodCells:MethodCell[];
  photos:SamplePhotoDraft[]; missingPhotos:string[];
  photoPlan?:PhotoPlan;
  review:boolean; scope:ScopeStep[]; sourceIds:string[]; note:string; details?:ConclusionDetails;
};
type Snapshot=PendingChapter & {token:string};
const prefix = (project:string) => 'report-pending:'+encodeURIComponent(project)+':';
export function readPending(project:string,output:string|undefined,revision:number) {
  try {
    const namespace=storageNamespace(prefix(project));
    const rows:Snapshot[]=[];
    for (const name of Object.keys(window.localStorage).filter(name=>name.startsWith(namespace)).sort()) {
      const token=name.slice(namespace.length);
      const value=JSON.parse(storage.getItem(prefix(project)+token) || 'null');
      if (value && value.token===token && typeof value.output==='string' && typeof value.chapter==='string' &&
          value.edits && Array.isArray(value.photos) && Array.isArray(value.missingPhotos)) rows.push(value);
    }
    return rows.reverse().find(item=>item.output===output && item.revision===revision) ?? rows[0];
  } catch { return undefined; }
}
export function keepPending(project:string,pending:PendingChapter,previous?:string) {
  const files=pending.photos.filter(item=>item.photo instanceof File);
  const token=Date.now()+'-'+(crypto.randomUUID?.() ?? Math.random());
  const value={...pending,token,photoPlan:pending.photoPlan && pendingPhotoPlan(pending.photoPlan),
    photos:pending.photos.filter(item=>!(item.photo instanceof File)),
    missingPhotos:[...pending.missingPhotos,...files.map(item=>(item.photo as File).name)]};
  // A distinct key per snapshot avoids overwriting another tab between a read and a write.
  const key=prefix(project)+token;
  storage.setItem(key,JSON.stringify(value));
  if (!storage.getItem(key)) throw new Error('Storage unavailable');
  clearPending(project,previous);
  return token;
}
export function clearPending(project:string,token?:string) {
  if (token) storage.removeItem(prefix(project)+token);
}
export function exportChanges(values:unknown) {
  const file = new Blob([JSON.stringify(values,(_key,value) => value instanceof File ? value.name : value,2)],{type:'text/plain;charset=utf-8'});
  const link = document.createElement('a');
  link.href = URL.createObjectURL(file);
  link.download = 'Unsaved chapter changes.txt';
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href),1000);
}
