import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ApiRequestError, requestJson } from '../../api/client';
import { type ReportAuthoringState } from '../../api/reportAuthoring';
import { ElectricalWorkbookImport } from './ElectricalWorkbookImport';

vi.mock('../../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../../api/client')>(), requestJson: vi.fn(),
}));

beforeEach(()=>{vi.mocked(requestJson).mockReset();});

it('keeps previous evidence readable without attaching a Pass to another target',async()=>{
  const steps=['2','3'].map(step_token=>({group_label:'1',group_id:'g',row_id:'i',test_item:'IR',step_token}));
  const state={project_id:'p',revision:1,outputs:[],context:{dl_number:'',matrix_id:'m',steps},
    sources:[{role:'evidence',file_name:'IR.xlsx',source_id:'s',sha256:'a'.repeat(64)}]} as unknown as ReportAuthoringState;
  const block={sheet_name:'Group 1',metric:'ir',stage:'Initial',record_count:1,issues:[],summary:'Insulation resistance > 50 MΩ',
    block_id:'B',anchor:'B8',missing:false,confirmed:[],records:[],candidates:steps,target:null};
  vi.mocked(requestJson).mockResolvedValueOnce({source_id:'s',preview_sha256:'x',blocks:[block]});
  render(<ElectricalWorkbookImport projectId="p" state={state} onChanged={vi.fn()}/>);
  const enter=(name:string,value:string)=>fireEvent.change(screen.getByLabelText(name),{target:{value}});
  fireEvent.click(screen.getByText('Import LLCR, CR or IR/DWV workbook'));
  enter('Electrical workbook','s');
  fireEvent.click(screen.getByText('Read workbook'));
  await screen.findByLabelText('Target step');
  enter('Target step','0');
  enter('Basis for this assignment','Stage A only');
  enter('Project decision','pass');
  enter('Project acceptance evidence','S2-only reading');
  enter('Reviewed by','Engineer');
  expect(screen.getByText('Confirm selected blocks (1)')).toHaveProperty('disabled',false);
  enter('Target step','1');
  expect(screen.getByLabelText('Project decision')).toHaveProperty('value','pending');
  expect(screen.getByText('Confirm selected blocks (1)')).toHaveProperty('disabled',true);
  expect(screen.getByLabelText('Basis for this assignment')).toHaveProperty('value','');
  expect(screen.getByText(/S2-only reading/)).toBeTruthy();
  enter('Project decision','fail');
  expect(screen.getByLabelText('Project acceptance evidence')).toHaveProperty('value','');
  expect(requestJson).toHaveBeenCalledTimes(1);
});

it('keeps typed evidence over saves and failed reads, but a changed block cannot inherit the decision',async()=>{
  const target={group_label:'1',group_id:'g',row_id:'i',test_item:'IR',step_token:'3'};
  const state:ReportAuthoringState={project_id:'p',revision:1,base_source_id:null,outputs:[],mappings:[],
    context:{dl_number:'',matrix_id:'m',steps:[target]},sources:[{role:'evidence',file_name:'IR.xlsx',
      source_id:'s',sha256:'a'.repeat(64),size_bytes:123,download_url:'/',report_dl:'',created_at:''}]};
  const block={sheet_name:'Group 1',metric:'ir',stage:'Initial',record_count:1,issues:[],summary:'Insulation resistance < 1 GΩ',
    missing:false,confirmed:[],records:[],candidates:[target],block_id:'ir',anchor:'B10',target,reason:''};
  const preview={source_id:'s',source_sha256:state.sources[0].sha256,matrix_id:'m',preview_sha256:'f'.repeat(64),blocks:[block]};
  const api=vi.mocked(requestJson);
  api.mockRejectedValueOnce(new ApiRequestError('Busy',409,{code:'project_registry_busy'}))
    .mockResolvedValueOnce(preview).mockResolvedValueOnce(preview)
    .mockRejectedValueOnce(new Error('Read failed.')).mockResolvedValueOnce(preview)
    .mockResolvedValueOnce({...preview,preview_sha256:'c'.repeat(64),blocks:[{...block,summary:'New stage',stage:'Final'}]});
  const view=(revision:number)=><ElectricalWorkbookImport projectId="p" state={{...state,revision}} onChanged={vi.fn()}/>;
  const {rerender}=render(view(1));
  fireEvent.click(screen.getByText('Import LLCR, CR or IR/DWV workbook'));
  fireEvent.change(screen.getByLabelText('Electrical workbook'),{target:{value:'s'}});
  fireEvent.click(screen.getByText('Read workbook'));
  fireEvent.change(await screen.findByLabelText('Project decision'),{target:{value:'fail'}});
  fireEvent.change(screen.getByLabelText('Reviewed by'),{target:{value:'Engineer'}});
  const reason=screen.getByLabelText('Project acceptance evidence') as HTMLInputElement;
  fireEvent.change(reason,{target:{value:'Sample C below limit'}});
  reason.focus();reason.setSelectionRange(2,9,'backward');
  const confirm=()=>screen.getByText('Confirm selected blocks (1)') as HTMLButtonElement;
  rerender(view(2));
  await waitFor(()=>expect(api).toHaveBeenCalledTimes(3));
  expect(api.mock.calls[1][1]?.body).toEqual(api.mock.calls[0][1]?.body);
  await waitFor(()=>expect(confirm().disabled).toBe(false));
  expect(screen.getByLabelText('Project acceptance evidence')).toBe(reason);
  expect([reason.value,reason.selectionStart,reason.selectionEnd,reason.selectionDirection]).toEqual(['Sample C below limit',2,9,'backward']);
  rerender(view(3));
  expect(confirm().disabled).toBe(true);
  await screen.findByText(/Read failed/);
  expect(reason.value).toBe('Sample C below limit');
  expect(confirm().disabled).toBe(true);
  fireEvent.click(screen.getByText('Read workbook'));
  await waitFor(()=>expect(confirm().disabled).toBe(false));
  expect(screen.getByLabelText('Project decision')).toHaveProperty('value','fail');
  rerender(view(4));
  await screen.findByText('New stage');
  expect(screen.queryByLabelText('Project decision')).toBeNull();
  expect(screen.getByText(/Sample C below limit/)).toBeTruthy();
  expect(screen.getByText('Confirm selected blocks (0)')).toHaveProperty('disabled',true);
  fireEvent.click(screen.getByRole('checkbox'));
  expect(screen.getByLabelText('Project decision')).toHaveProperty('value','pending');
  expect(api.mock.calls.every(([path])=>path.endsWith('/preview'))).toBe(true);
});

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
  const {rerender}=render(<ElectricalWorkbookImport projectId="p" state={store} onChanged={vi.fn()} />);
  fireEvent.click(screen.getByText('Import LLCR, CR or IR/DWV workbook'));
  fireEvent.change(screen.getByLabelText('Electrical workbook'), { target:{value:'new'} });
  const [ir,dwv] = screen.getAllByRole('checkbox') as HTMLInputElement[];
  expect([ir.checked,dwv.checked]).toEqual([false,true]);
  fireEvent.click(dwv);
  const revised={...store,revision:4,outputs:[{...store.outputs[0],output_id:'saved-purpose'}]};
  rerender(<ElectricalWorkbookImport projectId="p" state={revised} onChanged={vi.fn()}/>);
  expect(screen.getAllByRole('checkbox')[1]).toHaveProperty('checked',false);
  expect(screen.getByText('Preview Chapter 6 updates')).toHaveProperty('disabled',true);
  fireEvent.click(dwv);
  expect(screen.getByText(/Alternative evidence.*previous\.xlsx/)).toBeTruthy();
  fireEvent.click(ir);
  fireEvent.click(screen.getByText('Preview Chapter 6 updates'));
  await waitFor(() => expect(requestJson).toHaveBeenCalledTimes(1));
  expect(JSON.parse(String(vi.mocked(requestJson).mock.calls[0][1]?.body)).results).toEqual([{result_id:'ir'},{result_id:'dwv'}]);
});

