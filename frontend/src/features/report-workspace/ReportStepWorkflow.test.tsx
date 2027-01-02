import '../../api/runtime.testHelpers';
import {runtimeLocalStorage} from '../../runtimeEnvironment';
import {act,cleanup,fireEvent,render,screen,waitFor,within} from '@testing-library/react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {useState} from 'react';
import {ApiRequestError} from '../../api/client';
import {changeReportStepPlan,getReportStepPlan,type PlanGroup,type PlanStep,type ReportStepPlan} from '../../api/reportStepPlan';
import {checkWorksheet,getWorksheet,saveWorksheetDraft,saveWorksheetDetails,getDetailReferences,
  type WorksheetDraft,type WorksheetPlan,type ExecutionDetail} from '../../api/resultsWorksheet';
import {getTested,recordTested} from '../../api/tested';
import type {ChapterEdit} from '../../api/reportChapters';
import * as authoring from '../../api/reportAuthoring';
import {InternalReportMode} from './reportContentMode';
import {ReportTablesEditor} from './ReportTablesEditor';
import ResultsWorksheet from './ResultsWorksheet';
import {newDetail} from './executionDetails';

vi.mock('../../api/reportStepPlan',()=>({getReportStepPlan:vi.fn(),changeReportStepPlan:vi.fn()}));
vi.mock('../../api/resultsWorksheet',()=>({getWorksheet:vi.fn(),checkWorksheet:vi.fn(),saveWorksheetDraft:vi.fn(),
  saveWorksheetDetails:vi.fn(),getDetailReferences:vi.fn(),getWorksheetDrafts:async()=>drafts()}));
vi.mock('../../api/tested',()=>({getTested:vi.fn(),recordTested:vi.fn(),listenTested:()=>()=>{}}));
vi.mock('../../currentUser',()=>({useCurrentProfile:()=>({profile:{display_name:''},loaded:true,busy:false,error:null})}));
vi.mock('../../api/client',async base=>({...await base<typeof import('../../api/client')>(),getGroupCompletion:async()=>({
  ...identity,confirmed_matrix_id:identity.matrix_id,revision:1,management_revision:1,
  groups:plan.groups.map(group=>({group_id:group.id,summary:{},status:'in_progress',steps:progress().rows.filter(r=>r.group_id===group.id)})),
})}));

const identity={project_id:'DL-2026-04-015',matrix_id:'confirmed'};
const visual='Visual Examination';
const thermal='Temperature rise (Post MFG)';
function item(group:string,sequence:number,test:string,index:number,requirement:string,condition=''):PlanStep {
  return {test,row_id:'row-'+index,token:String(sequence),sequence,step_id:group+'-'+sequence,scope_id:group+'-run-'+sequence,
    method_index:index,sequence_row_index:index,method:index===0?'EIA-364-18B':'Method',condition,requirement,description:test};
}
function group(id:string):PlanGroup {
  return {id,label:id.slice(1),steps:[item(id,1,visual,0,'No detrimental condition','10x min magnification'),
    item(id,2,'LLCR',1,'Initial ≤0.25mΩ','20mV max'),item(id,3,thermal,2,'≤30°C','75 A'),
    item(id,4,'Contact Resistance',3,'≤15mV','75 A'),item(id,5,visual,0,'No detrimental condition','10x min magnification')]};
}
let plan:ReportStepPlan;
let saved:WorksheetDraft[];
let missingParent: {detail_id:string;label:string}[]|undefined;
function sheet():WorksheetPlan {
  return {...identity,revision:plan.revision,groups:plan.groups.map(g=>({...g,rows:g.steps.map(s=>({...s,
    qualitative:s.test===visual,normal_result:s.test===visual?'No detriment':undefined}))}))};
}
function drafts() {
  return {...identity,current_execution:true,editable:true,plan_editable:true,reason:'',rows:saved,review_token:'current',
    adoption:{basis:'none',token:'draft',can_save:false,message:'',ready:0,written:0,outdated:0,conflicts:0}};
}
function progress() {
  return {...identity,current_execution:true,revision:1,matrix_revision:plan.revision,management_revision:1,
    scopes:{g7:'7',g8:'8'},group_counts:{},rows:plan.groups.flatMap(g=>g.steps.map(step=>({
      group_id:g.id,row_id:step.row_id,step_token:step.token,state:'unknown' as const,eligible:true,effective_tested:false,
      missing_records:g.id==='g7' && step.token==='3'?missingParent:undefined})))};
}
function draft(group_id:string,execution_details?:ExecutionDetail[]):WorksheetDraft {
  return {group_id,row_id:'row-2',step_token:'3',current_execution:true,basis:'none',base_result:'',base_comment:'',
    decision:null,version:1,result:execution_details?'':'≤12.6°C@75A',comment:execution_details?'':'Pass',observation:'',execution_details};
}
const button=(name:string|RegExp)=>screen.getByRole('button',{name});
const click=(name:string|RegExp)=>fireEvent.click(button(name));
const text=(label:string)=>screen.getByRole('textbox',{name:label}) as HTMLTextAreaElement;
const input=(label:string,value:string)=>fireEvent.change(text(label),{target:{value}});
const panel=()=>within(screen.getByRole('dialog'));
async function show(group='g7') {
  const move=vi.fn();
  await act(async()=>{
    render(<InternalReportMode.Provider value>
      <ResultsWorksheet projectId={identity.project_id} matrixId={identity.matrix_id}
        target={{projectId:identity.project_id,matrix:identity.matrix_id,group,row:'row-0',token:'1'}}
        reportSave={{slot:null,onMatrixMove:move}}/>
    </InternalReportMode.Provider>);
  });
  await screen.findByRole('button',{name:'Details for step 1'});
  return move;
}
beforeEach(()=>{
  missingParent=undefined;
  vi.resetAllMocks();sessionStorage.clear();localStorage.clear();window.history.replaceState({},'');
  plan={matrix_id:identity.matrix_id,revision:4,groups:[group('g7'),group('g8')]};saved=[];
  vi.mocked(getWorksheet).mockImplementation(async()=>sheet());
  vi.mocked(getTested).mockImplementation(async()=>progress());
  vi.mocked(getReportStepPlan).mockImplementation(async()=>plan);
  vi.mocked(checkWorksheet).mockImplementation(async()=>({drafts:drafts(),
    word:{...identity,basis:'none',status:'none',notice:'',file_name:'',groups:[]}}));
  vi.mocked(saveWorksheetDetails).mockImplementation(async(_,request)=>{
    const row={...draft(request.group_id,request.execution_details.map(item=>item.detail_id===request.adopt_into?
      {...item,result:'≤12.6°C@75A',comment:'Pass',done:true,outcome:'pass'}:item)),version:request.expected_version+1};
    saved=[row];
    return row;
  });
});
afterEach(()=>{cleanup();vi.restoreAllMocks();sessionStorage.clear();localStorage.clear();});

it('separates group ordering from substeps and uses the exact parent with a numeric footnote',async()=>{
  const parent=plan.groups[0].steps[2];
  Object.assign(parent,{token:'3(1)',display_number:'3',description:thermal+' (1)',generated_note:'(1)'});
  saved=[{...draft('g7',[newDetail({test:'MFG'}),newDetail({test:'Temperature rise'})]),step_token:'3(1)'}];
  await show();
  expect(button('Group step 3 actions').textContent).toBe('3');
  expect(screen.queryByRole('button',{name:'Remove test step 3'})).toBeNull();
  expect(fireEvent.contextMenu(text('Step 3-2 Result'))).toBe(true);
  expect(fireEvent.contextMenu(text('Step 4 Result'))).toBe(true);
  expect(screen.queryByText('Insert below')).toBeNull();
  fireEvent.contextMenu(button('Group step 3 actions').closest('tr')!.cells[1]);
  click('Insert above');
  await screen.findByText('Group 7 · Step 3 · '+thermal);
  expect(screen.getByText('Group 7 · New Step 3')).toBeTruthy();
  click('Cancel');
  click('Group step 3 actions');
  click('Move down');
  await screen.findByText('Group 7 · Step 3 → 4');
  click('Cancel');
  click('Group step 3 actions');
  click('Duplicate step');
  await screen.findByText('Group 7 · New Step 4');
  expect(text('Step Description').value).toBe('');
  expect(screen.getByText(/Matrix note \(1\) stays/)).toBeTruthy();
  click('Cancel');
  click('Group step 3 actions');
  click('Delete step');
  await screen.findByText('Group 7 · Remove Step 3');
  click('Cancel');
  click('Add substep 3-3');
  expect(text('3-3 Test')).toBeTruthy();
  expect(screen.queryByText('Insert below')).toBeNull();
  click('Cancel');
  expect(changeReportStepPlan).not.toHaveBeenCalled();
  expect(saveWorksheetDetails).not.toHaveBeenCalled();
});

it('protects the last main step consistently while still allowing an insertion and substeps',async()=>{
  plan.groups[0].steps=plan.groups[0].steps.slice(0,1);
  await show();
  click('Group step 1 actions');
  expect(button('Delete step').title).toMatch(/Keep at least one step/);
  for (const action of ['Move up','Move down','Delete step']) expect(button(action)).toHaveProperty('disabled',true);
  expect(button('Insert above')).toHaveProperty('disabled',false);
  expect(button('Insert below')).toHaveProperty('disabled',false);
  fireEvent.keyDown(document.activeElement!,{key:'Escape'});
  click('Details for step 1');
  expect(button('Remove test step')).toHaveProperty('disabled',true);
  expect(button('Move test step')).toHaveProperty('disabled',true);
  click('Add substep 1-1');
  expect(text('1-1 Test')).toBeTruthy();
  expect(getReportStepPlan).not.toHaveBeenCalled();
});

it('supports keyboard and pointer ordering without moving past the group ends',async()=>{
  await show();
  fireEvent.keyDown(button('Group step 1 actions'),{key:'F10',shiftKey:true});
  expect(button('Move up')).toHaveProperty('disabled',true);
  expect(document.activeElement).toBe(button('Insert above'));
  fireEvent.keyDown(document.activeElement!,{key:'ArrowUp'});
  expect(document.activeElement).toBe(button('Delete step'));
  fireEvent.keyDown(document.activeElement!,{key:'Escape'});
  expect(document.activeElement).toBe(button('Group step 1 actions'));
  fireEvent.contextMenu(button('Group step 5 actions'));
  expect(button('Move down')).toHaveProperty('disabled',true);
  click('Move up');
  await screen.findByText('Group 7 · Step 5 → 4');
  vi.mocked(changeReportStepPlan).mockResolvedValueOnce({...plan,revision:5});
  click('Apply');
  await waitFor(()=>expect(changeReportStepPlan).toHaveBeenCalledExactlyOnceWith(
    identity.project_id,expect.objectContaining({action:'move',step_ids:['g7-5'],position:4})));
});

it('keeps the ordinary worksheet quiet and inserts a reused method once with focus on the new empty result',async()=>{
  saved=[draft('g7',[{...newDetail({test:'MFG'}),result:'Slight discoloration'}])];
  const refreshed=await show();
  expect(getReportStepPlan).not.toHaveBeenCalled();
  expect(getDetailReferences).not.toHaveBeenCalled();
  click('Group step 2 actions');
  click('Insert below');
  fireEvent.change(await screen.findByLabelText('Test'),{target:{value:visual}});
  expect(text('Method').value).toBe('EIA-364-18B');
  expect(screen.getByText(/1, 5 → 1, 3, 6/)).toBeTruthy();
  click('Cancel');
  expect(changeReportStepPlan).not.toHaveBeenCalled();
  click('Group step 2 actions');click('Insert below');
  fireEvent.change(await screen.findByLabelText('Test'),{target:{value:visual}});
  vi.mocked(changeReportStepPlan).mockRejectedValueOnce(new Error('Resolve the current draft in Matrix.'));
  click('Apply');
  await screen.findByText(/Resolve the current draft/);
  expect(screen.getByLabelText('Test')).toHaveProperty('value',visual);
  vi.mocked(changeReportStepPlan).mockImplementationOnce(async()=>{
    const next=plan.groups[0].steps.slice();
    next.splice(2,0,{...next[0],step_id:'new',scope_id:'new-execution'});
    plan={...plan,revision:5,target:{group_id:'g7',row_id:'row-0',step_token:'3'},groups:[
      {...plan.groups[0],steps:next.map((s,i)=>({...s,sequence:i+1,token:String(i+1)}))},plan.groups[1]]};
    saved=[{...saved[0],step_token:'4'}];
    return plan;
  });
  click('Apply');
  const added=await screen.findByRole('textbox',{name:'Step 3 Result'});
  await waitFor(()=>expect(document.activeElement).toBe(added));
  expect(added).toHaveProperty('value','');
  expect(text('Step 4-1 Result').value).toBe('Slight discoloration');
  expect(refreshed).toHaveBeenCalledTimes(1);
  expect(changeReportStepPlan).toHaveBeenLastCalledWith(identity.project_id,expect.objectContaining({
    revision:4,action:'insert',group_id:'g7',position:3,test:visual,method:'EIA-364-18B'}));
});

it('keeps deletion off the main row and removes only the selected occurrence via the menu after Apply',async()=>{
  const refreshed=await show();
  expect(screen.queryByRole('button',{name:/Remove test step \d/})).toBeNull();
  expect(button('Add substep 1-1')).toBeTruthy();
  fireEvent.contextMenu(button('Group step 1 actions'));
  click('Delete step');
  await screen.findByText('Group 7 · Step 1 · '+visual);
  expect(document.activeElement).toBe(button('Cancel'));
  click('Cancel');
  expect(changeReportStepPlan).not.toHaveBeenCalled();
  click('Group step 1 actions');
  click('Delete step');
  await screen.findByText('Group 7 · Step 1 · '+visual);
  vi.mocked(changeReportStepPlan).mockImplementationOnce(async()=>{
    const remaining=plan.groups[0].steps.slice(1).map((s,i)=>({...s,sequence:i+1,token:String(i+1)}));
    plan={...plan,revision:5,groups:[{...plan.groups[0],steps:remaining},plan.groups[1]]};
    return plan;
  });
  click('Apply');
  await waitFor(()=>expect(refreshed).toHaveBeenCalledTimes(1));
  await waitFor(()=>expect(document.activeElement).toBe(text('Step 1 Result')));
  expect(changeReportStepPlan).toHaveBeenCalledExactlyOnceWith(identity.project_id,expect.objectContaining({
    revision:4,action:'remove',step_ids:['g7-1']}));
  expect(screen.queryByRole('button',{name:'Group step 5 actions'})).toBeNull();
  expect(button('Group step 4 actions').closest('tr')?.textContent).toContain(visual);
});

it('can remove an empty detail from its own row without deleting the parent or a recorded sibling',async()=>{
  const recorded={...newDetail({test:'Temperature rise'}),result:'12.6°C',comment:'Pass',done:true};
  saved=[draft('g7',[newDetail({test:'MFG'}),recorded])];
  await show();
  expect(button('Remove execution detail 3-2')).toHaveProperty('disabled',true);
  click('Remove execution detail 3-1');
  expect(screen.getByRole('dialog').textContent).toContain('3-1 · MFG');
  click('Cancel');
  expect(saveWorksheetDetails).not.toHaveBeenCalled();
  click('Remove execution detail 3-1');
  click('Apply');
  await waitFor(()=>expect(screen.queryByRole('dialog')).toBeNull());
  expect(saveWorksheetDetails).toHaveBeenCalledTimes(1);
  expect(vi.mocked(saveWorksheetDetails).mock.calls[0][1].execution_details)
    .toEqual([expect.objectContaining({detail_id:recorded.detail_id,result:'12.6°C',done:true})]);
  expect(text('Step 3-1 Result').value).toBe('12.6°C');
  expect(changeReportStepPlan).not.toHaveBeenCalled();
});

it('expands one result into three details, retains 3-2, and leaves Step 4 independent',async()=>{
  saved=[draft('g7')];
  const basis='c151e3'.padEnd(64,'0');
  vi.mocked(checkWorksheet).mockImplementation(async()=>{
    const data=drafts();
    return {drafts:{...data,plan_editable:true,blocked:[],adoption:{...data.adoption,basis},
      rows:data.rows.map(row=>({...row,basis}))},
      word:{...identity,status:'current',basis,generated_layout:true,notice:'',file_name:'',
        groups:sheet().groups.map(g=>({label:g.label,
          headers:['Step','Test','Requirement','Step Description','Result','Comment'],
          rows:g.rows.map(row=>[row.token,row.test,row.requirement,row.description,'',''])}))}};
  });
  vi.mocked(getTested).mockImplementation(async()=>{
    const data=progress();
    return {...data,rows:data.rows.map(row=>row.group_id==='g7' && row.step_token==='3' &&
      saved[0].execution_details?.length ? {...row,blocked:'Edit Done on the execution details for this step.'}:row)};
  });
  await show();
  click('Add substep 3-1');
  click('Paste rows');
  input('Excel rows · Test, Requirement, Step Description, Condition',
    'MFG\tNo damage\t96 h unmated\nTemperature rise\t≤30°C\tTemperature rise\t75 A\nVoltage Drop Profiling\tRecord test data');
  click('Add rows');
  const selection=panel().getByRole('combobox',{name:'Keep existing result in'}) as HTMLSelectElement;
  expect(selection.selectedOptions[0].textContent).toBe('3-2 · Temperature rise');
  click('Apply');
  await waitFor(()=>expect(screen.queryByRole('dialog')).toBeNull());
  expect(text('Step 3-2 Result').value).toBe('≤12.6°C@75A');
  expect(text('Step 4 Result').value).toBe('');
  expect(screen.queryByRole('textbox',{name:'Step 3 Result'})).toBeNull();
  expect(screen.queryByRole('checkbox',{name:'Done · Step 3'})).toBeNull();
  for(const token of ['3-1','3-2','3-3']) {
    expect(text('Step '+token+' Result').disabled).toBe(false);
    expect(text('Step '+token+' Comment').disabled).toBe(false);
    expect(screen.getByRole('checkbox',{name:'Done · Step '+token})).toHaveProperty('disabled',false);
  }
  input('Step 3-3 Result','Details see Table 2');
  fireEvent.keyDown(text('Step 3-3 Result'),{key:'Tab'});
  expect(document.activeElement).toBe(text('Step 3-3 Comment'));
  fireEvent.keyDown(text('Step 3-3 Comment'),{key:'ArrowDown',altKey:true});
  fireEvent.click(screen.getByRole('option',{name:'Refer'}));
  await waitFor(()=>expect(saveWorksheetDetails).toHaveBeenCalledTimes(2));
  const sent=vi.mocked(saveWorksheetDetails).mock.calls[1][1];
  expect(sent.execution_details[2]).toMatchObject({test:'Voltage Drop Profiling',result:'Details see Table 2',comment:'Refer',done:true});
  expect(sent.adopt_into).toBeUndefined();
  await waitFor(()=>expect(text('Step 3-3 Result').disabled).toBe(false));
  cleanup();
  await show();
  expect(text('Step 3-3 Result').value).toBe('Details see Table 2');
  expect(text('Step 3-1 Result').disabled).toBe(false);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(recordTested).not.toHaveBeenCalled();
  expect(changeReportStepPlan).not.toHaveBeenCalled();
});

it('assigns the retained report and a conflicting worksheet draft to two explicit destinations',async()=>{
  saved=[{...draft('g7'),result:'No detriment'}];
  const original={group_id:'g7',row_id:'row-2',step_token:'3',condition:'10x min magnification',plan_condition:'Stereo',
    result:' detrimental condition observed.',comment:'Acceptable',has_draft:true,same_draft:false};
  vi.mocked(checkWorksheet).mockImplementation(async()=>({drafts:{...drafts(),details_editable:true,detail_originals:[original]},
    word:{...identity,basis:'none',status:'none',notice:'',file_name:'',groups:[]}}));
  await show();
  click('Add substep 3-1');
  input('3-1 Test','Report inspection');click('Add detail');input('3-2 Test','Worksheet inspection');
  const worksheet=panel().getByLabelText('Keep existing result in') as HTMLSelectElement;
  const report=panel().getByLabelText('Keep original report text in') as HTMLSelectElement;
  expect(button('Apply')).toHaveProperty('disabled',true);
  fireEvent.change(worksheet,{target:{value:worksheet.options[2].value}});
  expect(report.options[2].disabled).toBe(true);
  fireEvent.change(report,{target:{value:report.options[1].value}});
  click('Apply');
  await waitFor(()=>expect(saveWorksheetDetails).toHaveBeenCalledTimes(1));
  const sent=vi.mocked(saveWorksheetDetails).mock.calls[0][1];
  expect(sent).toMatchObject({adopt_into:sent.execution_details[1].detail_id,original_into:sent.execution_details[0].detail_id,
    original_result:original.result,original_comment:'Acceptable',original_condition:original.condition});
});

it('edits an ordinary historical confirmation in place and retains its trace after splitting',async()=>{
  const history={outcome:'pass' as const,confirmed_by:'Engineer',confirmed_at:'2026-12-01T10:00:00Z',
    result:'No detriment',comment:'Pass',version:19};
  const parent={...draft('g7'),row_id:'row-0',step_token:'1',version:19,result:'No detriment',
    historical_decision:history,auto_comment:true};
  saved=[parent];
  vi.mocked(saveWorksheetDraft).mockImplementation(async(_,request)=>{
    const reply={...parent,...request,version:request.expected_version+1,historical_decision:history};
    saved=[reply];return reply;
  });
  vi.mocked(saveWorksheetDetails).mockImplementation(async(_,request)=>{
    const reply={...saved[0],result:'',comment:'',version:request.expected_version+1,
      execution_details:request.execution_details.map(d=>d.detail_id===request.adopt_into?
        {...d,result:'Housing cracked',comment:'Fail'}:d)};
    saved=[reply];return reply;
  });
  await show();
  input('Step 1 Result','Housing cracked');
  expect(text('Step 1 Comment').value).toBe('');
  input('Step 1 Comment','Fail');
  await waitFor(()=>expect(saved[0].result).toBe('Housing cracked'));
  click('Add substep 1-1');
  input('1-1 Test',visual);click('Add detail');input('1-2 Test','Housing inspection');
  const keep=panel().getByLabelText('Keep existing result in') as HTMLSelectElement;
  fireEvent.change(keep,{target:{value:keep.options[2].value}});
  click('Apply');
  await screen.findByRole('textbox',{name:'Step 1-2 Result'});
  cleanup();await show();
  expect(text('Step 1-2 Result').value).toBe('Housing cracked');
  expect(text('Step 1-2 Comment').value).toBe('Fail');
  expect(text('Step 1-1 Result').value).toBe('');
  click('Details for step 1');
  fireEvent.click(screen.getByText('Historical confirmation'));
  expect(screen.getByText('Result · No detriment')).toBeTruthy();
  expect(screen.getByText('Comment · Pass')).toBeTruthy();
  expect(saveWorksheetDetails).toHaveBeenCalledTimes(1);
  expect(changeReportStepPlan).not.toHaveBeenCalled();
});

it('keeps an added detail when the other window updates only a reading before Apply',async()=>{
  const row={...newDetail({test:'Temperature rise'}),result:'12.7°C',comment:'Pass',done:true};
  const base={...draft('g7',[row]),step_id:'step',execution_scope_id:'scope'};
  saved=[base];
  await show();
  click('Add substep 3-2');
  input('3-2 Test',visual);
  input('3-2 Step Description','Final housing check');
  saved=[{...base,version:2,execution_details:[{...row,result:'13.2°C'}]}];
  vi.mocked(saveWorksheetDetails).mockRejectedValueOnce(new ApiRequestError('Another window saved first',409,{}));
  click('Apply');
  fireEvent.click(await screen.findByRole('button',{name:'Keep new rows and saved results'}));
  expect(text('3-2 Step Description').value).toBe('Final housing check');
  expect(saveWorksheetDetails).toHaveBeenCalledOnce();
  click('Apply');
  await waitFor(()=>expect(saveWorksheetDetails).toHaveBeenCalledTimes(2));
  expect(vi.mocked(saveWorksheetDetails).mock.calls[1][1]).toMatchObject({
    expected_version:2,execution_details:[{detail_id:row.detail_id,result:'13.2°C',done:true},
      {test:visual,description:'Final housing check',result:'',done:false}]});
});

it('opens a collapsed issue, records N/A only with a reason and restores the observation',async()=>{
  saved=[draft('g7',[newDetail({test:'MFG'}),{...newDetail({test:'Temperature rise'}),result:'35°C@75A',
    comment:'Pass',done:true,outcome:'review',issue:'35°C exceeds the 30°C limit.'}])];
  await show();
  click('Collapse step 3 execution details');
  expect(screen.queryByRole('textbox',{name:'Step 3-2 Result'})).toBeNull();
  click('Check 3-2');
  input('Customer exemption','Customer letter');
  expect(text('Step 3-2 Result').value).toBe('35°C@75A');
  click('Mark N/A');
  expect(button('Confirm N/A')).toHaveProperty('disabled',true);
  input('Reason for N/A','Sample unavailable');
  click('Confirm N/A');
  await waitFor(()=>expect(saveWorksheetDetails).toHaveBeenCalledTimes(1));
  expect(vi.mocked(saveWorksheetDetails).mock.calls[0][1].execution_details[1]).toMatchObject({
    result:'35°C@75A',exclusion_reason:'Sample unavailable'});
  click('Details for step 3-2');
  click('Restore detail');
  await waitFor(()=>expect(saveWorksheetDetails).toHaveBeenCalledTimes(2));
  expect(text('Step 3-2 Result').value).toBe('35°C@75A');
});

it('links two same-name Group 8 details to the same table with distinct stages',async()=>{
  saved=[draft('g8',['Temperature rise','Voltage Drop Profiling','Steady State Current',
    'Current Cycling','Steady State Current'].map(test=>newDetail({test})))];
  vi.mocked(getDetailReferences).mockResolvedValue({references:[{kind:'table',id:'table-id',label:'Table 6'}]});
  await show('g8');
  for(const [token,stage] of [['3-3','Initial'],['3-5','After Current Cycling']]) {
    click('Details for step '+token);
    click('Link reference');
    const reference=await screen.findByRole('combobox',{name:'Reference'});
    fireEvent.change(reference,{target:{value:'0'}});
    input('Section or stage',stage);
    click('Add link');
  }
  await waitFor(()=>expect(saveWorksheetDetails).toHaveBeenCalled());
  const rows=vi.mocked(saveWorksheetDetails).mock.calls.at(-1)![1].execution_details;
  expect(rows[2].references?.[0]).toMatchObject({id:'table-id',section:'Initial'});
  expect(rows[4].references?.[0]).toMatchObject({id:'table-id',section:'After Current Cycling'});
  expect(rows[2].detail_id).not.toBe(rows[4].detail_id);
});

it('can build several empty rows first, copy structure, order them and enter sample allocation',async()=>{
  const prior=newDetail({test:'Current Cycling',method:'EIA-364',description:'See Fig. 4',samples:'See Table 4'});
  saved=[draft('g8',[{...prior,
    result:'Measured',comment:'Pass',done:true,customer_exemption:'Old',references:[{id:'a',kind:'figure',label:'Fig. 4'}]}])];
  await show();
  click('Add substep 3-1');
  click('Add detail');
  expect(text('3-2 Test')).toBeTruthy();
  input('3-1 Test','MFG');
  click('Copy from step…');
  const source=panel().getByRole('combobox',{name:'Copy structure only'}) as HTMLSelectElement;
  fireEvent.change(source,{target:{value:source.options[1].value}});
  click('Copy details');
  expect(text('3-2 Test').value).toBe('Current Cycling');
  expect(text('3-2 Step Description').value).toBe('');
  click('Move 3-2 up');
  fireEvent.click(panel().getAllByText('Details',{selector:'summary',exact:true})[0]);
  expect(screen.getByLabelText('3-1 Sample allocation')).toHaveProperty('value','');
  fireEvent.change(screen.getByLabelText('3-1 Sample allocation'),{target:{value:'Samples A and B'}});
  fireEvent.click(screen.getByRole('checkbox',{name:'Expand in Test Record'}));
  click('Apply');
  await waitFor(()=>expect(saveWorksheetDetails).toHaveBeenCalledOnce());
  const command=vi.mocked(saveWorksheetDetails).mock.calls[0][1];
  expect(command.expand_record).toBe(true);
  expect(command.execution_details[0]).toMatchObject({test:'Current Cycling',samples:'Samples A and B',result:'',comment:'',done:false});
  expect(command.execution_details[0].references).toBeUndefined();
  expect(command.execution_details[0].customer_exemption).toBeUndefined();
  expect(command.execution_details[0].detail_id).not.toBe(prior.detail_id);
});

it('adds and edits details on a legacy plan without loading or writing the plan',async()=>{
  const reason='Resolve the existing draft in Matrix before editing the plan.';
  vi.mocked(checkWorksheet).mockImplementation(async()=>({
    drafts:{...drafts(),plan_editable:false,plan_blocked:reason,details_editable:true},
    word:{...identity,basis:'none',status:'none',notice:'',file_name:'',groups:[]},
  }));
  saved=[draft('g7')];
  await show();
  click('Group step 3 actions');
  expect(button('Insert below')).toHaveProperty('disabled',true);
  expect(screen.getByText(reason)).toBeTruthy();
  fireEvent.keyDown(document.activeElement!,{key:'Escape'});
  expect(document.activeElement).toBe(button('Group step 3 actions'));
  click('Add substep 3-1');
  input('3-1 Test','MFG');
  click('Add detail');
  input('3-2 Test','Temperature rise');
  click('Apply');
  await waitFor(()=>expect(screen.queryByRole('dialog')).toBeNull());
  expect(text('Step 3-2 Result').value).toBe('≤12.6°C@75A');
  input('Step 3-1 Result','No damage');
  await waitFor(()=>expect(saveWorksheetDetails).toHaveBeenCalledTimes(2));
  cleanup();
  await show();
  expect(text('Step 3-1 Result').value).toBe('No damage');
  expect(text('Step 3-2 Result').disabled).toBe(false);
  click('Details for step 3');
  expect(button('Edit test step')).toHaveProperty('disabled',true);
  expect(screen.getByText(reason)).toBeTruthy();
  click('Edit execution details');
  expect(text('3-1 Test').value).toBe('MFG');
  click('Cancel');
  expect(getReportStepPlan).not.toHaveBeenCalled();
  expect(changeReportStepPlan).not.toHaveBeenCalled();
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('keeps a correction row when an adopted result has since been cleared',async()=>{
  saved=[{...draft('g7',[newDetail({test:'MFG'})]),detail_origin:'saved-source'}];
  await show();
  click('Details for step 3');
  click('Edit execution details');
  expect(button('Remove detail 3-1')).toHaveProperty('disabled',true);
  expect(screen.getByText(/Keep one detail for the original report result/)).toBeTruthy();
  click('Add detail');
  expect(button('Remove detail 3-1')).toHaveProperty('disabled',false);
});

it.each([false,undefined])('explains blocked additions and keeps ordinary input when access is %s',async access=>{
  vi.mocked(checkWorksheet).mockResolvedValueOnce({drafts:{...drafts(),plan_editable:access},
    word:{...identity,basis:'none',status:'none',notice:'',file_name:'',groups:[]}});
  await show();
  expect(text('Step 1 Result').disabled).toBe(false);
  click('Add substep 3-1');
  expect(screen.queryByText('Insert below')).toBeNull();
  expect(button('Add substep 3-1').getAttribute('aria-disabled')).toBe('true');
  expect(screen.getByText(/Open Matrix/)).toBeTruthy();
  fireEvent.keyDown(document.activeElement!,{key:'Escape'});
  expect(document.activeElement).toBe(button('Add substep 3-1'));
  expect(getReportStepPlan).not.toHaveBeenCalled();
});

it('respects a separate detail blocker even with plan access, including existing details',async()=>{
  const reason='Review the measurements in Details before changing execution details.';
  saved=[draft('g7',[newDetail({test:'MFG'})])];
  vi.mocked(checkWorksheet).mockResolvedValueOnce({drafts:{...drafts(),details_editable:false,details_blocked:reason},
    word:{...identity,basis:'none',status:'none',notice:'',file_name:'',groups:[]}});
  await show();
  expect(text('Step 3-1 Result').disabled).toBe(true);
  click('Group step 3 actions');
  expect(button('Insert below')).toHaveProperty('disabled',false);
  fireEvent.keyDown(document.activeElement!,{key:'Escape'});
  click('Add substep 3-2');
  expect(button('Add substep 3-2').getAttribute('aria-disabled')).toBe('true');
  expect(screen.getByText(reason)).toBeTruthy();
  click('Add substep 3-2');
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(saveWorksheetDetails).not.toHaveBeenCalled();
});

it('explains read-only status without exposing either write path',async()=>{
  const reason='This report is locked. Open the current report to edit.';
  vi.mocked(checkWorksheet).mockResolvedValueOnce({drafts:{...drafts(),details_editable:true,editable:false,reason},
    word:{...identity,basis:'none',status:'none',notice:'',file_name:'',groups:[]}});
  await show();
  click('Group step 3 actions');
  expect(button('Delete step')).toHaveProperty('disabled',true);
  expect(button('Delete step').title).toContain(reason);
  fireEvent.keyDown(document.activeElement!,{key:'Escape'});
  click('Add substep 3-1');
  expect(within(screen.getByRole('group',{name:'Add substep 3-1'})).getByText(reason)).toBeTruthy();
  expect(screen.queryByText('Insert below')).toBeNull();
  expect(button('Add substep 3-1').getAttribute('aria-disabled')).toBe('true');
  expect(getReportStepPlan).not.toHaveBeenCalled();
  expect(saveWorksheetDetails).not.toHaveBeenCalled();
});

it('explains a signed result before letting the operator start a split',async()=>{
  saved=[{...draft('g7'),decision:{outcome:'pass',confirmed_by:'Lab',confirmed_at:'2026-12-15'}}];
  await show();
  click('Add substep 3-1');
  expect(button('Add substep 3-1').getAttribute('aria-disabled')).toBe('true');
  expect(screen.getByText(/protected results.*Details/)).toBeTruthy();
  expect(saveWorksheetDetails).not.toHaveBeenCalled();
});

function tables(number:number,currentGroup?:string,edition?:{matrix_id:string;matrix_revision:number}) {
  const applied=vi.fn();
  const go=vi.fn();
  const change=vi.fn();
  const rows=number===4?[['Test Items','7','8'],[visual,'1,5','1,5'],['LLCR','2','2'],[thermal,'3','3']]:
    [['Test Items','Test Method','Condition','Requirement'],
      [visual,'EIA-364-18B','10x min magnification','No detrimental condition'],['LLCR','Method','20mV max','Initial ≤0.25mΩ']];
  const block={id:'table',kind:'table' as const,rows,editable:true,editable_cells:rows.map(line=>line.map(()=>true)),layout:[],notes:[]};
  function Chapter() {
    const [edits,set]=useState<Record<string,ChapterEdit>>({});
    return <ReportTablesEditor projectId={identity.project_id} chapter={{id:'chapter',title:'Tests',number,blocks:[block],...edition}}
      plan={{matrix:identity.matrix_id,currentGroup,applied,go}} edits={edits} cells={[]}
      change={next=>{set(next);change(next);}}/>;
  }
  render(<InternalReportMode.Provider value><Chapter/></InternalReportMode.Provider>);
  vi.mocked(changeReportStepPlan).mockResolvedValue({...plan,revision:5});
  return {applied,go,change};
}

it.each([4,5])('keeps typed Chapter %i input when a different window moved the same named steps',async number=>{
  tables(number,'g7',{matrix_id:identity.matrix_id,matrix_revision:plan.revision-1});
  const label=number===4?visual+' · Group 7':'LLCR · Requirement';
  const value=number===4?'1,3,6':'Initial ≤0.20mΩ';
  input(label,value);
  click(number===4?'Review sequence change · '+label:'Edit plan for LLCR');
  await screen.findByText(/Matrix changed/);
  expect(screen.queryByRole('button',{name:'Apply'})).toBeNull();
  click('Cancel');
  expect(text(label).value).toBe(value);
  expect(changeReportStepPlan).not.toHaveBeenCalled();
});

it('turns an unambiguous typed sequence into a single Matrix action and consumes just the edited cell',async()=>{
  const {change,applied}=tables(4);
  const cell=text(visual+' · Group 7');
  fireEvent.focus(cell);
  fireEvent.change(cell,{target:{value:'1,3,6'}});
  fireEvent.keyDown(cell,{key:'Enter'});
  await screen.findByText(/New Step 3/);
  expect(changeReportStepPlan).not.toHaveBeenCalled();
  click('Apply');
  await waitFor(()=>expect(applied).toHaveBeenCalledTimes(1));
  expect(changeReportStepPlan).toHaveBeenCalledWith(identity.project_id,expect.objectContaining({
    action:'insert',test:visual,position:3,group_id:'g7',revision:4}));
  expect(change).toHaveBeenLastCalledWith({});
});

it('reuses the local method but leaves the new LLCR description to the Matrix stage rules',async()=>{
  plan.groups[0].steps[1].description='Initial LLCR';
  plan.groups[1].steps[1].condition='Separate condition for Group 8';
  tables(4);
  input('LLCR · Group 7','2,4');
  fireEvent.keyDown(text('LLCR · Group 7'),{key:'Enter'});
  await screen.findByText(/New Step 4/);
  expect(panel().getByRole('textbox',{name:'Condition'})).toHaveProperty('value','20mV max');
  click('Apply');
  await waitFor(()=>expect(changeReportStepPlan).toHaveBeenCalledOnce());
  const command=vi.mocked(changeReportStepPlan).mock.calls[0][1];
  expect(command).toMatchObject({action:'insert',group_id:'g7',position:4,condition:'20mV max'});
  expect(command).not.toHaveProperty('description');
});

it('defaults Chapter 4 technical edits to the selected occurrence, keeping other groups intact',async()=>{
  tables(4);
  fireEvent.focus(text(visual+' · Group 7'));
  click('Edit test plan · '+visual+' · Group 7');
  fireEvent.change(await screen.findByRole('combobox',{name:'Occurrence'}),{target:{value:'g7-5'}});
  fireEvent.change(panel().getByRole('combobox',{name:'Action'}),{target:{value:'edit'}});
  expect(panel().getByRole('radio',{name:'This step'})).toHaveProperty('checked',true);
  fireEvent.change(panel().getByRole('textbox',{name:'Requirement'}),{target:{value:'Check after MFG'}});
  click('Apply');
  await waitFor(()=>expect(changeReportStepPlan).toHaveBeenCalledWith(identity.project_id,{
    matrix_id:identity.matrix_id,revision:4,action:'edit',step_ids:['g7-5'],requirement:'Check after MFG'}));
});

it('prefers a unique method in the current group when another group has a different method',async()=>{
  plan.groups[1].steps[1].condition='Separate condition for Group 8';
  await show();
  click('Group step 2 actions');click('Insert below');
  fireEvent.change(await screen.findByLabelText('Test'),{target:{value:'LLCR'}});
  expect(text('Condition').value).toBe('20mV max');
  input('Step Description','Additional LLCR reading');
  vi.mocked(changeReportStepPlan).mockResolvedValue({...plan,revision:5});
  click('Apply');
  await waitFor(()=>expect(changeReportStepPlan).toHaveBeenCalledWith(identity.project_id,expect.objectContaining({
    action:'insert',group_id:'g7',position:3,description:'Additional LLCR reading',condition:'20mV max'})));
});

it('never commits an ambiguous sequence until an action is chosen',async()=>{
  tables(4);
  input(visual+' · Group 7','1,3,5');
  fireEvent.keyDown(text(visual+' · Group 7'),{key:'Enter'});
  await screen.findByText(/do not identify one change/);
  expect(button('Apply')).toHaveProperty('disabled',true);
  click('Cancel');
  expect(text(visual+' · Group 7').value).toBe('1,3,5');
  expect(changeReportStepPlan).not.toHaveBeenCalled();
});

it('opens the exact occurrence in Chapter 6 and retains input when a Matrix draft blocks the plan',async()=>{
  const {go}=tables(4);
  const cell=text(visual+' · Group 7');
  fireEvent.focus(cell);
  click('Edit test plan · '+visual+' · Group 7');
  const picker=await screen.findByRole('combobox',{name:'Occurrence'});
  fireEvent.change(picker,{target:{value:'g7-5'}});
  click('Go to test results');
  expect(go).toHaveBeenCalledWith({group_id:'g7',row_id:'row-0',step_token:'5'});
  plan.blocked='Matrix has pending changes.';
  input(visual+' · Group 7','1,3,6');
  click('Review sequence change · '+visual+' · Group 7');
  await screen.findByText(/Matrix has pending changes/);
  expect(screen.getByRole('link',{name:'Open Matrix Editor'})).toHaveProperty('target','_blank');
  click('Cancel');
  expect(cell.value).toBe('1,3,6');
  expect(changeReportStepPlan).not.toHaveBeenCalled();
});

it('leaves wording alone and requires an explicit scope when Chapter 5 has no current group',async()=>{
  const {applied}=tables(5);
  input('LLCR · Requirement','Initial ≤0.20mΩ');
  expect(getReportStepPlan).not.toHaveBeenCalled();
  click('Edit plan for LLCR');
  await screen.findByRole('checkbox',{name:'Group 7 · Step 2'});
  expect(button('Apply')).toHaveProperty('disabled',true);
  fireEvent.click(screen.getByRole('checkbox',{name:'Group 7 · Step 2'}));
  click('Apply');
  await waitFor(()=>expect(applied).toHaveBeenCalled());
  expect(changeReportStepPlan).toHaveBeenCalledWith(identity.project_id,{
    matrix_id:identity.matrix_id,revision:4,action:'edit',step_ids:['g7-2'],requirement:'Initial ≤0.20mΩ'});
});

it('keeps generated Chapter 5 group labels out of a single requirement change',async()=>{
  plan.groups[1].steps[1].requirement='Final ≤0.17mΩ';
  tables(5,'g7');
  input('LLCR · Requirement','Group 7 · Step 2 — Initial ≤0.20mΩ\nGroup 8 · Step 2 — Final ≤0.17mΩ');
  click('Edit plan for LLCR');
  await screen.findByText(/Enter one requirement/);
  expect(button('Apply')).toHaveProperty('disabled',true);
  fireEvent.change(panel().getByRole('textbox',{name:'Requirement'}),{target:{value:'Initial ≤0.20mΩ'}});
  click('Apply');
  await waitFor(()=>expect(changeReportStepPlan).toHaveBeenCalledWith(identity.project_id,{
    matrix_id:identity.matrix_id,revision:4,action:'edit',step_ids:['g7-2'],requirement:'Initial ≤0.20mΩ'}));
});

it('defaults to the active group and reuses the condition decision without discarding its input',async()=>{
  const {applied}=tables(5,'g7');
  fireEvent.focus(text('LLCR · Condition'));
  click('Edit plan for LLCR');
  await screen.findByRole('radio',{name:'Group 7 only'});
  expect(screen.getByRole('radio',{name:'Group 7 only'})).toHaveProperty('checked',true);
  fireEvent.change(panel().getByRole('textbox',{name:'Condition'}),{target:{value:'10mV max'}});
  vi.mocked(changeReportStepPlan).mockRejectedValueOnce(new ApiRequestError('Review the condition',409,{
    code:'matrix_condition_change',message:'Review the condition',change_token:'check',steps:['Group 7 · Step 2']}));
  click('Apply');
  await screen.findByRole('heading',{name:'Which condition did you test?'});
  click('New test required');
  await waitFor(()=>expect(applied).toHaveBeenCalled());
  expect(changeReportStepPlan).toHaveBeenLastCalledWith(identity.project_id,{
    matrix_id:identity.matrix_id,revision:4,action:'edit',step_ids:['g7-2'],condition:'10mV max',
    condition_action:'retest',condition_token:'check'});
});

async function openWorkspace(options:{stale?:boolean;pending?:'chapter'|'photo';changedAgain?:boolean}={}) {
  const {ReportContentEditor}=await import('./ReportContentEditor');
  const {PreviewContext}=await import('./previewInputs');
  const report:authoring.ReportAuthoringState={
    project_id:identity.project_id,revision:3,sources:[],mappings:[],base_source_id:'approved',
    context:{dl_number:identity.project_id,matrix_id:identity.matrix_id,steps:[]},
    live:{status:'current',internal:true,current_workspace:true,structured_content:true,message:'',
      file_name:'Report.docx',protected:false,versions:[],legacy_purpose:'',generated_current:true},
    outputs:[{output_id:'saved',file_name:'Report.docx',operation:'prepare_base',status:'needs_review',
      issues:[],base_source_id:'approved',download_url:'/saved',artifact:{sha256:'internal'}}],
  };
  const table=(id:string,rows:string[][])=>({id,kind:'table' as const,editable:true,layout:[],
    rows,editable_cells:rows.map(row=>row.map(()=>true)),notes:[]});
  const edition={report_revision:3,report_output_id:'saved'};
  const after={report_revision:4,report_output_id:'updated'};
  plan={...plan,...edition,...(options.stale && {report_revision:4})};
  if (options.pending) {
    const {draftIdentity,emptyDraft,keyFor}=await import('./reportDrafts');
    const draft={...emptyDraft(report,{id:'other',title:'Other chapter',number:3,blocks:[]}),
      ...(options.pending==='photo'?{photoGroup:{id:'g7',matrix:identity.matrix_id},photoPlan:{groups:[]}}:
        {edits:{intro:{id:'intro',text:'Preserve this input'}}})};
    runtimeLocalStorage.setItem('report-drafts:'+identity.project_id,JSON.stringify({identity:draftIdentity(report),entries:{[keyFor(draft)]:draft}}));
  }
  const outline=vi.fn(async(_project:string,output_id:string,revision:number)=>{
    const names=[...new Set(plan.groups[0].steps.map(step=>step.test))];
    const sequence=names.map(test=>[test,...plan.groups.map(g=>g.steps.filter(s=>s.test===test).map(s=>s.token).join(','))]);
    const methods=names.map(test=>plan.groups[0].steps.find(s=>s.test===test)!);
    return {output_id,revision,chapters:[
      {id:'sequence',number:4,title:'4. Test sequence',blocks:[table('tests',[['Test Items','7','8'],...sequence])]},
      {id:'methods',number:5,title:'5. Test methods',blocks:[table('methods',[
        ['Test Items','Test Method','Condition','Requirement'],...methods.map(s=>[s.test,s.method,s.condition,s.requirement])])]},
      {id:'results',number:6,title:'6. Test results',blocks:[]},
    ]};
  });
  const changed=vi.fn();
  const read=vi.spyOn(authoring,'getReportAuthoring').mockImplementation(async()=>({...report,revision:after.report_revision,
    outputs:[{...report.outputs[0],output_id:after.report_output_id}],context:{...report.context,
    steps:plan.groups.flatMap(group=>group.steps.map(s=>({group_id:group.id,group_label:group.label,
      step_token:s.token,row_id:s.row_id,test_item:s.test})))}}));
  if (options.changedAgain) read.mockResolvedValueOnce({...report,revision:5});
  vi.mocked(changeReportStepPlan).mockImplementationOnce(async()=>{
    const g=plan.groups[0];
    const steps=g.steps.slice();
    steps.splice(2,0,{...steps[0],step_id:'new',scope_id:'new-scope'});
    plan={...plan,...after,revision:5,target:{group_id:'g7',row_id:'row-0',step_token:'3'},groups:[
      {...g,steps:steps.map((s,i)=>({...s,sequence:i+1,token:String(i+1)}))},plan.groups[1]]};
    return plan;
  });
  function Workspace() {
    const [state,replace]=useState(report);
    const [pending,setPending]=useState(false);
    return <InternalReportMode.Provider value><PreviewContext.Provider value={{onActiveChange:vi.fn()}}>
      <ReportContentEditor projectId={identity.project_id} state={state} initialChapter={6} disabled={pending}
        llcr={null} equipment={null} onChanged={next=>{changed(next);replace(next);}} beginOperation={()=>vi.fn()}
        saveRef={{current:null}} importActions={()=>null} onPrepareAction={vi.fn()} fileActions={null}
        onOpenReportInWord={vi.fn()} leaveTool={()=>true} worksheetDisabled={false} onWorksheetPendingChange={setPending}
        onDirtyChange={vi.fn()} readOutline={outline} showHeader={false} onHeaderShown={vi.fn()}
        handledLink="" setHandledLink={vi.fn()} onCompareProject={vi.fn()} revisionEditing={false} onRevisionEditingChange={vi.fn()}/>
    </PreviewContext.Provider></InternalReportMode.Provider>;
  }
  render(<Workspace/>);
  await screen.findByRole('textbox',{name:'Step 2 Result'});
  click('Group step 2 actions');
  await act(async()=>{click('Insert below');});
  return {changed,outline,edition};
}

it('refreshes all chapters only on the new report receipt after a plan change migrates linked data',async()=>{
  const {changed,outline,edition}=await openWorkspace();
  fireEvent.change(await screen.findByLabelText('Test'),{target:{value:visual}});
  click('Apply');
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(changeReportStepPlan).toHaveBeenCalledWith(identity.project_id,expect.objectContaining(edition));
  expect(changed.mock.lastCall![0].revision).toBe(4);
  expect(changed.mock.lastCall![0].outputs.at(-1).output_id).toBe('updated');
  expect(outline.mock.calls).toEqual([[identity.project_id,'saved',3],[identity.project_id,'updated',4]]);
  expect(changed.mock.lastCall![0].context.steps).toHaveLength(11);
  expect(changed.mock.lastCall![0].live.generated_current).toBe(false);
  await waitFor(()=>expect(text('Step 3 Result')).toBe(document.activeElement));
  const picker=screen.getByRole('combobox',{name:'Report section'});
  await waitFor(()=>expect(picker).toHaveProperty('disabled',false));
  fireEvent.change(picker,{target:{value:'sequence'}});
  await screen.findByDisplayValue('1,3,6');
  expect(text(thermal+' · Group 7').value).toBe('4');
  fireEvent.change(picker,{target:{value:'methods'}});
  await screen.findByRole('textbox',{name:visual+' · Test Method'});
  expect(screen.getAllByDisplayValue(visual)).toHaveLength(1);
  expect(changeReportStepPlan).toHaveBeenCalledOnce();
  expect(outline).toHaveBeenCalledTimes(2);
});

it('blocks a stale report before sending an edit command',async()=>{
  await openWorkspace({stale:true});
  await screen.findByText(/report changed/i);
  expect(screen.queryByRole('button',{name:'Apply'})).toBeNull();
  expect(changeReportStepPlan).not.toHaveBeenCalled();
});

it.each(['chapter','photo'] as const)('retains unrelated %s edits until they are saved',async pending=>{
  const {changed}=await openWorkspace({pending});
  fireEvent.change(await screen.findByLabelText('Test'),{target:{value:visual}});
  expect(button('Apply')).toHaveProperty('disabled',true);
  click('Cancel');
  expect(runtimeLocalStorage.getItem('report-drafts:'+identity.project_id)).toContain(pending==='photo'?'photoGroup':'Preserve this input');
  expect(changeReportStepPlan).not.toHaveBeenCalled();
  expect(changed).not.toHaveBeenCalled();
});

it('does not install a newer concurrent report or repeat an already accepted plan command on retry',async()=>{
  const {changed,outline}=await openWorkspace({changedAgain:true});
  fireEvent.change(await screen.findByLabelText('Test'),{target:{value:visual}});
  click('Apply');
  await screen.findByText(/report changed/i);
  expect(changed).not.toHaveBeenCalled();
  expect(outline).toHaveBeenCalledOnce();
  expect(screen.getByLabelText('Test')).toHaveProperty('value',visual);
  click('Retry refresh');
  await waitFor(()=>expect(changed).toHaveBeenCalledOnce());
  expect(changeReportStepPlan).toHaveBeenCalledOnce();
});

it('opens the exact F2 destination without fetching an empty evidence section',async()=>{
  const sources=vi.fn(()=>null);
  render(<InternalReportMode.Provider value><ResultsWorksheet projectId={identity.project_id}
    target={{projectId:identity.project_id,matrix:identity.matrix_id,group:'g8',row:'row-0',token:'5',panel:'details'}}
    sources={sources} matrixId={identity.matrix_id} reportSave={{slot:null}}/></InternalReportMode.Provider>);
  const region=await screen.findByRole('region',{name:'Step 5 · Visual Examination'});
  expect(region.closest('tr')?.previousElementSibling).toBe(text('Step 5 Result').closest('tr'));
  expect(within(region).queryByText(/View result sources/)).toBeNull();
  expect(sources).not.toHaveBeenCalled();
  fireEvent.keyDown(region,{key:'Escape'});
  expect(screen.queryByRole('region',{name:'Step 5 · Visual Examination'})).toBeNull();
});

it('opens the source panel directly for the exact measurement target',async()=>{
  const sources=vi.fn(()=> <span>Linked readings</span>);
  const data=sheet();
  Object.assign(data.groups[0].rows[1],{metrics:['llcr']});
  vi.mocked(getWorksheet).mockResolvedValue(data);
  const target={projectId:identity.project_id,matrix:identity.matrix_id,group:'g7',row:'row-1',token:'2',panel:'sources' as const};
  render(<InternalReportMode.Provider value><ResultsWorksheet projectId={identity.project_id}
    target={target} sources={sources} matrixId={identity.matrix_id} reportSave={{slot:null}}/></InternalReportMode.Provider>);
  expect(await screen.findByText('Linked readings')).toBeTruthy();
  expect(sources).toHaveBeenCalledWith(target);
  expect(button('Hide result sources')).toBeTruthy();
});


it('opens only the missing child of a repeated measurement and exposes data import',async()=>{
  const children=['Initial','Final'].map(description=>({...newDetail({test:'LLCR'}),description,
    result:'0.21 mΩ',comment:'Pass',done:true}));
  saved=[draft('g7',children)];
  missingParent=[{label:'LLCR',detail_id:children[1].detail_id}];
  const target={projectId:identity.project_id,matrix:identity.matrix_id,group:'g7',row:'row-2',token:'3',panel:'sources' as const};
  const open=vi.fn();
  render(<InternalReportMode.Provider value><ResultsWorksheet projectId={identity.project_id}
    target={target} onDataTools={open} matrixId={identity.matrix_id} reportSave={{slot:null}}/></InternalReportMode.Provider>);
  expect(await screen.findByRole('region',{name:'Details for 3-2'})).toBeTruthy();
  expect(screen.queryByRole('region',{name:'Details for 3-1'})).toBeNull();
  expect(button('Link reference')).toBeTruthy();
  click('Import data or reference a report');
  expect(open).toHaveBeenCalledWith(target);
});

it('offers only the retained file download for a linked detail, never an instrument block as a file id',async()=>{
  const references=[
    {kind:'source' as const,id:'source-1',label:'Initial workbook'},
    {kind:'source' as const,id:'measurement-2',label:'Force block'},
  ];
  saved=[draft('g7',[{...newDetail({test:'LLCR'}),references}])];
  await show();
  click('Details for step 3-1');
  const link=screen.getByRole('link',{name:'Initial workbook'});
  expect(link.hasAttribute('download')).toBe(true);
  expect(link.getAttribute('href')).toContain('/projects/DL-2026-04-015/report-workspace/authoring/sources/source-1/download');
  expect(screen.queryByRole('link',{name:'Force block'})).toBeNull();
});
