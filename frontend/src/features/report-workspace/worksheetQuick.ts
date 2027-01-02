import {temperatureSuggestion} from './worksheetCurrent';
import type {TemperatureCheck,WorksheetRow} from '../../api/resultsWorksheet';
import type {Entry} from './worksheetEdits';
import {rowKey,sameText,type Row} from './worksheetReplies';

export type Field='result'|'comment';
export type QuickStatus={
  reading?:TemperatureCheck; resultConflict?:string;
  fact?:import('../../api/client').StepStatus;
  roundPending?:boolean; reviewCurrent?:boolean; preview:boolean; confirmed:boolean; temperature:boolean;
};
export function quickHints(status:QuickStatus,step:WorksheetRow,entry:Entry|undefined,
  value:Row,suggest:boolean):Partial<Record<Field,string>> {
  const saved=entry?.saved;
  if (!status.preview || status.confirmed || step.execution_issue || value.comment || value.base_comment ||
      entry?.needsRefresh || entry?.status && !['pending','saving'].includes(entry.status) ||
      saved?.retest_review || saved?.revocation || saved?.quick_issue || saved?.body_basis_review ||
      saved?.word_state==='conflict' || saved?.word_state==='outdated' || saved?.suggestion_id ||
      saved?.body_fields?.comment==='clear' || value.observation_mode==='separate') return {};
  if (status.temperature) {
    return temperatureSuggestion(value,entry,status.reading)?{comment:'Pass'}:{};
  }
  if (!step.qualitative || step.metrics?.length || !step.normal_result || value.base_result || saved?.decision ||
      saved?.measurement_id || saved?.body_written || saved?.word_state==='written') return {};
  if (!entry && !value.result && !value.observation && suggest) return {result:step.normal_result,comment:'Pass'};
  return {};
}

type Edit={before:Row;after:Row;field:Field;initial:boolean};
// Synthetic accepts do not enter the browser's native undo stack. Record edits
// following them in the mounted worksheet only, never a Tested or review command.
export class QuickHistory {
  private stack:Edit[]=[];
  add(edit:Edit,synthetic:boolean) {
    if (!synthetic && !this.stack.length) return;
    this.stack.push(edit);
    if(this.stack.length>150)this.stack.shift();
  }
  clear(){this.stack=[];}
  take(group:string,entries:Map<string,Entry>) {
    const latest=this.stack.at(-1);
    if(!latest || latest.after.group_id!==group) return;
    const entry=entries.get(rowKey(latest.after));
    // A previous signature belongs to the saved version, not to an edit
    // still in the local queue. Undo may restore the text before this edit,
    // but must never roll back a received signature or execution event.
    const editing=entry?.status==='pending' || entry?.status==='saving';
    if (!entry || entry.needsRefresh || entry.uncertainWrite ||
        !editing && (entry.saved?.decision || entry.saved?.body_written || entry.saved?.word_state==='written') ||
        entry.status && !editing ||
        !sameText(entry.value,latest.after)) {
      this.clear();
      return;
    }
    return this.stack.pop();
  }
}
