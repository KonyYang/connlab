import {memo, useLayoutEffect, useRef, useState} from "react";
import {createPortal} from "react-dom";
import {ActionButton, IconButton} from "../../components/common/Actions";
import {StepReportEvidence} from "../report-workspace/StepReportEvidence";
import {stepQuery} from "../report-workspace/stepLink";
import {executionLabel, markerLabels, stepCaption, stepSymbols, stepConflict, wordConflict, groupLabel, reportLabel, type StepMarker, type StepProgress} from "./matrixProgress";
import type {MatrixProjectionTokenCell} from "./projectWorkbenchMatrixProjectionSelectors";

type Props = {
  step: StepProgress;
  loading: boolean;
  selected: boolean;
  activate: (cell: MatrixProjectionTokenCell, button: HTMLButtonElement, inspect?:boolean) => void;
  restoring: {current:boolean};
};

export function StepSymbol({marker}:{marker:StepMarker}) {
  const symbol=markerLabels[marker][0];
  if (!symbol) return null;
  return <span aria-hidden="true" data-marker={marker}>
    {marker==="acceptable" ? <svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor"
      strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M3 11.2 8 16.3 17.7 3.8"/>
      <circle cx="7.4" cy="5.4" r="2.3" fill="currentColor" stroke="none"/>
    </svg> : symbol}
  </span>;
}

function StepFacts({step,loading,compact=false}: {step:StepProgress;loading:boolean;compact?:boolean}) {
  const {cell,group,facts} = step;
  const status=loading ? markerLabels.loading[1] : facts ? reportLabel(step) :
    [markerLabels.unavailable[1],!step.unique && reportLabel(step)].filter(Boolean).join(" · ");
  const execution=loading ? "…" : executionLabel(step);
  const chapterStatus=compact && status.startsWith(execution+" · ") ? status.slice(execution.length+3) : status;
  const issue=compact && !loading && (facts?.result_conflict || step.executionConflict ||
    facts?.reasons?.find(reason=>reason && !status.includes(reason)));
  return <>
    <strong>{cell.groupLabel} · Step {cell.rawToken} · {cell.testItem}</strong>
    {issue && !status.includes(issue) && <p className="wb-step-hint-reason">{issue}</p>}
    <dl>
      {!compact && <>
        {cell.description && cell.description !== cell.testItem && <><dt>Description</dt><dd>{cell.description}</dd></>}
        <dt>Method</dt><dd>{cell.method || "—"}</dd>
        <dt>Condition</dt><dd>{cell.condition || "—"}</dd>
      </>}
      {(!compact || cell.requirement) && <><dt>Requirement</dt><dd>{cell.requirement || "—"}</dd></>}
      {!compact && <>
        <dt>Samples</dt><dd>{cell.sampleQuantityExpression}</dd>
        <dt>Group</dt><dd>{group ? groupLabel(group) : loading ? "…" : "Unknown"}{group?.historical && " · Historical"}</dd>
      </>}
      <dt>Execution</dt><dd>{execution}
        {!compact && step.executionConflict && <div className="wb-execution-conflict">{step.executionConflict}</div>}</dd>
      <dt>Chapter 6</dt><dd><span className={!compact && wordConflict(facts)?"wb-execution-conflict":undefined}>{chapterStatus}</span>
        {!compact && Array.from(new Set([facts?.result_conflict,...facts?.reasons ?? []])).map(reason =>
          reason && reason!==step.executionConflict && <div key={reason}
            className={reason===facts?.result_conflict?"wb-execution-conflict":undefined}>{reason}</div>)}</dd>
      {facts?.saved_comment && <><dt>Comment</dt><dd>{facts.saved_comment}</dd></>}
      {facts?.saved_result && <><dt>Saved result</dt><dd>{facts.saved_result}</dd></>}
    </dl>
  </>;
}

function Evidence({step,loading,close,openReport}: {step:StepProgress; loading:boolean; close:()=>void; openReport:()=>void}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const el = dialog.current!;
    el.showModal();
    return () => el.close();
  }, []);
  const link = step.cell.evidenceStep;
  const href = link && `/projects/${encodeURIComponent(link.projectId)}/report-workspace?${stepQuery(link)}`;
  return <dialog ref={dialog} className="wb-evidence" aria-label="Step details" onCancel={close}
    onClick={event => {
      // Preserve the existing full report link, including native open-in-new-tab.
      const anchor = (event.target as Element).closest("a");
      if (!anchor || anchor.getAttribute("href") !== href || event.button !== 0 ||
          event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      close();
      openReport();
    }}>
    <IconButton label="Close details" icon="close" variant="quiet" onClick={close}/>
    <StepFacts step={step} loading={loading}/>
    {step.unique && link && <StepReportEvidence projectId={link.projectId} step={link}/>}
  </dialog>;
}

// The popover is outside the scrollable table. Hover and focus only use the
// already loaded plan and worksheet summary, never the full coverage reader.
function Hint({step,loading,button,inspect,dismiss}: {
  step:StepProgress; loading:boolean; button:HTMLButtonElement; inspect:()=>void; dismiss:()=>void;
}) {
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = box.current!;
    const target = button.getBoundingClientRect();
    const above = target.top - 12, below = innerHeight - target.bottom - 12;
    el.style.left = Math.max(8,Math.min(target.left-12,innerWidth-el.offsetWidth-8))+"px";
    el.style.maxHeight = Math.max(100,above,below)+"px";
    el.style.top = (below < el.offsetHeight && above > below ? target.top-el.offsetHeight : target.bottom)+"px";
    const hide = (event:Event) => {
      if (!(event.target instanceof Node) || !el.contains(event.target)) dismiss();
    };
    window.addEventListener("scroll",hide,true);
    window.addEventListener("resize",hide);
    return () => {
      window.removeEventListener("scroll",hide,true);
      window.removeEventListener("resize",hide);
    };
  },[button,dismiss]);
  return <div className="wb-step-hint" ref={box} role="region" aria-label="Step summary">
    <StepFacts step={step} loading={loading} compact/>
    {step.unique && <ActionButton icon="reports" size="compact" variant="quiet" tabIndex={-1}
      onMouseDown={event => event.preventDefault()} onClick={inspect}>Report evidence · F2</ActionButton>}
  </div>;
}

function describeStep(step:StepProgress, loading:boolean, risks:StepMarker[]) {
  if (loading) return markerLabels.loading[1];
  const {execution,facts}=step;
  const progress=step.executionConflict ? "Check execution · "+step.executionConflict :
    !facts?.outcome && execution==="unknown" ? "Execution unknown" : executionLabel(step);
  // The outcome, secondary marker and saved comment often say the same thing.
  // Keep the authored comment intact even when it contains a separator.
  const labels=new Set([progress,"Chapter 6",...reportLabel(step).split(" · ")]);
  if (!facts?.pending && !facts?.verified_pass && !facts?.verified_fail && !facts?.reported_fail) {
    labels.add(stepCaption(step));
  }
  for(const key of risks) labels.add(markerLabels[key][1]);
  if(facts?.result_conflict) labels.add(facts.result_conflict);
  if(facts?.saved_comment && facts.outcome!=="not_started") labels.add(facts.saved_comment);
  return Array.from(labels).join(" · ");
}

export const MatrixStep = memo(function MatrixStep({step,loading,selected,activate,restoring}: Props) {
  const [show,setShow] = useState(false);
  const [details,setDetails] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const timer = useRef<number | undefined>(undefined);
  const hide = () => { clearTimeout(timer.current); setShow(false); };
  const inspect = () => { hide(); setDetails(true); };
  useLayoutEffect(() => () => clearTimeout(timer.current),[]);
  const {cell,unique} = step;
  const [main,...risks]=stepSymbols(step,loading);
  const description=describeStep(step,loading,risks);
  return <span className="wb-step"
    onMouseEnter={() => { if (!details) timer.current = window.setTimeout(() => setShow(true),250); }}
    onMouseLeave={hide}>
    <button
      ref={button} type="button" data-report={main} data-conflict={stepConflict(step) ? true : undefined}
      className={`runtime-console-matrix-token${selected ? " is-selected" : ""}`}
      data-step-link={unique ? `Open ${cell.groupLabel} · Step ${cell.rawToken} in Test Results` : undefined}
      aria-description={[cell.groupLabel,cell.testItem,description,cell.method,cell.condition,cell.requirement].filter(Boolean).join(" · ")}
      aria-keyshortcuts="F2"
      onFocus={() => { if (!restoring.current && !details) setShow(true); }}
      onBlur={hide}
      onContextMenu={event => {event.preventDefault(); inspect();}}
      onKeyDown={event => {
        if (event.key === " " || (event.key === "Enter" && event.repeat)) event.preventDefault();
        if (event.key === "Escape") hide();
        if (event.key === "F2") {event.preventDefault(); inspect();}
      }}
      onClick={event => { hide(); activate(cell,event.currentTarget); }}>
      <span className="wb-step-core">
        <StepSymbol marker={main}/>
        <span className="wb-step-number">{cell.rawToken}</span>
      </span>
      {risks.map(key=><StepSymbol key={key} marker={key}/>)}
    </button>
    {show && !details && button.current && createPortal(
      <Hint step={step} loading={loading} button={button.current} inspect={inspect} dismiss={hide}/>,document.body)}
    {details && createPortal(<Evidence step={step} loading={loading} close={() => setDetails(false)}
      openReport={() => { if (button.current) activate(cell,button.current,true); }}/>,document.body)}
  </span>;
});
