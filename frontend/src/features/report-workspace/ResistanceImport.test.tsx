import {act, cleanup, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import * as api from '../../api/client';
import {MeasurementImport} from './MeasurementImport';

vi.mock('../../currentUser',()=>({useCurrentProfile:()=>({profile:{display_name:'QA'},loaded:true,busy:false,error:null}),refreshCurrentProfile:vi.fn()}));
const step={projectId:'P',matrix:'M',group:'d',row:'r',token:'10(b)'};
const targets=['2','10(b)','11'].map((token,i)=>({
  id:'t'+i,group_label:'D',group_id:'d',row_id:'r',step_token:token,
  test_item:i===2?'CR':'LLCR',condition:i===2?'20 A':'',samples:'3+2',
  requirement:i===2?'≤ 1 mΩ':'Power ≤ 0.20 mΩ, Signal ≤ 0.45 mΩ',
  description:['Initial','Final','CR at specified current'][i],
}));
const power={category:'Power',quantity:'absolute',unit:'mΩ',min:'0.137',max:'0.198',average:'0.166',stdev:'0.009',count:18,source:'Summary!D9'};
const signal={...power,category:'Signal',quantity:'delta',max:'0.444',source:'Summary!H9',stdev:null};
const llcr={id:'llcr-D-10(b)',target_id:'t1',anchor:'B39',stage:'Final',source_id:'s',sheet_name:'Power',
  group:'D',metric:'llcr',choices:['t0','t1'],count:2016,reason:'',verify_scope:true,allocation:1,specimens:['#1','#2','#3'],
  sample_ids:['#1','#2','#3'],allocations:[3,2],observation:'',scope_key:'D-LLCR',excluded:false,issues:[],notes:[],
  status:'ready',suggested:'pass',summary:'Power 0.198 mΩ and Signal ΔR 0.444 mΩ',preview:'Final result wording',
  statistics:[power,signal],expected_points:{Power:['P1','P2'],Signal:['S1']}};
const cr={...llcr,id:'cr-D-11',target_id:'t2',metric:'cr',anchor:'C4',sheet_name:'Contact resistance',
  choices:['t2'],count:1,stage:'CR',summary:'0.8 mΩ',preview:'CR max. 0.8 mΩ',statistics:[{...power,count:1,stdev:null}]};
const missing={...llcr,id:'first',target_id:'t0',anchor:'B10',stage:'Initial',summary:'Power only',status:'review',
  suggested:'pending',issues:['Missing Signal readings.','Check labels.','Duplicate point at Power!C14.'],
  statistics:[power],preview:''};
const data={project_id:'P',matrix_id:'M',leader:'QA',token:'v1',targets,rows:[llcr,cr,missing],
  sources:[{id:'s',name:'Lab.xlsx',sha256:'hash',aliases:[],warnings:[],version:1,current:true}],
  available:[],warnings:[],skipped:[],saved:0};
const open=(stepOnly=false)=>render(<MeasurementImport project="P" matrix="M" step={step} stepOnly={stepOnly}
  close={vi.fn()} snapshot={vi.fn()} disabled={false}/>);
const table=()=>screen.findByRole('table',{name:'Measurement review table'});
const press=(name:string)=>fireEvent.click(screen.getByRole('button',{name}));
const choose=(name:string,value:string)=>fireEvent.change(screen.getByLabelText(name),{target:{value}});
const review='Review LLCR · Power!B39 · Lab.xlsx v1';
const calls=()=>vi.mocked(api.requestJson).mock.calls;

beforeEach(()=>{vi.spyOn(api,'requestJson').mockResolvedValue(data);});
afterEach(()=>{cleanup();vi.restoreAllMocks();});

it('keeps exceptions first, filters the shared list and submits a complete step once for both categories',async()=>{
  open();
  const results=await table();
  expect(results.querySelector('tbody tr')?.textContent).toContain('Missing Signal readings.');
  expect(screen.getByRole('button',{name:'Confirm 2 ready'})).toBeTruthy();
  choose('Measurement test','llcr');
  choose('Measurement status','issues');
  expect(screen.queryByRole('button',{name:/Confirm/})).toBeNull();
  press('Review LLCR · Power!B10 · Lab.xlsx v1');
  expect(screen.getByText('Duplicate point at Power!C14.')).toBeTruthy();
  choose('Measurement status','ready');
  press(review);
  const stats=screen.getByRole('table',{name:'Appendix statistics'});
  expect(stats.querySelectorAll('tbody > tr')).toHaveLength(2);
  expect(stats.textContent).toContain('0.198');
  expect(stats.textContent).toContain('0.444');
  expect(stats.textContent).toContain('ΔR');
  expect(stats.textContent).toContain('Summary!H9');
  expect(screen.getByText('Final result wording')).toBeTruthy();
  expect(screen.getByText(/P1.*P2/)).toBeTruthy();
  expect(calls()).toHaveLength(1);
  press('Confirm 1 ready');
  await screen.findByText('Confirmation processed');
  expect(JSON.parse(calls()[1][1]?.body as string)).toMatchObject({selected:[llcr.id],leader:'QA',token:'v1'});
});

it('loads a step on demand once, pages large reading sets and preserves unrounded cells, correction and baseline',async()=>{
  const records=Array.from({length:2016},(_,i)=>({sheet_name:i?'Signal':'Power',sample_id:'#3',pair:'Pin-'+i,
    category:i?'Signal':'Power',quantity:i?'delta':'absolute',raw_value:'0.2370015',source_unit:'mΩ',
    unit:'mΩ',value:'0.0260015',bulk_value:'0.013',corrected_value:'0.2240015',baseline:'0.198',
    source_cells:{value:'F'+(39+i),bulk:'B2:B4',baseline:'F14',pair:'C'+(39+i)}}));
  vi.mocked(api.requestJson).mockResolvedValueOnce(data).mockResolvedValueOnce({records});
  open(true);
  const results=await table();
  expect(results.querySelectorAll('tbody > tr')).toHaveLength(1);
  press(review);
  press('View readings · 2016');
  const readings=await screen.findByRole('table',{name:'Measurements at Power!B39'});
  expect(readings.querySelectorAll('tbody > tr').length).toBeLessThanOrEqual(50);
  expect(readings.textContent).toContain('Power!F39');
  expect(readings.textContent).toContain('0.2240015');
  expect(readings.textContent).toContain('0.0260015');
  expect(readings.textContent).toContain('F14');
  expect(readings.textContent).toContain('0.013');
  press('Next readings');
  expect(readings.textContent).not.toContain('Power!F39');
  choose('Reading category','Signal');
  choose('Find readings','F2054');
  expect(readings.querySelectorAll('tbody > tr')).toHaveLength(1);
  expect(readings.textContent).toContain('Signal!F2054');
  expect(calls()).toHaveLength(2);
});

it('ignores stale readings after a switch and keeps the specified and measured currents distinct',async()=>{
  let resolve!:(v:unknown)=>void;
  const pending=new Promise(r=>{resolve=r;});
  const current={sample_id:'#5',pair:'P1',category:'Power',unit:'mΩ',quantity:'absolute',
    raw_value:'15.84',source_unit:'mV',value:'0.8',current_a:'19.8',specified_current_a:'20',current_source:'measured',
    source_cells:{value:'D7',current:'D2'}};
  vi.mocked(api.requestJson).mockResolvedValueOnce(data)
    .mockReturnValueOnce(pending).mockResolvedValueOnce({records:[current]});
  open();
  await table();
  press(review);
  press('View readings · 2016');
  choose('Measurement test','cr');
  press('Review CR · Contact resistance!C4 · Lab.xlsx v1');
  press('View readings · 1');
  const grid=await screen.findByRole('table',{name:'Measurements at Contact resistance!C4'});
  await act(async()=>{resolve({records:[{...current,raw_value:'STALE'}]}); await pending;});
  expect(within(grid).getByText('15.84 mV')).toBeTruthy();
  expect(grid.textContent).toContain('19.8 A');
  expect(grid.textContent).toContain('20 A');
  expect(grid.textContent).toContain('D2');
  expect(grid.textContent).not.toContain('STALE');
});

it('reuses the chosen sample part only for later matching resistance stages',async()=>{
  const initial={...llcr,id:'first',target_id:'t0',anchor:'B10',stage:'Initial',status:'confirmed',confirmed_by:'QA'};
  const later={...llcr,status:'review',suggested:'pending',verify_scope:false,allocation:0,specimens:[]};
  const incompatible={...cr,scope_key:'D-CR',allocation:0,specimens:[]};
  vi.mocked(api.requestJson).mockResolvedValue({...data,rows:[initial,later,incompatible]});
  open();
  await table();
  press('Review LLCR · Power!B10 · Lab.xlsx v1');
  press('Apply allocation to 1 later step');
  await waitFor(()=>expect(calls()).toHaveLength(2));
  expect(JSON.parse(calls()[1][1]?.body as string).rows).toEqual([
    expect.objectContaining({id:llcr.id,allocation:1,specimens:['#1','#2','#3'],verify_scope:false}),
  ]);
});

it('keeps the specified current and template entries out of the measured current column',async()=>{
  const c={sample_id:'#1',pair:'P1',category:'Power',unit:'mΩ',quantity:'absolute',
    raw_value:'5',source_unit:'mV',value:null,current_a:'21',specified_current_a:'20',source_cells:{value:'D7',current:'D2'}};
  const incomplete={...cr,count:2,status:'review',suggested:'pending',issues:['Check applied current.']};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...data,rows:[incomplete]}).mockResolvedValueOnce({
    records:[{...c,current_source:'specified'},{...c,current_source:'template'}],
  });
  open();
  await table();
  press('Review CR · Contact resistance!C4 · Lab.xlsx v1');
  press('View readings · 2');
  const grid=await screen.findByRole('table',{name:'Measurements at Contact resistance!C4'});
  const rows=grid.querySelectorAll('tbody > tr');
  expect(rows[0].textContent).toContain('20 A');
  expect(rows[0].textContent).not.toContain('21 A');
  expect(rows[1].textContent).toContain('Template · 21 A');
  expect(screen.queryByRole('button',{name:/Confirm/})).toBeNull();
});

it('hides a previous step result and verdict while remapping and after a failed check',async()=>{
  const old={...llcr,word_result:'Handwritten Final',draft_result:'Draft for Final',draft_version:1};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...data,rows:[old]}).mockRejectedValueOnce(new Error('Check failed'));
  open();
  await table();
  press(review);
  expect(screen.getByText(/Handwritten Final/)).toBeTruthy();
  choose('Map to','t0');
  expect(screen.queryByText(/Handwritten Final/)).toBeNull();
  expect(screen.queryByText(/Draft for Final/)).toBeNull();
  expect(screen.queryByText(llcr.summary)).toBeNull();
  await screen.findByText('Check failed');
  expect(screen.queryByText('Ready · Pass')).toBeNull();
  expect(screen.queryByText('Final result wording')).toBeNull();
  expect(screen.queryByRole('table',{name:'Appendix statistics'})).toBeNull();
  expect(screen.getByRole('button',{name:'Confirm 1 ready'}).hasAttribute('disabled')).toBe(true);
});

it('shows the correction and measured current together for CR voltage measurements',async()=>{
  const record={sample_id:'#1',pair:'P1',category:'Power',unit:'mΩ',quantity:'absolute',
    raw_value:'16.3',source_unit:'mV',bulk_value:'0.3',value:'0.8',current_a:'20',current_source:'measured',
    source_cells:{value:'D7',current:'D2',bulk:'B2:B4'}};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...data,rows:[cr]}).mockResolvedValueOnce({records:[record]});
  open();
  await table();
  press('Review CR · Contact resistance!C4 · Lab.xlsx v1');
  press('View readings · 1');
  const grid=await screen.findByRole('table',{name:'Measurements at Contact resistance!C4'});
  expect(grid.textContent).toContain('16.3 mV');
  expect(grid.textContent).toContain('0.3 mV');
  expect(grid.textContent).toContain('B2:B4');
  expect(grid.textContent).toContain('20 A');
  expect(grid.textContent).toContain('0.8 mΩ');
});

it('shows the measured voltage as the basis of a drop limit and keeps the derived resistance separate',async()=>{
  const record={sample_id:'#1',pair:'P1',category:'CR',unit:'mΩ',quantity:'absolute',
    raw_value:'13.8',source_unit:'mV',value:'0.184',current_a:'75',current_source:'measured',
    source_cells:{value:'D6',current:'D2'}};
  const drop={...cr,preview:'≤13.8mV @75A',statistics:[{...power,quantity:'voltage_drop',unit:'mV',max:'13.8'}]};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...data,rows:[drop]}).mockResolvedValueOnce({records:[record]});
  open();
  await table();
  press('Review CR · Contact resistance!C4 · Lab.xlsx v1');
  expect(screen.getByRole('table',{name:'Appendix statistics'}).textContent).toContain('Voltage drop · mV');
  press('View readings · 1');
  const grid=await screen.findByRole('table',{name:'Measurements at Contact resistance!C4'});
  expect(within(grid).getByRole('columnheader',{name:'Voltage used'})).toBeTruthy();
  expect(within(grid).getByRole('columnheader',{name:'Derived R'})).toBeTruthy();
  expect(grid.textContent).toContain('13.8 mV');
  expect(grid.textContent).toContain('0.184 mΩ');
});

it('makes long calculated decimals readable and restores every digit without another request',async()=>{
  const value='9.043333333333333333333333333';
  const record={sample_id:'#1',pair:'S6',category:'Signal',unit:'mΩ',quantity:'delta',
    raw_value:'29.13',source_unit:'mΩ',value:'1.53',bulk_value:value,source_cells:{value:'D233',bulk:'B2:B4'}};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...data,rows:[{...llcr,count:1}]}).mockResolvedValueOnce({records:[record]});
  open();
  await table();
  press(review);
  press('View readings · 1');
  const grid=await screen.findByRole('table',{name:'Measurements at Power!B39'});
  expect(within(grid).getByTitle(value+' mΩ').textContent).toContain('…');
  fireEvent.click(screen.getByLabelText('Full precision'));
  expect(grid.textContent).toContain(value+' mΩ');
  expect(calls()).toHaveLength(2);
});

it('keeps source statistics separate from recomputed, displayed and missing values',async()=>{
  const comparison={...power,values:{max:'0.19811',stdev:'0.009004'},recorded:{max:'0.198123',stdev:'0.010'}};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...data,rows:[{...missing,statistics:[comparison]}]});
  open();
  await table();
  press('Review LLCR · Power!B10 · Lab.xlsx v1');
  const preview=screen.getByRole('table',{name:'Appendix statistics'});
  expect(preview.textContent).toContain('0.198');
  expect(preview.textContent).not.toContain('0.198123');
  fireEvent.click(screen.getByText('Compare workbook statistics'));
  const details=screen.getByRole('table',{name:'Workbook statistics'});
  expect(details.textContent).toContain('0.198123');
  expect(details.textContent).toContain('0.19811');
  expect(details.textContent).toContain('0.009004');
  expect(details.textContent).toContain('0.010');
  expect(details.textContent).toContain('—');
  expect(screen.queryByRole('button',{name:/Confirm/})).toBeNull();
  expect(calls()).toHaveLength(1);
});

const initialRef={...llcr,id:'source:initial',target_id:'t0',stage:'Initial',anchor:'B10',version:0};
const delta={...llcr,id:'source:delta',baseline_id:initialRef.id,version:0};
const pair={...data,rows:[delta,initialRef]};

it('offers the exact ΔR and initial pair together, never a hidden initial from step-only review',async()=>{
  vi.mocked(api.requestJson).mockResolvedValue(pair);
  open(true);
  await table();
  expect(screen.queryByRole('button',{name:/Confirm/})).toBeNull();
  expect(screen.queryByText('Ready · Pass')).toBeNull();
  expect(screen.getByText(/D · 2.*Power!B10.*All steps/)).toBeTruthy();
  choose('Measurement status','issues');
  expect(screen.getByText(/D · 2.*Power!B10.*All steps/)).toBeTruthy();
  choose('Measurement status','');
  choose('Step scope','all');
  press('Confirm 2 ready');
  await screen.findByText('Confirmation processed');
  expect(JSON.parse(calls()[1][1]?.body as string).selected.sort()).toEqual([delta.id,initialRef.id].sort());
});

it('can save a dependent ΔR review without confirming the hidden initial',async()=>{
  const reason='Contact assignments checked';
  const preview={...pair,rows:[{...delta,reason},initialRef]};
  vi.mocked(api.requestJson).mockResolvedValueOnce(pair).mockResolvedValue(preview);
  open(true);
  await table();
  press(review);
  choose('Reason',reason);
  await waitFor(()=>expect(screen.getByRole('button',{name:'Save for later'}).hasAttribute('disabled')).toBe(false));
  expect(screen.queryByRole('button',{name:/Confirm/})).toBeNull();
  press('Save for later');
  await screen.findByText('Review saved');
  expect(calls()[2][0]).toMatch(/\/import\/review$/);
  expect(JSON.parse(calls()[2][1]?.body as string)).toMatchObject({selected:[],rows:[{id:delta.id,reason,allocation:1}]});
});

it.each([
  ['failed',{status:'fail',suggested:'fail'}],
  ['retested',{retest:true}],
])('requires a separately signed %s initial and keeps unrelated measurements available',async(_,patch)=>{
  vi.mocked(api.requestJson).mockResolvedValue({...pair,rows:[delta,{...initialRef,...patch},cr]});
  open();
  await table();
  expect(screen.getByText(/D · 2.*Power!B10.*first/i)).toBeTruthy();
  expect(screen.queryByRole('button',{name:'Confirm 2 ready'})).toBeNull();
  press('Confirm 1 ready');
  await screen.findByText('Confirmation processed');
  expect(JSON.parse(calls()[1][1]?.body as string).selected).toEqual([cr.id]);
});

it.each([
  ['Fail',{status:'fail',suggested:'fail'}],
  ['retest',{retest:true}],
])('cannot confirm a ΔR %s by itself until the exact initial is signed',async(label,patch)=>{
  const result={...delta,...patch,reason:'Individual review'};
  const another={...initialRef,id:'another:initial',status:'confirmed'};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...pair,rows:[result,initialRef,another]})
    .mockResolvedValue({...pair,rows:[result,{...initialRef,status:'confirmed'}]});
  open();
  await table();
  press(review);
  expect(screen.queryByRole('button',{name:'Confirm '+label+' · D · 10(b)'})).toBeNull();
  expect(screen.getByText(/D · 2.*Power!B10.*first/i)).toBeTruthy();
  press('Confirm 1 ready');
  await screen.findByText('Confirmation processed');
  expect(JSON.parse(calls()[1][1]?.body as string).selected).toEqual([initialRef.id]);
  press('Confirm '+label+' · D · 10(b)');
  await waitFor(()=>expect(calls()).toHaveLength(3));
  expect(JSON.parse(calls()[2][1]?.body as string).selected).toEqual([delta.id]);
});

it('retains an unchanged ΔR review if its initial is skipped concurrently, without retrying confirmation',async()=>{
  const reason='Later stage allocation evidence';
  const edited={...delta,reason,allocation:2};
  const checked={...pair,rows:[edited,initialRef]};
  const failed={...initialRef,status:'review',version:1};
  const skipped=[initialRef.id+' · Changed during review.',delta.id+' · Confirm the initial measurements first or together.'];
  vi.mocked(api.requestJson).mockResolvedValueOnce(pair).mockResolvedValueOnce(checked)
    .mockResolvedValueOnce(checked).mockResolvedValueOnce({...pair,rows:[delta,failed],skipped})
    .mockResolvedValue({...pair,rows:[{...edited,status:'review'},failed]});
  open();
  await table();
  press(review);
  choose('Reason',reason);
  await waitFor(()=>expect(calls()).toHaveLength(2));
  choose('Sample allocation','2');
  await waitFor(()=>expect(screen.getByRole('button',{name:'Confirm 2 ready'}).hasAttribute('disabled')).toBe(false));
  press('Confirm 2 ready');
  await screen.findByText(/2 skipped/);
  expect((screen.getByLabelText('Reason') as HTMLInputElement).value).toBe(reason);
  expect((screen.getByLabelText('Sample allocation') as HTMLSelectElement).value).toBe('2');
  await waitFor(()=>expect(calls()).toHaveLength(5));
  expect(calls()[4][0]).toMatch(/\/import\/preview$/);
  expect(calls().filter(([url])=>String(url).endsWith('/confirm'))).toHaveLength(1);
});

it('does not replay a skipped edit into a newer ΔR revision',async()=>{
  const reason='Original assignment';
  const updated={...delta,reason:'Newer review',version:1};
  vi.mocked(api.requestJson).mockResolvedValueOnce(pair)
    .mockResolvedValueOnce({...pair,rows:[{...delta,reason},initialRef]})
    .mockResolvedValueOnce({...pair,rows:[updated,initialRef],skipped:[delta.id+' · Changed during review.']});
  open();
  await table();
  press(review);
  choose('Reason',reason);
  await waitFor(()=>expect(screen.getByRole('button',{name:'Confirm 2 ready'}).hasAttribute('disabled')).toBe(false));
  press('Confirm 2 ready');
  await screen.findByText(/Previous input · Original assignment/);
  expect((screen.getByLabelText('Reason') as HTMLInputElement).value).toBe(updated.reason);
  expect(screen.getByRole('button',{name:'Save for later'}).hasAttribute('disabled')).toBe(true);
});
