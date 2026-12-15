import { requestJson, type MatrixEditorSessionDraftSaveRequest as Draft } from "./client";

export type StepProjection = {
  draft_group_id: string;
  draft_row_id: string;
  step_sequence: number;
  step_suffix_note: string | null;
  test_type: string;
  stage: string;
  quantity: string;
  baseline: string;
  directions: string[];
  default_description: string;
  default_requirement: string;
  description: string;
  requirement: string;
  outputs: Record<"test_record" | "report_4" | "report_5" | "report_6" | "workbook" | "appendix", string>;
  warnings: string[];
};

export type MatrixImpact = {
  review_signature: string;
  active_confirmed_matrix_id: string | null;
  active_confirmed_revision: number | null;
  before_steps: number;
  after_steps: number;
  changes: {
    group: string;
    step: string;
    test_item: string;
    fields: { kind: string; before: string; after: string }[];
    links: string[];
  }[];
  inventory: { label: string; detail: string }[];
  warnings: string[];
};

function compare<T>(projectId: string, endpoint: "preview" | "impact", draft: Draft, signal?: AbortSignal) {
  return requestJson<T>("/api/projects/" + encodeURIComponent(projectId) + "/matrix-editor/session/" + endpoint,
    { method: "POST", body: JSON.stringify(draft), signal });
}

export function previewSteps(projectId: string, draft: Draft, signal?: AbortSignal) {
  return compare<{ steps: StepProjection[] }>(projectId, "preview", draft, signal);
}

export function matrixImpact(projectId: string, draft: Draft, signal?: AbortSignal) {
  return compare<MatrixImpact>(projectId, "impact", draft, signal);
}
