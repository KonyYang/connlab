import {reportWrite} from './reportWriteQueue';
import {resultChanged} from './reportEvidenceChanges';
import {requestJson} from './client';

export type WorksheetRow = {
  current_applicability?:boolean;
  row_id: string; token: string; test: string; requirement: string; description: string; qualitative: boolean;
  metrics?: string[]; condition?: string; wordings?: string[]; normal_result?: string;
  result_templates?: string[];
  current_normal_result?: string;
  phase?: string; samples?: string; sample_note?: string; category?: string;
  execution_issue?: string; method?: string; condition_review?: string; normal_alternatives?: string[];
};
export type WorksheetGroup = {id: string; label: string; rows: WorksheetRow[]};
export type WorksheetPlan = {
  project_id: string; matrix_id: string; revision: number; groups: WorksheetGroup[];
};
export type WordGroup = {label: string; headers: string[]; rows: string[][]};
export type WorksheetBodyReceipt = WorksheetIdentity & {
  draft_version:number|null; written:boolean; reported_fail:boolean; body_basis_review:boolean;
};
export type WorksheetWord = {
  generated_layout?:boolean;
  body_receipts?:WorksheetBodyReceipt[];
  project_id: string; matrix_id: string;
  status: 'none' | 'current' | 'changed' | 'preparing' | 'unavailable' | 'unbound' | 'saved_content';
  basis: string; file_name: string; notice: string; groups: WordGroup[];
};

const url = (id: string) => '/api/projects/' + encodeURIComponent(id) + '/report-workspace/authoring/worksheet';
export const getWorksheet = (id: string, signal: AbortSignal) =>
  requestJson<WorksheetPlan>(url(id), {signal});
export const getWorksheetWord = (id: string, matrix: string, signal: AbortSignal) =>
  requestJson<WorksheetWord>(url(id) + '/word?matrix_id=' + encodeURIComponent(matrix), {signal});

export type Outcome = 'pass' | 'fail' | 'not_applicable' | 'pending';
export type WorksheetText = {
  result: string; comment: string; observation: string; observation_mode?: 'result' | 'separate';
};
export type WorksheetIdentity = {group_id: string; row_id: string; step_token: string};
export type DetailReference={kind:'table'|'figure'|'source';id:string;label:string;section?:string};
export type ExecutionDetail={
  detail_id:string;test:string;method:string;condition:string;requirement:string;description:string;samples?:string;
  result:string;comment:string;done:boolean;exclusion_reason?:string;customer_exemption?:string;
  auto_comment?:boolean;references?:DetailReference[];
  outcome?:'pass'|'acceptable'|'fail'|'refer'|'ongoing'|'pending'|'incomplete'|'not_started'|'review'|'not_applicable';
  issue?:string;normal_result?:string;result_templates?:string[];
};
export type DetailWrite=WorksheetIdentity & {
  matrix_id:string;matrix_revision:number;expected_version:number;request_id:string;
  execution_details:ExecutionDetail[];adopt_into?:string;expected_done?:boolean;expand_record?:boolean;
  original_into?:string;original_result?:string;original_comment?:string;original_condition?:string;
};
export type DetailOriginal=WorksheetIdentity & {
  result:string;comment:string;has_draft:boolean;same_draft:boolean;condition:string;plan_condition:string;
};
export type WorksheetBase = {basis: string; base_result: string; base_comment: string};
export type QuickFillSource = {
  revision:number; management_revision:number; scope:string; review_token:string; field:'result'|'comment'|'retained';
};
type QuickCheck = WorksheetIdentity & Omit<QuickFillSource,'field'> & {project_id:string;matrix_id:string};
export function checkQuickStep(project:string,matrix_id:string,step:WorksheetIdentity,signal:AbortSignal,restoreVersion?:number) {
  const {group_id,row_id,step_token}=step;
  const query=new URLSearchParams({matrix_id,group_id,row_id,step_token});
  if (restoreVersion!==undefined) query.set('restore_version',String(restoreVersion));
  return requestJson<QuickCheck>(url(project)+'/quick-check?'+query,{signal,cache:'no-store'});
}
export type WorksheetDraft = WorksheetIdentity & WorksheetText & WorksheetBase & {
  step_id?:string;execution_scope_id?:string;
  execution_details?:ExecutionDetail[];expand_record?:boolean;detail_origin?:string;
  detail_summary?:{finished:number;applicable:number;total:number;failed:number;references:number;passed:number;review:number};
  current_execution?:boolean;
  matrix_id?:string; retargeted_request_id?:string;
  quick_fill?:QuickFillSource; quick_issue?:string;
  tested_confirmation?:boolean;
  auto_comment?:boolean;
  customer_exemption?:string;
  temperature_conflict?:boolean;
  excluded_from_execution?:boolean;
  exclusion_reason?:string;
  na_previous_comment?:string|null;
  temperature_basis?:{result_id:string; source_sha256:string; matrix_id:string};
  retest_review?:boolean;
  version: number; manual_candidate?:boolean; suggestion_id?: string; batch_id?: string; snapshot_failed?: boolean | null;
  revocation?: {confirmed_by: string; confirmed_at: string; version: number};
  undo_of?: string; undone_by?: string; undone_at?: string;
  word_state?: 'ready' | 'written' | 'outdated' | 'conflict'; word_reason?: string;
  decision: {outcome: Outcome; confirmed_by: string; confirmed_at: string} | null;
  historical_decision?:{outcome:Outcome;confirmed_by:string;confirmed_at:string;result:string;comment:string;version:number};
};
export type WorksheetMeasurement=WorksheetIdentity & {
  baseline?: WorksheetIdentity & {draft_version:number};
  adopted?:boolean;
  status:'confirmed'|'review'; outcome:'pass'|'fail'|'pending'; summary:string; source_name:string;
  confirmed_by:string; confirmed_at:string; basis:string;
};
export type WorksheetAdoption = {
  token: string; basis: string; worksheet_review?: string; ready: number; written: number; outdated: number; conflicts: number;
  evidence_token?: string; write_blocker?: string;
  can_save: boolean; message: string;
};
export type TemperatureCheck = WorksheetIdentity & {
  source?:string; locator?:string; after_retest?:boolean;
  unit?:'°C'; max_rise?:string; limit?:string; source_token?:string; issue?:string;
  options?:{source:string; locator?:string; max_rise:string; source_token:string}[];
};
export type WorksheetDrafts = {
  plan_editable?:boolean;plan_blocked?:string;
  details_editable?:boolean;details_blocked?:string;
  detail_originals?:DetailOriginal[];
  detail_blocks?:(WorksheetIdentity & {reason:string})[];
  current_execution?:boolean;
  merge_token?:string;
  temperature_checks?:TemperatureCheck[];
  result_confirmation?:boolean;
  retest_reviews?:WorksheetIdentity[];
  adoption?: WorksheetAdoption;
  measurements?:WorksheetMeasurement[];
  review_token?: string;
  project_id: string; matrix_id: string; editable: boolean; reason: string; blocked?: WorksheetIdentity[]; rows: WorksheetDraft[];
};
export type WorksheetWrite = WorksheetIdentity & WorksheetText & WorksheetBase & {
  current_execution?:true;
  applicability?:'exclude'|'restore';
  exclusion_reason?:string;
  customer_exemption?:string;
  merge_token?:string;
  quick_fill?:QuickFillSource;
  comment_edited?:true;
  result_selected?:true;
  comment_continues?:boolean;
  matrix_id: string; expected_version: number; request_id: string;
};
export type WorksheetConfirmation = WorksheetWrite & {outcome: Outcome; confirmed_by: string; review_token?:string};

export const checkWorksheet = (id:string, matrix:string, signal:AbortSignal) =>
  requestJson<{word:WorksheetWord; drafts:WorksheetDrafts}>(url(id) + '/check?matrix_id=' + encodeURIComponent(matrix), {signal});
export const getWorksheetDrafts = (id: string, matrix: string, signal?: AbortSignal, overview=false) =>
  requestJson<WorksheetDrafts>(url(id) + '/drafts?matrix_id=' + encodeURIComponent(matrix) + (overview?'&overview=true':''), {signal});
export const saveWorksheetDraft = (id: string, data: WorksheetWrite) =>
  reportWrite<WorksheetDraft>(id,url(id) + '/drafts', {method:'POST', body:JSON.stringify(data)})
    .then(value => { resultChanged(id,'draft'); return value; });
export const saveWorksheetDetails=(id:string,data:DetailWrite)=>
  reportWrite<WorksheetDraft>(id,url(id)+'/details',{method:'POST',body:JSON.stringify(data)})
    .then(value=>{resultChanged(id,'draft');return value;});
export function getDetailReferences(id:string,matrix_id:string,step:WorksheetIdentity,signal:AbortSignal) {
  const {group_id,row_id,step_token}=step;
  const query=new URLSearchParams({matrix_id,group_id,row_id,step_token});
  return requestJson<{references:DetailReference[]}>(url(id)+'/detail-references?'+query,{signal,cache:'no-store'});
}
export const confirmWorksheetResult = (id: string, data: WorksheetConfirmation) =>
  reportWrite<WorksheetDraft>(id,url(id) + '/confirm', {method:'POST', body:JSON.stringify(data)})
    .then(value => { resultChanged(id); return value; });

export type WorksheetReviewAction = 'suggest' | 'confirm' | 'remove' | 'accept' | 'revoke';
export type WorksheetBatchAction = WorksheetReviewAction | 'save' | 'undo';
export type WorksheetBatch = {
  testing?: {revision:number; management_revision:number; scopes:Record<string,string>};
  batch_id: string; review_token?: string; action: WorksheetBatchAction; rows: WorksheetWrite[]; confirmed_by?: string;
  group_accept?: boolean; undo_batch_id?: string;
};
export type WorksheetSkip = WorksheetIdentity & {reason: string};
export type WorksheetBatchResult = {
  batch_id: string; rows: WorksheetDraft[]; skipped: WorksheetSkip[]; snapshot_failed?: boolean | null;
};
export const submitWorksheetBatch = (id: string, data: WorksheetBatch) =>
  reportWrite<WorksheetBatchResult>(id,url(id) + '/batch', {method:'POST', body:JSON.stringify(data)})
    .then(value => { if (value.rows.length) resultChanged(id,data.action==='save'?'draft':'evidence'); return value; });
export const retryWorksheetSnapshot = (id: string) =>
  reportWrite<{snapshot_failed: boolean}>(id,url(id) + '/snapshot-retry', {method:'POST'});

export type WorksheetApply = {matrix_id: string; token: string; request_id: string; plan_id?:string; manual_review?: string};
export type WorksheetWritePlan = {
  token:string; plan_id:string; revision:number; output_id:string;
  targets:(WorksheetIdentity & Pick<WorksheetDraft,'version'|'result'|'comment'|'base_result'|'base_comment'>
    & {mode:'verify'|'write'|'replace_manual'})[];
  excluded:(WorksheetIdentity & {status:NonNullable<WorksheetDraft['word_state']>|'unconfirmed'|'manual'; manual_review?:string})[];
};
export function previewWorksheetWrite(id:string, input:Omit<WorksheetApply,'request_id'|'plan_id'>, signal:AbortSignal) {
  const params = new URLSearchParams({matrix_id:input.matrix_id,token:input.token});
  if (input.manual_review) params.set('manual_review',input.manual_review);
  return requestJson<WorksheetWritePlan>(url(id) + '/write-preview?' + params, {signal});
}
export type WorksheetReceipt = {token:string|null; output_id:string; plan_id:string|null; saved: number; written: number; revision: number; snapshot_failed?: boolean};
export const applyWorksheetResults = (id: string, data: WorksheetApply) =>
  reportWrite<WorksheetReceipt>(id,url(id) + '/apply', {method:'POST', body:JSON.stringify(data)})
    .then(value => { resultChanged(id); return value; });
