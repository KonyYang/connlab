import {resultState} from './worksheetState';
import type {WorksheetBodyReceipt, WorksheetIdentity, WorksheetWord, WorksheetMeasurement} from '../../api/resultsWorksheet';
import type {compareGroup} from './worksheetComparison';
import {candidateOnly,conflictLocked,rowKey, type Entry, type Row, type WorksheetEdits} from './worksheetEdits';

type Match = ReturnType<typeof compareGroup>['rows'][number];
export function identify(group:string,match:Match):WorksheetIdentity {
  return {group_id:group,row_id:match.step.row_id,step_token:match.step.token};
}
export function original(group:string,match:Match,word?:WorksheetWord):Row {
  const [result,comment]=match.values.slice(4);
  return {...identify(group,match),basis:word?.basis ?? '',base_result:result,base_comment:comment,
    result,comment,observation:'',
    ...(match.step.qualitative && !result && !comment ? {observation_mode:'result' as const} : {})};
}
export type WorksheetContext = {
  match:Match; group:string; word?:WorksheetWord; edits?:WorksheetEdits; disabled?:boolean;
  measurements?:WorksheetMeasurement; entry?:Entry; blocked:boolean; writeLocked?:boolean;
  readback?:WorksheetBodyReceipt;
};
type Common=WorksheetContext;
export function context({match,group,word,edits,disabled,entry,blocked,writeLocked,readback}:Common) {
  const base=original(group,match,word);
  const raw=entry?.value ?? base;
  // Legacy independent observations stay independent even if the wording happens to match.
  const value=match.step.qualitative && !raw.observation_mode && !raw.observation && (!entry || (!raw.base_result && !raw.base_comment))
    ? {...raw,observation_mode:'result' as const} : raw;
  const stale=!!entry && (value.basis!==base.basis || value.base_result!==base.result || value.base_comment!==base.comment);
  const allowed=!!(edits?.data.editable && !disabled && word?.basis && word.status!=='unavailable' && !match.unmatched);
  const locked=writeLocked || entry?.needsRefresh || stale || conflictLocked(entry);
  const verifiedRise=entry?.saved?.temperature_basis && entry.saved.tested_confirmation &&
    entry.saved.temperature_basis.matrix_id===word?.matrix_id && entry.saved.decision?.outcome==='pass' &&
    !entry.status && !entry.saved.quick_issue && !entry.saved.retest_review && !entry.saved.word_reason &&
    !match.step.execution_issue && !match.differences.includes(3) && entry.saved.word_state!=='outdated';
  const review=!word?.basis || stale || (blocked && !verifiedRise) || match.unmatched || match.differences.includes(2) ||
    entry?.saved?.body_basis_review || readback?.body_basis_review;
  // A verified Word receipt can carry renumbered figure references. Present
  // those exact cells while keeping the original source values intact.
  const written=word?.status==='current' && entry && (entry.saved?.body_written || resultState(entry.saved).written) &&
    !entry.status && !entry.needsRefresh && !stale && !match.unmatched && !match.differences.includes(2);
  // Specialist projections and older, unchosen suggestions are only hints.
  // Editing a single column must never adopt the other projected value.
  const candidate=entry && !entry.status && !stale && !entry.needsRefresh && candidateOnly(entry.saved) ? entry.saved : undefined;
  const shown=written || candidate ? {...value,result:base.result,comment:base.comment,
    observation:value.observation_mode==='result' ? base.result : value.observation} : value;
  return {base,value:shown,candidate,stale,allowed,locked,review,written,key:rowKey(base)};
}
