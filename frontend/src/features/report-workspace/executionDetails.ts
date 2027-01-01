import type {DetailWrite,ExecutionDetail,WorksheetDraft,WorksheetRow} from '../../api/resultsWorksheet';
import {stepFields} from './reportStepPlan';
import {rowKey} from './worksheetReplies';

export function newDetail(source?:Partial<WorksheetRow>):ExecutionDetail {
  return {detail_id:crypto.randomUUID(),test:source?.test ?? '',method:source?.method ?? '',condition:source?.condition ?? '',
    ...(source?.samples && {samples:source.samples}),
    requirement:source?.requirement ?? '',description:source?.description ?? '',result:'',comment:'',done:false};
}

export function detailHasData(detail:ExecutionDetail) {
  return !!(detail.done || detail.comment.trim() || detail.result.trim() || detail.customer_exemption ||
    detail.exclusion_reason || detail.references?.length);
}

export function detailRemovalBlocker(detail:ExecutionDetail,keepLast:boolean) {
  if (keepLast) return 'Keep one detail for the original report result.';
  if (detailHasData(detail)) return 'Recorded details are protected. Use N/A with a reason.';
}

export function inputOnly(detail:ExecutionDetail):ExecutionDetail {
  const {detail_id,result,comment,done,exclusion_reason,customer_exemption,auto_comment,references}=detail;
  return {detail_id,...stepFields(detail),samples:detail.samples,result,comment,done,exclusion_reason,customer_exemption,auto_comment,
    references:references?.map(({kind,id,label,section})=>({kind,id,label,section}))};
}

// Ignore derived labels and verdicts sent back by the server. These fields are
// recalculated on the exact saved values and cannot be supplied by an editor.
export function checkDetailReceipt(sent:DetailWrite,saved:WorksheetDraft) {
  const rows=saved.execution_details ?? [];
  if (rowKey(sent)!==rowKey(saved) || (saved.matrix_id && saved.matrix_id!==sent.matrix_id) ||
      saved.version!==sent.expected_version+1 || rows.length!==sent.execution_details.length ||
      rows.some((row,i)=>row.detail_id!==sent.execution_details[i].detail_id)) {
    throw new Error('The save receipt does not match this step. Compare the saved details before continuing.');
  }
}

export function parseDetailRows(text:string) {
  const rows=text.replace(/\r\n?/g,'\n').split('\n').filter(row=>!!row.trim());
  if (!rows.length) throw new Error('Paste at least one test name.');
  return rows.map((row,i)=>{
    const cells=row.split('\t').map(value=>value.trim());
    if (!cells[0] || cells.length>4) throw new Error('Check row '+(i+1)+'. Paste Test, Requirement, Step Description and Condition only.');
    const [test,requirement,description,condition]=cells;
    return newDetail({test,requirement,description,condition});
  });
}

export function suggestedAdoption(parent:WorksheetRow,details:ExecutionDetail[]) {
  const normalize=(name:string)=>name.replace(/\s+/g,' ').trim().toLowerCase();
  const name=normalize(parent.test);
  const exact=details.filter(d=>normalize(d.test)===name);
  if (exact.length) return exact.length===1?exact[0].detail_id:'';
  const bare=name.replace(/\s*\([^)]+\)\s*$/,'');
  const candidates=details.filter(d=>normalize(d.test)===bare);
  return candidates.length===1?candidates[0].detail_id:'';
}

const mutable=['result','comment','done','auto_comment','exclusion_reason','customer_exemption','references'] as const;
function sameLayout(left:ExecutionDetail[],right:ExecutionDetail[]) {
  return left.length===right.length && left.every((row,i)=>row.detail_id===right[i].detail_id &&
    (row.samples || '')===(right[i].samples || '') &&
    JSON.stringify(stepFields(row))===JSON.stringify(stepFields(right[i])));
}

// Only a local insertion can be combined with another window's readings.
// Never carry old results across a retest, a change to the plan or a new layout.
export function withSavedReadings(base:WorksheetDraft,mine:ExecutionDetail[],latest:WorksheetDraft) {
  const original=base.execution_details;
  const saved=latest.execution_details;
  if (!original?.length || !saved || latest.version<=base.version || rowKey(base)!==rowKey(latest) ||
      !base.step_id || !base.execution_scope_id || base.matrix_id!==latest.matrix_id ||
      base.step_id!==latest.step_id || base.execution_scope_id!==latest.execution_scope_id ||
      !!base.expand_record!==!!latest.expand_record || !sameLayout(original,saved)) return;
  const byId=new Map(saved.map(row=>[row.detail_id,row]));
  const retained=mine.filter(row=>byId.has(row.detail_id));
  if (retained.length===mine.length || !sameLayout(original,retained) ||
      retained.some((row,i)=>JSON.stringify(inputOnly(row))!==JSON.stringify(inputOnly(original[i]))) ||
      mine.some(row=>!byId.has(row.detail_id) && detailHasData(row))) return;
  return mine.map(row=>byId.get(row.detail_id) ?? row);
}

// Never assign by name or order. Reapply only the fields changed locally,
// keeping the saved values for independent edits in the same list.
export function mergeDetailInput(base:ExecutionDetail[],mine:ExecutionDetail[],saved:ExecutionDetail[]) {
  if (!sameLayout(base,mine) || !sameLayout(base,saved)) return;
  if (mine.some((row,i)=>row.customer_exemption && row.customer_exemption!==base[i].customer_exemption &&
      row.result!==saved[i].result && saved[i].result!==base[i].result)) return;
  return saved.map((row,i)=>{
    const result={...row};
    for(const key of mutable) {
      if (JSON.stringify(mine[i][key])!==JSON.stringify(base[i][key])) Object.assign(result,{[key]:mine[i][key]});
    }
    return result;
  });
}
