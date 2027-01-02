import {useLayoutEffect,useRef,useState} from "react";
import {createPortal} from "react-dom";
import {noteChanged} from "../../api/reportEvidenceChanges";
import {ApiRequestError,updateGroupCompletion,type TestGroup} from "../../api/client";
import {ActionButton,IconButton} from "../../components/common/Actions";
import {UiIcon} from "../../components/common/UiIcon";
import {executionLabel,executionLabels,groupLabel,countProgress,isNotStarted,isRemaining,needsStepReview,stepCaption,stepConflict,reviewCount,type StepProgress} from "./matrixProgress";
import type {useOverviewReads} from "./overviewReads";
import {actionLabels,useGroupCommands} from "./groupCommands";
import {ManagementActions,ManagementForm,ManagementHistory} from "./GroupManagement";

const groupName=(item:TestGroup)=>/^group\b/i.test(item.group_label)?item.group_label:"Group "+item.group_label;

function statusDetail(group:TestGroup) {
  const {summary:s}=group;
  if (s.verified_fail || s.reported_fail) return <>
    {!!s.verified_fail && <span className="wb-failed">× {s.verified_fail} failed</span>}
    {!!s.reported_fail && <span className="wb-reported">{s.reported_fail===1?"Fail reported":s.reported_fail+" reported"}</span>}
  </>;
  const management=group.management;
  const pending=management?.pending ?? [];
  if (pending.length) return <span className="wb-reported">
    {pending.length===1?(management?.reason?"Retest · ":"")+"Step "+pending[0].step_token:pending.length+" retests remaining"}
  </span>;
  if (management?.reason) {
    if(s.applicable && (s.finished ?? s.tested)===s.applicable) return "Check status";
    return management.reason==="Other" && management.detail?
      <span className="wb-reason-brief" title={management.detail}>{management.detail}</span>:management.reason;
  }
  if (management?.review) return "Check scope";
  if (group.historical) return "Historical";
  if (s.conflict) return "Check step";
  if (s.incomplete) return "Incomplete";
  if (s.review_required) return "Review required";
  if (group.passed) return <span className="wb-passed">Pass</span>;
  if (s.not_applicable) return s.not_applicable+" N/A";
  if (group.completed) return group.steps.some(step=>step.outcome==="refer") ? "Refer" : null;
  if (group.next_step) return "Next · "+group.next_step;
  if (s.unknown && s.unknown<s.applicable) return s.unknown+" unknown";
  if (group.status==="unknown") return s.finished==null ? "Check records" : null;
  if (s.applicable) return "View remaining";
}

export function GroupStatus({item,open}:{item:TestGroup;open:(button:HTMLButtonElement)=>void}) {
  const {summary:s}=item;
  const icon=item.status==="on_hold"?"pause":item.status==="stopped"?"stop":item.status==="retest_required"?"refresh":null;
  return <button type="button" className="wb-status" data-state={item.status} aria-haspopup="dialog"
    aria-label={[groupName(item),groupLabel(item),s.applicable && countProgress(s),
      item.historical && "Historical",s.verified_fail && s.verified_fail+" failed",s.reported_fail && s.reported_fail+" reported",
      item.management?.reason,item.management?.pending.length && item.management.pending.length+" pending retests",
      item.description && "Note"].filter(Boolean).join(" · ")}
    onClick={event=>open(event.currentTarget)}>
    <strong>{icon && <UiIcon name={icon}/>}{groupLabel(item)}</strong>
    <span className="wb-status-count">{s.applicable?(s.finished ?? s.tested)+"/"+s.applicable:"—"}
      {item.description && <UiIcon name="edit"/>}</span>
    <span className="wb-status-outcome">{statusDetail(item)}</span>
  </button>;
}

type DetailsProps={
  project:string;
  item:TestGroup;
  reads:ReturnType<typeof useOverviewReads>;
  steps:StepProgress[];
  close:()=>void;
  open:(step:StepProgress)=>void;
  dirty:{current:boolean};
  saving:{current:boolean};
};

function actionReason(step:StepProgress) {
  if (isNotStarted(step)) return executionLabel(step);
  const facts=step.facts;
  return [...new Set([
    facts?.verified_fail && "Verified Fail",
    facts?.reported_fail && !facts.verified_fail && "Fail reported",
    facts?.previous_fail && "Previous Fail",
    facts?.retest_review ? !facts.reasons?.length && "Recheck evidence after retest" : facts?.review_required && "Review required",
    facts?.outcome ? !facts.verified_fail && !facts.reported_fail && stepCaption(step) :
      step.execution!=="tested" && executionLabels[step.execution],
    facts?.result_conflict,
    facts?.detail_summary && !facts.restriction?executionLabel(step):facts?.blocked,
    ...facts?.reasons ?? [],
  ].filter(Boolean))].join(" · ");
}

function GroupSteps({item,steps:all,open,disabled}:Pick<DetailsProps,"item"|"steps"|"open">&{disabled:boolean}) {
  const retests=all.filter(step=>step.facts?.retest_id);
  const steps=all.filter(step=>!step.facts?.retest_id);
  const next=steps.find(step=>step.cell.rawToken===item.next_step && isRemaining(step));
  const exceptional=(step:StepProgress)=>needsStepReview(step) || !isNotStarted(step) && !!step.facts?.verified_fail;
  const priority=steps.filter(needsStepReview);
  const failures=steps.filter(step=>exceptional(step) && !needsStepReview(step));
  const remaining=steps.filter(step=>step!==next && !exceptional(step) && isRemaining(step));
  const pending=steps.filter(step=>step.facts?.finished==null && !exceptional(step) &&
    step.execution==="tested" && !step.facts?.verified_pass);
  function row(step:StepProgress,index:number) {
    const reason=actionReason(step);
    const request=step.facts?.retest_id && item.management?.pending.find(target=>target.retest_id===step.facts!.retest_id);
    return <div className="wb-group-step" key={step.cell.tokenReference+index}>
      <ActionButton size="compact" variant="quiet" icon="arrow-right" onClick={()=>open(step)}
        disabled={!step.unique || disabled}>Step {step.cell.rawToken} · {step.cell.testItem}</ActionButton>
      {reason && <span className={isNotStarted(step)?undefined:stepConflict(step)?"wb-execution-conflict":
        step.facts?.verified_fail?"wb-failed":step.facts?.reported_fail?"wb-reported":undefined}>{reason}</span>}
      {request && <span>{[request.reason,request.detail].filter(Boolean).join(" · ")}</span>}
    </div>;
  }
  return <>
    {retests.length>0 && <section><strong>Retest required · {retests.length}</strong>{retests.map(row)}</section>}
    {failures.length>0 && <section><strong>Failed steps</strong>{failures.map(row)}</section>}
    {priority.length>0 && <section><strong>Check steps</strong>{priority.map(row)}</section>}
    {next && !exceptional(next) && <section><strong>Next step</strong>{row(next,0)}</section>}
    {remaining.length>0 && <details open={!priority.length && !next && !item.historical}>
      <summary>{item.historical?"Check records":"View remaining"} · {remaining.length}</summary>{remaining.map(row)}
    </details>}
    {pending.length>0 && <details><summary>Pending review · {pending.length}</summary>{pending.map(row)}</details>}
  </>;
}

export function GroupDetails({project,item,reads,steps,close,open,dirty,saving}:DetailsProps) {
  const dialog=useRef<HTMLDialogElement>(null);
  const input=useRef<HTMLTextAreaElement>(null);
  const [edit,setEdit]=useState<{base:string;event:string|null;value:string}>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const saved=item.description ?? "";
  const changed=!!edit && edit.value!==saved;
  const conflict=changed && (edit.event!==item.event_id || edit.base!==saved);
  const commands=useGroupCommands(project,item,reads,saving);
  const {writable,base,history}=commands;
  // Keep local note and form edits mounted, but never pair the old group's
  // totals with unverified rows or allow a jump using an incomplete round.
  const current=reads.completion && !reads.loadingGroups;
  const unlinked=reads.completion?.unlinked_history ?? [];
  const hasHistory=!!item.management?.history.length || !!unlinked.length;
  useLayoutEffect(()=>{
    const el=dialog.current!;
    el.showModal();
    return ()=>el.close();
  },[]);
  useLayoutEffect(()=>{dirty.current=changed || !!base;return ()=>{dirty.current=false;};},[changed,base,dirty]);
  useLayoutEffect(()=>{if(edit) input.current?.focus();},[!!edit]);

  const leave=(action:()=>void)=>{
    if (commands.busy) return;
    if (base || history) {commands.back();return;}
    if (busy || changed) setError(busy?"Wait for the note to save.":"Save or discard the note before leaving.");
    else action();
  };
  async function save() {
    if (!edit || !writable || !changed || conflict || saving.current || !reads.completion) return;
    const matrix=reads.completion.confirmed_matrix_id;
    const started=reads.generation.current;
    saving.current=true;
    setBusy(true);
    setError("");
    try {
      const response=await updateGroupCompletion(project,item.group_key,matrix,{
        description:edit.value,expected_event_id:edit.event,
      });
      const ack=response.groups.find(group=>group.group_id===item.group_id && group.group_key===item.group_key);
      if(response.project_id!==project || response.confirmed_matrix_id!==matrix || !ack) {
        setError("Matrix changed. Refresh the project before saving again.");
        return;
      }
      reads.acceptSave(response,started);
      noteChanged(project);
      if((ack.description ?? "")!==edit.value) {
        setError("Note changed during the save. Compare both versions.");
        return;
      }
      setEdit(undefined);
    } catch (reason) {
      if(reason instanceof ApiRequestError && reason.status===409) {
        reads.refreshGroups.current();
        setError("Group changed. Check the latest saved note before retrying.");
      } else setError("Unable to save this note. Check project access and try again.");
    } finally {
      saving.current=false;
      setBusy(false);
    }
  }
  const {summary:s}=item;
  return createPortal(<dialog ref={dialog} className="wb-group-dialog" aria-label={groupName(item)+" · Test Status"}
    onCancel={event=>{event.preventDefault();leave(close);}}>
    <header>
      <strong>{groupName(item)}{base && " · "+actionLabels[base.action]}</strong>
      {!base && !history && !edit && <span className="wb-group-feedback" role="status">
        {commands.busy?"Saving…":commands.notice && !commands.backup && <span className="wb-saved">{commands.notice}</span>}
      </span>}
      {hasHistory && !edit && !base && !history &&
        <ActionButton size="compact" variant="quiet" icon="clock" disabled={commands.busy}
          onClick={event=>commands.begin("history",event.currentTarget)}>View history</ActionButton>}
      <IconButton label={base?"Back to group details":"Close group details"} icon={base?"arrow-left":"close"} variant="quiet"
        disabled={commands.busy} onClick={()=>history?close():leave(close)}/>
    </header>
    {commands.changed?<p role="alert">Group changed. Check the latest steps before trying again.
      {!base && <ActionButton size="compact" onClick={commands.back}>Dismiss</ActionButton>}</p>:
      commands.error && <p role="alert">{commands.error} {commands.retry && <>
        <ActionButton size="compact" icon="refresh" busy={commands.busy}
          onClick={()=>void commands.submit(commands.retry!)}>Retry</ActionButton>
        {!base && <ActionButton size="compact" onClick={commands.back}>Dismiss</ActionButton>}
      </>}</p>}
    {commands.backup && <p role="alert">Saved. Library backup pending.
      <ActionButton size="compact" icon="refresh" busy={commands.busy} onClick={()=>void commands.retryBackup()}>Retry backup</ActionButton></p>}
    {reads.loadingGroups && <p role="status">Loading status…</p>}
    {history?<ManagementHistory item={item} commands={commands} unlinked={unlinked}/>:
      base?<ManagementForm item={item} commands={commands} unlinked={unlinked} steps={steps}/>:<>
    {current && <><div className="wb-group-heading" data-state={item.status}><strong>{groupLabel(item)}{item.historical && " · Historical"}</strong>
      {!!s.applicable && <span>{countProgress(s)}</span>}</div>
    {item.historical && <p>Earlier completion{item.completed_at && " · "+item.completed_at.slice(0,10)} counts. Missing step records do not need to be re-entered.</p>}
    {item.status==="check_completion" && <p>Earlier completion conflicts with current records. Check the steps below.</p>}
    <p>{[s.verified_pass && s.verified_pass+" passed",reviewCount(s,steps.filter(needsStepReview).length),
      s.not_applicable && s.not_applicable+" N/A",s.unknown && s.unknown+" unknown"].filter(Boolean).join(" · ")}</p>
    {!edit && <ManagementActions item={item} commands={commands}/>}
    </>}
    {!reads.completion && !reads.loadingGroups && <p role="alert">{reads.completionError || "Test Status unavailable. Refresh the project."}</p>}
    {reads.completion?.read_only && <p>{reads.completion.read_only}</p>}
    {edit?<section className="wb-edit-note">
      <label>Management note<textarea aria-label={groupName(item)+" description"} ref={input} maxLength={2000} rows={4}
        readOnly={busy || !writable} value={edit.value} onChange={event=>{setEdit({...edit,value:event.target.value});setError("");}}/></label>
      {conflict && <p role="alert">Saved elsewhere · {saved || "(empty)"}</p>}
      <div>
        {conflict?<ActionButton size="compact" icon="edit" disabled={!writable}
          onClick={()=>{setEdit({...edit,base:saved,event:item.event_id});setError("");}}>Keep mine</ActionButton>:
          <ActionButton size="compact" variant="primary" icon="save" busy={busy} disabled={!changed || !writable}
            onClick={()=>void save()}>{busy?"Saving…":"Save note"}</ActionButton>}
        <ActionButton size="compact" icon="undo" disabled={busy}
          onClick={()=>{setEdit(undefined);setError("");}}>Discard</ActionButton>
        <ActionButton size="compact" variant="quiet" icon="trash" disabled={busy || !writable || !edit.value}
          onClick={()=>{setEdit({...edit,value:""});setError("");}}>Clear note</ActionButton>
      </div>
    </section>:<>
      {saved && <section className="wb-management-note"><strong>Management note</strong><p>{saved}</p></section>}
      {writable && <ActionButton size="compact" icon="edit" disabled={commands.busy || !!commands.retry}
        onClick={()=>setEdit({base:saved,event:item.event_id,value:saved})}>Edit note</ActionButton>}
    </>}
    {error && !conflict && <p role="alert">{error}</p>}
    {current && !edit && <GroupSteps item={item} steps={steps} disabled={commands.busy} open={step=>leave(()=>open(step))}/>}
    </>}
  </dialog>,document.body);
}
