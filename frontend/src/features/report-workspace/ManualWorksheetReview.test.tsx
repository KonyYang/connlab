import '../../api/runtime.testHelpers';
import {act,cleanup,fireEvent,render,screen,waitFor} from '@testing-library/react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {applyWorksheetResults,checkWorksheet,getWorksheet,previewWorksheetWrite,
  type WorksheetDraft, type WorksheetWritePlan} from '../../api/resultsWorksheet';
import {getReportAuthoring} from '../../api/reportAuthoring';
import {clearPending,keepPending} from './pendingChapter';
import ResultsWorksheet from './ResultsWorksheet';

vi.mock('../../api/resultsWorksheet',()=>({
  getWorksheet:vi.fn(),checkWorksheet:vi.fn(),previewWorksheetWrite:vi.fn(),applyWorksheetResults:vi.fn(),
}));
vi.mock('../../api/reportAuthoring',()=>({getReportAuthoring:vi.fn()}));
vi.mock('../../currentUser',()=>({useCurrentProfile:()=>({profile:{display_name:'Engineer'},loaded:true,busy:false,error:null})}));

const identity={project_id:'manual',matrix_id:'matrix'};
const basis='a'.repeat(64);
const row={group_id:'g',row_id:'r',step_token:'2(a)'};
const fields={...row,version:3,base_result:'Original',base_comment:'Pass',result:'Housing cracked',comment:'Fail'};
const draft:WorksheetDraft={...fields,basis,observation:fields.result,word_state:'conflict',manual_candidate:true,
  decision:{outcome:'fail',confirmed_by:'Engineer',confirmed_at:'2026-12-01T10:00:00Z'}};
const initial:WorksheetWritePlan={token:'auth',plan_id:'normal',revision:8,output_id:'old',
  targets:[],excluded:[{...row,status:'manual',manual_review:'scope'}]};
const single:WorksheetWritePlan={...initial,plan_id:'single',excluded:[],targets:[{...fields,mode:'replace_manual'}]};
const receipt={token:'auth',plan_id:'single',output_id:'new',revision:9,saved:1,written:1};
const changed=vi.fn();
const footer=document.createElement('div');
const preview=vi.mocked(previewWorksheetWrite);
const apply=vi.mocked(applyWorksheetResults);
const review=()=>screen.findByRole('button',{name:'Review Word change'});
const replace=()=>screen.findByRole('button',{name:'Replace this Word row'});

function open(options:{locked?:boolean; draft?:WorksheetDraft; blocked?:string;ready?:number}={}) {
  vi.mocked(checkWorksheet).mockResolvedValue({
    word:{...identity,status:'current',basis,notice:'',file_name:'A.docx',groups:[
      {label:'1',headers:['Step','Test','Requirement','Step Description','Result','Comment'],
        rows:[['2(a)','Visual','No damage','Inspection','Original','Pass']]}]},
    drafts:{...identity,editable:!options.locked,reason:'',rows:[options.draft ?? draft],review_token:'r',
      adoption:{basis,token:'auth',ready:options.ready ?? 0,written:0,outdated:0,conflicts:1,
        can_save:!!options.ready,message:'Review the flagged steps first.'}}},
  );
  return render(<ResultsWorksheet projectId="manual" target={null}
    reportSave={{slot:footer,onApplied:changed,blocked:options.blocked}}/>);
}

beforeEach(()=>{
  vi.resetAllMocks();
  document.body.append(footer);
  vi.mocked(getWorksheet).mockResolvedValue({...identity,revision:1,groups:[{id:'g',label:'1',rows:[
    {row_id:'r',token:'2(a)',qualitative:true,test:'Visual',requirement:'No damage',description:'Inspection'}]}]});
  preview.mockImplementation(async(_,args)=>args.manual_review?single:initial);
  apply.mockResolvedValue(receipt);
  vi.mocked(getReportAuthoring).mockResolvedValue({project_id:'manual',revision:9,live:{status:'current'},
    outputs:[{output_id:'new'}]} as Awaited<ReturnType<typeof getReportAuthoring>>);
});
afterEach(()=>{cleanup();footer.remove();});

it('shows the protected original without writing, then applies only the explicitly reviewed change',async()=>{
  open();
  fireEvent.click(await review());
  await replace();
  expect(document.activeElement).toBe(screen.getByRole('region',{name:/Word change/}));
  expect(screen.queryByText('Result confirmed')).toBeNull();
  expect(preview.mock.calls.map(call=>call[1])).toEqual([
    {matrix_id:'matrix',token:'auth'},{matrix_id:'matrix',token:'auth',manual_review:'scope'}]);
  expect(screen.getByRole('region',{name:/Word change/}).textContent).toContain('Original');
  expect(apply).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button',{name:'Keep original'}));
  expect(apply).not.toHaveBeenCalled();
  fireEvent.click(await review());
  fireEvent.click(await replace());
  await waitFor(()=>expect(changed).toHaveBeenCalledTimes(1));
  expect(apply).toHaveBeenCalledTimes(1);
  expect(apply).toHaveBeenCalledWith('manual',{matrix_id:'matrix',token:'auth',plan_id:'single',
    manual_review:'scope',request_id:expect.any(String)});
});

it.each([{locked:true},{blocked:'Save photos first'},{draft:{...draft,manual_candidate:false}},{draft:{...draft,decision:null}},
  {draft:{...draft,decision:{...draft.decision!,outcome:'pending' as const}}}])(
  'never offers replacement without an editable, eligible signed row %#',async options=>{
    open(options);
    await screen.findByRole('table');
    await waitFor(()=>expect(document.querySelector('[data-word-state="current"]')).toBeTruthy());
    expect(screen.queryByRole('button',{name:'Review Word change'})).toBeNull();
    expect(preview).not.toHaveBeenCalled();
  });

it.each([{output_id:'other'},{revision:9},{token:'changed'},{targets:[...single.targets,...single.targets]},
  {targets:[{...single.targets[0],step_token:'2'}]},{targets:[{...single.targets[0],base_result:'Edited'}]}])(
  'refuses a different source, target or changed scope %#',async change=>{
    preview.mockResolvedValueOnce(initial).mockResolvedValueOnce({...single,...change});
    open();
    fireEvent.click(await review());
    await screen.findByText(/Word change no longer matches/);
    expect(screen.queryByRole('button',{name:'Replace this Word row'})).toBeNull();
    expect(apply).not.toHaveBeenCalled();
  });

it('does not attach a cancelled manual review to normal Save report',async()=>{
  open({ready:1});
  fireEvent.click(await review());
  await replace();
  fireEvent.click(screen.getByRole('button',{name:'Keep original'}));
  fireEvent.click(screen.getByRole('button',{name:'Save report'}));
  expect(apply).toHaveBeenCalledWith('manual',{matrix_id:'matrix',token:'auth',request_id:expect.any(String)});
  await waitFor(()=>expect(changed).toHaveBeenCalledTimes(1));
});

it('rechecks unsaved chapter work that arrives after reviewing the Word change',async()=>{
  open();
  fireEvent.click(await review());
  const button=await replace();
  const key=keepPending('manual',{revision:8,output:'old',chapter:'6',targetId:'g',title:'Photos',
    edits:{},methodCells:[],photos:[],missingPhotos:[]});
  try {
    fireEvent.click(button);
    await screen.findByText(/Check unsaved chapter changes/);
    expect(apply).not.toHaveBeenCalled();
  } finally {clearPending('manual',key);}
});

it('replays a lost manual response with the original reviewed request and verifies the latest output',async()=>{
  apply.mockRejectedValueOnce(new Error('Response lost')).mockResolvedValueOnce({...receipt,saved:0});
  open();
  fireEvent.click(await review());
  fireEvent.click(await replace());
  fireEvent.click(await screen.findByRole('button',{name:'Retry Word replacement'}));
  await waitFor(()=>expect(changed).toHaveBeenCalledTimes(1));
  expect(apply.mock.calls[1]).toEqual(apply.mock.calls[0]);
});

it.each([{plan_id:'other'},{saved:0},{saved:2},{output_id:'old'},{output_id:'other'},{revision:8}])(
  'rejects a mismatched receipt or live output without a second write %#',async mismatch=>{
  apply.mockResolvedValueOnce({...receipt,...mismatch});
  open();
  fireEvent.click(await review());
  fireEvent.click(await replace());
  await screen.findByText(/Could not verify the Word receipt/);
  expect(changed).not.toHaveBeenCalled();
  expect(screen.queryByRole('button',{name:'Retry Word replacement'})).toBeNull();
});

it('cancels a pending comparison when the worksheet closes',async()=>{
  let finish!:(value:WorksheetWritePlan)=>void;
  preview.mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve;}));
  const {unmount}=open();
  fireEvent.click(await review());
  unmount();
  await act(async()=>finish(initial));
  expect(preview).toHaveBeenCalledTimes(1);
  expect(apply).not.toHaveBeenCalled();
});
