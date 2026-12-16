import {requestJson} from './client';
import type {ReportInventory} from './reportAuthoringBatch';
import type {WorksheetIdentity} from './resultsWorksheet';

export type MeasurementMetric='ir'|'dwv'|'llcr'|'cr';
type StatisticValues=Partial<Record<'min'|'max'|'average'|'stdev',string|null>>;
export type ResistanceStatistic={
  category:string; quantity:string; unit:string; count:number;
  min:string|null; max:string|null; average:string|null; stdev:string|null; source?:string;
  values?:StatisticValues; recorded?:StatisticValues;
};
export type MeasurementTarget=WorksheetIdentity & {
  id:string; group_label:string; test_item:string; condition:string; requirement:string;
  description:string; samples:string; metrics:string[]; method?:string; sample_note?:string; pairs?:string[];
  expected_points?:Record<string,string[]>;
  counts?:Partial<Record<MeasurementMetric,number>>;
};
export type MeasurementChoice={
  id:string; target_id:string; reason:string; verify_scope:boolean;
  allocation:number; specimens:string[];
  observation:''|'no_breakdown'|'breakdown'; excluded:boolean;
};
export type MeasurementBlock=MeasurementChoice & {
  baseline_id?:string; version?:number; source_fingerprint?:string;
  source_id:string; sheet_name:string; anchor:string; metric:MeasurementMetric; stage:string; group:string;
  count:number; choices:string[]; issues:string[]; notes:string[]; summary:string;
  preview?:string; statistics?:ResistanceStatistic[]; expected_points?:Record<string,string[]>;
  sample_ids:string[]; allocations:number[]; scope_key:string;
  facts:Record<string,string>; retest:boolean; limit_warning:string;
  suggested:'pass'|'fail'|'pending'; status:'ready'|'review'|'confirmed'|'fail'; needs_scope:boolean;
  needs_observation:boolean; confirmed_by:string; confirmed_at:string; can_exclude?:boolean;
  breakdown_sources?:Record<string,{raw:string;observation:string}>;
  sheet_group?:string; needs_mapping_reason?:boolean;
  can_declare:boolean; can_verify:boolean; actual_observation:MeasurementChoice['observation'];
  word_basis:string; draft_version:number; word_result?:string; word_comment?:string;
  draft_result?:string; draft_comment?:string;
};
export type MeasurementReview={
  project_id:string; matrix_id:string; token:string; leader:string;
  sources:{id:string;name:string;sha256:string;aliases:string[];warnings:string[];version:number;current:boolean}[];
  available:{source_id:string;file_name:string;role:string}[];
  targets:MeasurementTarget[]; rows:MeasurementBlock[]; warnings:string[]; skipped:string[]; saved:number;
  snapshot_failed?:string|boolean;
};
export type Reading={
  sample_id:string; pair:string; raw_value:string; value:string|null; comparator?:string;
  sheet_name?:string; category?:string; quantity?:string;
  bulk_value?:string|null; corrected_value?:string|null; baseline?:string|null;
  current_a?:string|null; specified_current_a?:string|null; current_source?:string;
  unit:string; source_unit:string; raw_condition?:string; source_cells:Record<string,string>;
};
export type ImportSelection={root_token?:string;items?:{relative_path:string;file_token:string}[];source_ids?:string[]};
export type ImportCommand={
  matrix_id:string;token:string;request_id:string;rows:MeasurementChoice[];selected:string[];leader:string;
};
const url=(project:string)=>'/api/projects/'+encodeURIComponent(project)+'/report-workspace/authoring/worksheet/import';
const scope=(matrix:string)=>'?matrix_id='+encodeURIComponent(matrix);
export const getMeasurementReview=(project:string,matrix:string,signal:AbortSignal)=>
  requestJson<MeasurementReview>(url(project)+scope(matrix),{signal});
export const getMeasurementInventory=(project:string,signal:AbortSignal)=>
  requestJson<ReportInventory>(url(project)+'/inventory',{signal});
export const getReadings=(project:string,matrix:string,id:string,signal:AbortSignal)=>
  requestJson<{records:Reading[]}>(url(project)+'/blocks/'+encodeURIComponent(id)+scope(matrix),{signal});
export function importSources(project:string,matrix:string,request:string,files:File[],selection:ImportSelection) {
  const body=new FormData();
  body.append('matrix_id',matrix);
  body.append('request_id',request);
  body.append('selection',JSON.stringify(selection));
  files.forEach(file=>body.append('files',file));
  return requestJson<MeasurementReview>(url(project)+'/sources',{method:'POST',body});
}
export const submitMeasurements=(project:string,action:'preview'|'review'|'confirm',command:ImportCommand,signal?:AbortSignal)=>
  requestJson<MeasurementReview>(url(project)+'/'+action,{method:'POST',body:JSON.stringify(command),signal});
