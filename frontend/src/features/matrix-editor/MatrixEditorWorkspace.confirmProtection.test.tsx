import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import {
  apiMocks, buildSessionSeed, createDeferred, installMatrixEditorWorkspaceTestLifecycle, sourcePickerMocks,
} from "./MatrixEditorWorkspace.testSupport";
import { ApiRequestError } from "../../api/client";
import { MatrixEditorWorkspace } from "./MatrixEditorWorkspace";

installMatrixEditorWorkspaceTestLifecycle();

const published = { publish_status: "published", message: "Confirmed", confirmed_snapshot: null };
const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;
const field = (name: string) => screen.getByLabelText(name) as HTMLInputElement;
const change = (name: string, value: string) => fireEvent.change(field(name), { target: { value } });

async function startConfirmation(first: boolean) {
  const pending = createDeferred<typeof published>();
  const onBack = vi.fn();
  if (first) {
    const version = { active_confirmed_matrix_id: null, active_confirmed_revision: null };
    apiMocks.fetchMatrixEditorSession.mockResolvedValueOnce({
      ...buildSessionSeed(), ...version, loaded_source: "draft", editor_draft_id: "initial",
      editor_source_import_id: "source-a", editor_source_snapshot_id: "snapshot-a",
      draft_status: "current", saved_payload_signature: "initial-signature",
    });
    apiMocks.saveMatrixEditorSessionDraft.mockResolvedValueOnce({
      ...version, editor_draft_id: "initial", saved_payload_signature: "saved-first", draft_status: "current",
    });
  } else {
    apiMocks.matrixImpact.mockResolvedValueOnce({
      active_confirmed_matrix_id: "confirmed-1", active_confirmed_revision: 3,
      before_steps: 1, after_steps: 1, changes: [], inventory: [], warnings: ["Review changes"],
      review_signature: "reviewed",
    });
  }
  apiMocks.confirmMatrixEditorSession.mockReturnValueOnce(pending.promise);
  const view = render(<MatrixEditorWorkspace projectId="P1" onBackToWorkbench={onBack} />);
  await screen.findByLabelText("Step 1 description");
  change("Step 1 description", "Submitted wording");
  change("Step 1 requirement", "Verified limit");
  change("Samples", "3+3");
  await waitFor(() => expect(button("Confirm Matrix").disabled).toBe(false), { timeout: 2000 });
  await act(async () => { fireEvent.click(button("Confirm Matrix")); });
  if (!first) fireEvent.click(button("Confirm revision"));
  expect(button("Confirming...").disabled).toBe(true);
  return { pending, onBack, view };
}

it.each([true, false])("keeps the visible draft identical to the submitted plan until navigation (first=%s)", async first => {
  const { pending, onBack, view } = await startConfirmation(first);
  const submitted = apiMocks.confirmMatrixEditorSession.mock.calls[0][1];
  expect(submitted.step_text_overrides).toMatchObject([{ description: "Submitted wording", requirement: "Verified limit" }]);
  expect(submitted.groups[0].sample_quantity_expression).toBe("3+3");
  expect(apiMocks.matrixImpact).toHaveBeenCalledTimes(first ? 0 : 1);
  const fields = ["Step 1 description", "Step 1 requirement", "Samples", "Row 1 method", "Group g1 name"];
  const before = fields.map(name => field(name).value);
  for (const name of fields) {
    if (!field(name).disabled) change(name, name === "Samples" ? "15+15" : "Late input");
  }
  const visible = fields.map(name => field(name).value);
  fireEvent.click(button("Confirming..."));
  await act(async () => pending.resolve(published));
  expect(onBack).toHaveBeenCalledTimes(1);
  view.unmount();
  expect(apiMocks.confirmMatrixEditorSession).toHaveBeenCalledTimes(1);
  expect(apiMocks.saveMatrixEditorSessionDraft).toHaveBeenCalledTimes(1);
  expect(apiMocks.saveMatrixEditorSessionDraft.mock.calls[0][1].step_text_overrides).toEqual(submitted.step_text_overrides);
  expect(visible).toEqual(before);
});

it.each([true, false])("blocks writes, allows reading and saves the next edit after failure (first=%s)", async first => {
  const { pending, onBack, view } = await startConfirmation(first);
  const controls = [
    "Step 1 description", "Step 1 requirement", "Samples", "Samples 1", "Row 1 method",
    "Row 1 1", "Group g1 name", "Include group 1", "Restore step 1 description",
    "Restore step 1 requirement", "IR / DWV test points", "Planned start", "Test complete",
    "Post-test buffer", "Estimated completion",
  ];
  for (const label of controls) expect(field(label).disabled, label).toBe(true);
  for (const name of ["Back", "Discard draft", "Import Matrix", "Update Method versions", "Confirming..."]) {
    expect(button(name).disabled, name).toBe(true);
    fireEvent.click(button(name));
  }
  const file = view.container.querySelector<HTMLInputElement>('input[type="file"]')!;
  expect(file.disabled).toBe(true);
  fireEvent.change(file, { target: { files: [new File([""], "other.xlsx")] } });
  fireEvent.contextMenu(field("Select row 1"));
  expect(screen.queryByText("Insert above")).toBeNull();
  fireEvent.contextMenu(field("Group g1 name").closest("th")!);
  expect(screen.queryByText("Insert right")).toBeNull();
  // Also dispatch changes directly, bypassing browser-level disabled handling.
  change("Step 1 requirement", "Ignored");
  change("Samples 1", "15+15");
  change("Row 1 method", "Ignored");
  fireEvent.click(field("Restore step 1 description"));
  expect(field("Switch group").disabled).toBe(false);
  fireEvent.click(field("Show selected groups only"));
  expect(screen.queryByLabelText("Include group 1")).toBeNull();
  fireEvent.click(field("Show selected groups only"));
  await act(async () => { fireEvent.click(field("Preview step 1 outputs")); });
  expect(apiMocks.previewSteps).toHaveBeenCalledTimes(1);
  expect(sourcePickerMocks.choose).not.toHaveBeenCalled();
  expect(apiMocks.previewProjectTestPlanMatrixFromUpload).not.toHaveBeenCalled();
  expect(apiMocks.suggestMatrixMethodVersions).not.toHaveBeenCalled();
  expect(apiMocks.discardMatrixEditorSessionDraft).not.toHaveBeenCalled();
  await act(async () => pending.reject(new Error("Confirmation interrupted")));
  expect(screen.getByText("Confirmation interrupted")).toBeTruthy();
  expect(onBack).not.toHaveBeenCalled();
  expect(apiMocks.confirmMatrixEditorSession).toHaveBeenCalledTimes(1);
  expect(apiMocks.saveMatrixEditorSessionDraft).toHaveBeenCalledTimes(1);
  expect(field("Step 1 requirement").value).toBe("Verified limit");
  expect(field("Step 1 description").value).toBe("Submitted wording");
  expect(field("Samples").value).toBe("3+3");
  expect(field("Row 1 method").value).toBe("EIA-364-18B");
  for (const label of controls) expect(field(label).disabled, label).toBe(false);
  change("Step 1 description", "After failure");
  expect(button("Confirm Matrix").disabled).toBe(true);
  await waitFor(() => expect(apiMocks.saveMatrixEditorSessionDraft).toHaveBeenCalledTimes(2), { timeout: 2000 });
  expect(apiMocks.saveMatrixEditorSessionDraft.mock.lastCall?.[1].step_text_overrides)
    .toMatchObject([{ description: "After failure", requirement: "Verified limit" }]);
});

it.each(["success", "conflict"])("ignores a late %s after switching to a newer session", async outcome => {
  const { pending, onBack, view } = await startConfirmation(false);
  apiMocks.fetchMatrixEditorSession.mockResolvedValueOnce({ ...buildSessionSeed(), project_id: "P2" });
  view.rerender(<MatrixEditorWorkspace projectId="P2" onBackToWorkbench={onBack} />);
  await screen.findByLabelText("Step 1 description");
  change("Step 1 description", "New project");
  await act(async () => {
    if (outcome === "success") pending.resolve(published);
    else pending.reject(new ApiRequestError("Conflict", 409, { code: "matrix_editor_draft_conflict" }));
  });
  expect(onBack).not.toHaveBeenCalled();
  expect(apiMocks.fetchMatrixEditorSession).toHaveBeenCalledTimes(2);
  expect(apiMocks.confirmMatrixEditorSession).toHaveBeenCalledTimes(1);
  expect(field("Step 1 description").value).toBe("New project");
  await waitFor(() => expect(apiMocks.saveMatrixEditorSessionDraft).toHaveBeenCalledTimes(2), { timeout: 2000 });
  expect(apiMocks.saveMatrixEditorSessionDraft.mock.lastCall?.[0]).toBe("P2");
});

it("waits for source selection and invalidates the pending review when Method updates start", async () => {
  const choice = createDeferred<{ kind: string }>();
  sourcePickerMocks.hasDesktop.mockReturnValue(true);
  sourcePickerMocks.choose.mockReturnValueOnce(choice.promise);
  const methods = createDeferred<{ rows: unknown[] }>();
  apiMocks.suggestMatrixMethodVersions.mockReturnValueOnce(methods.promise);
  const impact = createDeferred<unknown>();
  apiMocks.matrixImpact.mockReturnValueOnce(impact.promise);
  render(<MatrixEditorWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
  await screen.findByLabelText("Step 1 requirement");
  change("Step 1 requirement", "Review");
  await waitFor(() => expect(button("Confirm Matrix").disabled).toBe(false), { timeout: 2000 });
  fireEvent.click(button("Import Matrix"));
  expect(button("Confirm Matrix").disabled).toBe(true);
  await act(async () => choice.resolve({ kind: "cancelled" }));
  fireEvent.click(button("Confirm Matrix"));
  expect(apiMocks.matrixImpact).toHaveBeenCalledTimes(1);
  fireEvent.click(button("Update Method versions"));
  expect(button("Confirm Matrix").disabled).toBe(true);
  await act(async () => impact.resolve({
    active_confirmed_matrix_id: "confirmed-1", active_confirmed_revision: 3, review_signature: "obsolete",
    before_steps: 1, after_steps: 1, changes: [], warnings: [],
  }));
  expect(apiMocks.confirmMatrixEditorSession).not.toHaveBeenCalled();
  await act(async () => methods.resolve({ rows: [] }));
  expect(button("Confirm Matrix").disabled).toBe(false);
});

it("does not confirm with the old token when an edit is undone during autosave", async () => {
  apiMocks.fetchMatrixEditorSession.mockResolvedValueOnce({
    ...buildSessionSeed(), loaded_source: "draft", editor_draft_id: "existing",
    draft_status: "current", saved_payload_signature: "original-token",
  });
  const pending = createDeferred<unknown>();
  apiMocks.saveMatrixEditorSessionDraft.mockReturnValueOnce(pending.promise);
  render(<MatrixEditorWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
  const original = (await screen.findByLabelText("Step 1 description") as HTMLTextAreaElement).value;
  change("Step 1 description", "In flight");
  await waitFor(() => expect(apiMocks.saveMatrixEditorSessionDraft).toHaveBeenCalledTimes(1), { timeout: 2000 });
  fireEvent.click(field("Restore step 1 description"));
  expect(field("Step 1 description").value).toBe(original);
  expect(button("Confirm Matrix").disabled).toBe(true);
  fireEvent.click(button("Confirm Matrix"));
  expect(apiMocks.matrixImpact).not.toHaveBeenCalled();
  await act(async () => pending.resolve({
    editor_draft_id: "existing", saved_payload_signature: "obsolete-token",
    active_confirmed_matrix_id: "confirmed-1", active_confirmed_revision: 3, draft_status: "current",
  }));
  await waitFor(() => expect(button("Confirm Matrix").disabled).toBe(false), { timeout: 2000 });
  await act(async () => { fireEvent.click(button("Confirm Matrix")); });
  expect(apiMocks.saveMatrixEditorSessionDraft).toHaveBeenCalledTimes(2);
  expect(apiMocks.confirmMatrixEditorSession.mock.lastCall?.[1]).toMatchObject({
    expected_saved_payload_signature: "saved-signature-1", step_text_overrides: [],
  });
});
