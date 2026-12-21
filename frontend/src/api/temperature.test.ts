// @vitest-environment node
import {runtimeResponse} from "./runtime.testHelpers";
import { afterEach, expect, it, vi } from 'vitest';
import { downloadTemperatureWorkbook, exportTemperatureReportPackage, exportTemperatureResultsFolder, importTemperatureWorkbook, type TemperatureDownloadRequest } from './temperature';

afterEach(() => vi.unstubAllGlobals());

it('uploads manual recovery rows and sheet as multipart without changing the source file', async () => {
  const response = { table: { rows: [['Probe', 'Room', 'Supply'], [25, 20, 10]] }, selection: null, region_issue: 'Check rows.' };
  const fetch = vi.fn().mockResolvedValue(runtimeResponse(JSON.stringify(response), { headers: { 'Content-Type': 'application/json' } }));
  vi.stubGlobal('fetch', fetch);
  const file = new File(['original source'], 'scanner.xlsx');
  expect(await importTemperatureWorkbook(file, 'Data', { header_row: 1, start_row: 2, end_row: 5 })).toEqual(response);
  const options = fetch.mock.calls[0][1];
  expect(options.body).toBeInstanceOf(FormData);
  expect(options.body.get('file').name).toBe(file.name);
  expect(options.body.get('sheet_name')).toBe('Data');
  expect(options.body.get('header_row')).toBe('1');
  expect(options.body.get('start_row')).toBe('2');
  expect(options.body.get('end_row')).toBe('5');
  expect(new Headers(options.headers).get('Content-Type')).toBeNull();
});

it('sends the Excel download request as JSON rather than text', async () => {
  const fetch = vi.fn().mockResolvedValue(runtimeResponse(new Blob(['xlsx']), {
    headers: { 'Content-Disposition': "attachment; filename*=UTF-8''curves.xlsx" },
  }));
  vi.stubGlobal('fetch', fetch);
  const result = await downloadTemperatureWorkbook({
    table: { file_name: 'scanner.xlsx', sheet_names: ['Data'], sheet_name: 'Data', rows: [] },
    selection: { header_row: 1, start_row: 2, end_row: 3, ambient_column: 2, current_column: 3,
      temperature_columns: [1], thermocouples_per_sample: 1, excluded_rows: [], current_multiplier: 1 },
    acknowledge_warnings: false, zero_intercept: true, maximum_coefficients: null,
    average_coefficients: null, target_rise: null, derating: null,
  });
  expect(new Headers(fetch.mock.calls[0][1].headers).get('Content-Type')).toBe('application/json');
  expect(result.fileName).toBe('curves.xlsx');
});

it('exports the original temperature file and reviewed settings as a portable report package', async () => {
  const fetch = vi.fn().mockResolvedValue(runtimeResponse(new Blob(['zip']), {
    headers: { 'Content-Disposition': "attachment; filename*=UTF-8''scanner_ReportResults.zip" },
  }));
  vi.stubGlobal('fetch', fetch);
  const file = new File(['original source'], 'scanner.xlsx');
  const request: TemperatureDownloadRequest = {
    table: { file_name: file.name, sheet_names: ['Data'], sheet_name: 'Data', rows: [] },
    selection: { header_row: 1, start_row: 2, end_row: 3, ambient_column: 2, current_column: 3,
      temperature_columns: [1], thermocouples_per_sample: 1, excluded_rows: [], current_multiplier: 1 },
    acknowledge_warnings: true, zero_intercept: false, maximum_coefficients: { a: .1, b: .2, c: .3 },
    average_coefficients: null, target_rise: 30, derating: null,
  };
  const result = await exportTemperatureReportPackage(file, request);
  expect(fetch.mock.calls[0][0]).toBe('/api/tools/temperature-rise/export-package');
  const options = fetch.mock.calls[0][1];
  expect(options.body.get('file')).toBe(file);
  expect(JSON.parse(options.body.get('request'))).toEqual(request);
  expect(new Headers(options.headers).get('Content-Type')).toBeNull();
  expect(result.fileName).toBe('scanner_ReportResults.zip');
});

it('parses the folder response and preserves the filenames recorded in the settings', async () => {
  const boundary = 'temperature-results';
  const fields = [
    ['folder_name', 'Scanner_ReportResults', ''],
    ['manifest', JSON.stringify({
      kind: 'temperature', sources: [{ entry: 'Scanner.csv' }], summary: { entry: 'Summary.xlsx' },
    }), 'manifest.json'],
    ['source', 'scanner bytes', 'source.bin'],
    ['summary', 'Excel bytes', 'results.xlsx'],
  ];
  const multipart = fields.map(([field, content, filename]) => {
    const fileHeaders = filename ? `; filename="${filename}"\r\nContent-Type: application/octet-stream` : '';
    return `--${boundary}\r\nContent-Disposition: form-data; name="${field}"${fileHeaders}\r\n\r\n${content}\r\n`;
  }).join('') + `--${boundary}--\r\n`;
  const fetch = vi.fn().mockResolvedValue(runtimeResponse(multipart, {
    headers: { 'Content-Type': `multipart/form-data; boundary=${boundary}` },
  }));
  vi.stubGlobal('fetch', fetch);
  const file = new File(['scanner bytes'], 'Scanner.csv');
  const request: TemperatureDownloadRequest = {
    table: { file_name: file.name, sheet_names: ['Data'], sheet_name: 'Data', rows: [] },
    selection: { header_row: 1, start_row: 2, end_row: 3, ambient_column: 2, current_column: 3,
      temperature_columns: [1], thermocouples_per_sample: 1, excluded_rows: [], current_multiplier: 1 },
    acknowledge_warnings: true, zero_intercept: true, maximum_coefficients: null,
    average_coefficients: null, target_rise: null, derating: null,
  };
  const result = await exportTemperatureResultsFolder(file, request);
  expect(fetch.mock.calls[0][0]).toBe('/api/tools/temperature-rise/export-folder');
  const body = fetch.mock.calls[0][1].body;
  expect(body.get('file')).toBe(file);
  const { table, ...settings } = request;
  expect(JSON.parse(body.get('request'))).toEqual({ ...settings, source_sheet: table.sheet_name });
  expect(result.name).toBe('Scanner_ReportResults');
  expect(result.files.map(part => part.name)).toEqual(['Scanner.csv', 'Summary.xlsx', 'manifest.json']);
  expect(await result.files[0].content.text()).toBe('scanner bytes');
  expect(await result.files[1].content.text()).toBe('Excel bytes');
});
