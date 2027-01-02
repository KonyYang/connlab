import {cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {getTested,recordTested,type TestedSnapshot} from '../../api/tested';
import {getGroupCompletion,type GroupCompletion} from '../../api/client';
import {getWorksheet,checkWorksheet,saveWorksheetDraft} from '../../api/resultsWorksheet';
import {bindRuntime,clearRuntimeBinding} from '../../runtimeEnvironment';
import ResultsWorksheet from './ResultsWorksheet';

vi.mock('../../api/tested',()=>({getTested:vi.fn(),recordTested:vi.fn(),listenTested:()=>()=>{},publishTested:vi.fn()}));
vi.mock('../../api/client',async importOriginal=>({...await importOriginal<typeof import('../../api/client')>(),getGroupCompletion:vi.fn()}));
vi.mock('../../api/resultsWorksheet',()=>({
  getWorksheet:vi.fn(), checkWorksheet:vi.fn(),saveWorksheetDraft:vi.fn(),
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
const group='Done · Group 9';

beforeEach(()=>{
  vi.mocked(getGroupCompletion).mockResolvedValue({project_id:'T',confirmed_matrix_id:'matrix',groups:[]} as GroupCompletion);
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
  await screen.findByText('0/3 done');
  fireEvent.click(tick('Done · Step 2a'));
  await screen.findByText('1/3 done');
  expect(vi.mocked(recordTested).mock.calls[0]).toMatchObject(['T',{
    action:'test',matrix_id:'matrix',group_id:'g',row_id:'force',step_token:'2a',revision:0,
  }]);
  expect(tick(group).indeterminate).toBe(true);
  expect(tick('Done · Step 1').checked).toBe(false);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(screen.queryByText(/Professional evidence/)).toBeNull();
});

it('marks and clears Done for a whole group with one execution request per action',async()=>{
  const first={...base,rows:[{...rows[0],state:'tested' as const},rows[1],rows[2]]};
  vi.mocked(getTested).mockResolvedValue(first);
  const all=rows.map(row=>({...row,state:'tested' as const}));
  const send=vi.mocked(recordTested);
  send.mockResolvedValueOnce({...base,rows:all,revision:1,changed:2})
    .mockResolvedValueOnce({...base,rows:rows.map(row=>({...row,state:'not_tested'})),revision:2,changed:3});
  show();
  await screen.findByText('1/3 done');
  fireEvent.click(tick(group));
  await screen.findByText('3/3 done');
  expect(tick(group).checked).toBe(true);
  fireEvent.click(tick(group));
  await screen.findByText('0/3 done');
  expect(send.mock.calls.map(([,cmd])=>cmd.action)).toEqual(['test','clear']);
  expect(send.mock.calls.every(([,cmd])=>cmd.current_execution && 'scope' in cmd && cmd.scope==='approved')).toBe(true);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('keeps execution pending until the reply, and does not write through an ambiguous failure twice',async()=>{
  const send=vi.mocked(recordTested);
  send.mockRejectedValueOnce(new Error('response lost')).mockResolvedValueOnce({...base,revision:1,changed:1,
    rows:[{...rows[0],state:'tested'},rows[1],rows[2]]});
  show();
  await screen.findByText('0/3 done');
  fireEvent.click(tick('Done · Step 1'));
  expect(tick(group).disabled).toBe(true);
  expect(tick('Done · Step 1').closest('label')?.getAttribute('aria-busy')).toBe('true');
  await screen.findByText(/Done was not verified/);
  fireEvent.click(screen.getByRole('button',{name:'Retry'}));
  await screen.findByText('1/3 done');
  expect(send.mock.calls[1]).toEqual(send.mock.calls[0]);
  expect(tick('Done · Step 3').checked).toBe(false);
});
it('rechecks only the active worksheet on window focus and releases reads after leaving',async()=>{
  const initial=show();
  await screen.findByText('0/3 done');
  initial.unmount();
  const active=show();
  await screen.findByText('0/3 done');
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
  await screen.findByText('0/3 done');
  fireEvent.click(tick('Done · Step 1'));
  await screen.findByText(/Done was not verified/);
  page.unmount();
  show();
  await screen.findByText('0/3 done');
  expect(send).toHaveBeenCalledTimes(1);
  expect(tick(group).disabled).toBe(true);
  fireEvent.click(await screen.findByRole('button',{name:'Retry'}));
  await screen.findByText('1/3 done');
  expect(send.mock.calls[1]).toEqual(send.mock.calls[0]);
});

function twoGroups(snapshot:TestedSnapshot['rows']) {
  vi.mocked(getWorksheet).mockResolvedValue({...scope,revision:1,groups:[
    {id:'g',label:'9',rows:steps},{id:'h',label:'10',rows:steps},
  ]});
  vi.mocked(getTested).mockResolvedValue({...base,rows:snapshot,scopes:{g:'first',h:'second'}});
  show();
}
const both=rows.concat(rows.map(row=>({...row,group_id:'h'})));
const tested=both.map(row=>({...row,state:'tested' as const}));
const next=()=>screen.getByRole('button',{name:'Next unchecked'}) as HTMLButtonElement;

it('skips managed and historical steps in Next unchecked while allowing real backfill',async()=>{
  twoGroups(both.map((row,index)=>({...row,skip_next:index!==5})));
  await screen.findByText('0/3 done');
  expect(tick('Done · Step 2a').disabled).toBe(false);
  fireEvent.click(next());
  expect(screen.getByText('Group 10')).toBeTruthy();
  expect(document.activeElement).toBe(screen.getByRole('textbox',{name:'Step 3 Result'}));
  expect(next().disabled).toBe(true);
  expect(recordTested).not.toHaveBeenCalled();
});

it('labels group Test Status once when a reported failure also needs review',async()=>{
  vi.mocked(getGroupCompletion).mockResolvedValue({project_id:'T',confirmed_matrix_id:'matrix',groups:[{
    group_id:'g',steps:rows.map((step,i)=>({...step,reported_fail:!i,review_required:!i,evidence_review_required:!i})),
    summary:{total:3,applicable:3,reported_fail:1,review_required:1},
  }]} as GroupCompletion);
  const counts={total:3,applicable:3,eligible:3,tested:0,not_applicable:0,conflict:0,incomplete:0,unknown:3,not_tested:0};
  vi.mocked(getWorksheet).mockResolvedValue({...scope,revision:1,groups:[
    {id:'g',label:'9',rows:steps},{id:'h',label:'10',rows:steps},
  ]});
  vi.mocked(getTested).mockResolvedValue({...base,rows:both,group_counts:{g:counts,h:counts}});
  show();
  await screen.findByText('1 reported');
  expect(screen.getAllByText('Test Status ·')).toHaveLength(1);
  expect(screen.getByText('1 to review').parentElement).toBe(screen.getByText('1 reported').parentElement);
  expect(screen.getByRole('option',{name:'9 · 0/3 done · Test Status · 1 reported · 1 to review'})).toBeTruthy();
});

it('uses current group review totals for the same execution revision',async()=>{
  const counts={total:3,applicable:3,eligible:3,tested:3,not_applicable:0,conflict:0,incomplete:0,unknown:0,not_tested:0};
  vi.mocked(getWorksheet).mockResolvedValue({...scope,revision:1,groups:[
    {id:'g',label:'9',rows:steps},{id:'h',label:'10',rows:steps},
  ]});
  vi.mocked(getTested).mockResolvedValue({...base,rows:tested,group_counts:{g:counts,h:counts}});
  vi.mocked(getGroupCompletion).mockResolvedValue({project_id:'T',confirmed_matrix_id:'matrix',revision:base.revision,groups:[
    {group_id:'g',steps:[
      {...tested[0],outcome:'ongoing',evidence_review_required:true},
      {...tested[1],outcome:'fail',verified_fail:true,evidence_review_required:true},
      {...tested[2],outcome:'pass'},
    ],summary:{...counts,finished:2,verified_fail:1,review_required:0}},
    {group_id:'h',steps:[
      {...tested[3],outcome:'review',saved_comment:'Pass',evidence_review_required:false},
      {...tested[4],outcome:'pass'},{...tested[5],outcome:'pass'},
    ],summary:{...counts,finished:2,review_required:1}},
  ]} as GroupCompletion);
  show();
  await screen.findByRole('option',{name:'9 · 3/3 done · Test Status · 1 failed'});
  expect(screen.getByRole('option',{name:'10 · 3/3 done · Test Status · 1 to review'})).toBeTruthy();
});

it.each([false,true])('reconciles a conflict via Details without re-reading evidence · independent review %s',async(otherReview)=>{
  const current={...tested[0],restriction:'conflict' as const,effective_tested:false,eligible:false,blocked:'Exclusion changed'};
  const active=[current,...tested.slice(1)];
  const counts={total:3,applicable:3,eligible:2,tested:2,not_applicable:0,conflict:1,incomplete:0,unknown:0,not_tested:0};
  vi.mocked(getWorksheet).mockResolvedValue({...scope,revision:1,groups:[
    {id:'g',label:'9',rows:steps},{id:'h',label:'10',rows:steps},
  ]});
  vi.mocked(getTested).mockResolvedValue({...base,rows:active,group_counts:{g:counts}});
  vi.mocked(getGroupCompletion).mockResolvedValue({project_id:'T',confirmed_matrix_id:'matrix',groups:[{
    group_id:'g',steps:active.slice(0,3).map((step,index)=>({...step,review_required:index===0,evidence_review_required:index===0 && otherReview})),
    summary:{...counts,review_required:1},
  }]} as GroupCompletion);
  vi.mocked(recordTested).mockResolvedValue({...base,revision:1,changed:1,rows:[{...rows[0],state:'not_tested'},...tested.slice(1)],
    group_counts:{g:{...counts,conflict:0,eligible:3,not_tested:1}}});
  show();
  await screen.findByText('1 to review');
  expect(screen.getAllByText('Test Status ·')).toHaveLength(1);
  expect(screen.getByRole('option',{name:'9 · 2/3 done · Check execution · Test Status · 1 to review'})).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  fireEvent.click(screen.getByRole('button',{name:'Clear conflicting Done'}));
  await waitFor(()=>expect(screen.queryByRole('button',{name:'Clear conflicting Done'})).toBeNull());
  expect(!!screen.queryByText('1 to review')).toBe(otherReview);
  expect(!!screen.queryByText('Test Status ·')).toBe(otherReview);
  expect(screen.getByRole('option',{name:'9 · 2/3 done'+(otherReview?' · Test Status · 1 to review':'')})).toBeTruthy();
  expect(getTested).toHaveBeenCalledOnce();
  expect(recordTested).toHaveBeenCalledOnce();
});

it('keeps incomplete rows in the denominator, excludes effective N/A and clears only eligible rows in bulk',async()=>{
  const incomplete={...tested[1],eligible:false,effective_tested:false,restriction:'incomplete' as const,blocked:'Partial sample coverage'};
  const na={...rows[2],eligible:false,effective_tested:false,restriction:'not_applicable' as const,blocked:'Reviewed'};
  const snapshot={...base,rows:[tested[0],incomplete,na],
    group_counts:{g:{total:3,applicable:2,tested:1,unknown:0,not_tested:0,eligible:1,not_applicable:1,incomplete:1,conflict:0}}};
  vi.mocked(getTested).mockResolvedValue(snapshot);
  vi.mocked(recordTested).mockResolvedValue({...base,rows:[rows[0],incomplete,na],revision:1,changed:1});
  show();
  await screen.findByText('1/2 done');
  expect(tick(group).checked).toBe(true);
  expect(tick('Done · Step 2a').disabled).toBe(true);
  expect(screen.getByLabelText('Not applicable · Step 3')).toBeTruthy();
  fireEvent.click(tick(group));
  await screen.findByText('0/2 done');
  expect(vi.mocked(recordTested).mock.calls[0][1]).toMatchObject({action:'clear',scope:'approved'});
  expect(tick('Done · Step 2a').checked).toBe(false);
  expect(recordTested).toHaveBeenCalledOnce();
  await waitFor(()=>expect(tick(group).disabled).toBe(false));
});

it('stops progress navigation when every step is tested even with zero engineering decisions',async()=>{
  twoGroups(tested);
  await screen.findByRole('option',{name:'9 · 3/3 done'});
  expect(screen.getByRole('option',{name:'10 · 3/3 done'})).toBeTruthy();
  expect(next().disabled).toBe(true);
  expect(getTested).toHaveBeenCalledTimes(1);
});

it('skips exclusions, locates their reasons and cycles through Unknown and Not tested by full identity',async()=>{
  const excluded={...rows[1],blocked:'Partial sample coverage'};
  twoGroups([rows[0],excluded,tested[2],tested[3],tested[4],{...both[5],state:'not_tested'}].reverse());
  await screen.findByText('1/3 done');
  expect(tick(group).indeterminate).toBe(true);
  fireEvent.click(screen.getByText('1 excluded from batch'));
  fireEvent.click(screen.getByRole('button',{name:/Step 2a.*Partial sample coverage/}));
  expect(document.activeElement).toBe(screen.getByRole('textbox',{name:'Step 2a Result'}));
  fireEvent.click(next());
  expect(document.activeElement).toBe(screen.getByRole('textbox',{name:'Step 3 Result'}));
  expect(screen.getByText('Group 10')).toBeTruthy();
  fireEvent.click(next());
  expect(document.activeElement).toBe(screen.getByRole('textbox',{name:'Step 1 Result'}));
  expect(screen.getByText('Group 9')).toBeTruthy();
  expect(getTested).toHaveBeenCalledTimes(1);
  expect(recordTested).not.toHaveBeenCalled();
});

it('checks the header for all applicable steps and disables all-excluded groups',async()=>{
  const excluded=both.map(row=>({...row,blocked:'Not applicable',restriction:'not_applicable' as const}));
  twoGroups([tested[0],excluded[1],tested[2],...excluded.slice(3)]);
  await screen.findByText('2/2 done');
  expect(screen.getByRole('option',{name:'9 · 2/2 done · 1 N/A'})).toBeTruthy();
  expect(tick(group).checked).toBe(true);
  expect(next().disabled).toBe(true);
  fireEvent.click(screen.getByRole('button',{name:'Next group'}));
  expect(screen.getByText('3 excluded from batch')).toBeTruthy();
  expect(screen.getAllByText('Not applicable').length).toBeGreaterThan(0);
  expect(tick('Done · Group 10').disabled).toBe(true);
  expect(tick('Done · Group 10').checked).toBe(false);
  expect(tick('Done · Group 10').closest('label')?.dataset.state).toBe('locked');
});

it('does not offer progress actions from mismatched step identities',async()=>{
  twoGroups([...tested.slice(0,5),tested[3]]);
  await screen.findByText(/Done steps do not match/);
  expect(next().disabled).toBe(true);
  expect(tick(group).disabled).toBe(true);
  expect(screen.queryByRole('option',{name:/done/})).toBeNull();
});

it('does not jump back to the same row when only the selected step remains untested',async()=>{
  twoGroups([rows[0],...tested.slice(1)]);
  await screen.findByText('2/3 done');
  expect(next().disabled).toBe(true);
  fireEvent.click(screen.getByRole('button',{name:'Next group'}));
  expect(next().disabled).toBe(false);
  fireEvent.click(next());
  expect(document.activeElement).toBe(screen.getByRole('textbox',{name:'Step 1 Result'}));
  expect(next().disabled).toBe(true);
});
