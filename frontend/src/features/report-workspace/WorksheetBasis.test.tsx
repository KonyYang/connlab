import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import {cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {getWorksheetBasis, type StepBasis} from '../../api/worksheetBasis';
import {WorksheetBasis} from './WorksheetBasis';
import {readStepLink, stepQuery} from './stepLink';
import {useManagementRevision} from './TestedProgress';

vi.mock('../../api/worksheetBasis',()=>({getWorksheetBasis:vi.fn()}));
vi.mock('./TestedProgress',()=>({useManagementRevision:vi.fn()}));

const link={projectId:'p1', matrix:'m2', group:'g1',row:'r2',token:'3(a)'};
const expected={...link,basis:true,retest:'round-2'};
const facts:StepBasis={
  project_id:'p1',matrix_id:'m2',group_id:'g1',row_id:'r2',step_token:'3(a)',group_label:'Group 1',
  revision:2, status:'current',basis:'sha',file_name:'Report.docx', draft_version:3,
  matrix:{test:'Visual examination',method:'EIA',condition:'10x',requirement:'No damage',samples:'3',sample_note:'A'},
  previous:null,history:null,rounds:[{id:'round-2',state:'request',occurred_at:'2026-08-01',recorded_at:'2026-08-03',sequence:8}],
  prior:{sha256:'before',values:{condition:'10x',method:'EIA',result:'No damage',comment:'Pass'},issue:''},
  word:{condition:'10x · Additional check',method:'EIA',method_table:1,method_row:3,result:'No damage',comment:'Pass'},
  continued:false, issue:'Chapter 5 condition differs from the Matrix.',measurements:[],
};
const base={step:link,basis:'sha',result:'No damage',comment:'Pass',autoOpen:false};
beforeEach(()=>{
  HTMLDialogElement.prototype.showModal ??= function() { this.setAttribute('open',''); };
  HTMLDialogElement.prototype.close ??= function() { this.removeAttribute('open'); };
  vi.mocked(getWorksheetBasis).mockResolvedValue(facts);
  vi.mocked(useManagementRevision).mockReturnValue(8);
});
afterEach(()=>{cleanup();vi.clearAllMocks();});

it('compares source rows without discarding the selection or the draft',async()=>{
  render(<><textarea aria-label="Result" defaultValue="No damage"/><WorksheetBasis {...base}/></>);
  const input=screen.getByRole('textbox') as HTMLTextAreaElement;
  input.focus();
  input.setSelectionRange(3,9,'backward');
  fireEvent.click(screen.getByRole('button',{name:'Engineering basis'}));
  await screen.findByText(facts.issue);
  expect(screen.getByRole('dialog').textContent).toContain('3(a)');
  fireEvent.click(screen.getByRole('button',{name:/Chapter 5 · Table 1 · Row 3/}));
  expect(screen.getByRole('dialog').textContent).toContain('10x · Additional check');
  expect(screen.getByRole('dialog').textContent).toContain('10x');
  fireEvent.click(screen.getByRole('button',{name:'Back to step'}));
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(document.activeElement).toBe(input);
  expect([input.selectionStart,input.selectionEnd,input.selectionDirection]).toEqual([3,9,'backward']);
  expect(input.value).toBe('No damage');
});

it('returns to the last visible edit after scrolling down to Engineering basis',async()=>{
  const editor={current:null as HTMLTextAreaElement|null};
  const {container}=render(<div className="report-editor"><section className="report-editor-detail">
    <table><tbody><tr className="is-target"><td>
      <textarea ref={editor} aria-label="Comment" defaultValue="Needs review"/>
    </td></tr></tbody></table>
    <WorksheetBasis {...base} input={editor}/>
  </section></div>);
  const chapter=container.querySelector('section')!;
  Object.defineProperties(chapter,{scrollHeight:{value:1200},clientHeight:{value:300}});
  chapter.getBoundingClientRect=()=>new DOMRect(0,0,440,300);
  const input=editor.current!;
  input.getBoundingClientRect=()=>new DOMRect(40,360-chapter.scrollTop,140,35);
  chapter.scrollTop=210;
  input.focus();
  input.setSelectionRange(2,7,'backward');
  chapter.scrollTop=260;
  fireEvent.scroll(chapter);
  chapter.scrollTop=880;
  fireEvent.scroll(chapter);
  fireEvent.click(screen.getByRole('button',{name:'Engineering basis'}));
  await screen.findByText(facts.issue);
  fireEvent.click(screen.getByRole('button',{name:'Back to step'}));
  expect(chapter.scrollTop).toBe(260);
  expect(document.activeElement).toBe(input);
  expect([input.selectionStart,input.selectionEnd,input.selectionDirection]).toEqual([2,7,'backward']);
});

it('distinguishes line separators from a real difference and preserves literal Result text',async()=>{
  vi.mocked(getWorksheetBasis).mockResolvedValueOnce({...facts,issue:'',
    word:{...facts.word,condition:'10x\u2028magnification',result:'No\u2028damage'},
    matrix:{...facts.matrix,condition:'10x\nmagnification'}});
  render(<WorksheetBasis {...base}/>);
  fireEvent.click(screen.getByRole('button',{name:'Engineering basis'}));
  await screen.findByRole('button',{name:/Chapter 5 · Table/});
  const dialog=screen.getByRole('dialog');
  const row=(name:string)=>Array.from(dialog.querySelectorAll('tbody tr')).find(tr=>tr.firstChild?.textContent===name);
  expect(row('Condition')?.textContent).toContain('Changed');
  expect(row('Condition')?.textContent).not.toContain('Differs');
  expect(row('Result')?.textContent).toContain('Differs');
});

it('separates named LLCR requirements without inventing a Matrix delta',async()=>{
  vi.mocked(getWorksheetBasis).mockResolvedValueOnce({...facts,metrics:['llcr'],
    word:{...facts.word,method_requirement:'Initial ≤ 0.25 mΩ; ΔR ≤ 0.17 mΩ',requirement:'Initial ≤ 0.25 mΩ'},
    matrix:{...facts.matrix,requirement:'Initial ≤ 0.25 mΩ'}});
  render(<WorksheetBasis {...base}/>);
  fireEvent.click(screen.getByRole('button',{name:'Engineering basis'}));
  const stages=await screen.findByRole('table',{name:'LLCR by stage'});
  const rows=Array.from(stages.querySelectorAll('tbody tr'),tr=>
    Array.from(tr.children,cell=>cell.textContent?.trim()));
  expect(rows).toHaveLength(4);
  expect(rows.filter(row=>row[1]==='ΔR')).toEqual([['Chapter 5','ΔR','ΔR ≤ 0.17 mΩ']]);
});

it('round trips a unique Workbench target and rejects conflicting parameters',()=>{
  const search=stepQuery(expected).toString();
  expect(readStepLink('p1',search)).toEqual(expected);
  expect(readStepLink('p1',search+'&retest=old')).toBeNull();
  expect(readStepLink('p1',stepQuery(link).toString())).toEqual(link);
});

it.each([{row_id:'other'}, {basis:'old'},{rounds:[]},{rounds:[{...facts.rounds[0],state:'complete' as const}]}])(
  'refuses stale or ambiguous targets %j',async(mismatch)=>{
    vi.mocked(getWorksheetBasis).mockResolvedValue({...facts,...mismatch});
    render(<WorksheetBasis {...base} step={expected} autoOpen/>);
    await waitFor(()=>expect(screen.getByRole('alert').textContent).toMatch(/changed/i));
    expect(screen.queryByText(facts.issue)).toBeNull();
  },
);

it('distinguishes an empty Word value from missing previous evidence and shows only this test round',async()=>{
  vi.mocked(getWorksheetBasis).mockResolvedValue({...facts,word:{...facts.word,result:''},prior:null});
  render(<WorksheetBasis {...base} step={expected} autoOpen/>);
  await screen.findByText(facts.issue);
  const dialog=screen.getByRole('dialog');
  expect(dialog.textContent).toContain('(blank)');
  expect(dialog.textContent).toContain('Unavailable');
  expect(dialog.textContent).toContain('round-2');
});

it('rejects a late basis read after the pending retest is cancelled and replaced in another window',async()=>{
  let release!:(old:StepBasis)=>void;
  const read=vi.mocked(getWorksheetBasis);
  read.mockImplementationOnce(()=>new Promise(resolve=>{release=resolve;}));
  const old=facts.rounds[0];
  read.mockResolvedValue({...facts,rounds:[
    {...old,state:'cancel',sequence:9},{...old,id:'round-3',sequence:10},
  ]});
  const dialog=()=><WorksheetBasis {...base} step={expected} autoOpen/>;
  const view=render(dialog());
  await waitFor(()=>expect(read).toHaveBeenCalledOnce());
  view.rerender(dialog());
  expect(read).toHaveBeenCalledOnce();
  vi.mocked(useManagementRevision).mockReturnValue(10);
  view.rerender(dialog());
  await screen.findByText(/retest changed/);
  release(facts);
  await read.mock.results[0].value;
  expect(screen.getByRole('alert').textContent).toContain('Reopen this step from Workbench.');
  expect(screen.queryByText(facts.issue)).toBeNull();
  expect(read).toHaveBeenCalledTimes(2);
});
