import type {
  WorksheetBase, WorksheetBatch, WorksheetBatchResult, WorksheetConfirmation, WorksheetDraft,
  WorksheetIdentity, WorksheetText, WorksheetWrite, QuickFillSource,
} from '../../api/resultsWorksheet';

export function sameSource(a?:QuickFillSource,b?:QuickFillSource) {
  return a===b || !!a && !!b && a.field===b.field && a.revision===b.revision &&
    a.management_revision===b.management_revision && a.scope===b.scope && a.review_token===b.review_token;
}

export type Row = WorksheetIdentity & WorksheetBase & WorksheetText & {customer_exemption?:string;commentStart?:number};
export const rowKey = (row: WorksheetIdentity) => JSON.stringify([row.group_id,row.row_id,row.step_token]);
export const isExclusionMarker=(text:string)=>/^(n\/a|not\s+applicable)[.。]*$/i.test(text.trim());
export function rowValues(row:Row):Row {
  const {group_id,row_id,step_token,result,comment,observation,observation_mode,basis,base_result,base_comment} = row;
  return {group_id,row_id,step_token,result,comment,observation,observation_mode,basis,base_result,base_comment};
}
export function sameText(a: Row, b: Row) {
  return a.result === b.result && a.comment === b.comment && a.observation === b.observation &&
    (a.customer_exemption ?? '')===(b.customer_exemption ?? '') &&
    a.observation_mode === b.observation_mode &&
    a.basis === b.basis && a.base_result === b.base_result && a.base_comment === b.base_comment;
}

function mismatch():never {
  throw new Error('The response does not match the submitted changes. Recheck the worksheet.');
}
function checkedInput(saved:WorksheetDraft,request:WorksheetWrite,previous?:WorksheetDraft) {
  if (!request.current_execution) return request;
  if (request.applicability==='exclude') {
    if (!saved.excluded_from_execution || saved.exclusion_reason!==request.exclusion_reason) mismatch();
    return request;
  }
  if (request.applicability==='restore') {
    if (saved.excluded_from_execution || saved.exclusion_reason) mismatch();
    if (previous?.excluded_from_execution) {
      // A typed marker temporarily occupies Comment. Only legacy exclusions
      // used Result as a placeholder before the separate reason field.
      return {...request,
        result:!previous.exclusion_reason && isExclusionMarker(request.result)?'':request.result,
        comment:isExclusionMarker(request.comment)?previous.na_previous_comment ?? '':request.comment};
    }
    return request;
  }
  // Calculations may replace an automatic verdict and retire an old exemption.
  // An explicitly edited comment must always round-trip exactly.
  const cleared=!saved.customer_exemption && !!previous?.customer_exemption &&
    (request.result!==previous.result || request.comment!==previous.comment);
  return {...request,...(saved.auto_comment && !request.comment_edited && {comment:saved.comment}),
    customer_exemption:cleared?'':request.customer_exemption?.trim()};
}
export function renumbered(original:WorksheetIdentity, target:WorksheetIdentity) {
  return original.group_id===target.group_id && original.row_id===target.row_id &&
    !!target.step_token?.trim() && original.step_token!==target.step_token;
}
export function checkWrite(saved:WorksheetDraft, request:WorksheetWrite | WorksheetConfirmation, previous?:WorksheetDraft) {
  const moved=!!saved.matrix_id && (saved.matrix_id!==request.matrix_id || renumbered(request,saved));
  if ((moved || saved.retargeted_request_id!==undefined) && (!moved || !request.current_execution ||
      !request.request_id || saved.retargeted_request_id!==request.request_id)) mismatch();
  if (!('outcome' in request) && !sameSource(request.quick_fill,saved.quick_fill)) mismatch();
  const unchanged=previous && saved.version===previous.version && sameText(previous,saved) &&
    saved.decision?.outcome===previous.decision?.outcome &&
    saved.decision?.confirmed_by===previous.decision?.confirmed_by &&
    saved.decision?.confirmed_at===previous.decision?.confirmed_at;
  const decisionOK='outcome' in request
    ? saved.decision?.outcome===request.outcome && saved.decision.confirmed_by===request.confirmed_by
    : unchanged || !saved.decision;
  if (!decisionOK || !moved && rowKey(saved)!==rowKey(request) || !sameText(saved,checkedInput(saved,request,previous)) ||
      (!unchanged && saved.version!==request.expected_version+1)) mismatch();
  return moved;
}

// Withdrawal is submitted against the signed text, but the next draft can
// inherit renumbered references from the verified Word cells of that version.
function matchesWrittenWithdrawal(request:WorksheetBatch, row:WorksheetWrite, saved:WorksheetDraft, prior?:WorksheetDraft) {
  const receipt=saved.revocation;
  if (request.rows.length!==1 || !request.confirmed_by || !receipt?.confirmed_at ||
      receipt.confirmed_by!==request.confirmed_by || receipt.version!==row.expected_version ||
      prior?.word_state!=='written' || !prior.decision || prior.decision.outcome==='pending' ||
      prior.version!==row.expected_version || rowKey(prior)!==rowKey(row) || !sameText(prior,row) ||
      !row.basis || row.basis==='none' || (row.result===row.base_result && row.comment===row.base_comment)) return false;
  return sameText({...row,result:row.base_result,comment:row.base_comment,
    observation:row.observation_mode==='result'?row.base_result:row.observation},saved);
}

// The server may skip individual conflicts. Account for every requested identity
// exactly once before publishing any acknowledgement to the editor.
export function checkBatch(result:WorksheetBatchResult, request:WorksheetBatch, prior:(key:string)=>WorksheetDraft|undefined) {
  const expected=new Map(request.rows.map(row=>[rowKey(row),row]));
  if (request.batch_id!==result.batch_id || expected.size!==request.rows.length) mismatch();
  for (const saved of result.rows) {
    const key=rowKey(saved);
    const row=expected.get(key);
    if (!row) mismatch();
    if (request.action==='save') checkWrite(saved,row,prior(key));
    else {
      const returned=request.action==='remove'
        ? {...row,result:'',comment:'',observation:'',observation_mode:'result' as const} : row;
      const decisionOK=request.action==='confirm' || request.action==='accept'
        ? saved.decision?.outcome==='pass' && saved.decision.confirmed_by===request.confirmed_by
        : !saved.decision;
      const textOK=sameText(returned,saved) ||
        (request.action==='revoke' && matchesWrittenWithdrawal(request,row,saved,prior(key)));
      if (saved.version!==row.expected_version+1 || !textOK || !decisionOK ||
          saved.batch_id!==request.batch_id ||
          (request.action==='suggest' ? saved.suggestion_id!==request.batch_id : !!saved.suggestion_id)) mismatch();
    }
    expected.delete(key);
  }
  for (const skipped of result.skipped) if (!expected.delete(rowKey(skipped))) mismatch();
  if (expected.size) mismatch();
}
