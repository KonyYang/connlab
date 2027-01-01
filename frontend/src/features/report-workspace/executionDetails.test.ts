import '../../api/runtime.testHelpers';
import {afterEach,beforeEach,expect,it,vi} from 'vitest';
import {ApiRequestError} from '../../api/client';
import {getWorksheetDrafts,saveWorksheetDetails,saveWorksheetDraft,type DetailWrite,
  type ExecutionDetail,type WorksheetDraft} from '../../api/resultsWorksheet';
import {inputOnly,newDetail,parseDetailRows,suggestedAdoption,withSavedReadings} from './executionDetails';
import {rowKey,WorksheetEdits} from './worksheetEdits';

vi.mock('../../api/resultsWorksheet',()=>({saveWorksheetDetails:vi.fn(),saveWorksheetDraft:vi.fn(),getWorksheetDrafts:vi.fn()}));
const step={row_id:'rise',token:'3',test:'Temperature rise (Post MFG)',description:'Read at 75 A',requirement:'≤30 °C',qualitative:false};
const initial:WorksheetDraft={group_id:'g7',row_id:'rise',step_token:'3',current_execution:true,result:'≤12.6 °C @ 75 A',
  comment:'Pass',observation:'',version:3,basis:'none',base_result:'',base_comment:'',decision:null};
const key=rowKey(initial);
const data={project_id:'p',matrix_id:'m',editable:true,reason:'',current_execution:true,plan_editable:true};
function store(row:WorksheetDraft,access:{plan_editable:boolean;details_editable?:boolean}=data) {
  const edits=new WorksheetEdits({...data,...access,rows:[row]},true);
  edits.subscribe(()=>{});
  return edits;
}
const saved=(request:DetailWrite):WorksheetDraft=>({...initial,result:'',comment:'',version:request.expected_version+1,
  execution_details:request.execution_details.map(row=>row.detail_id===request.adopt_into?
    {...row,result:initial.result,comment:initial.comment,outcome:'pass',done:true}:row)});
let rows:ExecutionDetail[];
beforeEach(()=>{
  vi.resetAllMocks();vi.useFakeTimers();sessionStorage.clear();
  rows=parseDetailRows('MFG\tNo damage\t96 h unmated\r\nTemperature rise\t≤30 °C\r\nVoltage Drop Profiling\tRecord data');
  vi.mocked(saveWorksheetDetails).mockImplementation(async(_,request)=>saved(request));
});
afterEach(()=>{vi.useRealTimers();sessionStorage.clear();});

it.each([{plan_editable:undefined},{plan_editable:false},{details_editable:false},
  {details_editable:true,editable:false},{details_editable:true,current_execution:false}])(
  'does not start a detail write without confirmed access (%j)',async access=>{
  const edits=new WorksheetEdits({...data,...access,rows:[initial]},true,12);
  expect(edits.changeDetails(initial,12,rows,{apply:true})).toBe(false);
  await vi.advanceTimersByTimeAsync(500);
  expect(saveWorksheetDetails).not.toHaveBeenCalled();
  expect(edits.snapshot.get(key)?.saved?.result).toBe(initial.result);
  edits.stop();
});

it('requires a new worksheet check when another window changes plan or detail access',()=>{
  const base={...data,merge_token:'same',details_editable:true,rows:[initial]};
  const edits=new WorksheetEdits(base,true);
  expect(edits.refreshRows(base)).toBe(true);
  expect(edits.refreshRows({...base,details_editable:false})).toBe(false);
  expect(edits.refreshRows({...base,plan_editable:false})).toBe(false);
  edits.stop();
});

it('keeps locally inserted rows alongside newer readings only for the exact unchanged structure',()=>{
  const base={...initial,step_id:'p',execution_scope_id:'scope',execution_details:rows};
  const extra=newDetail({test:'Visual Examination',description:'Final housing check'});
  const mine=[rows[0],extra,...rows.slice(1)];
  const latest={...base,version:4,execution_details:[rows[0],{...rows[1],result:'13.1°C',done:true},rows[2]]};
  expect(withSavedReadings(base,mine,latest)?.map(r=>[r.detail_id,r.result])).toEqual([
    [rows[0].detail_id,''],[extra.detail_id,''],[rows[1].detail_id,'13.1°C'],[rows[2].detail_id,'']]);
  for(const changed of [{step_id:'other'},{execution_scope_id:'other'},{expand_record:true},
    {execution_details:[...rows].reverse()},{execution_details:[{...rows[0],condition:'new'},...rows.slice(1)]}])
    expect(withSavedReadings(base,mine,{...latest,...changed})).toBeUndefined();
  expect(withSavedReadings(base,[{...rows[0],comment:'Fail'},...mine.slice(1)],latest)).toBeUndefined();
  expect(withSavedReadings(base,[...rows.slice(1),extra],latest)).toBeUndefined();
});

it('adopts an existing result by explicit detail id and never copies a decision or source',async()=>{
  const edits=store(initial);
  const adopt_into=suggestedAdoption(step,rows);
  expect(adopt_into).toBe(rows[1].detail_id);
  expect(suggestedAdoption(step,[...rows,newDetail(rows[1])])).toBe('');
  expect(edits.changeDetails(initial,12,rows,{apply:true,adopt_into})).toBe(true);
  await vi.advanceTimersByTimeAsync(1);
  const recorded=edits.snapshot.get(key)?.saved?.execution_details!;
  expect(recorded[1]).toMatchObject({result:initial.result,comment:'Pass',outcome:'pass'});
  const fresh=newDetail({...recorded[1],references:[{kind:'table',id:'a',label:'Table 1'}]} as ExecutionDetail);
  expect(fresh.detail_id).not.toBe(adopt_into);
  expect(fresh).toMatchObject({result:'',comment:'',done:false});
  expect(fresh).not.toHaveProperty('references');
  expect(inputOnly(recorded[1])).not.toHaveProperty('outcome');
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('serializes edits during an in-flight detail save and pauses for composition',async()=>{
  const edits=store({...initial,execution_details:rows});
  let release!:(next:WorksheetDraft)=>void;
  vi.mocked(saveWorksheetDetails).mockImplementationOnce(()=>new Promise(resolve=>{release=resolve;}));
  const changed=[{...rows[0],result:'Slight discoloration',outcome:'review' as const},...rows.slice(1)];
  edits.compose(key,true);
  edits.changeDetails(initial,12,changed);
  await vi.advanceTimersByTimeAsync(500);
  expect(saveWorksheetDetails).not.toHaveBeenCalled();
  edits.compose(key,false);
  await vi.advanceTimersByTimeAsync(500);
  const request=vi.mocked(saveWorksheetDetails).mock.calls[0][1];
  expect(request.execution_details[0]).not.toHaveProperty('outcome');
  edits.changeDetails(initial,12,[{...changed[0],comment:'Acceptable'},...rows.slice(1)]);
  release(saved(request));
  await vi.advanceTimersByTimeAsync(500);
  expect(saveWorksheetDetails).toHaveBeenCalledTimes(2);
  expect(vi.mocked(saveWorksheetDetails).mock.calls[1][1]).toMatchObject({expected_version:4,matrix_revision:12});
  expect(edits.snapshot.get(key)?.saved?.execution_details?.[0].comment).toBe('Acceptable');
  expect(edits.snapshot.get(key)?.status).toBeUndefined();
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('keeps both versions on conflict and retries only with matching detail access after reload',async()=>{
  const base={...initial,execution_details:rows};
  const remote={...base,version:4,execution_details:[rows[0],rows[1],{...rows[2],comment:'Ref.'}]};
  const legacy={plan_editable:false,details_editable:true};
  const edits=store(base,legacy);
  edits.changeDetails(initial,12,[{...rows[0],result:'No damage'},...rows.slice(1)]);
  edits.stop();
  const protectedCopy=store(base,{plan_editable:true,details_editable:false});
  protectedCopy.retry(key);
  await vi.advanceTimersByTimeAsync(5);
  expect(saveWorksheetDetails).not.toHaveBeenCalled();
  protectedCopy.stop();
  const again=store(base,legacy);
  expect(again.snapshot.get(key)?.status).toBe('failed');
  vi.mocked(saveWorksheetDetails).mockRejectedValueOnce(new ApiRequestError('Another window saved first',409,{}));
  vi.mocked(getWorksheetDrafts).mockResolvedValue({...data,...legacy,rows:[remote]});
  again.retry(key);
  await vi.advanceTimersByTimeAsync(5);
  expect(again.snapshot.get(key)?.latest).toEqual(remote);
  expect(again.snapshot.get(key)?.detailWrite?.execution_details[0].result).toBe('No damage');
  again.keepDetailChanges(key);
  await vi.advanceTimersByTimeAsync(5);
  expect(again.snapshot.get(key)?.saved?.execution_details?.map(row=>[row.result,row.comment])).toEqual([
    ['No damage',''],['',''],['','Ref.']]);
  expect(saveWorksheetDraft).not.toHaveBeenCalled();
});

it('does not attach an earlier draft to a different plan at the same visible number',async()=>{
  const current={...initial,execution_details:rows};
  const edits=store(current);
  edits.changeDetails(initial,12,[{...rows[0],result:'Observed before the move'},...rows.slice(1)]);
  edits.stop();
  const later=new WorksheetEdits({...data,rows:[current]},true,13);
  expect(later.snapshot.get(key)?.detachedDetail).toBe(true);
  expect(later.snapshot.get(key)?.detailWrite?.execution_details[0].result).toBe('Observed before the move');
  later.retry(key);
  later.keepDetailChanges(key);
  expect(later.changeDetails(initial,13,rows)).toBe(false);
  await vi.advanceTimersByTimeAsync(500);
  expect(saveWorksheetDetails).not.toHaveBeenCalled();
});
