import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { apiMocks, buildSessionSeed, installMatrixEditorWorkspaceTestLifecycle } from "./MatrixEditorWorkspace.testSupport";
import { MatrixEditorWorkspace } from "./MatrixEditorWorkspace";
import { ApiRequestError } from "../../api/client";

installMatrixEditorWorkspaceTestLifecycle();

it("keeps a blank override until that field alone is reset and moves by keyboard", async () => {
  const seed = buildSessionSeed();
  seed.editor_draft.cells[0].cell_value = "1,2";
  apiMocks.fetchMatrixEditorSession.mockResolvedValueOnce(seed);
  render(<MatrixEditorWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
  const first = await screen.findByLabelText("Step 1 description");
  fireEvent.change(first, {target:{value:""}});
  fireEvent.change(screen.getByLabelText("Step 1 requirement"), {target:{value:"Reviewed"}});
  expect(first).toHaveProperty("value", "");
  fireEvent.click(screen.getByLabelText("Restore step 1 description"));
  expect(first).toHaveProperty("value", "Visual Examination");
  expect(screen.getByLabelText("Step 1 requirement")).toHaveProperty("value", "Reviewed");
  fireEvent.keyDown(first, {altKey:true,key:"ArrowDown"});
  expect(document.activeElement).toBe(screen.getByLabelText("Step 2 description"));
  await waitFor(() => expect(apiMocks.saveMatrixEditorSessionDraft).toHaveBeenCalled(), {timeout:1800});
  expect(apiMocks.saveMatrixEditorSessionDraft.mock.calls.at(-1)![1].step_text_overrides)
    .toMatchObject([{step_sequence:1, description:null, requirement:"Reviewed"}]);
});

it("requests one read-only projection for the draft and discards stale output", async () => {
  apiMocks.previewSteps.mockResolvedValue({steps:[{draft_group_id:"group-1",draft_row_id:"row-1",
    step_sequence:1, step_suffix_note:"", test_type:"Qualitative", warnings:[], directions:[],
    outputs:{test_record:"Measured wording", report_4:"Group 1", report_5:"Method", report_6:"Blank"}}]});
  render(<MatrixEditorWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
  fireEvent.click(await screen.findByLabelText("Preview step 1 outputs"));
  expect(await screen.findByText("Measured wording")).toBeTruthy();
  fireEvent.click(screen.getByLabelText("Preview step 1 outputs"));
  fireEvent.click(screen.getByLabelText("Preview step 1 outputs"));
  expect(apiMocks.previewSteps).toHaveBeenCalledTimes(1);
  fireEvent.change(screen.getByLabelText("Step 1 requirement"), {target:{value:"Check again"}});
  expect(screen.queryByText("Measured wording")).toBeNull();
  expect(apiMocks.confirmMatrixEditorSession).not.toHaveBeenCalled();
  expect(apiMocks.generateMatrixEditorTestRecordDraftDownload).not.toHaveBeenCalled();
});

it("never revives deleted manual samples and overrides on a new same-name group", async () => {
  render(<MatrixEditorWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
  const source = await screen.findByLabelText("Include group 1");
  const add = () => {
    fireEvent.contextMenu(source.closest("th")!);
    fireEvent.click(screen.getByRole("button", {name:"Insert right"}));
    const name = screen.getByLabelText(/Group manual_group_\d+ name/);
    fireEvent.change(name, {target:{value:"New"}});
    fireEvent.click(name);
    fireEvent.change(screen.getByLabelText("Row 1 New"), {target:{value:"1"}});
    return name;
  };
  const name = add();
  fireEvent.change(screen.getByLabelText("Samples New"), {target:{value:"15+15"}});
  fireEvent.change(screen.getByLabelText("Step 1 description"), {target:{value:"Do not copy"}});
  fireEvent.contextMenu(name.closest("th")!);
  fireEvent.click(screen.getByRole("button", {name:"Delete group"}));
  add();
  expect(screen.getByLabelText("Samples New")).toHaveProperty("value", "");
  expect(screen.getByLabelText("Step 1 description")).toHaveProperty("value", "Visual Examination");
});

const impact = {active_confirmed_matrix_id:"confirmed-1",active_confirmed_revision:3,review_signature:"verified-plan",
  before_steps:1,after_steps:1,changes:[{group:"1",step:"1",test_item:"Visual",
  fields:[{kind:"Requirement",before:"Original limit",after:"Check again"}],links:["Mapped evidence"]}],
  inventory:[{label:"Word",detail:"Review the retained report"}],warnings:[]};

async function startReview() {
  render(<MatrixEditorWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
  fireEvent.change(await screen.findByLabelText("Step 1 requirement"), {target:{value:"Check again"}});
  const confirm = screen.getByRole("button", {name:"Confirm Matrix"});
  await waitFor(() => expect(confirm).toHaveProperty("disabled",false), {timeout:1800});
  await act(async () => { fireEvent.click(confirm); });
}

it("reviews changed values and existing associations before publishing the reviewed version", async () => {
  apiMocks.matrixImpact.mockResolvedValue(impact);
  await startReview();
  expect(await screen.findByText("Original limit")).toBeTruthy();
  expect(screen.getByText("Mapped evidence")).toBeTruthy();
  expect(screen.queryByText(/\bv3\b/)).toBeNull();
  expect(apiMocks.confirmMatrixEditorSession).not.toHaveBeenCalled();
  await act(async () => { fireEvent.click(screen.getByRole("button",{name:"Confirm changes"})); });
  await waitFor(() => expect(apiMocks.confirmMatrixEditorSession).toHaveBeenCalledWith("P1",
    expect.objectContaining({reviewed_matrix_id:"confirmed-1",reviewed_signature:"verified-plan"})));
});

it("does not confirm when the comparison belongs to a different version", async () => {
  apiMocks.matrixImpact.mockResolvedValue({...impact,active_confirmed_revision:4});
  await startReview();
  expect(await screen.findByText(/Matrix authority changed/)).toBeTruthy();
  expect(apiMocks.confirmMatrixEditorSession).not.toHaveBeenCalled();
});

it("rejects an incomplete review even if the matrix id is the same", async () => {
  apiMocks.matrixImpact.mockResolvedValueOnce({...impact, review_signature:""});
  await startReview();
  expect(await screen.findByText(/Incomplete Matrix check/)).toBeTruthy();
  expect(apiMocks.confirmMatrixEditorSession).not.toHaveBeenCalled();
});

it("does not retry or overwrite when measurements changed after review", async () => {
  apiMocks.matrixImpact.mockResolvedValueOnce(impact);
  apiMocks.confirmMatrixEditorSession.mockRejectedValueOnce(
    new ApiRequestError("Stale", 409, {code:"matrix_review_changed"}));
  await startReview();
  fireEvent.click(await screen.findByRole("button", {name:"Confirm changes"}));
  expect(await screen.findByText(/plan changed after review/)).toBeTruthy();
  expect(apiMocks.confirmMatrixEditorSession).toHaveBeenCalledTimes(1);
  expect(screen.getByLabelText("Step 1 requirement")).toHaveProperty("value","Check again");
});

it("discards a comparison that finishes after further edits", async () => {
  let complete!: (value: typeof impact) => void;
  apiMocks.matrixImpact.mockReturnValueOnce(new Promise(resolve => { complete = resolve; }));
  await startReview();
  fireEvent.change(screen.getByLabelText("Step 1 requirement"), {target:{value:"Newer"}});
  await act(async () => complete(impact));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByLabelText("Step 1 requirement")).toHaveProperty("value", "Newer");
  expect(apiMocks.confirmMatrixEditorSession).not.toHaveBeenCalled();
});
