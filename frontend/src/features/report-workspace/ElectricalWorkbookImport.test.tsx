import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { requestJson } from '../../api/client';
import { type ReportAuthoringState } from '../../api/reportAuthoring';
import { ElectricalWorkbookImport } from './ElectricalWorkbookImport';

vi.mock('../../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../../api/client')>(), requestJson: vi.fn(),
}));

it('keeps a conflicting block unselected and asks for the assignment basis only when chosen', async () => {
  const target = { group_label: '1', group_id: 'g', row_id: 'i', test_item: 'IR', step_token: '3' };
  const state: ReportAuthoringState = {
    project_id: 'p', revision: 1, base_source_id: null, outputs: [], mappings: [],
    sources: [{ role: 'evidence', file_name: 'IR.xlsx', source_id: 's', sha256: 'a'.repeat(64), size_bytes: 123,
      download_url: '/', report_dl: '', created_at: '' }], context: { dl_number: '', matrix_id: 'm', steps: [target] },
  };
  const common = { sheet_name: 'Group 1', metric: 'ir', stage: 'Initial', record_count: 1, issues: [],
    summary: 'Insulation resistance > 290 GΩ', missing: false, confirmed: [], records: [], candidates: [target] };
  vi.mocked(requestJson).mockResolvedValueOnce({ source_id: 's', preview_sha256: 'f'.repeat(64), blocks: [
    { ...common, block_id: 'left', anchor: 'B10', target, reason: '' },
    { ...common, block_id: 'right', anchor: 'O10', target: null, reason: 'Sheet and heading disagree.' },
  ] }).mockResolvedValueOnce({ ...state, revision: 2 }).mockResolvedValueOnce({ source_id: 's', blocks: [] });
  const onChanged = vi.fn();
  render(<ElectricalWorkbookImport projectId="p" state={state} onChanged={onChanged} />);
  fireEvent.click(screen.getByText('Import LLCR, CR or IR/DWV workbook'));
  fireEvent.change(screen.getByLabelText('Electrical workbook'), { target: { value: 's' } });
  fireEvent.click(screen.getByText('Read workbook'));
  expect(await screen.findByText('Sheet and heading disagree.')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Reviewed by'), { target: { value: 'Engineer' } });
  expect((screen.getByText('Confirm selected blocks (1)') as HTMLButtonElement).disabled).toBe(false);
  fireEvent.change(screen.getAllByLabelText('Target step')[1], { target: { value: '0' } });
  expect((screen.getByText('Confirm selected blocks (2)') as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Basis for this assignment'), { target: { value: 'Source log identifies Group 1.' } });
  fireEvent.click(screen.getByText('Confirm selected blocks (2)'));
  await waitFor(() => expect(onChanged).toHaveBeenCalled());
  const request = JSON.parse(String(vi.mocked(requestJson).mock.calls[1][1]?.body));
  expect(request.blocks.map((b: { block_id: string }) => b.block_id)).toEqual(['left', 'right']);
  expect(request.blocks[1].mapping_reason).toBe('Source log identifies Group 1.');
});

it('opens a reviewed source directly for batch preview without confirming the spreadsheet again', async () => {
  const target = { group_label: '1', group_id: 'g', row_id: 'i', test_item: 'IR', step_token: '3' };
  const state = {
    project_id: 'p', revision: 4, base_source_id: 'word', mappings: [],
    sources: [{ role: 'evidence', file_name: 'IR.xlsx', source_id: 's', sha256: 'a'.repeat(64) }],
    context: { dl_number: 'DL', matrix_id: 'm', steps: [target] }, outputs: [{ output_id: 'o', artifact: { sha256: 'doc' } }],
    results: [{ result_id: 'r', source_id: 's', target, matrix_id: 'm', data: { sheet_name: 'Group 1' }, profile: { workbook_block: 'b' }, outcome: 'pass' }],
  } as unknown as ReportAuthoringState;
  vi.mocked(requestJson).mockReset().mockResolvedValueOnce({ ...state, revision: 5 });
  render(<ElectricalWorkbookImport projectId="p" state={state} onChanged={vi.fn()} />);
  fireEvent.click(screen.getByText('Import LLCR, CR or IR/DWV workbook'));
  fireEvent.change(screen.getByLabelText('Electrical workbook'), { target: { value: 's' } });
  fireEvent.click(screen.getByText('Preview Chapter 6 updates'));
  await waitFor(() => expect(requestJson).toHaveBeenCalledTimes(1));
  const [url, options] = vi.mocked(requestJson).mock.calls[0];
  expect(url).toMatch(/assembly\/preview$/);
  expect(JSON.parse(String(options?.body)).results).toEqual([{ result_id: 'r' }]);
});



it('offers independent components together and requires an explicit choice for a competing source', async () => {
  const target = { group_label:'1', group_id:'g', row_id:'r', test_item:'IR & DWV', step_token:'3' };
  const source = (source_id: string) => ({ role:'evidence', file_name:source_id+'.xlsx', source_id, sha256:'a'.repeat(64) });
  const result = (id: string, key: string, source_id: string) => ({ result_id:id,source_id,target,matrix_id:'m',
    data:{ sheet_name:key,workbook_component:key }, profile:{ workbook_block:id },outcome:'pass' });
  const store = { project_id:'p',revision:3,base_source_id:'word',mappings:[],context:{ matrix_id:'m',steps:[target] },
    sources:[source('new'),source('previous')],outputs:[{ output_id:'o',artifact:{sha256:'doc'} }],
    results:[result('ir','ir','new'),result('dwv','dwv','new'),result('old','ir','previous')],applied_result_ids:['old'],
  } as unknown as ReportAuthoringState;
  vi.mocked(requestJson).mockReset().mockResolvedValueOnce({ ...store, revision:4 });
  render(<ElectricalWorkbookImport projectId="p" state={store} onChanged={vi.fn()} />);
  fireEvent.click(screen.getByText('Import LLCR, CR or IR/DWV workbook'));
  fireEvent.change(screen.getByLabelText('Electrical workbook'), { target:{value:'new'} });
  const [ir,dwv] = screen.getAllByRole('checkbox') as HTMLInputElement[];
  expect([ir.checked,dwv.checked]).toEqual([false,true]);
  expect(screen.getByText(/Alternative evidence.*previous\.xlsx/)).toBeTruthy();
  fireEvent.click(ir);
  fireEvent.click(screen.getByText('Preview Chapter 6 updates'));
  await waitFor(() => expect(requestJson).toHaveBeenCalledTimes(1));
  expect(JSON.parse(String(vi.mocked(requestJson).mock.calls[0][1]?.body)).results).toEqual([{result_id:'ir'},{result_id:'dwv'}]);
});

