import {useEffect,useRef,useState} from "react";
import {ApiRequestError,manageGroup,type GroupManagement,type ManagementAction,type ManagementCommand,type TestGroup} from "../../api/client";
import {beginProgressChange,resultChanged} from "../../api/reportEvidenceChanges";
import {retryWorksheetSnapshot} from "../../api/resultsWorksheet";
import type {useOverviewReads} from "./overviewReads";

export const actionLabels={
  hold:"Put on hold",resume:"Resume testing",stop:"Stop testing",reopen:"Reopen testing",
  request:"Request retest",complete:"Record retest completion",cancel:"Cancel retest",resolve:"Review earlier scope",
};
export const actionIcons={
  hold:"pause",resume:"arrow-right",stop:"stop",reopen:"undo",request:"refresh",complete:"check",cancel:"close",resolve:"warning",
} as const;

type Base=Pick<ManagementCommand,"action"|"scope"|"group_id"|"matrix_id"|"revision">;
type Reads=ReturnType<typeof useOverviewReads>;

export const localEventTime=(value:string)=>new Date(value).toLocaleString("en-GB",{dateStyle:"medium",timeStyle:"short"});

function completionError(message:string) {
  if(message.includes("future")) return "Enter a completion time in the past.";
  const conflict=message.match(/^(Step .+ (?:was completed in a previous retest|falls within a testing restriction starting) at )([\dT:.+\-Z]+)(\. Check the completion time.*)$/);
  if(!conflict || !Number.isFinite(Date.parse(conflict[2]))) return "Check the completion time and selected retests.";
  return conflict[1]+localEventTime(conflict[2])+conflict[3];
}

function sameScope(base:Base,group:TestGroup,matrix?:string) {
  return base.group_id===group.group_id && base.matrix_id===matrix && group.management?.scope===base.scope &&
    base.revision===group.management.revision && group.management.actions.includes(base.action);
}
function start(action:ManagementAction,group:TestGroup,matrix_id:string,current:GroupManagement):Base {
  return {matrix_id,group_id:group.group_id,revision:current.revision,scope:current.scope,action};
}

// Keep the scope from the user's selection. A refresh must never silently
// promote an older selection to the latest Matrix, group or retest round.
export function useGroupCommands(project:string,item:TestGroup,reads:Reads,saving:{current:boolean}) {
  const [base,setBase]=useState<Base>();
  const [history,setHistory]=useState(false);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [retry,setRetry]=useState<ManagementCommand>();
  const [backup,setBackup]=useState(false);
  const trigger=useRef<{dialog:HTMLDialogElement|null;label:string}|undefined>(undefined);
  const matrix=reads.completion?.confirmed_matrix_id;
  const writable=reads.canEdit && !!matrix && item.status!=="check_matrix";
  const pending=base ?? retry;
  const changed=!!pending && (!writable || !sameScope(pending,item,matrix));

  useEffect(()=>{
    if(!notice) return;
    const timer=window.setTimeout(()=>setNotice(""),2400);
    return ()=>window.clearTimeout(timer);
  },[notice]);

  function back() {
    setBase(undefined);
    setHistory(false);
    setRetry(undefined);
    setError("");
    const target=trigger.current;
    if(target?.dialog) requestAnimationFrame(()=>{
      const dialog=target.dialog;
      if(!dialog?.open) return;
      const button=Array.from(dialog.querySelectorAll("button")).find(b=>b.textContent===target.label && b.offsetWidth);
      (button ?? dialog.querySelector<HTMLButtonElement>("header button"))?.focus();
    });
  }

  async function submit(command:ManagementCommand) {
    if(!writable || saving.current || !sameScope(command,item,matrix)) return;
    const started=reads.generation.current;
    saving.current=true;
    setBusy(true);
    setError("");
    setNotice("");
    const finish=beginProgressChange(project,command.request_id);
    try {
      const response=await manageGroup(project,command);
      const group=response.groups.find(g=>g.group_id===item.group_id && g.group_key===item.group_key);
      if(response.project_id!==project || response.confirmed_matrix_id!==matrix ||
         !group?.management?.history.some(event=>event.request_id===command.request_id && event.action===command.action)) {
        throw new Error("Missing management receipt");
      }
      reads.acceptSave(response,started);
      resultChanged(project,command.action==="complete"?"evidence":"management");
      back();
      setNotice("Saved");
      setBackup(!!response.snapshot_failed);
    } catch (problem) {
      if(problem instanceof ApiRequestError && problem.status<500) {
        setRetry(undefined);
        if(problem.status===409 || problem.status===403 || problem.status===423) {
          reads.refreshGroups.current();
          setError("Group change not saved. Check the latest Test Status and project access.");
        } else if(problem.message.includes("Project Leader")) setError("Set a valid Project Leader in the sidebar, then try again.");
        else if(command.action==="complete" && problem.status===422) setError(completionError(problem.message));
        else setError("Change not saved. Check the selected steps, reason and Project Leader.");
      } else {
        setRetry(command);
        setError("Save not verified. Retry this same change or check View history.");
      }
    } finally {
      finish();
      saving.current=false;
      setBusy(false);
    }
  }

  async function retryBackup() {
    if(saving.current || !backup) return;
    saving.current=true;
    setBusy(true);
    try {
      const result=await retryWorksheetSnapshot(project);
      setBackup(result.snapshot_failed);
      if(!result.snapshot_failed) setNotice("Saved");
    } catch {
      setBackup(true);
    } finally {
      saving.current=false;
      setBusy(false);
    }
  }

  function begin(action:ManagementAction|"history",button:HTMLButtonElement) {
    trigger.current={dialog:button.closest("dialog"),label:button.textContent ?? ""};
    setError("");
    setNotice("");
    if(action==="history") {setHistory(true);return;}
    if(!writable || !item.management || !matrix) return;
    const next=start(action,item,matrix,item.management);
    if(action==="resume") void submit({...next,request_id:crypto.randomUUID()});
    else setBase(next);
  }
  return {base,history,begin,back,busy,error,notice,retry,submit,changed,backup,retryBackup,writable};
}
