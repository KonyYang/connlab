import {act, cleanup, fireEvent, render, screen, within} from '@testing-library/react';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import {ApiRequestError, type Project} from '../../api/client';
import {getWorksheet, getWorksheetWord, type WorksheetWord} from '../../api/resultsWorksheet';
import ResultsWorksheet from './ResultsWorksheet';

vi.mock('../../api/resultsWorksheet', () => ({getWorksheet:vi.fn(), getWorksheetWord:vi.fn()}));

const step = {projectId:'P1',matrix:'M6',group:'idB',row:'contact',token:'10(b)'};
const project = {project_id:'P1',product_name:'Fixture'} as Project;
const rows = ['10(a)','10(b)'].map(token => ({
  token,row_id:'contact',test:'LLCR',requirement:'After ≤ 0.35 mΩ',description:'Final LLCR',
}));
const plan = {project_id:'P1',matrix_id:'M6',revision:6,
  groups:[{id:'idA',label:'A',rows}, {id:'idB',label:'B',rows}]};
const manual = ['10(b)','LLCR','ΔR ≤ 0.35 mΩ','Manual description','Hand edited','Fail'];
const word: WorksheetWord = {
  project_id:'P1', matrix_id:'M6',status:'changed',notice:'External changes',file_name:'Report.docx',
  groups:[{label:'B',headers:['No.','Test','Requirement','Step Description','Result','Comment'],
    rows:[manual,['10(a)','LLCR','','','Initial','']]}],
};
const props = {project, target:step, back:vi.fn(), openReport:vi.fn()};

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(getWorksheet).mockResolvedValue(plan);
  vi.mocked(getWorksheetWord).mockResolvedValue(word);
});
afterEach(cleanup);

it('focuses the exact blank result and needs no Word output', async () => {
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,status:'none',notice:'',file_name:'',groups:[]});
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText(/No project Word report/);
  expect(screen.getByRole('table',{name:'Test results for B'})).toBeTruthy();
  expect(screen.getAllByRole('columnheader').length).toBe(6);
  expect(screen.getByRole('cell',{name:'Step 10(b) Result'})).toBe(document.activeElement);
  expect(screen.queryByRole('textbox')).toBeNull();
  expect(screen.queryByText('Pass')).toBeNull();
  fireEvent.click(screen.getByText('Back to Workbench'));
  expect(props.back).toHaveBeenCalledTimes(1);
});

it('preserves manual text, header and the differing Matrix requirement', async () => {
  render(<ResultsWorksheet {...props}/>);
  const cell = await screen.findByText('Hand edited');
  const row = within(cell.closest('tr')!);
  expect(cell).toBe(document.activeElement);
  expect(row.getByText('ΔR ≤ 0.35 mΩ')).toBeTruthy();
  expect(row.getByText('After ≤ 0.35 mΩ')).toBeTruthy();
  expect(row.getByText('Fail')).toBeTruthy();
  expect(screen.getByText('No.')).toBeTruthy();
  expect(screen.getByText('External changes')).toBeTruthy();
  fireEvent.click(screen.getByText('Open full report'));
  expect(props.openReport).toHaveBeenCalledWith(step);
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

it('late Word reads cannot steal focus or change the chosen group', async () => {
  let complete!: (value:WorksheetWord) => void;
  vi.mocked(getWorksheetWord).mockReturnValue(new Promise(resolve=>{complete=resolve;}));
  render(<ResultsWorksheet {...props}/>);
  const tab = await screen.findByRole('button',{name:'A'});
  tab.focus();
  fireEvent.click(tab);
  await act(async () => complete(word));
  expect(document.activeElement).toBe(tab);
  expect(screen.getByRole('table',{name:'Test results for A'})).toBeTruthy();
  expect(screen.queryByText('Hand edited')).toBeNull();
  fireEvent.click(screen.getByText('Open full report'));
  expect(props.openReport).toHaveBeenCalledWith(null);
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
