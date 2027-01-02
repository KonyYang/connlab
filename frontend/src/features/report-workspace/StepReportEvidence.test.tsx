import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { ReportAuthoringState } from '../../api/reportAuthoring';
import { afterEach, expect, it, vi } from 'vitest';
import { getReportCoverage, type ReportCoverage } from '../../api/reportAuthoringBatch';
import '../../api/runtime.testHelpers';
import { ReportGroupSteps } from './ReportGroupSteps';
import { readStepLink,stepQuery } from './stepLink';

vi.mock('../../api/reportAuthoringBatch', () => ({ getReportCoverage: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); });
const step = {projectId:'P1', matrix:'M1', group:'g', row:'r', token:'2(a)'};
const state={project_id:'P1',revision:1,context:{matrix_id:'M1'},sources:[]} as unknown as ReportAuthoringState;
const row = {group_id:'g', row_id:'r', step_token:'2(a)', group_label:'Ab', test_item:'Retention',
  status:'needs_review' as const, reasons:['Confirm hold duration.'], result_ids:['held'], usable_result_ids:['held'], applied_result_ids:[]};
const coverage: ReportCoverage = {matrix_id:'M1', has_confirmed_matrix:true, complete:false, pending_mappings:[], counts:{},
  rows:[{...row, row_id:'other', step_token:'2', reasons:['Other step only.']}, row]};

it('opens exactly the selected evidence, keeping suffix and distinguishing evidence from use in the report', async () => {
  vi.mocked(getReportCoverage).mockResolvedValue(coverage);
  render(<ReportGroupSteps inline projectId="P1" step={step} state={state} />);
  expect(await screen.findByText('Confirm hold duration.')).toBeTruthy();
  expect(screen.queryByText('Other step only.')).toBeNull();
  expect(screen.getByText('Not used in the current report')).toBeTruthy();
  expect(screen.queryByRole('link')).toBeNull();
});

it('distinguishes the two direct destinations and refuses ambiguous panel links',()=>{
  for (const panel of ['details','sources'] as const) {
    const link={...step,panel,basis:true,retest:'round-2'};
    const search=stepQuery(link).toString();
    expect(readStepLink('P1',search)).toEqual(link);
    expect(readStepLink('P1',search+'&panel=details')).toBeNull();
  }
});

it('omits empty evidence for an ordinary step and still exposes a pending mapping',async()=>{
  const empty={...row,status:'missing' as const,reasons:['No confirmed result is retained for this Matrix step.'],
    result_ids:[],usable_result_ids:[]};
  vi.mocked(getReportCoverage).mockResolvedValue({...coverage,rows:[empty]});
  const view=render(<ReportGroupSteps inline projectId="P1" step={step} state={state}/>);
  await act(async()=>{});
  expect(view.container.textContent).toBe('');
  vi.mocked(getReportCoverage).mockResolvedValue({...coverage,rows:[empty],pending_mappings:[
    {...empty,status:'pending',matrix_id:'M1',mapping_id:'m',label:'Raw sheet',reason:'Select stage',
      kind:'cr',source_id:'s',source_locator:'A',sample_ids:[],value:'',confirmed_by:'',confirmed_at:''}]});
  view.rerender(<ReportGroupSteps inline projectId="P1" step={step} state={{...state,revision:2}}/>);
  expect(await screen.findByText(/Pending mapping: Raw sheet/)).toBeTruthy();
  expect(screen.queryByText(/No confirmed/)).toBeNull();
});

it('does not call a read failure missing evidence; retry checks the Matrix version', async () => {
  vi.mocked(getReportCoverage).mockRejectedValueOnce(new Error('Storage offline')).mockResolvedValue({...coverage, matrix_id:'old'});
  render(<ReportGroupSteps inline projectId="P1" step={step} state={state} />);
  expect((await screen.findByRole('alert')).textContent).toContain('Storage offline');
  fireEvent.click(screen.getByRole('button', {name:'Retry step results'}));
  expect(await screen.findByText(/Matrix changed/)).toBeTruthy();
  expect(screen.queryByRole('link')).toBeNull();
});

it('ignores a late read from a previous project and displays the exact source at the report destination', async () => {
  let finish: (data: ReportCoverage) => void = () => {};
  vi.mocked(getReportCoverage).mockReturnValueOnce(new Promise(resolve => { finish = resolve; }))
    .mockResolvedValue({...coverage, rows:[{...row, applied_result_ids:['held']}]});
  const view = render(<ReportGroupSteps inline projectId="P0" state={{...state,project_id:"P0"}} step={{...step,projectId:"P0"}} />);
  const report = {project_id:'P1', revision:1, context:{matrix_id:'M1'}, sources:[{source_id:'s',file_name:'Retention.csv'}],
    results:[{result_id:'held',source_id:'s',data:{sheet_name:'Readings'}}]} as ReportAuthoringState;
  view.rerender(<ReportGroupSteps inline projectId="P1" step={step} state={report} />);
  expect(await screen.findByText('Retention.csv / Readings — used in report')).toBeTruthy();
  await act(async () => finish({...coverage,matrix_id:'old'}));
  expect(screen.getByText('Ab / 2(a): Retention')).toBeTruthy();
  expect(screen.queryByRole('link')).toBeNull();
});
