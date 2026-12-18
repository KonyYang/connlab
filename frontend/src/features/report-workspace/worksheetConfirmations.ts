import {resultState} from './worksheetState';
import type {WorksheetGroup, WorksheetWord} from '../../api/resultsWorksheet';
import type {compareGroup} from './worksheetComparison';
import {original} from './WorksheetCells';
import {rowKey, type Entry, type Row} from './worksheetEdits';

type Comparison=ReturnType<typeof compareGroup>;
export type ConfirmTarget={
  key:string; token:string; signed:boolean; reason:string; current:Row; proposal?:Row; individual?:boolean; direct?:boolean;
};
const normalize=(s:string)=>s.trim().toLowerCase().replace(/[.。]+$/,'').trim();

// Only consider the wording explicitly offered for this step. The server
// rechecks the exact observation, the plan and the actual Word row on commit.
export function groupTargets(group:WorksheetGroup,comparison:Comparison,word:WorksheetWord,
  entries:Map<string,Entry>,blocked:Set<string>,measured:(key:string)=>boolean) {
  const counts=new Map<string,number>();
  const targets:ConfirmTarget[]=comparison.rows.map(match=>{
    const {step}=match;
    const base=original(group.id,match,word);
    const key=rowKey(base);
    counts.set(step.token,(counts.get(step.token) ?? 0)+1);
    const entry=entries.get(key);
    const current=entry?.value ?? base;
    const draft=entry?.saved;
    const item={key,token:step.token,current,signed:false};
    const review=!word.basis || match.unmatched || match.differences.includes(2) ||
      current.basis!==base.basis || current.base_result!==base.result || current.base_comment!==base.comment ||
      draft?.word_state==='conflict';
    if (entry?.status || entry?.needsRefresh) return {...item,reason:'Check draft'};
    if (review) return {...item,reason:'Check Word'};
    const professional=measured(key);
    const state=resultState(draft,professional);
    if (blocked.has(key) || professional) return {...item,signed:professional && state.signed,reason:'Professional evidence'};
    const normal=[step.normal_result,...(step.normal_alternatives ?? [])];
    const approved=(text:string)=>normal.some(example=>!!example && normalize(example)===normalize(text));
    if (draft?.decision) {
      if (state.review) return {...item,reason:'Check Word'};
      if (!state.signed) return {...item,reason:'Pending review'};
      if (step.execution_issue && draft.decision.outcome!=='not_applicable') return {...item,reason:'Incomplete testing'};
      const direct=state.outcome==='pass' && step.qualitative && !step.metrics?.length &&
        !state.written && !base.result && !base.comment && !match.differences.includes(3) &&
        draft.observation_mode==='result' && current.result===current.observation &&
        approved(current.result) && normalize(current.comment)==='pass';
      return {...item,signed:true,direct,reason:''};
    }
    if (!step.qualitative || step.metrics?.length) return {...item,reason:'Professional evidence'};
    if (!step.normal_result) return {...item,reason:'Individual review'};
    if (step.execution_issue) return {...item,reason:'Incomplete testing'};
    if (normalize(current.comment)==='pending') return {...item,reason:'Pending review'};
    const individual=!!draft?.revocation;
    if (match.differences.includes(3) || (!individual && (base.result || base.comment || draft?.word_state==='outdated'))) {
      return {...item,reason:'Check Word'};
    }
    const result=current.result || step.normal_result;
    const independent=current.observation_mode==='separate' || (current.observation && current.observation_mode!=='result');
    if (independent || !approved(result) || (current.comment && normalize(current.comment)!=='pass') ||
        (current.observation && current.observation!==current.result)) return {...item,reason:'Review individually'};
    const proposal:Row={...current,result,comment:current.comment || 'Pass',observation:result,observation_mode:'result'};
    return {...item,reason:'',proposal,individual};
  });
  return targets.map(item=>counts.get(item.token)===1?item:{...item,signed:false,proposal:undefined,reason:'Duplicate step'});
}
