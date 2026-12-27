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
export function resultChanged(project:string,kind:"evidence"|"management"="evidence") {
  if (kind==="evidence") pending.delete(scope(project));
  notify(project,false,kind==="management");
}

export function noteChanged(project:string) {
  notify(project,true);
}

// One runtime channel also serves a project list without one listener per project.
function notify(project:string,note:boolean,management=false) {
  const sender=channel(scope(''));
  if (!sender) return;
  try { sender.postMessage({tab,project,note,management}); }
  catch { /* Isolated browser. A subsequent entry reads fresh evidence. */ }
  finally { sender.close(); }
}
export function watchResultChanges(project:string|null,refresh:()=>void,include:boolean|"progress"=false) {
  const key=scope('');
  const listener=channel(key);
  if (!listener) return;
  listener.onmessage=event=>{
    if (typeof event.data?.tab!=='string' || event.data.tab===tab || scope('')!==key) return;
    if (event.data.project && project && event.data.project!==project) return;
    if (event.data.note && include!==true) return;
    // A scheduling change affects progress but leaves Word and its preview current.
    if (event.data.management && project && !include) return;
    if (!event.data.note && !event.data.management && project) pending.delete(scope(project));
    refresh();
  };
  return ()=>listener.close();
}
