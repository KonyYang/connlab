import {requestJson} from './client';

export type WorksheetRow = {
  row_id: string; token: string; test: string; requirement: string; description: string;
};
export type WorksheetGroup = {id: string; label: string; rows: WorksheetRow[]};
export type WorksheetPlan = {
  project_id: string; matrix_id: string; revision: number; groups: WorksheetGroup[];
};
export type WordGroup = {label: string; headers: string[]; rows: string[][]};
export type WorksheetWord = {
  project_id: string; matrix_id: string;
  status: 'none' | 'current' | 'changed' | 'preparing' | 'unavailable' | 'unbound';
  file_name: string; notice: string; groups: WordGroup[];
};

const url = (id: string) => '/api/projects/' + encodeURIComponent(id) + '/report-workspace/authoring/worksheet';
export const getWorksheet = (id: string, signal: AbortSignal) =>
  requestJson<WorksheetPlan>(url(id), {signal});
export const getWorksheetWord = (id: string, matrix: string, signal: AbortSignal) =>
  requestJson<WorksheetWord>(url(id) + '/word?matrix_id=' + encodeURIComponent(matrix), {signal});
