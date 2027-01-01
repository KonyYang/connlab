import {requestJson} from './client';
import {resultChanged} from './reportEvidenceChanges';
import {reportWrite} from './reportWriteQueue';
import type {WorksheetIdentity} from './resultsWorksheet';

export type StepFields={test:string;method:string;condition:string;requirement:string;description:string};
export type PlanStep=StepFields & {
  step_id:string;scope_id:string;row_id:string;token:string;display_number?:string;sequence:number;method_index?:number;sequence_row_index?:number;
  generated_note?:string;
};
export type PlanGroup={id:string;label:string;steps:PlanStep[]};
export type ReportEdition={report_revision:number;report_output_id:string};
export type ReportStepPlan=Partial<ReportEdition> & {
  matrix_id:string;revision:number;blocked?:string;groups:PlanGroup[];target?:WorksheetIdentity;warning?:string;
};
export type StepChange=Partial<StepFields> & {
  action:'insert'|'move'|'edit'|'remove';step_ids?:string[];group_id?:string;position?:number;
};
export type PlanCommand=StepChange & Partial<ReportEdition> & Pick<ReportStepPlan,'matrix_id'|'revision'> & {
  condition_action?:'correct'|'retest';condition_token?:string;
};

const url=(id:string)=>'/api/projects/'+encodeURIComponent(id)+'/matrix-editor/session/report-steps';
export const getReportStepPlan=(project:string,signal:AbortSignal)=>
  requestJson<ReportStepPlan>(url(project),{signal,cache:'no-store'});
export const changeReportStepPlan=(project:string,command:PlanCommand)=>
  reportWrite<ReportStepPlan>(project,url(project),{method:'POST',body:JSON.stringify(command)})
    .then(value=>{resultChanged(project);return value;});
