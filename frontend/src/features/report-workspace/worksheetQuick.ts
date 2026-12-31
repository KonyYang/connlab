import {temperatureSuggestion} from './worksheetCurrent';
import {checkQuickStep} from '../../api/resultsWorksheet';
import type {TemperatureCheck,QuickFillSource, WorksheetBatch, WorksheetRow} from '../../api/resultsWorksheet';
import type {Entry} from './worksheetEdits';
import {rowKey,sameText,sameSource,type Row} from './worksheetReplies';

export type Field='result'|'comment';
export type QuickStatus={
  direct?:boolean; reading?:TemperatureCheck; resultConflict?:string;
  roundPending?:boolean; reviewCurrent?:boolean; preview:boolean; eligible:boolean; confirmed:boolean; temperature:boolean;
  revision:number; managementRevision:number; scope:string;
};
export type QuickLookup=(identity:string)=>QuickStatus;

export function batchTesting(rows:Row[],lookup:QuickLookup):WorksheetBatch['testing'] {
  const first=lookup(rowKey(rows[0]));
  const scopes:Record<string,string>=Object.create(null);
  if (!Number.isSafeInteger(first.revision) || !Number.isSafeInteger(first.managementRevision)) return;
  for (const row of rows) {
    const current=lookup(rowKey(row));
    if (!current.eligible || !current.scope || current.revision!==first.revision ||
        current.managementRevision!==first.managementRevision ||
        scopes[row.group_id] && scopes[row.group_id]!==current.scope) return;
    scopes[row.group_id]=current.scope;
  }
  return {revision:first.revision,management_revision:first.managementRevision,scopes};
}

export function quickSource(status:QuickStatus,review?:string,field:Field='result'):QuickFillSource|undefined {
  if (!status.eligible || !status.scope || !review || status.revision<0 || status.managementRevision<0 || !Number.isSafeInteger(status.revision) ||
      !Number.isSafeInteger(status.managementRevision)) return;
  return {revision:status.revision,management_revision:status.managementRevision,scope:status.scope,review_token:review,field};
}

function riseHint(step:WorksheetRow,input:string) {
  // Display filter only. The server must still verify the source, current and all samples.
  const limit=/^<\s*(\d+(?:\.\d+)?)\s*°\s*C$/u.exec(step.requirement.normalize('NFKC').trim());
  const reading=/^(\d+(?:\.\d+)?)\s*°\s*C$/u.exec(input.normalize('NFKC').trim());
  return !!(limit && reading && Number(reading[1])<Number(limit[1]));
}

export function quickHints(status:QuickStatus,step:WorksheetRow,entry:Entry|undefined,
  value:Row,suggest:boolean,reviewToken?:string):Partial<Record<Field,string>> {
  const saved=entry?.saved;
  if (!status.preview || status.confirmed || step.execution_issue || value.comment || value.base_comment ||
      entry?.quickWarning || entry?.needsRefresh || entry?.status && !['pending','saving'].includes(entry.status) ||
      saved?.retest_review || saved?.revocation || saved?.quick_issue || saved?.body_basis_review ||
      saved?.word_state==='conflict' || saved?.word_state==='outdated' || saved?.suggestion_id ||
      saved?.body_fields?.comment==='clear' || value.observation_mode==='separate') return {};
  if (status.temperature) {
    if (status.direct) return temperatureSuggestion(value,entry,status.reading)?{comment:'Pass'}:{};
    return riseHint(step,value.result) && !value.base_result && !saved?.body_written && !saved?.measurement_id &&
      !saved?.decision && saved?.word_state!=='written' ? {comment:'Pass'} : {};
  }
  if (!step.qualitative || step.metrics?.length || !step.normal_result || value.base_result || saved?.decision ||
      saved?.measurement_id || saved?.body_written || saved?.word_state==='written') return {};
  if (!entry && !value.result && !value.observation && suggest) return {result:step.normal_result,comment:'Pass'};
  if (entry?.quick?.field==='result' && sameSource(entry.quick,quickSource(status,reviewToken)) &&
      value.result===step.normal_result && value.observation_mode==='result' && value.observation===value.result)
    return {comment:'Pass'};
  return {};
}

export function canWithdraw(entry:Entry | undefined,status:QuickStatus,reviewToken?:string) {
  const saved=entry?.saved;
  return !!(entry?.quick?.field==='comment' && entry.value.comment==='Pass' &&
    !entry.value.base_comment && !entry.value.base_result && !entry.uncertainWrite &&
    !saved?.quick_issue && !saved?.decision && !saved?.revocation && !saved?.measurement_id &&
    !saved?.body_written && !saved?.body_manual && !saved?.retest_review &&
    saved?.word_state!=='written' && saved?.word_state!=='outdated' && saved?.word_state!=='conflict' &&
    sameSource(entry.quick,quickSource(status,reviewToken,'comment')));
}

type Edit={before:Row;after:Row;field:Field;prior?:QuickFillSource;source?:QuickFillSource;initial:boolean;restoring?:boolean;check?:AbortController};

// Reserve the operator's undo order, never a draft value. Browser events alone
// cannot detect an execution change in another browser profile.
export async function verifyComment(project:string,matrix:string,before:Row,source:QuickFillSource,control:AbortController,restoreVersion?:number) {
  const timer=window.setTimeout(()=>control.abort(),8000);
  try {
    const current=await checkQuickStep(project,matrix,before,control.signal,restoreVersion);
    return !control.signal.aborted && current.project_id===project && current.matrix_id===matrix &&
      rowKey(current)===rowKey(before) && sameSource({...current,field:'comment'},source);
  } catch {
    return false;
  } finally {
    window.clearTimeout(timer);
  }
}

// Synthetic accepts do not enter the browser's native undo stack. Record edits
// following them in the mounted worksheet only, never a Tested or review command.
export class QuickHistory {
  private stack:Edit[]=[];
  add(edit:Edit,synthetic:boolean) {
    if (!synthetic && !edit.prior && !this.stack.length) return;
    this.stack.push(edit);
    if(this.stack.length>150)this.stack.shift()?.check?.abort();
  }
  has(check:AbortController){return this.stack.some(item=>item.check===check);}
  checking(key?:string) {
    return this.stack.some(item=>item.check && (!key || rowKey(item.before)===key));
  }
  cancel(key?:string) {
    if (!this.checking(key)) return false;
    this.stack=this.stack.filter(item=>{
      if(!item.check || key && rowKey(item.before)!==key) return true;
      item.check.abort();
      return false;
    });
    return true;
  }
  finish(check:AbortController,accept:boolean) {
    const index=this.stack.findIndex(item=>item.check===check);
    if (index<0) return;
    const last=index===this.stack.length-1;
    if (accept) delete this.stack[index].check;
    else this.stack.splice(index,1);
    return {last};
  }
  clear(){this.cancel();this.stack=[];}
  take(group:string,entries:Map<string,Entry>) {
    const latest=this.stack.at(-1);
    if(!latest || latest.after.group_id!==group) return;
    if (latest.check && !latest.restoring) return this.stack.pop();
    // A second Undo can go straight past a pending restoration to the
    // preceding edit of this cell. Never materialize the intermediate Pass.
    const entry=entries.get(rowKey(latest.after));
    if (latest.check) {
      const prior=this.stack.at(-2);
      if (!prior || prior.check || rowKey(prior.after)!==rowKey(latest.after) ||
          !sameText(prior.after,latest.after) || !sameSource(prior.source,latest.source) ||
          !entry || entry.needsRefresh || entry.uncertainWrite || entry.saved?.decision ||
          entry.status && !['pending','saving'].includes(entry.status) ||
          !sameText(entry.value,latest.before) || !sameSource(entry.quick,latest.prior)) return latest;
      latest.check.abort();
      this.stack.pop();
      return this.stack.pop();
    }
    // A previous signature belongs to the saved version, not to an edit
    // still in the local queue. Undo may restore the text before this edit,
    // but must never roll back a received signature or execution event.
    const editing=entry?.status==='pending' || entry?.status==='saving';
    if (!entry || entry.needsRefresh || entry.uncertainWrite ||
        !editing && (entry.saved?.decision || entry.saved?.body_written || entry.saved?.word_state==='written') ||
        entry.status && !editing ||
        !sameText(entry.value,latest.after) || !sameSource(entry.quick,latest.source)) {
      this.clear();
      return;
    }
    return this.stack.pop();
  }
}
