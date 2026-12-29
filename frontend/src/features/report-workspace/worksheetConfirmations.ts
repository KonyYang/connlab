import {resultState} from './worksheetState';
import type {WorksheetGroup, WorksheetWord} from '../../api/resultsWorksheet';
import type {compareGroup} from './worksheetComparison';
import {original} from './WorksheetCells';
import {rowKey, type Entry, type Row} from './worksheetEdits';

type Comparison=ReturnType<typeof compareGroup>;
export type ConfirmTarget={
  key:string; token:string; signed:boolean; reason:string; current:Row; proposal?:Row; individual?:boolean; direct?:boolean;
  bodyWritten?:boolean;
};
const normalize=(s:string)=>s.trim().toLowerCase().replace(/[.。]+$/,'').trim();

// Only consider the wording explicitly offered for this step. The server
// rechecks the exact observation, the plan and the actual Word row on commit.
export function groupTargets(group:WorksheetGroup,comparison:Comparison,word:WorksheetWord,
  entries:Map<string,Entry>,blocked:Set<string>,measured:(key:string)=>boolean,retests?:Set<string>) {
  const counts=new Map<string,number>();
  const targets:ConfirmTarget[]=comparison.rows.map(match=>{
    const {step}=match;
    const base=original(group.id,match,word);
    const key=rowKey(base);
    counts.set(step.token,(counts.get(step.token) ?? 0)+1);
    const entry=entries.get(key);
    const current=entry?.value ?? base;
    const draft=entry?.saved;
    // A retest can put an engineering decision on hold without changing
    // the text already written. Never use this receipt as a new approval.
    const retainedWrite=word.basis && draft?.quick_issue && resultState(draft).written && !match.differences.includes(2);
    const bodyWritten=!!(draft?.body_written || retainedWrite) && !entry?.status && !entry?.needsRefresh &&
      word.status==='current' && !match.unmatched && current.basis===base.basis &&
      current.base_result===base.result && current.base_comment===base.comment;
    const item={key,token:step.token,current,signed:false,bodyWritten};
    if (word.status==='saved_content') return {...item,reason:'Restore the approved template'};
    const review=!word.basis || match.unmatched || match.differences.includes(2) ||
      current.basis!==base.basis || current.base_result!==base.result || current.base_comment!==base.comment ||
      draft?.word_state==='conflict' || draft?.body_basis_review;
    if (entry?.status || entry?.needsRefresh) return {...item,reason:'Check draft'};
    if (draft?.quick_issue) return {...item,reason:'Check Tested and group status'};
    if (review) return {...item,reason:'Check Word'};
    const professional=measured(key);
    const state=resultState(draft,professional);
    // Only the server can retain the professional decision after rechecking
    // current, temperature, scope and sample coverage. No text is inferred.
    if (!professional && draft?.temperature_basis && draft.tested_confirmation &&
        draft.temperature_basis.matrix_id===word.matrix_id && !draft.retest_review && !retests?.has(key) &&
        !step.execution_issue && !match.differences.includes(3) && state.outcome==='pass') {
      return {...item,signed:true,reason:'Review linked data'};
    }
    if (blocked.has(key) || professional) return {...item,signed:professional && state.signed,reason:'Review linked data'};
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
    if (draft?.retest_review || retests?.has(key)) return {...item,reason:'Review after retest'};
    if (!step.qualitative || step.metrics?.length) return {...item,reason:step.metrics?.length?'Import or review data':'Check test criteria'};
    if (!step.normal_result) return {...item,reason:'Individual review'};
    if (step.execution_issue) return {...item,reason:'Incomplete testing'};
    if (normalize(current.comment)==='pending') return {...item,reason:'Pending review'};
    const individual=!!draft?.revocation;
    const owned=bodyWritten && !draft?.body_manual && current.result===base.result && current.comment===base.comment;
    if (match.differences.includes(3) || (!individual && !owned && (base.result || base.comment || draft?.word_state==='outdated'))) {
      return {...item,reason:'Check Word'};
    }
    // Only a genuinely untouched row can borrow both grey hints. A real
    // single-column entry or an intentional clear must stay as entered.
    if ((!current.result || !current.comment) && (current.result || current.comment || bodyWritten ||
        draft?.body_fields?.result || draft?.body_fields?.comment)) return {...item,reason:'Review individually'};
    const result=current.result || step.normal_result;
    const independent=current.observation_mode==='separate' || (current.observation && current.observation_mode!=='result');
    if (independent || !approved(result) || (current.comment && normalize(current.comment)!=='pass') ||
        (current.observation && current.observation!==current.result)) return {...item,reason:'Review individually'};
    const proposal:Row={...current,result,comment:current.comment || 'Pass',observation:result,observation_mode:'result'};
    return {...item,reason:'',proposal,individual};
  });
  return targets.map(item=>counts.get(item.token)===1?item:{...item,signed:false,proposal:undefined,reason:'Duplicate step'});
}
