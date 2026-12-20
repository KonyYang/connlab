import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {getTested,recordTested,type TestedSnapshot} from '../../api/tested';
import {getWorksheet,checkWorksheet,submitWorksheetBatch,saveWorksheetDraft} from '../../api/resultsWorksheet';
import {bindRuntime,clearRuntimeBinding} from '../../runtimeEnvironment';
import ResultsWorksheet from './ResultsWorksheet';

vi.mock('../../api/tested',()=>({getTested:vi.fn(),recordTested:vi.fn(),listenTested:()=>()=>{},publishTested:vi.fn()}));
vi.mock('../../api/resultsWorksheet',()=>({
  getWorksheet:vi.fn(), checkWorksheet:vi.fn(), submitWorksheetBatch:vi.fn(),saveWorksheetDraft:vi.fn(),
}));
vi.mock('../../currentUser',()=>({useCurrentProfile:()=>({profile:{display_name:'Engineer'},loaded:true,busy:false,error:null})}));
const scope={project_id:'T',matrix_id:'matrix'};
const steps=['1','2a','3'].map(token=>({
  row_id:token==='2a'?'force':'visual',token,qualitative:false,requirement:'',description:'',
  test:token==='2a'?'Lateral force':'Examination of Product',metrics:token==='2a'?['force']:[],
}));
const rows=steps.map(({token,row_id})=>({row_id,step_token:token,group_id:'g',state:'unknown' as const}));
const base:TestedSnapshot={...scope,revision:0,rows,scopes:{g:'approved'}};
const show=()=>render(<ResultsWorksheet projectId="T" target={null}/>);
const tick=(name:string)=>screen.getByRole('checkbox',{name}) as HTMLInputElement;
const group='Tested · Group 9';

beforeEach(()=>{
  vi.mocked(getTested).mockResolvedValue(base);
  vi.mocked(getWorksheet).mockResolvedValue({...scope,revision:1,groups:[{id:'g',label:'9',rows:steps}]});
  vi.mocked(checkWorksheet).mockResolvedValue({
    word:{...scope,status:'none',basis:'none',notice:'',file_name:'',groups:[]},
    drafts:{...scope,editable:true,rows:[],reason:'',blocked:[],review_token:'t'},
  });
});
afterEach(()=>{cleanup();clearRuntimeBinding();vi.resetAllMocks();});

it('records a specialist step with its full token before Word or evidence, independently of signatures and text',async()=>{
  vi.mocked(recordTested).mockResolvedValue({...base,revision:1,changed:1,
    rows:[rows[0],{...rows[1],state:'tested'},rows[2]]});
  show();
  await screen.findByText('0/3 tested');
  fireEvent.click(tick('Tested · Step 2a'));
  await screen.findByText('1/3 tested');
  expect(vi.mocked(recordTested).mock.calls[0]).toMatchObject(['T',{
    action:'test',matrix_id:'matrix',group_id:'g',row_id:'force',step_token:'2a',revision:0,
  }]);
  expect(tick(group).indeterminate).toBe(true);
  expect(tick('Tested · Step 1').checked).toBe(false);
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(screen.queryByText(/Professional evidence/)).toBeNull();
});

it('tests and clears a whole group, then undoes only that last operation with one request',async()=>{
  const first={...base,rows:[{...rows[0],state:'tested' as const},rows[1],rows[2]]};
  vi.mocked(getTested).mockResolvedValue(first);
  const all=rows.map(row=>({...row,state:'tested' as const}));
  const send=vi.mocked(recordTested);
  send.mockResolvedValueOnce({...base,rows:all,revision:1,changed:2})
    .mockResolvedValueOnce({...base,rows:rows.map(row=>({...row,state:'not_tested'})),revision:2,changed:3})
    .mockResolvedValueOnce({...base,rows:all,revision:3,changed:3});
  show();
  await screen.findByText('1/3 tested');
  fireEvent.click(tick(group));
  await screen.findByText('3/3 tested');
  expect(tick(group).checked).toBe(true);
  expect(screen.getByText('Undo (2)')).toBeTruthy();
  fireEvent.click(tick(group));
  await screen.findByText('0/3 tested');
  expect(screen.getByText('Undo (3)')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Undo Tested'}));
  await waitFor(()=>expect(tick(group).checked).toBe(true));
  expect(send.mock.calls.map(([,cmd])=>cmd.action)).toEqual(['test','clear','undo']);
  expect(send.mock.calls[0][1]).toMatchObject({scope:'approved'});
  expect(send.mock.calls[2][1]).toMatchObject({revision:2,undo_request_id:send.mock.calls[1][1].request_id});
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('keeps execution pending until the reply, and does not write through an ambiguous failure twice',async()=>{
  const send=vi.mocked(recordTested);
  send.mockRejectedValueOnce(new Error('response lost')).mockResolvedValueOnce({...base,revision:1,changed:1,
    rows:[{...rows[0],state:'tested'},rows[1],rows[2]]});
  show();
  await screen.findByText('0/3 tested');
  fireEvent.click(tick('Tested · Step 1'));
  expect(tick(group).disabled).toBe(true);
  expect(screen.getByText('Saving progress…')).toBeTruthy();
  await screen.findByText(/Progress not verified/);
  fireEvent.click(screen.getByRole('button',{name:'Retry'}));
  await screen.findByText('1/3 tested');
  expect(send.mock.calls[1]).toEqual(send.mock.calls[0]);
  expect(tick('Tested · Step 3').checked).toBe(false);
});
it('rechecks only the active worksheet on window focus and releases reads after leaving',async()=>{
  const initial=show();
  await screen.findByText('0/3 tested');
  initial.unmount();
  const active=show();
  await screen.findByText('0/3 tested');
  vi.mocked(getTested).mockClear();
  fireEvent.focus(window);
  expect(getTested).toHaveBeenCalledTimes(1);
  active.unmount();
  expect(vi.mocked(getTested).mock.calls[0][2]?.aborted).toBe(true);
  fireEvent.focus(window);
  expect(getTested).toHaveBeenCalledTimes(1);
});

it('keeps an uncertain request across chapter changes and requires a deliberate retry of that exact request',async()=>{
  bindRuntime({schema_version:1,environment:'development',instance_id:'tested-retry',default_output_paths:{}});
  const send=vi.mocked(recordTested);
  send.mockRejectedValueOnce(new Error('response lost')).mockResolvedValueOnce({...base,revision:1,changed:1,
    rows:[{...rows[0],state:'tested'},rows[1],rows[2]]});
  const page=show();
  await screen.findByText('0/3 tested');
  fireEvent.click(tick('Tested · Step 1'));
  await screen.findByText(/Progress not verified/);
  page.unmount();
  show();
  await screen.findByText('0/3 tested');
  expect(send).toHaveBeenCalledTimes(1);
  expect(tick(group).disabled).toBe(true);
  fireEvent.click(await screen.findByRole('button',{name:'Retry'}));
  await screen.findByText('1/3 tested');
  expect(send.mock.calls[1]).toEqual(send.mock.calls[0]);
});
