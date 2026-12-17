import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { requestBlobResponse, requestJson } from '../../api/client';
import { getChapterPatterns, saveWordChapter } from '../../api/reportChapters';
import type { ReportAuthoringState, SampleChapter } from '../../api/reportAuthoring';
import { WordChapterEditor } from './WordChapterEditor';
import { bindRuntime, clearRuntimeBinding } from '../../runtimeEnvironment';

vi.mock('../../api/client', async importActual => ({
  ...await importActual<typeof import('../../api/client')>(), requestBlobResponse:vi.fn(), requestJson:vi.fn(),
}));
vi.mock('../../api/reportChapters', () => ({ saveWordChapter:vi.fn(), getChapterPatterns:vi.fn() }));

const state = {project_id:'p', revision:7, context:{steps:[]}, outputs:[{output_id:'copy', file_name:'Draft.docx'}],
  sources:[{source_id:'project',role:'photo',file_name:'Side.jpg',download_url:'/side'}]} as ReportAuthoringState;
const paragraph = (id:string, text:string) => ({id, kind:'paragraph' as const, editable:true, text});
const receipt = 'Samples were received at the laboratory on [To be confirmed]. Inspect each part.';
const chapter: SampleChapter = {id:'samples', number:3, title:'3. Sample description', blocks:[
  paragraph('date',receipt),
  {id:'parts',kind:'table' as const,editable:true,rows:[['Description','Part #'],['Connector','A1']],
    layout:[],editable_cells:[[true,true],[true,false]]},
  paragraph('note','Inspection notes'), paragraph('figure','Figure 1: Samples'), paragraph('space','[Photo]'),
], sample_photos:[
  {id:'space',kind:'placeholder',label:'Sample view',editable:true},
  {id:'figure',kind:'insert',label:'Figure 1',editable:true},
  {id:'slot',kind:'existing',slot_id:'slot',label:'Top view',editable:true},
  {id:'locked',kind:'existing',slot_id:'locked',label:'Drawing',editable:false,reason:'Linked drawing'},
]};
const front = new File(['front'],'Front.png',{type:'image/png'});
const back = new File(['back'],'Back.jpg',{type:'image/jpeg'});
const changed = vi.fn(), dirty = vi.fn();
function show(value = chapter) {
  render(<WordChapterEditor chapter={value} state={state} projectId="p" disabled={false}
    onChanged={changed} onDirtyChange={dirty} />);
}
function choose(label:string,...files:File[]) {
  fireEvent.change(screen.getByLabelText(label),{target:{files}});
}
function edit(label:string,value:string) {
  fireEvent.change(screen.getByLabelText(label),{target:{value}});
}
function save() { fireEvent.click(screen.getByRole('button',{name:'Save chapter'})); }

beforeEach(() => {
  vi.resetAllMocks();
  vi.stubGlobal('URL',class extends URL {
    static createObjectURL = vi.fn(() => 'blob:sample');
    static revokeObjectURL = vi.fn();
  });
  vi.mocked(requestBlobResponse).mockResolvedValue({blob:front,fileName:'Sample.png'});
  vi.mocked(requestJson).mockResolvedValue(state);
  vi.mocked(getChapterPatterns).mockResolvedValue([]);
  vi.mocked(saveWordChapter).mockResolvedValue(state);
});
afterEach(() => { cleanup(); clearRuntimeBinding(); vi.unstubAllGlobals(); });

it('keeps the leave warning for local gallery files during preparation', () => {
  bindRuntime({schema_version:1, environment:'development', instance_id:'pending-files', default_output_paths:{}});
  const pending = {...state, sources:[], live:{...state.live, status:'preparing'}} as ReportAuthoringState;
  render(<WordChapterEditor chapter={{...chapter,photo_plan:{groups:[]}}}
    state={pending} projectId="sample-draft" disabled={false} onChanged={changed} onDirtyChange={dirty}/>);
  choose('Local sample photos', front);
  expect(screen.getByText(/Local photo files cannot be restored/)).toBeTruthy();
  expect(dirty).toHaveBeenLastCalledWith(true,false);
  fireEvent.click(screen.getByRole('button',{name:'Discard edits'}));
});

it('edits the receipt in its sentence, named sample cells, notes and figure together through the text save', async () => {
  show();
  await screen.findByAltText('Current Top view');
  expect(screen.getByText('A1')).toBeTruthy();
  edit('Date received','2026-05-20');
  edit('Description','Receptacle');
  fireEvent.click(screen.getByText('Report wording'));
  fireEvent.click(screen.getByRole('button',{name:'Edit Description text 1'}));
  edit('Description text 1','Checked');
  fireEvent.click(screen.getByRole('button',{name:'Edit Figure caption 1'}));
  edit('Figure caption 1','Figure 1: Incoming samples');
  save();
  await waitFor(() => expect(changed).toHaveBeenCalledWith(state));
  expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'samples',[
    {id:'date',text:receipt.replace('[To be confirmed]','May 20, 2026')},
    {id:'parts',rows:[['Description','Part #'],['Receptacle','A1']]},
    {id:'note',text:'Checked'}, {id:'figure',text:'Figure 1: Incoming samples'},
  ],undefined);
});

it('exposes each dated delivery, keeps manual edits available and preserves protected text', async () => {
  show({...chapter,blocks:[paragraph('date','Samples were received on May 1, 2026 and May 2, 2026.'),
    {...paragraph('locked','Original field'),editable:false}],sample_photos:[]});
  expect(screen.getByLabelText('Date received 2')).toHaveProperty('value','2026-05-02');
  fireEvent.click(screen.getByText('Report wording'));
  expect(screen.getByText('Original field')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Edit Receipt text'}));
  edit('Receipt text','Two shipments received.');
  save();
  await waitFor(() => expect(changed).toHaveBeenCalled());
  expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'samples',[{id:'date',text:'Two shipments received.'}],undefined);
});

it('previews local and retained photos, retries the same combined save, and leaves unselected images alone', async () => {
  vi.mocked(requestJson).mockRejectedValueOnce(new Error('Close Word and retry.'));
  show();
  expect(await screen.findByAltText('Current Top view')).toBeTruthy();
  expect(screen.getByText('Linked drawing')).toBeTruthy();
  choose('Add photos to Sample view',front);
  choose('Add photos to Figure 1',back);
  edit('Project photo for Figure 1','project');
  edit('Caption for Front.png','Front');
  fireEvent.click(screen.getByText('Report wording'));
  fireEvent.click(screen.getByRole('button',{name:'Edit Description text 1'}));
  edit('Description text 1','New note');
  expect(await screen.findByAltText('Preview Side.jpg')).toBeTruthy();
  expect(dirty).toHaveBeenLastCalledWith(true);
  save();
  await screen.findByText('Close Word and retry.');
  expect(changed).not.toHaveBeenCalled();
  save();
  await waitFor(() => expect(changed).toHaveBeenCalledWith(state));
  const [url,init] = vi.mocked(requestJson).mock.calls.at(-1)!;
  expect(url).toBe('/api/projects/p/report-workspace/authoring/outputs/copy/chapters/samples');
  expect(init?.method).toBe('POST');
  const body = init?.body as FormData;
  expect(JSON.parse(String(body.get('request')))).toEqual({
    expected_revision:7, chapter_id:'samples', edits:[{id:'note',text:'New note'}],
    photos:[{target_id:'space',file_index:0,caption:'Front'},{target_id:'figure',file_index:1},
      {target_id:'figure',source_id:'project'}],
  });
  expect(body.getAll('files').map(file => (file as File).name)).toEqual(['Front.png','Back.jpg']);
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(dirty).toHaveBeenLastCalledWith(false);
});

it('requires an explicit replacement choice and discards pending pictures without writing', async () => {
  show();
  expect(screen.queryByLabelText('Replace Top view')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Replace Top view…'}));
  choose('Replace Top view',front);
  expect(await screen.findByAltText('Preview Front.png')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Discard edits'}));
  expect(screen.queryByAltText('Preview Front.png')).toBeNull();
  expect(dirty).toHaveBeenLastCalledWith(false);
  expect(requestJson).not.toHaveBeenCalled();
  expect(URL.revokeObjectURL).toHaveBeenCalled();
});

it('appends multiple photos to an empty chapter and keeps the optional group caption on the first remaining photo', async () => {
  show({...chapter,blocks:[],sample_photos:[{id:'append-samples',kind:'insert',label:'End of Sample description',editable:true}]});
  choose('Add photos to End of Sample description',front,back);
  edit('Figure caption','Figure 1: Samples');
  fireEvent.click(screen.getByRole('button',{name:'Remove Front.png'}));
  save();
  await waitFor(() => expect(changed).toHaveBeenCalledWith(state));
  const body = vi.mocked(requestJson).mock.calls[0][1]?.body as FormData;
  expect(JSON.parse(String(body.get('request'))).photos).toEqual([
    {target_id:'append-samples',file_index:0,group_caption:'Figure 1: Samples'},
  ]);
});

it('keeps placeholder text edits mutually exclusive with photos and validates each upload before staging it', async () => {
  show();
  await screen.findByAltText('Current Top view');
  fireEvent.click(screen.getByText(/Photo placeholder/));
  edit('Placeholder text','Use another view');
  expect(screen.queryByLabelText('Add photos to Sample view')).toBeNull();
  edit('Placeholder text','[Photo]');
  const huge = new File(['x'],'large.png');
  Object.defineProperty(huge,'size',{value:21*1024**2});
  choose('Add photos to Sample view',huge);
  expect(screen.getByRole('alert').textContent).toContain('20 MiB');
  expect(dirty).toHaveBeenLastCalledWith(false);
  choose('Add photos to Sample view',front);
  expect(await screen.findByAltText('Preview Front.png')).toBeTruthy();
  expect(screen.queryByLabelText('Placeholder text')).toBeNull();
  expect(screen.queryByRole('alert')).toBeNull();
});

it('replaces only the chosen existing slot from a retained photo without uploading a file', async () => {
  show();
  await screen.findByAltText('Current Top view');
  fireEvent.click(screen.getByRole('button',{name:'Replace Top view…'}));
  edit('Project photo for Top view','project');
  await screen.findByAltText('Preview Side.jpg');
  save();
  await waitFor(() => expect(changed).toHaveBeenCalledWith(state));
  const body = vi.mocked(requestJson).mock.calls[0][1]?.body as FormData;
  expect(body.getAll('files')).toEqual([]);
  expect(JSON.parse(String(body.get('request'))).photos).toEqual([{target_id:'slot',source_id:'project'}]);
});

it('keeps complex table positions editable without assigning a merged heading to the wrong cell', async () => {
  show({...chapter,sample_photos:[],blocks:[{id:'table',kind:'table',editable:true,
    rows:[['Merged label'],['A','B']],layout:[[{span:2}],[{span:1},{span:1}]],
    editable_cells:[[false],[false,true]]}]});
  expect(screen.getByText('Merged label')).toBeTruthy();
  edit('Row 2, cell 2','Updated');
  save();
  await waitFor(() => expect(changed).toHaveBeenCalledWith(state));
  expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'samples',[
    {id:'table',rows:[['Merged label'],['A','Updated']]},
  ],undefined);
});

it('reuses selected wording in the intended sample paragraph and keeps its original available for comparison', async () => {
  vi.mocked(getChapterPatterns).mockResolvedValue([{id:'pattern',chapter:3,name:'Saved sample text',text:'Reused note',
    conditions:'',source_name:'History.docx',source_title:'Samples',source_sha256:'abc',rows:null,layout:null}]);
  show();
  fireEvent.click(screen.getByRole('button',{name:'Reuse wording for Description text 1'}));
  await screen.findByRole('option',{name:'Saved sample text'});
  fireEvent.change(screen.getByRole('combobox',{name:'Saved templates'}),{target:{value:'pattern'}});
  fireEvent.click(screen.getByRole('button',{name:'Use in selected paragraph'}));
  expect(screen.getByLabelText('Description text 1')).toHaveProperty('value','Reused note');
  expect(screen.getByText('Inspection notes')).toBeTruthy();
  save();
  await waitFor(() => expect(changed).toHaveBeenCalledWith(state));
  expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'samples',[
    {id:'note',text:'Reused note',pattern_id:'pattern'},
  ],undefined);
});

const inspectionAction='Record acceptable low-magnification inspection';
const received='Samples were received at the laboratory on Sep.21, 2026. Keep my note.';
it('offers the inspection beside the sample facts and appends exactly the selected wording once',async()=>{
  const sentence='The samples passed low-magnification inspection before testing.';
  show({...chapter,blocks:[paragraph('date',received)],sample_photos:[],inspection_suggestion:sentence,
    fact_notes:['Check date against LTR.']});
  expect(screen.getByText('Check date against LTR.')).toBeTruthy();
  expect(screen.getByText(sentence)).toBeTruthy();
  expect(saveWordChapter).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:inspectionAction}));
  expect(screen.queryByRole('button',{name:inspectionAction})).toBeNull();
  save();
  await waitFor(()=>expect(changed).toHaveBeenCalledWith(state));
  expect(vi.mocked(saveWordChapter).mock.calls[0][4]).toEqual([{id:'date',text:received.replace(' Keep',' '+sentence+' Keep')}]);
});

it.each([['','Plain note.'],['Inspect first.','Inspection was not performed.']])(
  'respects suppressed or contradictory inspection suggestions', (inspection_suggestion,note)=>{
    show({...chapter,blocks:[paragraph('date',received),paragraph('extra',note)],sample_photos:[],inspection_suggestion});
    fireEvent.click(screen.getByText('Report wording'));
    expect(screen.queryByRole('button',{name:inspectionAction})).toBeNull();
  });

it('records the inspection explicitly without replacing a dotted date or following note', async () => {
  const line = 'Samples were received at the laboratory on Sep.21, 2026. Keep my note.';
  show({...chapter,blocks:[paragraph('date',line)],sample_photos:[]});
  expect((screen.getByLabelText('Date received') as HTMLInputElement).value).toBe('2026-09-21');
  fireEvent.click(screen.getByText('Report wording'));
  fireEvent.click(screen.getByRole('button',{name:'Record acceptable low-magnification inspection'}));
  save();
  await waitFor(() => expect(changed).toHaveBeenCalledWith(state));
  expect(vi.mocked(saveWordChapter).mock.calls[0][4]).toEqual([{id:'date',
    text:line.replace(' Keep', ' Prior to testing, the samples were examined at low magnification and judged to be acceptable for testing. Keep')}]);
});

it('keeps a shared-year receipt intact and saves ordered photos with sample links and two captions', async () => {
  const line = 'Samples were received on Jan. 21, Jan. 22 and May 07, 2026.';
  show({...chapter,blocks:[paragraph('date',line),chapter.blocks[1]],
    sample_photos:[{id:'append-samples',kind:'insert',label:'Sample views',editable:true}]});
  expect(screen.getByLabelText('Date received 3')).toHaveProperty('value','2026-05-07');
  expect(screen.getByText(/No sample photo/)).toBeTruthy();
  choose('Add photos to Sample views',front,back,new File(['top'],'Top.png'),new File(['base'],'Base.png'));
  edit('Figure caption','Initial');
  edit('Start a new figure at photo 3','Mounted');
  fireEvent.click(screen.getByLabelText('Front.png · Sample 1 · A1'));
  edit('Caption for Front.png','Red');
  fireEvent.click(screen.getByRole('button',{name:'Move Front.png later'}));
  save();
  await waitFor(() => expect(changed).toHaveBeenCalledWith(state));
  const body = vi.mocked(requestJson).mock.calls[0][1]?.body as FormData;
  const photos = JSON.parse(String(body.get('request'))).photos;
  expect(photos[0].group_caption).toBe('Initial');
  expect(photos[1]).toMatchObject({caption:'Red', sample_rows:[{row:1,part:'A1'}]});
  expect(photos[2].group_caption).toBe('Mounted');
  expect((body.getAll('files')[1] as File).name).toBe('Front.png');
});

it.each(['03/04/2026','Feb. 30, 2026'])('keeps uncertain Word date %s in its sentence', date => {
  show({...chapter,blocks:[paragraph('date','Samples were received on '+date+'.')],sample_photos:[]});
  expect(screen.queryByLabelText('Date received')).toBeNull();
  expect(screen.getByLabelText('Receipt text')).toBeTruthy();
});

it('accepts a drop on the intended figure and flags later references only for a pending change', async () => {
  show({...chapter,sample_photos:[{id:'append-samples',kind:'insert',label:'Sample views',editable:true}],
    sample_reference_warning:'Review Figure 3 before changing the numbering.'});
  expect(screen.queryByText(/Review Figure 3/)).toBeNull();
  fireEvent.drop(screen.getByRole('region',{name:'Sample views'}),{dataTransfer:{files:[front,back]}});
  await screen.findByAltText('Preview Front.png');
  expect(screen.getByText(/Review Figure 3/)).toBeTruthy();
  expect(screen.getByLabelText('Caption for Front.png')).toBeTruthy();
});

it('adds and removes receipt dates, preserving the actual finding and review note', async () => {
  show({...chapter,blocks:[paragraph('date','Samples were received on Sep.21, 2026. Retain the supplier note.')],sample_photos:[]});
  expect(screen.getByText('Report wording').closest('details')?.open).toBe(false);
  fireEvent.click(screen.getByRole('button',{name:'Add date'}));
  edit('Date received 2','2026-09-25');
  fireEvent.click(screen.getByRole('button',{name:'Remove date 1'}));
  expect(screen.getByLabelText('Date received')).toHaveProperty('value','2026-09-25');
  save();
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(vi.mocked(saveWordChapter).mock.calls[0][4]).toEqual([{id:'date',
    text:'Samples were received on Sep 25, 2026. Retain the supplier note.'}]);
});
it('keeps one receipt control next to Samples, preserving multiple dates with a table edit',async()=>{
  const table=chapter.blocks[1];
  if(table.kind!=='table') throw new Error('Missing sample table');
  show({...chapter,blocks:[paragraph('date','Samples were received on Sep 23, 2026. Retain this note.'),
    {...table,sample_grid:{row_ids:['r1'],columns:[
      {id:'d',label:'Description',role:'description',width:null,hidden:false},
      {id:'p',label:'Part #',role:'part',width:null,hidden:false},
    ]}}]});
  const bar=within(await screen.findByRole('group',{name:'Sample controls'}));
  expect(bar.getByRole('heading',{name:'Samples'})).toBeTruthy();
  expect(bar.getByLabelText('Date received')).toHaveProperty('value','2026-09-23');
  expect(screen.getAllByRole('group',{name:'Receipt dates'})).toHaveLength(1);
  fireEvent.click(bar.getByRole('button',{name:'Add date'}));
  edit('Date received 2','2026-09-25');
  fireEvent.click(bar.getByRole('button',{name:'Add row'}));
  edit('Part #, sample 2','A2');
  save();
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(vi.mocked(saveWordChapter).mock.calls[0][4]).toEqual([
    {id:'date',text:'Samples were received on Sep 23, 2026 and Sep 25, 2026. Retain this note.'},
    expect.objectContaining({id:'parts',rows:[['Description','Part #'],['Connector','A1'],['','A2']]}),
  ]);
});
