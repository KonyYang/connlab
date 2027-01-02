import {memo, useLayoutEffect, useRef, useState} from "react";
import {createPortal} from "react-dom";
import {UiIcon} from "../../components/common/UiIcon";
import {executionLabel, isNotStarted, markerLabels, stepCaption, stepMarker, stepConflict, hasMissingRecords, reportLabel, type StepMarker, type StepProgress} from "./matrixProgress";
import type {MatrixProjectionTokenCell} from "./projectWorkbenchMatrixProjectionSelectors";

type Props = {
  step: StepProgress;
  loading: boolean;
  selected: boolean;
  needsReview: boolean;
  activate: (cell: MatrixProjectionTokenCell, button: HTMLButtonElement, panel?:"details") => void;
  restoring: {current:boolean};
};

export function StepSymbol({marker}:{marker:StepMarker}) {
  const symbol=markerLabels[marker][0];
  if (!symbol) return null;
  return <span aria-hidden="true" data-marker={marker}>{symbol}</span>;
}

// Keep the review reason visible outside the scrollable table.
function Hint({reason,button,dismiss}: {
  reason:string; button:HTMLButtonElement; dismiss:()=>void;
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
  return <div className="wb-step-hint" ref={box} role="tooltip">{reason}</div>;
}

function recordedReviewMarker(step: StepProgress) {
  const {facts, execution} = step;
  if (execution!=="tested" || !facts?.effective_tested || facts.verified_fail || facts.reported_fail ||
      facts.retest_id || facts.retest_review) return;
  const comment=facts.saved_comment?.trim().replace(/[.。]+$/, "").toLowerCase();
  if (comment==="pass" || comment==="acceptable") return comment;
}

function describeStep(step:StepProgress, loading:boolean, reviewReason?:string, recorded?:StepMarker) {
  if (loading) return markerLabels.loading[1];
  if (isNotStarted(step)) return executionLabel(step);
  const {execution,facts}=step;
  const progress=step.executionConflict ? "Check execution · "+step.executionConflict :
    !facts?.outcome && execution==="unknown" ? "Execution unknown" : executionLabel(step);
  // The outcome and saved comment often say the same thing.
  // Keep the authored comment intact even when it contains a separator.
  const labels=new Set([progress,"Chapter 6",...reportLabel(step).split(" · ")]);
  if (!facts?.pending && !facts?.verified_pass && !facts?.verified_fail && !facts?.reported_fail) {
    labels.add(stepCaption(step));
  }
  if(reviewReason) labels.add(reviewReason);
  if(facts?.result_conflict) labels.add(facts.result_conflict);
  if(facts?.saved_comment && facts.outcome!=="not_started") {
    labels.add(recorded ? "Recorded "+markerLabels[recorded][1] : facts.saved_comment);
  }
  return Array.from(labels).join(" · ");
}

export const MatrixStep = memo(function MatrixStep({step,loading,selected,needsReview,activate,restoring}: Props) {
  const [show,setShow] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const timer = useRef<number | undefined>(undefined);
  const hide = () => { clearTimeout(timer.current); setShow(false); };
  useLayoutEffect(() => () => clearTimeout(timer.current),[]);
  const {cell,unique} = step;
  const number=cell.rawToken.match(/^\p{Decimal_Number}+/u)?.[0] ?? cell.rawToken;
  const note=cell.rawToken.slice(number.length);
  const status=stepMarker(step,loading);
  // The badge can show the operator's recorded verdict while the bell carries the unresolved evidence.
  const recorded=status==="review" && !loading && needsReview ? recordedReviewMarker(step) : undefined;
  const main=recorded ?? status;
  const conflict=stepConflict(step);
  const recordIssue=hasMissingRecords(step) ? "Original test data missing" : undefined;
  const defaultReviewReason=step.facts?.reported_fail ? "Reported failure" : "Review required";
  const reviewReason=needsReview
    ? conflict || recordIssue || step.facts?.reasons?.[0] || defaultReviewReason
    : undefined;
  const description=describeStep(step,loading,reviewReason,recorded);
  const previewReason = () => {
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setShow(true),250);
  };
  return <span className="wb-step">
    <button
      onMouseEnter={reviewReason ? previewReason : undefined}
      onMouseLeave={hide}
      ref={button} type="button" data-report={main}
      data-conflict={!recorded && main!=="not_tested" && main!=="not_applicable" && conflict ? true : undefined}
      className={`runtime-console-matrix-token${selected ? " is-selected" : ""}`}
      data-step-link={unique ? `Open ${cell.groupLabel} · Step ${cell.rawToken} in Test Results` : undefined}
      aria-label={cell.rawToken}
      aria-description={[cell.groupLabel,cell.testItem,description,cell.method,cell.condition,cell.requirement].filter(Boolean).join(" · ")}
      aria-keyshortcuts="F2"
      onFocus={() => { if (reviewReason && !restoring.current) setShow(true); }}
      onBlur={hide}
      onKeyDown={event => {
        if (event.key === " " || (event.key === "Enter" && event.repeat)) event.preventDefault();
        if (event.key === "Escape") hide();
        if (event.key === "F2") {
          event.preventDefault(); hide();
          if (!event.repeat) activate(cell,event.currentTarget,"details");
        }
      }}
      onClick={event => { hide(); activate(cell,event.currentTarget); }}>
      <span className="wb-step-core">
        <StepSymbol marker={main}/>
        <span className="wb-step-number">{number}{note && <sup>{note}</sup>}</span>
        {reviewReason && <span className="wb-step-review"><UiIcon name="bell"/></span>}
      </span>
    </button>
    {show && reviewReason && button.current && createPortal(
      <Hint reason={reviewReason} button={button.current} dismiss={hide}/>,document.body)}
  </span>;
});
