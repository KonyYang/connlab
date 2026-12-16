import type { MatrixEditorSessionDraft, MatrixEditorSessionSeed } from "../../api/client";
import { buildMatrixFromSessionSeedDraft } from "../matrix-editor/matrixEditorDraftModel";
import { buildSelectedGroupStepPreviewRows, restoreStepTextOverrides } from "../matrix-editor/matrixStepWorkspaceModel";

export type NoMatrixDraftPreviewRow = {
  key: string;
  testItem: string;
  section: string;
  method: string;
  condition: string;
  requirement: string;
  day: string;
  tokensByGroupKey: Record<string, NoMatrixDraftPreviewToken>;
};

export type NoMatrixDraftPreviewGroupColumn = { key: string; label: string };

export type NoMatrixDraftPreviewToken = {
  groupKey: string;
  groupLabel: string;
  rawToken: string;
  tokenReference: string;
  stepDetails?: string;
};

// Called only after an explicit "no active Matrix" response. A changed
// authority or stale draft is not permission to fall back to an older plan.
export function readCurrentEditorDraft(projectId: string, seed: MatrixEditorSessionSeed): MatrixEditorSessionDraft | null {
  if (seed.project_id !== projectId || seed.active_confirmed_matrix_id != null || seed.active_confirmed_revision != null) {
    throw new Error("Matrix authority changed. Reload the project.");
  }
  const draft = seed.editor_draft;
  if (seed.draft_status === "missing" && seed.loaded_source === "authority" &&
      !seed.stale_draft_present && !seed.editor_draft_id && !draft) return null;
  if (seed.draft_status !== "current" || seed.loaded_source !== "draft" || !seed.editor_draft_id?.trim() ||
      !draft || !Array.isArray(draft.groups) || !Array.isArray(draft.rows) || !Array.isArray(draft.cells)) {
    throw new Error("Check the saved draft in Matrix Editor.");
  }
  const groups = new Set(draft.groups.map(item => item.draft_group_id));
  const rows = new Set(draft.rows.map(item => item.draft_row_id));
  if (groups.size !== draft.groups.length || rows.size !== draft.rows.length) {
    throw new Error("The draft contains duplicate group or row identities.");
  }
  const cells = new Set<string>();
  for (const cell of draft.cells) {
    const key = JSON.stringify([cell.draft_row_id, cell.draft_group_id]);
    if (!groups.has(cell.draft_group_id) || !rows.has(cell.draft_row_id) || cells.has(key)) {
      throw new Error("The draft contains ambiguous cells.");
    }
    cells.add(key);
  }
  return draft;
}

export function buildEditorDraftPreview(draft: MatrixEditorSessionDraft): {
  groupColumns: NoMatrixDraftPreviewGroupColumn[];
  rows: NoMatrixDraftPreviewRow[];
} {
  // Only saved plan data belongs here, never omitted columns from a source file.
  const { groups, rows } = buildMatrixFromSessionSeedDraft(draft, null);
  const selected = groups.filter(group => group.isSelected);
  const overrides = restoreStepTextOverrides(draft.step_text_overrides ?? [], rows, selected);
  const details = new Map<string, string[]>();
  if (Object.keys(overrides).length) {
    for (const group of selected) {
      for (const step of buildSelectedGroupStepPreviewRows(rows, group, overrides)) {
        if (!step.manualDescription && !step.manualRequirement) continue;
        const key = JSON.stringify([step.rowId, group.id]);
        const lines = details.get(key) ?? [];
        lines.push([
          "Step " + step.rawToken,
          step.manualDescription && "Description " + (step.descriptionValue || "—"),
          step.manualRequirement && "Requirement " + (step.requirementValue || "—"),
        ].filter(Boolean).join(" · "));
        details.set(key, lines);
      }
    }
  }
  return {
    groupColumns: selected.map(group => ({key:group.id, label:group.name})),
    rows: rows.map(row => {
      const tokensByGroupKey: Record<string, NoMatrixDraftPreviewToken> = Object.create(null);
      for (const group of selected) {
        const rawToken = row.groups[group.id]?.trim();
        if (!rawToken) continue;
        tokensByGroupKey[group.id] = {
          groupKey: group.id, groupLabel: group.name, rawToken,
          tokenReference: JSON.stringify([row.id, group.id, rawToken]),
          stepDetails: details.get(JSON.stringify([row.id, group.id]))?.join("\n"),
        };
      }
      return {
        key:row.id, testItem:row.item, section:row.section, method:row.method,
        condition:row.condition, requirement:row.requirement, day:row.dayExpression, tokensByGroupKey,
      };
    }),
  };
}
