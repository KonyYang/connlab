import {expect, it} from 'vitest';
import type {
  WorksheetDraft, WorksheetDrafts, WorksheetMeasurement, WorksheetPlan, WorksheetWord,
} from '../../api/resultsWorksheet';
import {columnNames} from './worksheetComparison';
import {rowKey, rowValues, type Entry} from './worksheetEdits';
import {worksheetComparisons, worksheetProgress} from './worksheetProgress';
import {worksheetCandidates} from './worksheetScope';

const id={project_id:'P',matrix_id:'M'};
const engineer={confirmed_by:'Engineer',confirmed_at:'2026-12-16T10:00:00Z'};

function report(perGroup:number, written:number) {
  const plan:WorksheetPlan={...id,revision:2,groups:['A','B','C','D'].map(label=>({
    id:label,label,rows:Array.from({length:perGroup},(_,i)=>({
      row_id:'row'+i,token:String(i+1),qualitative:true,test:'Visual',requirement:'No damage',
      normal_result:'No damage',description:'Check',
    })),
  }))};
  const specialist=plan.groups[3].rows[0];
  Object.assign(specialist,{token:'1(a)',test:'LLCR',qualitative:false,metrics:['llcr']});
  const word:WorksheetWord={...id,status:'current',file_name:'Word.docx',basis:'word',notice:'',
    groups:plan.groups.map(group=>({label:group.label,headers:columnNames,
      rows:group.rows.map(row=>[row.token,row.test,row.requirement,row.description,'',''])}))};
  const rows:WorksheetDraft[]=plan.groups[0].rows.slice(0,written).map((row,i)=>{
    const result=i?'No damage':'Damage observed',comment=i?'Pass':'Fail';
    word.groups[0].rows[i].splice(4,2,result,comment);
    return {group_id:'A',row_id:row.row_id,step_token:row.token,version:1,
      result,comment,basis:word.basis,base_result:result,base_comment:comment,observation:result,
      decision:{...engineer,outcome:i?'pass':'fail'},word_state:'written'};
  });
  const measurements:WorksheetMeasurement[]=[{
    group_id:'D',row_id:specialist.row_id,step_token:specialist.token,...engineer,
    status:'confirmed',outcome:'pass',basis:word.basis,source_name:'LLCR.xlsx',summary:'0.079 mΩ',
  }];
  const data:WorksheetDrafts={...id,editable:true,reason:'',rows,measurements,
    adoption:{basis:word.basis,token:'t',ready:0,written,outdated:0,conflicts:0,can_save:false,message:''}};
  const entries=new Map<string,Entry>(rows.map(saved=>[rowKey(saved),{value:rowValues(saved),saved}]));
  const blocked=new Set<string>();
  const progress=()=>worksheetProgress(plan,word,data,entries,blocked);
  return {plan,word,data,entries,measurements,blocked,progress};
}

it.each([[2,1],[61,61]])('counts all four groups of %i steps, including Fail and a separate unadopted measurement', (size,written)=>{
  const {progress}=report(size,written);
  const {groups,counts}=progress();
  expect(counts).toEqual({total:size*4,signed:written+1,written,specialist:1,pending:size*4-written-1});
  expect(groups.get('A')?.counts).toEqual({total:size,signed:written,written,specialist:0,pending:size-written});
  expect(groups.get('D')?.counts).toEqual({total:size,signed:1,written:0,specialist:1,pending:size-1});
  expect(groups.get('D')?.targets?.[0]).toMatchObject({signed:true,reason:'Review linked data'});
  expect(groups.get('A')?.hasFailure).toBe(true);
  expect(groups.get('D')?.hasFailure).toBe(false);
  expect(groups.get('B')?.counts.signed).toBe(0);
});

it('counts an adopted resistance result as saved only on the verified report basis',()=>{
  const {progress,measurements,word}=report(2,1);
  const measurement=measurements[0];
  measurement.adopted=true;
  measurement.outcome='fail';
  word.groups[3].rows[0].splice(4,2,measurement.summary,'Fail');
  expect(progress().groups.get('D')?.counts).toMatchObject({signed:1,written:1,specialist:0});
  expect(progress().groups.get('D')?.hasFailure).toBe(true);
  word.basis='different';
  expect(progress().groups.get('D')?.counts).toMatchObject({signed:0,written:0,specialist:0});
});

it('reserves retested observations for individual review without suppressing another group or step',()=>{
  const {data,progress,plan,word,blocked}=report(2,0);
  const key={group_id:'B',row_id:'row0',step_token:'1'};
  data.retest_reviews=[key];
  const {groups}=progress();
  expect(groups.get('B')?.targets?.[0]).toMatchObject({signed:false,reason:'Review after retest'});
  expect(groups.get('B')?.targets?.[1].proposal).toBeTruthy();
  expect(groups.get('C')?.targets?.[0].proposal).toBeTruthy();
  const candidates=worksheetCandidates(plan,word,blocked,new Set([rowKey(key)]));
  expect(candidates.filter(item=>item.reason==='Review after retest').map(item=>item.key)).toEqual([rowKey(key)]);
});

it('keeps N/A separate from Pending, unsigned Pass text, withdrawn and stale rows',()=>{
  const {entries,data,progress}=report(5,5);
  const [na,pending,draft,old,conflict]=data.rows;
  na.decision!.outcome='not_applicable';
  pending.decision!.outcome='pending';
  draft.decision=null;
  old.word_state='outdated';
  old.revocation={...engineer,version:1};
  entries.get(rowKey(conflict))!.status='conflict';
  expect(progress().groups.get('A')?.counts).toEqual({total:5,signed:1,written:1,specialist:0,pending:4});
});

it('requires exact group, suffixed step, unique Word row and unblocked evidence',()=>{
  const {word,measurements,blocked,progress}=report(2,1);
  const key=rowKey(measurements[0]);
  blocked.add(key);
  expect(progress().counts.specialist).toBe(0);
  blocked.clear();
  word.groups[3].rows[0][0]='1';
  expect(progress().measurementFor(key)?.status).toBe('review');
  word.groups[3].rows[0][0]='1(a)';
  word.groups[3].rows.push(word.groups[3].rows[0]);
  expect(progress().counts).toMatchObject({signed:1,written:1,specialist:0});
});

it('invalidates dependent ΔR when initial version, draft or source changes without rebuilding Word comparisons',()=>{
  const {plan,word,data,entries,measurements,blocked}=report(2,1);
  const initial=measurements[0], key=rowKey(initial);
  const delta={...initial,row_id:'row1',step_token:'2',baseline:{
    group_id:initial.group_id,row_id:initial.row_id,step_token:initial.step_token,draft_version:0,
  }};
  measurements.push(delta);
  const comparisons=worksheetComparisons(plan,word);
  const read=()=>worksheetProgress(plan,word,data,entries,blocked,comparisons);
  expect(read().counts.specialist).toBe(2);
  const changed={...initial,version:1,base_result:'',base_comment:'',result:'0.081',comment:'',observation:'',decision:null};
  entries.set(key,{value:rowValues(changed),status:'pending'});
  expect(read().counts).toMatchObject({signed:1,written:1,specialist:0});
  entries.delete(key);
  expect(read().counts.specialist).toBe(2);
  delta.baseline.draft_version=3;
  expect(read().counts.specialist).toBe(1);
  delta.baseline.draft_version=0;
  initial.basis='other';
  expect(read().measurementFor(rowKey(delta))?.status).toBe('review');
  expect(read().groups.get('D')?.counts.signed).toBe(0);
});

it('leaves ambiguous evidence out of both signed and normal candidates even with no Word yet',()=>{
  const {plan,word,data,measurements,progress}=report(2,0);
  Object.assign(word,{status:'none',basis:'none',groups:[]});
  data.adoption!.basis='none';
  const row={...measurements[0],group_id:'B',step_token:'1',basis:'none'};
  measurements.push(row,{...row,source_name:'A conflicting source.xlsx'});
  const result=progress();
  expect(result.counts.specialist).toBe(0);
  expect(result.reserved.has(rowKey(row))).toBe(true);
  expect(result.groups.get('B')?.targets?.[0].proposal).toBeUndefined();
  const group=plan.groups[1];
  group.rows[1].token='1';
  measurements.pop();
  expect(progress().measurementFor(rowKey(row))?.status).toBe('review');
});

it('keeps a current Word receipt counted once during retest without restoring the engineering Pass',()=>{
  const {data,entries,progress,word}=report(2,2);
  const pending=data.rows[1];
  pending.tested_confirmation=true;
  pending.quick_issue='Retest required. Check the outstanding retest in Test Status.';
  function group(){return progress().groups.get('A')!;}
  expect(group().counts).toMatchObject({written:2,signed:1,pending:1});
  expect(group().targets?.[1]).toMatchObject({signed:false,bodyWritten:true});
  expect(group().targets?.[1].proposal).toBeUndefined();
  pending.body_written=true;
  expect(group().counts.written).toBe(2);
  pending.body_written=false;
  const entry=entries.get(rowKey(pending))!;
  entry.status='pending';
  expect(group().counts.written).toBe(1);
  entry.status=undefined;
  word.groups[0].rows[1][4]='External edit';
  expect(group().counts.written).toBe(1);
  expect(group().targets?.[1].signed).toBe(false);
});

it('does not give a newer unsaved draft credit for a previous Word result',()=>{
  const {word,data,progress}=report(1,1);
  const draft=data.rows[0];
  draft.decision=null;
  draft.word_state='outdated';
  word.body_receipts=[{group_id:draft.group_id,row_id:draft.row_id,step_token:draft.step_token,
    draft_version:draft.version,written:true,body_basis_review:false,reported_fail:true}];
  expect(progress().counts.written).toBe(0);
  expect(progress().groups.get('A')?.counts.written).toBe(0);
  expect(progress().readbacks.size).toBe(0);
});
