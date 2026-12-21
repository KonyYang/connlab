import "../api/runtime.testHelpers";
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as api from '../api/temperature';
import { TemperatureRisePage } from './TemperatureRisePage';
import * as profileApi from '../api/localIdentity';
import { refreshCurrentProfile } from '../currentUser';

vi.mock('../features/temperature/temperatureWorkspaceStorage', () => ({
  readTemperatureWorkspace: vi.fn(async () => null), writeTemperatureWorkspace: vi.fn(), clearTemperatureWorkspace: vi.fn(),
}));
vi.mock('../api/temperature', () => ({
  importTemperatureWorkbook: vi.fn(), prepareTemperatureData: vi.fn(), analyzeTemperatureData: vi.fn(),
  calculateTemperatureCurrent: vi.fn(), generateTemperatureDerating: vi.fn(), exportTemperatureResultsFolder: vi.fn(),
}));
vi.mock('../api/client', async original => ({ ...await original<typeof import('../api/client')>(),
  listProjectRegistryRows: vi.fn(async () => []), getProjectBasicInformation: vi.fn(),
}));
vi.mock('../api/localIdentity', async original => ({ ...await original<typeof import('../api/localIdentity')>(),
  getLocalProfile: vi.fn(), saveLocalProfile: vi.fn(),
}));

const source = new File(['original source bytes'], 'scanner.xlsx');
const table: api.WorkbookTable = { file_name: source.name, sheet_name: 'Data', sheet_names: ['Data'],
  rows: [['Scan', 'Time', 'TC1', 'TC2', 'Ambient', 'Current'], [1, '18:00', 24, 25, 20, 10], [2, '18:01', 29, 30, 20, 20]] };
const selection: api.DataSelection = { header_row: 1, start_row: 2, end_row: 3, ambient_column: 5,
  current_column: 6, temperature_columns: [3, 4], thermocouples_per_sample: 2, excluded_rows: [], current_multiplier: 1 };
const coefficients = { a: .01, b: .2, c: 0 };
const analysis: api.TemperatureAnalysis = {
  points: [{ source_row: 2, current: 10, maximum: 5, average: 5, rises: [4, 5], sample_maxima: [5] },
    { source_row: 3, current: 20, maximum: 10, average: 10, rises: [9, 10], sample_maxima: [10] }],
  maximum_fit: { coefficients, fitted_coefficients: coefficients, r_squared: .99 },
  average_fit: { coefficients, fitted_coefficients: coefficients, r_squared: .99 }, zero_intercept: true, thermocouples_per_sample: 2,
};
const results: api.TemperatureResultsFolder = {
  name: 'scanner_ReportResults',
  files: [
    { name: 'scanner.xlsx', content: source },
    { name: 'Summary.xlsx', content: new Blob(['xlsx']) },
    { name: 'manifest.json', content: new Blob(['settings']) },
  ],
};
const write = vi.fn(async (_content: Blob) => undefined);
const close = vi.fn(async () => undefined);
const abort = vi.fn(async () => undefined);
const getFileHandle = vi.fn(async (_name: string, _options: { create: boolean }) => ({
  createWritable: async () => ({ write, close, abort }),
}));
const removeFile = vi.fn(async (_name: string) => undefined);
const getDirectoryHandle = vi.fn(async (_name: string, options?: { create: boolean }) => {
  if (!options?.create) throw new DOMException('Missing entry', 'NotFoundError');
  return { getFileHandle, removeEntry: removeFile };
});
const removeFolder = vi.fn(async (_name: string) => undefined);
const pick = vi.fn(async (_options: unknown) => ({ getDirectoryHandle, removeEntry: removeFolder }));
afterEach(() => vi.unstubAllGlobals());

beforeEach(async () => {
  vi.clearAllMocks();
  vi.mocked(profileApi.getLocalProfile).mockResolvedValue({ profile: null });
  await refreshCurrentProfile();
  vi.mocked(api.importTemperatureWorkbook).mockResolvedValue({ table, selection, region_issue: null });
  vi.mocked(api.prepareTemperatureData).mockResolvedValue({ ready: true, issues: [], measurements: [] });
  vi.mocked(api.analyzeTemperatureData).mockResolvedValue(analysis);
  vi.mocked(api.calculateTemperatureCurrent).mockResolvedValue({ current: 30 });
  vi.mocked(api.generateTemperatureDerating).mockResolvedValue({ points: [], annotation: { ambient: 75, basic: 60, derated: 48 },
    coefficients, max_temperature: 105, step: 2.5 });
  vi.mocked(api.exportTemperatureResultsFolder).mockResolvedValue(results);
  vi.stubGlobal('showDirectoryPicker', pick);

});
async function prepare() {
  const view = render(<TemperatureRisePage onBack={() => undefined} />);
  await screen.findByRole('button', { name: 'Load Data', exact: true });
  expect(screen.getByRole('button', { name: 'Download Results' }).hasAttribute('disabled')).toBe(true);
  fireEvent.change(screen.getByLabelText('Load Initial Data'), { target: { files: [source] } });
  fireEvent.click(await screen.findByRole('button', { name: 'Confirm Data' }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Download Results' }).hasAttribute('disabled')).toBe(false));
  return view;
}
describe('Download Results', () => {
  it('picks one directory and saves the original, Excel and reviewed settings as separate files', async () => {
    await prepare();
    fireEvent.click(screen.getByRole('button', { name: 'Download Results' }));
    expect(await screen.findByText(/^Saved results to scanner_ReportResults_/)).toBeTruthy();
    expect(pick).toHaveBeenCalledExactlyOnceWith({ id: 'temperature-results', mode: 'readwrite' });
    expect(api.exportTemperatureResultsFolder).toHaveBeenCalledWith(source, expect.objectContaining({
      table, selection: expect.objectContaining({ current_decimals: 0, temperature_columns: [3, 4] }),
      maximum_coefficients: coefficients, average_coefficients: coefficients, zero_intercept: true, target_rise: 30,
    }));
    expect(getFileHandle.mock.calls).toEqual(results.files.map(file => [file.name, { create: true }]));
    expect(write.mock.calls).toEqual(results.files.map(file => [file.content]));
    expect(close).toHaveBeenCalledTimes(3);
    expect(api.analyzeTemperatureData).toHaveBeenCalledOnce();
  });

  it('leaves the results ready to save when the directory picker is cancelled', async () => {
    pick.mockRejectedValueOnce(new DOMException('Cancelled', 'AbortError'));
    await prepare();
    const button = screen.getByRole('button', { name: 'Download Results' });
    fireEvent.click(button);
    await waitFor(() => expect(button.hasAttribute('disabled')).toBe(false));
    expect(api.exportTemperatureResultsFolder).not.toHaveBeenCalled();
    expect(write).not.toHaveBeenCalled();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('removes only newly created entries if writing Excel fails and supports retry', async () => {
    write.mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('Disk full'));
    await prepare();
    const button = screen.getByRole('button', { name: 'Download Results' });
    fireEvent.click(button);
    expect((await screen.findByRole('alert')).textContent).toContain('Disk full');
    expect(abort).toHaveBeenCalledOnce();
    expect(removeFile.mock.calls).toEqual([['scanner.xlsx'], ['Summary.xlsx']]);
    const failedFolder = removeFolder.mock.calls[0][0];
    fireEvent.click(button);
    expect(await screen.findByText(/^Saved results to scanner_ReportResults_/)).toBeTruthy();
    const createdFolders = getDirectoryHandle.mock.calls.filter(call => call[1]?.create);
    expect(createdFolders[1][0]).not.toBe(failedFolder);
    expect(close).toHaveBeenCalledTimes(4);
  });

  it('does not start saving after leaving with a pending export', async () => {
    let finish!: (value: api.TemperatureResultsFolder) => void;
    vi.mocked(api.exportTemperatureResultsFolder).mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
    const view = await prepare();
    fireEvent.click(screen.getByRole('button', { name: 'Download Results' }));
    await waitFor(() => expect(api.exportTemperatureResultsFolder).toHaveBeenCalled());
    view.unmount();
    await act(async () => finish(results));
    expect(getDirectoryHandle).not.toHaveBeenCalled();
  });
});
