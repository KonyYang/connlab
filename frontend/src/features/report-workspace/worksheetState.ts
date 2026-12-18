import type {WorksheetAdoption, WorksheetDraft, WorksheetReceipt, WorksheetWord} from '../../api/resultsWorksheet';

// Only pass a professional decision after matching its source, step and baseline.
// The overview's lightweight "linked" hint can never stand in for that check.
export function resultState(row?:WorksheetDraft, professional=false) {
  const review=row?.word_state==='conflict' || row?.word_state==='outdated';
  const outcome=review ? undefined : row?.decision?.outcome;
  const signed=!review && (professional || (!!outcome && outcome!=='pending'));
  const source=professional?'measurement':row?.revocation?'withdrawn':row?.decision?'decision':
    row?.suggestion_id?'suggestion':row?'draft':'none';
  return {source,outcome,review,signed,written:signed && !professional && row?.word_state==='written'};
}

// Publication is a report-level operation. Never constrain its count to the visible group.
export function worksheetAction(approval:WorksheetAdoption|undefined, status:WorksheetWord['status']|undefined,
    busy:boolean) {
  const count=approval?.ready ?? 0;
  if (!approval || busy || !status || approval.write_blocker && status==='current') {
    return {action:'blocked',count:0,feedback:approval?.message};
  }
  if (status==='none' || status==='preparing') {
    return {action:'prepare',count,feedback:count?'Create report to write confirmed results':approval.message};
  }
  if (status!=='current') return {action:'blocked',count:0,feedback:approval.message};
  if (count && approval.can_save && approval.token) {
    return {action:'write',count,feedback:count+' ready to write'};
  }
  if (approval.outdated || approval.conflicts) return {action:'review',count:0,
    feedback:approval.outdated?'Previous results in Word · Review again':'Review Word differences before saving'};
  return {action:'idle',count:0,feedback:approval.written ? approval.written+' written to Word':
    approval.message || 'Confirm a result first.'};
}

export function matchesPublication(receipt:WorksheetReceipt,
    state:{project_id:string;revision:number;outputs:{output_id:string}[]},project:string,token:string) {
  return !!token && token===receipt.token && !!receipt.plan_id && !!receipt.output_id && state.project_id===project &&
    state.revision===receipt.revision && state.outputs.at(-1)?.output_id===receipt.output_id;
}
