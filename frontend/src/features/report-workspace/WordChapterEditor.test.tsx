import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import * as api from '../../api/reportChapters';
import '../../api/runtime.testHelpers';
import type { ReportAuthoringState } from '../../api/reportAuthoring';
import { WordChapterEditor } from './WordChapterEditor';
import * as coverageApi from '../../api/reportAuthoringBatch';

vi.mock('../../api/reportAuthoringBatch', () => ({ getReportCoverage:vi.fn() }));

vi.mock('../../api/reportChapters', () => ({ previewConclusion:vi.fn(), saveWordChapter:vi.fn(), getChapterPatterns:vi.fn(),
  inspectChapterPatterns:vi.fn(), saveChapterPattern:vi.fn() }));

const step = { group_id:'g3', row_id:'force', step_token:'5', group_label:'Group 3', test_item:'Mating and unmating' };
const state = { project_id:'p', revision:7, context:{steps:[step], matrix_id:'matrix',dl_number:'DL'},
  sources:[], mappings:[], outputs:[{output_id:'copy',file_name:'Internal Rev_A.docx',artifact:{sha256:'a'.repeat(64)}}] } as ReportAuthoringState;
const chapter: api.ReportChapter = { id:'head', title:'2. CONCLUSIONS',number:2,
  blocks:[{id:'b1',editable:true,kind:'paragraph',text:'Summary follows.'}],
  review:{scope:[],source_ids:[],note:'',status:'stale'} };

beforeEach(() => {
  vi.resetAllMocks(); vi.mocked(api.getChapterPatterns).mockResolvedValue([]);
  vi.mocked(coverageApi.getReportCoverage).mockResolvedValue({rows:[],matrix_id:'matrix'} as coverageApi.ReportCoverage);
});
afterEach(cleanup);

const header: api.ReportChapter = {
  id: 'header', number: 0, title: '0. Header',
  blocks: [
    ...[
      ['number', 'Report no.', 'report_number', 'DL-004'],
      ['tester', 'Tested by', 'tested_by', 'Even Yang'],
      ['preparer', 'Prepared by / title', 'prepared_by', 'Even Yang\nLab Test Engineer'],
      ['approver', 'Approved by / title', 'approved_by', 'Gentle Zeng\nLab Manager'],
    ].map(([id, label, field_key, text]): api.ReportHeaderField => ({
      id, label, field_key, text, kind: 'paragraph', editable: true, header_area: 'first', header_variant: 'Section 1 · First page',
    })),
    {id:'repeated', kind:'paragraph', editable:false, header_area:'continuation', header_variant:'Section 1 · Default header',
      field_key:'linked_report_number', label:'Report no.', text:'Report No. DL-004', linked_field_id:'number',
      linked_prefix:'Report No. ', linked_suffix:''},
    {id:'note', kind:'paragraph', editable:true, header_area:'continuation', header_variant:'Section 2 · Even pages',
      field_key:'text', label:'Header text', text:'Internal copy'},
  ],
};

it('edits individual header fields and previews the shared number in its Word style', async () => {
  const changed = vi.fn();
  vi.mocked(api.saveWordChapter).mockRejectedValueOnce(new Error('Current copy changed.')).mockResolvedValueOnce(state);
  render(<WordChapterEditor state={state} chapter={header} projectId="p" disabled={false} onChanged={changed} />);
  expect(screen.queryByText('Word paragraph or table')).toBeNull();
  expect(screen.getByText('Report No. DL-004')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Report no.'), {target:{value:'DL-004A'}});
  expect(screen.getByText('Report No. DL-004A')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Approved by / title'), {target:{value:'Alex Zhou\nLab Manager'}});
  expect(screen.getByLabelText('Prepared by / title')).toHaveProperty('value','Even Yang\nLab Test Engineer');
  expect(screen.getByLabelText('Tested by')).toHaveProperty('value','Even Yang');
  fireEvent.change(screen.getByLabelText('Header text'), {target:{value:'Interim copy'}});
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  expect(await screen.findByRole('alert')).toHaveProperty('textContent','Current copy changed.');
  expect(screen.getByLabelText('Header text')).toHaveProperty('value','Interim copy');
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(() => expect(changed).toHaveBeenCalledWith(state));
  expect(api.saveWordChapter).toHaveBeenLastCalledWith('p','copy',7,'header',[
    {id:'number',text:'DL-004A'}, {id:'approver',text:'Alex Zhou\nLab Manager'}, {id:'note',text:'Interim copy'},
  ], undefined);
  expect(changed).toHaveBeenCalledWith(state);
  expect(api.getChapterPatterns).not.toHaveBeenCalled();
});

function sourcedHeader(values:Record<string,string>={}):api.ReportChapter {
  const entries={
    report_number:'DL-old',title:'Old project',requestor:'Old requestor',
    dates_tested:'03/Dec/2026 to 05/Dec/2026',report_date:'06/Dec/2026',tested_by:'Alex;  Pat',
    prepared_by:'Original author',prepared_title:'Lab Test Engineer',approved_by:'Earlier reviewer',approved_title:'Director',
    ...values,
  };
  return {...header,header:{source_sha256:'project-token',basic_confirmed:false,pending:true,
    project:{report_number:'DL-new',title:'Current project',requestor:'New requestor'},
    word_values:{report_number:'DL-new Rev.B',repeated:'Report No. DL-new Rev.B'},
    editable_word_fields:{title:'title',requestor:'requestor'},
    schedule:{start:'2026-11-20',end:'2026-11-22',report_date:'2026-11-23'},
    leader:'Current leader',approver:{name:'Default reviewer',title:'Manager'}},
    blocks:[...Object.entries(entries).map(([key,text]):api.ReportHeaderField=>({
      id:key,kind:'paragraph',editable:true,field_key:key,label:key,header_area:'first',header_variant:'First page',text,
    })),{...header.blocks[4] as api.ReportHeaderField,linked_field_id:'report_number'},header.blocks[5]]};
}

function renderHeader(chapter:api.ReportChapter,disabled=false) {
  const changed=vi.fn(),dirty=vi.fn();
  vi.mocked(api.saveWordChapter).mockResolvedValue(state);
  render(<WordChapterEditor state={state} chapter={chapter} projectId="p" disabled={disabled}
    onChanged={changed} onDirtyChange={dirty}/>);
  return {changed,dirty};
}

it('keeps continuation numbers and notes off the live header form',()=>{
  const chapter=sourcedHeader();
  chapter.blocks.push({id:'alias',kind:'paragraph',editable:true,field_key:'header_text',label:'Report no.',
    header_area:'continuation',header_variant:'Legacy page',text:'DL-2026-09-002A Rev.B | Page 2',report_number_alias:true});
  renderHeader(chapter);
  expect(screen.queryByText('Continuation headers')).toBeNull();
  expect(screen.queryByText('DL-2026-09-002A Rev.B | Page 2')).toBeNull();
  expect(screen.queryByDisplayValue('DL-2026-09-002A Rev.B | Page 2')).toBeNull();
  expect(screen.queryByLabelText('Header text')).toBeNull();
});

it('edits Title and Requestor from Word independently of Basic Information and preserves long text on return',async()=>{
  const chapter=sourcedHeader();
  chapter.header!.pending=false;
  const {changed}=renderHeader(chapter);
  const identity=within(screen.getByRole('region',{name:'Report identity'}));
  expect(identity.queryByText('Report no.')).toBeNull();
  expect(identity.getByRole('textbox',{name:'LTR'})).toMatchObject({value:'DL-new',readOnly:true});
  for (const text of ['Project details','Basic Information','Unconfirmed','Current project','New requestor']) {
    expect(screen.queryByText(text)).toBeNull();
  }
  const title=screen.getByRole('textbox',{name:'Title'});
  const requestor=screen.getByRole('textbox',{name:'Requestor'});
  expect(title).toHaveProperty('value','Old project');
  expect(requestor).toHaveProperty('value','Old requestor');
  const longTitle='Qualification of a stacked connector assembly '.repeat(6).trim();
  fireEvent.change(title,{target:{value:longTitle}});
  fireEvent.change(requestor,{target:{value:'Lab contact'}});
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledExactlyOnceWith('p','copy',7,'header',[
    {id:'title',text:longTitle},{id:'requestor',text:'Lab contact'},
  ],undefined,undefined,'project-token');
  cleanup();
  renderHeader(sourcedHeader({title:longTitle,requestor:'Lab contact'}));
  expect(screen.getByLabelText('Title')).toHaveProperty('value',longTitle);
  expect(screen.getByLabelText('Requestor')).toHaveProperty('value','Lab contact');
});

it('leaves the Word fields readable but disabled on a protected report',()=>{
  renderHeader(sourcedHeader(),true);
  for (const label of ['Title','Requestor','Test start']) expect(screen.getByLabelText(label).matches(':disabled')).toBe(true);
});

it('keeps invalid pasted text visible until corrected without writing an extra Word paragraph',async()=>{
  const {changed}=renderHeader(sourcedHeader());
  const title=screen.getByLabelText('Title');
  fireEvent.change(title,{target:{value:'Two\nlines'}});
  expect(screen.getByRole('alert').textContent).toMatch(/line breaks/);
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  expect(api.saveWordChapter).not.toHaveBeenCalled();
  expect(title).toHaveProperty('value','Two\nlines');
  fireEvent.change(title,{target:{value:'Two lines'}});
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(changed).toHaveBeenCalled());
});

it('does not guess a Word target when the mapping is absent or a second cover repeats the title',()=>{
  const chapter=sourcedHeader();
  delete chapter.header!.editable_word_fields!.requestor;
  const field=chapter.blocks.find(block=>block.id==='title') as api.ReportHeaderField;
  chapter.blocks.push({...field,id:'second-title',header_variant:'Second cover',text:'Second title'});
  renderHeader(chapter);
  expect(screen.queryByRole('textbox',{name:'Title'})).toBeNull();
  expect(screen.queryByRole('textbox',{name:'Requestor'})).toBeNull();
  expect(screen.getByText('Old project')).toBeTruthy();
  expect(screen.getByText('Second title')).toBeTruthy();
  expect(screen.getByText('Old requestor')).toBeTruthy();
});

it('writes the exact Tested by text including punctuation, repeated names, spaces and line breaks',async()=>{
  const {changed}=renderHeader(sourcedHeader());
  const tester=screen.getByRole('textbox',{name:'Tested by'});
  expect(tester).toHaveProperty('value','Alex;  Pat');
  expect(screen.queryByRole('button',{name:'Add tester'})).toBeNull();
  const text='  Alex;  Pat / Alex, ALEX\nPat，Robin  ';
  fireEvent.change(tester,{target:{value:text}});
  fireEvent.blur(tester);
  expect(tester).toHaveProperty('value',text);
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'header',[{id:'tested_by',text}],undefined,undefined,'project-token');
});

it('saves a pending report number without fabricating title or requestor edits',async()=>{
  const {dirty,changed}=renderHeader(sourcedHeader());
  expect(screen.getByLabelText('Title')).toHaveProperty('value','Old project');
  expect(screen.getByLabelText('Requestor')).toHaveProperty('value','Old requestor');
  expect(screen.queryByDisplayValue('DL-old')).toBeNull();
  expect(screen.getByLabelText('Test start')).toHaveProperty('value','2026-12-03');
  expect(screen.getByLabelText('Test end')).toHaveProperty('value','2026-12-05');
  expect(screen.getByLabelText('Date of report')).toHaveProperty('value','2026-12-06');
  expect(screen.getByDisplayValue('Original author')).toBeTruthy();
  expect(screen.getByDisplayValue('Earlier reviewer')).toBeTruthy();
  expect(dirty).toHaveBeenLastCalledWith(false);
  expect(api.saveWordChapter).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledExactlyOnceWith('p','copy',7,'header',[],undefined,undefined,'project-token');
});

it('edits actual dates without a manual Schedule action and validates their order',async()=>{
  const {changed}=renderHeader(sourcedHeader());
  expect(screen.queryByRole('button',{name:'Use Schedule dates'})).toBeNull();
  fireEvent.change(screen.getByLabelText('Test start'),{target:{value:'2026-12-08'}});
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  expect(screen.getByText(/Test end cannot be before test start/)).toBeTruthy();
  expect(api.saveWordChapter).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('Test start'),{target:{value:'2026-12-04'}});
  expect(screen.getByLabelText('Test end')).toHaveProperty('value','2026-12-05');
  fireEvent.change(screen.getByLabelText('Date of report'),{target:{value:'2026-12-07'}});
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'header',expect.arrayContaining([
    {id:'dates_tested',text:'04/Dec/2026 to 05/Dec/2026'},{id:'report_date',text:'07/Dec/2026'},
  ]),undefined,undefined,'project-token');
});

it('preserves a multi-period Word date and unedited tester spelling when changing another header field',async()=>{
  const legacy='01/Dec/2026 to 02/Dec/2026, 04/Dec/2026 to 05/Dec/2026';
  const chapter=sourcedHeader({dates_tested:legacy});
  chapter.header!.schedule=null;
  const {changed}=renderHeader(chapter);
  expect(screen.getByDisplayValue(legacy)).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Prepared by'),{target:{value:'Another author'}});
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'header',[{id:'prepared_by',text:'Another author'}],undefined,undefined,'project-token');
});

it('adds and validates each period, removes a middle period and writes one Word line per remaining pair',async()=>{
  const {changed}=renderHeader(sourcedHeader());
  const add=screen.getByRole('button',{name:'Add test period'});
  fireEvent.click(add);
  fireEvent.click(add);
  await waitFor(()=>expect(document.activeElement).toBe(screen.getByLabelText('Test start 2')));
  expect(screen.queryByLabelText('Test start 3')).toBeNull();
  fireEvent.change(screen.getByLabelText('Test start 2'),{target:{value:'2026-12-09'}});
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  expect(api.saveWordChapter).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText('Test end 2'),{target:{value:'2026-12-07'}});
  expect(screen.getByRole('alert').textContent).toMatch(/Test end cannot be before test start/);
  fireEvent.change(screen.getByLabelText('Test end 2'),{target:{value:'2026-12-11'}});
  fireEvent.click(add);
  fireEvent.change(screen.getByLabelText('Test start 3'),{target:{value:'2026-12-15'}});
  fireEvent.change(screen.getByLabelText('Test end 3'),{target:{value:'2026-12-15'}});
  fireEvent.click(screen.getByRole('button',{name:'Remove test period 2'}));
  await waitFor(()=>expect(document.activeElement).toBe(screen.getByLabelText('Test start 2')));
  expect(screen.getByLabelText('Test start 2')).toHaveProperty('value','2026-12-15');
  expect(screen.getByText(/before the test end/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'header',[
    {id:'dates_tested',text:'03/Dec/2026 to 05/Dec/2026\n15/Dec/2026 to 15/Dec/2026'},
  ],undefined,undefined,'project-token');
});

it.each([';  ','\n','；',';\n\n'])('reads simple periods separated by %j and preserves their Word text when the report date changes',async separator=>{
  const original='01/Dec/2026 to 02/Dec/2026'+separator+'2026-12-05 to 2026-12-06';
  const {changed}=renderHeader(sourcedHeader({dates_tested:original}));
  expect(screen.getByLabelText('Test end 2')).toHaveProperty('value','2026-12-06');
  expect(screen.queryByLabelText('Test start 3')).toBeNull();
  fireEvent.change(screen.getByLabelText('Date of report'),{target:{value:'2026-12-08'}});
  expect(screen.getByLabelText('Test start 2')).toHaveProperty('value','2026-12-05');
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'header',[{id:'report_date',text:'08/Dec/2026'}],undefined,undefined,'project-token');
});

it('restores the original formatting when a newly entered extra period is removed',async()=>{
  const {changed}=renderHeader(sourcedHeader({dates_tested:'2026-12-03 – 2026-12-05'}));
  fireEvent.click(screen.getByRole('button',{name:'Add test period'}));
  fireEvent.change(screen.getByLabelText('Test start 2'),{target:{value:'2026-12-10'}});
  fireEvent.change(screen.getByLabelText('Date of report'),{target:{value:'2026-12-08'}});
  expect(screen.getByLabelText('Test start 2')).toHaveProperty('value','2026-12-10');
  fireEvent.click(screen.getByRole('button',{name:'Remove test period 2'}));
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'header',[{id:'report_date',text:'08/Dec/2026'}],undefined,undefined,'project-token');
});

it('recovers an unfinished extra period from the draft and discards it without changing the original Word entry',async()=>{
  const props={state:{...state,live:{status:'preparing'}} as ReportAuthoringState,projectId:'period-recovery',
    chapter:sourcedHeader(),disabled:false,onChanged:vi.fn()};
  const page=render(<WordChapterEditor {...props}/>);
  fireEvent.click(screen.getByRole('button',{name:'Add test period'}));
  fireEvent.change(screen.getByLabelText('Test start 2'),{target:{value:'2026-12-10'}});
  page.unmount();
  render(<WordChapterEditor {...props}/>);
  expect(screen.getByLabelText('Test start 2')).toHaveProperty('value','2026-12-10');
  expect(screen.getByLabelText('Test end 2')).toHaveProperty('value','');
  fireEvent.click(screen.getByRole('button',{name:'Discard edits'}));
  expect(screen.queryByLabelText('Test start 2')).toBeNull();
  expect(api.saveWordChapter).not.toHaveBeenCalled();
});

it('leaves annotated periods untouched until the user elects to replace the Word text',()=>{
  const original='27–30 Nov (lot A); retest pending';
  const {dirty}=renderHeader(sourcedHeader({dates_tested:original}));
  expect(screen.getByLabelText('Dates tested')).toHaveProperty('value',original);
  fireEvent.click(screen.getByRole('button',{name:'Use date pickers'}));
  expect(dirty).toHaveBeenLastCalledWith(false);
  fireEvent.click(screen.getByRole('button',{name:'Keep original text'}));
  expect(screen.getByLabelText('Dates tested')).toHaveProperty('value',original);
});

it.each(['Senior specialist','Engineer'])('preserves the historic title %s and offers only the two lab titles',async legacy=>{
  const {changed}=renderHeader(sourcedHeader({tested_by:'',prepared_title:legacy}));
  const title=screen.getByRole('combobox',{name:'Prepared by title'});
  expect(title).toHaveProperty('value',legacy);
  expect(title.getAttribute('title')).toBe(legacy);
  expect(within(title).getAllByRole('option').map(option=>option.textContent)).toEqual(['Lab Test Engineer','Lab Test Technician']);
  fireEvent.change(screen.getByLabelText('Prepared by title'),{target:{value:'Lab Test Technician'}});
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'header',expect.arrayContaining([
    {id:'prepared_title',text:'Lab Test Technician'},
  ]),undefined,undefined,'project-token');
});

it('shows the configured report title and saves it only on the header save action',async()=>{
  const chapter=sourcedHeader({prepared_title:'[To be confirmed]'});
  chapter.header!.word_values!.prepared_title='Lab Test Technician';
  const {changed}=renderHeader(chapter);
  const title=screen.getByRole('combobox',{name:'Prepared by title'});
  expect(title).toHaveProperty('value','Lab Test Technician');
  expect(within(title).getAllByRole('option').map(option=>option.textContent)).toEqual(['Lab Test Engineer','Lab Test Technician']);
  expect(api.saveWordChapter).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'header',[],undefined,undefined,'project-token');
});

it('keeps the original revision and flags a protected Word value',()=>{
  const chapter=sourcedHeader();
  chapter.header!.needs_word_review=['requestor'];
  delete chapter.header!.word_values!.repeated;
  delete chapter.header!.editable_word_fields!.requestor;
  renderHeader(chapter);
  expect(screen.getByText('DL-new Rev.B')).toBeTruthy();
  expect(screen.getByText('Old requestor')).toBeTruthy();
  expect(screen.getByRole('alert').textContent).toContain('Requestor');
});

it('warns about an early report date without blocking an interim report',async()=>{
  const {changed}=renderHeader(sourcedHeader());
  fireEvent.change(screen.getByLabelText('Date of report'),{target:{value:'2026-12-04'}});
  expect(screen.getByText(/before the test end/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'header',[{id:'report_date',text:'04/Dec/2026'}],undefined,undefined,'project-token');
});

it('retains manual input when a header source changes during save',async()=>{
  renderHeader(sourcedHeader());
  vi.mocked(api.saveWordChapter).mockRejectedValueOnce(new Error('Reload the current project header.'));
  fireEvent.change(screen.getByLabelText('Approved by'),{target:{value:'Revised reviewer'}});
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await screen.findByText('Reload the current project header.');
  expect(screen.getByDisplayValue('Revised reviewer')).toBeTruthy();
  expect(api.saveWordChapter).toHaveBeenCalledTimes(1);
});

it.each([true,false])('keeps a cached title editable only for a safe Word target (mapped=$0)',async mapped=>{
  const chapter=sourcedHeader();
  const draft={...state,live:{status:'preparing'}} as ReportAuthoringState;
  if (!mapped) delete chapter.header!.editable_word_fields!.title;
  const props={state:draft,projectId:'retained-header',disabled:false,onChanged:vi.fn()};
  const previous=render(<WordChapterEditor {...props} chapter={{...chapter,header:undefined}}/>);
  fireEvent.change(screen.getByLabelText('title'),{target:{value:'Earlier typed title'}});
  fireEvent.change(screen.getByLabelText('approved_by'),{target:{value:'My reviewer'}});
  previous.unmount();
  vi.mocked(api.saveWordChapter).mockResolvedValue(draft);
  render(<WordChapterEditor {...props} chapter={chapter}/>);
  if (mapped) expect(screen.getByLabelText('Title')).toHaveProperty('value','Earlier typed title');
  else {
    expect(screen.getByText('Earlier typed title')).toBeTruthy();
    expect(screen.getByRole('button',{name:'Save header'})).toHaveProperty('disabled',true);
    fireEvent.click(screen.getByRole('button',{name:'Discard unavailable edits'}));
  }
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(props.onChanged).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledWith('retained-header','copy',7,'header',[
    ...(mapped?[{id:'title',text:'Earlier typed title'}]:[]),{id:'approved_by',text:'My reviewer'},
  ],undefined,undefined,'project-token');
});

it('recovers an earlier continuation edit without writing it or discarding the editable cover changes',async()=>{
  const chapter=sourcedHeader();
  const draft={...state,live:{status:'preparing'}} as ReportAuthoringState;
  const props={state:draft,projectId:'retained-continuation',disabled:false,onChanged:vi.fn()};
  const previous=render(<WordChapterEditor {...props} chapter={{...chapter,header:undefined}}/>);
  fireEvent.change(screen.getByLabelText('Header text'),{target:{value:'Earlier continuation note'}});
  fireEvent.change(screen.getByLabelText('title'),{target:{value:'Earlier cover title'}});
  previous.unmount();
  vi.mocked(api.saveWordChapter).mockResolvedValue(draft);

  render(<WordChapterEditor {...props} chapter={chapter}/>);
  expect(screen.getByRole('alert').textContent).toContain('Earlier continuation note');
  expect(screen.getByRole('button',{name:'Save header'})).toHaveProperty('disabled',true);
  expect(api.saveWordChapter).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Discard unavailable edits'}));
  expect(screen.getByLabelText('Title')).toHaveProperty('value','Earlier cover title');
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(props.onChanged).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledExactlyOnceWith('retained-continuation','copy',7,'header',[
    {id:'title',text:'Earlier cover title'},
  ],undefined,undefined,'project-token');
});

it('allows editing the report date while preserving unstructured test dates',async()=>{
  const text='27–30 Nov, 04–05 Dec';
  const {changed}=renderHeader(sourcedHeader({dates_tested:text}));
  fireEvent.change(screen.getByLabelText('Date of report'),{target:{value:'2026-12-08'}});
  expect(screen.getByDisplayValue(text)).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Save header'}));
  await waitFor(()=>expect(changed).toHaveBeenCalled());
  expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'header',[{id:'report_date',text:'08/Dec/2026'}],undefined,undefined,'project-token');
});

it('keeps separate date controls for each first-page variant',()=>{
  const chapter=sourcedHeader();
  for (const key of ['dates_tested','report_date']) {
    const field=chapter.blocks.find(item=>item.id===key) as api.ReportHeaderField;
    chapter.blocks.push({...field,id:key+'-other',header_variant:'Second cover'});
  }
  renderHeader(chapter);
  expect(screen.getAllByLabelText('Test start')).toHaveLength(2);
  expect(screen.getAllByLabelText('Date of report')).toHaveLength(2);
});

it('shows when a previous customer copy needs updating after a header edit', () => {
  const prior = {...state.outputs[0], output_id:'customer', parent_output_id:'copy'};
  const current = {...state, customer_outputs:[prior]};
  const props = {chapter: header, projectId:'p', disabled:false, onChanged:vi.fn()};
  const view = render(<WordChapterEditor {...props} state={current} />);
  expect(screen.queryByText(/existing customer copy uses an earlier/i)).toBeNull();
  const revised = {...current, revision:8, outputs:[...current.outputs, {...current.outputs[0], output_id:'updated'}]};
  view.rerender(<WordChapterEditor {...props} state={revised} />);
  expect(screen.getByText(/generate a new customer copy to include the current header/i)).toBeTruthy();
});

it('replaces legacy layout references with current evidence when reviewing Conclusions again', async () => {
  const sources = [{source_id:'old', role:'layout_reference', file_name:'Historical.docx'},
    {source_id:'new', role:'evidence', file_name:'Current.pdf'}] as ReportAuthoringState['sources'];
  vi.mocked(api.saveWordChapter).mockResolvedValue(state);
  render(<WordChapterEditor state={{...state, sources}} chapter={{...chapter,
    review:{...chapter.review!, source_ids:['old']}}} projectId="p" disabled={false} onChanged={vi.fn()} />);
  fireEvent.click(screen.getByLabelText('Confirm conclusion against selected evidence'));
  fireEvent.click(screen.getByRole('button',{name:'Select all Matrix steps'}));
  fireEvent.click(screen.getByText('Supporting source reports'));
  expect(screen.queryByLabelText('Historical.docx')).toBeNull();
  fireEvent.click(screen.getByLabelText('Current.pdf'));
  fireEvent.click(screen.getByRole('button',{name:'Save chapter'}));
  await screen.findByText('Chapter saved.');
  expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'head',[],expect.objectContaining({source_ids:['new']}));
});

it('keeps text after a stale write, saves exact target with scoped evidence on retry', async () => {
  const changed = vi.fn(); const dirty = vi.fn();
  vi.mocked(api.saveWordChapter).mockRejectedValueOnce(new Error('Current copy changed.')).mockResolvedValueOnce(state);
  render(<WordChapterEditor state={state} chapter={chapter} projectId="p" disabled={false} onChanged={changed} onDirtyChange={dirty} />);
  expect(screen.getByRole('alert').textContent).toMatch(/evidence changed/i);
  fireEvent.change(screen.getByLabelText('Paragraph 1'), {target:{value:'All five specimens passed.'}});
  expect(dirty).toHaveBeenLastCalledWith(true);
  fireEvent.click(screen.getByLabelText('Confirm conclusion against selected evidence'));
  fireEvent.click(screen.getByRole('button',{name:'Select all Matrix steps'}));
  fireEvent.click(screen.getByRole('button',{name:'Save chapter'}));
  expect(await screen.findByText('Current copy changed.')).toBeTruthy();
  expect(screen.getByLabelText('Paragraph 1')).toHaveProperty('value','All five specimens passed.');
  fireEvent.click(screen.getByRole('button',{name:'Save chapter'}));
  await screen.findByText('Chapter saved.');
  expect(api.saveWordChapter).toHaveBeenLastCalledWith('p','copy',7,'head',[{id:'b1',text:'All five specimens passed.'}],
    {scope:[{group_id:'g3',row_id:'force',step_token:'5'}],source_ids:[],note:''});
  expect(changed).toHaveBeenCalledWith(state);
});

it('previews historical table structure and fills values locally before saving only the selected chapter', async () => {
  const selected: api.ChapterPattern = {id:'pattern', name:'T-rise summary',chapter:2, conditions:'temperature',
    source_name:'BK500 Rev_A.docx',source_sha256:'a'.repeat(64),source_title:'2. CONCLUSIONS',text:'Results are summarized below.',
    rows:[['Maximum T-Rise'],['{{r2_c1}}']],layout:[[{span:1}],[{span:1}]]};
  vi.mocked(api.getChapterPatterns).mockResolvedValue([selected]);
  vi.mocked(api.saveWordChapter).mockResolvedValue(state);
  render(<WordChapterEditor state={state} chapter={chapter} projectId="p" disabled={false} onChanged={vi.fn()} />);
  await screen.findByText('T-rise summary');
  fireEvent.change(screen.getByLabelText('Saved templates'),{target:{value:'pattern'}});
  fireEvent.click(screen.getByRole('button',{name:'Use in selected paragraph',hidden:true}));
  expect(screen.getByLabelText('Row 2, cell 1')).toHaveProperty('value','{{r2_c1}}');
  expect(screen.getByText('Fields to complete · {{r2_c1}}')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Row 2, cell 1'),{target:{value:'19.8 °C'}});
  fireEvent.click(screen.getByRole('button',{name:'Save chapter'}));
  await screen.findByText('Chapter saved.');
  expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'head',[{id:'b1',pattern_id:'pattern',text:selected.text,
    table_after:[['Maximum T-Rise'],['19.8 °C']],layout:selected.layout}],undefined);
  expect(api.saveChapterPattern).not.toHaveBeenCalled();
});

it('discards edits to enable navigation and reads protected appendix text from Word', () => {
  const dirty = vi.fn();
  const props = {state, projectId:'p', disabled:false, onChanged:vi.fn(), onDirtyChange:dirty};
  const view = render(<WordChapterEditor {...props} chapter={chapter} />);
  fireEvent.change(screen.getByLabelText('Paragraph 1'),{target:{value:'Unsaved'}});
  fireEvent.click(screen.getByRole('button',{name:'Discard edits'}));
  expect(screen.getByLabelText('Paragraph 1')).toHaveProperty('value','Summary follows.');
  expect(dirty).toHaveBeenLastCalledWith(false);
  view.rerender(<WordChapterEditor {...props} chapter={{number:null,id:'appendix',title:'Appendix C',blocks:[
    {id:'a',kind:'paragraph',editable:false,text:'Original appendix statement.'},
    {id:'tb',kind:'table',editable:false,rows:[['Sample','Temperature'],['4#','21.02 °C']],layout:[],editable_cells:[]}]}} />);
  expect(screen.getByText('Original appendix statement.')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Word paragraph or table'),{target:{value:'tb'}});
  expect(screen.getByRole('cell',{name:'21.02 °C'})).toBeTruthy();
});

it('edits one method row and takes only explicitly selected fields from a historical test', async () => {
  const rows = [['Item','Test Method','Condition','Requirement'],['Force','Manual','Keep dry','Manual limit'],['Heat','H','Hot','Pass']];
  const methodChapter:api.ReportChapter = {id:'methods',number:5,title:'5. Test methods',blocks:[
    {id:'methods-table',kind:'table',rows,layout:[],editable:true,editable_cells:rows.map(row => row.map(() => true))},
  ]};
  vi.mocked(api.inspectChapterPatterns).mockResolvedValue([{kind:'method_table',chapter:5,name:'Historical tests',text:'',conditions:'',
    source_name:'Earlier.docx',source_title:'5. Methods',source_sha256:'abc',layout:[],
    rows:[rows[0],['Force','IEC 60512','Wet','Earlier limit']]}]);
  vi.mocked(api.saveWordChapter).mockResolvedValue(state);
  render(<WordChapterEditor chapter={methodChapter} projectId="p" state={state} disabled={false} onChanged={vi.fn()} />);
  fireEvent.change(screen.getByLabelText('Force · Requirement'),{target:{value:'My limit'}});
  fireEvent.click(screen.getByRole('button',{name:'Reuse method for Force'}));
  fireEvent.change(screen.getByLabelText('Word templates or reports'),{target:{files:[new File(['word'],'Earlier.docx')]}});
  fireEvent.change(await screen.findByLabelText('Source test'),{target:{value:'0'}});
  const use = screen.getByRole('button',{name:'Use selected fields'});
  expect(use).toHaveProperty('disabled',true);
  fireEvent.click(screen.getByRole('checkbox',{name:'Use Test Method'}));
  fireEvent.click(use);
  expect(screen.getByText(/Earlier.docx/)).toBeTruthy();
  expect(api.saveWordChapter).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Save chapter'}));
  await waitFor(() => expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'methods',[
    {id:'methods-table',rows:[rows[0],['Force','IEC 60512','Keep dry','My limit'],rows[2]]},
  ],undefined,[{block_id:'methods-table',row:1,columns:[1],source_name:'Earlier.docx',source_title:'5. Methods',
    source_sha256:'abc',source_row:1}]));
});

it('recognises historical Test Items headers and drops provenance only for values subsequently rewritten', async () => {
  const rows = [['Test Items','Test Method','Condition','Requirement'],['Force','Original','Dry','Limit']];
  const methods:api.ReportChapter = {id:'methods',number:5,title:'5. Methods',blocks:[
    {id:'table',kind:'table',rows,layout:[],editable:true,editable_cells:rows.map(row => row.map(() => true))},
  ]};
  vi.mocked(api.inspectChapterPatterns).mockResolvedValue([{kind:'method_table',chapter:5,name:'History',text:'',conditions:'',
    source_name:'Old.docx',source_title:'Methods',source_sha256:'abc',layout:[],
    rows:[['Test Item',...rows[0].slice(1)],['Force','IEC','Wet','Earlier limit']]}]);
  vi.mocked(api.saveWordChapter).mockResolvedValue(state);
  render(<WordChapterEditor chapter={methods} projectId="p" state={state} disabled={false} onChanged={vi.fn()} />);
  expect(screen.getByLabelText('Force · Test Items')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Reuse method for Force'}));
  fireEvent.change(screen.getByLabelText('Word templates or reports'),{target:{files:[new File(['word'],'Old.docx')]}});
  fireEvent.change(await screen.findByLabelText('Source test'),{target:{value:'0'}});
  fireEvent.click(screen.getByRole('checkbox',{name:'Use Test Method'}));
  fireEvent.click(screen.getByRole('checkbox',{name:'Use Condition'}));
  fireEvent.click(screen.getByRole('button',{name:'Use selected fields'}));
  fireEvent.change(screen.getByLabelText('Force · Condition'),{target:{value:'Manual'}});
  fireEvent.click(screen.getByRole('button',{name:'Save chapter'}));
  await waitFor(() => expect(api.saveWordChapter).toHaveBeenCalledWith('p','copy',7,'methods',[
    {id:'table',rows:[rows[0],['Force','IEC','Manual','Limit']]},
  ],undefined,[{block_id:'table',row:1,columns:[1],source_name:'Old.docx',source_title:'Methods',
    source_sha256:'abc',source_row:1}]));
});


it('previews selected evidence before replacing the conclusion or confirming it', async () => {
  const warning = 'Review Chapter 6 in Word for Group 3 / Step 4.';
  vi.mocked(api.previewConclusion).mockResolvedValue({text:'Group 3 results are awaiting confirmation.', warnings:[warning]});
  render(<WordChapterEditor state={state} chapter={chapter} projectId="p" disabled={false} onChanged={vi.fn()} />);
  fireEvent.click(screen.getByText('Evidence supporting this conclusion'));
  fireEvent.click(screen.getByRole('button',{name:'Select all Matrix steps'}));
  fireEvent.click(screen.getByRole('button',{name:'Preview conclusion from selected steps'}));
  expect((await screen.findByText(warning)).closest('[role="alert"]')).not.toBeNull();
  expect(screen.getByText(/Referenced test evidence changed/)).toBeTruthy();
  fireEvent.click(await screen.findByRole('button',{name:'Use in selected paragraph'}));
  expect(screen.queryByText(warning)).toBeNull();
  expect(screen.getByLabelText('Paragraph 1')).toHaveProperty('value','Group 3 results are awaiting confirmation.');
  expect(screen.getByLabelText('Confirm conclusion against selected evidence')).toHaveProperty('checked',false);
  expect(api.saveWordChapter).not.toHaveBeenCalled();
});

it('keeps manual Purpose until the operator adopts a scoped suggestion', async () => {
  render(<WordChapterEditor state={state} projectId="p" disabled={false} onChanged={vi.fn()}
    chapter={{...chapter, number:1, review:undefined, purpose_suggestions:[{label:'Interim scope',text:'Selected EK500 tests.'}]}} />);
  fireEvent.click(await screen.findByText('Draft from project information'));
  fireEvent.change(screen.getByLabelText('Test scope'),{target:{value:'Interim scope'}});
  expect(screen.getByLabelText('Paragraph 1')).toHaveProperty('value','Summary follows.');
  fireEvent.click(screen.getByRole('button',{name:'Use in selected paragraph'}));
  expect(screen.getByLabelText('Paragraph 1')).toHaveProperty('value','Selected EK500 tests.');
  expect(api.saveWordChapter).not.toHaveBeenCalled();
});
