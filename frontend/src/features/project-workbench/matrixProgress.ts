import {resultState} from "../report-workspace/worksheetState";
import type {GroupCompletion} from "../../api/client";
import type {WorksheetDraft, WorksheetDrafts, WorksheetIdentity} from "../../api/resultsWorksheet";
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
  word: ["Written to Word", "W"],
  word_review: ["Check Word", "!"],
  review: ["Check identity", "!"],
} as const;
export type ReportState = keyof typeof reports;
export const filters = {
  all: "All steps", attention: "Needs review", fail: "Recorded Fail", pending: "Pending",
  draft: "Drafts & suggestions", signed: "Decisions", linked: "Specialist link",
  none: "No worksheet entry", open: "Open groups",
};
export type Filter = keyof typeof filters;
export type MatrixView = {search: string; filter: Filter};
export const defaultView: MatrixView = {search:"",filter:"all"};

export type StepProgress = {
  cell: MatrixProjectionTokenCell;
  unique: boolean;
  linked?: boolean;
  report: ReportState;
  record?: WorksheetDraft;
  group?: GroupCompletion["groups"][number];
  words: string;
};

function identity(matrix: string, key: WorksheetIdentity) {
  return tokenIdentity(matrix,key.group_id,key.row_id,key.step_token);
}

function recordStatus(record?: WorksheetDraft): ReportState {
  if (!record) return "none";
  // Older overviews carry no verified per-row Word state.
  const state=resultState(record);
  if (state.written) return "word";
  if (state.review ||
      (!record.word_state && record.basis !== "none")) return "word_review";
  if (state.outcome) return state.outcome;
  if (state.source==="suggestion") return "suggestion";
  return record.result || record.comment || record.observation ? "draft" : "none";
}

export function buildProgress(plan: MatrixProjectionViewModel, completion: GroupCompletion | null,
  drafts: WorksheetDrafts | null) {
  const groups = new Map(completion?.groups.map(group => [group.group_key, group]));
  const cells = plan.rows.flatMap(row => Object.values(row.cellsByGroupKey).flat());
  const counts = new Map<string,number>();
  for (const {tokenReference:key} of cells) counts.set(key,(counts.get(key) ?? 0)+1);
  const records = new Map<string,WorksheetDraft | null>();
  for (const row of drafts?.rows ?? []) {
    const key = identity(plan.confirmedMatrixId,row);
    records.set(key,records.has(key) ? null : row);
  }
  const linked = new Set(drafts?.blocked?.map(row => identity(plan.confirmedMatrixId,row)));
  const steps = new Map<MatrixProjectionTokenCell,StepProgress>();
  for (const cell of cells) {
    const key = cell.tokenReference;
    const unique = !!cell.evidenceStep && counts.get(key) === 1;
    const row = records.get(key);
    const needsWordReview = row?.word_state === "conflict" || row?.word_state === "outdated";
    const specialist = linked.has(key);
    const report = !unique || row === null ? "review" : !drafts ? "unknown" :
      specialist && !needsWordReview ? "linked" : recordStatus(row);
    const words = [cell.testItem, cell.groupLabel, cell.rawToken, cell.description,
      cell.method,cell.condition,cell.requirement,cell.section].join(" ").toLowerCase();
    steps.set(cell,{cell,unique,report,group:groups.get(cell.groupKey),words,linked:specialist,
      record:unique && row && (!specialist || needsWordReview) ? row : undefined});
  }
  return {steps,groups};
}

export function matchesProgress(step: StepProgress, view: MatrixView) {
  if (!step.words.includes(view.search.trim().toLowerCase())) return false;
  const {report,group} = step;
  const decision = step.record?.word_state === "written" ? step.record.decision?.outcome : undefined;
  const status = decision || report;
  switch (view.filter) {
    case "all": return true;
    case "attention": return !!group?.needs_review || ["fail","pending","review","word_review","linked"].includes(status);
    case "fail":
    case "pending": return report === view.filter || (report === "word_review" && step.record?.decision?.outcome === view.filter) || decision===view.filter;
    case "linked": return report === "linked" || (report === "word_review" && !!step.linked);
    case "open": return !!group && (!group.completed || group.needs_review);
    case "signed": return ["pass","fail","not_applicable"].includes(status);
    case "draft": return report === "draft" || report === "suggestion";
    default: return report === view.filter;
  }
}


export function reportLabel({report, record}:StepProgress) {
  const outcome = record?.decision?.outcome;
  if (report === "word_review" && record?.word_state === "outdated") return "Review again · Previous result in Word";
  if (report === "word_review" && record?.word_state === "conflict") return "Check Word · Conflicting result";
  if (record?.word_state === "written" && outcome) return reports[outcome][0]+" · Written to Word";
  if (record?.word_state === "ready" && outcome) return reports[outcome][0]+" · Not yet written";
  if (report === "word_review" && outcome) return `${reports[outcome][0]} · Check Word`;
  if (report === "linked") return "Specialist link · Check mapping and evidence";
  return reports[report][0];
}
