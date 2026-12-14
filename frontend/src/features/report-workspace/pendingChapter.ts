import {runtimeLocalStorage as storage,runtimeSessionStorage as tab,storageNamespace} from '../../runtimeEnvironment';
import type {ChapterEdit,ConclusionDetails,ScopeStep} from '../../api/reportChapters';
import type {SamplePhotoDraft} from '../../api/reportAuthoring';
import {pendingPhotoPlan,type PhotoPlan} from '../../api/sampleGallery';
import type {MethodCell} from './MethodTable';

export type PendingChapter = {
  purposeKey?:string; liveWord?:boolean; automaticPurpose?:boolean;
  revision:number; output:string; chapter:string; title:string; targetId:string;
  edits:Record<string,ChapterEdit>; methodCells:MethodCell[];
  photos:SamplePhotoDraft[]; missingPhotos:string[];
  photoPlan?:PhotoPlan;
  review:boolean; scope:ScopeStep[]; sourceIds:string[]; note:string; details?:ConclusionDetails;
};
type Snapshot=PendingChapter & {token:string};
const prefix = (project:string) => 'report-pending:'+encodeURIComponent(project)+':';
const purposeDraft = (project:string) => prefix(project)+'purpose';
export function readPending(project:string,output:string|undefined,revision:number) {
  let dismissed=false;
  try {
    const raw=tab.getItem(purposeDraft(project));
    dismissed = raw==='null';
    const item=JSON.parse(raw || 'null');
    if (item?.purposeKey && item.edits && item.token) return item as Snapshot;
  } catch { /* A blocked tab store must not hide existing preparation drafts. */ }
  try {
    const namespace=storageNamespace(prefix(project));
    const rows:Snapshot[]=[];
    for (const name of Object.keys(window.localStorage).filter(name=>name.startsWith(namespace)).sort()) {
      const token=name.slice(namespace.length);
      const value=JSON.parse(storage.getItem(prefix(project)+token) || 'null');
      if (dismissed && value?.purposeKey) continue;
      if (value && value.token===token && typeof value.output==='string' && typeof value.chapter==='string' &&
          value.edits && Array.isArray(value.photos) && Array.isArray(value.missingPhotos)) rows.push(value);
    }
    return rows.reverse().find(item=>item.output===output && item.revision===revision) ?? rows[0];
  } catch { return undefined; }
}
export function keepPending(project:string,pending:PendingChapter,previous?:string) {
  const token=Date.now()+'-'+(crypto.randomUUID?.() ?? Math.random())+(pending.purposeKey ? '-purpose' : '');
  if (pending.purposeKey) {
    // The preparation backup is shared. Pin the actual edits in this tab, so
    // another window's later backup cannot replace them on a section switch.
    const key=purposeDraft(project);
    const owned=JSON.parse(tab.getItem(key) || 'null')?.token;
    const raw=JSON.stringify({...pending,token});
    if (!pending.liveWord) storage.setItem(prefix(project)+token,raw);
    try {
      tab.setItem(key,raw);
      if (tab.getItem(key)!==raw) throw new Error('Unable to retain Purpose');
    } catch (error) {
      if (!pending.liveWord) storage.removeItem(prefix(project)+token);
      throw error;
    }
    if (!pending.liveWord && previous && owned===previous) storage.removeItem(prefix(project)+previous);
    return token;
  }
  const files=pending.photos.filter(item=>item.photo instanceof File);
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
  if (!token) return;
  if (token.endsWith('-purpose')) {
    const key=purposeDraft(project);
    const active=JSON.parse(tab.getItem(key) || 'null');
    if (active?.token===token) {
      // Saving or discarding here must not immediately load another tab's draft.
      tab.setItem(key,'null');
      if (active.liveWord) return;
    }
  }
  storage.removeItem(prefix(project)+token);
}
export function exportChanges(values:unknown) {
  const file = new Blob([JSON.stringify(values,(_key,value) => value instanceof File ? value.name : value,2)],{type:'text/plain;charset=utf-8'});
  const link = document.createElement('a');
  link.href = URL.createObjectURL(file);
  link.download = 'Unsaved chapter changes.txt';
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href),1000);
}
