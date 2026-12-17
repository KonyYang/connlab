import {cleanup,fireEvent,render,screen,waitFor,within} from '@testing-library/react';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import * as api from '../../api/client';
import {MeasurementImport} from './MeasurementImport';

vi.mock('../../currentUser',()=>({useCurrentProfile:()=>({profile:{display_name:'QA'},loaded:true,busy:false,error:null}),refreshCurrentProfile:vi.fn()}));
const step={projectId:'P',matrix:'M',group:'d',row:'r',token:'10(b)'};
const empty={project_id:'P',matrix_id:'M',token:'v1',leader:'QA',targets:[],rows:[],sources:[],available:[],warnings:[],skipped:[],saved:0};
const open=(stepOnly=false)=>render(<MeasurementImport project="P" matrix="M" step={step} stepOnly={stepOnly}
  close={vi.fn()} snapshot={vi.fn()} disabled={false}/>);
const button=(name:string)=>screen.getByRole('button',{name}) as HTMLButtonElement;
const press=(name:string)=>fireEvent.click(button(name));
const choose=(name:string,value:string)=>fireEvent.change(screen.getByLabelText(name),{target:{value}});
const calls=()=>vi.mocked(api.requestJson).mock.calls;
const body=(index:number)=>JSON.parse(calls()[index][1]?.body as string);
beforeEach(()=>{vi.spyOn(api,'requestJson').mockResolvedValue(empty);});
afterEach(()=>{cleanup();vi.restoreAllMocks();});

it('retains uploaded readings, Tools Summary, a project PDF and an existing mechanical source in one import',async()=>{
  const inventory={root_token:'folder',items:[{relative_path:'test/curves.PDF',status:'candidate',name:'curves.PDF',file_token:'file'}],warnings:[]};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...empty,available:[{source_id:'prior',file_name:'old.pdf',role:'mechanical'}]})
    .mockResolvedValueOnce(inventory);
  open();
  const input=await screen.findByLabelText('Measurement workbooks');
  expect(input.getAttribute('accept')).toContain('.pdf');
  fireEvent.change(input,{target:{files:['Tools Summary.xlsx','curve.pdf'].map(name=>new File(['data'],name))}});
  press('Scan project folder');
  fireEvent.click(await screen.findByLabelText('test/curves.PDF'));
  fireEvent.click(screen.getByText(/Existing report sources/));
  fireEvent.click(screen.getByLabelText(/old.pdf/));
  press('Import 4 files');
  await screen.findByText('Import checked');
  const selection=calls()[2][1]?.body as FormData;
  expect(selection.getAll('files').map(f=>(f as File).name)).toEqual(['Tools Summary.xlsx','curve.pdf']);
  expect(JSON.parse(selection.get('selection') as string)).toEqual({source_ids:['prior'],root_token:'folder',
    items:[{relative_path:'test/curves.PDF',file_token:'file'}]});
});

const targets=['10','10(b)','12'].map((token,i)=>({
  id:'t'+i,group_id:'d',group_label:'D',row_id:'r',step_token:token,test_item:'Mating and withdrawal force',
  condition:'Button pressed',samples:'2',requirement:'Mating ≤ 35 N, withdrawal ≥ 5 N',description:i?'Final':'Initial',
}));
const mating={direction:'mating',unit:'N',count:2,min:'18.110',max:'34.9997',average:'26.55485',stdev:'11.943',
  limit:'35',comparison:'<=',outcome:'pass',locator:'MF!C5'};
const withdrawal={...mating,direction:'unmating',min:'5.0021',max:'6.01',average:'5.50605',stdev:'0.713',
  limit:'5',comparison:'>=',locator:'MF!D4'};
const force={id:'mf',source_id:'s',metric:'force',kind:'mating',sheet_name:'MF',anchor:'A3',target_id:'t1',group:'D',
  stage:'Final',condition:'Button pressed',directions:['mating','unmating'],count:4,sample_ids:['#1','#2'],choices:['t0','t1'],
  reason:'',issues:[],notes:[],observation:'',verify_scope:false,excluded:false,suggested:'pass',status:'ready',
  summary:'Mating 34.9997 N · Withdrawal 5.0021 N',preview:'Mating force: 35.0 N max.\nWithdrawal force: 5.0 N min.',
  force_summary:[mating,withdrawal]};
const data={...empty,token:'v2',targets,rows:[force],
  sources:[{id:'s',name:'Summary.xlsx',sha256:'hash',aliases:[],warnings:[],version:1,current:true}]};
const review='Review Force · MF!A3 · Summary.xlsx v1';
const results=()=>screen.findByRole('table',{name:'Measurement review table'});

it('reviews exact directions and conditions on demand, and confirms just the visible normal force step',async()=>{
  const conflict={...force,id:'other',anchor:'A23',target_id:'t0',stage:'Initial',condition:'Button released',status:'review',
    suggested:'pending',issues:['Button conditions conflict.','Competing measurements.']};
  const electrical={...force,id:'ir',anchor:'C23',metric:'ir',target_id:'t2',summary:'100 MΩ'};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...data,rows:[force,conflict,electrical]});
  open(true);
  const table=await results();
  expect(within(table).getAllByRole('columnheader')).toHaveLength(6);
  expect(table.textContent).toContain('Mating / Withdrawal');
  expect(table.textContent).toContain('Button pressed');
  expect(table.textContent).not.toContain('Button released');
  choose('Step scope','all');
  choose('Measurement test','force');
  expect(table.querySelector('tbody tr')?.textContent).toContain('Button conditions conflict.');
  expect(table.textContent).not.toContain('100 MΩ');
  press(review);
  const stats=screen.getByRole('table',{name:'Force statistics'});
  const rows=stats.querySelectorAll('tbody > tr');
  expect(rows).toHaveLength(2);
  expect(rows[0].textContent).toContain('34.9997');
  expect(rows[0].textContent).toContain('≤ 35 N');
  expect(rows[1].textContent).toContain('≥ 5 N');
  expect(rows[1].textContent).toContain('MF!D4');
  expect(within(stats).getAllByText('Pass')).toHaveLength(2);
  expect(screen.getByText(/Mating force: 35.0 N max./).textContent).toBe(force.preview);
  expect(calls()).toHaveLength(1);
  press('Confirm 1 ready');
  await screen.findByText('Confirmation processed');
  expect(body(1)).toMatchObject({selected:['mf'],rows:[],leader:'QA',token:'v2'});
});

it('keeps both components visible without repeating the same name or instruction, with full statistics on demand',async()=>{
  const note='Verify the applied test speed against the Matrix.';
  const average='29.65083333333333333333333333';
  const stdev='2.005149710699637654292818884';
  const merged={...force,component_sources:['Summary.xlsx','Summary.xlsx'],notes:[note,note],
    force_summary:[{...mating,average,stdev,max:'34.99999999'}]};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...data,rows:[merged]});
  open();
  await results();
  press(review);
  expect(screen.getByText(/Component sources/).textContent).toBe('Component sources · Summary.xlsx × 2');
  expect(screen.getAllByText(note)).toHaveLength(1);
  const stats=within(screen.getByRole('table',{name:'Force statistics'}));
  expect(stats.getByText('34.99999999')).toBeTruthy();
  expect(stats.getByText('≈29.6508')).toBeTruthy();
  const compact=stats.getByText('≈2.00515');
  fireEvent.click(compact);
  expect(compact.closest('details')?.open).toBe(true);
  expect(stats.getByText(stdev)).toBeTruthy();
  expect(calls()).toHaveLength(1);
});

it('keeps each curve as text and binds explicit signed withdrawal and button choices to one target',async()=>{
  const input={...force,needs_magnitude:true,needs_button:true,curves:['1.20','1.21'],sample_ids:[],
    condition:'',preview:'',status:'review',suggested:'pending',issues:['Check signed withdrawal readings.']};
  const edits={magnitude:true,button:'pressed',sample_map:{'1.20':'#2','1.21':'#3'}};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...data,rows:[input]})
    .mockResolvedValueOnce({...data,token:'v3',rows:[{...force,...edits,curves:input.curves,needs_magnitude:true,needs_button:true}]})
    .mockRejectedValueOnce(new Error('Source has changed'));
  open();
  await results();
  press(review);
  const magnitude=screen.getByLabelText('Use magnitude for negative withdrawal readings') as HTMLInputElement;
  expect(magnitude.checked).toBe(false);
  expect(screen.queryByRole('button',{name:/Confirm \d+ ready/})).toBeNull();
  choose('SN for curve 1.20','#2');
  choose('SN for curve 1.21','#3');
  choose('Button state','pressed');
  fireEvent.click(magnitude);
  await screen.findByRole('button',{name:'Confirm 1 ready'});
  expect(body(1).rows).toEqual([expect.objectContaining({id:'mf',target_id:'t1',...edits})]);
  expect(screen.getByRole('table',{name:'Force statistics'})).toBeTruthy();
  choose('Map to','t0');
  expect(screen.queryByRole('table',{name:'Force statistics'})).toBeNull();
  await screen.findByText('Source has changed');
  expect(body(2).rows[0]).toMatchObject({target_id:'t0',magnitude:false,button:'',sample_map:{},verify_scope:false});
  expect(screen.queryByText('Ready · Pass')).toBeNull();
  expect(button('Save for later').disabled).toBe(true);
});

it('keeps instrument field, end assignment, reason and actual hold together and recovers skipped input',async()=>{
  const pair={...force,kind:'retention',directions:['retention','hold'],component_sources:['peak.pdf','hold.pdf'],
    status:'review',suggested:'pending',needs_assignment:true,needs_hold_field:true,needs_force_observation:true,
    force_summary:[],summary:'',preview:'',issues:['Verify both ends.']};
  const checked={part_assignment:'peak_board',hold_field:'end1',force_observation:'Held for 6 s, no damage',reason:'Fixture log checked'};
  const pending={...data,rows:[pair]};
  vi.mocked(api.requestJson).mockResolvedValueOnce(pending)
    .mockResolvedValueOnce({...pending,token:'v3',rows:[{...pair,...checked,status:'ready',suggested:'pass'}]})
    .mockResolvedValueOnce({...pending,skipped:['mf · Evidence changed']});
  open();
  await results();
  press(review);
  expect(screen.getByText(/peak.pdf.*hold.pdf/)).toBeTruthy();
  expect(screen.queryByLabelText('Button state')).toBeNull();
  expect(screen.queryByLabelText('DWV observation')).toBeNull();
  choose('Peak / hold ends','peak_board');
  choose('Hold reading','end1');
  choose('Actual observation',checked.force_observation);
  choose('Reason',checked.reason);
  await screen.findByRole('button',{name:'Confirm 1 ready'});
  expect(body(1).rows[0]).toMatchObject({...checked,observation:''});
  press('Confirm 1 ready');
  await screen.findByText(/Skipped .*Evidence changed/);
  expect(body(2)).toMatchObject({token:'v3',selected:['mf'],rows:body(1).rows});
  const skipped=screen.getByText(/Skipped .*Evidence changed/).textContent;
  expect(skipped).toContain('FEnd section 1');
  expect(skipped).toContain('Board peak');
  expect(skipped).toContain('Held for 6 s, no damage');
});

it('asks for actual polarisation and electrical observations independently, never using a group DWV shortcut',async()=>{
  const polar={...force,kind:'polarisation',directions:['polarisation'],needs_observation:true,can_declare:true,
    needs_force_observation:true,status:'review',suggested:'pending',preview:'',force_summary:[],summary:''};
  const recorded={observation:'no_breakdown',force_observation:'100 N for 6 s, 1500 VDC, no engagement with different codes'};
  const mixed={...data,rows:[polar,{...force,metric:'ir',id:'second',target_id:'t0',needs_scope:true,can_verify:true}]};
  vi.mocked(api.requestJson).mockResolvedValueOnce(mixed).mockResolvedValueOnce(mixed)
    .mockResolvedValueOnce({...data,rows:[{...polar,...recorded,needs_observation:false,status:'ready',suggested:'pass'}]});
  open();
  await results();
  expect(screen.queryByRole('button',{name:/DWV · No breakdown/})).toBeNull();
  press('Verified sample coverage and test conditions · 1');
  await waitFor(()=>expect(button('Save for later').disabled).toBe(false));
  expect(body(1).rows[0]).toEqual({id:'second',target_id:'t0',verify_scope:true,allocation:0,specimens:[],
    excluded:false,observation:'',reason:''});
  press(review);
  const observation=screen.getByLabelText('Actual observation') as HTMLInputElement;
  expect(observation.value).toBe('');
  expect(observation.placeholder).toMatch(/voltage.*engagement/i);
  expect((screen.getByLabelText('DWV observation') as HTMLSelectElement).value).toBe('');
  expect(screen.getByRole('option',{name:'No breakdown / flashover / arc-over'})).toBeTruthy();
  choose('Actual observation',recorded.force_observation);
  choose('DWV observation','no_breakdown');
  await waitFor(()=>expect(button('Save for later').disabled).toBe(false));
  expect(body(2).rows[1]).toMatchObject({id:'mf',...recorded});
  expect((screen.getByLabelText('DWV observation') as HTMLSelectElement).value).toBe('no_breakdown');
});

it('pages original signed values on demand, locates omissions and violations and finds an exact specimen and part',async()=>{
  const records=Array.from({length:68},(_,i)=>({
    direction:i%2?'unmating':'mating',sample_id:'#'+(i+1),curve:i===67?'1.20':String(i+1),colour:i===67?'Orange':'Black',
    part:i===67?'Receptacle':'Header',position:'P'+i,sheet_name:'Records',source_cells:{value:'C'+(11+i)},
    raw_value:i===67?'-4.99994':i===0?'':i%2?'-6.100':'31.00',
    value:i===67?'-4.99994':i===0?null:i%2?'-6.100':'31.00',unit:'N',missing:!i,
  }));
  const problem={...force,count:68,magnitude:true,issues:['Check missing values.'],status:'review',suggested:'pending',
    force_violations:['Records!C78'],limit_warning:'Outside withdrawal limit at C78',
    force_summary:[mating,{...withdrawal,outcome:'fail',limit:'5',min:'4.99994',locator:'Records!C78'}]};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...data,rows:[problem]}).mockResolvedValueOnce({records});
  open();
  await results();
  press(review);
  expect(screen.getByText('Outside withdrawal limit at C78')).toBeTruthy();
  expect(within(screen.getByRole('table',{name:'Force statistics'})).getByText('Fail')).toBeTruthy();
  expect(screen.queryByRole('button',{name:/Confirm/})).toBeNull();
  expect(calls()).toHaveLength(1);
  press('View readings · 68');
  const raw=await screen.findByRole('table',{name:'Measurements at MF!A3'});
  expect(raw.querySelectorAll('tbody > tr').length).toBeLessThan(68);
  expect(raw.textContent).toContain('Missing');
  press('Next readings');
  fireEvent.click(screen.getByLabelText('Exceptions only'));
  expect(raw.querySelectorAll('tbody > tr')).toHaveLength(2);
  choose('Reading direction','unmating');
  expect(raw.textContent).toContain('Outside limit');
  expect(raw.textContent).toContain('Records!C78');
  expect(raw.textContent).toContain('-4.99994 N');
  expect(raw.textContent).toContain('Receptacle');
  expect(raw.textContent).toContain('P67');
  fireEvent.click(screen.getByLabelText('Exceptions only'));
  choose('Find readings','Orange');
  expect(raw.querySelectorAll('tbody > tr')).toHaveLength(1);
  expect(raw.textContent).toContain('#68');
  expect(raw.textContent).toContain('1.20');
  press('Hide readings · 68');
  press('View readings · 68');
  expect(calls()).toHaveLength(2);
});

it('shows both instrument candidates, then marks the chosen PDF field and its exact out-of-limit location',async()=>{
  const hold={...force,kind:'hold',directions:['hold'],needs_hold_field:true,curves:['1.20'],sample_map:{'1.20':'#2'},
    count:1,issues:['Choose a field.'],status:'review',suggested:'pending',force_summary:[{...mating,direction:'hold'}],
    preview:'Provisional hold value',summary:'Provisional hold value'};
  const record={direction:'hold',sample_id:'',curve:'1.20',colour:'Orange',part:'Cable',unit:'N',sheet_name:'PDF · p2',
    source_name:'hold.pdf',displacement:'2.034',raw_value:'241.002',value:'241.002',end:'241.002',end1:'239.991',
    source_cells:{value:'Curve 1.20 / FEnd section',end:'Curve 1.20 / FEnd section',end1:'Curve 1.20 / FEnd section 1'}};
  const failed={...hold,issues:[],hold_field:'end1',suggested:'fail',status:'fail',
    force_violations:['PDF · p2!Curve 1.20 / FEnd section 1']};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...data,rows:[hold]}).mockResolvedValueOnce({records:[record]})
    .mockResolvedValueOnce({...data,rows:[failed]});
  open();
  await results();
  press(review);
  expect(screen.queryByText('Provisional hold value')).toBeNull();
  expect(screen.queryByRole('table',{name:'Force statistics'})).toBeNull();
  press('View readings · 1');
  const raw=await screen.findByRole('table',{name:'Measurements at MF!A3'});
  expect(raw.textContent).toContain('241.002 N');
  expect(raw.textContent).toContain('239.991 N');
  expect(raw.textContent).toContain('hold.pdf');
  expect(raw.textContent).toContain('2.034 mm');
  expect(raw.textContent).toContain('Assigned SN');
  expect(raw.textContent).not.toContain('Selected');
  choose('Hold reading','end1');
  await within(raw).findByText('Outside limit');
  expect(raw.textContent).toContain('PDF · p2!Curve 1.20 / FEnd section 1');
  expect(raw.textContent).toContain('Selected · FEnd section 1');
  expect(button('Confirm Fail · D · 10(b)').disabled).toBe(true);
  expect(body(2).rows[0]).toMatchObject({id:'mf',hold_field:'end1',sample_map:{'1.20':'#2'}});
});

it('drops an opened reading set when the same primary block gains a new component source',async()=>{
  const previous={...data,rows:[{...force,source_fingerprint:'initial'}]};
  const current={...data,token:'v3',rows:[{...force,source_fingerprint:'paired',component_sources:['Summary.xlsx','withdraw.pdf']}]};
  const record={sample_id:'#1',direction:'mating',sheet_name:'MF',unit:'N',raw_value:'31.17',value:'31.17',source_cells:{value:'D3'}};
  vi.mocked(api.requestJson).mockResolvedValueOnce(previous)
    .mockResolvedValueOnce({source_fingerprint:'initial',records:[record]})
    .mockResolvedValueOnce(current)
    .mockResolvedValueOnce({source_fingerprint:'other',records:[record]});
  open();
  await results();
  press(review);
  press('View readings · 4');
  await screen.findByText('31.17 N');
  fireEvent.change(screen.getByLabelText('Measurement workbooks'),{target:{files:[new File(['data'],'withdraw.pdf')]}});
  press('Import 1 file');
  await screen.findByText(/Component sources .*withdraw.pdf/);
  expect(screen.queryByText('31.17 N')).toBeNull();
  press('View readings · 4');
  await screen.findByText(/Sources changed.*Reload/);
  expect(screen.queryByText('31.17 N')).toBeNull();
  expect(button('Confirm 1 ready').disabled).toBe(true);
});

it('keeps two in-limit Group 1 Final sources in review while confirming a separate contact step on its own',async()=>{
  const final={...force,status:'review',group:'1',suggested:'pending',issues:['Competing measurements.'],
    sheet_name:'Group1 MF_UMF',summary:'Mating force ≤47.3 N\nWithdraw force ≥30.8 N'};
  const other={...final,id:'alternative',sheet_name:'Sheet1',summary:'Mating force ≤77.5 N\nWithdraw force ≥50.1 N'};
  const contact={...force,id:'contacts',target_id:'t2',sheet_name:'Signal contact',kind:'retention',directions:['retention'],
    summary:'Signal contact on PCB ≥24.7 N\nPower contact ≥234.1 N',preview:'Contact retention result',
    force_summary:[{...withdrawal,direction:'Signal contact on PCB',locator:'Signal contact!I10'},
      {...withdrawal,direction:'Power contact',limit:'80',locator:'Power Contact!G9'}]};
  const group=targets.map(t=>({...t,group_label:'1',requirement:'MF ≤ 100 N, UMF ≥ 20 N'}));
  group[2]={...group[2],group_label:'9',test_item:'Contact retention',requirement:'Signal PCB ≥ 5 N, Power ≥ 80 N'};
  vi.mocked(api.requestJson).mockResolvedValueOnce({...data,targets:group,rows:[contact,final,other]});
  open();
  const grid=await results();
  expect(within(grid).getAllByText('Competing measurements.')).toHaveLength(2);
  expect(grid.textContent).toContain('47.3 N');
  expect(grid.textContent).toContain('77.5 N');
  choose('Measurement group','1');
  expect(screen.queryByRole('button',{name:/Confirm/})).toBeNull();
  choose('Measurement group','9');
  press('Review Force · Signal contact!A3 · Summary.xlsx v1');
  const stats=screen.getByRole('table',{name:'Force statistics'});
  expect(within(stats).getByText('Signal contact on PCB')).toBeTruthy();
  expect(within(stats).getByText('Power contact')).toBeTruthy();
  choose('Measurement group','');
  press('Confirm 1 ready');
  await screen.findByText('Confirmation processed');
  expect(body(1).selected).toEqual(['contacts']);
});
