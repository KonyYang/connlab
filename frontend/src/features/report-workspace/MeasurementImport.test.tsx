import {act, cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import * as api from '../../api/client';
import * as progress from '../../api/tested';
import {getWorksheet, getWorksheetDrafts, getWorksheetWord} from '../../api/resultsWorksheet';
import ResultsWorksheet from './ResultsWorksheet';
import {WorksheetImportHost} from './WorksheetImportHost';
import {InternalReportMode} from './reportContentMode';

vi.mock('../../api/resultsWorksheet', () => ({
  checkWorksheet: async (...args:Parameters<typeof import('../../api/resultsWorksheet').checkWorksheet>) =>
    (await import('./worksheetCheck.testHelpers')).checkedRead(...args),
  getWorksheet:vi.fn(),getWorksheetDrafts:vi.fn(),getWorksheetWord:vi.fn(),retryWorksheetSnapshot:vi.fn()}));
vi.mock('../../currentUser',()=>({useCurrentProfile:()=>({profile:{display_name:'QA'},loaded:true,busy:false,error:null}),refreshCurrentProfile:vi.fn()}));

const ids={project_id:'P',matrix_id:'M'};
const step={projectId:'P',matrix:'M',group:'A',row:'r',token:'10(b)'};
const steps=['10','10(b)'].map(token=>({row_id:'r',token,test:'IR',description:'IR',requirement:'≥500 MΩ',qualitative:false,metrics:['ir']}));
const review={...ids,token:'v1',leader:'QA',sources:[],targets:[],available:[],rows:[],warnings:[],skipped:[],saved:0};
const button=(name:string)=>screen.getByRole('button',{name}) as HTMLButtonElement;
const click=(name:string)=>fireEvent.click(button(name));
const renderSheet=()=>render(<ResultsWorksheet projectId="P" target={step}/>);
beforeEach(()=>{
  window.history.replaceState({}, '');
  vi.clearAllMocks();
  window.localStorage.clear();
  vi.mocked(getWorksheet).mockResolvedValue({...ids,revision:1,groups:[{id:'A',label:'Aa',rows:steps}]});
  vi.mocked(getWorksheetWord).mockResolvedValue({...ids,status:'none',basis:'none',notice:'',file_name:'',groups:[]});
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...ids,rows:[],editable:true,reason:''});
  // Only measurement calls may consume the ordered import responses below.
  vi.spyOn(progress,'getTested').mockResolvedValue({...ids,revision:0,
    rows:steps.map(s=>({group_id:'A',row_id:s.row_id,step_token:s.token,state:'unknown'}))});
  vi.spyOn(api,'requestJson').mockResolvedValue(review);
});
afterEach(()=>{cleanup();vi.restoreAllMocks();});

it('opens one import path on demand, locks editing and returns to the exact step',async()=>{
  renderSheet();
  await screen.findByText('No project Word report');
  expect(api.requestJson).not.toHaveBeenCalled();
  click('Import data');
  await screen.findByRole('button',{name:'Choose files'});
  expect(api.requestJson).toHaveBeenCalledWith('/api/projects/P/report-workspace/authoring/worksheet/import?matrix_id=M',expect.anything());
  expect((screen.getByLabelText('Step 10(b) Result',{selector:'textarea'}) as HTMLTextAreaElement).disabled).toBe(true);
  click('Back to results');
  await waitFor(()=>expect(document.activeElement).toBe(screen.getByLabelText('Step 10(b) Result',{selector:'textarea'})));
});

const source={id:'s',name:'IR.xlsx',sha256:'abc',aliases:[],warnings:[],version:1,current:true};
const targets=steps.map(({token},index)=>({id:'t'+index,group_label:'Aa',step_token:token,group_id:'A',row_id:'r',
  test_item:'IR',condition:'500 V',requirement:'≥500 MΩ',description:'Initial',samples:'2',metrics:['ir']}));
const row={id:'ir',source_id:'s',sheet_name:'Test',anchor:'C11',metric:'ir',stage:'initial',group:'Aa',count:2,
  choices:['t0','t1'],target_id:'t1',verify_scope:false,observation:'',excluded:false,reason:'',issues:[],notes:[],
  summary:'≥ 1000 MΩ',suggested:'pass',status:'ready',needs_scope:false,needs_observation:false,confirmed_by:'',confirmed_at:''};
const populated={...review,token:'v2',sources:[source],targets,rows:[row,{...row,id:'done',target_id:'t0',anchor:'C20',status:'confirmed',confirmed_by:'QA'}]};
async function open() {
  renderSheet();
  await screen.findByText('No project Word report');
  click('Import data');
  await screen.findByRole('button',{name:'Choose files'});
}
it('retains multiple files once and confirms only ready rows, refreshing the original worksheet on return',async()=>{
  vi.mocked(api.requestJson).mockResolvedValueOnce(review).mockResolvedValueOnce(populated).mockResolvedValueOnce({...populated,saved:1,rows:[]});
  await open();
  fireEvent.change(screen.getByLabelText('Measurement workbooks'),{target:{files:['IR.xlsx','DWV.xlsx'].map(n=>new File(['bytes'],n))}});
  click('Import 2 files');
  await screen.findByRole('button',{name:'Confirm 1 ready'});
  const body=vi.mocked(api.requestJson).mock.calls[1][1]?.body as FormData;
  expect(body.getAll('files')).toHaveLength(2);
  expect(body.get('matrix_id')).toBe('M');
  click('Confirm 1 ready');
  await waitFor(()=>expect(button('Back to results').disabled).toBe(false));
  const [url,params]=vi.mocked(api.requestJson).mock.calls[2];
  expect(url).toMatch(/\/confirm$/);
  expect(JSON.parse(params?.body as string)).toMatchObject({token:'v2',leader:'QA',selected:['ir']});
  click('Back to results');
  await waitFor(()=>expect(getWorksheetDrafts).toHaveBeenCalledTimes(2));
});

const calls=()=>vi.mocked(api.requestJson).mock.calls;
const bodyAt=(index:number)=>JSON.parse(calls()[index][1]?.body as string);
const ready=()=>screen.findByRole('button',{name:'Confirm 1 ready'});
const event=(label:string,value:string)=>fireEvent.change(screen.getByLabelText(label),{target:{value}});

it('uses the exact step suffix, flags a changed Word basis and only confirms the visible scope',async()=>{
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...ids,rows:[],editable:true,reason:'',measurements:[{
    group_id:'A',row_id:'r',step_token:step.token,basis:'old',status:'confirmed',outcome:'pass',
    summary:'≥ 800 MΩ',source_name:'IR.xlsx',confirmed_by:'Person',confirmed_at:'2026-01-01',
  }]});
  vi.mocked(api.requestJson).mockResolvedValue({...populated,rows:[row,{...row,id:'other',target_id:'t0',anchor:'A10'}]});
  render(<ResultsWorksheet projectId="P" target={{...step,token:'10'}}/>);
  await screen.findByText('No project Word report');
  expect(screen.queryByText('Measured · Pass')).toBeNull();
  click('Review data · 10(b)');
  await ready();
  expect(screen.queryByText(/Test!A10/)).toBeNull();
  event('Step scope','all');
  expect(button('Confirm 2 ready')).toBeTruthy();
  event('Step scope','step');
  click('Confirm 1 ready');
  await screen.findByText('Confirmation processed');
  expect(bodyAt(1).selected).toEqual(['ir']);
});

it('checks visible coverage, records a shared DWV observation, and confirms the exact preview once',async()=>{
  const dwv={...row,id:'dwv',metric:'dwv',anchor:'C50',status:'review',suggested:'pending',needs_observation:true,needs_scope:true,can_verify:true,can_declare:true};
  const base={...populated,rows:[dwv,populated.rows[1]]};
  const verified={...dwv,verify_scope:true};
  vi.mocked(api.requestJson).mockResolvedValueOnce(base)
    .mockResolvedValueOnce({...base,token:'v3',rows:[verified]})
    .mockResolvedValueOnce({...base,token:'v4',rows:[{...verified,observation:'no_breakdown',status:'ready',suggested:'pass'}]})
    .mockRejectedValueOnce(new Error('Lost acknowledgement')).mockResolvedValueOnce({...review,snapshot_failed:true});
  await open();
  click('Verified sample coverage and test conditions · 1');
  expect(button('Back to results').disabled).toBe(true);
  const observe='DWV · No breakdown / flashover / arc-over · 1';
  await waitFor(()=>expect(button(observe).disabled).toBe(false));
  click(observe);
  await ready();
  expect(bodyAt(2)).toMatchObject({token:'v3',rows:[{id:'dwv',verify_scope:true,observation:'no_breakdown'}]});
  click('Confirm 1 ready');
  await screen.findByText(/Lost acknowledgement/);
  expect(bodyAt(3)).toMatchObject({token:'v4',selected:['dwv'],rows:bodyAt(2).rows});
  click('Retry same request');
  await screen.findByText(/project library snapshot failed/);
  expect(bodyAt(4)).toEqual(bodyAt(3));
});

it('isolates a failed measurement, shows existing text and requires its own reason',async()=>{
  const failure={...row,id:'fail',status:'fail',anchor:'D34',suggested:'fail',word_result:'Original Word',draft_result:'Hand draft'};
  const data={...populated,rows:[row,failure]};
  vi.mocked(api.requestJson).mockResolvedValueOnce(data).mockResolvedValueOnce({records:[]})
    .mockResolvedValueOnce({...data,token:'v4'}).mockResolvedValueOnce({...review,saved:1});
  await open();
  await ready();
  click('Review IR · Test!D34 · IR.xlsx v1');
  await screen.findByRole('table',{name:'Measurements at Test!D34'});
  expect(screen.getByText(/Original Word/)).toBeTruthy();
  expect(screen.getByText(/Hand draft/)).toBeTruthy();
  const fail='Confirm Fail · Aa · 10(b)';
  expect(button(fail).disabled).toBe(true);
  event('Reason','Verified measured value');
  await waitFor(()=>expect(button(fail).disabled).toBe(false));
  click(fail);
  await screen.findByText('Confirmation processed');
  expect(bodyAt(3)).toMatchObject({token:'v4',selected:['fail'],rows:[{reason:'Verified measured value'}]});
});

it('never substitutes a late mapping preview and saves a competing source exclusion for later',async()=>{
  let resolve!:(value:unknown)=>void;
  const first=new Promise(r=>{resolve=r;});
  const alt={...row,id:'other',anchor:'E12',status:'review'};
  const data={...populated,rows:[alt]};
  vi.mocked(api.requestJson).mockResolvedValueOnce(data).mockResolvedValueOnce({records:[]})
    .mockReturnValueOnce(first).mockResolvedValueOnce({...data,token:'v4',rows:[{...alt,excluded:true}]})
    .mockResolvedValueOnce({...data,saved:1});
  await open();
  click('Review IR · Test!E12 · IR.xlsx v1');
  fireEvent.click(screen.getByLabelText('Exclude this block'));
  expect(screen.getByText(/Give a reason for every excluded block/)).toBeTruthy();
  expect(button('Save for later').disabled).toBe(true);
  await waitFor(()=>expect(calls()).toHaveLength(3));
  event('Reason','Duplicate run');
  await waitFor(()=>expect(button('Save for later').disabled).toBe(false));
  await act(async()=>{resolve({...data,token:'stale',rows:[row]});await first;});
  expect(screen.queryByRole('button',{name:'Confirm 1 ready'})).toBeNull();
  click('Save for later');
  await screen.findByText('Review saved');
  expect(bodyAt(4)).toMatchObject({token:'v4',selected:[],rows:[{id:'other',reason:'Duplicate run',excluded:true}]});
});

it('uses source and folder tokens and allows reload after a source conflict',async()=>{
  const inventory={root_token:'root',items:[{relative_path:'dir/test.xlsx',status:'candidate',file_token:'key',name:'test.xlsx'}],warnings:[]};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...review,available:[{source_id:'old',file_name:'A.xlsx',role:'cr'}]})
    .mockResolvedValueOnce(inventory).mockRejectedValueOnce(new api.ApiRequestError('Inventory changed',409,null))
    .mockResolvedValueOnce(populated);
  await open();
  click('Scan project folder');
  fireEvent.click(await screen.findByLabelText('dir/test.xlsx'));
  fireEvent.click(screen.getByText(/Existing report sources/));
  fireEvent.click(screen.getByLabelText(/A.xlsx/));
  click('Import 2 files');
  await screen.findByText(/Inventory changed/);
  expect(JSON.parse((calls()[2][1]?.body as FormData).get('selection') as string)).toEqual({
    root_token:'root',source_ids:['old'],items:[{relative_path:'dir/test.xlsx',file_token:'key'}],
  });
  click('Reload');
  await ready();
  expect(button('Back to results').disabled).toBe(false);
});

it('distinguishes co-located IR and DWV, and only applies a common reason to eligible visible manual mappings',async()=>{
  const mapped={...row,status:'review',needs_mapping_reason:true};
  const records=[mapped,{...mapped,id:'dwv',metric:'dwv'},
    {...mapped,id:'manual',draft_comment:'See original',anchor:'A2'},
    {...mapped,id:'failure',suggested:'fail',anchor:'B2'},
    {...mapped,id:'unassigned',target_id:'',sheet_group:'6b',group:'',anchor:'B7'}];
  vi.mocked(api.requestJson).mockResolvedValue({...populated,rows:records});
  await open();
  event('Measurement group','6b');
  expect(screen.getByText(/Test!B7/)).toBeTruthy();
  expect(screen.queryByText(/Test!C11/)).toBeNull();
  event('Measurement group','Aa');
  expect(button('Review IR · Test!C11 · IR.xlsx v1')).toBeTruthy();
  expect(button('Review DWV · Test!C11 · IR.xlsx v1')).toBeTruthy();
  event('Mapping reason','Same fixture and test protocol');
  click('Apply to 2 visible mappings');
  await waitFor(()=>expect(button('Save for later').disabled).toBe(false));
  expect(bodyAt(1).rows.map((r:{id:string})=>r.id)).toEqual(['ir','dwv']);
  expect(bodyAt(1).rows.every((r:{reason:string})=>r.reason==='Same fixture and test protocol')).toBe(true);
});

it('identifies the skipped measurement and preserves the conflicting manual input for comparison',async()=>{
  vi.mocked(api.requestJson).mockResolvedValueOnce(populated).mockResolvedValueOnce({records:[]})
    .mockResolvedValueOnce({...populated,token:'v4'})
    .mockResolvedValueOnce({...populated,skipped:['ir · Changed during review. Refresh this step.']});
  await open();
  click('Review IR · Test!C11 · IR.xlsx v1');
  await screen.findByRole('table',{name:'Measurements at Test!C11'});
  event('Reason','Original fixture');
  await waitFor(()=>expect(button('Save for later').disabled).toBe(false));
  click('Save for later');
  await screen.findByText(/Skipped · Aa · 10\(b\) · IR · IR.xlsx · Test!C11.*Previous input · Original fixture/);
  expect(screen.getByText('0 saved · 1 skipped')).toBeTruthy();
  expect(screen.queryByText('Review saved')).toBeNull();
});

it('shows workbook DWV observations exactly as recorded, with cell addresses, and folds the single source name',async()=>{
  const dwv={...row,id:'dwv',metric:'dwv',actual_observation:'no_breakdown',group:'2',
    stage:'Item/Process: IR DWV testing',breakdown_sources:{A17:{raw:'No breakdown',observation:'no_breakdown'}}};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...populated,rows:[dwv]}).mockResolvedValueOnce({records:[]});
  await open();
  const reviewTable=screen.getByRole('table',{name:'Measurement review table'});
  expect(reviewTable.textContent).toContain('Source · Test!A17 · No breakdown');
  expect(reviewTable.textContent).not.toContain('No breakdown / flashover / arc-over');
  expect(reviewTable.textContent).not.toContain(source.name);
  expect(reviewTable.textContent).not.toContain('Item/Process:');
  expect(reviewTable.textContent).toContain('Group 2');
  expect(screen.getByText('Current · IR.xlsx · v1')).toBeTruthy();
  click('Review DWV · Test!C11 · IR.xlsx v1');
  await screen.findByRole('table',{name:'Measurements at Test!C11'});
  expect(reviewTable.textContent).toContain('Item/Process: IR DWV testing');
});
it('keeps multiple workbook names in each row and distinguishes sourced content from an explicit declaration',async()=>{
  const dwv={...row,id:'dwv',metric:'dwv',source_id:'new',observation:'no_breakdown',group:'Group 6b',
    breakdown_sources:{D4:{raw:'No breakdown',observation:'no_breakdown'},D5:{raw:'闪络',observation:'breakdown'}}};
  vi.mocked(api.requestJson).mockResolvedValue({...populated,rows:[row,dwv],
    sources:[source,{...source,id:'new',name:'New.xlsx',version:2}]});
  await open();
  const table=screen.getByRole('table',{name:'Measurement review table'}).textContent;
  expect(table).toContain('IR.xlsx · v1');
  expect(table).toContain('New.xlsx · v2');
  expect(table).not.toContain('Group Group');
  expect(table).toContain('Source · Test!D4 · No breakdown');
  expect(table).toContain('Source · Test!D5 · 闪络');
  expect(table).toContain('Observation · No breakdown / flashover / arc-over');
});

it('keeps the exact step on the frozen source and flags a signed failure separately from Pass',async()=>{
  vi.mocked(api.requestJson).mockResolvedValue({...populated,rows:[
    {...row,status:'confirmed',suggested:'fail',confirmed_by:'QA'},
  ]});
  await open();
  const cells=screen.getByRole('table',{name:'Measurement review table'}).querySelectorAll('tbody td');
  expect(cells[0].textContent).toContain('IR · Aa · 10(b)');
  expect(screen.getByText('Confirmed · fail').getAttribute('data-state')).toBe('fail');
});

const combo={...row,target_id:'t0',status:'review',suggested:'pending',needs_scope:true,
  scope_key:'scope',sample_ids:['#4','#5'],allocations:[3,2],allocation:0,specimens:[]};
const chosen={...combo,allocation:2,specimens:combo.sample_ids,verify_scope:true};
const other={...combo,id:'other',target_id:'t1',anchor:'O11',reason:'Same fixture'};
const assigned={...populated,targets:targets.map(t=>({...t,samples:'3+2'}))};
const openFirst=async()=>{
  await open();
  click('Review IR · Test!C11 · IR.xlsx v1');
  await screen.findByRole('table',{name:'Measurements at Test!C11'});
};

it('requires an explicit segment and SN review, then shares only this assignment across matching later steps',async()=>{
  const data={...assigned,rows:[combo,other,{...other,id:'manual',anchor:'D21',allocation:1,specimens:['#1','#2','#3']},
    {...other,id:'different',anchor:'F6',scope_key:'another'}, {...other,id:'excluded',anchor:'D8',excluded:true},
    {...other,id:'done',anchor:'E11',status:'confirmed'}, {...other,id:'unmapped',anchor:'M8',target_id:''}]};
  const picked={...data,rows:[{...chosen,verify_scope:false},...data.rows.slice(1)]};
  vi.mocked(api.requestJson).mockResolvedValueOnce(data).mockResolvedValueOnce({records:[]})
    .mockResolvedValueOnce(picked).mockResolvedValueOnce(picked);
  await openFirst();
  expect(screen.getByText('Measured · #4, #5')).toBeTruthy();
  expect((screen.getByLabelText('Sample allocation') as HTMLSelectElement).value).toBe('0');
  expect(screen.getByRole('option',{name:'Part 1 · 3 samples'})).toBeTruthy();
  expect(screen.getByRole('option',{name:'Part 2 · 2 samples'})).toBeTruthy();
  expect(screen.queryByRole('button',{name:/Apply allocation/})).toBeNull();
  event('Sample allocation','2');
  const apply='Apply allocation to 1 later step';
  await waitFor(()=>expect(button(apply).disabled).toBe(false));
  expect(bodyAt(2).rows).toMatchObject([{id:'ir',allocation:2,specimens:['#4','#5'],verify_scope:false}]);
  click(apply);
  await waitFor(()=>expect(button('Save for later').disabled).toBe(false));
  expect(bodyAt(3).rows).toMatchObject([{id:'ir'},{id:'other',allocation:2,specimens:['#4','#5'],
    reason:'Same fixture',verify_scope:false,observation:''}]);
});

it('can reuse a signed allocation in view, keeping verification and the selected observation separate',async()=>{
  const signed={...chosen,status:'confirmed',confirmed_by:'QA',observation:'no_breakdown'};
  const data={...assigned,rows:[signed,other]};
  vi.mocked(api.requestJson).mockResolvedValueOnce(data).mockResolvedValueOnce({records:[]})
    .mockResolvedValueOnce(data);
  await openFirst();
  expect(screen.queryByLabelText('Sample allocation')).toBeNull();
  event('Measurement status','confirmed');
  expect(screen.queryByRole('button',{name:/Apply allocation/})).toBeNull();
  event('Measurement status','');
  click('Apply allocation to 1 later step');
  await waitFor(()=>expect(button('Save for later').disabled).toBe(false));
  expect(bodyAt(2).rows).toMatchObject([{id:'other',allocation:2,specimens:['#4','#5'],
    verify_scope:false,observation:''}]);
});

it.each(['Map to','Exclude this block'])('preserves the recorded scope when editing a reason, then clears it for %s',async label=>{
  const data={...assigned,rows:[chosen]};
  vi.mocked(api.requestJson).mockResolvedValueOnce(data).mockResolvedValueOnce({records:[]})
    .mockResolvedValueOnce(data).mockResolvedValueOnce(data);
  await openFirst();
  event('Reason','Reviewed serials');
  await waitFor(()=>expect(button('Save for later').disabled).toBe(false));
  expect(bodyAt(2).rows[0]).toMatchObject({allocation:2,specimens:['#4','#5'],verify_scope:true});
  if (label==='Map to') event(label,'t1');
  else fireEvent.click(screen.getByLabelText(label));
  await waitFor(()=>expect(calls()).toHaveLength(4));
  expect(bodyAt(3).rows[0]).toMatchObject({allocation:0,specimens:[],verify_scope:false});
});

it('keeps the measured violation visible while the missing DWV observation is pending',async()=>{
  const warning='Outside limit at C12 · 1.2 mA · required ≤ 1 mA';
  const pending={...row,metric:'dwv',status:'review',suggested:'pending',limit_warning:warning,
    issues:['Confirm the DWV observation.'],needs_observation:true,facts:{B11:'DWV test failed',H3:'DG-Q-0624'}};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...populated,rows:[pending]}).mockResolvedValueOnce({records:[]});
  await open();
  expect(screen.getByText(warning)).toBeTruthy();
  expect(screen.getByText('Confirm the DWV observation.')).toBeTruthy();
  expect(screen.queryByRole('button',{name:/Confirm/})).toBeNull();
  click('Review DWV · Test!C11 · IR.xlsx v1');
  await screen.findByRole('table',{name:'Measurements at Test!C11'});
  fireEvent.click(screen.getByText('Source details'));
  expect(screen.getByText(/B11 · DWV test failed/)).toBeTruthy();
  expect(screen.getByText(/H3 · DG-Q-0624/)).toBeTruthy();
});

it('keeps retests out of normal batches and submits an explicit individual decision with a reason',async()=>{
  const retest={...row,id:'repeat',retest:true};
  const data={...populated,rows:[retest,{...row,anchor:'D11',target_id:'t0'}]};
  vi.mocked(api.requestJson).mockResolvedValueOnce(data).mockResolvedValueOnce({records:[]})
    .mockResolvedValueOnce({...data,token:'new'}).mockResolvedValueOnce({...review,saved:1});
  await openFirst();
  expect(button('Confirm 1 ready')).toBeTruthy();
  event('Measurement status','issues');
  expect(screen.queryByRole('button',{name:/Confirm \d+ ready/})).toBeNull();
  const confirm='Confirm retest · Aa · 10(b)';
  expect(button(confirm).disabled).toBe(true);
  event('Reason','Checked the replacement record');
  await waitFor(()=>expect(button(confirm).disabled).toBe(false));
  click(confirm);
  await screen.findByText('Confirmation processed');
  expect(bodyAt(3)).toMatchObject({token:'new',selected:['repeat'],rows:[{id:'repeat',reason:'Checked the replacement record'}]});
});

it('only reports zero after a complete scan and removes obsolete counts on failure',async()=>{
  const empty={root_token:'root',available:true,reason:'',items:[],warnings:[]};
  vi.mocked(api.requestJson).mockResolvedValueOnce(review)
    .mockResolvedValueOnce(empty)
    .mockResolvedValueOnce({...empty,available:false,root_token:null,reason:'Unsupported manifest.'})
    .mockResolvedValueOnce({...empty,warnings:['Skipped folder.']})
    .mockResolvedValueOnce({...empty,items:[{name:'report.xlsx',relative_path:'report.xlsx',status:'blocked',reason:'File in use.'}]})
    .mockRejectedValueOnce(new Error('Unable to scan.'));
  await open();
  click('Scan project folder');
  await screen.findByText('Project folder · 0 supported files');
  for (const reason of ['Unsupported manifest.','Skipped folder.','File in use.','Unable to scan.']) {
    click('Scan project folder');
    await screen.findByText(reason);
    expect(screen.queryByText(/0 supported files/)).toBeNull();
    expect(button('Choose files').disabled).toBe(false);
  }
});

it('keeps unadopted files for their original step across report remounts without blocking editing',async()=>{
  const view=(chapter:boolean)=><InternalReportMode.Provider value>
    <WorksheetImportHost project="P" matrix="M">
      {chapter?<ResultsWorksheet projectId="P" matrixId="M" target={step}/>:<span>Other chapter</span>}
    </WorksheetImportHost>
  </InternalReportMode.Provider>;
  const screenView=render(view(true));
  await screen.findByRole('button',{name:'Details for step 10(b)'});
  fireEvent.click(button('Details for step 10(b)'));
  click('Import measurement data');
  await screen.findByRole('button',{name:'Choose files'});
  const name='unadopted.xlsx';
  fireEvent.change(screen.getByLabelText('Measurement workbooks'),{target:{files:[new File(['test'],name)]}});
  expect(screen.getByText(name)).toBeTruthy();
  click('Minimize import');
  expect((screen.getByLabelText('Step 10(b) Result',{selector:'textarea'}) as HTMLTextAreaElement).disabled).toBe(false);
  expect(screen.queryByText(name)).toBeNull();
  expect(screen.getByText(/Step 10\(b\) · Import in progress/)).toBeTruthy();
  expect(button('Cancel import').disabled).toBe(false);
  screenView.rerender(view(false));
  screenView.rerender(view(true));
  await screen.findByRole('button',{name:'Resume import'});
  click('Resume import');
  expect(screen.getByText(name)).toBeTruthy();
  expect(screen.getByRole('button',{name:'Import 1 file'})).toBeTruthy();
  click('Cancel import');
  expect(screen.queryByRole('button',{name:'Resume import'})).toBeNull();
  expect(screen.queryByText(name)).toBeNull();
  expect(vi.mocked(api.requestJson).mock.calls.filter(([,request])=>request?.method==='POST')).toHaveLength(0);
});
