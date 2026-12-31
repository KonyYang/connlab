import {StrictMode} from 'react';
import {saveReport} from '../../api/reportSave';
import {savedReport} from './reportSave.testHelpers';
vi.mock('../../api/reportSave',()=>({saveReport:vi.fn()}));
import * as deliveryApi from '../../api/reportAuthoringDelivery';
import * as purpose from '../../api/reportPurpose';
vi.mock('../../api/reportPurpose', async () => ({
  ...await vi.importActual<typeof import('../../api/reportPurpose')>('../../api/reportPurpose'),
  getPurposeDraft:vi.fn(),savePurposeDraft:vi.fn(),
}));
import { act,cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach,beforeEach, expect, it, vi } from 'vitest';
import {previewReport,validateReportPreview} from '../../api/reportPreview';
vi.mock('../../api/reportPreview',async actual=>({
  ...await actual<typeof import('../../api/reportPreview')>(),previewReport:vi.fn(),validateReportPreview:vi.fn(),
}));
import {inspectProjectCustomerSource} from '../../api/customerContent';
vi.mock('../../api/customerContent', () => ({inspectProjectCustomerSource:vi.fn()}));
import { getReportChapters, saveWordChapter, saveReportTables, type ReportChapter } from '../../api/reportChapters';
vi.mock('../../api/reportChapters', async () => ({
  ...await vi.importActual<typeof import('../../api/reportChapters')>('../../api/reportChapters'),
  getReportChapters:vi.fn(), saveWordChapter:vi.fn(), saveReportTables:vi.fn()
}));
import * as api from '../../api/client';
import * as batch from '../../api/reportAuthoringBatch';
import * as authoring from '../../api/reportAuthoring';
import { ReportWorkspace } from './ReportWorkspace';
import { officialCustomerForHeaderReview } from './reportWorkspaceModel';
import { readEquipmentDraftForTemplate } from './ReportEquipmentEditor';
import { runtimeLocalStorage } from '../../runtimeEnvironment';
import '../../api/runtime.testHelpers';

vi.mock('../../api/client', async () => ({
  ...await vi.importActual<typeof import('../../api/client')>('../../api/client'),
  fetchReportWorkspace: vi.fn(), fetchCurrentReport: vi.fn(), fetchCurrentCustomerReport: vi.fn(),
  fetchLatestProjectCustomerReportJob: vi.fn(), fetchReportUpdateSource: vi.fn(),
  updateCurrentReportLlcr: vi.fn(), updateEquipmentListOneClick: vi.fn(),
  previewInternalReportGeneration: vi.fn(), generateInternalReport: vi.fn(), startProjectCustomerReportJob: vi.fn(),
}));
vi.mock('../../api/reportAuthoring', async () => ({
  ...await vi.importActual<typeof import('../../api/reportAuthoring')>('../../api/reportAuthoring'),
  pickReportSource:vi.fn(),previewTableFormat:vi.fn(),applyTableFormat:vi.fn(),
  reviewHistoricalReport:vi.fn(),cancelHistoricalReportReview:vi.fn(),
  syncLiveReport:vi.fn(),getLiveStatus:vi.fn(),liveReportAction:vi.fn(),findReportCandidates:vi.fn(),retainReportCandidate:vi.fn(),openReportTemplate:vi.fn(), downloadReportArtifact: vi.fn(), getReportAuthoring: vi.fn(), updateWorkingCopyLlcr: vi.fn(), updateWorkingCopyEquipment: vi.fn(),
  adoptCurrentReportWorkingCopy: vi.fn(), generateCustomerReviewCopy: vi.fn(), selectReportBase: vi.fn(), uploadReportSource: vi.fn(),
  openReportOutput: vi.fn(), checkCustomerReviewCopy: vi.fn(), getReportProjectInformation: vi.fn(), previewReportPreparation: vi.fn(), applyReportPreparation: vi.fn(),
  getReportEquipmentSeed: vi.fn(), inspectReportEquipmentIds: vi.fn(),
  previewReportRevision: vi.fn(), createReportRevision: vi.fn(), saveInitialReportRevision: vi.fn(), downloadReportDraft: vi.fn(),
  previewReportRevisionArchive: vi.fn(), archiveReportRevision: vi.fn(),
}));

const live:authoring.LiveReport = {status:'current',message:'',file_name:'Reviewed Working.docx',protected:false,versions:[],legacy_purpose:''};
const retained: authoring.ReportAuthoringState = {
  live, project_id: 'P1', revision: 4, sources: [], mappings: [], base_source_id: 'base',
  context: { dl_number: 'DL-001', matrix_id: 'M1', steps: [] },
  outputs: [{ output_id: 'W1', file_name: 'Reviewed Working.docx', operation: 'select_base', status: 'needs_review',
    issues: [], base_source_id: 'base', download_url: '/working', artifact: { sha256: 'w'.repeat(64) } }],
};

beforeEach(() => {
  localStorage.clear();
  vi.mocked(saveReport).mockReset().mockImplementation(savedReport({...retained,revision:5}));
  vi.mocked(getReportChapters).mockRejectedValue(new Error("No readable outline in test working copy."));
  vi.clearAllMocks();
  vi.mocked(authoring.liveReportAction).mockReset();
  vi.mocked(authoring.pickReportSource).mockReset();
  vi.mocked(authoring.syncLiveReport).mockImplementation(async id => {
    const state=await authoring.getReportAuthoring(id);
    return state.outputs.length ? state : {...state,live:{...live,status:'new',file_name:''}};
  });
  vi.mocked(authoring.getLiveStatus).mockResolvedValue({revision:4,status:'current',message:''});
  vi.mocked(authoring.findReportCandidates).mockResolvedValue({items:[],warnings:[],total:0,next_offset:null});
  vi.mocked(purpose.getPurposeDraft).mockResolvedValue({revision:0,text:'',template_id:null});
  vi.mocked(authoring.getReportProjectInformation).mockResolvedValue({
    startup_signature:'startup',purpose_revision:0,template_url:'/approved',
    suggested_purpose:'Test {{product}}.',resolved_purpose:'Test prototype.',
    template_name: 'E-3707_H.docx', template_error: null, basic_confirmed: false, matrix_ready: false,
    update_available: false, fields: [{label: 'Product', value: 'Prototype connector'}], warnings: [],
  });
  vi.mocked(authoring.previewReportPreparation).mockResolvedValue({
    source_name: 'E-3707_H.docx', preview_sha256: 'reviewed', warnings: ['Check the sample description.'],
    changes: [
      {id: 'dl', label: 'Report number', current: '', proposed: 'DL-001', default: true},
      {id: 'prepared', label: 'Prepared by', current: 'Manual name', proposed: 'Project name', default: false},
    ],
  });
  vi.mocked(authoring.applyReportPreparation).mockResolvedValue({...retained, revision: 6});
  vi.mocked(api.fetchLatestProjectCustomerReportJob).mockResolvedValue(null);
  vi.mocked(api.fetchReportWorkspace).mockResolvedValue({ project_id: 'P1', basic_information_status: 'confirmed',
    confirmed_basic_information_version: 1, active_confirmed_matrix_id: 'M1', active_confirmed_matrix_revision: 1,
    latest_report_revision: null, report_revisions: [], datasets: [{ dataset_id: 'D1', dataset_type: 'llcr', revision: 1,
      project_id: 'P1', confirmed_matrix_id: 'M1', confirmed_matrix_revision: 1, source_file_name: 'LLCR.xlsx',
      source_sha256: 's', parser_profile_version: '1', validation_status: 'confirmed', confirmed_at: '', confirmed_by: '', entries: [] }] });
  vi.mocked(api.fetchCurrentReport).mockResolvedValue({ status: 'ready', mode: 'official', file_name: 'Official.docx',
    file_path: 'isolated/Official.docx', file_sha256: 'o'.repeat(64), report_revision_id: null,
    folder_path: 'isolated', official_folder_path: 'isolated', can_publish_to_official: false, download_url: '/official' });
  vi.mocked(api.fetchReportUpdateSource).mockImplementation(() => api.fetchCurrentReport('P1'));
  vi.mocked(api.fetchCurrentCustomerReport).mockResolvedValue({ project_id: 'P1', status: 'missing', mode: 'official',
    file_name: null, file_sha256: null, internal_report_sha256: 'o'.repeat(64), generated_from_internal_sha256: null,
    can_generate: true, blockers: [], warnings: [], download_url: null });
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue(retained);
  vi.mocked(authoring.updateWorkingCopyLlcr).mockResolvedValue({ ...retained, revision: 5,
    outputs: [...retained.outputs, { ...retained.outputs[0], output_id: 'W2', file_name: 'Working LLCR.docx', artifact: { sha256: 'l'.repeat(64) } }] });
  vi.mocked(authoring.updateWorkingCopyEquipment).mockResolvedValue({ ...retained, revision: 6,
    outputs: [...retained.outputs, { ...retained.outputs[0], output_id: 'W3', file_name: 'Working Equipment.docx', artifact: { sha256: 'e'.repeat(64) } }] });
  vi.mocked(authoring.generateCustomerReviewCopy).mockResolvedValue({ ...retained, revision: 5 });
});

async function startWithoutReport() {
  const state={...preparingReport(),context:{...retained.context,matrix_id:''}};
  vi.mocked(authoring.syncLiveReport).mockResolvedValueOnce({...state,outputs:[],live:{...live,status:'new'}}).mockResolvedValue(state);
  vi.mocked(authoring.liveReportAction).mockReset().mockResolvedValueOnce(state);
  purposeChapter('Original');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  await screen.findByDisplayValue('Original');
  return state;
}

async function openReportTool(name:string) {
  const tools=await screen.findByLabelText('More tools');
  fireEvent.click(tools);
  fireEvent.click(within(tools.closest('details')!).getByRole('button',{name}));
}

afterEach(()=>{cleanup();vi.unstubAllGlobals();});
function previewResponse() {
  vi.stubGlobal('URL',class extends URL {
    static createObjectURL=vi.fn(()=>'blob:report');
    static revokeObjectURL=vi.fn();
  });
  vi.mocked(previewReport).mockImplementation(async (_,request)=>({
    input_id:'1'.repeat(64),plan_id:'previewed',save_guard:'prior-scope',mode:request.mode,action:'update',status:'partial',
    word_changed:true,retained:[],applied:[],content_base64:btoa('%PDF-1.4'),page_count:2,
    targets:[],excluded:[],warnings:[],
  }));
}

async function openReadOnly() {
  previewResponse();
  fireEvent.click(screen.getByRole('button',{name:'Preview report'}));
  await screen.findByTitle('Report preview PDF');
  return vi.mocked(previewReport).mock.lastCall![1];
}


function closePreview() {
  fireEvent.click(screen.getByRole('button',{name:'Back to editor'}));
}

it('keeps Escape available in the single save preview',async()=>{
  purposeChapter('Earlier wording');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Earlier wording');
  await openReadOnly();
  expect(screen.queryByRole('button',{name:'Write preview'})).toBeNull();
  screen.getByRole('button',{name:'Back to editor'}).focus();
  expect(document.activeElement).toBe(screen.getByRole('button',{name:'Back to editor'}));
  fireEvent.keyDown(document.activeElement!,{key:'Escape'});
  expect(screen.queryByTitle('Report preview PDF')).toBeNull();
  await waitFor(()=>expect(document.activeElement).toBe(screen.getByRole('button',{name:'Preview report'})));
});

it('keeps typed edits in a read-only preview and expires it on input and an external Word change',async()=>{
  purposeChapter('Earlier wording');
  render(<StrictMode><ReportWorkspace projectId="P1" onBack={vi.fn()}/></StrictMode>);
  const field=await screen.findByDisplayValue('Earlier wording');
  fireEvent.change(field,{target:{value:'Pending observation'}});
  expect(previewReport).not.toHaveBeenCalled();
  const draft=await openReadOnly();
  expect(draft).toMatchObject({mode:'save',action:'none',expected_revision:4,output_id:'W1',
    chapters:[{kind:'chapter',request:{chapter_id:'purpose',edits:[{id:'p',text:'Pending observation'}]}}]});
  expect(previewReport).toHaveBeenCalledTimes(1);
  fireEvent.change(field,{target:{value:'Changed during preview'}});
  expect(screen.queryByTitle('Report preview PDF')).toBeNull();
  expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:report');
  closePreview();
  const second=await openReadOnly();
  expect(second.chapters[0].request.edits).toEqual([{id:'p',text:'Changed during preview'}]);
  vi.mocked(validateReportPreview).mockResolvedValueOnce({valid:false});
  fireEvent.focus(window);
  await screen.findByText(/Preview expired/);
  expect(validateReportPreview).toHaveBeenCalledWith('P1',second,'1'.repeat(64),expect.anything());
  expect(screen.queryByTitle('Report preview PDF')).toBeNull();
  expect(authoring.syncLiveReport).toHaveBeenCalledTimes(1);
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(authoring.liveReportAction).not.toHaveBeenCalled();
  closePreview();
  expect(field).toHaveProperty('value','Changed during preview');
});

it('saves local wording after preview with a new checked plan and no second render',async()=>{
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(preparingReport());
  purposeChapter('Original text');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  const field=await screen.findByDisplayValue('Original text');
  await openReadOnly();
  closePreview();
  fireEvent.change(field,{target:{value:'New value'}});
  vi.mocked(saveReport).mockImplementationOnce(savedReport({...retained,revision:5},{replaces_plan_id:'previewed'}));
  fireEvent.click(screen.getByRole('button',{name:'Create report'}));
  await waitFor(()=>expect(vi.mocked(saveReport).mock.calls[0]?.[1]).toMatchObject({
    plan_id:'',replan:{plan_id:'previewed',guard:'prior-scope',edits:[]},
    chapters:[{request:{edits:[{text:'New value'}]}}],
  }));
  expect(saveReport).toHaveBeenCalledOnce();
  expect(previewReport).toHaveBeenCalledOnce();
  expect(authoring.liveReportAction).not.toHaveBeenCalled();
});

it('does not retry an external conflict after editing a preview',async()=>{
  purposeChapter('Original text');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  const field=await screen.findByDisplayValue('Original text');
  await openReadOnly();closePreview();
  fireEvent.change(field,{target:{value:'Keep my input'}});
  vi.mocked(saveReport).mockRejectedValueOnce(new api.ApiRequestError('The source Word file changed.',409,null));
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  await screen.findByText(/Save failed/);
  expect(field).toHaveProperty('value','Keep my input');
  expect(saveReport).toHaveBeenCalledOnce();
  expect(previewReport).toHaveBeenCalledOnce();
  expect(screen.queryByText('Report saved.')).toBeNull();
});

it('discards a late render after an edit and never turns a preview into a save',async()=>{
  purposeChapter('Original text');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  const field=await screen.findByDisplayValue('Original text');
  previewResponse();
  let resolve!:(result:Awaited<ReturnType<typeof previewReport>>)=>void;
  vi.mocked(previewReport).mockImplementationOnce(()=>new Promise(done=>{resolve=done;}));
  fireEvent.keyDown(document,{code:'KeyP',altKey:true});
  await waitFor(()=>expect(previewReport).toHaveBeenCalledTimes(1));
  fireEvent.change(field,{target:{value:'Updated text'}});
  await act(async()=>resolve({input_id:'a'.repeat(64),content_base64:btoa('%PDF-1.4'),page_count:1,
    mode:'save',action:'none',warnings:[],excluded:[],targets:[]}));
  expect(URL.createObjectURL).not.toHaveBeenCalled();
  expect(screen.queryByTitle('Report preview PDF')).toBeNull();
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it.each([{protected:true},{issued:true},{busy:true}])('shows only the isolated Word original when protected or busy %o',async flags=>{
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...retained,live:{...live,...flags}});
  purposeChapter('Original text');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Original text');
  previewResponse();
  const original=vi.mocked(previewReport).getMockImplementation()!;
  vi.mocked(previewReport).mockImplementationOnce(async(...args)=>({...await original(...args),action:'none'}));
  fireEvent.click(screen.getByRole('button',{name:'Preview report'}));
  await screen.findByTitle('Report preview PDF');
  expect(screen.getByText(/Read-only Word original/)).toBeTruthy();
  expect(vi.mocked(previewReport).mock.calls[0][1]).toMatchObject({mode:'write',action:'none',chapters:[],worksheet:[]});
  closePreview();
  expect(screen.getByRole('button',{name:'Save report'})).toHaveProperty('disabled',true);
  expect(saveReport).not.toHaveBeenCalled();
});

it('holds all chapter input if the returned Word fingerprint differs from the committed plan',async()=>{
  purposeChapter('Original');
  vi.mocked(saveReport).mockImplementationOnce(savedReport({...retained,revision:5},{
    project_id:'P1',revision:4,output_id:'W1',matrix_id:'M1',document_sha256:'a'.repeat(64),
  }));
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.change(await screen.findByDisplayValue('Original'),{target:{value:'Keep this edit'}});
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  await screen.findByText(/Could not verify the save receipt/);
  expect(screen.queryByText('Report saved.')).toBeNull();
  expect(screen.getByDisplayValue('Keep this edit')).toBeTruthy();
  expect(runtimeLocalStorage.getItem('report-drafts:P1')).toContain('Keep this edit');
});

it('allows an empty stage report without a Matrix, a header, or a test chapter',async()=>{
  const state={...preparingReport(),context:{...retained.context,matrix_id:''}};
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(state);
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,chapters:[]});
  vi.mocked(saveReport).mockImplementationOnce(savedReport({...retained,revision:5,context:state.context},{action:'create'}));
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByLabelText('Report section');
  fireEvent.click(screen.getByRole('button',{name:'Create report'}));
  await screen.findByText('Report created.');
  expect(saveReport).toHaveBeenCalledExactlyOnceWith('P1',expect.objectContaining({
    matrix_id:null,output_id:'W1',expected_revision:4,chapters:[],worksheet:[],plan_id:'',
  }));
  expect(previewReport).not.toHaveBeenCalled();
});

it('starts without Basic Information or Matrix confirmation and previews the retained output without creating', async () => {
  const state=await startWithoutReport();
  vi.mocked(authoring.liveReportAction).mockResolvedValue(state);
  expect(screen.queryByLabelText('Project Purpose')).toBeNull();
  expect(screen.queryByText('Create internal report')).toBeNull();
  expect(screen.queryByLabelText('Project information and template')).toBeNull();
  await openReportTool('Template information');
  fireEvent.click(await screen.findByRole('button',{name:'View template'}));
  await waitFor(()=>expect(authoring.openReportTemplate).toHaveBeenCalledWith('/approved'));
  expect(await openReadOnly()).toMatchObject({mode:'save',expected_revision:4,output_id:'W1'});
  expect(authoring.liveReportAction).toHaveBeenCalledTimes(1); // initial template preparation only
  expect(authoring.applyReportPreparation).not.toHaveBeenCalled();
});

it('previews a local historical report without retaining it or advancing the report revision', async () => {
  await startWithoutReport();
  const file = new File(['history'], 'Previous.docx');
  const sourceId = 'reference-review-local';
  vi.mocked(authoring.reviewHistoricalReport).mockResolvedValue({source_id:sourceId,revision:4});
  vi.mocked(authoring.cancelHistoricalReportReview).mockResolvedValue({cancelled:true});
  fireEvent.click(await screen.findByLabelText('More tools'));
  fireEvent.click(screen.getByRole('button',{name:'Advanced import…'}));
  fireEvent.change(screen.getByLabelText('Report source'),{target:{value:'local'}});
  fireEvent.change(screen.getByLabelText('Choose a local Word file'),{target:{files:[file]}});
  fireEvent.click(screen.getByRole('button',{name:'Compare content'}));
  const review = within(await screen.findByRole('dialog',{name:'Import report content'}));
  expect(authoring.uploadReportSource).not.toHaveBeenCalled();
  expect(authoring.reviewHistoricalReport).toHaveBeenCalledWith('P1',file,4);
  expect(authoring.previewReportPreparation).toHaveBeenCalledWith('P1',{
    mode:'import',output_id:'W1',expected_revision:4,source_id:sourceId,
  });
  fireEvent.click(review.getByRole('button',{name:'Cancel'}));
  expect(authoring.applyReportPreparation).not.toHaveBeenCalled();
  await waitFor(()=>expect(authoring.cancelHistoricalReportReview).toHaveBeenCalledWith('P1',sourceId));
});

it('only repairs missing table formatting after reviewing the current project Word',async()=>{
  const request = {expected_revision:4, output_id:'W1', output_sha256:'w'.repeat(64)};
  vi.mocked(authoring.previewTableFormat).mockResolvedValueOnce({cells:37,preview_sha256:'reviewed'})
    .mockResolvedValueOnce({cells:0,preview_sha256:'none'});
  vi.mocked(authoring.applyTableFormat).mockResolvedValueOnce({...retained,revision:5});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  await screen.findByLabelText('More tools');
  expect(authoring.previewTableFormat).not.toHaveBeenCalled();
  await act(async () => {await openReportTool('Repair table formatting…');});
  const review=within(await screen.findByRole('dialog',{name:'Repair table formatting'}));
  const apply=await review.findByRole('button',{name:'Repair 37 cells'});
  expect(authoring.previewTableFormat).toHaveBeenCalledWith('P1',request);
  expect(authoring.applyTableFormat).not.toHaveBeenCalled();
  await act(async () => {fireEvent.click(apply);});
  await waitFor(()=>expect(screen.queryByRole('dialog')).toBeNull());
  expect(authoring.applyTableFormat).toHaveBeenCalledExactlyOnceWith('P1',{...request,preview_sha256:'reviewed'});
  expect(authoring.applyReportPreparation).not.toHaveBeenCalled();
  await act(async () => {await openReportTool('Repair table formatting…');});
  await screen.findByText(/No eligible cells/);
  expect(screen.queryByRole('button',{name:/Repair 0 cells/})).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Close'}));
  await waitFor(()=>expect(document.activeElement).toBe(screen.getByLabelText('More tools')));
  expect(authoring.applyTableFormat).toHaveBeenCalledTimes(1);
});

it('reviews project changes against the selected output and retains the working copy on a stale preview', async () => {
  vi.mocked(authoring.applyReportPreparation).mockRejectedValueOnce(new Error('The Matrix changed. Preview again.'));
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  await openReportTool('Template information');
  fireEvent.click(screen.getByRole('button', {name:'Update project information…'}));
  const review = within(await screen.findByRole('dialog'));
  expect(review.getByText('Manual name')).toBeTruthy();
  fireEvent.click(review.getByRole('checkbox', {name:'Report number'}));
  const apply = review.getByRole('button', {name:'Apply selected changes'});
  expect(apply).toHaveProperty('disabled', true);
  fireEvent.click(review.getByRole('checkbox', {name:'Prepared by'}));
  fireEvent.click(apply);
  await screen.findByText('The Matrix changed. Preview again.');
  fireEvent.click(review.getByRole('button', {name:'Reload report'}));
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1', {
    mode:'update', expected_revision:4, output_id:'W1', preview_sha256:'reviewed', selected:['prepared'],
  });
  expect(screen.getByText('Reviewed Working.docx')).toBeTruthy();
});

it('confirms review when the project changed but Word values still match, then refreshes the notice', async () => {
  const info = await authoring.getReportProjectInformation('P1');
  vi.mocked(authoring.getReportProjectInformation).mockResolvedValue({...info, update_available:true});
  vi.mocked(authoring.previewReportPreparation).mockResolvedValueOnce({
    source_name:'Working.docx', preview_sha256:'unchanged', changes:[], warnings:[],
  });
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,
    chapters:[{id:'header',number:0,title:'0. Header',blocks:[]}]});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  await screen.findByRole('region',{name:'0. Header'});
  await openReportTool('Template information');
  await screen.findByText(/Project information may have changed/);
  fireEvent.click(screen.getByRole('button', {name:'Update project information…'}));
  const confirm = await screen.findByRole('button', {name:'Confirm review and keep Word values'});
  vi.mocked(authoring.getReportProjectInformation).mockResolvedValue(info);
  fireEvent.click(confirm);
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1', {
    mode:'update', expected_revision:4, output_id:'W1', preview_sha256:'unchanged', selected:[],
  });
  await waitFor(() => expect(screen.queryByText(/Project information may have changed/)).toBeNull());
});

it('allows existing files and retries when template preparation fails',async()=>{
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({...retained,outputs:[],base_source_id:null});
  vi.mocked(authoring.liveReportAction).mockRejectedValueOnce(new Error('Missing template')).mockResolvedValueOnce(preparingReport());
  purposeChapter('Original');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  expect(await screen.findByRole('button',{name:'Choose a local Word report…'})).toHaveProperty('disabled',false);
  fireEvent.click(screen.getByRole('button',{name:'Retry standard template'}));
  expect(await screen.findByDisplayValue('Original')).toBeTruthy();
});

it('opens the displayed Word working copy by its output ID', async () => {
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({ ...retained, outputs: [
    ...retained.outputs, { ...retained.outputs[0], output_id: 'W2', file_name: 'Latest Working.docx' },
  ] });
  vi.mocked(authoring.openReportOutput).mockResolvedValue({ status: 'opened' });
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);

  const open = await screen.findByRole('button', { name: 'Open report in Word' });
  fireEvent.click(open);

  await waitFor(() => expect(open.matches(':disabled')).toBe(false));
  expect(authoring.openReportOutput).toHaveBeenCalledExactlyOnceWith('P1', 'W2');
  expect(authoring.downloadReportArtifact).not.toHaveBeenCalled();
});

it.each([
  ['DL-2026-11-003', 'Expected project LTR: DL-2026-11-003', false],
  ['', 'Register this project’s LTR number before selecting a report.', true],
] as const)('shows the expected LTR before choosing a Word file (%s)', async (dl, description, disabled) => {
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({
    ...retained, outputs: [], base_source_id: null, context: { ...retained.context, dl_number: dl },
  });
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  await screen.findByRole('heading',{name:'Existing project report'});
  const button = await screen.findByRole('button', { name: 'Choose a local Word report…', description });
  expect(screen.getByText(description)).toBeTruthy();
  expect(button.matches(':disabled')).toBe(disabled);
  expect(authoring.uploadReportSource).not.toHaveBeenCalled();
});

it('navigates by the actual Word outline and remembers a custom appendix', async () => {
  vi.mocked(getReportChapters).mockResolvedValue({
    output_id:'W1',revision:4,chapters:[
      {id:'header',number:0,title:'0. Header',blocks:[]},
      {id:'goal',number:1,title:'1. OBJECTIVE',blocks:[{id:'p1',kind:'paragraph',editable:true,text:'Assess the selected samples.'}]},
      {id:'extra',number:null,title:'Appendix E · External lab findings',blocks:[{id:'p2',kind:'paragraph',editable:false,text:'External observations.'}]}
    ]
  });
  const view = render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  const nav = await screen.findByRole('navigation',{name:'Report sections'});
  await within(nav).findByRole('button',{name:'0. Header'});
  expect((screen.getByLabelText('Report section') as HTMLSelectElement).value).toBe('header');
  fireEvent.change(screen.getByLabelText('Report section'), {target:{value:'header'}});
  expect(await screen.findByText('This Word copy has no header text to display.')).toBeTruthy();
  fireEvent.click(within(nav).getByRole('button',{name:'1. OBJECTIVE'}));
  const appendix = await within(nav).findByRole('button',{name:'Appendix E · External lab findings'});
  expect(within(nav).queryByRole('button',{name:'Equipment list'})).toBeNull();
  expect(screen.queryByLabelText('Word paragraph or table')).toBeNull();
  fireEvent.change(screen.getByRole('textbox',{name:'Purpose'}),{target:{value:'Retain this draft.'}});
  expect(appendix.matches(':disabled')).toBe(false);
  fireEvent.change(screen.getByRole('textbox',{name:'Purpose'}),{target:{value:'Assess the selected samples.'}});
  fireEvent.click(appendix);
  expect(await screen.findByRole('region',{name:'Appendix E · External lab findings content'})).toBeTruthy();
  expect((screen.getByLabelText('Report section') as HTMLSelectElement).value).toBe('extra');
  view.unmount();
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  expect(await screen.findByRole('region',{name:'Appendix E · External lab findings content'})).toBeTruthy();
});

it('reopens the last content section of this project and working base', async () => {
  const view = render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button', {name:'Equipment list'}));
  expect(screen.getByRole('button', {name:'Update Equipment List'})).toBeTruthy();
  view.unmount();
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  expect(await screen.findByRole('button', {name:'Update Equipment List'})).toBeTruthy();
  expect(screen.queryByLabelText('LLCR result workbook')).toBeNull();
});

it('retains header save feedback across output reload and the official-file reminder across reopening', async () => {
  const next = {...retained, live:{...live,customer_target:{file_name:'Previously issued.docx',sha256:'c'.repeat(64)}}, revision:5, outputs:[...retained.outputs, {
    ...retained.outputs[0], output_id:'W2', parent_output_id:'W1', operation:'chapter_update',
    artifact:{sha256:'b'.repeat(64)}, evidence:{chapter:0},
  }]};
  const official = {...await api.fetchCurrentCustomerReport('P1'), status:'untracked' as const,
    file_name:'Previously issued.docx', file_sha256:'c'.repeat(64)};
  vi.mocked(api.fetchCurrentCustomerReport).mockResolvedValue(official);
  vi.mocked(saveReport).mockImplementationOnce(savedReport(next));
  vi.mocked(getReportChapters).mockImplementation(async (_project, id, revision) => ({
    output_id:id,revision,chapters:[
      {id:'header',number:0,title:'0. Header',blocks:[{
        id:'title',kind:'paragraph',editable:true,text:id === 'W1' ? 'First title' : 'Edited title',
        field_key:'title',label:'Report title',header_area:'first',header_variant:'Section 1',
      }]},
      {id:'purpose',number:1,title:'1. Purpose',blocks:[]},
    ],
  }));
  const reopen = () => render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  const view = reopen();
  fireEvent.click(await screen.findByRole('button',{name:'0. Header'}));
  expect(screen.queryByText(/check the header in Previously issued.docx/i)).toBeNull();
  fireEvent.change(screen.getByLabelText('Report title'), {target:{value:'Edited title'}});
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  await waitFor(() => expect(getReportChapters).toHaveBeenCalledWith('P1','W2',5));
  expect(await screen.findByText('Header saved.')).toBeTruthy();
  expect(screen.getByLabelText('Report title')).toHaveProperty('value','Edited title');
  expect(screen.getByText(/check the header in Previously issued.docx/i)).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Report title'), {target:{value:'Another draft'}});
  expect(screen.queryByText('Header saved.')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Discard edits'}));
  view.unmount();
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue(next);
  reopen();
  expect(await screen.findByText(/check the header in Previously issued.docx/i)).toBeTruthy();
  expect(screen.queryByText('Header saved.')).toBeNull();
});

it('checks only a verified project customer file and header edits newer than its source on this branch', async () => {
  const official = {...await api.fetchCurrentCustomerReport('P1'), status:'ready' as const,
    file_name:'Issued.docx', file_sha256:'f'.repeat(64), generated_from_internal_sha256:retained.outputs[0].artifact!.sha256};
  const header = {...retained.outputs[0], output_id:'header', parent_output_id:'W1', operation:'chapter_update',
    artifact:{sha256:'1'.repeat(64)}, evidence:{chapter:0}};
  const child = {...header, output_id:'body', parent_output_id:header.output_id, artifact:{sha256:'2'.repeat(64)}, evidence:{chapter:1}};
  const afterHeader = {...retained, outputs:[...retained.outputs, header, child]};
  expect(officialCustomerForHeaderReview(official, afterHeader)).toBe('Issued.docx');
  const combined = {...header, operation:'incremental_save', evidence:{affected_chapters:[0, 1, 7]}};
  expect(officialCustomerForHeaderReview(official, {...retained, outputs:[...retained.outputs, combined]})).toBe('Issued.docx');
  expect(officialCustomerForHeaderReview(official, {...retained, outputs:[...retained.outputs,
    {...combined, evidence:{affected_chapters:[1, 7]}}]})).toBeNull();
  expect(officialCustomerForHeaderReview({...official, file_sha256:null}, afterHeader)).toBeNull();
  expect(officialCustomerForHeaderReview({...official, generated_from_internal_sha256:header.artifact.sha256}, afterHeader)).toBeNull();
  expect(officialCustomerForHeaderReview(official, {...afterHeader, outputs:[...afterHeader.outputs, {
    ...child, output_id:'new', operation:'prepare_base', parent_output_id:undefined,
  }]})).toBeNull();
});

it('uses the same report identity across LLCR and equipment updates', async () => {
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  expect(await screen.findByText('Reviewed Working.docx')).toBeTruthy();
  expect(screen.queryByText('Official.docx')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Regenerate internal report…' })).toBeNull();
  fireEvent.click(await screen.findByRole('button', { name: 'Update LLCR in report' }));
  await waitFor(() => expect(authoring.updateWorkingCopyLlcr).toHaveBeenCalledWith('P1', {
    expected_revision: 4, expected_sha256: 'w'.repeat(64), dataset_revision_id: 'D1',
  }));
  expect(await screen.findByText('LLCR results updated.')).toBeTruthy();
  fireEvent.click(await screen.findByRole('button', { name: 'Equipment list' }));
  fireEvent.click(screen.getByRole('button', { name: 'Update Equipment List' }));
  await waitFor(() => expect(authoring.updateWorkingCopyEquipment).toHaveBeenCalledWith('P1', {
    expected_revision: 5, expected_sha256: 'l'.repeat(64),
  }));
  expect(await screen.findByText('Equipment List Updated.')).toBeTruthy();
  expect(api.updateCurrentReportLlcr).not.toHaveBeenCalled();
  expect(api.updateEquipmentListOneClick).not.toHaveBeenCalled();
  expect(api.startProjectCustomerReportJob).not.toHaveBeenCalled();
});

async function editEquipmentBeforeSaving() {
  const rows = [['Item','Manufacturer','ID Number','Last Cal.','Cal. Due'],
    ['Force gauge','Mark-10','DG-Q-0148','18/Sep/2026','18/Sep/2027']];
  vi.mocked(getReportChapters).mockResolvedValue({
    output_id:'W1',revision:4,chapters:[
      {id:'header',number:0,title:'0. Header',blocks:[]},
      {id:'equipment-chapter',number:7,title:'7. EQUIPMENTS',report_notes:[],blocks:[
        {id:'equipment-table',kind:'table',editable:true,rows,
          layout:rows.map(row=>row.map(()=>({span:1}))),editable_cells:rows.map(row=>row.map(()=>true))},
      ]},
    ],
  });
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button',{name:'7. Equipment'}));
  expect(screen.queryByRole('button',{name:'Update Equipment List'})).toBeNull();
  fireEvent.click(await screen.findByRole('button',{name:/Add equipment/i}));
  fireEvent.change(document.activeElement!,{target:{value:'DG-Q-0286'}});
}

it('treats a standalone equipment note as a report draft, not an unsaved tool',async()=>{
  await editEquipmentBeforeSaving();
  fireEvent.click(screen.getByRole('button',{name:'Add note'}));
  fireEvent.change(screen.getByRole('textbox',{name:'Note'}),{target:{value:'*LLCR'}});
  const save=screen.getByRole('button',{name:'Save report'});
  expect(save).toHaveProperty('disabled',false);
  fireEvent.click(save);
  await waitFor(()=>expect(vi.mocked(saveReport).mock.calls[0]?.[1]).toMatchObject({
    chapters:[{kind:'notes',request:{chapter_id:'equipment-chapter',notes:[{text:'*LLCR'}]}},
      {kind:'equipment',request:{report_ids:['DG-Q-0148','DG-Q-0286']}}],
  }));
});

it('does not discard a newer equipment draft when confirming an earlier save receipt',async()=>{
  await editEquipmentBeforeSaving();
  const respond=savedReport({...retained,revision:5});
  vi.mocked(saveReport).mockRejectedValueOnce(new TypeError('Connection lost.'))
    .mockImplementationOnce(async(...args)=>({...await respond(...args),replayed:true}));
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  const check=await screen.findByRole('button',{name:'Check receipt'});
  const draft=readEquipmentDraftForTemplate('P1',retained)!;
  const newer=draft.raw.replace('DG-Q-0286','DG-Q-0639');
  expect(newer).not.toBe(draft.raw);
  runtimeLocalStorage.setItem(draft.key,newer);
  fireEvent.click(check);
  await screen.findByText(/Earlier save verified/);
  expect(runtimeLocalStorage.getItem(draft.key)).toBe(newer);
});

it('uses the dedicated equipment editor in chapter 7 and saves its IDs only through its update action', async () => {
  await editEquipmentBeforeSaving();
  expect(screen.getByRole('button',{name:'Save report'})).toHaveProperty('disabled',false);
  expect(screen.getByRole('button',{name:'Convert to customer report'})).toHaveProperty('disabled',true);
  expect(authoring.updateWorkingCopyEquipment).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  await waitFor(()=>expect(vi.mocked(saveReport).mock.calls[0]?.[1]).toMatchObject({
    chapters:[{kind:'equipment',request:{expected_revision:4,expected_sha256:'w'.repeat(64),
      report_ids:['DG-Q-0148','DG-Q-0286']}}],
  }));
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it.each([
  { importedIds: ['DG-Q-0020'], anotherWindow: false },
  { importedIds: [], anotherWindow: false },
  { importedIds: ['DG-Q-0020'], anotherWindow: true },
])('keeps the equipment draft until a valid historical list is approved ($importedIds, another window: $anotherWindow)', async ({ importedIds, anotherWindow }) => {
  const picked = pickedReport(retained, false);
  picked.preview.equipment = { current_ids: ['DG-Q-0001'], imported_ids: importedIds };
  vi.mocked(authoring.pickReportSource).mockResolvedValue(picked);
  vi.mocked(authoring.applyReportPreparation).mockResolvedValue({
    ...picked.state, revision: 6, live: stagedReport().live,
    outputs: [...retained.outputs, { ...retained.outputs[0], output_id: 'W2', base_source_id: 'chosen', operation: 'prepare_base',
      evidence: { equipment_seed_ids: importedIds.length ? importedIds : ['DG-Q-0001'] } }],
  });
  vi.mocked(authoring.getReportEquipmentSeed).mockResolvedValue({ ids: importedIds.length ? importedIds : ['DG-Q-0001'] });
  vi.mocked(getReportChapters).mockImplementation(async (_, output_id, revision) => {
    const rows = [['Item', 'Manufacturer', 'ID Number', 'Last Cal.', 'Cal. Due']];
    if (output_id === 'W1') rows.push(['Original instrument', 'Vendor', 'DG-Q-0001', '', '']);
    return { output_id, revision, chapters: [{ id: 'header', number: 0, title: '0. Header', blocks: [] },
      { id: 'equipment-chapter', number: 7, title: '7. EQUIPMENTS', blocks: [
        { id: 'equipment-table', kind: 'table', editable: true, rows,
          layout: rows.map(row => row.map(() => ({ span: 1 }))), editable_cells: rows.map(row => row.map(() => true)) },
      ] }] };
  });
  vi.mocked(authoring.inspectReportEquipmentIds).mockResolvedValue({ ids: ['DG-L-0001'] });
  const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(true).mockReturnValueOnce(false).mockReturnValue(true);
  try {
    render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: '7. Equipment' }));
    fireEvent.change(await screen.findByLabelText('EquipmentID document'), { target: { files: [new File(['word'], 'EquipmentID.docx')] } });
    fireEvent.change(await screen.findByDisplayValue('DG-L-0001'), { target: { value: 'DG-L-0002' } });
    if (anotherWindow) {
      const draft = readEquipmentDraftForTemplate('P1', retained)!;
      runtimeLocalStorage.setItem(draft.key, JSON.stringify({
        target: draft.target, rows: [{ ...draft.rows[0], id: 'DG-Q-0020' }], edited: true,
      }));
      importTemplate();
      await screen.findByText(/draft changed in another window/i);
      expect(authoring.pickReportSource).not.toHaveBeenCalled();
      expect(screen.getByDisplayValue('DG-L-0002')).toBeTruthy();
      return;
    }
    if (importedIds.length) {
      importTemplate();
      await waitFor(() => expect(confirm).toHaveBeenCalledTimes(2));
      expect(screen.getByDisplayValue('DG-L-0002')).toBeTruthy();
      expect(authoring.applyReportPreparation).not.toHaveBeenCalled();
    }
    importTemplate();
    await waitFor(() => expect(authoring.applyReportPreparation).toHaveBeenCalledTimes(1));
    if (importedIds.length) {
      expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1', expect.objectContaining({ confirm_equipment_replace: true }));
      await screen.findByDisplayValue('DG-Q-0020');
      expect(screen.queryByDisplayValue('DG-L-0002')).toBeNull();
      expect(screen.getByText('Review the equipment IDs in Chapter 7.')).toBeTruthy();
      vi.mocked(authoring.inspectReportEquipmentIds).mockResolvedValue({ ids: ['DG-Q-0030'] });
      fireEvent.change(screen.getByLabelText('EquipmentID document'), { target: { files: [new File(['word'], 'EquipmentID.docx')] } });
      await screen.findByDisplayValue('DG-Q-0030');
      expect(screen.queryByDisplayValue('DG-Q-0020')).toBeNull();
    } else {
      await screen.findByText('Changes not saved to Word');
      expect(confirm).toHaveBeenCalledTimes(1);
      expect(await screen.findByDisplayValue('DG-L-0002')).toBeTruthy();
    }
    expect(authoring.updateWorkingCopyEquipment).not.toHaveBeenCalled();
  } finally { confirm.mockRestore(); }
});

it('resumes confirmed sample readings across groups, sheets and stages without inventing a baseline', async () => {
  const workspace = await api.fetchReportWorkspace('P1');
  const final = {
    group_label: 'A', step_token: '7', stage: 'initial' as const, stage_label: 'Final LLCR',
    sample_index: 1, position: '1', source_sheet: 'Power', raw_source_cell: 'D12', raw_value: '2.31',
    raw_status: 'present' as const, raw_unit: 'mΩ', source_cell: 'M12', value: '2.01', unit: 'mΩ',
  };
  vi.mocked(api.fetchReportWorkspace).mockResolvedValue({ ...workspace, datasets: [{
    ...workspace.datasets[0], readings: [
      final, { ...final, source_sheet: 'Sense', raw_value: '1.10', value: '0.80' },
      { ...final, sample_index: 2, raw_source_cell: '', raw_status: 'unavailable', raw_value: null, value: '0.95' },
      { ...final, group_label: 'B', stage_label: 'After aging', step_token: '14', stage: 'delta', raw_value: '2.32', value: '0.01' },
    ],
  }] });
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  const table = await screen.findByRole('table', {name:'Group A sample readings'});
  expect(within(table).queryByRole('columnheader', {name: /initial/i})).toBeNull();
  expect(within(table).getByRole('cell', {name:'2.31 mΩ'})).toBeTruthy();
  expect(within(table).getByRole('cell', {name:'1.10 mΩ'})).toBeTruthy();
  expect(within(table).getByRole('cell', {name:'Not recorded'})).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Group'), {target:{value:'B'}});
  fireEvent.change(screen.getByLabelText('Values'), {target:{value:'report'}});
  const groupB = screen.getByRole('table', {name:'Group B sample readings'});
  expect(within(groupB).getByRole('columnheader', {name:/After aging.*14.*ΔR/})).toBeTruthy();
  expect(within(groupB).getByRole('cell', {name:'0.01 mΩ'})).toBeTruthy();
});

it('keeps the current chapter after customer generation, then opens and checks the saved file directly', async () => {
  const token = 'd'.repeat(64);
  const customer = {...retained.outputs[0],output_id:'C1',parent_output_id:'W1',file_name:'Customer.docx',
    download_url:'/customer',artifact:{sha256:'c'.repeat(64)}};
  const generated = {...retained,revision:5,customer_outputs:[customer]};
  purposeChapter('Current wording');
  vi.mocked(inspectProjectCustomerSource).mockResolvedValue({
    source_sha256:'w'.repeat(64),decisions:{},fields:[],samples:[],temperatures:[],
    customer_destination:{file_name:'Customer.docx',existing_sha256:null,token},
  });
  vi.mocked(authoring.openReportOutput).mockResolvedValue({status:'opened'});
  vi.mocked(authoring.generateCustomerReviewCopy).mockResolvedValue(generated);
  vi.mocked(authoring.checkCustomerReviewCopy).mockResolvedValue({...generated,revision:6,customer_outputs:[{
    ...customer,audit:{passed:false,reviewed_parts:{},sensitive_terms:[],forbidden_project_ids:[],
      disclosure_scope_confirmed:false,issues:[{code:'old_project_identity',location:'word/document.xml',
        message:'A previous project identity remains.',sha256:null},
        ...['image1.png','image2.png'].map(location => ({code:'visual_review_required',location,
          message:'Review this image.',sha256:null}))]},
  }]});
  const delivery = vi.spyOn(deliveryApi,'getReportDelivery').mockResolvedValue({
    can_save:false,issues:[{code:'report_consistency',message:'Resolve report differences before delivery.'},
      ...['Group 1 / Step 1','Group 2 / Step 3'].map(message => ({code:'coverage_incomplete',message}))],
    preview_sha256:null,operation:null,output_id:'W1',customer_output_id:'C1',expected_revision:6,
  });
  try {
    render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
    await screen.findByDisplayValue('Current wording');
    fireEvent.click(await screen.findByRole('button', {name:'Convert to customer report'}));
    const review=within(await screen.findByRole('dialog'));
    expect(authoring.generateCustomerReviewCopy).not.toHaveBeenCalled();
    fireEvent.click(review.getByRole('button',{name:'Save'}));
    await waitFor(() => expect(authoring.generateCustomerReviewCopy).toHaveBeenCalledWith('P1', {
      expected_revision: 4, output_id: 'W1', output_sha256: 'w'.repeat(64), temperature_result_ids: [],
      customer_decisions:{},select_samples:true,customer_destination_token:token,
    }));
    const row=within(await screen.findByRole('region',{name:'Saved customer report'}));
    expect(screen.getByDisplayValue('Current wording')).toBeTruthy();
    expect(screen.queryByRole('region',{name:'Customer report review'})).toBeNull();
    expect(row.queryByRole('checkbox')).toBeNull();
    const check = screen.getByRole('button',{name:'Check customer report'});
    expect(check.textContent).toBe('Check customer report');
    expect(check.closest('footer')).toBe(screen.getByRole('button',{name:'Save report'}).closest('footer'));
    expect(row.queryByRole('button',{name:'Check customer report'})).toBeNull();
    const openCustomer = row.getByRole('button',{name:/Open customer report in Word.*Customer.docx/});
    expect(row.getByText('Customer.docx')).not.toBe(openCustomer);
    expect(openCustomer.textContent?.trim()).toBe('');
    expect(authoring.openReportOutput).not.toHaveBeenCalled();
    fireEvent.click(openCustomer);
    await waitFor(()=>expect(authoring.openReportOutput).toHaveBeenCalledWith('P1','C1'));
    await waitFor(()=>expect(check).toHaveProperty('disabled',false));
    expect(authoring.downloadReportArtifact).not.toHaveBeenCalled();
    fireEvent.click(check);
    const dialog = within(await screen.findByRole('dialog',{name:'Customer report check'}));
    await waitFor(()=>expect(authoring.checkCustomerReviewCopy).toHaveBeenCalledWith('P1',{
      expected_revision:5,output_id:'C1',output_sha256:'c'.repeat(64),sensitive_terms:[],
      forbidden_project_ids:[],reviewed_parts:{},disclosure_scope_confirmed:false,content_review_sha256:null,
    }));
    const findings = within(await dialog.findByRole('list',{name:'Items to review'}));
    expect(dialog.getByText('4 items to review')).toBeTruthy();
    expect(findings.getByText('A previous project identity remains.')).toBeTruthy();
    fireEvent.click(findings.getByText('Review this image. (2 locations)'));
    expect(findings.getByText('image1.png')).toBeTruthy();
    expect(findings.getByText('image2.png')).toBeTruthy();
    fireEvent.click(findings.getByText('Matrix steps and mappings needing review (2 findings)'));
    expect(findings.getByText('Group 2 / Step 3')).toBeTruthy();
    expect(findings.getByText('Resolve report differences before delivery.')).toBeTruthy();
    fireEvent.keyDown(dialog.getByRole('button',{name:'Close'}),{key:'Escape'});
    await waitFor(()=>expect(screen.queryByRole('dialog',{name:'Customer report check'})).toBeNull());
    await waitFor(()=>expect(document.activeElement).toBe(check));
    expect(row.queryByText('4 items to review')).toBeNull();
    expect(screen.getByDisplayValue('Current wording')).toBeTruthy();

    vi.mocked(authoring.checkCustomerReviewCopy).mockRejectedValueOnce(new Error('The saved customer report changed.'));
    fireEvent.click(check);
    const retry = within(await screen.findByRole('dialog',{name:'Customer report check'}));
    expect((await retry.findByRole('alert')).textContent).toBe('The saved customer report changed.');
    fireEvent.click(retry.getByRole('button',{name:'Close'}));
    expect(row.queryByRole('alert')).toBeNull();
  } finally { delivery.mockRestore(); }
});

it('keeps missing equipment-source selection on the working-copy path', async () => {
  vi.mocked(authoring.updateWorkingCopyEquipment).mockResolvedValueOnce({ status: 'source_required', project_id: 'P1' });
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  await screen.findByText('Reviewed Working.docx');
  fireEvent.click(await screen.findByRole('button', { name: 'Equipment list' }));
  fireEvent.click(screen.getByRole('button', { name: 'Update Equipment List' }));
  const input = await screen.findByLabelText('Equipment IDs');
  fireEvent.change(input, { target: { value: 'DG-Q-0033' } });
  fireEvent.click(screen.getByRole('button', { name: 'Update report' }));
  await waitFor(() => expect(authoring.updateWorkingCopyEquipment).toHaveBeenLastCalledWith('P1', {
    expected_revision: 4, expected_sha256: 'w'.repeat(64),
  }, { referencesText: 'DG-Q-0033' }));
  expect(api.updateEquipmentListOneClick).not.toHaveBeenCalled();
});

it('reopens the uploaded Word source even if its retained spelling differs and another folder has a matching file', async () => {
  const file = new File(["manual"], "MANUAL.docx");
  Object.defineProperty(file, "arrayBuffer", { value: async () => new ArrayBuffer(1) });
  vi.stubGlobal("crypto", { subtle: { digest: async () => new Uint8Array(32).buffer } });
  const original = { source_id: "chosen", file_name: "Manual.docx", role: "original" as const,
    sha256: "00".repeat(32), download_url: "/chosen", size_bytes: 1, report_dl: "DL-001", created_at: "" };
  const inventoried = { ...original, source_id: "inventory", source_locator: "Source Book/Manual.docx" };
  vi.mocked(authoring.uploadReportSource).mockResolvedValue({ ...retained, sources: [original, inventoried] });
  vi.mocked(authoring.selectReportBase).mockResolvedValue(retained);
  try {
    render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
    await screen.findByText("Reviewed Working.docx");
    vi.spyOn(window,"confirm").mockReturnValueOnce(true);
    fireEvent.change(screen.getByLabelText("Choose internal Word report"), { target: { files: [file] } });
    await waitFor(() => expect(authoring.selectReportBase).toHaveBeenCalledWith("P1", "chosen", 4, true));
    expect(api.generateInternalReport).not.toHaveBeenCalled();
  } finally { vi.unstubAllGlobals(); }
});

it('keeps the same report navigation and content viewport when switching chapters', async () => {
  const chapters:ReportChapter[] = [
    {id:'header',number:0,title:'0. Header',blocks:[]},
    {id:'purpose',number:1,title:'1. Purpose',blocks:[]},
    {id:'conclusions',number:2,title:'2. Conclusions',blocks:[]},
    {id:'samples',number:3,title:'3. Sample description',blocks:[]},
    {id:'description',number:4,title:'4. Test description',blocks:[]},
    {id:'methods',number:5,title:'5. Test methods',blocks:[]},
    {id:'results',number:6,title:'6. Test results',blocks:[]},
    {id:'equipment',number:7,title:'7. Equipment',blocks:[]},
    {id:'revisions',number:8,title:'8. Revision record',blocks:[]},
    {id:'appendix',number:null,title:'Appendix A: Instruments',blocks:[]},
  ];
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,chapters});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);

  const picker = await screen.findByLabelText('Report section');
  const navigation = screen.getByRole('navigation',{name:'Report sections'});
  fireEvent.change(picker,{target:{value:'samples'}});
  const samples = await screen.findByRole('region',{name:'3. Sample description'});
  expect(samples.getAttribute('tabindex')).toBe('0');
  const history = within(samples).getByText('Delivery history').closest('details')!;
  samples.scrollTop=180;
  fireEvent(history,new Event('toggle'));
  expect(samples.scrollTop).toBe(0);
  samples.scrollTop=180;

  fireEvent.change(picker,{target:{value:'equipment'}});
  const equipment = await screen.findByRole('region',{name:'7. Equipment'});
  expect(equipment.getAttribute('tabindex')).toBe('0');
  expect(within(equipment).getByText('Delivery history')).toBeTruthy();
  const menu = screen.getByText('More tools', { selector:'summary' });
  expect(within(menu.parentElement!).getByText('Appendix A: Instruments')).toBeTruthy();
  expect(within(picker).getByRole('option',{name:'Appendix A: Instruments'})).toBeTruthy();
  expect(equipment.scrollTop).toBe(0);
  expect(within(screen.getByRole('group',{name:'Report changes'})).getByRole('button',{name:'Save report'})).toBeTruthy();

  for (const chapter of chapters) {
    equipment.scrollTop=180;
    fireEvent.change(picker,{target:{value:chapter.id}});
    const current = await screen.findByRole('region',{name:chapter.title});
    expect(current).toBe(equipment);
    expect(current.scrollTop).toBe(0);
    expect(current.getAttribute('tabindex')).toBe('0');
    expect(within(current).getByText('Delivery history')).toBeTruthy();
    expect(screen.getByRole('navigation',{name:'Report sections'})).toBe(navigation);
    expect(within(navigation).queryByRole('button',{name:'Appendix A: Instruments'})).toBeNull();
    expect(!!within(current).queryByRole('button',{name:'Preview Word'})).toBe(chapter.number===3);
  }
});

it('compares Matrix from the active chapter and requires a deliberate review of affected results', async () => {
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,chapters:[
    {id:'description',number:4,title:'4. Test description',blocks:[]},
    {id:'methods',number:5,title:'5. Test methods',blocks:[]},
  ]});
  const value = {current:'Manual',proposed:'Matrix',default:true};
  vi.mocked(authoring.previewReportPreparation).mockResolvedValue({source_name:'Draft',preview_sha256:'matrix',warnings:[],changes:[
    {...value,id:'matrix:4',label:'4. Description'},
    {...value,id:'matrix:5',label:'5. Methods',fields:[
      {...value,id:'method',label:'Force method',requires:['matrix:force']},
      {...value,id:'condition',label:'Force condition',default:false},
    ]},
    {...value,id:'matrix:force',label:'6. Force result',current:'Same row',proposed:'Same row'},
  ]});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  await screen.findByRole('button',{name:'Compare with Matrix'});
  fireEvent.change(screen.getByLabelText('Report section'),{target:{value:'methods'}});
  fireEvent.click(screen.getByRole('button',{name:'Compare with Matrix'}));
  const review = within(await screen.findByRole('dialog'));
  expect(review.getByRole('checkbox',{name:'4. Description'})).toHaveProperty('checked',false);
  expect(review.getByRole('checkbox',{name:'Force method'})).toHaveProperty('checked',true);
  expect(review.getByRole('checkbox',{name:'Force condition'})).toHaveProperty('checked',false);
  expect(review.getAllByText('Same row')).toHaveLength(1);
  expect(review.getByText(/Chapter 5 method or condition/i)).toBeTruthy();
  const apply = review.getByRole('button',{name:'Apply selected changes'});
  expect(apply).toHaveProperty('disabled',true);
  fireEvent.click(review.getByRole('checkbox',{name:'6. Force result'}));
  expect(apply).toHaveProperty('disabled',true);
  fireEvent.click(review.getByRole('checkbox',{name:'I reviewed the selected Chapter 6 changes'}));
  fireEvent.click(apply);
  await waitFor(() => expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1',{
    mode:'update',output_id:'W1',expected_revision:4,preview_sha256:'matrix',selected:['method','matrix:force'],
  }));
});

it('confirms changed project information against its exact review token before creation', async () => {
  const state=preparingReport();
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...state,live:{...state.live!,creation_review:'changed'}});
  vi.mocked(authoring.liveReportAction).mockResolvedValue(retained);
  purposeChapter('Original');
  const confirm=vi.spyOn(window,'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
  try {
    render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
    await screen.findByDisplayValue('Original');
    fireEvent.click(screen.getByRole('button',{name:'Create report'}));
    await waitFor(()=>expect(confirm).toHaveBeenCalledTimes(1));
    expect(authoring.liveReportAction).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button',{name:'Create report'}));
    await waitFor(()=>expect(saveReport).toHaveBeenCalledWith('P1',expect.objectContaining({
      expected_revision:4,creation_review:'changed',
    })));
  } finally {confirm.mockRestore();}
});

it('keeps the current content if a reviewed import becomes stale',async()=>{
  await startWithoutReport();
  vi.mocked(authoring.applyReportPreparation).mockRejectedValueOnce(new Error('Refresh the source.'));
  await advancedStandard();
  fireEvent.click(screen.getByRole('button',{name:'Compare content'}));
  const review=within(await screen.findByRole('dialog',{name:'Import report content'}));
  fireEvent.click(review.getByRole('checkbox',{name:'Prepared by'}));
  fireEvent.click(review.getByRole('button',{name:'Apply selected content'}));
  expect(await review.findByText('Refresh the source.')).toBeTruthy();
  expect(review.getByRole('button',{name:'Reload report'})).toBeTruthy();
  expect(screen.getByDisplayValue('Original')).toBeTruthy();
});

const found = {candidate_id:'candidate',origin:'projects' as const,file_name:'Similar.docx',relative_path:'Family/Similar.docx',
  report_number:'DL-009',title:'Similar connector',modified_at:'2026-11-28'};
function retainedCandidate(state:authoring.ReportAuthoringState,role:'original'|'layout_reference') {
  vi.mocked(authoring.retainReportCandidate).mockResolvedValue({source_id:'chosen',revision:5});
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({...state,revision:5,sources:[{
    role,source_id:'chosen',file_name:found.file_name,sha256:'sha',size_bytes:1,created_at:'',report_dl:'DL-009',download_url:'/source',
  }]});
}

it('searches the report library on request, continues past empty pages and lets historical Purpose replace the project choice', async () => {
  const state = await startWithoutReport();
  retainedCandidate(state,'layout_reference');
  vi.mocked(authoring.findReportCandidates)
    .mockResolvedValueOnce({items:[],warnings:[],total:90,next_offset:20})
    .mockResolvedValueOnce({items:[found],warnings:[],total:90,next_offset:null});
  const field = {default:true,current:'Template',proposed:'Candidate'};
  vi.mocked(authoring.previewReportPreparation).mockResolvedValue({source_name:found.file_name,preview_sha256:'reviewed',
    startup_signature:'startup',purpose_revision:0,requires_review:true,warnings:[
      'Check historical wording.',
      'Historical report · 3. SAMPLE DESCRIPTION · Replace historical illustration at block 7.',
      'Historical report · Appendix A · Excluded historical section. Review the source for any needed layout.',
    ],changes:[
      {...field,id:'purpose',label:'Project Purpose'},
      {...field,id:'reuse.purpose',label:'Historical Purpose'},
      {...field,id:'reuse.method.1',label:'Earlier method',chapter:5},
    ]});
  fireEvent.click(await screen.findByLabelText('More tools'));
  fireEvent.click(screen.getByRole('button',{name:'Advanced import…'}));
  fireEvent.change(screen.getByLabelText('Product series'),{target:{value:'Connector'}});
  expect(authoring.findReportCandidates).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Search library'}));
  fireEvent.click(await screen.findByRole('button',{name:'Search more'}));
  expect(authoring.findReportCandidates).toHaveBeenLastCalledWith('P1','library',expect.objectContaining({product_series:'Connector'}),20);
  fireEvent.click(await screen.findByRole('button',{name:'Select Similar.docx'}));
  expect(authoring.retainReportCandidate).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Compare content'}));
  const review = within(await screen.findByRole('dialog',{name:'Import report content'}));
  expect(authoring.retainReportCandidate).toHaveBeenCalledWith('P1',{scope:'library',candidate_id:'candidate',expected_revision:4});
  expect(review.getByText('Check historical wording.').closest('details')).toBeNull();
  expect(review.getByText(/Replace historical illustration/).closest('details')?.open).toBe(false);
  expect(review.getByRole('checkbox',{name:'Earlier method'})).toHaveProperty('checked',false);
  expect(review.getByRole('checkbox',{name:'Historical Purpose'})).toHaveProperty('checked',false);
  fireEvent.click(review.getByRole('checkbox',{name:'Historical Purpose'}));
  expect(review.getByRole('checkbox',{name:'Project Purpose'})).toHaveProperty('checked',false);
  fireEvent.click(review.getByRole('button',{name:'Apply selected content'}));
  await waitFor(() => expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1',{
    mode:'import',output_id:'W1',source_id:'chosen',expected_revision:5,preview_sha256:'reviewed',selected:['reuse.purpose'],
  }));
});

it('discovers existing project reports without adopting one until the operator chooses it', async () => {
  const state={...retained,outputs:[],live:{...live,status:'choose' as const}};
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(state);
  retainedCandidate(state,'original');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  vi.mocked(authoring.selectReportBase).mockResolvedValue({...retained,revision:6});
  vi.mocked(authoring.findReportCandidates).mockResolvedValue({items:[{...found,origin:'project'}],warnings:[],total:1,next_offset:null});
  const choose = await screen.findByRole('button',{name:'Continue with Family/Similar.docx'});
  expect(authoring.retainReportCandidate).not.toHaveBeenCalled();
  fireEvent.click(choose);
  await screen.findByText('Reviewed Working.docx');
  expect(authoring.retainReportCandidate).toHaveBeenCalledWith('P1',{scope:'project',candidate_id:'candidate',expected_revision:4});
  expect(authoring.selectReportBase).toHaveBeenCalledWith('P1','chosen',5);
  expect(authoring.previewReportPreparation).not.toHaveBeenCalled();
});

it.each(['standard','similar'] as const)('starts a new %s copy at Header and follows the actual outline without losing the remembered section', async mode => {
  const output = {...retained.outputs[0],operation:'prepare_base',evidence:{project_information:{mode,template:{file_name:'Approved.docx'}}}};
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({...retained,outputs:[output]});
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,chapters:[
    {id:'header',number:0,title:'0. Header',blocks:[]},
    {id:'goal',number:1,title:'1. Purpose',blocks:[{id:'p',kind:'paragraph',editable:true,text:'Assess [To be confirmed].'}]},
    {id:'samples',number:3,title:'3. Sample description',blocks:[]},
  ]});
  const view = render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  expect(await screen.findByLabelText('Report section')).toHaveProperty('value','header');
  await openReportTool('Report progress');
  expect(await screen.findByText(/Confirm the Matrix/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Open Purpose'}));
  expect(screen.getByLabelText('Report section')).toHaveProperty('value','goal');
  fireEvent.change(screen.getByLabelText('Purpose'),{target:{value:'Unsaved wording'}});
  expect(screen.getByRole('button',{name:/^3.*Sample description$/})).toHaveProperty('disabled',false);
  view.unmount();
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  expect(await screen.findByLabelText('Report section')).toHaveProperty('value','goal');
});

it('opens the linked project report on entry and refreshes saved Word edits on focus', async () => {
  const live = {status:'current' as const,message:'',file_name:'DL-001 Report_Rev_A.docx',protected:false,versions:[],legacy_purpose:''};
  const chapter = (value:string) => ({id:'purpose',number:1,title:'1. Purpose',
    blocks:[{id:'p',kind:'paragraph' as const,editable:true,text:value}]});
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...retained,live});
  vi.mocked(authoring.getLiveStatus).mockResolvedValue({revision:4,status:'changed',message:''});
  vi.mocked(getReportChapters).mockResolvedValue({chapters:[chapter('From project')] } as never);
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  expect(await screen.findByText(live.file_name)).toBeTruthy();
  expect(await screen.findByDisplayValue('From project')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Open report in Word'}));
  await waitFor(() => expect(authoring.openReportOutput).toHaveBeenCalledWith('P1','W1'));
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...retained,revision:5,live,outputs:[{...retained.outputs[0],output_id:'W2'}]});
  vi.mocked(getReportChapters).mockResolvedValue({chapters:[chapter('Edited in Word')]} as never);
  fireEvent.focus(window);
  expect(await screen.findByDisplayValue('Edited in Word')).toBeTruthy();
});


function purposeChapter(text:string) {
  vi.mocked(getReportChapters).mockResolvedValue({chapters:[{id:'purpose',number:1,title:'1. Purpose',
    blocks:[{id:'p',kind:'paragraph',editable:true,text}]}]} as never);
}

it('keeps unsaved edits through Word locks, conflicts, cancellation and failed reloads', async () => {
  purposeChapter('Original');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.change(await screen.findByDisplayValue('Original'),{target:{value:'My edits'}});
  vi.mocked(authoring.getLiveStatus).mockResolvedValue({revision:4,status:'current',message:'Open in Word',busy:true});
  fireEvent.focus(window);
  await screen.findByText('Open in Word');
  expect(screen.queryByText('Reload and discard edits…')).toBeNull();
  vi.mocked(authoring.getLiveStatus).mockResolvedValue({revision:4,status:'changed',message:''});
  fireEvent.focus(window);
  const reload=await screen.findByText('Reload and discard edits…');
  expect(screen.queryByRole('button',{name:'Export unsaved edits as text'})).toBeNull();
  const confirm=vi.spyOn(window,'confirm').mockReturnValueOnce(false).mockReturnValue(true);
  try {
    fireEvent.click(reload);
    expect(authoring.syncLiveReport).toHaveBeenCalledTimes(1);
    vi.mocked(authoring.syncLiveReport).mockRejectedValueOnce(new Error('Folder unavailable'));
    fireEvent.click(reload);
    await screen.findByText('Folder unavailable');
    expect(screen.getByDisplayValue('My edits')).toBeTruthy();
    vi.mocked(getReportChapters).mockRejectedValueOnce(new Error('Chapter read interrupted'));
    fireEvent.click(reload);
    await screen.findByText(/Chapter read interrupted/);
    expect(screen.getByDisplayValue('My edits')).toBeTruthy();
    const nextPurpose={id:'new-purpose',number:1,title:'1. Purpose',blocks:[
      {id:'p',kind:'paragraph' as const,editable:true,text:'Saved in Word'}]};
    for (const chapters of [[{...nextPurpose,number:2}],[nextPurpose,{...nextPurpose,id:'other'}]]) {
      vi.mocked(getReportChapters).mockResolvedValueOnce({output_id:'W1',revision:4,chapters});
      fireEvent.click(reload);
      await screen.findByText(/Cannot uniquely verify 1. Purpose/i);
      expect(screen.getByDisplayValue('My edits')).toBeTruthy();
    }
    vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,chapters:[nextPurpose]});
    vi.mocked(authoring.getLiveStatus).mockResolvedValueOnce({revision:5,status:'current',message:''});
    fireEvent.click(reload);
    await screen.findByText(/changed during reload/i);
    expect(screen.getByDisplayValue('My edits')).toBeTruthy();
    vi.mocked(authoring.getLiveStatus).mockResolvedValue({revision:4,status:'current',message:'',file_name:live.file_name});
    fireEvent.click(reload);
    expect(await screen.findByDisplayValue('Saved in Word')).toBeTruthy();
  } finally { confirm.mockRestore(); }
});

it('offers a previous project file without adopting or overwriting it on entry',async () => {
  const legacy_source={file_name:'Earlier.docx',source_sha256:'a'.repeat(64),source_mode:'download_draft' as const};
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...retained,outputs:[],live:{...live,status:'new',legacy_source}});
  vi.mocked(authoring.adoptCurrentReportWorkingCopy).mockResolvedValue(retained);
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByText(/Earlier.docx/);
  expect(authoring.adoptCurrentReportWorkingCopy).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Use previous project file'}));
  await screen.findByText(live.file_name);
  expect(authoring.adoptCurrentReportWorkingCopy).toHaveBeenCalledWith('P1',{
    expected_revision:4,source_sha256:legacy_source.source_sha256,source_mode:'download_draft'});
});

it('allows confirmed recovery only at a verified missing destination',async () => {
  const versions=[{output_id:'V1',reason:'backup',created_at:'2026-12-01',sha256:'abc'}];
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...retained,live:{...live,status:'blocked',can_restore_missing:true,versions}});
  vi.mocked(authoring.liveReportAction).mockResolvedValue(retained);
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.click(await screen.findByText('Version history'));
  const restore=screen.getByText('Restore…');
  const confirm=vi.spyOn(window,'confirm').mockReturnValueOnce(false).mockReturnValue(true);
  try {
    fireEvent.click(restore);
    expect(authoring.liveReportAction).not.toHaveBeenCalled();
    fireEvent.click(restore);
    await screen.findByText(live.file_name);
    expect(authoring.liveReportAction).toHaveBeenCalledWith('P1','restore',4,'V1');
  } finally { confirm.mockRestore(); }
});

it('shares a single discovery request during a StrictMode remount',async () => {
  render(<StrictMode><ReportWorkspace projectId="P1" onBack={vi.fn()}/></StrictMode>);
  await screen.findByText(live.file_name);
  expect(authoring.syncLiveReport).toHaveBeenCalledTimes(1);
});

it('resumes interrupted delivery when it prevents entry and verifies the report again',async () => {
  const read=vi.spyOn(deliveryApi,'getReportDelivery').mockResolvedValue({can_save:false,issues:[],preview_sha256:null,
    operation:{operation_id:'interrupted',status:'saving',items:[]}});
  const resume=vi.spyOn(deliveryApi,'resumeReviewedReportSave').mockResolvedValue(retained);
  try {
    vi.mocked(authoring.syncLiveReport).mockRejectedValueOnce(new Error('Finish the interrupted delivery before editing.'));
    render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
    fireEvent.click(await screen.findByRole('button',{name:'Resume delivery'}));
    await screen.findByText(live.file_name);
    expect(resume).toHaveBeenCalledWith('P1','interrupted');
    expect(authoring.syncLiveReport).toHaveBeenCalledTimes(2);
  } finally { read.mockRestore(); resume.mockRestore(); }
});

it('keeps Word Purpose until the user chooses older wording and saves the chapter',async () => {
  purposeChapter('Current wording');
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...retained,live:{...live,legacy_purpose:'Earlier wording'}});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Current wording');
  fireEvent.click(screen.getByText('Earlier project Purpose available'));
  const confirm=vi.spyOn(window,'confirm').mockReturnValueOnce(false).mockReturnValue(true);
  try {
    fireEvent.click(screen.getByText('Use earlier wording'));
    expect(screen.getByDisplayValue('Current wording')).toBeTruthy();
    fireEvent.click(screen.getByText('Use earlier wording'));
    expect(screen.getByDisplayValue('Earlier wording')).toBeTruthy();
    expect(saveWordChapter).not.toHaveBeenCalled();
    expect(purpose.savePurposeDraft).not.toHaveBeenCalled();
  } finally { confirm.mockRestore(); }
});

it.each([
  ['Keep old copy and replace', {}],
  ['Overwrite without backup', {archive_previous:false}],
])('reviews the samples and confirms %s against the exact project customer report',async (action, replacement) => {
  const old={file_name:'Customer Rev A.docx',existing_sha256:'c'.repeat(64),token:'a'.repeat(64)};
  const current={...old,existing_sha256:'f'.repeat(64),token:'b'.repeat(64)};
  const fields=[
    {id:'a',kind:'sample' as const,label:'Connector A',part_number:'P1'},
    {id:'material',kind:'material' as const,label:'Connector A housing',part_number:'P1',depends_on:'a',value:'PA10T'},
    {id:'b',kind:'sample' as const,label:'Connector B',part_number:'P2'},
    {id:'material-b',kind:'material' as const,label:'Connector B housing',depends_on:'b',value:'Unknown'},
  ];
  const inspection={source_sha256:'w'.repeat(64),fields,samples:[],temperatures:[],
    decisions:{a:'keep',material:'High Temperature Resin',b:'omit'},customer_destination:old};
  vi.mocked(inspectProjectCustomerSource).mockResolvedValueOnce(inspection).mockResolvedValueOnce(inspection)
    .mockResolvedValueOnce({...inspection,customer_destination:current});
  vi.mocked(authoring.generateCustomerReviewCopy).mockRejectedValueOnce(Object.assign(new Error('Customer file changed.'),{status:409}))
    .mockResolvedValueOnce({...retained,revision:5,customer_outputs:[
      {...retained.outputs[0],output_id:'C1',parent_output_id:'W1',file_name:current.file_name,download_url:'/customer'},
    ]});
  const nativeConfirm=vi.spyOn(window,'confirm').mockReturnValue(false);
  try {
    render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
    const convert=await screen.findByRole('button',{name:'Convert to customer report'});
    fireEvent.click(convert);
    let review=within(await screen.findByRole('dialog',{name:'Sample description for customer report'}));
    expect(review.getByRole('checkbox',{name:/Connector A/})).toHaveProperty('checked',true);
    expect(review.getByRole('checkbox',{name:/Connector B/})).toHaveProperty('checked',false);
    expect(review.queryByRole('textbox')).toBeNull();
    expect(review.queryByText(/Internal material/)).toBeNull();
    expect(review.queryByText('Preview customer content')).toBeNull();
    expect(review.getAllByRole('button').map(button => button.textContent)).toEqual([
      'Cancel', 'Overwrite without backup', 'Keep old copy and replace',
    ]);
    expect(review.getByRole('button',{name:'Keep old copy and replace'}).classList.contains('ui-primary-action')).toBe(true);
    fireEvent.click(review.getByRole('button',{name:'Cancel'}));
    expect(authoring.generateCustomerReviewCopy).not.toHaveBeenCalled();

    fireEvent.click(convert);
    review=within(await screen.findByRole('dialog',{name:'Sample description for customer report'}));
    fireEvent.click(review.getByRole('checkbox',{name:/Connector B/}));
    const table=within(review.getByRole('table'));
    expect(table.queryByRole('textbox')).toBeNull();
    expect(review.getByRole('button',{name:action})).toHaveProperty('disabled',true);
    fireEvent.change(review.getByRole('textbox',{name:/Connector B housing/}),{target:{value:'Engineering Resin'}});
    fireEvent.click(review.getByRole('button',{name:action}));
    await screen.findByText(/customer report changed/i);
    expect(authoring.generateCustomerReviewCopy).toHaveBeenCalledExactlyOnceWith('P1',expect.objectContaining({
      select_samples:true,customer_destination_token:old.token,replace_customer_sha256:old.existing_sha256,...replacement,
    }));
    expect(vi.mocked(authoring.generateCustomerReviewCopy).mock.calls[0][1].archive_previous).toBe(replacement.archive_previous);
    review=within(screen.getByRole('dialog',{name:'Sample description for customer report'}));
    expect(review.getByRole('checkbox',{name:/Connector B/})).toHaveProperty('checked',true);
    expect(review.getByRole('textbox',{name:/Connector B housing/})).toHaveProperty('value','Engineering Resin');
    expect(nativeConfirm).not.toHaveBeenCalled();
    fireEvent.click(review.getByRole('button',{name:action}));
    await waitFor(() => expect(authoring.generateCustomerReviewCopy).toHaveBeenNthCalledWith(2,'P1',expect.objectContaining({
      customer_destination_token:current.token,replace_customer_sha256:current.existing_sha256,...replacement,customer_decisions:{a:'keep',material:'High Temperature Resin',b:'keep','material-b':'Engineering Resin'},
    })));
    expect(vi.mocked(authoring.generateCustomerReviewCopy).mock.calls[1][1].archive_previous).toBe(replacement.archive_previous);
  } finally {nativeConfirm.mockRestore();}
});

it.each([undefined,'Earlier Internal Report.docx'])('converts saved content independently of generated internal Word (%s)',async generatedName=>{
  const ready={...retained,live:{...live,internal:true,structured_content:true,generated_current:false,generated_name:generatedName}};
  const target={file_name:'Customer Rev A.docx',existing_sha256:generatedName ? 'c'.repeat(64) : null,token:'b'.repeat(64)};
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(ready);
  vi.mocked(inspectProjectCustomerSource).mockResolvedValueOnce({
    source_sha256:'w'.repeat(64),fields:[],samples:[],temperatures:[],decisions:{},customer_destination:target,
  });
  vi.mocked(authoring.generateCustomerReviewCopy).mockResolvedValue({...ready,revision:5,customer_outputs:[
    {...retained.outputs[0],output_id:'C1',parent_output_id:'W1',file_name:target.file_name,download_url:'/customer'},
  ]});
  purposeChapter('Saved wording for the customer');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Saved wording for the customer');
  fireEvent.click(screen.getByRole('button',{name:'More tools'}));
  const convert=screen.getByRole('button',{name:'Convert to customer report'});
  expect(convert).toHaveProperty('disabled',false);
  expect(screen.getByRole('button',{name:'Review for release…'})).toHaveProperty('disabled',true);
  fireEvent.click(convert);
  const review=within(await screen.findByRole('dialog',{name:'Generate customer report'}));
  fireEvent.click(review.getByRole('button',{name:generatedName ? 'Overwrite' : 'Save'}));
  await waitFor(()=>expect(authoring.generateCustomerReviewCopy).toHaveBeenCalledWith('P1',expect.objectContaining({
    expected_revision:4,output_id:'W1',customer_destination_token:target.token,
    ...(generatedName ? {archive_previous:false,replace_customer_sha256:target.existing_sha256} : {}),
  })));
  expect(await screen.findByRole('button',{name:`Open customer report in Word: ${target.file_name}`})).toHaveProperty('disabled',false);
  expect(screen.getByRole('button',{name:'Review for release…'})).toHaveProperty('disabled',true);
});

it('does not install a late refresh over text entered during discovery',async () => {
  purposeChapter('Previously saved');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  const field=await screen.findByDisplayValue('Previously saved');
  let resolve!:(state:authoring.ReportAuthoringState)=>void;
  vi.mocked(authoring.syncLiveReport).mockImplementationOnce(() => new Promise(done => {resolve=done;}));
  vi.mocked(authoring.getLiveStatus).mockResolvedValue({revision:4,status:'changed',message:'Changed outside ConnLab.'});
  fireEvent.focus(window);
  await waitFor(() => expect(authoring.syncLiveReport).toHaveBeenCalledTimes(2));
  fireEvent.change(field,{target:{value:'Keep this text'}});
  resolve({...retained,revision:5,outputs:[{...retained.outputs[0],output_id:'W2'}]});
  await screen.findByText('Reload and discard edits…');
  expect(screen.getByDisplayValue('Keep this text')).toBeTruthy();
});

function preparingReport(): authoring.ReportAuthoringState {
  return {...retained,live:{...live,status:'preparing',can_create:true,file_name:'DL-001 Report_Rev_A.docx'}};
}

it('enters the template chapters once, recovers typed text, then creates from the saved revision',async () => {
  const initial = preparingReport();
  vi.mocked(authoring.syncLiveReport).mockResolvedValueOnce({...retained,outputs:[],live:{...live,status:'new'}}).mockResolvedValue(initial);
  vi.mocked(authoring.liveReportAction).mockResolvedValueOnce(initial).mockResolvedValueOnce(retained);
  vi.mocked(saveWordChapter).mockResolvedValue({...initial,revision:5});
  purposeChapter('Original');
  const page=render(<StrictMode><ReportWorkspace projectId="P1" onBack={vi.fn()}/></StrictMode>);
  fireEvent.change(await screen.findByDisplayValue('Original'),{target:{value:'New purpose'}});
  expect(authoring.liveReportAction).toHaveBeenCalledTimes(1);
  expect(authoring.liveReportAction).toHaveBeenCalledWith('P1','begin',4);
  page.unmount();
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  expect(await screen.findByDisplayValue('New purpose')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Create report'}));
  await waitFor(()=>expect(vi.mocked(saveReport).mock.calls[0]?.[1]).toMatchObject({expected_revision:4,output_id:'W1',
    chapters:[{kind:'chapter',request:{chapter_id:'purpose',edits:[{id:'p',text:'New purpose'}]}}]}));
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('labels the report as not created and enables the Word icon only after creation',async () => {
  const initial = preparingReport();
  const created = {...retained, revision: initial.revision + 1};
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(initial);
  vi.mocked(saveReport).mockImplementationOnce(savedReport(created,{action:'create'}));
  vi.mocked(authoring.openReportOutput).mockResolvedValue({status:'opened'});
  purposeChapter('Original');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Original');
  const icon = screen.getByRole('button',{name:'Open report in Word'});
  expect(screen.getByText('Not created yet')).toBeTruthy();
  expect(screen.getByText('DL-001 Report_Rev_A.docx')).toBeTruthy();
  expect(icon).toHaveProperty('disabled',true);
  fireEvent.click(icon);
  expect(authoring.liveReportAction).not.toHaveBeenCalled();
  expect(authoring.openReportOutput).not.toHaveBeenCalled();

  expect(await openReadOnly()).toMatchObject({expected_revision:initial.revision,output_id:'W1'});
  expect(authoring.liveReportAction).not.toHaveBeenCalled();
  closePreview();
  const create = screen.getByRole('button',{name:'Create report'});
  await waitFor(()=>expect(create).toHaveProperty('disabled',false));
  vi.mocked(getReportChapters).mockImplementation(async(_,output_id,revision)=>({output_id,revision,chapters:[{
    id:'purpose',number:1,title:'1. Purpose',blocks:[{id:'p',kind:'paragraph' as const,editable:true,text:'Original'}]}]}));
  fireEvent.click(create);
  await waitFor(()=>expect(screen.getByRole('button',{name:'Open report in Word'})).toHaveProperty('disabled',false));
  expect(vi.mocked(saveReport).mock.calls[0][1]).toMatchObject({expected_revision:initial.revision,plan_id:'previewed'});
  expect(screen.queryByText('Not created yet')).toBeNull();
  expect(screen.getByText(created.live!.file_name)).toBeTruthy();
  expect(authoring.openReportOutput).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Open report in Word'}));
  await waitFor(()=>expect(authoring.openReportOutput).toHaveBeenCalledExactlyOnceWith('P1','W1'));
});

it('keeps preparing edits when a chapter cannot be applied and does not create or open Word',async () => {
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(preparingReport());
  vi.mocked(saveReport).mockRejectedValueOnce(new Error('Review this paragraph.'));
  purposeChapter('Original');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.change(await screen.findByDisplayValue('Original'),{target:{value:'Keep this'}});
  fireEvent.click(screen.getByRole('button',{name:'Create report'}));
  expect(await screen.findByText('Review this paragraph.')).toBeTruthy();
  expect(screen.getByDisplayValue('Keep this')).toBeTruthy();
  expect(authoring.liveReportAction).not.toHaveBeenCalled();
  expect(authoring.openReportOutput).not.toHaveBeenCalled();
});

it('imports only selected fields into the current report without authorizing replacement',async()=>{
  purposeChapter('Current text');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await advancedStandard();
  fireEvent.click(screen.getByRole('button',{name:'Compare content'}));
  const review=within(await screen.findByRole('dialog',{name:'Import report content'}));
  expect(authoring.previewReportPreparation).toHaveBeenCalledWith('P1',{mode:'import',output_id:'W1',expected_revision:4});
  expect(review.getByRole('button',{name:'Apply selected content'})).toHaveProperty('disabled',true);
  fireEvent.click(review.getByRole('checkbox',{name:'Prepared by'}));
  fireEvent.click(review.getByRole('button',{name:'Apply selected content'}));
  await waitFor(()=>expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1',{
    mode:'import',output_id:'W1',expected_revision:4,preview_sha256:'reviewed',selected:['prepared'],
  }));
});

it('stages reviewed changes from Advanced import and defers Word replacement to Save report',async()=>{
  purposeChapter('Current text');
  vi.mocked(authoring.applyReportPreparation).mockResolvedValue({...stagedReport(),revision:5});
  const confirm=vi.spyOn(window,'confirm').mockReturnValue(false);
  try {
    render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
    await advancedStandard();
    fireEvent.click(screen.getByLabelText('Rebuild the draft'));
    fireEvent.click(screen.getByRole('button',{name:'Review draft'}));
    const review=within(await screen.findByRole('dialog',{name:'Review draft'}));
    fireEvent.click(review.getByRole('button',{name:'Apply to draft'}));
    expect(confirm).not.toHaveBeenCalled();
    await waitFor(()=>expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1',{
      mode:'standard',output_id:'W1',expected_revision:4,preview_sha256:'reviewed',selected:['dl'],confirm_replace:true,
    }));
    await screen.findByText('Changes not saved to Word');
    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(screen.getByRole('button',{name:'Save report'}));
    fireEvent.click((await replacement()).getByRole('button',{name:'Cancel'}));
    expect(authoring.liveReportAction).not.toHaveBeenCalled();
  } finally {confirm.mockRestore();}
});

it('keeps typed content editable if only creation checks or the proposed filename change',async()=>{
  const state=preparingReport();
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(state);
  purposeChapter('Initial');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.change(await screen.findByDisplayValue('Initial'),{target:{value:'Still typing'}});
  vi.mocked(authoring.getLiveStatus).mockResolvedValue({revision:4,status:'preparing',can_create:false,
    message:'Check the project folder.',file_name:'Updated name.docx'});
  fireEvent.focus(window);
  await screen.findByText('Updated name.docx');
  expect(screen.getByDisplayValue('Still typing').matches(':disabled')).toBe(false);
  expect(screen.getByRole('button',{name:'Create report'})).toHaveProperty('disabled',true);
  expect(screen.queryByRole('button',{name:'Keep changes'})).toBeNull();
  expect(runtimeLocalStorage.getItem('report-drafts:P1')).toContain('Still typing');
});

it('keeps the manually chosen Step across chapters after following a Matrix link',async()=>{
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(preparingReport());
  const coverage=vi.spyOn(batch,'getReportCoverage').mockResolvedValue({
    has_confirmed_matrix:true,matrix_id:'M1',complete:false,counts:{},pending_mappings:[],
    rows:['5','8'].map(step_token=>({group_id:'g',row_id:'r',group_label:'Group 1',step_token,
      test_item:'Force',status:'ready',reasons:[],result_ids:[],usable_result_ids:[],applied_result_ids:[],word_differences:[]})),
  });
  try {
    vi.mocked(getReportChapters).mockResolvedValue({chapters:[
      {id:'purpose',number:1,title:'1. Purpose',blocks:[]},
      {id:'resultsChapter',number:6,title:'6. Test results',blocks:[]},
    ]} as never);
    render(<ReportWorkspace projectId="P1" onBack={vi.fn()}
      evidenceStep={{projectId:'P1',matrix:'M1',group:'g',row:'r',token:'5'}}/>);
    fireEvent.click(await screen.findByText('Step evidence and Word differences'));
    await screen.findByRole('button',{name:/Step 5/,expanded:true});
    fireEvent.click(screen.getByRole('button',{name:/Step 8/}));
    fireEvent.change(screen.getByLabelText('Report section'),{target:{value:'purpose'}});
    await waitFor(()=>expect(screen.getByLabelText('Report section')).toHaveProperty('value','purpose'));
    fireEvent.change(screen.getByLabelText('Report section'),{target:{value:'resultsChapter'}});
    fireEvent.click(await screen.findByText('Step evidence and Word differences'));
    expect(await screen.findByRole('button',{name:/Step 8/,expanded:true})).toBeTruthy();
  } finally { coverage.mockRestore(); }
});

it('retains edits across navigation and includes them in one creation',async()=>{
  const state=preparingReport();
  const next={...state,revision:5,outputs:[...state.outputs,{...state.outputs[0],output_id:'W2'}]};
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(state);
  vi.mocked(saveWordChapter).mockResolvedValue(next);
  vi.mocked(authoring.liveReportAction).mockResolvedValue({...retained,revision:6});
  vi.mocked(getReportChapters).mockResolvedValue({chapters:[
    {id:'purpose',number:1,title:'1. Purpose',blocks:[{id:'p',kind:'paragraph',editable:true,text:'Initial'}]},
    {id:'sample',number:3,title:'3. Samples',blocks:[]},
  ]} as never);
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.change(await screen.findByDisplayValue('Initial'),{target:{value:'Scope'}});
  fireEvent.change(screen.getByLabelText('Report section'),{target:{value:'sample'}});
  await waitFor(()=>expect(screen.getByLabelText('Report section')).toHaveProperty('value','sample'));
  expect(saveWordChapter).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Create report'}));
  await waitFor(()=>expect(vi.mocked(saveReport).mock.calls[0]?.[1]).toMatchObject({expected_revision:4,
    chapters:[{request:{chapter_id:'purpose',edits:[{text:'Scope'}]}}]}));
});

it('selects one historical sample per target and drops checks from a previous source row',async()=>{
  await startWithoutReport();
  const base={default:false,current:'',proposed:'Imported',chapter:3,sample_target:1,sample_target_label:'Current sample'};
  vi.mocked(authoring.previewReportPreparation).mockResolvedValue({
    source_name:'Template',preview_sha256:'samples',startup_signature:'s',purpose_revision:0,requires_review:true,warnings:[],
    changes:[{...base,id:'reuse.sample.1.1.1',label:'First part',sample_source:1,sample_label:'First historical sample'},
      {...base,id:'reuse.sample.1.2.1',label:'Second part',sample_source:2,sample_label:'Second historical sample'}],
  });
  await advancedStandard();
  fireEvent.click(screen.getByRole('button',{name:'Compare content'}));
  const review=within(await screen.findByRole('dialog',{name:'Import report content'}));
  const source=review.getByRole('combobox',{name:'Source for Current sample'});
  fireEvent.change(source,{target:{value:'1'}});
  fireEvent.click(review.getByRole('checkbox',{name:'First part'}));
  fireEvent.change(source,{target:{value:'2'}});
  expect(review.queryByText('First part')).toBeNull();
  expect(review.getByRole('button',{name:'Apply selected content'})).toHaveProperty('disabled',true);
  fireEvent.click(review.getByRole('checkbox',{name:'Second part'}));
  fireEvent.click(review.getByRole('button',{name:'Apply selected content'}));
  await waitFor(()=>expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1',expect.objectContaining({selected:['reuse.sample.1.2.1']})));
});

it.each(['output','revision','created'])('never applies retained input after a different %s',async change=>{
  const state=preparingReport();
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(state);
  purposeChapter('Initial');
  const first=render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.change(await screen.findByDisplayValue('Initial'),{target:{value:'Unfinished'}});
  first.unmount();
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(change==='created'?retained:
    {...state,revision:5,outputs:change==='output'?[{...state.outputs[0],output_id:'W2'}]:state.outputs});
  purposeChapter('Different Word');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Different Word');
  expect(screen.queryByDisplayValue('Unfinished')).toBeNull();
  expect(screen.getByRole('button',{name:'Discard earlier edits…'})).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Export earlier edits'})).toBeNull();
  expect(screen.getByRole('button',{name:'Import Word template…'})).toHaveProperty('disabled',true);
  if (change!=='created') expect(screen.getByRole('button',{name:'Create report'})).toHaveProperty('disabled',false);
});

it('can leave a retained preparation without a discard prompt and keeps a second editor’s independent text',async()=>{
  const state=preparingReport();
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(state);
  purposeChapter('Initial');
  const back=vi.fn();
  const first=render(<ReportWorkspace projectId="P1" onBack={back}/>);
  fireEvent.change(await screen.findByDisplayValue('Initial'),{target:{value:'First editor'}});
  const second=render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.change(await within(second.container).findByDisplayValue('First editor'),{target:{value:'Second editor'}});
  fireEvent.change(within(first.container).getByDisplayValue('First editor'),{target:{value:'Updated first editor'}});
  fireEvent.click(within(first.container).getByRole('button',{name:'Discard edits'}));
  second.unmount();
  first.unmount();
  const confirm=vi.spyOn(window,'confirm').mockReturnValue(false);
  try {
    render(<ReportWorkspace projectId="P1" onBack={back}/>);
    expect(await screen.findByDisplayValue('Second editor')).toBeTruthy();
    fireEvent.click(screen.getByRole('button',{name:'Back To Workspace'}));
    expect(back).toHaveBeenCalled();
    expect(confirm).not.toHaveBeenCalled();
  } finally {confirm.mockRestore();}
});

it('keeps project comparison available when the project summary fails to load',async()=>{
  vi.mocked(authoring.getReportProjectInformation).mockRejectedValue(new Error('Summary unavailable.'));
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,
    chapters:[{id:'header',number:0,title:'0. Header',blocks:[]}]});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByRole('region',{name:'0. Header'});
  await openReportTool('Template information');
  await screen.findByRole('button',{name:'Retry project information'});
  fireEvent.click(screen.getByRole('button',{name:'Update project information…'}));
  expect(await screen.findByRole('dialog',{name:'Update project information'})).toBeTruthy();
});

const changedHeader = {
  id:'header',number:0,title:'0. Header',blocks:[],
  header:{source_sha256:'a'.repeat(64),basic_confirmed:true,pending:true,
    project:{report_number:'DL-001',title:'Confirmed project title',requestor:'Confirmed requestor'},
    schedule:null,leader:'Lead',approver:{name:'Gentle Zeng',title:'Lab Manager'}},
};

it('edits the saved Word title and requestor together from the report save bar',async()=>{
  const chapter: ReportChapter = {...changedHeader,
    header:{...changedHeader.header,pending:false,editable_word_fields:{title:'title',requestor:'requestor'}},
    blocks:[
      {id:'title',kind:'paragraph',editable:true,field_key:'title',label:'Title',
        header_area:'first',header_variant:'First page',text:'Title already saved in Word'},
      {id:'requestor',kind:'paragraph',editable:true,field_key:'requestor',label:'Requestor',
        header_area:'first',header_variant:'First page',text:'Original Word requestor'},
    ]};
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,chapters:[chapter]});
  vi.mocked(saveWordChapter).mockResolvedValue({...retained,revision:5,
    outputs:[{...retained.outputs[0],output_id:'W2'}]});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} onOpenBasicInformation={vi.fn()}/>);
  const header = within(await screen.findByRole('region',{name:'0. Header'}));
  const title = header.getByLabelText('Title');
  const requestor = header.getByLabelText('Requestor');
  expect(title).toHaveProperty('value','Title already saved in Word');
  expect(requestor).toHaveProperty('value','Original Word requestor');
  expect(header.queryByRole('button',{name:'Basic Information'})).toBeNull();
  fireEvent.change(title,{target:{value:'Report-only title'}});
  fireEvent.change(requestor,{target:{value:'Report-only requestor'}});
  expect(saveWordChapter).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  await waitFor(()=>expect(vi.mocked(saveReport).mock.calls[0]?.[1]).toMatchObject({
    expected_revision:4,output_id:'W1',chapters:[{request:{chapter_id:'header',
      edits:[{id:'title',text:'Report-only title'},{id:'requestor',text:'Report-only requestor'}],
      header_source_sha256:changedHeader.header.source_sha256}}]}));
});

it('reviews equipment against unsaved Dates Tested and parks the selection on a second date change',async()=>{
  const id='DG-Q-0190';
  const rows=[['Item','Manufacturer','ID Number','Last Cal.','Cal. Due'],['Manual','Vendor',id,'','']];
  const dates='08/Dec/2026 to 16/Dec/2026';
  const later='08/Dec/2026 to 17/Dec/2026';
  const header:ReportChapter={...changedHeader,header:{...changedHeader.header,pending:false},
    blocks:[{id:'dates',kind:'paragraph',editable:true,field_key:'dates_tested',label:'Dates tested',
      header_area:'first',header_variant:'First page',text:'08/Dec/2026 to 14/Dec/2026'}]};
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,chapters:[header,
    {id:'eq',number:7,title:'7. EQUIPMENTS',blocks:[{id:'table',kind:'table',editable:true,rows,
      layout:rows.map(row=>row.map(()=>({span:1}))),editable_cells:rows.map(row=>row.map(()=>true))}]}]});
  const query=vi.mocked(authoring.getReportEquipmentSeed);
  const response=(period:string)=>({ids:[id],period,catalog_sha256:'a'.repeat(64),candidates:[],
    selected:[{id,fields:['Chamber','Vendor',id,'29-Dec-2025','28-Dec-2026'],category:'',notice:'',can_replace:true}]});
  query.mockResolvedValueOnce(response(dates)).mockResolvedValueOnce(response(later));
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  const go=async(name:string)=>{
    const button=await screen.findByRole('button',{name});
    await act(async()=>{fireEvent.click(button);});
  };
  const setEnd=async(day:number)=>fireEvent.change(await screen.findByLabelText('Test end'),
    {target:{value:'2026-12-'+day}});
  await setEnd(16);
  await go('7. Equipment');
  await go('Check equipment');
  expect(query).toHaveBeenCalledWith('P1',4,[id],expect.any(AbortSignal),dates);
  await go('Use verified values · '+id);
  await go('0. Header');
  await setEnd(17);
  const first=await openReadOnly();
  expect(first.chapters.find(c=>c.kind==='equipment')).toMatchObject({state:'stale',request:{catalog_period:dates}});
  closePreview();
  await go('7. Equipment');
  await screen.findByText(/Dates tested changed/);
  await go('Check equipment');
  await go('Use verified values · '+id);
  expect(query).toHaveBeenLastCalledWith('P1',4,[id],expect.any(AbortSignal),later);
  expect(screen.queryByText(/Dates tested changed/)).toBeNull();
  expect(await openReadOnly()).toMatchObject({chapters:[
    {kind:'chapter',request:{edits:[{id:'dates',text:later}]}},
    {kind:'equipment',request:{catalog_period:later}},
  ]});
  expect(saveReport).not.toHaveBeenCalled();
});

it('includes a pending report-number fill in a draft preview from another chapter',async()=>{
  const draft = preparingReport();
  const updated = {...draft,revision:5,outputs:[{...draft.outputs[0],output_id:'W2'}]};
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(draft);
  vi.mocked(authoring.liveReportAction).mockResolvedValue(updated);
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,chapters:[changedHeader,
    {id:'purpose',number:1,title:'1. Purpose',blocks:[]}]});
  vi.mocked(saveWordChapter).mockResolvedValue(updated);
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByRole('region',{name:'0. Header'});
  fireEvent.click(screen.getByRole('button',{name:'1. Purpose'}));
  await screen.findByRole('region',{name:'1. Purpose'});
  const expected={expected_revision:4,output_id:'W1',chapters:[{kind:'chapter',
    request:{chapter_id:'header',edits:[],header_source_sha256:changedHeader.header.source_sha256}}]};
  expect(await openReadOnly()).toMatchObject(expected);
  expect(vi.mocked(previewReport).mock.lastCall![1]).toMatchObject({...expected,mode:'save',action:'none'});
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(authoring.liveReportAction).not.toHaveBeenCalled();
});

it('keeps typed tester text when a Schedule change makes Save stale',async()=>{
  const initial: ReportChapter = {...changedHeader,blocks:[{
    id:'tested_by',kind:'paragraph',editable:true,field_key:'tested_by',label:'Tested by',
    header_area:'first',header_variant:'First page',text:'Original tester',
  }]};
  const header = {...changedHeader.header,source_sha256:'b'.repeat(64),
    schedule:{start:'2026-12-10',end:'2026-12-11',report_date:'2026-12-12'}};
  vi.mocked(getReportChapters).mockResolvedValueOnce({output_id:'W1',revision:4,chapters:[initial]})
    .mockResolvedValue({output_id:'W1',revision:4,chapters:[{...initial,header}]});
  vi.mocked(saveReport).mockRejectedValueOnce(new api.ApiRequestError('Reload the header.',409,null));
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.change(await screen.findByLabelText('Tested by'),{target:{value:'Added tester'}});
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  expect(await screen.findByText(/Your edits are still here/)).toBeTruthy();
  expect(screen.getByLabelText('Tested by')).toHaveProperty('value','Added tester');
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  await waitFor(()=>expect(vi.mocked(saveReport).mock.calls[1]?.[1]).toMatchObject({expected_revision:4,
    chapters:[{request:{chapter_id:'header',edits:[{id:'tested_by',text:'Added tester'}],header_source_sha256:header.source_sha256}}]}));
});

it.each(['preparing','current'])('groups secondary actions in More tools for a %s report and restores focus',async status=>{
  const current=status==='current';
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(current?retained:preparingReport());
  purposeChapter('Current wording');
  render(<StrictMode><ReportWorkspace projectId="P1" onBack={vi.fn()}/></StrictMode>);
  await screen.findByDisplayValue('Current wording');
  expect(screen.queryByLabelText('Report file actions')).toBeNull();
  const openWord=screen.getByRole('button',{name:'Open report in Word'});
  const fileControls=within(openWord.closest('.report-editor-filename') as HTMLElement).getAllByRole('button');
  const fileNameActions=current ? [] : [screen.getByRole('button',{name:'Edit draft filename'})];
  expect(fileControls).toEqual([screen.getByRole('button',{name:'Import Word template…'}),
    screen.getByRole('button',{name:'Preview report'}),...fileNameActions,openWord]);
  expect(screen.queryByLabelText('Project information and template')).toBeNull();
  expect(screen.queryByRole('button',{name:'Check chapter consistency'})?.closest('.report-file-options') ?? null)
    .toBe(current ? screen.getByLabelText('More tools').closest('details') : null);
  await openReportTool('Template information');
  const update=screen.getByRole('button',{name:'Update project information…'});
  update.focus();
  fireEvent.click(update);
  const review=within(await screen.findByRole('dialog',{name:'Update project information'}));
  fireEvent.click(review.getByRole('button',{name:'Cancel'}));
  await waitFor(()=>expect(document.activeElement).toBe(update));
  fireEvent.change(screen.getByLabelText('Report section'),{target:{value:'purpose'}});
  await screen.findByDisplayValue('Current wording');
  if (current) {
    const bar=screen.getByRole('button',{name:'Save report'}).closest('footer') as HTMLElement;
    expect(within(bar).getByRole('button',{name:'Convert to customer report'}).getAttribute('data-variant')).toBe('primary');
    expect(within(bar).getByRole('button',{name:'Review for release…'}).getAttribute('data-variant')).toBe('secondary');
  } else {
    expect(screen.queryByRole('button',{name:'Convert to customer report'})).toBeNull();
    expect(screen.queryByRole('button',{name:'Review for release…'})).toBeNull();
  }
  const tools=screen.getByLabelText('More tools');
  const menu=within(tools.closest('details')!);
  fireEvent.click(tools);
  expect(menu.getAllByRole('button').map(item=>item.textContent)).toEqual([
    'Version history','Advanced import…',...(current?['Repair table formatting…','Show in folder','Back up report']:[]),
    'Download Draft',...(current?['Export a copy']:[]),
    'Report progress',...(current?['Check chapter consistency']:[]),'Template information',
    'Import wording from reports','Archived Purpose templates','Sources and decisions','Batch updates','Document review',
  ]);
  fireEvent.click(menu.getByRole('button',{name:'Version history'}));
  const history=await screen.findByRole('dialog',{name:'Version history'});
  await new Promise(resolve=>window.setTimeout(resolve,0));
  expect(history.contains(document.activeElement)).toBe(true);
  fireEvent.keyDown(document.activeElement!,{key:'Escape'});
  await waitFor(()=>expect(document.activeElement).toBe(tools));
  fireEvent.click(tools);
  fireEvent.click(menu.getByRole('button',{name:'Advanced import…'}));
  const advanced=await screen.findByRole('dialog',{name:'Advanced import'});
  await new Promise(resolve=>window.setTimeout(resolve,0));
  expect(advanced.contains(document.activeElement)).toBe(true);
  fireEvent.keyDown(document.activeElement!,{key:'Escape'});
  await waitFor(()=>expect(document.activeElement).toBe(tools));
  const picker=screen.getByLabelText('Report section') as HTMLSelectElement;
  const previous=picker.value;
  fireEvent.click(tools);
  fireEvent.click(menu.getByRole('button',{name:'Document review'}));
  await waitFor(()=>expect(picker.selectedOptions[0]?.textContent).toBe('Document review'));
  fireEvent.change(picker,{target:{value:previous}});
  fireEvent.change(await screen.findByDisplayValue('Current wording'),{target:{value:'Unsaved wording'}});
  if (current) {
    expect(screen.getByRole('button',{name:'Save report'}).getAttribute('data-variant')).toBe('primary');
    expect(screen.getByRole('button',{name:'Convert to customer report'})).toHaveProperty('disabled',true);
    expect(screen.getByRole('button',{name:'Review for release…'})).toHaveProperty('disabled',true);
    expect(screen.getByText('Unsaved changes')).toBeTruthy();
  }
});

it('shows the recorded template source alongside import after a later report edit',async()=>{
  const saved=retained.outputs[0];
  const directory='D:\\Report Library\\Earlier models';
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...retained,outputs:[
    {...saved,output_id:'base-revision',operation:'prepare_base',evidence:{project_information:{
      mode:'similar',template:{file_name:'Configured but unused.docx'},
      template_origin:{file_name:'Earlier model.docx',directory},
    }}},
    saved,
  ]});
  purposeChapter('Current wording');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Current wording');
  const source=within(screen.getByLabelText('Template source'));
  expect(source.getByText('Earlier model.docx')).toBeTruthy();
  expect(source.getByText(directory)).toHaveProperty('title',directory);
  expect(source.queryByText('Configured but unused.docx')).toBeNull();
});

it.each([false,true])('emphasizes release review only with a matching customer copy (%s)',async matches=>{
  const customer={...retained.outputs[0],output_id:'customer-1',file_name:'Customer.docx',
    parent_output_id:matches?'W1':'previous'};
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...retained,customer_outputs:[customer]});
  purposeChapter('Current wording');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  const generate=await screen.findByRole('button',{name:'Convert to customer report'});
  const release=screen.getByRole('button',{name:'Review for release…'});
  expect(generate.getAttribute('data-variant') === 'primary').toBe(!matches);
  expect(release.getAttribute('data-variant') === 'primary').toBe(matches);
  fireEvent.click(release);
  if (matches) expect(await screen.findByText('Customer.docx')).toBeTruthy();
  else expect(screen.getByRole('button',{name:'Download previous customer copy'})).toBeTruthy();
  expect(document.activeElement).toBe(screen.getByRole('button',{name:'Back to report content'}));
  expect(screen.queryByRole('button',{name:'Review for release…'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Save report'})).toBeNull();
});

it('opens the project information tool from a delivery blocker when the header is editable',async()=>{
  const customer={...retained.outputs[0],output_id:'customer-1',file_name:'Customer.docx',
    parent_output_id:'W1',status:'package_checked' as const,
    audit:{passed:true,issues:[],sensitive_terms:[],forbidden_project_ids:[],reviewed_parts:{},disclosure_scope_confirmed:true}};
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...retained,customer_outputs:[customer]});
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,
    chapters:[{...changedHeader,header:{...changedHeader.header,pending:false}}]});
  const read=vi.spyOn(deliveryApi,'getReportDelivery').mockResolvedValue({can_save:false,preview_sha256:null,operation:null,
    issues:[{code:'basic_information_pending',message:'Confirm Basic Information before delivery.'}]});
  try {
    render(<ReportWorkspace projectId="P1" onBack={vi.fn()} onOpenBasicInformation={vi.fn()}/>);
    await screen.findByRole('region',{name:'0. Header'});
    fireEvent.click(screen.getByRole('button',{name:'Review for release…'}));
    fireEvent.click(await screen.findByRole('button',{name:'Review project information'}));
    expect(await screen.findByRole('button',{name:'Update project information…'})).toBeTruthy();
    expect(screen.getByRole('button',{name:'Basic Information'})).toBeTruthy();
  } finally { read.mockRestore(); }
});

it('opens chapter checks from More tools using only the current internal report',async ()=>{
  const customer={...retained.outputs[0],output_id:'customer-1',parent_output_id:'W1'};
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...retained,customer_outputs:[customer]});
  purposeChapter('Current wording');
  render(<StrictMode><ReportWorkspace projectId="P1" onBack={vi.fn()}/></StrictMode>);
  const preview=vi.spyOn(deliveryApi,'previewReportConsistency').mockResolvedValue({can_save:false,issues:[],operation:null,
    preview_sha256:null,consistency:{sha256:'review',items:[{id:'limit',chapter:5,label:'Force requirement',
      current:'Earlier limit',proposed:'Matrix limit',blocking:true,reason:''}]}});
  try {
    await openReportTool('Check chapter consistency');
    const review=await screen.findByRole('region',{name:'Check chapter consistency'});
    await within(review).findByText('Earlier limit');
    expect(preview).toHaveBeenCalledTimes(1);
    expect(preview).toHaveBeenCalledWith('P1',{expected_revision:4,output_id:'W1',output_sha256:'w'.repeat(64)});
    expect(within(review).queryByRole('button',{name:'Complete delivery'})).toBeNull();
    fireEvent.change(screen.getByLabelText('Report section'),{target:{value:'purpose'}});
    expect(await screen.findByDisplayValue('Current wording')).toBeTruthy();
  } finally {preview.mockRestore();}
});

it.each(['preparing','current'])('opens advanced sources for a %s report and clears stale selections',async status=>{
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(status==='preparing'?preparingReport():retained);
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByRole('button',{name:'Import Word template…'});
  fireEvent.click(await screen.findByLabelText('More tools'));
  fireEvent.click(screen.getByRole('button',{name:'Advanced import…'}));
  const dialog=within(await screen.findByRole('dialog',{name:'Advanced import'}));
  const location=dialog.getByLabelText('Report source');
  expect(location).toHaveProperty('value','library');
  fireEvent.change(location,{target:{value:'local'}});
  fireEvent.change(dialog.getByLabelText('Choose a local Word file'),{target:{files:[new File(['doc'],'Local.docx')]}});
  fireEvent.click(dialog.getByLabelText('Rebuild the draft'));
  fireEvent.change(location,{target:{value:'project'}});
  await waitFor(()=>expect(authoring.findReportCandidates).toHaveBeenCalledWith('P1','project',expect.anything(),0));
  expect(dialog.queryByText(/Local.docx/)).toBeNull();
  expect(dialog.getByRole('button',{name:'Compare content'})).toHaveProperty('disabled',true);
  fireEvent.click(dialog.getByRole('button',{name:'Cancel'}));
  expect(authoring.applyReportPreparation).not.toHaveBeenCalled();
});

async function advancedStandard() {
  fireEvent.click(await screen.findByLabelText('More tools'));
  fireEvent.click(screen.getByRole('button',{name:'Advanced import…'}));
  fireEvent.change(screen.getByLabelText('Report source'),{target:{value:'standard'}});
}

function importTemplate() {
  const button=screen.getByRole('button',{name:'Import Word template…'});
  button.focus();
  fireEvent.click(button);
}

const replaceLabel='Keep previous version and replace';
async function replacement() {
  const dialog=within(await screen.findByRole('dialog',{name:'Replace report?'}));
  expect(dialog.getAllByRole('button').map(button=>button.textContent)).toEqual(['Preview in Word','Cancel',replaceLabel]);
  return dialog;
}

function pickedReport(state:authoring.ReportAuthoringState,requires_confirmation:boolean,mode:'standard'|'similar'='similar'):authoring.PickedTemplate {
  const source={source_id:'chosen',role:'layout_reference' as const,file_name:'Earlier.docx',
    sha256:'a'.repeat(64),download_url:'/source',size_bytes:1,report_dl:'DL-999',created_at:''};
  const changes=[
    {id:'purpose',label:'Purpose',current:'Original',proposed:'New wording',default:false},
    {id:'skip',label:'Excluded',current:'',proposed:'Not selected',default:false},
  ];
  return {...(mode==='standard'?{mode,source_id:null}:{mode,source_id:source.source_id}),unchanged:false,
    state:{...state,revision:5,sources:[source,{...source,source_id:'other',file_name:'Other.docx'}]},
    preview:{source_name:mode==='standard'?'Approved.docx':source.file_name,preview_sha256:'picked',
      changes,warnings:['Review test methods.'],startup_signature:'startup',purpose_revision:0,requires_review:true},
    selected:['purpose'],requires_confirmation};
}

function stagedReport():authoring.ReportAuthoringState {
  return {...retained,live:{...live,status:'preparing',can_create:true,replacement_pending:true,creation_replace_sha256:'a'.repeat(64)}};
}

it('prompts for import notes after a historical template and keeps the details in More tools',async()=>{
  const draft=preparingReport();
  const imported={...draft,revision:6,outputs:[{...draft.outputs[0],output_id:'imported',operation:'prepare_base',
    issues:['Review imported test methods.'],evidence:{project_information:{mode:'similar'}}}]};
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(draft);
  vi.mocked(authoring.pickReportSource).mockResolvedValue(pickedReport(draft,false));
  vi.mocked(authoring.applyReportPreparation).mockResolvedValue(imported);
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,
    chapters:[{id:'header',number:0,title:'0. Header',blocks:[]}]});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByRole('region',{name:'0. Header'});
  expect(screen.queryByRole('button',{name:'Review imported content'})).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Import Word template…'}));
  fireEvent.click(await screen.findByRole('button',{name:'Review imported content'}));
  expect(within(await screen.findByRole('region',{name:'Report notes'})).getByText('Review imported test methods.')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Review imported content'})).toBeNull();
  await openReportTool('Report progress');
  await openReportTool('Report notes');
  expect(screen.getByText('Review imported test methods.')).toBeTruthy();
});

it('keeps a staged draft after cancel, previews the latest edits and asks only on the first Word save',async()=>{
  const draft=stagedReport();
  const edited={...draft,revision:5,live:{...draft.live!,replacement_changed:true,creation_replace_sha256:'b'.repeat(64)},
    outputs:[{...draft.outputs[0],output_id:'W2'}]};
  vi.mocked(authoring.syncLiveReport).mockResolvedValueOnce(draft).mockResolvedValue(edited);
  vi.mocked(saveWordChapter).mockResolvedValueOnce(edited).mockResolvedValue({...retained,revision:7});
  vi.mocked(authoring.liveReportAction).mockRejectedValueOnce(new Error('Word is unavailable.'))
    .mockResolvedValueOnce(edited).mockResolvedValue({...retained,revision:6,outputs:edited.outputs});
  purposeChapter('Original');
  const page=render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.change(await screen.findByDisplayValue('Original'),{target:{value:'Edited draft'}});
  purposeChapter('Edited draft');
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  const dialog=await replacement();
  expect(saveWordChapter).toHaveBeenCalledWith('P1','W1',4,'purpose',[{id:'p',text:'Edited draft'}],undefined);
  expect(dialog.getByText(/changed since import/)).toBeTruthy();
  expect(authoring.liveReportAction).not.toHaveBeenCalled();
  fireEvent.click(dialog.getByRole('button',{name:'Cancel'}));
  expect(screen.getByDisplayValue('Edited draft')).toBeTruthy();
  expect(authoring.liveReportAction).not.toHaveBeenCalled();
  page.unmount();
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Edited draft');
  expect(screen.getByText('Changes not saved to Word')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  const resumed=await replacement();
  const preview=resumed.getByRole('button',{name:'Preview in Word'});
  fireEvent.click(preview);
  expect(await resumed.findByText('Word is unavailable.')).toBeTruthy();
  fireEvent.click(preview);
  await waitFor(()=>expect(preview).toHaveProperty('disabled',false));
  expect(resumed.queryByText('Word is unavailable.')).toBeNull();
  expect(authoring.liveReportAction).toHaveBeenLastCalledWith('P1','preview',5,'W2');
  fireEvent.click(resumed.getByRole('button',{name:replaceLabel}));
  await waitFor(()=>expect(screen.queryByText('Changes not saved to Word')).toBeNull());
  expect(authoring.liveReportAction).toHaveBeenLastCalledWith('P1','create',5,undefined,undefined,'b'.repeat(64));
  fireEvent.change(screen.getByDisplayValue('Edited draft'),{target:{value:'Daily edit'}});
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  await waitFor(()=>expect(saveReport).toHaveBeenCalledTimes(1));
  expect(saveWordChapter).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(authoring.liveReportAction).toHaveBeenCalledTimes(3);
});

it('retains typed draft edits when the project Word file changes and refuses a save without a fresh target',async()=>{
  const draft=stagedReport();
  const changed={...draft,revision:5,live:{...draft.live!,replacement_changed:true,creation_replace_sha256:undefined,
    can_create:false,message:'Close Word and check the project file.'}};
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(draft);
  vi.mocked(authoring.getLiveStatus).mockResolvedValue({...draft.live!,revision:4,replacement_changed:true,
    creation_replace_sha256:'b'.repeat(64),message:'Project file updated.'});
  vi.mocked(saveWordChapter).mockResolvedValue(changed);
  purposeChapter('Original');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.change(await screen.findByDisplayValue('Original'),{target:{value:'Keep this draft'}});
  fireEvent.focus(window);
  await screen.findByText('Project file updated.');
  expect(screen.getByDisplayValue('Keep this draft')).toBeTruthy();
  purposeChapter('Keep this draft');
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  await waitFor(()=>expect(screen.getByRole('button',{name:'Save report'})).toHaveProperty('disabled',true));
  expect(saveWordChapter).toHaveBeenCalledTimes(1);
  expect(authoring.liveReportAction).not.toHaveBeenCalled();
});

it('refreshes a rejected replacement token and asks again before keeping the externally edited file',async()=>{
  const draft=stagedReport(),hash='d'.repeat(64);
  const refreshed={...draft,live:{...draft.live!,replacement_changed:true,creation_replace_sha256:hash}};
  vi.mocked(authoring.syncLiveReport).mockResolvedValueOnce(draft).mockResolvedValue(refreshed);
  vi.mocked(authoring.liveReportAction).mockRejectedValueOnce(new api.ApiRequestError('Check the changed file.',409,null))
    .mockResolvedValueOnce(retained);
  purposeChapter('Original');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Original');
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  fireEvent.click((await replacement()).getByRole('button',{name:replaceLabel}));
  await screen.findByText('Check the changed file.');
  await waitFor(()=>expect(authoring.syncLiveReport).toHaveBeenCalledTimes(2));
  expect(authoring.liveReportAction).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  const dialog=await replacement();
  expect(dialog.getByText(/changed since import/)).toBeTruthy();
  fireEvent.click(dialog.getByRole('button',{name:replaceLabel}));
  await waitFor(()=>expect(authoring.liveReportAction).toHaveBeenLastCalledWith('P1','create',4,undefined,undefined,hash));
});

it('allows preview but never writes a staged report without a verified target',async()=>{
  const draft=stagedReport();
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...draft,live:{...draft.live!,creation_replace_sha256:undefined}});
  purposeChapter('Original');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Original');
  expect(screen.getByRole('button',{name:'Save report'})).toHaveProperty('disabled',true);
  expect(screen.getByText(/Check the original Word file/)).toBeTruthy();
  fireEvent.change(screen.getByDisplayValue('Original'),{target:{value:'Unsaved edit'}});
  fireEvent.click(screen.getByRole('button',{name:'Preview retained draft'}));
  await waitFor(()=>expect(authoring.liveReportAction).toHaveBeenCalledExactlyOnceWith('P1','preview',4,'W1'));
  expect(previewReport).not.toHaveBeenCalled();
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(screen.getByDisplayValue('Unsaved edit')).toBeTruthy();
});

it('returns to Header after choosing the unchanged standard template, even from Matrix, without writing',async()=>{
  const state=preparingReport();
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(state);
  vi.mocked(authoring.pickReportSource).mockResolvedValue({...pickedReport(state,false,'standard'),unchanged:true,state});
  vi.mocked(getReportChapters).mockResolvedValue({chapters:[
    {id:'header',number:0,title:'0. Header',blocks:[]},
    {id:'resultsChapter',number:6,title:'6. Test results',blocks:[]},
  ]} as never);
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}
    evidenceStep={{projectId:'P1',matrix:'M1',group:'g',row:'r',token:'5'}}/>);
  for (let i=0;i<2;i++) {
    await waitFor(()=>expect(screen.getByLabelText('Report section')).toHaveProperty('value','resultsChapter'));
    importTemplate();
    await waitFor(()=>expect(screen.getByLabelText('Report section')).toHaveProperty('value','header'));
    expect(document.activeElement).toBe(screen.getByRole('heading',{name:'0. Header'}));
    if (!i) fireEvent.change(screen.getByLabelText('Report section'),{target:{value:'resultsChapter'}});
  }
  expect(authoring.applyReportPreparation).not.toHaveBeenCalled();
  expect(authoring.pickReportSource).toHaveBeenCalledTimes(2);
});

it.each([
  {mode:'standard' as const,preparing:true,confirm:false},
  {mode:'similar' as const,preparing:true,confirm:false},
  {mode:'similar' as const,preparing:true,confirm:true},
  {mode:'standard' as const,preparing:false,confirm:true},
  {mode:'similar' as const,preparing:false,confirm:true},
])('stages the picked $mode template without writing Word (preparing=$preparing, prior confirmation flag=$confirm)',async ({mode,preparing,confirm})=>{
  const state=preparing?preparingReport():retained;
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(state);
  const picked=pickedReport(state,confirm,mode);
  vi.mocked(authoring.pickReportSource).mockResolvedValue(picked);
  vi.mocked(authoring.applyReportPreparation).mockResolvedValue({...picked.state,revision:6,live:preparing?state.live:stagedReport().live,
    outputs:[...state.outputs,{...state.outputs[0],output_id:'W2',operation:'prepare_base',
      evidence:{project_information:{mode,template:null}},issues:['Review test methods.']}]});
  vi.mocked(getReportChapters).mockImplementation(async (_,id)=>({chapters:[
    {id:'header',number:0,title:'0. Header',blocks:[{id:'title',kind:'paragraph' as const,editable:true,
      text:id==='W1'?'Old title':'Current project title',field_key:'title',label:'Report title',header_area:'first',header_variant:'Section 1'}]},
    {id:'purpose',number:1,title:'1. Purpose',blocks:[]},
  ]}) as never);
  const native=vi.spyOn(window,'confirm').mockReturnValue(false);
  try {
    render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
    fireEvent.change(await screen.findByLabelText('Report section'),{target:{value:'purpose'}});
    await waitFor(()=>expect(screen.getByLabelText('Report section')).toHaveProperty('value','purpose'));
    importTemplate();
    expect(authoring.pickReportSource).toHaveBeenCalledWith('P1',4);
    expect(await screen.findByDisplayValue('Current project title')).toBeTruthy();
    expect(native).not.toHaveBeenCalled();
    expect(authoring.previewReportPreparation).not.toHaveBeenCalled();
    expect(authoring.applyReportPreparation).toHaveBeenCalledTimes(1);
    expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1',{
      mode,...(mode==='similar'?{source_id:'chosen'}:{}),output_id:'W1',expected_revision:5,preview_sha256:'picked',
      selected:['purpose'],initialize:true,confirm_replace:false,
    });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(authoring.liveReportAction).not.toHaveBeenCalled();
    if (!preparing) expect(screen.getByText('Changes not saved to Word')).toBeTruthy();
    if (preparing) {
      expect(await openReadOnly()).toMatchObject({expected_revision:6,output_id:'W2'});
      expect(authoring.liveReportAction).not.toHaveBeenCalled();
    } else {
      fireEvent.click(screen.getByRole('button',{name:'Preview retained draft'}));
      await waitFor(()=>expect(authoring.liveReportAction).toHaveBeenCalledExactlyOnceWith('P1','preview',6,'W2'));
      expect(previewReport).not.toHaveBeenCalled();
    }
  } finally {native.mockRestore();}
});

it('preserves the report on picker cancellation and failed staging, and blocks dirty edits',async()=>{
  const picked=pickedReport(retained,true);
  vi.mocked(authoring.pickReportSource).mockResolvedValueOnce(null).mockResolvedValue(picked);
  vi.mocked(authoring.applyReportPreparation).mockRejectedValue(new Error('The report changed outside ConnLab.'));
  purposeChapter('Current text');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Current text');
  importTemplate();
  await waitFor(()=>expect(screen.getByRole('button',{name:'Import Word template…'})).toHaveProperty('disabled',false));
  expect(authoring.applyReportPreparation).not.toHaveBeenCalled();
  importTemplate();
  await screen.findByText(/The report changed outside ConnLab/);
  expect(authoring.pickReportSource).toHaveBeenLastCalledWith('P1',4);
  fireEvent.change(screen.getByDisplayValue('Current text'),{target:{value:'Manual edit'}});
  expect(screen.getByRole('button',{name:'Import Word template…'})).toHaveProperty('disabled',true);
});

it('restores the previous report from Version history after importing a template',async()=>{
  const picked=pickedReport(retained,true);
  const versions=[{output_id:'W1',reason:'Previous report',created_at:'2026-12-01',sha256:'abc'}];
  vi.mocked(authoring.pickReportSource).mockResolvedValue(picked);
  vi.mocked(authoring.applyReportPreparation).mockResolvedValue({...picked.state,revision:6,live:stagedReport().live,
    outputs:[...retained.outputs,{...retained.outputs[0],output_id:'W2'}]});
  vi.mocked(authoring.liveReportAction).mockResolvedValueOnce({...retained,revision:7,live:{...live,versions},
    outputs:[{...retained.outputs[0],output_id:'W2'}]}).mockResolvedValue({...retained,revision:8});
  vi.mocked(getReportChapters).mockImplementation(async (_,id)=>({chapters:[{id:'purpose',number:1,title:'1. Purpose',
    blocks:[{id:'p',kind:'paragraph',editable:true,text:id==='W2'?'Imported wording':'Manual wording'}]}]}) as never);
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Manual wording');
  importTemplate();
  await screen.findByDisplayValue('Imported wording');
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  fireEvent.click((await replacement()).getByRole('button',{name:replaceLabel}));
  await waitFor(()=>expect(screen.queryByText('Changes not saved to Word')).toBeNull());
  fireEvent.click(await screen.findByLabelText('More tools'));
  fireEvent.click(screen.getByRole('button',{name:'Version history'}));
  const confirm=vi.spyOn(window,'confirm').mockReturnValue(true);
  try {
    fireEvent.click(await screen.findByRole('button',{name:'Restore…'}));
    await screen.findByDisplayValue('Manual wording');
    expect(authoring.liveReportAction).toHaveBeenLastCalledWith('P1','restore',7,'W1');
  } finally {confirm.mockRestore();}
});

it('uses the latest collision check after keeping typed edits and refuses a stale replacement',async()=>{
  const state=preparingReport(),hash='b'.repeat(64);
  vi.mocked(authoring.syncLiveReport).mockResolvedValue(state);
  vi.mocked(authoring.getLiveStatus).mockResolvedValue({revision:4,status:'preparing',can_create:true,
    creation_replace_sha256:hash,message:'A report appeared.'});
  vi.mocked(saveWordChapter).mockResolvedValue({...state,revision:5,live:{...state.live!,creation_replace_sha256:hash}});
  vi.mocked(authoring.liveReportAction).mockRejectedValue(new Error('Check the changed report again.'));
  purposeChapter('Original');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.change(await screen.findByDisplayValue('Original'),{target:{value:'Retain my edit'}});
  fireEvent.focus(window);
  await screen.findByText('A report appeared.');
  expect(screen.getByDisplayValue('Retain my edit')).toBeTruthy();
  purposeChapter('Retain my edit');
  fireEvent.click(screen.getByRole('button',{name:'Create report'}));
  fireEvent.click((await replacement()).getByRole('button',{name:replaceLabel}));
  await screen.findByText('Check the changed report again.');
  expect(authoring.liveReportAction).toHaveBeenCalledExactlyOnceWith('P1','create',5,undefined,undefined,hash);
  expect(screen.getByDisplayValue('Retain my edit')).toBeTruthy();
});

it('offers confirmation when a same-name file appears before the page refreshes',async()=>{
  const state=preparingReport(),hash='e'.repeat(64);
  const collision={...state,live:{...state.live!,creation_replace_sha256:hash}};
  vi.mocked(authoring.syncLiveReport).mockResolvedValueOnce(state).mockResolvedValue(collision);
  vi.mocked(saveReport).mockRejectedValueOnce(new api.ApiRequestError('Confirm the existing report.',409,null));
  vi.mocked(authoring.liveReportAction).mockResolvedValueOnce(retained);
  purposeChapter('Original');
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Original');
  fireEvent.click(screen.getByRole('button',{name:'Create report'}));
  const dialog=await replacement();
  expect(saveReport).toHaveBeenCalledOnce();
  expect(authoring.liveReportAction).not.toHaveBeenCalled();
  fireEvent.click(dialog.getByRole('button',{name:replaceLabel}));
  await waitFor(()=>expect(authoring.liveReportAction).toHaveBeenLastCalledWith('P1','create',4,undefined,undefined,hash));
});

it.each(['','changed'])('confirms a same-name creation once against the exact file and project review %s',async review=>{
  const state=preparingReport(),hash='a'.repeat(64);
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...state,live:{...state.live!,creation_review:review,creation_replace_sha256:hash}});
  vi.mocked(authoring.liveReportAction).mockResolvedValue(retained);
  purposeChapter('Original');
  const native=vi.spyOn(window,'confirm').mockReturnValue(false);
  try {
    render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
    await screen.findByDisplayValue('Original');
    const create=screen.getByRole('button',{name:'Create report'});
    fireEvent.click(create);
    fireEvent.click((await replacement()).getByRole('button',{name:'Cancel'}));
    expect(authoring.liveReportAction).not.toHaveBeenCalled();
    fireEvent.click(create);
    const dialog=await replacement();
    expect(dialog.getByText(state.live!.file_name)).toBeTruthy();
    if (review) expect(dialog.getByText(/Project details or the template changed/)).toBeTruthy();
    fireEvent.click(dialog.getByRole('button',{name:'Preview in Word'}));
    await waitFor(()=>expect(dialog.getByRole('button',{name:replaceLabel})).toHaveProperty('disabled',false));
    expect(authoring.liveReportAction).toHaveBeenCalledExactlyOnceWith('P1','preview',4,'W1');
    fireEvent.click(dialog.getByRole('button',{name:replaceLabel}));
    await waitFor(()=>expect(authoring.liveReportAction).toHaveBeenLastCalledWith('P1','create',4,undefined,review,hash));
    expect(native).not.toHaveBeenCalled();
  } finally { native.mockRestore(); }
});

it('ignores a late picker response after leaving the report and prevents duplicate requests',async()=>{
  let finish!:(value:ReturnType<typeof pickedReport>)=>void;
  const pending=new Promise<ReturnType<typeof pickedReport>>(resolve=>{finish=resolve;});
  vi.mocked(authoring.pickReportSource).mockReturnValue(pending);
  purposeChapter('Original');
  const page=render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  await screen.findByDisplayValue('Original');
  importTemplate();
  importTemplate();
  expect(authoring.pickReportSource).toHaveBeenCalledTimes(1);
  page.unmount();
  finish(pickedReport(retained,false));
  await pending;
  expect(authoring.applyReportPreparation).not.toHaveBeenCalled();
});


it('adds an editable Chapter 8 row and creates the selected version without an extra dialog', async () => {
  const firstName = 'DL-001 Connector Qualification Report_Rev_A.docx';
  const chosenName = 'DL-001 Connector Qualification Report_Rev_C.docx';
  const state = {...retained, live:{...live,file_name:firstName}};
  const after = {...state,revision:5,live:{...state.live,file_name:chosenName,versions:[
    {output_id:'W1',file_name:firstName,created_at:'2025-08-31',reason:'Existing project report',sha256:'a'.repeat(64),can_restore:false},
  ]}, outputs:[...state.outputs,{...state.outputs[0],output_id:'W2',file_name:chosenName}]};
  const existing = ['A','All','Original Release','31/Aug/2025'];
  const changes = 'Add the Dust test item and result of Group F';
  const values = [['RevisionLevel','AffectedPages','Description','RevisionDate'],existing];
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue(state);
  vi.mocked(getReportChapters).mockImplementation(async (_project, output_id, revision) => ({
    output_id, revision, chapters:[{id:'revision-record',number:8,title:'8. REVISION RECORD',blocks:[
      {id:'table',kind:'table',editable:true,rows:revision===4 ? values : [...values,['C','All',changes,'18/Dec/2025']],
        layout:[],editable_cells:[]},
      {id:'end',kind:'paragraph',editable:false,text:'*** End of Report ***'},
    ]}],
  }));
  vi.mocked(authoring.previewReportRevision).mockImplementation(async (_id,request) => {
    const level = request.revision_level ?? 'B';
    return {
      preview_sha256:'reviewed-'+level,current_level:'A',next_level:level,source_file_name:firstName,
      target_file_name:firstName.replace('_A.docx','_'+level+'.docx'),
      customer_file_name:'DL-001-CR Connector Qualification Report_Rev_'+level+'.docx',dates_tested:'25/Jun/2025-25/Aug/2025',
    };
  });
  vi.mocked(authoring.createReportRevision).mockRejectedValueOnce(new Error('A file with the new revision name already exists.'))
    .mockResolvedValueOnce(after);

  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  const add = await screen.findByRole('button',{name:'Add revision'});
  const table = screen.getByRole('table',{name:'Revision record'});
  expect(within(table).getByRole('row',{name:/A Original Release/})).toBeTruthy();
  expect(screen.queryByText('*** End of Report ***')).toBeNull();
  expect(screen.getByRole('button',{name:'Save report'})).toBeTruthy();
  fireEvent.click(add);
  let row = within(screen.getByRole('row',{name:'New revision'}));
  expect(screen.getByRole('button',{name:'Add revision'})).toHaveProperty('disabled',true);
  await waitFor(() => expect(row.getByLabelText('Version')).toHaveProperty('value','B'));
  expect((row.getByLabelText('Release date') as HTMLInputElement).value).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  expect(screen.queryByRole('dialog',{name:'Create report revision'})).toBeNull();
  expect(screen.queryByLabelText('Affected pages')).toBeNull();
  expect(screen.queryByLabelText('Dates tested')).toBeNull();
  fireEvent.click(row.getByRole('button',{name:'Remove new revision'}));
  expect(screen.queryByRole('row',{name:'New revision'})).toBeNull();
  expect(vi.mocked(authoring.createReportRevision)).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole('button',{name:'Add revision'}));
  row = within(screen.getByRole('row',{name:'New revision'}));
  await waitFor(() => expect(row.getByLabelText('Version')).toHaveProperty('value','B'));
  const save = screen.getByRole('button',{name:'Save new version'});
  expect(save).toHaveProperty('disabled',true);
  await waitFor(() => expect(document.activeElement).toBe(row.getByLabelText('Change description')));
  fireEvent.change(row.getByLabelText('Release date'),{target:{value:'2025-12-18'}});
  fireEvent.change(row.getByLabelText('Change description'),{target:{value:changes}});
  fireEvent.change(row.getByLabelText('Version'),{target:{value:'ß'}});
  expect(save).toHaveProperty('disabled',true);
  fireEvent.change(row.getByLabelText('Version'),{target:{value:'c'}});
  vi.mocked(authoring.getLiveStatus).mockClear();
  fireEvent.focus(window);
  expect(vi.mocked(authoring.getLiveStatus)).not.toHaveBeenCalled();
  expect(screen.getByLabelText('Report section')).toHaveProperty('disabled',true);
  fireEvent.click(save);
  expect((await screen.findByRole('alert')).textContent).toBe('A file with the new revision name already exists.');
  expect(row.getByLabelText('Change description')).toHaveProperty('value',changes);
  fireEvent.click(save);
  expect(await screen.findByText(chosenName)).toBeTruthy();
  expect(vi.mocked(authoring.previewReportRevision)).toHaveBeenLastCalledWith('P1',{expected_revision:4,output_id:'W1',revision_level:'C'});
  expect(vi.mocked(authoring.createReportRevision)).toHaveBeenLastCalledWith('P1',{
    expected_revision:4,output_id:'W1',revision_level:'C',preview_sha256:'reviewed-C',affected_pages:'All',
    revision_date:'2025-12-18',description:changes,
  });
  expect(await screen.findByRole('row',{name:/C Add the Dust test/})).toBeTruthy();
  expect((screen.getByLabelText('Report section') as HTMLSelectElement).value).toBe('revision-record');
  await openReportTool('Version history');
  const history = within(await screen.findByRole('dialog',{name:'Version history'}));
  expect(history.getByText(firstName)).toBeTruthy();
  expect(history.getByRole('button',{name:'View in Word'})).toBeTruthy();
  expect(history.queryByRole('button',{name:'Restore…'})).toBeNull();
});


it('confirms archival of the current saved row and keeps all other saved rows protected', async () => {
  const a = 'DL-001 Qualification Report_Rev_A.docx';
  const b = 'DL-001 Qualification Report_Rev_B.docx';
  const c = 'DL-001 Qualification Report_Rev_C.docx';
  const state = {...retained, live: {...live, file_name:c}, outputs:[{...retained.outputs[0], file_name:c}]};
  const restored = {...state, revision:5, live:{...live, file_name:b},
    outputs:[{...retained.outputs[0], output_id:'W2', file_name:b}]};
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue(state);
  vi.mocked(getReportChapters).mockImplementation(async (_project, output_id, revision) => ({
    output_id, revision, chapters:[{id:'revision-record', number:8, title:'8. REVISION RECORD',
      archive_revision:revision===4 ? {table_id:'table',row_index:3,revision_level:'C'} : undefined,
      blocks:[{id:'table',kind:'table',editable:false,layout:[],editable_cells:[],
        rows:[['RevisionLevel','AffectedPages','Description','RevisionDate'],
          ['A','All','Original Release','31/Aug/2025'],['B','All','Earlier change','08/Dec/2025'],
          ...(revision===4 ? [['C','All','Mistaken change','09/Dec/2025']] : [])]}]}],
  }));
  vi.mocked(authoring.previewReportRevisionArchive).mockResolvedValue({
    preview_sha256:'archive-token', revision_level:'C', prior_level:'B', prior_file_name:b, files:[c],
  });
  vi.mocked(authoring.archiveReportRevision).mockResolvedValue(restored);
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  const remove = await screen.findByRole('button',{name:'Remove revision C'});
  expect(screen.queryByRole('button',{name:'Remove revision A'})).toBeNull();
  expect(screen.getByRole('button',{name:'Remove revision B'})).toHaveProperty('disabled',true);
  fireEvent.click(remove);
  const dialog = await screen.findByRole('dialog',{name:'Archive revision C?'});
  expect(within(dialog).getByText(b)).toBeTruthy();
  expect(within(dialog).getByText(c)).toBeTruthy();
  expect(within(dialog).queryByText(a)).toBeNull();
  fireEvent.click(within(dialog).getByRole('button',{name:'Cancel'}));
  expect(authoring.archiveReportRevision).not.toHaveBeenCalled();
  expect(screen.getByRole('button',{name:'Remove revision C'})).toBeTruthy();

  fireEvent.click(screen.getByRole('button',{name:'Remove revision C'}));
  fireEvent.click(await screen.findByRole('button',{name:'Archive and switch back'}));
  await waitFor(() => expect(authoring.archiveReportRevision).toHaveBeenCalledWith('P1',{
    expected_revision:4,output_id:'W1',revision_level:'C',preview_sha256:'archive-token',
  }));
  expect(await screen.findByText(b)).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Remove revision C'})).toBeNull();
});


it.each([
  {draft: 'an empty row', draftRow: ['', '', '', '']},
  {draft: 'a draft placeholder', draftRow: ['A', 'All', 'Initial draft - not released', '']},
])('prefills $draft in the unpublished A record and writes it only on Save report', async ({draftRow}) => {
  const file = 'DL-001 Connector Qualification Report_Rev_A.docx';
  const state = {...retained,live:{...live,file_name:file}};
  const changed = {...state,revision:5,outputs:[...state.outputs,{...state.outputs[0],output_id:'W2',file_name:file}]};
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue(state);
  vi.mocked(getReportChapters).mockImplementation(async (_id, output_id, revision) => ({
    output_id, revision, chapters:[{id:'revision-record',number:8,title:'8. REVISION RECORD',
      cover_date:'2026-12-01', initial_revision:{table_id:'revisions',row_index:1,
        description:revision===4 ? 'Original Release' : 'Reviewed original release',
        release_date:revision===4 ? '2026-12-01' : '2026-12-03'},
      blocks:[{id:'revisions',kind:'table',editable:false,layout:[],editable_cells:[],
        rows:[['RevisionLevel','AffectedPages','Description','RevisionDate'],revision===4
          ? draftRow : ['A','All','Reviewed original release','03/Dec/2026']]}]}],
  }));
  vi.mocked(saveReport).mockImplementationOnce(savedReport(changed));

  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  const initial = within(await screen.findByRole('row',{name:'Initial revision'}));
  expect(screen.queryByRole('button',{name:'Edit initial record'})).toBeNull();
  expect(screen.getByRole('button',{name:'Add revision'})).toHaveProperty('disabled',true);
  expect(initial.getByText('A')).toBeTruthy();
  expect(initial.queryByRole('textbox',{name:'Version'})).toBeNull();
  expect(initial.getByLabelText('Change description')).toHaveProperty('value','Original Release');
  expect(initial.getByLabelText('Release date')).toHaveProperty('value','2026-12-01');
  expect(saveReport).not.toHaveBeenCalled();
  expect(await openReadOnly()).toMatchObject({chapters:[{kind:'revision',request:{
    mode:'initial',description:'Original Release',revision_date:'2026-12-01'}}]});
  closePreview();
  vi.mocked(previewReport).mockClear();
  fireEvent.change(initial.getByLabelText('Release date'),{target:{value:'2026-12-03'}});
  fireEvent.click(screen.getByRole('button',{name:/Use report date/}));
  expect(initial.getByLabelText('Release date')).toHaveProperty('value','2026-12-01');
  fireEvent.click(screen.getByRole('button',{name:'Undo row'}));
  expect(initial.getByLabelText('Change description')).toHaveProperty('value',draftRow[2]);
  expect(initial.getByLabelText('Release date')).toHaveProperty('value','');
  expect(vi.mocked(authoring.saveInitialReportRevision)).not.toHaveBeenCalled();
  expect(screen.getByRole('button',{name:'Add revision'})).toHaveProperty('disabled',false);
  fireEvent.change(initial.getByLabelText('Change description'),{target:{value:'Reviewed original release'}});
  fireEvent.change(initial.getByLabelText('Release date'),{target:{value:'2026-12-03'}});
  expect(await openReadOnly()).toMatchObject({chapters:[{kind:'revision',request:{mode:'initial',
    expected_revision:4,output_id:'W1',description:'Reviewed original release',revision_date:'2026-12-03'}}]});
  expect(previewReport).toHaveBeenCalledOnce();
  expect(authoring.saveInitialReportRevision).not.toHaveBeenCalled();
  closePreview();
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  await screen.findByText('Report saved.');
  const savedInitial = within(await screen.findByRole('row',{name:'Initial revision'}));
  expect(savedInitial.getByLabelText('Change description')).toHaveProperty('value','Reviewed original release');
  expect(savedInitial.getByLabelText('Release date')).toHaveProperty('value','2026-12-03');
  expect(screen.queryByRole('button',{name:'Edit initial record'})).toBeNull();
  expect(screen.getByRole('button',{name:'Add revision'})).toHaveProperty('disabled',false);
  expect(screen.queryByText('Unsaved changes')).toBeNull();
  expect(vi.mocked(saveReport).mock.calls[0][1].chapters).toMatchObject([{kind:'revision',request:{
    expected_revision:4,output_id:'W1',description:'Reviewed original release',revision_date:'2026-12-03',
  }}]);
  expect(vi.mocked(authoring.createReportRevision)).not.toHaveBeenCalled();
  expect(screen.getByLabelText('Report section')).toHaveProperty('value','revision-record');
});


it('downloads a named Draft from More tools using the current report without changing a revision', async () => {
  purposeChapter('Draft content');
  const fileName = 'DL-001 Connector Qualification Report_Rev_A_Draft.docx';
  vi.mocked(authoring.downloadReportDraft).mockResolvedValue({blob: new Blob(['watermarked']), fileName});
  const createUrl = vi.fn(() => 'blob:draft');
  const revokeUrl = vi.fn();
  vi.stubGlobal('URL', Object.assign(class extends URL {}, {createObjectURL:createUrl, revokeObjectURL:revokeUrl}));
  const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    expect(this.download).toBe(fileName);
  });
  try {
    render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
    await screen.findByDisplayValue('Draft content');
    await openReportTool('Download Draft');
    await waitFor(() => expect(download).toHaveBeenCalledTimes(1));
    expect(authoring.downloadReportDraft).toHaveBeenCalledWith('P1', {expected_revision:4,output_id:'W1'});
    expect(authoring.saveInitialReportRevision).not.toHaveBeenCalled();
    expect(authoring.createReportRevision).not.toHaveBeenCalled();
  } finally {
    download.mockRestore();
    vi.unstubAllGlobals();
  }
});


it('requests only sample changes when comparing Chapter 3 with Basic Information', async () => {
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,chapters:[
    {id:'samples',number:3,title:'3. Sample description',blocks:[]},
  ]});
  vi.mocked(authoring.previewReportPreparation).mockResolvedValue({source_name:'Internal.docx',preview_sha256:'samples',
    warnings:[],changes:[{id:'sample.1.1',label:'Part number',current:'old',proposed:'new',default:false}]});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  expect(screen.queryByRole('button',{name:'Compare with Basic Information'})).toBeNull();
  fireEvent.click(await screen.findByRole('button',{name:'1 difference'}));
  const request={mode:'update',output_id:'W1',expected_revision:4,scope:'samples'};
  expect(authoring.previewReportPreparation).toHaveBeenCalledWith('P1',request);
  const dialog = within(await screen.findByRole('dialog',{name:'Compare sample information'}));
  const apply=dialog.getByRole('button',{name:'Apply selected changes'});
  expect(apply).toHaveProperty('disabled',true);
  fireEvent.click(dialog.getByRole('checkbox',{name:'Part number'}));
  fireEvent.click(apply);
  await waitFor(() => expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1',{
    ...request, selected:['sample.1.1'],preview_sha256:'samples',
  }));
});

it('keeps Preview Word available when setting sample column width in a contextual menu', async () => {
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,chapters:[{
    id:'samples',number:3,title:'3. Sample description',blocks:[{
      id:'parts',kind:'table',editable:true,rows:[['Description','Part #'],['Header','H1']],
      layout:[],editable_cells:[[true,true],[true,true]],sample_grid:{row_ids:['r1'],columns:[
        {id:'d',label:'Description',width:null,role:'description',hidden:false},
        {id:'p',label:'Part #',width:null,role:'part',hidden:false},
      ]},
    }],
  }]});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  const heading=await screen.findByRole('button',{name:'Edit Description column'});
  const preview=screen.getByRole('button',{name:'Preview Word'});
  expect(preview).toHaveProperty('disabled',false);
  fireEvent.contextMenu(heading);
  fireEvent.click(screen.getByRole('menuitem',{name:'Column width…'}));
  fireEvent.change(screen.getByLabelText('Width (mm)'),{target:{value:'31'}});
  fireEvent.click(screen.getByRole('button',{name:'Apply'}));
  expect(preview).toHaveProperty('disabled',false);
  expect(screen.getByRole('button',{name:'Save report'})).toHaveProperty('disabled',false);
});

function purposeOutline() {
  const chapter:ReportChapter = {
    id:'goal',title:'1. Purpose',number:1,blocks:[{id:'a',kind:'paragraph',editable:true,text:'Saved words.'}],
    wording:{origin:'manual',scenario:'qualification',templates:[{id:'q',chapter:1,scenario:'qualification',
      name:'Qualification',text:'Test {{product}} to {{specification}}.'}],values:{product:'Example'},draft_values:{product:'Example'}},
  };
  const rows=[['Item','Manufacturer','ID Number','Last Cal.','Cal. Due'],['Gauge','Maker','DG-Q-0148','','']];
  vi.mocked(getReportChapters).mockResolvedValue({revision:4,output_id:'W1',chapters:[
    {id:'head',number:0,title:'0. Header',blocks:[]},chapter,
    {id:'eq',number:7,title:'7. EQUIPMENTS',blocks:[{id:'equipment-table',kind:'table',editable:true,rows,
      layout:rows.map(row=>row.map(()=>({span:1}))),editable_cells:rows.map(row=>row.map(()=>true))}]},
    {id:'extra',number:null,title:'Appendix B',blocks:[{id:'z',kind:'paragraph',editable:true,text:'Appendix wording.'}]},
  ]});
  sessionStorage.clear();
  vi.mocked(saveWordChapter).mockReset();
}

it.each(['current','preparing'] as const)('keeps inline Purpose through chapter, picker and route changes without saving %s',async status=>{
  purposeOutline();
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({...retained,live:{...live,status}});
  const page=()=>render(<StrictMode><ReportWorkspace projectId="P1" onBack={vi.fn()}/></StrictMode>);
  let view=page();
  const chapter=()=>screen.findByRole('button',{name:'1. Purpose'});
  fireEvent.click(await chapter());
  const search=screen.getByRole('searchbox',{name:'Search templates'});
  fireEvent.change(search,{target:{value:'qual'}});
  fireEvent.change(screen.getByLabelText('Specification'),{target:{value:'GS-123'}});
  fireEvent.change(screen.getByRole('textbox',{name:'Purpose'}),{target:{value:'Do not lose this.'}});
  const appendix=screen.getByRole('button',{name:'Appendix B'});
  expect(appendix.matches(':disabled')).toBe(false);
  fireEvent.click(appendix);
  expect(await screen.findByRole('region',{name:'Appendix B content'})).toBeTruthy();
  expect(screen.getByRole('button',{name:status==='current'?'Save report':'Create report'}).matches(':disabled')).toBe(false);
  if (status==='current') expect(screen.getByRole('button',{name:'Review for release…'}).matches(':disabled')).toBe(true);
  fireEvent.change(screen.getByLabelText('Report section'),{target:{value:'head'}});
  expect(screen.getByLabelText('Report section')).toHaveProperty('value','head');
  fireEvent.click(await chapter());
  expect(screen.getByLabelText('Purpose')).toHaveProperty('value','Do not lose this.');
  view.unmount();
  view=page();
  expect(await screen.findByLabelText('Purpose')).toHaveProperty('value','Do not lose this.');
  expect(screen.getByLabelText('Search templates')).toHaveProperty('value','qual');
  expect(screen.getByLabelText('Specification')).toHaveProperty('value','GS-123');
  expect(saveWordChapter).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Discard edits'}));
  view.unmount();
  page();
  expect(await screen.findByLabelText('Purpose')).toHaveProperty('value','Saved words.');
  expect(screen.getByLabelText('Specification')).toHaveProperty('value','');
  sessionStorage.clear();
});

it('keeps a parked Purpose from a different Word revision until explicit discard',async()=>{
  purposeOutline();
  const view=render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.click(await screen.findByRole('button',{name:'1. Purpose'}));
  fireEvent.change(screen.getByLabelText('Purpose'),{target:{value:'Earlier text.'}});
  fireEvent.click(screen.getByRole('button',{name:'0. Header'}));
  view.unmount();
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({...retained,revision:8});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  const discard = await screen.findByRole('button',{name:'Discard earlier edits…'});
  expect(screen.queryByRole('button',{name:'Export earlier edits'})).toBeNull();
  const confirm = vi.spyOn(window,'confirm').mockReturnValue(false);
  try {
    fireEvent.click(discard);
    expect(confirm).toHaveBeenCalledWith('Discard these earlier edits?');
    expect(screen.getByRole('button',{name:'Discard earlier edits…'})).toBe(discard);
  } finally { confirm.mockRestore(); }
  fireEvent.click(await screen.findByRole('button',{name:'1. Purpose'}));
  expect(screen.getByLabelText('Purpose')).toHaveProperty('value','Saved words.');
  expect(saveWordChapter).not.toHaveBeenCalled();
  await waitFor(()=>expect(screen.queryByText('Reading report sources…')).toBeNull());
  sessionStorage.clear();
});

it.each(['unchanged','superseded'])('reconciles a missing save response before a new write (%s)',async state=>{
  purposeOutline();
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.click(await screen.findByRole('button',{name:'1. Purpose'}));
  fireEvent.change(screen.getByLabelText('Purpose'),{target:{value:'Keep current text.'}});
  vi.mocked(saveReport).mockRejectedValueOnce(new TypeError('Network error'))
    .mockRejectedValueOnce(new api.ApiRequestError('No receipt.',409,
      state==='unchanged'?{code:'report_receipt_missing'}:null));
  const save=()=>screen.getByRole('button',{name:'Save report'}) as HTMLButtonElement;
  fireEvent.click(save());
  fireEvent.click(await screen.findByRole('button',{name:'Check receipt'}));
  await screen.findByText(state==='unchanged'?/No save receipt was found/:/Reopen the report/);
  expect(vi.mocked(saveReport).mock.calls[1][1]).toEqual({...vi.mocked(saveReport).mock.calls[0][1],receipt_only:true});
  expect(saveReport).toHaveBeenCalledTimes(2);
  expect(screen.getByLabelText('Purpose')).toHaveProperty('value','Keep current text.');
  expect(save().disabled).toBe(state!=='unchanged');
  if (state==='unchanged') {
    fireEvent.click(save());
    await waitFor(()=>expect(saveReport).toHaveBeenCalledTimes(3));
    expect(vi.mocked(saveReport).mock.calls[2][1].request_id).not.toBe(vi.mocked(saveReport).mock.calls[0][1].request_id);
  }
});

it('checks only the installed receipt with the original id even after the live status poll sees an external change',async()=>{
  purposeOutline();
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.click(await screen.findByRole('button',{name:'1. Purpose'}));
  fireEvent.change(screen.getByLabelText('Purpose'),{target:{value:'Keep this purpose.'}});
  vi.mocked(saveReport).mockRejectedValueOnce(new api.ApiRequestError('Transaction interrupted.',409,{code:'report_receipt_pending'}));
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  const check=await screen.findByRole('button',{name:'Check receipt'});
  const original=vi.mocked(saveReport).mock.calls[0][1];
  vi.mocked(authoring.getLiveStatus).mockResolvedValueOnce({revision:4,status:'changed',message:'External change.'});
  fireEvent.focus(window);
  await waitFor(()=>expect((screen.getByRole('button',{name:'Save report'}) as HTMLButtonElement).disabled).toBe(true));
  const respond=vi.mocked(saveReport).getMockImplementation()!;
  vi.mocked(saveReport).mockImplementationOnce(async(...args)=>({...await respond(...args),replayed:true}));
  fireEvent.click(check);
  await waitFor(()=>expect(vi.mocked(saveReport).mock.calls[1]?.[1]).toEqual({...original,receipt_only:true}));
  await waitFor(()=>expect(screen.getByLabelText('Purpose')).toHaveProperty('value','Saved words.'));
});

it('keeps the active wording after a failed save and clears it only on successful retry',async()=>{
  purposeOutline();
  const page=()=>render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  const view=page();
  fireEvent.click(await screen.findByRole('button',{name:'1. Purpose'}));
  fireEvent.change(screen.getByLabelText('Purpose'),{target:{value:'Corrected scope.'}});
  vi.mocked(saveReport).mockRejectedValueOnce(new api.ApiRequestError('Word is occupied.',409,null));
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  await screen.findByText('Word is occupied.');
  fireEvent.click(screen.getByRole('button',{name:'0. Header'}));
  fireEvent.click(screen.getByRole('button',{name:'1. Purpose'}));
  expect(screen.getByLabelText('Purpose')).toHaveProperty('value','Corrected scope.');
  expect(saveReport).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  await waitFor(()=>expect(screen.getByLabelText('Purpose')).toHaveProperty('value','Saved words.'));
  expect(saveReport).toHaveBeenCalledTimes(2);
  view.unmount();
  page();
  expect(await screen.findByLabelText('Purpose')).toHaveProperty('value','Saved words.');
  await waitFor(()=>expect(screen.queryByText('Reading report sources…')).toBeNull());
  sessionStorage.clear();
});

it('protects the active Purpose when no local snapshot could be retained',async()=>{
  purposeOutline();
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.click(await screen.findByRole('button',{name:'1. Purpose'}));
  const save=vi.spyOn(Storage.prototype,'setItem').mockImplementation(()=>{throw new Error('Full');});
  try {
    fireEvent.change(screen.getByLabelText('Purpose'),{target:{value:'Unsaved text.'}});
    expect(await screen.findByText(/cannot retain edits/)).toBeTruthy();
    expect(screen.getByRole('button',{name:'Retry draft storage'})).toBeTruthy();
    expect(screen.getByLabelText('Purpose')).toHaveProperty('value','Unsaved text.');
    expect(saveWordChapter).not.toHaveBeenCalled();
  } finally {save.mockRestore();}
  await waitFor(()=>expect(screen.queryByText('Reading report sources…')).toBeNull());
});

it('allows inspecting retained equipment with a parked Purpose without unlocking Word replacement',async()=>{
  purposeOutline();
  const workspace=()=>render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  const view=workspace();
  fireEvent.click(await screen.findByRole('button',{name:'7. Equipment'}));
  fireEvent.click(await screen.findByRole('button',{name:/Add equipment/i}));
  fireEvent.change(document.activeElement!,{target:{value:'DG-Q-0286'}});
  const canImport=()=>!screen.getByRole('button',{name:'Import Word template…'}).matches(':disabled');
  expect(canImport()).toBe(true);
  view.unmount();
  runtimeLocalStorage.setItem('report-section:P1:base','goal');
  workspace();
  fireEvent.change(await screen.findByLabelText('Purpose'),{target:{value:'Check both drafts.'}});
  fireEvent.click(screen.getByRole('button',{name:'7. Equipment'}));
  expect(await screen.findByDisplayValue('DG-Q-0286')).toBeTruthy();
  expect(await openReadOnly()).toMatchObject({chapters:[
    {kind:'chapter',request:{chapter_id:'goal',edits:[{id:'a',text:'Check both drafts.'}]}},
    {kind:'equipment',request:{report_ids:['DG-Q-0148','DG-Q-0286']}},
  ]});
  expect(previewReport).toHaveBeenCalledOnce();
  expect(authoring.updateWorkingCopyEquipment).not.toHaveBeenCalled();
  closePreview();
  expect(canImport()).toBe(false);
  fireEvent.click(screen.getByRole('button',{name:'1. Purpose'}));
  expect(screen.getByLabelText('Purpose')).toHaveProperty('value','Check both drafts.');
  expect(saveWordChapter).not.toHaveBeenCalled();
  await waitFor(()=>expect(screen.queryByText('Reading report sources…')).toBeNull());
  sessionStorage.clear();
});

it('resumes each tab’s own prepared Purpose even when another tab edits the same output',async()=>{
  purposeOutline();
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({...retained,live:{...live,status:'preparing'}});
  const mount=async(text?:string)=>{
    const view=render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
    fireEvent.click(await screen.findByRole('button',{name:'1. Purpose'}));
    await waitFor(()=>expect(screen.queryByText('Reading report sources…')).toBeNull());
    if (text) fireEvent.change(screen.getByLabelText('Purpose'),{target:{value:text}});
    return view;
  };
  const snapshot=()=>Object.entries(sessionStorage);
  function useTab(saved:string[][]){
    sessionStorage.clear();
    for (const [key,value] of saved) sessionStorage.setItem(key,value);
  }
  const a=await mount('Project note in A');
  fireEvent.click(screen.getByRole('button',{name:'0. Header'}));
  a.unmount();
  const first=snapshot();
  useTab([]);
  const b=await mount('Other wording from B');
  b.unmount();
  const second=snapshot();
  useTab(first);
  const back=await mount();
  expect(screen.getByLabelText('Purpose')).toHaveProperty('value','Project note in A');
  fireEvent.click(screen.getByRole('button',{name:'Discard edits'}));
  fireEvent.click(screen.getByRole('button',{name:'0. Header'}));
  fireEvent.click(screen.getByRole('button',{name:'1. Purpose'}));
  expect(screen.getByLabelText('Purpose')).toHaveProperty('value','Saved words.');
  back.unmount();
  useTab(second);
  await mount();
  expect(screen.getByLabelText('Purpose')).toHaveProperty('value','Other wording from B');
  expect(saveWordChapter).not.toHaveBeenCalled();
  await waitFor(()=>expect(screen.queryByText('Reading report sources…')).toBeNull());
  sessionStorage.clear();
});

it('retains note and method drafts across navigation and retries both in a single Save report', async()=>{
  function table(id:string,rows:string[][]) {
    return {id,kind:'table' as const,rows,editable:true,editable_cells:rows.map(row=>row.map(()=>true)),notes:[],layout:[]};
  }
  const chapters:ReportChapter[]=[
    {id:'description',number:4,title:'4. Test description',blocks:[
      table('sequence',[['Test Item','Group 1'],['DWV','1'],['Sample size','3']])]},
    {id:'methods',number:5,title:'5. Test methods',blocks:[
      table('m',[['Test Items','Test Method','Condition','Requirement'],['DWV','EIA','DC','10⁶ nA']])]},
    {id:'purpose',number:1,title:'1. Purpose',blocks:[]},
  ];
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,chapters});
  vi.mocked(saveReport).mockRejectedValueOnce(new api.ApiRequestError('The source Word file changed.',409,null));
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button',{name:'Add note'}));
  const edit=(label:string,value:string)=>fireEvent.change(screen.getByLabelText(label),{target:{value}});
  edit('Note','Keep original');
  edit('Report section','methods');
  edit('DWV · Condition','60 s DC');
  edit('Report section','description');
  expect(screen.getByDisplayValue('Keep original')).toBeTruthy();
  edit('Note','Keep original wording');
  fireEvent.click(screen.getByLabelText('More tools'));
  fireEvent.click(screen.getByText('Document review'));
  expect((await screen.findByRole('button',{name:/Inspect original coverage/}) as HTMLButtonElement).disabled).toBe(true);
  edit('Report section','purpose');
  const draft=await openReadOnly();
  expect(draft.chapters).toMatchObject([{kind:'tables',request:{chapters:[{chapter_id:'description'},{chapter_id:'methods'}]}}]);
  expect(previewReport).toHaveBeenCalledOnce();
  closePreview();
  expect(saveReportTables).not.toHaveBeenCalled();
  expect(saveWordChapter).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  expect(await screen.findByText('The source Word file changed.')).toBeTruthy();
  edit('Report section','methods');
  expect(screen.getByDisplayValue('60 s DC')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  await waitFor(()=>expect(saveReport).toHaveBeenCalledTimes(2));
  expect(vi.mocked(saveReport).mock.calls[1][1].chapters[0].request.chapters).toMatchObject([
    {chapter_id:'description',edits:[{notes:[{text:'Keep original wording'}]}]},
    {chapter_id:'methods',edits:[{rows:[['Test Items','Test Method','Condition','Requirement'],['DWV','EIA','60 s DC','10⁶ nA']]}]},
  ]);
});

it('requires an explicit decision on a linked technical note only for the exact customer source', async()=>{
  const {confirmedChoices}=await import('./CustomerContentDialog');
  const inspection={fields:[],samples:[],temperatures:[],decisions:{},source_sha256:'hash',
    linked_table_notes:[{id:'table-note-2',chapter:4,text:'* Cancelled at the sponsor’s request.'}]};
  expect(confirmedChoices(inspection,{'table-note-1':'include'})).toBeNull();
  expect(confirmedChoices(inspection,{'table-note-2':'include'})).toEqual({'table-note-2':'include'});
});

it.each([true,false])('protects the issued output and allows only an authorized successor (%s)',async can_revise=>{
  const current={...retained,live:{...live,protected:true,issued:true,can_revise}};
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue(current);
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'W1',revision:4,chapters:[
    {id:'record',number:8,title:'8. REVISION RECORD',
      initial_revision:{table_id:'table',row_index:1,description:'Original Release',release_date:'2025-08-31'},
      blocks:[{id:'table',kind:'table',editable:true,layout:[],
        rows:[['RevisionLevel','AffectedPages','Description','RevisionDate'],['A','All','Original Release','31/Aug/2025']],editable_cells:[]}]},
  ]});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  const add=await screen.findByRole('button',{name:'Add revision'});
  expect(screen.getByText('Issued · Protected')).toBeTruthy();
  expect(screen.queryByRole('row',{name:'Initial revision'})).toBeNull();
  expect(screen.queryByText(/Not released/i)).toBeNull();
  expect(screen.getByRole('button',{name:'Open report in Word'})).toHaveProperty('disabled',true);
  expect(screen.getByRole('button',{name:'Review for release…'})).toHaveProperty('disabled',true);
  expect(add).toHaveProperty('disabled',!can_revise);
  if (can_revise) {
    vi.mocked(authoring.previewReportRevision).mockRejectedValueOnce(new Error('Revision check requested'));
    fireEvent.click(add);
    expect(await screen.findByText('Revision check requested')).toBeTruthy();
  }
});


it('refreshes release evidence from another window on the same Word revision without replacing unsaved text',async()=>{
  let notify=()=>{};
  vi.stubGlobal('BroadcastChannel',class {
    onmessage?:(event:{data:{tab:string}})=>void;
    constructor(){notify=()=>this.onmessage?.({data:{tab:'other'}});}
    close(){this.onmessage=undefined;}
  });
  const customer={...retained.outputs[0],output_id:'customer-1',file_name:'Customer.docx',
    parent_output_id:'W1',status:'package_checked' as const,
    audit:{passed:true,issues:[],sensitive_terms:[],forbidden_project_ids:[],reviewed_parts:{},disclosure_scope_confirmed:true}};
  vi.mocked(authoring.syncLiveReport).mockResolvedValue({...retained,customer_outputs:[customer]});
  purposeChapter('Current wording');
  const preview={can_save:false,preview_sha256:null,operation:null};
  const read=vi.spyOn(deliveryApi,'getReportDelivery')
    .mockResolvedValueOnce({...preview,issues:[{code:'coverage_incomplete',message:'Group A pending'}]})
    .mockResolvedValue({...preview,issues:[{code:'coverage_incomplete',message:'Step 3 withdrawn'}]});
  try {
    render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
    await screen.findByDisplayValue('Current wording');
    fireEvent.click(screen.getByRole('button',{name:'Review for release…'}));
    await screen.findByText('Group A pending');
    act(()=>notify());
    await screen.findByText('Step 3 withdrawn');
    expect(screen.queryByText('Group A pending')).toBeNull();
    expect(authoring.syncLiveReport).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole('button',{name:'Back to report content'}));
    fireEvent.change(await screen.findByDisplayValue('Current wording'),{target:{value:'My wording'}});
    act(()=>notify());
    expect(screen.getByDisplayValue('My wording')).toBeTruthy();
    expect(screen.getByRole('button',{name:'Save report'})).toHaveProperty('disabled',true);
    expect(screen.getByText(/Results changed in another window/)).toBeTruthy();
  } finally {
    read.mockRestore();
    vi.unstubAllGlobals();
  }
});
