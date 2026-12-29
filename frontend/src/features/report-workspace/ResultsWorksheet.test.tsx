import {act, cleanup, fireEvent, waitFor, render, screen, within} from '@testing-library/react';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import {getTested} from '../../api/tested';
import {ApiRequestError} from '../../api/client';
import {getWorksheetDrafts, saveWorksheetDraft, confirmWorksheetResult, type WorksheetDraft, getWorksheet, getWorksheetWord, type WorksheetWord} from '../../api/resultsWorksheet';
import ResultsWorksheet from './ResultsWorksheet';
import {loadVerifiedWorksheet} from './useWorksheet';
import type {ReportAuthoringState} from '../../api/reportAuthoring';

vi.mock('../../api/resultsWorksheet', () => ({
  checkWorksheet: async (...args:Parameters<typeof import('../../api/resultsWorksheet').checkWorksheet>) =>
    (await import('./worksheetCheck.testHelpers')).checkedRead(...args),
  getWorksheetDrafts:vi.fn(), saveWorksheetDraft:vi.fn(),confirmWorksheetResult:vi.fn(),getWorksheet:vi.fn(), getWorksheetWord:vi.fn()}));

vi.mock('../../api/tested',()=>({getTested:vi.fn(),listenTested:()=>()=>{}}));
const profile=vi.hoisted(()=>({profile:{display_name:'QA'},loaded:true,busy:false,error:null}));
vi.mock('../../currentUser',()=>({useCurrentProfile:()=>profile,refreshCurrentProfile:vi.fn()}));

const step = {projectId:'P1',matrix:'M6',group:'idB',row:'contact',token:'10(b)'};
const rows = ['10(a)','10(b)'].map(token => ({
  token,qualitative:false,row_id:'contact',test:'LLCR',requirement:'After ≤ 0.35 mΩ',description:'Final LLCR',
}));
const plan = {project_id:'P1',matrix_id:'M6',revision:6,
  groups:[{id:'idA',label:'A',rows}, {id:'idB',label:'B',rows}]};
const manual = ['10(b)','LLCR','ΔR ≤ 0.35 mΩ','Manual description','Hand edited','Fail'];
const word: WorksheetWord = {
  project_id:'P1', matrix_id:'M6',status:'changed',basis:'a'.repeat(64),notice:'External changes',file_name:'Report.docx',
  groups:[{label:'B',headers:['No.','Test','Requirement','Step Description','Result','Comment'],
    rows:[manual,['10(a)','LLCR','','','Initial','']]}],
};
const props = {projectId:'P1', target:step, onPendingChange:vi.fn(), onStepChange:vi.fn()};

const empty = {project_id:'P1',matrix_id:'M6',editable:true,reason:'',rows:[]};
const blank = {...word,status:'none' as const,basis:'none',notice:'',file_name:'',groups:[]};
beforeEach(() => {
  profile.profile.display_name='QA';
  window.history.replaceState({}, '');
  vi.resetAllMocks();
  vi.mocked(getWorksheetDrafts).mockResolvedValue(empty);
  vi.mocked(saveWorksheetDraft).mockImplementation(async (_,req)=>({...req,version:req.expected_version+1,decision:null}));
  vi.mocked(getWorksheet).mockResolvedValue(plan);
  vi.mocked(getWorksheetWord).mockResolvedValue(word);
});
afterEach(cleanup);

it('focuses the exact blank result and needs no Word output', async () => {
  vi.mocked(getWorksheetWord).mockResolvedValue(blank);
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText(/No project Word report/);
  expect(screen.getByRole('table',{name:'Test results for B'})).toBeTruthy();
  expect(screen.getAllByRole('columnheader').length).toBe(7);
  expect(screen.getByRole('textbox',{name:'Step 10(b) Result'})).toBe(document.activeElement);
  expect(screen.getAllByRole('textbox')).toHaveLength(4);
  expect(screen.queryByDisplayValue('Pass')).toBeNull();
  expect(textBox('Step 10(b) Comment').value).toBe('');
  expect(props.onPendingChange).toHaveBeenLastCalledWith(false);
});

it('saves ordinary worksheet drafts when only the saved report content is available', async () => {
  const basis='c'.repeat(64);
  const notice='Restore the approved template to verify results or generate the report.';
  vi.mocked(getWorksheet).mockResolvedValue({...plan,groups:plan.groups.map(group=>({
    ...group,rows:group.rows.map(row=>({...row,qualitative:true,normal_result:'No damage'})),
  }))});
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,basis,notice,status:'saved_content'});
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText(notice);
  const result=textBox('Step 10(b) Result');
  expect(result.value).toBe('Hand edited');
  fireEvent.change(result,{target:{value:'Saved observation'}});
  fireEvent.blur(result);
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledWith('P1',expect.objectContaining({
    result:'Saved observation',basis,step_token:'10(b)',expected_version:0,
  })));
  expect(screen.queryByRole('button',{name:'Quick fill'})).toBeNull();
  expect(screen.queryByRole('button',{name:'Fill normal results'})).toBeNull();
  expect(confirmWorksheetResult).not.toHaveBeenCalled();
});

it('preserves manual text, header and the differing Matrix requirement', async () => {
  render(<ResultsWorksheet {...props}/>);
  const cell = await screen.findByDisplayValue('Hand edited');
  const row = within(cell.closest('tr')!);
  expect(cell).toBe(document.activeElement);
  expect(row.getByText('ΔR ≤ 0.35 mΩ')).toBeTruthy();
  expect(row.getByText('After ≤ 0.35 mΩ')).toBeTruthy();
  expect(row.getByDisplayValue('Fail')).toBeTruthy();
  expect(screen.getByText('No.')).toBeTruthy();
  expect(screen.getByText('External changes')).toBeTruthy();
  expect(props.onStepChange).toHaveBeenLastCalledWith(step,plan.groups[1]);
});

it.each(['duplicate','missing suffix','different test'])('keeps %s Word rows separate from the plan', async mismatch => {
  const changed = mismatch === 'duplicate' ? [manual,manual] :
    [[mismatch === 'missing suffix' ? '10' : '10(b)',mismatch === 'different test' ? 'IR' : 'LLCR',...manual.slice(2)]];
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,groups:[{...word.groups[0],rows:changed}]});
  render(<ResultsWorksheet {...props}/>);
  const original = await screen.findByText(/Original Word table/);
  const sheet = within(screen.getByRole('table',{name:'Test results for B'}));
  expect(sheet.queryByText('Fail')).toBeNull();
  expect(sheet.getByRole('cell',{name:'Step 10(b) Result'}).textContent).toContain('Unmatched');
  expect(original.parentElement!.textContent).toContain('Hand edited');
});

it('shows removed or renamed Word groups separately and never applies their results', async () => {
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,groups:[{...word.groups[0],label:'Old group'}]});
  render(<ResultsWorksheet {...props}/>);
  const raw = await screen.findByText(/Original Word table · Old group/);
  expect(raw.closest('details')!.textContent).toContain('Hand edited');
  const table = screen.getByRole('table',{name:'Test results for B'});
  expect(table.textContent).not.toContain('Hand edited');
  expect(table.textContent).not.toContain('Fail');
});

it('never guesses a changed Matrix or a duplicate full identity', async () => {
  const page = render(<ResultsWorksheet {...props} target={{...step,matrix:'old'}}/>);
  await screen.findByRole('alert');
  expect(screen.queryByRole('table')).toBeNull();
  vi.mocked(getWorksheet).mockResolvedValue({...plan,groups:[{...plan.groups[1],rows:[...rows,rows[1]]}]});
  page.rerender(<ResultsWorksheet {...props}/>);
  await screen.findByRole('alert');
  expect(getWorksheetWord).not.toHaveBeenCalled();
});

it('shows the group name separately from the option progress, keeps Fail and updates Matrix quantities on switch',async()=>{
  vi.mocked(getTested).mockResolvedValue({
    project_id:'P1',matrix_id:'M6',revision:1,
    rows:plan.groups.flatMap(g=>g.rows.map(row=>({
      group_id:g.id,row_id:row.row_id,step_token:row.token,state:'tested' as const,
    }))),
  });
  vi.mocked(getWorksheet).mockResolvedValue({...plan,groups:[
    {...plan.groups[0],label:'Group A',rows:rows.map(row=>({...row,samples:'3+2'}))},
    {...plan.groups[1],rows:rows.map(row=>({...row,samples:'17'}))},
  ]});
  vi.mocked(getWorksheetWord).mockResolvedValue(blank);
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,
    adoption:{basis:'none',token:'plan',written:0,ready:0,outdated:0,conflicts:0,can_save:false,message:''},
    rows:[{group_id:'idB',row_id:'contact',step_token:'10(b)',basis:'none',base_result:'',base_comment:'',
      result:'Damage',observation:'Damage',comment:'Fail',version:1,
      decision:{outcome:'fail',confirmed_by:'QA',confirmed_at:'2026-12-20'}}]});
  render(<ResultsWorksheet {...props}/>);
  const picker=await screen.findByRole('combobox',{name:'Current group'});
  await within(picker).findByRole('option',{name:'B · 2/2 tested · Fail'});
  expect(screen.getByText('Group B')).toBeTruthy();
  expect(screen.getByText('17 sets')).toBeTruthy();
  expect(screen.getByText('1/2 confirmed')).toBeTruthy();
  expect(screen.getByText('0 written to Word')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Previous group'}));
  expect(screen.getByText('Group A')).toBeTruthy();
  expect(screen.getByText('3+2')).toBeTruthy();
  expect(screen.queryByText('17 sets')).toBeNull();
  expect(screen.getByText('0/2 confirmed')).toBeTruthy();
  expect(getWorksheet).toHaveBeenCalledTimes(1);
});

it.each(['6',undefined])('omits a shared sample count if a row differs or is missing (%s)',async second=>{
  vi.mocked(getWorksheetWord).mockResolvedValue(blank);
  vi.mocked(getWorksheet).mockResolvedValue({...plan,groups:[plan.groups[0],
    {...plan.groups[1],rows:rows.map((row,i)=>({...row,samples:i?second:'17'}))}]});
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('Group B');
  expect(screen.queryByText(/^(17|6) sets$/)).toBeNull();
});

it('late Word reads cannot steal focus or change the chosen group', async () => {
  let complete!: (value:WorksheetWord) => void;
  vi.mocked(getWorksheetWord).mockReturnValue(new Promise(resolve=>{complete=resolve;}));
  render(<ResultsWorksheet {...props}/>);
  const tab = await screen.findByRole('combobox',{name:'Current group'});
  tab.focus();
  fireEvent.change(tab,{target:{value:'idA'}});
  await act(async () => complete(word));
  expect(document.activeElement).toBe(tab);
  expect(screen.getByRole('table',{name:'Test results for A'})).toBeTruthy();
  expect(screen.queryByText('Hand edited')).toBeNull();
  expect(props.onStepChange).toHaveBeenLastCalledWith({...step,group:'idA',token:'10(a)'},plan.groups[0]);
});

it('drops the stale plan if the confirmed revision changes during the Word read', async () => {
  vi.mocked(getWorksheetWord).mockRejectedValue(new ApiRequestError('Changed',409,null));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText(/Matrix or report changed/);
  expect(screen.queryByRole('table')).toBeNull();
});

it('drops an old response after changing destination even when the transport ignores abort', async () => {
  let complete!: (value:WorksheetWord) => void;
  vi.mocked(getWorksheetWord).mockReturnValueOnce(new Promise(resolve=>{complete=resolve;}));
  const page = render(<ResultsWorksheet {...props}/>);
  await screen.findByText(/Checking Word/);
  page.rerender(<ResultsWorksheet {...props} target={{...step,group:'idA'}}/>);
  await screen.findByText('External changes');
  await act(async () => complete({...word,notice:'Later old notice'}));
  expect(screen.queryByText('Later old notice')).toBeNull();
  expect(screen.getByRole('table',{name:'Test results for A'})).toBeTruthy();
});

it('keeps contradictory LLCR rows available without attaching either verdict to the plan', async () => {
  const verdicts = [['0.35 mΩ','Pass'],['0.72 mΩ','Fail']];
  const conflict = verdicts.map(fields => ['4','LLCR','≤0.35 mΩ','Final LLCR',...fields]);
  vi.mocked(getWorksheet).mockResolvedValue({...plan,groups:[{...plan.groups[1],rows:[{...rows[0],token:'4'}]}]});
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,groups:[{...word.groups[0],rows:conflict}]});
  render(<ResultsWorksheet {...props} target={{...step,token:'4'}}/>);
  const source = (await screen.findByText(/Original Word table/)).closest('details')!;
  const sheet = screen.getByRole('table',{name:'Test results for B'});
  expect(sheet.textContent).toContain('Unmatched');
  for (const text of verdicts.flat()) {
    expect(source.textContent).toContain(text);
    expect(within(sheet).queryByText(text)).toBeNull();
  }
});

const textBox = (name = 'Step 10(b) Result') => screen.getByRole('textbox',{name}) as HTMLTextAreaElement;
const enter = (value:string, input = textBox()) => fireEvent.change(input,{target:{value}});
function qualitative() {
  vi.mocked(getWorksheetWord).mockResolvedValue(blank);
  vi.mocked(getWorksheet).mockResolvedValue({...plan,groups:plan.groups.map(g=>({...g,
    rows:g.rows.map(r=>({...r,qualitative:true,test:'Visual inspection',requirement:'No damage'}))}))});
}
it('waits for both reads, then serializes changes without replaying an older input',async()=>{
  qualitative();
  let hydrate!: (data:typeof empty)=>void;
  vi.mocked(getWorksheetDrafts).mockReturnValue(new Promise(resolve=>{hydrate=resolve;}));
  let complete!:()=>void;
  vi.mocked(saveWorksheetDraft).mockImplementationOnce((_,req)=>new Promise(resolve=>{
    complete=()=>resolve({...req,version:1,decision:null});
  }));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByRole('table');
  expect(screen.queryByRole('textbox')).toBeNull();
  await act(async()=>hydrate(empty));
  enter('First');
  fireEvent.blur(textBox());
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledTimes(1));
  enter('Second');
  enter('Pass',textBox('Step 10(b) Comment'));
  expect(saveWorksheetDraft).toHaveBeenCalledTimes(1);
  await act(async()=>complete());
  await screen.findByText(/Draft saved/);
  expect(saveWorksheetDraft).toHaveBeenLastCalledWith('P1',expect.objectContaining({
    expected_version:1,step_token:'10(b)',result:'Second',comment:'Pass',observation:'Second',basis:'none',
  }));
  expect(textBox().value).toBe('Second');
  expect(confirmWorksheetResult).not.toHaveBeenCalled();
  expect(getWorksheetWord).toHaveBeenCalledTimes(1);
});
it('respects composition and moves down in the same column only on a plain Enter',async()=>{
  qualitative();
  render(<ResultsWorksheet {...props}/>);
  const first=await screen.findByRole('textbox',{name:'Step 10(a) Result'});
  act(()=>first.focus());
  fireEvent.compositionStart(first);
  enter('无',first as HTMLTextAreaElement);
  fireEvent.keyDown(first,{key:'Enter',keyCode:229});
  await act(async()=>{await new Promise(resolve=>setTimeout(resolve,550));});
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  expect(document.activeElement).toBe(first);
  fireEvent.compositionEnd(first);
  fireEvent.keyDown(first,{key:'Enter',shiftKey:true});
  expect(document.activeElement).toBe(first);
  fireEvent.keyDown(first,{key:'Enter'});
  expect(document.activeElement).toBe(textBox());
  await screen.findByText(/Draft saved/);
});
it('keeps local text after an error, retries the identical request, and blocks leaving',async()=>{
  qualitative();
  vi.mocked(saveWorksheetDraft).mockRejectedValueOnce(new Error('Offline'));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByRole('textbox',{name:'Step 10(b) Result'});
  enter('Retain this');
  fireEvent.blur(textBox());
  await screen.findByText(/Save failed/);
  expect(props.onPendingChange).toHaveBeenLastCalledWith(true);
  fireEvent.click(screen.getByRole('button',{name:'Retry save'}));
  await screen.findByText(/Draft saved/);
  expect(textBox().value).toBe('Retain this');
  expect(vi.mocked(saveWorksheetDraft).mock.calls[0]).toEqual(vi.mocked(saveWorksheetDraft).mock.calls[1]);
});
it('can compare a later committed row after both editors hit the write lock together',async()=>{
  qualitative();
  vi.mocked(saveWorksheetDraft).mockRejectedValueOnce(
    new ApiRequestError('Project folder generation is already running.',409,{code:'project_registry_busy'}));
  vi.mocked(getWorksheetDrafts).mockResolvedValueOnce(empty).mockResolvedValueOnce(empty)
    .mockResolvedValue({...empty,rows:[{group_id:'idB',row_id:'contact',step_token:'10(b)',result:'Their note',
      comment:'',observation:'',version:1,basis:'none',base_result:'',base_comment:'',decision:null}]});
  render(<ResultsWorksheet {...props}/>);
  await screen.findByRole('textbox',{name:'Step 10(b) Result'});
  enter('My note');
  fireEvent.blur(textBox());
  fireEvent.click(await screen.findByRole('button',{name:'Compare latest draft'}));
  await screen.findByText(/No newer draft/);
  expect(textBox().value).toBe('My note');
  fireEvent.click(screen.getByRole('button',{name:'Compare latest draft'}));
  await screen.findByText(/Their note/);
  expect(textBox().value).toBe('My note');
  fireEvent.click(screen.getByRole('button',{name:'Use latest'}));
  expect(textBox().value).toBe('Their note');
  expect(saveWorksheetDraft).toHaveBeenCalledOnce();
});

it('shows both versions after a simultaneous save without an automatic overwrite',async()=>{
  qualitative();
  vi.mocked(saveWorksheetDraft).mockRejectedValueOnce(new ApiRequestError('Draft changed',409,null));
  vi.mocked(getWorksheetDrafts).mockResolvedValueOnce(empty).mockResolvedValue({...empty,rows:[
    {group_id:'idB',row_id:'contact',step_token:'10(b)',result:'Their note',comment:'',observation:'',
      version:4,basis:'none',base_result:'',base_comment:'',decision:null}]});
  render(<ResultsWorksheet {...props}/>);
  await screen.findByRole('textbox',{name:'Step 10(b) Result'});
  enter('My note');
  fireEvent.blur(textBox());
  await screen.findByText(/Their note/);
  expect(textBox().value).toBe('My note');
  expect(saveWorksheetDraft).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button',{name:'Use latest'}));
  expect(textBox().value).toBe('Their note');
  expect(saveWorksheetDraft).toHaveBeenCalledTimes(1);
});

const saved:WorksheetDraft={group_id:'idB',row_id:'contact',step_token:'10(b)',version:2,basis:'none',
  result:'No damage',comment:'Pass',observation:'No damage on housing',base_result:'',base_comment:'',
  decision:{outcome:'pass',confirmed_at:'2026-12-15T08:00:00Z',confirmed_by:'QA'}};
it('requires a separate verdict, locks both inputs during confirmation and invalidates on edit',async()=>{
  qualitative();
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,rows:[{...saved,version:1,decision:null}]});
  let release!:()=>void;
  vi.mocked(confirmWorksheetResult).mockReturnValue(new Promise(resolve=>{release=()=>resolve(saved);}));
  render(<ResultsWorksheet {...props}/>);
  fireEvent.click(await screen.findByText('Review step'));
  expect(textBox('Step 10(b) Comment').value).toBe('Pass');
  expect((screen.getByLabelText('Decision') as HTMLSelectElement).value).toBe('');
  fireEvent.change(screen.getByLabelText('Decision'),{target:{value:'pass'}});
  expect(screen.queryByLabelText('Engineer')).toBeNull();
  const submit=screen.getByText('Confirm observation').closest('button')!;
  fireEvent.click(submit);
  fireEvent.click(submit);
  expect(confirmWorksheetResult).toHaveBeenCalledTimes(1);
  expect(textBox().disabled).toBe(true);
  expect(textBox('Step 10(b) Comment').disabled).toBe(true);
  expect(screen.queryByText('Result confirmed')).toBeNull();
  await act(async()=>release());
  await screen.findByText('Decision · Pass');
  enter('A crack');
  expect(screen.queryByText('Decision · Pass')).toBeNull();
  fireEvent.blur(textBox());
  await screen.findByText('Draft saved');
  expect(saveWorksheetDraft).toHaveBeenCalledWith('P1',expect.objectContaining({
    expected_version:2,result:'A crack',observation:'No damage on housing',
  }));
  expect(confirmWorksheetResult).toHaveBeenCalledTimes(1);
});
it('suppresses a stale verdict when a first Word file arrives and never auto-adopts it',async()=>{
  qualitative();
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,rows:[saved]});
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,groups:[{...word.groups[0],
    rows:[['10(b)','Visual inspection','No damage','Final LLCR','Crack on latch','Fail']]}]});
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText(/Previous Word/);
  expect(textBox().disabled).toBe(true);
  expect(textBox().value).toBe('No damage');
  expect(screen.getByText(/Current Word · Crack on latch/)).toBeTruthy();
  expect(screen.queryByText('Result confirmed')).toBeNull();
  expect(screen.queryByText('Decision · Pass')).toBeNull();
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText('Use current Word'));
  await waitFor(()=>expect(textBox().value).toBe('Crack on latch'));
  fireEvent.blur(textBox());
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledWith('P1',
    expect.objectContaining({expected_version:2,basis:word.basis,base_result:'Crack on latch',comment:'Fail',observation:''})));
  expect(confirmWorksheetResult).not.toHaveBeenCalled();
});
it('undoes a quick choice and respects a locked project',async()=>{
  qualitative();
  const page=render(<ResultsWorksheet {...props}/>);
  fireEvent.click(await screen.findByText('Review step'));
  fireEvent.change(await screen.findByLabelText('Insert observation wording'),{target:{value:'No damage'}});
  expect(textBox().value).toBe('No damage');
  fireEvent.click(screen.getByRole('button',{name:'Undo quick selection'}));
  expect(textBox().value).toBe('');
  page.unmount();
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,editable:false,reason:'Project submitted',rows:[saved]});
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('Project submitted');
  expect(screen.queryByRole('textbox')).toBeNull();
  expect(screen.queryByText('Review step')).toBeNull();
});

it('does not restore a previous signature after discarding a Matrix conflict',async()=>{
  qualitative();
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,rows:[saved]});
  vi.mocked(saveWorksheetDraft).mockRejectedValue(new ApiRequestError('Matrix changed',409,null));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('Decision · Pass');
  enter('My note');
  fireEvent.blur(textBox());
  fireEvent.click(await screen.findByText('Discard local changes'));
  expect(textBox().disabled).toBe(true);
  expect(screen.queryByText('Decision · Pass')).toBeNull();
  expect(screen.getByText('Recheck project')).toBeTruthy();
});

it('serializes different rows under the project write lock and treats registry busy as retryable',async()=>{
  qualitative();
  let release!:()=>void;
  vi.mocked(saveWorksheetDraft)
    .mockImplementationOnce((_,req)=>new Promise(resolve=>{release=()=>resolve({...req,version:1,decision:null});}))
    .mockRejectedValueOnce(new ApiRequestError('Project busy',409,{code:'project_registry_busy'}));
  render(<ResultsWorksheet {...props}/>);
  const first=await screen.findByRole('textbox',{name:'Step 10(a) Result'});
  enter('First',first as HTMLTextAreaElement);
  fireEvent.blur(first);
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledTimes(1));
  enter('Second');
  fireEvent.blur(textBox());
  expect(saveWorksheetDraft).toHaveBeenCalledTimes(1);
  await act(async()=>release());
  fireEvent.click(await screen.findByText('Retry save'));
  await screen.findByText('Draft saved');
  expect(saveWorksheetDraft).toHaveBeenCalledTimes(3);
  expect(vi.mocked(saveWorksheetDraft).mock.calls[1]).toEqual(vi.mocked(saveWorksheetDraft).mock.calls[2]);
  expect(textBox().value).toBe('Second');
  expect(getWorksheetDrafts).toHaveBeenCalledTimes(1);
});

it('requires a fresh read instead of showing a stale signature when an acknowledgement is lost',async()=>{
  qualitative();
  vi.mocked(getWorksheetDrafts).mockResolvedValueOnce({...empty,rows:[saved]}).mockResolvedValue({...empty,
    rows:[{...saved,result:'Cracked',comment:'Fail',version:3,decision:null}]});
  vi.mocked(saveWorksheetDraft).mockRejectedValueOnce(new Error('Response lost'));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('Decision · Pass');
  enter('Cracked');
  enter('Fail',textBox('Step 10(b) Comment'));
  fireEvent.blur(textBox());
  fireEvent.click(await screen.findByText('Discard local changes'));
  expect(screen.queryByText('Decision · Pass')).toBeNull();
  expect(textBox().disabled).toBe(true);
  fireEvent.click(screen.getByText('Recheck project'));
  await screen.findByDisplayValue('Cracked');
  expect(textBox('Step 10(b) Comment').value).toBe('Fail');
  expect(screen.queryByText('Decision · Pass')).toBeNull();
});


it('offers the applicable engagement observations without preselecting a result or decision',async()=>{
  const wordings=['No engagement with different codes','Different codes could be engaged'];
  vi.mocked(getWorksheetWord).mockResolvedValue(blank);
  vi.mocked(getWorksheet).mockResolvedValue({...plan,groups:plan.groups.map(g=>({...g,rows:g.rows.map(r=>({
    ...r,test:'Polarisation and coding',qualitative:true,condition:'80N max,Keep 6 second',
    requirement:'Not be engaged with different codes',wordings,
  }))}))});
  render(<ResultsWorksheet {...props}/>);
  fireEvent.click(await screen.findByText('Review step'));
  const list=await screen.findByLabelText('Insert observation wording');
  expect(textBox().value).toBe('');
  expect(within(list).getAllByRole('option').map(o=>o.textContent)).toEqual(['Insert wording…',...wordings]);
  fireEvent.change(list,{target:{value:wordings[1]}});
  expect(textBox().value).toBe(wordings[1]);
  expect(textBox('Step 10(b) Comment').value).toBe('');
  expect(screen.getByText(/80N max,Keep 6 second/)).toBeTruthy();
  expect(screen.queryByLabelText('Actual observation')).toBeNull();
  expect(screen.getByText('Separate observation')).toBeTruthy();
  expect((screen.getByLabelText('Decision') as HTMLSelectElement).value).toBe('');
  expect(confirmWorksheetResult).not.toHaveBeenCalled();
  await screen.findByText(/Draft saved/);
});


it.each([
  ['pending','Pending review'],['not_applicable','Not applicable'],['pass','Result confirmed'],['fail','Result confirmed'],
] as const)('displays the restored %s decision for the active step only',async(outcome,label)=>{
  qualitative();
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,rows:[{...saved,comment:'',
    decision:{...saved.decision!,outcome}}]});
  render(<ResultsWorksheet {...props}/>);
  await screen.findByRole('textbox',{name:'Step 10(b) Result'});
  await waitFor(()=>expect(screen.getByRole('status').textContent).toBe(label));
  act(()=>textBox('Step 10(a) Result').focus());
  expect(screen.getByRole('status').textContent).toBe('Draft saved · Worksheet only');
  act(()=>textBox().focus());
  expect(screen.getByRole('status').textContent).toBe(label);
});

it('reuses the displayed leader and factual result without a second entry',async()=>{
  qualitative();
  render(<ResultsWorksheet {...props}/>);
  await screen.findByRole('textbox',{name:'Step 10(b) Result'});
  enter('No damage');
  await screen.findByText('Draft saved');
  fireEvent.click(screen.getByText('Review step'));
  expect(screen.queryByText('Use Result')).toBeNull();
  expect(screen.queryByLabelText('Engineer')).toBeNull();
  expect(screen.queryByLabelText('Actual observation')).toBeNull();
  fireEvent.change(screen.getByLabelText('Decision'),{target:{value:'pass'}});
  vi.mocked(confirmWorksheetResult).mockResolvedValueOnce({...saved,comment:'',observation:'No damage',observation_mode:'result'});
  fireEvent.click(screen.getByText('Confirm observation'));
  expect(confirmWorksheetResult).toHaveBeenCalledWith('P1',expect.objectContaining({
    confirmed_by:'QA',observation_mode:'result',observation:'No damage',result:'No damage',
  }));
  await screen.findByText('Decision · Pass');
});
it.each(['Lab   User','TBD','[Unknown]','1234','Not available','Awaiting confirmation','To-be-assigned'])('keeps ordinary drafts available but never signs with %s',async name=>{
  profile.profile.display_name=name;
  qualitative();
  render(<ResultsWorksheet {...props}/>);
  await screen.findByRole('textbox',{name:'Step 10(b) Result'});
  enter('No damage');
  await screen.findByText('Draft saved');
  fireEvent.click(screen.getByText('Review step'));
  fireEvent.change(screen.getByLabelText('Decision'),{target:{value:'pass'}});
  expect(screen.getByText('Set Project Leader')).toBeTruthy();
  expect(screen.getByText('Confirm observation').closest('button')).toHaveProperty('disabled',true);
  expect(confirmWorksheetResult).not.toHaveBeenCalled();
});

it('requires explicit review of a changed local leader before signing',async()=>{
  qualitative();
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,rows:[{...saved,decision:null}]});
  const page=render(<ResultsWorksheet {...props}/>);
  fireEvent.click(await screen.findByText('Review step'));
  fireEvent.change(screen.getByLabelText('Decision'),{target:{value:'pass'}});
  profile.profile.display_name='New leader';
  page.rerender(<ResultsWorksheet {...props}/>);
  expect(screen.getByText('Confirm observation').closest('button')).toHaveProperty('disabled',true);
  fireEvent.click(screen.getByText('Use updated leader · New leader'));
  expect(screen.getByText('Confirm observation').closest('button')).toHaveProperty('disabled',false);
  expect(confirmWorksheetResult).not.toHaveBeenCalled();
});


it('explains conflicting Matrix notes without signing old text or locking a different suffix',async()=>{
  const issue='Sample note indicates incomplete testing or sample coverage. Check the Matrix before recording Pass or Fail.';
  vi.mocked(getWorksheetWord).mockResolvedValue(blank);
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,rows:[{...saved,decision:null}]});
  vi.mocked(getWorksheet).mockResolvedValue({...plan,groups:plan.groups.map(g=>({...g,
    rows:g.rows.map(r=>({...r,qualitative:true,test:'Visual inspection',requirement:'No damage',
      description:'Visual inspection',condition:'Before test',
      ...(r.token==='10(b)'?{sample_note:'未测',execution_issue:issue}:{})}))}))});
  render(<ResultsWorksheet {...props}/>);
  const input=await screen.findByDisplayValue('No damage');
  expect(textBox('Step 10(b) Comment').value).toBe('Pass');
  expect(textBox('Step 10(b) Result').disabled).toBe(false);
  expect(screen.queryByText('Decision · Pass')).toBeNull();
  expect(await screen.findByText(issue)).toBeTruthy();
  expect(within(input.closest('tr')!).getByText('Check Matrix')).toBeTruthy();
  fireEvent.click(screen.getByText('Review step'));
  const choices=()=>Array.from((screen.getByLabelText('Decision') as HTMLSelectElement).options)
    .filter(option=>option.disabled).map(option=>option.value).sort();
  expect(choices()).toEqual(['fail','pass']);
  expect(screen.getByText(/Before test/)).toBeTruthy();
  expect(screen.getByText(/未测/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Decision'),{target:{value:'pending'}});
  expect(screen.getByText('Reason for decision')).toBeTruthy();
  fireEvent.focus(textBox('Step 10(a) Result'));
  await waitFor(()=>expect(screen.queryByText(issue)).toBeNull());
  fireEvent.click(screen.getByText('Review step'));
  expect(choices()).toEqual([]);
  expect(confirmWorksheetResult).not.toHaveBeenCalled();
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

function resistanceWorksheet(initialVersion=2) {
  const samples=['10(a)','10(b)','11'].map((token,index)=>({
    ...rows[0],token,description:['Initial LLCR','After ΔR','Final LLCR'][index],
    requirement:index===1?'ΔR ≤0.2 mΩ':'R ≤0.5 mΩ',
  }));
  const drafts=samples.map((sample,index)=>({
    ...saved,step_token:sample.token,decision:null,observation:'',result:['0.1 mΩ','0.02 mΩ','0.12 mΩ'][index],
  }));
  const measurements=drafts.map(row=>({
    group_id:row.group_id,row_id:row.row_id,step_token:row.step_token,basis:row.basis,
    status:'confirmed' as const,outcome:'pass' as const,summary:row.result,source_name:'LLCR.xlsx',
    confirmed_by:'Lab engineer',confirmed_at:'2026-12-15T08:00:00Z',
    ...(row.step_token==='10(b)'?{baseline:{group_id:'idB',row_id:'contact',step_token:'10(a)',draft_version:initialVersion}}:{}),
  }));
  vi.mocked(getWorksheet).mockResolvedValue({...plan,groups:[{...plan.groups[1],rows:samples}]});
  vi.mocked(getWorksheetWord).mockResolvedValue(blank);
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,rows:initialVersion?drafts:drafts.slice(1),measurements});
}
const measurementStatus=(token:string)=>within(textBox('Step '+token+' Result').closest('tr')!);
it.each(['Result','Comment','both'])('edits %s over a professional proposal without adopting the other column',async field=>{
  const candidate={...saved,basis:'none',base_result:'',base_comment:'',result:'0.2 mΩ',comment:'Pass',
    observation:'',decision:null,measurement_id:'source:block'};
  vi.mocked(getWorksheetWord).mockResolvedValue(blank);
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,rows:[candidate]});
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('No project Word report');
  const result=textBox('Step 10(b) Result');
  const comment=textBox('Step 10(b) Comment');
  expect(result.value).toBe('');
  expect(result.placeholder).toBe('0.2 mΩ');
  expect(comment.value).toBe('');
  expect(comment.placeholder).toBe('Pass');
  if (field!=='Comment') enter('0.2 mΩ',result);
  if (field!=='Result') enter('Pass',comment);
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledExactlyOnceWith('P1',expect.objectContaining({
    result:field==='Comment'?'':'0.2 mΩ',comment:field==='Result'?'':'Pass',expected_version:candidate.version,
  })));
  expect(confirmWorksheetResult).not.toHaveBeenCalled();
});

it('invalidates only the linked ΔR during initial input and after save, and restores an unchanged unsaved edit',async()=>{
  resistanceWorksheet();
  let finish!:()=>void;
  vi.mocked(saveWorksheetDraft).mockImplementationOnce((_,req)=>new Promise(resolve=>{
    finish=()=>resolve({...req,version:req.expected_version+1,decision:null});
  }));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('No project Word report');
  expect(screen.getAllByText('Measured · Pass')).toHaveLength(3);
  const initial=textBox('Step 10(a) Result');
  enter('0.161',initial);
  expect(measurementStatus('10(b)').getByText('Review data')).toBeTruthy();
  expect(measurementStatus('11').getByText('Measured · Pass')).toBeTruthy();
  expect(screen.queryByText(/LLCR.xlsx.*Lab engineer/)).toBeNull();
  enter('0.1 mΩ',initial);
  expect(screen.getAllByText('Measured · Pass')).toHaveLength(3);
  enter('0.175',initial);
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledTimes(1));
  expect(measurementStatus('10(b)').getByText('Review data')).toBeTruthy();
  await act(async()=>finish());
  await screen.findByText(/Draft saved/);
  expect(measurementStatus('10(b)').getByText('Review data')).toBeTruthy();
  expect(measurementStatus('11').getByText('Measured · Pass')).toBeTruthy();
  expect(getWorksheetDrafts).toHaveBeenCalledTimes(1);
  expect(textBox().value).toBe('0.02 mΩ');
});

it('handles a version-zero initial and never revives its ΔR while an unknown save conflict needs rechecking',async()=>{
  resistanceWorksheet(0);
  vi.mocked(saveWorksheetDraft).mockRejectedValue(new ApiRequestError('Matrix changed',409,null));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('No project Word report');
  expect(screen.getAllByText('Measured · Pass')).toHaveLength(3);
  const initial=textBox('Step 10(a) Result');
  act(()=>initial.focus());
  enter('0.161',initial);
  await screen.findByText('Discard local changes');
  expect(measurementStatus('10(b)').getByText('Review data')).toBeTruthy();
  fireEvent.click(screen.getByText('Discard local changes'));
  expect(screen.getByText('Recheck project')).toBeTruthy();
  expect(screen.getAllByText('Review data')).toHaveLength(2);
  expect(measurementStatus('11').getByText('Measured · Pass')).toBeTruthy();
});

it('checks the exact initial draft version even if both steps arrive confirmed',async()=>{
  resistanceWorksheet(1);
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('No project Word report');
  expect(measurementStatus('10(a)').getByText('Measured · Pass')).toBeTruthy();
  expect(measurementStatus('10(b)').getByText('Review data')).toBeTruthy();
  expect(measurementStatus('11').getByText('Measured · Pass')).toBeTruthy();
});

it('unmounts the old editor immediately when only the Matrix changes', async () => {
  vi.mocked(getWorksheetWord).mockResolvedValue(blank);
  const page=render(<ResultsWorksheet {...props} matrixId="M6" reportRevision={7}/>);
  await screen.findByRole('textbox',{name:'Step 10(b) Result'});
  let release!:(next:typeof plan)=>void;
  vi.mocked(getWorksheet).mockReturnValueOnce(new Promise(resolve=>{release=resolve;}));
  page.rerender(<ResultsWorksheet {...props} matrixId="M7" reportRevision={7}/>);
  expect(screen.queryByRole('textbox',{name:'Step 10(b) Result'})).toBeNull();
  await act(async()=>release({...plan,matrix_id:'M7'}));
  await screen.findByText(/no longer unique/);
  expect(getWorksheetWord).toHaveBeenCalledOnce();
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('reserves room for a visible warning but not the collapsed status bar when resizing',async()=>{
  const {fieldVisible}=await import('./worksheetViewport');
  const editor=document.createElement('section');
  editor.className='report-editor';
  const chapter=document.createElement('div');
  const footer=document.createElement('div');
  footer.className='report-save-bar';
  const field=document.createElement('textarea');
  chapter.append(field);
  editor.append(chapter,footer);
  vi.spyOn(chapter,'getBoundingClientRect').mockReturnValue(new DOMRect(10,170,360,420));
  vi.spyOn(field,'getBoundingClientRect').mockReturnValue(new DOMRect(40,500,260,32));
  expect(fieldVisible(field,chapter)).toBe(true);
  vi.spyOn(footer,'getBoundingClientRect').mockReturnValue(new DOMRect(10,520,360,70));
  expect(fieldVisible(field,chapter)).toBe(false);
});

it('reveals the active editor after resize without refocusing it or moving a selection',async()=>{
  vi.mocked(getWorksheetWord).mockResolvedValue(blank);
  render(<ResultsWorksheet {...props}/>);
  const input=await screen.findByLabelText('Step 10(b) Comment') as HTMLTextAreaElement;
  act(()=>input.focus());
  fireEvent.change(input,{target:{value:'12.34'}});
  input.setSelectionRange(1,4,'backward');
  const focus=vi.spyOn(input,'focus');
  input.scrollIntoView=vi.fn();
  vi.spyOn(input,'getBoundingClientRect').mockReturnValue(new DOMRect(10,1100,100,32));
  fireEvent(window,new Event('resize'));
  await waitFor(()=>expect(input.scrollIntoView).toHaveBeenCalled());
  expect(focus).not.toHaveBeenCalled();
  expect([input.selectionStart,input.selectionEnd,input.selectionDirection]).toEqual([1,4,'backward']);
  vi.mocked(input.scrollIntoView).mockClear();
  const dialog=document.createElement('dialog');
  dialog.open=true;
  document.body.append(dialog);
  try {
    fireEvent(window,new Event('resize'));
    await act(async()=>new Promise(requestAnimationFrame));
    expect(input.scrollIntoView).not.toHaveBeenCalled();
  } finally {dialog.remove();}
  fireEvent(window,new Event('resize'));
  act(()=>input.blur());
  await act(async()=>new Promise(requestAnimationFrame));
  expect(input.scrollIntoView).not.toHaveBeenCalled();
});

it('restores the requested comment only when ready and reports real input, not focus changes',async()=>{
  vi.mocked(getWorksheetWord).mockResolvedValue(blank);
  const onCellEdit=vi.fn();
  const reportSave={slot:null,onCellEdit,resumeCell:{step,field:'comment' as const}};
  const view=render(<ResultsWorksheet {...props} disabled reportSave={reportSave}/>);
  await screen.findByText('Read only');
  expect(screen.queryByLabelText('Step 10(b) Comment')).toBeNull();
  view.rerender(<ResultsWorksheet {...props} reportSave={reportSave}/>);
  const input=await screen.findByLabelText('Step 10(b) Comment');
  await waitFor(()=>expect(document.activeElement).toBe(input));
  expect(onCellEdit).not.toHaveBeenCalled();
  fireEvent.change(input,{target:{value:'X'}});
  expect(onCellEdit).toHaveBeenCalledWith(step,'comment');
  await screen.findByText('Draft saved');
  expect(textBox('Step 10(b) Comment').value).toBe('X');
});

it('shows written text separately from a pending basis check even without a saved draft',async()=>{
  const receipt={group_id:step.group,row_id:step.row,step_token:step.token,draft_version:null,written:true,reported_fail:true,body_basis_review:true};
  const current={...word,status:'current' as const,body_receipts:[receipt],groups:[{
    ...word.groups[0],rows:[[manual[0],manual[1],rows[1].requirement,rows[1].description,'Review sample','Fail']],
  }]};
  vi.mocked(getWorksheetWord).mockResolvedValue(current);
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...empty,review_token:'empty'});
  const onReviewBasis=vi.fn();
  render(<ResultsWorksheet {...props} reportSave={{slot:null,onReviewBasis}}/>);
  await screen.findByText('Written to Word');
  expect(screen.getByLabelText('Report progress').textContent).toContain('0/4 confirmed · 1 written');
  expect(screen.queryByText(/Worksheet only/)).toBeNull();
  expect(screen.queryByText('Result confirmed')).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Go to Chapter 5'}));
  expect(onReviewBasis).toHaveBeenCalledOnce();
});

it('requires the edited step to be readable in the requested Word version before a discard',async()=>{
  const state={project_id:plan.project_id,context:{matrix_id:plan.matrix_id},
    live:{status:'current',file_name:word.file_name},outputs:[{artifact:{sha256:word.basis}}]} as ReportAuthoringState;
  const current={...word,status:'current' as const};
  vi.mocked(getWorksheetWord).mockResolvedValue(current);
  await expect(loadVerifiedWorksheet(state,undefined,step)).resolves.toMatchObject({word:current});
  const incomplete={...current,groups:[{...current.groups[0],rows:current.groups[0].rows.slice(1)}]};
  vi.mocked(getWorksheetWord).mockResolvedValue(incomplete);
  await expect(loadVerifiedWorksheet(state,undefined,step)).rejects.toThrow(/edited step/);
  await expect(loadVerifiedWorksheet(state,undefined,[step,{...step,token:'10(a)'}])).rejects.toThrow(/edited step/);
  vi.mocked(getWorksheetWord).mockResolvedValue({...current,basis:'other'});
  await expect(loadVerifiedWorksheet(state,undefined,step)).rejects.toThrow(/Word changed/);
});
