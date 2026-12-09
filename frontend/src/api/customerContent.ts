import {requestJson, requestNoContent, type StandaloneCustomerReportJob} from './client';

type DecisionOption = {value: string; label: string};
export type CustomerDecisionField = {
  id: string; kind: 'sample' | 'material' | 'temperature'; label: string; part_number?: string;
  value?: string; options?: DecisionOption[]; depends_on?: string;
};
export type CustomerDecisions = Record<string, string>;
export type CustomerInspection = {
  source_sha256: string; input_id?: string; fields: CustomerDecisionField[]; decisions: CustomerDecisions;
  local_save?: boolean;
  samples: {description: string; part_number: string; decision_id?: string; base_material: string;
    housing_material: string; base_decision_id?: string; housing_decision_id?: string}[];
  temperatures: {label: string; headers: string[]; rows: string[][]; decision_id?: string;
    options?: (DecisionOption & {cells: string[]; rows?: string[][]})[]}[];
};
export type WorkingCustomerSource = {
  expected_revision: number; output_id: string; output_sha256: string; temperature_result_ids: string[];
};
export function inspectUploadedCustomerSource(file: File) {
  const body = new FormData(); body.set('file', file);
  return requestJson<CustomerInspection>('/api/tools/customer-report/inspect', {method: 'POST', body});
}
const localHeaders = {'X-ConnLab-Customer-Save': '1'};

export async function inspectToolsCustomerSource(file: File) {
  if (!['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname)) return inspectUploadedCustomerSource(file);
  const body = new FormData();
  body.set('file', file);
  const reviewed = await requestJson<CustomerInspection>('/api/tools/customer-report/inspect-local', {
    method: 'POST', body, headers: localHeaders,
  });
  return {...reviewed, local_save: true};
}

export type CustomerDestination = {id: string; path: string; exists: boolean};
export function previewCustomerDestination(input: string, chooseFolder: boolean) {
  return requestJson<CustomerDestination | null>(`/api/tools/customer-report/inputs/${encodeURIComponent(input)}/destination`, {
    method: 'POST', body: JSON.stringify({choose_folder: chooseFolder}), headers: localHeaders,
  });
}

export function openSavedCustomerReport(operation: string, item: 'report' | 'folder') {
  return requestNoContent(`/api/tools/customer-report/jobs/${encodeURIComponent(operation)}/open/${item}`, {
    method: 'POST', headers: localHeaders,
  });
}
export function inspectProjectCustomerSource(project: string, source: WorkingCustomerSource | {source_sha256: string}) {
  const action = 'output_id' in source ? 'authoring/customer/inspect' : 'customer-download/inspect';
  return requestJson<CustomerInspection>(`/api/projects/${encodeURIComponent(project)}/report-workspace/${action}`,
    {method: 'POST', body: JSON.stringify(source)});
}
export function discardCustomerInput(input: string) {
  return requestNoContent(`/api/tools/customer-report/inputs/${encodeURIComponent(input)}`, {method:'DELETE'});
}
export function startInspectedCustomerReport(input: string, decisions: CustomerDecisions, destination?: CustomerDestination) {
  return requestJson<StandaloneCustomerReportJob>(`/api/tools/customer-report/inputs/${encodeURIComponent(input)}/generate`,
    {method: 'POST', body: JSON.stringify(destination ? {decisions, destination_id: destination.id, replace: destination.exists} : {decisions}),
      ...(destination ? {headers: localHeaders} : {})});
}
