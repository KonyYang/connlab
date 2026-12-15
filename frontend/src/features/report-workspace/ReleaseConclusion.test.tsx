import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { ReportAuthoringState } from '../../api/reportAuthoring';
import { getReportChapters, previewConclusion, saveWordChapter, type ReportChapter } from '../../api/reportChapters';
import { ReleaseConclusion } from './ReleaseConclusion';

vi.mock('../../api/reportChapters',()=>({getReportChapters:vi.fn(),previewConclusion:vi.fn(),saveWordChapter:vi.fn()}));
afterEach(()=>{cleanup();vi.clearAllMocks();});
const target={group_id:'group-a',row_id:'rise',step_token:'3'};
const row={...target,group_label:'A',test_item:'Temperature rise',status:'ready' as const,
  reasons:[],result_ids:['actual'],applied_result_ids:['actual'],usable_result_ids:['actual']};
const state={revision:7,sources:[
  {source_id:'old',file_name:'History.docx',role:'layout_reference'},
  {source_id:'record',file_name:'Conditions.pdf',role:'evidence'}],
  results:[{kind:'temperature',result_id:'actual',target:row,data:{sheet_name:'Sheet A',sample_ids:['A1']}},
    {kind:'temperature',result_id:'other',target:row,data:{sheet_name:'Sheet B',sample_ids:['B1']}}],
} as unknown as ReportAuthoringState;
const coverage={rows:[row],matrix_id:'m',has_confirmed_matrix:true,complete:true,counts:{ready:1},pending_mappings:[]};
const wording={origin:'manual' as const,scenario:'custom',scope:[target],values:{},templates:[],coverage};
const text='The results are in Section 6.';
const paragraph=(value:string)=>({id:'p',kind:'paragraph' as const,editable:true,text:value});

async function show(overrides:Partial<ReportChapter>={}) {
  const chapter={id:'c2',number:2,title:'Conclusions',blocks:[paragraph(text)],wording,...overrides};
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'copy',revision:7,chapters:[chapter]});
  const results=vi.fn();
  render(<ReleaseConclusion projectId="p" state={state} outputId="copy" steps={[target]} reviewRequired
    disabled={false} interim={false} confirm={save=>void save?.()} viewResults={results}/>);
  await screen.findByRole('button',{name:'Confirm conclusion'});
  return results;
}
const change=(name:string,value:string)=>fireEvent.change(screen.getByLabelText(name),{target:{value}});
const submit=()=>fireEvent.click(screen.getByRole('button',{name:'Confirm conclusion'}));

it('reviews missing evidence at release with a link to Section 6, without attesting or rewriting Word',async()=>{
  const missing={...row,status:'missing' as const,result_ids:[],applied_result_ids:[],usable_result_ids:[]};
  const results=await show({wording:{...wording,coverage:{...coverage,complete:false,rows:[missing]}}});
  expect(screen.getByText(/awaiting results/).textContent).toContain('A / 3');
  fireEvent.click(screen.getByRole('button',{name:'View results'}));
  expect(results).toHaveBeenCalledOnce();
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('locates an adopted failure even when there is stale evidence and keeps exception notes editable',async()=>{
  const evidence=[{result_id:'actual',component:'test',source:'Sheet A',locator:'1',outcome:'fail',status:'applied' as const,reason:''}];
  await show({wording:{...wording,draft_stale:true,coverage:{...coverage,rows:[{...row,evidence}]}}});
  expect(screen.getByText(/failed step/).textContent).toContain('A / 3');
  expect(screen.getByText(/Evidence changed/)).toBeTruthy();
  fireEvent.click(screen.getByText('Supporting source reports'));
  change('Evidence scope and exceptions','Verified A / 3');
  submit();
  expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',[],{scope:[target],source_ids:[],note:'Verified A / 3'});
});

it('checks the saved measurement against the selected applied result and clears sample attestation on source change',async()=>{
  const sentence='After salt spray, the maximum temperature rise was ≤18.60 °C at 320 A and airflow below 0.50 m/s.';
  const choices={...row,result_ids:['actual','other'],usable_result_ids:['actual','other'],applied_result_ids:['actual','other']};
  vi.mocked(previewConclusion).mockResolvedValue({text:sentence,wording:{...wording,
    values:{max_rise:'18.60 °C',current:'320 A',ambient:'50 °C',confirmed_scope:'Group A / Step 3 · samples A1'}}});
  await show({blocks:[paragraph(sentence)],wording:{...wording,coverage:{...coverage,rows:[choices]}}});
  fireEvent.click(screen.getByText('Supporting source reports'));
  change('Conclusion type','measurement');
  expect(screen.getByLabelText('Applied temperature result')).toHaveProperty('value','');
  change('Applied temperature result','actual');
  await screen.findByText(/Group A \/ Step 3 · samples A1/);
  expect(previewConclusion).toHaveBeenCalledWith('p','copy',7,[target],{kind:'measurement',result_id:'actual'});
  expect(screen.getByLabelText('Recorded rise relation')).toHaveProperty('value','≤');
  expect(screen.getByLabelText('Confirmed airflow strictly below')).toHaveProperty('value','0.50 m/s');
  expect(screen.getByLabelText('Completed preconditioning')).toHaveProperty('value','salt spray');
  expect(screen.queryByText('History.docx')).toBeNull();
  change('Supporting record','record');
  change('Location in supporting record','Page 4');
  const received=screen.getByRole('checkbox',{name:/Received after treatment · A1/});
  fireEvent.click(received);
  change('Location in supporting record','Page 5');
  expect(received).toHaveProperty('checked',false);
  fireEvent.click(received);
  submit();
  expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',[],{scope:[target],source_ids:['record'],note:'',
    details:expect.objectContaining({kind:'measurement',result_id:'actual',rise_relation:'≤',airflow_limit:'0.50 m/s',
      preconditioning:'salt spray',locator:'Page 5',sample_ids:['A1'],received_samples_confirmed:true})});
});

it('reuses the saved Interim cutoff only for a deliberate Interim review',async()=>{
  await show({blocks:[paragraph('As of 2026-12-13, testing was in progress.')]});
  fireEvent.click(screen.getByText('Supporting source reports'));
  expect(screen.getByLabelText('Conclusion type')).toHaveProperty('value','');
  change('Conclusion type','interim');
  expect(screen.getByLabelText('Cut-off date')).toHaveProperty('value','2026-12-13');
  submit();
  expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',[],{scope:[target],source_ids:[],note:'',
    details:{kind:'interim',cutoff_date:'2026-12-13'}});
});

it('suggests the saved retest scope and change but never the record or locator',async()=>{
  await show({blocks:[paragraph('The results for Group A after terminal replacement are presented in Section 6.')]});
  fireEvent.click(screen.getByText('Supporting source reports'));
  change('Conclusion type','retest');
  expect(screen.getByLabelText('Retest scope')).toHaveProperty('value','Group A');
  expect(screen.getByLabelText('Change before retest')).toHaveProperty('value','terminal replacement');
  expect(screen.getByLabelText('Supporting record')).toHaveProperty('value','');
  expect(screen.getByLabelText('Location in supporting record')).toHaveProperty('value','');
  expect(saveWordChapter).not.toHaveBeenCalled();
});

it('reuses a stored same-scope condition and cites its source without repeating the entry',async()=>{
  const details={kind:'measurement' as const,result_id:'actual',source_id:'record',locator:'Sheet A',airflow_limit:'0.50 m/s'};
  await show({wording:{...wording,details}});
  submit();
  expect(previewConclusion).not.toHaveBeenCalled();
  expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',[],{scope:[target],source_ids:['record'],note:'',details});
});

it('keeps a stale source and its receipt confirmation out of a new release',async()=>{
  const details={kind:'measurement' as const,result_id:'actual',source_id:'record',locator:'Sheet A',
    received_samples_confirmed:true,preconditioning:'salt spray'};
  await show({wording:{...wording,details,draft_stale:true}});
  submit();
  expect(previewConclusion).not.toHaveBeenCalled();
  expect(saveWordChapter).toHaveBeenCalledWith('p','copy',7,'c2',[],{scope:[target],source_ids:[],note:''});
});

it('refuses to confirm a saved chapter from a different revision',async()=>{
  vi.mocked(getReportChapters).mockResolvedValue({output_id:'copy',revision:8,chapters:[
    {id:'c2',number:2,title:'Conclusions',blocks:[paragraph(text)],wording}]});
  render(<ReleaseConclusion projectId="p" state={state} outputId="copy" steps={[target]} reviewRequired
    disabled={false} interim={false} confirm={save=>void save?.()}/>);
  await screen.findByRole('alert');
  expect(screen.queryByRole('button',{name:'Confirm conclusion'})).toBeNull();
  expect(saveWordChapter).not.toHaveBeenCalled();
});
