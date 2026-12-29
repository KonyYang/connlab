import {getRuntimeEnvironment} from '../runtimeEnvironment';
import type {ReportCoverage} from './reportAuthoringBatch';

// The same Word revision can have different decisions. Only share in-flight
// reads until a local or remote write invalidates this project's request.
const pending = new Map<string,{revision:number,read:Promise<ReportCoverage>}>();
function scope(project:string) {
  const runtime=getRuntimeEnvironment();
  return JSON.stringify(['connlab-results',runtime?.environment,runtime?.instance_id,project]);
}
export function shareCoverage(project:string,revision:number,read:()=>Promise<ReportCoverage>) {
  const key=scope(project);
  const existing=pending.get(key);
  if (existing?.revision===revision) return existing.read;
  const request=read().finally(()=>{
    if (pending.get(key)?.read===request) pending.delete(key);
  });
  pending.set(key,{revision,read:request});
  return request;
}

const tab=crypto.getRandomValues(new Uint32Array(4)).join('-');
function channel(key:string) {
  // Notification is only a hint. Never fail an acknowledged save when a
  // browser blocks cross-tab communication. Server guards remain authoritative.
  try { return new window.BroadcastChannel(key); }
  catch { return undefined; }
}
export function resultChanged(project:string,kind:"evidence"|"management"|"draft"="evidence",chapterRevision?:number) {
  if (kind!=="management") pending.delete(scope(project));
  notify(project,false,kind==="management",undefined,kind==="draft",chapterRevision);
}

export function noteChanged(project:string) {
  notify(project,true);
}

// One runtime channel also serves a project list without one listener per project.
function notify(project:string,note:boolean,management=false,progress?:{request:string;writing:boolean},draft=false,chapterRevision?:number) {
  const sender=channel(scope(''));
  if (!sender) return;
  try { sender.postMessage({tab,project,note,management,progress,draft,chapterRevision}); }
  catch { /* Isolated browser. A subsequent entry reads fresh evidence. */ }
  finally { sender.close(); }
}
// Notify before the request leaves the editor. Only shortcut consumers
// need this hint. It conveys neither an execution fact nor a successful save.
export function beginProgressChange(project:string,request:string) {
  const key=scope('');
  notify(project,false,true,{request,writing:true});
  return ()=>{if(scope('')===key) notify(project,false,true,{request,writing:false});};
}
export function watchResultChanges(project:string|null,refresh:()=>void,include:boolean|"progress"=false,
    onWriting?:(busy:boolean)=>void,onDraft?:()=>boolean,onChapter?:(revision:number)=>boolean) {
  const key=scope('');
  const listener=channel(key);
  if (!listener) return;
  const writes=new Map<string,number>();
  function settle(id:string) {
    clearTimeout(writes.get(id));
    if(writes.delete(id) && !writes.size) {
      onWriting?.(false);
      refresh();
    }
  }
  listener.onmessage=event=>{
    if (typeof event.data?.tab!=='string' || event.data.tab===tab || scope('')!==key) return;
    if (event.data.project && project && event.data.project!==project) return;
    if (event.data.progress) {
      const {request,writing}=event.data.progress;
      if(!onWriting || !project || event.data.project!==project || typeof request!=='string') return;
      const id=JSON.stringify([event.data.tab,request]);
      if(writing) {
        onWriting(true);
        clearTimeout(writes.get(id));
        // A closed writer cannot send its final hint. Recheck the server
        // instead of keeping an orphaned tab's suggestions disabled.
        writes.set(id,window.setTimeout(()=>settle(id),30000));
      } else settle(id);
      return;
    }
    if (event.data.note && include!==true) return;
    // A scheduling change affects progress but leaves Word and its preview current.
    if (event.data.management && project && !include) return;
    if (!event.data.note && !event.data.management && project) pending.delete(scope(project));
    if (project && event.data.project===project && Number.isSafeInteger(event.data.chapterRevision) &&
        event.data.chapterRevision>0 && onChapter?.(event.data.chapterRevision)) return;
    if (event.data.draft && project && event.data.project===project && onDraft?.()) return;
    refresh();
  };
  return ()=>{listener.close();writes.forEach(timer=>clearTimeout(timer));onWriting?.(false);};
}
