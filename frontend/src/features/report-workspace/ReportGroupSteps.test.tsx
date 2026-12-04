import '../../api/runtime.testHelpers';
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { getReportCoverage, type ReportCoverage } from '../../api/reportAuthoringBatch';
import type { ReportAuthoringState } from '../../api/reportAuthoring';
import { ReportGroupSteps } from './ReportGroupSteps';
import { StepReportEvidence } from './StepReportEvidence';
import { requestJson } from '../../api/client';
vi.mock('../../api/client', () => ({requestJson: vi.fn()}));

vi.mock('../../api/reportAuthoringBatch', () => ({ getReportCoverage: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); });
const state: ReportAuthoringState = {project_id:'P', revision:7, sources:[], base_source_id:null, outputs:[], mappings:[],
  context:{dl_number:'DL-001',matrix_id:'M',steps:[]}};
const step = {projectId:'P', matrix:'M', group:'g3', row:'force', token:'5'};
const row: ReportCoverage['rows'][number] = {
  group_id:'g3', row_id:'force', group_label:'Group 3', step_token:'5', test_item:'Mating / unmating force',
  status:'needs_review', reasons:['Review the changed Word value.'], result_ids:['in','out'],
  usable_result_ids:['in','out'], applied_result_ids:['in'],
  word_differences:[{result_id:'out', direction:'unmating', expected:'8.6 kgf',actual:'8.2 kgf',source_cell:'MF_UMF!O8'}]
};
const data: ReportCoverage = {has_confirmed_matrix:true, matrix_id:'M', complete:false, counts:{}, pending_mappings:[],
  rows:[row, {...row, step_token:'8', status:'ready', reasons:[], word_differences:[], applied_result_ids:['in','out']}]};

it('opens a Workbench link at its exact Group and Step and shares the component-level Word differences', async () => {
  vi.mocked(getReportCoverage).mockResolvedValue(data);
  const view = render(<StepReportEvidence projectId="P" step={step} />);
  const expected = (await screen.findByText(/MF_UMF!O8/)).textContent;
  const target = screen.getByRole('link') as HTMLAnchorElement;
  expect(new URL(target.href).searchParams.get('step')).toEqual('5');
  view.unmount();
  render(<ReportGroupSteps projectId="P" state={state} step={step} />);
  const detail = await screen.findByRole('region', { name:'Selected step report evidence' });
  expect(within(detail).getByText(/MF_UMF!O8/).textContent).toBe(expected);
  expect(detail.closest('details')?.open).toBe(true);
  expect(within(detail).getByText(/1 of 2/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', {name:/Step 8/}));
  expect(screen.getByText(/Used in the current report: 2 of 2/)).toBeTruthy();
  expect(screen.queryByText(/MF_UMF!O8/)).toBeNull();
  expect(getReportCoverage).toHaveBeenCalledTimes(2);
});

it('does not attribute evidence from an obsolete Matrix to the current report', async () => {
  vi.mocked(getReportCoverage).mockResolvedValue({...data, matrix_id:'previous'});
  render(<ReportGroupSteps projectId="P" state={state} step={step} />);
  expect((await screen.findByRole('alert')).textContent).toContain('Matrix changed');
  expect(screen.queryByText(/MF_UMF!O8/)).toBeNull();
});

it('keeps the individual measurements in view while resolving a manually changed Word verdict', async () => {
  const currentReport = {...state,outputs:[{output_id:'w',base_source_id:'b',file_name:'report.docx',status:'ready',
    operation:'prepare_base',issues:[],download_url:'',artifact:{sha256:'hash'}}]};
  const next = {...currentReport,revision:8};
  const changed = vi.fn();
  vi.mocked(requestJson).mockResolvedValue(next);
  vi.mocked(getReportCoverage).mockResolvedValue({...data,rows:[{...row,applied_result_ids:['in','out'],
    word_differences:[{result_id:'verdict-1',direction:'verdict',expected:'Pass',actual:'Fail',source_cell:'Group 3 / Step 5 / Comment'}]}]});
  render(<ReportGroupSteps projectId="P" state={currentReport} step={step} onChanged={changed} />);
  const keep = await screen.findByRole('button',{name:'Keep Word verdict (Fail)'});
  expect(screen.getByText('Used in the current report: 2 of 2')).toBeTruthy();
  fireEvent.click(keep);
  await waitFor(() => expect(changed).toHaveBeenCalledWith(next));
  expect(requestJson).toHaveBeenCalledWith('/api/projects/P/report-workspace/authoring/word-reconciliation/keep',
    {method:'POST',body:JSON.stringify({expected_revision:7,expected_sha256:'hash',result_id:'verdict-1',actual:'Fail'})});
});

it('counts effective evidence by component, identifies stale sources and opens the exact pending result', async () => {
  const locate = vi.fn();
  vi.mocked(getReportCoverage).mockResolvedValue({...data,rows:[{...row,applied_result_ids:['in','out'],evidence:[
    {result_id:'in',component:'Mating',source:'Force.xlsx',locator:'Force!B2',outcome:'Pass',status:'applied',reason:''},
    {result_id:'out',component:'Unmating',source:'Force.xlsx',locator:'Force!C2',outcome:'Pass',status:'available',reason:''},
    {result_id:'old',component:'Legacy',source:'Previous.xlsx',locator:'Old!D2',outcome:'Fail',status:'stale',reason:'Source changed'},
  ]}]});
  render(<ReportGroupSteps projectId="P" state={{...state,results:[{result_id:'out',data:{}}] as ReportAuthoringState['results']}}
    step={step} onLocate={locate} />);
  await screen.findByText(/1 in Word · 1 pending · 1 stale/);
  expect(screen.getByText('Force!C2')).toBeTruthy();
  expect(screen.getByText('Source changed')).toBeTruthy();
  expect(screen.queryByText(/Used in the current report: 2/)).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Open Unmating result'}));
  expect(locate).toHaveBeenCalledWith('results','out');
});

it('resumes the selected step but gives an explicit Matrix destination priority',async()=>{
  vi.mocked(getReportCoverage).mockResolvedValue(data);
  const page=render(<ReportGroupSteps projectId="P" state={state}/>);
  fireEvent.click(await screen.findByText(/Group 3 · 2 steps/));
  fireEvent.click(screen.getByRole('button',{name:/Step 8/}));
  page.unmount();
  const reopened=render(<ReportGroupSteps projectId="P" state={state}/>);
  expect(await screen.findByRole('button',{name:/Step 8/,expanded:true})).toBeTruthy();
  reopened.unmount();
  render(<ReportGroupSteps projectId="P" state={state} step={step}/>);
  expect(await screen.findByRole('button',{name:/Step 5/,expanded:true})).toBeTruthy();
});
