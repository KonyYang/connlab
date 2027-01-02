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
// A focused typing session is one Undo action, even across autosaves.
export class QuickHistory {
  private stack:Edit[]=[];
  private typing=false;
  add(edit:Edit,typing:boolean) {
    const last=this.stack.at(-1);
    if (this.typing && typing && last?.field===edit.field &&
        rowKey(last.after)===rowKey(edit.before) && sameText(last.after,edit.before)) {
      last.after=edit.after;
    } else {
      this.stack.push(edit);
      if (this.stack.length>150) this.stack.shift();
    }
    this.typing=typing;
  }
  endTyping(){this.typing=false;}
  clear(){this.stack=[];this.endTyping();}
  peek(group:string,entries:Map<string,Entry>) {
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
        !sameText(entry.value,latest.after)) return;
    return latest;
  }
  take(group:string,entries:Map<string,Entry>) {
    if (!this.peek(group,entries)) {
      if (this.stack.at(-1)?.after.group_id===group) this.clear();
      return;
    }
    this.endTyping();
    return this.stack.pop();
  }
}
