import {ApiRequestError} from '../../api/client';
import {
  getWorksheetDrafts, retryWorksheetSnapshot, saveWorksheetDraft, saveWorksheetDetails,
  type DetailWrite, type ExecutionDetail,
  type WorksheetDraft,
  type WorksheetDrafts, type WorksheetIdentity, type WorksheetWrite,
} from '../../api/resultsWorksheet';
import {runtimeLocalStorage, runtimeSessionStorage as tab} from '../../runtimeEnvironment';
import {checkWrite, rowKey, rowValues, sameText, type Row} from './worksheetReplies';
import {combineFields,independentEdit} from './concurrentWorksheet';
import {checkDetailReceipt,inputOnly,mergeDetailInput} from './executionDetails';
import {QuickHistory,type Field} from './worksheetQuick';

export {rowKey,rowValues,type Row};
const backupKey=(project:string,matrix:string)=>'worksheet-unsent:'+JSON.stringify([project,matrix]);

// A reload can land on a different chapter. Do not let that hide a pending
// replacement or clear of an older signed row from the document planner.
export function retainedWorksheetInput(project:string,matrix:string) {
  if (!matrix) return [];
  const raw=tab.getItem(backupKey(project,matrix));
  if (!raw) return [];
  const copies:{value:Row;version:number}[]=JSON.parse(raw);
  return copies.map(({value,version})=>({...rowValues(value),version}));
}
type LocalInput = {
  detailWrite?:DetailWrite;
  value:Row;version:number;commentEdited?:boolean;resultSelected?:boolean;
  applicability?:WorksheetWrite['applicability'];exclusion_reason?:string;request_id?:string;
};
// Only a server readback can identify owned Word text. It conveys no decision
// and is deliberately omitted by rowValues on every write.
type ProjectedDraft = WorksheetDraft & {
  body_fields?:Partial<Record<'result'|'comment','set'|'clear'>>;
  body_written?:boolean;
  body_manual?:boolean;
  body_basis_review?:boolean;
  measurement_id?:string;
};
export function candidateOnly(draft?:ProjectedDraft) {
  return !!(draft && !draft.decision && !draft.body_written &&
    (draft.measurement_id || draft.suggestion_id && !draft.body_fields));
}
export type Entry = {
  detailWrite?:DetailWrite;
  detachedDetail?:boolean;
  commentEdited?:boolean;
  resultSelected?:boolean;
  value: Row;
  saved?: ProjectedDraft;
  status?: 'pending' | 'saving' | 'failed' | 'conflict' | 'rejected';
  message?: string;
  retry?: WorksheetWrite;
  latest?: WorksheetDraft;
  savedChoice?: Row;
  compareDraft?: boolean;
  checkingDraft?: boolean;
  needsRefresh?: boolean;
  recheckInput?: boolean;
  correctable?:boolean;
  uncertainWrite?: boolean;
};
export function conflictLocked(entry?:Entry) {
  return entry?.status==='conflict' && (!entry.correctable || !!entry.latest || !!entry.uncertainWrite);
}

function editValues(row:Row) {
  return {...rowValues(row),...(row.customer_exemption!==undefined && {customer_exemption:row.customer_exemption})};
}
function pendingInput({value,commentEdited}:Entry,sent:WorksheetWrite,saved:WorksheetDraft) {
  return {...value,
    ...(!commentEdited && sent.comment===value.comment && {comment:saved.comment}),
    ...(sent.customer_exemption===value.customer_exemption && {customer_exemption:saved.customer_exemption}),
  };
}
function loaded(saved:WorksheetDraft):Entry {
  return {value:editValues(saved),saved};
}
function observation(value:Row) {
  return value.observation_mode==='result'?{...value,observation:value.result}:value;
}
const messageOf = (cause:unknown) => cause instanceof Error ? cause.message : 'Could not reach the project.';
function failure(cause:unknown) {
  const status=cause instanceof ApiRequestError?cause.status:0;
  const detail=cause instanceof ApiRequestError?cause.detail:null;
  const busy=detail && typeof detail==='object' && 'code' in detail && detail.code==='project_registry_busy';
  return {message:messageOf(cause),conflict:status===409 && !busy,status,retryable:!!busy || !status || status>=500};
}

// Both entry points use this queue. At most one request is in flight per
// worksheet. Never freeze a queued autosave payload until its turn to send.
export class WorksheetEdits {
  matrixMoved=false;
  renumberedStep?:WorksheetIdentity;
  private readonly history=new QuickHistory();
  onCellAction?:(value:Row,field:Field,latest?:boolean)=>void;
  // Per-mounted-editor acknowledgements only. Loading a remote row never emits one.
  onAuthored?:(receipt:import('../../api/reportPreview').DraftReceipt)=>void;
  private recordAuthored(sent:(WorksheetWrite|DetailWrite)[], saved:WorksheetDraft[]) {
    if (!this.onAuthored) return;
    const requests=new Map(sent.map(item=>[rowKey(item),item]));
    for (const row of saved) {
      const item=requests.get(rowKey(row));
      if (item && row.version===item.expected_version+1) {
        const {group_id,row_id,step_token,version}=row;
        this.onAuthored({group_id,row_id,step_token,version,request_id:item.request_id});
      }
    }
  }
  private sending=false;
  private stopped=false;
  private writes: Array<()=>Promise<void>>=[];
  private entries = new Map<string,Entry>();
  private idle?: number;
  private deadline?: number;
  private due=false;
  private previewing=false;
  private listeners = new Set<()=>void>();
  private composing = new Set<string>();
  private readonly backup: string;
  private readonly warning: string;
  snapshotFailed=false;
  snapshotBusy=false;
  applying=false;

  constructor(readonly data: WorksheetDrafts,readonly matrixRevision?:number,
      private readonly detailBasis?:string) {
    this.backup = backupKey(data.project_id,data.matrix_id);
    this.warning='worksheet-snapshot:'+data.project_id;
    try {this.snapshotFailed=runtimeLocalStorage.getItem(this.warning)==='failed';} catch { /* Storage may be disabled. */ }
    for (const row of data.rows) {
      if (this.entries.has(rowKey(row))) throw new Error('Duplicate draft identity. Check the project.');
      this.entries.set(rowKey(row), loaded(row));
    }
    this.recover();
  }
  get snapshot() {return this.entries;}
  get planBlocked() {
    if (!this.data.editable) return this.data.reason || 'Open the current report to edit this step.';
    if (!this.data.plan_editable) return this.data.plan_blocked || 'Open Matrix to check the current plan before editing.';
  }
  get detailsBlocked() {
    if (this.data.current_execution===false) return 'Recheck the current Matrix before editing execution details.';
    // Older worksheet replies granted both actions through the single plan flag.
    if (!this.data.editable || this.data.details_editable===undefined) return this.planBlocked;
    if (!this.data.details_editable) return this.data.details_blocked || 'Review this step in Details before adding execution details.';
  }
  savedOnUpdatedMatrix(step?:WorksheetIdentity) {
    this.renumberedStep=step;
    this.matrixMoved=true;
    this.publish();
  }
  get canRefreshRows() {return !this.matrixMoved && !this.locked && !this.pending && !this.previewing;}
  // Only take newer rows on the very same internal body and engineering basis.
  // Never replace the queue, its input elements, local changes or the undo state
  // of an edit still in flight because another window announced a draft.
  refreshRows(remote:WorksheetDrafts) {
    const {data}=this;
    if (!this.canRefreshRows || remote.project_id!==data.project_id || remote.matrix_id!==data.matrix_id ||
        !remote.editable || !data.merge_token || data.merge_token!==remote.merge_token ||
        data.adoption?.basis!==remote.adoption?.basis || remote.review_token!==data.review_token) return false;
    if ((data.plan_editable!==remote.plan_editable ||
        data.details_editable!==remote.details_editable ||
        JSON.stringify(data.detail_originals)!==JSON.stringify(remote.detail_originals) ||
        JSON.stringify(data.detail_blocks)!==JSON.stringify(remote.detail_blocks))) return false;
    const fresh=new Map(remote.rows.map(row=>[rowKey(row),row]));
    if (fresh.size!==remote.rows.length) return false;
    for (const [key,entry] of this.entries) {
      const row=fresh.get(key);
      if (!entry.saved || !row || entry.needsRefresh || row.version<entry.saved.version ||
          (row.version===entry.saved.version && !sameText(row,entry.saved))) return false;
    }
    const changes=remote.rows.filter(row=>row.version!==(this.entries.get(rowKey(row))?.saved?.version ?? 0));
    if (changes.length) {
      this.history.clear();
      this.publish(next=>{for (const row of changes) next.set(rowKey(row),loaded(row));});
    }
    return true;
  }
  private get locked() {
    return this.stopped || this.applying || !this.data.editable || this.snapshotBusy;
  }
  subscribe = (notify:()=>void) => {
    this.listeners.add(notify);
    return () => {this.listeners.delete(notify);};
  };
  stop() {
    this.stopped=true;
    this.clearTimers();
    this.listeners.clear();
    this.history.clear();
    this.writes=[];
  }
  private recover() {
    // This is a tab-local safety copy of unacknowledged input only. A reload
    // must never replay a confirmation or automatically resolve two versions.
    let raw;
    try {raw=tab.getItem(this.backup);} catch {return;}
    if (!raw) return;
    const copies:LocalInput[] = JSON.parse(raw);
    let acknowledged=false;
    for (const {value,version,commentEdited,resultSelected,applicability,exclusion_reason,request_id,detailWrite} of copies) {
      const key=rowKey(value);
      const saved=this.entries.get(key)?.saved;
      if (detailWrite) {
        const detachedDetail=detailWrite.matrix_id!==this.data.matrix_id ||
          rowKey(detailWrite)!==key || this.matrixRevision!==undefined && detailWrite.matrix_revision!==this.matrixRevision;
        const conflict=detachedDetail || (saved?.version ?? 0)!==detailWrite.expected_version;
        this.entries.set(key,{value,saved,detailWrite,detachedDetail,status:conflict?'conflict':'failed',latest:conflict?saved:undefined,
          message:conflict?'The saved step changed. Compare its details before continuing.':'Unsent execution details recovered. Check them before retrying.'});
        continue;
      }
      // The result is deliberately unchanged by an applicability command.
      // Equal text alone therefore cannot acknowledge a lost response.
      if (applicability && request_id) {
        if (saved && saved.version>version && (applicability==='exclude'
          ? saved.excluded_from_execution && saved.exclusion_reason===exclusion_reason
          : !saved.excluded_from_execution && saved.decision?.outcome!=='not_applicable')) {
          acknowledged=true;
          continue;
        }
        const retry={...this.request({value,saved}),applicability,exclusion_reason,request_id,expected_version:version};
        const conflict=(saved?.version ?? 0)!==version;
        this.entries.set(key,{value,saved,retry,status:conflict?'conflict':'failed',latest:conflict?saved:undefined,
          message:conflict?'The saved step changed. Compare the applicability in Details.':'Unsent applicability change. Check it before retrying.'});
        continue;
      }
      // Re-selecting the same Result can request a new automatic Comment.
      // Equal text alone does not acknowledge that operation.
      if (saved && !resultSelected && !(commentEdited && (saved.auto_comment || !saved.comment)) && !candidateOnly(saved) &&
          sameText(saved,value)) continue;
      if ((saved?.version ?? 0) !== version) {
        this.entries.set(key,{value,saved,commentEdited,resultSelected,status:'conflict',latest:saved,message:'A different version was saved.'});
      } else {
        this.entries.set(key,{value,saved,commentEdited,resultSelected,status:'failed',message:'Unsent input recovered. Check it before retrying.'});
      }
    }
    if (acknowledged) this.saveLocalInput();
  }
  private update(key:string, entry?:Entry) {
    this.publish(next=>{if(entry) next.set(key,entry);else next.delete(key);});
  }
  private localInput() {
    return Array.from(this.entries.values()).filter(e=>e.status)
      .map(({value,saved,commentEdited,resultSelected,retry,detailWrite})=>({value,version:retry?.applicability?retry.expected_version:saved?.version ?? 0,commentEdited,resultSelected,
        ...(detailWrite && {detailWrite:{...detailWrite,execution_details:detailWrite.execution_details.map(inputOnly)}}),
        ...(retry?.applicability && {applicability:retry.applicability,exclusion_reason:retry.exclusion_reason,request_id:retry.request_id})}));
  }
  get canRecheckInput() {
    const affected=Array.from(this.entries.values()).filter(e=>e.status);
    if (this.locked || this.composing.size || !affected.some(e=>e.recheckInput) ||
        affected.some(e=>e.status!=='conflict')) return false;
    // A reload is safe only if the tab-local recovery copy holds every edit.
    try { return tab.getItem(this.backup)===JSON.stringify(this.localInput()); }
    catch { return false; }
  }
  private publish(apply?:(next:Map<string,Entry>)=>void) {
    if (this.stopped) return;
    this.entries=new Map(this.entries);
    apply?.(this.entries);
    if (!this.listeners.size) return;
    this.saveLocalInput();
    for (const notify of this.listeners) notify();
  }
  private saveLocalInput() {
    const pending=this.localInput();
    try {
      if (pending.length) tab.setItem(this.backup,JSON.stringify(pending));
      else tab.removeItem(this.backup);
    } catch { /* The leave guard still protects live input when storage is disabled. */ }
  }
  get composingInput(){return this.composing.size>0;}
  compose(key:string,active:boolean) {
    // A composition can start and be cancelled without a single change event.
    // Keep the live editor mounted until that interval has ended.
    if (active) {
      const first=!this.composingInput;
      this.composing.add(key);
      if (first) this.publish();
    } else if (this.composing.delete(key)) {
      if (this.entries.get(key)?.status==='pending') this.schedule();
      if (!this.composingInput) this.publish();
    }
  }
  progressEpoch=0;
  editCell(before:Row,field:Field,text:string,options:{menu?:boolean;
    commentStart?:number;resultSelected?:boolean;normalResult?:string;typing?:boolean}={}) {
    const current=this.entries.get(rowKey(before));
    if (this.locked || current?.needsRefresh || conflictLocked(current) ||
        current?.detailWrite || current?.saved?.execution_details?.length) return;
    const saved=current?.saved;
    const historical=saved?.historical_decision;
    const clearComment=(field==='result' && historical && historical.version===saved?.version &&
      text!==before.result && !current?.commentEdited && before.comment===historical.comment) ||
      (field==='result' && saved?.quick_fill?.field==='comment' && before.comment==='Pass' && !current?.commentEdited);
    const after=observation({...before,[field]:text,...(clearComment ? {comment:''}:{}),
      ...(!before.result && options.normalResult && {result:options.normalResult}),
      ...(options.commentStart!==undefined && {commentStart:options.commentStart})});

    this.history.add({before,after,field,initial:!current},!!options.typing);
    this.change(after,field,options.resultSelected);
    if (after.result!==before.result && field==='comment') this.onCellAction?.(after,'result',false);
    if (clearComment) this.onCellAction?.(after,'comment');
    if (options.menu) this.onCellAction?.(after,field);
    return true;
  }
  endCellEdit() {
    this.history.endTyping();
  }
  canUndoCell(group:string) {
    return !this.locked && !this.composing.size && !!this.history.peek(group,this.entries);
  }
  undoCell(group:string) {
    if(this.locked || this.composing.size)return;
    const edit=this.history.take(group,this.entries);
    if (!edit) return;
    const key=rowKey(edit.before);
    const entry=this.entries.get(key)!;
    const next=edit.before;
    if (edit.initial && !entry.saved && entry.status==='pending') this.update(key,undefined);
    else this.change(next,edit.field);
    if (next.comment!==edit.after.comment && edit.field==='result') this.onCellAction?.(next,'comment');
    if (next.result!==edit.after.result && edit.field==='comment') this.onCellAction?.(next,'result',false);
    this.onCellAction?.(next,edit.field);
    return edit;
  }
  change(value:Row,field?:'result'|'comment',resultSelected?:boolean) {
    if (!field) this.history.clear();
    const key=rowKey(value);
    const current=this.entries.get(key);
    if (this.locked || current?.needsRefresh || conflictLocked(current)) return;
    value=observation(value);
    // Only clear a system-supplied verdict on the first edit. A subsequently
    // typed Comment belongs to the engineer even if the same word was used.
    if (!field && current?.saved?.suggestion_id && candidateOnly(current.saved) && sameText(current.value,current.saved) &&
        value.basis===current.saved.basis && value.base_result===current.saved.base_result &&
        value.base_comment===current.saved.base_comment && value.comment===current.saved.comment && !sameText(value,current.saved)) value={...value,comment:''};
    const saving=current?.status==='saving';
    const commentEdited=(field==='comment' || current?.commentEdited) || undefined;
    if (field!=='result' && current?.resultSelected && value.result===current.value.result) resultSelected=true;
    if (!saving && !resultSelected && current?.saved && !(commentEdited && (current.saved.auto_comment || !value.comment)) &&
        !candidateOnly(current.saved) && !current.uncertainWrite && sameText(value,current.saved) &&
        !current.retry) {
      this.update(key,loaded(current.saved));
      return;
    }
    this.update(key,{value,commentEdited,resultSelected,saved:current?.saved,uncertainWrite:current?.uncertainWrite,status:saving?'saving':'pending'});
    if (!saving && !this.composing.has(key)) this.schedule();
  }
  changeDetails(value:Row,revision:number,details:ExecutionDetail[],options:
    Pick<DetailWrite,'adopt_into'|'expected_done'|'original_into'|'original_result'|'original_comment'|'original_condition'|'expand_record'> &
    {apply?:boolean}={}) {
    const key=rowKey(value);
    const current=this.entries.get(key);
    const saving=current?.status==='saving';
    if (this.detailsBlocked || this.locked || this.matrixMoved || current?.needsRefresh ||
        current?.detachedDetail || this.matrixRevision!==undefined && revision!==this.matrixRevision ||
        conflictLocked(current) ||
        (current?.status && !current.detailWrite) || options.apply && saving) return false;
    this.history.clear();
    const {group_id,row_id,step_token}=value;
    const detailWrite:DetailWrite={group_id,row_id,step_token,matrix_id:this.data.matrix_id,matrix_revision:revision,
      execution_details:details,request_id:crypto.randomUUID(),expected_version:current?.saved?.version ?? 0,
      adopt_into:options.adopt_into ?? current?.detailWrite?.adopt_into,
      expected_done:options.expected_done ?? current?.detailWrite?.expected_done,
      ...(options.original_into && {original_into:options.original_into,original_result:options.original_result,
        original_comment:options.original_comment,original_condition:options.original_condition}),
      expand_record:options.expand_record ?? current?.detailWrite?.expand_record ?? current?.saved?.expand_record ?? false};
    this.update(key,{value,saved:current?.saved,detailWrite,status:saving?'saving':'pending'});
    if (options.apply) this.queueDetails(detailWrite);
    else if (!saving && !this.composing.has(key)) this.schedule();
    return true;
  }
  keepDetailChanges(key:string) {
    const entry=this.entries.get(key);
    if (!entry?.detailWrite || this.detailsBlocked || this.locked || this.matrixMoved || entry.status!=='conflict' || !entry.latest ||
        !entry.saved || entry.saved.version>=entry.latest.version) return;
    const {detailWrite,latest,saved}=entry;
    const merged=mergeDetailInput(saved.execution_details ?? [],detailWrite.execution_details,latest.execution_details ?? []);
    if (!merged) return;
    const request={...detailWrite,request_id:crypto.randomUUID(),expected_version:latest.version,execution_details:merged,
      expand_record:detailWrite.expand_record===saved.expand_record?latest.expand_record:detailWrite.expand_record};
    this.update(key,{...loaded(latest),detailWrite:request,status:'pending'});
    this.queueDetails(request);
  }
  private queueDetails(request:DetailWrite) {
    const key=rowKey(request);
    const current=this.entries.get(key);
    if (!current || current.detailWrite!==request || current.detachedDetail || this.detailsBlocked || this.matrixMoved) return;
    this.update(key,{value:current.value,saved:current.saved,detailWrite:request,status:'saving'});
    this.writes.push(async()=>{
      try {
        const receipt=await saveWorksheetDetails(this.data.project_id,{...request,
          execution_details:request.execution_details.map(inputOnly)});
        if (this.stopped) return;
        checkDetailReceipt(request,receipt);
        // /details returns observations without the report projection. Keep the
        // verified parent cells as comparison data only, never as new results.
        const {basis,base_result,base_comment}=current.value;
        const saved=this.detailBasis && basis===this.detailBasis &&
          (this.data.details_editable || !base_result && !base_comment) &&
          receipt.basis==='none' && !receipt.base_result && !receipt.base_comment ?
          {...receipt,basis,base_result,base_comment}:receipt;
        this.recordSnapshot(saved.snapshot_failed);
        this.recordAuthored([request],[saved]);
        this.progressEpoch++;
        const latest=this.entries.get(key)?.detailWrite;
        if (!latest || latest===request) this.update(key,loaded(saved));
        else {
          // A keystroke while saving belongs to the acknowledged version.
          const rows=mergeDetailInput(request.execution_details,latest.execution_details,saved.execution_details ?? []);
          this.update(key,{...loaded(saved),detailWrite:{...latest,adopt_into:undefined,
            execution_details:rows ?? latest.execution_details,expected_version:saved.version},status:'pending'});
          if (!this.composing.has(key)) this.schedule();
        }
      } catch (cause) {
        const {message,conflict,retryable}=failure(cause);
        const remote=conflict || retryable ? await this.latestRows():undefined;
        const latest=remote?.get(key);
        const changed=latest && latest.version>request.expected_version ? latest : undefined;
        const entry=this.entries.get(key);
        if (!entry?.detailWrite || this.stopped) return;
        this.update(key,{...entry,status:changed || conflict?'conflict':retryable?'failed':'rejected',
          latest:changed,message,correctable:!changed && conflict,uncertainWrite:retryable && !remote});
      }
    });
    void this.drain();
  }
  private clearTimers() {
    window.clearTimeout(this.idle);
    window.clearTimeout(this.deadline);
    this.idle=this.deadline=undefined;
  }
  private schedule() {
    if (this.stopped || this.due || this.previewing) return;
    window.clearTimeout(this.idle);
    const send=()=>{
      this.clearTimers();
      this.due=true;
      void this.drain();
    };
    this.idle=window.setTimeout(send,450);
    this.deadline??=window.setTimeout(send,4000);
  }
  // Freeze timers while the caller collects one acknowledged scope. Do not
  // cancel a draft already on its way to the project.
  pauseForPreview() {
    this.previewing=true;
    this.clearTimers();
    this.due=false;
    return ()=>{
      this.previewing=false;
      if (Array.from(this.entries.values()).some(e=>e.status==='pending')) this.schedule();
    };
  }
  flushForReport() {
    if (this.stopped || this.composing.size) throw new Error('Finish editing the current result and try again.');
    this.clearTimers();
    this.due=true;
    void this.drain();
  }
  // Enter and Tab move focus through adjacent rows. Blur must not split
  // continuous typing into one portable snapshot per row.
  flush(key:string) {
    if (this.entries.get(key)?.status==='pending' && !this.composing.has(key)) this.schedule();
  }
  retry(key:string) {
    const entry=this.entries.get(key);
    if (!this.locked && entry?.detailWrite && (entry.status==='failed' || entry.status==='rejected' ||
        entry.status==='conflict' && !entry.latest)) {
      this.queueDetails(entry.detailWrite);
      return;
    }
    if (this.locked || entry?.status!=='failed') return;
    this.queue(entry.retry ?? this.request(entry));
  }
  async compareLatest(key:string) {
    const entry=this.entries.get(key);
    if (this.locked || !entry?.compareDraft || entry.checkingDraft) return;
    // Two drafts may contend for the project lock before the winner commits.
    // This check is read-only. Do not apply an answer to a later edit.
    const checking={...entry,checkingDraft:true};
    this.update(key,checking);
    const {project_id,matrix_id}=this.data;
    let latest:WorksheetDraft|undefined;
    let message='Could not verify the latest draft. Your input is retained.';
    try {
      const result=await getWorksheetDrafts(project_id,matrix_id);
      if (result.project_id===project_id && result.matrix_id===matrix_id) {
        const rows=result.rows.filter(row=>rowKey(row)===key);
        if (rows.length===1 && rows[0].version>(entry.saved?.version ?? 0)) latest=rows[0];
        else if (!rows.length || (rows.length===1 && rows[0].version===entry.saved?.version))
          message='No newer draft was found. Your input is retained.';
      }
    } catch { /* Keep the original input and retry action available. */ }
    if (this.stopped || this.entries.get(key)!==checking) return;
    this.update(key,latest ? {value:entry.value,saved:entry.saved,commentEdited:entry.commentEdited,
      resultSelected:entry.resultSelected,status:'conflict',latest,
      retry:entry.retry?.applicability?entry.retry:undefined,
      message:'Another edit was saved first. Compare the saved version before retrying.'}
      : {...entry,message,checkingDraft:false});
  }
  discard(key:string) {
    if (this.locked) return;
    const entry=this.entries.get(key);
    if (entry?.status==='failed' || entry?.status==='rejected' || entry?.status==='conflict') {
      const saved=entry.latest ?? entry.saved;
      if (entry.detailWrite) {
        this.update(key,saved?{...loaded(saved),needsRefresh:entry.uncertainWrite}:undefined);
        return;
      }
      // A missing acknowledgement can hide a committed edit. Never restore
      // a previously signed result until the project has been rechecked.
      if (entry.latest && entry.savedChoice) {
        this.history.clear();
        const retained={value:entry.savedChoice,saved:entry.latest,commentEdited:entry.savedChoice.comment!==entry.latest.comment,
          resultSelected:entry.resultSelected && entry.savedChoice.result===entry.value.result};
        this.queue({...this.request(retained),merge_token:this.data.merge_token});
      } else if (!entry.latest && (entry.status==='conflict' || entry.status==='failed' || entry.uncertainWrite)) {
        this.update(key,{value:saved ? rowValues(saved) : {...entry.value,
          result:entry.value.base_result,comment:entry.value.base_comment,observation:''},needsRefresh:true});
      } else this.update(key,saved && loaded(saved));
    }
  }
  keepMine(key:string) {
    const entry=this.entries.get(key);
    if (entry?.detailWrite) return;
    if (this.locked || entry?.status!=='conflict' || !entry.latest || entry.latest.basis!==entry.value.basis ||
        (entry.latest.excluded_from_execution || entry.retry?.applicability)) return;
    const value=!entry.saved || entry.saved.version<entry.latest.version ?
      combineFields(entry.saved,entry.value,entry.latest,'mine')! : entry.value;
    this.history.clear();
    this.queue(this.request({value,saved:entry.latest,commentEdited:entry.commentEdited,
      resultSelected:entry.resultSelected && value.result===entry.value.result}));
  }
  changeApplicability(value:Row,action:'exclude'|'restore',reason='') {
    const key=rowKey(value);
    const entry=this.entries.get(key);
    if (this.matrixMoved || this.locked || this.composing.has(key) ||
        entry?.status || entry?.needsRefresh || entry?.uncertainWrite || entry?.saved?.decision ||
        (action==='restore')!==!!entry?.saved?.excluded_from_execution ||
        action==='exclude' && (!reason.trim() || reason.length>2000)) return;
    this.history.clear();
    this.queue({...this.request(entry ?? {value}),applicability:action,
      ...(action==='exclude' && {exclusion_reason:reason.trim()})});
  }
  private request(entry:Entry):WorksheetWrite {
    return {...rowValues(entry.value),matrix_id:this.data.matrix_id,current_execution:true,
      customer_exemption:entry.value.customer_exemption,
      ...(entry.resultSelected && {result_selected:true as const}),
      ...(entry.commentEdited && {comment_edited:true as const}),
      ...(entry.commentEdited && entry.saved && entry.value.commentStart!==undefined &&
        {comment_continues:entry.saved.version>entry.value.commentStart}),
      expected_version:entry.saved?.version ?? 0,request_id:crypto.randomUUID()};
  }
  private queue(row:WorksheetWrite) {
    const key=rowKey(row), current=this.entries.get(key);
    this.update(key,{value:editValues(row),saved:current?.latest ?? current?.saved,
      commentEdited:row.comment_edited,resultSelected:row.result_selected,
      retry:row.applicability?row:undefined,uncertainWrite:current?.uncertainWrite,status:'saving'});
    this.writes.push(()=>this.transmit(row));
    void this.drain();
  }
  private async drain() {
    if (this.sending || this.stopped) return;
    this.sending=true;
    try {
      while (!this.stopped && (this.writes.length || this.due)) {
        if (this.writes.length) {
          await this.writes.shift()!();
          continue;
        }
        this.due=false;
        const pending=Array.from(this.entries.values()).filter(e=>e.status==='pending' &&
          !this.composing.has(rowKey(e.value)));
        for (const entry of pending) {
          if (entry.detailWrite) this.queueDetails(entry.detailWrite);
          else this.queue(this.request(entry));
        }
      }
    } finally {
      this.sending=false;
    }
  }
  private async latestRows() {
    const {project_id,matrix_id}=this.data;
    try {
      const remote=await getWorksheetDrafts(project_id,matrix_id);
      if (remote.project_id===project_id && remote.matrix_id===matrix_id) {
        const index=new Map(remote.rows.map(saved=>[rowKey(saved),saved]));
        if (index.size===remote.rows.length) return Object.assign(index,{page:remote});
      }
    } catch { /* The Matrix may have changed. Require a recheck before editing again. */ }
  }
  private reconcile(request:WorksheetWrite,entry:Entry,remote:WorksheetDrafts,latest:WorksheetDraft) {
    if (entry.uncertainWrite || entry.status!=='saving' || this.composing.has(rowKey(entry.value))) return;
    const value=independentEdit(this.data,remote,entry.saved,entry.value,latest,request);
    if (!value) {
      // The saved-value choice resolves the competing field only. Keep a
      // local edit in the other field if the same checks allow that merge.
      const savedChoice=independentEdit(this.data,remote,entry.saved,entry.value,latest,request,'saved');
      if (!savedChoice || sameText(savedChoice,latest)) return;
      const retained=savedChoice.comment===latest.comment?'Result':'Comment';
      return {value:entry.value,saved:entry.saved,commentEdited:entry.commentEdited,resultSelected:entry.resultSelected,
        status:'conflict' as const,latest,savedChoice,
        message:'Choose which edit to keep. Your '+retained+' will be saved with either choice.'};
    }
    this.history.clear();
    const resultSelected=entry.resultSelected && value.result===entry.value.result;
    if (!resultSelected && sameText(value,latest)) return loaded(latest);
    const merged:Entry={value,saved:latest,commentEdited:entry.commentEdited,resultSelected,status:'saving'};
    // Run at most one conditional retry inside the queue. A second race
    // must surface both values, never chase a moving target.
    const next={...this.request(merged),
      merge_token:remote.merge_token};
    this.writes.push(()=>this.transmit(next));
    return merged;
  }
  private async transmit(request:WorksheetWrite) {
    const project=this.data.project_id;
    const key=rowKey(request);
    try {
      const saved=await saveWorksheetDraft(project,request);
      this.recordSnapshot(saved.snapshot_failed);
      if (checkWrite(saved,request,this.entries.get(key)?.saved)) {
        this.acceptMoved(request,saved);
        return;
      }
      this.recordAuthored([request],[saved]);
      const entry=this.entries.get(key)!;
      const {value,commentEdited,resultSelected}=entry;
      if ((!commentEdited || request.comment_edited) && (!resultSelected || request.result_selected) &&
          sameText(value,request)) this.update(key,loaded(saved));
      else {
        this.update(key,{value:pendingInput(entry,request,saved),commentEdited,resultSelected,saved,status:'pending'});
        if (!this.composing.has(key)) this.schedule();
      }
    } catch (cause) {
      const {message,status,conflict}=failure(cause);
      const rejected=status===422 && !!request.applicability;
      const remote=conflict ? await this.latestRows():undefined;
      const entry=this.entries.get(key)!;
      const {value,saved,uncertainWrite,commentEdited,resultSelected}=entry;
      const compareDraft=status===409;
      if (conflict) {
        const latest=remote?.get(key);
        const merged=remote && latest && this.reconcile(request,entry,remote.page,latest);
        this.update(key,merged || {value,saved,resultSelected,commentEdited:commentEdited || request.comment_edited,
          status:'conflict',message,compareDraft,retry:request.applicability?request:undefined,
          recheckInput:!!remote && (latest?.version ?? 0)===request.expected_version,
          latest:latest && latest.version>request.expected_version?latest:undefined});
      } else {
        const retry=(!commentEdited || request.comment_edited) && (!resultSelected || request.result_selected) &&
          sameText(value,request) && !rejected;
        this.update(key,{value,saved,resultSelected,commentEdited:commentEdited || request.comment_edited,
          status:rejected?'rejected':'failed',compareDraft,
          message:compareDraft?'The project is busy. Your input is retained.':message,
          uncertainWrite:!rejected || uncertainWrite,retry:retry?request:undefined});
      }
    }
  }
  private acceptMoved(sent:WorksheetWrite,saved:WorksheetDraft) {
    // Acknowledge the request without attaching the new key or progress to this old view.
    const key=rowKey(sent);
    const entry=this.entries.get(key)!;
    this.renumberedStep=saved.matrix_id===sent.matrix_id?saved:undefined;
    this.matrixMoved=true;
    if (sameText(entry.value,sent) && (!entry.commentEdited || sent.comment_edited) && (!entry.resultSelected || sent.result_selected)) {
      this.update(key,{value:entry.value});
      return;
    }
    // A later edit must go through the server's continuity check again at the original address.
    const value=pendingInput(entry,sent,saved);
    this.queue({...this.request({...entry,value}),expected_version:saved.version});
  }

  private get pending() {return this.composing.size>0 || Array.from(this.entries.values()).some(e=>e.status);}
  // Share the queue lock with Word adoption. An outstanding composition or
  // a newer keystroke must block a save, even before React rerenders.
  beginApply(view:Map<string,Entry>,allowIndependent=false) {
    const busy=allowIndependent ? this.composing.size>0 ||
      Array.from(this.entries.values()).some(e=>e.status && e.status!=='conflict') : this.pending;
    if (this.locked || busy || this.entries!==view) return false;
    this.applying=true;
    this.publish();
    return true;
  }
  acceptResults(rows:WorksheetDraft[]) {
    this.publish(next=>{
      for (const row of rows) next.set(rowKey(row),loaded(row));
    });
  }
  finishApply(snapshotFailed?:boolean) {
    this.applying=false;
    this.recordSnapshot(snapshotFailed);
    this.publish();
  }

  private recordSnapshot(failed?:boolean|null) {
    if (this.stopped || failed==null) return;
    this.snapshotFailed=failed;
    try {
      if (failed) runtimeLocalStorage.setItem(this.warning,'failed');
      else runtimeLocalStorage.removeItem(this.warning);
    } catch { /* Keep the warning visible in this session. */ }
  }
  importSnapshot(failed:boolean) {
    this.recordSnapshot(failed);
    this.publish();
  }
  async retrySnapshot() {
    if (!this.snapshotFailed || this.locked || this.pending) return;
    this.snapshotBusy=true;
    this.publish();
    try {
      const result=await retryWorksheetSnapshot(this.data.project_id);
      this.recordSnapshot(result.snapshot_failed);
    } catch {
      this.recordSnapshot(true);
    } finally {
      this.snapshotBusy=false;
      this.publish();
    }
  }
}
