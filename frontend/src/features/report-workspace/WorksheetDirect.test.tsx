import '../../api/runtime.testHelpers';
import userEvent from '@testing-library/user-event';
import {act,cleanup,fireEvent,render,screen,waitFor,within} from '@testing-library/react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {checkWorksheet,getWorksheet,saveWorksheetDraft,submitWorksheetBatch,
  type WorksheetDraft,type WorksheetDrafts,type WorksheetWrite,type WorksheetRow} from '../../api/resultsWorksheet';
import {confirmExecution,getTested,recordTested,type TestedSnapshot} from '../../api/tested';
import {DraftListener,InternalReportMode} from './reportContentMode';
import {readStepLink} from './stepLink';
import ResultsWorksheet from './ResultsWorksheet';
import {retainedWorksheetInput} from './worksheetEdits';
import {ReportResultsChapter} from './ReportResultsChapter';
import type {ReportAuthoringState} from '../../api/reportAuthoring';

vi.mock('../../api/resultsWorksheet',()=>({
  checkWorksheet:vi.fn(),getWorksheet:vi.fn(),saveWorksheetDraft:vi.fn(),submitWorksheetBatch:vi.fn(),
  getWorksheetDrafts:async()=>drafts(),
}));
vi.mock('../../api/tested',()=>({confirmExecution:vi.fn(),publishTested:vi.fn(),recordTested:vi.fn(),
  getTested:vi.fn(),listenTested:()=>()=>{}}));
let leader:string;
vi.mock('../../currentUser',()=>({useCurrentProfile:()=>({profile:{display_name:leader},loaded:true,busy:false,error:null})}));
vi.mock('../../api/client',async original=>({
  ...await original<typeof import('../../api/client')>(),
  getGroupCompletion:async()=>groupWait ?? ({...identity,confirmed_matrix_id:'plan',revision:1,management_revision:3,
    groups:[{group_id:'g',summary:{},status:'in_progress',steps:progress().rows.map(item=>({
      ...item,linked:linkedChecks().some(t=>t.row_id===item.row_id),
      retest_id:item.row_id===pendingRetest?'round-2':undefined,
      evidence_review_required:linkedChecks().some(t=>t.row_id===item.row_id),
    }))}]}),
}));

const identity={project_id:'direct',matrix_id:'plan'};
const blank:WorksheetRow={token:'1',row_id:'v1',test:'Visual Examination',qualitative:true,
  requirement:'No detrimental condition',description:'Visual Examination',normal_result:'No detriment',
  samples:'17',wordings:['No visible damage','No detriment','No detrimental condition observed.']};
const heat={...blank,token:'2',row_id:'heat',test:'Thermal Shock',condition:'50 cycles',
  description:'Check after 50 cycles',normal_result:'No damage',wordings:['No damage'],requirement:'No damage'};
const last={...blank,token:'3',row_id:'v2'};
const rise={...heat,test:'T-rise',description:'T-rise',condition:'450 A',method:'EIA-364-70D',
  requirement:'<30 °C',samples:'3',normal_result:undefined,qualitative:false,wordings:undefined};
const decision={outcome:'pass' as const,confirmed_by:'Engineer',confirmed_at:'2026-12-01'};
const draft=(row:WorksheetRow,result:string,comment:string):WorksheetDraft=>({
  group_id:'g',row_id:row.row_id,step_token:row.token,basis:'none',base_result:'',base_comment:'',
  result,comment,observation:result,observation_mode:'result',version:1,decision:null,
});
let rows:WorksheetRow[];
let unrecorded:string|undefined;
let pendingRetest:string|undefined;
let groupWait:Promise<unknown>|undefined;
let saved:WorksheetDraft[];
let currentMode:boolean;
type ThermalCheck=NonNullable<WorksheetDrafts['temperature_checks']>[number];
let temperature:ThermalCheck[]|undefined;
let limitOnly=false;
const linkedChecks=()=>limitOnly?[]:temperature??[];
function drafts():WorksheetDrafts{
  return {...identity,result_confirmation:true,review_token:'current',editable:true,reason:'',rows:saved,
    ...(currentMode && {current_execution:true}),
    ...(temperature&&{temperature_checks:temperature,blocked:linkedChecks()}),
    adoption:{basis:'none',token:'adoption',can_save:false,message:'',ready:0,written:0,outdated:0,conflicts:0}};
}
function progress():TestedSnapshot{
  return {...identity,revision:1,management_revision:3,scopes:{g:'g1'},result_confirmation:true,group_counts:{},
    rows:rows.map(step=>({row_id:step.row_id,step_token:step.token,group_id:'g',state:step.row_id===unrecorded?'unknown':'tested',eligible:true,effective_tested:step.row_id!==unrecorded}))};
}
function receipt(row:WorksheetWrite) {return {...row,version:row.expected_version+1,decision:null};}
const field=(name:string)=>screen.getByRole('textbox',{name:'Step '+name}) as HTMLTextAreaElement;
const header=()=>screen.getByRole('checkbox',{name:(currentMode?'Done':'Tested')+' · Group 1'}) as HTMLInputElement;
const set=(name:string,value:string)=>fireEvent.change(field(name),{target:{value}});
const key=(name:string,key:string,options:KeyboardEventInit={})=>fireEvent.keyDown(field(name),{key,...options});
const show=async(waitForProgress=true)=>{
  const sources=vi.fn(step=><span>Observed at step {step.token}</span>);
  render(<InternalReportMode.Provider value><ResultsWorksheet projectId="direct" matrixId="plan"
    target={null} {...{sources}}/></InternalReportMode.Provider>);
  await screen.findByRole('textbox',{name:'Step 1 Result'});
  if (waitForProgress) await waitFor(()=>expect(header().disabled).toBe(false));
  return sources;
};
beforeEach(()=>{
  window.history.replaceState({},'');
  sessionStorage.clear();localStorage.clear();vi.resetAllMocks();
  rows=[blank,heat,last];saved=[];temperature=undefined;unrecorded=undefined;
  limitOnly=false;
  leader='Engineer';
  currentMode=false;
  pendingRetest=undefined;
  groupWait=undefined;
  vi.mocked(getWorksheet).mockImplementation(async()=>({...identity,revision:1,groups:[{id:'g',label:'1',rows}]}));
  vi.mocked(getTested).mockImplementation(async()=>progress());
  vi.mocked(checkWorksheet).mockImplementation(async()=>({drafts:drafts(),word:{...identity,status:'none',basis:'none',notice:'',file_name:'',groups:[]}}));
  vi.mocked(saveWorksheetDraft).mockImplementation(async(_,row)=>receipt(row));
  vi.mocked(submitWorksheetBatch).mockImplementation(async(_,command)=>({batch_id:command.batch_id,rows:command.rows.map(receipt),skipped:[]}));
  vi.mocked(confirmExecution).mockImplementation(async(_,request)=>{
    const confirmed=request.rows.map(row=>{
      const existing=saved.find(old=>old.row_id===row.row_id);
      return existing?.decision?existing:{...receipt(row),tested_confirmation:true,
        ...(row.source_token && {temperature_basis:{matrix_id:'plan',source_sha256:'verified',result_id:'reading'}}),
        decision:{...decision,outcome:row.outcome??'pass' as const}};
    });
    saved=confirmed;
    return {...progress(),changed:0,request_id:request.request_id,confirmed,skipped:[]};
  });
});
afterEach(()=>{cleanup();sessionStorage.clear();localStorage.clear();});

const tested=(step:number)=>screen.getByLabelText((currentMode?'Done':'Tested')+' · Step '+step) as HTMLInputElement;
function currentExecution() {
  leader='';
  currentMode=true;
  const state=progress();
  for (const row of state.rows) {
    row.state='unknown';
    row.effective_tested=false;
  }
  const read=()=>({...state,current_execution:true,rows:state.rows.map(row=>({...row}))});
  vi.mocked(getTested).mockImplementation(async()=>read());
  const write=vi.mocked(recordTested);
  write.mockImplementation(async(_,request)=>{
    const adopted:WorksheetDraft[]=[];
    for(const row of state.rows) {
      if (request.action==='undo' || request.row_id && row.row_id!==request.row_id || !row.eligible) continue;
      row.state=request.action==='test'?'tested':'not_tested';
      row.effective_tested=row.state==='tested';
      if (row.effective_tested && row.row_id==='v1' && !saved.some(item=>item.row_id===row.row_id)) {
        adopted.push({...draft(blank,'No detriment','Pass'),auto_comment:true});
      }
    }
    saved=[...saved,...adopted];
    state.revision++;
    return {...read(),changed:1,adopted};
  });
  return {write,state};
}

it('shows the original Step Description and Results in their own columns with Done last',async()=>{
  rows=[{...blank,test:'Visual Inspection',phase:'Initial',description:'Matrix wording',
    method:'EIA-364-18B',condition:'10x min magnification',sample_note:'Check housing'},
    {...heat,method:'Method A',description:'Check after 50 cycles'}];
  currentExecution();
  const data=drafts();
  data.adoption!.basis='body';
  vi.mocked(checkWorksheet).mockResolvedValue({drafts:data,word:{...identity,status:'current',basis:'body',
    notice:'',file_name:'',groups:[{label:'1',headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:rows.map((step,i)=>[step.token,step.test,step.requirement,i===0?'Initial':step.description,'',''])}]}});
  await show();
  const table=screen.getByRole('table',{name:'Test results for 1'}) as HTMLTableElement;
  const headings=['Step','Test','Requirement','Step Description','Results','Comment','Done'];
  expect(Array.from(table.rows[0].cells,c=>c.textContent?.trim())).toEqual(headings);
  const cells=table.rows[1].cells;
  expect(Array.from(cells,c=>c.dataset.label)).toEqual(headings);
  expect(cells[1].textContent).toBe('Visual Inspection');
  expect(cells[3].textContent).toBe('Initial');
  expect(cells[4].contains(field('1 Result'))).toBe(true);
  expect(cells[6].contains(tested(1))).toBe(true);
  expect(table.rows[2].cells[1].textContent).toBe('Thermal Shock');
  expect(table.rows[2].cells[3].textContent).toBe('Check after 50 cycles');
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  expect(table.rows[2].cells[0].colSpan).toBe(7);
  const details=screen.getByRole('region',{name:'Step 1 · Visual Inspection'});
  for(const text of ['Initial','EIA-364-18B','10x min magnification','Check housing']) {
    expect(details.textContent).toContain(text);
  }
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('edits current results when an empty generated layout still has the old step order',async()=>{
  rows=[{...rise,token:'1'},{...blank,token:'2'}];
  currentExecution();
  saved=[{...draft(rows[0],'22.5','Pass'),current_execution:true}];
  vi.mocked(checkWorksheet).mockImplementation(async()=>({drafts:drafts(),word:{
    ...identity,status:'current',basis:'none',notice:'',file_name:'',generated_layout:true,
    groups:[{label:'1',headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:[blank,rise].map(step=>[step.token,step.test,step.requirement,step.description,'',''])}],
  }}));
  await show();
  expect(field('1 Result').value).toContain('22.5');
  expect(screen.queryByText(/rows differ/)).toBeNull();
  set('1 Result','23');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalled());
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1]).toMatchObject({row_id:rise.row_id,step_token:'1'});
});

function applicabilityFixture() {
  rows=[blank,rise].map(step=>({...step,current_applicability:true}));
  const {state}=currentExecution();
  state.rows[0]={...state.rows[0],state:'tested',effective_tested:true};
  vi.mocked(getTested).mockImplementation(async()=>({...state,current_execution:true,
    rows:state.rows.map(row=>saved.some(item=>item.row_id===row.row_id && item.excluded_from_execution)?
      {...row,eligible:false,effective_tested:false,restriction:'not_applicable' as const,blocked:'Not applicable'}:row)}));
  return vi.mocked(saveWorksheetDraft).mockImplementation(async(_,row)=>{
    const previous=saved.find(item=>item.row_id===row.row_id);
    const next:WorksheetDraft=receipt(row);
    if (row.applicability==='exclude') next.excluded_from_execution=true;
    if (row.applicability==='restore' && !previous?.exclusion_reason) {
      next.comment='';
      next.result='';
    } else if (row.comment==='N/A') {
      if (row.applicability==='restore') next.comment=previous?.na_previous_comment ?? '';
      else next.na_previous_comment=previous?.na_previous_comment ?? previous?.comment ?? '';
    }
    saved=[...saved.filter(item=>item.row_id!==row.row_id),next];
    return next;
  });
}

function chooseNA(step:number) {
  key(step+' Comment','ArrowDown',{altKey:true});
  fireEvent.click(screen.getByRole('option',{name:'N/A'}));
}

it('shows the ordinary N/A reason only on request and accepts a first visual Tested after restoration',async()=>{
  const save=applicabilityFixture();
  vi.mocked(getTested).mockImplementation(async()=>{
    const view=progress();
    const excluded=saved.some(row=>row.excluded_from_execution);
    view.rows[0]={...view.rows[0],state:'unknown',effective_tested:false,eligible:!excluded,
      ...(excluded && {restriction:'not_applicable' as const,blocked:'Not applicable'})};
    return {...view,current_execution:true};
  });
  await show();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  expect(screen.queryByRole('textbox',{name:'Reason for N/A'})).toBeNull();
  chooseNA(1);
  fireEvent.change(screen.getByRole('textbox',{name:'Reason for N/A'}),{target:{value:'Out of scope'}});
  fireEvent.click(screen.getByRole('button',{name:'Confirm N/A'}));
  fireEvent.click(await screen.findByRole('button',{name:'Restore applicability'}));
  await waitFor(()=>expect(tested(1).disabled).toBe(false));
  expect(tested(1).checked).toBe(false);
  expect(field('1 Result').value).toBe('');
  expect(field('1 Comment').value).toBe('');
  expect(screen.queryByRole('textbox',{name:'Reason for N/A'})).toBeNull();
  vi.mocked(recordTested).mockResolvedValueOnce({...progress(),current_execution:true,revision:2,changed:1,
    adopted:[{...draft(blank,'No detriment','Pass'),version:3,current_execution:true,auto_comment:true}]});
  fireEvent.click(tested(1));
  await waitFor(()=>expect(field('1 Comment').value).toBe('Pass'));
  expect(field('1 Result').value).toBe('No detriment');
  expect(tested(1).checked).toBe(true);
  expect(save).toHaveBeenCalledTimes(2);
});

it.each([[true,false],[false,false],[true,true],[false,true]])(
 'distinguishes a saved verdict from typing across autosaves (continuation %s, delayed %s)',async (continues,delayed)=>{
  const save=applicabilityFixture();
  let release:()=>void=()=>{};
  if (delayed) save.mockImplementationOnce(async(_,row)=>{
    await new Promise<void>(resolve=>{release=resolve;});
    return receipt(row);
  });
  await show();
  const input=field('1 Comment');
  fireEvent.focus(input);
  set('1 Comment','No');
  await waitFor(()=>expect(save).toHaveBeenCalledOnce());
  if (!continues) {
    fireEvent.blur(input);
    fireEvent.focus(input);
  }
  set('1 Comment','Not applicable');
  await act(async()=>release());
  await waitFor(()=>expect(save).toHaveBeenCalledTimes(2));
  expect(save.mock.calls[1][1]).toMatchObject({expected_version:1,comment_continues:continues});
});

it.each(['','Fail','Pending'])('removes a typed N/A marker after reopening and restores "%s"',async original=>{
  const save=applicabilityFixture();
  if (original) saved=[{...draft(rise,'35',original),observation:'Private note',observation_mode:'separate'}];
  await show();
  set('2 Comment','N/A');
  await waitFor(()=>expect(save).toHaveBeenCalledOnce());
  expect(tested(2).disabled).toBe(false);
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  fireEvent.change(screen.getByRole('textbox',{name:'Reason for N/A'}),{target:{value:'Private scope'}});
  fireEvent.click(screen.getByRole('button',{name:'Confirm N/A'}));
  await screen.findByRole('button',{name:'Restore applicability'});
  cleanup();
  await show();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  fireEvent.click(screen.getByRole('button',{name:'Restore applicability'}));
  await waitFor(()=>expect(field('2 Comment').value).toBe(original));
  expect(screen.queryByText(/Add a reason to confirm N\/A|does not match the submitted/)).toBeNull();
  expect(screen.queryByRole('textbox',{name:'Reason for N/A'})).toBeNull();
  expect(tested(2).checked).toBe(false);
  if (original) expect(saved[0]).toMatchObject({result:'35',observation:'Private note'});
  else {
    set('2 Result','20');
    await waitFor(()=>expect(save).toHaveBeenCalledTimes(4));
    expect(save.mock.calls[3][1]).toMatchObject({comment:'',result:'20',expected_version:3});
  }
});

it.each([1,2])('changes current applicability on step %d without replacing manual fields or signing',async step=>{
  const save=applicabilityFixture();
  const original={...draft(rows[step-1],step===1?'Housing cracked':'20',step===1?'Fail':'Pending'),
    observation_mode:'separate' as const,observation:'Internal observation'};
  saved=[original];
  await show();
  fireEvent.click(screen.getByText('Group tools'));
  const count=await screen.findByTitle(/Confirmed entries only/);
  expect(count.textContent).toContain('1/2 done');
  chooseNA(step);
  expect(field(step+' Comment').value).toBe(original.comment);
  const confirm=screen.getByRole('button',{name:'Confirm N/A'}) as HTMLButtonElement;
  const reason=screen.getByRole('textbox',{name:'Reason for N/A'}) as HTMLTextAreaElement;
  expect(reason.maxLength).toBe(2000);
  fireEvent.change(reason,{target:{value:'  '}});
  expect(confirm.disabled).toBe(true);
  fireEvent.change(reason,{target:{value:'Customer excluded this step'}});
  expect(save).not.toHaveBeenCalled();
  expect(screen.queryByText('Engineering basis')).toBeNull();
  fireEvent.click(confirm);
  await waitFor(()=>expect(tested(step).disabled).toBe(true));
  expect(tested(step).checked).toBe(false);
  expect(tested(step).parentElement?.textContent).toContain('–');
  expect(field(step+' Result').value).toBe('');
  expect(field(step+' Comment').value).toBe('N/A');
  expect(count.textContent).toContain(step===1?'0/1 done':'1/1 done');
  expect(save.mock.calls[0][1]).toMatchObject({current_execution:true,applicability:'exclude',
    exclusion_reason:'Customer excluded this step',expected_version:1,step_token:String(step),
    result:original.result,comment:original.comment,observation:'Internal observation',observation_mode:'separate'});
  cleanup();
  await show();
  expect(tested(step).disabled).toBe(true);
  fireEvent.click(screen.getByRole('button',{name:'Details for step '+step}));
  expect(screen.getByText('Customer excluded this step')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Restore applicability'}));
  await waitFor(()=>expect(tested(step).disabled).toBe(false));
  expect(tested(step).checked).toBe(step===1);
  expect(field(step+' Result').value).toBe(original.result);
  expect(field(step+' Comment').value).toBe(original.comment);
  expect(save.mock.calls[1][1]).toMatchObject({current_execution:true,applicability:'restore',expected_version:2,
    result:original.result,comment:original.comment,observation:'Internal observation',observation_mode:'separate'});
  expect(save.mock.calls[1][1].exclusion_reason).toBeUndefined();
  expect(confirmExecution).not.toHaveBeenCalled();
  expect(recordTested).not.toHaveBeenCalled();
});

it('restores inherited current applicability without treating an old reason as a remark or an execution',async()=>{
  const save=applicabilityFixture();
  saved=[{...draft(rise,'Not  applicable.','N/A'),excluded_from_execution:true,observation:'No mating pair',observation_mode:'separate'}];
  await show();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  expect(screen.getByText('No mating pair')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Restore applicability'}));
  await waitFor(()=>expect(tested(2).disabled).toBe(false));
  expect(field('2 Comment').value).toBe('');
  expect(field('2 Result').value).toBe('');
  expect(tested(2).checked).toBe(false);
  expect(save).toHaveBeenCalledOnce();
  expect(screen.queryByText(/does not match the submitted/)).toBeNull();
  expect(recordTested).not.toHaveBeenCalled();
});

it('saves pending manual input before changing current applicability from the Comment menu',async()=>{
  const save=applicabilityFixture();
  await show();
  set('2 Result','22.5');
  set('2 Comment','Refer');
  key('2 Comment','ArrowDown',{altKey:true});
  fireEvent.click(screen.getByRole('option',{name:'N/A'}));
  fireEvent.change(screen.getByRole('textbox',{name:'Reason for N/A'}),{target:{value:'Scope reduced'}});
  const confirm=screen.getByRole('button',{name:'Confirm N/A'});
  await waitFor(()=>expect(confirm).toHaveProperty('disabled',false));
  fireEvent.click(confirm);
  await screen.findByRole('button',{name:'Restore applicability'});
  expect(save.mock.calls[0][1]).toMatchObject({result:'22.5',comment:'Refer',expected_version:0,comment_edited:true});
  expect(save.mock.calls[1][1]).toMatchObject({result:'22.5',comment:'Refer',expected_version:1,applicability:'exclude'});
  expect(field('2 Comment').value).toBe('N/A');
  expect(saved[0].comment).toBe('Refer');
});

it('does not change current applicability when N/A is typed as free text',async()=>{
  const save=applicabilityFixture();
  await show();
  set('2 Comment','N/A');
  await waitFor(()=>expect(save).toHaveBeenCalledOnce());
  expect(save.mock.calls[0][1].applicability).toBeUndefined();
  expect(tested(2).disabled).toBe(false);
  expect(tested(2).checked).toBe(false);
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('keeps an unacknowledged current applicability request after reopening even when the result is unchanged',async()=>{
  const save=applicabilityFixture().mockRejectedValueOnce(new Error('Applicability save failed'));
  saved=[draft(blank,'Cracked housing','Fail')];
  await show();
  chooseNA(1);
  fireEvent.change(screen.getByRole('textbox',{name:'Reason for N/A'}),{target:{value:'Scope reduced'}});
  fireEvent.click(screen.getByRole('button',{name:'Confirm N/A'}));
  await screen.findByText('Applicability save failed');
  expect(tested(1).checked).toBe(true);
  expect(tested(2).disabled).toBe(false);
  cleanup();
  await show();
  expect(screen.getByText(/Unsent applicability change/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  expect(screen.getByRole('textbox',{name:'Reason for N/A'})).toHaveProperty('value','Scope reduced');
  fireEvent.click(screen.getByRole('button',{name:'Retry save'}));
  await screen.findByRole('button',{name:'Restore applicability'});
  expect(save.mock.calls[1][1]).toEqual(save.mock.calls[0][1]);
  expect(retainedWorksheetInput('direct','plan')).toEqual([]);
  expect(field('1 Comment').value).toBe('N/A');
  expect(saved[0].comment).toBe('Fail');
});

it.each(['different reason','text-only edit','same reason'])('checks a lost current applicability reply against a newer %s',async other=>{
  const save=applicabilityFixture().mockRejectedValueOnce(new Error('Response lost'));
  const original=draft(blank,'Cracked housing','Fail');
  saved=[original];
  await show();
  chooseNA(1);
  fireEvent.change(screen.getByRole('textbox',{name:'Reason for N/A'}),{target:{value:'Scope reduced'}});
  fireEvent.click(screen.getByRole('button',{name:'Confirm N/A'}));
  await screen.findByText('Response lost');
  cleanup();
  saved=[{...original,version:2,...(other!=='text-only edit' && {excluded_from_execution:true,
    exclusion_reason:other==='same reason'?'Scope reduced':'Other scope'})}];
  await show();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  if (other==='same reason') {
    expect(screen.getByText('Scope reduced')).toBeTruthy();
    expect(screen.queryByRole('button',{name:'Use saved value'})).toBeNull();
  } else {
    expect(screen.getByText('Scope reduced')).toBeTruthy();
    expect(screen.getByText(other==='different reason'?'Other scope':'Applicable')).toBeTruthy();
    expect(screen.queryByRole('button',{name:'Keep my input'})).toBeNull();
    expect(screen.queryByRole('button',{name:'Retry save'})).toBeNull();
    expect(tested(2).disabled).toBe(false);
    fireEvent.click(screen.getByRole('button',{name:'Use saved value'}));
    expect(screen.queryByText('Scope reduced')).toBeNull();
  }
  expect(save).toHaveBeenCalledOnce();
  expect(retainedWorksheetInput('direct','plan')).toEqual([]);
});

it.each([true,false])('checks current applicability when a measurement was linked after the exclusion (ordinary %s)',async ordinary=>{
  const save=applicabilityFixture();
  saved=[{...draft(rise,'20','Pass'),excluded_from_execution:true,
    ...(ordinary && {current_execution:true,exclusion_reason:'Out of scope'})}];
  temperature=[check];
  await show();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  if (!ordinary) {
    expect(screen.queryByRole('button',{name:'Restore applicability'})).toBeNull();
    expect(save).not.toHaveBeenCalled();
    return;
  }
  expect(screen.getByText('Out of scope')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Restore applicability'}));
  await waitFor(()=>expect(tested(2).disabled).toBe(false));
  expect(save).toHaveBeenCalledOnce();
  expect(save.mock.calls[0][1]).toMatchObject({applicability:'restore',current_execution:true,result:'20',comment:'Pass'});
  expect(screen.queryByRole('button',{name:'Confirm N/A'})).toBeNull();
  expect(confirmExecution).not.toHaveBeenCalled();
  expect(recordTested).not.toHaveBeenCalled();
});

it('masks an excluded Pass and blocks edits and paste until restoring current applicability',async()=>{
  const save=applicabilityFixture();
  saved=[{...draft(blank,'No detriment','Pass'),current_execution:true,auto_comment:true,excluded_from_execution:true,exclusion_reason:'Out of scope'}];
  await show();
  const input=field('1 Comment');
  expect(input.value).toBe('N/A');
  expect(input.disabled).toBe(true);
  expect(field('1 Result').value).toBe('');
  expect(field('1 Result').disabled).toBe(true);
  expect(within(input.closest('tr')!).queryByText('Not applicable')).toBeNull();
  fireEvent.paste(input,{clipboardData:{getData:()=> 'Fail'}});
  set('1 Result','Unwanted replacement');
  set('1 Comment','Fail');
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  const restore=screen.getByRole('button',{name:'Restore applicability'});
  expect(restore).toHaveProperty('disabled',false);
  fireEvent.click(restore);
  await waitFor(()=>expect(field('1 Comment').value).toBe('Pass'));
  expect(field('1 Result').value).toBe('No detriment');
  expect(save).toHaveBeenCalledOnce();
  expect(save.mock.calls[0][1]).toMatchObject({result:'No detriment',comment:'Pass',applicability:'restore'});
});

it('offers no ordinary current applicability changes over a signed or linked result',async()=>{
  applicabilityFixture();
  saved=[{...draft(blank,'No damage','Pass'),decision}];
  temperature=[check];
  await show();
  for (const step of [1,2]) {
    fireEvent.click(screen.getByRole('button',{name:'Details for step '+step}));
    expect(screen.queryByRole('button',{name:'Confirm N/A'})).toBeNull();
    expect(screen.queryByRole('button',{name:'Restore applicability'})).toBeNull();
  }
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('restores current applicability to an empty step without suggesting a real result or Tested',async()=>{
  const save=applicabilityFixture();
  await show();
  chooseNA(2);
  fireEvent.change(screen.getByRole('textbox',{name:'Reason for N/A'}),{target:{value:'Not ordered'}});
  fireEvent.click(screen.getByRole('button',{name:'Confirm N/A'}));
  const restore=await screen.findByRole('button',{name:'Restore applicability'});
  await waitFor(()=>expect(restore).toHaveProperty('disabled',false));
  fireEvent.click(restore);
  await waitFor(()=>expect(tested(2).disabled).toBe(false));
  expect(tested(2).checked).toBe(false);
  expect(field('2 Result').value).toBe('');
  expect(field('2 Comment').value).toBe('');
  set('2 Result','20');
  await waitFor(()=>expect(save).toHaveBeenCalledTimes(3));
  expect(save.mock.calls[2][1]).toMatchObject({result:'20',expected_version:2,current_execution:true});
  expect(save.mock.calls[2][1].applicability).toBeUndefined();
});

it('uses eligible execution despite a free-text warning without inventing a Pass',async()=>{
  rows=[{...blank,execution_issue:'Legacy wording about testing',sample_note:'Previously not tested.'},rise];
  const {state,write}=currentExecution();
  write.mockImplementation(async()=>({...state,revision:2,current_execution:true,changed:1,rows:[
    {...state.rows[0],state:'tested',effective_tested:true},state.rows[1]]}));
  await show();
  fireEvent.click(tested(1));
  await waitFor(()=>expect(tested(1).checked).toBe(true));
  expect(field('1 Result').value).toBe('');
  expect(field('1 Comment').value).toBe('');
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(confirmExecution).not.toHaveBeenCalled();
});

it.each(['slow','failed'])('uses current draft rules even with a %s Tested read',async mode=>{
  rows=[blank,rise];
  currentExecution();
  saved=[{...draft(blank,'No detriment','Pass'),auto_comment:true},
    {...draft(rise,'35','Pass'),temperature_conflict:true}];
  if (mode==='slow') vi.mocked(getTested).mockImplementation(()=>new Promise(()=>{}));
  else vi.mocked(getTested).mockRejectedValue(new Error('No progress'));
  await show(false);
  expect(tested(1).disabled).toBe(true);
  set('1 Comment','');
  const save=vi.mocked(saveWorksheetDraft);
  await waitFor(()=>expect(save).toHaveBeenCalledOnce());
  expect(save.mock.calls[0][1]).toMatchObject({comment:'',comment_edited:true,current_execution:true});
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  const waiver=screen.getByRole('textbox',{name:'Customer exemption'}) as HTMLTextAreaElement;
  expect(waiver.disabled).toBe(false);
  fireEvent.change(waiver,{target:{value:'Approval W35'}});
  await waitFor(()=>expect(save).toHaveBeenCalledTimes(2));
  expect(save.mock.calls[1][1]).toMatchObject({customer_exemption:'Approval W35',current_execution:true});
});

it.each(['draft','tested'])('acknowledges a moved %s without applying its new row to the old Matrix',async mode=>{
  const {write}=currentExecution();
  const save=vi.mocked(saveWorksheetDraft).mockImplementation(async(_,row)=>({
    ...receipt(row),matrix_id:'moved',retargeted_request_id:row.request_id,step_token:'2',row_id:heat.row_id,
  }));
  write.mockImplementation(async(_,command)=>({...progress(),matrix_id:'moved',revision:0,
    changed:1,retargeted_request_id:command.request_id,adopted:[draft(heat,'No detriment','Pass')]}));
  await show();
  if(mode==='draft') set('1 Result','Housing cracked');
  else fireEvent.click(tested(1));
  await screen.findByText(/Saved in the updated Matrix.*Reopen/);
  expect(retainedWorksheetInput('direct','plan')).toEqual([]);
  expect(screen.queryByRole('button',{name:/Retry/})).toBeNull();
  expect(field('2 Result').value).toBe('');
  expect(tested(2).checked).toBe(false);
  expect(tested(2).disabled).toBe(true);
  expect(field('2 Result').disabled || field('2 Result').readOnly).toBe(true);
  expect(mode==='draft'?save:write).toHaveBeenCalledOnce();
});

it.each(['draft','tested'])('refreshes the same Matrix after a renumbered %s without retry or wrong-row input',async mode=>{
  const {state,write}=currentExecution();
  const moved={...blank,token:'2'};
  const destination={group_id:'g',row_id:blank.row_id,step_token:'2'};
  const reorder=()=>{
    rows=[{...heat,token:'1'},moved,last];
    state.rows=progress().rows.map(item=>({...item,state:'unknown',effective_tested:false}));
  };
  const save=vi.mocked(saveWorksheetDraft).mockImplementation(async(_,row)=>{
    reorder();
    saved=[{...receipt(row),...destination}];
    return {...saved[0],matrix_id:'plan',retargeted_request_id:row.request_id};
  });
  write.mockImplementation(async(_,command)=>{
    reorder();
    state.rows[1]={...state.rows[1],state:'tested',effective_tested:true};
    state.revision++;
    saved=[draft(moved,'No detriment','Pass')];
    return {...state,current_execution:true,changed:1,adopted:saved,
      retargeted_request_id:command.request_id,retargeted_step:destination};
  });
  await show();
  if(mode==='draft') set('1 Result','Housing cracked');
  else fireEvent.click(tested(1));
  await waitFor(()=>expect(field('2 Result').value).toBe(mode==='draft'?'Housing cracked':'No detriment'));
  expect(field('1 Result').value).toBe('');
  expect(tested(1).checked).toBe(false);
  await waitFor(()=>expect(tested(2).checked).toBe(mode==='tested'));
  expect(field('2 Result').readOnly).toBe(false);
  expect(retainedWorksheetInput('direct','plan')).toEqual([]);
  expect(screen.queryByRole('button',{name:/Retry/})).toBeNull();
  expect(mode==='draft'?save:write).toHaveBeenCalledOnce();
});

it.each(['clean','unsaved','ambiguous','same revision'])('verifies a changed peer plan before refreshing a %s step',async mode=>{
  const {state}=currentExecution();
  const listener:{current:(()=>void)|undefined}={current:undefined};
  const target={projectId:'direct',matrix:'plan',group:'g',row:'v1',token:'1'};
  window.history.replaceState({},'','/projects/direct/report-workspace?matrix=plan&group=g&row=v1&step=1&chapter=6');
  const sheet=()=>render(<InternalReportMode.Provider value><DraftListener.Provider value={listener}>
    <ResultsWorksheet projectId="direct" matrixId="plan" target={readStepLink(target.projectId,location.search)}/>
  </DraftListener.Provider></InternalReportMode.Provider>);
  sheet();
  await waitFor(()=>expect(tested(1).disabled).toBe(false));
  if(mode==='unsaved') {
    vi.mocked(saveWorksheetDraft).mockRejectedValue(new Error('Offline'));
    set('1 Result','My unsaved note');
    await screen.findByText('Offline');
  }
  const moved={...blank,token:'2'};
  rows=[{...heat,token:'1'},moved,mode==='ambiguous'?{...moved,token:'3'}:last];
  state.rows=progress().rows.map((item,i)=>({...item,state:i===0?'tested':'unknown',effective_tested:i===0}));
  state.revision++;
  saved=[draft(rows[0],'No detriment','Pass')];
  const revision=mode==='same revision'?1:2;
  vi.mocked(getWorksheet).mockImplementation(async()=>({...identity,revision,groups:[{id:'g',label:'1',rows}]}));
  vi.mocked(getTested).mockImplementation(async()=>({...state,current_execution:true,matrix_revision:revision}));
  await act(async()=>{listener.current?.();window.dispatchEvent(new Event('focus'));});
  if (mode!=='clean') {
    await screen.findByText(/Done steps do not match/);
    expect(getWorksheet).toHaveBeenCalledOnce();
    if (mode==='unsaved') expect(field('1 Result').value).toBe('My unsaved note');
    return;
  }
  await waitFor(()=>expect(tested(1).checked).toBe(true));
  expect(field('1 Result').value).toBe('No detriment');
  expect(tested(2).disabled).toBe(false);
  expect(field('2 Result').value).toBe('');
  expect(screen.queryByText(/draft from another window|Done steps do not match/)).toBeNull();
  expect(new URLSearchParams(location.search).get('step')).toBe('2');
  await act(async()=>{window.dispatchEvent(new Event('focus'));});
  expect(getWorksheet).toHaveBeenCalledTimes(2);
  cleanup();
  sheet();
  await waitFor(()=>expect(tested(1).checked).toBe(true));
  expect(tested(2).disabled).toBe(false);
  expect(getWorksheet).toHaveBeenCalledTimes(3);
});

it('reopens the current sequence and methods after a moved result without a page reload',async()=>{
  const {ReportContentEditor}=await import('./ReportContentEditor');
  const {PreviewContext}=await import('./previewInputs');
  rows=[blank,{...last,token:'2'},{...rise,token:'3'}];
  const {state}=currentExecution();
  const report:ReportAuthoringState={
    project_id:'direct',revision:3,sources:[],mappings:[],base_source_id:'approved',
    context:{dl_number:'DL-005',matrix_id:'plan',steps:[]},
    live:{status:'current',internal:true,current_workspace:true,structured_content:true,message:'',
      file_name:'Report.docx',protected:false,versions:[],legacy_purpose:''},
    outputs:[{output_id:'saved',file_name:'Report.docx',operation:'prepare_base',status:'needs_review',
      issues:[],base_source_id:'approved',download_url:'/saved',artifact:{sha256:'internal'}}],
  };
  const table=(id:string,values:string[][])=>({id,kind:'table' as const,editable:true,layout:[],
    rows:values,editable_cells:values.map(row=>row.map(()=>true)),notes:[]});
  const readOutline=vi.fn(async()=>({output_id:'saved',revision:3,chapters:[
    {id:'sequence',number:4,title:'4. Test sequence',blocks:[table('tests',[
      ['Test Items','Test Sequence'],['','1'],['T-rise',rows.find(row=>row.row_id===rise.row_id)!.token],['Sample size','5']])]},
    {id:'methods',number:5,title:'5. Test methods',blocks:[table('methods',[
      ['Test Items','Test Method','Condition','Requirement'],
      ...rows.map(row=>[row.test,row.method??'',row.condition??'',row.requirement??''])])]},
    {id:'results',number:6,title:'6. Test results',blocks:[]},
  ]}));
  vi.mocked(saveWorksheetDraft).mockImplementation(async(_,row)=>{
    rows=[{...rise,token:'1'},{...blank,token:'2'},last];
    state.rows=progress().rows;
    saved=[{...receipt(row),step_token:'1'}];
    return {...saved[0],matrix_id:'plan',retargeted_request_id:row.request_id};
  });
  render(<InternalReportMode.Provider value><PreviewContext.Provider value={{onActiveChange:vi.fn()}}>
    <ReportContentEditor projectId="direct" state={report} initialChapter={6} disabled={false} llcr={null} equipment={null}
      onChanged={vi.fn()} beginOperation={()=>vi.fn()} saveRef={{current:null}} importActions={()=>null}
      onPrepareAction={vi.fn()} fileActions={null} onOpenReportInWord={vi.fn()} leaveTool={()=>true} worksheetDisabled={false}
      onWorksheetPendingChange={vi.fn()} onDirtyChange={vi.fn()} readOutline={readOutline} showHeader={false}
      onHeaderShown={vi.fn()} handledLink="" setHandledLink={vi.fn()} onCompareProject={vi.fn()}
      revisionEditing={false} onRevisionEditingChange={vi.fn()}/>
  </PreviewContext.Provider></InternalReportMode.Provider>);
  await screen.findByRole('textbox',{name:'Step 3 Result'});
  set('3 Result','22.5');
  await waitFor(()=>expect(field('1 Result').value).toBe('22.5'));
  const picker=screen.getByRole('combobox',{name:'Report section'});
  await waitFor(()=>expect(picker).toHaveProperty('disabled',false));
  fireEvent.change(picker,{target:{value:'sequence'}});
  const sequence=await screen.findByRole('table') as HTMLTableElement;
  expect(within(sequence.rows[2]).getByDisplayValue('1')).toBeTruthy();
  fireEvent.change(picker,{target:{value:'methods'}});
  await waitFor(()=>expect(within((screen.getByRole('table') as HTMLTableElement).rows[1]).getByDisplayValue('T-rise')).toBeTruthy());
  expect(readOutline).toHaveBeenCalledTimes(2);
  expect(saveWorksheetDraft).toHaveBeenCalledOnce();
});

it.each(['wrong request','wrong row','not saved'])('rejects same-plan Tested relocation with %s',async problem=>{
  const {state,write}=currentExecution();
  write.mockImplementation(async(_,command)=>{
    const target={group_id:'g',row_id:problem==='wrong row'?heat.row_id:blank.row_id,step_token:'2'};
    return {...state,changed:1,revision:2,adopted:[],retargeted_step:target,
      rows:[{...target,state:problem==='not saved'?'unknown':'tested'}],
      retargeted_request_id:problem==='wrong request'?'unexpected':command.request_id};
  });
  await show();
  fireEvent.click(tested(1));
  expect(await screen.findByText(/Done was not verified/)).toBeTruthy();
  expect(field('2 Result').value).toBe('');
  expect(getWorksheet).toHaveBeenCalledOnce();
});

it('recovers a failed manual clear after leaving Chapter 6 and retries the current row',async()=>{
  currentExecution();
  saved=[{...draft(blank,'No detriment','Pass'),auto_comment:true}];
  const save=vi.mocked(saveWorksheetDraft).mockRejectedValueOnce(new Error('No connection'));
  await show();
  set('1 Comment','');
  await screen.findByText('No connection');
  expect(retainedWorksheetInput('direct','plan')).toMatchObject([{row_id:'v1',comment:''}]);
  cleanup();
  await show();
  expect(field('1 Comment').value).toBe('');
  expect(screen.getByText(/Unsent input recovered/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  fireEvent.click(screen.getByRole('button',{name:'Retry save'}));
  await waitFor(()=>expect(save).toHaveBeenCalledTimes(2));
  expect(save.mock.calls[1][1]).toMatchObject({comment:'',comment_edited:true,current_execution:true});
  expect(retainedWorksheetInput('direct','plan')).toEqual([]);
});

it('clears an ineffective Tested record in step details without enabling N/A or batch changes to it',async()=>{
  const {state,write}=currentExecution();
  state.rows[0]={...state.rows[0],state:'tested',restriction:'conflict',eligible:false,blocked:'Execution conflict'};
  state.rows[1]={...state.rows[1],restriction:'not_applicable',eligible:false,blocked:'N/A'};
  saved=[draft(blank,'Housing cracked','Fail')];
  write.mockImplementation(async()=>{
    state.rows[0]={...state.rows[0],state:'not_tested',restriction:null,eligible:true,blocked:null};
    return {...state,current_execution:true,revision:2,changed:1};
  });
  await show();
  expect(tested(1).checked).toBe(false);
  expect(tested(1).disabled).toBe(true);
  expect(tested(2).disabled).toBe(true);
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  fireEvent.click(screen.getByRole('button',{name:'Clear conflicting Done'}));
  await waitFor(()=>expect(tested(1).disabled).toBe(false));
  expect(write.mock.calls[0][1]).toMatchObject({action:'clear',step_token:'1',row_id:'v1',current_execution:true});
  expect(field('1 Comment').value).toBe('Fail');
  expect(tested(2).disabled).toBe(true);
  expect(screen.queryByRole('button',{name:'Clear conflicting Done'})).toBeNull();
});

it('records current execution without a signer and uses the server result on the correct step',async()=>{
  const {write}=currentExecution();
  await show();
  fireEvent.click(tested(1));
  await waitFor(()=>expect(tested(1).checked).toBe(true));
  expect(write.mock.calls[0][1]).toMatchObject({current_execution:true,action:'test',row_id:'v1',step_token:'1'});
  expect(field('1 Result').value).toBe('No detriment');
  expect(field('1 Comment').value).toBe('Pass');
  expect(field('3 Result').value).toBe('');
  expect(screen.queryByText(/Check this observation/)).toBeNull();
  fireEvent.click(tested(1));
  await waitFor(()=>expect(tested(1).checked).toBe(false));
  expect(write.mock.calls[1][1]).toMatchObject({current_execution:true,action:'clear',step_token:'1'});
  expect(field('1 Comment').value).toBe('Pass');
  expect(confirmExecution).not.toHaveBeenCalled();
});

it.each(['Fail','Pending'])('keeps manual %s through a current execution toggle and a group change',async comment=>{
  saved=[draft(blank,'Cracked housing',comment)];
  const {state,write}=currentExecution();
  state.rows[2]={...state.rows[2],restriction:'not_applicable',blocked:'Excluded',eligible:false};
  await show();
  fireEvent.click(tested(1));
  await waitFor(()=>expect(tested(1).checked).toBe(true));
  expect(screen.queryByText(/Check observation|Unconfirmed/)).toBeNull();
  fireEvent.click(tested(1));
  await waitFor(()=>expect(tested(1).checked).toBe(false));
  fireEvent.click(header());
  await waitFor(()=>expect(header().checked).toBe(true));
  expect(write.mock.calls[2][1]).toMatchObject({current_execution:true,scope:'g1',action:'test'});
  expect(tested(1).checked).toBe(true);
  expect(tested(3).checked).toBe(false);
  expect(tested(3).disabled).toBe(true);
  expect(field('1 Result').value).toBe('Cracked housing');
  expect(field('1 Comment').value).toBe(comment);
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('offers current-only observation pairs without writing or changing the legacy plan',async()=>{
  const shock={...heat,test:'Mechanical Shock',description:'Mechanical Shock',qualitative:false,
    requirement:'No damage, No discontinuity >1us',normal_result:undefined,wordings:undefined,
    current_normal_result:'No damage, No discontinuity >1us'};
  rows=[blank,shock];
  const {write}=currentExecution();
  await show();
  expect(field('2 Result').placeholder).toBe(shock.requirement);
  expect(field('2 Comment').placeholder).toBe('Pass');
  expect(field('2 Result').value).toBe('');
  expect(tested(2).checked).toBe(false);
  expect(shock.qualitative).toBe(false);
  expect(write).not.toHaveBeenCalled();
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  key('2 Result','ArrowDown',{altKey:true});
  expect(screen.getByRole('option',{name:shock.requirement})).toBeTruthy();
});

it('keeps current observation defaults out of legacy signing',async()=>{
  const preset={...heat,test:'Durability',qualitative:false,normal_result:undefined,wordings:undefined,
    current_normal_result:'No damage'};
  rows=[blank,preset];
  await show();
  expect(field('2 Result').placeholder).not.toBe('No damage');
  expect(field('2 Comment').placeholder).not.toBe('Pass');
});

it('previews both fields and confirms the selected current result only after save',async()=>{
  rows=[blank,rise];
  const {write}=currentExecution();
  let resolve!:()=>void;
  vi.mocked(saveWorksheetDraft).mockImplementationOnce(async(_,row)=>{
    await new Promise<void>(r=>{resolve=r;});
    return {...receipt(row),auto_comment:true,comment:'Pass'};
  });
  await show();
  expect(field('1 Result').placeholder).toBe('No detriment');
  expect(field('1 Comment').placeholder).toBe('Pass');
  expect(field('2 Result').placeholder).toBe('Enter result');
  expect(field('2 Comment').placeholder).toBe('Pending');
  expect(write).not.toHaveBeenCalled();
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  key('1 Result','ArrowDown',{altKey:true});
  fireEvent.click(screen.getByRole('option',{name:'No detriment'}));
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1]).toMatchObject({result_selected:true});
  expect(write).not.toHaveBeenCalled();
  await act(async()=>resolve());
  await waitFor(()=>expect(tested(1).checked).toBe(true));
  expect(field('1 Comment').value).toBe('Pass');
  key('1 Comment','ArrowDown',{altKey:true});
  fireEvent.click(screen.getByRole('option',{name:'On-going'}));
  await waitFor(()=>expect(field('1 Comment').value).toBe('On-going'));
  expect(write).toHaveBeenCalledOnce();
  expect(tested(1).checked).toBe(true);
});

const gap='\u2007';
const upper='≤ '+gap+' °C';
const lower='> '+gap+' GΩ';
const forces='Mating Force ≤ '+gap+' N; Un-mating Force ≥ '+gap+' N';

it('limits current qualitative wordings to the approved default and specific coding alternatives',async()=>{
  const pass='No engagement with different codes',fail='Different codes could be engaged';
  rows=[{...blank,normal_alternatives:['No detrimental condition observed.','No damage']},
    {...heat,category:'Coding',normal_result:pass,wordings:[pass,fail]}];
  const {write}=currentExecution();
  saved=[draft(heat,'','Refer')];
  await show();
  key('1 Result','ArrowDown',{altKey:true});
  expect(screen.getAllByRole('option').map(item=>item.textContent)).toEqual(['No detriment']);
  key('1 Result','Escape');
  key('2 Result','ArrowDown',{altKey:true});
  expect(screen.getAllByRole('option').map(item=>item.textContent)).toEqual([pass,fail]);
  fireEvent.click(screen.getByRole('option',{name:fail}));
  await waitFor(()=>expect(tested(2).checked).toBe(true));
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1]).toMatchObject({result:fail,comment:'Refer',result_selected:true});
  expect(write).toHaveBeenCalledOnce();
});

it('previews the first verified template, selects its blank and switches formats without saving or marking Done',async()=>{
  const user=userEvent.setup();
  rows=[blank,{...rise,result_templates:[upper,'< '+gap+' °C',upper]}];
  const {write}=currentExecution();
  await show();
  const input=field('2 Result');
  expect(input.placeholder).toBe(upper);
  expect(input.value).toBe('');
  await user.click(input);
  expect(input.value).toBe(upper);
  expect(input.value.slice(input.selectionStart,input.selectionEnd)).toBe(gap);
  key('2 Result','ArrowDown',{altKey:true});
  expect(screen.getAllByRole('option').map(item=>item.textContent)).toEqual([upper,'< '+gap+' °C']);
  key('2 Result','ArrowDown');
  key('2 Result','Enter');
  expect(input.value).toBe('< '+gap+' °C');
  expect(input.value).not.toContain('_');
  expect(input.value.slice(input.selectionStart,input.selectionEnd)).toBe(gap);
  await user.tab();
  expect(document.activeElement).toBe(field('2 Comment'));
  expect(input.value).toBe('');
  expect(input.placeholder).toBe('< '+gap+' °C');
  expect(field('2 Comment').placeholder).toBe('Pending');
  expect(retainedWorksheetInput('direct','plan')).toEqual([]);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(write).not.toHaveBeenCalled();
});

it('fills a verified template from the first typed digit and keeps manual Comment without automatic Done',async()=>{
  const user=userEvent.setup();
  rows=[blank,{...rise,result_templates:[upper]}];
  const {write}=currentExecution();
  saved=[draft(rise,'','Refer')];
  await show();
  const input=field('2 Result');
  await user.type(input,'20.5');
  expect(input.value).toBe('≤ 20.5 °C');
  expect(document.activeElement).toBe(input);
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  const request=vi.mocked(saveWorksheetDraft).mock.calls[0][1];
  expect(request).toMatchObject({result:'≤ 20.5 °C',comment:'Refer'});
  expect(request.result_selected).toBeUndefined();
  expect(write).not.toHaveBeenCalled();
  expect(tested(2).checked).toBe(false);
});

it('keeps unfinished template blanks in a draft and advances through them with Tab',async()=>{
  const user=userEvent.setup();
  rows=[blank,{...rise,test:'Mating Force',metrics:['force'],result_templates:[forces]}];
  const {write}=currentExecution();
  await show();
  const input=field('2 Result');
  await user.type(input,'32');
  const partial=forces.replace(gap,'32');
  expect(input.value).toBe(partial);
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1].result).toBe(partial);
  await user.tab();
  expect(document.activeElement).toBe(input);
  expect(input.value.slice(input.selectionStart,input.selectionEnd)).toBe(gap);
  await user.keyboard('14.5');
  expect(input.value).toBe(partial.replace(gap,'14.5'));
  await user.tab();
  expect(document.activeElement).toBe(field('2 Comment'));
  expect(write).not.toHaveBeenCalled();
  expect(tested(2).checked).toBe(false);
});

it('restores a removed reading as a blank and never saves a template containing no readings',async()=>{
  const user=userEvent.setup();
  rows=[blank,{...rise,test:'Mating Force',metrics:['force'],result_templates:[forces]}];
  const {write}=currentExecution();
  await show();
  const input=field('2 Result');
  await user.type(input,'3');
  await user.tab();
  await user.keyboard('8');
  await user.keyboard('{Backspace}');
  expect(input.value).toBe(forces.replace(gap,'3'));
  expect(input.value.slice(input.selectionStart,input.selectionEnd)).toBe(gap);
  const at=input.value.indexOf('3');
  input.setSelectionRange(at,at+1);
  await user.keyboard('{Backspace}');
  expect(input.value).toBe('');
  await user.tab();
  expect(retainedWorksheetInput('direct','plan').every(row=>row.result==='')).toBe(true);
  expect(write).not.toHaveBeenCalled();
});

it('clears the format when deleting the last reading from a reopened full DWV sentence',async()=>{
  const user=userEvent.setup();
  const text='No arc-over or insulation breakdown, leakage current = '+gap+' nA';
  rows=[blank,{...rise,test:'DWV',metrics:['dwv'],result_templates:[text]}];
  saved=[draft(rows[1],text.replace(gap,'14'),'Pass')];
  currentExecution();
  await show();
  const input=field('2 Result');
  await user.click(input);
  const at=text.indexOf(gap);
  input.setSelectionRange(at,at+2);
  await user.keyboard('{Backspace}');
  expect(input.value).toBe('');
  expect(field('2 Comment').value).toBe('Pass');
});

it('resumes a partial template without replacing the filled value and supports undo',async()=>{
  const user=userEvent.setup();
  rows=[blank,{...rise,test:'Mating Force',metrics:['force'],result_templates:[forces]}];
  const {write}=currentExecution();
  const partial=forces.replace(gap,'32');
  saved=[draft(rows[1],partial,'Pending')];
  await show();
  const input=field('2 Result');
  await user.click(input);
  expect(input.value.slice(input.selectionStart,input.selectionEnd)).toBe(gap);
  await user.keyboard('8');
  expect(input.value).toBe(partial.replace(gap,'8'));
  key('2 Result','z',{ctrlKey:true});
  expect(input.value).toBe(partial);
  expect(write).not.toHaveBeenCalled();
});

it('allows plain input, explicit clearing and pasting a complete sentence over an untouched template',async()=>{
  const user=userEvent.setup();
  rows=[blank,{...rise,test:'IR',metrics:['ir'],result_templates:[lower,'≥ '+gap+' MΩ']}];
  const {write}=currentExecution();
  await show();
  const input=field('2 Result');
  await user.click(input);
  await user.paste('IR measured at 10 MΩ');
  expect(input.value).toBe('IR measured at 10 MΩ');
  expect(screen.queryByRole('button',{name:'Show result options for step 2'})).toBeNull();
  await user.clear(input);
  expect(input.value).toBe('');
  await user.keyboard('See original reading');
  expect(input.value).toBe('See original reading');
  expect(write).not.toHaveBeenCalled();
});

it('keeps a blank template out of the worksheet when the operator confirms a Pending record',async()=>{
  rows=[blank,{...rise,result_templates:[upper]}];
  const {write}=currentExecution();
  await show();
  act(()=>field('2 Result').focus());
  fireEvent.click(tested(2));
  await waitFor(()=>expect(tested(2).checked).toBe(true));
  expect(field('2 Comment').placeholder).toBe('Pending');
  expect(field('2 Result').placeholder).toBe(upper);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(write).toHaveBeenCalledOnce();
});

it('uses the Matrix temperature format when a check has only the limit and no retained measurement',async()=>{
  limitOnly=true;
  const user=userEvent.setup();
  rows=[blank,{...rise,result_templates:[upper]}];
  temperature=[{group_id:'g',row_id:'heat',step_token:'2',unit:'°C',limit:'30',issue:'No retained reading.'}];
  const {write}=currentExecution();
  await show();
  const input=field('2 Result');
  expect(input.placeholder).toBe(upper);
  await user.click(input);
  await user.keyboard('22.5');
  expect(input.value).toBe(upper.replace(gap,'22.5'));
  expect(document.activeElement).toBe(input);
  expect(write).not.toHaveBeenCalled();
});

it('does not apply templates over existing manual, linked, signed or intentionally cleared values',async()=>{
  rows=[blank,rise,last,{...last,row_id:'v4',token:'4'}].map(row=>({...row,qualitative:false,
    normal_result:undefined,wordings:undefined,result_templates:[upper]}));
  const {write}=currentExecution();
  saved=[draft(blank,'By hand','Refer'),{...draft(last,'Recorded','Pass'),decision},
    {...draft(rows[3],'',''),...{body_fields:{result:'clear'}}}];
  temperature=[check];
  await show();
  expect(field('1 Result').value).toBe('By hand');
  expect(field('3 Result').value).toBe('Recorded');
  for (const n of [1,2,3,4]) {
    const input=field(n+' Result');
    act(()=>input.focus());
    expect(input.value).not.toContain(gap);
    expect(input.placeholder).not.toBe(upper);
  }
  set('2 Result','20');
  expect(field('2 Result').value).toBe('20 °C');
  expect(write).not.toHaveBeenCalled();
});

it('keeps the original alternatives and skips templates in legacy signed worksheets',async()=>{
  rows=[{...blank,normal_alternatives:['Legacy text']},{...rise,result_templates:[upper]}];
  await show();
  key('1 Result','ArrowDown',{altKey:true});
  expect(screen.getByRole('option',{name:'Legacy text'})).toBeTruthy();
  key('1 Result','Escape');
  expect(screen.queryByRole('button',{name:'Show result options for step 2'})).toBeNull();
});

it('focuses the displayed Pending hint without accepting it or changing Done on menu open',async()=>{
  rows=[blank,rise];
  const {write}=currentExecution();
  await show();
  key('2 Comment','ArrowDown',{altKey:true});
  expect(screen.getByRole('option',{selected:true}).textContent).toBe('Pending');
  expect(field('2 Comment').value).toBe('');
  key('2 Comment','Escape');
  fireEvent.blur(field('2 Comment'));
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(write).not.toHaveBeenCalled();
});

it('marks a selected Pending done, never an edit rejected by the server',async()=>{
  const {write}=currentExecution();
  await show();
  key('2 Comment','ArrowDown',{altKey:true});
  fireEvent.click(screen.getByRole('option',{name:'Pending'}));
  await waitFor(()=>expect(tested(2).checked).toBe(true));
  expect(field('2 Result').value).toBe('');
  vi.mocked(saveWorksheetDraft).mockRejectedValueOnce(new Error('No connection'));
  key('1 Result','ArrowDown',{altKey:true});
  fireEvent.click(screen.getByRole('option',{name:'No detriment'}));
  await screen.findByText('No connection');
  expect(write).toHaveBeenCalledOnce();
  expect(tested(1).checked).toBe(false);
  expect(field('1 Result').closest('tr')?.dataset.conflict).not.toBe('true');
  cleanup();
  await show();
  expect(screen.getByText(/Unsent input recovered/)).toBeTruthy();
  expect(screen.queryByText(/Done was not verified/)).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  fireEvent.click(screen.getByRole('button',{name:'Retry save'}));
  await waitFor(()=>expect(screen.queryByText(/Unsent input recovered/)).toBeNull());
  expect(vi.mocked(saveWorksheetDraft).mock.calls.at(-1)?.[1]).toMatchObject({result_selected:true,result:'No detriment'});
  expect(write).toHaveBeenCalledOnce();
  expect(tested(1).checked).toBe(false);
});

it('accepts the trusted normal result only with an explicit Pass and confirms other decisions without it',async()=>{
  const {write}=currentExecution();
  const save=vi.mocked(saveWorksheetDraft);
  await show();
  expect(header().closest('th')?.textContent).toContain('Done');
  expect(field('1 Comment').closest('tr')?.dataset.unconfirmed).toBe('true');
  key('1 Comment','ArrowDown',{altKey:true});
  key('1 Comment','Enter');
  await waitFor(()=>expect(tested(1).checked).toBe(true));
  expect(save.mock.calls[0][1]).toMatchObject({result:'No detriment',observation:'No detriment',
    comment:'Pass',comment_edited:true});
  expect(save.mock.calls[0][1].result_selected).toBeUndefined();
  expect(field('1 Comment').closest('tr')?.dataset.unconfirmed).toBe('false');
  key('2 Comment','ArrowDown',{altKey:true});
  fireEvent.click(screen.getByRole('option',{name:'On-going'}));
  await waitFor(()=>expect(tested(2).checked).toBe(true));
  expect(save.mock.calls[1][1]).toMatchObject({result:'',comment:'On-going',comment_edited:true});
  expect(field('2 Result').value).toBe('');
  expect(write.mock.calls.map(([,command])=>command.action)).toEqual(['test','test']);
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('does not confirm typing, blur or a dismissed list, and preserves the manual decision on a Result choice',async()=>{
  const {write}=currentExecution();
  const save=vi.mocked(saveWorksheetDraft);
  await show();
  set('1 Comment','Refer');
  fireEvent.blur(field('1 Comment'));
  key('1 Result','ArrowDown',{altKey:true});
  key('1 Result','Escape');
  await waitFor(()=>expect(save).toHaveBeenCalledOnce());
  expect(write).not.toHaveBeenCalled();
  key('1 Result','ArrowDown',{altKey:true});
  key('1 Result','Enter');
  await waitFor(()=>expect(tested(1).checked).toBe(true));
  expect(save.mock.calls[1][1]).toMatchObject({expected_version:1,result_selected:true,result:'No detriment',comment:'Refer'});
  expect(field('1 Comment').value).toBe('Refer');
  expect(write).toHaveBeenCalledOnce();
});

it('preserves an explicit blank Comment through a Result choice and never restores Done automatically',async()=>{
  const {write}=currentExecution();
  saved=[{...draft(blank,'',''),...{body_fields:{comment:'clear'}}}];
  await show();
  expect(field('1 Comment').placeholder).toBe('');
  expect(write).not.toHaveBeenCalled();
  key('1 Result','ArrowDown',{altKey:true});
  key('1 Result','Enter');
  await waitFor(()=>expect(tested(1).checked).toBe(true));
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1]).toMatchObject({result_selected:true,comment:''});
  expect(field('1 Comment').value).toBe('');
});

it('confirms a repeated choice without rewriting a signed observation or toggling Done back off',async()=>{
  const {write}=currentExecution();
  saved=[{...draft(blank,'No detriment','Pass'),decision}];
  await show();
  key('1 Result','ArrowDown',{altKey:true});
  key('1 Result','Enter');
  await waitFor(()=>expect(tested(1).checked).toBe(true));
  key('1 Result','ArrowDown',{altKey:true});
  key('1 Result','Enter');
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(write).toHaveBeenCalledOnce();
  expect(tested(1).checked).toBe(true);
});

it('saves a choice when progress is unavailable but requires a manual Done after recovery',async()=>{
  const {write,state}=currentExecution();
  let release!:(snapshot:TestedSnapshot)=>void;
  vi.mocked(getTested).mockImplementationOnce(()=>new Promise(resolve=>{release=resolve;}));
  await show(false);
  key('2 Comment','ArrowDown',{altKey:true});
  fireEvent.click(screen.getByRole('option',{name:'Acceptable'}));
  expect(await screen.findByText(/Done was unavailable/)).toBeTruthy();
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  await act(async()=>release({...state,current_execution:true}));
  await waitFor(()=>expect(tested(2).disabled).toBe(false));
  expect(write).not.toHaveBeenCalled();
  fireEvent.click(tested(2));
  await waitFor(()=>expect(tested(2).checked).toBe(true));
  expect(screen.queryByText(/Done was unavailable/)).toBeNull();
  expect(field('2 Comment').value).toBe('Acceptable');
});

it('refreshes a conflict on the selected step after Done and leaves the human Comment intact',async()=>{
  const {state}=currentExecution();
  const warning='The selected observation conflicts with Fail. Check Result and Comment.';
  saved=[draft(blank,'','Fail')];
  const status=()=>Promise.resolve({...identity,confirmed_matrix_id:'plan',revision:state.revision,management_revision:3,
    groups:[{group_id:'g',summary:{},status:'in_progress',steps:state.rows.map(item=>({
      ...item,result_conflict:item.effective_tested?warning:undefined,
    }))}]});
  groupWait=status();
  vi.mocked(recordTested).mockImplementationOnce(async()=>{
    state.rows[0]={...state.rows[0],effective_tested:true,state:'tested'};
    state.revision++;
    groupWait=status();
    return {...state,current_execution:true,changed:1};
  });
  await show();
  key('1 Result','ArrowDown',{altKey:true});
  key('1 Result','Enter');
  expect((await screen.findByText(warning)).closest('tr')).toBe(field('1 Result').closest('tr'));
  expect(field('1 Result').closest('tr')?.dataset.conflict).toBe('true');
  expect(field('2 Result').closest('tr')?.dataset.conflict).not.toBe('true');
  expect(tested(1).checked).toBe(true);
  expect(field('1 Comment').value).toBe('Fail');
});

it('saves a typed temperature before marking current execution and respects manual Pending',async()=>{
  rows=[blank,rise];
  currentExecution();
  vi.mocked(saveWorksheetDraft).mockImplementation(async(_,row)=>row.comment_edited?receipt(row):
    {...receipt(row),auto_comment:true,comment:'Pass'});
  await show();
  set('2 Result','20');
  fireEvent.click(tested(2));
  await waitFor(()=>expect(tested(2).checked).toBe(true));
  expect(field('2 Comment').value).toBe('Pass');
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1]).toMatchObject({result:'20',current_execution:true});
  set('2 Comment','Pending');
  set('2 Result','20.0');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledTimes(2));
  expect(vi.mocked(saveWorksheetDraft).mock.calls[1][1]).toMatchObject({result:'20.0',comment:'Pending',comment_edited:true});
  expect(tested(2).checked).toBe(true);
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('accepts 20 rapid current execution clicks and keeps an unsuccessful step separate',async()=>{
  rows=Array.from({length:20},(_,i)=>({...blank,token:String(i+1),row_id:'v'+(i+1)}));
  const {write}=currentExecution();
  write.mockRejectedValueOnce(new Error('Connection lost'));
  await show();
  for(let step=1;step<=20;step++) fireEvent.click(tested(step));
  await waitFor(()=>expect(write).toHaveBeenCalledTimes(20));
  await waitFor(()=>expect(tested(20).checked).toBe(true));
  expect(tested(1).checked).toBe(false);
  expect(tested(2).disabled).toBe(false);
  fireEvent.click(screen.getByRole('button',{name:/Retry/}));
  await waitFor(()=>expect(tested(1).checked).toBe(true));
  expect(write.mock.calls[20]).toEqual(write.mock.calls[0]);
});

it('keeps the latest manual decision over a delayed automatic current execution result',async()=>{
  rows=[blank,rise];
  currentExecution();
  let release!:()=>void;
  const save=vi.mocked(saveWorksheetDraft).mockImplementationOnce(async(_,row)=>{
    await new Promise<void>(resolve=>{release=resolve;});
    return {...receipt(row),auto_comment:true,comment:'Pass'};
  });
  await show();
  set('2 Result','20');
  await waitFor(()=>expect(save).toHaveBeenCalledOnce());
  set('2 Comment','Pending');
  set('2 Result','20.0');
  await act(async()=>release());
  expect(field('2 Comment').value).toBe('Pending');
  await waitFor(()=>expect(save).toHaveBeenCalledTimes(2));
  expect(save.mock.calls[1][1]).toMatchObject({expected_version:1,result:'20.0',comment:'Pending',comment_edited:true});
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
});

it('saves independent current execution edits even when one input fails',async()=>{
  currentExecution();
  const save=vi.mocked(saveWorksheetDraft).mockRejectedValueOnce(new Error('Incomplete save'));
  await show();
  set('1 Result','Inspection detail');
  set('2 Comment','Pending');
  await waitFor(()=>expect(save).toHaveBeenCalledTimes(2));
  expect(field('1 Result').value).toBe('Inspection detail');
  expect(screen.getByText('Incomplete save')).toBeTruthy();
  expect(tested(2).disabled).toBe(false);
  fireEvent.click(tested(2));
  await waitFor(()=>expect(tested(2).checked).toBe(true));
  expect(field('2 Comment').value).toBe('Pending');
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
});

it('treats explicitly selecting the automatic Pass as an authored current execution decision',async()=>{
  currentExecution();
  saved=[{...draft(blank,'No detriment','Pass'),auto_comment:true}];
  await show();
  key('1 Comment','ArrowDown',{altKey:true});
  key('1 Comment','Enter');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1]).toMatchObject({comment:'Pass',comment_edited:true});
});

it('limits a current execution temperature conflict to its own step and saves a customer exemption',async()=>{
  rows=[blank,rise];
  currentExecution();
  saved=[{...draft(rise,'35','Pass'),temperature_conflict:true}];
  const save=vi.mocked(saveWorksheetDraft).mockImplementation(async(_,row)=>{
    const retained=row.result==='35' && row.customer_exemption?.trim() || undefined;
    return {...receipt(row),customer_exemption:retained,temperature_conflict:!retained};
  });
  await show();
  expect(screen.getByText(/Pass conflicts/).closest('tr')).toBe(field('2 Result').closest('tr'));
  expect(field('2 Comment').closest('tr')?.dataset.conflict).toBe('true');
  expect(tested(1).disabled).toBe(false);
  fireEvent.click(tested(2));
  await waitFor(()=>expect(tested(2).checked).toBe(true));
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  expect(screen.queryByText('Engineering basis')).toBeNull();
  const waiver=()=>screen.getByRole('textbox',{name:'Customer exemption'}) as HTMLTextAreaElement;
  fireEvent.change(waiver(),{target:{value:'Approval W35 '}});
  await waitFor(()=>expect(save).toHaveBeenCalledOnce());
  expect(save.mock.calls[0][1]).toMatchObject({customer_exemption:'Approval W35 ',current_execution:true});
  expect(waiver().value).toBe('Approval W35');
  expect(screen.queryByText(/Pass conflicts/)).toBeNull();
  expect(field('2 Comment').closest('tr')?.dataset.conflict).not.toBe('true');
  set('2 Result','36');
  await waitFor(()=>expect(save).toHaveBeenCalledTimes(2));
  expect(waiver().value).toBe('');
  expect(screen.getByText(/Pass conflicts/)).toBeTruthy();
  expect(field('2 Comment').value).toBe('Pass');
});

it('protects the existing internal text when adopting a current execution in a partly filled group',async()=>{
  const {write}=currentExecution();
  const data=drafts();
  data.adoption!.basis='body';
  vi.mocked(checkWorksheet).mockResolvedValue({drafts:data,word:{...identity,status:'current',basis:'body',
    notice:'',file_name:'',groups:[{label:'1',headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:rows.map(step=>[step.token,step.test,step.requirement,step.description,
        step.token==='3'?'Existing result':'',step.token==='3'?'Fail':''])}]}});
  await show();
  fireEvent.click(header());
  await waitFor(()=>expect(tested(1).checked).toBe(true));
  expect(write.mock.calls[0][1]).toMatchObject({preserve_values:[{row_id:'v2',step_token:'3'}]});
  expect(field('3 Result').value).toBe('Existing result');
  expect(field('1 Result').value).toBe('No detriment');
  expect(field('1 Result').disabled).toBe(false);
});

it('edits the grid without a mode, never accepts with Tab and retains a distinct description',async()=>{
  await show();
  await screen.findAllByPlaceholderText('No detriment');
  expect(screen.queryByRole('button',{name:'Quick fill'})).toBeNull();
  expect(screen.queryByText('Confirm current results with Tested')).toBeNull();
  expect(screen.queryByText('No project Word report')).toBeNull();
  expect(screen.queryByText('Insert wording…')).toBeNull();
  expect(screen.getByText('Check after 50 cycles')).toBeTruthy();
  const first=field('1 Result');
  act(()=>first.focus());
  key('1 Result','Tab');
  expect(document.activeElement).toBe(field('1 Comment'));
  expect(first.value).toBe('');
  key('1 Comment','Tab',{repeat:true});
  expect(field('1 Comment').value).toBe('');
  key('1 Comment','Tab',{shiftKey:true});
  key('1 Result','ArrowDown',{altKey:true});
  const options=within(screen.getByRole('listbox',{name:'Result options'})).getAllByRole('option');
  expect(options[0].textContent).toBe('No detriment');
  key('1 Result','ArrowDown');
  key('1 Result','Enter');
  expect(first.value).toBe('No visible damage');
  expect(field('1 Comment').value).toBe('');
  key('1 Result','z',{ctrlKey:true});
  expect(first.value).toBe('');
  expect(confirmExecution).not.toHaveBeenCalled();
  expect(recordTested).not.toHaveBeenCalled();
});

it('scopes a read-only confirmed step to the row, without a blank decision, and restores the cell',async()=>{
  saved=[draft(blank,'No visible damage','Pending'),{...draft(heat,'No damage','Pass'),decision}];
  const sources=await show();
  const cell=field('2 Comment');
  act(()=>cell.focus());
  cell.setSelectionRange(1,3,'backward');
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  const detail=screen.getByRole('region',{name:'Step 2 · Thermal Shock'});
  expect(detail.closest('tr')?.previousElementSibling).toBe(cell.closest('tr'));
  expect(within(detail).getByText(/Confirmed · Pass/)).toBeTruthy();
  expect(within(detail).queryByLabelText('Decision')).toBeNull();
  expect(within(detail).queryByText('Insert wording…')).toBeNull();
  expect(within(detail).queryByText(/Pending/)).toBeNull();
  expect(sources).not.toHaveBeenCalled();
  expect(within(detail).queryByText('Engineering basis')).toBeNull();
  fireEvent.click(within(detail).getByText('View result sources'));
  expect(within(detail).getByText('Observed at step 2')).toBeTruthy();
  fireEvent.click(within(detail).getByRole('button',{name:'Close details'}));
  expect(document.activeElement).toBe(cell);
  expect([cell.selectionStart,cell.selectionEnd,cell.selectionDirection]).toEqual([1,3,'backward']);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('freezes accepted results once and never clears execution from a checked group',async()=>{
  await show();
  await screen.findAllByPlaceholderText('No detriment');
  fireEvent.click(header());
  await waitFor(()=>expect(header().checked).toBe(true));
  fireEvent.click(header());
  fireEvent.click(screen.getByLabelText('Tested · Step 1'));
  expect(confirmExecution).toHaveBeenCalledOnce();
  expect(recordTested).not.toHaveBeenCalled();
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
  expect(screen.queryByText(/3 confirmed|Progress saved/)).toBeNull();
  set('3 Result','Different');
  expect(header().indeterminate).toBe(true);
  expect((screen.getByLabelText('Tested · Step 1') as HTMLInputElement).checked).toBe(true);
  expect((screen.getByLabelText('Tested · Step 3') as HTMLInputElement).checked).toBe(false);
  expect(field('3 Comment').value).toBe('Pass');
  await act(async()=>{});
});

const check:ThermalCheck={group_id:'g',row_id:'heat',step_token:'2',unit:'°C',max_rise:'20.0',limit:'30',source_token:'verified'};

it('refreshes on adopted evidence, including multiple sources, but keeps the cell for output metadata only',async()=>{
  rows=[blank,rise];saved=[draft(rise,'20 °C','')];
  const chapter=(revision:number,...sources:string[])=>{
    const state={...identity,revision,context:{matrix_id:'plan',steps:[]},outputs:[],live:{internal:true,structured_content:true},
      results:sources.map(id=>({result_id:id,source_id:id,target:check}))} as unknown as ReportAuthoringState;
    return <InternalReportMode.Provider value><ReportResultsChapter projectId="direct" state={state}
      disabled={false} onPendingChange={vi.fn()}/></InternalReportMode.Provider>;
  };
  const {rerender}=render(chapter(1));
  const original=await screen.findByRole('textbox',{name:'Step 2 Result'});
  expect(field('2 Comment').placeholder).not.toBe('Pass');
  rerender(chapter(2));
  expect(field('2 Result')).toBe(original);
  temperature=[check];
  rerender(chapter(3,'one'));
  await waitFor(()=>expect(field('2 Comment').placeholder).toBe('Pass'));
  temperature=[check,{...check,source_token:'other',max_rise:'24'}];
  rerender(chapter(4,'one','two'));
  await waitFor(()=>expect(field('2 Comment').placeholder).not.toBe('Pass'));
  expect(field('2 Result').value).toBe('20 °C');
  expect(checkWorksheet).toHaveBeenCalledTimes(3);
  expect(confirmExecution).not.toHaveBeenCalled();
});
it.each(['clear','withdraw','management'])('invalidates the %s confirmation on a new execution snapshot',async action=>{
  saved=[{...draft(blank,'No detriment','Pass'),decision,tested_confirmation:true}];
  await show();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  fireEvent.click(screen.getByText('Correct a record'));
  const withdraw=action==='withdraw';
  fireEvent.click(screen.getByRole('button',{name:withdraw?'Withdraw confirmation':'Correct execution'}));
  const old=screen.getByRole('button',{name:withdraw?'Withdraw for step 1':'Record Not tested'});
  const remote=progress();
  if (action==='management') remote.management_revision=4;
  else {
    remote.revision++;
    remote.rows[0]={...remote.rows[0],state:'not_tested',effective_tested:false};
  }
  const calls=vi.mocked(getTested).mock.calls.length;
  vi.mocked(getTested).mockResolvedValue(remote);
  fireEvent(window,new Event('focus'));
  await waitFor(()=>expect(vi.mocked(getTested).mock.calls.length).toBeGreaterThan(calls));
  if (action!=='management') expect(await screen.findByText('Not tested')).toBeTruthy();
  await waitFor(()=>expect(old.isConnected).toBe(false));
  fireEvent.click(old);
  expect(recordTested).not.toHaveBeenCalled();
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
});

it('records an explicitly reviewed execution correction only as clear',async()=>{
  await show();
  vi.mocked(recordTested).mockResolvedValue({...progress(),changed:1,snapshot_failed:false});
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  fireEvent.click(screen.getByText('Correct a record'));
  fireEvent.click(screen.getByRole('button',{name:'Correct execution'}));
  fireEvent.click(screen.getByRole('button',{name:'Record Not tested'}));
  await waitFor(()=>expect(recordTested).toHaveBeenCalledOnce());
  expect(vi.mocked(recordTested).mock.calls[0][1]).toMatchObject({action:'clear',row_id:'v1',revision:1});
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('formats 20 only from the current source and confirms the exact reading in one group request',async()=>{
  rows=[blank,rise];
  saved=[{...draft(blank,'No detriment','Pass'),decision}];
  temperature=[check];
  await show();
  set('2 Result','20');
  expect(field('2 Result').value).toBe('20 °C');
  expect(field('2 Comment').value).toBe('');
  expect(field('2 Comment').placeholder).toBe('Pass');
  fireEvent.click(header());
  await waitFor(()=>expect(confirmExecution).toHaveBeenCalledOnce());
  expect(vi.mocked(confirmExecution).mock.calls[0][1].rows.find(r=>r.step_token==='2')).toMatchObject({
    result:'20 °C',observation:'20 °C',observation_mode:'result',comment:'Pass',source_token:'verified',outcome:'pass',
  });
  expect(field('1 Result').value).toBe('No detriment');
});

it.each([{...check,max_rise:'19'}, {...check,source_token:undefined}, {...check,issue:'Missing samples.'},
  {...check,max_rise:'30'}, {...check,unit:undefined}])('withholds Pass for missing, conflicting or out-of-range data %o',async record=>{
  rows=[blank,rise];temperature=[record];
  await show();
  set('2 Result',record.max_rise==='30'?'30':'20');
  expect(field('2 Comment').placeholder).toBe('');
  if(!record.unit) expect(field('2 Result').value).toBe('20');
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('keeps a pending retest editable without offering an ineffective individual confirmation',async()=>{
  pendingRetest=blank.row_id;
  saved=[draft(blank,'No detriment','Pass')];
  await show();
  fireEvent.click(await screen.findByRole('button',{name:'Review step 1'}));
  expect(screen.queryByRole('button',{name:'Confirm Tested · Pass'})).toBeNull();
  expect(screen.getByText('Retest required · Manage in Workspace')).toBeTruthy();
  expect(screen.getByLabelText('Tested · Step 1')).toHaveProperty('disabled',true);
  expect(screen.getByLabelText('Tested · Step 2')).toHaveProperty('disabled',false);
  expect(field('1 Result').readOnly).toBe(false);
  expect(field('1 Comment').value).toBe('Pass');
  expect(screen.getByRole('button',{name:'Separate observation'})).toBeTruthy();
  expect(header().disabled).toBe(false);
  expect(confirmExecution).not.toHaveBeenCalled();
  expect(recordTested).not.toHaveBeenCalled();
});

it('does not reinstate a historical Pass while waiting for the retest details',async()=>{
  groupWait=new Promise(()=>{});
  const data=progress();
  const issue='Retest required. Check the outstanding retest in Test Status.';
  data.rows[0].confirmation_issue=issue;
  vi.mocked(getTested).mockResolvedValue(data);
  saved=[{...draft(blank,'No detriment','Pass'),decision}];
  await show();
  await screen.findByText(issue);
  expect(screen.getByLabelText('Tested · Step 1')).toHaveProperty('checked',false);
  expect(screen.getByLabelText('Tested · Step 1')).toHaveProperty('disabled',true);
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  expect(screen.queryByText(/Confirmed · Pass/)).toBeNull();
  expect(screen.queryByRole('button',{name:'Confirm Tested · Pass'})).toBeNull();
  expect(field('1 Result').value).toBe('No detriment');
  expect(confirmExecution).not.toHaveBeenCalled();
});

it.each([0,1])('rejects a late pre-retest group even with an execution revision gap of %i',async gap=>{
  saved=[{...draft(blank,'No detriment','Pass'),decision}];
  await show();
  const checkbox=screen.getByLabelText('Tested · Step 1');
  await waitFor(()=>expect(checkbox).toHaveProperty('checked',true));
  fireEvent.click(screen.getByRole('button',{name:'Details for step 1'}));
  expect(screen.getByText(/Confirmed · Pass/)).toBeTruthy();
  const data=progress();
  data.management_revision=4;
  data.revision=1+gap;
  data.rows[0].confirmation_issue='Retest required. Check the outstanding retest in Test Status.';
  vi.mocked(getTested).mockResolvedValue(data);
  let release!:(old:unknown)=>void;
  groupWait=new Promise(resolve=>{release=resolve;});
  fireEvent.focus(window);
  await waitFor(()=>expect(checkbox).toHaveProperty('checked',false));
  await act(async()=>release({...identity,confirmed_matrix_id:'plan',revision:1,management_revision:3,
    groups:[{group_id:'g',summary:{},status:'in_progress',steps:progress().rows}]}));
  expect(checkbox).toHaveProperty('checked',false);
  expect(checkbox).toHaveProperty('disabled',true);
  expect(screen.queryByText(/Confirmed · Pass/)).toBeNull();
  expect(screen.queryByRole('button',{name:'Confirm Tested · Pass'})).toBeNull();
  expect(field('1 Comment').value).toBe('Pass');
  expect(confirmExecution).not.toHaveBeenCalled();
  expect(recordTested).not.toHaveBeenCalled();
});

async function openProgress(){
  fireEvent.click(screen.getByText('Group tools'));
  fireEvent.click(await screen.findByText('Report progress'));
  return screen.getByLabelText('Report progress');
}

function noCurrentPass(){
  const box=screen.getByLabelText('Tested · Step 2') as HTMLInputElement;
  const report=screen.getByLabelText('Report progress');
  expect(report.textContent).not.toContain('1/3 confirmed');
  expect(report.textContent).toContain('saved');
  expect(box.checked).toBe(false);
  expect(box.disabled).toBe(true);
  expect(box.closest('tr')?.getAttribute('data-outcome')).toBeNull();
  expect(screen.queryByText(/Confirmed · Pass/)).toBeNull();
  expect(screen.queryByRole('button',{name:'Confirm Tested · Pass'})).toBeNull();
  expect(field('2 Result').value).toBe('No damage');
  expect(field('2 Comment').value).toBe('Pass');
  expect(field('2 Result').readOnly).toBe(false);
}

it('waits for the first execution read before presenting a saved standalone decision as current',async()=>{
  saved=[{...draft(heat,'No damage','Pass'),decision}];
  let send!:(snapshot:TestedSnapshot)=>void;
  vi.mocked(getTested).mockImplementationOnce(()=>new Promise(resolve=>{send=resolve;}));
  render(<InternalReportMode.Provider value><ResultsWorksheet projectId="direct" matrixId="plan"
    target={null}/></InternalReportMode.Provider>);
  fireEvent.click(await screen.findByRole('button',{name:'Details for step 2'}));
  expect(screen.getByText('Checking Tested progress…')).toBeTruthy();
  await openProgress();
  noCurrentPass();
  await act(async()=>send(progress()));
  expect(await screen.findByText(/Confirmed · Pass/)).toBeTruthy();
  expect(screen.getByLabelText('Tested · Step 2')).toHaveProperty('checked',true);
});

it('distinguishes an unavailable Tested read from real unknown execution and retains the retest text on retry',async()=>{
  pendingRetest=heat.row_id;
  saved=[draft(blank,'No detriment','Pending'),{...draft(heat,'No damage','Pass'),decision}];
  await show();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  await screen.findByText('Retest required · Manage in Workspace');
  expect((await openProgress()).textContent).toContain('0/3 confirmed');
  const active=field('2 Result');
  act(()=>active.focus());
  active.setSelectionRange(1,4,'backward');
  vi.mocked(getTested).mockRejectedValueOnce(new Error('503'));
  fireEvent.focus(window);
  const retry=await screen.findByRole('button',{name:'Refresh progress'});
  noCurrentPass();
  expect(screen.getByLabelText('Report progress').textContent).toContain('Tested unavailable');
  expect(screen.queryByText('Execution not recorded')).toBeNull();
  expect(screen.getByLabelText('Tested · Step 2').getAttribute('aria-description')).toBe('Tested unavailable');
  expect([active.selectionStart,active.selectionEnd,active.selectionDirection]).toEqual([1,4,'backward']);
  unrecorded=blank.row_id;
  fireEvent.click(retry);
  await screen.findByText('Retest required · Manage in Workspace');
  expect(screen.getByText('Execution not recorded')).toBeTruthy();
  expect(screen.getByLabelText('Report progress').textContent).toContain('0/3 confirmed');
  noCurrentPass();
  expect(recordTested).not.toHaveBeenCalled();
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('holds an observed retest across a stale execution response and the next focus refresh',async()=>{
  saved=[{...draft(heat,'No damage','Pass'),decision}];
  await show();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  expect(await screen.findByText(/Confirmed · Pass/)).toBeTruthy();
  expect((await openProgress()).textContent).toContain('1/3 confirmed');
  const old=progress();
  const latest={...progress(),management_revision:4};
  latest.rows[1].confirmation_issue='Retest required. Check the outstanding retest in Test Status.';
  const group={...identity,confirmed_matrix_id:'plan',revision:1,management_revision:4,
    groups:[{group_id:'g',summary:{},status:'retest_required',steps:latest.rows.map((item,i)=>i===1?{...item,retest_id:'round-3'}:item)}]};
  groupWait=Promise.resolve(group);
  let send!:(snapshot:TestedSnapshot)=>void;
  const delay=()=>vi.mocked(getTested).mockImplementationOnce(()=>new Promise(resolve=>{send=resolve;}));
  delay();
  fireEvent.focus(window);
  await screen.findByText('Retest required · Manage in Workspace');
  await act(async()=>send(old));
  noCurrentPass();
  let respond!:(reply:unknown)=>void;
  groupWait=new Promise(resolve=>{respond=resolve;});
  delay();
  fireEvent.focus(window);
  noCurrentPass();
  expect(screen.getByLabelText('Report progress').textContent).toContain('Checking Tested progress…');
  await act(async()=>send(latest));
  noCurrentPass();
  await act(async()=>respond(group));
  await screen.findByText('Retest required · Manage in Workspace');
  noCurrentPass();
  expect(confirmExecution).not.toHaveBeenCalled();
  expect(recordTested).not.toHaveBeenCalled();
});

it('opens a completed retest at the current measurement and confirms only that explicit reading',async()=>{
  rows=[blank,rise];
  saved=[draft(rise,'24 °C','Pass')];
  temperature=[{...check,after_retest:true,source:'retest.csv',max_rise:'24',source_token:'second'}];
  await show();
  const confirm=()=>screen.queryByRole('button',{name:'Confirm retest · Pass'});
  expect(screen.getByText('Review after retest')).toBeTruthy();
  fireEvent.click(screen.getByRole('checkbox',{name:'Tested · Step 2'}));
  expect(confirmExecution).not.toHaveBeenCalled();
  expect(screen.getByText(/retest.csv/)).toBeTruthy();
  expect(confirm()).toBeTruthy();
  set('2 Result','22');
  expect(confirm()).toBeNull();
  set('2 Result','24');
  set('2 Comment','Pending');
  expect(confirm()).toBeNull();
  set('2 Comment','Pass');
  await waitFor(()=>expect(confirm()?.hasAttribute('disabled')).toBe(false));
  fireEvent.click(confirm()!);
  await waitFor(()=>expect(confirmExecution).toHaveBeenCalledOnce());
  expect(vi.mocked(confirmExecution).mock.calls[0][1]).toMatchObject({mode:'row',rows:[{
    reviewed:true,source_token:'second',step_token:'2',outcome:'pass',comment:'Pass',result:'24 °C',
  }]});
  await waitFor(()=>expect(confirm()).toBeNull());
});

it('withholds ordinary suggestions and confirmation when a completed retest lacks a new source',async()=>{
  rows=[blank,rise];
  saved=[draft(rise,'20 °C','Pass')];
  temperature=[{...check,source_token:undefined,issue:'Import the retest measurements.',after_retest:true}];
  await show();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  expect(screen.queryByRole('button',{name:'Confirm retest · Pass'})).toBeNull();
  set('2 Comment','');
  expect(field('2 Comment').placeholder).toBe('');
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('compares competing temperature sources without writing or inheriting a value until Tested',async()=>{
  rows=[blank,rise];
  temperature=[{...check,source_token:undefined,max_rise:undefined,issue:'Multiple measurements.',options:[
    {source:'A.xlsx',locator:'Sheet1!A5',max_rise:'23',source_token:'a'},
    {source:'B.xlsx',locator:'Sheet2!B6',max_rise:'20',source_token:'b'},
  ]}];
  await show();
  set('2 Result','20');
  expect(field('2 Comment').placeholder).toBe('');
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  fireEvent.click(screen.getByRole('radio',{name:/23 °C A.xlsx · Sheet1!A5/}));
  expect(field('2 Result').value).toBe('20 °C');
  expect(field('2 Comment').placeholder).toBe('');
  fireEvent.click(screen.getByRole('radio',{name:/20 °C B.xlsx · Sheet2!B6/}));
  expect(field('2 Comment').placeholder).toBe('Pass');
  expect(confirmExecution).not.toHaveBeenCalled();
  fireEvent.click(header());
  await waitFor(()=>expect(confirmExecution).toHaveBeenCalledOnce());
  const sent=vi.mocked(confirmExecution).mock.calls[0][1].rows;
  expect(sent.find(r=>r.step_token==='2')).toMatchObject({result:'20 °C',comment:'Pass',source_token:'b'});
  expect(sent.find(r=>r.step_token==='1')?.source_token).toBeUndefined();
});

it.each(['Fail','Failed'])('keeps explicit %s on a joint confirmation while skipping an unchanged valid step',async word=>{
  saved=[{...draft(blank,'No detriment','Pass'),decision}];
  await show();
  set('2 Result','Crack across the contact surface');
  set('2 Comment',word);
  fireEvent.click(header());
  await waitFor(()=>expect(confirmExecution).toHaveBeenCalledOnce());
  const sent=vi.mocked(confirmExecution).mock.calls[0][1];
  expect(sent.rows.map(row=>row.row_id)).toEqual(['heat','v2']);
  expect(sent.rows[0]).toMatchObject({comment:word,outcome:'fail',observation:'Crack across the contact surface'});
  await waitFor(()=>expect((screen.getByLabelText('Tested · Step 2') as HTMLInputElement).checked).toBe(true));
  expect(field('2 Comment').value).toBe(word);
  expect(field('2 Comment').closest('tr')?.dataset.outcome).toBe('Fail');
});

it('refreshes the denominator when an inherited N/A is cleared in the same window',async()=>{
  unrecorded=heat.row_id;
  saved=[{...draft(heat,'','N/A'),excluded_from_execution:true,observation_mode:'separate',
    observation:'No mating pair in this sample'}];
  vi.mocked(getTested).mockImplementation(async()=>{
    const view=progress();
    if (saved[0].excluded_from_execution) {
      view.rows[1]={...view.rows[1],restriction:'not_applicable',eligible:false,blocked:'Marked not applicable.'};
    }
    return view;
  });
  vi.mocked(saveWorksheetDraft).mockImplementation(async(_,row)=>{
    saved=[receipt(row)];
    return saved[0];
  });
  await show();
  fireEvent.click(screen.getByText('Group tools'));
  const count=await screen.findByTitle('Execution progress only');
  expect(count.textContent).toContain('2/2 tested');
  expect(screen.getByText('Not applicable')).toBeTruthy();
  set('2 Comment','');
  fireEvent.blur(field('2 Comment'));
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  await waitFor(()=>expect(count.textContent).toContain('2/3 tested'));
  expect(screen.queryByText('Not applicable')).toBeNull();
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('asks only for the reason for N/A and sends it only on the single-step action',async()=>{
  await show();
  set('2 Comment','N/A');
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  const button=screen.getByRole('button',{name:'Confirm N/A'}) as HTMLButtonElement;
  expect(button.disabled).toBe(true);
  fireEvent.change(screen.getByRole('textbox',{name:'Reason for N/A'}),{target:{value:'No mating pair in this sample'}});
  expect(confirmExecution).not.toHaveBeenCalled();
  fireEvent.click(button);
  await waitFor(()=>expect(confirmExecution).toHaveBeenCalledOnce());
  const sent=vi.mocked(confirmExecution).mock.calls[0][1];
  expect(sent.mode).toBe('row');
  expect(sent.rows).toHaveLength(1);
  expect(sent.rows[0]).toMatchObject({row_id:'heat',comment:'N/A',outcome:'not_applicable',reviewed:true,
    observation:'No mating pair in this sample',observation_mode:'separate'});
});

it.each([
  {data:{...check,source_token:undefined,issue:'Check the three samples.'},input:'20 °C',message:'Check the three samples.'},
  {data:{...check,source_token:undefined,issue:'Review the source measurement and its confirmed outcome.'},
    input:'30 °C',message:'Pass requires a temperature rise below 30 °C.'},
  {data:check,input:'20.5 °C',message:'Check this reading against the measured peak of 20.0 °C.'},
])('retains the specific reason after a skipped group confirmation for $input',async({data,input,message})=>{
  rows=[blank,rise];temperature=[data];
  saved=[draft(rise,input,'')];
  await show();
  vi.mocked(confirmExecution).mockImplementationOnce(async(_,request)=>({
    ...progress(),changed:0,request_id:request.request_id,
    skipped:[{group_id:'g',row_id:'heat',step_token:'2',reason:'Decision pending. Record testing separately or complete this step.'}],
    confirmed:request.rows.filter(r=>r.step_token!=='2').map(row=>({...receipt(row),tested_confirmation:true,decision})),
  }));
  fireEvent.click(header());
  await waitFor(()=>expect(screen.getByLabelText('Tested · Step 1')).toHaveProperty('checked',true));
  expect(screen.getByText(message).closest('tr')).toBe(field('2 Result').closest('tr'));
  expect(screen.queryByText('Tested · Decision pending')).toBeNull();
  expect(field('2 Result').value).toBe(input);
  expect(field('2 Comment').placeholder).toBe('');
  expect(screen.getByLabelText('Tested · Step 2')).toHaveProperty('checked',false);
  if (data.source_token) {
    set('2 Result','20');
    expect(screen.queryByText(message)).toBeNull();
    await waitFor(()=>expect(field('2 Comment').placeholder).toBe('Pass'));
    expect(confirmExecution).toHaveBeenCalledOnce();
  }
});

async function changedCondition(otherEdit=false) {
  const reason='Test condition · Report 450A · Matrix 500 A. Check this step.';
  rows=[blank,{...rise,condition:'500 A'}];
  temperature=[{...check,source_token:undefined,issue:'Check the measured current.'}];
  const row={...draft(rise,otherEdit?'21 °C':'20 °C','Pass'),basis:'body',base_result:'20 °C',base_comment:'Pass',
    body_basis_review:!otherEdit,word_state:'conflict' as const,word_reason:reason,
    quick_issue:'Review the current test scope and evidence before saving.'};
  saved=[row];
  const data=drafts();
  data.adoption!.basis='body';
  vi.mocked(checkWorksheet).mockImplementation(async()=>({drafts:data,word:{
    ...identity,status:'current',basis:'body',notice:'',file_name:'',groups:[{label:'1',
      headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:rows.map(step=>[step.token,step.test,step.requirement,step.description,
        step.token==='2'?(otherEdit?'23 °C':row.result):'',step.token==='2'?row.comment:''])}]}}));
  await show();
  return reason;
}

it('shows different saved text and test conditions together when both changed',async()=>{
  const reason=await changedCondition(true);
  expect(screen.getByText('Compare the two edits before saving this step.')).toBeTruthy();
  expect(field('2 Result').value).toBe('21 °C');
  expect(field('2 Result').disabled).toBe(true);
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  expect(screen.getByText(reason)).toBeTruthy();
  expect(screen.getByText('23 °C')).toBeTruthy();
  expect(screen.getByText('Keep my input')).toBeTruthy();
  expect(screen.getByText('Use current report')).toBeTruthy();
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('identifies changed conditions before and after a skipped check without asking which identical text to keep',async()=>{
  const reason=await changedCondition();
  const expectReason=()=>{
    expect(screen.getByText(reason).closest('tr')).toBe(field('2 Result').closest('tr'));
    expect(screen.getByLabelText('Tested · Step 2')).toHaveProperty('checked',false);
    expect(field('2 Result')).toHaveProperty('disabled',false);
    expect(field('2 Comment').value).toBe('Pass');
  };
  expectReason();
  fireEvent.click(screen.getByRole('button',{name:'Details for step 2'}));
  expect(screen.queryByText('Use current report')).toBeNull();
  expect(screen.queryByText('Keep my input')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Close details'}));
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(confirmExecution).not.toHaveBeenCalled();
  vi.mocked(confirmExecution).mockImplementationOnce(async(_,request)=>({
    ...progress(),changed:0,request_id:request.request_id,
    skipped:[{group_id:'g',row_id:'heat',step_token:'2',reason:'Compare the Chapter 4 samples and Chapter 5 conditions with the Matrix.'}],
    confirmed:request.rows.filter(r=>r.step_token!=='2').map(r=>({...receipt(r),tested_confirmation:true,decision})),
  }));
  fireEvent.click(header());
  await waitFor(()=>expect(screen.getByLabelText('Tested · Step 1')).toHaveProperty('checked',true));
  expectReason();
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('displays a Pending skip only on the affected row and retains independent accepted rows',async()=>{
  await show();
  vi.mocked(confirmExecution).mockImplementationOnce(async(_,request)=>({
    ...progress(),changed:0,request_id:request.request_id,
    skipped:[{group_id:'g',row_id:'heat',step_token:'2',reason:'Decision pending. Record testing separately or complete this step.'}],
    confirmed:request.rows.filter(r=>r.step_token!=='2').map(row=>({...receipt(row),tested_confirmation:true,decision})),
  }));
  set('2 Comment','Pending');
  fireEvent.click(header());
  await waitFor(()=>expect(vi.mocked(confirmExecution)).toHaveBeenCalledOnce());
  const reason=await screen.findByText('Tested · Decision pending');
  expect(screen.getByLabelText('Tested · Step 2').getAttribute('aria-description'))
    .toContain('Tested · Decision pending');
  expect(screen.queryByText(/Record testing separately/)).toBeNull();
  expect(reason.closest('tr')).toBe(field('2 Result').closest('tr'));
  expect(vi.mocked(confirmExecution).mock.calls[0][1].rows[1].outcome).toBeUndefined();
  expect((screen.getByLabelText('Tested · Step 1') as HTMLInputElement).checked).toBe(true);
  expect((screen.getByLabelText('Tested · Step 2') as HTMLInputElement).checked).toBe(false);
  set('2 Comment','Refer');
  expect(screen.queryByText('Tested · Decision pending')).toBeNull();
  await act(async()=>{});
});

it.each(['Fail','Failed','FAIL','Failed.',' failed。 '])('keeps the original failure wording "%s" on menu confirmation',async word=>{
  saved=[draft(blank,'A visible crack',word)];
  await show();
  key('1 Comment','ArrowDown',{altKey:true});
  expect(screen.getByRole('option',{selected:true}).textContent).toBe('Fail');
  key('1 Comment','Enter');
  expect(field('1 Comment').value).toBe(word);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('offers a single failure choice and preserves native composition and identical confirmed values',async()=>{
  saved=[{...draft(blank,'No detriment','Pass'),decision}];
  await show();
  key('1 Comment','ArrowDown',{altKey:true});
  expect(screen.getAllByRole('option').map(item=>item.textContent)).toEqual(['Pass','Fail','N/A','Pending','Refer','Acceptable']);
  key('1 Comment','Enter');
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect((screen.getByLabelText('Tested · Step 1') as HTMLInputElement).checked).toBe(true);
  const cell=field('2 Result');act(()=>cell.focus());
  fireEvent.compositionStart(cell);
  key('2 Result','Enter');
  expect(document.activeElement).toBe(cell);
  fireEvent.compositionEnd(cell);
  key('2 Result','Enter',{shiftKey:true});
  expect(document.activeElement).toBe(cell);
  key('2 Result','Enter');
  expect(document.activeElement).toBe(field('3 Result'));
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('retains a valid legacy decision in regular type and only records missing execution on a group check',async()=>{
  rows=[blank,{...heat,condition_review:'Check transfer time against the application form and the actual test.'}];
  saved=[{...draft(blank,'No detriment','Pass'),decision},{...draft(heat,'No damage','Pass'),decision,version:17}];
  unrecorded='heat';
  await show();
  const row=field('2 Result').closest('tr')!;
  expect(row.dataset.unconfirmed).toBe('false');
  expect(within(row).queryByText(/Check transfer time/)).toBeNull();
  expect(within(row).queryByRole('button',{name:'Review step 2'})).toBeNull();
  const checkbox=screen.getByLabelText('Tested · Step 2') as HTMLInputElement;
  expect(checkbox.checked).toBe(false);
  expect(recordTested).not.toHaveBeenCalled();
  const previous=saved[1];
  vi.mocked(confirmExecution).mockImplementationOnce(async(_,command)=>{
    unrecorded=undefined;
    return {...progress(),revision:2,changed:1,request_id:command.request_id,confirmed:[previous],skipped:[]};
  });
  fireEvent.click(header());
  await waitFor(()=>expect(checkbox.checked).toBe(true));
  const command=vi.mocked(confirmExecution).mock.calls[0][1];
  expect(command.rows).toHaveLength(1);
  expect(command.rows[0]).toMatchObject({row_id:'heat',expected_version:17,result:'No damage',comment:'Pass'});
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('undoes an unsent list change on a previously confirmed cell without undoing Tested or the signature',async()=>{
  saved=[{...draft(blank,'No detriment','Pass'),decision}];
  await show();
  const cell=field('1 Comment');
  act(()=>cell.focus());
  key('1 Comment','ArrowDown',{altKey:true});
  key('1 Comment','ArrowDown');
  key('1 Comment','Enter');
  expect(cell.value).toBe('Fail');
  expect(field('1 Result').closest('tr')?.dataset.unconfirmed).toBe('true');
  key('1 Comment','z',{ctrlKey:true});
  expect(cell.value).toBe('Pass');
  expect((screen.getByLabelText('Tested · Step 1') as HTMLInputElement).checked).toBe(true);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(recordTested).not.toHaveBeenCalled();
  expect(confirmExecution).not.toHaveBeenCalled();
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
  await act(async()=>{});
});

it('protects composition on Enter, Tab, Esc, the Comment list and the first following character',async()=>{
  await show();
  const cell=field('1 Result');
  act(()=>cell.focus());
  fireEvent.compositionStart(cell);
  set('1 Result','表面正常');
  for (const current of ['Enter','Tab','Escape','ArrowDown']) {
    key('1 Result',current,{altKey:current==='ArrowDown',isComposing:true});
    expect(document.activeElement).toBe(cell);
  }
  expect(screen.queryByRole('listbox')).toBeNull();
  fireEvent.compositionEnd(cell);
  key('1 Result','Enter',{keyCode:229});
  expect(document.activeElement).toBe(cell);
  set('1 Result','表面正常1');
  key('1 Result','Tab');
  expect(document.activeElement).toBe(field('1 Comment'));
  key('1 Comment','ArrowDown',{altKey:true});
  key('1 Comment','Tab');
  expect(field('1 Comment').value).toBe('');
  expect(document.activeElement).toBe(field('2 Result'));
  expect(cell.value).toBe('表面正常1');
  expect(confirmExecution).not.toHaveBeenCalled();
  await act(async()=>{});
});

it('keeps 40 consecutive Result/Comment cells in tab order across the two actual group sizes',async()=>{
  const makeGroup=(id:string,count:number)=>({id,label:id,
    rows:Array.from({length:count},(_,index)=>({...heat,row_id:id+'-'+index,token:String(index+1)}))});
  const groups=[makeGroup('1',9),makeGroup('2',11)];
  vi.mocked(getWorksheet).mockResolvedValue({...identity,revision:1,groups});
  vi.mocked(getTested).mockResolvedValue({...progress(),scopes:{'1':'a','2':'b'},rows:groups.flatMap(group=>
    group.rows.map(row=>({group_id:group.id,row_id:row.row_id,step_token:row.token,state:'unknown' as const,
      eligible:true,effective_tested:false})))});
  render(<InternalReportMode.Provider value>
    <ResultsWorksheet projectId="direct" matrixId="plan" target={null}/>
  </InternalReportMode.Provider>);
  await screen.findByRole('textbox',{name:'Step 1 Result'});
  const counts=[];
  for(const group of groups) {
    if(group.id==='2') fireEvent.change(screen.getByLabelText('Current group'),{target:{value:group.id}});
    const cells=screen.getAllByRole('textbox') as HTMLTextAreaElement[];
    expect(cells).toHaveLength(group.rows.length*2);
    act(()=>cells[0].focus());
    let hops=0;
    for(const cell of cells.slice(0,-1)) {
      expect(document.activeElement).toBe(cell);
      fireEvent.keyDown(cell,{key:'Tab'});
      hops++;
    }
    expect(document.activeElement).toBe(cells.at(-1));
    expect(cells.every(cell=>!cell.value)).toBe(true);
    counts.push(hops);
  }
  expect(counts).toEqual([17,21]);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(confirmExecution).not.toHaveBeenCalled();
  await act(async()=>{});
});

it('undoes a list selection after draft persistence as a new edit, without restoring the former signature',async()=>{
  saved=[{...draft(blank,'No detriment','Pass'),decision}];
  await show();
  key('1 Comment','ArrowDown',{altKey:true});
  key('1 Comment','ArrowDown');
  key('1 Comment','Enter');
  key('1 Comment','Tab');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  key('2 Result','z',{ctrlKey:true});
  expect(field('1 Comment').value).toBe('Pass');
  expect((screen.getByLabelText('Tested · Step 1') as HTMLInputElement).checked).toBe(false);
  expect(recordTested).not.toHaveBeenCalled();
  expect(confirmExecution).not.toHaveBeenCalled();
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
  await act(async()=>{});
});
