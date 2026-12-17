import type {
  WorksheetBase, WorksheetBatch, WorksheetBatchResult, WorksheetConfirmation, WorksheetDraft,
  WorksheetIdentity, WorksheetText, WorksheetWrite,
} from '../../api/resultsWorksheet';

export type Row = WorksheetIdentity & WorksheetBase & WorksheetText;
export const rowKey = (row: WorksheetIdentity) => JSON.stringify([row.group_id,row.row_id,row.step_token]);
export function rowValues(row:Row):Row {
  const {group_id,row_id,step_token,result,comment,observation,observation_mode,basis,base_result,base_comment} = row;
  return {group_id,row_id,step_token,result,comment,observation,observation_mode,basis,base_result,base_comment};
}
export function sameText(a: Row, b: Row) {
  return a.result === b.result && a.comment === b.comment && a.observation === b.observation &&
    a.observation_mode === b.observation_mode &&
    a.basis === b.basis && a.base_result === b.base_result && a.base_comment === b.base_comment;
}

function mismatch():never {
  throw new Error('The response does not match the submitted changes. Recheck the worksheet.');
}
export function checkWrite(saved:WorksheetDraft, request:WorksheetWrite | WorksheetConfirmation, previous?:WorksheetDraft) {
  const unchanged=previous && saved.version===previous.version && sameText(previous,saved) &&
    saved.decision?.outcome===previous.decision?.outcome &&
    saved.decision?.confirmed_by===previous.decision?.confirmed_by &&
    saved.decision?.confirmed_at===previous.decision?.confirmed_at;
  const decisionOK='outcome' in request
    ? saved.decision?.outcome===request.outcome && saved.decision.confirmed_by===request.confirmed_by
    : unchanged || !saved.decision;
  if (!decisionOK || rowKey(saved)!==rowKey(request) || !sameText(saved,request) ||
      (!unchanged && saved.version!==request.expected_version+1)) mismatch();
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
      if (saved.version!==row.expected_version+1 || !sameText(returned,saved) || !decisionOK ||
          saved.batch_id!==request.batch_id ||
          (request.action==='suggest' ? saved.suggestion_id!==request.batch_id : !!saved.suggestion_id)) mismatch();
    }
    expected.delete(key);
  }
  for (const skipped of result.skipped) if (!expected.delete(rowKey(skipped))) mismatch();
  if (expected.size) mismatch();
}
