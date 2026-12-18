import { useState } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { requestBlobResponse } from '../../api/client';
import type { ReportSource } from '../../api/reportAuthoring';
import { alignPhotoPlan, appendPhotoPlan, type PhotoPlan } from '../../api/sampleGallery';
import { SampleGallery } from './SampleGallery';
import { PhotoCaptionTemplates } from './PhotoCaptionTemplates';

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

function show(initial: PhotoPlan, sources: ReportSource[] = [], results=false) {
  const changed = vi.fn();
  function Harness() {
    const [plan,setPlan] = useState(initial);
    return <SampleGallery resultGroup={results ? {id:'group',label:'1',rows:['Visual Examination','Thermal Shock'].map(test=>
      ({test,row_id:test,token:'1',description:'',requirement:'',qualitative:true}))} : undefined}
      product={results ? 'CPI-500 Rec' : undefined} projectId="project" outputId="rev" plan={plan} samples={samples} sources={sources}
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

function choices(tests?: string[]) {
  const group=tests && {id:'g',label:'Group 1',rows:tests.map((test,i)=>
    ({test,row_id:String(i),token:String(i+1),description:'',requirement:'',qualitative:true}))};
  const insert=vi.fn();
  render(<PhotoCaptionTemplates context={{group,samples:[{...samples[0],description:'CPI-500 Rec'}]}}
    index={0} insert={insert}/>);
  expect(insert).not.toHaveBeenCalled();
  const select=screen.getByLabelText('Caption template for photo group 1') as HTMLSelectElement;
  return Array.from(select.options,option=>option.value).filter(Boolean);
}

it('offers sample captions only for the described product and its known connector type',()=>{
  const items=choices();
  expect(items).toContain('CPI-500 Rec Receptacles');
  expect(items.join(' ')).not.toMatch(/Plugs|Headers|Testing/);
});

it('prioritizes the actual test and its final inspection across repeated steps and Test/Testing variants',()=>{
  const items=choices(['Visual Examination','Thermal Shock','Thermal Shock Test','Thermal Shock Testing','Visual Inspection']);
  expect(items.slice(0,2)).toEqual(['Setup of Thermal Shock Testing','Visual Examination of Samples after Thermal Shock Testing']);
  expect(items.filter(value=>value.startsWith('Setup'))).toHaveLength(1);
  expect(items.join('\n')).not.toMatch(/Group 1 Testing|Test Testing|Testing Testing|Visual (Examination|Inspection) Testing/);
});

it('keeps visual-only groups free of setup and self-referencing process captions',()=>{
  const items=choices(['Initial Visual Inspection','Examination of Product','Final Inspection','Visual Examination','外观检查']);
  expect(items).toContain('Visual Examination of Samples');
  expect(items.join('\n')).not.toMatch(/Setup|after |before |during /i);
});

it('offers a group-level inspection for mixed qualification tests without inventing a group setup',()=>{
  const items=choices(['Examination of Product','LLCR','Thermal Shock','LLCR','Examination of Product']);
  expect(items).toContain('Visual Examination of Samples after Group 1 Testing');
  expect(items.filter(value=>value.startsWith('Setup'))).toEqual(['Setup of LLCR Testing','Setup of Thermal Shock Testing']);
  expect(items.join('\n')).not.toMatch(/Group Group|Examination of Product Testing/);
});

it('chooses real test wording, keeps manual captions on undo, rotates with Word and moves a whole group',async()=>{
  const {plan}=show({start:3,groups:[{layout:'auto',caption:'Manual setup',photos:[
    {slot_id:'photo-3',caption:'Setup',rotation:5400000},{slot_id:'photo-4',caption:'Rack'},
  ]}]},[],true);
  const setup='Setup of Thermal Shock Testing';
  const after='Visual Examination of Samples after Thermal Shock Testing';
  const template=(group:number,text:string)=>fireEvent.change(screen.getByLabelText('Caption template for photo group '+group),{target:{value:text}});
  expect(screen.getByLabelText('Figures 3&4:')).toHaveProperty('value','Manual setup');
  template(1,setup);
  expect(plan().groups[0].caption).toBe(setup);
  click('Undo');
  expect(plan().groups[0].caption).toBe('Manual setup');
  template(1,setup);
  click('Options for Figure 3');
  click('Rotate Figure 3 clockwise');
  expect((await screen.findByAltText('Figure 3 · Setup')).parentElement!.style.getPropertyValue('--photo-angle')).toBe('180deg');
  click('Add group');
  fireEvent.change(screen.getByLabelText('Local result photos'),{target:{files:local}});
  template(2,after);
  expect(screen.getByText('Auto · 3')).toBeTruthy();
  expect(screen.getByLabelText('Figures 5~7:')).toHaveProperty('value',after);
  click('Move photo group 2 up');
  await screen.findByAltText('Figure 6 · Setup');
  expect(screen.getByLabelText('Figures 3~5:')).toHaveProperty('value',after);
  const saved=appendPhotoPlan(new FormData(),plan());
  expect(saved.groups[1]).toMatchObject({caption:setup,photos:[{slot_id:'photo-3',rotation_degrees:90},{slot_id:'photo-4'}]});
  expect(saved.groups[1].photos[0]).not.toHaveProperty('rotation');
});

it('requests only nearby Word thumbnails and cancels a pending read when leaving the group',async()=>{
  let near!:()=>void;
  const disconnect=vi.fn();
  vi.stubGlobal('IntersectionObserver',class {
    constructor(callback:(entries:{isIntersecting:boolean}[])=>void) {
      near=()=>callback([{isIntersecting:true}]);
    }
    observe() {}
    disconnect=disconnect;
  });
  vi.mocked(requestBlobResponse).mockReturnValueOnce(new Promise(()=>{}));
  show(original,[],true);
  expect(requestBlobResponse).not.toHaveBeenCalled();
  await act(async()=>near());
  expect(requestBlobResponse).toHaveBeenCalledOnce();
  const [url,options]=vi.mocked(requestBlobResponse).mock.calls[0];
  expect(url).toMatch(/outputs\/rev\/photos\/photo-2\?thumbnail=true$/);
  expect(disconnect).toHaveBeenCalledOnce();
  cleanup();
  expect(options?.signal?.aborted).toBe(true);
});

it('shows the retained source on reopen but keeps the Word slot instead of inserting or submitting the source again',async()=>{
  const saved:PhotoPlan={groups:[{layout:'auto',caption:'Test setup',photos:[
    {slot_id:'photo-3',caption:'',linked_source_id:'source-0'},
  ]}]};
  const {changed}=show(saved,project,true);
  await screen.findByAltText('Figure 1 · Top.jpg');
  click('Add photos');
  fireEvent.click(screen.getByLabelText('Top.jpg'));
  click('Add selected (1)');
  expect(screen.getByRole('alert').textContent).toMatch(/already/);
  expect(changed).not.toHaveBeenCalled();
  const body=new FormData();
  const encoded=JSON.parse(JSON.stringify(appendPhotoPlan(body,saved)));
  expect(encoded.groups[0].photos).toEqual([{slot_id:'photo-3',caption:''}]);
  expect(body.has('files')).toBe(false);
});

it('rejects a duplicate source or local photo before changing the current test group',async()=>{
  const {changed}=show({groups:[]},project,true);
  click('Add photos');
  fireEvent.click(screen.getByLabelText('Top.jpg'));
  click('Add selected (1)');
  await screen.findByAltText('Figure 1 · Top.jpg');
  click('Add photos');
  fireEvent.click(screen.getByLabelText('Top.jpg'));
  click('Add selected (1)');
  expect(screen.getByRole('alert').textContent).toMatch(/already/);
  fireEvent.change(screen.getByLabelText('Local result photos'),{target:{files:[local[0],local[0]]}});
  expect(changed).toHaveBeenCalledOnce();
});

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
