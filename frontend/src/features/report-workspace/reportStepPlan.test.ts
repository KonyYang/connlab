import {expect,it} from 'vitest';
import {copiedFields,fieldVariants,inferSequenceChange,relatedSteps,renumbered,stepFields} from './reportStepPlan';
import type {PlanGroup,PlanStep} from '../../api/reportStepPlan';

const step=(sequence:number,test:string,condition=''):PlanStep=>({
  step_id:'step-'+sequence,scope_id:'execution-'+sequence,token:String(sequence),sequence,
  row_id:'row-'+test,method:'Method A',test,condition,requirement:'No damage',description:'Inspect',
});
const visual='Visual Examination';
const group:PlanGroup={id:'g7',label:'7',steps:[step(1,visual),step(2,'LLCR'),
  step(3,'Temperature rise','Post MFG'),step(4,'Contact Resistance','75 A'),step(5,visual)]};

it('previews one insertion from the full sequence, keeping existing repeated steps distinct',()=>{
  expect(inferSequenceChange(group,visual,'1, 3, 6')).toMatchObject({action:'insert',position:3,group_id:'g7'});
  expect(renumbered(group,'insert',3,undefined,visual)).toEqual(['1, 5','1, 3, 6']);
  expect(inferSequenceChange(group,visual,'1, 4')).toMatchObject({action:'move',position:4,step_ids:['step-5']});
  expect(inferSequenceChange(group,visual,'1')).toMatchObject({action:'remove',step_ids:['step-5']});
  expect(inferSequenceChange(group,'LLCR','')).toMatchObject({action:'remove',step_ids:['step-2']});
});

it('never guesses which repeated item or malformed number was intended',()=>{
  for(const entry of ['1,5','1,3,5','1, 3-1, 6','1,1','1,3,9','1,6,3','1,5,','1,3,6*'])
    expect(inferSequenceChange(group,visual,entry)).toBeUndefined();
  const mixed={...group,steps:group.steps.map(s=>s.sequence===5?{...s,method:'Different'}:s)};
  expect(inferSequenceChange(mixed,visual,'1,3,6')).toBeUndefined();
});

it('scopes shared methods by the technical identity, preserving unrelated fields',()=>{
  const second={id:'g8',label:'8',steps:[{...step(1,visual),step_id:'v8',requirement:'Other'}]};
  const third={id:'g9',label:'9',steps:[{...step(1,visual,'Post MFG'),step_id:'v9'}]};
  expect(relatedSteps([group,second,third],group.steps[0]).map(({step})=>step.step_id)).toEqual(['step-1','step-5','v8']);
  expect(stepFields({...group.steps[0],method:'Method B'},group.steps[0])).toEqual({method:'Method B'});
});

it('reuses a shared method without copying stage wording or specific figure numbers',()=>{
  const visualStep=group.steps[0];
  expect(fieldVariants([{...visualStep,description:'Initial visual'}, {...visualStep,description:'Final visual'}]))
    .toEqual([{...visualStep,description:''}]);
  const copy=copiedFields({...visualStep,description:'See Fig.19 & 20',requirement:'See Table 6'});
  expect(copy.fields).toEqual({test:visual,method:'Method A',condition:'',description:'',requirement:''});
  expect(copy.omitted).toHaveLength(2);
});
