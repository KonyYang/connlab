import {
  type ConfirmedMatrixTestRecordPreview,
  type ConfirmedMatrixTestRecordPreviewGroup,
  type ConfirmedMatrixTestRecordPreviewStep,
} from "../../api/client";

export type MatrixProjectionStatusTone =
  | "not_started"
  | "in_progress"
  | "passed"
  | "failed"
  | "review"
  | "retest";

export type MatrixProjectionVisibleStatusTone =
  | "not_started"
  | "in_progress"
  | "passed"
  | "failed";

export type MatrixProjectionGroupColumn = {
  groupKey: string;
  groupLabel: string;
  sampleQuantityExpression: string;
};

export type MatrixProjectionTokenCell = {
  evidenceStep?: import('../report-workspace/stepLink').StepLink;
  tokenReference: string;
  groupKey: string;
  groupLabel: string;
  rawToken: string;
  sequence: number;
  statusTone: MatrixProjectionStatusTone;
  sampleQuantityExpression: string;
  testItem: string;
  description?: string | null;
  section: string;
  method: string;
  condition: string;
  requirement: string;
};

export type MatrixProjectionRow = {
  rowKey: string;
  sequence: number;
  testItem: string;
  section: string;
  method: string;
  condition: string;
  requirement: string;
  cellsByGroupKey: Record<string, MatrixProjectionTokenCell[]>;
};

export type MatrixProjectionViewModel = {
  confirmedMatrixId: string;
  groupColumns: MatrixProjectionGroupColumn[];
  rows: MatrixProjectionRow[];
  totalTokenCount: number;
};

function normalizeText(value: string | null | undefined): string {
  return (value ?? "").trim();
}

function buildRowKey(step: ConfirmedMatrixTestRecordPreviewStep): string {
  return [
    normalizeText(step.test_item),
    normalizeText(step.section),
    normalizeText(step.method),
    normalizeText(step.condition),
  ].join("::");
}

export function toVisibleMatrixProjectionStatusTone(
  tone: MatrixProjectionStatusTone
): MatrixProjectionVisibleStatusTone {
  if (tone === "failed") {
    return "failed";
  }
  if (tone === "passed") {
    return "passed";
  }
  if (tone === "not_started") {
    return "not_started";
  }
  return "in_progress";
}

function buildTokenCell(
  preview: ConfirmedMatrixTestRecordPreview,
  rowKey: string,
  group: ConfirmedMatrixTestRecordPreviewGroup,
  step: ConfirmedMatrixTestRecordPreviewStep
): MatrixProjectionTokenCell {
  const visibleToken = step.report_step_token || step.raw_token || String(step.sequence);
  return {
    tokenReference: JSON.stringify([preview.confirmed_matrix_id, step.confirmed_group_id ?? group.group_key, step.confirmed_row_id ?? rowKey, visibleToken]),
    evidenceStep: step.confirmed_group_id && step.confirmed_row_id && step.report_step_token
      ? {projectId: preview.project_id, matrix: preview.confirmed_matrix_id, group: step.confirmed_group_id,
         row: step.confirmed_row_id, token: step.report_step_token} : undefined,
    groupKey: group.group_key,
    groupLabel: group.group_label,
    rawToken: visibleToken,
    sequence: step.sequence,
    // The preview has no execution results; sequence numbers are not status data.
    statusTone: "not_started",
    sampleQuantityExpression: group.sample_quantity_expression || "-",
    testItem: step.test_item,
    description: step.description,
    section: step.section,
    method: step.method,
    condition: step.condition,
    requirement: step.requirement,
  };
}

export function buildMatrixProjectionViewModel(
  preview: ConfirmedMatrixTestRecordPreview
): MatrixProjectionViewModel {
  const groupColumns = preview.groups.map((group) => ({
    groupKey: group.group_key,
    groupLabel: group.group_label,
    sampleQuantityExpression: group.sample_quantity_expression || "-",
  }));
  const rowsByKey = new Map<string, MatrixProjectionRow>();
  let totalTokenCount = 0;

  preview.groups.forEach((group) => {
    group.steps.forEach((step) => {
      const rowKey = step.confirmed_row_id || buildRowKey(step);
      const existingRow = rowsByKey.get(rowKey);
      const row = existingRow ?? {
        rowKey,
        sequence: step.sequence,
        testItem: step.test_item,
        section: step.section,
        method: step.method,
        condition: step.condition,
        requirement: step.requirement,
        cellsByGroupKey: {},
      };
      row.sequence = Math.min(row.sequence, step.sequence);
      const cell = buildTokenCell(preview, rowKey, group, step);
      row.cellsByGroupKey[group.group_key] = [
        ...(row.cellsByGroupKey[group.group_key] ?? []),
        cell,
      ];
      rowsByKey.set(rowKey, row);
      totalTokenCount += 1;
    });
  });

  return {
    confirmedMatrixId: preview.confirmed_matrix_id,
    groupColumns,
    rows: Array.from(rowsByKey.values()).sort(
      (left, right) => left.sequence - right.sequence
    ),
    totalTokenCount,
  };
}

export function findMatrixProjectionToken(
  viewModel: MatrixProjectionViewModel,
  tokenReference: string | null
): MatrixProjectionTokenCell | null {
  if (!tokenReference) {
    return null;
  }
  for (const row of viewModel.rows) {
    for (const cells of Object.values(row.cellsByGroupKey)) {
      const match = cells.find((cell) => cell.tokenReference === tokenReference);
      if (match) {
        return match;
      }
    }
  }
  return null;
}
