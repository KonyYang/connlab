import {cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import {applyWorksheetResults, saveWorksheetDraft, getWorksheetDrafts, getWorksheetWord, getWorksheet,
  type WorksheetDraft, type WorksheetDrafts, type WorksheetWord} from '../../api/resultsWorksheet';
import ResultsWorksheet from './ResultsWorksheet';

vi.mock('../../api/resultsWorksheet',() => ({
  checkWorksheet: async (...args:Parameters<typeof import('../../api/resultsWorksheet').checkWorksheet>) =>
    (await import('./worksheetCheck.testHelpers')).checkedRead(...args),
  getWorksheetDrafts:vi.fn(), getWorksheetWord:vi.fn(), getWorksheet:vi.fn(),
  saveWorksheetDraft:vi.fn(), applyWorksheetResults:vi.fn(),
}));
vi.mock('../../api/tested',()=>({getTested:async()=>({...identity,revision:0,rows:[]}),listenTested:()=>()=>{}}));
vi.mock('../../currentUser',()=>({useCurrentProfile:()=>({profile:{display_name:'Engineer'},loaded:true,busy:false,error:null})}));

const props={projectId:'R1', target:null, onPrepare:vi.fn()};
const identity={project_id:'R1',matrix_id:'M'};
const rows=['1','2','3'].map(token=>({
  row_id:token,token,qualitative:true,test:token==='2'?'Thermal Shock':'Visual Examination',
  requirement:'No damage',description:'Visual',normal_result:token==='2'?'No damage':'No detriment',
  condition_review:token==='2'?'Check transfer time with the application':'',
}));
const basis='a'.repeat(64);
const word:WorksheetWord={...identity,status:'current',basis,notice:'',file_name:'A.docx',groups:[
  {label:'1',headers:['Step','Test','Requirement','Step Description','Result','Comment'],
    rows:rows.map(r=>[r.token,r.test,r.requirement,r.description,'',''])}]};
const decision={outcome:'pass' as const,confirmed_by:'Original',confirmed_at:'2026-01-01T00:00:00Z'};
function restored():WorksheetDraft[] {
  return rows.map(r=>{
    const result=r.token==='2'?'No damage':'No detrimental condition observed.';
    return {group_id:'g',row_id:r.row_id,step_token:r.token,basis,base_result:'',base_comment:'',
      result,comment:'Pass',observation:result,observation_mode:'result',version:3,
      decision:r.token==='2'?null:decision,word_state:r.token==='2'?undefined:'ready'};
  });
}
let drafts:WorksheetDrafts;
const group='Confirm normal results for Group 1';
const save=()=>screen.getByRole('button',{name:'Save report'}) as HTMLButtonElement;

beforeEach(()=>{
  vi.resetAllMocks();
  window.history.replaceState({},'');
  drafts={...identity,editable:true,review_token:'project',reason:'',rows:[],adoption:{
    basis,token:'t0',ready:0,written:0,outdated:0,conflicts:0,can_save:false,message:'Enter a result first.'}};
  vi.mocked(getWorksheet).mockResolvedValue({...identity,revision:1,groups:[{id:'g',label:'1',rows}]});
  vi.mocked(getWorksheetWord).mockResolvedValue(word);
  vi.mocked(getWorksheetDrafts).mockImplementation(async()=>drafts);
});
afterEach(cleanup);

it('retries a lost save acknowledgement with the identical authorized request',async()=>{
  drafts={...drafts,rows:restored(),adoption:{...drafts.adoption!,can_save:true,ready:2}};
  vi.mocked(applyWorksheetResults).mockRejectedValue(new Error('Connection interrupted'));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByRole('textbox',{name:'Step 1 Result'});
  fireEvent.click(save());
  await screen.findByText(/Connection interrupted/);
  fireEvent.click(save());
  await waitFor(()=>expect(applyWorksheetResults).toHaveBeenCalledTimes(2));
  const calls=vi.mocked(applyWorksheetResults).mock.calls;
  expect(calls[0]).toEqual(calls[1]);
});

it('does not re-read Word, refresh unrelated signatures or submit implicit Pass for ordinary typing',async()=>{
  const unchanged=restored()[0];
  drafts={...drafts,rows:[unchanged],adoption:{...drafts.adoption!,can_save:true,ready:1}};
  vi.mocked(saveWorksheetDraft).mockImplementation(async(_,row)=>({...row,version:1,decision:null}));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByRole('textbox',{name:'Step 1 Result'});
  fireEvent.change(screen.getByRole('textbox',{name:'Step 2 Result'}),{target:{value:'Crack'}});
  expect(save().disabled).toBe(true);
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledExactlyOnceWith('R1',expect.objectContaining({
    result:'Crack',comment:'',step_token:'2',
  })));
  await waitFor(()=>expect(save().disabled).toBe(false));
  expect(getWorksheetDrafts).toHaveBeenCalledTimes(1);
  expect(getWorksheetWord).toHaveBeenCalledTimes(1);
});

function renumberedReferences() {
  const first:WorksheetDraft={...restored()[0],result:'See Figure 3',comment:'Accept. Figure 4',
    observation:'See Figure 3',base_result:'See Figure 4',base_comment:'Accept. Figure 5',word_state:'written'};
  const second:WorksheetDraft={...restored()[1],result:'My correction',comment:'Pending',
    base_result:'See Figure 6',base_comment:'Accept. Figure 7',word_state:'outdated'};
  const original=word.groups[0];
  const saved=[first,second];
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,groups:[{...original,rows:original.rows.map((r,i)=>
    i<saved.length?[...r.slice(0,4),saved[i].base_result,saved[i].base_comment]:r)}]});
  drafts={...drafts,rows:saved,adoption:{...drafts.adoption!,written:1}};
  return first;
}

it.each(['Result','Comment'])('retains the other renumbered cell when editing %s after publication',async field=>{
  const first=renumberedReferences();
  vi.mocked(saveWorksheetDraft).mockImplementationOnce(async(_,row)=>{
    const next={...row,version:4,decision:null};
    drafts={...drafts,rows:[{...next,word_state:'outdated'},drafts.rows[1]]};
    return next;
  });
  render(<ResultsWorksheet {...props}/>);
  await screen.findByRole('textbox',{name:'Step 1 Result'});
  const result=first.base_result+(field==='Result'?' (detail)':'');
  const comment=first.base_comment+(field==='Comment'?' (detail)':'');
  const input=screen.getByRole('textbox',{name:'Step 1 '+field});
  fireEvent.change(input,{target:{value:field==='Result'?result:comment}});
  fireEvent.blur(input);
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledExactlyOnceWith('R1',expect.objectContaining({
    result,comment,observation:result,expected_version:3,base_result:first.base_result,base_comment:first.base_comment,
  })));
});

it('requires a fresh check if Word changes between the two opening reads',async()=>{
  drafts={...drafts,rows:restored(),adoption:{...drafts.adoption!,basis:'b'.repeat(64),ready:2,can_save:true}};
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText(/Word changed while opening/);
  expect(screen.queryByRole('button',{name:group})).toBeNull();
  expect(screen.queryByRole('textbox')).toBeNull();
  expect(applyWorksheetResults).not.toHaveBeenCalled();
});

it('keeps the execution checkbox separate from engineering confirmation',async()=>{
  render(<ResultsWorksheet {...props}/>);
  await screen.findByRole('textbox',{name:'Step 1 Result'});
  expect(screen.getAllByRole('columnheader')).toHaveLength(7);
  expect(screen.getByRole('checkbox',{name:'Done · Group 1'}).closest('th')?.textContent).toContain('Done');
  expect(screen.getByRole('checkbox',{name:'Done · Step 1'}).closest('td')?.cellIndex).toBe(6);
  expect(screen.queryByRole('button',{name:'Confirm step 1'})).toBeNull();
  expect(screen.queryByLabelText('Confirm current results with Tested')).toBeNull();
});
