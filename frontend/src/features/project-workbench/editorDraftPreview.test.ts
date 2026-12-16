import { describe, expect, it } from "vitest";
import type { MatrixEditorSessionDraft, MatrixEditorSessionSeed } from "../../api/client";
import { buildEditorDraftPreview, readCurrentEditorDraft } from "./editorDraftPreview";

const group = {
  draft_group_id: "g", group_key: "aa", group_label: "Group Aa", group_order: 1, is_selected: true,
};
const row = {
  draft_row_id: "r", row_order: 1, test_item: "Visual", method: "Method",
  condition: "Keep 6 s", requirement: "Original", is_sample_row: false,
};
const draft: MatrixEditorSessionDraft = {
  groups: [group, {...group, draft_group_id:"x", group_label:"Excluded", is_selected:false}],
  rows: [
    {...row, draft_row_id:"repeat", row_order:2},
    row,
    {...row, draft_row_id:"sample", row_order:3, is_sample_row:true},
  ],
  cells: [
    {draft_group_id:"g", draft_row_id:"r", cell_value:"3(a), 3(b)"},
    {draft_group_id:"g", draft_row_id:"repeat", cell_value:"3(a)"},
    {draft_group_id:"x", draft_row_id:"r", cell_value:"4"},
  ],
  step_text_overrides: [{
    draft_group_id:"g", draft_row_id:"r", step_sequence:3, step_suffix_note:"(b)",
    description:"Edited description", requirement:"Edited requirement",
  }],
};

describe("saved Matrix Editor overview", () => {
  it("uses the saved cells and the editor’s override identity without merging repeated rows", () => {
    const view = buildEditorDraftPreview(draft);
    expect(view.groupColumns).toEqual([{key:"g", label:"Aa"}]);
    expect(view.rows.map(item => item.key)).toEqual(["r", "repeat"]);
    expect(view.rows[0]).toMatchObject({method:"Method", condition:"Keep 6 s", requirement:"Original"});
    expect(view.rows[0].tokensByGroupKey.g.rawToken).toBe("3(a), 3(b)");
    expect(view.rows[0].tokensByGroupKey.g.stepDetails).toContain("3(b)");
    expect(view.rows[0].tokensByGroupKey.g.stepDetails).toContain("Edited description");
    expect(view.rows[0].tokensByGroupKey.g.stepDetails).toContain("Edited requirement");
    expect(view.rows[1].tokensByGroupKey.g.stepDetails).toBeUndefined();
  });

  it("rejects a second, incompatible value for the same draft cell", () => {
    const seed: MatrixEditorSessionSeed = {
      project_id:"p", source_status:"not_required", draft_status:"current", loaded_source:"draft",
      editor_draft_id:"d", editor_draft:{...draft, cells:[...draft.cells, {...draft.cells[0], cell_value:"8"}]},
    };
    expect(() => readCurrentEditorDraft("p", seed)).toThrow();
  });
});
