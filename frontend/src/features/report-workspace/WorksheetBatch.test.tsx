import {act, cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import {
  getWorksheet, getWorksheetDrafts, getWorksheetWord, submitWorksheetBatch, retryWorksheetSnapshot, saveWorksheetDraft,
  type WorksheetBatch, type WorksheetBatchResult, type WorksheetDraft,
} from '../../api/resultsWorksheet';
import ResultsWorksheet from './ResultsWorksheet';

vi.mock('../../api/resultsWorksheet',() => ({
  checkWorksheet: async (...args:Parameters<typeof import('../../api/resultsWorksheet').checkWorksheet>) =>
    (await import('./worksheetCheck.testHelpers')).checkedRead(...args),
  getWorksheetDrafts:vi.fn(), getWorksheet:vi.fn(), getWorksheetWord:vi.fn(),
  submitWorksheetBatch:vi.fn(), retryWorksheetSnapshot:vi.fn(), saveWorksheetDraft:vi.fn(),
}));
vi.mock('../../currentUser',()=>({
  useCurrentProfile:()=>({profile:{display_name:'Cheng'},loaded:true,busy:false,error:null}),
  refreshCurrentProfile:vi.fn(),
}));

const project={project_id:'P',matrix_id:'M'};
const step={row_id:'row',token:'1',test:'Visual',qualitative:true,description:'Initial visual',requirement:'No damage',
  phase:'Initial',samples:'3+3',sample_note:'Separate allocations',category:'Visual',condition:'Before test',normal_result:'No damage'};
const final={...step,token:'3(a)',phase:'Final',description:'Final visual',condition:'After test'};
const specialist={...step,row_id:'resistance',token:'2',test:'LLCR',qualitative:false,category:'',normal_result:''};
const plan={...project,revision:1,groups:['Aa','Ab'].map(label=>({label,id:label,rows:[step,specialist,final]}))};
const draft:WorksheetDraft={group_id:'Aa',row_id:'row',step_token:'1',basis:'none',version:2,base_comment:'',
  base_result:'',decision:null,result:'Manual',comment:'Pending',observation:'Manual',observation_mode:'result'};
const docs={...project,editable:true,reason:'',review_token:'rt',rows:[]};
const target={projectId:'P',matrix:'M',group:'Aa',row:'row',token:'1'};
const open=(onPendingChange=vi.fn())=>render(<ResultsWorksheet projectId="P" target={target} onPendingChange={onPendingChange}/>);
const button=(name:string)=>screen.getByRole('button',{name}) as HTMLButtonElement;
const click=(name:string)=>fireEvent.click(button(name));
const response=({rows,batch_id,action,confirmed_by}:WorksheetBatch):WorksheetBatchResult=>({
  batch_id,skipped:[],rows:rows.map(row=>({...row,version:row.expected_version+1,batch_id,
    ...(action==='remove'?{result:'',comment:'',observation:''}:{}),
    suggestion_id:action==='suggest'?batch_id:undefined,
    decision:action==='confirm'?{outcome:'pass',confirmed_by:confirmed_by!,confirmed_at:'2026-12-16T12:00:00Z'}:null})),
});
const api=vi.mocked(submitWorksheetBatch);
beforeEach(()=>{
  vi.resetAllMocks();
  vi.mocked(getWorksheet).mockResolvedValue(plan);
  vi.mocked(getWorksheetDrafts).mockResolvedValue(docs);
  vi.mocked(getWorksheetWord).mockResolvedValue({...project,status:'none',basis:'none',groups:[],file_name:'',notice:''});
  api.mockImplementation(async(_,request)=>response(request));
});
afterEach(cleanup);

it('does not prepare over an empty independent observation in a different group',async()=>{
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...docs,rows:[
    {...draft,group_id:'Ab',result:'',comment:'',observation:'',observation_mode:'separate'},
  ]});
  open();
  await screen.findByText('Fill normal results');
  click('Fill normal results');
  click('All groups');
  click('Fill 3 drafts');
  await waitFor(()=>expect(api).toHaveBeenCalledTimes(1));
  expect(api.mock.calls[0][1].rows.some(r=>r.group_id==='Ab' && r.step_token==='1')).toBe(false);
});

it('fills the chosen scope once, locks while sending and signs the exact untouched suggestions once',async()=>{
  let finish!:()=>void;
  api.mockImplementationOnce((_,request)=>new Promise(resolve=>{finish=()=>resolve(response(request));}));
  const pending=vi.fn();
  open(pending);
  await screen.findByText('Fill normal results');
  click('Fill normal results');
  expect(button('Fill 2 drafts').disabled).toBe(false);
  click('All groups');
  expect(screen.getByText('4 selected')).toBeTruthy();
  expect(screen.getByText('2 excluded')).toBeTruthy();
  fireEvent.click(screen.getByText('Review steps'));
  expect((await screen.findAllByText(/3\+3/)).length).toBeGreaterThan(0);
  expect(screen.getByText('Aa · Separate allocations')).toBeTruthy();
  expect((await screen.findAllByText(/Before test/)).length).toBeGreaterThan(0);
  click('Exclude Ab · 3(a)');
  expect(api).not.toHaveBeenCalled();
  click('Fill 3 drafts');
  expect(pending).toHaveBeenLastCalledWith(true);
  expect((screen.getByRole('textbox',{name:'Step 1 Result'}) as HTMLTextAreaElement).disabled).toBe(true);
  await act(async()=>finish());
  expect(api.mock.calls[0][1].action).toBe('suggest');
  expect(api.mock.calls[0][1].rows.map(row=>[row.group_id,row.step_token,row.result,row.comment,row.observation]))
    .toEqual([['Aa','1','No damage','Pass','No damage'],['Aa','3(a)','No damage','Pass','No damage'],['Ab','1','No damage','Pass','No damage']]);
  expect(screen.queryByText(/Decision · Pass/)).toBeNull();
  expect(screen.getByText('Cheng')).toBeTruthy();
  // A second click at the fill button's coordinates cannot sign the new drafts.
  click('Confirm 3 results');
  expect(api).toHaveBeenCalledTimes(1);
  await waitFor(()=>expect(button('Confirm 3 results').disabled).toBe(false));
  click('Confirm 3 results');
  await screen.findByText('3 results confirmed');
  expect(api).toHaveBeenCalledTimes(2);
  expect(api.mock.calls[1][1]).toMatchObject({action:'confirm',confirmed_by:'Cheng',rows:[
    {group_id:'Aa',step_token:'1',expected_version:1},{group_id:'Aa',step_token:'3(a)',expected_version:1},
    {group_id:'Ab',step_token:'1',expected_version:1}]});
  expect(pending).toHaveBeenLastCalledWith(false);
  vi.mocked(saveWorksheetDraft).mockImplementation(async (_,req)=>({...req,version:req.expected_version+1,decision:null}));
  fireEvent.change(screen.getByRole('textbox',{name:'Step 1 Result'}),{target:{value:'A damaged terminal'}});
  await screen.findByText('Draft saved');
  expect(screen.queryByText('3 results confirmed')).toBeNull();
});

it('keeps an explicitly chosen Pass in the report body on a later result edit without signing',async()=>{
  api.mockImplementationOnce(async(_,request)=>{
    const saved=response(request);
    return {...saved,rows:saved.rows.map(row=>({...row,body_fields:{result:'set',comment:'set'}}))};
  });
  open();
  fireEvent.click(await screen.findByText('Fill normal results'));
  click('Fill 2 drafts');
  await screen.findByText('Review Pass drafts');
  click('Close batch');
  fireEvent.change(screen.getByRole('textbox',{name:'Step 1 Result'}),{target:{value:'No dertriment'}});
  expect(screen.getByRole('textbox',{name:'Step 1 Comment'})).toHaveProperty('value','Pass');
  expect(api).toHaveBeenCalledTimes(1);
  expect(api.mock.calls[0][1].action).toBe('suggest');
  expect(screen.queryByText(/Decision · Pass/)).toBeNull();
});

it('keeps manual input, professional evidence and other batches out of a filtered review and undo',async()=>{
  const previous={...draft,group_id:'Ab',result:'No damage',comment:'Pass',observation:'No damage',suggestion_id:'old'};
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...docs,rows:[draft,previous],
    blocked:[{group_id:'Ab',row_id:'row',step_token:'3(a)'}]});
  open();
  await screen.findByDisplayValue('Manual');
  click('Fill normal results');
  click('Choose groups');
  fireEvent.click(screen.getByRole('checkbox',{name:'Include group Ab'}));
  fireEvent.change(screen.getByLabelText('Test phase'),{target:{value:'Initial'}});
  expect(button('Fill 0 drafts').disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Test phase'),{target:{value:'Final'}});
  click('Fill 1 draft');
  await screen.findByText('Confirm 1 result');
  click('Undo suggestions');
  await waitFor(()=>expect(api).toHaveBeenCalledTimes(2));
  const remove=api.mock.calls[1][1];
  expect(remove.action).toBe('remove');
  expect(remove.rows).toMatchObject([{group_id:'Aa',step_token:'3(a)',expected_version:1}]);
  expect(screen.getByDisplayValue('Manual')).toBeTruthy();
});

it('reopens generated drafts, clears excluded suggestions and preserves another group for review',async()=>{
  const suggested={...draft,result:'No damage',comment:'Pass',observation:'No damage',suggestion_id:'old'};
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...docs,rows:[suggested,{...suggested,group_id:'Ab'}]});
  open();
  await screen.findByText('Review suggestions');
  click('Review suggestions');
  fireEvent.click(screen.getByText('Review steps'));
  fireEvent.click(await screen.findByRole('button',{name:'Exclude Aa · 1'}));
  await screen.findByText('Confirm 1 result');
  expect(api.mock.calls[0][1]).toMatchObject({action:'remove',rows:[{group_id:'Aa',step_token:'1'}]});
  click('Confirm 1 result');
  await screen.findByText('1 result confirmed');
  expect(api.mock.calls[1][1]).toMatchObject({action:'confirm',rows:[{group_id:'Ab',step_token:'1'}]});
});

it('reviews only explicitly filled and already written Word pairs without enabling bulk overwrite or removal',async()=>{
  const filled={...draft,basis:'word',suggestion_id:'batch',body_written:true,result:'No damage',comment:'Pass',
    base_result:'No damage',base_comment:'Pass',observation:'No damage',body_fields:{result:'set',comment:'set'}};
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...docs,rows:[filled,{...filled,group_id:'Ab',body_written:false}]});
  vi.mocked(getWorksheetWord).mockResolvedValue({...project,basis:'word',status:'current',notice:'',file_name:'A.docx',
    groups:plan.groups.map(g=>({label:g.label,headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:g.rows.map(r=>[r.token,r.test,r.requirement,r.description,...(r.token==='1'?['No damage','Pass']:['',''])])}))});
  open();
  fireEvent.click(await screen.findByText('Fill normal results'));
  expect(screen.getByText('1 selected')).toBeTruthy();
  click('Close batch');
  click('Review suggestions');
  expect(screen.getByText('1 selected')).toBeTruthy();
  expect(screen.queryByText('Undo suggestions')).toBeNull();
  click('Confirm 1 result');
  await screen.findByText('1 result confirmed');
  expect(api.mock.calls[0][1]).toMatchObject({action:'confirm',rows:[
    {group_id:'Aa',step_token:'1',base_result:'No damage',base_comment:'Pass',expected_version:2},
  ]});
});

it('keeps an ambiguous response locked, retries the identical scope and restores a failed snapshot alone',async()=>{
  api.mockRejectedValueOnce(new Error('Lost response'))
    .mockImplementationOnce(async(_,request)=>({...response(request),snapshot_failed:true}));
  vi.mocked(retryWorksheetSnapshot).mockResolvedValue({snapshot_failed:false});
  open();
  fireEvent.click(await screen.findByText('Fill normal results'));
  click('Fill 2 drafts');
  await screen.findByText('Retry batch');
  expect(button('Recheck project').disabled).toBe(false);
  expect(button('Fill 2 drafts').disabled).toBe(true);
  expect(screen.getByRole('textbox',{name:'Step 1 Result'})).toHaveProperty('disabled',true);
  click('Retry batch');
  await screen.findByText('Retry snapshot');
  expect(api.mock.calls[1]).toEqual(api.mock.calls[0]);
  click('Retry snapshot');
  await waitFor(()=>expect(screen.queryByText('Retry snapshot')).toBeNull());
  expect(retryWorksheetSnapshot).toHaveBeenCalledWith('P');
  expect(api).toHaveBeenCalledTimes(2);
  await waitFor(()=>expect(button('Confirm 2 results').disabled).toBe(false));
});

it('excludes changed Word descriptions and original comments even when the result is blank',async()=>{
  vi.mocked(getWorksheetWord).mockResolvedValue({...project,status:'current',basis:'word',file_name:'Report.docx',notice:'',
    groups:plan.groups.map(group=>({label:group.label,
      headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:group.rows.map(row=>[row.token,row.test,row.requirement,
        row===step?'Manual description':row.description,'',row===final?'Pending':''])}))});
  open();
  fireEvent.click(await screen.findByText('Fill normal results'));
  click('All groups');
  expect(button('Fill 0 drafts').disabled).toBe(true);
  expect(screen.getByText(/Check Word × 2/)).toBeTruthy();
  expect(screen.getByText(/Word content × 2/)).toBeTruthy();
  expect(api).not.toHaveBeenCalled();
});


it('shows why an incomplete step cannot join the other normal suggestions',async()=>{
  const issue='Step Description indicates incomplete testing or sample coverage. Check the Matrix before recording Pass or Fail.';
  const excluded={...final,normal_result:undefined,description:'6/7 pcs tested',execution_issue:issue};
  vi.mocked(getWorksheet).mockResolvedValue({...plan,groups:[{...plan.groups[0],rows:[step,excluded]}]});
  open();
  await screen.findByText('Fill normal results');
  click('Fill normal results');
  expect(screen.getByText('1 selected')).toBeTruthy();
  expect(screen.getByText(/Incomplete testing/)).toBeTruthy();
  fireEvent.click(screen.getByText('Review steps'));
  expect(await screen.findByText(issue)).toBeTruthy();
  expect(screen.getByText('Review steps').closest('details')!.textContent).toContain('6/7 pcs tested');
  expect(screen.queryByRole('button',{name:'Include Aa · 3(a)'})).toBeNull();
  expect(api).not.toHaveBeenCalled();
});
