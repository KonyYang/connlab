import {resultState} from "../report-workspace/worksheetState";
import type {Entry} from "../report-workspace/worksheetEdits";
import type {GroupCompletion} from "../../api/client";
import type {WorksheetDrafts, WorksheetIdentity} from "../../api/resultsWorksheet";
import type {TestedRow, TestedSnapshot} from "../../api/tested";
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
export const executionLabels = {tested:"Tested", not_tested:"Not tested", unknown:"Unknown"};
export const executionMarks = {tested:"●", not_tested:"○", unknown:"?"};
export const filters = {
  all: "All steps", tested: "Tested", not_tested: "Not tested", execution_unknown: "Testing unknown",
  attention: "Needs review", fail: "Recorded Fail", pending: "Pending",
  draft: "Drafts & suggestions", signed: "Decisions", linked: "Specialist link",
  none: "No worksheet entry", open: "Open groups",
};
export type Filter = keyof typeof filters;
export type MatrixView = {search: string; filter: Filter};
export const defaultView: MatrixView = {search:"",filter:"all"};

export type StepProgress = {
  cell: MatrixProjectionTokenCell;
  unique: boolean;
  execution: TestedRow["state"];
  executionConflict?: string;
  written: boolean;
  linked?: boolean;
  report: ReportState;
  record?: Entry["saved"];
  group?: GroupCompletion["groups"][number];
  words: string;
};

function identity(matrix: string, key: WorksheetIdentity) {
  return tokenIdentity(matrix,key.group_id,key.row_id,key.step_token);
}

function indexRows<T extends WorksheetIdentity>(matrix:string, rows?:T[]) {
  const records = new Map<string,T | null>();
  for (const row of rows ?? []) {
    const key = identity(matrix,row);
    records.set(key,records.has(key) ? null : row);
  }
  return records;
}

function recordStatus(record?: Entry["saved"]): ReportState {
  if (!record) return "none";
  // Older overviews carry no verified per-row Word state.
  const state=resultState(record);
  if (state.review || record.body_basis_review) return "word_review";
  if (state.written || record.body_written) return "word";
  if (!record.word_state && record.basis !== "none") return "word_review";
  if (state.outcome) return state.outcome;
  if (state.source==="suggestion") return "suggestion";
  return record.result || record.comment || record.observation ? "draft" : "none";
}

export function buildProgress(plan: MatrixProjectionViewModel, completion: GroupCompletion | null,
  drafts: WorksheetDrafts | null, tested?: TestedSnapshot | null) {
  const groups = new Map(completion?.groups.map(group => [group.group_key, group]));
  const cells = plan.rows.flatMap(row => Object.values(row.cellsByGroupKey).flat());
  const counts = new Map<string,number>();
  for (const {tokenReference:key} of cells) counts.set(key,(counts.get(key) ?? 0)+1);
  const records = indexRows<NonNullable<Entry["saved"]>>(plan.confirmedMatrixId,drafts?.rows);
  const executions = indexRows(tested?.matrix_id ?? "",tested?.rows);
  const linked = new Set(drafts?.blocked?.map(row => identity(plan.confirmedMatrixId,row)));
  const steps = new Map<MatrixProjectionTokenCell,StepProgress>();
  for (const cell of cells) {
    const key = cell.tokenReference;
    const unique = !!cell.evidenceStep && counts.get(key) === 1;
    const progress = unique && cell.evidenceStep?.projectId === tested?.project_id ? executions.get(key) : undefined;
    const execution = progress?.state ?? "unknown";
    const executionConflict = execution === "tested" ? progress?.blocked || undefined : undefined;
    const row = records.get(key);
    // A text receipt says nothing about execution, a specialist source or a decision.
    const written = unique && !!(row?.body_written || row?.word_state === "written");
    const needsWordReview = row?.word_state === "conflict" || row?.word_state === "outdated" || row?.body_basis_review;
    const specialist = linked.has(key);
    const report = !unique || row === null ? "review" : !drafts ? "unknown" :
      specialist && !needsWordReview ? "linked" : recordStatus(row);
    const words = [cell.testItem, cell.groupLabel, cell.rawToken, cell.description,
      cell.method,cell.condition,cell.requirement,cell.section].join(" ").toLowerCase();
    steps.set(cell,{cell,unique,execution,executionConflict,written,report,group:groups.get(cell.groupKey),words,linked:specialist,
      record:unique && row && (!specialist || needsWordReview) ? row : undefined});
  }
  return {steps,groups};
}

export function matchesProgress(step: StepProgress, view: MatrixView) {
  if (!step.words.includes(view.search.trim().toLowerCase())) return false;
  const {report,group} = step;
  const decision = report === "word" ? step.record?.decision?.outcome : undefined;
  const status = decision || report;
  switch (view.filter) {
    case "all": return true;
    case "tested":
    case "not_tested": return step.execution === view.filter;
    case "execution_unknown": return step.execution === "unknown";
    case "attention": return !!step.executionConflict || !!group?.needs_review || ["fail","pending","review","word_review","linked"].includes(status);
    case "fail":
    case "pending": return report === view.filter || (report === "word_review" && step.record?.decision?.outcome === view.filter) || decision===view.filter;
    case "linked": return report === "linked" || (report === "word_review" && !!step.linked);
    case "open": return !!group && (!group.completed || group.needs_review);
    case "signed": return ["pass","fail","not_applicable"].includes(status);
    case "draft": return report === "draft" || report === "suggestion";
    default: return report === view.filter;
  }
}


export function reportLabel({report, record, written}:StepProgress) {
  const outcome = record?.decision?.outcome;
  if (written && report === "linked") return "Written to Word · Check mapping and evidence";
  if (written && report === "word_review") return "Written to Word · Review again";
  if (written && report === "word") return (outcome ? reports[outcome][0]+" · " : "")+"Written to Word";
  if (report === "word_review" && record?.word_state === "outdated") return "Review again · Previous result in Word";
  if (report === "word_review" && record?.word_state === "conflict") return "Check Word · Conflicting result";
  if (record?.word_state === "ready" && outcome) return reports[outcome][0]+" · Not yet written";
  if (report === "word_review" && outcome) return `${reports[outcome][0]} · Check Word`;
  if (report === "linked") return "Specialist link · Check mapping and evidence";
  return reports[report][0];
}
