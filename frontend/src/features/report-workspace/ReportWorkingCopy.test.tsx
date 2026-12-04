import * as purpose from '../../api/reportPurpose';
vi.mock('../../api/reportPurpose', async () => ({
  ...await vi.importActual<typeof import('../../api/reportPurpose')>('../../api/reportPurpose'),
  getPurposeDraft:vi.fn(),savePurposeDraft:vi.fn(),
}));
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import {inspectProjectCustomerSource} from '../../api/customerContent';
vi.mock('../../api/customerContent', () => ({inspectProjectCustomerSource:vi.fn()}));
import { getReportChapters, saveWordChapter } from '../../api/reportChapters';
vi.mock('../../api/reportChapters', async () => ({
  ...await vi.importActual<typeof import('../../api/reportChapters')>('../../api/reportChapters'),
  getReportChapters:vi.fn(), saveWordChapter:vi.fn()
}));
import * as api from '../../api/client';
import * as authoring from '../../api/reportAuthoring';
import { ReportWorkspace } from './ReportWorkspace';
import { officialCustomerForHeaderReview } from './reportWorkspaceModel';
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
  findReportCandidates:vi.fn(),retainReportCandidate:vi.fn(),openReportTemplate:vi.fn(), downloadReportArtifact: vi.fn(), getReportAuthoring: vi.fn(), updateWorkingCopyLlcr: vi.fn(), updateWorkingCopyEquipment: vi.fn(),
  adoptCurrentReportWorkingCopy: vi.fn(), generateCustomerReviewCopy: vi.fn(), selectReportBase: vi.fn(), uploadReportSource: vi.fn(),
  openReportOutput: vi.fn(), getReportProjectInformation: vi.fn(), previewReportPreparation: vi.fn(), applyReportPreparation: vi.fn(),
}));

const retained: authoring.ReportAuthoringState = {
  project_id: 'P1', revision: 4, sources: [], mappings: [], base_source_id: 'base',
  context: { dl_number: 'DL-001', matrix_id: 'M1', steps: [] },
  outputs: [{ output_id: 'W1', file_name: 'Reviewed Working.docx', operation: 'select_base', status: 'needs_review',
    issues: [], base_source_id: 'base', download_url: '/working', artifact: { sha256: 'w'.repeat(64) } }],
};

beforeEach(() => {
  localStorage.clear();
  vi.mocked(getReportChapters).mockRejectedValue(new Error("No readable outline in test working copy."));
  vi.clearAllMocks();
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
  const state = {...retained, outputs: [], base_source_id: null, context: {...retained.context, matrix_id: ''}};
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue(state);
  vi.mocked(api.fetchCurrentReport).mockResolvedValue({...await api.fetchCurrentReport('P1'), status: 'missing',
    mode: null, file_name: null, file_sha256: null, file_path: null});
  vi.mocked(api.fetchReportWorkspace).mockResolvedValue({...await api.fetchReportWorkspace('P1'),
    basic_information_status: 'unconfirmed', active_confirmed_matrix_id: null, active_confirmed_matrix_revision: null});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  await screen.findByText('Prototype connector');
  return state;
}

it('creates a reviewed working copy before Basic Information or Matrix confirmation', async () => {
  vi.mocked(authoring.applyReportPreparation).mockResolvedValueOnce({...retained, revision: 6,
    outputs: [{...retained.outputs[0], operation: 'prepare_base',
      evidence: {project_information: {mode: 'standard', template: {file_name: 'Approved template.docx'}}}}]});
  await startWithoutReport();
  expect(screen.getByRole('button',{name:'Standard template'}).getAttribute('aria-pressed')).toBe('true');
  fireEvent.click(screen.getByRole('button', {name: 'Preview'}));
  const review = within(await screen.findByRole('dialog'));
  expect(review.getByText('Check the sample description.')).toBeTruthy();
  expect(review.getByRole('checkbox', {name: 'Prepared by'})).toHaveProperty('checked', false);
  fireEvent.click(review.getByRole('button', {name: 'Create working copy'}));
  await screen.findByText('Reviewed Working.docx');
  expect(screen.getByText('Source: Approved template.docx')).toBeTruthy();
  expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1', {
    mode: 'standard', expected_revision: 4, preview_sha256: 'reviewed', selected: ['dl'],
  });
  expect(api.generateInternalReport).not.toHaveBeenCalled();
});

it('retains a similar report and previews its exact source before applying selected changes', async () => {
  const state = await startWithoutReport();
  const file = new File(['history'], 'Previous.docx');
  Object.defineProperty(file, 'arrayBuffer', {value: async () => new ArrayBuffer(1)});
  const source = {source_id:'reference', role:'layout_reference' as const, file_name:file.name, sha256:'00'.repeat(32),
    download_url:'/source', size_bytes:1, report_dl:'DL-999', created_at:''};
  vi.mocked(authoring.uploadReportSource).mockResolvedValue({...state, revision:5, sources:[source]});
  vi.stubGlobal('crypto', {subtle:{digest:async () => new Uint8Array(32).buffer}});
  try {
    fireEvent.click(screen.getByRole('button',{name:'Similar report'}));
    fireEvent.change(screen.getByLabelText('Similar Word report'), {target:{files:[file]}});
    fireEvent.click(screen.getByRole('button',{name:'Similar report'}));
    expect(screen.getByRole('button',{name:'Preview'})).toHaveProperty('disabled',false);
    fireEvent.click(await screen.findByRole('button', {name:'Preview'}));
    const review = within(await screen.findByRole('dialog'));
    expect(authoring.uploadReportSource).toHaveBeenCalledWith('P1', file, 'layout_reference', 4);
    expect(authoring.previewReportPreparation).toHaveBeenCalledWith('P1', {
      mode:'similar', expected_revision:5, source_id:'reference',
    });
    fireEvent.click(review.getByRole('button', {name:'Cancel'}));
    expect(authoring.applyReportPreparation).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', {name:'Preview'}));
    const reopened = within(await screen.findByRole('dialog'));
    expect(authoring.uploadReportSource).toHaveBeenCalledTimes(1);
    fireEvent.click(reopened.getByRole('checkbox', {name:'Prepared by'}));
    fireEvent.click(reopened.getByRole('button', {name:'Create working copy'}));
    await screen.findByText('Reviewed Working.docx');
    expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1', {
      mode:'similar', expected_revision:5, source_id:'reference', preview_sha256:'reviewed', selected:['dl','prepared'],
    });
  } finally { vi.unstubAllGlobals(); }
});

it('reviews project changes against the selected output and retains the working copy on a stale preview', async () => {
  vi.mocked(authoring.applyReportPreparation).mockRejectedValueOnce(new Error('The Matrix changed. Preview again.'));
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  fireEvent.click(await screen.findByLabelText('Report file actions'));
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
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button', {name:'Compare with Word'}));
  const confirm = await screen.findByRole('button', {name:'Confirm review and keep Word values'});
  vi.mocked(authoring.getReportProjectInformation).mockResolvedValue(info);
  fireEvent.click(confirm);
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1', {
    mode:'update', expected_revision:4, output_id:'W1', preview_sha256:'unchanged', selected:[],
  });
  await waitFor(() => expect(screen.queryByText('Compare with Word')).toBeNull());
});

it('recovers project information independently of the existing report chooser', async () => {
  const info = await authoring.getReportProjectInformation('P1');
  vi.mocked(authoring.getReportProjectInformation).mockRejectedValueOnce(new Error('Information unavailable.'))
    .mockResolvedValue({...info, warnings:['Basic Information is provisional. Confirm it before delivery.', 'Matrix is pending. You can start the report now.']});
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({...retained, outputs:[], base_source_id:null});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  expect(await screen.findByRole('button', {name:'Continue this project’s Word report…'})).toHaveProperty('disabled',false);
  fireEvent.click(screen.getByRole('button',{name:'Standard template'}));
  fireEvent.click(await screen.findByRole('button', {name:'Retry project information'}));
  await screen.findByText('Prototype connector');
  expect(screen.getByText('Basic Information is provisional. Confirm it before delivery.')).toBeTruthy();
  expect(screen.getByText('Matrix is pending. You can start the report now.')).toBeTruthy();
});

it('opens the displayed Word working copy by its output ID', async () => {
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({ ...retained, outputs: [
    ...retained.outputs, { ...retained.outputs[0], output_id: 'W2', file_name: 'Latest Working.docx' },
  ] });
  vi.mocked(authoring.openReportOutput).mockResolvedValue({ status: 'opened' });
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);

  const open = await screen.findByRole('button', { name: 'Open working copy in Word' });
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
  const button = await screen.findByRole('button', { name: 'Continue this project’s Word report…', description });
  expect(screen.getByText(description)).toBeTruthy();
  expect(button.matches(':disabled')).toBe(disabled);
  expect(authoring.uploadReportSource).not.toHaveBeenCalled();
});

it('puts creation before the Word chooser and its LTR when the project has no report', async () => {
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({ ...retained, outputs: [], base_source_id: null });
  vi.mocked(api.fetchCurrentReport).mockResolvedValue({ ...(await api.fetchCurrentReport('P1')), status: 'missing',
    mode: null, file_name: null, file_sha256: null, file_path: null });
  vi.mocked(api.previewInternalReportGeneration).mockResolvedValue({project_id:'P1',mode:'official',status:'ready',preview_token:'read-only',
    requires_confirmation:false,target_path:'isolated/First Word.docx',current_path:null,blockers:[]});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  const create = await screen.findByRole('button',{name:'Standard template'});
  fireEvent.click(screen.getByRole('button',{name:'Existing report'}));
  const choose = screen.getByRole('button', { name: 'Continue this project’s Word report…', description: 'Expected project LTR: DL-001' });
  expect(create.compareDocumentPosition(choose) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(await screen.findByText('Saves to isolated/First Word.docx')).toBeTruthy();
  expect(api.generateInternalReport).not.toHaveBeenCalled();
  expect(screen.queryByText('Start a report')).toBeNull();
  expect(screen.queryByRole('button', {name:'Generate customer report'})).toBeNull();
  const upload = screen.getByRole('button',{name:'Create customer copy from a finished Word…'});
  const nativePicker = vi.spyOn(screen.getByLabelText('Select Internal Report'),'click');
  fireEvent.click(upload);
  expect(nativePicker).toHaveBeenCalledOnce();
});

it('puts the official file first and continues the displayed file even when the update source snapshot is stale', async () => {
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({ ...retained, outputs: [], base_source_id: null });
  vi.mocked(api.fetchReportUpdateSource).mockResolvedValue({ ...(await api.fetchCurrentReport('P1')), mode: 'download_draft',
    file_name: 'Other draft.docx', file_sha256: 'd'.repeat(64) });
  vi.mocked(authoring.adoptCurrentReportWorkingCopy).mockResolvedValue(retained);
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  const resume = await screen.findByRole('button', { name: 'Continue with Official.docx' });
  const regenerate = screen.getByRole('button', { name: 'Regenerate internal report…' });
  expect(resume.compareDocumentPosition(regenerate) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Create a new internal report' })).toBeNull();
  const menu = screen.getByText('Report file actions').closest('details');
  expect(menu?.open).toBe(false);
  const another = screen.getByText('Create customer copy from another finished Word…');
  expect(another.closest('details')).toBe(menu);
  const nativePicker = vi.spyOn(screen.getByLabelText('Select Internal Report'),'click');
  fireEvent.click(screen.getByText('Report file actions'));
  fireEvent.click(another);
  expect(nativePicker).toHaveBeenCalledOnce();
  fireEvent.click(resume);
  await screen.findByText('Reviewed Working.docx');
  expect(authoring.adoptCurrentReportWorkingCopy).toHaveBeenCalledWith('P1', {
    expected_revision: 4, source_mode: 'official', source_sha256: 'o'.repeat(64),
  });
  expect(api.generateInternalReport).not.toHaveBeenCalled();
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
  expect((screen.getByLabelText('Report section') as HTMLSelectElement).value).toBe('goal');
  fireEvent.change(screen.getByLabelText('Report section'), {target:{value:'header'}});
  expect(await screen.findByText('This Word copy has no header text to display.')).toBeTruthy();
  fireEvent.click(within(nav).getByRole('button',{name:'1. OBJECTIVE'}));
  const appendix = await within(nav).findByRole('button',{name:'Appendix E · External lab findings'});
  expect(within(nav).queryByRole('button',{name:'Equipment list'})).toBeNull();
  expect(screen.queryByLabelText('Word paragraph or table')).toBeNull();
  fireEvent.change(screen.getByRole('textbox',{name:'Paragraph 1'}),{target:{value:'Retain this draft.'}});
  expect(appendix.matches(':disabled')).toBe(true);
  fireEvent.change(screen.getByRole('textbox',{name:'Paragraph 1'}),{target:{value:'Assess the selected samples.'}});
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
  const next = {...retained, revision:5, outputs:[...retained.outputs, {
    ...retained.outputs[0], output_id:'W2', parent_output_id:'W1', operation:'chapter_update',
    artifact:{sha256:'b'.repeat(64)}, evidence:{chapter:0},
  }]};
  const official = {...await api.fetchCurrentCustomerReport('P1'), status:'untracked' as const,
    file_name:'Previously issued.docx', file_sha256:'c'.repeat(64)};
  vi.mocked(api.fetchCurrentCustomerReport).mockResolvedValue(official);
  vi.mocked(saveWordChapter).mockResolvedValue(next);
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
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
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
  expect(officialCustomerForHeaderReview({...official, file_sha256:null}, afterHeader)).toBeNull();
  expect(officialCustomerForHeaderReview({...official, generated_from_internal_sha256:header.artifact.sha256}, afterHeader)).toBeNull();
  expect(officialCustomerForHeaderReview(official, {...afterHeader, outputs:[...afterHeader.outputs, {
    ...child, output_id:'new', operation:'prepare_base', parent_output_id:undefined,
  }]})).toBeNull();
});

it('restores the selected working copy and keeps section updates away from the official report', async () => {
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  expect(await screen.findByText('Reviewed Working.docx')).toBeTruthy();
  expect(screen.queryByText('Official.docx')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Regenerate internal report…' })).toBeNull();
  fireEvent.click(await screen.findByRole('button', { name: 'Update LLCR in working copy' }));
  await waitFor(() => expect(authoring.updateWorkingCopyLlcr).toHaveBeenCalledWith('P1', {
    expected_revision: 4, expected_sha256: 'w'.repeat(64), dataset_revision_id: 'D1',
  }));
  expect(await screen.findByText('Working LLCR.docx')).toBeTruthy();
  fireEvent.click(await screen.findByRole('button', { name: 'Equipment list' }));
  fireEvent.click(screen.getByRole('button', { name: 'Update Equipment List' }));
  await waitFor(() => expect(authoring.updateWorkingCopyEquipment).toHaveBeenCalledWith('P1', {
    expected_revision: 5, expected_sha256: 'l'.repeat(64),
  }));
  expect(await screen.findByText('Working Equipment.docx')).toBeTruthy();
  expect(api.updateCurrentReportLlcr).not.toHaveBeenCalled();
  expect(api.updateEquipmentListOneClick).not.toHaveBeenCalled();
  expect(api.startProjectCustomerReportJob).not.toHaveBeenCalled();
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

it('does not fall back to official writes when the saved working-copy state cannot be read', async () => {
  vi.mocked(authoring.getReportAuthoring).mockRejectedValue(new Error('Source unavailable'));
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  await screen.findByText(/Unable to check the selected working copy/);
  expect(screen.getByRole('button', { name: 'Regenerate internal report…' }).matches(':disabled')).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Update Equipment List' }));
  expect(api.updateEquipmentListOneClick).not.toHaveBeenCalled();
});

it('creates a customer review copy from the selected working version instead of the official report', async () => {
  vi.mocked(inspectProjectCustomerSource).mockResolvedValue({source_sha256:'w'.repeat(64),decisions:{},fields:[],samples:[],temperatures:[]});
  vi.mocked(authoring.generateCustomerReviewCopy).mockResolvedValue({...retained,revision:5,customer_outputs:[
    {...retained.outputs[0],output_id:'C1',parent_output_id:'W1',file_name:'Customer.docx',download_url:'/customer'}
  ]});
  vi.mocked(authoring.downloadReportArtifact).mockResolvedValue({blob:new Blob(['customer']),fileName:'Customer.docx'});
  vi.stubGlobal('URL',{createObjectURL:vi.fn(() => 'blob:customer'),revokeObjectURL:vi.fn()});
  vi.spyOn(HTMLAnchorElement.prototype,'click').mockImplementation(() => undefined);
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  const delivery = await screen.findByText('Report delivery');
  fireEvent.click(delivery);
  fireEvent.click(within(delivery.closest('details')!).getByRole('button', { name: 'Generate customer report' }));
  expect(delivery.closest('details')?.open).toBe(false);
  await waitFor(() => expect(authoring.generateCustomerReviewCopy).toHaveBeenCalledWith('P1', {
    expected_revision: 4, output_id: 'W1', output_sha256: 'w'.repeat(64), temperature_result_ids: [],customer_decisions:{}
  }));
  const downloaded = await screen.findByRole('status',{name:'Downloaded File'});
  expect(downloaded.textContent).toBe('Customer.docx');
  expect(authoring.downloadReportArtifact).toHaveBeenCalledWith('/customer');
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(api.startProjectCustomerReportJob).not.toHaveBeenCalled();
  fireEvent.click(within(downloaded.parentElement!).getByRole('button', {name:'Review and save to project…'}));
  expect(await screen.findByRole('region', {name:'Customer report review copy'})).toBeTruthy();
});

it('continues the retained section-update draft when no official report exists', async () => {
  vi.mocked(api.fetchCurrentReport).mockResolvedValue({ ...(await api.fetchCurrentReport('P1')), status: 'missing', mode: null, file_name: null, file_sha256: null });
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({ ...retained, outputs: [] });
  vi.mocked(api.fetchReportUpdateSource).mockResolvedValue({ status: 'ready', mode: 'download_draft',
    file_name: 'Later manual draft.docx', file_sha256: 'd'.repeat(64), report_revision_id: null,
    draft_revision_id: 'draft-7', folder_path: null, official_folder_path: null, can_publish_to_official: false, download_url: '/draft' });
  vi.mocked(authoring.adoptCurrentReportWorkingCopy).mockResolvedValue(retained);
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Continue with Later manual draft.docx' }));
  await waitFor(() => expect(authoring.adoptCurrentReportWorkingCopy).toHaveBeenCalledWith('P1', {
    expected_revision: 4, source_sha256: 'd'.repeat(64), source_mode: 'download_draft',
  }));
  expect(await screen.findByText('Reviewed Working.docx')).toBeTruthy();
  expect(api.generateInternalReport).not.toHaveBeenCalled();
});

it('keeps missing equipment-source selection on the working-copy path', async () => {
  vi.mocked(authoring.updateWorkingCopyEquipment).mockResolvedValueOnce({ status: 'source_required', project_id: 'P1' });
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  await screen.findByText('Reviewed Working.docx');
  fireEvent.click(await screen.findByRole('button', { name: 'Equipment list' }));
  fireEvent.click(screen.getByRole('button', { name: 'Update Equipment List' }));
  const input = await screen.findByLabelText('Equipment IDs');
  fireEvent.change(input, { target: { value: 'DG-Q-0033' } });
  fireEvent.click(screen.getByRole('button', { name: 'Update working copy' }));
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
    fireEvent.change(screen.getByLabelText("Working Word file"), { target: { files: [file] } });
    await waitFor(() => expect(authoring.selectReportBase).toHaveBeenCalledWith("P1", "chosen", 4));
    expect(api.generateInternalReport).not.toHaveBeenCalled();
  } finally { vi.unstubAllGlobals(); }
});

it('opens the formal review of the adopted version and requires its customer copy before saving', async () => {
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({...retained,outputs:[]});
  vi.mocked(authoring.adoptCurrentReportWorkingCopy).mockResolvedValue(retained);
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()}/>);
  fireEvent.click(await screen.findByText('Report file actions'));
  fireEvent.click(screen.getByRole('button',{name:'Review and save to project…'}));
  expect(await screen.findByText(/Generate a customer report from the current working copy/)).toBeTruthy();
  fireEvent.click(screen.getByText('Report delivery'));
  expect(screen.getByRole('button',{name:'Generate customer report'})).toBeTruthy();
  expect(api.startProjectCustomerReportJob).not.toHaveBeenCalled();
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

it('opens the approved template and saves edited Purpose before creating a standard working copy in one action', async () => {
  await startWithoutReport();
  expect(screen.getByRole('heading',{name:'Create internal report'})).toBeTruthy();
  expect(screen.queryByLabelText('Project Purpose')).toBeNull();
  expect(screen.getByText('Suggested')).toBeTruthy();
  expect(screen.getByText('More actions').closest('details')?.open).toBe(false);
  fireEvent.click(screen.getByRole('button',{name:'View template'}));
  await waitFor(() => expect(authoring.openReportTemplate).toHaveBeenCalledWith('/approved'));
  fireEvent.click(screen.getByRole('button',{name:'Edit Purpose'}));
  const field = screen.getByLabelText('Project Purpose');
  expect(field).toHaveProperty('value','Test {{product}}.');
  fireEvent.change(field,{target:{value:'Check the prototype.'}});
  vi.mocked(purpose.savePurposeDraft).mockResolvedValue({revision:1,text:'Check the prototype.',template_id:null});
  vi.mocked(authoring.previewReportPreparation).mockResolvedValue({source_name:'Template',preview_sha256:'new',
    startup_signature:'startup',purpose_revision:1,requires_review:false,warnings:[],changes:[
      {id:'purpose',label:'1. Purpose',current:'',proposed:'Check the prototype.',default:true},
    ]});
  fireEvent.click(screen.getByRole('button',{name:'Create report'}));
  await screen.findByText('Reviewed Working.docx');
  expect(purpose.savePurposeDraft).toHaveBeenCalledWith('P1',{expected_revision:0,text:'Check the prototype.',template_id:null});
  expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1',{
    mode:'standard',expected_revision:4,preview_sha256:'new',selected:['purpose'],
  });
  expect(api.generateInternalReport).not.toHaveBeenCalled();
});

it.each([['other',0],['startup',5]] as const)('shows a grouped comparison when the project or Purpose changed before creation (%s, %d)', async (signature,revision) => {
  await startWithoutReport();
  vi.mocked(authoring.previewReportPreparation).mockResolvedValue({source_name:'Template',preview_sha256:'new',
    startup_signature:signature,purpose_revision:revision,requires_review:false,warnings:[],changes:[
      {id:'sample.1.1',label:'3. Sample 1 · Part #',current:'',proposed:'A',default:true},
      {id:'sample.2.1',label:'3. Sample 2 · Part #',current:'',proposed:'B',default:true},
    ]});
  fireEvent.click(screen.getByRole('button',{name:'Create report'}));
  const review = within(await screen.findByRole('dialog'));
  expect(review.getByText(/changed since this page loaded/i)).toBeTruthy();
  expect(review.getByText('Sample 1')).toBeTruthy();
  expect(review.getByText('Sample 2')).toBeTruthy();
  expect(authoring.applyReportPreparation).not.toHaveBeenCalled();
  expect(purpose.savePurposeDraft).not.toHaveBeenCalled();
});

it('stops creation on Purpose save failure and preserves the local text', async () => {
  await startWithoutReport();
  fireEvent.click(screen.getByRole('button',{name:'Edit Purpose'}));
  fireEvent.change(screen.getByLabelText('Project Purpose'),{target:{value:'Keep this draft'}});
  vi.mocked(purpose.savePurposeDraft).mockRejectedValueOnce(new Error('Unable to save Purpose'));
  fireEvent.click(screen.getByRole('button',{name:'Create report'}));
  await screen.findByText('Unable to save Purpose');
  expect(screen.getByLabelText('Project Purpose')).toHaveProperty('value','Keep this draft');
  expect(authoring.previewReportPreparation).not.toHaveBeenCalled();
});

it('keeps undecided choices in preview and never silently creates a report', async () => {
  await startWithoutReport();
  const review = await authoring.previewReportPreparation('P1',{mode:'standard',expected_revision:4});
  vi.mocked(authoring.previewReportPreparation).mockResolvedValue({...review,startup_signature:'startup',purpose_revision:0,requires_review:true});
  fireEvent.click(screen.getByRole('button',{name:'Create report'}));
  await screen.findByRole('dialog');
  expect(authoring.applyReportPreparation).not.toHaveBeenCalled();
});

it('opens the exact reviewed changes after a failed one-click apply', async () => {
  await startWithoutReport();
  vi.mocked(authoring.previewReportPreparation).mockResolvedValue({source_name:'Template',preview_sha256:'current',
    startup_signature:'startup',purpose_revision:0,requires_review:false,warnings:[],changes:[]});
  vi.mocked(authoring.applyReportPreparation).mockRejectedValueOnce(new Error('Refresh the source.'));
  fireEvent.click(screen.getByRole('button',{name:'Create report'}));
  const review = within(await screen.findByRole('dialog'));
  expect(review.getByRole('alert').textContent).toContain('Refresh the source.');
  expect(review.getByRole('button',{name:'Reload report'})).toBeTruthy();
  expect(authoring.applyReportPreparation).toHaveBeenCalledTimes(1);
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
  fireEvent.click(screen.getByRole('button',{name:'Similar report'}));
  fireEvent.change(screen.getByLabelText('Product series'),{target:{value:'Connector'}});
  expect(authoring.findReportCandidates).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Search library'}));
  fireEvent.click(await screen.findByRole('button',{name:'Search more'}));
  expect(authoring.findReportCandidates).toHaveBeenLastCalledWith('P1','library',expect.objectContaining({product_series:'Connector'}),20);
  fireEvent.click(await screen.findByRole('button',{name:'Select Similar.docx'}));
  expect(authoring.retainReportCandidate).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Preview'}));
  const review = within(await screen.findByRole('dialog'));
  expect(authoring.retainReportCandidate).toHaveBeenCalledWith('P1',{scope:'library',candidate_id:'candidate',expected_revision:4});
  expect(review.getByText('Check historical wording.').closest('details')).toBeNull();
  expect(review.getByText(/Replace historical illustration/).closest('details')?.open).toBe(false);
  expect(review.getByRole('checkbox',{name:'Earlier method'})).toHaveProperty('checked',false);
  expect(review.getByRole('checkbox',{name:'Historical Purpose'})).toHaveProperty('checked',false);
  fireEvent.click(review.getByRole('checkbox',{name:'Historical Purpose'}));
  expect(review.getByRole('checkbox',{name:'Project Purpose'})).toHaveProperty('checked',false);
  fireEvent.click(review.getByRole('button',{name:'Create working copy'}));
  await waitFor(() => expect(authoring.applyReportPreparation).toHaveBeenCalledWith('P1',{
    mode:'similar',source_id:'chosen',expected_revision:5,preview_sha256:'reviewed',selected:['reuse.purpose'],
  }));
});

it('discovers existing project reports without adopting one until the operator chooses it', async () => {
  const state = await startWithoutReport();
  retainedCandidate(state,'original');
  vi.mocked(authoring.selectReportBase).mockResolvedValue({...retained,revision:6});
  vi.mocked(authoring.findReportCandidates).mockResolvedValue({items:[{...found,origin:'project'}],warnings:[],total:1,next_offset:null});
  fireEvent.click(screen.getByRole('button',{name:'Existing report'}));
  const choose = await screen.findByRole('button',{name:'Continue with Family/Similar.docx'});
  expect(authoring.retainReportCandidate).not.toHaveBeenCalled();
  fireEvent.click(choose);
  await screen.findByText('Reviewed Working.docx');
  expect(authoring.retainReportCandidate).toHaveBeenCalledWith('P1',{scope:'project',candidate_id:'candidate',expected_revision:4});
  expect(authoring.selectReportBase).toHaveBeenCalledWith('P1','chosen',5);
  expect(authoring.previewReportPreparation).not.toHaveBeenCalled();
});

it('identifies each pending Purpose field and distinguishes available project data from missing inputs', async () => {
  const info = await authoring.getReportProjectInformation('P1');
  vi.mocked(authoring.getReportProjectInformation).mockResolvedValue({...info,
    suggested_purpose:'Run {{test_item}} on {{product}} per {{specification}}.',
    resolved_purpose:'Run [To be confirmed] on Prototype connector per [To be confirmed].',
    fields:[...info.fields,{label:'Test item',value:''},{label:'Specification',value:''}],
  });
  await startWithoutReport();
  expect(screen.getByTitle('Test item')).toBeTruthy();
  expect(screen.getByTitle('Specification')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Edit Purpose'}));
  expect(screen.getByText(/Fields to complete/).textContent).toBe('Fields to complete · {{test_item}}, {{specification}}');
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
  fireEvent.click(screen.getByText('Report progress'));
  expect(await screen.findByText(/Confirm the Matrix/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Open Purpose'}));
  expect(screen.getByLabelText('Report section')).toHaveProperty('value','goal');
  fireEvent.change(screen.getByLabelText('Paragraph 1'),{target:{value:'Unsaved wording'}});
  expect(screen.getByRole('button',{name:'Open Sample description'})).toHaveProperty('disabled',true);
  view.unmount();
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  expect(await screen.findByLabelText('Report section')).toHaveProperty('value','goal');
});

it.each([['',''],['Previously saved','   ']])('shows a cancellable Purpose choice when clearing %s instead of writing the suggestion silently', async (previous,empty) => {
  vi.mocked(purpose.getPurposeDraft).mockResolvedValue({revision:0,text:previous,template_id:null});
  vi.mocked(purpose.savePurposeDraft).mockResolvedValue({revision:1,text:'',template_id:null});
  vi.mocked(authoring.previewReportPreparation).mockResolvedValue({source_name:'Template',preview_sha256:'new',
    startup_signature:'startup',purpose_revision:previous ? 1 : 0,requires_review:false,warnings:[],
    changes:[{id:'purpose',label:'1. Purpose · Project wording',current:'',proposed:'Suggested text',default:true}]});
  await startWithoutReport();
  fireEvent.click(screen.getByRole('button',{name:'Edit Purpose'}));
  fireEvent.change(screen.getByLabelText('Project Purpose'),{target:{value:empty}});
  expect(screen.getByText(/An empty Purpose restores the suggested wording/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Create report'}));
  const review = within(await screen.findByRole('dialog'));
  expect(authoring.applyReportPreparation).not.toHaveBeenCalled();
  const choice = review.getByRole('checkbox',{name:'1. Purpose · Project wording'});
  fireEvent.click(choice);
  expect(choice).toHaveProperty('checked',false);
  fireEvent.click(review.getByRole('button',{name:'Cancel'}));
  expect(authoring.applyReportPreparation).not.toHaveBeenCalled();
});

it('shows the current report once while preserving a same-named file from another folder', async () => {
  vi.mocked(authoring.getReportAuthoring).mockResolvedValue({...retained,outputs:[],base_source_id:null});
  vi.mocked(api.fetchCurrentReport).mockResolvedValue({...await api.fetchCurrentReport('P1'),file_path:'D:/Lab/Current/Official.docx'});
  const current = {...found,origin:'project' as const,file_name:'Official.docx',relative_path:'Current/Official.docx'};
  vi.mocked(authoring.findReportCandidates).mockResolvedValue({items:[current,
    {...current,candidate_id:'other',relative_path:'Historical/Official.docx'}],warnings:[],total:2,next_offset:null});
  render(<ReportWorkspace projectId="P1" onBack={vi.fn()} />);
  await screen.findByText(/Historical\/Official.docx/);
  expect(screen.queryByText(/Current\/Official.docx/)).toBeNull();
  expect(screen.getAllByRole('button',{name:'Continue with Official.docx'})).toHaveLength(1);
});
