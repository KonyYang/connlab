import {reportWrite} from './reportWriteQueue';
import {getRuntimeEnvironment} from '../runtimeEnvironment';
import {requestJson} from './client';
import type {WorksheetIdentity,WorksheetDraft,WorksheetWrite} from './resultsWorksheet';

export type TestedRow = WorksheetIdentity & {
  detail_summary?:WorksheetDraft['detail_summary'];
  state:'unknown'|'tested'|'not_tested';
  blocked?:string|null;
  restriction?:'not_applicable'|'incomplete'|'conflict'|null;
  effective_tested?:boolean;
  eligible?:boolean;
  skip_next?:boolean;
  confirmation_issue?:string;
};
export type ExecutionCounts = {
  total:number; applicable:number; tested:number; eligible:number; unknown:number;
  not_tested:number; not_applicable:number; incomplete:number; conflict:number;
};
export type TestedSnapshot = {
  matrix_revision?:number;
  current_execution?:boolean;
  management_revision?:number;
  project_id:string;
  matrix_id:string;
  revision:number;
  rows:TestedRow[];
  group_counts?:Record<string,ExecutionCounts>;
  scopes?:Record<string,string>;
  read_only?:string|null;
};
export type TestedCommand = {
  preserve_values?:true | {row_id:string;step_token:string}[];
  current_execution?:true;
  matrix_id:string;
  group_id:string;
  revision:number;
  request_id:string;
} & (
  | {action:'test'|'clear';row_id:string;step_token:string;scope?:never}
  | {action:'test'|'clear';scope:string;row_id?:never;step_token?:never}
  | {action:'undo';undo_request_id:string}
);
export type TestedReceipt = TestedSnapshot & {
  changed:number;snapshot_failed?:boolean;adopted?:WorksheetDraft[];retargeted_request_id?:string;
  retargeted_step?:WorksheetIdentity;
};
const url=(project:string,operation='tested')=>'/api/projects/'+encodeURIComponent(project)+'/report-workspace/authoring/worksheet/'+operation;
export const getTested=(project:string,matrix:string,signal?:AbortSignal)=>
  requestJson<TestedSnapshot>(url(project)+'?matrix_id='+encodeURIComponent(matrix),{signal});
export const recordTested=(project:string,command:TestedCommand)=>
  reportWrite<TestedReceipt>(project,url(project),{method:'POST',body:JSON.stringify(command)});

export type ReviewOutcome='pass'|'fail'|'not_applicable';
export type ProfessionalReview = {
  matrix_id:string; group_id:string; request_id:string; revision:number; management_revision:number;
  scope:string; review_token:string; confirmed_by:string; mode:'row';
  rows:[WorksheetWrite & {outcome:ReviewOutcome; reviewed:true; source_token?:string}];
};
type ProfessionalReceipt=TestedReceipt & {
  request_id:string; confirmed:WorksheetDraft[]; skipped:(WorksheetIdentity & {reason:string})[];
};
export const reviewProfessionalResult=(project:string,command:ProfessionalReview)=>
  reportWrite<ProfessionalReceipt>(project,url(project,'professional-review'),
    {method:'POST',body:JSON.stringify(command)});

function scope() {
  const runtime=getRuntimeEnvironment();
  return JSON.stringify(['connlab-tested',runtime?.environment,runtime?.instance_id]);
}
// BroadcastChannel also delivers to other channel instances in the sender tab.
// The synchronous window event has already delivered that receipt here.
let publisher:string|undefined;
function channel(topic:string) {
  try {
    return typeof BroadcastChannel==='function'?new BroadcastChannel(topic):undefined;
  } catch {
    // In restricted browser contexts the normal focus refresh remains available.
    return undefined;
  }
}
export function listenTested(receive:(data:TestedSnapshot)=>void) {
  const topic=scope();
  const bus=channel(topic);
  if(bus) bus.onmessage=({data})=>{
    if(data?.publisher && data.publisher!==publisher) receive(data.receipt);
  };
  const local=(e:Event)=>receive((e as CustomEvent<TestedSnapshot>).detail);
  window.addEventListener(topic,local);
  return ()=>{
    window.removeEventListener(topic,local);
    bus?.close();
  };
}
export function publishTested(data:TestedSnapshot) {
  const topic=scope();
  window.dispatchEvent(new CustomEvent(topic,{detail:data}));
  const bus=channel(topic);
  try { bus?.postMessage({publisher:publisher??=crypto.randomUUID(),receipt:data}); }
  catch { /* A delivery failure cannot undo an acknowledged change. */ }
  finally { bus?.close(); }
}
