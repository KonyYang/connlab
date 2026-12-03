import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { requestBlobResponse, requestJson } from '../../api/client';
import { saveWordChapter } from '../../api/reportChapters';
import type { ReportAuthoringState } from '../../api/reportAuthoring';
import { WordChapterEditor } from './WordChapterEditor';

vi.mock('../../api/client', async importActual => ({
  ...await importActual<typeof import('../../api/client')>(), requestBlobResponse:vi.fn(), requestJson:vi.fn(),
}));
vi.mock('../../api/reportChapters', () => ({ saveWordChapter:vi.fn(), getChapterPatterns:async () => [] }));

const state = {project_id:'p', revision:7, context:{steps:[]}, outputs:[{output_id:'copy', file_name:'Draft.docx'}],
  sources:[{source_id:'project',role:'photo',file_name:'Side.jpg',download_url:'/side'}]} as ReportAuthoringState;
const paragraph = (id:string, text:string) => ({id, kind:'paragraph' as const, editable:true, text});
const receipt = 'Samples were received at the laboratory on [To be confirmed]. Inspect each part.';
const chapter = {id:'samples', number:3, title:'3. Sample description', blocks:[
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
  vi.mocked(saveWordChapter).mockResolvedValue(state);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it('edits the receipt in its sentence, named sample cells, notes and figure together through the text save', async () => {
  show();
  edit('Date received','May 20, 2026');
  edit('Description','Receptacle');
  expect(screen.getByText('A1')).toBeTruthy();
  edit('Description text 1','Checked');
  edit('Figure caption 1','Figure 1: Incoming samples');
  save();
  await waitFor(() => expect(changed).toHaveBeenCalledWith(state));
  expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'samples',[
    {id:'date',text:receipt.replace('[To be confirmed]','May 20, 2026')},
    {id:'parts',rows:[['Description','Part #'],['Receptacle','A1']]},
    {id:'note',text:'Checked'}, {id:'figure',text:'Figure 1: Incoming samples'},
  ],undefined);
});

it('keeps ambiguous receipt dates editable as a whole and preserves protected text', async () => {
  show({...chapter,blocks:[paragraph('date','Samples were received on May 1, 2026 and May 2, 2026.'),
    {...paragraph('locked','Original field'),editable:false}],sample_photos:[]});
  expect(screen.queryByLabelText('Date received')).toBeNull();
  expect(screen.getByText('Original field')).toBeTruthy();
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
