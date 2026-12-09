import {requestJson, requestNoContent, type StandaloneCustomerReportJob} from './client';

type DecisionOption = {value: string; label: string};
export type CustomerDecisionField = {
  id: string; kind: 'sample' | 'material' | 'temperature'; label: string; part_number?: string;
  value?: string; options?: DecisionOption[]; depends_on?: string;
};
export type CustomerDecisions = Record<string, string>;
export type ProjectCustomerDestination = {
  file_name: string; existing_sha256: string | null; token: string;
};
export type CustomerInspection = {
  source_sha256: string; input_id?: string; fields: CustomerDecisionField[]; decisions: CustomerDecisions;
  local_save?: boolean;
  customer_destination?: ProjectCustomerDestination | null;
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

export function supportsLocalCustomerSelection() {
  return ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname);
}

export async function selectLocalCustomerSource(): Promise<CustomerInspection | null> {
  const reviewed = await requestJson<CustomerInspection | null>('/api/tools/customer-report/select-local', {
    method: 'POST', headers: localHeaders,
  });
  return reviewed && {...reviewed, local_save: true};
}

export type CustomerDestination = {id: string; path: string; exists: boolean};
export type CustomerSaveMode = 'save' | 'overwrite' | 'archive';

export function previewCustomerDestination(input: string) {
  return requestJson<CustomerDestination | null>(`/api/tools/customer-report/inputs/${encodeURIComponent(input)}/destination`, {
    method: 'POST', body: JSON.stringify({choose_folder: false}), headers: localHeaders,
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
    {method: 'POST', body: JSON.stringify('output_id' in source ? {...source, select_samples:true} : source)});
}
export function discardCustomerInput(input: string) {
  return requestNoContent(`/api/tools/customer-report/inputs/${encodeURIComponent(input)}`, {method:'DELETE'});
}
export function startInspectedCustomerReport(input: string, decisions: CustomerDecisions,
    destination?: CustomerDestination, mode?: CustomerSaveMode) {
  const body = destination ? {
    decisions,
    destination_id: destination.id,
    replace: mode === 'archive' || mode === 'overwrite',
    ...(mode === 'overwrite' ? {archive_previous: false} : {}),
  } : {decisions};
  return requestJson<StandaloneCustomerReportJob>(`/api/tools/customer-report/inputs/${encodeURIComponent(input)}/generate`, {
    method: 'POST', body: JSON.stringify(body), ...(destination ? {headers: localHeaders} : {}),
  });
}
