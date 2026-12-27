import {act, cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {checkQuickStep,checkWorksheet,getWorksheet,saveWorksheetDraft,submitWorksheetBatch,
  type WorksheetDraft,type WorksheetWrite} from '../../api/resultsWorksheet';
import {ApiRequestError} from '../../api/client';
import {confirmExecution,type TestedSnapshot} from '../../api/tested';
import ResultsWorksheet from './ResultsWorksheet';
import {getWorksheetBasis} from '../../api/worksheetBasis';

vi.mock('../../api/worksheetBasis',()=>({getWorksheetBasis:vi.fn()}));
import {ReportVisit} from './ReportVisit';

vi.mock('../../api/resultsWorksheet',() => ({checkQuickStep:vi.fn(),checkWorksheet:vi.fn(),getWorksheetDrafts:async()=>(await checkWorksheet('quick','m1',new AbortController().signal)).drafts,getWorksheet:vi.fn(),saveWorksheetDraft:vi.fn(),submitWorksheetBatch:vi.fn()}));
vi.mock('../../api/tested',()=>({confirmExecution:vi.fn(),publishTested:vi.fn(),getTested:async()=>{const data=testedSnapshot();await reads.tested;return data;},listenTested:()=>()=>{}}));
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
  return {...identity,result_confirmation:true,revision:1,management_revision:quick.managementRevision,
    scopes:{g:'scope'},rows:rowsForGroup,group_counts:{g:{total:2,applicable:2,eligible:2,tested:quick.eligible?2:1,
      unknown:0,not_tested:quick.eligible?0:1,incomplete:0,conflict:0,not_applicable:0}}};
}
function groupSnapshot(){
  const {project_id,matrix_id}=identity;
  const steps=testedSnapshot().rows.map((s,i)=>({...s,retest_id:i===0 && quick.retest?'r1':null,linked:i===0 && quick.temperature}));
  return {project_id,confirmed_matrix_id:matrix_id,revision:1,management_revision:quick.managementRevision,
    groups:[{group_id:'g',status:quick.hold?'on_hold':'in_progress',summary:{},steps}]};
}
const original={group_id:'g',row_id:'A',step_token:'3(a)',basis:'none',base_result:'',base_comment:'',
  observation_mode:'result' as const,result:'No detriment',observation:'No detriment',comment:'Pass',version:2,decision:null};
const metadata={revision:1,management_revision:2,scope:'scope',field:'comment' as const,review_token:'token'};
let saved:WorksheetDraft[];
const receipt=(r:WorksheetWrite)=>({...r,version:r.expected_version+1,decision:null});
const field=(name='3(a) Result')=>screen.getByRole('textbox',{name:'Step '+name}) as HTMLTextAreaElement;
const comment=()=>field('3(a) Comment');
const press=(input:HTMLElement,key:string,options:KeyboardEventInit={})=>fireEvent.keyDown(input,{key,...options});
function fill(input:HTMLTextAreaElement,text:string){fireEvent.change(input,{target:{value:text}});}
beforeEach(()=>{
  window.history.replaceState({},'');
  sessionStorage.clear();
  localStorage.clear();
  vi.resetAllMocks();
  vi.mocked(checkQuickStep).mockImplementation(async(project,matrix,step)=>({
    ...metadata,...step,project_id:project,matrix_id:matrix,
  }));
  reads={};
  quick=defaults;
  saved=[];
  vi.mocked(getWorksheet).mockResolvedValue({...identity,revision:1,groups:[{id:'g',label:'1',rows}]});
  vi.mocked(checkWorksheet).mockImplementation(async()=>({
    word:{...identity,basis:'none',status:'none',file_name:'',notice:'',groups:[]},
    drafts:{...identity,result_confirmation:true,editable:true,review_token:'token',reason:'',rows:saved,
      blocked:quick.temperature?[{row_id:'A',step_token:'3(a)',group_id:'g'}]:[],adoption:{
      token:'t',basis:'none',ready:0,written:0,outdated:0,conflicts:0,can_save:false,message:''}},
  }));
  vi.mocked(saveWorksheetDraft).mockImplementation(async(_,r)=>receipt(r));
  vi.mocked(submitWorksheetBatch).mockImplementation(async(_,batch)=>({batch_id:batch.batch_id,rows:batch.rows.map(receipt),skipped:[]}));
});
afterEach(()=>{cleanup();sessionStorage.clear();localStorage.clear();});
async function open(active=true) {
  const page=render(<ResultsWorksheet {...props}/>);
  const toggle=await screen.findByRole('button',{name:'Quick fill'});
  expect(toggle.getAttribute('aria-pressed')).toBe('false');
  if (active) fireEvent.click(toggle);
  await screen.findByPlaceholderText('No damage');
  act(()=>field().focus());
  return page;
}

it.each([props.target,{projectId:'quick',matrix:'m1',group:'g',row:'A',token:'3(a)'}])(
  'keeps both explicit worksheet choices through a save reload in this visit only, target %j',async target=>{
  const view=(visit:string,revision:number)=><ReportVisit key={visit} active
    report={<ResultsWorksheet key={revision} projectId="quick" target={target} matrixId={target?undefined:'m1'}
      reportRevision={revision}/>}>{null}</ReportVisit>;
  const root=render(view('current',1));
  const mode=()=>screen.findByRole('button',{name:'Quick fill'});
  const joint=()=>screen.getByLabelText('Confirm current results with Tested') as HTMLInputElement;
  const toggle=await mode();
  fireEvent.click(joint());
  fireEvent.click(toggle);
  expect(joint().checked).toBe(false);
  root.rerender(view('current',2));
  expect((await mode()).getAttribute('aria-pressed')).toBe('true');
  expect(joint().checked).toBe(false);
  await waitFor(()=>expect((screen.getByLabelText('Tested · Step 3(a)') as HTMLInputElement).checked).toBe(true));
  root.rerender(view('fresh',2));
  expect((await mode()).getAttribute('aria-pressed')).toBe('false');
  expect(joint().checked).toBe(true);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('opens the same exception again only for a fresh, explicit Matrix request',async()=>{
  HTMLDialogElement.prototype.showModal ??= function(){this.setAttribute('open','');};
  HTMLDialogElement.prototype.close ??= function(){this.removeAttribute('open');};
  const read=vi.mocked(getWorksheetBasis).mockRejectedValue(new Error('Check this source'));
  const step={projectId:'quick',matrix:'m1',group:'g',row:'A',token:'3(a)',basis:true};
  const jump={step,field:'result' as const};
  const view=(active:boolean,resumeCell?:typeof jump,uncertain=false)=><ReportVisit active={active}
    report={<ResultsWorksheet projectId="quick" matrixId="m1" target={step}
      reportSave={{slot:null,resumeCell,uncertain}}/>}>{null}</ReportVisit>;
  const root=render(view(true));
  const close=async()=>{
    await screen.findByText(/Unable to verify the engineering basis/);
    fireEvent.click(screen.getByRole('button',{name:'Back to step'}));
  };
  await close();
  root.rerender(view(false));
  root.rerender(view(true,jump));
  await close();
  root.rerender(view(false,jump));
  root.rerender(view(true,jump));
  expect(screen.queryByRole('dialog')).toBeNull();
  root.rerender(view(true,{...jump,step:{...step,basis:false}}));
  root.rerender(view(true,{...jump},true));
  expect(read).toHaveBeenCalledTimes(2);
  // A fresh chapter may mount with both the original link and the new
  // Matrix jump. The next plain Open report must not replay that link.
  root.unmount();
  const next=render(view(true,jump));
  await close();
  next.rerender(view(false));
  next.rerender(view(true));
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(read).toHaveBeenCalledTimes(3);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('confirms only the acknowledged subset with a single group gesture and preserves a rejected row',async()=>{
  const request=vi.mocked(confirmExecution);
  request.mockImplementation(async(_,command)=>{
    const [approved,skipped]=command.rows;
    saved=[{...approved,version:1,decision:{outcome:'pass',confirmed_at:'2026-12-26',confirmed_by:'Engineer'}}];
    return {...testedSnapshot() as TestedSnapshot,changed:0,request_id:command.request_id,confirmed:saved,
      skipped:[{...skipped,reason:'Review this observation individually.'}]};
  });
  await open(false);
  const checkbox=(name:string)=>screen.getByRole('checkbox',{name:'Tested · '+name}) as HTMLInputElement;
  const group=checkbox('Group 1');
  fireEvent.click(group);
  await screen.findByText(/Step 3-1 · Review this observation/);
  expect(request).toHaveBeenCalledTimes(1);
  expect(request.mock.calls[0][1]).toMatchObject({mode:'group',confirmed_by:'Engineer',scope:'scope',
    rows:[{result:'No detriment',comment:'Pass',observation:'No detriment'},{result:'No damage',comment:'Pass'}]});
  expect(field().value).toBe('No detriment');
  expect(field('3-1 Comment').value).toBe('');
  expect(checkbox('Step 3(a)').checked).toBe(true);
  expect(group.indeterminate).toBe(true);
  fill(field(),'Surface changed');
  expect(group.indeterminate).toBe(false);
  expect(checkbox('Step 3(a)').checked).toBe(false);
  fireEvent.click(screen.getByLabelText('Confirm current results with Tested'));
  expect(checkbox('Step 3(a)').checked).toBe(true);
  expect(request).toHaveBeenCalledTimes(1);
});

it('does not confirm a newer value typed while the previous draft is flushing',async()=>{
  await open(false);
  let resolve!:()=>void;
  vi.mocked(saveWorksheetDraft).mockImplementationOnce((_,row)=>new Promise(done=>{resolve=()=>done(receipt(row));}));
  fill(field(),'Input before confirmation');
  fireEvent.click(screen.getByRole('checkbox',{name:'Tested · Step 3(a)'}));
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalled());
  fill(field(),'Newer input');
  await act(async()=>resolve());
  await screen.findByText(/Review the current input before confirming/);
  expect(field().value).toBe('Newer input');
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('keeps ordinary Tab and composition neutral, accepts a single cell per deliberate press and suppresses repeats',async()=>{
  await open(false);
  const result=field(),note=comment();
  expect(result.placeholder).toBe('No detriment');
  press(result,'Tab');
  expect(result.value).toBe('');
  expect(document.activeElement).toBe(note);
  press(note,'Tab',{shiftKey:true});
  fireEvent.click(screen.getByRole('button',{name:'Quick fill'}));
  fireEvent.compositionStart(result);
  press(result,'Tab');
  expect(result.value).toBe('');
  fireEvent.compositionEnd(result);
  press(result,'Tab');
  expect([result.value,note.value]).toEqual(['No detriment','']);
  expect(document.activeElement).toBe(note);
  press(note,'Tab',{repeat:true});
  expect(document.activeElement).toBe(note);
  expect(note.value).toBe('');
  fireEvent.keyUp(note,{key:'Tab'});
  press(note,'Tab');
  await waitFor(()=>expect(note.value).toBe('Pass'));
  expect(document.activeElement).toBe(field('3-1 Result'));
  press(field('3-1 Result'),'Tab',{repeat:true});
  expect(field('3-1 Result').value).toBe('');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1]).toMatchObject({quick_fill:metadata,comment:'Pass'});
});
it('skips with Escape, keeps menu focus and selects only on explicit confirmation',async()=>{
  await open();
  press(field(),'Escape');
  press(field(),'Tab');
  expect(field().value).toBe('');
  press(comment(),'ArrowDown',{altKey:true});
  expect(screen.getAllByRole('option').filter(el=>el.closest('[role=listbox]')).map(el=>el.textContent))
    .toEqual(['Pass','Fail','N/A','Pending','Failed','Refer','Acceptable']);
  press(comment(),'ArrowDown');
  press(comment(),'Tab');
  expect(comment().value).toBe('');
  expect(document.activeElement).toBe(field('3-1 Result'));
  press(field('3-1 Result'),'Tab',{shiftKey:true});
  press(comment(),'ArrowDown',{altKey:true});
  press(comment(),'ArrowDown');
  press(comment(),'Enter');
  expect(comment().value).toBe('Fail');
  expect(document.activeElement).toBe(comment());
  fill(comment(),'Ref.\nPending*');
  expect(comment().value).toBe('Ref.\nPending*');
  press(comment(),'ArrowDown',{altKey:true});
  press(comment(),'Escape');
  expect(screen.queryByRole('listbox')).toBeNull();
  expect(comment().value).toBe('Ref.\nPending*');
});
it('revokes only linked automatic Pass and undoes the pair without replaying a decision',async()=>{
  await open();
  press(field(),'Tab');
  press(comment(),'Tab');
  await waitFor(()=>expect(comment().value).toBe('Pass'));
  fill(field(),'Crack');
  expect(comment().value).toBe('');
  press(field(),'z',{ctrlKey:true});
  await waitFor(()=>expect([field().value,comment().value]).toEqual(['No detriment','Pass']));
  expect(vi.mocked(checkQuickStep).mock.calls.at(-1)?.[4]).toBe(1);
  expect(vi.mocked(saveWorksheetDraft).mock.calls[1][1]).toMatchObject({expected_version:1,quick_fill:metadata});
  press(field(),'z',{ctrlKey:true});
  expect([field().value,comment().value]).toEqual(['No detriment','']);
  press(field(),'z',{ctrlKey:true});
  expect([field().value,comment().value]).toEqual(['','']);
  expect(saveWorksheetDraft).toHaveBeenCalledTimes(2);
  expect(confirmExecution).not.toHaveBeenCalled();
});
it.each(['clear','retest','wrong row','offline'])('never adopts Pass without a fresh second-Tab check (%s, independent sessions)',async cause=>{
  const read=vi.mocked(checkQuickStep);
  saved=[{...original,comment:'',quick_fill:{...metadata,field:'result'}}];
  if(cause==='offline') read.mockRejectedValueOnce(new Error('Service unavailable'));
  else read.mockImplementationOnce(async(project,matrix,step)=>({
    ...metadata,...step,project_id:project,matrix_id:matrix,
    ...(cause==='clear'?{revision:2}:cause==='retest'?{management_revision:3}:{row_id:'B'}),
  }));
  await open();
  press(comment(),'Tab');
  expect(comment().value).toBe('');
  expect(document.activeElement).toBe(field('3-1 Result'));
  await screen.findByText(/Pass was not added/);
  expect(comment().placeholder).toBe('');
  expect(field().value).toBe('No detriment');
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
  expect(confirmExecution).not.toHaveBeenCalled();
  fill(comment(),'Pending');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1]).toMatchObject({comment:'Pending',expected_version:2});
});

it.each(['manual','undo','off','compose','late clear','newer input'])('cannot replay a pending Tab over %s',async scenario=>{
  let release!:()=>void;
  const read=vi.mocked(checkQuickStep).mockImplementationOnce((project,matrix,step)=>new Promise(resolve=>{
    release=()=>resolve({...metadata,...step,project_id:project,matrix_id:matrix});
  }));
  await open();
  press(field(),'Tab');
  press(comment(),'Tab');
  expect(document.activeElement).toBe(field('3-1 Result'));
  expect(comment().value).toBe('');
  expect(read).toHaveBeenCalledOnce();
  expect(comment().placeholder).toBe('Checking…');
  const next=field('3-1 Result');
  if(scenario==='manual') {fill(comment(),'Pass'); fill(comment(),'');}
  if(scenario==='undo') press(next,'z',{ctrlKey:true});
  if(scenario==='off') fireEvent.click(screen.getByRole('button',{name:'Quick fill'}));
  if(scenario==='compose') {fireEvent.compositionStart(comment());fireEvent.compositionEnd(comment());}
  if(scenario==='newer input') fill(next,'Manual');
  if(scenario==='late clear') {
    quick={...defaults,eligible:false};
    await act(async()=>window.dispatchEvent(new Event('focus')));
  }
  await act(async()=>release());
  expect(field().value).toBe('No detriment');
  expect(comment().value).toBe(scenario==='newer input'?'Pass':'');
  if(scenario==='newer input') {
    expect(document.activeElement).toBe(next);
    press(next,'z',{ctrlKey:true});
    expect(next.value).toBe('');
    expect(comment().value).toBe('Pass');
  }
});

it.each(['offline','new round','new input','unchanged'])('checks the origin of a linked Pass on undo without a focus event (%s)',async kind=>{
  await open();
  press(field(),'Tab');
  press(comment(),'Tab');
  await waitFor(()=>expect(comment().value).toBe('Pass'));
  fill(field(),'Crack');
  let release!:()=>void;
  vi.mocked(checkQuickStep).mockImplementationOnce((project,matrix,step)=>new Promise((resolve,reject)=>{
    release=()=>kind==='offline'?reject(new Error('Unavailable')):resolve({
      ...metadata,...step,project_id:project,matrix_id:matrix,management_revision:kind==='new round'?4:2,
    });
  }));
  press(field(),'z',{ctrlKey:true});
  expect(comment().value).toBe('');
  if(kind==='new input') fill(comment(),'Pending');
  await act(async()=>release());
  expect([field().value,comment().value]).toEqual(kind==='unchanged'?['No detriment','Pass']:
    ['Crack',kind==='new input'?'Pending':'']);
  if(kind!=='unchanged') {
    await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledTimes(2));
    expect(vi.mocked(saveWorksheetDraft).mock.calls[1][1].comment).not.toBe('Pass');
  }
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('continues undoing the linked pair while its restoration check is in flight',async()=>{
  await open();
  press(field(),'Tab');
  press(comment(),'Tab');
  await waitFor(()=>expect(comment().value).toBe('Pass'));
  fill(field(),'Crack');
  let release!:()=>void;
  vi.mocked(checkQuickStep).mockImplementationOnce((project,matrix,step)=>new Promise(resolve=>{
    release=()=>resolve({...metadata,...step,project_id:project,matrix_id:matrix});
  }));
  press(field(),'z',{ctrlKey:true});
  press(field(),'z',{ctrlKey:true});
  expect([field().value,comment().value]).toEqual(['No detriment','']);
  press(comment(),'z',{ctrlKey:true});
  await act(async()=>release());
  expect([field().value,comment().value]).toEqual(['','']);
  expect(saveWorksheetDraft).toHaveBeenCalledOnce();
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('does not turn an explicit same-text Comment back into an automatic Pass on stale undo',async()=>{
  saved=[{...original,quick_fill:metadata}];
  await open();
  press(comment(),'ArrowDown',{altKey:true});
  press(comment(),'Enter');
  vi.mocked(checkQuickStep).mockRejectedValueOnce(new Error('Retest requested'));
  press(comment(),'z',{ctrlKey:true});
  await screen.findByText(/Pass was not restored/);
  expect(vi.mocked(checkQuickStep).mock.calls[0][4]).toBe(2);
  expect(comment().value).toBe('Pass');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1]).toMatchObject({comment:'Pass',comment_edited:true});
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1]).not.toHaveProperty('quick_fill');
});

it('keeps an unacknowledged first Tab local on a failed check, ready for manual input',async()=>{
  vi.mocked(checkQuickStep).mockRejectedValueOnce(new Error('Offline'));
  await open();
  press(field(),'Tab');
  press(comment(),'Tab');
  await screen.findByText(/Pass was not added/);
  expect(field().value).toBe('No detriment');
  expect(comment().value).toBe('');
  expect(comment().disabled).toBe(false);
  await act(async()=>{await new Promise(done=>setTimeout(done,510));});
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  fill(comment(),'Pending');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1]).not.toHaveProperty('quick_fill');
});

const expired='Testing or review changed. Refresh this step before using the suggestion.';
it('keeps the anomaly if the last automatic draft loses eligibility while undo verification is delayed',async()=>{
  saved=[{...original,quick_fill:metadata}];
  await open();
  fill(field(),'Crack');
  let reject!:()=>void;
  vi.mocked(saveWorksheetDraft).mockImplementationOnce(async()=>new Promise((_,fail)=>{
    reject=()=>fail(new ApiRequestError(expired,409,expired));
  }));
  press(field(),'z',{ctrlKey:true});
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1]).toMatchObject({expected_version:2,quick_fill:metadata});
  expect(comment().value).toBe('');
  await act(async()=>reject());
  expect([field().value,comment().value]).toEqual(['Crack','']);
  expect(field().disabled).toBe(false);
  expect(confirmExecution).not.toHaveBeenCalled();
});

it('does not publish a previously valid check while the conditional draft is in flight or after a rejection',async()=>{
  const prior={...original,comment:'',quick_fill:{...metadata,field:'result' as const}};
  saved=[prior];
  let reject!:()=>void;
  vi.mocked(saveWorksheetDraft).mockImplementationOnce(async()=>new Promise((_,fail)=>{
    reject=()=>fail(new ApiRequestError(expired,409,expired));
  }));
  await open();
  press(comment(),'Tab');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  expect(comment().value).toBe('');
  expect(comment().placeholder).toBe('Checking…');
  expect(document.activeElement).toBe(field('3-1 Result'));
  await act(async()=>reject());
  expect(comment().value).toBe('');
  expect(comment().disabled).toBe(false);
  expect(field().value).toBe('No detriment');
  expect(confirmExecution).not.toHaveBeenCalled();
  expect(saveWorksheetDraft).toHaveBeenCalledOnce();
});

it.each(['automatic','retyped','in-flight','unavailable'] as const)('protects the local Result on a %s shortcut rejection',async scenario=>{
  let reject!:()=>void;
  vi.mocked(saveWorksheetDraft).mockImplementationOnce(async()=>new Promise((_,fail)=>{
    reject=()=>fail(scenario==='unavailable'?new Error('Offline'):new ApiRequestError(expired,409,expired));
  }));
  await open();
  press(field(),'Tab');
  if(scenario==='in-flight') await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  press(comment(),'Tab');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  if(scenario==='retyped') {fill(comment(),'');fill(comment(),'Pass');}
  await act(async()=>reject());
  expect(field().value).toBe('No detriment');
  expect(comment().value).toBe(scenario==='retyped'?'Pass':'');
  expect(comment().disabled).toBe(false);
  expect(saveWorksheetDraft).toHaveBeenCalledOnce();
});

it('protects a hand-retyped Pass when a prior quick request is acknowledged late',async()=>{
  let release!:()=>void;
  vi.mocked(saveWorksheetDraft).mockImplementationOnce(async(_,r)=>new Promise(resolve=>{release=()=>resolve(receipt(r));}));
  await open();
  press(field(),'Tab');
  press(comment(),'Tab');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  fill(comment(),'');
  fill(comment(),'Pass');
  await act(async()=>release());
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledTimes(2));
  expect(vi.mocked(saveWorksheetDraft).mock.calls[1][1]).not.toHaveProperty('quick_fill');
  fill(field(),'Crack');
  expect(comment().value).toBe('Pass');
  expect(screen.getByText(/Review the retained Pass/)).toBeTruthy();
});
it('allows the second deliberate Tab during autosave and after acknowledgement',async()=>{
  let release!:()=>void;
  vi.mocked(saveWorksheetDraft).mockImplementationOnce(async(_,r)=>new Promise(resolve=>{release=()=>resolve(receipt(r));}));
  await open();
  press(field(),'Tab');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  press(comment(),'Tab');
  expect(comment().value).toBe('');
  expect(comment().placeholder).toBe('Checking…');
  await act(async()=>release());
  await waitFor(()=>expect(comment().value).toBe('Pass'));
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledTimes(2));
  expect(vi.mocked(saveWorksheetDraft).mock.calls[1][1]).toMatchObject({quick_fill:metadata,expected_version:1});
  press(field('3-1 Result'),'Tab');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledTimes(3));
  press(field('3-1 Comment'),'Tab');
  await waitFor(()=>expect(field('3-1 Comment').value).toBe('Pass'));
});
it.each(['fail','pending','not_applicable','separate'])('excludes an open %s review from both Tested actions',async choice=>{
  saved=[{...original,quick_fill:metadata}];
  const request=vi.mocked(confirmExecution);
  request.mockImplementation(async(_,command)=>({...testedSnapshot() as TestedSnapshot,
    changed:0,request_id:command.request_id,confirmed:[],
    skipped:command.rows.map(row=>({...row,reason:'Review separately.'}))}));
  await open(false);
  fireEvent.click(screen.getByText('Review step'));
  if(choice==='separate') fireEvent.click(screen.getByText('Separate observation'));
  else fireEvent.change(screen.getByLabelText('Decision'),{target:{value:choice}});
  fireEvent.click(screen.getByLabelText('Tested · Step 3(a)'));
  expect(request).not.toHaveBeenCalled();
  expect(await screen.findByText(/Finish or cancel the individual review/)).toBeTruthy();
  fireEvent.click(screen.getByLabelText('Tested · Group 1'));
  await waitFor(()=>expect(request).toHaveBeenCalledTimes(1));
  expect(request.mock.calls[0][1].rows.map(r=>r.step_token)).toEqual(['3-1']);
  expect(field().value).toBe('No detriment');
});

it.each(['manual','linked','written','stale','retyped'])('restores %s draft provenance before editing an exception',async kind=>{
  saved=[{...original,...(kind==='manual'?{}:{quick_fill:metadata}),...(kind==='written'?{word_state:'written' as const}:{})}];
  if(kind==='stale')quick={...defaults,managementRevision:3};
  await open();
  if(kind==='retyped'){
    fill(comment(),'');
    fill(comment(),'Pass');
  }
  fill(field(),'Crack');
  expect(comment().value).toBe(kind==='linked'?'':'Pass');
  if(kind==='stale' || kind==='retyped') {
    await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
    const edit=vi.mocked(saveWorksheetDraft).mock.calls[0][1];
    if(kind==='stale') expect(edit.quick_fill?.field).toBe('retained');
    else expect(edit.comment_edited).toBe(true);
  }
});
it('holds a current group result and its step mark throughout an open retest',async()=>{
  saved=[{...original,tested_confirmation:true,
    decision:{outcome:'pass',confirmed_at:'2026-12-26',confirmed_by:'Engineer'}}];
  await open(false);
  const row=screen.getByLabelText('Tested · Step 3(a)') as HTMLInputElement;
  await waitFor(()=>expect(row.checked).toBe(true));
  quick={...defaults,retest:true,managementRevision:3};
  await act(async()=>window.dispatchEvent(new Event('focus')));
  await screen.findByText(/Retest required · Check current results/);
  expect(row.checked).toBe(false);
  expect(screen.getByText('0/2 confirmed')).toBeTruthy();
  expect(screen.queryByText('Result confirmed')).toBeNull();
  expect(field().value).toBe('No detriment');
  expect(comment().value).toBe('Pass');
});

it.each(['tested','group'] as const)('suspends the second suggestion during a delayed %s refresh',async channel=>{
  await open();
  press(field(),'Tab');
  expect(comment().placeholder).toBe('Pass');
  let finish!:()=>void;
  reads[channel]=new Promise<void>(resolve=>{finish=resolve;});
  quick={...defaults,eligible:false};
  await act(async()=>window.dispatchEvent(new Event('focus')));
  try {
    press(comment(),'Tab');
    expect([field().value,comment().value]).toEqual(['No detriment','']);
    expect(comment().placeholder).toBe('');
  } finally {await act(async()=>finish());}
  expect(comment().value).toBe('');
  expect(vi.mocked(saveWorksheetDraft).mock.calls.some(([,row])=>row.comment==='Pass')).toBe(false);
});

it.each(['cancel Tested','retest','hold','read failure'])('rechecks after %s between two Tabs',async cause=>{
  await open();
  press(field(),'Tab');
  expect(comment().placeholder).toBe('Pass');
  quick={...defaults,eligible:cause!=='cancel Tested',retest:cause==='retest',hold:cause==='hold',
    readFailed:cause==='read failure',managementRevision:3};
  await act(async()=>window.dispatchEvent(new Event('focus')));
  await waitFor(()=>expect(comment().placeholder).toBe(''));
  press(comment(),'Tab');
  expect(field().value).toBe('No detriment');
  expect(comment().value).toBe('');
});
it('allows pre-execution preview only and limits the bulk command to this eligible scope',async()=>{
  quick={...defaults,eligible:false};
  await open();
  expect(field().placeholder).toBe('No detriment');
  press(field(),'Tab');
  press(comment(),'Tab');
  expect([field().value,comment().value]).toEqual(['','']);
  fireEvent.click(screen.getByRole('button',{name:'Fill normal results'}));
  expect(screen.getByText(/Check Tested and group status/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Fill 1 draft'}));
  await waitFor(()=>expect(submitWorksheetBatch).toHaveBeenCalledOnce());
  const request=vi.mocked(submitWorksheetBatch).mock.calls[0][1];
  expect(request.testing).toEqual({revision:1,management_revision:2,scopes:{g:'scope'}});
  expect(request.rows.map(r=>r.step_token)).toEqual(['3-1']);
});

function risePlan(){
  quick={...defaults,temperature:true};
  const rise={...row,qualitative:false,normal_result:'',test:'T-rise',method:'EIA-364-70D',
    condition:'450A',samples:'3',requirement:'＜30°C'};
  vi.mocked(getWorksheet).mockResolvedValue({...identity,revision:1,groups:[{id:'g',label:'1',rows:[rise,rows[1]]}]});
}

it('previews a strict T-rise Pass only as a group candidate, never as Tab input or evidence',async()=>{
  risePlan();
  await open();
  for (const invalid of ['30.0 °C','31 °C','20.4','20.4 °F','21 °C approx.']) {
    fill(field(),invalid);
    expect(comment().placeholder).toBe('');
  }
  fill(field(),'21.5 °C');
  expect(comment().placeholder).toBe('Pass');
  press(field(),'Tab');
  press(comment(),'Tab');
  expect(comment().value).toBe('');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0][1]).toMatchObject({result:'21.5 °C',comment:''});
  expect(comment().placeholder).toBe('Pass');
});

it('shows a verified temperature from the matching source until its input is changed',async()=>{
  risePlan();
  saved=[{...original,result:'21.5 °C',observation:'',observation_mode:undefined,tested_confirmation:true,
    temperature_basis:{matrix_id:'m1',result_id:'rise',source_sha256:'a'.repeat(64)},
    decision:{outcome:'pass',confirmed_by:'Engineer',confirmed_at:'2026-12-01T12:30:00Z'}}];
  await open();
  expect(field().closest('tr')?.dataset.unconfirmed).toBe('false');
  expect(screen.queryByText('Review again')).toBeNull();
  fill(field(),'25 °C');
  expect(field().closest('tr')?.dataset.unconfirmed).toBe('true');
  expect(comment().value).toBe('Pass');
});

it('does not resurrect the automatic comment when undo follows a retest request',async()=>{
  await open();
  press(field(),'Tab');
  press(comment(),'Tab');
  await waitFor(()=>expect(comment().value).toBe('Pass'));
  fill(field(),'Cracked housing');
  expect(comment().value).toBe('');
  quick={...defaults,retest:true,managementRevision:3};
  await act(async()=>window.dispatchEvent(new Event('focus')));
  press(field(),'z',{ctrlKey:true});
  expect([field().value,comment().value]).toEqual(['No detriment','']);
  expect(comment().placeholder).toBe('');
});

it('keeps mouse selections editable and does not adopt the next option while composing',async()=>{
  await open();
  for(const text of ['Pass','Fail','N/A','Pending','Failed','Refer','Acceptable']){
    fireEvent.click(screen.getByRole('button',{name:'Show comment options for step 3(a)'}));
    fireEvent.click(screen.getByRole('option',{name:text}));
    expect(comment().value).toBe(text);
    expect(document.activeElement).toBe(comment());
  }
  press(comment(),'ArrowDown',{altKey:true});
  press(comment(),'ArrowUp');
  fireEvent.compositionStart(comment());
  press(comment(),'Enter');
  expect(comment().value).toBe('Acceptable');
  fireEvent.compositionEnd(comment());
  fill(comment(),'Accept. / Ref. / Pending*');
  expect(comment().value).toBe('Accept. / Ref. / Pending*');
});

it('returns to an untouched empty row on immediate undo and preserves a deliberately cleared one',async()=>{
  await open();
  press(field(),'Tab');
  press(comment(),'z',{ctrlKey:true});
  expect(field().placeholder).toBe('No detriment');
  expect(document.activeElement).toBe(field());
  fill(field(),'No detriment');
  expect(comment().placeholder).toBe('');
  fill(field(),'');
  expect([field().placeholder,comment().placeholder]).toEqual(['','']);
});

it('does not overwrite a row with a prior blank draft or an independent observation',async()=>{
  saved=[{...original,result:'',observation:'',comment:'',observation_mode:'separate'}];
  await open();
  press(field(),'Tab');
  press(comment(),'Tab');
  expect([field().value,comment().value]).toEqual(['','']);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('keeps observations separate from free report wording in a mixed manual batch',async()=>{
  await open();
  const a='Slight discoloration exhibited on surface';
  const b='Details see Table 2';
  fill(field(),a);
  fill(comment(),'Acceptable');
  fill(field('3-1 Result'),b);
  fill(field('3-1 Comment'),'Ref.');
  await waitFor(()=>expect(submitWorksheetBatch).toHaveBeenCalledOnce());
  const request=vi.mocked(submitWorksheetBatch).mock.calls[0][1];
  expect(request.action).toBe('save');
  expect(request.rows.map(r=>[r.result,r.observation,r.comment,r.quick_fill])).toEqual([
    [a,a,'Acceptable',undefined],[b,b,'Ref.',undefined],
  ]);
});

it('keeps a Result-only accept on exit and preserves a hand-retyped Pass after re-entry',async()=>{
  const page=await open();
  press(field(),'Tab');
  fireEvent.click(screen.getByRole('button',{name:'Quick fill'}));
  press(comment(),'Tab');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledOnce());
  const resultOnly=vi.mocked(saveWorksheetDraft).mock.calls[0][1];
  expect(resultOnly).toMatchObject({comment:'',quick_fill:{field:'result'}});
  saved=[receipt(resultOnly)];
  page.unmount();
  await open();
  expect(comment().placeholder).toBe('Pass');
  press(comment(),'Tab');
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledTimes(2));
  fill(comment(),'');
  fill(comment(),'Pass');
  fill(field(),'Damaged');
  expect(comment().value).toBe('Pass');
  expect(screen.getByText(/Review the retained Pass/)).toBeTruthy();
});
