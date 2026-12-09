import {act, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {beforeEach, expect, it, vi} from 'vitest';
import {downloadStandaloneCustomerReport, readStandaloneCustomerReportJob, type StandaloneCustomerReportJob} from '../../api/client';
import {discardCustomerInput, inspectUploadedCustomerSource, openSavedCustomerReport, previewCustomerDestination,
  selectLocalCustomerSource, startInspectedCustomerReport, supportsLocalCustomerSelection, type CustomerInspection} from '../../api/customerContent';
import {CustomerReportDownload} from './CustomerReportDownload';

vi.mock('../../api/client', () => ({downloadStandaloneCustomerReport:vi.fn(),readStandaloneCustomerReportJob:vi.fn()}));
vi.mock('../../api/customerContent', () => {
  const inspect = vi.fn();
  return {discardCustomerInput:vi.fn(), inspectUploadedCustomerSource:inspect,
    selectLocalCustomerSource:vi.fn(), supportsLocalCustomerSelection:vi.fn(),
    startInspectedCustomerReport:vi.fn(), openSavedCustomerReport:vi.fn(), previewCustomerDestination:vi.fn()};
});
vi.mock('../../api/reportAuthoring', () => ({downloadReportArtifact:vi.fn(),generateCustomerReviewCopy:vi.fn()}));
const selection: CustomerInspection = {input_id:'inputA',source_sha256:'s',fields:[{id:'pcb',kind:'sample',label:'Test PCB'},
  {id:'housing',kind:'material',label:'Customer-facing material',depends_on:'pcb',value:'Unclassified'}],
  samples:[{description:'Test PCB',part_number:'P1',decision_id:'pcb',base_material:'Copper Alloy',housing_material:'',housing_decision_id:'housing'}],
  temperatures:[],decisions:{}};
const completed: StandaloneCustomerReportJob = {operation_id:'j1',status:'completed',stage:'done',elapsed_seconds:1,message:null,file_name:'Customer.docx'};
const chooseLocal = () => fireEvent.click(screen.getByRole('button', {name:'Generate Customer Report'}));
const choose = () => fireEvent.change(screen.getByLabelText('Select Internal Report'),{target:{files:[new File(['bytes'],'Report.docx')]}});
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(supportsLocalCustomerSelection).mockReturnValue(false);
  vi.mocked(inspectUploadedCustomerSource).mockResolvedValue(selection);
  vi.mocked(discardCustomerInput).mockResolvedValue(undefined);
  vi.mocked(startInspectedCustomerReport).mockResolvedValue(completed);
  vi.mocked(downloadStandaloneCustomerReport).mockResolvedValue({blob:new Blob(['word']),fileName:'Customer.docx'});
  vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(() => undefined);
  vi.stubGlobal('URL',{createObjectURL:vi.fn(() => 'blob:report'),revokeObjectURL:vi.fn()});
});

it('uses one decision window, requires customer wording for a kept sample, and reuses saved choices on repeat', async () => {
  render(<CustomerReportDownload tools />);
  choose();
  await screen.findByRole('dialog');
  expect(startInspectedCustomerReport).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('checkbox',{name:/Include Test PCB/}));
  const generate = screen.getByRole('button',{name:'Generate Word copy'});
  expect(generate.matches(':disabled')).toBe(true);
  fireEvent.change(screen.getByRole('textbox'),{target:{value:'Ceramic'}});
  fireEvent.click(generate);
  await screen.findByRole('status',{name:'Customer report ready'});
  expect(startInspectedCustomerReport).toHaveBeenCalledWith('inputA',{pcb:'keep',housing:'Ceramic'});
  const remembered = {...selection, input_id:'inputB',decisions:{pcb:'keep',housing:'Ceramic'}};
  vi.mocked(inspectUploadedCustomerSource).mockResolvedValue(remembered);
  choose();
  await waitFor(() => expect(startInspectedCustomerReport).toHaveBeenCalledWith('inputB',remembered.decisions));
  await screen.findByRole('status',{name:'Customer report ready'});
  expect(screen.queryByRole('dialog')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Review customer content…'}));
  expect((await screen.findByRole('textbox') as HTMLInputElement).value).toBe('Ceramic');
  fireEvent.click(screen.getByRole('button',{name:'Cancel'}));
  expect(discardCustomerInput).toHaveBeenCalledWith('inputB');
  expect(startInspectedCustomerReport).toHaveBeenCalledTimes(2);
});

it('cancels the inspection without generating and starts normally with the next selected report', async () => {
  render(<CustomerReportDownload tools />);
  choose();
  fireEvent.keyDown(await screen.findByRole('dialog'),{key:'Escape'});
  expect(startInspectedCustomerReport).not.toHaveBeenCalled();
  expect(discardCustomerInput).toHaveBeenCalledWith('inputA');
  vi.mocked(inspectUploadedCustomerSource).mockResolvedValue({...selection,fields:[],samples:[]});
  choose();
  expect((await screen.findByRole('status',{name:'Customer report ready'})).textContent).toBe('Customer.docx');
});

it('retries status and download independently without starting a second Word conversion', async () => {
  vi.mocked(inspectUploadedCustomerSource).mockResolvedValue({...selection,fields:[]});
  vi.mocked(startInspectedCustomerReport).mockResolvedValue({...completed,status:'running'});
  vi.mocked(readStandaloneCustomerReportJob).mockRejectedValueOnce(new Error('Connection interrupted')).mockResolvedValue(completed);
  vi.mocked(downloadStandaloneCustomerReport).mockRejectedValueOnce(new Error('Download interrupted'));
  render(<CustomerReportDownload tools />);
  choose();
  fireEvent.click(await screen.findByRole('button',{name:'Retry status check'}));
  fireEvent.click(await screen.findByRole('button',{name:'Download Word report'}));
  fireEvent.click(await screen.findByRole('button',{name:'Retry download'}));
  await screen.findByRole('status',{name:'Downloaded File'});
  expect(startInspectedCustomerReport).toHaveBeenCalledTimes(1);
  expect(downloadStandaloneCustomerReport).toHaveBeenCalledTimes(2);
});

it('releases an unanswered temporary input on unmount', async () => {
  const view=render(<CustomerReportDownload tools />);
  choose();
  await screen.findByRole('dialog');
  await act(async () => { view.unmount(); });
  expect(discardCustomerInput).toHaveBeenCalledWith('inputA');
  expect(startInspectedCustomerReport).not.toHaveBeenCalled();
});

it('retries an unacknowledged generation with the same checked input and decisions', async () => {
  vi.mocked(inspectUploadedCustomerSource).mockResolvedValue({...selection,decisions:{pcb:'omit'}});
  vi.mocked(startInspectedCustomerReport).mockRejectedValueOnce(new TypeError('Connection interrupted'));
  render(<CustomerReportDownload tools />);
  choose();
  const retry = await screen.findByRole('button',{name:'Retry generation request'});
  expect(discardCustomerInput).not.toHaveBeenCalled();
  expect(screen.getByRole('button',{name:'Generate Customer Report'}).matches(':disabled')).toBe(true);
  fireEvent.click(retry);
  await screen.findByRole('status',{name:'Customer report ready'});
  expect(inspectUploadedCustomerSource).toHaveBeenCalledTimes(1);
  expect(startInspectedCustomerReport).toHaveBeenNthCalledWith(1,'inputA',{pcb:'omit'});
  expect(startInspectedCustomerReport).toHaveBeenNthCalledWith(2,'inputA',{pcb:'omit'});
});

it('reviews a save collision, then opens the published copy from its path', async () => {
  vi.mocked(supportsLocalCustomerSelection).mockReturnValue(true);
  vi.mocked(selectLocalCustomerSource).mockResolvedValue({
    ...selection, local_save:true,
    fields:[...selection.fields, {id:'pin',kind:'sample',label:'Pin connector'}],
    samples:[...selection.samples, {description:'Pin connector',part_number:'P2',decision_id:'pin',base_material:'Copper Alloy',housing_material:'Resin'}],
    decisions:{pcb:'keep',pin:'keep',housing:'Ceramic'},
  });
  const destination={id:'d1',path:'D:/Output/Customer.docx',exists:true};
  vi.mocked(previewCustomerDestination).mockResolvedValue(destination);
  vi.mocked(startInspectedCustomerReport).mockResolvedValue({
    ...completed, saved_path: destination.path, backup_path: 'D:/Output/History/Older.docx',
  });
  render(<CustomerReportDownload tools />);
  chooseLocal();
  const replace=await screen.findByRole('button',{name:'Keep old copy and replace'});
  const dialog = screen.getByRole('dialog', {name:'Sample description for customer report'});
  const rows = within(dialog).getAllByRole('checkbox');
  expect(rows[0].getAttribute('aria-label')).toContain('Test PCB');
  expect(rows[1].getAttribute('aria-label')).toContain('Pin connector');
  expect(rows.every(row => (row as HTMLInputElement).checked)).toBe(true);
  expect(within(dialog).getByRole('cell', {name:'P1'})).toBeTruthy();
  expect(within(dialog).getByRole('cell', {name:'P2'})).toBeTruthy();
  expect(within(dialog).queryByText('Report.docx')).toBeNull();
  expect(within(dialog).queryByText('Preview customer content')).toBeNull();
  expect(within(dialog).queryByRole('button', {name:'Omit all'})).toBeNull();
  expect(within(dialog).queryByRole('textbox')).toBeNull();
  expect(within(dialog).queryByText('Save location')).toBeNull();
  expect(within(dialog).queryByText(destination.path)).toBeNull();
  expect(within(dialog).getAllByRole('button').map(button => button.textContent)).toEqual([
    'Cancel', 'Overwrite without backup', 'Keep old copy and replace',
  ]);
  expect(inspectUploadedCustomerSource).not.toHaveBeenCalled();
  expect(startInspectedCustomerReport).not.toHaveBeenCalled();
  fireEvent.click(rows[0]);
  fireEvent.click(replace);
  const path = await screen.findByRole('button', {name: destination.path});
  expect(screen.getByRole('status', {name: 'Saved customer report'}).textContent).toBe(destination.path);
  expect(screen.queryByText(/Previous copy/)).toBeNull();
  expect(screen.queryByRole('button', {name: /^Open (report|folder)$/})).toBeNull();
  expect(startInspectedCustomerReport).toHaveBeenCalledExactlyOnceWith('inputA',{pcb:'omit',pin:'keep'},destination,'archive');
  fireEvent.click(path);
  await waitFor(() => expect(openSavedCustomerReport).toHaveBeenCalledExactlyOnceWith('j1', 'report'));
  expect(downloadStandaloneCustomerReport).not.toHaveBeenCalled();
  expect(screen.queryByRole('button',{name:'Review customer content…'})).toBeNull();
});

it('still requires unresolved customer wording for an included local sample', async () => {
  vi.mocked(supportsLocalCustomerSelection).mockReturnValue(true);
  vi.mocked(selectLocalCustomerSource).mockResolvedValue({...selection, local_save:true, decisions:{pcb:'keep'}});
  const destination = {id:'d1',path:'D:/Output/Customer.docx',exists:false};
  vi.mocked(previewCustomerDestination).mockResolvedValue(destination);
  render(<CustomerReportDownload tools />);
  chooseLocal();
  const generate = await screen.findByRole('button', {name:'Save'});
  expect(generate).toHaveProperty('disabled', true);
  fireEvent.change(screen.getByRole('textbox', {name:/Customer-facing material/}), {target:{value:'Ceramic'}});
  expect(generate).toHaveProperty('disabled', false);
  fireEvent.click(generate);
  await waitFor(() => expect(startInspectedCustomerReport).toHaveBeenCalledExactlyOnceWith(
    'inputA', {pcb:'keep',housing:'Ceramic'}, destination, 'save',
  ));
});


it('requires a fresh choice after a direct overwrite conflict and preserves the checked rows', async () => {
  vi.mocked(supportsLocalCustomerSelection).mockReturnValue(true);
  vi.mocked(selectLocalCustomerSource).mockResolvedValue({...selection, local_save:true, decisions:{pcb:'keep'}});
  const destination = {id:'d1',path:'D:/Output/Customer.docx',exists:true};
  const refreshed = {...destination,id:'d2'};
  vi.mocked(previewCustomerDestination).mockResolvedValueOnce(destination).mockResolvedValueOnce(refreshed);
  vi.mocked(startInspectedCustomerReport)
    .mockRejectedValueOnce(Object.assign(new Error('Target changed'),{status:409}))
    .mockResolvedValueOnce({...completed,saved_path:refreshed.path});
  render(<CustomerReportDownload tools />);
  chooseLocal();
  const direct = await screen.findByRole('button', {name:'Overwrite without backup'});
  fireEvent.click(screen.getByRole('checkbox', {name:/Include Test PCB/}));
  fireEvent.click(direct);
  const refreshedDirect = await screen.findByRole('button', {name:'Overwrite without backup'});
  expect((await screen.findByRole('alert')).textContent).toContain('Choose a save option again');
  expect((screen.getByRole('checkbox') as HTMLInputElement).checked).toBe(false);
  expect(startInspectedCustomerReport).toHaveBeenCalledTimes(1);
  expect(startInspectedCustomerReport).toHaveBeenNthCalledWith(1, 'inputA', {pcb:'omit'}, destination, 'overwrite');
  fireEvent.click(refreshedDirect);
  await screen.findByRole('button', {name:refreshed.path});
  expect(startInspectedCustomerReport).toHaveBeenNthCalledWith(2, 'inputA', {pcb:'omit'}, refreshed, 'overwrite');
});

it('drops the old overwrite retry when the refreshed review is cancelled', async () => {
  vi.mocked(supportsLocalCustomerSelection).mockReturnValue(true);
  vi.mocked(selectLocalCustomerSource).mockResolvedValue({...selection, local_save:true, decisions:{pcb:'omit'}});
  const destination = {id:'d1',path:'D:/Output/Customer.docx',exists:true};
  vi.mocked(previewCustomerDestination).mockResolvedValueOnce(destination)
    .mockResolvedValueOnce({...destination,id:'d2'});
  vi.mocked(startInspectedCustomerReport)
    .mockRejectedValueOnce(new TypeError('Connection interrupted'))
    .mockRejectedValueOnce(Object.assign(new Error('Target changed'),{status:409}));
  render(<CustomerReportDownload tools />);
  chooseLocal();
  fireEvent.click(await screen.findByRole('button', {name:'Overwrite without backup'}));
  fireEvent.click(await screen.findByRole('button', {name:'Retry generation request'}));
  await screen.findByRole('button', {name:'Overwrite without backup'});
  fireEvent.click(screen.getByRole('button', {name:'Cancel'}));
  expect(startInspectedCustomerReport).toHaveBeenNthCalledWith(2, 'inputA', {pcb:'omit'}, destination, 'overwrite');
  expect(screen.queryByRole('button', {name:'Retry generation request'})).toBeNull();
  expect(screen.getByRole('button', {name:'Generate Customer Report'})).toHaveProperty('disabled', false);
  expect(discardCustomerInput).toHaveBeenCalledExactlyOnceWith('inputA');
});

it('keeps the saved link when a repeat native selection is cancelled', async () => {
  vi.mocked(supportsLocalCustomerSelection).mockReturnValue(true);
  vi.mocked(selectLocalCustomerSource)
    .mockResolvedValueOnce({...selection, local_save:true, decisions:{pcb:'omit'}})
    .mockResolvedValueOnce(null);
  const destination = {id:'d1',path:'D:/Output/Customer.docx',exists:false};
  vi.mocked(previewCustomerDestination).mockResolvedValue(destination);
  vi.mocked(startInspectedCustomerReport).mockResolvedValue({...completed,saved_path:destination.path});
  render(<CustomerReportDownload tools />);
  chooseLocal();
  const save = await screen.findByRole('button', {name:'Save'});
  await waitFor(() => expect(save).toHaveProperty('disabled', false));
  const archive = screen.getByRole('button', {name:'Keep old copy and replace'});
  expect(archive).toHaveProperty('disabled', true);
  expect(within(screen.getByRole('dialog')).getAllByRole('button')).toEqual([
    screen.getByRole('button', {name:'Cancel'}), save, archive,
  ]);
  fireEvent.click(save);
  const path = await screen.findByRole('button', {name:destination.path});
  chooseLocal();
  await waitFor(() => expect((path as HTMLButtonElement).disabled).toBe(false));
  expect(path.isConnected).toBe(true);
  expect(selectLocalCustomerSource).toHaveBeenCalledTimes(2);
  expect(previewCustomerDestination).toHaveBeenCalledTimes(1);
  expect(startInspectedCustomerReport).toHaveBeenCalledTimes(1);
});
