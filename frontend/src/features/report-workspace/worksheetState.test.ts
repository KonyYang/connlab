import {expect,it} from 'vitest';
import {resultState, worksheetAction, matchesPublication} from './worksheetState';
import type {WorksheetDraft, WorksheetAdoption} from '../../api/resultsWorksheet';

const stored:WorksheetDraft={group_id:'g',row_id:'r',step_token:'2(a)',basis:'none',base_comment:'',base_result:'',
  version:1,result:'No damage',comment:'Pass',observation:'No damage',decision:null};
const ready:WorksheetAdoption={basis:'word',token:'v',written:2,conflicts:1,ready:1,outdated:0,can_save:true,message:''};

it('separates text, signed outcomes, professional review and verified Word',()=>{
  const draft={...stored,suggestion_id:'s'};
  expect(resultState(draft).source).toBe('suggestion');
  expect(resultState(stored)).toMatchObject({source:'draft',signed:false,written:false});
  const decision={outcome:'fail' as const,confirmed_at:'today',confirmed_by:'Engineer'};
  const failed={...stored,decision,word_state:'written' as const};
  expect(resultState(failed)).toMatchObject({signed:true,written:true,outcome:'fail'});
  expect(resultState({...failed,decision:{...decision,outcome:'not_applicable'}}).signed).toBe(true);
  expect(resultState({...failed,decision:{...decision,outcome:'pending'}})).toMatchObject({signed:false,written:false});
  expect(resultState({...stored,word_state:'outdated',revocation:{...decision,version:1}}))
    .toMatchObject({signed:false,written:false,review:true,source:'withdrawn'});
  expect(resultState({...failed,word_state:'conflict'})).toMatchObject({signed:false,written:false,review:true});
  expect(resultState(stored,true)).toMatchObject({source:'measurement',signed:true,written:false});
});

it('uses the all-ready scope only on an actionable current Word version',()=>{
  expect(worksheetAction(ready,'current',false)).toMatchObject({action:'write',count:1});
  expect(worksheetAction({...ready,ready:0},'current',false).action).toBe('review');
  expect(worksheetAction(ready,'current',true).action).toBe('blocked');
  expect(worksheetAction(ready,'changed',false).action).toBe('blocked');
  expect(worksheetAction({...ready,can_save:false},'preparing',false).action).toBe('prepare');
  expect(worksheetAction(undefined,'current',false).action).toBe('blocked');
});

it('rejects a missing, superseded or mismatched receipt even if the project is the same',()=>{
  const receipt={token:'a',revision:8,saved:1,written:3,output_id:'v8',plan_id:'plan'};
  const state={project_id:'p',revision:8,outputs:[{output_id:'v8'}]};
  expect(matchesPublication(receipt,state,'p','a')).toBe(true);
  expect(matchesPublication(receipt,{...state,revision:9},'p','a')).toBe(false);
  expect(matchesPublication({...receipt,output_id:'v7'},state,'p','a')).toBe(false);
  expect(matchesPublication({...receipt,plan_id:null},state,'p','a')).toBe(false);
  expect(matchesPublication(receipt,state,'q','a')).toBe(false);
});
