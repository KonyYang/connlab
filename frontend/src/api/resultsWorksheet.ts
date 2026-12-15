import {requestJson} from './client';

export type WorksheetRow = {
  row_id: string; token: string; test: string; requirement: string; description: string; qualitative: boolean;
  condition?: string; wordings?: string[];
};
export type WorksheetGroup = {id: string; label: string; rows: WorksheetRow[]};
export type WorksheetPlan = {
  project_id: string; matrix_id: string; revision: number; groups: WorksheetGroup[];
};
export type WordGroup = {label: string; headers: string[]; rows: string[][]};
export type WorksheetWord = {
  project_id: string; matrix_id: string;
  status: 'none' | 'current' | 'changed' | 'preparing' | 'unavailable' | 'unbound';
  basis: string; file_name: string; notice: string; groups: WordGroup[];
};

const url = (id: string) => '/api/projects/' + encodeURIComponent(id) + '/report-workspace/authoring/worksheet';
export const getWorksheet = (id: string, signal: AbortSignal) =>
  requestJson<WorksheetPlan>(url(id), {signal});
export const getWorksheetWord = (id: string, matrix: string, signal: AbortSignal) =>
  requestJson<WorksheetWord>(url(id) + '/word?matrix_id=' + encodeURIComponent(matrix), {signal});

export type Outcome = 'pass' | 'fail' | 'not_applicable' | 'pending';
export type WorksheetText = {result: string; comment: string; observation: string};
export type WorksheetIdentity = {group_id: string; row_id: string; step_token: string};
export type WorksheetBase = {basis: string; base_result: string; base_comment: string};
export type WorksheetDraft = WorksheetIdentity & WorksheetText & WorksheetBase & {
  version: number;
  decision: {outcome: Outcome; confirmed_by: string; confirmed_at: string} | null;
};
export type WorksheetDrafts = {
  project_id: string; matrix_id: string; editable: boolean; reason: string; blocked?: WorksheetIdentity[]; rows: WorksheetDraft[];
};
export type WorksheetWrite = WorksheetIdentity & WorksheetText & WorksheetBase & {
  matrix_id: string; expected_version: number; request_id: string;
};
export type WorksheetConfirmation = WorksheetWrite & {outcome: Outcome; confirmed_by: string};

export const getWorksheetDrafts = (id: string, matrix: string, signal?: AbortSignal) =>
  requestJson<WorksheetDrafts>(url(id) + '/drafts?matrix_id=' + encodeURIComponent(matrix), {signal});
export const saveWorksheetDraft = (id: string, data: WorksheetWrite) =>
  requestJson<WorksheetDraft>(url(id) + '/drafts', {method:'POST', body:JSON.stringify(data)});
export const confirmWorksheetResult = (id: string, data: WorksheetConfirmation) =>
  requestJson<WorksheetDraft>(url(id) + '/confirm', {method:'POST', body:JSON.stringify(data)});
