import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import * as chapters from '../../api/reportChapters';
import * as api from '../../api/reportAuthoringDelivery';
import type { ReportAuthoringState } from '../../api/reportAuthoring';
import { bindRuntime, invalidateRuntimeBinding } from '../../runtimeEnvironment';
import { DeliveryHistory } from './DeliveryScope';
import { ReportDelivery } from './ReportDelivery';
import { ReportCustomerCopy } from './ReportCustomerCopy';

vi.mock('../../api/reportAuthoringDelivery', () => ({ getReportDelivery: vi.fn(), reviewReportConsistency: vi.fn(), confirmReportRetainedContent: vi.fn(),
  saveReviewedReports: vi.fn(), resumeReviewedReportSave: vi.fn(), previewInterimDelivery: vi.fn(),
  previewReportConsistency: vi.fn(), getReportDeliveryHistory: vi.fn() }));
vi.mock('../../api/reportChapters', () => ({ getReportChapters: vi.fn(), saveWordChapter:vi.fn() }));
const state = { project_id: 'P1', revision: 7, sources: [], mappings: [], context: { steps: [] },
  outputs: [{ output_id: 'internal', file_name: 'Internal.docx', artifact: { sha256: 'a'.repeat(64) } }],
  customer_outputs: [{ output_id: 'customer', parent_output_id: 'internal', file_name: 'Customer.docx', artifact: { sha256: 'b'.repeat(64) } }],
} as unknown as ReportAuthoringState;

it('exposes a conflicting conclusion at internal consistency review before recommending a customer copy', async()=>{
  vi.mocked(api.previewReportConsistency).mockResolvedValue({can_save:false,preview_sha256:null,operation:null,
    issues:[{code:'conclusion_conflict',message:'Group A · Step 3 has no current result.'},
      {code:'conclusion_scope_changed',message:'Recheck the scope.'}]});
  const open=vi.fn();
  render(<ReportDelivery consistencyOnly projectId="P1" state={{...state,customer_outputs:[]}}
    disabled={false} onChanged={vi.fn()} chapterLinks={new Map([[2,open]])}/>);
  await screen.findByText('Group A · Step 3 has no current result.');
  expect(screen.queryByText(/Create the customer copy first/)).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Edit Conclusions'}));
  expect(open).toHaveBeenCalledOnce();
});

it('links changed project information to its editing location from release review', async () => {
  vi.mocked(api.getReportDelivery).mockResolvedValue({can_save:false,preview_sha256:null,operation:null,
    issues:[{code:'project_information_changed',message:'Project information changed.'}]});
  const open=vi.fn();
  render(<ReportDelivery projectId="P1" state={state} disabled={false} onChanged={vi.fn()} onOpenSection={open}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Review project information'}));
  expect(open).toHaveBeenCalledWith('project');
});

it('does not save on inspection, cancellation or download; exact pair requires explicit save', async () => {
  vi.mocked(api.getReportDelivery).mockResolvedValue({ can_save: true, issues: [], preview_sha256: 'c'.repeat(64),
    output_id: 'internal', output_sha256: 'a'.repeat(64), customer_output_id: 'customer', operation: null,
    workspace: { notice: 'History', files: [{ role: 'internal', file_name: 'Current.docx', destination: 'D:/Isolated/Report/Current.docx', replaces_existing: true, archive_required: true }] } });
  vi.mocked(api.saveReviewedReports).mockResolvedValue(state);
  render(<ReportDelivery projectId="P1" state={state} disabled={false} onChanged={vi.fn()} />);
  await screen.findByText('Delivery checks passed for the selected pair.');
  expect(api.saveReviewedReports).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Complete delivery' }));
  expect(screen.getByRole('dialog', { name: 'Confirm delivery' })).toBeTruthy();
  expect(screen.getByRole('dialog').textContent).toContain('D:/Isolated/Report/Current.docx');
  expect(screen.getByRole('dialog').textContent).toContain('does not submit or approve');
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Cancel' }));
  fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(api.saveReviewedReports).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Complete delivery' }));
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(api.saveReviewedReports).not.toHaveBeenCalled();
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Complete delivery' }));
  fireEvent.click(screen.getByRole('button', { name: 'Complete delivery' }));
  fireEvent.click(screen.getByRole('button', { name: 'Confirm delivery' }));
  await waitFor(() => expect(api.saveReviewedReports).toHaveBeenCalledWith('P1', {
    expected_revision: 7, output_id: 'internal', output_sha256: 'a'.repeat(64), customer_output_id: 'customer',
    preview_sha256: 'c'.repeat(64), confirmed_by: 'Lab User' }));
});

it('shows precise blockers instead of enabling save for a generated but unchecked copy', async () => {
  vi.mocked(api.getReportDelivery).mockResolvedValue({ can_save: false, issues: [{ code: 'coverage_incomplete', message: 'Group A evidence missing' }],
    preview_sha256: null, operation: null });
  render(<ReportDelivery projectId="P1" state={state} disabled={false} onChanged={vi.fn()} />);
  await screen.findByText('Group A evidence missing');
  expect(screen.queryByRole('button', { name: 'Complete delivery' })).toBeNull();
});

it('opens Interim Word layout links before the customer check passes', async () => {
  const row = {group_id:'g6', group_label:'6a', row_id:'r1', step_token:'2', test_item:'CR'};
  const preview = {can_save:false, issues:[{code:'coverage_incomplete', message:'The result is pending.'}],
    operation:null, customer_output_id:'customer', preview_sha256:'c'.repeat(64)};
  const previewFile = {role:'internal', file_name:'Internal_Interim_1.docx',
    preview_download_url:'/api/interim/internal', replaces_existing:false, archive_required:false};
  vi.mocked(api.getReportDelivery).mockClear().mockResolvedValue(preview);
  vi.mocked(api.previewInterimDelivery).mockResolvedValue({...preview,
    workspace:{notice:'Interim layout', files:[previewFile]}});
  bindRuntime({schema_version:1, environment:'development', instance_id:'qa', default_output_paths:{}});
  try {
    render(<ReportCustomerCopy projectId="P1" onChanged={vi.fn()} disabled={false} state={{
      ...state, context:{matrix_id:'matrix', dl_number:'DL', steps:[row]},
      customer_outputs:state.customer_outputs!.map(copy => ({...copy, status:'needs_review'})),
    }}/>);
    expect(screen.getByRole('button',{name:'Check customer copy'})).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Report type'), {target:{value:'interim'}});
    fireEvent.click(screen.getByLabelText('Group 6a'));
    expect((await screen.findByRole('link',{name:'Internal_Interim_1.docx'})).getAttribute('href')).toContain('/api/interim/internal');
    expect(screen.getByText(/Layout preview only/)).toBeTruthy();
    expect(api.getReportDelivery).not.toHaveBeenCalled();
    expect(screen.queryByRole('button',{name:'Complete delivery'})).toBeNull();
  } finally {
    invalidateRuntimeBinding();
  }
});

it('keeps delivery unavailable while revisiting the customer disclosure checks', async () => {
  vi.mocked(api.getReportDelivery).mockResolvedValue({can_save:true, issues:[], operation:null,
    customer_output_id:'customer', preview_sha256:'c'.repeat(64)});
  render(<ReportCustomerCopy projectId="P1" onChanged={vi.fn()} disabled={false} state={{
    ...state, customer_outputs:state.customer_outputs!.map(copy => ({...copy, status:'package_checked',
      audit:{passed:true, issues:[], sensitive_terms:[], forbidden_project_ids:[], reviewed_parts:{},
        disclosure_scope_confirmed:true}})),
  }}/>);
  await screen.findByRole('button',{name:'Complete delivery'});
  fireEvent.click(screen.getByRole('button',{name:'Review disclosure checks again'}));
  expect(screen.queryByRole('button',{name:'Complete delivery'})).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Discard review edits'}));
  expect(await screen.findByRole('button',{name:'Complete delivery'})).toBeTruthy();
});

it('does not present an earlier completed pair as the currently selected version', async () => {
  vi.mocked(api.getReportDelivery).mockResolvedValue({ can_save: false, issues: [{ code: 'customer_copy_required', message: 'Regenerate matching customer copy' }],
    preview_sha256: 'd'.repeat(64), operation_matches_current: false,
    operation: { operation_id: 'old', status: 'completed', output_id: 'previous', output_sha256: 'e'.repeat(64),
      customer_output_id: 'old-customer', customer_sha256: 'f'.repeat(64), items: [] } });
  render(<ReportDelivery projectId="P1" state={state} disabled={false} onChanged={vi.fn()} />);
  await screen.findByText('Earlier delivery records remain available. Check the current versions before delivery.');
  expect(screen.queryByText('The reviewed pair is recorded. Approval submission and issue are separate steps.')).toBeNull();
});

it('shows the verified saved pair without asking for a second save', async () => {
  vi.mocked(api.getReportDelivery).mockResolvedValue({ can_save: true, issues: [], preview_sha256: 'd'.repeat(64),
    customer_output_id: 'customer', operation_matches_current: true, operation: { operation_id: 'done', status: 'completed',
      items: [{ role: 'customer', file_name: 'Reviewed.docx', status: 'saved' }] } });
  render(<ReportDelivery projectId="P1" state={state} disabled={false} onChanged={vi.fn()} />);
  await screen.findByText('The reviewed pair is recorded. Approval submission and issue are separate steps.');
  expect(screen.getByText(/Reviewed.docx/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Complete delivery' })).toBeNull();
});

it('previews the exact interim steps and opens both recorded files independently of the working copy', async () => {
  bindRuntime({ schema_version: 1, environment: 'development', instance_id: 'qa', default_output_paths: {} });
  const row = { group_id: 'g6', group_label: '6a', row_id: 'r1', step_token: '2', test_item: 'CR' };
  const preview = { can_save: true, issues: [], operation: null, customer_output_id: 'customer', preview_sha256: 'c'.repeat(64) };
  vi.mocked(api.getReportDelivery).mockResolvedValue({ ...preview, can_save: false });
  vi.mocked(api.previewInterimDelivery).mockImplementation(async (_id, req) => ({ ...preview, can_save: req.delivery_scope.conclusions_checked,
    scope: { kind: 'interim', matrix_id: 'matrix', scope_id: 'safe-scope', steps: [row] }, revision_id: 'R0001' }));
  vi.mocked(api.getReportDeliveryHistory).mockResolvedValue([{ operation_id: 'done', status: 'completed', formal_release:true,
    scope: { kind: 'interim', matrix_id: 'matrix', scope_id: 'safe-scope', steps: [row] }, revision_id: 'R0001',
    items: [{ role: 'internal', file_name: 'Interim Internal.docx', status: 'committed', download_url: '/api/internal' },
      { role: 'customer', file_name: 'Interim Customer.docx', status: 'committed', download_url: '/api/customer' }] },
    {operation_id:'old-pair',status:'completed',formal_release:false,items:[]}]);
  render(<><ReportDelivery projectId="P1" state={{ ...state, context: { matrix_id: 'matrix', dl_number: 'DL', steps: [row] } }}
    disabled={false} onChanged={vi.fn()} /><DeliveryHistory projectId="P1" revision={7} /></>);
  fireEvent.change(screen.getByLabelText('Report type'), { target: { value: 'interim' } });
  fireEvent.click(screen.getByLabelText('Group 6a'));
  fireEvent.click(await screen.findByRole('button',{name:'Confirm both conclusions'}));
  fireEvent.click(await screen.findByRole('button', { name: 'Complete delivery' }));
  expect(screen.getByRole('dialog').textContent).toContain('R0001');
  expect(screen.getByRole('dialog').textContent).toContain('Step 2');
  fireEvent.click(screen.getByRole('button', { name: 'Confirm delivery' }));
  expect(api.saveReviewedReports).toHaveBeenCalledWith('P1', expect.objectContaining({ delivery_scope: {
    matrix_id: 'matrix', steps: [{ group_id: 'g6', row_id: 'r1', step_token: '2' }], conclusions_checked: true } }));
  fireEvent.click(screen.getByText('Delivery history'));
  expect((await screen.findByRole('link', { name: 'Interim Internal.docx' })).getAttribute('href')).toBe('/api/internal?connlab_instance=qa&connlab_environment=development');
  expect(screen.getByRole('heading',{name:'Issued Interim report R0001'})).toBeTruthy();
  expect(screen.getByRole('heading',{name:'Recorded delivery'})).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Interim Customer.docx' }).getAttribute('href')).toBe('/api/customer?connlab_instance=qa&connlab_environment=development');
  invalidateRuntimeBinding();
});

it('locates mandatory fixes and records only equivalent wording with all reasons after explicit confirmation', async () => {
  const open = vi.fn(), changed = vi.fn();
  const item = {chapter:5,current:'Word method',proposed:'Current method',reason:'',blocking:false};
  vi.mocked(api.getReportDelivery).mockResolvedValue({can_save:false,issues:[{code:'report_consistency',message:'Check differences'}],
    preview_sha256:null,operation:null,customer_output_id:'customer',consistency:{
      sha256:'comparison',notices:['Check the custom table in Word.'],items:[
        {...item,id:'required',chapter:6,label:'Missing result',blocking:true},
        {...item,id:'method',label:'Test method'},
        {...item,id:'limit',label:'Limit',reason:'Equivalent units'},
      ],
    }});
  vi.mocked(api.reviewReportConsistency).mockRejectedValueOnce(new Error('Preview changed. Refresh checks.')).mockResolvedValue({...state,revision:8});
  render(<ReportDelivery projectId="P1" state={state} disabled={false} onChanged={changed} chapterLinks={new Map([[6,open]])} />);
  await screen.findByText('Check the custom table in Word.');
  fireEvent.click(screen.getByRole('button',{name:'Open Chapter 6'}));
  expect(open).toHaveBeenCalled();
  expect(screen.queryByLabelText('Reason for keeping Missing result')).toBeNull();
  const record = screen.getByRole('button',{name:'Record consistency review'});
  fireEvent.change(screen.getByLabelText('Reason for keeping Test method'),{target:{value:'Same test, alternate name'}});
  expect(record).toHaveProperty('disabled',true);
  fireEvent.click(screen.getByLabelText(/I confirm the retained wording is equivalent/));
  fireEvent.click(record);
  await screen.findByText('Preview changed. Refresh checks.');
  expect(changed).not.toHaveBeenCalled();
  fireEvent.click(record);
  await waitFor(() => expect(changed).toHaveBeenCalled());
  expect(api.reviewReportConsistency).toHaveBeenLastCalledWith('P1',{
    expected_revision:7,output_id:'internal',output_sha256:'a'.repeat(64),customer_output_id:'customer',
    consistency_sha256:'comparison',decisions:[{id:'method',reason:'Same test, alternate name'},{id:'limit',reason:'Equivalent units'}],
  });
  expect(screen.queryByRole('button',{name:'Complete delivery'})).toBeNull();
});

it('locates unfilled Purpose fields and asks for the verified source of a conflicting specification', async () => {
  const open = vi.fn();
  vi.mocked(api.previewReportConsistency).mockResolvedValue({can_save:false,issues:[],
    preview_sha256:null,operation:null,consistency:{sha256:'comparison',items:[
      {id:'unfilled-1',chapter:1,label:'Incomplete Purpose',current:'{{specification}}',proposed:'',blocking:true,reason:''},
      {id:'specification-basis',chapter:1,label:'Test basis',current:'Check B24.',proposed:'Check the original document.',blocking:false,reason:''},
    ]}});
  render(<ReportDelivery consistencyOnly projectId="P1" state={state} disabled={false} onChanged={vi.fn()}
    chapterLinks={new Map([[1,open]])} />);
  fireEvent.click(await screen.findByRole('button',{name:'Open Chapter 1'}));
  expect(open).toHaveBeenCalled();
  expect(screen.getByText('Reference information').parentElement?.textContent).toContain('Check the original document.');
  expect(screen.queryByText('Expected')).toBeNull();
  expect(screen.queryByLabelText('Reason for keeping Incomplete Purpose')).toBeNull();
  const record = screen.getByRole('button',{name:'Record consistency review'});
  const reason = 'GS-12-1941 Rev B, source sheet §2, coding error in Basic Information.';
  fireEvent.change(screen.getByLabelText('Applicable specification, source and reason'),{target:{value:reason}});
  expect(record).toHaveProperty('disabled',true);
  fireEvent.click(screen.getByLabelText(/I checked the original documents and verified the applicable specification/));
  fireEvent.click(record);
  await waitFor(()=>expect(api.reviewReportConsistency).toHaveBeenLastCalledWith('P1',
    expect.objectContaining({decisions:[{id:'specification-basis',reason}]})));
  expect(screen.queryByRole('button',{name:'Complete delivery'})).toBeNull();
});

it('records interim scope before customer generation and directs verification to release and Section 6', async () => {
  const step = {group_id:'g',group_label:'A',row_id:'r',step_token:'2',test_item:'Force'};
  const preview:api.ReportDeliveryPreview = {can_save:false,operation:null,preview_sha256:null,
    issues:[{code:'conclusion_scope_changed',message:'Recheck conclusions for this scope.'}],
    consistency:{sha256:'interim',items:[{id:'condition',chapter:5,label:'Condition',current:'Room',
      proposed:'Ambient',reason:'',blocking:false}]}};
  vi.mocked(api.previewReportConsistency).mockResolvedValue(preview);
  vi.mocked(api.reviewReportConsistency).mockResolvedValue({...state,revision:8});
  const open = vi.fn();
  render(<ReportDelivery consistencyOnly state={{...state,customer_outputs:[],context:{matrix_id:'M',dl_number:'DL',steps:[step]}}}
    projectId="P1" disabled={false} onChanged={vi.fn()} chapterLinks={new Map([[2,vi.fn()],[6,open]])} />);
  fireEvent.change(screen.getByLabelText('Report type'),{target:{value:'interim'}});
  fireEvent.click(screen.getByLabelText('Group A'));
  await screen.findByText(/Check customer report.*Review for release/);
  expect(screen.queryByText('Recheck conclusions for this scope.')).toBeNull();
  expect(api.previewReportConsistency).toHaveBeenLastCalledWith('P1',{
    expected_revision:7,output_id:'internal',output_sha256:'a'.repeat(64),
    delivery_scope:{matrix_id:'M',steps:[{group_id:'g',row_id:'r',step_token:'2'}],conclusions_checked:false},
  });
  expect(screen.queryByText(/I checked both Word files/)).toBeNull();
  expect(screen.queryByRole('button',{name:'Review Chapter 2 conclusions'})).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'View results'}));
  expect(open).toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('Reason for keeping Condition'),{target:{value:'Same controlled room'}});
  fireEvent.click(screen.getByLabelText(/I confirm the retained wording is equivalent/));
  fireEvent.click(screen.getByRole('button',{name:'Record consistency review'}));
  await waitFor(() => expect(api.reviewReportConsistency).toHaveBeenLastCalledWith('P1',{
    expected_revision:7,output_id:'internal',output_sha256:'a'.repeat(64),consistency_sha256:'interim',
    delivery_scope:{matrix_id:'M',steps:[{group_id:'g',row_id:'r',step_token:'2'}],conclusions_checked:false},
    decisions:[{id:'condition',reason:'Same controlled room'}],
  }));
});


it('keeps conclusion verification behind the customer disclosure check',async()=>{
  vi.mocked(api.previewReportConsistency).mockResolvedValue({can_save:false,preview_sha256:null,operation:null,
    issues:[{code:'conclusion_scope_changed',message:'Confirm Chapter 2.'}]});
  render(<ReportDelivery projectId="P1" state={state} disabled={false} onChanged={vi.fn()}
    chapterLinks={new Map([[2,vi.fn()]])} canConfirmDelivery={false}/>);
  await screen.findByText(/Check customer report.*Review for release/);
  expect(screen.queryByText('Confirm Chapter 2.')).toBeNull();
  expect(screen.queryByRole('button',{name:/Confirm conclusion|Review Chapter 2/})).toBeNull();
});

it('reviews the saved Word conclusion once at release and preserves the selected evidence after a retry', async () => {
  const step = {group_id:'g',row_id:'r',step_token:'4',group_label:'A',test_item:'Force'};
  const sources = [{source_id:'template',role:'layout_reference',file_name:'Old.docx'},
    {source_id:'test',role:'evidence',file_name:'Measurements.pdf'}] as ReportAuthoringState['sources'];
  const current = {...state,sources,context:{...state.context,steps:[step]}};
  const changed = vi.fn();
  vi.mocked(api.getReportDelivery).mockResolvedValue({can_save:false,preview_sha256:null,operation:null,
    issues:[{code:'conclusion_scope_changed',message:'Confirm Chapter 2.'}]});
  vi.mocked(chapters.getReportChapters).mockResolvedValue({output_id:'internal',revision:7,chapters:[
    {id:'c2',number:2,title:'Conclusions',blocks:[{id:'b',kind:'paragraph',text:'The samples met the specified requirements.',editable:true}],
      review:{status:'stale',source_ids:['template'],note:'',scope:[]}}]});
  vi.mocked(chapters.saveWordChapter).mockRejectedValueOnce(new Error('Verify the result for Group A / Step 4.'))
    .mockResolvedValueOnce({...current,revision:8});
  render(<ReportDelivery projectId="P1" state={current} disabled={false} onChanged={changed}/>);
  expect(await screen.findByText('The samples met the specified requirements.')).toBeTruthy();
  fireEvent.click(screen.getByText('Supporting source reports'));
  expect(screen.queryByText('Old.docx')).toBeNull();
  fireEvent.click(screen.getByLabelText('Measurements.pdf'));
  fireEvent.change(screen.getByLabelText('Evidence scope and exceptions'),{target:{value:'A / 4'}});
  fireEvent.click(screen.getByRole('button',{name:'Confirm conclusion'}));
  await screen.findByText('Verify the result for Group A / Step 4.');
  expect(changed).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Confirm conclusion'}));
  await waitFor(()=>expect(changed).toHaveBeenCalledWith(expect.objectContaining({revision:8})));
  expect(chapters.saveWordChapter).toHaveBeenLastCalledWith('P1','internal',7,'c2',[],
    {scope:[{group_id:'g',row_id:'r',step_token:'4'}],source_ids:['test'],note:'A / 4'});
});

it('removes a previously actionable release review when this output becomes protected',async()=>{
  const reviewed={can_save:false,preview_sha256:null,operation:null,
    issues:[{code:'coverage_incomplete',message:'Group A pending review'}]};
  vi.mocked(api.getReportDelivery).mockResolvedValue(reviewed);
  const props={projectId:'P1',state,disabled:false,onChanged:vi.fn()};
  const view=render(<ReportDelivery {...props}/>);
  await screen.findByText('Group A pending review');
  const locked={...state,live:{status:'current' as const,protected:true,issued:true,message:'',versions:[],legacy_purpose:'',file_name:'Internal.docx'}};
  view.rerender(<ReportDelivery {...props} state={locked}/>);
  expect(screen.queryByText('Group A pending review')).toBeNull();
  expect(screen.getByText(/Issued · Protected/)).toBeTruthy();
});
