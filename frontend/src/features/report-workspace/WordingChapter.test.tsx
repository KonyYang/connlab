import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import '../../api/runtime.testHelpers';
import type { ReportAuthoringState } from '../../api/reportAuthoring';
import { previewConclusion, saveWordChapter, type ReportChapter } from '../../api/reportChapters';
import { indexPurposeHistory, findPurposeHistory, inspectPurposeHistory, listWording, previewWording, saveWording, type WordingContext } from '../../api/reportWording';
import { WordChapterEditor } from './WordChapterEditor';

vi.mock('../../api/reportWording', async ()=>({
  ...await vi.importActual<typeof import('../../api/reportWording')>('../../api/reportWording'),
  indexPurposeHistory:vi.fn(async()=>({items:[],next_offset:null,skipped:0,total:0})), findPurposeHistory:vi.fn(async()=>[]), inspectPurposeHistory:vi.fn(), listWording:vi.fn(), previewWording:vi.fn(), saveWording:vi.fn(),
}));
vi.mock('../../api/reportChapters', () => ({saveWordChapter: vi.fn(), previewConclusion:vi.fn(), getChapterPatterns: async () => []}));
vi.mock('../../api/reportAuthoringBatch', () => ({getReportCoverage: async () => ({rows: []})}));
vi.mock('../../api/reportPurpose', () => ({getPurposeTemplates: async () => ({templates: []})}));

const state = {project_id:'p', revision:7, context:{steps:[]}, sources:[], outputs:[{
  output_id:'copy',file_name:'Internal Rev_A.docx',artifact:{sha256:'a'.repeat(64)},
}]} as unknown as ReportAuthoringState;
function paragraph(id: string, text: string, editable = true) {
  return {id, text, editable, kind: 'paragraph' as const};
}
const purpose: ReportChapter = {id:'p1', title:'1. Purpose', number:1, blocks:[paragraph('one','Initial.') ]};
function show(chapter = purpose, preparing = false, report = state) {
  const changed = vi.fn(), dirty = vi.fn();
  const current = preparing ? {...report, live:{status:'preparing'}} as ReportAuthoringState : report;
  const view = render(<WordChapterEditor chapter={chapter} state={current} disabled={false}
    projectId="p" onChanged={changed} onDirtyChange={dirty}/>);
  const body = screen.getByRole('textbox', {name:chapter.number === 1 ? 'Purpose' : 'Conclusions'}) as HTMLTextAreaElement;
  return {body, dirty, changed, view};
}

beforeEach(() => { vi.clearAllMocks(); vi.mocked(saveWordChapter).mockReset().mockResolvedValue(state); });
afterEach(() => { cleanup(); window.localStorage.clear(); window.sessionStorage.clear(); });

it.each([1, 2])('edits chapter %i as one field and restores native paragraphs and line breaks', async number => {
  const chapter = {...purpose, number, blocks:[paragraph('one','Test\nitem.'), paragraph('two','Scope.')]};
  const {body, view} = show(chapter, true);
  expect(screen.queryByLabelText('Word paragraph or table')).toBeNull();
  expect(body.value).toBe('Test\nitem.\nScope.');
  fireEvent.keyDown(body, {key:'Enter', shiftKey:true});
  fireEvent.change(body, {target:{value:'Test\nitem.\nScope.\n'}});
  fireEvent.keyDown(body, {key:'Enter'});
  fireEvent.change(body, {target:{value:'Test\nitem.\nScope.\nNote.\nEnd.'}});
  view.unmount();
  const restored = show(chapter, true);
  expect(restored.body.value).toBe('Test\nitem.\nScope.\nNote.\nEnd.');
  fireEvent.click(screen.getByRole('button', {name:'Save chapter'}));
  await waitFor(() => expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'p1',[
    {id:'two', text:'Scope.\nNote.\nEnd.', paragraphs:['Scope.\nNote.', 'End.']},
  ],undefined));
});

it('merges ordinary paragraphs without touching a repeated paragraph or its style anchor', async () => {
  const {body} = show({...purpose, blocks:[paragraph('a','One'),paragraph('b','Two'),paragraph('c','Two')]});
  fireEvent.change(body, {target:{value:'OneTwo\nTwo',selectionStart:3,selectionEnd:3}});
  fireEvent.click(screen.getByRole('button', {name:'Save chapter'}));
  await waitFor(() => expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'p1',[
    {id:'a',text:'OneTwo'}, {id:'b',paragraphs:[],text:''},
  ],undefined));
});

it('keeps one anchor when the entire chapter is deliberately cleared', async () => {
  const {body} = show({...purpose, blocks:[paragraph('a','One'),paragraph('b','Two')]});
  fireEvent.change(body, {target:{value:''}});
  fireEvent.click(screen.getByRole('button', {name:'Save chapter'}));
  await waitFor(() => expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'p1',[
    {id:'a',text:''}, {id:'b',paragraphs:[],text:''},
  ],undefined));
});

it('prevents replacing a protected range while permitting a local correction', async () => {
  const {body} = show({...purpose, blocks:[paragraph('a','First'), paragraph('b','Protected',false),
    {...paragraph('c','Last'),structural_editable:false}]});
  fireEvent.change(body, {target:{value:'FirstLast'}});
  expect(screen.getByRole('alert').textContent).toMatch(/protected/i);
  expect(body.value).toBe('First\nProtected\nLast');
  fireEvent.change(body, {target:{value:'First\nProtected\nLast\nNew'}});
  expect(body.value).toBe('First\nProtected\nLast');
  fireEvent.change(body, {target:{value:'First\nProtected\nFixed'}});
  fireEvent.click(screen.getByRole('button', {name:'Save chapter'}));
  await waitFor(() => expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'p1',[{id:'c',text:'Fixed'}],undefined));
});

const template = {id:'phrase', chapter:1, name:'Qualification', scenario:'qualification',
  text:'Check {{product}} to {{specification}}.',rendered:'Check B24 to GS-B.'};
const facts:WordingContext = {origin:'manual',scenario:'qualification',selected_id:'phrase',templates:[template],
  values:{product:'B24',specification:'GS-B'},suggestion:template.rendered};
function button(name:string) { return screen.getByRole('button',{name}); }
function click(name:string) { fireEvent.click(button(name)); }
const finderReady=()=>screen.findByRole('region',{name:'Find wording'});

it('shows the complete finder with the editor without moving focus or making a change', async()=>{
  const {body,dirty}=show({...purpose,wording:facts});
  expect(screen.queryByRole('button',{name:'Find wording'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Close wording search'})).toBeNull();
  expect(screen.getByRole('region',{name:'Find wording'})).toBeTruthy();
  expect(screen.getByRole('searchbox',{name:'Search wording'})).toBeTruthy();
  expect(within(screen.getByRole('group',{name:'Purpose text'})).getByRole('button',{name:'Save as template'})).toBeTruthy();
  expect(body.getAttribute('aria-describedby')).toBe('purpose-save-hint');
  expect(button('Qualification').getAttribute('aria-pressed')).toBe('true');
  expect(screen.getByText('Preview for this project')).toBeTruthy();
  expect(button('Apply to Purpose')).toHaveProperty('disabled',false);
  expect(document.activeElement).toBe(document.body);
  expect(body.value).toBe('Initial.');
  await waitFor(()=>expect(screen.queryByText('Reading report sources…')).toBeNull());
  expect(dirty).toHaveBeenLastCalledWith(false);
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('uses the entire unsaved chapter in two clicks, without changing the draft or saving a report', async () => {
  const {body,dirty} = show({...purpose,wording:facts});
  const entered = 'Check B24 to GS-B.\nInclude all groups.';
  fireEvent.change(body,{target:{value:entered}});
  body.setSelectionRange(1,6);
  const reusable = {...template,text:template.text+'\nInclude all groups.'};
  vi.mocked(previewWording).mockResolvedValue({...reusable,warnings:[]});
  vi.mocked(saveWording).mockResolvedValue(reusable);
  vi.mocked(listWording).mockResolvedValue(facts);
  click('Save as template');
  expect(await screen.findByRole('textbox',{name:'Name'})).toHaveProperty('value','Qualification');
  expect(previewWording).toHaveBeenCalledWith('p',{chapter:1,text:entered,scenario:'qualification',values:facts.values});
  click('Save template');
  await screen.findByText(/Template saved with 2 paragraphs/);
  expect(saveWording).toHaveBeenCalledWith('p',{chapter:1,name:template.name,text:reusable.text,scenario:'qualification'});
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(body.value).toBe(entered);
  expect(dirty).toHaveBeenLastCalledWith(true,true);
});

it('excludes a phrase inside a paragraph, restores the selection and replaces it with a variable in preview only', async () => {
  const {body} = show({...purpose,wording:facts});
  const entered = 'Check B24 from lot L-24 to GS-B.';
  const raw = 'Check {{product}} from lot L-24 to {{specification}}.';
  fireEvent.change(body,{target:{value:entered}});
  vi.mocked(previewWording).mockImplementation(async (_,input)=>({...template,
    text:input.text === entered ? raw : input.text,warnings:input.text.includes('L-24') ? ['Check lot L-24.'] : []}));
  click('Save as template');
  await screen.findByText('Check lot L-24.');
  expect(button('Save template')).toHaveProperty('disabled',true);
  function selectPhrase() {
    const preview = screen.getByLabelText('Reusable wording');
    const text = Array.from(preview.childNodes).find(node=>node.textContent?.includes('L-24'))!;
    const range = document.createRange();
    range.setStart(text,0); range.setEnd(text,' from lot L-24'.length);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(range);
    fireEvent.mouseUp(preview);
  }
  selectPhrase(); click('Exclude selection');
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  expect(vi.mocked(previewWording).mock.lastCall![1].text).toBe(template.text);
  click('Restore');
  await screen.findByText('Check lot L-24.');
  selectPhrase();
  fireEvent.change(screen.getByLabelText('Add variable'),{target:{value:'confirmed_scope'}});
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  expect(vi.mocked(previewWording).mock.lastCall![1].text).toBe('Check {{product}}{{confirmed_scope}} to {{specification}}.');
  click('Cancel');
  await finderReady();
  expect(body.value).toBe(entered);
  expect(saveWording).not.toHaveBeenCalled();
});

it('previews current values, keeps an explanation, prevents duplicate insertion and offers undo', async () => {
  const {body} = show({...purpose,wording:facts});
  const note = 'Only lot B-07 is included.';
  fireEvent.change(body,{target:{value:note}});
  body.setSelectionRange(5,13,'backward');
  expect(screen.getByText('B24')).toBeTruthy();
  click('Apply to Purpose');
  expect(body.value).toBe(template.rendered+'\n'+note);
  expect(screen.getByText(/already in the chapter/)).toBeTruthy();
  click('Undo');
  expect(body.value).toBe(note);
  expect(document.activeElement).toBe(body);
  expect([body.selectionStart,body.selectionEnd,body.selectionDirection]).toEqual([5,13,'backward']);
  click('Apply to Purpose'); click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'p1',[
    {id:'one',text:template.rendered+'\n'+note,paragraphs:[template.rendered,note],pattern_id:template.id},
  ],undefined));
});

it('highlights a lot and excludes or restores its whole paragraph including the soft break only in the template',async()=>{
  const {body,dirty} = show({...purpose,wording:facts});
  const note = 'Only samples from lot L-24 were tested.\u2028Retain the witness set.';
  const entered = template.rendered+'\n'+note.replace('\u2028','\n');
  fireEvent.change(body,{target:{value:template.rendered+'\nOnly samples from lot L-24 were tested.'}});
  fireEvent.keyDown(body,{key:'Enter',shiftKey:true});
  fireEvent.change(body,{target:{value:body.value+'\n'}});
  fireEvent.change(body,{target:{value:entered}});
  vi.mocked(previewWording).mockImplementation(async (_,input)=>({...template,
    text:input.text.replace(template.rendered,template.text),warnings:input.text.includes('L-24') ? [
      'Replace project numbers, conditions or values with variables or exclude them.',
      'Remove the product, lot or part identifier, or use a project variable.',
    ]:[]}));
  click('Save as template');
  expect((await screen.findByText('L-24')).tagName).toBe('MARK');
  expect(screen.getByRole('alert').textContent).toMatch(/L-24/);
  expect(button('Save template')).toHaveProperty('disabled',true);
  click('Exclude paragraph 2');
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  expect(vi.mocked(previewWording).mock.lastCall![1].text).toBe(template.text);
  click('Restore');
  await screen.findByRole('alert');
  expect(vi.mocked(previewWording).mock.lastCall![1].text).toBe(template.text+'\n'+note);
  expect(body.value).toBe(entered);
  expect(dirty).toHaveBeenLastCalledWith(true,true);
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('opens the exact similar version for preview without writing the template or replacing the manual text',async()=>{
  const existing = {...template,id:'earlier',name:'Earlier variant',version:3,text:'Verify {{product}} to {{specification}}.',
    rendered:'Verify B24 to GS-B.'};
  const {body} = show({...purpose,wording:{...facts,templates:[template,existing]}});
  const manual = 'Verify B24 according to GS-B.';
  fireEvent.change(body,{target:{value:manual}});
  vi.mocked(previewWording).mockResolvedValue({...template,text:'Verify {{product}} according to {{specification}}.',
    warnings:[],similar:existing});
  click('Save as template');
  fireEvent.click(await screen.findByRole('button',{name:'Advanced options'}));
  click('Use existing v3');
  await waitFor(()=>expect(screen.queryByText('Reading report sources…')).toBeNull());
  expect(button('Earlier variant').getAttribute('aria-pressed')).toBe('true');
  expect(screen.getByText('B24')).toBeTruthy();
  expect(body.value).toBe(manual);
  expect(saveWording).not.toHaveBeenCalled();
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('keeps an existing manual note once when inserting wording or switching to another variant',async()=>{
  const note='Samples from lot B-07 only.';
  const other={...template,id:'other',name:'Variant',text:'Verify {{product}} to {{specification}}.\n'+note,
    rendered:'Verify B24 to GS-B.\n'+note};
  const {body} = show({...purpose,wording:{...facts,templates:[template,other]}});
  await finderReady();
  fireEvent.change(body,{target:{value:note}});
  click('Variant');
  expect(screen.queryByRole('button',{name:'Review replacement'})).toBeNull();
  click('Apply to Purpose');
  expect(body.value).toBe(other.rendered);
  expect(document.activeElement).toBe(body);
  click('Undo');
  click('Qualification');click('Apply to Purpose');
  expect(body.value).toBe(template.rendered+'\n'+note);
  click('Variant');click('Apply to Purpose');
  expect(body.value).toBe(other.rendered);
  click('Undo');
  expect(body.value).toBe(template.rendered+'\n'+note);
});

it.each(['manual','confirmed','delivered'] as const)('requires review to replace %s text and resets confirmation after typing',async origin=>{
  const {body} = show({...purpose,wording:{...facts,origin}});
  await finderReady();
  expect(body.value).toBe('Initial.');
  click('Apply to Purpose');
  expect(body.value).toBe('Initial.');
  fireEvent.change(body,{target:{value:'Author correction.'}});
  expect(screen.queryByRole('button',{name:'Replace text'})).toBeNull();
  click('Apply to Purpose'); click('Replace text');
  expect(body.value).toBe(template.rendered);
  click('Undo');
  expect(body.value).toBe('Author correction.');
});

it.each(['blank','placeholder','system'] as const)('prefills an eligible %s and persists dismissal',async origin=>{
  const {body} = show({...purpose,blocks:[paragraph('one',origin==='blank'?'':'Initial.')],wording:{...facts,origin}});
  expect(body.value).toBe(template.rendered);
  click('Undo');
  expect(body.value).toBe(origin==='blank'?'':'Initial.');
  click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'p1',[
    {id:'one',text:origin==='blank'?'':'Initial.'},
  ],undefined));
});

it('leaves a saved template’s required temperature open on first editor entry',async()=>{
  const requested = {...template,text:'Test {{product}} at a specified ambient temperature of {{ambient}}.',
    rendered:'Test B24 at a specified ambient temperature of 27.962 °C.'};
  const values = {...facts.values,ambient:'27.962 °C'};
  const {body,dirty} = show({...purpose,wording:{...facts,origin:'system',templates:[requested],
    values,draft_values:values,suggestion:requested.rendered}});
  await finderReady();
  expect(body.value).toBe('Initial.');
  expect(dirty).toHaveBeenLastCalledWith(false);
  const temperature = screen.getByRole('textbox',{name:'Specified ambient temperature'});
  expect(temperature).toHaveProperty('value','');
  fireEvent.change(temperature,{target:{value:'50 °C'}});
  click('Apply to Purpose');
  expect(body.value).toBe('Test B24 at a specified ambient temperature of 50 °C.');
});

it('restores Undo for an untouched automatic Purpose but never treats a manual revision as generated',async()=>{
  const chapter={...purpose,wording:{...facts,origin:'placeholder' as const}};
  const first=show(chapter);
  await finderReady();
  expect(first.body.value).toBe(template.rendered);
  first.view.unmount();
  const second=show(chapter);
  await finderReady();
  expect(second.body.value).toBe(template.rendered);
  click('Undo');
  expect(second.body.value).toBe('Initial.');
  second.view.unmount();
  const third=show(chapter);
  await finderReady();
  expect(third.body.value).toBe('Initial.');
  expect(screen.queryByRole('button',{name:'Undo'})).toBeNull();
  fireEvent.change(third.body,{target:{value:'Handwritten scope.'}});
  third.view.unmount();
  const fourth=show(chapter);
  await finderReady();
  expect(fourth.body.value).toBe('Handwritten scope.');
  expect(screen.queryByRole('button',{name:'Undo'})).toBeNull();
  click('Apply to Purpose');
  expect(button('Replace text')).toBeTruthy();
  expect(fourth.body.value).toBe('Handwritten scope.');
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('protects a manual edit to prefilled wording after switching away and back',async()=>{
  const chapter={...purpose,wording:{...facts,origin:'placeholder' as const}};
  const first=show(chapter);
  await finderReady();
  expect(first.body.value).toBe(template.rendered);
  fireEvent.change(first.body,{target:{value:'Scope specified by the customer.'}});
  first.view.unmount();
  const second=show(chapter);
  await finderReady();
  expect(second.body.value).toBe('Scope specified by the customer.');
  expect(screen.queryByRole('button',{name:'Undo'})).toBeNull();
  click('Apply to Purpose');
  expect(button('Replace text')).toBeTruthy();
  expect(second.body.value).toBe('Scope specified by the customer.');
});

it('keeps a deliberate blank and only inserts on an explicit request',async()=>{
  const {body} = show({...purpose,blocks:[paragraph('one','')],wording:{...facts,origin:'cleared'}});
  await finderReady();
  expect(body.value).toBe('');
  click('Apply to Purpose');
  expect(body.value).toBe(template.rendered);
});

const basisReason = 'Basic Information lists 手动阀. Project attachment names suggest GS-12-1941.';
const pendingTemplate = {...template,rendered:undefined,draft:'Check B24 to {{specification}}.',reason:basisReason};
const conflict:WordingContext = {scenario:'qualification',origin:'manual',reason:basisReason,basis_review:true,
  values:{product:'B24',specification:'手动阀'},templates:[pendingTemplate]};

it('inserts a pending draft without choosing a specification, keeps the original text and allows save and reopen',async()=>{
  const {body,view} = show({...purpose,wording:conflict});
  const note = 'Only samples from lot B-07.';
  fireEvent.change(body,{target:{value:note}});
  click('Qualification');
  expect(screen.getAllByText(basisReason)).toHaveLength(1);
  expect(screen.getByRole('textbox',{name:'Specification'})).toHaveProperty('value','');
  click('Apply to Purpose');
  const placeholder = 'Check B24 to [Enter specification].';
  const expected = placeholder+'\n'+note;
  expect(body.value).toBe(expected);
  expect(screen.getByText(/Fields to complete/).textContent).toContain('Specification');
  click('Undo');
  expect(body.value).toBe(note);
  click('Apply to Purpose'); click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'p1',[
    {id:'one',text:expected,paragraphs:[placeholder,note],pattern_id:template.id},
  ],undefined));
  view.unmount();
  const reopened = show({...purpose,wording:conflict,blocks:[paragraph('one',placeholder),paragraph('two',note)]});
  await finderReady();
  expect(reopened.body.value).toBe(expected);
  fireEvent.change(reopened.body,{target:{value:expected.replace(']','')}});
  expect(screen.getByText(/Fields to complete/).textContent).toContain('Specification');
  fireEvent.change(reopened.body,{target:{value:expected.replace('[Enter specification]','GS-123 Rev A')}});
  expect(screen.queryByText(/Fields to complete/)).toBeNull();
  expect(screen.getByText(basisReason)).toBeTruthy();
});

it('previews manual draft values, requires a fresh comparison after a change and preserves unsaved work on undo',async()=>{
  const {body,dirty} = show({...purpose,wording:conflict});
  await finderReady();
  const field = screen.getByRole('textbox',{name:'Specification'});
  fireEvent.change(field,{target:{value:'GS-14 Rev A'}});
  expect(dirty).toHaveBeenLastCalledWith(false);
  expect(screen.getByText('Preview changes not applied.')).toBeTruthy();
  expect(field.getAttribute('data-complete')).toBe('true');
  click('Apply to Purpose');
  expect(screen.getByRole('textbox',{name:'Specification'})).toHaveProperty('value','GS-14 Rev A');
  fireEvent.change(field,{target:{value:'GS-14 Rev B'}});
  expect(screen.queryByRole('button',{name:'Replace text'})).toBeNull();
  fireEvent.change(body,{target:{value:'Manual correction.'}});
  click('Apply to Purpose'); click('Replace text');
  expect(body.value).toBe('Check B24 to GS-14 Rev B.');
  expect(screen.queryByText('Preview changes not applied.')).toBeNull();
  click('Undo');
  expect(body.value).toBe('Manual correction.');
  expect(conflict.values.specification).toBe('手动阀');
  expect(saveWording).not.toHaveBeenCalled();
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('saves the edited Purpose even when the preview contains a later unapplied change',async()=>{
  const {body} = show({...purpose,wording:{...conflict,origin:'placeholder'}});
  const specification = screen.getByRole('textbox',{name:'Specification'});
  fireEvent.change(specification,{target:{value:'GS-14 Rev A'}});
  click('Apply to Purpose');
  expect(document.activeElement).toBe(body);
  expect(button('Undo')).toBeTruthy();
  const exact = 'Check B24 to GS-14 Rev A. Include Group C step 2.';
  fireEvent.change(body,{target:{value:exact}});
  fireEvent.change(specification,{target:{value:'GS-14 Rev B'}});
  expect(screen.getByText('Preview changes not applied.')).toBeTruthy();
  expect(body.value).toBe(exact);
  click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'p1',[
    expect.objectContaining({id:'one',text:exact}),
  ],undefined));
});

it('links the saved Purpose to basis checks and keeps a deliberately blank chapter blank until application',async()=>{
  const check = vi.fn();
  const chapter = {...purpose,blocks:[paragraph('one','')],wording:{...conflict,origin:'cleared' as const}};
  render(<WordChapterEditor chapter={chapter} state={state} disabled={false}
    projectId="p" onChanged={vi.fn()} checkBasis={check}/>);
  await finderReady();
  click('Check test basis');
  expect(check).toHaveBeenCalledOnce();
  const body = screen.getByRole('textbox',{name:'Purpose'});
  expect(body).toHaveProperty('value','');
  click('Apply to Purpose');
  expect(body).toHaveProperty('value','Check B24 to [Enter specification].');
  expect(button('Check test basis')).toHaveProperty('disabled',true);
});

const historical = {id:'history:'+'a'.repeat(40),project:'DL-2026-11-001',edition:'Internal',revision:'A',
  location:'2026/CPI 500 Temperature rise report.docx',scenario:'temperature',warnings:[],
  original:'Testing CPI 500 at 60 °C.',text:'Testing {{product}} at an ambient temperature of {{ambient}}.'};

it('finds an unpromoted Word source alongside templates and applies only current values from either view',async()=>{
  vi.mocked(findPurposeHistory).mockResolvedValueOnce([historical]);
  const shared = {...template,scenario:'temperature',name:'Temperature rise',source_labels:[historical.location]};
  const {body} = show({...purpose,wording:{...facts,origin:'system',suggestion:undefined,
    draft_values:{product:'B24',ambient:'55 °C'},templates:[shared]}});
  const search = screen.getByRole('searchbox');
  expect(document.activeElement).not.toBe(search);
  fireEvent.change(search,{target:{value:'CPI 500 温升'}});
  fireEvent.click(await screen.findByRole('button',{name:/DL-2026-11-001/}));
  expect(button('Temperature rise')).toBeTruthy();
  expect(screen.getByText('55 °C')).toBeTruthy();
  fireEvent.click(screen.getByText('Historical original',{selector:'summary'}));
  const original = screen.getByRole('region',{name:'Historical original'});
  expect(original.textContent).toBe(historical.original);
  expect(original.tabIndex).toBe(0);
  expect(within(screen.getByRole('list',{name:'Project sources'})).getByText(/Measured ambient temperature.*Section 6/)).toBeTruthy();
  expect(within(screen.getByRole('region',{name:'Current project preview'})).getByText('55 °C')).toBeTruthy();
  expect(body.value).toBe('Initial.');
  click('Apply to Purpose');
  expect(body.value).toBe('Testing B24 at a measured ambient temperature of 55 °C.');
  fireEvent.change(body,{target:{value:'Edited manually.'}});
  expect(screen.queryByRole('button',{name:'Undo'})).toBeNull();
  fireEvent.change(body,{target:{value:'Testing B24 at a measured ambient temperature of 55 °C.'}});
  expect(document.activeElement).toBe(body);
  expect(screen.getByRole('searchbox')).toHaveProperty('value','CPI 500 温升');
  expect(saveWording).not.toHaveBeenCalled();
  click('Undo');
  expect(body.value).toBe('Initial.');
});

it('keeps the selected Word source, filter and local values when returning, but requires a fresh replacement decision', async()=>{
  const chapter={...purpose,wording:{...facts,draft_values:{product:'New'}}};
  vi.mocked(inspectPurposeHistory).mockResolvedValueOnce(historical);
  const first=show(chapter);
  fireEvent.change(screen.getByLabelText('Read Word file'),{target:{files:[new File(['copy'],'Copy.docx')]}});
  await screen.findByRole('button',{name:/11-001/});
  click('History');
  fireEvent.change(screen.getByRole('searchbox'),{target:{value:'CPI 500 温升'}});
  fireEvent.change(screen.getByLabelText('Ambient temperature'),{target:{value:'36 °C'}});
  fireEvent.click(screen.getByText('Historical original',{selector:'summary'}));
  first.view.unmount();
  const second=show(chapter);
  expect(screen.getByRole('searchbox')).toHaveProperty('value','CPI 500 温升');
  expect(button('History').getAttribute('aria-pressed')).toBe('true');
  expect(await screen.findByText(historical.original,{selector:'div'})).toBeTruthy();
  fireEvent.click(screen.getByText('Historical original',{selector:'summary'}));
  expect(screen.getByLabelText('Ambient temperature')).toHaveProperty('value','36 °C');
  click('Apply to Purpose');
  expect(button('Replace text')).toBeTruthy();
  second.view.unmount();
  const third=show(chapter);
  await finderReady();
  expect(screen.queryByRole('button',{name:'Replace text'})).toBeNull();
  expect(third.body.value).toBe('Initial.');
  click('Apply to Purpose'); click('Replace text');
  expect(third.body.value).toBe('Testing New at an ambient temperature of 36 °C.');
  expect(screen.getByRole('searchbox')).toBeTruthy();
  third.view.unmount();
  const fourth=show(chapter);
  await finderReady();
  expect(fourth.body.value).toBe('Testing New at an ambient temperature of 36 °C.');
  click('Undo');
  expect(fourth.body.value).toBe('Initial.');
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(inspectPurposeHistory).toHaveBeenCalledOnce();
});

it('restores an unsaved template draft on return but discards it on explicit Cancel',async()=>{
  const chapter={...purpose,wording:facts};
  vi.mocked(previewWording).mockResolvedValue({...template,warnings:[]});
  const {view}=show(chapter);
  click('Save as template');
  fireEvent.change(await screen.findByLabelText('Name'),{target:{value:'My new template'}});
  click('Advanced options');
  view.unmount();
  show(chapter);
  expect(await screen.findByLabelText('Name')).toHaveProperty('value','My new template');
  expect(button('Edit wording')).toBeTruthy();
  click('Cancel');
  click('Save as template');
  expect(await screen.findByLabelText('Name')).toHaveProperty('value','Qualification');
  expect(saveWording).not.toHaveBeenCalled();
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('reads a one-off Word file without registering it, preserving manual text when appended',async()=>{
  vi.mocked(inspectPurposeHistory).mockResolvedValueOnce({...historical,text:'Testing {{product}} to {{specification}}.'});
  const {body} = show({...purpose,wording:{...conflict,draft_values:{product:'B24'}}});
  fireEvent.change(screen.getByLabelText('Read Word file'),{target:{files:[new File(['copy'],'Copy.docx')]}});
  await screen.findByRole('button',{name:/DL-2026-11-001/});
  click('More apply options'); click('Append after');
  expect(body.value).toBe('Initial.\nTesting B24 to [Enter specification].');
  expect(saveWording).not.toHaveBeenCalled();
  click('Undo');
  expect(body.value).toBe('Initial.');
});

it('keeps template search usable when historical reading fails and distinguishes tests from filenames',async()=>{
  vi.mocked(findPurposeHistory).mockRejectedValueOnce(new Error('Could not read history.'));
  show({...purpose,wording:facts});
  await screen.findByText(/Could not read history/);
  click('Templates');
  fireEvent.change(screen.getByRole('searchbox'),{target:{value:'资格'}});
  expect(button('Qualification')).toBeTruthy();
  click('History');
  expect(screen.queryByRole('button',{name:'Qualification'})).toBeNull();
});

it('keeps different conditions apart and exposes identical editions together in the original view',async()=>{
  const customer = {...historical,id:'second',edition:'Customer',location:'CPI 500-CR.docx'};
  const air = {...customer,id:'third',location:'Airflow-CR.docx',text:historical.text.slice(0,-1)+', with airflow lower than {{airflow_limit}}.',
    original:historical.original+' Airflow 0.5 m/s.'};
  vi.mocked(findPurposeHistory).mockResolvedValueOnce([air,customer,historical]);
  const {body} = show({...purpose,wording:{...facts,origin:'manual',draft_values:{product:'New',ambient:'35 °C'}}});
  click('History');
  fireEvent.click(await screen.findByRole('button',{name:/11-001 · Internal/}));
  expect(screen.getAllByRole('button',{name:/11-001/})).toHaveLength(2);
  fireEvent.click(screen.getByText('Historical original',{selector:'summary'}));
  expect(screen.getByText(/Same wording · CPI 500-CR/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:/11-001-CR/}));
  expect(screen.getByRole('textbox',{name:'Airflow limit'})).toHaveProperty('value','');
  click('Apply to Purpose');click('Replace text');
  expect(body.value).toBe('Testing New at a measured ambient temperature of 35 °C, with airflow lower than [Enter airflow limit].');
});

it('keeps manually entered text if an earlier mixed search resolves while switching to save',async()=>{
  vi.mocked(previewWording).mockResolvedValue({...template,warnings:[]});
  let finish!:(items:typeof historical[])=>void;
  vi.mocked(findPurposeHistory).mockReturnValueOnce(new Promise(resolve=>{finish=resolve;}));
  const {body}=show({...purpose,wording:facts});
  fireEvent.change(body,{target:{value:'Manually edited.'}});
  click('Save as template');
  await act(async()=>finish([historical]));
  expect(body.value).toBe('Manually edited.');
  expect(screen.queryByRole('searchbox')).toBeNull();
});

it('keeps the original selection and manually filled temperature when a duplicate internal copy arrives',async()=>{
  const customer = {...historical,id:'second',edition:'Customer',location:'CPI 500-CR.docx'};
  vi.mocked(findPurposeHistory).mockResolvedValueOnce([customer]);
  let finish!:(data:Awaited<ReturnType<typeof indexPurposeHistory>>)=>void;
  vi.mocked(indexPurposeHistory).mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve;}));
  const {body}=show({...purpose,wording:{...facts,origin:'manual',draft_values:{product:'New'}}});
  click('History');
  fireEvent.change(await screen.findByLabelText('Ambient temperature'),{target:{value:'33 °C'}});
  click('Apply to Purpose');
  await waitFor(()=>expect(finish).toBeTruthy());
  await act(async()=>finish({items:[historical],total:1,skipped:0,next_offset:null}));
  click('Replace text');
  expect(body.value).toBe('Testing New at an ambient temperature of 33 °C.');
  expect(screen.getByText(/Applied from DL-2026-11-001-CR/)).toBeTruthy();
});

it('ignores a temporary file that finishes reading after a more recent search',async()=>{
  let finish!:(row:typeof historical)=>void;
  vi.mocked(inspectPurposeHistory).mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve;}));
  show({...purpose,wording:facts});
  fireEvent.change(screen.getByLabelText('Read Word file'),{target:{files:[new File(['copy'],'Copy.docx')]}});
  fireEvent.change(screen.getByRole('searchbox'),{target:{value:'qualification'}});
  await act(async()=>finish(historical));
  expect(screen.getByRole('searchbox')).toHaveProperty('value','qualification');
  expect(button('Qualification').getAttribute('aria-pressed')).toBe('true');
  expect(button('Apply to Purpose')).toHaveProperty('disabled',false);
});

const target = {group_id:'group-a',row_id:'rise',step_token:'3'};
const step = {...target,group_label:'A',test_item:'Temperature rise'};
const rise = 'The maximum rise was 18.60 °C at 320 A with an ambient temperature of 50 °C.';
const conditions = {kind:'measurement' as const,source_id:'verified',locator:'Log 3',result_id:'actual',airflow_limit:'0.50 m/s',rise_relation:'≤'};
const working = {...state,context:{steps:[step]},sources:[
  {source_id:'older',file_name:'History.docx',role:'layout_reference'},
  {source_id:'verified',file_name:'Room log.pdf',role:'evidence'}],
  results:[{kind:'temperature',result_id:'actual',target:step,data:{sheet_name:'Sheet 2',sample_ids:['A1']}},
    {kind:'temperature',result_id:'ignored',target:step,data:{sheet_name:'Not applied'}}],
} as unknown as ReportAuthoringState;
const riseFacts:WordingContext = {origin:'system',scenario:'measured',values:{max_rise:'18.60 °C',current:'320 A',ambient:'50 °C'},
  scope:[target],suggestion:rise,templates:[],coverage:{matrix_id:'m',has_confirmed_matrix:true,complete:true,
    rows:[{...step,status:'ready',reasons:[],result_ids:['actual'],applied_result_ids:['actual'],usable_result_ids:['actual']}],
    counts:{ready:1},pending_mappings:[]}};
const conclusion:ReportChapter = {id:'c2',number:2,title:'Conclusions',blocks:[paragraph('c',rise)],wording:riseFacts};
const confirm = 'Confirm conclusion against selected evidence';
const draft = 'Preview conclusion from selected steps';

it('keeps scope selection open through zero and undoes the applied evidence along with the wording',async()=>{
  const alternate = {...target,group_id:'group-b',step_token:'4'};
  const another = {...step,...alternate,group_label:'B'};
  const coverage = {...riseFacts.coverage!,rows:[...riseFacts.coverage!.rows,
    {...riseFacts.coverage!.rows[0],...another,applied_result_ids:['second']}]};
  const {body} = show({...conclusion,wording:{...riseFacts,coverage}},false,
    {...working,context:{...working.context,steps:[step,another]}});
  const next = 'The maximum rise was 29.32 °C at 540 A with an ambient temperature of 70 °C.';
  vi.mocked(previewConclusion).mockResolvedValue({text:next,wording:{...riseFacts,scope:[alternate],coverage,
    values:{max_rise:'29.32 °C',current:'540 A',ambient:'70 °C'},suggestion:next}});
  const section=screen.getByText('Scope and special conditions');
  fireEvent.click(section);
  const first=screen.getByLabelText('A · 3 · Temperature rise');
  const second=screen.getByLabelText('B · 4 · Temperature rise');
  fireEvent.click(first);
  fireEvent.click(second);
  expect(section.closest('details')?.open).toBe(true);
  click(draft);
  fireEvent.click(await screen.findByRole('button',{name:'Use revision'}));
  expect(body.value).toBe(next);
  expect(screen.getByText('29.32 °C')).toBeTruthy();
  click('Undo');
  expect(body.value).toBe(rise);
  expect(first).toHaveProperty('checked',true);
  expect(second).toHaveProperty('checked',false);
  expect(screen.getByText('18.60 °C')).toBeTruthy();
  expect(screen.queryByText('29.32 °C')).toBeNull();
  fireEvent.click(screen.getByLabelText(confirm));
  click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',[],
    {scope:[target],source_ids:[],note:''}));
});

it('restores the last applied interim cut-off and preserves unsaved edits after a second revision',async()=>{
  const {body} = show(conclusion,false,working);
  fireEvent.click(screen.getByText('Scope and special conditions'));
  fireEvent.change(screen.getByLabelText('Conclusion type'),{target:{value:'interim'}});
  async function revise(date:string) {
    fireEvent.change(screen.getByLabelText('Cut-off date'),{target:{value:date}});
    const text = 'As of '+date+', testing was in progress.';
    vi.mocked(previewConclusion).mockResolvedValue({text,wording:{...riseFacts,scenario:'interim',suggestion:text}});
    click(draft);
    fireEvent.click(await screen.findByRole('button',{name:'Use revision'}));
  }
  await revise('2026-12-11');
  const manual = body.value+' Laboratory note.';
  fireEvent.change(body,{target:{value:manual}});
  await revise('2026-12-12');
  click('Undo');
  expect(body.value).toBe(manual);
  expect(screen.getByLabelText('Cut-off date')).toHaveProperty('value','2026-12-11');
  expect(screen.getByLabelText(confirm)).toHaveProperty('checked',false);
});

it('keeps unverified Chapter 2 claims unavailable even if a draft is supplied',async()=>{
  const item = {...pendingTemplate,chapter:2,scenario:'all_pass',name:'All passed',draft:'All tests passed.'};
  const {body} = show({...conclusion,wording:{...riseFacts,templates:[item],reason:'Confirm the evidence.'}},false,working);
  click('Use template'); fireEvent.click(await screen.findByRole('button',{name:'All passed'}));
  expect(screen.queryByRole('button',{name:'Replace system wording'})).toBeNull();
  expect(screen.queryByRole('group',{name:'Apply template'})).toBeNull();
  expect(body.value).not.toContain('All tests passed.');
});

it('limits the evidence summary to applicable steps',()=>{
  const rows = riseFacts.coverage!.rows.map((row,i)=>i===0 ? {...row,status:'not_applicable' as const} : row);
  show({...conclusion,wording:{...riseFacts,scenario:'tested_pass',
    coverage:{...riseFacts.coverage!,rows}}},false,working);
  expect(screen.getByText(/All applicable items passed/)).toBeTruthy();
  expect(screen.queryByText(/All selected items passed/)).toBeNull();
});

it('calls out failed steps next to a manual conclusion and keeps one editable revision',()=>{
  const text = 'Group A / Step 3 did not meet the requirements.';
  const failed = {...riseFacts.coverage!.rows[0],evidence:[{result_id:'actual',component:'external_reference',
    source:'Current file',locator:'1',outcome:'fail',status:'applied' as const,reason:''}]};
  const original = 'The results are in Section 6.';
  const {body} = show({...conclusion,blocks:[paragraph('c',original)],
    wording:{...riseFacts,origin:'manual',scenario:'exception',values:{},suggestion:text,
      coverage:{...riseFacts.coverage!,rows:[failed]}}},false,working);
  expect(screen.getByText(/Review the failed step/).textContent).toContain('A / 3');
  expect(screen.getByText('Replacing entire conclusion').nextElementSibling?.textContent).toBe(original);
  expect(screen.getAllByText(text)).toHaveLength(1);
  expect(body.value).toBe(original);
  click('Use revision');
  expect(body.value).toBe(text);
  expect(screen.queryByText(/Review the failed step/)).toBeNull();
  click('Undo');
  expect(body.value).toBe(original);
});

it.each(['current','stale'] as const)('keeps reviewed text even if the automatic source remains after a %s review',status=>{
  const {body} = show({...conclusion,blocks:[paragraph('c','Previously reviewed text.')],
    review:{scope:[target],status,source_ids:[],note:''},wording:{...riseFacts,previous:''}},false,working);
  expect(body.value).toBe('Previously reviewed text.');
  expect(screen.queryByRole('button',{name:'Undo'})).toBeNull();
});

it('uses the existing scope in a normal review, and invalidates the check on a manual edit',async()=>{
  const current = 'All selected tests passed.';
  const {body} = show({...conclusion,blocks:[paragraph('c',current)],
    wording:{...riseFacts,scenario:'tested_pass',suggestion:current,values:{}}},false,working);
  expect(screen.getByText('Section 6 evidence').closest('details')?.open).toBe(false);
  fireEvent.click(screen.getByLabelText(confirm));
  fireEvent.change(body,{target:{value:'Reviewed wording.'}});
  expect(screen.getByLabelText(confirm)).toHaveProperty('checked',false);
  fireEvent.click(screen.getByLabelText(confirm));
  click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',[{id:'c',text:'Reviewed wording.'}],
    {scope:[target],source_ids:[],note:''}));
});

it('binds measured conditions to one applied result and carries the supporting record into confirmation',async()=>{
  const {body} = show(conclusion,false,working);
  expect(screen.getByText('18.60 °C')).toBeTruthy();
  expect(body.value).not.toMatch(/airflow|passed/i);
  fireEvent.click(screen.getByText('Scope and special conditions'));
  fireEvent.change(screen.getByLabelText('Conclusion type'),{target:{value:'measurement'}});
  expect(screen.queryByText(/Not applied/)).toBeNull();
  expect(screen.queryByText('History.docx')).toBeNull();
  fireEvent.change(screen.getByLabelText('Confirmed airflow strictly below'),{target:{value:'0.50 m/s'}});
  fireEvent.change(screen.getByLabelText('Recorded rise relation'),{target:{value:'≤'}});
  fireEvent.change(screen.getByLabelText('Supporting record'),{target:{value:'verified'}});
  fireEvent.change(screen.getByLabelText('Location in supporting record'),{target:{value:'Log 3'}});
  const text = 'A rise of ≤18.60 °C was measured at 320 A, 50 °C ambient and airflow below 0.50 m/s.';
  vi.mocked(previewConclusion).mockResolvedValue({text,wording:{...riseFacts,selected_id:'flow',suggestion:text,
    scenario:'measured_airflow',values:{...riseFacts.values,max_rise:'≤18.60 °C',airflow_limit:'0.50 m/s'}}});
  expect(screen.getByLabelText(confirm)).toHaveProperty('disabled',true);
  click(draft);
  fireEvent.click(await screen.findByRole('button',{name:'Use revision'}));
  expect(previewConclusion).toHaveBeenCalledWith('p','copy',7,[target],conditions);
  expect(body.value).toBe(text);
  expect(screen.getByLabelText(confirm)).toHaveProperty('checked',false);
  fireEvent.click(screen.getByLabelText(confirm));
  click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',[{id:'c',text,pattern_id:'flow'}],
    {scope:[target],source_ids:['verified'],note:'',details:conditions}));
});

it('withdraws the previous interim suggestion when the operator changes the cut-off date',async()=>{
  const {body} = show(conclusion,false,working);
  fireEvent.click(screen.getByText('Scope and special conditions'));
  fireEvent.change(screen.getByLabelText('Conclusion type'),{target:{value:'interim'}});
  fireEvent.change(screen.getByLabelText('Cut-off date'),{target:{value:'2026-12-13'}});
  const text = 'As of 2026-12-13, testing was in progress.';
  vi.mocked(previewConclusion).mockResolvedValue({text,wording:{...riseFacts,scenario:'interim',suggestion:text}});
  click(draft);
  await screen.findByRole('button',{name:'Use revision'});
  expect(previewConclusion).toHaveBeenCalledWith('p','copy',7,[target],{kind:'interim',cutoff_date:'2026-12-13'});
  fireEvent.change(screen.getByLabelText('Cut-off date'),{target:{value:'2026-12-14'}});
  expect(screen.queryByRole('button',{name:'Use revision'})).toBeNull();
  expect(screen.getByLabelText(confirm)).toHaveProperty('disabled',true);
  expect(body.value).toBe(rise);
});

it('keeps the report unchanged on failed save and requires an explicit version update', async()=>{
  const {body} = show({...purpose,wording:facts});
  const revised = {...template,text:'Verify {{product}} against {{specification}}.'};
  vi.mocked(previewWording).mockResolvedValue({...revised,similar:template,warnings:[]});
  vi.mocked(saveWording).mockRejectedValueOnce(new Error('Original version changed.'));
  click('Save as template');
  fireEvent.click(await screen.findByRole('button',{name:'Advanced options'}));
  click('Save as version 2…');
  expect(saveWording).not.toHaveBeenCalled();
  click('Confirm update');
  await screen.findByText(/Original version changed/);
  expect(saveWording).toHaveBeenCalledWith('p',{chapter:1,scenario:'qualification',name:template.name,text:revised.text,version_of:'phrase'});
  expect(body.value).toBe('Initial.');
  expect(saveWordChapter).not.toHaveBeenCalled();
});


it('keeps a narrower draft scope on edit without confirming a conclusion', async()=>{
  const state = {...working,context:{...working.context,steps:[step,{...step,group_id:'other'}]}};
  const {body} = show(conclusion,false,state);
  const text = rise+' Note.';
  fireEvent.change(body,{target:{value:text}});
  click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',
    [{id:'c',text}],undefined,undefined,undefined,{scope:[target],details:undefined}));
});
