import {reportWrite} from './reportWriteQueue';
import {resultChanged} from './reportEvidenceChanges';
import type {ReportAuthoringState} from './reportAuthoring';
import type {PreviewRequest, ReportPlan, Replan} from './reportPreview';

export type SaveRequest = PreviewRequest & {request_id:string;receipt_only?:boolean;replan?:Replan};
export type SaveReply = {state:ReportAuthoringState; plan:ReportPlan; request_id:string; replayed:boolean};

export function saveReport(project:string, request:SaveRequest) {
  return reportWrite<SaveReply>(project,'/api/projects/'+encodeURIComponent(project)+'/report-workspace/authoring/save',{
    method:'POST',body:JSON.stringify(request),
  }).then(reply=>{
    // A chapter save changes the internal body, not the editor in the next window.
    // Only announce a version. The receiver re-reads its own authorized snapshot.
    const {state,plan}=reply;
    const chapter=state?.live?.structured_content && state.project_id===project &&
      reply.request_id===request.request_id && !request.worksheet.length && !request.receipt_only &&
      plan?.applied?.length && plan.applied.every(item=>item.kind==='chapter' && item.chapter!==6);
    resultChanged(project,'evidence',chapter?state.revision:undefined);
    return reply;
  });
}
