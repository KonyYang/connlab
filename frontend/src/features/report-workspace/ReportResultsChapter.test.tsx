import '../../api/runtime.testHelpers';
import {runtimeLocalStorage,storageNamespace} from '../../runtimeEnvironment';
import {draftIdentity} from './reportDrafts';
import {saveReport} from '../../api/reportSave';
import {inspectReportOutput} from '../../api/internalReport';
vi.mock('../../api/internalReport',async actual=>({
  ...await actual<typeof import('../../api/internalReport')>(),inspectReportOutput:vi.fn(),
}));
import {savedReport} from './reportSave.testHelpers';
vi.mock('../../api/reportSave',()=>({saveReport:vi.fn()}));
import {act, cleanup, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {afterEach,beforeEach, expect, it, vi} from 'vitest';
import {previewReport} from '../../api/reportPreview';
vi.mock('../../api/reportPreview',async actual=>({
  ...await actual<typeof import('../../api/reportPreview')>(),previewReport:vi.fn(),
}));
import {ApiRequestError, fetchReportWorkspace, type Project} from '../../api/client';
import {getReportChapters, saveReportTables, saveWordChapter, type ReportChapter} from '../../api/reportChapters';
import {getReportAuthoring, getLiveStatus, liveReportAction, syncLiveReport, saveGroupPhotos, getReportPhotoImage, type ReportAuthoringState} from '../../api/reportAuthoring';
import {getReportCoverage} from '../../api/reportAuthoringBatch';
import * as worksheet from '../../api/resultsWorksheet';
import {ProjectReportWorkspacePage} from '../../pages/ProjectReportWorkspacePage';
import {ReportWorkspace} from './ReportWorkspace';

vi.mock('../../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../../api/client')>(), fetchReportWorkspace:vi.fn(),
}));
vi.mock('../../api/reportChapters', async importOriginal => ({
  ...await importOriginal<typeof import('../../api/reportChapters')>(),
  getReportChapters:vi.fn(), saveReportTables:vi.fn(), saveWordChapter:vi.fn(),
}));
vi.mock('../../api/reportAuthoring', async importOriginal => ({
  ...await importOriginal<typeof import('../../api/reportAuthoring')>(),
  saveGroupPhotos:vi.fn(), getReportPhotoImage:vi.fn(), getReportAuthoring:vi.fn(), syncLiveReport:vi.fn(), getLiveStatus:vi.fn(), liveReportAction:vi.fn(),
  getReportProjectInformation:vi.fn(async () => ({fields:[], warnings:[], update_available:false})),
}));
vi.mock('../../api/reportAuthoringBatch', async importOriginal => ({
  ...await importOriginal<typeof import('../../api/reportAuthoringBatch')>(), getReportCoverage:vi.fn(),
}));
vi.mock('../../api/resultsWorksheet', () => ({
  checkWorksheet: async (...args:Parameters<typeof import('../../api/resultsWorksheet').checkWorksheet>) =>
    (await import('./worksheetCheck.testHelpers')).checkedRead(...args),
  getWorksheet:vi.fn(), getWorksheetWord:vi.fn(), getWorksheetDrafts:vi.fn(), saveWorksheetDetails:vi.fn(),
  applyWorksheetResults:vi.fn(), submitWorksheetBatch:vi.fn(), saveWorksheetDraft:vi.fn(), confirmWorksheetResult:vi.fn(),
}));

vi.mock('./MeasurementImport',()=>({
  MeasurementImport:({close}:{close:(reload:boolean)=>void})=><>
    <button onClick={()=>close(false)}>Back without importing</button>
    <button onClick={()=>close(true)}>Back after importing</button>
  </>,
}));

vi.mock('../../currentUser',()=>({
  useCurrentProfile:()=>({profile:{display_name:'Reviewer'},loaded:true,busy:false,error:null}),
  refreshCurrentProfile:vi.fn(),
}));

const project = {project_id:'P',product_name:'Connector'} as Project;
const target = {projectId:'P',matrix:'M',group:'b',row:'v',token:'3(a)'};
const report:ReportAuthoringState = {
  project_id:'P',revision:7,context:{dl_number:'Fixture',matrix_id:'M',steps:[]},base_source_id:'base',
  sources:[], mappings:[], live:{status:'current',message:'',file_name:'Project.docx',protected:false,versions:[],legacy_purpose:''},
  outputs:[{output_id:'W',base_source_id:'base',status:'ready',file_name:'Project.docx',operation:'select_base',
    issues:[],download_url:'/word',artifact:{sha256:'w'.repeat(64)}}],
};
function table(id:string,rows:string[][]) {
  return {id,kind:'table' as const,rows,editable:true,editable_cells:rows.map(row=>row.map(()=>true)),notes:[],layout:[]};
}
const chapters:ReportChapter[] = [
  {id:'description',number:4,title:'4. Test description',blocks:[
    table('sequence',[['Test Item','Group 1'],['DWV','1'],['Sample size','3']])]},
  {id:'methods',number:5,title:'5. Test methods',blocks:[
    table('m',[['Test Items','Test Method','Condition','Requirement'],['DWV','EIA','DC','10⁶ nA']])]},
  {id:'six',number:6,title:'6. Test results',blocks:[]},
];
beforeEach(()=>{
  vi.resetAllMocks();
  localStorage.clear();
  vi.mocked(saveReport).mockReset().mockImplementation(savedReport({...report,revision:8}));
  sessionStorage.clear();
  history.replaceState({},'','/projects/P/report-workspace');
  vi.mocked(fetchReportWorkspace).mockResolvedValue({project_id:'P',basic_information_status:'confirmed',
    confirmed_basic_information_version:1,active_confirmed_matrix_id:'M',active_confirmed_matrix_revision:2,
    latest_report_revision:null,report_revisions:[],datasets:[]});
  vi.mocked(syncLiveReport).mockResolvedValue(report);
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W',revision:7,chapters});
  vi.mocked(getLiveStatus).mockResolvedValue({status:'current',message:'',revision:7});
  vi.mocked(worksheet.getWorksheet).mockResolvedValue({project_id:'P',matrix_id:'M',revision:2,
    groups:['a','b'].map(id=>({id,label:id.toUpperCase(),rows:['1','3(a)'].map(token=>({
      row_id:'v',token,test:'Visual inspection',description:'Examine sample',requirement:'No damage',qualitative:true,
    }))}))});
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue({
    project_id:'P',matrix_id:'M',status:'none',basis:'none',groups:[],file_name:'',notice:'',
  });
  let saved:worksheet.WorksheetDraft|undefined;
  vi.mocked(worksheet.getWorksheetDrafts).mockImplementation(async()=>({
    project_id:'P',matrix_id:'M',editable:true,reason:'',rows:saved?[saved]:[],
  }));
  vi.mocked(worksheet.saveWorksheetDraft).mockImplementation(async(_,request)=>{
    saved={...request,version:request.expected_version+1,decision:null};
    return saved;
  });
  vi.mocked(worksheet.confirmWorksheetResult).mockImplementation(async(_,request)=>{
    saved={...request,version:request.expected_version+1,decision:{
      outcome:request.outcome,confirmed_by:request.confirmed_by,confirmed_at:'2026-12-15',
    }};
    return saved;
  });
});

const edit=(label:string,value:string)=>fireEvent.change(screen.getByLabelText(label),{target:{value}});
const result=()=>screen.findByRole('textbox',{name:'Step 3(a) Result'});
const button=(name:string|RegExp)=>screen.getByRole('button',{name});
const unload=()=>window.dispatchEvent(new Event('beforeunload',{cancelable:true}));

afterEach(()=>{cleanup();vi.unstubAllGlobals();});
function mockPreview() {
  vi.stubGlobal('URL',class extends URL {
    static createObjectURL=vi.fn(()=>'blob:preview');
    static revokeObjectURL=vi.fn();
  });
  vi.mocked(previewReport).mockImplementation(async (_,request)=>({
    input_id:'1'.repeat(64),plan_id:'previewed',mode:request.mode,action:'update',status:'partial',
    word_changed:true,retained:[],applied:[],content_base64:btoa('%PDF-1.4'),page_count:2,
    targets:[{group_id:'a',row_id:'v',step_token:'1',mode:'verify'}],
    excluded:[{group_id:'b',row_id:'v',step_token:'3(a)',reason:'Original retained'}],warnings:['Check Chapter 2.'],
  }));
}

async function showPreview(name='Preview report') {
  fireEvent.click(button(name));
  await screen.findByTitle('Report preview PDF');
  return vi.mocked(previewReport).mock.lastCall![1];
}

function publishedWorksheet(basis=report.outputs[0].artifact!.sha256) {
  return {
    project_id:'P',matrix_id:'M',status:'current' as const,basis,file_name:'Project.docx',notice:'',
    groups:['A','B'].map(label=>({label,headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:['1','3(a)'].map(token=>[token,'Visual inspection','No damage','Examine sample','',''])})),
  };
}

function photosChapter(preparing=false) {
  const groups:ReportChapter['result_photos']=[
    {group_id:'a',group_label:'A',issue:'Check unmatched images in Word.'},
    {group_id:'b',group_label:'B',photo_plan:{start:3,groups:[]}},
  ];
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W',revision:7,
    chapters:[...chapters.slice(0,2),{...chapters[2],result_photos:groups}]});
  if (preparing) vi.mocked(syncLiveReport).mockResolvedValue({...report,live:{...report.live!,status:'preparing'}});
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue({
    project_id:'P',matrix_id:'M',status:preparing?'preparing':'current',basis:'verified',file_name:'Project.docx',notice:'',
    groups:['A','B'].map(label=>({label,headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:['1','3(a)'].map(token=>[token,'Visual inspection','No damage','Examine sample','',''])})),
  });
  return groups;
}

it('keeps table and photo inputs across groups and chapters, then submits the same plan from another chapter',async()=>{
  mockPreview();
  photosChapter();
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  fireEvent.change(await screen.findByLabelText('Local result photos'),{target:{files:[new File(['img'],'setup.png')]}});
  edit('Figure 3:','Current setup');
  edit('Current group','a');
  expect(screen.getAllByRole('region',{name:'Group test results'})).toHaveLength(1);
  expect(screen.queryByRole('table',{name:'Test results for B'})).toBeNull();
  edit('Current group','b');
  expect(screen.getAllByRole('region',{name:'Group test results'})).toHaveLength(1);
  expect(screen.getByRole('table',{name:'Test results for B'})).toBeTruthy();
  expect(screen.getByLabelText('Figure 3:')).toHaveProperty('value','Current setup');
  edit('Report section','methods');
  const field=screen.getByLabelText('DWV · Condition');
  fireEvent.compositionStart(field);
  fireEvent.change(field,{target:{value:'Inspect 60 s'}});
  expect(button('Save report')).toHaveProperty('disabled',true);
  expect(button('Preview report')).toHaveProperty('disabled',true);
  fireEvent.compositionEnd(field);
  edit('Report section','description');
  fireEvent.click(button('Add note'));
  edit('Note','Check table');
  const draft=await showPreview();
  expect(draft.chapters).toMatchObject([
    {kind:'tables',request:{chapters:[{chapter_id:'methods'},{chapter_id:'description'}]}},
    {kind:'group',request:{group_id:'b',photo_plan:{groups:[{caption:'Current setup'}]}},
      files:[{name:'setup.png',content:btoa('img')}]},
  ]);
  expect(saveReport).not.toHaveBeenCalled();
  fireEvent.click(button('Back to editor'));
  fireEvent.click(button('Save report'));
  await waitFor(()=>expect(saveReport).toHaveBeenCalledExactlyOnceWith('P',{
    ...draft,plan_id:'previewed',request_id:expect.any(String)}));
  expect(saveReportTables).not.toHaveBeenCalled();
  expect(saveGroupPhotos).not.toHaveBeenCalled();
});

it('keeps only the excluded table after saving its sibling and restores the excluded edit on reload',async()=>{
  const next={...report,revision:8};
  vi.mocked(saveReport).mockImplementationOnce(savedReport(next,{
    status:'partial',applied:[{kind:'tables',index:0,part:'description'}],
    excluded:[{kind:'tables',index:0,part:'methods',reason:'Check this method'}],
  }));
  vi.mocked(getReportChapters).mockImplementation(async(_,output_id,revision)=>({output_id,revision,chapters}));
  const view=render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Add note'}));
  edit('Note','Accepted');
  edit('Report section','methods');
  edit('DWV · Condition','Not yet accepted');
  mockPreview();
  vi.mocked(previewReport).mockResolvedValueOnce({
    input_id:'1'.repeat(64),plan_id:'previewed',mode:'save',action:'update',status:'partial',word_changed:true,
    content_base64:btoa('%PDF-1.4'),page_count:2,targets:[],retained:[],warnings:[],
    applied:[{kind:'tables',index:0,part:'description'}],
    excluded:[{kind:'tables',index:0,part:'methods',reason:'Check this method'}],
  });
  await showPreview();
  expect(screen.getByText(/^Included/).textContent).toBe('Included · 4. Test description');
  fireEvent.click(button('Back to editor'));
  fireEvent.click(button('Save report'));
  const footer=(await screen.findByText(/1 not applied/)).closest('.report-save-bar')!;
  expect(footer.textContent).toContain('Partially saved');
  await screen.findByDisplayValue('Not yet accepted');
  edit('DWV · Condition','Still pending');
  expect(footer.textContent).toContain('Unsaved changes');
  expect(footer.textContent).not.toContain('Partially saved');
  edit('DWV · Condition','Not yet accepted');
  view.unmount();
  sessionStorage.clear();
  vi.mocked(syncLiveReport).mockResolvedValue(next);
  render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
  expect(await screen.findByDisplayValue('Not yet accepted')).toBeTruthy();
  mockPreview();
  const request=await showPreview();
  expect(request.chapters).toMatchObject([{kind:'tables',request:{chapters:[{chapter_id:'methods'}]}}]);
});

it('keeps an unsent worksheet clear in scope after reopening directly in a different chapter',async()=>{
  const {runtimeSessionStorage}=await import('../../runtimeEnvironment');
  const value={group_id:'b',row_id:'v',step_token:'3(a)',result:'',comment:'',basis:'verified',base_result:'Old',base_comment:'Pass'};
  runtimeSessionStorage.setItem('worksheet-unsent:["P","M"]',JSON.stringify([{value,version:9}]));
  render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
  await screen.findByRole('button',{name:'Add note'});
  fireEvent.click(button('Save report'));
  await waitFor(()=>expect(saveReport).toHaveBeenCalledWith('P',expect.objectContaining({worksheet:[{...value,version:9}]})));
  expect(worksheet.saveWorksheetDraft).not.toHaveBeenCalled();
});

async function editCurrentRow() {
  photosChapter();
  vi.mocked(syncLiveReport).mockResolvedValue({...report,live:{...report.live!,internal:true,structured_content:true}});
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue({...publishedWorksheet(),generated_layout:true});
  vi.mocked(inspectReportOutput).mockRejectedValue(new Error('Stop at output inspection'));
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const field=await result();
  fireEvent.change(field,{target:{value:'Latest observation'}});
  return field;
}

it.each([false,true])('generates from current cells without installing the old template (already saved %s)',async saved=>{
  await editCurrentRow();
  if (saved) await waitFor(()=>expect(worksheet.saveWorksheetDraft).toHaveBeenCalledOnce());
  fireEvent.click(button('Generate Report'));
  await waitFor(()=>expect(inspectReportOutput).toHaveBeenCalledOnce());
  expect(saveReport).not.toHaveBeenCalled();
  expect(vi.mocked(inspectReportOutput).mock.calls[0][2]).toMatchObject({current_content:true,
    worksheet_versions:[{group_id:'b',row_id:'v',step_token:'3(a)',version:1}]});
});

it('assigns a retained observation once, then previews and generates from the same saved details',async()=>{
  mockPreview();
  photosChapter();
  vi.mocked(syncLiveReport).mockResolvedValue({...report,live:{...report.live!,internal:true,structured_content:true}});
  vi.mocked(inspectReportOutput).mockRejectedValue(new Error('Stop at output inspection'));
  const word=publishedWorksheet();
  word.groups[1].rows[0][4]='No damage';
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue(word);
  const parent={group_id:'b',row_id:'v',step_token:'1'};
  const base={basis:word.basis,base_result:'No damage',base_comment:''};
  let saved:worksheet.WorksheetDraft & {body_written?:boolean}={...parent,...base,version:7,current_execution:true,
    body_written:true,result:'No damage',comment:'',observation:'',decision:null};
  vi.mocked(worksheet.getWorksheetDrafts).mockImplementation(async()=>({
    project_id:'P',matrix_id:'M',editable:true,current_execution:true,plan_editable:false,details_editable:true,reason:'',
    rows:[{...saved,...base}],adoption:{basis:word.basis,token:'verified',ready:0,written:0,outdated:0,conflicts:0,
      can_save:false,message:''},
  }));
  vi.mocked(worksheet.saveWorksheetDetails).mockImplementation(async(_,request)=>{
    saved={...parent,basis:'none',base_result:'',base_comment:'',version:request.expected_version+1,current_execution:true,
      result:'',comment:'',observation:'',decision:null,execution_details:request.execution_details.map(row=>
        row.detail_id===request.adopt_into?{...row,result:'No damage'}:row)};
    return saved;
  });
  render(<ReportWorkspace projectId="P" evidenceStep={{...target,token:'1'}} onBack={vi.fn()}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Add at step 1'}));
  fireEvent.click(button(/Add execution detail/));
  edit('1-1 Test','Initial');
  fireEvent.click(button('Add detail'));
  edit('1-2 Test','Final');
  expect(button('Apply')).toHaveProperty('disabled',true);
  const assign=screen.getByRole('combobox',{name:'Keep existing result in'}) as HTMLSelectElement;
  fireEvent.change(assign,{target:{value:assign.options[2].value}});
  fireEvent.click(button('Apply'));
  const latest=await screen.findByRole('textbox',{name:'Step 1-2 Result'});
  expect(latest).toHaveProperty('value','No damage');
  expect(screen.getByRole('checkbox',{name:'Done · Step 1-2'})).toHaveProperty('checked',false);
  const field=screen.getByRole('textbox',{name:'Step 1-1 Result'});
  expect(field).toHaveProperty('value','');
  await waitFor(()=>expect(field).toHaveProperty('disabled',false));
  fireEvent.change(field,{target:{value:'New reading'}});
  const request=await showPreview();
  const expected={current_content:true,worksheet_versions:[{...parent,version:9}]};
  expect(request).toMatchObject(expected);
  fireEvent.click(button('Back to editor'));
  fireEvent.click(button('Generate Report'));
  await waitFor(()=>expect(inspectReportOutput).toHaveBeenCalledOnce());
  expect(vi.mocked(inspectReportOutput).mock.calls[0][2]).toMatchObject(expected);
  expect(saveReport).not.toHaveBeenCalled();
});

it('does not generate from stale values when saving current cells fails',async()=>{
  vi.mocked(worksheet.saveWorksheetDraft).mockRejectedValueOnce(new Error('Cannot save this reading'));
  const field=await editCurrentRow();
  fireEvent.click(button('Generate Report'));
  await screen.findByText(/No file was generated/);
  expect(inspectReportOutput).not.toHaveBeenCalled();
  expect(saveReport).not.toHaveBeenCalled();
  expect(field).toHaveProperty('value','Latest observation');
});

it('persists focused internal cells on Ctrl+S without dropping the next character or remounting the group',async()=>{
  photosChapter();
  vi.mocked(syncLiveReport).mockResolvedValue({...report,live:{...report.live!,internal:true,structured_content:true}});
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const field=await result();
  act(()=>field.focus());
  fireEvent.change(field,{target:{value:'Reading '}});
  fireEvent.keyDown(field,{key:'s',ctrlKey:true});
  await waitFor(()=>expect(worksheet.saveWorksheetDraft).toHaveBeenCalledOnce());
  expect(document.activeElement).toBe(field);
  fireEvent.change(field,{target:{value:'Reading 123456'}});
  fireEvent.keyDown(field,{key:'s',ctrlKey:true});
  await waitFor(()=>expect(worksheet.saveWorksheetDraft).toHaveBeenCalledTimes(2));
  expect(worksheet.saveWorksheetDraft).toHaveBeenLastCalledWith('P',expect.objectContaining({
    group_id:'b',step_token:'3(a)',result:'Reading 123456',expected_version:1,
  }));
  expect(document.activeElement).toBe(field);
  expect(saveReport).not.toHaveBeenCalled();
  expect(worksheet.confirmWorksheetResult).not.toHaveBeenCalled();
});

it.each(['New wording 123','Initial wording'])('prepares the latest paragraph during a photo read after a worksheet edit (%s)',async(text)=>{
  const result_photos=photosChapter();
  const state={...report,live:{...report.live!,internal:true,structured_content:true}};
  const parts:ReportChapter[]=[{...chapters[2],result_photos},{id:'a1',number:null,title:'Appendix A',
    blocks:[{id:'par',kind:'paragraph',editable:true,text:'Initial wording'}]}];
  vi.mocked(syncLiveReport).mockResolvedValue(state);
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W',revision:7,chapters:parts});
  vi.mocked(saveReport).mockImplementation(async(project,body)=>{
    parts[1].blocks[0]={...parts[1].blocks[0],text};
    vi.mocked(getReportChapters).mockResolvedValue({output_id:'W',revision:8,chapters:parts});
    return savedReport({...state,revision:8})(project,body);
  });
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const cell=await result();
  fireEvent.change(cell,{target:{value:'Observation before photo'}});
  await waitFor(()=>expect(worksheet.saveWorksheetDraft).toHaveBeenCalledOnce(),{timeout:3500});
  fireEvent.change(await screen.findByLabelText('Local result photos'),{target:{files:[new File(['img'],'setup.png')]}});
  edit('Figure 3:','Retained caption');
  fireEvent.click(await screen.findByRole('button',{name:'Appendix A'}));
  const field=await screen.findByDisplayValue('Initial wording');
  const original=FileReader.prototype.readAsDataURL;
  let release:(()=>void)|undefined;
  const read=vi.spyOn(FileReader.prototype,'readAsDataURL').mockImplementationOnce(function(this:FileReader,file){
    release=()=>original.call(this,file);
  });
  try {
    act(()=>field.focus());
    fireEvent.change(field,{target:{value:'New wording'}});
    await waitFor(()=>expect(release).toBeDefined(),{timeout:3500});
    expect(saveReport).not.toHaveBeenCalled();
    fireEvent.change(field,{target:{value:text}});
    await act(async()=>{release!();});
    await waitFor(()=>expect(saveReport).toHaveBeenCalledOnce(),{timeout:3500});
    const sent=vi.mocked(saveReport).mock.calls[0][1].chapters;
    expect(sent.find(part=>part.kind==='group')?.request).toMatchObject({group_id:'b',
      photo_plan:{groups:[{caption:'Retained caption'}]}});
    if (text==='Initial wording') expect(sent).toHaveLength(1);
    else expect(sent.find(part=>part.kind==='chapter')?.request).toMatchObject({chapter_id:'a1',edits:[{text}]});
    await waitFor(()=>expect(document.activeElement).toBe(screen.getByDisplayValue(text)));
    expect(screen.queryByText('Retry save')).toBeNull();
    expect(worksheet.confirmWorksheetResult).not.toHaveBeenCalled();
  } finally {read.mockRestore();}
},12500);

it('routes one deliberate Ctrl+S from a worksheet input through the guarded report save',async()=>{
  photosChapter();
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const field=await result();
  const save=(repeat=false)=>fireEvent.keyDown(field,{key:'s',ctrlKey:true,repeat});
  fireEvent.compositionStart(field);
  fireEvent.change(field,{target:{value:'Initial observation'}});
  save();
  fireEvent.compositionEnd(field);
  save(true);
  const modal=document.createElement('div');
  modal.setAttribute('aria-modal','true');
  document.body.append(modal);
  try {save();} finally {modal.remove();}
  expect(worksheet.saveWorksheetDraft).not.toHaveBeenCalled();
  expect(saveReport).not.toHaveBeenCalled();
  save();
  save(true);
  await waitFor(()=>expect(saveReport).toHaveBeenCalledOnce());
  expect(worksheet.saveWorksheetDraft).toHaveBeenCalledExactlyOnceWith('P',expect.objectContaining({
    row_id:'v',step_token:'3(a)',result:'Initial observation',comment:'',
  }));
  expect(worksheet.confirmWorksheetResult).not.toHaveBeenCalled();
});

it('flushes the exact suffixed row once before preview and keeps its reviewed version across chapters',async()=>{
  mockPreview();
  photosChapter();
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const field=await result();
  fireEvent.compositionStart(field);
  fireEvent.change(field,{target:{value:'Pending observation'}});
  expect(button('Preview report')).toHaveProperty('disabled',true);
  expect(button('Save report')).toHaveProperty('disabled',true);
  fireEvent.compositionEnd(field);
  const resultText='外观检查\n No dertriment   ';
  fireEvent.change(field,{target:{value:resultText}});
  expect(previewReport).not.toHaveBeenCalled();
  const draft=await showPreview();
  const versions=[{group_id:'b',row_id:'v',step_token:'3(a)',version:1}];
  expect(worksheet.saveWorksheetDraft).toHaveBeenCalledExactlyOnceWith('P',expect.objectContaining({
    group_id:'b',row_id:'v',step_token:'3(a)',result:resultText,comment:'',expected_version:0,basis:'verified',
  }));
  expect(draft).toMatchObject({mode:'save',action:'none',worksheet:[],worksheet_versions:versions});
  expect(screen.queryByText('Write preview')).toBeNull();
  fireEvent.click(screen.getByText(/Review scope/));
  expect(screen.getByText(/Group b · Step 3\(a\) · Original retained/)).toBeTruthy();
  expect(screen.getByText('Check Chapter 2.')).toBeTruthy();
  expect(worksheet.applyWorksheetResults).not.toHaveBeenCalled();
  fireEvent.click(button('Back to editor'));
  await screen.findByText('Draft saved');
  expect(field).toHaveProperty('value',resultText);
  edit('Report section','methods');
  fireEvent.click(button('Save report'));
  await waitFor(()=>expect(saveReport).toHaveBeenCalledExactlyOnceWith('P',expect.objectContaining({
    worksheet_versions:versions,worksheet:[],plan_id:'previewed',
  })));
  expect(worksheet.saveWorksheetDraft).toHaveBeenCalledOnce();
  expect(worksheet.confirmWorksheetResult).not.toHaveBeenCalled();
});

it.each(['Preview report','Save report'])('waits for the last edit during an in-flight draft before %s',async action=>{
  mockPreview();
  photosChapter();
  let finish!:()=>void;
  vi.mocked(worksheet.saveWorksheetDraft).mockImplementationOnce((_,request)=>new Promise(resolve=>{
    finish=()=>resolve({...request,version:1,decision:null});
  }));
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const field=await result();
  fireEvent.change(field,{target:{value:'20N'}});
  await waitFor(()=>expect(worksheet.saveWorksheetDraft).toHaveBeenCalledOnce());
  fireEvent.change(field,{target:{value:'20N~30N'}});
  edit('Step 3(a) Comment','Pass');
  expect(button(action)).toHaveProperty('disabled',false);
  fireEvent.click(button(action));
  expect(saveReport).not.toHaveBeenCalled();
  expect(previewReport).not.toHaveBeenCalled();
  await act(async()=>finish());
  await waitFor(()=>expect(action==='Save report'?saveReport:previewReport).toHaveBeenCalledOnce());
  expect(worksheet.saveWorksheetDraft).toHaveBeenCalledTimes(2);
  expect(vi.mocked(worksheet.saveWorksheetDraft).mock.lastCall![1]).toMatchObject({
    result:'20N~30N',comment:'Pass',expected_version:1,
  });
  const request=(action==='Save report'?vi.mocked(saveReport):vi.mocked(previewReport)).mock.lastCall![1];
  expect(request).toMatchObject({worksheet:[],worksheet_versions:[
    {group_id:'b',row_id:'v',step_token:'3(a)',version:2},
  ]});
  expect(worksheet.confirmWorksheetResult).not.toHaveBeenCalled();
});

it('keeps entered professional text, a single-column clear and an untouched suggestion distinct on immediate save',async()=>{
  const id={project_id:'P',matrix_id:'M'};
  const rows=['1','2','3(a)'].map(token=>({row_id:'v',token,test:'Exam',description:'Check',
    requirement:'No damage',qualitative:token!=='2',normal_result:token==='2'?'':'No damage',
    metrics:token==='2'?['force']:[]}));
  vi.mocked(worksheet.getWorksheet).mockResolvedValue({...id,revision:2,groups:[{id:'b',label:'B',rows}]});
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue({...id,status:'current',basis:'verified',notice:'',file_name:'P.docx',
    groups:[{label:'B',headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:rows.map(r=>[r.token,r.test,r.requirement,r.description,...(r.token==='3(a)'?['Original','Pass']:['',''])])}]});
  vi.mocked(worksheet.getWorksheetDrafts).mockResolvedValue({...id,review_token:'r',editable:true,reason:'',rows:[],
    blocked:[{group_id:'b',row_id:'v',step_token:'2'}]});
  vi.mocked(worksheet.submitWorksheetBatch).mockImplementation(async(_,request)=>({
    batch_id:request.batch_id,rows:request.rows.map(row=>({...row,version:1,decision:null})),skipped:[],
  }));
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  expect(await result()).toHaveProperty('value','Original');
  expect(screen.getByPlaceholderText('No damage')).toHaveProperty('value','');
  fireEvent.change(screen.getByRole('textbox',{name:'Step 2 Result'}),{target:{value:'20N~30N\nRef.'}});
  edit('Step 3(a) Comment','');
  fireEvent.click(button('Save report'));
  await waitFor(()=>expect(saveReport).toHaveBeenCalledOnce());
  expect(worksheet.submitWorksheetBatch).toHaveBeenCalledExactlyOnceWith('P',expect.objectContaining({
    action:'save',rows:[
      expect.objectContaining({step_token:'2',result:'20N~30N\nRef.',comment:''}),
      expect.objectContaining({step_token:'3(a)',base_result:'Original',result:'Original',base_comment:'Pass',comment:''}),
    ],
  }));
  expect(vi.mocked(saveReport).mock.lastCall![1]).toMatchObject({worksheet:[],worksheet_versions:[
    {group_id:'b',row_id:'v',step_token:'2',version:1},{group_id:'b',row_id:'v',step_token:'3(a)',version:1},
  ]});
});

it.each(['text','photo'])('separates engineering review from a complete Word receipt and prioritizes a new %s edit',async kind=>{
  mockPreview();
  photosChapter();
  vi.mocked(saveReport).mockImplementationOnce(savedReport(report,{
    body_review:[{group_id:'b',row_id:'v',step_token:'3(a)',status:'draft',reason:'Check evidence'}],
  }));
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  await result();
  fireEvent.click(button('Save report'));
  const receipt=await screen.findByText('Report saved.');
  expect(screen.queryByText(/not applied|Partially saved/)).toBeNull();
  expect(screen.getByText(/Engineering review/)).toBeTruthy();
  if (kind==='text') fireEvent.change(await result(),{target:{value:'Fail'}});
  else {
    fireEvent.change(await screen.findByLabelText('Local result photos'),{target:{files:[new File(['new'],'setup.png')]}});
    await screen.findByAltText(/setup\.png/);
  }
  expect(screen.getByText('Unsaved changes')).toBeTruthy();
  expect(document.body.contains(receipt)).toBe(false);
  if (kind==='text') {
    await screen.findByText('Draft saved');
    expect(screen.getByText('Unsaved changes')).toBeTruthy();
  }
});

it('previews the local photo order and caption without saving, then expires when the caption changes',async()=>{
  mockPreview();
  photosChapter();
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const local=await screen.findByLabelText('Local result photos');
  const files=['03.png','02.png'].map(name=>new File([name],name));
  fireEvent.change(local,{target:{files}});
  edit('Figures 3&4:','Current setup');
  const draft=await showPreview();
  expect(draft).toMatchObject({action:'none',mode:'save',chapters:[{kind:'group',
    request:{expected_revision:7,chapter_id:'six',group_id:'b',matrix_id:'M',
      photo_plan:{groups:[{caption:'Current setup',photos:[{file_index:0},{file_index:1}]}]}},
    files:files.map(file=>({name:file.name,content:btoa(file.name)})),
  }]});
  expect(previewReport).toHaveBeenCalledOnce();
  expect(saveGroupPhotos).not.toHaveBeenCalled();
  edit('Figures 3&4:','New caption');
  expect(screen.queryByTitle('Report preview PDF')).toBeNull();
  expect(screen.getByText(/Preview expired/)).toBeTruthy();
  fireEvent.click(button('Back to editor'));
  expect(screen.getByLabelText('Figures 3&4:')).toHaveProperty('value','New caption');
});

it('saves one group under its table, protects pending photos and signatures, and retries once after failure',async()=>{
  photosChapter();
  vi.mocked(saveReport).mockRejectedValueOnce(new ApiRequestError('Word is busy.',409,null));
  const visit=render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const local=await screen.findByLabelText('Local result photos');
  const files=['left.png','right.png'].map(name=>new File(['img'],name));
  fireEvent.change(local,{target:{files}});
  edit('Figures 3&4:','Current setup');
  expect(screen.getByLabelText('Current group')).toHaveProperty('disabled',false);
  expect(button('5. Test methods')).toHaveProperty('disabled',false);
  expect(screen.queryByRole('button',{name:'Save photos'})).toBeNull();
  expect(unload()).toBe(false);
  fireEvent.click(button('Save report'));
  await screen.findByText('Word is busy.');
  expect(vi.mocked(saveReport).mock.calls[0][1]).toMatchObject({expected_revision:7,output_id:'W',
    chapters:[{kind:'group',request:{chapter_id:'six',matrix_id:'M',group_id:'b',
      photo_plan:{groups:[{caption:'Current setup',layout:'auto',photos:[{file_index:0},{file_index:1}]}]}}}]});
  expect(screen.getByLabelText('Figures 3&4:')).toHaveProperty('value','Current setup');
  let accept!:(state:ReportAuthoringState)=>void;
  vi.mocked(saveReport).mockImplementationOnce((project,request)=>new Promise(resolve=>{
    accept=state=>resolve(savedReport(state)(project,request));
  }));
  const save=button('Save report');
  fireEvent.click(save);
  fireEvent.click(save);
  await waitFor(()=>expect(saveReport).toHaveBeenCalledTimes(2));
  const [first,second]=vi.mocked(saveReport).mock.calls.map(call=>call[1]);
  expect(second.request_id).not.toBe(first.request_id);
  expect(second).toEqual({...first,request_id:second.request_id});
  const saved={...report,revision:8,outputs:[{...report.outputs[0],output_id:'W2'}]};
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W2',revision:8,chapters});
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue(publishedWorksheet());
  await act(async()=>accept(saved));
  await result();
  expect(unload()).toBe(true);
  expect(screen.queryByText('Save photos')).toBeNull();
  expect(worksheet.applyWorksheetResults).not.toHaveBeenCalled();
  expect(worksheet.submitWorksheetBatch).not.toHaveBeenCalled();
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect((await import('./pendingChapter')).readPending('P','W',7)).toBeUndefined();
  visit.unmount();
});

it.each([true,false])('restores only the reviewed group and requires missing local files again (preparing=%s)',async preparing=>{
  photosChapter(preparing);
  const visit=render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  fireEvent.change(await screen.findByLabelText('Local result photos'),{target:{files:[new File(['img'],'setup.png')]}});
  edit('Figure 3:','Manual setup caption');
  visit.unmount();
  sessionStorage.clear();
  history.replaceState({},'');
  render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
  await screen.findByText(/Choose setup.png again/);
  expect(button(preparing?'Create report':'Save report')).toHaveProperty('disabled',false);
  expect(screen.getByLabelText('Figure 3:')).toHaveProperty('value','Manual setup caption');
  expect(screen.getByLabelText('Current group')).toHaveProperty('value','b');
  expect(unload()).toBe(true);
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(saveGroupPhotos).not.toHaveBeenCalled();
  expect(liveReportAction).not.toHaveBeenCalled();
});

it('blocks photo changes while Word is externally modified and preserves the in-progress caption',async()=>{
  photosChapter();
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  fireEvent.change(await screen.findByLabelText('Local result photos'),{target:{files:[new File(['img'],'trial.png')]}});
  edit('Figure 3:','Setup photo in progress');
  vi.mocked(getLiveStatus).mockResolvedValue({status:'changed',message:'External change',revision:7});
  await act(async()=>{window.dispatchEvent(new Event('focus'));});
  expect(await screen.findByText(/The project report changed/)).toBeTruthy();
  expect(button('Save report')).toHaveProperty('disabled',true);
  expect(screen.getByLabelText('Figure 3:')).toHaveProperty('value','Setup photo in progress');
  expect(saveGroupPhotos).not.toHaveBeenCalled();
});

it('keeps imported Word captions read-only, allows new groups and explains unmapped photos without writing',async()=>{
  const groups=photosChapter();
  groups[1].photo_plan!.groups=[{layout:'auto',locked:true,caption:'Manual caption',photos:[{slot_id:'photo-3',caption:''}]}];
  vi.mocked(getReportPhotoImage).mockResolvedValue({blob:new Blob(['photo']),fileName:'test.png'});
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  expect(await screen.findByLabelText('Figure 3:')).toHaveProperty('readOnly',true);
  expect(screen.queryByLabelText('Caption template for photo group 1')).toBeNull();
  expect(button('Add group')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Current group'),{target:{value:'a'}});
  await screen.findByText('Check unmatched images in Word.');
  expect(screen.queryByLabelText('Local result photos')).toBeNull();
  expect(saveGroupPhotos).not.toHaveBeenCalled();
});

it('follows a conclusion issue to the exact group and suffixed result without losing edited wording',async()=>{
  const conclusion: ReportChapter = {id:'summary',number:2,title:'2. Conclusions',
    conclusion_conflict:'An applied result is missing.',
    wording:{origin:'manual',templates:[],scenario:'custom',values:{}},
    blocks:[{id:'text',kind:'paragraph',text:'Original summary.',editable:true}],
    result_issues:[{group_id:'b',group_label:'B',row_id:'v',step_token:'3(a)',test_item:'Visual inspection',
      reason:'Confirmed result has not been written to Word.'}]};
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W',revision:7,chapters:[conclusion,...chapters]});
  render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
  await screen.findByRole('textbox',{name:'Conclusions'});
  expect(screen.getByText('An applied result is missing.')).toBeTruthy();
  edit('Conclusions','Engineer summary in progress.');
  expect(screen.getByText('Confirmed result has not been written to Word.')).toBeTruthy();
  fireEvent.click(button('Group B · Step 3(a) · Visual inspection'));
  const field=await result();
  expect(within(screen.getByRole('table',{name:'Test results for B'})).getByRole('textbox',{name:'Step 3(a) Result'})).toBe(field);
  expect(document.activeElement?.closest('tr')).toBe(field.closest('tr'));
  expect(saveWordChapter).not.toHaveBeenCalled();
  fireEvent.click(button('2. Conclusions'));
  expect(await screen.findByRole('textbox',{name:'Conclusions'})).toHaveProperty('value','Engineer summary in progress.');
});

it.each(['immediate','delayed'])('refreshes conclusions on the same Word revision with %s receipt checks',async timing=>{
  const conclusion:ReportChapter={id:'summary',number:2,title:'2. Conclusions',blocks:[
    {id:'text',kind:'paragraph',text:'All requirements were met.',editable:true}]};
  const outline={output_id:'W',revision:7,chapters:[conclusion,...chapters]};
  vi.mocked(getReportChapters).mockResolvedValueOnce(outline).mockResolvedValue({...outline,
    chapters:[{...conclusion,conclusion_conflict:'Save the outstanding result first.'},...chapters]});
  let saved:worksheet.WorksheetDraft|undefined;
  let rejectCheck: (reason:Error)=>void;
  vi.mocked(worksheet.getWorksheetDrafts).mockImplementation(async()=>{
    if (saved && timing==='delayed') return new Promise<worksheet.WorksheetDrafts>((_,reject)=>{rejectCheck=reject;});
    return {
      project_id:'P',matrix_id:'M',editable:true,reason:'',rows:saved?[saved]:[],review_token:'plan',
      adoption:saved?{...adoption,basis:'none',worksheet_review:'checked',can_save:false}:undefined,
    };
  });
  vi.mocked(worksheet.confirmWorksheetResult).mockImplementation(async(_,request)=>{
    saved={...request,version:1,decision:{outcome:'pass',confirmed_by:'Reviewer',confirmed_at:'2026-12-17'}};
    return saved;
  });
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  fireEvent.change(await result(),{target:{value:'No damage'}});
  edit('Step 3(a) Comment','Pass');
  fireEvent.click(button('Review step'));
  edit('Decision','pass');
  fireEvent.click(button('Confirm observation'));
  await screen.findByText('Decision · Pass');
  if (timing==='delayed') {
    expect(button('2. Conclusions')).toHaveProperty('disabled',true);
    await act(async()=>rejectCheck(new Error('Temporary network failure')));
    await waitFor(()=>expect(button('2. Conclusions')).toHaveProperty('disabled',false));
  }
  fireEvent.click(button('2. Conclusions'));
  await screen.findByText('Save the outstanding result first.');
  expect(getReportChapters).toHaveBeenCalledTimes(2);
});

it('recovers the same confirmed step in the full editor and after reopening without a deep link',async()=>{
  history.replaceState({},'', '/projects/P/report-workspace?matrix=M&group=b&row=v&step=3%28a%29&worksheet=6');
  const visit=render(<ProjectReportWorkspacePage projectId="P" entryProject={project} onBackToWorkbench={vi.fn()}/>);
  const field=await result();
  fireEvent.change(field,{target:{value:'Surface intact'}});
  fireEvent.blur(field);
  await screen.findByText('Draft saved');
  expect(screen.queryByText('Open full report')).toBeNull();
  expect(button('6. Test results').getAttribute('aria-current')).toBe('true');
  expect(syncLiveReport).toHaveBeenCalledOnce();
  visit.unmount();

  vi.mocked(syncLiveReport).mockResolvedValue({...report,live:{...report.live!,status:'preparing'}});
  const full=render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  expect(await result()).toHaveProperty('value','Surface intact');
  fireEvent.click(button('Step 3(a) · Not written'));
  expect(screen.getByText('v1')).toBeTruthy();
  fireEvent.click(button('Close comparison'));
  expect(screen.getAllByRole('table',{name:'Test results for B'})).toHaveLength(1);
  fireEvent.click(button('Review step'));
  expect(screen.queryByText('Use Result')).toBeNull();
  edit('Decision','pass');
  expect(screen.queryByLabelText('Engineer')).toBeNull();
  fireEvent.click(button('Confirm observation'));
  await screen.findByText('Decision · Pass');
  expect(worksheet.confirmWorksheetResult).toHaveBeenCalledExactlyOnceWith('P',expect.objectContaining({
    result:'Surface intact',observation:'Surface intact',outcome:'pass',expected_version:1,step_token:'3(a)',group_id:'b',
  }));
  expect(screen.queryByText(/Finish editing this tool/)).toBeNull();
  expect(unload()).toBe(true);
  full.unmount();

  sessionStorage.clear();
  history.replaceState({},'');
  render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
  const restored=await result();
  expect(document.activeElement).toBe(restored);
  expect(restored).toHaveProperty('value','Surface intact');
  expect(screen.getByRole('table',{name:'Test results for B'})).toBeTruthy();
  expect(screen.getByText('Decision · Pass')).toBeTruthy();
  fireEvent.click(button('Step 3(a) · Not written'));
  expect(screen.getByText('v2')).toBeTruthy();
  expect(worksheet.saveWorksheetDraft).toHaveBeenCalledOnce();
  expect(worksheet.confirmWorksheetResult).toHaveBeenCalledOnce();
  expect(liveReportAction).not.toHaveBeenCalled();
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(getReportCoverage).not.toHaveBeenCalled();
});

it('follows changed worksheet focus after browsing other evidence without reloading all coverage',async()=>{
  vi.mocked(getReportCoverage).mockResolvedValue({
    matrix_id:'M',has_confirmed_matrix:true,complete:false,counts:{},pending_mappings:[],
    rows:['1','3(a)'].map(step_token=>({group_id:'b',group_label:'B',row_id:'v',step_token,
      test_item:'Visual inspection',status:'missing',reasons:[],result_ids:[],usable_result_ids:[],
      applied_result_ids:[],word_differences:[]})),
  });
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const first=await result();
  expect(getReportCoverage).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText('Step evidence and Word differences'));
  const linked=await screen.findByRole('button',{name:/Step 3\(a\)/,expanded:true});
  fireEvent.click(screen.getByRole('button',{name:/Step 1 · Visual/}));
  expect(linked.getAttribute('aria-expanded')).toBe('false');
  act(()=>screen.getByRole('textbox',{name:'Step 1 Result'}).focus());
  act(()=>first.focus());
  expect(linked.getAttribute('aria-expanded')).toBe('true');
  expect(getReportCoverage).toHaveBeenCalledOnce();

  fireEvent.click(screen.getByRole('button',{name:/Step 1 · Visual/}));
  fireEvent.click(button('5. Test methods'));
  await waitFor(()=>expect(button('5. Test methods').getAttribute('aria-current')).toBe('true'));
  fireEvent.click(button('6. Test results'));
  const restored=await result();
  expect(document.activeElement).toBe(restored);
  fireEvent.click(screen.getByText('Step evidence and Word differences'));
  await screen.findByRole('button',{name:/Step 1 · Visual/,expanded:true});
  act(()=>screen.getByRole('textbox',{name:'Step 1 Result'}).focus());
  act(()=>restored.focus());
  expect(screen.getByRole('button',{name:/Step 3\(a\)/,expanded:true})).toBeTruthy();
  expect(getReportCoverage).toHaveBeenCalledTimes(2);
});

it.each(['no folder','no chapter'])('opens the selected step when there is %s',async scenario=>{
  if (scenario==='no folder') {
    vi.mocked(syncLiveReport).mockResolvedValue({...report,outputs:[],live:{...report.live!,status:'folder'}});
  } else {
    vi.mocked(getReportChapters).mockResolvedValue({output_id:'W',revision:7,chapters:chapters.slice(0,2)});
  }
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const field=await result();
  expect(document.activeElement).toBe(field);
  expect(screen.getByRole('table',{name:'Test results for B'})).toBeTruthy();
  fireEvent.change(field,{target:{value:'No visible damage'}});
  fireEvent.blur(field);
  await screen.findByText('Draft saved');
  expect(worksheet.getWorksheetWord).toHaveBeenCalledOnce();
  expect(liveReportAction).not.toHaveBeenCalled();
});

it('publishes independent table edits after a worksheet draft failure and keeps the unsent row',async()=>{
  vi.mocked(worksheet.saveWorksheetDraft).mockRejectedValueOnce(new Error('Offline'));
  vi.mocked(saveReport).mockImplementationOnce(savedReport({...report,revision:8},{
    status:'partial',excluded:[{kind:'worksheet',group_id:'b',row_id:'v',step_token:'3(a)',reason:'Unsent'}],
  }));
  render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Add note'}));
  edit('Note','Independent note');
  edit('Report section','six');
  const field=await result();
  act(()=>field.focus());
  fireEvent.change(field,{target:{value:'Cracked'}});
  fireEvent.blur(field);
  await screen.findByText(/Save failed/);
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W',revision:8,chapters});
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue(publishedWorksheet());
  fireEvent.click(button('Save report'));
  await waitFor(()=>expect(vi.mocked(saveReport).mock.calls[0]?.[1]).toMatchObject({
    chapters:[{kind:'tables',request:{chapters:[{chapter_id:'description'}]}}],
    worksheet:[{result:'Cracked'}],
  }));
  await screen.findByText(/1 not applied/);
  expect(await result()).toHaveProperty('value','Cracked');
});

it('protects unsaved Chapters 4 and 5 through a delayed save, recovery and confirmation in Chapter 6',async()=>{
  let rejectSave!:(reason:Error)=>void;
  vi.mocked(worksheet.saveWorksheetDraft).mockImplementationOnce(()=>new Promise((_,reject)=>{rejectSave=reject;}));
  vi.mocked(saveReportTables).mockResolvedValue({...report,revision:8});
  const back=vi.fn();
  const confirm=vi.spyOn(window,'confirm').mockReturnValue(false);
  try {
    render(<ReportWorkspace projectId="P" onBack={back}/>);
    fireEvent.click(await screen.findByRole('button',{name:'Add note'}));
    edit('Note','Retain note');
    edit('Report section','methods');
    edit('DWV · Condition','60 s DC');
    edit('Report section','six');
    const field=await result();
    act(()=>field.focus());
    fireEvent.change(field,{target:{value:'Cracked'}});
    fireEvent.blur(field);
    await waitFor(()=>expect(worksheet.saveWorksheetDraft).toHaveBeenCalledOnce());
    expect(button('4. Test description')).toHaveProperty('disabled',true);
    expect(button('Save report')).toHaveProperty('disabled',false);
    expect(saveReport).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Report section')).toHaveProperty('disabled',true);
    fireEvent.focus(window);
    expect(getLiveStatus).not.toHaveBeenCalled();
    await act(async()=>rejectSave(new Error('Offline')));
    await screen.findByText(/Save failed/);
    fireEvent.click(button('Back To Workspace'));
    expect(back).not.toHaveBeenCalled();
    expect(unload()).toBe(false);
    expect(button('5. Test methods')).toHaveProperty('disabled',true);
    expect(field).toHaveProperty('value','Cracked');
    fireEvent.click(button('Retry save'));
    await screen.findByText('Draft saved');
    expect(worksheet.getWorksheetWord).toHaveBeenCalledOnce();
    fireEvent.click(button('Review step'));
    expect(screen.queryByText('Use Result')).toBeNull();
    edit('Decision','fail');
    expect(screen.queryByLabelText('Engineer')).toBeNull();
    fireEvent.click(button('Confirm observation'));
    await screen.findByText('Decision · Fail');
    expect(screen.getByText('Unsaved changes')).toBeTruthy();
    expect(button('Save report')).toHaveProperty('disabled',false);
    expect(unload()).toBe(true);
    expect(saveReportTables).not.toHaveBeenCalled();
    expect(saveWordChapter).not.toHaveBeenCalled();
    expect(liveReportAction).not.toHaveBeenCalled();
    expect(syncLiveReport).toHaveBeenCalledOnce();
    expect(getReportChapters).toHaveBeenCalledOnce();
    edit('Report section','methods');
    expect(screen.getByDisplayValue('60 s DC')).toBeTruthy();
    edit('Report section','description');
    expect(screen.getByDisplayValue('Retain note')).toBeTruthy();
    expect(confirm).toHaveBeenCalledOnce();
    fireEvent.click(button('Save report'));
    await waitFor(()=>expect(vi.mocked(saveReport).mock.calls[0]?.[1].chapters[0].request.chapters).toEqual([
      expect.objectContaining({chapter_id:'description',edits:[expect.objectContaining({notes:[expect.objectContaining({text:'Retain note'})]})]}),
      expect.objectContaining({chapter_id:'methods',edits:[expect.objectContaining({rows:[expect.anything(),['DWV','EIA','60 s DC','10⁶ nA']]})]}),
    ]));
  } finally {confirm.mockRestore();}
});

const liveDraft:worksheet.WorksheetDraft={
  row_id:'v',group_id:'b',step_token:'3(a)',basis:'w'.repeat(64),base_result:'',base_comment:'',
  result:'No damage',comment:'Pass',observation:'No damage',observation_mode:'result',
  decision:{outcome:'pass',confirmed_by:'Engineer',confirmed_at:'2026-12-17'},version:5,word_state:'ready',
};
const adoption={basis:liveDraft.basis,token:'first',ready:1,written:0,conflicts:0,outdated:0,can_save:true,message:''};

it('withdraws an unsent worksheet warning only for an exact pre-flush undo',async()=>{
  const row={...liveDraft,decision:null};
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue(publishedWorksheet(row.basis));
  vi.mocked(worksheet.getWorksheetDrafts).mockResolvedValue({
    project_id:'P',matrix_id:'M',editable:true,reason:'',rows:[row],review_token:'plan',adoption,
  });
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  await result();
  edit('Step 3(a) Comment','PassX');
  expect(screen.getByText('Unsaved changes')).toBeTruthy();
  edit('Step 3(a) Comment','Pass');
  expect(screen.queryByText('Unsaved changes')).toBeNull();
  expect(worksheet.saveWorksheetDraft).not.toHaveBeenCalled();
  edit('Step 3(a) Comment','Fail');
  fireEvent.blur(screen.getByLabelText('Step 3(a) Comment'));
  await waitFor(()=>expect(worksheet.saveWorksheetDraft).toHaveBeenCalledOnce());
  edit('Step 3(a) Comment','FailX');
  edit('Step 3(a) Comment','Fail');
  expect(screen.getByText('Unsaved changes')).toBeTruthy();
  expect(saveReport).not.toHaveBeenCalled();
});

it('edits a written signed row directly and waits for the revised review ticket before saving its new text',async()=>{
  const original={...liveDraft,base_result:liveDraft.result,base_comment:liveDraft.comment,word_state:'written' as const};
  const id={project_id:'P',matrix_id:'M'};
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue({
    ...id,status:'current',basis:original.basis,file_name:'Report.docx',notice:'',
    groups:[{label:'B',headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:['1','3(a)'].map(token=>[token,'Visual inspection','No damage','Examine sample',
        ...(token==='1'?['','']:[original.result,original.comment])])}],
  });
  const drafts={...id,editable:true,reason:'',rows:[original],review_token:'plan',adoption};
  let review!:()=>void;
  vi.mocked(worksheet.getWorksheetDrafts).mockResolvedValueOnce(drafts).mockImplementationOnce(()=>new Promise(resolve=>{
    review=()=>resolve({...drafts,rows:[{...original,version:6,decision:null,result:'Crack',observation:'Crack',word_state:'outdated'}],
      adoption:{...adoption,token:'after-change',outdated:1,ready:0,can_save:false}});
  }));
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const field=await result();
  expect(field).toHaveProperty('disabled',false);
  fireEvent.change(field,{target:{value:'Crack'}});
  fireEvent.click(button('Save report'));
  await waitFor(()=>expect(worksheet.getWorksheetDrafts).toHaveBeenCalledTimes(2));
  expect(saveReport).not.toHaveBeenCalled();
  expect(worksheet.saveWorksheetDraft).toHaveBeenCalledExactlyOnceWith('P',expect.objectContaining({
    expected_version:5,step_token:'3(a)',result:'Crack',base_result:'No damage',comment:'Pass',
  }));
  await act(async()=>review());
  await waitFor(()=>expect(saveReport).toHaveBeenCalledExactlyOnceWith('P',expect.objectContaining({
    token:'after-change',worksheet:[],worksheet_versions:[{group_id:'b',row_id:'v',step_token:'3(a)',version:6}],
  })));
  expect(worksheet.confirmWorksheetResult).not.toHaveBeenCalled();
});

it('saves confirmed worksheet results with the full report footer and refreshes the Word revision without a chapter edit',async()=>{
  mockPreview();
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue({
    project_id:'P',matrix_id:'M',status:'current',basis:liveDraft.basis,file_name:'Report.docx',notice:'',
    groups:[{label:'B',headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:['1','3(a)'].map(token=>[token,'Visual inspection','No damage','Examine sample','',''])}],
  });
  vi.mocked(worksheet.getWorksheetDrafts).mockResolvedValue({
    project_id:'P',matrix_id:'M',editable:true,reason:'',rows:[liveDraft],review_token:'plan',adoption,
  });
  vi.mocked(worksheet.applyWorksheetResults).mockResolvedValue({revision:8,saved:1,written:1,token:'first',output_id:'W',plan_id:'p'});
  vi.mocked(getReportAuthoring).mockResolvedValue({...report,revision:8});
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  await result();
  expect(button('Save report')).toHaveProperty('disabled',false);
  expect(await showPreview()).toMatchObject({mode:'save',action:'none',token:'first',
    matrix_id:'M',output_id:'W',expected_revision:7,worksheet:[],chapters:[]});
  expect(worksheet.applyWorksheetResults).not.toHaveBeenCalled();
  fireEvent.click(button('Back to editor'));
  fireEvent.click(button('Save report'));
  await waitFor(()=>expect(saveReport).toHaveBeenCalledExactlyOnceWith('P',expect.objectContaining({
    matrix_id:'M',token:'first',plan_id:'previewed',request_id:expect.any(String),
  })));
  expect(worksheet.applyWorksheetResults).not.toHaveBeenCalled();
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(liveReportAction).not.toHaveBeenCalled();
  await waitFor(()=>expect(vi.mocked(getReportChapters).mock.calls.at(-1)?.[2]).toBe(8));
});

it('uses the new worksheet ticket when creating the first Word immediately after a confirmation',async()=>{
  mockPreview();
  vi.mocked(syncLiveReport).mockResolvedValue({...report,live:{...report.live!,status:'preparing'}});
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue({
    project_id:'P',matrix_id:'M',status:'preparing',basis:'none',file_name:'',notice:'',groups:[],
  });
  let saved:worksheet.WorksheetDraft|undefined;
  vi.mocked(worksheet.getWorksheetDrafts).mockImplementation(async()=>({
    project_id:'P',matrix_id:'M',editable:true,reason:'',rows:saved?[saved]:[],review_token:'plan',
    adoption:saved?{...adoption,basis:'none',worksheet_review:'checked',can_save:false}:undefined,
  }));
  vi.mocked(worksheet.confirmWorksheetResult).mockImplementation(async(_,request)=>{
    saved={...request,version:1,decision:{outcome:'pass',confirmed_by:'Reviewer',confirmed_at:'2026-12-17'}};
    return saved;
  });
  vi.mocked(liveReportAction).mockResolvedValue({...report,revision:8});
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  fireEvent.change(await result(),{target:{value:'No damage'}});
  fireEvent.change(screen.getByRole('textbox',{name:'Step 3(a) Comment'}),{target:{value:'Pass'}});
  fireEvent.click(button('Review step'));
  edit('Decision','pass');
  fireEvent.click(button('Confirm observation'));
  await screen.findByText('Decision · Pass');
  await waitFor(()=>expect(button('Create report')).toHaveProperty('disabled',false));
  expect(await showPreview()).toMatchObject({mode:'save',action:'none',worksheet_review:'checked'});
  expect(liveReportAction).not.toHaveBeenCalled();
  fireEvent.click(button('Back to editor'));
  fireEvent.click(button('Create report'));
  await waitFor(()=>expect(saveReport).toHaveBeenCalledExactlyOnceWith('P',expect.objectContaining({
    expected_revision:7,worksheet_review:'checked',plan_id:'previewed',
  })));
  expect(worksheet.applyWorksheetResults).not.toHaveBeenCalled();
});

it.each(['chapter=6','worksheet=6','matrix=M&group=b&row=v&step=3%28a%29'])(
  'uses the full editor, standard sync and a single worksheet for %s',async query=>{
    history.replaceState({},'', '/projects/P/report-workspace?'+query);
    const open=()=>render(<ProjectReportWorkspacePage projectId="P" entryProject={project} onBackToWorkbench={vi.fn()}/>);
    const visit=open();
    const field=await screen.findByRole('textbox',{name:query.startsWith('matrix')?'Step 3(a) Result':'Step 1 Result'});
    expect(document.activeElement).toBe(field);
    expect(button('6. Test results').getAttribute('aria-current')).toBe('true');
    expect(screen.getByLabelText('More tools')).toBeTruthy();
    expect(screen.getByText('Delivery history')).toBeTruthy();
    expect(screen.getByText('Word chapter text')).toBeTruthy();
    expect(screen.getByText('Step evidence and Word differences')).toBeTruthy();
    expect(screen.queryByText('Report files')).toBeNull();
    expect(document.querySelectorAll('.report-save-bar')).toHaveLength(1);
    expect(syncLiveReport).toHaveBeenCalledOnce();
    expect(worksheet.getWorksheet).toHaveBeenCalledOnce();
    expect(worksheet.getWorksheetWord).toHaveBeenCalledOnce();
    fireEvent.click(button('Collapse chapters'));
    expect(button('Expand chapters')).toBeTruthy();
    visit.unmount();
    open();
    await screen.findByRole('table');
    expect(button('Expand chapters')).toBeTruthy();
    fireEvent.click(button('Expand chapters'));
    expect(syncLiveReport).toHaveBeenCalledTimes(2);
    expect(liveReportAction).not.toHaveBeenCalled();
    expect(getReportChapters).toHaveBeenCalledTimes(2);
    expect(fetchReportWorkspace).toHaveBeenCalledTimes(2);
    expect(getReportCoverage).not.toHaveBeenCalled();
    expect(screen.queryByText('Import data')).toBeNull();
    expect(screen.getByText('LLCR dataset and readings').closest('[hidden]')).toBeTruthy();
  });

it('blocks navigation after a draft failure and reuses the same live session on retry',async()=>{
  history.replaceState({},'', '/projects/P/report-workspace?chapter=6&matrix=M&group=b&row=v&step=3%28a%29');
  vi.mocked(worksheet.saveWorksheetDraft).mockRejectedValueOnce(new Error('Offline'));
  render(<ProjectReportWorkspacePage projectId="P" entryProject={project} onBackToWorkbench={vi.fn()}/>);
  const field=await result();
  fireEvent.change(field,{target:{value:'Retain this observation'}});
  fireEvent.blur(field);
  await screen.findByText('Save failed');
  const five=button('5. Test methods');
  expect(five).toHaveProperty('disabled',true);
  fireEvent.click(five);
  expect(syncLiveReport).toHaveBeenCalledOnce();
  expect(field).toHaveProperty('value','Retain this observation');
  fireEvent.click(button('Retry save'));
  await screen.findByText('Draft saved');
  fireEvent.click(five);
  await waitFor(()=>expect(button('5. Test methods').getAttribute('aria-current')).toBe('true'));
  expect(syncLiveReport).toHaveBeenCalledOnce();
  // Another window's latest navigation must not redirect this visit.
  localStorage.clear();
  fireEvent.click(button('6. Test results'));
  expect(await result()).toHaveProperty('value','Retain this observation');
  expect(worksheet.saveWorksheetDraft).toHaveBeenCalledTimes(2);
});


it.each(['matrix=M&step=1','worksheet=6&matrix=M&group=b&row=v&step=1&step=3(a)'])(
  'never guesses the row or prepares a Word file for malformed links %s', async query=>{
    history.replaceState({},'', '/projects/P/report-workspace?'+query);
    render(<ProjectReportWorkspacePage projectId="P" entryProject={project} onBackToWorkbench={vi.fn()}/>);
    await screen.findByText(/ambiguous step link/);
    expect(syncLiveReport).not.toHaveBeenCalled();
    expect(worksheet.getWorksheet).not.toHaveBeenCalled();
  });

it('protects pending report chapters before applying results even if the backup arrives after opening',async()=>{
  history.replaceState({},'', '/projects/P/report-workspace?chapter=6&matrix=M&group=b&row=v&step=3%28a%29');
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue({
    project_id:'P',matrix_id:'M',status:'current',basis:liveDraft.basis,file_name:'Report.docx',notice:'',
    groups:[{label:'B',headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:['1','3(a)'].map(token=>[token,'Visual inspection','No damage','Examine sample','',''])}],
  });
  vi.mocked(worksheet.getWorksheetDrafts).mockResolvedValue({
    project_id:'P',matrix_id:'M',editable:true,reason:'',rows:[liveDraft],review_token:'plan',adoption,
  });
  const {keepPending}=await import('./pendingChapter');
  render(<ProjectReportWorkspacePage projectId="P" entryProject={project} onBackToWorkbench={vi.fn()}/>);
  const field=await result();
  const save=button('Save report');
  expect(save.closest('.report-save-bar')).toBeTruthy();
  expect(save).toHaveProperty('disabled',false);
  keepPending('P',{revision:7,output:'W',chapter:'purpose',targetId:'1',title:'Purpose',
    edits:{},methodCells:[],photos:[],missingPhotos:[],purposeKey:'purpose',liveWord:true});
  fireEvent.click(save);
  await screen.findByText(/Check unsaved chapter changes/);
  expect(worksheet.applyWorksheetResults).not.toHaveBeenCalled();
  expect(field).toHaveProperty('disabled',false);
  expect(syncLiveReport).toHaveBeenCalledOnce();
});

it('limits workbook tools to applicable groups while keeping legacy access',async()=>{
  const plan = await worksheet.getWorksheet('P',new AbortController().signal);
  plan.groups[0].rows[0].metrics=['force'];
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  await result();
  const force=screen.getByText('Mating and unmating force workbook');
  expect(force.closest('[hidden]')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Current group'),{target:{value:'a'}});
  await screen.findByText('Import data');
  expect(force.closest('[hidden]')).toBeNull();
  expect(screen.getByText('LLCR dataset and readings').closest('[hidden]')).toBeTruthy();
  fireEvent.click(button('Show all workbook tools'));
  expect(screen.getByText('LLCR dataset and readings').closest('[hidden]')).toBeNull();
});

it.each([
  {field:'Result',reload:false}, {field:'Result',reload:true},
  {field:'Comment',reload:false}, {field:'Comment',reload:true},
])('restores $field and the chapter position after Import data (reload=$reload)',async ({field,reload})=>{
  const plan=await worksheet.getWorksheet('P',new AbortController().signal);
  plan.groups[1].rows[1].metrics=['force'];
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const input=await screen.findByRole('textbox',{name:'Step 3(a) '+field});
  act(()=>input.focus());
  const pane=screen.getByRole('region',{name:'6. Test results'});
  const grid=screen.getByRole('region',{name:'Group test results'});
  pane.style.overflowY='auto';
  fireEvent.click(button('Full table'));
  pane.scrollTop=380;
  grid.scrollLeft=120;
  const importButton=button('Import data');
  act(()=>importButton.focus());
  fireEvent.click(importButton);
  pane.scrollTop=0;
  fireEvent.click(button(reload?'Back after importing':'Back without importing'));

  const restored=await screen.findByRole('textbox',{name:'Step 3(a) '+field});
  await waitFor(()=>expect(document.activeElement).toBe(restored));
  const restoredGrid=screen.getByRole('region',{name:'Group test results'});
  expect(pane.scrollTop).toBe(380);
  expect(restoredGrid.scrollLeft).toBe(120);
  expect(restoredGrid.getAttribute('data-full')).toBe('true');
  expect(screen.getByLabelText('Current group')).toHaveProperty('value','b');
});

it.each(['chapter=6','worksheet=6'])('keeps drafts editable without a prepared file on %s',async query=>{
  history.replaceState({},'', '/projects/P/report-workspace?'+query);
  vi.mocked(syncLiveReport).mockResolvedValue({...report,outputs:[],live:{...report.live!,status:'new'}});
  vi.mocked(liveReportAction).mockRejectedValueOnce(new Error('Template unavailable'));
  render(<ProjectReportWorkspacePage projectId="P" entryProject={project} onBackToWorkbench={vi.fn()}/>);
  const field=await screen.findByRole('textbox',{name:'Step 1 Result'});
  expect(liveReportAction).toHaveBeenCalledExactlyOnceWith('P','begin',7);
  fireEvent.change(field,{target:{value:'Observation while preparing'}});
  fireEvent.blur(field);
  await screen.findByText('Draft saved');
  expect(worksheet.saveWorksheetDraft).toHaveBeenCalledOnce();
  expect(worksheet.applyWorksheetResults).not.toHaveBeenCalled();
});

it('does not pick one of two Word chapters for a step link',async()=>{
  history.replaceState({},'', '/projects/P/report-workspace?matrix=M&group=b&row=v&step=3%28a%29');
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W',revision:7,chapters:[
    ...chapters,{...chapters[2],id:'other-six'},
  ]});
  render(<ProjectReportWorkspacePage projectId="P" entryProject={project} onBackToWorkbench={vi.fn()}/>);
  await screen.findByText(/multiple test results chapters/i);
  expect(worksheet.getWorksheet).not.toHaveBeenCalled();
  expect(liveReportAction).not.toHaveBeenCalled();
});

it('opens the exact step alongside retained wording without enabling Word replacement',async()=>{
  const conclusion: ReportChapter = {id:'summary',number:2,title:'2. Conclusions',
    wording:{origin:'manual',templates:[],scenario:'custom',values:{}},
    blocks:[{id:'text',kind:'paragraph',text:'Original summary.',editable:true}]};
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W',revision:7,chapters:[conclusion,...chapters]});
  const first=render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
  await screen.findByRole('textbox',{name:'Conclusions'});
  edit('Conclusions','Retain my uncommitted conclusion.');
  first.unmount();
  history.replaceState({},'', '/projects/P/report-workspace?matrix=M&group=b&row=v&step=3%28a%29&chapter=6');
  render(<ProjectReportWorkspacePage projectId="P" entryProject={project} onBackToWorkbench={vi.fn()}/>);
  expect(await result()).toBe(document.activeElement);
  expect(button('Import Word template…').matches(':disabled')).toBe(true);
  fireEvent.click(button('2. Conclusions'));
  expect(await screen.findByRole('textbox',{name:'Conclusions'})).toHaveProperty('value','Retain my uncommitted conclusion.');
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(worksheet.applyWorksheetResults).not.toHaveBeenCalled();
});

it('checks the synchronized Matrix in parallel but never edits an obsolete plan',async()=>{
  let release!:(value:worksheet.WorksheetPlan)=>void;
  const slow=new Promise<worksheet.WorksheetPlan>(resolve=>{release=resolve;});
  vi.mocked(worksheet.getWorksheet).mockReturnValueOnce(slow);
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  await waitFor(()=>expect(worksheet.getWorksheetWord).toHaveBeenCalledOnce());
  expect(screen.queryByLabelText('Step 3(a) Result')).toBeNull();
  await act(async()=>release({project_id:'P',matrix_id:'new',revision:3,groups:[]}));
  await screen.findByText(/Matrix changed during the check/);
  expect(worksheet.saveWorksheetDraft).not.toHaveBeenCalled();
  expect(worksheet.getWorksheet).toHaveBeenCalledOnce();
});

it('uses the project details checked with this outline, without a second information request',async()=>{
  const summary=vi.mocked((await import('../../api/reportAuthoring')).getReportProjectInformation);
  vi.mocked(getReportChapters).mockResolvedValueOnce({output_id:'W',revision:7,chapters,
    information:{template_name:'Matched.docx',fields:[],warnings:[],update_available:false} as
      import('../../api/reportAuthoring').ReportProjectInformation});
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  await result();
  expect(summary).not.toHaveBeenCalled();
});

it('refreshes an open worksheet without re-preparing a missing template after another tab signs',async()=>{
  // Report, Tested and the evidence summary all receive the same broadcast.
  const listeners=new Set<Channel>();
  class Channel {
    onmessage?:(event:{data:{tab:string;project:string}})=>void;
    constructor(name:string){if(name.includes('connlab-results')) listeners.add(this);}
    close(){listeners.delete(this);}
  }
  vi.stubGlobal('BroadcastChannel',Channel);
  try {
    history.replaceState({},'', '/projects/P/report-workspace?chapter=6');
    vi.mocked(syncLiveReport).mockResolvedValue({...report,outputs:[],live:{...report.live!,status:'new'}});
    vi.mocked(liveReportAction).mockRejectedValueOnce(new Error('Template unavailable'));
    render(<ProjectReportWorkspacePage projectId="P" entryProject={project} onBackToWorkbench={vi.fn()}/>);
    await screen.findByRole('textbox',{name:'Step 1 Result'});
    const before=vi.mocked(worksheet.getWorksheetDrafts).mock.calls.length;
    act(()=>{
      for(const listener of [...listeners]) listener.onmessage?.({data:{tab:'other',project:'P'}});
    });
    await waitFor(()=>expect(worksheet.getWorksheetDrafts).toHaveBeenCalledTimes(before+1));
    expect(liveReportAction).toHaveBeenCalledOnce();
  } finally {vi.unstubAllGlobals();}
});

it.each(['chapter release','continued text','text during refresh','composition start','composition during refresh','round change'])(
  'retains a focused cell during peer publication, checking the final scope · %s',async phase=>{
    const listeners=new Set<Channel>();
    class Channel {
      onmessage?:(event:{data:{tab:string;project:string;chapterRevision:number}})=>void;
      constructor(name:string){if(name.includes('connlab-results')) listeners.add(this);}
      close(){listeners.delete(this);}
    }
    vi.stubGlobal('BroadcastChannel',Channel);
    const step={group_id:'b',row_id:'v',step_token:'3(a)',group_label:'B',test_item:'Visual inspection'};
    const state=(revision:number)=>({...report,revision,live:{...report.live!,internal:true,structured_content:true},
      context:{...report.context,steps:[step]},outputs:[{...report.outputs[0],output_id:'W'+revision,artifact:{sha256:String(revision).repeat(64)}}]});
    let revision=7;
    const basis=()=>String(revision).repeat(64);
    vi.mocked(syncLiveReport).mockImplementation(async()=>state(revision));
    vi.mocked(getLiveStatus).mockImplementation(async()=>({status:'current',message:'',revision}));
    vi.mocked(getReportChapters).mockImplementation(async()=>({output_id:'W'+revision,revision,chapters}));
    vi.mocked(worksheet.getWorksheetWord).mockImplementation(async()=>publishedWorksheet(basis()));
    vi.mocked(worksheet.getWorksheetDrafts).mockImplementation(async()=>({
      project_id:'P',matrix_id:'M',editable:true,reason:'',review_token:'scope',
      merge_token:revision===8 && phase==='round change'?'new round':'original',
      rows:[{...liveDraft,basis:basis(),decision:null,comment:'Failed'}],adoption:{...adoption,basis:basis(),ready:0,can_save:false},
    }));
    render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
    const field=()=>screen.getByRole('textbox',{name:'Step 3(a) Comment'}) as HTMLTextAreaElement;
    await screen.findByRole('textbox',{name:'Step 3(a) Comment'});
    const before=field();
    act(()=>{before.focus();before.setSelectionRange(1,4,'backward');});
    const copy='report-drafts:P';
    const backup=(n:number)=>runtimeLocalStorage.setItem(copy,
      JSON.stringify({identity:draftIdentity(state(n)),entries:{purpose:{title:'Peer only'}}}));
    const signalStorage=()=>act(()=>{window.dispatchEvent(new StorageEvent('storage',{key:storageNamespace(copy)}));});
    if (phase==='chapter release' || phase==='continued text') backup(7);
    if (phase==='composition start') fireEvent.compositionStart(before);
    let release:(()=>void)|undefined;
    if (phase.endsWith('during refresh')) vi.mocked(getReportChapters).mockImplementationOnce(async()=>{
      await new Promise<void>(done=>{release=done;});
      return {output_id:'W8',revision:8,chapters};
    });
    const announce=async(n:number)=>act(async()=>{
      revision=n;
      for(const listener of [...listeners]) listener.onmessage?.({data:{tab:'other',project:'P',chapterRevision:n}});
    });
    await announce(8);
    if (phase.endsWith('during refresh')) await waitFor(()=>expect(release).toBeDefined());
    if (phase==='composition during refresh') fireEvent.compositionStart(before);
    if (phase==='continued text' || phase==='text during refresh') {
      backup(8);
      signalStorage();
    }
    if (release) await act(async()=>{release!();});
    expect(saveReport).not.toHaveBeenCalled();
    if (phase==='round change') {
      await screen.findByText(/Another window saved the report/);
      return;
    }
    expect(document.activeElement).toBe(before);
    if (phase.startsWith('composition')) fireEvent.compositionEnd(before);
    else {
      if (phase!=='chapter release') await announce(9);
      expect(runtimeLocalStorage.getItem(copy)).toContain('Peer only');
      runtimeLocalStorage.removeItem(copy);
      signalStorage();
    }
    await waitFor(()=>expect(field()).not.toBe(before));
    const current=field();
    expect(current.disabled).toBe(false);
    expect(document.activeElement).toBe(current);
    expect([current.selectionStart,current.selectionEnd,current.selectionDirection]).toEqual([1,4,'backward']);
    expect(current.value).toBe('Failed');
    expect(worksheet.saveWorksheetDraft).not.toHaveBeenCalled();
    expect(worksheet.confirmWorksheetResult).not.toHaveBeenCalled();
  },
);

it('never presents a mismatched write receipt as a successful save',async()=>{
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue({
    project_id:'P',matrix_id:'M',status:'current',basis:liveDraft.basis,file_name:'Report.docx',notice:'',
    groups:[{label:'B',headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:['1','3(a)'].map(token=>[token,'Visual inspection','No damage','Examine sample','',''])}],
  });
  vi.mocked(worksheet.getWorksheetDrafts).mockResolvedValue({
    project_id:'P',matrix_id:'M',editable:true,reason:'',rows:[liveDraft],review_token:'plan',adoption,
  });
  vi.mocked(saveReport).mockImplementationOnce(async(project,request)=>({
    ...await savedReport({...report,revision:8})(project,request),request_id:'different',
  }));
  vi.mocked(getReportAuthoring).mockResolvedValue({...report,revision:8});
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  await result();
  fireEvent.click(button('Save report'));
  await screen.findByText(/Could not verify the save receipt/);
  expect(screen.queryByText(/Report saved/)).toBeNull();
  expect(button('Save report')).toHaveProperty('disabled',true);
  const original=vi.mocked(saveReport).mock.calls[0][1];
  fireEvent.click(button('Save report'));
  expect(saveReport).toHaveBeenCalledOnce();
  const reply=savedReport({...report,revision:8});
  vi.mocked(saveReport).mockImplementationOnce(async(...args)=>({...await reply(...args),replayed:true}));
  fireEvent.click(button('Check receipt'));
  await waitFor(()=>expect(vi.mocked(saveReport).mock.calls[1]?.[1]).toEqual({...original,receipt_only:true}));
  expect(worksheet.applyWorksheetResults).not.toHaveBeenCalled();
});

it('saves once from the reviewed preview and reopens a partial receipt without another write',async()=>{
  mockPreview();
  const issue={kind:'worksheet',group_id:'b',row_id:'v',step_token:'3(a)',status:'figure_pending',reason:'Check reference'};
  vi.mocked(saveReport).mockImplementation(savedReport(report,{
    status:'partial',excluded:[issue],applied:[{kind:'chapter',chapter:4}],
  }));
  render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
  await screen.findByRole('button',{name:'Add note'});
  await showPreview();
  const preview=screen.getByRole('dialog',{name:'Preview report'});
  expect(saveReport).not.toHaveBeenCalled();
  fireEvent.click(within(preview).getByRole('button',{name:'Save report'}));
  const receipt=await screen.findByRole('dialog',{name:'Save receipt'});
  expect(within(receipt).getByText('Test plan')).toBeTruthy();
  expect(vi.mocked(saveReport).mock.calls[0][1].plan_id).toBe('previewed');
  fireEvent.click(within(receipt).getByRole('button',{name:'Back to editing'}));
  fireEvent.click(button('View receipt'));
  expect(screen.getByRole('dialog',{name:'Save receipt'})).toBeTruthy();
  fireEvent.click(button('Back to editing'));
  expect(saveReport).toHaveBeenCalledTimes(1);
  fireEvent.click(button('Save report'));
  await waitFor(()=>expect(saveReport).toHaveBeenCalledTimes(2));
  await screen.findByRole('button',{name:'View receipt'});
  expect(screen.queryByRole('dialog',{name:'Save receipt'})).toBeNull();
  fireEvent.click(button('View receipt'));
  const select=screen.getByLabelText('Session receipts');
  fireEvent.change(select,{target:{value:vi.mocked(saveReport).mock.calls[0][1].request_id}});
  const previous=screen.getByRole('dialog',{name:'Previous receipt'});
  expect(within(previous).queryByRole('button',{name:'Go to'})).toBeNull();
  expect(saveReport).toHaveBeenCalledTimes(2);
});

it('retains the local method after successful publication until the matching chapters can be reloaded',async()=>{
  const next={...report,revision:8};
  vi.mocked(saveReport).mockImplementationOnce(savedReport(next,{
    status:'partial',applied:[{kind:'tables',index:0,part:'description'}],
    excluded:[{kind:'tables',index:0,part:'methods',reason:'Check this method'}],
  }));
  render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Add note'}));
  edit('Note','Accepted');
  edit('Report section','methods');
  edit('DWV · Condition','Keep this method');
  vi.mocked(getReportChapters).mockRejectedValueOnce(new Error('Read failed'))
    .mockImplementation(async(_,output_id,revision)=>({output_id,revision,chapters}));
  fireEvent.click(button('Save report'));
  await screen.findByText(/Check the earlier draft/);
  expect(screen.getByDisplayValue('Keep this method')).toBeTruthy();
  expect(button('Save report')).toHaveProperty('disabled',true);
  vi.mocked(getLiveStatus).mockResolvedValueOnce({status:'current',message:'',revision:9});
  fireEvent.click(button('Reload report'));
  await screen.findByText(/The report changed during reload/);
  expect(screen.getByDisplayValue('Keep this method')).toBeTruthy();
  expect(button('Save report')).toHaveProperty('disabled',true);
  vi.mocked(getLiveStatus).mockResolvedValue({status:'current',message:'',revision:8});
  fireEvent.click(button('Reload report'));
  const receipt=await screen.findByRole('dialog',{name:'Save receipt'});
  expect(within(receipt).getByText(/DWV · Condition · DC/)).toBeTruthy();
  expect(within(receipt).getByText(/DWV · Condition · Keep this method/)).toBeTruthy();
  expect(await screen.findByDisplayValue('Keep this method')).toBeTruthy();
  expect(saveReport).toHaveBeenCalledTimes(1);
});

it('focuses the omitted photo gallery, method table and suffixed worksheet step without writing again',async()=>{
  mockPreview();
  const sample={id:'samples',number:3,title:'3. Sample description',blocks:[],photo_plan:{start:1,groups:[]}};
  const issue={kind:'worksheet',group_id:'b',row_id:'v',step_token:'3(a)',status:'figure_pending',reason:'Check reference'};
  const source={...report,context:{...report.context,
    steps:[{...issue,group_label:'B',test_item:'Visual inspection'}]}};
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W',revision:7,chapters:[...chapters,sample]});
  vi.mocked(syncLiveReport).mockResolvedValue(source);
  const omitted=[issue,{kind:'sample',chapter:3,part:'photos',reason:'Check photos'},
    {kind:'tables',chapter:5,reason:'Check source'}];
  vi.mocked(previewReport).mockImplementationOnce(async (_,request)=>({
    input_id:'1'.repeat(64),plan_id:'previewed',mode:request.mode,action:'update',status:'partial',
    word_changed:true,retained:[],applied:[],content_base64:btoa('%PDF-1.4'),page_count:2,
    targets:[],excluded:omitted,warnings:[],
  }));
  vi.mocked(saveReport).mockImplementation(savedReport(source,{
    status:'partial',excluded:omitted,applied:[{kind:'chapter',chapter:4}],
  }));
  render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
  await screen.findByRole('button',{name:'Add note'});
  await showPreview();
  fireEvent.click(button('Review photos'));
  const photos=await screen.findByRole('region',{name:'Sample photos'});
  expect(photos.contains(document.activeElement)).toBe(true);
  expect(saveReport).not.toHaveBeenCalled();
  fireEvent.click(button('Save report'));
  const receipt=await screen.findByRole('dialog',{name:'Save receipt'});
  fireEvent.click(within(receipt).getByRole('button',{name:'Review source'}));
  const method=await screen.findByLabelText('DWV · Condition');
  expect(method.closest('.rt-editor')!.contains(document.activeElement)).toBe(true);
  fireEvent.click(button('View receipt'));
  fireEvent.click(button('Review step'));
  const field=await result();
  await waitFor(()=>expect(document.activeElement).toBe(field));
  expect(screen.getByLabelText('Current group')).toHaveProperty('value','b');
  fireEvent.click(button('View receipt'));
  fireEvent.click(within(screen.getByRole('dialog',{name:'Save receipt'})).getByRole('button',{name:'Review step'}));
  await waitFor(()=>expect(document.activeElement).toBe(field));
  expect(saveReport).toHaveBeenCalledTimes(1);
});

it('opens the submitted Comment in the requested group even with a repeated step number',async()=>{
  const identity={group_id:'b',row_id:'v',step_token:'3(a)'};
  const source={...report,context:{...report.context,
    steps:['a','b'].map(group_id=>({...identity,group_id,group_label:group_id.toUpperCase(),test_item:'Visual inspection'}))}};
  vi.mocked(syncLiveReport).mockResolvedValue(source);
  vi.mocked(saveReport).mockImplementation(savedReport(source,{
    targets:[{...identity,mode:'write',base_result:'Before',base_comment:'Pass',result:'After',comment:'Fail'}],
  }));
  render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
  await screen.findByRole('button',{name:'Add note'});
  fireEvent.click(button('Save report'));
  fireEvent.click(await screen.findByRole('button',{name:'View receipt'}));
  fireEvent.click(button('Go to Comment'));
  const cell=await screen.findByRole('textbox',{name:'Step 3(a) Comment'});
  await waitFor(()=>expect(document.activeElement).toBe(cell));
  expect(screen.getByLabelText('Current group')).toHaveProperty('value','b');
  expect(saveReport).toHaveBeenCalledTimes(1);
});

it.each(['Result','Comment'])('publishes success only when the same $0 accepts the first key',async column=>{
  const next={...report,revision:8,outputs:[{...report.outputs[0],output_id:'W2'}]};
  vi.mocked(saveReport).mockImplementationOnce(savedReport(next));
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const label='Step 3(a) '+column;
  const original=await screen.findByRole('textbox',{name:label});
  act(()=>original.focus());
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W2',revision:8,chapters});
  let release!:()=>void;
  vi.mocked(worksheet.getWorksheetWord).mockImplementationOnce(()=>new Promise(resolve=>{
    release=()=>resolve(publishedWorksheet());
  }));
  const save=button('Save report');
  act(()=>save.focus());
  fireEvent.click(save);
  await waitFor(()=>expect(release).toBeDefined());
  expect(screen.queryByText('Report saved.')).toBeNull();
  expect(screen.getByText(/Written to Word · Restoring worksheet/)).toBeTruthy();
  expect(button('Save report')).toHaveProperty('disabled',true);
  await act(async()=>release());
  await screen.findByText('Report saved.');
  const field=screen.getByRole('textbox',{name:label}) as HTMLTextAreaElement;
  expect(document.activeElement).toBe(field);
  expect(field.disabled).toBe(false);
  expect(field.selectionStart).toBe(field.value.length);
  expect(screen.getByLabelText('Current group')).toHaveProperty('value','b');
  const final=field.value+'12.3abc';
  fireEvent.change(field,{target:{value:final}});
  await waitFor(()=>expect(worksheet.saveWorksheetDraft).toHaveBeenCalled());
  expect(field.value).toBe(final);
  expect(saveReport).toHaveBeenCalledTimes(1);
});

it('keeps the newly focused worksheet row selected during a late Word read',async()=>{
  const next={...report,revision:8,outputs:[{...report.outputs[0],output_id:'W2'}]};
  vi.mocked(saveReport).mockImplementationOnce(savedReport(next));
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  const original=await result();
  act(()=>original.focus());
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W2',revision:8,chapters});
  let release!:()=>void;
  vi.mocked(worksheet.getWorksheetWord).mockImplementationOnce(()=>new Promise(resolve=>{
    release=()=>resolve(publishedWorksheet());
  }));
  fireEvent.click(button('Save report'));
  await waitFor(()=>expect(release).toBeDefined());
  const other=await screen.findByRole('cell',{name:'Step 1 Result'});
  act(()=>other.focus());
  expect(other.closest('tr')?.classList.contains('is-target')).toBe(true);
  await act(async()=>release());
  await screen.findByText('Report saved.');
  const field=screen.getByRole('textbox',{name:'Step 1 Result'});
  expect(document.activeElement).toBe(field);
  expect(field.closest('tr')?.classList.contains('is-target')).toBe(true);
  expect(saveReport).toHaveBeenCalledTimes(1);
});

it('does not take back focus after the user moves on during a worksheet read',async()=>{
  const next={...report,revision:8,outputs:[{...report.outputs[0],output_id:'W2'}]};
  vi.mocked(saveReport).mockImplementationOnce(savedReport(next));
  render(<><button>Another task</button><ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/></>);
  const original=await result();
  act(()=>original.focus());
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W2',revision:8,chapters});
  let release!:()=>void;
  vi.mocked(worksheet.getWorksheetWord).mockImplementationOnce(()=>new Promise(resolve=>{
    release=()=>resolve(publishedWorksheet());
  }));
  fireEvent.click(button('Save report'));
  await screen.findByText(/Written to Word · Restoring worksheet/);
  const other=button('Another task');
  act(()=>other.focus());
  await waitFor(()=>expect(release).toBeDefined());
  await act(async()=>release());
  await screen.findByText('Report saved.');
  expect(document.activeElement).toBe(other);
  expect(button('Save report')).toHaveProperty('disabled',false);
});

it('stops after a saved report when a successful read has a different revision or Word basis',async()=>{
  const next={...report,revision:8,outputs:[{...report.outputs[0],output_id:'W2'}]};
  vi.mocked(saveReport).mockImplementationOnce(savedReport(next));
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  await result();
  // The endpoint reports success, but sends the previous outline.
  fireEvent.click(button('Save report'));
  await screen.findByText(/outline does not match the saved report/);
  expect(button('Save report')).toHaveProperty('disabled',true);
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W2',revision:8,chapters});
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue(publishedWorksheet('other-file'));
  fireEvent.click(button('Reload report'));
  await screen.findByText(/Word changed while opening/);
  expect(button('Save report')).toHaveProperty('disabled',true);
  const retry=await screen.findByRole('button',{name:'Reload report'});
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue(publishedWorksheet());
  fireEvent.click(retry);
  await waitFor(()=>expect(button('Save report')).toHaveProperty('disabled',false));
  expect(saveReport).toHaveBeenCalledOnce();
});

it('keeps a conflicting request on a canceled or failed reload and discards only after a verified read',async()=>{
  const confirm=vi.spyOn(window,'confirm').mockReturnValueOnce(false).mockReturnValue(true);
  try{
    render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
    fireEvent.click(await screen.findByRole('button',{name:'Add note'}));
    edit('Note','Keep my note');
    vi.mocked(saveReport).mockRejectedValueOnce(new TypeError('Connection lost'))
      .mockRejectedValueOnce(new ApiRequestError('That save has changed or been superseded.',409,null));
    fireEvent.click(button('Save report'));
    fireEvent.click(await screen.findByRole('button',{name:'Check receipt'}));
    const reload=await screen.findByRole('button',{name:'Reload and discard edits…'});
    const id=vi.mocked(saveReport).mock.calls[0][1].request_id;
    fireEvent.click(reload);
    expect(screen.getByDisplayValue('Keep my note')).toBeTruthy();
    expect(button('Save report')).toHaveProperty('disabled',true);
    vi.mocked(getReportChapters).mockRejectedValueOnce(new Error('Reload interrupted.'));
    fireEvent.click(reload);
    await screen.findByText('Reload interrupted.');
    expect(screen.getByDisplayValue('Keep my note')).toBeTruthy();
    expect(screen.getByText(new RegExp(id))).toBeTruthy();
    expect(button('Save report')).toHaveProperty('disabled',true);
    fireEvent.click(button('Reload and discard edits…'));
    await waitFor(()=>expect(screen.queryByDisplayValue('Keep my note')).toBeNull());
    expect(screen.queryByText(new RegExp(id))).toBeNull();
    expect(saveReport).toHaveBeenCalledTimes(2);
    expect(vi.mocked(saveReport).mock.lastCall![1]).toMatchObject({request_id:id,receipt_only:true});
  } finally {confirm.mockRestore();}
});

it('keeps a retained gallery receipt active across chapter visits until the actual caption is changed',async()=>{
  mockPreview();
  const sample={id:'samples',number:3,title:'3. Sample description',blocks:[],photo_plan:{start:1,groups:[]}};
  vi.mocked(getReportChapters).mockImplementation(async(_,output_id,revision)=>({output_id,revision,chapters:[...chapters,sample]}));
  vi.mocked(saveReport).mockImplementationOnce(savedReport({...report,revision:8},{
    status:'partial',applied:[{kind:'sample',index:0,chapter:3}],
    excluded:[{kind:'sample',index:0,part:'photos',reason:'Check this photo'}],
  }));
  render(<ReportWorkspace projectId="P" onBack={vi.fn()}/>);
  await screen.findByRole('button',{name:'Add note'});
  edit('Report section','samples');
  fireEvent.change(await screen.findByLabelText('Local sample photos'),{target:{files:[new File(['img'],'sample.png')]}});
  edit('Figure 1:','Current sample');
  edit('Report section','description');
  fireEvent.click(button('Save report'));
  const receipt=await screen.findByRole('dialog',{name:'Save receipt'});
  expect(within(receipt).getByText('0 photos')).toBeTruthy();
  expect(within(receipt).getByText(/1 photo · Current sample/)).toBeTruthy();
  fireEvent.click(within(receipt).getByRole('button',{name:'Review photos'}));
  await screen.findByDisplayValue('Current sample');
  fireEvent.click(button('View receipt'));
  fireEvent.click(button('Back to editing'));
  edit('Report section','methods');
  edit('Report section','samples');
  expect(button('View receipt')).toBeTruthy();
  edit('Figure 1:','Changed caption');
  expect(await screen.findByRole('button',{name:'View previous receipt'})).toBeTruthy();
  expect(saveReport).toHaveBeenCalledTimes(1);
});
