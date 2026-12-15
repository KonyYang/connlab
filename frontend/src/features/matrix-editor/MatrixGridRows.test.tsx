import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";
import {
  apiMocks,
  buildSessionSeed,
  installMatrixEditorWorkspaceTestLifecycle,
} from "./MatrixEditorWorkspace.testSupport";
import { MatrixEditorWorkspace } from "./MatrixEditorWorkspace";

installMatrixEditorWorkspaceTestLifecycle();

it("edits the original row and group after filtering and preserves combined sample expressions", async () => {
  const seed = buildSessionSeed();
  const { groups, rows, cells } = seed.editor_draft;
  groups.push({
    ...groups[0], draft_group_id: "group-2", source_group_snapshot_id: "sg-2",
    group_order: 2, group_key: "g2", group_label: "Ab", sample_quantity_expression: "6+6",
  });
  rows.push({
    ...rows[0], draft_row_id: "row-2", source_row_snapshot_id: "sr-2", row_order: 2,
  });
  cells.push({ draft_row_id: "row-2", draft_group_id: "group-2", cell_value: "1" });
  apiMocks.fetchMatrixEditorSession.mockResolvedValueOnce(seed);

  render(<MatrixEditorWorkspace projectId="P1" onBackToWorkbench={() => {}} />);
  fireEvent.change(await screen.findByLabelText("Samples 1"), { target: { value: "3+3" } });
  fireEvent.click(screen.getByLabelText("Include group 1"));
  fireEvent.click(screen.getByLabelText("Show selected groups only"));
  expect(screen.queryByLabelText("Row 1 method")).toBeNull();
  expect((screen.getByLabelText("Samples Ab") as HTMLTextAreaElement).value).toBe("6+6");
  fireEvent.change(screen.getByLabelText("Row 2 method"), { target: { value: "Line 1\nLine 2" } });
  fireEvent.change(screen.getByLabelText("Row 2 Ab"), { target: { value: "1,2" } });
  fireEvent.change(screen.getByLabelText("Samples Ab"), { target: { value: "15+15" } });
  fireEvent.click(screen.getByLabelText("Show selected groups only"));

  await waitFor(() => expect(apiMocks.saveMatrixEditorSessionDraft.mock.lastCall?.[1]).toMatchObject({
    groups: [
      { draft_group_id: "group-1", sample_quantity_expression: "3+3", is_selected: false },
      { draft_group_id: "group-2", sample_quantity_expression: "15+15", is_selected: true },
    ],
    rows: [
      { draft_row_id: "row-1", method: rows[0].method },
      { draft_row_id: "row-2", method: "Line 1\nLine 2" },
    ],
    cells: [
      { draft_row_id: "row-1", draft_group_id: "group-1", cell_value: "1" },
      { draft_row_id: "row-2", draft_group_id: "group-2", cell_value: "1,2" },
    ],
  }), { timeout: 1800 });
});
