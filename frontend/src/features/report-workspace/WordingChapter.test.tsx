import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import '../../api/runtime.testHelpers';
import type { ReportAuthoringState } from '../../api/reportAuthoring';
import { previewConclusion, saveWordChapter, type ReportChapter } from '../../api/reportChapters';
import { listWording, previewWording, saveWording, type WordingContext } from '../../api/reportWording';
import { conclusionTemplates, exportPurposeTemplates, importPurposeTemplates, previewPurposeTemplates, updateTemplate } from '../../api/reportWordingLibrary';
import { WordChapterEditor } from './WordChapterEditor';
import { purposeSessionKey } from './purposeSession';
import { runtimeSessionStorage } from '../../runtimeEnvironment';

vi.mock('../../api/reportWording', async ()=>({
  ...await vi.importActual<typeof import('../../api/reportWording')>('../../api/reportWording'),
  listWording:vi.fn(), previewWording:vi.fn(), saveWording:vi.fn(),
}));
vi.mock('../../api/reportChapters', () => ({saveWordChapter: vi.fn(), previewConclusion:vi.fn(), getChapterPatterns: async () => []}));
vi.mock('../../api/reportAuthoringBatch', () => ({getReportCoverage: async () => ({rows: []})}));
vi.mock('../../api/reportWordingLibrary', async()=>({
  ...await vi.importActual<typeof import('../../api/reportWordingLibrary')>('../../api/reportWordingLibrary'),
  conclusionTemplates:{download:vi.fn(),preview:vi.fn(),upload:vi.fn()},
  updateTemplate:vi.fn(), exportPurposeTemplates:vi.fn(), importPurposeTemplates:vi.fn(), previewPurposeTemplates:vi.fn(),
}));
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
const finderReady=()=>screen.findByRole('region',{name:'Purpose templates'});

it('shows the complete finder with the editor without moving focus or making a change', async()=>{
  const {body,dirty}=show({...purpose,wording:facts});
  expect(screen.queryByRole('button',{name:'Purpose templates'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Close wording search'})).toBeNull();
  expect(screen.getByRole('region',{name:'Purpose templates'})).toBeTruthy();
  expect(screen.getByRole('searchbox',{name:'Search templates'})).toBeTruthy();
  expect(within(screen.getByRole('group',{name:'Purpose text'})).getByRole('button',{name:'Save as template'})).toBeTruthy();
  expect(button('Qualification').getAttribute('aria-pressed')).toBe('true');
  expect(screen.queryByText('Preview for this project')).toBeNull();
  expect(screen.queryByText('Search templates')).toBeNull();
  expect(screen.queryByRole('navigation',{name:'Template pagination'})).toBeNull();
  expect(screen.queryByRole('group',{name:'Filter wording'})).toBeNull();
  expect(screen.queryByRole('button',{name:'More apply options'})).toBeNull();
  expect(screen.queryByText('Save report keeps this text.')).toBeNull();
  expect(screen.queryByText('Basic Information')).toBeNull();
  expect(screen.queryByText('Review before replacing your edits.')).toBeNull();
  const field = within(screen.getByRole('region',{name:'Current project preview'})).getByText('B24');
  expect(field.tagName).toBe('MARK');
  expect(field.title).toContain('Basic Information');
  expect(button('Replace Purpose')).toHaveProperty('disabled',false);
  expect(document.activeElement).toBe(document.body);
  expect(body.value).toBe('Initial.');
  await finderReady();
  expect(dirty).toHaveBeenLastCalledWith(false);
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('flags a different test basis without blocking an explicit draft replacement',()=>{
  const customer = {...template,scenario:'customer',name:'Customer requirements only',
    text:'Check {{product}} against the customer’s special requirements.',rendered:undefined};
  const {body} = show({...purpose,wording:{...facts,templates:[customer],draft_values:{product:'B24'}}});
  expect(screen.getByText(/Customer requirements only.*Check the test basis/)).toBeTruthy();
  click('Replace Purpose');
  expect(body.value).toBe('Check B24 against the customer’s special requirements.');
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
  const dialog = within(screen.getByRole('dialog',{name:'Save as template'}));
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  expect(dialog.getAllByRole('textbox')).toEqual([dialog.getByRole('textbox',{name:'Wording'})]);
  expect(dialog.queryByText('Wording')).toBeNull();
  expect(previewWording).toHaveBeenCalledWith('p',{chapter:1,text:entered,scenario:'auto',values:facts.values});
  click('Save template');
  await screen.findByText(/Template saved with 2 paragraphs/);
  expect(saveWording).toHaveBeenCalledWith('p',{chapter:1,auto_name:true,name:template.name,text:reusable.text,scenario:'qualification'});
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(body.value).toBe(entered);
  expect(dirty).toHaveBeenLastCalledWith(true,true);
});

it('locates the existing template after a duplicate save without overwriting the report or its undo',async()=>{
  const variable = {...template,id:'generic',name:'Standard test',scenario:'test',
    text:'{{test_item}} conducted on {{product}} per {{specification}}.'};
  const current = {...facts,values:{...facts.values,test_item:'Qualification test'},draft_values:{...facts.values,test_item:'Qualification test'},
    templates:[template,variable]};
  const {body} = show({...purpose,wording:current});
  vi.mocked(previewWording).mockResolvedValue({...variable,warnings:[]});
  vi.mocked(saveWording).mockResolvedValue({...variable,reused:true});
  vi.mocked(listWording).mockResolvedValue(current);
  click('Standard test');
  click('Replace Purpose');
  const applied = body.value;
  expect(applied).toBe('Qualification test conducted on B24 per GS-B.');
  fireEvent.change(screen.getByRole('searchbox',{name:'Search templates'}),{target:{value:'Check'}});
  click('Save as template');
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  expect(previewWording).toHaveBeenCalledWith('p',{chapter:1,text:variable.text,scenario:'test',values:{}});
  click('Save template');
  await screen.findByText('Already saved as Standard test.');
  await waitFor(()=>expect(button('Standard test').getAttribute('aria-pressed')).toBe('true'));
  expect(body.value).toBe(applied);
  expect(saveWordChapter).not.toHaveBeenCalled();
  click('Undo');
  expect(body.value).toBe('Initial.');
});

it('edits fixed wording and marks a replacement field in the template only', async () => {
  const {body} = show({...purpose,wording:facts});
  const entered = 'Check B24 from lot L-24 to GS-B.';
  const raw = 'Check {{product}} from lot L-24 to {{specification}}.';
  fireEvent.change(body,{target:{value:entered}});
  vi.mocked(previewWording).mockImplementation(async (_,input)=>({...template,
    text:input.text === entered ? raw : input.text,warnings:input.text.includes('L-24') ? ['Check lot L-24.'] : []}));
  click('Save as template');
  const dialog = screen.getByRole('dialog',{name:'Save as template'});
  const wording = within(dialog).getByRole('textbox',{name:'Wording'}) as HTMLTextAreaElement;
  await within(dialog).findByText('Check lot L-24.');
  expect(button('Save template')).toHaveProperty('disabled',true);
  fireEvent.change(wording,{target:{value:'Check [Product] from samples to [Specification].'}});
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  const start = wording.value.indexOf('samples');
  wording.focus();
  wording.setSelectionRange(start,start+'samples'.length);
  fireEvent.select(wording);
  fireEvent.change(within(dialog).getByLabelText('Set replacement field'),{target:{value:'test_item'}});
  await waitFor(()=>expect(vi.mocked(previewWording).mock.lastCall![1].text).toBe(
    'Check {{product}} from {{test_item}} to {{specification}}.'));
  expect(within(dialog).getByText('[Test item]').tagName).toBe('MARK');
  click('Cancel');
  expect(body.value).toBe(entered);
  expect(saveWording).not.toHaveBeenCalled();
});

it('can create a plain wording template with an empty Purpose',async()=>{
  const {body} = show({...purpose,blocks:[paragraph('one','')],wording:facts});
  const template = {id:'new',chapter:1,name:'Review samples',scenario:'custom',text:'This report documents the sample review.'};
  vi.mocked(previewWording).mockResolvedValue({...template,warnings:[]});
  vi.mocked(saveWording).mockResolvedValue(template);
  vi.mocked(listWording).mockResolvedValue(facts);
  click('Save as template');
  expect(button('Save template')).toHaveProperty('disabled',true);
  fireEvent.change(screen.getByLabelText('Wording'),{target:{value:template.text}});
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  click('Save template');
  await screen.findByText('Template saved with 1 paragraph.');
  expect(saveWording).toHaveBeenCalledWith('p',{chapter:1,auto_name:true,name:template.name,scenario:'custom',text:template.text});
  expect(body.value).toBe('');
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('shows only Undo for a sole Purpose replacement, including a restored draft',()=>{
  const chapter = {...purpose,wording:facts};
  const {view,body} = show(chapter);
  click('Replace Purpose');
  expect(body.value).toBe(template.rendered);
  expect(button('Undo')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Discard edits'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Export unsaved edits as text'})).toBeNull();
  view.unmount();

  const reopened = show(chapter);
  expect(reopened.body.value).toBe(template.rendered);
  expect(screen.queryByRole('button',{name:'Discard edits'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Export unsaved edits as text'})).toBeNull();
  click('Undo');
  expect(reopened.body.value).toBe('Initial.');
  expect(reopened.dirty).toHaveBeenLastCalledWith(false);
  expect(saveWordChapter).not.toHaveBeenCalled();
});

const namedTemplate = {...template,id:'named',name:'Named specification',
  text:'Test {{product}} in accordance with {{specification}}.',rendered:'Test B24 in accordance with GS-B.'};
const alternateTemplates = {...purpose,wording:{...facts,templates:[template,namedTemplate]}};

it.each(['Initial.','Handwritten scope.'])('undoes consecutive Purpose replacements back to %s',initial=>{
  const {body,view} = show(alternateTemplates);
  const manual = body.value !== initial;
  if (manual) fireEvent.change(body,{target:{value:initial}});
  body.setSelectionRange(1,4,'backward');
  click('Replace Purpose');
  click(namedTemplate.name);
  click('Replace Purpose');
  expect(body.value).toBe(namedTemplate.rendered);
  expect(!!screen.queryByRole('button',{name:'Discard edits'})).toBe(manual);
  view.unmount();

  const reopened = show(alternateTemplates);
  expect(reopened.body.value).toBe(namedTemplate.rendered);
  expect(!!screen.queryByRole('button',{name:'Discard edits'})).toBe(manual);
  click('Undo');
  expect(reopened.body.value).toBe(initial);
  expect([reopened.body.selectionStart,reopened.body.selectionEnd,reopened.body.selectionDirection]).toEqual([1,4,'backward']);
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it.each([true,false])('restores an earlier Purpose undo with matching recorded template draft: %s',recorded=>{
  const {view} = show(alternateTemplates);
  const sessionKey = purposeSessionKey('p',state.outputs[0],state.revision,alternateTemplates.id);
  click('Replace Purpose');
  const first = JSON.parse(runtimeSessionStorage.getItem(sessionKey)!).wordingUndo.after;
  click(namedTemplate.name);
  click('Replace Purpose');
  view.unmount();

  const retained = JSON.parse(runtimeSessionStorage.getItem(sessionKey)!);
  retained.wordingUndo.before = first;
  delete retained.wordingUndo.templateReplacement;
  if (!recorded) delete retained.appliedPreview[template.id];
  runtimeSessionStorage.setItem(sessionKey,JSON.stringify(retained));

  const reopened = show(alternateTemplates);
  expect(reopened.body.value).toBe(namedTemplate.rendered);
  expect(!!screen.queryByRole('button',{name:'Discard edits'})).toBe(!recorded);
  click('Undo');
  expect(reopened.body.value).toBe(recorded ? 'Initial.' : template.rendered);
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('replaces the entire draft in one click, restores the original selection, and writes only on save',async()=>{
  const {body} = show({...purpose,wording:facts});
  const note = 'Only lot B-07 is included.';
  const header = within(screen.getByRole('group',{name:'Purpose text'}));
  fireEvent.change(body,{target:{value:note}});
  body.setSelectionRange(5,13,'backward');
  click('Replace Purpose');
  expect(body.value).toBe(template.rendered);
  expect(document.activeElement).toBe(body);
  expect(button('Replace Purpose')).toHaveProperty('disabled',true);
  expect(screen.queryByText('This wording is already in Purpose.')).toBeNull();
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(header.getByRole('status').textContent).toContain('Replaced Purpose with Qualification.');
  expect(button('Discard edits')).toBeTruthy();
  fireEvent.click(header.getByRole('button',{name:'Undo'}));
  expect(header.queryByRole('status')).toBeNull();
  expect(body.value).toBe(note);
  expect(document.activeElement).toBe(body);
  expect([body.selectionStart,body.selectionEnd,body.selectionDirection]).toEqual([5,13,'backward']);
  click('Replace Purpose'); click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'p1',[
    {id:'one',text:template.rendered,pattern_id:template.id},
  ],undefined));
});

it('allows a line to be removed from the saved template while retaining the original soft break in Purpose',async()=>{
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
  expect((await screen.findByRole('alert')).textContent).toMatch(/L-24/);
  fireEvent.change(screen.getByLabelText('Wording'),{target:{value:'Check [Product] to [Specification].'}});
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  expect(vi.mocked(previewWording).mock.lastCall![1].text).toBe(template.text);
  click('Restore');
  await screen.findByRole('alert');
  expect(vi.mocked(previewWording).mock.lastCall![1].text).toBe(template.text+'\n'+note);
  expect(body.value).toBe(entered);
  expect(dirty).toHaveBeenLastCalledWith(true,true);
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('edits a row without applying it and previews the saved version on its original page',async()=>{
  const existing = {...template,id:'earlier',name:'Earlier variant',version:3,text:'Verify {{product}} to {{specification}}.'};
  const updated = {...existing,id:'new-version',name:'Qualification · named specification',
    name_aliases:[existing.name],text:'Review {{product}} to {{specification}}.'};
  const library = Array.from({length:7},(_,i)=>({...template,id:'alternative-'+i,name:'Alternate '+i}));
  const {body} = show({...purpose,wording:{...facts,templates:[template,...library,existing]}});
  fireEvent.change(body,{target:{value:'Keep manual Purpose.'}});
  vi.mocked(previewWording).mockImplementation(async (_,input)=>({...template,text:input.text,
    name:input.text===existing.text ? existing.name : updated.name,warnings:[]}));
  vi.mocked(saveWording).mockResolvedValue(updated);
  vi.mocked(listWording).mockResolvedValue({...facts,templates:[template,...library,updated]});
  click('Next');click('Edit Earlier variant');
  const dialog = within(screen.getByRole('dialog',{name:'Edit template'}));
  const wording = dialog.getByRole('textbox',{name:'Wording'});
  expect(dialog.getAllByRole('textbox')).toEqual([wording]);
  expect(dialog.queryByText('Wording')).toBeNull();
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  fireEvent.change(wording,{target:{value:'Review [Product] to [Specification].'}});
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  click('Save template');
  await screen.findByText('Template updated.');
  expect(button(updated.name).getAttribute('aria-pressed')).toBe('true');
  expect(vi.mocked(previewWording).mock.lastCall![1]).toMatchObject({version_of:existing.id});
  expect(screen.getByText('Page 2 / 2')).toBeTruthy();
  expect(saveWording).toHaveBeenCalledWith('p',{chapter:1,auto_name:true,name:updated.name,text:updated.text,
    scenario:'qualification',version_of:existing.id});
  fireEvent.change(screen.getByRole('searchbox',{name:'Search templates'}),{target:{value:existing.name}});
  expect(button(updated.name).textContent).toContain('Review');
  expect(body.value).toBe('Keep manual Purpose.');
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it.each(['Cancel','Escape'])('dismisses template removal with %s without writing or changing the draft',async action=>{
  const {body} = show({...purpose,wording:facts});
  fireEvent.change(body,{target:{value:'Unpublished work.'}});
  const trigger = button('Remove Qualification');
  fireEvent.click(trigger);
  const dialog = screen.getByRole('dialog',{name:/Remove .*Qualification/});
  expect(document.activeElement).toBe(within(dialog).getByRole('button',{name:'Cancel'}));
  if (action==='Cancel') click('Cancel');
  else fireEvent.keyDown(document.activeElement!,{key:'Escape'});
  expect(screen.queryByRole('dialog')).toBeNull();
  await waitFor(()=>expect(document.activeElement).toBe(trigger));
  expect(updateTemplate).not.toHaveBeenCalled();
  expect(saveWordChapter).not.toHaveBeenCalled();
  expect(body.value).toBe('Unpublished work.');
});

it('removes only the confirmed row quietly without touching Purpose or changing the search',async()=>{
  const extra = {...template,id:'two',name:'Qualification alternate'};
  const context = {...facts,templates:[template,extra]};
  const {body} = show({...purpose,wording:context});
  vi.mocked(updateTemplate).mockResolvedValue(template);
  vi.mocked(listWording).mockResolvedValueOnce({...context,templates:[extra]});
  const search = screen.getByRole('searchbox',{name:'Search templates'});
  fireEvent.change(search,{target:{value:'qualification'}});
  fireEvent.change(body,{target:{value:'My unchanged draft.'}});
  expect(screen.queryByRole('button',{name:'Manage templates'})).toBeNull();
  click('Qualification alternate');
  click('Remove Qualification');
  expect(updateTemplate).not.toHaveBeenCalled();
  const dialog = screen.getByRole('dialog',{name:'Remove “Qualification”?'});
  const confirm = within(dialog).getByRole('button',{name:'Remove'});
  fireEvent.click(confirm);
  expect(confirm).toHaveProperty('disabled',true);
  fireEvent.click(confirm);
  await waitFor(()=>expect(screen.queryByRole('dialog')).toBeNull());
  expect(screen.queryByText('Qualification removed.')).toBeNull();
  expect(updateTemplate).toHaveBeenCalledTimes(1);
  expect(document.activeElement).toBe(search);
  expect(screen.queryByRole('button',{name:'Qualification',exact:true})).toBeNull();
  expect(button('Qualification alternate')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Undo removal'})).toBeNull();
  expect(updateTemplate).toHaveBeenCalledWith('p',template,'archive');
  expect(search).toHaveProperty('value','qualification');
  expect(body.value).toBe('My unchanged draft.');
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('keeps the template available for a retry if the confirmed removal fails',async()=>{
  show({...purpose,wording:facts});
  vi.mocked(updateTemplate).mockRejectedValueOnce(new Error('Library busy.')).mockResolvedValueOnce(template);
  vi.mocked(listWording).mockResolvedValueOnce({...facts,templates:[]});
  click('Remove Qualification');
  const panel = screen.getByRole('dialog');
  const dialog = within(panel);
  const confirm = dialog.getByRole('button',{name:'Remove'});
  confirm.focus();
  fireEvent.click(confirm);
  expect(panel.contains(document.activeElement)).toBe(true);
  expect((await dialog.findByRole('alert')).textContent).toBe('Library busy.');
  expect(document.activeElement).toBe(dialog.getByRole('button',{name:'Cancel'}));
  expect(button('Qualification')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Undo removal'})).toBeNull();
  fireEvent.click(dialog.getByRole('button',{name:'Remove'}));
  await waitFor(()=>expect(screen.queryByRole('button',{name:'Qualification'})).toBeNull());
  expect(screen.queryByText('Qualification removed.')).toBeNull();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(screen.queryByRole('dialog')).toBeNull();
});

it('shares the whole library even with no search matches and preserves the draft through import',async()=>{
  const {body}=show({...purpose,wording:facts});
  const search=screen.getByRole('searchbox',{name:'Search templates'});
  fireEvent.change(body,{target:{value:'Keep manual notes.'}});
  fireEvent.change(search,{target:{value:'nothing matched'}});
  vi.mocked(exportPurposeTemplates).mockRejectedValueOnce(new Error('Export unavailable.'));
  click('Export all Purpose templates');
  expect((await screen.findByRole('alert')).textContent).toContain('Export unavailable.');
  expect(exportPurposeTemplates).toHaveBeenCalledWith('p');
  click('Close');
  const file=new File(['{}'],'share.json');
  const preview={token:'digest',new_templates:[{name:'Visual inspection',text:'Check {{product}}.',scenario:'custom'}],
    skipped:12,errors:['Row 14 · Invalid field.']};
  vi.mocked(previewPurposeTemplates).mockResolvedValue(preview);
  vi.mocked(importPurposeTemplates).mockResolvedValue({imported:1,skipped:12});
  vi.mocked(listWording).mockResolvedValueOnce({...facts,templates:[template,{...template,id:'extra',name:'Visual inspection'}]});
  const choose=()=>fireEvent.change(screen.getByLabelText('Purpose template file'),{target:{files:[file]}});
  choose();
  const dialog=within(await screen.findByRole('dialog'));
  expect(dialog.getByText(/12 skipped/)).toBeTruthy();
  expect(dialog.getByText(/Row 14/)).toBeTruthy();
  expect(importPurposeTemplates).not.toHaveBeenCalled();
  click('Cancel');
  choose();
  fireEvent.click(await screen.findByRole('button',{name:'Import 1'}));
  await waitFor(()=>expect(screen.queryByRole('dialog')).toBeNull());
  expect(importPurposeTemplates).toHaveBeenCalledWith('p',file,'digest');
  expect(search).toHaveProperty('value','nothing matched');
  expect(body.value).toBe('Keep manual notes.');
  expect(saveWordChapter).not.toHaveBeenCalled();
  fireEvent.change(search,{target:{value:''}});
  expect(button('Visual inspection')).toBeTruthy();
  vi.mocked(previewPurposeTemplates).mockResolvedValueOnce({...preview,new_templates:[],errors:[]});
  choose();
  fireEvent.click(await screen.findByRole('button',{name:'Close'}));
  expect(importPurposeTemplates).toHaveBeenCalledTimes(1);
});

it('blocks whole replacement when Purpose contains protected Word content',()=>{
  const {body,dirty} = show({...purpose,wording:facts,blocks:[
    paragraph('one','Editable.'),paragraph('two','Protected object',false),
  ]});
  expect(button('Replace Purpose')).toHaveProperty('disabled',true);
  expect(screen.getByText(/Purpose contains protected Word content/)).toBeTruthy();
  click('Replace Purpose');
  expect(body.value).toBe('Editable.\nProtected object');
  expect(dirty).toHaveBeenLastCalledWith(false);
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it.each(['manual','confirmed','delivered'] as const)('changes %s wording only on explicit replacement and can undo it',async origin=>{
  const {body} = show({...purpose,wording:{...facts,origin}});
  await finderReady();
  fireEvent.change(body,{target:{value:'Author correction.'}});
  click('Replace Purpose');
  expect(body.value).toBe(template.rendered);
  expect(screen.queryByRole('button',{name:'Replace text'})).toBeNull();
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
  click('Replace Purpose');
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
  expect(fourth.body.value).toBe('Handwritten scope.');
  click('Replace Purpose');
  expect(fourth.body.value).toBe(template.rendered);
  click('Undo');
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
  expect(second.body.value).toBe('Scope specified by the customer.');
  click('Replace Purpose');
  expect(second.body.value).toBe(template.rendered);
  click('Undo');
  expect(second.body.value).toBe('Scope specified by the customer.');
});

it('keeps a deliberate blank until explicit replacement',async()=>{
  const {body} = show({...purpose,blocks:[paragraph('one','')],wording:{...facts,origin:'cleared'}});
  await finderReady();
  expect(body.value).toBe('');
  click('Replace Purpose');
  expect(body.value).toBe(template.rendered);
});

const basisReason = 'Basic Information lists 手动阀. Project attachment names suggest GS-12-1941.';
const pendingTemplate = {...template,rendered:undefined,draft:'Check B24 to {{specification}}.',reason:basisReason};
const conflict:WordingContext = {scenario:'qualification',origin:'manual',reason:basisReason,basis_review:true,
  values:{product:'B24',specification:'手动阀'},draft_values:{product:'B24'},templates:[pendingTemplate]};

it('allows replacement with an editable unresolved field, Undo, save and reopen',async()=>{
  const {body,view} = show({...purpose,wording:conflict});
  const note = 'Only samples from lot B-07.';
  fireEvent.change(body,{target:{value:note}});
  click('Qualification');
  expect(screen.getAllByText(basisReason)).toHaveLength(1);
  const specification = screen.getByRole('textbox',{name:'Specification'});
  expect(specification).toHaveProperty('value','');
  expect(specification).toHaveProperty('placeholder','Enter specification');
  expect(screen.queryByText(/Fill the marked fields/)).toBeNull();
  click('Replace Purpose');
  const placeholder = 'Check B24 to [Enter specification].';
  const expected = placeholder;
  expect(body.value).toBe(expected);
  expect(screen.getByText('[Enter specification]',{selector:'mark'})).toBeTruthy();
  expect(screen.queryByText(/Fields to complete/)).toBeNull();
  click('Undo');
  expect(body.value).toBe(note);
  click('Replace Purpose'); click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'p1',[
    {id:'one',text:expected,pattern_id:template.id},
  ],undefined));
  view.unmount();
  const reopened = show({...purpose,wording:conflict,blocks:[paragraph('one',placeholder)]});
  await finderReady();
  expect(reopened.body.value).toBe(expected);
  expect(screen.getByText('[Enter specification]',{selector:'mark'})).toBeTruthy();
  expect(screen.queryByText(/Fields to complete/)).toBeNull();
  fireEvent.change(reopened.body,{target:{value:expected.replace(']','')}});
  expect(screen.getByText(/Fields to complete/).textContent).toContain('Specification');
  fireEvent.change(reopened.body,{target:{value:'[Enter preconditioning; see [Enter specification].'}});
  expect(screen.getByText('[Enter specification]',{selector:'mark'})).toBeTruthy();
  expect(screen.getByText(/Fields to complete/).textContent).toBe('Fields to complete · Preconditioning');
  fireEvent.change(reopened.body,{target:{value:expected.replace('[Enter specification]','GS-123 Rev A')}});
  expect(screen.queryByText(/Fields to complete/)).toBeNull();
  expect(screen.getByText(basisReason)).toBeTruthy();
});

it.each([false,true])('reuses manual preview fields but keeps later edits, earlier paragraph removed: %s',async removed=>{
  const blocks = removed ? [paragraph('one','First.'),paragraph('two','Initial.')] : purpose.blocks;
  const {body} = show({...purpose,blocks,wording:conflict});
  if (removed) fireEvent.change(body,{target:{value:'Initial.',selectionStart:0,selectionEnd:0}});
  vi.mocked(previewWording).mockImplementation(async (_,input)=>({...template,text:input.text,warnings:[]}));
  const field = screen.getByRole('textbox',{name:'Specification'});
  fireEvent.change(field,{target:{value:'GS-12-9001 Rev A'}});
  click('Replace Purpose');
  fireEvent.change(field,{target:{value:'GS-12-9001 Rev B'}});
  click('Save as template');
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  expect(screen.getByLabelText('Wording')).toHaveProperty('value','Check [Product] to [Specification].');
  expect(previewWording).toHaveBeenLastCalledWith('p',{chapter:1,text:template.text,scenario:'qualification',values:{}});
  click('Cancel');
  const edited = 'Check B24 to GS-12-9001 Rev A. Additional scope.';
  fireEvent.change(body,{target:{value:edited}});
  click('Save as template');
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  expect(previewWording).toHaveBeenLastCalledWith('p',{chapter:1,text:edited,scenario:'auto',values:conflict.values});
  expect(body.value).toBe(edited);
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('uses the latest manual preview value on one click and preserves unsaved work on Undo',async()=>{
  const {body,dirty} = show({...purpose,wording:conflict});
  await finderReady();
  const field = screen.getByRole('textbox',{name:'Specification'});
  fireEvent.change(field,{target:{value:'GS-14 Rev A'}});
  expect(dirty).toHaveBeenLastCalledWith(false);
  expect(screen.getByText('Preview changes not applied.')).toBeTruthy();
  expect(field.getAttribute('data-complete')).toBe('true');
  click('Replace Purpose');
  expect(screen.getByRole('textbox',{name:'Specification'})).toHaveProperty('value','GS-14 Rev A');
  fireEvent.change(field,{target:{value:'GS-14 Rev B'}});
  expect(screen.queryByRole('button',{name:'Replace text'})).toBeNull();
  fireEvent.change(body,{target:{value:'Manual correction.'}});
  click('Replace Purpose');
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
  click('Replace Purpose');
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
  click('Replace Purpose');
  expect(body).toHaveProperty('value','Check B24 to [Enter specification].');
  expect(button('Check test basis')).toHaveProperty('disabled',true);
});

it('finds a saved template by a linked report while keeping the project preview separate',async()=>{
  const linked = {...template,id:'linked',name:'Linked qualification',source_labels:['DL-2026-11-001 CPI 500 Report.docx']};
  const {body,view} = show({...purpose,wording:{...facts,templates:[linked]}});
  const search = screen.getByRole('searchbox',{name:'Search templates'});
  fireEvent.change(search,{target:{value:'11-001'}});
  expect(button('Linked qualification').getAttribute('aria-pressed')).toBe('true');
  expect(body.value).toBe('Initial.');
  expect(screen.getByText('B24').closest('mark')).toBeTruthy();
  view.unmount();
  const restored = show({...purpose,wording:{...facts,templates:[linked]}});
  expect(screen.getByRole('searchbox',{name:'Search templates'})).toHaveProperty('value','11-001');
  expect(restored.body.value).toBe('Initial.');
  fireEvent.change(screen.getByRole('searchbox',{name:'Search templates'}),{target:{value:'09-999'}});
  expect(screen.getByText('No matching templates.')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Replace Purpose'})).toBeNull();
});

it('pages through saved templates without changing the pending preview or writing Word',async()=>{
  const templates = Array.from({length:18},(_,i)=>({...template,id:'tpl-'+(i+1),
    name:'Example wording '+(i+1),text:'Test '+(i+1)+' uses {{product}} to {{specification}}.',rendered:undefined}));
  const wording = {...facts,templates,selected_id:'tpl-1',draft_values:{product:'B24'}};
  const chapter = {...purpose,wording};
  const first = show(chapter);
  const pager = ()=>within(screen.getByRole('navigation',{name:'Template pagination'}));
  const prev = ()=>pager().getByRole('button',{name:'Prev'});
  const next = ()=>pager().getByRole('button',{name:'Next'});
  const spec = ()=>within(screen.getByRole('region',{name:'Current project preview'})).getByRole('textbox',{name:'Specification'});
  expect(pager().getByText('Showing 1–8 of 18')).toBeTruthy();
  expect(screen.getAllByRole('button',{name:/^Example wording /})).toHaveLength(8);
  expect(button('Edit Example wording 8')).toBeTruthy();
  expect(button('Remove Example wording 8')).toBeTruthy();
  expect(prev()).toHaveProperty('disabled',true);
  fireEvent.change(spec(),{target:{value:'GS-12 Rev A'}});
  fireEvent.click(next());
  expect(pager().getByText('Showing 9–16 of 18')).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Example wording 1',exact:true})).toBeNull();
  expect(spec()).toHaveProperty('value','GS-12 Rev A');
  expect(first.body.value).toBe('Initial.');
  fireEvent.click(next());
  expect(pager().getByText('Showing 17–18 of 18')).toBeTruthy();
  expect(next()).toHaveProperty('disabled',true);
  first.view.unmount();

  const second = show(chapter);
  expect(pager().getByText('Page 3 / 3')).toBeTruthy();
  expect(spec()).toHaveProperty('value','GS-12 Rev A');
  fireEvent.click(next());
  expect(pager().getByText('Page 3 / 3')).toBeTruthy();
  fireEvent.click(prev());
  fireEvent.click(button('Example wording 9'));
  expect(spec()).toHaveProperty('value','');
  expect(button('Example wording 9').getAttribute('aria-pressed')).toBe('true');
  const search = screen.getByRole('searchbox',{name:'Search templates'});
  fireEvent.change(search,{target:{value:'Example wording'}});
  expect(pager().getByText('Page 1 / 3')).toBeTruthy();
  expect(spec()).toHaveProperty('value','GS-12 Rev A');
  fireEvent.change(search,{target:{value:'Example wording 10'}});
  expect(screen.queryByRole('navigation',{name:'Template pagination'})).toBeNull();
  expect(button('Example wording 10').getAttribute('aria-pressed')).toBe('true');
  expect(second.body.value).toBe('Initial.');
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('restores an unsaved template draft on return but discards it on explicit Cancel',async()=>{
  const chapter={...purpose,wording:facts};
  vi.mocked(previewWording).mockImplementation(async (_,input)=>({...template,text:input.text,warnings:[]}));
  const {view}=show(chapter);
  click('Save as template');
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  fireEvent.change(screen.getByLabelText('Wording'),{target:{value:'My unsaved wording.'}});
  view.unmount();
  show(chapter);
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  expect(screen.getByLabelText('Wording')).toHaveProperty('value','My unsaved wording.');
  click('Cancel');
  click('Save as template');
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  expect(screen.getByLabelText('Wording')).toHaveProperty('value','Initial.');
  expect(saveWording).not.toHaveBeenCalled();
  expect(saveWordChapter).not.toHaveBeenCalled();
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
const measured = {id:'measured',chapter:2,name:'Temperature rise',scenario:'measured',
  text:'The maximum rise was {{max_rise}} at {{current}} with an ambient temperature of {{ambient}}.'};
const reading = {max_rise:'18.60 °C',current:'320 A',ambient:'50 °C'};
const riseFacts:WordingContext = {origin:'system',scenario:'measured',values:reading,draft_values:reading,
  scope:[target],suggestion:rise,templates:[measured],selected_id:measured.id,coverage:{matrix_id:'m',has_confirmed_matrix:true,complete:true,
    rows:[{...step,status:'ready',reasons:[],result_ids:['actual'],applied_result_ids:['actual'],usable_result_ids:['actual']}],
    counts:{ready:1},pending_mappings:[]}};
const conclusion:ReportChapter = {id:'c2',number:2,title:'Conclusions',blocks:[paragraph('c',rise)],wording:riseFacts};
const confirm = 'Confirm conclusion against selected evidence';
const draft = 'Update preview';
const previewRegion = ()=>within(screen.getByRole('region',{name:'Current project preview'}));
function openConditions(){
  const results=screen.getByText('Test results');
  if (!results.closest('details')?.open) fireEvent.click(results);
  const section=screen.getByText('Scope and special conditions');
  if (!section.closest('details')?.open) fireEvent.click(section);
  return section;
}
function interim(cutoff_date:string){
  const values={cutoff_date,statement:'testing was in progress.'};
  const text='As of '+cutoff_date+', testing was in progress.';
  return {text,wording:{...riseFacts,selected_id:'interim',scenario:'interim',suggestion:text,values,draft_values:values,
    templates:[{id:'interim',chapter:2,scenario:'interim',name:'Interim',text:'As of {{cutoff_date}}, {{statement}}'}]}};
}

it('keeps scope selection open through zero and undoes the applied evidence along with the wording',async()=>{
  const alternate = {...target,group_id:'group-b',step_token:'4'};
  const another = {...step,...alternate,group_label:'B'};
  const coverage = {...riseFacts.coverage!,rows:[...riseFacts.coverage!.rows,
    {...riseFacts.coverage!.rows[0],...another,applied_result_ids:['second']}]};
  const {body} = show({...conclusion,wording:{...riseFacts,coverage}},false,
    {...working,context:{...working.context,steps:[step,another]}});
  const next = 'The maximum rise was 29.32 °C at 540 A with an ambient temperature of 70 °C.';
  const values={max_rise:'29.32 °C',current:'540 A',ambient:'70 °C'};
  vi.mocked(previewConclusion).mockResolvedValue({text:next,wording:{...riseFacts,scope:[alternate],coverage,
    values,draft_values:values,suggestion:next}});
  const section=openConditions();
  const first=screen.getByLabelText('A · 3 · Temperature rise');
  const second=screen.getByLabelText('B · 4 · Temperature rise');
  fireEvent.click(first);
  fireEvent.click(second);
  expect(section.closest('details')?.open).toBe(true);
  expect(previewRegion().queryByText('18.60 °C')).toBeNull();
  click(draft);
  await previewRegion().findByText('29.32 °C');
  expect(body.value).toBe(rise);
  click('Replace Conclusions');
  expect(body.value).toBe(next);
  fireEvent.click(first);
  fireEvent.click(second);
  const later='The maximum rise was ≤18.60 °C at 320 A.';
  vi.mocked(previewConclusion).mockResolvedValue({text:later,wording:{...riseFacts,scope:[target],coverage,
    templates:[{...measured,text:'The maximum rise was {{max_rise}} at {{current}}.'}],
    draft_values:{...reading,max_rise:'≤18.60 °C'},suggestion:later}});
  click(draft);
  await previewRegion().findByText('≤18.60 °C');
  click('Replace Conclusions');
  expect(body.value).toBe(later);
  click('Undo');
  expect(body.value).toBe(rise);
  expect(first).toHaveProperty('checked',true);
  expect(second).toHaveProperty('checked',false);
  expect(previewRegion().getByText('18.60 °C')).toBeTruthy();
  expect(previewRegion().queryByText('29.32 °C')).toBeNull();
  expect(screen.queryByLabelText(confirm)).toBeNull();
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('restores the last applied interim cut-off and preserves unsaved edits after a second revision',async()=>{
  const {body} = show(conclusion,false,working);
  openConditions();
  fireEvent.change(screen.getByLabelText('Conclusion type'),{target:{value:'interim'}});
  async function revise(date:string) {
    fireEvent.change(screen.getByLabelText('Cut-off date'),{target:{value:date}});
    vi.mocked(previewConclusion).mockResolvedValue(interim(date));
    click(draft);
    await previewRegion().findByText(date);
    click('Replace Conclusions');
  }
  await revise('2026-12-11');
  const manual = body.value+' Laboratory note.';
  fireEvent.change(body,{target:{value:manual}});
  await revise('2026-12-12');
  await revise('2026-12-13');
  click('Undo');
  expect(body.value).toBe(manual);
  expect(screen.getByLabelText('Cut-off date')).toHaveProperty('value','2026-12-11');
  expect(screen.queryByLabelText(confirm)).toBeNull();
});

const short = 'The samples successfully completed the tested items and met the specified requirements.';
const shortTemplate = {id:'s',chapter:2,name:'Samples · Short',scenario:'tested_pass',text:short};
const sectionTemplate = {id:'c',chapter:2,name:'Section · Specification',scenario:'section_pass',
  text:'The {{product}} completed all test items for Section {{section}} of {{specification}}.'};

it('offers Conclusions templates before evidence is complete and never asserts a review on save',async()=>{
  const item = {...shortTemplate,reason:'Check results.'};
  const {body}=show({...conclusion,wording:{...riseFacts,templates:[item,template],reason:'Confirm the evidence.'}},false,working);
  expect(screen.queryByRole('button',{name:'Use template'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Qualification'})).toBeNull();
  expect(screen.getByRole('region',{name:'Conclusions templates'})).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Replace Purpose'})).toBeNull();
  expect(screen.queryByLabelText(confirm)).toBeNull();
  fireEvent.change(body,{target:{value:'Handwritten.'}});
  click('Replace Conclusions');
  expect(body.value).toBe(short);
  expect(document.activeElement).toBe(body);
  click('Undo');
  expect(body.value).toBe('Handwritten.');
  click('Replace Conclusions');
  click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',
    [{id:'c',text:short,pattern_id:'s'}],undefined));
});

it('keeps chapter 2 search, draft variables, pagination and Undo independent from Purpose',()=>{
  const others=Array.from({length:7},(_,i)=>({...shortTemplate,id:'s'+i,name:'Other '+i}));
  const chapter={...conclusion,wording:{...riseFacts,origin:'manual' as const,scenario:'section_pass',
    draft_values:{product:'CPI 500',specification:'GS-12-2225'},
    templates:[shortTemplate,...others,sectionTemplate],selected_id:'s'}};
  const {body,view}=show(chapter,false,working);
  expect(screen.getByText('Showing 1–8 of 9')).toBeTruthy();
  click('Next');
  click('Section · Specification');
  fireEvent.change(screen.getByRole('textbox',{name:'Section'}),{target:{value:'9.7'}});
  click('Replace Conclusions');
  expect(body.value).toBe('The CPI 500 completed all test items for Section 9.7 of GS-12-2225.');
  fireEvent.change(screen.getByRole('searchbox'),{target:{value:'Section'}});
  view.unmount();
  const first=show({...purpose,wording:facts},false,working);
  expect(screen.getByRole('searchbox')).toHaveProperty('value','');
  expect(screen.queryByRole('button',{name:'Undo'})).toBeNull();
  first.view.unmount();
  const restored=show(chapter,false,working);
  expect(screen.getByRole('searchbox')).toHaveProperty('value','Section');
  expect(screen.getByRole('textbox',{name:'Section'})).toHaveProperty('value','9.7');
  expect(restored.body.value).toContain('9.7');
  click('Undo');
  expect(restored.body.value).toBe(rise);
});

it('replaces a single editable conclusion without splitting its fixed Word paragraph',async()=>{
  const two = {...shortTemplate,id:'two',name:'Two paragraphs',text:short+'\nSecond.'};
  const {body}=show({...conclusion,blocks:[{...paragraph('c','DRAFT'),structural_editable:false}],
    wording:{...riseFacts,templates:[shortTemplate,two]}},false,working);
  click('Samples · Short');
  click('Replace Conclusions');
  expect(body.value).toBe(short);
  click('Undo');
  expect(body.value).toBe('DRAFT');
  click('Two paragraphs');
  expect(button('Replace Conclusions')).toHaveProperty('disabled',true);
  click('Samples · Short');
  click('Replace Conclusions');
  click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',
    [{id:'c',text:short,pattern_id:'s'}],undefined));
});

it('keeps the existing Word table outside a chapter replacement',()=>{
  const {body}=show({...conclusion,blocks:[paragraph('c','Note.'),{id:'tb',kind:'table',editable:false,rows:[['Read only']],editable_cells:[[false]],layout:[[{span:1,merge:null}]]}],
    wording:{...riseFacts,templates:[shortTemplate]}},false,working);
  expect(button('Replace Conclusions')).toHaveProperty('disabled',true);
  expect(body.value).toBe('Note.\n[Table 1]');
});

it('keeps the failed step visible, with an explicit choice between a draft and the evidence statement',()=>{
  const text = 'Group A / Step 3 did not meet the requirements.';
  const failed = {...riseFacts.coverage!.rows[0],evidence:[{result_id:'actual',component:'external_reference',
    source:'Current file',locator:'1',outcome:'fail',status:'applied' as const,reason:''}]};
  const original = 'The results are in Section 6.';
  const values={statement:text};
  const exception={id:'failure',chapter:2,scenario:'exception',name:'Exceptions',text:'{{statement}}'};
  const {body} = show({...conclusion,blocks:[paragraph('c',original)],
    wording:{...riseFacts,origin:'manual',scenario:'exception',values,draft_values:values,selected_id:exception.id,
      suggestion:text,templates:[shortTemplate,exception],coverage:{...riseFacts.coverage!,rows:[failed]}}},false,working);
  expect(screen.getByText(/Failed step/i).textContent).toContain('A / 3');
  expect(body.value).toBe(original);
  expect(screen.queryByRole('button',{name:'Use revision'})).toBeNull();
  click('Replace Conclusions');
  expect(body.value).toBe(text);
  click('Undo');
  expect(body.value).toBe(original);
  click(shortTemplate.name);
  click('Replace Conclusions');
  expect(body.value).toBe(short);
  expect(screen.queryByLabelText(confirm)).toBeNull();
  expect(screen.getByText(/Failed step/i).textContent).toContain('A / 3');
});

it('marks the narrower evidence scope in the draft but saves only the reusable sentence',async()=>{
  const item={...shortTemplate,draft_text:short.replace('tested items','tested items ({{confirmed_scope}})')};
  const current={...riseFacts,scenario:'tested_pass',draft_values:{confirmed_scope:'Group A / Step 3'},
    templates:[item],selected_id:item.id};
  const {body}=show({...conclusion,wording:current},false,working);
  expect(previewRegion().getByText('Group A / Step 3').tagName).toBe('MARK');
  click('Replace Conclusions');
  expect(body.value).toContain('tested items (Group A / Step 3)');
  vi.mocked(previewWording).mockResolvedValue({...item,warnings:[]});
  vi.mocked(saveWording).mockResolvedValue({...item,reused:true});
  vi.mocked(listWording).mockResolvedValue(current);
  click('Save as template');
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  expect(screen.getByRole('textbox',{name:'Wording'})).toHaveProperty('value',short);
  click('Save template');
  await screen.findByText('Already saved as Samples · Short.');
  expect(saveWording).toHaveBeenCalledWith('p',expect.objectContaining({chapter:2,text:short,auto_name:true}));
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('imports, exports, edits and archives only Conclusions without rewriting the draft',async()=>{
  const current={...riseFacts,templates:[shortTemplate]};
  const {body}=show({...conclusion,wording:current},false,working);
  fireEvent.change(body,{target:{value:'Pending final results.'}});
  vi.mocked(conclusionTemplates.download).mockRejectedValueOnce(new Error('Offline.'));
  click('Export all Conclusions templates');
  await screen.findByRole('alert');
  expect(conclusionTemplates.download).toHaveBeenCalledWith('p');
  expect(exportPurposeTemplates).not.toHaveBeenCalled();
  click('Close');
  const file=new File(['{}'],'conclusions.json');
  const preview={token:'review',new_templates:[sectionTemplate],skipped:1,errors:[]};
  vi.mocked(conclusionTemplates.preview).mockResolvedValue(preview);
  vi.mocked(conclusionTemplates.upload).mockResolvedValue({imported:1,skipped:1});
  vi.mocked(listWording).mockResolvedValue({...current,templates:[shortTemplate,sectionTemplate]});
  fireEvent.change(screen.getByLabelText('Conclusions template file'),{target:{files:[file]}});
  fireEvent.click(await screen.findByRole('button',{name:'Import 1'}));
  await waitFor(()=>expect(screen.queryByRole('dialog')).toBeNull());
  expect(conclusionTemplates.upload).toHaveBeenCalledWith('p',file,'review');
  expect(importPurposeTemplates).not.toHaveBeenCalled();
  vi.mocked(previewWording).mockResolvedValue({...sectionTemplate,warnings:[]});
  click('Edit '+sectionTemplate.name);
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  expect(previewWording).toHaveBeenCalledWith('p',expect.objectContaining({chapter:2,version_of:sectionTemplate.id}));
  expect(screen.getByText('[Section]').tagName).toBe('MARK');
  click('Cancel');
  click('Remove '+sectionTemplate.name);
  expect(updateTemplate).not.toHaveBeenCalled();
  expect(screen.getByText(/removed from the Conclusions list/)).toBeTruthy();
  vi.mocked(listWording).mockResolvedValue(current);
  click('Remove');
  await waitFor(()=>expect(screen.queryByRole('dialog')).toBeNull());
  expect(updateTemplate).toHaveBeenCalledWith('p',sectionTemplate,'archive');
  expect(body.value).toBe('Pending final results.');
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it.each(['current','stale'] as const)('keeps reviewed text even if the automatic source remains after a %s review',status=>{
  const {body} = show({...conclusion,blocks:[paragraph('c','Previously reviewed text.')],
    review:{scope:[target],status,source_ids:[],note:''},wording:{...riseFacts,previous:''}},false,working);
  expect(body.value).toBe('Previously reviewed text.');
  expect(screen.queryByRole('button',{name:'Undo'})).toBeNull();
});

it('keeps test results collapsed in normal editing, including after a manual edit',async()=>{
  const current='All selected tests passed.';
  const {body}=show({...conclusion,blocks:[paragraph('c',current)],
    wording:{...riseFacts,scenario:'tested_pass',suggestion:current,values:{},draft_values:{}}},false,working);
  expect(screen.getByText('Test results').closest('details')?.open).toBe(false);
  fireEvent.change(body,{target:{value:'Reviewed wording.'}});
  expect(screen.queryByLabelText(confirm)).toBeNull();
  click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',[{id:'c',text:'Reviewed wording.'}],undefined));
});

it('binds measured conditions to one applied result and keeps the supporting record in a draft without confirming it',async()=>{
  const {body} = show(conclusion,false,working);
  expect(previewRegion().getByText('18.60 °C')).toBeTruthy();
  expect(body.value).not.toMatch(/airflow|passed/i);
  openConditions();
  fireEvent.change(screen.getByLabelText('Conclusion type'),{target:{value:'measurement'}});
  expect(screen.queryByText(/Not applied/)).toBeNull();
  expect(screen.queryByText('History.docx')).toBeNull();
  fireEvent.change(screen.getByLabelText('Confirmed airflow strictly below'),{target:{value:'0.50 m/s'}});
  fireEvent.change(screen.getByLabelText('Recorded rise relation'),{target:{value:'≤'}});
  fireEvent.change(screen.getByLabelText('Supporting record'),{target:{value:'verified'}});
  fireEvent.change(screen.getByLabelText('Location in supporting record'),{target:{value:'Log 3'}});
  const text = 'A rise of ≤18.60 °C was measured at 320 A, 50 °C ambient and airflow below 0.50 m/s.';
  const values={...reading,max_rise:'≤18.60 °C',airflow_limit:'0.50 m/s'};
  const flow={id:'flow',name:'Temperature rise · Airflow',chapter:2,scenario:'measured_airflow',
    text:'A rise of {{max_rise}} was measured at {{current}}, {{ambient}} ambient and airflow below {{airflow_limit}}.'};
  vi.mocked(previewConclusion).mockResolvedValue({text,wording:{...riseFacts,selected_id:'flow',suggestion:text,
    scenario:'measured_airflow',values,draft_values:values,templates:[measured,flow]}});
  click(draft);
  await previewRegion().findByText('≤18.60 °C');
  expect(previewConclusion).toHaveBeenCalledWith('p','copy',7,[target],conditions);
  expect(body.value).toBe(rise);
  click('Replace Conclusions');
  expect(body.value).toBe(text);
  expect(screen.queryByLabelText(confirm)).toBeNull();
  click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',[{id:'c',text,pattern_id:'flow'}],
    undefined,undefined,undefined,{scope:[target],details:conditions}));
});

it('ties incoming preconditioning to the chosen samples and clears attestation on source changes',async()=>{
  show(conclusion,false,working);
  openConditions();
  fireEvent.change(screen.getByLabelText('Conclusion type'),{target:{value:'measurement'}});
  fireEvent.change(screen.getByLabelText('Completed preconditioning'),{target:{value:'Salt spray'}});
  fireEvent.change(screen.getByLabelText('Supporting record'),{target:{value:'verified'}});
  fireEvent.change(screen.getByLabelText('Location in supporting record'),{target:{value:'Request p. 1'}});
  const incoming = screen.getByLabelText(/Received after treatment/);
  fireEvent.click(incoming);
  expect(incoming.textContent || incoming.parentElement?.textContent).toContain('A1');
  vi.mocked(previewConclusion).mockResolvedValue({text:rise,wording:riseFacts});
  click('Update preview');
  await waitFor(()=>expect(previewConclusion).toHaveBeenCalledWith('p','copy',7,[target],expect.objectContaining({
    preconditioning_origin:'received',sample_ids:['A1'],received_samples_confirmed:true,
    result_id:'actual',source_id:'verified',locator:'Request p. 1',preconditioning:'Salt spray'
  })));
  fireEvent.change(screen.getByLabelText('Supporting record'),{target:{value:''}});
  expect(screen.getByLabelText(/Received after treatment/)).toHaveProperty('checked',false);
});

it('withdraws the previous interim suggestion when the operator changes the cut-off date',async()=>{
  const {body} = show(conclusion,false,working);
  openConditions();
  fireEvent.change(screen.getByLabelText('Conclusion type'),{target:{value:'interim'}});
  fireEvent.change(screen.getByLabelText('Cut-off date'),{target:{value:'2026-12-13'}});
  vi.mocked(previewConclusion).mockResolvedValue(interim('2026-12-13'));
  click(draft);
  await previewRegion().findByText('2026-12-13');
  expect(previewConclusion).toHaveBeenCalledWith('p','copy',7,[target],{kind:'interim',cutoff_date:'2026-12-13'});
  fireEvent.change(screen.getByLabelText('Cut-off date'),{target:{value:'2026-12-14'}});
  expect(previewRegion().queryByText('2026-12-13')).toBeNull();
  expect(screen.queryByLabelText(confirm)).toBeNull();
  expect(body.value).toBe(rise);
});

it('keeps the template editor open on an edit conflict and retains the report draft', async()=>{
  const {body} = show({...purpose,wording:facts});
  const revised = {...template,text:'Verify {{product}} against {{specification}}.'};
  vi.mocked(previewWording).mockResolvedValue({...revised,warnings:[]});
  vi.mocked(saveWording).mockRejectedValueOnce(new Error('Original version changed.'));
  click('Edit Qualification');
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  click('Save template');
  await screen.findByText(/Original version changed/);
  expect(screen.getByRole('dialog',{name:'Edit template'})).toBeTruthy();
  expect(saveWording).toHaveBeenCalledWith('p',{chapter:1,auto_name:true,scenario:'qualification',name:template.name,text:revised.text,version_of:'phrase'});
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

it('reports a separate scope variant, never an update to the original tested-items template',async()=>{
  const variant={...shortTemplate,id:'broad',name:'All test items · Short',saved_variant:true,scenario:'all_pass',
    text:short.replace('the tested items','all test items')};
  const current={...riseFacts,templates:[shortTemplate]};
  const {body}=show({...conclusion,wording:current},false,working);
  vi.mocked(previewWording).mockImplementation(async (_,input)=>({...variant,text:input.text,warnings:[]}));
  vi.mocked(saveWording).mockResolvedValue(variant);
  vi.mocked(listWording).mockResolvedValue({...current,templates:[shortTemplate,variant]});
  click('Edit '+shortTemplate.name);
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  fireEvent.change(screen.getByLabelText('Wording'),{target:{value:variant.text}});
  await waitFor(()=>expect(button('Save template')).toHaveProperty('disabled',false));
  expect(previewWording).toHaveBeenCalledWith('p',{chapter:2,text:variant.text,scenario:'auto',version_of:shortTemplate.id,values:{}});
  click('Save template');
  await screen.findByText(/Saved separately as All test items/);
  expect(button(shortTemplate.name)).toBeTruthy();
  expect(button(variant.name).getAttribute('aria-pressed')).toBe('true');
  expect(body.value).toBe(rise);
});

it('lets authors save a placeholder and edit it in place, without ever carrying a previous verdict across scenarios',async()=>{
  const draft={id:'retest',chapter:2,name:'Retest',scenario:'retest',text:'Retested. {{statement}}'};
  const values={statement:'No applicable failures.'};
  const {body}=show({...conclusion,wording:{...riseFacts,templates:[draft],scenario:'exception',
    values,draft_values:values}},false,working);
  expect(previewRegion().getByRole('textbox',{name:'Evidence statement'})).toHaveProperty('value','');
  click('Replace Conclusions');
  expect(body.value).toBe('Retested. [Enter evidence statement]');
  body.setSelectionRange(19,19);
  fireEvent.click(body);
  expect(body.value.slice(body.selectionStart,body.selectionEnd)).toBe('[Enter evidence statement]');
  click('Save chapter');
  await waitFor(()=>expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',
    [{id:'c',text:'Retested. [Enter evidence statement]',pattern_id:'retest'}],undefined));
});

it('opens a saved interim draft on its own page without reordering the common templates',()=>{
  const common=Array.from({length:8},(_,i)=>({...shortTemplate,id:'s'+i,name:'Common '+i}));
  const {wording,text}=interim('2026-12-15');
  const {body}=show({...conclusion,blocks:[paragraph('c',text)],wording:{...wording,
    templates:[...common,...wording.templates]}},false,working);
  expect(button('Interim').getAttribute('aria-pressed')).toBe('true');
  expect(screen.getByText('Page 2 / 2')).toBeTruthy();
  click('Prev');
  expect(button('Common 0')).toBeTruthy();
  expect(body.value).toBe(text);
});

it.each([false,true])('undoes a series of conclusion trials after reopening, with manual original %s',async manual=>{
  const {body,view}=show(conclusion,false,working);
  const original=manual ? rise+' Engineer note.' : rise;
  if (manual) fireEvent.change(body,{target:{value:original}});
  body.setSelectionRange(1,4,'backward');
  openConditions();
  fireEvent.change(screen.getByLabelText('Conclusion type'),{target:{value:'interim'}});
  fireEvent.change(screen.getByLabelText('Cut-off date'),{target:{value:'2026-12-15'}});
  vi.mocked(previewConclusion).mockResolvedValue(interim('2026-12-15'));
  click(draft);
  await previewRegion().findByText('2026-12-15');
  click('Replace Conclusions');
  expect(body.value).toContain('2026-12-15');
  view.unmount();
  const restored=show(conclusion,false,working);
  expect(restored.body.value).toContain('2026-12-15');
  openConditions();
  fireEvent.change(screen.getByLabelText('Cut-off date'),{target:{value:'2026-12-16'}});
  vi.mocked(previewConclusion).mockResolvedValue(interim('2026-12-16'));
  click(draft);
  await previewRegion().findByText('2026-12-16');
  click('Replace Conclusions');
  expect(restored.body.value).toContain('2026-12-16');
  expect(!!screen.queryByRole('button',{name:'Discard edits'})).toBe(manual);
  restored.view.unmount();
  const reopened=show(conclusion,false,working);
  expect(reopened.body.value).toContain('2026-12-16');
  click('Undo');
  expect(reopened.body.value).toBe(original);
  expect([reopened.body.selectionStart,reopened.body.selectionEnd,reopened.body.selectionDirection]).toEqual([1,4,'backward']);
  openConditions();
  expect(screen.getByLabelText('Conclusion type')).toHaveProperty('value','');
  expect(previewRegion().getByText('18.60 °C')).toBeTruthy();
});

it('distinguishes waiting for results, partial coverage and results awaiting adoption at the collapsed heading',()=>{
  const ready=riseFacts.coverage!.rows[0];
  const missing={...ready,status:'missing' as const,applied_result_ids:[],usable_result_ids:[],result_ids:[]};
  const other={...step,group_id:'group-b',group_label:'B',step_token:'4'};
  const summary=()=>screen.getByText('Test results').closest('summary')!.textContent;
  const open=(rows:typeof ready[])=>show({...conclusion,wording:{...riseFacts,scope:rows,
    coverage:{...riseFacts.coverage!,complete:false,rows}}},false,{...working,context:{...working.context,steps:rows}});
  const waiting=open([missing]);
  expect(summary()).toMatch(/1 step awaiting results.*A \/ 3.*Record in Section 6/);
  waiting.view.unmount();
  const partial=open([ready,{...missing,...other}]);
  expect(summary()).toMatch(/1 missing result.*B \/ 4.*Record in Section 6/);
  partial.view.unmount();
  const pending=open([{...ready,applied_result_ids:[]}]);
  expect(summary()).toMatch(/1 unapplied result.*A \/ 3.*Apply in Section 6/);
  pending.view.unmount();
  const stale={result_id:'old',status:'stale' as const,outcome:'fail',component:'llcr',source:'Earlier LLCR',locator:'1',reason:''};
  open([{...ready,status:'needs_review',evidence:[stale]}]);
  expect(summary()).toMatch(/Evidence changed.*1 step.*A \/ 3.*Review in Section 6/);
  expect(summary()).not.toMatch(/failed/i);
});

it('announces changed evidence even if the proposed wording no longer has a current preview',()=>{
  show({...conclusion,wording:{...riseFacts,draft_stale:true}},false,working);
  expect(screen.getByText('Test results').closest('summary')?.textContent).toMatch(/Evidence changed.*Update preview/);
});

it('shows a compact editable measurement with its unit, preserves precision, and keeps the source of resolved fields',()=>{
  const {body}=show({...conclusion,wording:{...riseFacts,draft_values:{...reading,max_rise:''}}},false,working);
  const input=previewRegion().getByLabelText('Maximum rise') as HTMLInputElement;
  expect(input.parentElement?.textContent).toMatch(/^\s*°C\s*$/);
  expect(previewRegion().getByText('320 A').title).toContain('Section 6');
  expect(previewRegion().getByText('50 °C').parentElement?.textContent).toBe('50 °C.');
  input.focus();
  fireEvent.change(input,{target:{value:'≤'}});
  expect(document.activeElement).toBe(input);
  fireEvent.change(input,{target:{value:'≤52.10'}});
  click('Replace Conclusions');
  expect(body.value).toBe(rise.replace('18.60','≤52.10'));
});
