import {act, cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import {applyWorksheetResults, saveWorksheetDraft, getWorksheetDrafts, getWorksheetWord, getWorksheet, submitWorksheetBatch,
  type WorksheetDraft, type WorksheetDrafts, type WorksheetWord} from '../../api/resultsWorksheet';
import ResultsWorksheet from './ResultsWorksheet';

vi.mock('../../api/resultsWorksheet',() => ({
  checkWorksheet: async (...args:Parameters<typeof import('../../api/resultsWorksheet').checkWorksheet>) =>
    (await import('./worksheetCheck.testHelpers')).checkedRead(...args),
  getWorksheetDrafts:vi.fn(), getWorksheetWord:vi.fn(), getWorksheet:vi.fn(),
  saveWorksheetDraft:vi.fn(), submitWorksheetBatch:vi.fn(), applyWorksheetResults:vi.fn(),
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
const check=(name:string)=>{
  const step=/step (\d+)$/.exec(name)?.[1];
  if(step) act(()=>screen.getByRole('textbox',{name:'Step '+step+' Result'}).focus());
  return screen.getByRole('button',{name}) as HTMLButtonElement;
};
const canConfirmGroup=()=>!!screen.queryByRole('button',{name:group}) && !check(group).disabled;
const group='Confirm normal results for Group 1';
const save=()=>screen.getByRole('button',{name:'Save report'}) as HTMLButtonElement;

beforeEach(()=>{
  vi.resetAllMocks();
  window.history.replaceState({},'');
  drafts={...identity,editable:true,review_token:'project',reason:'',rows:[],adoption:{
    basis,token:'t0',ready:0,written:0,outdated:0,conflicts:0,can_save:false,message:'Confirm a result first.'}};
  vi.mocked(getWorksheet).mockResolvedValue({...identity,revision:1,groups:[{id:'g',label:'1',rows}]});
  vi.mocked(getWorksheetWord).mockResolvedValue(word);
  vi.mocked(getWorksheetDrafts).mockImplementation(async()=>drafts);
  const previous=new Map<string,WorksheetDraft[]>();
  vi.mocked(submitWorksheetBatch).mockImplementation(async(_,request)=>{
    if (request.action==='accept') previous.set(request.batch_id,drafts.rows);
    const saved=request.rows.map(row=>{
      const record={...row,batch_id:request.batch_id,version:row.expected_version+1,decision:null};
      if (request.action==='undo') {
        const prior=previous.get(request.undo_batch_id!)?.find(r=>r.row_id===row.row_id);
        return {...record,result:'',comment:'',observation:'',...prior,version:record.version,batch_id:record.batch_id,
          undo_of:request.undo_batch_id,undone_by:'Engineer',undone_at:decision.confirmed_at};
      }
      if (request.action==='revoke') return {...record,revocation:{confirmed_by:'Engineer',
        confirmed_at:decision.confirmed_at,version:row.expected_version}};
      return {...record,decision:request.action==='accept'?{...decision,confirmed_by:'Engineer'}:null};
    });
    const next=[...drafts.rows.filter(r=>!saved.some(item=>item.row_id===r.row_id)),...saved];
    drafts={...drafts,rows:next,adoption:{...drafts.adoption!,token:'t1',ready:next.filter(r=>r.decision).length,
      can_save:request.action==='accept',message:''}};
    return {batch_id:request.batch_id,rows:saved,skipped:[]};
  });
});
afterEach(cleanup);

it('cancels an unwritten normal row immediately, excludes it from the header and allows a direct recheck',async()=>{
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('0/3 confirmed');
  fireEvent.click(check('Confirm step 2'));
  await screen.findByText('1/3 confirmed');
  fireEvent.click(check('Withdraw confirmation for step 2'));
  await screen.findByText('0/3 confirmed');
  expect(drafts.rows[0]).toMatchObject({result:'No damage',comment:'Pass',observation:'No damage',decision:null});
  fireEvent.click(check(group));
  await screen.findByText('2/3 confirmed');
  expect(vi.mocked(submitWorksheetBatch).mock.calls[2][1].rows.map(r=>r.step_token)).toEqual(['1','3']);
  expect(canConfirmGroup()).toBe(false);
  fireEvent.click(check('Confirm step 2'));
  await screen.findByText('3/3 confirmed');
  expect(screen.queryByRole('button',{name:group})).toBeNull();
  expect(submitWorksheetBatch).toHaveBeenCalledTimes(4);
});

it.each([false,true])('undo restores only successful normal changes, with existing signatures %s',async previous=>{
  if (previous) drafts.rows=restored();
  const initial=drafts.rows;
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText((previous?'2':'0')+'/3 confirmed');
  fireEvent.click(check(group));
  await screen.findByText('3/3 confirmed');
  const undo=await screen.findByRole('button',{name:previous?'Undo confirmation':'Undo confirmation (3)'});
  const api=vi.mocked(submitWorksheetBatch);
  const signed=api.mock.calls[0][1];
  expect(signed.group_accept).toBe(true);
  fireEvent.keyDown(screen.getByRole('textbox',{name:'Step 2 Result'}),{key:'z',ctrlKey:true});
  expect(api).toHaveBeenCalledTimes(1);
  fireEvent.click(undo);
  await screen.findByText((previous?'2':'0')+'/3 confirmed');
  const revert=api.mock.calls[1][1];
  expect(revert).toMatchObject({action:'undo',undo_batch_id:signed.batch_id,confirmed_by:'Engineer'});
  expect(revert.rows.map(r=>r.step_token)).toEqual(previous?['2']:['1','2','3']);
  if (previous) expect(drafts.rows.filter(r=>r.row_id!=='2')).toEqual(initial.filter(r=>r.row_id!=='2'));
  expect(screen.getByRole('textbox',{name:'Step 2 Result'})).toHaveProperty('value',previous?'No damage':'');
  expect(check(group).disabled).toBe(false);
  fireEvent.click(check(group));
  await screen.findByText('3/3 confirmed');
  expect(api).toHaveBeenCalledTimes(3);
});

it('previews the three unconfirmed suggestions without writes, then signs all once and never toggles them off as a group',async()=>{
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('0/3 confirmed');
  expect(screen.getAllByPlaceholderText('Pass')).toHaveLength(3);
  expect(screen.getAllByPlaceholderText('No detriment')).toHaveLength(2);
  expect(screen.getByPlaceholderText('No damage')).toBeTruthy();
  expect(screen.getByText(/Check transfer time/)).toBeTruthy();
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
  expect(save().disabled).toBe(true);
  fireEvent.click(check(group));
  await screen.findByText('3/3 confirmed');
  expect(screen.queryByRole('button',{name:group})).toBeNull();
  expect(canConfirmGroup()).toBe(false);
  expect(submitWorksheetBatch).toHaveBeenCalledTimes(1);
  expect(submitWorksheetBatch).toHaveBeenCalledWith('R1',expect.objectContaining({
    action:'accept',confirmed_by:'Engineer',review_token:'project',
    rows:rows.map(row=>expect.objectContaining({result:row.normal_result,observation:row.normal_result,comment:'Pass',expected_version:0})),
  }));
});

it('retains a manual Result when only its Comment was authored and written',async()=>{
  const saved={...restored()[1],base_result:'No damage',base_comment:'Pass',body_written:true,
    body_manual:true,body_fields:{comment:'set'}};
  drafts.rows=[saved];
  const original=word.groups[0];
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,groups:[{...original,
    rows:original.rows.map((r,i)=>i===1?[...r.slice(0,4),'No damage','Pass']:r)}]});
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('0/3 confirmed');
  fireEvent.click(check(group));
  await waitFor(()=>expect(submitWorksheetBatch).toHaveBeenCalledOnce());
  expect(vi.mocked(submitWorksheetBatch).mock.calls[0][1].rows.map(r=>r.step_token)).toEqual(['1','3']);
});

it('offers group confirmation for the exact owned Word body only and keeps a manual Word original for review',async()=>{
  const saved={...restored()[1],base_result:'No damage',base_comment:'Pass',body_written:true,
    body_fields:{result:'set',comment:'set'}};
  drafts.rows=[saved];
  const original=word.groups[0];
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,groups:[{...original,
    rows:original.rows.map((r,i)=>[...r.slice(0,4),rows[i].normal_result,'Pass'])}]});
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('0/3 confirmed');
  expect(screen.getByText('1 written')).toBeTruthy();
  expect(check('Confirm step 2').disabled).toBe(false);
  expect(screen.getByRole('button',{name:'Step 1 · Word original'})).toBeTruthy();
  fireEvent.click(check(group));
  await waitFor(()=>expect(submitWorksheetBatch).toHaveBeenCalledOnce());
  expect(vi.mocked(submitWorksheetBatch).mock.calls[0][1].rows).toMatchObject([{
    step_token:'2',expected_version:3,result:'No damage',comment:'Pass',observation:'No damage',
  }]);
  await screen.findByText('1/3 confirmed');
  fireEvent.click(screen.getByRole('button',{name:'Undo confirmation'}));
  await screen.findByText('0/3 confirmed');
  expect(screen.getByRole('textbox',{name:'Step 2 Result'})).toHaveProperty('value','No damage');
  expect(screen.getByRole('textbox',{name:'Step 2 Comment'})).toHaveProperty('value','Pass');
  expect(vi.mocked(submitWorksheetBatch).mock.lastCall![1].action).toBe('undo');
  expect(applyWorksheetResults).not.toHaveBeenCalled();
});

it('never silently completes an explicitly cleared or single-column row in group confirmation or Fill normal results',async()=>{
  drafts.rows=restored().slice(0,2).map((row,index)=>({...row,result:index?'No damage':'',comment:'',
    observation:index?'No damage':'',decision:null,word_state:undefined,
    body_fields:{result:index?'set':'clear',comment:'clear'}}));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('0/3 confirmed');
  expect(screen.getAllByPlaceholderText('Pass')).toHaveLength(1);
  fireEvent.click(screen.getByRole('button',{name:'Fill normal results'}));
  expect(screen.getByText('1 selected')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'Close batch'}));
  fireEvent.click(check(group));
  await waitFor(()=>expect(submitWorksheetBatch).toHaveBeenCalledOnce());
  expect(vi.mocked(submitWorksheetBatch).mock.calls[0][1].rows.map(r=>r.step_token)).toEqual(['3']);
});

it.each(['', 'No damage'])('keeps an explicitly separate observation (%s) out of the normal batch',async observation=>{
  drafts.rows=[{...restored()[1],observation,observation_mode:'separate'}];
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('0/3 confirmed');
  fireEvent.click(check(group));
  await screen.findByText('2/3 confirmed');
  expect(vi.mocked(submitWorksheetBatch).mock.calls[0][1].rows.map(r=>r.step_token)).toEqual(['1','3']);
  expect(canConfirmGroup()).toBe(false);
  expect(screen.getByRole('textbox',{name:'Step 2 Result'})).toHaveProperty('value','No damage');
});

it.each(['pending','fail','not_applicable'])('excludes a step under single review for %s until the choice is resolved',async choice=>{
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('0/3 confirmed');
  fireEvent.click(screen.getByText('Review step'));
  fireEvent.change(screen.getByLabelText('Decision'),{target:{value:choice}});
  expect(screen.getByRole('button',{name:'Fill normal results'})).toHaveProperty('disabled',true);
  fireEvent.click(check(group));
  await screen.findByText('2/3 confirmed');
  expect(vi.mocked(submitWorksheetBatch).mock.calls[0][1].rows.map(r=>r.step_token)).toEqual(['2','3']);
});

it('keeps original signatures, accepts only the saved environmental result and rechecks the save token before Word',async()=>{
  drafts={...drafts,rows:restored(),adoption:{...drafts.adoption!,ready:2,can_save:true}};
  let finish!:(v:import('../../api/resultsWorksheet').WorksheetReceipt)=>void;
  vi.mocked(applyWorksheetResults).mockImplementation(()=>new Promise(resolve=>{finish=resolve;}));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('2/3 confirmed');
  expect(screen.getByText('Confirm 1 normal result')).toBeTruthy();
  fireEvent.click(check('Confirm step 2'));
  await screen.findByText('3/3 confirmed');
  expect(vi.mocked(submitWorksheetBatch).mock.calls[0][1].rows).toHaveLength(1);
  await waitFor(()=>expect(save().disabled).toBe(false));
  fireEvent.click(save());
  expect(applyWorksheetResults).toHaveBeenCalledWith('R1',{matrix_id:'M',token:'t1',request_id:expect.any(String)});
  expect(screen.getByRole('textbox',{name:'Step 2 Result'})).toHaveProperty('disabled',true);
  expect(save().disabled).toBe(true);
  drafts={...drafts,adoption:{...drafts.adoption!,token:'written',written:3,ready:0,can_save:false}};
  await act(async()=>finish({saved:3,written:3,revision:2,output_id:'v2',plan_id:'p',token:'t1'}));
  await screen.findByText(/3 written to Word/);
  expect(save().disabled).toBe(true);
  expect(submitWorksheetBatch).toHaveBeenCalledTimes(1);
});

it('excludes manual exceptions and can withdraw a single signature without clearing its text',async()=>{
  const saved=restored();
  saved[1].comment='Accept.';
  drafts={...drafts,rows:saved};
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('2/3 confirmed');
  expect(canConfirmGroup()).toBe(false);
  act(()=>screen.getByRole('textbox',{name:'Step 2 Result'}).focus());
  expect(screen.queryByRole('button',{name:'Confirm step 2'})).toBeNull();
  fireEvent.click(check('Withdraw confirmation for step 1'));
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Withdraw step 1'}));
  await screen.findByText('1/3 confirmed');
  expect(submitWorksheetBatch).toHaveBeenCalledWith('R1',expect.objectContaining({
    action:'revoke',rows:[expect.objectContaining({result:saved[0].result,comment:'Pass',expected_version:3})],
  }));
  expect(screen.getByRole('textbox',{name:'Step 1 Result'})).toHaveProperty('value',saved[0].result);
});

it('permits the first group signature without a Word file or stored rows and does not start Office',async()=>{
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,basis:'none',status:'none',groups:[],file_name:''});
  vi.mocked(getWorksheetDrafts).mockImplementation(async()=>({...drafts,adoption:undefined}));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('0/3 confirmed');
  fireEvent.click(check(group));
  await screen.findByText('3/3 confirmed');
  expect(applyWorksheetResults).not.toHaveBeenCalled();
  expect(props.onPrepare).not.toHaveBeenCalled();
  expect(submitWorksheetBatch).toHaveBeenCalledTimes(1);
});

it('excludes Fail, a withdrawn row, linked data, incomplete tests and a measurement from group acceptance',async()=>{
  const more=['4','5','6'].map(token=>({...rows[0],row_id:token,token}));
  vi.mocked(getWorksheet).mockResolvedValue({...identity,revision:1,groups:[{id:'g',label:'1',
    rows:[...rows,{...more[0],execution_issue:'Not tested'}, {...more[1],qualitative:false},more[2]]}]});
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,basis:'none',status:'none',groups:[],file_name:''});
  const saved=restored();
  drafts={...drafts,adoption:{...drafts.adoption!,basis:'none'},blocked:[saved[2]],
    rows:[{...saved[0],basis:'none',decision:null,word_state:undefined,comment:'Fail'},
      {...saved[1],basis:'none',revocation:{confirmed_by:'Engineer',confirmed_at:'2026-12-17',version:3}}]};
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('0/6 confirmed');
  expect(check('Confirm step 2').disabled).toBe(false);
  fireEvent.click(check(group));
  await screen.findByText('1/6 confirmed');
  expect(submitWorksheetBatch).toHaveBeenCalledWith('R1',expect.objectContaining({
    rows:[expect.objectContaining({step_token:'6',expected_version:0})],
  }));
});

it('protects legacy observations even when the words match the normal result',async()=>{
  const independent={...restored()[1],observation_mode:undefined};
  drafts={...drafts,rows:[independent]};
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('0/3 confirmed');
  act(()=>screen.getByRole('textbox',{name:'Step 2 Result'}).focus());
  expect(screen.queryByRole('button',{name:'Confirm step 2'})).toBeNull();
  fireEvent.click(check(group));
  await screen.findByText('2/3 confirmed');
  expect(vi.mocked(submitWorksheetBatch).mock.calls[0][1].rows.map(r=>r.step_token)).toEqual(['1','3']);
  expect(drafts.rows[0]).toEqual(independent);
});

it('retries a lost save acknowledgement with the identical authorized request',async()=>{
  drafts={...drafts,rows:restored(),adoption:{...drafts.adoption!,can_save:true,ready:2}};
  vi.mocked(applyWorksheetResults).mockRejectedValue(new Error('Connection interrupted'));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('2/3 confirmed');
  fireEvent.click(save());
  await screen.findByText(/Connection interrupted/);
  fireEvent.click(save());
  await waitFor(()=>expect(applyWorksheetResults).toHaveBeenCalledTimes(2));
  const calls=vi.mocked(applyWorksheetResults).mock.calls;
  expect(calls[0]).toEqual(calls[1]);
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
});

it('refuses to adopt a different version returned during post-confirmation review',async()=>{
  vi.mocked(getWorksheetDrafts).mockResolvedValueOnce(drafts).mockImplementation(async()=>({
    ...drafts,rows:drafts.rows.map(row=>({...row,version:row.version+1})),
  }));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('0/3 confirmed');
  fireEvent.click(check(group));
  await screen.findByText(/results or Word file changed/);
  expect(save().disabled).toBe(true);
  expect(applyWorksheetResults).not.toHaveBeenCalled();
});

it('does not re-read Word, refresh unrelated signatures or submit implicit Pass for ordinary typing',async()=>{
  const unchanged=restored()[0];
  drafts={...drafts,rows:[unchanged],adoption:{...drafts.adoption!,can_save:true,ready:1}};
  vi.mocked(saveWorksheetDraft).mockImplementation(async(_,row)=>({...row,version:1,decision:null}));
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('1/3 confirmed');
  fireEvent.change(screen.getByRole('textbox',{name:'Step 2 Result'}),{target:{value:'Crack'}});
  expect(save().disabled).toBe(true);
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledExactlyOnceWith('R1',expect.objectContaining({
    result:'Crack',comment:'',step_token:'2',
  })));
  await waitFor(()=>expect(save().disabled).toBe(false));
  expect(getWorksheetDrafts).toHaveBeenCalledTimes(1);
  expect(getWorksheetWord).toHaveBeenCalledTimes(1);
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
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

it('keeps the verified references on withdrawal without submitting changes to the signed text or a pending draft',async()=>{
  const first=renumberedReferences();
  vi.mocked(submitWorksheetBatch).mockImplementationOnce(async(_,request)=>{
    const saved={...request.rows[0],result:first.base_result,comment:first.base_comment,observation:first.base_result,
      batch_id:request.batch_id,version:4,decision:null,
      revocation:{confirmed_by:'Engineer',confirmed_at:'2026-12-18',version:3}};
    drafts={...drafts,rows:[{...saved,word_state:'outdated'},drafts.rows[1]],
      adoption:{...drafts.adoption!,written:0,outdated:2}};
    return {batch_id:request.batch_id,rows:[saved],skipped:[]};
  });
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('1/3 confirmed');
  expect(screen.getByRole('textbox',{name:'Step 1 Result'})).toHaveProperty('value','See Figure 4');
  expect(screen.getByRole('textbox',{name:'Step 1 Comment'})).toHaveProperty('value','Accept. Figure 5');
  expect(screen.getByRole('textbox',{name:'Step 2 Result'})).toHaveProperty('value','My correction');
  expect(screen.getByRole('textbox',{name:'Step 2 Comment'})).toHaveProperty('value','Pending');
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
  fireEvent.click(check('Withdraw confirmation for step 1'));
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Withdraw step 1'}));
  await screen.findByText('0/3 confirmed');
  expect(submitWorksheetBatch).toHaveBeenCalledExactlyOnceWith('R1',expect.objectContaining({
    action:'revoke',rows:[expect.objectContaining({result:first.result,comment:first.comment,observation:first.observation})],
  }));
  expect(screen.getByRole('textbox',{name:'Step 1 Result'})).toHaveProperty('value',first.base_result);
  expect(screen.getByRole('textbox',{name:'Step 1 Comment'})).toHaveProperty('value',first.base_comment);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it.each(['Result','Comment'])('retains the other renumbered cell when editing %s after publication',async field=>{
  const first=renumberedReferences();
  vi.mocked(saveWorksheetDraft).mockImplementationOnce(async(_,row)=>{
    const next={...row,version:4,decision:null};
    drafts={...drafts,rows:[{...next,word_state:'outdated'},drafts.rows[1]]};
    return next;
  });
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('1/3 confirmed');
  const result=first.base_result+(field==='Result'?' (detail)':'');
  const comment=first.base_comment+(field==='Comment'?' (detail)':'');
  const input=screen.getByRole('textbox',{name:'Step 1 '+field});
  fireEvent.change(input,{target:{value:field==='Result'?result:comment}});
  fireEvent.blur(input);
  await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledExactlyOnceWith('R1',expect.objectContaining({
    result,comment,observation:result,expected_version:3,base_result:first.base_result,base_comment:first.base_comment,
  })));
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
});

it('shows that old Word text survives withdrawal and excludes the withdrawn step from a normal group',async()=>{
  const first={...restored()[0],result:'No detriment',observation:'No detriment',base_result:'No detriment',base_comment:'Pass',
    word_state:'written' as const};
  const original=word.groups[0];
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,groups:[{...original,rows:original.rows.map((r,i)=>
    i?r:[...r.slice(0,4),first.result,first.comment])}]});
  drafts={...drafts,rows:[first],adoption:{...drafts.adoption!,written:1}};
  vi.mocked(getWorksheetDrafts).mockImplementation(async()=>drafts.rows[0].decision?drafts:{
    ...drafts,rows:[{...drafts.rows[0],word_state:'outdated',revocation:{confirmed_by:'QA',confirmed_at:'2026-12-17',version:3}}],
    adoption:{...drafts.adoption!,outdated:1,written:0},
  });
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('1/3 confirmed');
  const indicator=screen.getByRole('button',{name:'Step 1 · Verified in Word'});
  fireEvent.click(indicator);
  const compare=screen.getByRole('region',{name:'Compare Word'});
  const next=indicator.closest('tr')!.nextElementSibling!;
  expect(next.contains(compare)).toBe(true);
  expect(compare.textContent).toContain('Word originalNo detrimentPassWorksheet');
  fireEvent.keyDown(compare,{key:'Escape'});
  expect(document.activeElement).toBe(indicator);
  const withdraw=check('Withdraw confirmation for step 1');
  fireEvent.click(withdraw);
  const warning=screen.getByRole('group',{name:'Withdraw step 1'});
  expect(indicator.closest('tr')!.nextElementSibling!.contains(warning)).toBe(true);
  expect(warning.textContent).toContain('stays in Word');
  fireEvent.click(screen.getByRole('button',{name:'Cancel'}));
  expect(document.activeElement).toBe(withdraw);
  fireEvent.click(check('Withdraw confirmation for step 1'));
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Withdraw step 1'}));
  await screen.findByText('Previous result in Word · Review again');
  expect(screen.getByText(/Confirm 2 normal results/)).toBeTruthy();
  expect(check('Confirm step 1').disabled).toBe(false);
  expect(screen.getByRole('textbox',{name:'Step 1 Result'})).toHaveProperty('value','No detriment');
  expect(applyWorksheetResults).not.toHaveBeenCalled();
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
  await screen.findByText('0/3 confirmed');
  expect(screen.getAllByRole('columnheader')).toHaveLength(7);
  expect(screen.getByRole('checkbox',{name:'Tested · Group 1'}).closest('th')?.textContent).toContain('Tested');
  expect(screen.getByRole('checkbox',{name:'Tested · Step 1'}).closest('td')?.cellIndex).toBe(6);
  expect(check('Confirm step 1').closest('table')).toBeNull();
  expect(screen.getByRole('button',{name:'Pending'})).toBeTruthy();
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
});

it('keeps two deferred steps out of one normal batch and clearing Pending leaves the chosen row blank',async()=>{
  const twenty=Array.from({length:20},(_,i)=>({...rows[0],token:String(i+1),row_id:'id'+i}));
  vi.mocked(getWorksheet).mockResolvedValue({...identity,revision:2,groups:[{id:'g',label:'1',rows:twenty}]});
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,status:'none',basis:'none',groups:[]});
  vi.mocked(saveWorksheetDraft).mockImplementation(async(_,row)=>{
    const saved={...row,version:row.expected_version+1,decision:null,body_fields:{comment:row.comment?'set':'clear'}};
    drafts={...drafts,rows:[...drafts.rows.filter(d=>d.row_id!==row.row_id),saved]};
    return saved;
  });
  drafts={...drafts,adoption:{...drafts.adoption!,basis:'none'}};
  render(<ResultsWorksheet {...props}/>);
  await screen.findByText('0/20 confirmed');
  for (const step of [6,17]) {
    act(()=>screen.getByLabelText('Step '+step+' Comment').focus());
    fireEvent.click(screen.getByRole('button',{name:'Pending'}));
    await screen.findByText('Draft saved');
    expect(screen.getByLabelText('Step '+step+' Comment')).toHaveProperty('value','Pending');
  }
  fireEvent.click(check(group));
  await screen.findByText('18/20 confirmed');
  expect(screen.getByText(/Pending · Step 6/)).toBeTruthy();
  expect(canConfirmGroup()).toBe(false);
  const [batch]=vi.mocked(submitWorksheetBatch).mock.calls;
  expect(batch[1].rows.map(r=>r.step_token)).toEqual(twenty.map(s=>s.token).filter(t=>!['6','17'].includes(t)));
  expect(submitWorksheetBatch).toHaveBeenCalledTimes(1);
  await waitFor(()=>expect(screen.getByText('Clear pending').closest('button')).toHaveProperty('disabled',false));
  fireEvent.click(screen.getByText('Clear pending'));
  await screen.findByText('Draft saved');
  expect(canConfirmGroup()).toBe(false);
  expect(screen.getByLabelText('Step 17 Comment')).toHaveProperty('value','');
  expect(screen.getByLabelText('Step 17 Comment')).toHaveProperty('placeholder','');
  expect(screen.getByLabelText('Step 6 Comment')).toHaveProperty('value','Pending');
  expect(submitWorksheetBatch).toHaveBeenCalledTimes(1);
},12000);

it('keeps the previous step confirmation in review and source without applying it to saved edits',async()=>{
  const prior={...restored()[1],base_result:'No damage',base_comment:'Pass',decision,version:17,
    word_state:'written' as const};
  const original=word.groups[0];
  vi.mocked(getWorksheetWord).mockResolvedValue({...word,groups:[{...original,rows:original.rows.map((r,i)=>
    i===1?[...r.slice(0,4),prior.result,prior.comment]:r)}]});
  drafts={...drafts,rows:[prior],adoption:{...drafts.adoption!,written:1}};
  vi.mocked(saveWorksheetDraft).mockImplementation(async(_,request)=>{
    const saved={...request,version:request.expected_version+1,decision:null};
    drafts={...drafts,rows:[{...saved,word_state:'outdated'}],
      adoption:{...drafts.adoption!,outdated:1,written:0}};
    return saved;
  });
  const view=render(<ResultsWorksheet {...props}/>);
  await screen.findByText('1/3 confirmed');
  const field=screen.getByRole('textbox',{name:'Step 2 Result'});
  for(const [index,result] of ['New finding','No damage'].entries()){
    act(()=>field.focus());
    fireEvent.change(field,{target:{value:result}});
    fireEvent.blur(field);
    await waitFor(()=>expect(saveWorksheetDraft).toHaveBeenCalledTimes(index+1));
    await screen.findByText('0/3 confirmed');
    const indicator=await screen.findByRole('button',{name:'Step 2 · Previous result in Word'});
    fireEvent.click(indicator);
    const source=screen.getByRole('region',{name:'Compare Word'});
    expect(source.textContent).toContain('Previous confirmation · v17 · Pass · Original');
    expect(source.textContent).toContain('Result · No damage');
    expect(source.textContent).toContain('Worksheet v'+(18+index));
    fireEvent.click(indicator);
    fireEvent.click(screen.getByRole('button',{name:'Review step'}));
    expect(screen.getByRole('region',{name:'Compare Word'}).textContent).toContain('Previous confirmation · v17');
    expect(screen.queryByRole('button',{name:'Withdraw confirmation for step 2'})).toBeNull();
    fireEvent.click(screen.getByRole('button',{name:'Close review'}));
  }
  expect(saveWorksheetDraft).toHaveBeenLastCalledWith('R1',expect.objectContaining({expected_version:18}));
  for (const [,request] of vi.mocked(saveWorksheetDraft).mock.calls) {
    expect(request).not.toHaveProperty('decision');
    expect(request).not.toHaveProperty('confirmed_by');
  }
  expect(submitWorksheetBatch).not.toHaveBeenCalled();
  view.unmount();
  render(<ResultsWorksheet {...props}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Step 2 · Previous result in Word'}));
  expect(screen.getByRole('region',{name:'Compare Word'}).textContent).not.toContain('Previous confirmation');
});
