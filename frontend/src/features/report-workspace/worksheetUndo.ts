import type {WorksheetBatch,WorksheetBatchResult,WorksheetDraft} from '../../api/resultsWorksheet';
import {rowKey,sameText} from './worksheetReplies';
import type {Entry} from './worksheetEdits';

// One receipt per open worksheet. The ledger, not this memory, determines
// the original scope and restored values. Never reconstruct an undo from Pass text.
export function acceptedBatch(request:WorksheetBatch, result:WorksheetBatchResult, entries:Map<string,Entry>) {
  const group=result.rows[0]?.group_id;
  if (request.action!=='accept' || !request.confirmed_by || !group ||
      result.rows.some(row=>row.group_id!==group ||
        row.observation_mode!=='result' || row.word_state==='written')) return;
  const before=new Map(result.rows.map(row=>[rowKey(row),entries.get(rowKey(row))?.saved]));
  for (const row of result.rows) {
    if (!row.base_result && !row.base_comment) continue;
    const prior=before.get(rowKey(row));
    if (!prior?.body_written || prior.revocation || prior.body_basis_review ||
        prior.result!==row.base_result || prior.comment!==row.base_comment ||
        row.result!==row.base_result || row.comment!==row.base_comment) return;
  }
  if (Array.from(before.values()).some(row=>row && row.observation_mode!=='result' && row.observation)) return;
  return {id:request.batch_id,leader:request.confirmed_by,group,rows:result.rows,before};
}
export type Acceptance=NonNullable<ReturnType<typeof acceptedBatch>>;

export function currentAcceptance(receipt:Acceptance|undefined, group:string, leader:string,
  projection:Map<string,Entry>) {
  if (!receipt || receipt.group!==group || receipt.leader!==leader) return;
  for (const row of receipt.rows) {
    const entry=projection.get(rowKey(row));
    const saved=entry?.saved;
    if (!saved || entry.status || entry.needsRefresh || saved.batch_id!==receipt.id ||
        saved.version!==row.version || saved.decision?.outcome!=='pass' ||
        saved.decision.confirmed_by!==leader || !sameText(saved,row) ||
        (saved.word_state && saved.word_state!=='ready')) return;
  }
  return receipt;
}

export function checkUndo(receipt:Acceptance|undefined, request:WorksheetBatch, response:WorksheetBatchResult) {
  const invalid=()=>new Error('Undo receipt does not match this confirmation. Retry or recheck the project.');
  if (!receipt || request.undo_batch_id!==receipt.id || receipt.leader!==request.confirmed_by ||
      response.batch_id!==request.batch_id || response.skipped.length ||
      request.rows.length!==receipt.rows.length || response.rows.length!==receipt.rows.length) throw invalid();
  const remaining=new Map(receipt.rows.map(row=>[rowKey(row),row]));
  for (const row of response.rows) {
    const key=rowKey(row), signed=remaining.get(key);
    const prior:WorksheetDraft|undefined=receipt.before.get(key);
    const expected=prior ?? {...row,observation_mode:'result' as const,basis:signed?.basis ?? '',
      result:'',comment:'',observation:'',base_result:'',base_comment:''};
    const rev=prior?.revocation;
    if (!signed || row.batch_id!==request.batch_id || row.undo_of!==receipt.id ||
        row.undone_by!==receipt.leader || !row.undone_at || row.version!==signed.version+1 ||
        row.decision!==null || !sameText(expected,row) || row.suggestion_id!==prior?.suggestion_id ||
        row.revocation?.version!==rev?.version || row.revocation?.confirmed_by!==rev?.confirmed_by ||
        row.revocation?.confirmed_at!==rev?.confirmed_at) throw invalid();
    remaining.delete(key);
  }
  if (remaining.size) throw invalid();
}
