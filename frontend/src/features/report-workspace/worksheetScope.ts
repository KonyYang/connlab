import type {WorksheetPlan, WorksheetWord} from '../../api/resultsWorksheet';
import {compareGroup} from './worksheetComparison';
import {original} from './WorksheetCells';
import {rowKey, type Entry, type Row} from './worksheetEdits';
import {sameText} from './worksheetReplies';

export type Filter = {
  groups:'current'|'all'|'pick'; picked:string[]; category:string; phase:string;
};

export function worksheetCandidates(plan:WorksheetPlan,word:WorksheetWord,blocked:Set<string>,retests?:Set<string>) {
  const rows=plan.groups.flatMap(group=>compareGroup(plan,group,word).rows.map(match=>{
    const base=original(group.id,match,word);
    const key=rowKey(base);
    const step=match.step;
    const reason=match.unmatched || match.differences.includes(2) || match.differences.includes(3) ? 'Check Word' :
      blocked.has(key) ? 'Linked data' :
      retests?.has(key) ? 'Review after retest' :
      step.execution_issue ? 'Incomplete testing' : !step.qualitative || step.metrics?.length ? 'Specialist review' :
      !step.normal_result?.trim() ? 'Individual review' : '';
    return {group,step,base,key,reason};
  }));
  const keys=new Set<string>();
  const duplicates=new Set<string>();
  for (const {key} of rows) {
    if (keys.has(key)) duplicates.add(key);
    keys.add(key);
  }
  return rows.map(row=>duplicates.has(row.key)?{...row,reason:'Duplicate step'}:row);
}
type Candidate=ReturnType<typeof worksheetCandidates>[number];
export type Review={id:string;keys:Set<string>};
export type Preview=Candidate & {value:Row};

function reasonFor({base,reason,key,step}:Candidate,entry:Entry|undefined,review:Review|undefined,except:Set<string>) {
  if (entry?.detailWrite || entry?.saved?.execution_details?.length) return 'Execution details';
  if (reason) return reason;
  const value=entry?.value;
  if (entry?.status || entry?.needsRefresh || (value && (value.basis!==base.basis ||
    value.base_result!==base.base_result || value.base_comment!==base.base_comment))) return 'Recheck';
  if (entry?.saved?.body_basis_review || entry?.saved?.word_state==='conflict' ||
      entry?.saved?.word_state==='outdated') return 'Check Word';
  if ((base.result || base.comment) && (!review || !entry?.saved?.body_written || entry.saved.body_manual ||
      value?.result!==base.result || value.comment!==base.comment)) return 'Word content';
  if (entry?.saved?.decision) return 'Decision recorded';
  if (entry?.saved?.quick_issue) return 'Check Tested and group status';
  if (entry?.saved?.retest_review) return 'Review after retest';
  if (entry?.saved?.revocation || value?.observation_mode==='separate') return 'Individual review';
  if (review) {
    if (except.has(key)) return 'Excluded by you';
    if (entry?.saved?.suggestion_id!==review.id) return 'Outside batch';
    return sameText(entry.value,entry.saved) && entry.value.result===step.normal_result &&
      entry.value.comment==='Pass' && entry.value.observation===step.normal_result &&
      entry.value.observation_mode==='result' ? '' : 'Check draft';
  }
  if (entry?.saved?.suggestion_id) return 'Earlier suggestions';
  if (entry?.saved?.body_fields?.result || entry?.saved?.body_fields?.comment || entry?.saved?.body_written ||
      value && (value.result || value.comment || value.observation)) return 'Manual content';
  return except.has(key)?'Excluded by you':'';
}

// Freeze a filled scope. Browsing another group or editing an exception must
// never add another draft to the engineer's confirmation.
export function previewRows(candidates:Candidate[],entries:Map<string,Entry>,current:string,
  filter:Filter,except:Set<string>,review?:Review):Preview[] {
  const scope=candidates.filter(({key,group,step})=>{
    if (review) return review.keys.has(key);
    if (filter.groups==='current' && group.id!==current) return false;
    if (filter.groups==='pick' && !filter.picked.includes(group.id)) return false;
    return (!filter.category || filter.category===step.category) && (!filter.phase || filter.phase===step.phase);
  });
  return scope.map(row=>{
    const entry=entries.get(row.key);
    const result=row.step.normal_result ?? '';
    const value:Row=review && entry ? entry.value :
      {...row.base,result,observation:result,observation_mode:'result',comment:'Pass'};
    return {...row,value,reason:reasonFor(row,entry,review,except)};
  });
}

export function previousSuggestions(entries:Map<string,Entry>) {
  const suggestions=new Map<string,Set<string>>();
  for (const [key,entry] of entries) {
    const id=entry.saved?.suggestion_id;
    if (!id || entry.saved?.decision || entry.status || entry.needsRefresh) continue;
    if (!suggestions.has(id)) suggestions.set(id,new Set());
    suggestions.get(id)!.add(key);
  }
  return suggestions;
}
