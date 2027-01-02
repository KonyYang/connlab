import type {GroupCompletion, StepStatus, TestGroup, TestSummary} from "../../api/client";
import {tokenIdentity, type MatrixProjectionTokenCell, type MatrixProjectionViewModel} from "./projectWorkbenchMatrixProjectionSelectors";

export const reports = {
  unknown: ["Unknown", ""],
  none: ["No worksheet entry", ""],
  draft: ["Draft", "✎"],
  suggestion: ["Suggestion", "◇"],
  linked: ["Specialist link", "↗"],
  pass: ["Recorded Pass", "✓"],
  fail: ["Recorded Fail", "×"],
  pending: ["Pending", "…"],
  not_applicable: ["N/A", "–"],
  word: ["Saved in report", "R"],
  word_review: ["Check report", "!"],
  review: ["Check identity", "!"],
} as const;
export type ReportState = keyof typeof reports;
export const executionLabels = {
  tested:"Tested", not_tested:"Not tested", unknown:"Unknown",
  incomplete:"Incomplete", conflict:"Check execution", not_applicable:"N/A",
};
export function executionLabel(step:StepProgress) {
  if (step.facts?.detail_summary && !step.facts.restriction) {
    const {finished,applicable}=step.facts.detail_summary;
    return (applicable?finished+'/'+applicable+' details complete':'Check N/A details')+
      (step.facts.finished?' · Done':'');
  }
  if (step.facts?.outcome) {
    if (step.facts.outcome==="not_started") return "Not started";
    if (step.execution==="tested") return "Done";
    if (step.execution==="not_tested" || step.execution==="unknown") return "Not started";
  }
  return executionLabels[step.execution];
}
// Each step number shares the tone of its primary status.
export const markerLabels = {
  tested:["◐","On-going"], not_tested:["","Not started"], unknown:["","Unknown"],
  incomplete:["△","Incomplete"], conflict:["!","Check execution"], not_applicable:["/","N/A"],
  loading:["…","Loading status"], unavailable:["⊘","Unable to verify"], pending:["?","Pending"], review:["!","Review required"],
  pass:["✓","Pass"], fail:["×","Fail"], reported:["⚑","Reported failure"],
  retest:["↻","Retest required"], recheck:["◎","Review after retest"],
  refer:["●","Refer"], acceptable:["✓","Acceptable"], comment:["✎","Other comment"],
} as const;
export type StepMarker=keyof typeof markerLabels;

const outcomeMarkers = {
  not_started:"not_tested", ongoing:"tested", incomplete:"tested", review:"review",
  pass:"pass", acceptable:"acceptable", fail:"fail", refer:"refer", pending:"pending", not_applicable:"not_applicable",
} as const satisfies Record<NonNullable<StepStatus["outcome"]>,StepMarker>;

// Basis and retest reviews can require attention without conflicting results.
export function wordConflict(facts?:StepStatus) {
  return facts?.word_state==="conflict" && !facts.body_basis_review;
}

export function stepConflict({facts,executionConflict}:StepProgress) {
  return facts?.result_conflict || executionConflict || (wordConflict(facts) ? "Check report · Conflicting result" : undefined);
}

export function stepMarkers({execution,facts,group}:StepProgress):StepMarker[] {
  if(!facts) return ["unavailable"];
  const markers:StepMarker[]=[];
  if(facts.verified_fail) markers.push("fail");
  else if(facts.reported_fail) markers.push("reported");
  if(facts.pending) markers.push("pending");
  if(execution==="conflict" || execution==="incomplete" || execution==="not_applicable") markers.push(execution);
  if(execution==="not_tested" && (facts.verified_pass || facts.review_required)) markers.push("not_tested");
  if(execution!=="conflict" && (facts.review_required && !facts.pending_only || facts.retest_review || group?.management?.review ||
    execution==="not_tested" && facts.verified_pass)) markers.push("review");
  if(!markers.length) markers.push(facts.verified_pass && !facts.retest_id ? "pass" : execution);
  if(facts.retest_id || facts.retest_review) markers.push(facts.retest_id?"retest":"recheck");
  return markers;
}

// The server resolves the current round, including explicit Done and exclusions.
// A saved Comment alone cannot supersede it or reactivate a cleared step.
export function stepMarker(step:StepProgress, loading=false):StepMarker {
  const {facts,execution}=step;
  if(!facts) return loading?"loading":"unavailable";
  if(facts.outcome) {
    if (facts.outcome==="review" && facts.reported_not_applicable && facts.effective_tested &&
        !facts.restriction && !facts.verified_fail && !facts.reported_fail) return "not_applicable";
    const primary=outcomeMarkers[facts.outcome];
    if ((primary==="pass" || primary==="acceptable") && stepConflict(step)) return "review";
    return facts.retest_id && (primary==="pass" || primary==="acceptable") ? "tested" : primary;
  }

  // Older responses can supply evidence without a resolved step outcome.
  if(execution==="not_tested") return "not_tested";
  if(stepConflict(step) && !facts.pending && !facts.verified_fail && !facts.reported_fail) return "review";
  if(facts.verified_fail || facts.reported_fail) return "fail";
  const [primary]=stepMarkers(step);
  if(execution==="not_applicable" || facts.pending) return primary;
  if(execution!=="tested") return primary==="pass" ? execution : primary;
  const wording=commentSymbol(facts.saved_comment?.trim().toLowerCase());
  if(!wording || (wording==="acceptable" && primary!=="pass")) return primary;
  return wording;
}

export function recordedReviewMarker(step:StepProgress, status:StepMarker, needsReview:boolean):StepMarker|undefined {
  const {facts,execution}=step;
  if (status!=="review" || !needsReview || execution!=="tested" || !facts?.effective_tested ||
      facts.verified_fail || facts.retest_id || facts.retest_review) return;
  const comment=facts.saved_comment?.trim().replace(/[.。]+$/, "").toLowerCase();
  if (comment==="fail" || comment==="failed") return "fail";
  if (facts.reported_fail) return;
  if (comment==="pass" || comment==="acceptable") return comment;
  if (comment==="refer" || comment==="ref") return "refer";
}

export function displayStepMarker(step:StepProgress, loading=false):StepMarker {
  const status=stepMarker(step,loading);
  return recordedReviewMarker(step,status,!loading && needsStepReview(step)) ?? status;
}

function commentSymbol(comment?:string):StepMarker|undefined {
  switch(comment) {
    case "pass": case "on-going": return undefined;
    case "n/a": return "not_applicable";
    case "pending": return "pending";
    case "refer": return "refer";
    case "acceptable": return "acceptable";
    case "fail": case "failed": return undefined;
    default: return comment?"comment":undefined;
  }
}
// Keep independent facts in the detailed labels and filters. A typed word is
// never a decision, and a prior pass must not turn a new round green.
export function stepCaption(step:StepProgress) {
  const {facts,execution}=step;
  if (!facts) return "Unable to verify";
  if (facts.outcome) {
    if (facts.outcome==="incomplete") return "Incomplete";
    const marker=stepMarker(step);
    return facts.outcome==="review" && marker==="not_applicable" ? "N/A entered" : markerLabels[marker][1];
  }
  const markers=stepMarkers(step);
  const state=execution==="unknown"?"Not recorded":executionLabels[execution];
  const review=execution==="conflict"?"Conflict":facts.body_basis_review?"Check basis":
    facts.word_state==="conflict"?"Conflict":facts.linked && facts.evidence_review_required && !facts.pending_only?"Check source":
    execution==="incomplete"?"Incomplete":markers.includes("review")?"Review":"";
  const retest=markers.includes("retest")?"Retest":markers.includes("recheck")?"Check retest":"";
  const risk=retest || review;
  const failure=facts.verified_fail?"× Fail":facts.reported_fail?"Fail reported":"";
  if (failure) return [failure,risk].filter(Boolean).join(" · ");
  if (facts.pending) return risk?"Pending · "+risk:execution==="tested"?"Tested · Pending":"Pending · "+state;
  if (execution==="not_applicable") return "N/A";
  if (risk) return risk;
  if (markers.includes("pass")) return execution==="tested"?"✓ Pass":"Pass · "+state;
  const comment=facts.saved_comment?.trim();
  if (comment && comment.toLowerCase()!=="pass") {
    if (comment.toLowerCase()==="n/a") return "N/A · Review";
    // A full free-text comment is always available in step details.
    return comment.length<=12 && !comment.includes("\n")?comment+" · To decide":"To decide";
  }
  return state;
}

export function countProgress(summary:TestSummary) {
  return summary.finished==null ? `${summary.tested}/${summary.applicable} tested`
    : `${summary.finished}/${summary.applicable} completed`;
}

export function executionSummary(summary:TestSummary,applicableGroups?:number|null) {
  // An unresolved Matrix can also yield zero applicable steps, with no exclusions.
  const excluded=applicableGroups===0 && summary.na_groups>0 && summary.total>0 && summary.not_applicable===summary.total;
  const progress=summary.applicable ? countProgress(summary) : excluded?"Not applicable":"Check Matrix";
  return [progress,summary.on_hold && summary.on_hold+" on hold",summary.stopped && summary.stopped+" stopped",
    summary.retest_required && summary.retest_required+" needing retest",summary.management_review && "Check earlier scope"
  ].filter(Boolean).join(" · ");
}
export const groupLabels:Record<TestGroup["status"],string> = {
  completed:"Completed", in_progress:"In progress", not_tested:"Not tested", unknown:"Unknown",
  not_applicable:"Not applicable", check_execution:"Check execution", check_completion:"Check completion",
  check_matrix:"Check Matrix", review_required:"Review required",
  on_hold:"On hold",stopped:"Stopped",retest_required:"Retest required",
};

export function groupLabel(group:TestGroup){
  return group.summary.finished!=null && (group.status==="unknown" || group.status==="not_tested")
    ? "Not started" : groupLabels[group.status];
}

export function groupProgress(group:TestGroup) {
  if(group.completed) {
    const exception=group.steps.some(step=>step.outcome==="acceptable" || step.outcome==="refer" ||
      (!step.outcome && step.state==="tested" && step.effective_tested!==false && !step.restriction &&
        /^(acceptable|refer|ref)$/i.test(step.saved_comment?.trim().replace(/[.。]+$/, "") ?? "")));
    return exception ? "completed_with_exceptions" : "completed";
  }
  if(group.status==="not_applicable") return "not_applicable";
  return group.status==="in_progress" || group.summary.tested || group.summary.incomplete || group.summary.conflict ||
    group.status==="retest_required" ? "in_progress" : "not_started";
}

// The summary retains signed failures for traceability during a retest.
// Only an active, confirmed failure should override the group number's color.
export function hasCurrentFailure(group:TestGroup) {
  return group.steps.some(step=>step.verified_fail && !step.restriction && !step.retest_id && !step.retest_review &&
    (!!step.detail_summary?.failed || step.state==="tested" && step.effective_tested!==false &&
      step.finished!==false && (step.outcome==null || step.outcome==="fail")));
}

export function groupStepTooltips(steps:Iterable<StepProgress>) {
  const groups=new Map<string,{failures:string[];others:string[]}>();
  for (const step of steps) {
    const {cell,execution,facts}=step;
    if (!facts || isNotStarted(step)) continue;
    const recorded=facts.state==="tested" || facts.effective_tested || execution==="not_applicable" ||
      facts.written || facts.decision || facts.reported_fail || facts.detail_summary?.finished ||
      (!facts.suggestion && (facts.saved_result?.trim() || facts.saved_comment?.trim()));
    if (!recorded) continue;
    const marker=displayStepMarker(step);
    const review=needsStepReview(step);
    if ((marker==="pass" && !review) || marker==="not_tested" || marker==="unknown") continue;
    const reported=facts.reported_fail && !facts.verified_fail && facts.outcome!=="fail";
    const status=facts.verified_fail ? "Fail" : reported ? "Fail reported" : marker!==stepMarker(step) ?
      markerLabels[marker][1] : facts.outcome ? stepCaption(step) : markerLabels[marker][1];
    let group=groups.get(cell.groupKey);
    if (!group) {
      group={failures:[],others:[]};
      groups.set(cell.groupKey,group);
    }
    const lines=status==="Fail" || status==="Fail reported" ? group.failures : group.others;
    lines.push(`Step ${cell.rawToken} · ${cell.testItem} · ${status}${review && status!=="Review required"?" · Review required":""}`);
  }
  return new Map(Array.from(groups,([key,{failures,others}])=>[key,[...failures,...others].join("\n")]));
}

export function reviewCount(summary:TestSummary, count=summary.finished==null ? summary.pending_review : summary.review_required) {
  return count && count+" pending review";
}

export function isRemaining(step:StepProgress){
  return step.execution!=="not_applicable" && !(step.facts?.finished ?? (step.execution==="tested"));
}

export const filters = {
  all:"All steps", remaining:"Remaining", tested:"Tested", not_tested:"Not tested", execution_unknown:"Unknown",
  missing:"Missing records", fail:"Failed", reported:"Reported failures", attention:"Needs review", open:"Open groups",
  on_hold:"On hold", stopped:"Stopped", retest_required:"Retest required",
  pending:"Pending", draft:"Drafts & suggestions", signed:"Decisions", linked:"Specialist link",
  written:"Saved in report", none:"No worksheet entry",
};
export type Filter = keyof typeof filters;
export type MatrixView = {search: string; filter: Filter};
export const defaultView: MatrixView = {search:"",filter:"all"};

export type StepProgress = {
  cell: MatrixProjectionTokenCell;
  unique: boolean;
  execution: keyof typeof executionLabels;
  facts?: StepStatus;
  executionConflict?: string;
  written: boolean;
  report: ReportState;
  group?: GroupCompletion["groups"][number];
  words: string;
};

function recordStatus(facts?:StepStatus): ReportState {
  if (!facts) return "unknown";
  if (facts.word_state==="conflict" || facts.word_state==="outdated" || facts.body_basis_review) return "word_review";
  if (facts.linked) return "linked";
  if (facts.written) return "word";
  if (facts.decision) return facts.decision;
  if (facts.suggestion) return "suggestion";
  if (facts.draft) return "draft";
  return "none";
}

export function buildProgress(plan:MatrixProjectionViewModel,completion:GroupCompletion|null) {
  const groups=new Map(completion?.groups.map(group=>[group.group_key,group]));
  const cells=plan.rows.flatMap(row=>Object.values(row.cellsByGroupKey).flat());
  const counts=new Map<string,number>();
  for (const {tokenReference:key} of cells) counts.set(key,(counts.get(key) ?? 0)+1);
  const records=new Map<string,StepStatus|null>();
  for (const group of completion?.groups ?? []) {
    for (const row of group.steps) {
      const key=tokenIdentity(completion!.confirmed_matrix_id,row.group_id,row.row_id,row.step_token);
      records.set(key,records.has(key) || group.group_id!==row.group_id ? null : row);
    }
  }
  const steps=new Map<MatrixProjectionTokenCell,StepProgress>();
  for (const cell of cells) {
    const key=cell.tokenReference;
    const unique=!!cell.evidenceStep && counts.get(key)===1 && records.get(key)!==null;
    const group=groups.get(cell.groupKey);
    const valid=unique && cell.evidenceStep?.projectId===completion?.project_id && cell.evidenceStep?.group===group?.group_id;
    const facts=valid ? records.get(key) ?? undefined : undefined;
    const execution=facts?.restriction ?? (facts?.state==="tested" && facts.effective_tested===false
      ? "conflict" : facts?.state ?? "unknown");
    const executionConflict=execution==="conflict" ? facts?.blocked || "Check execution" : undefined;
    const report=unique ? recordStatus(facts) : "review";
    const words=[cell.testItem,cell.groupLabel,"Group "+cell.groupLabel,cell.rawToken,cell.description,
      cell.method,cell.condition,cell.requirement,cell.section].join(" ").toLowerCase();
    steps.set(cell,{cell,unique,execution,executionConflict,written:!!facts?.written,report,group,facts,words});
  }
  return {steps,groups};
}

export function isNotStarted({facts,execution}:StepProgress) {
  return facts?.outcome ? facts.outcome==="not_started" : execution==="not_tested";
}

export function hasMissingRecords(step: StepProgress) {
  const {facts,unique} = step;
  return unique && !!facts?.missing_records?.length && !isNotStarted(step) && facts.outcome!=="ongoing" &&
    !stepConflict(step) && !facts.retest_id && !facts.retest_review;
}

export function needsStepReview(step:StepProgress) {
  if (isNotStarted(step) || step.facts?.outcome==="ongoing") return false;
  if (hasMissingRecords(step)) return true;
  const {facts,group,report}=step;
  return facts
    ? !!(facts.outcome==="review" || stepConflict(step) || facts.review_required ||
         facts.reported_fail && !facts.verified_fail || facts.retest_review ||
         group?.management?.review || step.execution==="incomplete" ||
         group?.status==="check_completion" || group?.status==="review_required" || group?.status==="check_matrix")
    : !!step.executionConflict || !!group?.needs_review || ["pending","review","word_review"].includes(report);
}

export function matchesProgress(step: StepProgress, view: MatrixView) {
  if (!step.words.includes(view.search.trim().toLowerCase())) return false;
  const {report,group,facts} = step;
  switch (view.filter) {
    case "all": return true;
    case "missing": return hasMissingRecords(step);
    case "on_hold":
    case "stopped": return group?.status===view.filter;
    case "retest_required": return !!facts?.retest_id;
    case "remaining": return isRemaining(step);
    case "tested": return step.execution === "tested";
    case "not_tested": return isNotStarted(step);
    case "execution_unknown": return step.execution === "unknown";
    case "attention": return needsStepReview(step);
    case "fail": return !!facts?.verified_fail || facts?.outcome==="fail";
    case "reported": return !!(facts?.reported_fail && !facts.verified_fail);
    case "written": return step.written;
    case "pending": return facts?.outcome ? facts.outcome==="pending" : !!facts?.pending;
    case "linked": return !!facts?.linked;
    case "open": return !!group && !group.completed && group.status !== "not_applicable";
    case "signed": return !!facts?.decision && facts.decision!=="pending";
    case "draft": return !!(facts?.draft || facts?.suggestion);
    case "none": return !!facts && !facts.has_entry && !facts.linked && !facts.written;
    default: return false;
  }
}


export function reportLabel(step:StepProgress) {
  const {report,written,facts}=step;
  if (!facts) return reports[report][0];
  const result=facts.outcome ? stepCaption(step) : facts.verified_fail ? "Verified Fail" : facts.reported_fail ? "Fail reported" :
    stepMarkers(step).includes("pass") ? "Verified Pass" : facts.previous_fail ? "Previous Fail" : undefined;
  const word=facts.word_state==="outdated" ? "Review again · Previous result in report" :
    facts.word_state==="conflict" ? (facts.body_basis_review ? "Check basis" : "Check report · Conflicting result") :
    written ? "Saved in report" : facts.word_state==="ready" && facts.decision ? "Not yet written" : undefined;
  const label=result ?? (facts.pending ? "Pending" : facts.linked ? "Specialist link · Check mapping and evidence" :
    facts.suggestion ? "Suggestion" : facts.draft ? "Draft" : undefined);
  return [label,word,facts.reported_fail && result!=="Fail reported" && markerLabels.reported[1],
    facts.retest_id && (facts.previous_pass || facts.verified_pass) && "Previous Pass",
    facts.retest_id && markerLabels.retest[1],facts.retest_review ? markerLabels.recheck[1] :
    facts.review_required && !facts.pending_only && facts.outcome!=="review" && "Review required"].filter(Boolean).join(" · ") || (report==="pass"?"Review required":reports[report][0]);
}
