import type {ReportAuthoringState} from './reportAuthoring';
import {requestJson} from './client';
import {reportWrite} from './reportWriteQueue';
import {resultChanged} from './reportEvidenceChanges';
import type {PreviewRequest} from './reportPreview';

const path=(project:string,action:string)=>
  '/api/projects/'+encodeURIComponent(project)+'/report-workspace/authoring/live/'+action;
const post=(data:object)=>({method:'POST',body:data instanceof FormData ? data : JSON.stringify(data)});

export type ReportCandidateFile={file_name:string;sha256:string};
export type OutputInspection={
  working_copy?:boolean;
  file_name:string;exists:boolean;sha256:string;replace_allowed:boolean;reason:string;target_review:string;
  candidates:ReportCandidateFile[];
};
export type ExistingReportAction='overwrite'|'archive';
export type CurrentContent={current_content:true;worksheet_versions?:PreviewRequest['worksheet_versions']};
export type GenerationRequest=Partial<CurrentContent>&{expected_revision:number;request_id:string;replace_sha256:string;target_review?:string;receipt_only?:boolean;existing_file_action?:ExistingReportAction};
export type ReportReview={review:string;details:string[];warnings:string[]};
export type ReportChoice={choice:'project'} & ReportCandidateFile | {choice:'template'|'retained'};
export type WorkingVersionComparison={
  current_revision:number; revision:number; other_changes:boolean;
  sections:{id:string;title:string;change:'added'|'removed'|'changed';before:string;after:string}[];
};

export function inspectReportOutput(project:string,expected_revision:number,content?:CurrentContent) {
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

function importedFile(revision:number,file:File,replace:boolean,review?:string) {
  const data=new FormData();
  data.append('expected_revision',String(revision));
  data.append('file',file);
  data.append('replace',String(replace));
  if(review)data.append('review',review);
  return data;
}

export function previewPublishedReport(project:string,revision:number,file:File,replace:boolean) {
  return requestJson<ReportReview>(path(project,'import-preview'),post(importedFile(revision,file,replace)));
}

export function importPublishedReport(project:string,revision:number,file:File,replace:boolean,review:string) {
  return changeReport(project,'import-report',importedFile(revision,file,replace,review));
}

export function restoreInternalVersion(project:string,expected_revision:number,revision:number) {
  return changeReport(project,'restore-draft',{expected_revision,revision});
}

export function compareWorkingVersion(project:string,expected_revision:number,revision:number) {
  const query=new URLSearchParams({expected_revision:String(expected_revision),revision:String(revision)});
  return requestJson<WorkingVersionComparison>(path(project,'compare-version')+'?'+query);
}
