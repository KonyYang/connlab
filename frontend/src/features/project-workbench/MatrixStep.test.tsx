import {afterEach,expect,it,vi} from "vitest";
import {cleanup,fireEvent,render,screen} from "@testing-library/react";
import type {StepStatus} from "../../api/client";
import {MatrixStep} from "./MatrixStep";
import {matchesProgress,type StepProgress} from "./matrixProgress";

afterEach(cleanup);

const reason="Enter the leakage current with its unit in Results.";

function renderStep(overrides:Partial<StepStatus>={}) {
  const facts={
    state:"tested", outcome:"review", effective_tested:true, saved_comment:"Pass", saved_result:"1",
    verified_pass:false, reasons:[reason], ...overrides,
  } as StepStatus;
  const step:StepProgress={
    cell:{tokenReference:"L:2",groupKey:"L",groupLabel:"L",rawToken:"2",sequence:2,statusTone:"unknown",
      sampleQuantityExpression:"3",testItem:"Dielectric Withstanding Voltage",section:"6",method:"GS-12-5612",
      condition:"6800VAC, 60 seconds",requirement:"No evidence of arc-over or insulation breakdown"},
    unique:true, execution:facts.state, facts, written:false, report:"draft", words:"",
  };
  const needsReview=matchesProgress(step,{search:"",filter:"attention"});
  render(<MatrixStep step={step} loading={false} selected={false} needsReview={needsReview}
    activate={vi.fn()} restoring={{current:false}}/>);
  return screen.getByRole("button",{name:"2"});
}

it.each([
  ["Pass","pass","Pass",{}],
  ["Acceptable","acceptable","Acceptable",{result_conflict:"Compare the reading with the requirement."}],
] as const)("keeps the recorded %s check alongside the review bell", (comment,marker,label,overrides)=>{
  const button=renderStep({saved_comment:comment,...overrides});
  expect(button.getAttribute("data-report")).toBe(marker);
  expect(button.querySelector('[data-marker="'+marker+'"]')?.textContent).toBe("✓");
  expect(button.querySelector(".wb-step-review svg")).toBeTruthy();
  expect(button.hasAttribute("data-conflict")).toBe(false);
  expect(button.getAttribute("aria-description")).toContain("Recorded "+label);
  fireEvent.focus(button);
  expect(screen.getByRole("tooltip").textContent).toBe(
    "result_conflict" in overrides ? overrides.result_conflict : reason,
  );
});

it.each([
  {state:"not_tested",outcome:"not_started",effective_tested:false},
  {verified_fail:true},
  {reported_fail:true},
  {retest_id:"new-round"},
] satisfies Partial<StepStatus>[])("does not display a saved Pass as current for %o", overrides=>{
  const button=renderStep(overrides);
  expect(button.querySelector('[data-marker="pass"]')).toBeNull();
});
