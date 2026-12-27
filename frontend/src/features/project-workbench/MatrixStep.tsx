import {memo, useLayoutEffect, useRef, useState} from "react";
import {createPortal} from "react-dom";
import {ActionButton, IconButton} from "../../components/common/Actions";
import {StepReportEvidence} from "../report-workspace/StepReportEvidence";
import {stepQuery} from "../report-workspace/stepLink";
import {executionLabels, executionMarks, groupLabels, reportLabel, reports, type StepProgress} from "./matrixProgress";
import type {MatrixProjectionTokenCell} from "./projectWorkbenchMatrixProjectionSelectors";

type Props = {
  step: StepProgress;
  selected: boolean;
  activate: (cell: MatrixProjectionTokenCell, button: HTMLButtonElement) => void;
  restoring: {current:boolean};
};

function StepFacts({step}: {step:StepProgress}) {
  const {cell,group,facts} = step;
  return <>
    <strong>{cell.groupLabel} · Step {cell.rawToken} · {cell.testItem}</strong>
    <dl>
      {cell.description && cell.description !== cell.testItem && <><dt>Description</dt><dd>{cell.description}</dd></>}
      <dt>Method</dt><dd>{cell.method || "—"}</dd>
      <dt>Condition</dt><dd>{cell.condition || "—"}</dd>
      <dt>Requirement</dt><dd>{cell.requirement || "—"}</dd>
      <dt>Samples</dt><dd>{cell.sampleQuantityExpression}</dd>
      <dt>Group</dt><dd>{group ? groupLabels[group.status] : "Unknown"}{group?.historical && " · Historical"}</dd>
      <dt>Execution</dt><dd>{executionLabels[step.execution]}
        {step.executionConflict && <div className="wb-execution-conflict">Tested conflict · {step.executionConflict}</div>}</dd>
      <dt>Chapter 6</dt><dd>{reportLabel(step)}
        {step.facts?.reasons.map(reason => <div key={reason}>{reason}</div>)}</dd>
      {facts?.saved_result && <><dt>Saved result</dt><dd>{facts.saved_result}</dd></>}
    </dl>
  </>;
}

function Evidence({step,close,openReport}: {step:StepProgress; close:()=>void; openReport:()=>void}) {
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
    <StepFacts step={step}/>
    {step.unique && link && <StepReportEvidence projectId={link.projectId} step={link}/>}
  </dialog>;
}

// The popover is outside the scrollable table. Hover and focus only use the
// already loaded plan and worksheet summary, never the full coverage reader.
function Hint({step,button,inspect,dismiss}: {
  step:StepProgress; button:HTMLButtonElement; inspect:()=>void; dismiss:()=>void;
}) {
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = box.current!;
    const target = button.getBoundingClientRect();
    const above = target.top - 12, below = innerHeight - target.bottom - 12;
    el.style.left = Math.max(8,Math.min(target.left-12,innerWidth-el.offsetWidth-8))+"px";
    el.style.maxHeight = Math.max(100,above,below)+"px";
    el.style.top = (below < el.offsetHeight && above > below ? target.top-el.offsetHeight : target.bottom)+"px";
    const hide = (event:Event) => { if (!el.contains(event.target as Node)) dismiss(); };
    window.addEventListener("scroll",hide,true);
    window.addEventListener("resize",hide);
    return () => {
      window.removeEventListener("scroll",hide,true);
      window.removeEventListener("resize",hide);
    };
  },[button,dismiss]);
  return <div className="wb-step-hint" ref={box} role="region" aria-label="Step summary">
    <StepFacts step={step}/>
    {step.unique && <ActionButton icon="reports" size="compact" variant="quiet" tabIndex={-1}
      onMouseDown={event => event.preventDefault()} onClick={inspect}>Report evidence · F2</ActionButton>}
  </div>;
}

export const MatrixStep = memo(function MatrixStep({step,selected,activate,restoring}: Props) {
  const [show,setShow] = useState(false);
  const [details,setDetails] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const timer = useRef<number | undefined>(undefined);
  const hide = () => { clearTimeout(timer.current); setShow(false); };
  const inspect = () => { hide(); setDetails(true); };
  useLayoutEffect(() => () => clearTimeout(timer.current),[]);
  const {cell,report,unique,execution,facts} = step;
  const label = reportLabel(step);
  const progress = step.executionConflict ? "Tested conflict · "+step.executionConflict :
    execution === "unknown" ? "Execution unknown" : executionLabels[execution];
  const verdict = facts?.verified_fail ? "fail" : facts?.reported_fail ? "reported" :
    facts?.review_required || facts?.retest_review ? "review" : facts?.verified_pass ? "pass" : undefined;
  const mark = verdict === "fail" ? "×" : execution==="conflict" || execution==="not_applicable" ? "" :
    verdict === "reported" || verdict === "review" ? "!" :
    verdict === "pass" || report === "pass" || report === "fail" ? "" : reports[report][1];
  return <span className="wb-step"
    onMouseEnter={() => { if (!details) timer.current = window.setTimeout(() => setShow(true),250); }}
    onMouseLeave={hide}>
    <button
      ref={button} type="button" data-report={verdict ?? (report==="pass" || report==="fail" ? "none" : report)}
      className={`runtime-console-matrix-token${selected ? " is-selected" : ""}`}
      data-step-link={unique ? `Open ${cell.groupLabel} · Step ${cell.rawToken} in Test Results` : undefined}
      aria-description={`${cell.groupLabel} · ${cell.testItem} · ${progress} · Chapter 6 · ${label} · ${cell.method} · ${cell.condition} · ${cell.requirement}`}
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
      <span aria-hidden="true" className={step.executionConflict ? "wb-execution-conflict" : "wb-execution"}
        data-execution={execution}>{executionMarks[execution]}</span>
      {cell.rawToken}{mark && <span aria-hidden="true">{mark}</span>}
      {facts?.retest_id && <span className="wb-retest-mark" aria-hidden="true">↻</span>}
    </button>
    {show && !details && button.current && createPortal(
      <Hint step={step} button={button.current} inspect={inspect} dismiss={hide}/>,document.body)}
    {details && createPortal(<Evidence step={step} close={() => setDetails(false)}
      openReport={() => { if (button.current) activate(cell,button.current); }}/>,document.body)}
  </span>;
});
