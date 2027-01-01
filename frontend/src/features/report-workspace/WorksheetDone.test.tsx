import {cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {checkWorksheet,getWorksheet,saveWorksheetDraft,
  type WorksheetDraft,type WorksheetWrite} from '../../api/resultsWorksheet';
import {reviewProfessionalResult,getTested,recordTested} from '../../api/tested';
import ResultsWorksheet from './ResultsWorksheet';
import {readStepLink,stepQuery} from './stepLink';

vi.mock('../../api/resultsWorksheet',() => ({checkWorksheet:vi.fn(),getWorksheetDrafts:async()=>(await checkWorksheet('quick','m1',new AbortController().signal)).drafts,getWorksheet:vi.fn(),saveWorksheetDraft:vi.fn()}));
vi.mock('../../api/tested',()=>({reviewProfessionalResult:vi.fn(),recordTested:vi.fn(),publishTested:vi.fn(),getTested:vi.fn(),listenTested:()=>()=>{}}));
vi.mock('../../currentUser',()=>({useCurrentProfile:()=>({profile:{display_name:'Engineer'},loaded:true,busy:false,error:null})}));
vi.mock('../../api/client',async original=>({
  ...await original<typeof import('../../api/client')>(),
  getGroupCompletion:async()=>{const data=groupSnapshot();await reads.group;return data;},
}));
const identity={project_id:'quick',matrix_id:'m1'};
const props={projectId:'quick',target:null};
const row={row_id:'A',token:'3(a)',qualitative:true,test:'Visual Examination',requirement:'No detrimental condition',
  description:'Check surface',normal_result:'No detriment'};
const rows=[row,{...row,row_id:'B',token:'3-1',test:'Thermal Shock',requirement:'No damage',normal_result:'No damage'}];
const defaults={eligible:true,managementRevision:2,retest:false,hold:false,readFailed:false,temperature:false};
let quick=defaults;
let reads:Partial<Record<'tested'|'group',Promise<void>>>={};
function testedSnapshot() {
  if(quick.readFailed) throw new Error('Progress unavailable');
  const rowsForGroup=rows.map(({row_id,token},i)=>({
    group_id:'g',row_id,step_token:token,eligible:true,effective_tested:i>0 || quick.eligible,
    state:i>0 || quick.eligible?'tested':'not_tested',
  }));
  return {...identity,revision:1,management_revision:quick.managementRevision,
    scopes:{g:'scope'},rows:rowsForGroup,group_counts:{g:{total:2,applicable:2,eligible:2,tested:quick.eligible?2:1,
      unknown:0,not_tested:quick.eligible?0:1,incomplete:0,conflict:0,not_applicable:0}}};
}
function groupSnapshot(){
  const {project_id,matrix_id}=identity;
  const steps=testedSnapshot().rows.map((s,i)=>({...s,retest_id:i===0 && quick.retest?'r1':null,linked:i===0 && quick.temperature}));
  return {project_id,confirmed_matrix_id:matrix_id,revision:1,management_revision:quick.managementRevision,
    groups:[{group_id:'g',status:quick.hold?'on_hold':'in_progress',summary:{},steps}]};
}
let saved:WorksheetDraft[];
const receipt=(r:WorksheetWrite)=>({...r,version:r.expected_version+1,decision:null});
const field=(name='3(a) Result')=>screen.getByRole('textbox',{name:'Step '+name}) as HTMLTextAreaElement;
function fill(input:HTMLTextAreaElement,text:string){fireEvent.change(input,{target:{value:text}});}
beforeEach(()=>{
  window.history.replaceState({},'');
  sessionStorage.clear();
  localStorage.clear();
  vi.resetAllMocks();
  reads={};
  vi.mocked(getTested).mockImplementation(async()=>testedSnapshot());
  quick=defaults;
  saved=[];
  vi.mocked(getWorksheet).mockResolvedValue({...identity,revision:1,groups:[{id:'g',label:'1',rows}]});
  vi.mocked(checkWorksheet).mockImplementation(async()=>({
    word:{...identity,basis:'none',status:'none',file_name:'',notice:'',groups:[]},
    drafts:{...identity,editable:true,review_token:'token',reason:'',rows:saved,
      blocked:quick.temperature?[{row_id:'A',step_token:'3(a)',group_id:'g'}]:[],adoption:{
      token:'t',basis:'none',ready:0,written:0,outdated:0,conflicts:0,can_save:false,message:''}},
  }));
  vi.mocked(saveWorksheetDraft).mockImplementation(async(_,r)=>receipt(r));
});
afterEach(()=>{cleanup();sessionStorage.clear();localStorage.clear();});


it.each([false,true])('uses execution history alone after two clears (mode flag %s)',async current=>{
  const observed={group_id:'g',row_id:'A',basis:'none',base_result:'',base_comment:'',
    observation_mode:'result' as const,result:'No detriment',observation:'No detriment',comment:'Pass',
    step_token:'1',version:19,decision:null};
  const historical_decision={result:'No detriment',comment:'Pass',version:19,observation:'Original finish intact',outcome:'pass' as const,
    confirmed_at:'2026-04-05',confirmed_by:'Original engineer',reviewed_scope:{condition:'75 A',samples:'3',method:'EIA-364-70D'}};
  saved=[{...observed,historical_decision},{...observed,step_token:'2',row_id:'B',result:'20',observation:'20',version:5}];
  const steps=rows.map((step,index)=>({...step,token:String(index+1)}));
  vi.mocked(getWorksheet).mockResolvedValue({...identity,revision:3,groups:[{id:'g',label:'1',rows:steps}]});
  vi.mocked(checkWorksheet).mockImplementation(async()=>({
    word:{...identity,basis:'none',status:'none',file_name:'',notice:'',groups:[]},
    drafts:{...identity,...current && {current_execution:true},editable:true,review_token:'token',reason:'',rows:saved},
  }));
  const cleared={...identity,revision:7,scopes:{g:'scope'},rows:saved.map(value=>({...value,
    state:'not_tested' as const,effective_tested:false}))};
  vi.mocked(getTested).mockResolvedValue(cleared);
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('0/2 done');
  expect(field('1 Result').value).toBe('No detriment');
  expect(field('2 Result').value).toBe('20');
  for(const step of [1,2]) {
    expect(field(step+' Comment').value).toBe('Pass');
    expect(screen.getByLabelText('Done · Step '+step)).toHaveProperty('checked',false);
  }
  expect(screen.queryByText('Confirm current results with Tested')).toBeNull();
  expect(screen.queryByText('Quick fill')).toBeNull();
  expect(screen.queryByRole('button',{name:/Confirm normal results|Confirm step|Undo confirmation/})).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  fireEvent.click(screen.getByText('Historical confirmation'));
  expect(screen.getByText('Condition · 75 A')).toBeTruthy();
  expect(screen.getByText('Samples · 3')).toBeTruthy();
  expect(screen.getByText(/Original engineer/)).toBeTruthy();
  expect(screen.queryByText(/Confirmed · Pass/)).toBeNull();
  expect(screen.getByText('Observation · Original finish intact')).toBeTruthy();
  fill(field('1 Result'),'Housing cracked');
  expect(field('1 Comment').value).toBe('');
  fill(field('1 Comment'),'Fail');
  fireEvent.blur(field('1 Result'));
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledExactlyOnceWith('quick',expect.objectContaining({
    current_execution:true,step_token:'1',expected_version:19,result:'Housing cracked',comment:'Fail',
  })));
  expect(recordTested).not.toHaveBeenCalled();
  expect(reviewProfessionalResult).not.toHaveBeenCalled();
});

it('keeps the target step in an older Workbench link without opening a comparison',async()=>{
  const step={projectId:'quick',matrix:'m1',group:'g',row:'A',token:'3(a)',basis:true,retest:'r1'};
  const query=stepQuery(step).toString();
  expect(readStepLink('quick',query)).toEqual(step);
  expect(readStepLink('quick',query+'&retest=old')).toBeNull();
  quick={...defaults,retest:true};
  render(<ResultsWorksheet projectId="quick" matrixId="m1" target={step}/>);
  await screen.findByText('Retest required');
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(screen.queryByText('Engineering basis')).toBeNull();
  expect(screen.queryByText(/This retest has changed/)).toBeNull();
  quick={...defaults,managementRevision:3};
  fireEvent.focus(window);
  await screen.findByText(/This retest has changed/);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(reviewProfessionalResult).not.toHaveBeenCalled();
});

