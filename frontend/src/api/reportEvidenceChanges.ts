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
export function resultChanged(project:string) {
  const key=scope(project);
  pending.delete(key);
  const sender=channel(key);
  if (!sender) return;
  try { sender.postMessage({tab}); }
  catch { /* Isolated browser. A subsequent entry reads fresh evidence. */ }
  finally { sender.close(); }
}
export function watchResultChanges(project:string,refresh:()=>void) {
  const key=scope(project);
  const listener=channel(key);
  if (!listener) return;
  listener.onmessage=event=>{
    if (typeof event.data?.tab!=='string' || event.data.tab===tab || scope(project)!==key) return;
    pending.delete(key);
    refresh();
  };
  return ()=>listener.close();
}
