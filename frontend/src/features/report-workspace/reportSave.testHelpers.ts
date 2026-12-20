import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {ReportPlan} from '../../api/reportPreview';
import type {SaveRequest,SaveReply} from '../../api/reportSave';

export const savedReport=(state:ReportAuthoringState,overrides:Partial<ReportPlan>={})=>
  async (_project:string,request:SaveRequest):Promise<SaveReply>=>({
    state,request_id:request.request_id,replayed:false,
    plan:{status:'ready',action:'update',plan_id:request.plan_id || 'direct',input_id:'identity',word_changed:true,
      applied:request.chapters.map((part,index)=>({kind:part.kind,index})),targets:[],excluded:[],retained:[],warnings:[],...overrides},
  });
