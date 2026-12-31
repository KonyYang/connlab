import type {WorksheetDraft,WorksheetDrafts, WorksheetWrite} from '../../api/resultsWorksheet';
import {rowKey,rowValues,type Row} from './worksheetReplies';

// Result and its recorded observation are a single edit. Never splice an
// observation from one window onto the other window's Result.
function sameObservation(a:Row,b:Row) {
  return a.result===b.result && a.observation===b.observation && a.observation_mode===b.observation_mode;
}
function protectedValue(value:WorksheetDraft) {
  return value.excluded_from_execution || value.decision || value.revocation || value.retest_review || value.quick_fill || value.quick_issue ||
    value.temperature_basis || value.suggestion_id || value.word_state==='conflict' || value.word_state==='outdated';
}

export function combineFields(origin:Row|undefined,mine:Row,other:WorksheetDraft,preference?:'mine'|'saved'):Row|undefined {
  // A customer exemption belongs to its own reading and verdict.
  if (origin?.customer_exemption || mine.customer_exemption || other.customer_exemption)
    return preference==='mine'?mine:undefined;
  const original=origin ?? bodyValues(mine);
  const sameResult=sameObservation(original,mine);
  const sameComment=original.comment===mine.comment;
  const resultCollision=!sameResult && !sameObservation(original,other) && !sameObservation(mine,other);
  const commentCollision=!sameComment && original.comment!==other.comment && mine.comment!==other.comment;
  if (!preference && (resultCollision || commentCollision)) return;
  const text=sameResult || (resultCollision && preference==='saved') ? other : mine;
  const comment=sameComment || (commentCollision && preference==='saved') ? other.comment : mine.comment;
  return {...rowValues(other),result:text.result,observation:text.observation,observation_mode:text.observation_mode,comment};
}

function bodyValues(mine:Row):Row {
  return {...mine,result:mine.base_result,comment:mine.base_comment,
    observation:mine.observation_mode==='result'?mine.base_result:''};
}

export function independentEdit(initial:WorksheetDrafts,remote:WorksheetDrafts,origin:WorksheetDraft|undefined,
  mine:Row,other:WorksheetDraft,request:WorksheetWrite,preference?:'saved') {
  const key=rowKey(mine);
  if (request.applicability || request.merge_token || request.quick_fill || !initial.merge_token || initial.merge_token!==remote.merge_token ||
      !remote.editable || rowKey(other)!==key || other.version!==request.expected_version+1 ||
      (origin?.version ?? 0)!==request.expected_version || (origin && protectedValue(origin)) || protectedValue(other) ||
      other.basis!==mine.basis || other.base_result!==mine.base_result || other.base_comment!==mine.base_comment ||
      [initial,remote].some(page=>page.blocked?.some(r=>rowKey(r)===key) ||
        page.measurements?.some(r=>rowKey(r)===key) || page.retest_reviews?.some(r=>rowKey(r)===key))) return;
  // On a newly opened row the only shared base is the verified body, not
  // either user's first draft. A clear always needs an explicit choice.
  const original=origin ?? bodyValues(mine);
  if ([mine,other].some(r=>original.result && !r.result || original.comment && !r.comment ||
      original.observation && !r.observation)) return;
  return combineFields(original,mine,other,preference);
}
