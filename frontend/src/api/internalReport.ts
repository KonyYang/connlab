import type {ReportAuthoringState} from './reportAuthoring';
import {requestJson} from './client';
import {reportWrite} from './reportWriteQueue';
import {resultChanged} from './reportEvidenceChanges';
import type {PreviewRequest} from './reportPreview';

const path=(project:string,action:string)=>
  '/api/projects/'+encodeURIComponent(project)+'/report-workspace/authoring/live/'+action;
const post=(data:object)=>({method:'POST',body:JSON.stringify(data)});

export type OutputInspection={
  working_copy?:boolean;
  file_name:string;exists:boolean;sha256:string;replace_allowed:boolean;reason:string;target_review:string;
};
export type ExistingReportAction='overwrite'|'archive';
export type CurrentContent={current_content:true;worksheet_versions?:PreviewRequest['worksheet_versions']};
export type GenerationRequest=Partial<CurrentContent>&{expected_revision:number;request_id:string;replace_sha256:string;target_review?:string;receipt_only?:boolean;existing_file_action?:ExistingReportAction};
export type ReportReview={review:string;details:string[];warnings:string[]};
export type ReportChoice={choice:'template'|'retained'};

export function inspectReportOutput(project:string,expected_revision:number,content:CurrentContent) {
  return requestJson<OutputInspection>(path(project,'inspect-output'),post({expected_revision,...content}));
}

export function generateReport(project:string,request:GenerationRequest) {
  return reportWrite<ReportAuthoringState>(project,path(project,'generate'),post(request));
}

async function changeReport(project:string,action:string,data:object) {
  const next=await reportWrite<ReportAuthoringState>(project,path(project,action),post(data));
  resultChanged(project);
  return next;
}

export function previewReportMigration(project:string,expected_revision:number,choice:ReportChoice) {
  return requestJson<ReportReview>(path(project,'migration-preview'),post({expected_revision,...choice}));
}

export function migrateReport(project:string,expected_revision:number,choice:ReportChoice,review:string) {
  return changeReport(project,'adopt-internal',{expected_revision,...choice,review});
}

export function resumeSavedReportDraft(project:string,expected_revision:number) {
  return changeReport(project,'resume-saved-draft',{expected_revision});
}
