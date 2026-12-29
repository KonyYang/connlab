import '../../api/runtime.testHelpers';
import {createElement,type ReactNode} from 'react';
import {act,renderHook} from '@testing-library/react';
import {ApiRequestError} from '../../api/client';
import {saveReport} from '../../api/reportSave';
import {savedReport} from './reportSave.testHelpers';
import {PreviewContext} from './previewInputs';
import {useReportSave} from './useReportSave';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {getWorksheetDrafts,type WorksheetDraft,type WorksheetDrafts} from '../../api/resultsWorksheet';
import type {ReportAuthoringState} from '../../api/reportAuthoring';
import type {PreviewRequest} from '../../api/reportPreview';
import {WorksheetEdits} from './worksheetEdits';
import {bindIndependentText,retainedSheet} from './chapterPeers';
import {draftIdentity,ReportDrafts,waitForChapterRelease} from './reportDrafts';
import {runtimeLocalStorage,storageNamespace} from '../../runtimeEnvironment';

vi.mock('../../api/reportSave',()=>({saveReport:vi.fn()}));
vi.mock('../../api/resultsWorksheet',()=>({getWorksheetDrafts:vi.fn()}));

const project_id='A', matrix_id='M';
const state:ReportAuthoringState={
  project_id,revision:2,sources:[],mappings:[],base_source_id:'template',
  context:{dl_number:'DL-005',matrix_id,steps:[]},
  live:{status:'current',internal:true,structured_content:true,message:'',file_name:'Report.docx',versions:[]},
  outputs:[{output_id:'2',file_name:'Report.docx',operation:'prepare_base',status:'needs_review',
    issues:[],base_source_id:'template',download_url:'/2',artifact:{sha256:'internal'}}],
};
const id={group_id:'G',row_id:'row',step_token:'2'};
const row:WorksheetDraft={...id,basis:'internal',base_result:'20 °C',base_comment:'Pass',result:'20 °C',
  observation:'20 °C',observation_mode:'result',comment:'Failed',version:4,decision:null};
const report=(changes:Partial<WorksheetDrafts>={}):WorksheetDrafts=>({
  project_id,matrix_id,review_token:'plan',merge_token:'current',reason:'',editable:true,rows:[row],
  adoption:{basis:'internal',token:'abc',ready:0,written:0,conflicts:0,outdated:0,can_save:false,message:''},...changes,
});
const purpose=():PreviewRequest=>({
  mode:'save',action:'none',token:'',plan_id:'',reason:'',creation_review:'',worksheet_review:'',
  output_id:'2',output_sha256:'internal',expected_revision:2,matrix_id,
  chapters:[{kind:'chapter',request:{chapter_id:'purpose',expected_revision:2}}],
  worksheet:[],worksheet_versions:[{...id,version:3}],
});
const read=(request:PreviewRequest)=>bindIndependentText(state,request,'purpose','current',new AbortController().signal);

beforeEach(()=>{vi.mocked(getWorksheetDrafts).mockResolvedValue(report());});
afterEach(()=>{sessionStorage.clear();localStorage.clear();vi.resetAllMocks();});

it('refreshes the version guard of the independent Purpose without copying a peer result into the request',async()=>{
  const request=purpose();
  await read(request);
  expect(request).toEqual({...purpose(),worksheet_versions:[{...id,version:4}]});
});
it('allows a first ordinary entry only for an unambiguous step and never for a filtered identity',async()=>{
  const step={...id,test_item:'Visual',group_label:'Group 1'};
  const request={...purpose(),worksheet_versions:[]};
  vi.mocked(getWorksheetDrafts).mockResolvedValue(report({rows:[{...row,version:1}]}));
  const submit=(steps:typeof step[])=>bindIndependentText({...state,context:{...state.context,steps}},
    request,'purpose','current',new AbortController().signal);
  await submit([]);
  await submit([step,step]);
  expect(request.worksheet_versions).toEqual([]);
  await submit([step]);
  expect(request.worksheet_versions).toEqual([{...id,version:1}]);
});

it.each([
  {merge_token:'new test round'},{rows:[{...row,row_id:'different'}]},{editable:false},
  {adoption:undefined},{rows:[{...row,decision:{outcome:'pass' as const,confirmed_by:'peer',confirmed_at:'today'}}]},
])('retains the original scope on a changed or unverified worksheet %j',async change=>{
  vi.mocked(getWorksheetDrafts).mockResolvedValue(report(change));
  const request=purpose();
  await read(request);
  expect(request).toEqual(purpose());
});
it('does not rebind other chapters, a chosen plan, or a worksheet edit',async()=>{
  const other=purpose();
  other.chapters[0].request.chapter_id='methods';
  await read(other);
  await read({...purpose(),plan_id:'previously reviewed'});
  await read({...purpose(),worksheet:[row]});
  expect(getWorksheetDrafts).not.toHaveBeenCalled();
});

it('only refreshes a peer chapter after a durable readback of the exact visible results and scope',()=>{
  const edits=new WorksheetEdits(report());
  expect(retainedSheet(edits,report({rows:[{...row,basis:'revised'}]}))).toBe(true);
  expect(retainedSheet(edits,report({rows:[{...row,comment:'Pass'}]}))).toBe(false);
  expect(retainedSheet(edits,report({rows:[{...row,version:5}]}))).toBe(false);
  expect(retainedSheet(edits,report({merge_token:'retest'}))).toBe(false);
  edits.editCell(row,'comment','Pending');
  expect(retainedSheet(edits,report())).toBe(false);
  edits.stop();
});

const versionMessage='The worksheet changed in another window. Reload before saving.';
const versionChanged=new ApiRequestError(versionMessage,409,versionMessage);
async function storePurpose() {
  const drafts=new ReportDrafts(state,()=>{});
  const {result,unmount}=renderHook(()=>useReportSave({state,drafts,chapters:[],independentText:'purpose',
    worksheetScope:'current',begin:()=>()=>{},navigate:vi.fn(),onChanged:vi.fn(),
    scope:()=>({action:'none',worksheetVersions:purpose().worksheet_versions,chapters:async()=>purpose().chapters}),
  }),{wrapper:({children}:{children:ReactNode})=>createElement(PreviewContext.Provider,{value:{onActiveChange:vi.fn()}},children)});
  try {
    await act(async()=>{await result.current.save(document.createElement('button'),false,'idle');});
    return result.current.error;
  } finally {unmount();}
}
it('prepares one new text request after a definitive version refusal, then only checks its missing receipt',async()=>{
  vi.mocked(getWorksheetDrafts).mockResolvedValueOnce(report({rows:[{...row,version:3,comment:'Pass'}]}));
  vi.mocked(saveReport).mockRejectedValueOnce(versionChanged).mockRejectedValueOnce(new TypeError('delayed'))
    .mockImplementationOnce(async(p,r)=>({...await savedReport(state)(p,r),replayed:true}));
  expect(await storePurpose()).toBe('');
  const requests=vi.mocked(saveReport).mock.calls.map(args=>args[1]);
  expect(requests).toHaveLength(3);
  expect(requests.map(r=>r.worksheet_versions?.[0].version)).toEqual([3,4,4]);
  expect(requests[1].request_id).not.toBe(requests[0].request_id);
  expect(requests[2]).toEqual({...requests[1],receipt_only:true});
  expect(requests.every(r=>!r.worksheet.length)).toBe(true);
});
it('does not repeat a request when the rejected row versions are still current or the authority changed',async()=>{
  vi.mocked(saveReport).mockRejectedValueOnce(versionChanged);
  vi.mocked(getWorksheetDrafts).mockResolvedValueOnce(report()).mockResolvedValueOnce(report({merge_token:'new round'}));
  expect(await storePurpose()).toMatch(/save failed/i);
  expect(saveReport).toHaveBeenCalledOnce();
});

it('never treats a different Matrix, report source, project or unannounced version as a continuation',async()=>{
  const key='report-drafts:A';
  const advertised={...state,revision:3};
  for (const other of [
    {...advertised,context:{...state.context,matrix_id:'other'}},
    {...advertised,outputs:[{...state.outputs[0],base_source_id:'replacement'}]},
    {...advertised,project_id:'B'},
    {...advertised,revision:4},
  ]) {
    const raw=JSON.stringify({identity:draftIdentity(other),entries:{purpose:{title:'Other draft'}}});
    runtimeLocalStorage.setItem(key,raw);
    await expect(waitForChapterRelease(state,new AbortController().signal,3)).resolves.toBe(false);
    expect(runtimeLocalStorage.getItem(key)).toBe(raw);
  }
});

it.each(['aborted','abandoned','foreign'])('does not adopt a peer backup when the read is %s',async mode=>{
  vi.useFakeTimers();
  try {
    const key='report-drafts:A';
    const entry=JSON.stringify({identity:draftIdentity({...state,revision:mode==='foreign'?1:2}),
      entries:{purpose:{title:'Another local edit'}}});
    runtimeLocalStorage.setItem(key,entry);
    // jsdom schedules its own zero-delay storage event on setItem.
    await vi.advanceTimersByTimeAsync(0);
    expect(vi.getTimerCount()).toBe(0);
    const controller=new AbortController();
    const released=waitForChapterRelease(state,controller.signal);
    if (mode==='aborted') controller.abort();
    if (mode==='abandoned') await vi.runAllTimersAsync();
    await expect(released).resolves.toBe(false);
    expect(runtimeLocalStorage.getItem(key)).toBe(entry);
    expect(vi.getTimerCount()).toBe(0);
  } finally {vi.useRealTimers();}
});

it('a temporary chapter recovery copy does not lock an empty grid or permit overriding the other window',()=>{
  const own=new ReportDrafts(state,vi.fn());
  const stop=own.watch();
  try {
    const key='report-drafts:A';
    expect(own.canInstallPeer()).toBe(true);
    runtimeLocalStorage.setItem(key,'another window');
    expect(own.canInstallPeer()).toBe(false);
    window.dispatchEvent(new StorageEvent('storage',{key:storageNamespace(key)}));
    expect(own.problem).toBe('');
    expect(own.check()).toBe(false);
    expect(runtimeLocalStorage.getItem(key)).toBe('another window');
  } finally {stop();}
});
