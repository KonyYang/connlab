import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import {
  apiMocks, buildSessionSeed, installMatrixEditorWorkspaceTestLifecycle,
} from "./MatrixEditorWorkspace.testSupport";
import { ApiRequestError } from "../../api/client";
import { MatrixEditorWorkspace } from "./MatrixEditorWorkspace";

installMatrixEditorWorkspaceTestLifecycle();

const change = {
  code: "matrix_condition_change", message: "Existing tests use a different condition.",
  steps: ["Group 1 · Step 2 · T-rise", "Group 3 · Step 1 · T-rise"], change_token: "tested-at-450",
};
const decision = () => new ApiRequestError(change.message, 409, change);
const click = (name: string) => act(async () => { fireEvent.click(screen.getByRole("button", { name })); });

async function confirmSavedDraft() {
  const onBack = vi.fn();
  const seed = buildSessionSeed();
  seed.editor_draft.rows[0].condition = "500 A";
  apiMocks.fetchMatrixEditorSession.mockResolvedValueOnce({
    ...seed, current_plan: true, loaded_source: "draft", draft_status: "current",
    editor_draft_id: "saved-plan", saved_payload_signature: "saved-500",
  });
  render(<MatrixEditorWorkspace projectId="P1" onBackToWorkbench={onBack} />);
  await screen.findByLabelText("Row 1 condition");
  await waitFor(() => expect(screen.getByRole("button", { name: "Confirm Matrix" })).toHaveProperty("disabled", false));
  await click("Confirm Matrix");
  return onBack;
}

it("confirms the current plan once with saved draft and concurrency checks but no version review", async () => {
  const onBack = await confirmSavedDraft();
  expect(onBack).toHaveBeenCalledOnce();
  expect(apiMocks.matrixImpact).not.toHaveBeenCalled();
  expect(screen.queryByText("v3")).toBeNull();
  expect(apiMocks.confirmMatrixEditorSession).toHaveBeenCalledOnce();
  const request = apiMocks.confirmMatrixEditorSession.mock.calls[0][1];
  expect(request).toMatchObject({
    expected_active_confirmed_matrix_id: "confirmed-1", expected_active_confirmed_revision: 3,
    expected_editor_draft_id: "saved-plan", expected_saved_payload_signature: "saved-500",
    expected_legacy_schedule_revision_id: "psr-1", rows: [{ condition: "500 A" }],
  });
  for (const key of ["reviewed_matrix_id", "reviewed_signature", "condition_action", "condition_token"]) {
    expect(request).not.toHaveProperty(key);
  }
});

it.each([["Correct original entry", "correct"], ["New test required", "retest"]])(
  "applies %s once to all affected steps of the submitted plan", async (button, action) => {
    apiMocks.confirmMatrixEditorSession.mockRejectedValueOnce(decision());
    const onBack = await confirmSavedDraft();
    expect(onBack).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog").textContent).toContain(change.message);
    for (const step of change.steps) expect(screen.getByText(step)).toBeTruthy();
    await click(button);
    expect(apiMocks.fetchMatrixEditorSession).toHaveBeenCalledOnce();
    expect(apiMocks.confirmMatrixEditorSession).toHaveBeenCalledTimes(2);
    expect(apiMocks.confirmMatrixEditorSession.mock.calls[1][1]).toEqual({
      ...apiMocks.confirmMatrixEditorSession.mock.calls[0][1],
      condition_action: action, condition_token: change.change_token,
    });
    expect(onBack).toHaveBeenCalledOnce();
  },
);

it("keeps the draft on cancellation and discards the choice after a failed confirmation", async () => {
  apiMocks.confirmMatrixEditorSession
    .mockRejectedValueOnce(decision()).mockRejectedValueOnce(decision()).mockRejectedValueOnce(new Error("Save failed"));
  const onBack = await confirmSavedDraft();
  await click("Keep editing");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(apiMocks.confirmMatrixEditorSession).toHaveBeenCalledOnce();
  fireEvent.change(screen.getByLabelText("Row 1 condition"), { target: { value: "600 A" } });
  await waitFor(() => expect(apiMocks.saveMatrixEditorSessionDraft).toHaveBeenCalledOnce(), { timeout: 2000 });
  await click("Confirm Matrix");
  await click("Correct original entry");
  expect(screen.getByRole("alert").textContent).toContain("Save failed");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(onBack).not.toHaveBeenCalled();
  await click("Confirm Matrix");
  for (const index of [1, 3]) {
    const request = apiMocks.confirmMatrixEditorSession.mock.calls[index][1];
    expect(request.rows[0].condition).toBe("600 A");
    expect(request).not.toHaveProperty("condition_action");
    expect(request).not.toHaveProperty("condition_token");
  }
  expect(onBack).toHaveBeenCalledOnce();
});

it("offers the decision after recovering a missing draft, bound to its new credentials", async () => {
  apiMocks.confirmMatrixEditorSession
    .mockRejectedValueOnce(new ApiRequestError("Missing", 409, { code: "matrix_editor_draft_conflict" }))
    .mockRejectedValueOnce(decision());
  apiMocks.fetchMatrixEditorSession.mockResolvedValue({ ...buildSessionSeed(), current_plan: true });
  const onBack = await confirmSavedDraft();
  await click("New test required");
  expect(apiMocks.confirmMatrixEditorSession.mock.calls[2][1]).toMatchObject({
    expected_editor_draft_id: "editor-draft-1", expected_saved_payload_signature: "saved-signature-1",
    condition_action: "retest", condition_token: change.change_token,
  });
  expect(onBack).toHaveBeenCalledOnce();
});

it("preserves the original protection message when the saved draft is still current", async () => {
  const message = "A changed step has protected data. Its original plan has been kept.";
  apiMocks.confirmMatrixEditorSession.mockRejectedValueOnce(
    new ApiRequestError(message, 409, { code: "matrix_editor_draft_conflict", message }),
  );
  apiMocks.fetchMatrixEditorSession.mockResolvedValue({
    ...buildSessionSeed(), current_plan: true, editor_draft_id: "saved-plan", saved_payload_signature: "saved-500",
  });
  const onBack = await confirmSavedDraft();
  expect(screen.getByRole("alert").textContent).toContain(message);
  expect(apiMocks.confirmMatrixEditorSession).toHaveBeenCalledOnce();
  expect(apiMocks.saveMatrixEditorSessionDraft).not.toHaveBeenCalled();
  expect(onBack).not.toHaveBeenCalled();
});

it("never authorizes a condition change without a token", async () => {
  apiMocks.confirmMatrixEditorSession.mockRejectedValueOnce(
    new ApiRequestError("Missing decision token", 409, { ...change, change_token: "" }),
  );
  const onBack = await confirmSavedDraft();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByRole("alert").textContent).toContain("Missing decision token");
  expect(onBack).not.toHaveBeenCalled();
});
