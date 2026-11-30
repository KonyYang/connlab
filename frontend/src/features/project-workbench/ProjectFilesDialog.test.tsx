import { StrictMode, useState } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ProjectFilesDialog } from "./ProjectFilesDialog";
import { ProjectFilesAction } from "./ProjectFilesAction";
import { previewProjectFiles, startProjectFiles, getProjectFilesOperation, resumeProjectFilesOperation,
  type ProjectFilesPreview, type ProjectFileOperation } from "../../api/client";
vi.mock("../../api/client", () => ({previewProjectFiles: vi.fn(), startProjectFiles: vi.fn(), getProjectFilesOperation: vi.fn(), resumeProjectFilesOperation: vi.fn()}));
const previewMock = vi.mocked(previewProjectFiles);
const startMock = vi.mocked(startProjectFiles);
const getMock = vi.mocked(getProjectFilesOperation);
const resumeMock = vi.mocked(resumeProjectFilesOperation);
function preview(): ProjectFilesPreview {
  return {project_id: "p1", workspace_token: "workspace-facts", status: "ready", blockers: [], warnings: [], operation: null, items: [
    {key: "fee_form", label: "Fee Form", target_path: "Fee/Fee.xlsx", status: "ready", default_action: "generate_missing", source_token: "fee-v1", message: null, warnings: []},
    {key: "customer_feedback_form", label: "Customer Feedback Form", target_path: "Feedback.docx", status: "exists", default_action: "skip", source_token: "feedback-v1", message: "Existing document retained", warnings: []},
    {key: "test_record", label: "Test Record", target_path: "Record.xlsx", status: "blocked", default_action: "skip", source_token: null, message: "Confirm the Matrix before generating this file.", warnings: []},
  ]};
}
function operation(overrides: Partial<ProjectFileOperation> = {}): ProjectFileOperation {
 return {project_id:"p1",operation_id:"operation-1",status:"queued",outcome:null,can_resume:false,message:null,warnings:[],items:[{key:"fee_form",label:"Fee Form",status:"pending",action:"generate_missing",outcome:null,message:null,target_path:"Fee/Fee.xlsx"}],...overrides};
}
beforeEach(() => { vi.resetAllMocks(); previewMock.mockResolvedValue(preview()); startMock.mockResolvedValue(operation()); getMock.mockResolvedValue(operation()); });
afterEach(() => {cleanup(); vi.useRealTimers();});

function generateButton() {
  return screen.getByRole("button", {name: "Generate selected files"});
}

async function generateSelected() {
  await waitFor(() => expect(generateButton()).toHaveProperty("disabled", false));
  await userEvent.click(generateButton());
}

async function requestReplacement() {
  const row = await screen.findByRole("row", {name: /Customer Feedback Form/});
  await userEvent.click(within(row).getByRole("button", {name: /replace/i}));
  return screen.findByRole("dialog", {name: /back up and replace/i});
}
describe("checking files from the workbench", () => {
 it("shows the failure at the entry and retries with a fresh check before allowing any write", async () => {
  previewMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
  previewMock.mockResolvedValueOnce({...preview(), status: "blocked", blockers: ["Reconnect the project folder."]});
  render(<ProjectFilesAction projectId="p1" readonly={false} disabled={false}/>);
  const trigger = screen.getByRole("button", {name: "Generate files"});
  await userEvent.click(trigger);
  expect((await screen.findByRole("alert")).textContent).toContain("connection");
  expect(screen.queryByRole("dialog")).toBeNull();
  await userEvent.click(screen.getByRole("button", {name: "Retry"}));
  expect((await screen.findByRole("alert")).textContent).toBe("Reconnect the project folder.");
  expect(screen.queryByRole("dialog")).toBeNull();
  await userEvent.click(screen.getByRole("button", {name: "Retry"}));
  const dialog = await screen.findByRole("dialog");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(within(dialog).queryByText("Checking files…")).toBeNull();
  expect(within(dialog).getByRole("row", {name: /Customer Feedback Form/})).toBeTruthy();
  await userEvent.click(within(dialog).getByRole("button", {name: "Close"}));
  expect(document.activeElement).toBe(trigger);
  await userEvent.click(trigger);
  expect(await screen.findByRole("dialog")).toBeTruthy();
  expect(previewMock).toHaveBeenCalledTimes(4);
  expect(startMock).not.toHaveBeenCalled();
 });

 it("discards a late result when the folder stops being available", async () => {
  let resolve!: (list: ProjectFilesPreview) => void;
  previewMock.mockReturnValueOnce(new Promise(done => {resolve = done;}));
  const view = render(<ProjectFilesAction projectId="p1" disabled={false} readonly={false}/>);
  await userEvent.click(screen.getByRole("button", {name: "Generate files"}));
  view.rerender(<ProjectFilesAction projectId="p1" disabled readonly/>);
  await act(async () => resolve(preview()));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
 });

 it("keeps interrupted generation accessible when another batch cannot start", async () => {
  previewMock.mockResolvedValueOnce({...preview(), status: "blocked", blockers: ["Resume saved progress."],
    operation: operation({status: "interrupted", can_resume: true})});
  render(<ProjectFilesAction projectId="p1" disabled={false} readonly={false}/>);
  await userEvent.click(screen.getByRole("button", {name: "Generate files"}));
  expect(await screen.findByRole("button", {name: "Resume saved operation"})).toHaveProperty("disabled", false);
  expect(screen.queryByRole("button", {name: "Generate selected files"})?.matches(":enabled")).not.toBe(true);
  expect(resumeMock).not.toHaveBeenCalled();
 });
});

describe("project file review", () => {
 it("keeps all eight files in preview order and generates another selection from the same list", async () => {
  const first = preview();
  const [fee, feedback, record] = first.items;
  const application = {...fee, key: "application_form" as const, label: "Application Form",
    source_token: "request-v1", target_path: "Request.docx"};
  first.items = [
    feedback, fee, record,
    {...record, key: "test_status", label: "Test Status"}, application,
    {...record, key: "llcr_record", label: "LLCR Record", status: "not_applicable"},
    {...record, key: "cr_record", label: "CR Record"},
    {...record, key: "ir_dwv_record", label: "IR/DWV Record"},
  ];
  const completed = operation({status: "completed", outcome: "complete", items: [
    {key: "fee_form", label: "Fee Form", status: "completed", outcome: "generated",
      action: "generate_missing", message: null, target_path: fee.target_path}
  ]});
  const next: ProjectFilesPreview = {...first, operation: completed, workspace_token: "after-fee",
    items: first.items.map(item => item.key === "fee_form" ? {...item, status: "exists", default_action: "skip"} : item)};
  previewMock.mockResolvedValueOnce(first).mockResolvedValue(next);
  startMock.mockResolvedValueOnce(completed);
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  const dialog = await screen.findByRole("dialog", {name: "Generate project files"});
  const list = within(dialog);
  const included = await list.findByRole("checkbox", {name: "Application Form"});
  const names = first.items.map(item => item.label);
  function visibleFileOrder() {
    return list.getAllByRole("row").map(row => names.find(name => within(row).queryByText(name, {exact: true}))).filter(Boolean);
  }
  expect(visibleFileOrder()).toEqual(names);
  await userEvent.click(included);
  await userEvent.click(list.getByRole("button", {name: "Generate selected files"}));
  expect(await list.findByText("1 file generated", {exact: true})).toBeTruthy();
  expect(visibleFileOrder()).toEqual(names);
  const feeRow = list.getByRole("row", {name: /Fee Form/});
  expect(within(feeRow).getByText("Generated")).toBeTruthy();
  const applicationChoice = list.getByRole("checkbox", {name: "Application Form"}) as HTMLInputElement;
  await waitFor(() => expect(applicationChoice.disabled).toBe(false));
  expect(applicationChoice.checked).toBe(false);
  await userEvent.click(applicationChoice);
  await userEvent.click(list.getByRole("button", {name: "Generate selected files"}));
  expect(startMock).toHaveBeenCalledTimes(2);
  expect(startMock.mock.calls[1][1].workspace_token).toBe("after-fee");
  expect(startMock.mock.calls[1][1].items.filter(item => item.action !== "skip")).toEqual([
    {key: "application_form", source_token: "request-v1", action: "generate_missing"}
  ]);
 });
 it("keeps the previous completed batch in history when opening a fresh selection", async () => {
  const saved = operation({status: "completed", items: [
    {key: "fee_form", label: "Prior Fee Form", status: "completed", action: "generate_missing", outcome: "generated", message: null, target_path: "Old/Fee.xlsx"}
  ]});
  previewMock.mockResolvedValue({...preview(), operation: saved});
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await screen.findByRole("checkbox", {name: "Fee Form"});
  const lastRun = screen.getByText(/Last run/i);
  expect(lastRun.closest("details")).toHaveProperty("open", false);
  const feeRow = screen.getByRole("row", {name: /Fee Form/});
  expect(within(feeRow).queryByText("Generated")).toBeNull();
  await userEvent.click(lastRun);
  expect(lastRun.closest("details")).toHaveProperty("open", true);
  expect(startMock).not.toHaveBeenCalled();
 });
 it("separates an unnecessary record from missing inputs and lets the operator inspect manual form values", async () => {
  const data = preview();
  data.items.push(
   {key:"llcr_record",label:"LLCR Record",target_path:null,status:"not_applicable",default_action:"skip",source_token:null,message:"The confirmed Matrix has no LLCR steps.",warnings:[]},
   {key:"application_form",label:"Application Form",target_path:null,status:"blocked",default_action:"skip",source_token:null,message:"Find the original Word request.",warnings:[],
    application_fields:{"Lab Test Request Number":"DL-2099-01-001","Estimated Completion Date":""}}
  );
  previewMock.mockResolvedValue(data);
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  const notNeeded = await screen.findByRole("row", {name: /LLCR Record/});
  expect(within(notNeeded).getByText(/not required|not needed/i)).toBeTruthy();
  const applicationRow = screen.getByRole("row", {name: /Application Form/});
  expect(within(applicationRow).getByText("Find the original Word request.")).toBeTruthy();
  await userEvent.click(screen.getByText("View lab fields"));
  expect(screen.getByText("DL-2099-01-001").closest("details")).toHaveProperty("open",true);
  expect(screen.getByText(/Confirm plan dates in Matrix Editor/)).toBeTruthy();
  expect(generateButton()).toHaveProperty("disabled",false);
 });
 it("shows actionable guidance in its own row when no missing file can be generated", async () => {
  const files = preview();
  files.items = files.items.filter(item => item.status !== "ready");
  previewMock.mockResolvedValue(files);
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  const blocked = await screen.findByRole("row", {name: /Test Record/});
  expect(within(blocked).getByText("Confirm the Matrix before generating this file.")).toBeTruthy();
  expect(generateButton()).toHaveProperty("disabled", true);
  expect(screen.getByRole("row", {name: /Customer Feedback Form/})).toBeTruthy();
  expect(startMock).not.toHaveBeenCalled();
 });
 it("preselects only absent ready files and submits reviewed tokens with no paths", async () => {
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()} />);
  await screen.findByRole("checkbox",{name:"Fee Form"});
  await waitFor(() => expect(screen.getByRole("checkbox",{name:"Fee Form"})).toHaveProperty("checked",true));
  expect(generateButton()).toHaveProperty("disabled", false);
  await userEvent.click(generateButton());
  expect(startMock).toHaveBeenCalledWith("p1", {request_id: expect.any(String), workspace_token:"workspace-facts", items:[
   {key:"fee_form",source_token:"fee-v1",action:"generate_missing"}, {key:"customer_feedback_form",source_token:"feedback-v1",action:"skip"}, {key:"test_record",source_token:null,action:"skip"}]});
  expect(generateButton()).toHaveProperty("disabled", true);
 });
 it("confirms the backup and submits only the file whose replacement was requested", async () => {
  const previousPath = "History/Feedback.previous.docx";
  startMock.mockResolvedValueOnce(operation({status: "completed", outcome: "complete", items: [
    {key: "customer_feedback_form", label: "Customer Feedback Form", status: "completed",
      action: "replace_with_backup", outcome: "replaced", message: null,
      target_path: "Feedback.docx", backup_path: previousPath}
  ]}));
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()} />);
  const confirmation = await requestReplacement();
  expect(startMock).not.toHaveBeenCalled();
  expect(within(confirmation).getByText(/Feedback\.docx/)).toBeTruthy();
  expect(within(confirmation).getByText(/History/)).toBeTruthy();
  expect(within(confirmation).queryByRole("checkbox")).toBeNull();
  await userEvent.click(within(confirmation).getByRole("button",{name:"Back up and replace"}));
  expect(startMock).toHaveBeenCalledOnce();
  expect(startMock.mock.calls[0][1].items).toContainEqual({key:"fee_form",source_token:"fee-v1",action:"skip"});
  expect(startMock.mock.calls[0][1].items).toContainEqual({key:"customer_feedback_form",source_token:"feedback-v1",action:"replace_with_backup"});
  const replaced = await screen.findByRole("row", {name: /Customer Feedback Form/});
  expect(replaced.textContent).toMatch(/replaced/i);
  expect(replaced.textContent).toContain(previousPath);
 });
 it("returns from a replacement confirmation with the original choices intact and no writes", async () => {
  const close = vi.fn();
  render(<ProjectFilesDialog projectId="p1" onClose={close}/>);
  const ready = await screen.findByRole("checkbox", {name: "Fee Form"});
  await userEvent.click(ready);
  await requestReplacement();
  await userEvent.click(screen.getByRole("button", {name: "Back to selection"}));
  expect(screen.getByRole("checkbox", {name: "Fee Form"})).toHaveProperty("checked", false);
  await userEvent.click(screen.getByRole("button", {name: "Close"}));
  expect(close).toHaveBeenCalledOnce();
  expect(startMock).not.toHaveBeenCalled();
 });
 it("puts keyboard focus on the safe way back and ignores a second click landing on confirmation", async () => {
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  const row = await screen.findByRole("row", {name: /Customer Feedback Form/});
  within(row).getByRole("button", {name: /replace/i}).focus();
  await userEvent.keyboard("{Enter}");
  const confirmation = await screen.findByRole("dialog", {name: /back up and replace/i});
  const back = within(confirmation).getByRole("button", {name: "Back to selection"});
  expect(document.activeElement).toBe(back);
  // The second click of a double-click can land on the replacement action after the view changes.
  fireEvent.click(within(confirmation).getByRole("button", {name: /Back up and replace/i}), {detail: 2});
  expect(startMock).not.toHaveBeenCalled();
  await userEvent.keyboard("{Enter}");
  expect(await screen.findByRole("dialog", {name: "Generate project files"})).toBeTruthy();
  expect(startMock).not.toHaveBeenCalled();
 });
 it("keeps the list visible and prevents duplicate starts until the request is acknowledged", async () => {
  let acknowledge!: (value: ProjectFileOperation) => void;
  startMock.mockReturnValueOnce(new Promise(resolve => {acknowledge = resolve;}));
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await screen.findByRole("checkbox", {name: "Fee Form"});
  const dialog = screen.getByRole("dialog", {name: "Generate project files"});
  await userEvent.dblClick(generateButton());
  expect(within(dialog).getByRole("row", {name: /Fee Form/})).toBeTruthy();
  expect(generateButton()).toHaveProperty("disabled", true);
  expect(startMock).toHaveBeenCalledOnce();
  await act(async () => acknowledge(operation({status: "running"})));
  expect(within(dialog).getByRole("row", {name: /Fee Form/})).toBeTruthy();
  expect(generateButton()).toHaveProperty("disabled", true);
  expect(startMock).toHaveBeenCalledOnce();
 });
 it("invalidates file readiness if the latest preview cannot refresh", async () => {
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()} />);
  await screen.findByRole("checkbox",{name:"Fee Form"});
  previewMock.mockRejectedValueOnce(new Error("D:/private/backend traceback"));
  await userEvent.click(screen.getByRole("button",{name:"Refresh"}));
  await screen.findByRole("alert");
  expect(generateButton()).toHaveProperty("disabled", true);
  expect(startMock).not.toHaveBeenCalled();
  expect(screen.queryByText(/D:\/private/)).toBeNull();
 });
 it("keeps a generated file visible after a failed recheck and lets a fresh check find it missing again", async () => {
  const completed = operation({status: "completed", outcome: "complete", items: [
    {key: "fee_form", label: "Fee Form", status: "completed", outcome: "generated",
      action: "generate_missing", message: null, target_path: "Fee/Fee.xlsx"}
  ]});
  startMock.mockResolvedValueOnce(completed);
  previewMock.mockResolvedValueOnce(preview()).mockRejectedValueOnce(new TypeError("Failed to fetch"))
    .mockResolvedValue({...preview(), workspace_token: "after-file-moved", operation: completed});
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await generateSelected();
  await screen.findByRole("alert");
  const dialog = screen.getByRole("dialog", {name: "Generate project files"});
  const rows = within(dialog);
  const feeRow = rows.getByRole("row", {name: /Fee Form/});
  expect(within(feeRow).getByText("Generated")).toBeTruthy();
  expect(within(feeRow).queryByRole("checkbox", {checked: true})).toBeNull();
  expect(within(feeRow).queryByText("Ready to generate")).toBeNull();
  expect(rows.getByRole("row", {name: /Customer Feedback Form/})).toBeTruthy();
  expect(generateButton()).toHaveProperty("disabled", true);
  await userEvent.click(generateButton());
  expect(startMock).toHaveBeenCalledTimes(1);

  await userEvent.click(rows.getByRole("button", {name: "Refresh"}));
  const readyRow = rows.getByRole("row", {name: /Fee Form/});
  expect(await within(readyRow).findByText("Ready to generate")).toBeTruthy();
  const choice = within(readyRow).getByRole("checkbox", {name: "Fee Form"}) as HTMLInputElement;
  expect(choice.disabled).toBe(false);
  if (!choice.checked) await userEvent.click(choice);
  await generateSelected();
  expect(startMock).toHaveBeenCalledTimes(2);
  expect(startMock.mock.calls[1][1].workspace_token).toBe("after-file-moved");
 });
 it("reopens saved running work without starting or resuming it", async () => {
  previewMock.mockResolvedValue({...preview(),operation:operation({status:"running"})});
  const close=vi.fn(); const view=render(<ProjectFilesDialog projectId="p1" onClose={close}/>);
  await screen.findByText("Generating files…");
  await userEvent.click(screen.getByRole("button",{name:"Close"})); expect(close).toHaveBeenCalledOnce();
  view.unmount(); render(<ProjectFilesDialog projectId="p1" onClose={close}/>);
  await screen.findByText("Generating files…");
  expect(previewMock).toHaveBeenCalledTimes(2); expect(startMock).not.toHaveBeenCalled(); expect(resumeMock).not.toHaveBeenCalled();
 });
 it("only resumes explicitly recoverable interrupted work", async () => {
  const saved=operation({status:"interrupted",can_resume:true});
  previewMock.mockResolvedValue({...preview(),operation:saved}); getMock.mockResolvedValue(saved); resumeMock.mockResolvedValue(operation({status:"running"}));
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await userEvent.click(await screen.findByRole("button",{name:"Resume saved operation"}));
  expect(resumeMock).toHaveBeenCalledWith("p1","operation-1"); expect(startMock).not.toHaveBeenCalled();
 });
 it("ignores late preview responses after switching projects", async () => {
  let finish!: (value:ProjectFilesPreview)=>void;
  previewMock.mockReturnValueOnce(new Promise(resolve => {finish=resolve;}));
  const view=render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  previewMock.mockResolvedValue({...preview(),project_id:"p2",items:[]});
  view.rerender(<ProjectFilesDialog projectId="p2" onClose={vi.fn()}/>);
  await waitFor(()=>expect(previewMock).toHaveBeenCalledWith("p2"));
  await act(async()=>{finish(preview());});
  expect(screen.queryByRole("checkbox",{name:"Fee Form"})).toBeNull();
 });
 it("contains keyboard focus while loading and ready and allows Escape to dismiss", async () => {
  let finishPreview!: (value: ProjectFilesPreview) => void;
  previewMock.mockReturnValueOnce(new Promise(resolve => {finishPreview=resolve;}));
  const close=vi.fn(); render(<ProjectFilesDialog projectId="p1" onClose={close}/>);
  const dialog=screen.getByRole("dialog");
  const closeButton=within(dialog).getByRole("button",{name:"Close"});
  expect(document.activeElement).toBe(closeButton);
  await userEvent.tab(); expect(document.activeElement).toBe(closeButton);
  await act(async () => {finishPreview(preview());});
  // File rows can appear before the default selection enables generation.
  const generate = within(dialog).getByRole("button", {name: "Generate selected files"});
  expect(generate).toHaveProperty("disabled",false);
  generate.focus(); expect(document.activeElement).toBe(generate);
  await userEvent.tab();
  expect(dialog.contains(document.activeElement)).toBe(true);
  expect(document.activeElement).not.toBe(generate);
  await userEvent.keyboard("{Escape}"); expect(close).toHaveBeenCalledOnce();
 });
 it("keeps focus inside after starting generation so Escape dismisses without another operation", async () => {
  const close=vi.fn(); render(<ProjectFilesDialog projectId="p1" onClose={close}/>);
  const dialog=screen.getByRole("dialog");
  await generateSelected();
  expect(dialog.contains(document.activeElement)).toBe(true);
  expect(document.activeElement).toBe(within(dialog).getByRole("button",{name:"Close"}));
  await userEvent.keyboard("{Escape}"); expect(close).toHaveBeenCalledOnce();
  expect(startMock).toHaveBeenCalledOnce(); expect(resumeMock).not.toHaveBeenCalled();
 });
 it("moves focus off the disabled refresh button and preserves valid focus once ready", async () => {
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  const dialog=screen.getByRole("dialog");
  await waitFor(() => expect(generateButton()).toHaveProperty("disabled",false));
  let finishPreview!: (value: ProjectFilesPreview) => void;
  previewMock.mockReturnValueOnce(new Promise(resolve => {finishPreview=resolve;}));
  await userEvent.click(within(dialog).getByRole("button",{name:"Refresh"}));
  const closeButton=within(dialog).getByRole("button",{name:"Close"});
  expect(document.activeElement).toBe(closeButton);
  expect(closeButton).toHaveProperty("disabled",false);
  await act(async () => {finishPreview({...preview()});});
  await waitFor(() => expect(generateButton()).toHaveProperty("disabled",false));
  expect(document.activeElement).toBe(closeButton);
  expect(startMock).not.toHaveBeenCalled(); expect(resumeMock).not.toHaveBeenCalled();
 });
 it("returns focus to its opening control after dismissal in StrictMode", async () => {
  function Harness() {
    const [open,setOpen]=useState(false);
    return <><button type="button" onClick={() => setOpen(true)}>Open file review</button>
      {open ? <ProjectFilesDialog projectId="p1" onClose={() => setOpen(false)}/> : null}</>;
  }
  render(<StrictMode><Harness/></StrictMode>);
  const trigger=screen.getByRole("button",{name:"Open file review"});
  await userEvent.click(trigger);
  await waitFor(() => expect(generateButton()).toHaveProperty("disabled",false));
  await userEvent.click(screen.getByRole("button",{name:"Close"}));
  expect(screen.queryByRole("dialog")).toBeNull(); expect(document.activeElement).toBe(trigger);
 });
 it("polls active work to a partial completion and reloads conditions without recovery", async () => {
  const completed=operation({status:"completed",outcome:"partial",items:[
   {key:"fee_form",label:"Fee Form",status:"completed",action:"generate_missing",outcome:"generated",message:null,target_path:"Fee/Fee.xlsx"},
   {key:"test_record",label:"Test Record",status:"failed",action:"generate_missing",outcome:null,message:"Close the output workbook and try again.",target_path:"Record.xlsx"}
  ]});
  previewMock.mockResolvedValueOnce({...preview(),operation:operation({status:"running"})});
  getMock.mockResolvedValue(completed);
  const checked = preview();
  checked.items[0] = {...checked.items[0], status:"exists", default_action:"skip"};
  previewMock.mockResolvedValue({...checked,workspace_token:"fresh-after-batch",operation:completed});
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  const blocked = await screen.findByRole("row", {name: /Test Record/});
  const failed = await within(blocked).findByText(/Close the output workbook and try again\./, {}, {timeout: 3500});
  expect(failed.closest("details:not([open])")).toBeNull();
  expect(screen.getByRole("row", {name: /Fee Form/}).textContent).toContain("Generated");
  expect(resumeMock).not.toHaveBeenCalled();expect(startMock).not.toHaveBeenCalled();
 });
 it("leaves files skipped by this batch showing their current guidance beside the generation results", async () => {
  const completed = operation({status: "completed", outcome: "complete", items: [
    {key: "fee_form", label: "Fee Form", status: "completed", action: "generate_missing", outcome: "generated",
      message: "File generated and registered.", target_path: "Fee/Fee.xlsx"},
    {key: "test_record", label: "Test Record", status: "skipped", action: "skip", outcome: null,
      message: "File generation skipped.", target_path: "Record.xlsx"}
  ]});
  startMock.mockResolvedValueOnce(completed);
  const original = preview();
  const latest: ProjectFilesPreview = {...original, operation: completed, items: original.items.map(item =>
    item.key === "fee_form" ? {...item, status: "exists", default_action: "skip"} : item)};
  previewMock.mockResolvedValueOnce(original).mockResolvedValue(latest);
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await generateSelected();
  expect(await screen.findByText("1 file generated")).toBeTruthy();
  const skipped = screen.getByRole("row", {name: /Test Record/});
  expect(within(skipped).getByText("Confirm the Matrix before generating this file.")).toBeTruthy();
  expect(within(skipped).queryByText(/File generation skipped/)).toBeNull();
  const generated = screen.getByRole("row", {name: /Fee Form/});
  expect(within(generated).getByText("Generated")).toBeTruthy();
  expect(generateButton()).toHaveProperty("disabled", true);
  expect(startMock).toHaveBeenCalledOnce();
 });
 it("ignores a late start response after selecting a different project", async () => {
  let finish!:(value:ProjectFileOperation)=>void;
  startMock.mockReturnValueOnce(new Promise(resolve=>{finish=resolve;}));
  const view=render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await generateSelected();
  previewMock.mockResolvedValue({...preview(),project_id:"p2",items:[]});
  view.rerender(<ProjectFilesDialog projectId="p2" onClose={vi.fn()}/>);
  await waitFor(()=>expect(previewMock).toHaveBeenCalledWith("p2"));
  await act(async()=>{finish(operation());});
  expect(generateButton()).toHaveProperty("disabled", true);
  expect(getMock).not.toHaveBeenCalled();
  expect(screen.queryByRole("checkbox")).toBeNull();
 });
 it("clears a replacement choice after refresh when the user returns to selection", async () => {
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await requestReplacement();
  await userEvent.click(screen.getByRole("button", {name: "Back to selection"}));
  previewMock.mockResolvedValue({...preview(),workspace_token:"changed-target",items:preview().items.map(item=>({...item,source_token:item.source_token ? "new-source-fact" : null}))});
  await userEvent.click(screen.getByRole("button",{name:"Refresh"}));
  await generateSelected();
  expect(startMock.mock.calls[0][1].workspace_token).toEqual("changed-target");
  expect(startMock.mock.calls[0][1].items).toContainEqual({key:"customer_feedback_form", source_token:"new-source-fact", action:"skip"});
 });
 it("does not offer recovery for an operation that cannot resume", async () => {
  previewMock.mockResolvedValue({...preview(),operation:operation({status:"interrupted",can_resume:false})});
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  const button=await screen.findByRole("button",{name:"Resume saved operation"});expect(button).toHaveProperty("disabled",true);
  await userEvent.click(button);expect(resumeMock).not.toHaveBeenCalled();expect(startMock).not.toHaveBeenCalled();
 });
 it("refreshes interrupted work to its matching receipt without starting or resuming it", async () => {
  const interrupted = operation({status: "interrupted", can_resume: true});
  const completed = operation({status: "completed", outcome: "complete", items: [
    {key: "fee_form", label: "Fee Form", status: "completed", action: "generate_missing",
     outcome: "generated", message: null, target_path: "Fee/Fee.xlsx"}
  ]});
  const checked = preview();
  checked.items[0] = {...checked.items[0], status:"exists", default_action:"skip"};
  previewMock.mockResolvedValueOnce({...preview(), operation: interrupted})
    .mockResolvedValue({...checked, operation: completed});
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await screen.findByRole("button", {name: "Resume saved operation"});
  const recovery = screen.getByRole("dialog", {name: "Generate project files"});
  await userEvent.click(within(recovery).getByRole("button", {name: "Refresh"}));
  expect(await within(recovery).findByText("1 file generated")).toBeTruthy();
  expect(within(recovery).getByRole("row", {name: /Fee Form/}).textContent).toContain("Generated");
  expect(resumeMock).not.toHaveBeenCalled();
  expect(startMock).not.toHaveBeenCalled();
 });

 it("opens the latest run as history when a lost start cannot be matched to its completion", async () => {
  const completed=operation({status:"completed",outcome:"partial",items:[{key:"fee_form",label:"Fee Form",status:"failed",action:"generate_missing",outcome:null,message:"Close the workbook and try again.",target_path:"Fee/Fee.xlsx"}]});
  startMock.mockRejectedValueOnce(new Error("Lost acknowledgement"));
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await generateSelected();
  await screen.findByRole("alert");
  const firstRequest=startMock.mock.calls[0][1].request_id;
  previewMock.mockResolvedValue({...preview(),operation:completed});
  await userEvent.click(screen.getByRole("button",{name:"Refresh"}));
  expect(await screen.findByText("Check the latest saved run before starting another batch.")).toBeTruthy();
  expect(screen.getByText("Last run").closest("details")).toHaveProperty("open", true);
  expect(screen.getByRole("dialog", {name: "Generate project files"})).toBeTruthy();
  await generateSelected();
  expect(startMock.mock.calls[1][1].request_id).not.toBe(firstRequest);
 });
 it("does not treat a previously completed batch as acknowledgement for a lost start", async () => {
  const previous = operation({status: "completed", outcome: "complete", operation_id: "earlier",
    items: [{key: "fee_form", label: "Prior Fee Form", action: "generate_missing", outcome: "generated",
      target_path: "Old/Fee.xlsx", message: null, status: "completed"}]});
  previewMock.mockResolvedValue({...preview(), operation: previous});
  startMock.mockRejectedValueOnce(new Error("Lost acknowledgement"));
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await generateSelected();
  await screen.findByRole("alert");
  const firstRequest = startMock.mock.calls[0][1].request_id;
  await userEvent.click(screen.getByRole("button", {name: "Refresh"}));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  expect(screen.getByRole("row", {name: /Fee Form/}).textContent).not.toContain("Generated");
  await generateSelected();
  expect(startMock.mock.calls[1][1].request_id).toBe(firstRequest);
 });

});
