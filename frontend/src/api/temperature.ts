import { requestJson, requestBlobResponse, requestFormData } from './client';

export type WorkbookTable = { file_name: string; sheet_names: string[]; sheet_name: string; rows: (string | number | boolean | null)[][] };
export type DataSelection = {
  header_row: number; start_row: number; end_row: number; ambient_column: number; current_column: number;
  temperature_columns: number[]; thermocouples_per_sample: number; excluded_rows: number[]; current_multiplier: number;
  sample_groups?: number[][] | null;
  channel_names?: Record<number, string>;
  sample_count?: number | null;
  current_decimals?: number;
};
export type DataRegion = Pick<DataSelection, 'header_row' | 'start_row' | 'end_row'>;
export type ChannelLayout = {
  temperature_columns: number[]; current_columns: number[]; stable_current_columns: number[];
  sample_groups: { sample_id: string; columns: number[] }[]; thermocouples_per_sample: number;
  ambient_column: number; current_column: number; issues: string[]; zero_intercept_default: boolean; current_issue?: string | null;
  sample_count?: number;
};
export type WorkbookImportResult = { table: WorkbookTable; selection: DataSelection | null; region_issue: string | null; channel_layout?: ChannelLayout | null };
export type PreparationRequest = { table: WorkbookTable; selection: DataSelection; acknowledge_warnings: boolean; zero_intercept: boolean };
export type DataIssue = { code: string; severity: string; source_row: number; message: string };
export type PreparedData = { ready: boolean; issues: DataIssue[]; measurements: { source_row: number; current: number; ambient: number; temperatures: number[] }[]; stable_auxiliary_current_columns?: number[] };
export type Coefficients = { a: number; b: number; c: number };
export type PolynomialFit = { coefficients: Coefficients; fitted_coefficients: Coefficients; r_squared: number };
export type RisePoint = { source_row: number | null; current: number; maximum: number; average: number; rises: number[]; sample_maxima: number[] };
export type TemperatureAnalysis = { points: RisePoint[]; maximum_fit: PolynomialFit; average_fit: PolynomialFit; zero_intercept: boolean; thermocouples_per_sample: number; warnings?: string[] };
export type DeratingSettings = { max_temperature: number; step: number; ambient_point: number };
export type DeratingPoint = { ambient: number; basic: number; derated: number };
export type DeratingAnalysis = { points: DeratingPoint[]; annotation: DeratingPoint; coefficients: Coefficients; max_temperature: number; step: number };
export type TemperatureReportMetadata = {
  ltr_number: string; tested_by: string; test_date: string; ambient_temperature: string;
  relative_humidity: number | null; equipment_id: string; test_condition: string; remark: string;
};
export type TemperatureDownloadRequest = PreparationRequest & {
  maximum_coefficients: Coefficients | null; average_coefficients: Coefficients | null;
  target_rise: number | null; derating: DeratingSettings | null;
  report_metadata?: TemperatureReportMetadata;
};
const base = '/api/tools/temperature-rise';
const post = (body: unknown): RequestInit => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

export function importTemperatureWorkbook(file: File, sheetName?: string, region?: DataRegion) {
  const body = new FormData();
  body.append('file', file);
  if (sheetName) body.append('sheet_name', sheetName);
  if (region) for (const [key, value] of Object.entries(region)) body.append(key, String(value));
  return requestJson<WorkbookImportResult>(`${base}/import`, { method: 'POST', body });
}
export const prepareTemperatureData = (request: PreparationRequest) => requestJson<PreparedData>(`${base}/prepare`, post(request));
export const analyzeTemperatureData = (request: PreparationRequest) => requestJson<TemperatureAnalysis>(`${base}/analyze`, post(request));
export const calculateTemperatureCurrent = (coefficients: Coefficients, targetRise: number) =>
  requestJson<{ current: number }>(`${base}/current`, post({ coefficients, target_rise: targetRise }));
export const generateTemperatureDerating = (coefficients: Coefficients, settings: DeratingSettings) =>
  requestJson<DeratingAnalysis>(`${base}/derating`, post({ coefficients, ...settings }));
export const downloadTemperatureWorkbook = (request: TemperatureDownloadRequest) => requestBlobResponse(`${base}/download`, post(request));
export function exportTemperatureReportPackage(file: File, request: TemperatureDownloadRequest) {
  const body = new FormData();
  body.append('file', file);
  body.append('request', JSON.stringify(request));
  return requestBlobResponse(`${base}/export-package`, { method: 'POST', body });
}

export type TemperatureResultsFolder = {
  name: string;
  files: { name: string; content: Blob }[];
};

export async function exportTemperatureResultsFolder(file: File, request: TemperatureDownloadRequest): Promise<TemperatureResultsFolder> {
  const body = new FormData();
  body.append('file', file);
  const { table, ...settingsRequest } = request;
  body.append('request', JSON.stringify({ ...settingsRequest, source_sheet: table.sheet_name }));
  const parts = await requestFormData(`${base}/export-folder`, { method: 'POST', body });
  const name = parts.get('folder_name');
  const source = parts.get('source');
  const summary = parts.get('summary');
  const manifest = parts.get('manifest');
  const incomplete = 'The server returned incomplete temperature results. Retry Download Results.';
  if (typeof name !== 'string' || !source || typeof source === 'string' ||
      !summary || typeof summary === 'string' || !manifest || typeof manifest === 'string') {
    throw new Error(incomplete);
  }
  const settings = JSON.parse(await manifest.text());
  const sourceName: unknown = settings?.sources?.[0]?.entry;
  const summaryName: unknown = settings?.summary?.entry;
  if (typeof sourceName !== 'string' || typeof summaryName !== 'string' ||
      settings?.kind !== 'temperature' || settings?.sources?.length !== 1 ||
      new Set([sourceName.toLowerCase(), summaryName.toLowerCase(), 'manifest.json']).size !== 3 ||
      !manifest.size || !summary.size || !source.size) {
    throw new Error(incomplete);
  }
  return { name, files: [
    { name: sourceName, content: source },
    { name: summaryName, content: summary },
    { name: 'manifest.json', content: manifest },
  ] };
}
