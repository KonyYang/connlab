import type {
  WorksheetBase, WorksheetDraft,
  WorksheetIdentity, WorksheetText, WorksheetWrite,
} from '../../api/resultsWorksheet';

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
export function checkWrite(saved:WorksheetDraft, request:WorksheetWrite, previous?:WorksheetDraft) {
  const moved=!!saved.matrix_id && (saved.matrix_id!==request.matrix_id || renumbered(request,saved));
  if ((moved || saved.retargeted_request_id!==undefined) && (!moved || !request.current_execution ||
      !request.request_id || saved.retargeted_request_id!==request.request_id)) mismatch();
  const unchanged=previous && saved.version===previous.version && sameText(previous,saved) &&
    saved.decision?.outcome===previous.decision?.outcome &&
    saved.decision?.confirmed_by===previous.decision?.confirmed_by &&
    saved.decision?.confirmed_at===previous.decision?.confirmed_at;
  if (!unchanged && !!saved.decision || !moved && rowKey(saved)!==rowKey(request) || !sameText(saved,checkedInput(saved,request,previous)) ||
      (!unchanged && saved.version!==request.expected_version+1)) mismatch();
  return moved;
}
