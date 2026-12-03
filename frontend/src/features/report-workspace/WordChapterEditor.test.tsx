import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import * as api from '../../api/reportChapters';
import type { ReportAuthoringState } from '../../api/reportAuthoring';
import { WordChapterEditor } from './WordChapterEditor';
import * as coverageApi from '../../api/reportAuthoringBatch';

vi.mock('../../api/reportAuthoringBatch', () => ({ getReportCoverage:vi.fn() }));

vi.mock('../../api/reportChapters', () => ({ saveWordChapter:vi.fn(), getChapterPatterns:vi.fn(),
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
