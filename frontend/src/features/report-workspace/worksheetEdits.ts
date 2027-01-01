import {ApiRequestError} from '../../api/client';
import {
  confirmWorksheetResult, getWorksheetDrafts, retryWorksheetSnapshot, saveWorksheetDraft, saveWorksheetDetails, submitWorksheetBatch,
  type DetailWrite, type ExecutionDetail,
  type Outcome, type WorksheetBatch, type WorksheetBatchResult, type WorksheetConfirmation, type WorksheetDraft,
  type WorksheetDrafts, type WorksheetIdentity, type WorksheetReviewAction, type WorksheetSkip, type WorksheetWrite, type QuickFillSource,
} from '../../api/resultsWorksheet';
import {runtimeLocalStorage, runtimeSessionStorage as tab} from '../../runtimeEnvironment';
import {checkBatch, checkWrite, rowKey, rowValues, sameText, sameSource, type Row} from './worksheetReplies';
import {acceptedBatch, checkUndo, currentAcceptance, type Acceptance} from './worksheetUndo';
import {combineFields,independentEdit} from './concurrentWorksheet';
import {checkDetailReceipt,inputOnly,mergeDetailInput} from './executionDetails';
import {QuickHistory,verifyComment,batchTesting,quickSource,type QuickLookup,type Field} from './worksheetQuick';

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
type Submission = WorksheetWrite | WorksheetConfirmation;
type LocalInput = {
  detailWrite?:DetailWrite;
  value:Row;version:number;quick?:QuickFillSource;commentEdited?:boolean;resultSelected?:boolean;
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
  quick?:QuickFillSource;
  quickWarning?:string;
  saved?: ProjectedDraft;
  status?: 'pending' | 'saving' | 'confirming' | 'failed' | 'conflict' | 'rejected';
  message?: string;
  retry?: Submission;
  saveBatch?: WorksheetBatch;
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
// A rejected suggestion is distinct from an unknown save or a draft conflict.
// The first Result can still be in flight when the next Tab accepts its Comment.
const expiredShortcut='Testing or review changed. Refresh this step before using the suggestion.';
function rejectedShortcut(row:Submission|undefined,reason:string,latest?:WorksheetDraft) {
  return !!(row?.quick_fill && reason===expiredShortcut && !('outcome' in row) &&
    (latest?.version ?? 0)===row.expected_version);
}
function afterRejection(entry:Entry,row:Submission|undefined,reason:string,latest?:WorksheetDraft) {
  const {value,quick,saved,uncertainWrite}=entry;
  if (reason!==expiredShortcut ||
      !row || 'outcome' in row || !row.quick_fill || row.quick_fill.field==='retained' ||
      quick?.field!=='comment' || value.comment!=='Pass' || uncertainWrite || value.base_comment ||
      saved?.comment || saved?.body_written || saved?.body_manual || saved?.decision ||
      (latest?.version ?? 0)!==row.expected_version || latest?.comment || latest?.decision ||
      !sameSource(quick,{...row.quick_fill,field:'comment'}) || !sameText(value,{...row,comment:'Pass'}))
    return {value,quick};
  return {value:{...value,comment:''},quick:{...quick,field:'result' as const}};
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
  return {value:editValues(saved),saved,quick:saved.quick_fill};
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
  readonly currentExecution:boolean;
  matrixMoved=false;
  renumberedStep?:WorksheetIdentity;
  private readonly history=new QuickHistory();
  testing?:QuickLookup;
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
  // Display only. Keep the last verified manual decision seen in this mounted
  // worksheet apart from the autosave queue, recovery copy and signing inputs.
  private readonly confirmations = new Map<string,{
    version:number; result:string; comment:string; observation:string;
    decision:NonNullable<WorksheetDraft['decision']>; condition?:string; requirement:string;
  }>();
  rememberConfirmation(row:WorksheetDraft,requirement:string,condition?:string) {
    const {decision,version,result,comment,observation}=row;
    if (!decision || decision.outcome==='pending' || this.stopped) return;
    this.confirmations.set(rowKey(row),{version,result,comment,observation,decision,condition,requirement});
  }
  previousConfirmation(key:string,entry?:Entry) {
    const prior=this.confirmations.get(key);
    if (prior && entry && (entry.status || !entry.saved?.decision || entry.saved.word_state==='outdated' ||
        entry.saved.word_state==='conflict')) return prior;
  }
  private idle?: number;
  private deadline?: number;
  private due=false;
  private previewing=false;
  private listeners = new Set<()=>void>();
  private composing = new Set<string>();
  private readonly backup: string;
  private readonly warning: string;
  private batchRetry?:WorksheetBatch;
  private acceptance?:Acceptance;
  undoConflict=false;
  batchBusy=false;
  batchIssue='';
  lastBatch?:WorksheetBatchResult;
  batchSkipped:WorksheetSkip[]=[];
  snapshotFailed=false;
  snapshotBusy=false;
  applying=false;

  constructor(readonly data: WorksheetDrafts,internal=false,readonly matrixRevision?:number,
      private readonly detailBasis?:string) {
    // Editing rules belong to the loaded worksheet, even while the separate Tested read is pending.
    this.currentExecution=internal && !!data.current_execution;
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
    if (!this.currentExecution || !this.data.editable) return this.data.reason || 'Open the current report to edit this step.';
    if (!this.data.plan_editable) return this.data.plan_blocked || 'Open Matrix to check the current plan before editing.';
  }
  get detailsBlocked() {
    // Older worksheet replies granted both actions through the single plan flag.
    if (!this.currentExecution || !this.data.editable || this.data.details_editable===undefined) return this.planBlocked;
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
    if (this.currentExecution && (!remote.current_execution || data.plan_editable!==remote.plan_editable ||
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
  get batchRetryable() {return !!this.batchRetry;}
  private get locked() {
    return this.stopped || this.applying || !this.data.editable || this.batchBusy || this.batchRetryable ||
      this.snapshotBusy || this.undoConflict;
  }
  subscribe = (notify:()=>void) => {
    this.listeners.add(notify);
    return () => {this.listeners.delete(notify);};
  };
  stop() {
    this.stopped=true;
    this.clearTimers();
    this.listeners.clear();
    this.confirmations.clear();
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
    for (const {value,version,quick,commentEdited,resultSelected,applicability,exclusion_reason,request_id,detailWrite} of copies) {
      const key=rowKey(value);
      const saved=this.entries.get(key)?.saved;
      if (detailWrite) {
        const detachedDetail=!this.currentExecution || detailWrite.matrix_id!==this.data.matrix_id ||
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
        const retry={...this.request({value,saved,quick},true),applicability,exclusion_reason,request_id,expected_version:version};
        const conflict=!this.currentExecution || (saved?.version ?? 0)!==version;
        this.entries.set(key,{value,saved,quick,retry,status:conflict?'conflict':'failed',latest:conflict?saved:undefined,
          message:conflict?'The saved step changed. Compare the applicability in Details.':'Unsent applicability change. Check it before retrying.'});
        continue;
      }
      // Re-selecting the same Result can request a new automatic Comment.
      // Equal text alone does not acknowledge that operation.
      if (saved && !resultSelected && !(commentEdited && (saved.auto_comment || !saved.comment)) && !candidateOnly(saved) &&
          sameText(saved,value) && sameSource(saved.quick_fill,quick)) continue;
      if ((saved?.version ?? 0) !== version) {
        this.entries.set(key,{value,saved,quick,commentEdited,resultSelected,status:'conflict',latest:saved,message:'A different version was saved.'});
      } else {
        this.entries.set(key,{value,saved,quick,commentEdited,resultSelected,status:'failed',message:'Unsent input recovered. Check it before retrying.'});
      }
    }
    if (acknowledged) this.saveLocalInput();
  }
  private update(key:string, entry?:Entry) {
    this.publish(next=>{if(entry) next.set(key,entry);else next.delete(key);});
  }
  private localInput() {
    return Array.from(this.entries.values()).filter(e=>e.status)
      .map(({value,saved,quick,commentEdited,resultSelected,retry,detailWrite})=>({value,version:retry?.applicability?retry.expected_version:saved?.version ?? 0,quick,commentEdited,resultSelected,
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
      if (this.history.cancel(key) || first) this.publish();
    } else if (this.composing.delete(key)) {
      if (this.entries.get(key)?.status==='pending') this.schedule();
      if (!this.composingInput) this.publish();
    }
  }
  progressEpoch=0;
  get checking(){return this.history.checking();}
  checkingStep(key:string){return this.history.checking(key);}
  cancelChecks() {
    if (this.history.cancel()) {
      this.schedule();
      this.publish();
    }
  }
  async checkComment(before:Row,source:QuickFillSource,restore?:{value:Row;field:Field;version:number}) {
    const key=rowKey(before);
    const prior=this.entries.get(key)?.quick;
    if (this.locked || this.history.checking(key) || this.composing.has(key) || source.field!=='comment') return;
    if (!restore && (before.comment || !sameSource(prior,{...source,field:'result'}))) return;
    const check=new AbortController();
    const field=restore?.field ?? 'comment';
    const after=restore?.value ?? {...before,comment:'Pass'};
    this.history.add({before,after,prior,field,source,initial:false,restoring:!!restore,check},true);
    this.publish();
    const valid=await verifyComment(this.data.project_id,this.data.matrix_id,before,source,check,restore?.version);
    if (!this.history.has(check)) {
      // A manual edit cancelled the check. Refresh the facts, not the text.
      if (!valid && !this.stopped) {
        this.progressEpoch++;
        this.publish();
      }
      return;
    }
    // A second window can change execution even while a successful GET is
    // in transit. Only a matching conditional draft receipt publishes Pass.
    this.writes.push(async()=>{
      if (!this.history.has(check)) return;
      const entry=this.entries.get(key);
      const status=this.testing?.(key);
      const accept=!!(valid && !this.locked && status && entry && !entry.needsRefresh &&
        !entry.uncertainWrite && !entry.saved?.quick_issue && !entry.saved?.decision &&
        (!entry.status || entry.status==='pending') &&
        (!restore || restore.version===(entry.saved?.version ?? 0)) &&
        sameText(entry.value,before) && sameSource(entry.quick,prior) &&
        sameSource(quickSource(status,this.data.review_token,'comment'),source));
      if (!accept || !entry) {
        this.history.finish(check,false);
        this.progressEpoch++;
        const warning=restore?'Pass was not restored. Check Tested and the current test group.':
          'Pass was not added. Check Tested and the current test group.';
        if (restore && entry?.status==='pending') this.schedule();
        if (!entry || entry.status && entry.status!=='pending') this.publish();
        else this.update(key,{...entry,quickWarning:warning,
          ...(!restore && entry.status==='pending'?{status:'rejected',message:warning}:{})});
        return;
      }
      const complete=(saved?:WorksheetDraft)=>{
        const reservation=this.history.finish(check,!!saved && !restore);
        if (!reservation || !saved) return false;
        this.update(key,loaded(saved));
        if (field==='result') this.onCellAction?.(after,'comment',false);
        this.onCellAction?.(after,field,reservation.last);
        return true;
      };
      // A same-version undo also needs the conditional check. The server
      // returns its unchanged draft without creating a second revision.
      this.update(key,{...entry,status:'saving'});
      await this.transmit(this.request({value:after,quick:source,saved:entry.saved}),complete);
    });
    void this.drain();
  }
  editCell(before:Row,field:Field,text:string,options:{source?:QuickFillSource;withdraw?:boolean;menu?:boolean;
    commentStart?:number;resultSelected?:boolean;normalResult?:string}={}) {
    const current=this.entries.get(rowKey(before));
    if (this.locked || current?.needsRefresh || current?.status==='confirming' || conflictLocked(current) ||
        current?.detailWrite || current?.saved?.execution_details?.length) return;
    const saved=current?.saved;
    const historical=saved?.historical_decision;
    const clearComment=options.withdraw || (field==='result' && historical && historical.version===saved?.version &&
      text!==before.result && !current?.commentEdited && before.comment===historical.comment);
    const after=observation({...before,[field]:text,...(clearComment ? {comment:''}:{}),
      ...(!before.result && options.normalResult && {result:options.normalResult}),
      ...(options.commentStart!==undefined && {commentStart:options.commentStart})});
    const keep=field==='result' && current?.quick && current.quick.field!=='result' && after.comment==='Pass';
    const source=keep?{...current.quick!,field:'retained' as const}:options.source;
    this.history.add({before,after,field,prior:current?.quick,source,initial:!current},!!options.menu || !!source);
    this.change(after,field,source,options.resultSelected);
    if (after.result!==before.result && field==='comment') this.onCellAction?.(after,'result',false);
    if (clearComment) this.onCellAction?.(after,'comment');
    if (options.menu || options.source || options.withdraw) this.onCellAction?.(after,field);
    return true;
  }
  undoCell(group:string) {
    if(this.locked || this.composing.size)return;
    const edit=this.history.take(group,this.entries);
    if (!edit) return;
    if (edit.check) {
      if (edit.restoring) return edit;
      edit.check.abort();
      this.schedule();
      this.publish();
      return edit;
    }
    const key=rowKey(edit.before);
    const entry=this.entries.get(key)!;
    const {before,prior}=edit;
    const status=this.testing?.(key);
    const valid=prior && prior.field!=='retained' && status && !entry.saved?.quick_issue &&
      sameSource(prior,quickSource(status,this.data.review_token,prior.field));
    if (prior?.field==='comment' && before.comment==='Pass') {
      // Even identical text may change authorship (explicit menu selection).
      if (valid) {
        void this.checkComment(entry.value,prior,{value:before,field:edit.field,version:entry.saved?.version ?? 0});
        return edit;
      }
      if (edit.after.comment==='Pass') {
        this.update(key,{...entry,quickWarning:'Pass was not restored. Check Tested and the current test group.'});
        return edit;
      }
    }
    // Undo can restore a typed value, never an obsolete automatic Pass. If no
    // request has left the editor, return to an untouched row without a clear.
    const next=prior?.field==='comment' && !valid && before.comment!==edit.after.comment ? {...before,comment:''} : before;
    if (edit.initial && !entry.saved && entry.status==='pending') this.update(key,undefined);
    else this.change(next,edit.field,valid?prior:prior && prior.field!=='result' && next.comment==='Pass'
      ?{...prior,field:'retained'}:undefined);
    if (next.comment!==edit.after.comment && edit.field==='result') this.onCellAction?.(next,'comment');
    if (next.result!==edit.after.result && edit.field==='comment') this.onCellAction?.(next,'result',false);
    this.onCellAction?.(next,edit.field);
    return edit;
  }
  change(value:Row,field?:'result'|'comment',quick?:QuickFillSource,resultSelected?:boolean) {
    if (!field) this.history.clear();
    const key=rowKey(value);
    const current=this.entries.get(key);
    if (this.locked || current?.needsRefresh || current?.status==='confirming' || conflictLocked(current)) return;
    this.history.cancel(key);
    value=observation(value);
    if(!field && current?.quick && current.quick.field!=='result' && value.comment==='Pass') {
      quick={...current.quick,field:'retained'};
    }
    // Only clear a system-supplied verdict on the first edit. A subsequently
    // typed Comment belongs to the engineer even if the same word was used.
    if (!field && current?.saved?.suggestion_id && candidateOnly(current.saved) && sameText(current.value,current.saved) &&
        value.basis===current.saved.basis && value.base_result===current.saved.base_result &&
        value.base_comment===current.saved.base_comment && value.comment===current.saved.comment && !sameText(value,current.saved)) value={...value,comment:''};
    const saving=current?.status==='saving';
    const commentEdited=this.currentExecution && (field==='comment' || current?.commentEdited) || undefined;
    if (field!=='result' && current?.resultSelected && value.result===current.value.result) resultSelected=true;
    if (!saving && !resultSelected && current?.saved && !(commentEdited && (current.saved.auto_comment || !value.comment)) &&
        !candidateOnly(current.saved) && !current.uncertainWrite && sameText(value,current.saved) &&
        sameSource(quick,current.saved.quick_fill) && !current.retry) {
      this.update(key,loaded(current.saved));
      return;
    }
    this.update(key,{value,quick,commentEdited,resultSelected,saved:current?.saved,uncertainWrite:current?.uncertainWrite,status:saving?'saving':'pending'});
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
        current?.status==='confirming' || conflictLocked(current) || this.history.checking(key) ||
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
    const batch=entry.saveBatch;
    if (batch && batch.rows.every(r=>this.entries.get(rowKey(r))?.saveBatch===batch)) {
      this.queue(batch);
    } else this.queue(entry.retry ?? this.request(entry,this.currentExecution));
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
    this.update(key,latest ? {value:entry.value,saved:entry.saved,quick:entry.quick,commentEdited:entry.commentEdited,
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
        this.queue({...this.request(retained,this.currentExecution),merge_token:this.data.merge_token});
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
        this.currentExecution && (entry.latest.excluded_from_execution || entry.retry?.applicability)) return;
    const value=!entry.saved || entry.saved.version<entry.latest.version ?
      combineFields(entry.saved,entry.value,entry.latest,'mine')! : entry.value;
    this.history.clear();
    this.queue(this.request({value,saved:entry.latest,quick:entry.quick,commentEdited:entry.commentEdited,
      resultSelected:entry.resultSelected && value.result===entry.value.result},this.currentExecution));
  }
  changeApplicability(value:Row,action:'exclude'|'restore',reason='') {
    const key=rowKey(value);
    const entry=this.entries.get(key);
    if (!this.currentExecution || this.matrixMoved || this.locked || this.composing.has(key) ||
        entry?.status || entry?.needsRefresh || entry?.uncertainWrite || entry?.saved?.decision ||
        (action==='restore')!==!!entry?.saved?.excluded_from_execution ||
        action==='exclude' && (!reason.trim() || reason.length>2000)) return;
    this.history.clear();
    this.queue({...this.request(entry ?? {value},true),applicability:action,
      ...(action==='exclude' && {exclusion_reason:reason.trim()})});
  }
  confirm(value:Row,outcome:Outcome,confirmed_by:string) {
    const key=rowKey(value);
    const entry=this.entries.get(key);
    if (this.locked || this.checking || entry?.needsRefresh || this.composing.has(key) ||
      (entry?.status && entry.status!=='pending' && entry.status!=='rejected')) return;
    this.queue({...this.request({value:observation(value),saved:entry?.saved}),outcome,confirmed_by,
      review_token:this.data.review_token});
  }
  private request(entry:Entry,current=false):WorksheetWrite {
    return {...rowValues(entry.value),matrix_id:this.data.matrix_id,
      ...(current && {current_execution:true as const,customer_exemption:entry.value.customer_exemption,
        ...(entry.resultSelected && {result_selected:true as const}),
        ...(entry.commentEdited && {comment_edited:true as const}),
        ...(entry.commentEdited && entry.saved && entry.value.commentStart!==undefined &&
          {comment_continues:entry.saved.version>entry.value.commentStart})}),
      ...(entry.quick?{quick_fill:entry.quick}:entry.saved?.quick_fill && entry.value.comment==='Pass'
        ?{comment_edited:true as const}:{}),
      expected_version:entry.saved?.version ?? 0,request_id:crypto.randomUUID()};
  }
  private batchRequest(action:WorksheetBatch['action'], rows:WorksheetWrite[], confirmed_by?:string):WorksheetBatch {
    return {batch_id:crypto.randomUUID(),review_token:this.data.review_token,action,rows,confirmed_by};
  }
  private queue(request:Submission|WorksheetBatch) {
    const rows='rows' in request ? request.rows : [request];
    this.publish(next=>{
      for (const row of rows) {
        const key=rowKey(row), current=next.get(key);
        next.set(key,{value:editValues(row),quick:row.quick_fill,saved:current?.latest ?? current?.saved,
          commentEdited:row.current_execution && row.comment_edited,
          resultSelected:row.current_execution && row.result_selected,
          retry:row.applicability?row:undefined,
          uncertainWrite:current?.uncertainWrite,status:'outcome' in request?'confirming':'saving'});
      }
    });
    this.writes.push(()=>this.transmit(request));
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
          !this.history.checking(rowKey(e.value)) && !this.composing.has(rowKey(e.value)));
        const rows:WorksheetWrite[]=[];
        for (const entry of pending) {
          if (entry.detailWrite) this.queueDetails(entry.detailWrite);
          else rows.push(this.request(entry,this.currentExecution));
        }
        if (this.currentExecution) rows.forEach(row=>this.queue(row));
        else if (rows.length) this.queue(rows.length===1 ? rows[0] : this.batchRequest('save',rows));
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
    if (entry.quick || entry.uncertainWrite || entry.status!=='saving' || this.composing.has(rowKey(entry.value))) return;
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
    const next={...this.request(merged,!!request.current_execution),
      merge_token:remote.merge_token};
    this.writes.push(()=>this.transmit(next));
    return merged;
  }
  private async transmit(request:Submission|WorksheetBatch,shortcut?:(saved?:WorksheetDraft)=>boolean) {
    const project=this.data.project_id;
    try {
      if ('rows' in request) {
        const result=await submitWorksheetBatch(project,request);
        this.recordSnapshot(result.snapshot_failed);
        checkBatch(result,request,key=>this.entries.get(key)?.saved);
        if (request.action==='save') this.recordAuthored(request.rows,result.rows);
        await this.accept(result.rows,result.skipped,request.rows);
      } else {
        const saved='outcome' in request ? await confirmWorksheetResult(project,request) : await saveWorksheetDraft(project,request);
        this.recordSnapshot(saved.snapshot_failed);
        if (checkWrite(saved,request,this.entries.get(rowKey(request))?.saved)) {
          this.acceptMoved(request,saved);
          return;
        }
        if (!('outcome' in request)) this.recordAuthored([request],[saved]);
        if (!shortcut?.(saved)) await this.accept([saved],[],[request]);
      }
    } catch (cause) {
      shortcut?.();
      const {message,status,conflict}=failure(cause);
      // A rejected instruction or a changed signer needs a correction before retry.
      const rejected=status===422 && ('applicability' in request || 'outcome' in request) ||
        'outcome' in request && status===409 && message.startsWith('Project Leader changed.');
      const remote=conflict && !rejected ? await this.latestRows():undefined;
      this.publish(next=>{
        for (const row of 'rows' in request ? request.rows : [request]) {
          const key=rowKey(row);
          const {value,saved,uncertainWrite,quick,commentEdited,resultSelected}=next.get(key)!;
          const compareDraft=(status===409 || !!shortcut) && !('rows' in request) && !('outcome' in request);
          if (conflict && !rejected) {
            const latest=remote?.get(key);
            const merged=remote && latest && !shortcut && !('outcome' in request) &&
              this.reconcile(row,next.get(key)!,remote.page,latest);
            if (merged) {next.set(key,merged);continue;}
            const local=remote ? afterRejection(next.get(key)!,row,message,latest):{value,quick};
            // A rejected execution stamp is not a competing draft. Only a
            // successful version comparison can leave this input editable.
            if (remote && !uncertainWrite && rejectedShortcut(row,message,latest)) {
              this.progressEpoch++;
              next.set(key,{...local,saved,status:'conflict',message,correctable:true,recheckInput:true});
              continue;
            }
            next.set(key,{...local,saved,resultSelected,commentEdited:commentEdited || row.comment_edited,status:'conflict',message,compareDraft,
              retry:row.applicability?row:undefined,
              recheckInput:('rows' in request || 'outcome' in request) && !!remote && (latest?.version ?? 0)===row.expected_version,
              latest:latest && latest.version>row.expected_version?latest:undefined});
          } else {
            const retry=(!commentEdited || row.comment_edited) && (!resultSelected || row.result_selected) &&
              sameText(value,row) && sameSource(quick,row.quick_fill) && !rejected;
            next.set(key,{value,saved,quick,resultSelected,commentEdited:commentEdited || row.comment_edited,status:rejected?'rejected':'failed',compareDraft,
              message:shortcut?'Could not verify the draft. Compare the latest draft before retrying.':
                compareDraft && !conflict ? 'The project is busy. Your input is retained.' : message,
              uncertainWrite:!rejected || uncertainWrite,retry:retry?row:undefined,
              saveBatch:retry && 'rows' in request?request:undefined});
          }
        }
      });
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
    this.queue({...this.request({...entry,value},true),expected_version:saved.version});
  }
  private async accept(rows:WorksheetDraft[],skipped:WorksheetSkip[],submitted:WorksheetWrite[]=[]) {
    const remote=skipped.length?await this.latestRows():undefined;
    this.publish(next=>{
      for (const saved of rows) {
        const key=rowKey(saved);
        const entry=next.get(key)!;
        const {value,quick,quickWarning,commentEdited,resultSelected}=entry;
        const sent=submitted[0]?.current_execution && submitted[0];
        const acknowledged=sent ? (!commentEdited || sent.comment_edited) && (!resultSelected || sent.result_selected) &&
          sameText(value,sent) : sameText(value,saved);
        if (acknowledged && sameSource(quick,saved.quick_fill)) next.set(key,{...loaded(saved),quickWarning});
        else {
          const pending=sent ? pendingInput(entry,sent,saved) : value;
          next.set(key,{value:pending,quick,commentEdited,resultSelected,saved,status:'pending'});
          if (!this.composing.has(key)) this.schedule();
        }
      }
      for (const skippedRow of skipped) {
        const key=rowKey(skippedRow), latest=remote?.get(key);
        const entry=next.get(key)!;
        const row=remote && submitted.find(row=>rowKey(row)===key);
        const merged=remote && latest && row && this.reconcile(row,entry,remote.page,latest);
        if (merged) {next.set(key,merged);continue;}
        const local=afterRejection(entry,row,skippedRow.reason,latest);
        if (!entry.uncertainWrite && rejectedShortcut(row,skippedRow.reason,latest)) {
          this.progressEpoch++;
          next.set(key,{...local,saved:entry.saved,status:'conflict',message:skippedRow.reason,correctable:true,recheckInput:true});
          continue;
        }
        next.set(key,{...local,saved:entry.saved,status:'conflict',message:skippedRow.reason,
          latest:latest && latest.version>(entry.saved?.version ?? 0)?latest:undefined});
      }
    });
  }

  private get pending() {return this.checking || this.composing.size>0 || Array.from(this.entries.values()).some(e=>e.status);}
  // Share the queue lock with Word adoption. An outstanding composition or
  // a newer keystroke must block a save, even before React rerenders.
  beginApply(view:Map<string,Entry>,allowIndependent=false) {
    const busy=allowIndependent ? this.checking || this.composing.size>0 ||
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
  undoable(group:string,leader:string,projection:Map<string,Entry>) {
    return currentAcceptance(this.acceptance,group,leader,projection);
  }
  async undo(receipt:Acceptance,view:Map<string,Entry>) {
    if (this.locked || this.pending || this.entries!==view ||
        this.undoable(receipt.group,receipt.leader,view)!==receipt) return;
    const rows=receipt.rows.map(saved=>this.request({value:saved,saved}));
    await this.review({...this.batchRequest('undo',rows,receipt.leader),undo_batch_id:receipt.id});
  }
  async batch(action:WorksheetReviewAction,values:Row[],leader?:string,groupAccept=false) {
    if (this.locked || this.pending || !values.length) return;
    const rows=values.map(value=>this.request({value:observation(value),saved:this.entries.get(rowKey(value))?.saved}));
    const command=this.batchRequest(action,rows,leader);
    if (this.testing && (action==='suggest' || action==='accept' || action==='confirm')) {
      command.testing=batchTesting(rows,this.testing);
      if (!command.testing) {
        this.batchIssue='Review the latest Tested status and test group before using normal results.';
        this.publish();
        return;
      }
    }
    if (action==='accept' && groupAccept) command.group_accept=true;
    await this.review(command);
  }
  async retryBatch() {
    if (this.batchRetry && !this.batchBusy && !this.stopped) await this.review(this.batchRetry);
  }
  private async review(request:WorksheetBatch) {
    this.batchBusy=true;
    this.batchIssue='';
    this.lastBatch=undefined;
    this.batchSkipped=[];
    this.publish();
    try {
      const result=await submitWorksheetBatch(this.data.project_id,request);
      this.recordSnapshot(result.snapshot_failed);
      if (request.action==='undo') checkUndo(this.acceptance,request,result);
      else checkBatch(result,request,key=>this.entries.get(key)?.saved);
      if (request.action==='suggest') this.recordAuthored(request.rows,result.rows);
      const remote=result.skipped.length?await this.latestRows():undefined;
      if (result.rows.length) this.acceptance=acceptedBatch(request,result,this.entries);
      this.batchRetry=undefined;
      this.lastBatch=result;
      this.batchSkipped=result.skipped;
      if (result.skipped.length) this.batchIssue=result.skipped.length+' skipped. '+result.skipped[0].reason;
      this.publish(next=>{
        for (const saved of result.rows) next.set(rowKey(saved),loaded(saved));
        for (const item of result.skipped) {
          const key=rowKey(item), latest=remote?.get(key);
          const previous=next.get(key);
          if (latest && latest.version>(previous?.saved?.version ?? 0)) next.set(key,loaded(latest));
          else if (previous) next.set(key,{value:previous.value,needsRefresh:true});
        }
      });
    } catch (cause) {
      const {retryable,message}=failure(cause);
      this.batchIssue=message;
      if (request.action==='undo' && !retryable) {
        // The visible signatures may no longer belong to this Word or Matrix.
        this.acceptance=undefined;
        this.undoConflict=true;
      }
      this.batchRetry=retryable?request:undefined;
    } finally {
      this.batchBusy=false;
      this.publish();
    }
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
