import { StrictMode, useState } from "react";
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ProjectFilesDialog } from "./ProjectFilesDialog";
import { ProjectFilesAction } from "./ProjectFilesAction";
import { requestJson, previewProjectFiles, startProjectFiles, getProjectFilesOperation, resumeProjectFilesOperation, openProjectFileBackup,
  type ProjectFilesPreview, type ProjectFileOperation } from "../../api/client";
vi.mock("../../api/client", () => ({requestJson: vi.fn(), previewProjectFiles: vi.fn(), startProjectFiles: vi.fn(), getProjectFilesOperation: vi.fn(), resumeProjectFilesOperation: vi.fn(), openProjectFileBackup: vi.fn()}));
const previewMock = vi.mocked(previewProjectFiles);
const startMock = vi.mocked(startProjectFiles);
const getMock = vi.mocked(getProjectFilesOperation);
const resumeMock = vi.mocked(resumeProjectFilesOperation);
const openBackupMock = vi.mocked(openProjectFileBackup);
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

function generatedFee(): ProjectFileOperation {
  return operation({status:"completed",outcome:"complete",items:[
    {key:"fee_form",label:"Fee Form",status:"completed",action:"generate_missing",outcome:"generated",
      message:"File generated and registered.",target_path:"Fee/Fee.xlsx"},
  ]});
}

function readyItem(key: ProjectFilesPreview["items"][number]["key"], label: string): ProjectFilesPreview["items"][number] {
  return {key, label, target_path:label + ".xlsx", status:"ready", default_action:"generate_missing",
    source_token:key + "-v1", message:null, warnings:[]};
}
beforeEach(() => { vi.resetAllMocks(); previewMock.mockResolvedValue(preview()); startMock.mockResolvedValue(operation()); getMock.mockResolvedValue(operation()); openBackupMock.mockResolvedValue({status:"opened"}); });
afterEach(() => {cleanup(); vi.useRealTimers();});
describe("checking files from the workbench", () => {
 it("shows the failure at the entry and retries with a fresh check before allowing any write", async () => {
  previewMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
  previewMock.mockResolvedValueOnce({...preview(), status: "blocked", blockers: ["Reconnect the project folder."]});
  render(<ProjectFilesAction projectId="p1" readonly={false} disabled={false}/>);
  const trigger = screen.getByRole("button", {name: "Create Files"});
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
  expect(within(dialog).getByRole("checkbox", {name: "Customer Feedback Form"})).toHaveProperty("checked", false);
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
  await userEvent.click(screen.getByRole("button", {name: "Create Files"}));
  view.rerender(<ProjectFilesAction projectId="p1" disabled readonly/>);
  await act(async () => resolve(preview()));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
 });

 it("keeps interrupted generation accessible when another batch cannot start", async () => {
  previewMock.mockResolvedValueOnce({...preview(), status: "blocked", blockers: ["Resume saved progress."],
    operation: operation({status: "interrupted", can_resume: true})});
  render(<ProjectFilesAction projectId="p1" disabled={false} readonly={false}/>);
  await userEvent.click(screen.getByRole("button", {name: "Create Files"}));
  expect(await screen.findByRole("button", {name: "Resume saved operation"})).toHaveProperty("disabled", false);
  expect(screen.getByRole("button", {name: "Generate selected files"})).toHaveProperty("disabled", true);
  expect(resumeMock).not.toHaveBeenCalled();
 });
});

describe("project file review", () => {
 it("offers import on a blocked form row, then rechecks eligibility without replacing the edited file", async () => {
  const user = userEvent.setup();
  const form = readyItem("application_form", "Application Form");
  const initial: ProjectFilesPreview = {...preview(), items: [
    {...form, target_path:null, source_token:null, default_action:"skip", status:"blocked",
      message:"No original Word request retained. Choose Import Application Form to review a DOCX copy."},
  ]};
  const inventory = {project_id:"p1", product:"Connector", ltr:"DL-001", forms:[{form_id:"f1"}], versions:[]};
  const request = vi.mocked(requestJson);
  request.mockResolvedValueOnce(inventory)
    .mockResolvedValueOnce({project_id:"p1", review_token:"checked", sha256:"digest", form_no:"E-3718",
      document_ltr:"DL-001", source_name:"edited.docx", output_name:"request.docx"})
    .mockResolvedValueOnce({project_id:"p1", sha256:"digest", revision:1})
    .mockResolvedValue({...inventory, versions:[{form_id:"f1", revision:1, imported_at:"2026-12-28"}]});
  previewMock.mockResolvedValue({...initial, items:[
    {...form, status:"exists", target_path:"Submitted Material/request.docx", default_action:"skip"},
  ]});
  render(<ProjectFilesDialog projectId="p1" initialPreview={initial} onClose={vi.fn()}/>);
  const checkbox = () => screen.getByRole("checkbox", {name:"Application Form"});
  expect(checkbox()).toHaveProperty("disabled", true);
  const button = await screen.findByRole("button", {name:"Import Application Form"});
  expect(button).toHaveProperty("disabled", false);
  expect(screen.queryByText(/After correcting this/)).toBeNull();
  await user.click(button);
  const edited = new File(["manual changes"], "edited.docx");
  await user.upload(screen.getByLabelText("Application Form DOCX"), edited);
  const confirm = await screen.findByRole("button", {name:"Confirm import"});
  expect(checkbox()).toHaveProperty("disabled", true);
  expect(previewMock).not.toHaveBeenCalled();
  expect(request.mock.calls[1][0]).toMatch(/originals\/preview$/);
  await user.click(confirm);
  const payload = request.mock.calls[2][1]!.body as FormData;
  expect(payload.get("file")).toBe(edited);
  expect(payload.get("form_id")).toBe("f1");
  expect(payload.get("review_token")).toBe("checked");
  await waitFor(() => expect(checkbox()).toHaveProperty("disabled", false));
  expect(previewMock).toHaveBeenCalledWith("p1");
  expect(checkbox()).toHaveProperty("checked", false);
  expect(screen.getByText("Submitted Material/request.docx")).toBeTruthy();
  expect(startMock).not.toHaveBeenCalled();
 });

 it("keeps file guidance and batch warnings without technical details or opening a reserved empty backup", () => {
  const batch = operation({status:"interrupted",can_resume:true,backup_available:false,warnings:["Review the interrupted folder operation."],items:[
    {key:"fee_form",label:"Fee Form",status:"generating",action:"replace_with_backup",outcome:null,message:"Close the workbook before resuming.",
      target_path:"Fee/Fee.xlsx",backup_path:"History/2026-12-02_14-30-25/Fee.xlsx"},
  ]});
  render(<ProjectFilesDialog projectId="p1" initialPreview={{...preview(),operation:batch,backup_available:false}} onClose={vi.fn()}/>);
  expect(screen.getByRole("checkbox", {name:"Fee Form",description:/Waiting for recovery.*Close the workbook/})).toBeTruthy();
  expect(screen.getByText("Review the interrupted folder operation.")).toBeTruthy();
  expect(screen.queryByText(/Technical details and warnings|Operation reference|2026-12-02/)).toBeNull();
  expect(screen.queryByRole("button", {name:"Open backup"})).toBeNull();
 });
 it("opens History for existing backups and keeps the file choices when opening fails", async () => {
  const previous = operation({status:"completed",backup_available:true});
  openBackupMock.mockRejectedValueOnce(new Error("D:/private/workspace"));
  render(<ProjectFilesDialog projectId="p1" initialPreview={{...preview(),operation:previous,backup_available:true}} onClose={vi.fn()}/>);
  const feedback = screen.getByRole("checkbox", {name:"Customer Feedback Form"});
  await userEvent.click(feedback);
  const actions = screen.getByRole("group", {name:"File generation actions"});
  const button = within(actions).getByRole("button", {name:"Open backup"});
  await userEvent.click(button);
  expect(openBackupMock).toHaveBeenLastCalledWith("p1",undefined);
  expect(await within(actions).findByRole("alert")).toHaveProperty("textContent", expect.stringContaining("Could not open the backup folder."));
  expect(feedback).toHaveProperty("checked",true);
  expect(screen.queryByText(/D:\/private|Technical details and warnings|Operation reference/)).toBeNull();
  await userEvent.click(button);
  expect(openBackupMock).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole("alert")).toBeNull();
  expect(feedback).toHaveProperty("checked",true);
 });
 it("selects the actual backup of a reopened interrupted batch without resuming", async () => {
  const saved = operation({status:"interrupted",can_resume:true,backup_available:true});
  render(<ProjectFilesDialog projectId="p1" initialPreview={{...preview(),operation:saved,backup_available:true}} onClose={vi.fn()}/>);
  await userEvent.click(screen.getByRole("button",{name:"Open backup"}));
  expect(openBackupMock).toHaveBeenLastCalledWith("p1",saved.operation_id);
  expect(resumeMock).not.toHaveBeenCalled();
  expect(screen.getByRole("button",{name:"Resume saved operation"})).toHaveProperty("disabled",false);
 });
 it("selects an interrupted batch's actual backup after resuming it in this dialog", async () => {
  const saved = operation({status:"interrupted",can_resume:true,backup_available:false});
  const resumed = {...saved, backup_available:true};
  getMock.mockResolvedValue(saved);
  resumeMock.mockResolvedValue(resumed);
  render(<ProjectFilesDialog projectId="p1" initialPreview={{...preview(),operation:saved}} onClose={vi.fn()}/>);
  expect(screen.queryByRole("button",{name:"Open backup"})).toBeNull();
  await userEvent.click(screen.getByRole("button",{name:"Resume saved operation"}));
  await userEvent.click(await screen.findByRole("button",{name:"Open backup"}));
  expect(openBackupMock).toHaveBeenLastCalledWith("p1",saved.operation_id);
 });
 it("shows refresh guidance only beside a file that needs a fix", async () => {
  const initial = preview();
  initial.items.push(
    {...readyItem("application_form","Application Form"),status:"exists",source_token:null,default_action:"skip",
      message:"Restore the original Word request, then choose Refresh files."},
    {...readyItem("llcr_record","LLCR Record"),status:"not_applicable",source_token:null,default_action:"skip",
      message:"The confirmed Matrix has no LLCR steps."},
  );
  previewMock.mockResolvedValue({...initial,items:initial.items.map(item =>
    item.key === "test_record" ? readyItem("test_record","Test Record") : item)});
  render(<ProjectFilesDialog projectId="p1" initialPreview={initial} onClose={vi.fn()} />);

  expect(screen.queryByText(/Select the files you need/i)).toBeNull();
  expect(screen.getByRole("checkbox", {name:"Test Record",
    description:/Action needed Confirm the Matrix before generating this file\. After correcting this, choose Refresh file list\./i}))
    .toHaveProperty("disabled",true);
  expect(screen.getByRole("checkbox", {name:"Application Form",
    description:/^Existing file · cannot update Restore the original Word request, then choose Refresh file list\.$/i})).toBeTruthy();
  for (const name of ["Fee Form", "Customer Feedback Form", "LLCR Record"]) {
    expect(screen.queryByRole("checkbox", {name,description:/Refresh file list/i})).toBeNull();
  }

  await userEvent.click(screen.getByRole("button", {name:"Refresh file list"}));
  expect(await screen.findByRole("checkbox", {name:"Test Record",description:"Ready to generate"}))
    .toHaveProperty("disabled",false);
  expect(screen.queryByRole("checkbox", {name:"Test Record",description:/Refresh file list/i})).toBeNull();
 });

 it("shows current availability after a completed batch rechecks a missing condition", async () => {
  const receipt = operation({status:"completed",outcome:"partial",items:[
    {key:"fee_form",label:"Fee Form",status:"needs_input",action:"generate_missing",outcome:null,
      target_path:"Fee/Fee.xlsx",message:"Restore the template, then choose Refresh files."},
  ]});
  startMock.mockResolvedValue(receipt);
  previewMock.mockResolvedValue({...preview(),operation:receipt});
  render(<ProjectFilesDialog projectId="p1" initialPreview={preview()} onClose={vi.fn()} />);

  await userEvent.click(screen.getByRole("button", {name:"Generate selected files"}));
  expect(await screen.findByText("1 need input")).toBeTruthy();
  await waitFor(() => expect(screen.getByRole("checkbox", {name:"Fee Form",description:"Ready to generate"}))
    .toHaveProperty("disabled",false));
  expect(screen.queryByText(/Restore the template/)).toBeNull();
 });

 it("shows only three generated and five skipped in the summary, with each file's result in its original row", async () => {
  const first = preview();
  first.items = [
    readyItem("customer_feedback_form","Customer Feedback Form"), first.items[0], first.items[2],
    readyItem("test_status","Test Status"),
    {...readyItem("application_form","Application Form"),status:"exists",default_action:"skip"},
    {...readyItem("llcr_record","LLCR Record"),status:"not_applicable",source_token:null,default_action:"skip"},
    {...readyItem("cr_record","CR Record"),status:"blocked",source_token:null,default_action:"skip",message:"Choose the test points."},
    {...readyItem("ir_dwv_record","IR/DWV Record"),status:"blocked",source_token:null,default_action:"skip",message:"Enter the measurement pairs."},
  ];
  const completed = operation({status:"completed",outcome:"complete",items:first.items.map(item => ({
    key:item.key, label:item.label, target_path:item.target_path, action:item.default_action,
    status:item.status === "ready" ? "completed" : "skipped", outcome:item.status === "ready" ? "generated" : null,
    message:item.status === "ready" ? "File generated and registered." : "File generation skipped.",
  }))});
  const latest: ProjectFilesPreview = {...first, operation:completed, items:first.items.map(item =>
    item.status === "ready" ? {...item,status:"exists",default_action:"skip"} : item)};
  startMock.mockResolvedValue(completed);
  previewMock.mockResolvedValue(latest);
  render(<ProjectFilesDialog projectId="p1" initialPreview={first} onClose={vi.fn()}/>);
  await userEvent.click(screen.getByRole("button",{name:"Generate selected files"}));
  expect(await screen.findByText("3 generated · 5 skipped")).toBeTruthy();
  expect(screen.queryByText(/File generated and registered|File generation skipped/i)).toBeNull();
  for (const name of ["Customer Feedback Form","Fee Form","Test Status"]) {
    expect(screen.getByRole("checkbox",{name,description:/Generated/i})).toBeTruthy();
    expect(screen.getByRole("checkbox",{name})).toHaveProperty("checked",false);
    expect(screen.getAllByText(name)).toHaveLength(1);
  }
  expect(screen.getByRole("checkbox",{name:"Test Record",description:/Action needed.*Confirm the Matrix/i})).toBeTruthy();
  expect(screen.getByRole("checkbox",{name:"Application Form",description:/Existing file/})).toBeTruthy();
  expect(screen.getByRole("checkbox",{name:"LLCR Record",description:/Not needed/i})).toBeTruthy();
  const fee = screen.getByRole("checkbox",{name:"Fee Form"});
  await userEvent.click(fee);
  expect(screen.getByRole("checkbox",{name:"Fee Form",description:/Back up and replace/i})).toBe(fee);
  await userEvent.click(fee);
  expect(screen.getByRole("checkbox",{name:"Fee Form",description:/Generated/i})).toBe(fee);
 });

 it("opens on current file facts without attributing a previous batch to this session", async () => {
  const existing = preview();
  existing.items[0] = {...existing.items[0],status:"exists",default_action:"skip"};
  existing.operation = generatedFee();
  render(<ProjectFilesDialog projectId="p1" initialPreview={existing} onClose={vi.fn()}/>);
  expect(screen.getByRole("checkbox",{name:"Fee Form",description:/Existing file/})).toBeTruthy();
  expect(screen.queryByRole("checkbox",{name:"Fee Form",description:/Generated/i})).toBeNull();
  expect(screen.queryByText("1 generated")).toBeNull();
  expect(startMock).not.toHaveBeenCalled();
 });

 it("shows the current batch only and waits for registration before marking a file generated", async () => {
  const first = generatedFee();
  const latest = preview();
  latest.operation = first;
  latest.items[0] = {...latest.items[0],status:"exists",default_action:"skip"};
  latest.items[2] = readyItem("test_record","Test Record");
  const second = operation({operation_id:"operation-2",status:"running",items:[
    {key:"test_record",label:"Test Record",status:"published",action:"generate_missing",outcome:null,
      target_path:"Test Record.xlsx",message:null},
  ]});
  previewMock.mockResolvedValue(latest);
  startMock.mockResolvedValueOnce(first).mockResolvedValue(second);
  render(<ProjectFilesDialog projectId="p1" initialPreview={preview()} onClose={vi.fn()}/>);
  const generate = screen.getByRole("button",{name:"Generate selected files"});
  await userEvent.click(generate);
  expect(await screen.findByRole("checkbox",{name:"Fee Form",description:/Generated/i})).toBeTruthy();
  await waitFor(() => expect(screen.getByRole("checkbox",{name:"Test Record"})).toHaveProperty("checked",true));
  await userEvent.click(generate);
  expect(startMock).toHaveBeenCalledTimes(2);
  expect(screen.getByRole("checkbox",{name:"Fee Form",description:/Existing file/i})).toBeTruthy();
  expect(screen.queryByRole("checkbox",{name:"Test Record",description:/Generated/i})).toBeNull();
  expect(generate).toHaveProperty("disabled",true);
 });

 it("keeps the completed result after a failed recheck and enables a missing file only after a fresh check", async () => {
  const receipt = generatedFee();
  startMock.mockResolvedValue(receipt);
  previewMock.mockRejectedValueOnce(new Error("unavailable")).mockResolvedValue({...preview(),operation:receipt});
  render(<ProjectFilesDialog projectId="p1" initialPreview={preview()} onClose={vi.fn()}/>);
  const generate = screen.getByRole("button",{name:"Generate selected files"});
  await userEvent.click(generate);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.getByRole("checkbox",{name:"Fee Form",description:/Generated/i})).toHaveProperty("disabled",true);
  expect(generate).toHaveProperty("disabled",true);
  expect(screen.getByText("1 generated")).toBeTruthy();
  await userEvent.click(screen.getByRole("button",{name:"Refresh file list"}));
  await waitFor(() => expect(generate).toHaveProperty("disabled",false));
  expect(screen.getByRole("checkbox",{name:"Fee Form",description:/Ready to generate/i})).toBeTruthy();
  expect(screen.queryByRole("checkbox",{name:"Fee Form",description:/Generated/i})).toBeNull();
  expect(startMock).toHaveBeenCalledOnce();
 });
 it("shows the missing Application Form field and the next action before generation", async () => {
  const data = preview();
  data.items.push(
   {key:"llcr_record",label:"LLCR Record",target_path:null,status:"not_applicable",default_action:"skip",source_token:null,message:"The confirmed Matrix has no LLCR steps.",warnings:[]},
   {key:"application_form",label:"Application Form",target_path:null,status:"blocked",default_action:"skip",source_token:null,message:"Application Form needs project data.",warnings:[],
    application_issues:[{field:"Estimated Completion Date",reason:"No estimated date is confirmed.",next_step:"Confirm the schedule in Matrix Editor, then choose Refresh files."}]}
  );
  previewMock.mockResolvedValue(data);
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  expect(await screen.findByText("Not needed for this project")).toBeTruthy();
  expect(screen.getByRole("checkbox",{name:"LLCR Record"})).toHaveProperty("disabled",true);
  const row = screen.getByRole("checkbox",{name:"Application Form"}).closest("section")!;
  expect(within(row).getByText("Estimated Completion Date")).toBeTruthy();
  expect(within(row).getByText("No estimated date is confirmed.")).toBeTruthy();
  expect(within(row).getAllByText(/Refresh file list/)).toHaveLength(1);
  expect(within(row).getByText("Confirm the schedule in Matrix Editor, then choose Refresh file list.")).toBeTruthy();
  expect(within(row).queryByText(/Expected value|Application Form needs project data|View lab fields/)).toBeNull();
  await waitFor(() => expect(screen.getByRole("button",{name:"Generate selected files"})).toHaveProperty("disabled",false));
 });
 it("shows only the failed Application Form field and its usable value after a partial batch", async () => {
  const form = {...readyItem("application_form", "Application Form"), target_path:"Submitted Material/Request.docx"};
  const initial = {...preview(), items:[form, preview().items[0]]};
  const completed = operation({
    status:"completed", outcome:"partial", items:[
      {key:form.key, label:form.label, target_path:form.target_path, status:"failed", action:"generate_missing", outcome:null,
        message:"Application Form could not be verified.",
        application_issues:[{field:"Lab Personnel Assigned", reason:"Word has no matching field.", expected_value:"Even Yang",
          next_step:"Restore the personnel field in the original Word request and try again."}]},
      ...generatedFee().items,
    ],
  });
  previewMock.mockResolvedValueOnce(initial).mockResolvedValue({...initial, operation:completed,
    items:[form, {...initial.items[1], status:"exists", default_action:"skip"}]});
  startMock.mockResolvedValue(completed);
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  const row = (await screen.findByRole("checkbox",{name:form.label})).closest("section")!;
  expect(within(row).queryByText("Lab Personnel Assigned")).toBeNull();
  await userEvent.click(screen.getByRole("button",{name:"Generate selected files"}));
  await waitFor(() => expect(screen.getByRole("button",{name:"Refresh file list"})).toHaveProperty("disabled",false));
  expect(within(row).getByText("Failed")).toBeTruthy();
  expect(within(row).getByText("Lab Personnel Assigned")).toBeTruthy();
  expect(within(row).getByText("Word has no matching field.")).toBeTruthy();
  expect(within(row).getByText(/Expected value.*Even Yang/)).toBeTruthy();
  expect(within(row).getByText(/Restore the personnel field/)).toBeTruthy();
  expect(within(row).queryByText(/Application Form could not be verified|Estimated Completion Date|View lab fields/)).toBeNull();
  expect(screen.getByRole("checkbox",{name:"Fee Form",description:/Generated/})).toBeTruthy();
 });
 it.each([
  ["completed", "failed", "The previous Application Form was restored."],
  ["interrupted", "generating", "Recovery is pending because the submitted file changed."],
 ] as const)("shows the submitted file readback during %s recovery", async (status, fileStatus, message) => {
  const form = {...readyItem("application_form", "Application Form"), target_path:"Submitted Material/Request.docx"};
  const failed = operation({status, outcome:status === "completed" ? "partial" : null, items:[{
    key:form.key, label:form.label, target_path:form.target_path, status:fileStatus, action:"overwrite", outcome:null,
    message,
    application_issues:[{field:"Date Lab Received Samples", reason:"The submitted date differs.", next_step:"Review the form."}],
    application_details:{verification_source:"submitted_material",
      section2:[{field:"Date Lab Received Samples", confirmed_value:"2026-12-18", saved_value:"12/16/2026"}]},
  }]});
  render(<ProjectFilesDialog projectId="p1" initialPreview={{...preview(), operation:failed,
    items:[{...form, status:"exists", default_action:"skip"}]}} onClose={vi.fn()}/>);
  expect(await screen.findByText(message)).toBeTruthy();
  expect(screen.getByText("The submitted date differs.")).toBeTruthy();
  await userEvent.click(screen.getByText("Section 2 · Submitted Material verification"));
  expect(screen.getByRole("columnheader", {name:"Read from submitted file"})).toBeTruthy();
  expect(screen.getByText("12/16/2026")).toBeTruthy();
 });
 it("shows the saved Application Form summary and lets the user expand row and field review details", async () => {
  const form = {...readyItem("application_form", "Application Form"), target_path:"Submitted Material/Request.docx"};
  const initial = {...preview(), items:[form]};
  const completed = operation({status:"completed", outcome:"partial", items:[
    {key:form.key, label:form.label, target_path:form.target_path, status:"completed", action:"generate_missing",
      outcome:"generated", message:"Application Form saved with items to review.",
      application_backfill:{updated:7, unchanged:2, needs_review:2},
      application_issues:[
        {section:"Section 1", field:"Tests to Be Performed / Applicable Specifications", row:3,
          reason:"Word has no data row at this position.", next_step:"Review the table in the generated Word file."},
        {section:"Section 2", field:"Estimated Completion Date",
          reason:"No Matrix date is confirmed.", next_step:"Confirm the schedule in Matrix Editor."},
      ]},
  ]});
  previewMock.mockResolvedValueOnce(initial).mockResolvedValue({...initial, operation:completed,
    items:[{...form, status:"exists", default_action:"skip"}]});
  startMock.mockResolvedValue(completed);
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  const row = (await screen.findByRole("checkbox",{name:form.label})).closest("section")!;
  await userEvent.click(screen.getByRole("button",{name:"Generate selected files"}));
  expect(await within(row).findByText("Saved · partial backfill")).toBeTruthy();
  expect(within(row).getByText("7 updated · 2 already matched · 2 to review")).toBeTruthy();
  const details = within(row).getByText("Items to review").closest("details")!;
  expect(details.open).toBe(false);
  await userEvent.click(within(row).getByText("Items to review"));
  expect(details.open).toBe(true);
  expect(within(row).getByText(/Section 1.*Applicable Specifications.*Row 3/)).toBeTruthy();
  expect(within(row).getByText(/Section 2.*Estimated Completion Date/)).toBeTruthy();
  cleanup();

  render(<ProjectFilesDialog projectId="p1" initialPreview={{...initial, operation:completed,
    items:[{...form, status:"exists", default_action:"skip"}]}} onClose={vi.fn()}/>);
  expect(screen.getByText("Saved · partial backfill")).toBeTruthy();
  expect(screen.getByText("7 updated · 2 already matched · 2 to review")).toBeTruthy();
  expect(screen.queryByRole("region", {name:"File generation progress"})).toBeNull();
  expect(startMock).toHaveBeenCalledOnce();
 });
 it("expands persisted field, row and saved Word comparisons after reopening", async () => {
  const form = {...readyItem("application_form", "Application Form"), target_path:"Submitted Material/Request.docx"};
  const completed = operation({status:"completed", outcome:"complete", items:[{
    ...form, status:"completed", action:"replace_with_backup", outcome:"replaced",
    application_backfill:{updated:2, unchanged:1, needs_review:0},
    application_details:{
      updated:[{field:"Date Lab Received Samples"}, {field:"Tests / Specifications", row:3}],
      unchanged:[{field:"Lab Performing the Tests"}], sample_table:"preserved",
      section2:[{field:"Date Lab Received Samples", confirmed_value:"24 Dec 2026", saved_value:"12/24/2026"}],
    },
  }]});
  render(<ProjectFilesDialog projectId="p1" initialPreview={{...preview(), operation:completed,
    items:[{...form, status:"exists", default_action:"skip"}]}} onClose={vi.fn()}/>);
  await userEvent.click(screen.getByText("2 updated"));
  expect(screen.getByText("Tests / Specifications · Row 3").closest("details")?.open).toBe(true);
  await userEvent.click(screen.getByText("1 already matched"));
  expect(screen.getByText("Lab Performing the Tests").closest("details")?.open).toBe(true);
  await userEvent.click(screen.getByText("Section 2 · Saved Word verification"));
  const table = screen.getByRole("table", {name:"Section 2 field comparison"});
  expect(within(table).getByText("24 Dec 2026")).toBeTruthy();
  expect(within(table).getByText("12/24/2026")).toBeTruthy();
  expect(screen.getByText("Test Sample Information · Preserved as supplied")).toBeTruthy();
 });
 it("shows only the successful Application Form result even with a legacy full preview", async () => {
  const form = {...readyItem("application_form", "Application Form"), target_path:"Submitted Material/Request.docx",
    application_fields:{"Lab Test Request Number":"DL-2099-01-001","Lab Personnel Assigned":"Even Yang"}};
  const initial = {...preview(), items:[form]};
  const completed = operation({status:"completed", outcome:"complete", items:[
    {key:form.key, label:form.label, target_path:form.target_path, status:"completed", action:"generate_missing", outcome:"generated",
      message:"File generated and registered."},
  ]});
  previewMock.mockResolvedValueOnce(initial).mockResolvedValue({...initial, operation:completed,
    items:[{...form, status:"exists", default_action:"skip"}]});
  startMock.mockResolvedValue(completed);
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  const row = (await screen.findByRole("checkbox",{name:form.label})).closest("section")!;
  await userEvent.click(screen.getByRole("button",{name:"Generate selected files"}));
  expect(await within(row).findByText("Generated")).toBeTruthy();
  expect(within(row).queryByText(/View lab fields|DL-2099-01-001|Even Yang|File generated and registered/)).toBeNull();
 });
 it("preselects only absent ready files and submits reviewed tokens with no paths", async () => {
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()} />);
  await screen.findByRole("checkbox",{name:"Fee Form"});
  await waitFor(() => expect(screen.getByRole("checkbox",{name:"Fee Form"})).toHaveProperty("checked",true));
  expect(screen.getByRole("checkbox",{name:"Customer Feedback Form"})).toHaveProperty("checked",false);
  expect(screen.getByRole("checkbox",{name:"Test Record"})).toHaveProperty("disabled",true);
  expect(screen.getByText("Confirm the Matrix before generating this file.")).toBeTruthy();
  await userEvent.click(screen.getByRole("button",{name:"Generate selected files"}));
  expect(startMock).toHaveBeenCalledWith("p1", {request_id: expect.any(String), workspace_token:"workspace-facts", items:[
   {key:"fee_form",source_token:"fee-v1",action:"generate_missing"}, {key:"customer_feedback_form",source_token:"feedback-v1",action:"skip"}, {key:"test_record",source_token:null,action:"skip"}]});
  expect(screen.getByText("You can close this dialog. Generation continues in the background.")).toBeTruthy();
 });
 it("requires one batch confirmation before backup replacements and invalidates approval when selection changes", async () => {
  const replaced = operation({status:"completed",outcome:"complete",backup_available:true,items:[
    {key:"customer_feedback_form",label:"Customer Feedback Form",status:"completed",action:"replace_with_backup",
      outcome:"replaced",target_path:"Feedback.docx",backup_path:"History/Feedback.docx",message:null},
  ]});
  startMock.mockResolvedValue(replaced);
  const initial = preview();
  initial.items.push(
    {...readyItem("test_status","Test Status"),status:"exists",default_action:"skip"},
    {...readyItem("application_form","Application Form"),status:"exists",default_action:"skip"},
  );
  previewMock.mockResolvedValueOnce(initial).mockResolvedValue({...initial,operation:replaced});
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()} />);
  const feedback = await screen.findByRole("checkbox",{name:"Customer Feedback Form",description:"Existing file"});
  const testStatus = screen.getByRole("checkbox",{name:"Test Status",description:"Existing file"});
  expect(screen.queryAllByText("Existing file",{exact:true}).filter(element => !element.hidden)).toHaveLength(0);
  expect(screen.queryByText("View lab fields")).toBeNull();
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(feedback).toHaveProperty("checked",false);
  expect(testStatus).toHaveProperty("checked",false);
  await userEvent.click(feedback);
  await userEvent.click(testStatus);
  expect(screen.getByRole("checkbox",{name:"Customer Feedback Form",description:"Back up and replace"})).toBe(feedback);
  expect(screen.getByRole("checkbox",{name:"Test Status",description:"Back up and replace"})).toBe(testStatus);
  await userEvent.dblClick(screen.getByRole("button",{name:"Generate selected files"}));
  const confirmation = screen.getByRole("region",{name:"Confirm replacements"});
  expect(document.activeElement).toBe(confirmation);
  expect(within(confirmation).getByText(/Customer Feedback Form.*Feedback\.docx/)).toBeTruthy();
  expect(within(confirmation).getByText(/Test Status.*Test Status\.xlsx/)).toBeTruthy();
  expect(within(confirmation).getByText("History")).toBeTruthy();
  expect(startMock).not.toHaveBeenCalled();

  await userEvent.click(within(confirmation).getByRole("button",{name:"Back to selection"}));
  const generate = screen.getByRole("button",{name:"Generate selected files"});
  expect(document.activeElement).toBe(generate);
  expect(startMock).not.toHaveBeenCalled();
  await userEvent.click(generate);
  await userEvent.click(testStatus);
  expect(screen.getByRole("checkbox",{name:"Test Status",description:"Existing file"})).toHaveProperty("checked",false);
  expect(screen.queryAllByText("Existing file",{exact:true}).filter(element => !element.hidden)).toHaveLength(0);
  expect(screen.queryByRole("region",{name:"Confirm replacements"})).toBeNull();

  await userEvent.click(generate);
  const updatedConfirmation = screen.getByRole("region",{name:"Confirm replacements"});
  expect(within(updatedConfirmation).queryByText(/Test Status/)).toBeNull();
  expect(startMock).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button",{name:"Confirm backup and generate"}));
  expect(startMock).toHaveBeenCalledOnce();
  expect(startMock.mock.calls[0][1].items).toContainEqual({key:"customer_feedback_form",source_token:"feedback-v1",action:"replace_with_backup"});
  expect(startMock.mock.calls[0][1].items).toContainEqual({key:"test_status",source_token:"test_status-v1",action:"skip"});
  expect(await screen.findByText("1 replaced")).toBeTruthy();
  expect(screen.getByRole("checkbox",{name:"Customer Feedback Form",description:/Replaced with backup/i})).toBeTruthy();
  await userEvent.click(screen.getByRole("button",{name:"Open backup"}));
  expect(openBackupMock).toHaveBeenLastCalledWith("p1",replaced.operation_id);
 });
 it.each([
  ["Back up", "replace_with_backup"],
 ] as const)("asks how to replace the existing Application Form and submits %s explicitly", async (label, action) => {
  const initial = preview();
  initial.items.push({...readyItem("application_form","Application Form"),status:"exists",default_action:"skip"});
  previewMock.mockResolvedValue(initial);
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()} />);
  await userEvent.click(await screen.findByRole("checkbox",{name:"Application Form"}));
  await userEvent.click(screen.getByRole("checkbox",{name:"Customer Feedback Form"}));
  await userEvent.click(screen.getByRole("button",{name:"Generate selected files"}));
  const confirmation = screen.getByRole("region",{name:"Confirm replacements"});
  expect(document.activeElement).toBe(confirmation);
  expect(within(confirmation).getByText("Replace the existing Application Form?")).toBeTruthy();
  expect(screen.queryByRole("button",{name:"Overwrite",exact:true})).toBeNull();
  expect(within(confirmation).getByText(/External edits will not be merged/)).toBeTruthy();
  expect(screen.getByRole("button",{name:"Back up",exact:true})).toBeTruthy();
  expect(startMock).not.toHaveBeenCalled();

  await userEvent.click(screen.getByRole("button",{name:"Cancel",exact:true}));
  const generate = screen.getByRole("button",{name:"Generate selected files"});
  expect(document.activeElement).toBe(generate);
  expect(startMock).not.toHaveBeenCalled();

  await userEvent.click(generate);
  await userEvent.click(screen.getByRole("button",{name:label,exact:true}));
  expect(startMock).toHaveBeenCalledOnce();
  expect(startMock.mock.calls[0][1].items).toContainEqual({key:"application_form",source_token:"application_form-v1",action});
  expect(startMock.mock.calls[0][1].items).toContainEqual({key:"customer_feedback_form",source_token:"feedback-v1",action:"replace_with_backup"});
 });
 it("invalidates file readiness if the latest preview cannot refresh", async () => {
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()} />);
  await screen.findByRole("checkbox",{name:"Fee Form"});
  previewMock.mockRejectedValueOnce(new Error("D:/private/backend traceback"));
  await userEvent.click(screen.getByRole("button",{name:"Refresh file list"}));
  await screen.findByRole("alert");
  expect(screen.getByRole("button",{name:"Generate selected files"})).toHaveProperty("disabled",true);
  expect(screen.queryByText(/D:\/private/)).toBeNull();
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
 it("shows the locked file's recovery instruction once on its row while registration is pending", () => {
  const message = "Close the open Fee Form workbook, then resume.";
  const saved = operation({status:"interrupted",can_resume:true,items:[
    {key:"fee_form",label:"Fee Form",status:"published",action:"generate_missing",outcome:null,
      target_path:"Fee/Fee.xlsx",message},
  ]});
  render(<ProjectFilesDialog projectId="p1" initialPreview={{...preview(),operation:saved}} onClose={vi.fn()}/>);
  expect(screen.getByRole("checkbox",{name:"Fee Form",description:/Close the open Fee Form workbook/})).toBeTruthy();
  expect(screen.getAllByText(message)).toHaveLength(1);
  expect(screen.queryByRole("checkbox",{name:"Fee Form",description:/Generated|Replaced with backup/i})).toBeNull();
  expect(screen.getByRole("button",{name:"Resume saved operation"})).toHaveProperty("disabled",false);
  expect(resumeMock).not.toHaveBeenCalled();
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
  const generate=within(dialog).getByRole("button",{name:"Generate selected files"});
  const closeButton=within(dialog).getByRole("button",{name:"Close"});
  expect(generate).toHaveProperty("disabled",true);
  expect(document.activeElement).toBe(closeButton);
  await userEvent.tab(); expect(document.activeElement).toBe(closeButton);
  await act(async () => {finishPreview(preview());});
  // File rows can appear before the default selection enables generation.
  await waitFor(() => expect(generate).toHaveProperty("disabled",false));
  generate.focus(); expect(document.activeElement).toBe(generate);
  await userEvent.tab(); expect(document.activeElement).toBe(screen.getByRole("checkbox",{name:"Fee Form"}));
  await userEvent.keyboard("{Escape}"); expect(close).toHaveBeenCalledOnce();
 });
 it("keeps focus inside after starting generation so Escape dismisses without another operation", async () => {
  const close=vi.fn(); render(<ProjectFilesDialog projectId="p1" onClose={close}/>);
  const dialog=screen.getByRole("dialog");
  const generate=within(dialog).getByRole("button",{name:"Generate selected files"});
  await waitFor(() => expect(generate).toHaveProperty("disabled",false));
  await userEvent.click(generate); await screen.findByText("Generating files…");
  expect(dialog.contains(document.activeElement)).toBe(true);
  expect(document.activeElement).toBe(within(dialog).getByRole("button",{name:"Close"}));
  await userEvent.keyboard("{Escape}"); expect(close).toHaveBeenCalledOnce();
  expect(startMock).toHaveBeenCalledOnce(); expect(resumeMock).not.toHaveBeenCalled();
 });
 it("hands focus to Close during a deferred refresh and preserves valid focus once ready", async () => {
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  const dialog=screen.getByRole("dialog");
  const generate=within(dialog).getByRole("button",{name:"Generate selected files"});
  await waitFor(() => expect(generate).toHaveProperty("disabled",false));
  let finishPreview!: (value: ProjectFilesPreview) => void;
  previewMock.mockReturnValueOnce(new Promise(resolve => {finishPreview=resolve;}));
  await userEvent.click(within(dialog).getByRole("button",{name:"Refresh file list"}));
  const closeButton=within(dialog).getByRole("button",{name:"Close"});
  expect(document.activeElement).toBe(closeButton);
  expect(closeButton).toHaveProperty("disabled",false);
  await userEvent.tab(); expect(document.activeElement).toBe(closeButton);
  await act(async () => {finishPreview({...preview()});});
  await waitFor(() => expect(generate).toHaveProperty("disabled",false));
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
  await waitFor(() => expect(screen.getByRole("button",{name:"Generate selected files"})).toHaveProperty("disabled",false));
  await userEvent.click(screen.getByRole("button",{name:"Close"}));
  expect(screen.queryByRole("dialog")).toBeNull(); expect(document.activeElement).toBe(trigger);
 });
 it("polls active work to a partial completion and reloads conditions without recovery", async () => {
  const completed=operation({status:"completed",outcome:"partial",backup_available:true,items:[
   {key:"fee_form",label:"Fee Form",status:"completed",action:"replace_with_backup",outcome:"replaced",message:null,target_path:"Fee/Fee.xlsx"},
   {key:"test_record",label:"Test Record",status:"failed",action:"generate_missing",outcome:null,message:"Close the output workbook and try again.",target_path:"Record.xlsx"}
  ]});
  previewMock.mockResolvedValueOnce({...preview(),operation:operation({status:"running"})});
  getMock.mockResolvedValue(completed);
  const refreshed = preview();
  refreshed.items[0] = {...refreshed.items[0],status:"exists",default_action:"skip"};
  refreshed.items[2] = {...refreshed.items[2],status:"ready",default_action:"generate_missing",source_token:"record-v2",message:null};
  previewMock.mockResolvedValue({...refreshed,workspace_token:"fresh-after-batch",operation:completed});
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await screen.findByText("1 replaced · 1 failed",{}, {timeout:3000});
  expect(screen.getByRole("checkbox",{name:"Fee Form",description:/Replaced/i})).toBeTruthy();
  expect(screen.getByRole("checkbox",{name:"Test Record",description:/Failed.*Close the output workbook/i})).toBeTruthy();
  await waitFor(()=>expect(screen.getByRole("button",{name:"Generate selected files"})).toHaveProperty("disabled",false));
  await userEvent.click(screen.getByRole("button",{name:"Open backup"}));
  expect(openBackupMock).toHaveBeenLastCalledWith("p1",completed.operation_id);
  expect(resumeMock).not.toHaveBeenCalled();expect(startMock).not.toHaveBeenCalled();
 });
 it("ignores a late start response after selecting a different project", async () => {
  let finish!:(value:ProjectFileOperation)=>void;
  startMock.mockReturnValueOnce(new Promise(resolve=>{finish=resolve;}));
  const view=render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await waitFor(()=>expect(screen.getByRole("button",{name:"Generate selected files"})).toHaveProperty("disabled",false));
  await userEvent.click(screen.getByRole("button",{name:"Generate selected files"}));
  previewMock.mockResolvedValue({...preview(),project_id:"p2",items:[]});
  view.rerender(<ProjectFilesDialog projectId="p2" onClose={vi.fn()}/>);
  await waitFor(()=>expect(previewMock).toHaveBeenCalledWith("p2"));
  await act(async()=>{finish(operation());});
  expect(screen.queryByRole("region",{name:"File generation progress"})).toBeNull();
  expect(screen.getByRole("button",{name:"Generate selected files"})).toHaveProperty("disabled",true);
 });
 it("requires fresh review after file facts change during replacement confirmation", async () => {
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await userEvent.click(await screen.findByRole("checkbox",{name:"Customer Feedback Form"}));
  await userEvent.click(screen.getByRole("button",{name:"Generate selected files"}));
  previewMock.mockResolvedValue({...preview(),workspace_token:"changed-target",items:preview().items.map(item=>({...item,source_token:item.source_token ? "new-source-fact" : null}))});
  await userEvent.click(screen.getByRole("button",{name:"Refresh file list"}));
  await waitFor(()=>expect(screen.getByRole("checkbox",{name:"Customer Feedback Form"})).toHaveProperty("checked",false));
  expect(screen.queryByRole("button",{name:"Confirm backup and generate"})).toBeNull();expect(startMock).not.toHaveBeenCalled();
 });
 it("does not offer recovery for an operation that cannot resume", async () => {
  previewMock.mockResolvedValue({...preview(),operation:operation({status:"interrupted",can_resume:false})});
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  const button=await screen.findByRole("button",{name:"Resume saved operation"});expect(button).toHaveProperty("disabled",true);
  await userEvent.click(button);expect(resumeMock).not.toHaveBeenCalled();expect(startMock).not.toHaveBeenCalled();
 });

 it("uses a new batch request after reconnecting to a completed failed attempt", async () => {
  const completed=operation({status:"completed",outcome:"partial",items:[{key:"fee_form",label:"Fee Form",status:"failed",action:"generate_missing",outcome:null,message:"Close the workbook and try again.",target_path:"Fee/Fee.xlsx"}]});
  startMock.mockRejectedValueOnce(new Error("Lost acknowledgement"));
  render(<ProjectFilesDialog projectId="p1" onClose={vi.fn()}/>);
  await waitFor(()=>expect(screen.getByRole("button",{name:"Generate selected files"})).toHaveProperty("disabled",false));
  await userEvent.click(screen.getByRole("button",{name:"Generate selected files"}));
  await screen.findByRole("alert");
  const firstRequest=startMock.mock.calls[0][1].request_id;
  previewMock.mockResolvedValue({...preview(),operation:completed});
  await userEvent.click(screen.getByRole("button",{name:"Refresh file list"}));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  await waitFor(()=>expect(screen.getByRole("button",{name:"Generate selected files"})).toHaveProperty("disabled",false));
  await userEvent.click(screen.getByRole("button",{name:"Generate selected files"}));
  expect(startMock.mock.calls[1][1].request_id).not.toBe(firstRequest);
 });

});
