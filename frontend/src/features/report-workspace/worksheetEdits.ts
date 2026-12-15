import {ApiRequestError} from '../../api/client';
import {
  confirmWorksheetResult, getWorksheetDrafts, saveWorksheetDraft, type Outcome,
  type WorksheetBase, type WorksheetConfirmation, type WorksheetDraft, type WorksheetDrafts,
  type WorksheetIdentity, type WorksheetText, type WorksheetWrite,
} from '../../api/resultsWorksheet';
import {runtimeSessionStorage as tab} from '../../runtimeEnvironment';

export type Row = WorksheetIdentity & WorksheetBase & WorksheetText;
type Submission = WorksheetWrite | WorksheetConfirmation;
export type Entry = {
  value: Row;
  saved?: WorksheetDraft;
  status?: 'pending' | 'saving' | 'confirming' | 'failed' | 'conflict' | 'rejected';
  message?: string;
  retry?: Submission;
  latest?: WorksheetDraft;
  needsRefresh?: boolean;
  uncertainWrite?: boolean;
};
export const rowKey = (row: WorksheetIdentity) => JSON.stringify([row.group_id,row.row_id,row.step_token]);
export function rowValues(row:Row):Row {
  const {group_id,row_id,step_token,result,comment,observation,basis,base_result,base_comment} = row;
  return {group_id,row_id,step_token,result,comment,observation,basis,base_result,base_comment};
}
function sameText(a: Row, b: Row) {
  return a.result === b.result && a.comment === b.comment && a.observation === b.observation &&
    a.basis === b.basis && a.base_result === b.base_result && a.base_comment === b.base_comment;
}
function loaded(saved:WorksheetDraft):Entry {
  return {value:rowValues(saved),saved};
}
const messageOf = (cause:unknown) => cause instanceof Error ? cause.message : 'Could not reach the project.';

// Each step coalesces keystrokes independently. A response can advance the saved
// version, but never supply the current input when the user has typed ahead.
export class WorksheetEdits {
  private sending=false;
  private writes: Array<()=>Promise<void>>=[];
  private entries = new Map<string,Entry>();
  private timers = new Map<string,number>();
  private listeners = new Set<()=>void>();
  private composing = new Set<string>();
  private readonly backup: string;
  constructor(readonly data: WorksheetDrafts) {
    this.backup = 'worksheet-unsent:' + JSON.stringify([data.project_id,data.matrix_id]);
    for (const row of data.rows) {
      if (this.entries.has(rowKey(row))) throw new Error('Duplicate draft identity. Check the project.');
      this.entries.set(rowKey(row), loaded(row));
    }
    this.recover();
  }
  get snapshot() {return this.entries;}
  subscribe = (notify:()=>void) => {
    this.listeners.add(notify);
    return () => {this.listeners.delete(notify);};
  };
  stop() {
    for (const timer of this.timers.values()) window.clearTimeout(timer);
    this.timers.clear();
    this.listeners.clear();
    this.writes=[];
  }
  private recover() {
    // This is a tab-local safety copy of unacknowledged input only. A reload
    // must never replay a confirmation or automatically resolve two versions.
    let raw;
    try {raw=tab.getItem(this.backup);} catch {return;}
    if (!raw) return;
    const copies:{value:Row;version:number}[] = JSON.parse(raw);
    for (const {value,version} of copies) {
      const key=rowKey(value);
      const saved=this.entries.get(key)?.saved;
      if (saved && sameText(saved,value)) continue;
      if ((saved?.version ?? 0) !== version) {
        this.entries.set(key,{value,saved,status:'conflict',latest:saved,message:'A different version was saved.'});
      } else {
        this.entries.set(key,{value,saved,status:'failed',message:'Unsent input recovered. Check it before retrying.'});
      }
    }
  }
  private update(key:string, entry?:Entry) {
    this.entries=new Map(this.entries);
    if (entry) this.entries.set(key,entry);
    else this.entries.delete(key);
    if (!this.listeners.size) return;
    const pending=Array.from(this.entries.values()).filter(e=>e.status)
      .map(e=>({value:e.value,version:e.saved?.version ?? 0}));
    try {
      if (pending.length) tab.setItem(this.backup,JSON.stringify(pending));
      else tab.removeItem(this.backup);
    } catch { /* The leave guard still protects live input when storage is disabled. */ }
    for (const notify of this.listeners) notify();
  }
  compose(key:string,active:boolean) {
    if (active) this.composing.add(key);
    else {
      this.composing.delete(key);
      if (this.entries.get(key)?.status==='pending') this.schedule(key);
    }
  }
  change(value:Row) {
    const key=rowKey(value);
    const current=this.entries.get(key);
    if (current?.needsRefresh || current?.status==='confirming' || current?.status==='conflict') return;
    const saving=current?.status==='saving';
    if (!saving && current?.saved && !current.uncertainWrite && sameText(value,current.saved) && !current.retry) {
      this.update(key,loaded(current.saved));
      return;
    }
    this.update(key,{value,saved:current?.saved,uncertainWrite:current?.uncertainWrite,status:saving?'saving':'pending'});
    if (!saving && !this.composing.has(key)) this.schedule(key);
  }
  private schedule(key:string) {
    window.clearTimeout(this.timers.get(key));
    this.timers.set(key,window.setTimeout(()=>this.flush(key),350));
  }
  flush(key:string) {
    window.clearTimeout(this.timers.get(key));
    this.timers.delete(key);
    const entry=this.entries.get(key);
    if (entry?.status==='pending' && !this.composing.has(key)) this.send(entry);
  }
  retry(key:string) {
    const entry=this.entries.get(key);
    if (entry?.status==='failed') this.send(entry,entry.retry);
  }
  discard(key:string) {
    const entry=this.entries.get(key);
    if (entry?.status==='failed' || entry?.status==='rejected' || entry?.status==='conflict') {
      const saved=entry.latest ?? entry.saved;
      // A missing acknowledgement can hide a committed edit. Never restore
      // a previously signed result until the project has been rechecked.
      if (!entry.latest && (entry.status==='conflict' || entry.status==='failed' || entry.uncertainWrite)) {
        this.update(key,{value:saved ? rowValues(saved) : {...entry.value,
          result:entry.value.base_result,comment:entry.value.base_comment,observation:''},needsRefresh:true});
      } else this.update(key,saved && loaded(saved));
    }
  }
  keepMine(key:string) {
    const entry=this.entries.get(key);
    if (entry?.status!=='conflict' || !entry.latest || entry.latest.basis!==entry.value.basis) return;
    this.send({value:entry.value,saved:entry.latest});
  }
  confirm(value:Row,outcome:Outcome,confirmed_by:string) {
    const key=rowKey(value);
    const entry=this.entries.get(key);
    if (entry?.needsRefresh || this.composing.has(key) || (entry?.status && entry.status!=='pending' && entry.status!=='rejected')) return;
    const next={value,saved:entry?.saved};
    this.send(next,{...this.request(next),outcome,confirmed_by});
  }
  private request(entry:Entry):WorksheetWrite {
    return {...rowValues(entry.value),matrix_id:this.data.matrix_id,
      expected_version:entry.saved?.version ?? 0,request_id:crypto.randomUUID()};
  }
  private send(entry:Entry,request:Submission=this.request(entry)) {
    this.update(rowKey(entry.value),{value:entry.value,saved:entry.saved,uncertainWrite:entry.uncertainWrite,
      status:'outcome' in request?'confirming':'saving'});
    this.writes.push(()=>this.transmit(entry,request));
    void this.drain();
  }
  private async drain() {
    // Registry locking is project-wide, including the automatic snapshot.
    // Do not let Enter on the next row compete with the preceding POST.
    if (this.sending) return;
    this.sending=true;
    try {
      while (this.writes.length) await this.writes.shift()!();
    } finally {
      this.sending=false;
    }
  }
  private async transmit(entry:Entry,request:Submission) {
    const key=rowKey(entry.value);
    const id=this.data.project_id;
    const confirm='outcome' in request;
    try {
      const saved=confirm ? await confirmWorksheetResult(id,request) : await saveWorksheetDraft(id,request);
      const unchanged=entry.saved && saved.version===entry.saved.version &&
        sameText(saved,entry.saved) && saved.decision?.outcome===entry.saved.decision?.outcome &&
        saved.decision?.confirmed_by===entry.saved.decision?.confirmed_by &&
        saved.decision?.confirmed_at===entry.saved.decision?.confirmed_at;
      const validDecision=confirm ? saved.decision?.outcome===request.outcome &&
        saved.decision.confirmed_by===request.confirmed_by : unchanged || !saved.decision;
      if (!validDecision || rowKey(saved)!==key || !sameText(saved,request) ||
          (!unchanged && saved.version!==request.expected_version+1)) {
        throw new Error('The response does not match the submitted draft. Recheck the step.');
      }
      const value=this.entries.get(key)!.value;
      if (sameText(value,saved)) this.update(key,loaded(saved));
      else {
        this.update(key,{value,saved,status:'pending'});
        if (this.listeners.size) this.flush(key);
      }
    } catch (cause) {
      const value=this.entries.get(key)!.value;
      const message=messageOf(cause);
      const status=cause instanceof ApiRequestError ? cause.status : 0;
      const detail=cause instanceof ApiRequestError ? cause.detail : null;
      const busy=detail && typeof detail==='object' && 'code' in detail && detail.code==='project_registry_busy';
      if (status===409 && !busy) {
        let latest;
        try {
          const remote=await getWorksheetDrafts(id,this.data.matrix_id);
          if (remote.project_id===id && remote.matrix_id===this.data.matrix_id) {
            latest=remote.rows.find(r=>rowKey(r)===key && r.version>request.expected_version);
          }
        } catch { /* Matrix may have been superseded. Keep local text available. */ }
        this.update(key,{value:this.entries.get(key)!.value,saved:entry.saved,status:'conflict',latest,message});
      } else {
        const rejected=confirm && status===422;
        this.update(key,{value,saved:entry.saved,status:rejected?'rejected':'failed',message,
          uncertainWrite:!rejected || entry.uncertainWrite,
          retry:sameText(value,request) && !rejected ? request : undefined});
      }
    }
  }
}
