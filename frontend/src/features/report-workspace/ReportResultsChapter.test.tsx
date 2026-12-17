import '../../api/runtime.testHelpers';
import {act, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {beforeEach, expect, it, vi} from 'vitest';
import {fetchReportWorkspace, type Project} from '../../api/client';
import {getReportChapters, saveReportTables, saveWordChapter, type ReportChapter} from '../../api/reportChapters';
import {getReportAuthoring, getLiveStatus, liveReportAction, syncLiveReport, type ReportAuthoringState} from '../../api/reportAuthoring';
import {getReportCoverage} from '../../api/reportAuthoringBatch';
import * as worksheet from '../../api/resultsWorksheet';
import ResultsWorksheet from './ResultsWorksheet';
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
  getReportAuthoring:vi.fn(), syncLiveReport:vi.fn(), getLiveStatus:vi.fn(), liveReportAction:vi.fn(),
  getReportProjectInformation:async () => ({fields:[], warnings:[], update_available:false}),
}));
vi.mock('../../api/reportAuthoringBatch', async importOriginal => ({
  ...await importOriginal<typeof import('../../api/reportAuthoringBatch')>(), getReportCoverage:vi.fn(),
}));
vi.mock('../../api/resultsWorksheet', () => ({
  getWorksheet:vi.fn(), getWorksheetWord:vi.fn(), getWorksheetDrafts:vi.fn(),
  applyWorksheetResults:vi.fn(), submitWorksheetBatch:vi.fn(), saveWorksheetDraft:vi.fn(), confirmWorksheetResult:vi.fn(),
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
const button=(name:string)=>screen.getByRole('button',{name});
const unload=()=>window.dispatchEvent(new Event('beforeunload',{cancelable:true}));

it('recovers the same confirmed step in the full editor and after reopening without a deep link',async()=>{
  const openReport=vi.fn();
  const standalone=render(<ResultsWorksheet project={project} target={target} back={vi.fn()} openReport={openReport}/>);
  const field=await result();
  fireEvent.change(field,{target:{value:'Surface intact'}});
  fireEvent.blur(field);
  await screen.findByText('Draft saved');
  fireEvent.click(button('Open full report'));
  expect(openReport).toHaveBeenCalledWith(target);
  expect(syncLiveReport).not.toHaveBeenCalled();
  standalone.unmount();

  vi.mocked(syncLiveReport).mockResolvedValue({...report,live:{...report.live!,status:'preparing'}});
  const full=render(<ReportWorkspace projectId="P" evidenceStep={openReport.mock.calls[0][0]} onBack={vi.fn()}/>);
  expect(await result()).toHaveProperty('value','Surface intact');
  expect(screen.getByText('v1')).toBeTruthy();
  expect(screen.getAllByRole('table',{name:'Test results for B'})).toHaveLength(1);
  fireEvent.click(button('Confirm result'));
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
    expect(button('Save report')).toHaveProperty('disabled',true);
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
    fireEvent.click(button('Confirm result'));
    expect(screen.queryByText('Use Result')).toBeNull();
    edit('Decision','fail');
    expect(screen.queryByLabelText('Engineer')).toBeNull();
    fireEvent.click(button('Confirm observation'));
    await screen.findByText('Decision · Fail');
    expect(screen.getByText('Unsaved report tables')).toBeTruthy();
    expect(button('Save report')).toHaveProperty('disabled',false);
    expect(unload()).toBe(false);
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
    await waitFor(()=>expect(saveReportTables).toHaveBeenCalledExactlyOnceWith('P','W',7,[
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

it('saves confirmed worksheet results with the full report footer and refreshes the Word revision without a chapter edit',async()=>{
  vi.mocked(worksheet.getWorksheetWord).mockResolvedValue({
    project_id:'P',matrix_id:'M',status:'current',basis:liveDraft.basis,file_name:'Report.docx',notice:'',
    groups:[{label:'B',headers:['Step','Test','Requirement','Step Description','Result','Comment'],
      rows:['1','3(a)'].map(token=>[token,'Visual inspection','No damage','Examine sample','',''])}],
  });
  vi.mocked(worksheet.getWorksheetDrafts).mockResolvedValue({
    project_id:'P',matrix_id:'M',editable:true,reason:'',rows:[liveDraft],review_token:'plan',adoption,
  });
  vi.mocked(worksheet.applyWorksheetResults).mockResolvedValue({revision:8,saved:1,written:1});
  vi.mocked(getReportAuthoring).mockResolvedValue({...report,revision:8});
  render(<ReportWorkspace projectId="P" evidenceStep={target} onBack={vi.fn()}/>);
  await result();
  expect(button('Save report')).toHaveProperty('disabled',false);
  fireEvent.click(button('Save report'));
  await waitFor(()=>expect(getReportAuthoring).toHaveBeenCalledWith('P'));
  expect(worksheet.applyWorksheetResults).toHaveBeenCalledExactlyOnceWith('P',{
    matrix_id:'M',token:'first',request_id:expect.any(String),
  });
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(liveReportAction).not.toHaveBeenCalled();
  await waitFor(()=>expect(vi.mocked(getReportChapters).mock.calls.at(-1)?.[2]).toBe(8));
});

it('uses the new worksheet ticket when creating the first Word immediately after a confirmation',async()=>{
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
  fireEvent.click(button('Confirm result'));
  edit('Decision','pass');
  fireEvent.click(button('Confirm observation'));
  await screen.findByText('Decision · Pass');
  await waitFor(()=>expect(button('Create report')).toHaveProperty('disabled',false));
  fireEvent.click(button('Create report'));
  await waitFor(()=>expect(liveReportAction).toHaveBeenCalledExactlyOnceWith('P','create',7,undefined,undefined,undefined,'checked'));
  expect(worksheet.applyWorksheetResults).not.toHaveBeenCalled();
});
