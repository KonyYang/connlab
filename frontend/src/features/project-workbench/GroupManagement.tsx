import {useLayoutEffect,useRef,useState} from "react";
import type {ManagementAction,ManagementEvent,TestGroup} from "../../api/client";
import {ActionButton} from "../../components/common/Actions";
import {executionLabels,type StepProgress} from "./matrixProgress";
import {actionIcons,actionLabels,localEventTime,type useGroupCommands} from "./groupCommands";
import "./groupManagement.css";

const presets={
  hold:["Awaiting samples","Awaiting equipment","Equipment issue","Customer request","Failure investigation","Other"],
  stop:["Customer cancellation","Project scope change","Sample damage","Failure investigation concluded","Other"],
};
const past={
  hold:"Put on hold",resume:"Testing resumed",stop:"Testing stopped",reopen:"Testing reopened",
  request:"Retest requested",complete:"Retest completed",cancel:"Retest cancelled",resolve:"Earlier scope reviewed",
};
const explain=({reason,detail}:{reason:string;detail:string})=>[reason==="Other"?"":reason,detail].filter(Boolean).join(" · ");

type Commands=ReturnType<typeof useGroupCommands>;
type Props={item:TestGroup;steps:StepProgress[];commands:Commands;unlinked:ManagementEvent[]};

function HistoryList({events,targets}:{events:ManagementEvent[];targets?:string[]}) {
  return <ol className="wb-history">{[...events].reverse().map(event=>{
    const steps=event.steps.filter(step=>!targets || targets.includes(step.retest_id));
    if(targets && !targets.includes(event.request_id) && !steps.length) return null;
    const when=event.occurred_at || event.recorded_at;
    return <li key={event.request_id}>
      <strong>{past[event.action]} · {/^group\b/i.test(event.group_label)?"":"Group "}{event.group_label}</strong>
      {steps.length>0 && <div>Step {steps.map(step=>step.step_token).join(", ")}</div>}
      {explain(event) && <div>{explain(event)}</div>}
      <small>{event.actor} · {when===event.recorded_at && event.action==="complete" && "Recorded "}{localEventTime(when)}</small>
      {when!==event.recorded_at && <small>Recorded {localEventTime(event.recorded_at)}</small>}
    </li>;
  })}</ol>;
}

export function ManagementHistory({item,commands,unlinked}:Omit<Props,"steps">) {
  return <section>
    <ActionButton autoFocus size="compact" variant="quiet" icon="arrow-left" onClick={commands.back}>Back</ActionButton>
    <strong>Test history</strong>
    <HistoryList events={item.management?.history ?? []}/>
    {!!unlinked.length && <><strong>Earlier groups without a current match</strong>
      <HistoryList events={unlinked}/></>}
  </section>;
}

export function ManagementActions({item,commands}:Pick<Props,"item"|"commands">) {
  const current=item.management;
  if(!current) return null;
  const actions=commands.writable ? current.actions : [];
  const order:ManagementAction[]=["resume","reopen","complete","cancel","resolve","hold","stop","request"];
  const ordered=order.filter(action=>actions.includes(action));
  const priority=ordered[0];
  const button=(action:ManagementAction)=><ActionButton key={action} icon={actionIcons[action]} size="compact"
    variant={priority===action?"primary":action==="stop"?"risk":"secondary"}
    disabled={commands.busy || !!commands.retry} onClick={event=>commands.begin(action,event.currentTarget)}>
    {actionLabels[action]}</ActionButton>;
  return <>
    {current.reason && <p className="wb-management-reason">{explain(current)}
      {current.since && <small>Since {localEventTime(current.since)}</small>}</p>}
    {current.historical_basis && !item.historical && <p>Historical completion retained. Original step records are unchanged.</p>}
    {!!current.resolve_ids?.length && <p className="wb-reported">Review earlier arrangements against the confirmed Matrix.</p>}
    {ordered.length>0 && <div className="wb-management-actions">
      {ordered.slice(0,4).map(button)}
      {ordered.length>4 && <details><summary>More actions</summary>{ordered.slice(4).map(button)}</details>}
    </div>}
  </>;
}

function choices(steps:StepProgress[],action:ManagementAction) {
  if(!["request","complete","cancel"].includes(action)) return [];
  return steps.filter(step=>step.unique && (action==="request"?step.facts?.can_retest:step.facts?.retest_id));
}

export function ManagementForm({item,steps,commands,unlinked}:Props) {
  const base=commands.base!;
  const {action}=base;
  const [options]=useState(()=>choices(steps,action));
  const [selected,select]=useState<string[]>([]);
  const [reason,setReason]=useState("");
  const [detail,setDetail]=useState("");
  const [confirmed,confirm]=useState(false);
  const [occurred,setOccurred]=useState("");
  const form=useRef<HTMLFormElement>(null);
  useLayoutEffect(()=>{form.current?.querySelector<HTMLElement>("input,select,textarea")?.focus();},[]);
  const current=item.management;
  const chosen=options.filter(step=>selected.includes(step.cell.tokenReference));
  const historical=action==="request" && chosen.some(step=>step.execution==="unknown");
  const backfill=action==="complete" && (item.status==="on_hold" || item.status==="stopped");
  const preset=action==="hold" || action==="stop" ? presets[action] : undefined;
  const required=action!=="complete";
  const valid=(!required || reason.trim()) && (reason!=="Other" || !preset || detail.trim()) &&
    (!["request","complete","cancel"].includes(action) || chosen.length) &&
    (!(historical || backfill || action==="resolve") || confirmed);
  const locked=commands.busy || commands.changed || !!commands.retry;
  function send() {
    if(!valid || locked) return;
    void commands.submit({...base,request_id:crypto.randomUUID(),reason:reason.trim(),detail:detail.trim(),
      confirmed:confirmed || action==="stop",
      ...(backfill && occurred ? {occurred_at:new Date(occurred).toISOString()}:{}),
      steps:chosen.map(({facts})=>({row_id:facts!.row_id,step_token:facts!.step_token,
        ...(facts!.retest_id?{retest_id:facts!.retest_id}:{})}))});
  }
  return <form ref={form} className="wb-group-form" onSubmit={event=>{event.preventDefault();send();}}>
    <fieldset disabled={locked}>
      {action==="stop" && <>
        <p>Completed steps stay recorded. Remaining steps stay untested. This group will not count as completed.</p>
        {!!current?.pending.length && <p className="wb-reported">Retests stay open · Step {current.pending.map(step=>step.step_token).join(", ")}</p>}
      </>}
      {action==="resolve" && <>
        <p>Compare these earlier arrangements with the current Matrix. Request any required retests separately.</p>
        <HistoryList events={[...current?.history ?? [],...unlinked]} targets={current?.resolve_ids ?? []}/>
      </>}
      {action==="complete" && <p>Original Tested records stay unchanged. Recheck engineering results against the new evidence.</p>}
      {options.length>0 && <><strong>Select steps · {chosen.length}/{options.length}</strong>
        <div className="wb-retest-options">{options.map(({cell,execution,facts})=>{
          const key=cell.tokenReference;
          const pending=current?.pending.find(target=>target.retest_id===facts?.retest_id);
          return <label key={key}>
            <input type="checkbox" checked={selected.includes(key)} onChange={event=>{
              select(event.target.checked?[...selected,key]:selected.filter(id=>id!==key));
              confirm(false);
            }}/>
            <span>Step {cell.rawToken} · {cell.testItem}
              <small>{executionLabels[execution]}{cell.sampleQuantityExpression && " · Samples "+cell.sampleQuantityExpression}</small>
              {pending && <small>{explain(pending)}</small>}
            </span>
          </label>;
        })}</div></>}
      {["request","complete","cancel"].includes(action) && !options.length &&
        <p role="alert">No unique step matches this group. Check the confirmed Matrix.</p>}
      {preset ? <label>Reason<select className="cl-select" aria-label="Reason" value={reason}
        onChange={event=>setReason(event.target.value)}>
        <option value="">Select a reason</option>{preset.map(value=><option key={value}>{value}</option>)}
      </select></label> : required && <label>Reason<input type="text" value={reason} maxLength={1000}
        onChange={event=>setReason(event.target.value)}/></label>}
      {(preset || action==="request" || action==="complete") && <label>
        {action==="request"?"Sample range or details (optional)":preset && reason==="Other"?"Explain the reason":"Details (optional)"}
        <textarea value={detail} maxLength={1000} rows={2} onChange={event=>setDetail(event.target.value)}/>
      </label>}
      {backfill && <label>Earlier completion time (local, optional)<input type="datetime-local" value={occurred}
        onChange={event=>setOccurred(event.target.value)}/></label>}
      {(historical || backfill || action==="resolve") && <label className="wb-affirm">
        <input type="checkbox" checked={confirmed} onChange={event=>confirm(event.target.checked)}/>
        {historical?"I verified the earlier execution for steps with missing records.":
          backfill?"I verified these retests were completed earlier. Resume or reopen before new testing.":
            "I verified all listed arrangements no longer apply."}
      </label>}
    </fieldset>
    <div className="wb-management-actions">
      <ActionButton size="compact" icon="arrow-left" disabled={commands.busy} onClick={commands.back}>Back</ActionButton>
      {!commands.retry && <ActionButton size="compact" icon={actionIcons[action]} type="submit" variant={action==="stop"?"risk":"primary"}
        busy={commands.busy} disabled={locked || !valid}>
        {commands.busy?"Saving…":action==="stop"?"Confirm stop":action==="resolve"?"Confirm review":actionLabels[action]}
      </ActionButton>}
    </div>
  </form>;
}
