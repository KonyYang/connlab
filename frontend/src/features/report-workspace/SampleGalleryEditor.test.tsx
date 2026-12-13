import { useState } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { requestBlobResponse } from '../../api/client';
import type { ReportSource } from '../../api/reportAuthoring';
import { alignPhotoPlan, appendPhotoPlan, type PhotoPlan } from '../../api/sampleGallery';
import { SampleGallery } from './SampleGallery';

vi.mock('../../api/client', async importActual => ({
  ...await importActual<typeof import('../../api/client')>(), requestBlobResponse:vi.fn(),
}));

const samples = [
  {id:'a',row:1,part:'REC',description:'Receptacle',originalRow:1},
  {id:'b',row:2,part:'HDR',description:'Header',originalRow:2},
];
const project = ['Top.jpg','Side.jpg'].map((file_name,i) =>
  ({file_name,role:'photo',source_id:'source-' + i,download_url:'/' + file_name} as ReportSource));
const local = ['Connector.png','Header.png','Receptacle.png'].map(name => new File(['photo'],name,{type:'image/png'}));
const original: PhotoPlan = {groups:[{
  layout:'auto',caption:'Power connectors',photos:[{slot_id:'photo-2',caption:'Assembly'}],
}]};

function show(initial: PhotoPlan, sources: ReportSource[] = []) {
  const changed = vi.fn();
  function Harness() {
    const [plan,setPlan] = useState(initial);
    return <SampleGallery projectId="project" outputId="rev" plan={plan} samples={samples} sources={sources}
      change={next => { setPlan(next); changed(next); }} />;
  }
  render(<Harness />);
  return {changed, plan:() => changed.mock.lastCall?.[0] as PhotoPlan};
}
function click(name: string) {
  fireEvent.click(screen.getByRole('button',{name}));
}
function upload(...files: File[]) {
  fireEvent.change(screen.getByLabelText('Local sample photos'),{target:{files}});
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.stubGlobal('URL',class extends URL {
    static createObjectURL = vi.fn(() => 'blob:photo');
    static revokeObjectURL = vi.fn();
  });
  vi.mocked(requestBlobResponse).mockResolvedValue({blob:local[0],fileName:'preview.png'});
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it('adds a local batch, links multiple samples, switches the Word layout and splits or merges captions', async () => {
  const {plan} = show({groups:[]});
  click('Add photos');
  upload(...local);
  await screen.findByAltText('Figure 3 · Receptacle.png');
  expect(screen.getByText('Figures 1~3:')).toBeTruthy();
  expect(screen.getByText('Auto · 1 + 2')).toBeTruthy();
  fireEvent.paste(screen.getByLabelText('Figures 1~3:'),{clipboardData:{getData:() => 'Figures 7~9: Combined'}});
  fireEvent.change(screen.getByLabelText('Layout for group 1'),{target:{value:'single'}});
  expect(plan().groups[0].layout).toBe('single');
  click('Options for Figure 1');
  fireEvent.click(screen.getByLabelText(/Sample 1 · REC/));
  fireEvent.click(screen.getByLabelText(/Sample 2 · HDR/));
  fireEvent.change(screen.getByLabelText('Photo label'),{target:{value:'Mated pair'}});
  click('Split after this photo');
  expect((screen.getByLabelText('Figure 1:') as HTMLTextAreaElement).value).toBe('Combined');
  fireEvent.change(screen.getByLabelText('Figures 2&3:'),{target:{value:'Test boards'}});
  click('Merge with previous');
  const body = new FormData();
  const saved = appendPhotoPlan(body,alignPhotoPlan(plan(),samples));
  expect(saved.groups[0].caption).toBe('Combined / Test boards');
  expect(saved.groups[0].photos[0]).toMatchObject({
    caption:'Mated pair',file_index:0,sample_rows:[{row:1,part:'REC'},{row:2,part:'HDR'}],
  });
  expect(body.getAll('files')).toEqual(local);
});

it('adds project photos in selection order and retains the original slot on replacement', async () => {
  const {plan,changed} = show(original,project);
  await screen.findByAltText('Figure 1 · Assembly');
  click('Add group');
  fireEvent.keyDown(screen.getByRole('dialog'),{key:'Escape'});
  expect(changed).not.toHaveBeenCalled();
  click('Add group');
  fireEvent.click(screen.getByLabelText('Side.jpg'));
  fireEvent.click(screen.getByLabelText('Top.jpg'));
  click('Add selected (2)');
  await screen.findByAltText('Figure 2 · Side.jpg');
  expect(plan().groups[1].photos.map(item => item.source_id)).toEqual(['source-1','source-0']);
  click('Options for Figure 1');
  click('Replace');
  fireEvent.click(screen.getByLabelText('Top.jpg'));
  click('Replace photo');
  expect(plan().groups[0].photos[0]).toMatchObject({source_id:'source-0',replaced_slot_id:'photo-2',caption:'Assembly'});
  expect(plan().groups[0].photos[0].slot_id).toBeUndefined();
  click('Undo');
  expect(plan().groups[0]).toEqual(original.groups[0]);
  await waitFor(() => expect(URL.revokeObjectURL).toHaveBeenCalled());
});

it('moves photos by drag and by button, then permits explicit deletion through zero photos', async () => {
  const {plan} = show({groups:[]});
  fireEvent.drop(screen.getByRole('region',{name:'Sample photos'}),{dataTransfer:{files:local.slice(0,2)}});
  await screen.findByAltText('Figure 2 · Header.png');
  const dataTransfer = {types:['application/x-connlab-photo'],setData:vi.fn(),files:[]};
  const [first,last] = screen.getAllByRole('article');
  fireEvent.dragStart(within(first).getByTitle('Drag to reorder'),{dataTransfer});
  fireEvent.dragOver(last,{dataTransfer});
  fireEvent.drop(last,{dataTransfer});
  expect(plan().groups[0].photos[0].file).toBe(local[1]);
  click('Options for Figure 2');
  click('Move earlier');
  expect(document.activeElement).toBe(screen.getByRole('button',{name:'Options for Figure 1'}));
  expect(plan().groups[0].photos[0].file).toBe(local[0]);
  click('Options for Figure 2');
  click('Remove');
  expect(screen.getByLabelText('Figure 1:')).toBeTruthy();
  click('Options for Figure 1');
  click('Remove');
  expect(appendPhotoPlan(new FormData(),plan())).toEqual({groups:[]});
  expect(document.activeElement).toBe(screen.getByRole('button',{name:'Add photos'}));
  click('Undo');
  expect(plan().groups[0].photos[0].file).toBe(local[0]);
});

it('keeps annotated groups in place and rejects invalid files before dirtying the editor', async () => {
  const annotated = {...original.groups[0],locked:true};
  const {plan,changed} = show({groups:[annotated]});
  await screen.findByAltText('Figure 1 · Assembly');
  click('Options for Figure 1');
  expect(screen.queryByRole('button',{name:'Remove'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Replace'})).toBeNull();
  click('Add group');
  upload(new File(['doc'],'Notes.txt'));
  expect(screen.getByRole('alert').textContent).toMatch(/PNG or JPEG/);
  expect(changed).not.toHaveBeenCalled();
  click('Add group');
  upload(local[0]);
  expect(screen.queryByRole('button',{name:'Merge with previous'})).toBeNull();
  expect(plan().groups[0]).toEqual(annotated);
  expect(plan().groups[1].photos[0].file).toBe(local[0]);
});

it('moves a photo across groups, retaining labels and sample links, with the keyboard alternative', async () => {
  const {plan} = show({groups:[{
    layout:'pairs',caption:'Connector',photos:[
      {slot_id:'photo-1',caption:'A',sample_rows:[{row:1,part:'REC'}]},{slot_id:'photo-2',caption:'B'},
    ],
  },{layout:'auto',caption:'Boards',photos:[{slot_id:'photo-3',caption:'C'}]}]});
  await screen.findByAltText('Figure 3 · C');
  const dataTransfer = {types:['application/x-connlab-photo'],setData:vi.fn(),files:[]};
  const [first,,last] = screen.getAllByRole('article');
  fireEvent.dragStart(within(first).getByTitle('Drag to reorder'),{dataTransfer});
  fireEvent.dragOver(last,{dataTransfer});
  fireEvent.drop(last,{dataTransfer});
  expect(plan().groups.map(g => g.photos.map(p => p.caption))).toEqual([['B'],['A','C']]);
  await screen.findByAltText('Figure 2 · A');
  expect(plan().groups.map(g => g.caption)).toEqual(['Connector','Boards']);
  click('Options for Figure 2');
  click('Move to previous group');
  expect(plan().groups.map(g => g.photos.map(p => p.caption))).toEqual([['B','A'],['C']]);
  await screen.findByAltText('Figure 2 · A');
  expect(alignPhotoPlan(plan(),samples).groups[0].photos[1].sample_rows).toEqual([{row:1,part:'REC'}]);
  click('Options for Figure 3');
  click('Move to previous group');
  expect(plan().groups.map(g => g.caption)).toEqual(['Connector / Boards']);
  await screen.findByAltText('Figure 3 · C');
});

it('never silently discards a manually titled empty group when only one placeholder is filled', async () => {
  const {plan} = show({groups:[
    {caption:'Main',photos:[],layout:'auto'},
    {caption:'Additional view',photos:[],layout:'auto'},
  ]});
  click('Add photos to group 1');
  upload(local[0]);
  await screen.findByAltText('Figure 1 · Connector.png');
  expect(() => appendPhotoPlan(new FormData(),plan())).toThrow('group 2');
  click('Remove empty caption 2');
  expect(appendPhotoPlan(new FormData(),plan()).groups.map(g => g.caption)).toEqual(['Main']);
});
