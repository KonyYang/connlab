import { requestJson } from './client';
import { getReportChapters, type ScopeStep, type ConclusionDetails } from './reportChapters';
import type { ReportCoverage } from './reportAuthoringBatch';

export const scenarioLabels: Record<string, string> = {
  "qualification": "Qualification",
  "test": "Test to specification",
  "section": "Specified section",
  "section_standard": "Section and test standard",
  "spec_customer": "Specification + customer requirements",
  "customer": "Customer requirements only",
  "temperature": "Temperature rise",
  "preconditioned": "After preconditioning",
  "interim": "Interim",
  "retest": "Retest",
  "all_pass": "All applicable items passed",
  "tested_pass": "Tested items passed",
  "section_pass": "Section passed",
  "single_pass": "Single test passed",
  "measured": "Measured temperature rise",
  "measured_airflow": "Temperature rise with airflow",
  "post_treatment": "Result after preconditioning",
  "exception": "Exception",
  "custom": "Other wording"
};
export const variableLabels: Record<string, string> = {
  "product": "Product",
  "test_item": "Test item",
  "group_scope": "Matrix groups",
  "specification": "Specification",
  "section": "Section",
  "test_standard": "Test standard",
  "preconditioning": "Preconditioning",
  "ambient": "Ambient temperature",
  "airflow_limit": "Airflow limit",
  "current": "Current",
  "max_rise": "Maximum rise",
  "cutoff_date": "Cut-off date",
  "statement": "Evidence statement",
  "test_name": "Test name",
  "requirement": "Requirement",
  "affected_test": "Affected test",
  "confirmed_scope": "Confirmed scope",
  "retest_scope": "Retest scope",
  "change": "Change"
};
export function scenariosFor(chapter: number): string[] {
  const common = ['interim', 'retest', 'custom'];
  return [...(chapter === 1
    ? ['qualification', 'test', 'section', 'section_standard', 'spec_customer', 'customer', 'temperature', 'preconditioned']
    : ['all_pass', 'tested_pass', 'section_pass', 'single_pass', 'measured', 'measured_airflow', 'post_treatment', 'exception']), ...common];
}
export type WordingInput = {
  chapter:number; name:string; text:string; scenario:string; version_of?:string; preferred?:boolean; auto_name?:boolean;
};
export type WordingTemplate = WordingInput & {
  name_aliases?:string[];
  id:string; series?:string; version?:number; reused?:boolean; saved_variant?:boolean; source_labels?:string[]; uses?:number; last_used?:string; rendered?:string; draft?:string; draft_text?:string; reason?:string;
};
export type WordingContext = {
  draft_values?:Record<string,string>; draft_stale?:boolean; details?:ConclusionDetails; basis_review?:boolean;
  origin:'blank'|'placeholder'|'system'|'manual'|'cleared'|'confirmed'|'delivered';
  values:Record<string,string>; scenario:string; templates:WordingTemplate[];
  suggestion?:string; reason?:string; previous?:string; scope?:ScopeStep[]; selected_id?:string; coverage?:ReportCoverage;
};
export type WordingPreview = Pick<WordingInput,'name'|'text'|'scenario'> & { warnings:string[]; similar?:WordingTemplate };
const endpoint = (projectId:string) => '/api/projects/' + encodeURIComponent(projectId) + '/report-workspace/authoring/wording';

export async function listWording(projectId:string, chapter:number, outputId:string, revision:number):Promise<WordingContext> {
  const data = await getReportChapters(projectId, outputId, revision);
  const context = data.chapters.find(c => c.number === chapter)?.wording;
  if (!context) throw new Error('Refresh the report to load the current wording.');
  return context;
}
export function previewWording(projectId:string, input:{ chapter:number; text:string; scenario:string; values:Record<string,string>; version_of?:string }) {
  return requestJson<WordingPreview>(endpoint(projectId) + '/preview', {method:'POST', body:JSON.stringify(input)});
}
export function saveWording(projectId:string, input:WordingInput) {
  return requestJson<WordingTemplate>(endpoint(projectId), {method:'POST', body:JSON.stringify(input)});
}

export type PurposeHistory = {
  id:string; project:string; title?:string; edition:string; revision:string; location:string;
  original:string; text:string; scenario:string; warnings:string[];
};
export function findPurposeHistory(projectId:string, signal:AbortSignal) {
  return requestJson<PurposeHistory[]>(endpoint(projectId)+'/history',{signal});
}
export function indexPurposeHistory(projectId:string, query:string, offset:number, signal:AbortSignal) {
  const parameters = new URLSearchParams({query,offset:String(offset)});
  return requestJson<{items:PurposeHistory[]; next_offset:number|null; total:number; skipped:number}>(
    endpoint(projectId)+'/history/index?'+parameters,{signal});
}
export function inspectPurposeHistory(projectId:string, file:File, signal:AbortSignal) {
  const body = new FormData();
  body.append('file',file);
  return requestJson<PurposeHistory>(endpoint(projectId)+'/history/inspect',{method:'POST',body,signal});
}
