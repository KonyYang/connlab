import {reportWrite} from './reportWriteQueue';
import {resultChanged} from './reportEvidenceChanges';
import type {ReportAuthoringState} from './reportAuthoring';
import type {PreviewRequest, ReportPlan, Replan} from './reportPreview';

export type SaveRequest = PreviewRequest & {request_id:string;receipt_only?:boolean;replan?:Replan};
export type SaveReply = {state:ReportAuthoringState; plan:ReportPlan; request_id:string; replayed:boolean};

export function saveReport(project:string, request:SaveRequest) {
  return reportWrite<SaveReply>(project,'/api/projects/'+encodeURIComponent(project)+'/report-workspace/authoring/save',{
    method:'POST',body:JSON.stringify(request),
  }).then(reply=>{resultChanged(project);return reply;});
}
