import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ComponentType, ReactElement, ReactNode } from "react";
import type {
  ConfirmedMatrixTestRecordPreview,
  ConfirmedFeeLatestResponse,
  Project,
  ProjectBasicInformationResponse,
  OfficialFolderCheckPreview,
  ProjectPackagePreview,
  PublicDriveUploadPreview,
  ProjectFolderRequiredFormsPreview,
  RequestMaterialPreview,
  ProjectLifecycleResponse,
  ProjectTestPlanDraft,
  ProjectOutputStatusSummary,
  ProjectFilesPreview,
} from "../../api/client";
import { openLocalProjectFolder, openPublicProjectFolder, openClosedProjectFolder,
  previewTemporaryProjectDelete, fetchOfficialWorkspaceRelocationPreview,
  relocateOfficialWorkspace, getProjectFolderGeneration, previewProjectFiles } from "../../api/client";
import { AppShell } from "../../components/layout/AppShell";
import { ProjectWorkbenchLayout } from "./ProjectWorkbenchLayout";
import type { ProjectRuntimeConsoleModel } from "./useProjectRuntimeConsoleModel";

it("labels a transferred LTR as former in the project details", () => {
  const number = "DL-2026-07-009";
  renderWorkbench({ latestLtr: number }, {
    project_no: number,
    display_project_id: "Project 2CD4B0E7",
    former_ltr_numbers: [number],
  });

  expect(screen.getByRole("heading", { name: /^Project 2CD4B0E7/ }).textContent).not.toContain(number);
  expect(screen.getByText(`Former LTR (transferred) — ${number}`)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Matrix", exact: true })).toBeTruthy();
});

function basicDirectory(overrides: Partial<NonNullable<ProjectRuntimeConsoleModel["basicWorkspace"]>> = {}): NonNullable<ProjectRuntimeConsoleModel["basicWorkspace"]> {
 return {projectId:project.project_id, preview:{project_id:project.project_id,status:"ready" as const,directory_available:false,official_project_folder_path:"D:/isolated/basic",target_identity:null,blockers:[],operation_id:null,expected_context:"basic"},result:null,error:null,loading:false,busy:false,directoryAvailable:false,folderPath:"D:/isolated/basic",refresh:vi.fn().mockResolvedValue(undefined),create:vi.fn().mockResolvedValue(undefined),prepareAutomatically:vi.fn().mockResolvedValue(undefined),retryPreparation:vi.fn().mockResolvedValue(undefined),...overrides};
}
it("opens file selection only after a single workbench check returns the file list", async () => {
  let complete!: (value: ProjectFilesPreview) => void;
  const check = vi.mocked(previewProjectFiles);
  check.mockReturnValueOnce(new Promise(resolve => { complete = resolve; }));
  renderWorkbench({basicWorkspace: basicDirectory({directoryAvailable: true})}, {}, {}, AppShellWrapper);
  const header = within(screen.getByLabelText("Page actions"));
  const trigger = header.getByRole("button", {name: "Create Files"});
  const report = header.getByRole("button", {name: "Report"});
  expect(trigger.nextElementSibling).toBe(report);
  expect(screen.getAllByRole("button", {name: "Create Files"})).toEqual([trigger]);
  await userEvent.dblClick(trigger);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(await screen.findByRole("button", {name: "Checking…"})).toHaveProperty("disabled", true);
  await act(async () => complete({project_id: project.project_id, workspace_token: "isolated",
    status: "ready", blockers: [], warnings: [], operation: null, items: [{
      key: "fee_form", label: "Fee Form", target_path: "Fee.xlsx", status: "ready",
      default_action: "generate_missing", source_token: "fee", message: null, warnings: []
    }]}));
  const dialog = screen.getByRole("dialog", {name: "Generate project files"});
  expect(within(dialog).getByRole("checkbox", {name: "Fee Form"})).toHaveProperty("checked", true);
  expect(check).toHaveBeenCalledTimes(1);
  await userEvent.keyboard("{Escape}");
  expect(document.activeElement).toBe(trigger);
});

it("creates a basic folder without confirmed Matrix, Fee, Basic Information or Office templates", async () => {
 const basic = basicDirectory(); const legacy = vi.fn();
 renderWorkbench({basicWorkspace:basic,confirmedFeeLatest:null,basicInformation:null,officialWorkspacePreview:{...folderReview().preview.workspace_preview,status:"blocked",blockers:["Office template missing"]},onUpdateOfficialWorkspace:legacy});
 const button = getProjectFolderCommandButton(); expect(button.disabled).toBe(false);
 await userEvent.click(button); expect(basic.create).toHaveBeenCalledTimes(1); expect(legacy).not.toHaveBeenCalled();
 expect(screen.queryByText("Office template missing")).toBeNull();
});

it("resolves an unavailable registered folder from the header and leaves cancellation read-only", async () => {
  const basic = basicDirectory();
  basic.preview = {
    ...basic.preview!, status: "blocked", resolution_required: true,
    registered_folder_path: "D:/Retired/DL-001/Connector", resolution_operation_id: null,
    blockers: ["Registered project workspace parent must be an existing folder: D:/Retired"],
  };
  renderWorkbench({basicWorkspace: basic});
  expect(screen.queryByText("D:/Retired/DL-001/Connector")).toBeNull();
  expect(screen.queryByRole("button", {name: "Create folder"})).toBeNull();
  const shortcut = screen.getByRole("button", {name: "Project folder unavailable"});
  expect(shortcut.textContent).toBe("Folder");
  expect(shortcut.title).toContain("Project folder unavailable");
  await userEvent.click(shortcut);
  const folderStatus = within(screen.getByRole("dialog", {name: "Project folder unavailable"}));
  expect(folderStatus.getByText("D:/Retired/DL-001/Connector")).toBeTruthy();
  await userEvent.click(folderStatus.getByRole("button", {name: "Recheck"}));
  expect(basic.refresh).toHaveBeenCalled();
  await userEvent.click(folderStatus.getByRole("button", {name: /Resolve folder/}));
  const dialog = within(screen.getByRole("dialog", {name: "Resolve project folder"}));
  expect(dialog.getByRole("radio", {name: "Link existing project folder"})).toBeTruthy();
  expect(dialog.getByRole("radio", {name: "Create a new working folder"})).toBeTruthy();
  await userEvent.click(dialog.getByRole("button", {name: "Cancel"}));
  expect(basic.create).not.toHaveBeenCalled();
});
it("opens a prepared folder using its existing shortcut and does not offer creation again", async () => {
  const basic = basicDirectory({directoryAvailable:true});
  const open = vi.fn();
  renderWorkbench({basicWorkspace:basic,onOpenLocalProjectFolder:open});
  expect(screen.queryByRole("button", {name:"Create folder"})).toBeNull();
  expect(screen.queryByText("Review request materials")).toBeNull();
  expect(screen.queryByRole("button", {name:"Retry archiving materials"})).toBeNull();
  expect(screen.getByRole("button", {name:"Create Files"})).toHaveProperty("disabled",false);
  await userEvent.click(screen.getByRole("button", {name:"Open project folder",exact:true}));
  expect(open).toHaveBeenCalledOnce();
  expect(basic.create).not.toHaveBeenCalled();
});

it("dispatches eligible first preparation and shows progress while the folder is pending", async () => {
  const basic = basicDirectory();
  basic.preview = {...basic.preview!, auto_prepare: true};
  renderWorkbench({basicWorkspace:basic});
  await waitFor(() => expect(basic.prepareAutomatically).toHaveBeenCalled());
  expect(screen.getByText("Preparing project folder…")).toBeTruthy();
  expect(screen.queryByRole("button", {name:"Create folder"})).toBeNull();
  expect(screen.getByRole("button", {name:"Create Files"})).toHaveProperty("disabled",true);
});

it("does not prepare a folder until this project's lifecycle is verified", () => {
  const basic = basicDirectory();
  basic.preview = {...basic.preview!, auto_prepare: true};
  renderWorkbench({basicWorkspace: basic, lifecycle: null, lifecycleError: "Cannot verify lifecycle"});
  expect(screen.getByRole("alert").textContent).toContain("Project status unavailable");
  expect(screen.queryByRole("button", {name: "Matrix"})).toBeNull();
  expect(basic.prepareAutomatically).not.toHaveBeenCalled();
  expect(getProjectFolderCommandButton()).toHaveProperty("disabled", true);
});

it("lets an operator retry a blocked initial preparation", async () => {
  const basic = basicDirectory();
  basic.preview = {...basic.preview!, auto_prepare: true, status:"blocked", blockers:["Save location is not writable"]};
  renderWorkbench({basicWorkspace:basic});
  expect(screen.getByRole("alert").textContent).toContain("Save location is not writable");
  expect(basic.prepareAutomatically).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", {name:"Retry folder preparation"}));
  expect(basic.retryPreparation).toHaveBeenCalledOnce();
});

it("offers a fresh folder check after the initial preview fails", async () => {
  const basic = basicDirectory({preview: null, error: "Could not check the project folder."});
  renderWorkbench({basicWorkspace:basic});
  expect(screen.getByRole("alert").textContent).toContain("Could not check the project folder.");
  await userEvent.click(screen.getByRole("button", {name:"Retry folder preparation"}));
  expect(basic.retryPreparation).toHaveBeenCalledOnce();
  expect(basic.create).not.toHaveBeenCalled();
});

it("keeps the folder openable during recovery but enables file generation only when preparation finishes", async () => {
  const basic = basicDirectory({directoryAvailable:true});
  basic.preview = {...basic.preview!, directory_available:true, status:"recovery_required", operation_id:"saved", blockers:["A basic project folder operation needs recovery."]};
  const open = vi.fn();
  const callbacks = {
    onBack: vi.fn(), onOpenMatrixEditor: vi.fn(), onOpenFeeEvaluation: vi.fn(),
    onOpenBasicInformation: vi.fn(), onOpenReportWorkspace: vi.fn(), onOpenSettings: vi.fn(),
  };
  const view = render(<ProjectWorkbenchLayout {...callbacks} project={project}
    runtimeModel={buildRuntimeModel({basicWorkspace:basic,onOpenLocalProjectFolder:open})} />);
  expect(basic.prepareAutomatically).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", {name:"Open project folder",exact:true}));
  expect(open).toHaveBeenCalledOnce();
  const generate = screen.getByRole("button", {name:"Create Files"});
  expect(generate).toHaveProperty("disabled",true);
  expect(generate.getAttribute("title")).toContain("Resume folder preparation");
  const resume = screen.getByRole("button", {name:"Resume folder preparation"});
  expect(resume).toHaveProperty("disabled",false);
  await userEvent.click(resume);
  expect(basic.create).toHaveBeenCalledOnce();

  const prepared = {...basic, preview:{...basic.preview!, status:"available" as const, blockers:[], operation_id:null}};
  view.rerender(<ProjectWorkbenchLayout {...callbacks} project={project}
    runtimeModel={buildRuntimeModel({basicWorkspace:prepared,onOpenLocalProjectFolder:open})} />);
  expect(screen.queryByRole("button", {name:"Resume folder preparation"})).toBeNull();
  expect(screen.getByRole("button", {name:"Create Files"})).toHaveProperty("disabled",false);
});
it("requires explicit review before linking an unknown existing local folder", async () => {
 const basic=basicDirectory(); basic.preview={...basic.preview!,auto_prepare:true,status:"review_required"};
 renderWorkbench({basicWorkspace:basic});
 expect(basic.prepareAutomatically).not.toHaveBeenCalled();
 await userEvent.click(screen.getByRole("button", {name:"Review existing folder"}));
 expect(basic.create).not.toHaveBeenCalled(); const dialog=screen.getByRole("dialog",{name:"Use existing project folder"});
 expect(within(dialog).getByText("D:/isolated/basic")).toBeTruthy();
 await userEvent.click(within(dialog).getByRole("button",{name:"Use this folder"})); expect(basic.create).toHaveBeenCalledWith(true);
});

it("shows actual completed legacy operation issues while the basic directory remains available", () => {
  renderWorkbench({basicWorkspace:basicDirectory({directoryAvailable:true}),legacyWorkspaceCompletion:{operationId:"old-operation",issues:[{key:"ir",label:"IR&DWV blank record",message:"Record template is missing."}],error:null}});
  const alert=screen.getByRole("alert");expect(alert.textContent).toContain("IR&DWV blank record");expect(alert.textContent).toContain("Record template is missing.");
  expect(screen.queryByRole("button",{name:"Create folder"})).toBeNull();expect(screen.queryByRole("button",{name:"Resume folder operation"})).toBeNull();expect(screen.getByRole("button",{name:"Create Files"})).toHaveProperty("disabled",false);
});
it("retains the legacy completion refresh failure and keeps file generation available", () => {
  const error="Generation completed, but the displayed folder status could not refresh. Refresh this page to reconnect.";
  renderWorkbench({basicWorkspace:basicDirectory({directoryAvailable:true}),legacyWorkspaceCompletion:{operationId:"old-operation",issues:[],error}});
  expect(screen.getByRole("alert").textContent).toContain(error);
  expect(screen.getByRole("button", {name:"Create Files"})).toHaveProperty("disabled", false);
  expect(screen.queryByRole("button", {name:"Backup and Rebuild"})).toBeNull();
});
it("places the four folder actions in the bottom bar and opens operation details in one dialog", async () => {
  const context = buildRuntimeModel({}).publicFolderWorkflowContext!;
  const preview = vi.fn();
  renderWorkbench({
    activeMatrixPreview: confirmedMatrixPreview,
    basicWorkspace: basicDirectory({directoryAvailable: true}),
    publicFolderWorkflowContext: context,
    onPreviewPublicFolderWorkflowOperation: preview,
  });
  const dock = screen.getByRole("region", {name: "Project lifecycle"});
  const actionGroup = within(dock).getByRole("group", {name: "Folder Actions"});
  const actions = within(actionGroup);
  expect(within(dock).getAllByRole("button")[0].textContent).toBe("Close project");
  expect(within(screen.getByRole("region", {name: "Matrix", exact: true})).queryByRole("group", {name: "Folder Actions"})).toBeNull();
  const labels = ["Sync to Open", "Move to Closed", "Backup Closed", "Encrypt Files"];
  expect(actions.getAllByRole("button")).toEqual(
    [labels[0], "Open public folder", labels[1], "Open Closed Folder", ...labels.slice(2)]
      .map(name => actions.getByRole("button", {name})),
  );
  expect(actions.getByRole("button", {name: labels[0]}).title).toContain(context.public_open_path);
  expect(actions.getByRole("button", {name: labels[1]}).title).toContain(context.public_closed_path);
  expect(actions.getByRole("button", {name: labels[2]}).title).toContain(context.public_closed_path);
  expect(actions.getByRole("button", {name: labels[3]}).title).toContain(context.local_official_folder_path);
  expect(actionGroup.textContent).not.toContain(context.public_open_path);
  const user = userEvent.setup();
  for (const [index, operation] of ["sync", "submit", "pull"].entries()) {
    await user.click(actions.getByRole("button", {name: labels[index]}));
    expect(preview).toHaveBeenNthCalledWith(index + 1, operation);
    const dialog = within(screen.getByRole("dialog", {name: labels[index]}));
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    await user.click(dialog.getByRole("button", {name: "Close"}));
    expect(screen.queryByRole("dialog")).toBeNull();
  }
  expect(openPublicProjectFolder).not.toHaveBeenCalled();
  expect(openClosedProjectFolder).not.toHaveBeenCalled();
});

it("opens only the Open directory from the sync shortcut", async () => {
  const context = {...buildRuntimeModel({}).publicFolderWorkflowContext!, public_open_folder_available: true};
  const preview = vi.fn();
  vi.mocked(openPublicProjectFolder).mockResolvedValueOnce({
    project_id: context.project_id, status: "opened", message: "Project folder opened.",
    local_official_folder_path: null,
  });
  renderWorkbench({publicFolderWorkflowContext: context, onPreviewPublicFolderWorkflowOperation: preview});

  const shortcut = screen.getByRole("button", {name: "Open public folder"});
  expect(shortcut.title).toContain(context.public_open_path);
  await userEvent.setup().click(shortcut);

  expect(openPublicProjectFolder).toHaveBeenCalledExactlyOnceWith(context.project_id);
  expect(openClosedProjectFolder).not.toHaveBeenCalled();
  expect(preview).not.toHaveBeenCalled();
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("leaves the Open shortcut visible but disabled when the folder has not been created", async () => {
  const context = {...buildRuntimeModel({}).publicFolderWorkflowContext!, public_open_folder_available: false};
  renderWorkbench({publicFolderWorkflowContext: context});
  const shortcut = screen.getByRole("button", {name: "Open public folder"});
  expect(shortcut).toHaveProperty("disabled", true);
  expect(shortcut.title).toContain("The public Open folder does not exist or is unavailable.");
  await userEvent.setup().click(shortcut);
  expect(openPublicProjectFolder).not.toHaveBeenCalled();
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("shows the public folder open failure and path in a dismissible dialog", async () => {
  const context = {...buildRuntimeModel({}).publicFolderWorkflowContext!, public_open_folder_available: true};
  const preview = vi.fn();
  vi.mocked(openPublicProjectFolder).mockResolvedValueOnce({
    project_id: context.project_id, status: "blocked", message: "The network path could not be reached.",
    local_official_folder_path: null,
  });
  renderWorkbench({publicFolderWorkflowContext: context, onPreviewPublicFolderWorkflowOperation: preview});
  const user = userEvent.setup();
  const shortcut = screen.getByRole("button", {name: "Open public folder"});
  await user.click(shortcut);

  const dialog = within(await screen.findByRole("dialog", {name: "Could not open public folder"}));
  expect(dialog.getByRole("alert").textContent).toBe("The network path could not be reached.");
  expect(dialog.getByText(context.public_open_path!)).toBeTruthy();
  expect(preview).not.toHaveBeenCalled();
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(shortcut);
});

it("disables sync and approval after submission while keeping the Closed shortcut usable", async () => {
  const context = buildRuntimeModel({}).publicFolderWorkflowContext!;
  const preview = vi.fn();
  const confirm = vi.fn();
  const callbacks = {
    onBack: vi.fn(), onOpenMatrixEditor: vi.fn(), onOpenFeeEvaluation: vi.fn(),
    onOpenBasicInformation: vi.fn(), onOpenReportWorkspace: vi.fn(), onOpenSettings: vi.fn(),
  };
  const layout = (submitted: boolean) => (
    <ProjectWorkbenchLayout {...callbacks} project={project}
      runtimeModel={buildRuntimeModel({
        publicFolderWorkflowContext: {
          ...context, sync_locked: submitted, public_open_folder_available: !submitted,
          public_closed_folder_available: submitted,
        },
        onPreviewPublicFolderWorkflowOperation: preview,
        onConfirmPublicFolderWorkflowOperation: confirm,
      })} />
  );
  const view = render(layout(false));
  const label = "Open Closed Folder";
  const beforeSubmit = screen.getByRole("button", {name: label});
  expect(beforeSubmit).toHaveProperty("disabled", true);
  expect(beforeSubmit.title).toContain("You can open Closed after submitting for approval.");
  const openBeforeSubmit = screen.getByRole("button", {name: "Open public folder"});
  expect(openBeforeSubmit).toHaveProperty("disabled", false);
  const sync = screen.getByRole("button", {name: "Sync to Open"});
  const submit = screen.getByRole("button", {name: "Move to Closed"});
  expect(sync).toHaveProperty("disabled", false);
  expect(submit).toHaveProperty("disabled", false);
  const user = userEvent.setup();
  await user.click(beforeSubmit);
  expect(openClosedProjectFolder).not.toHaveBeenCalled();

  vi.mocked(openClosedProjectFolder).mockResolvedValueOnce({
    project_id: context.project_id, status: "opened", message: "Project folder opened.",
    local_official_folder_path: null,
  });
  view.rerender(layout(true));

  for (const button of [sync, submit]) {
    expect(button).toHaveProperty("disabled", true);
    expect(button.title).toContain("Already submitted");
    expect(button.parentElement?.title).toContain("Already submitted");
    button.click();
  }
  expect(screen.getByRole("button", {name: "Backup Closed"})).toHaveProperty("disabled", false);
  const shortcut = screen.getByRole("button", {name: label});
  expect(submit.nextElementSibling).toBe(shortcut);
  expect(shortcut).toHaveProperty("disabled", false);
  expect(shortcut.title).toContain(context.public_closed_path);
  const openAfterSubmit = screen.getByRole("button", {name: "Open public folder"});
  expect(openAfterSubmit).toHaveProperty("disabled", true);
  expect(openAfterSubmit.title).toContain("The public Open folder does not exist or is unavailable.");
  await user.click(openAfterSubmit);
  await user.click(shortcut);

  expect(openClosedProjectFolder).toHaveBeenCalledExactlyOnceWith(context.project_id);
  expect(openPublicProjectFolder).not.toHaveBeenCalled();
  expect(preview).not.toHaveBeenCalled();
  expect(confirm).not.toHaveBeenCalled();
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("shows the Closed path and the reason when the approval folder cannot be opened", async () => {
  const context = {...buildRuntimeModel({}).publicFolderWorkflowContext!, sync_locked: true};
  const error = "Approved project folder is not available yet.";
  vi.mocked(openClosedProjectFolder).mockResolvedValueOnce({
    project_id: context.project_id, status: "blocked", message: error,
    local_official_folder_path: null,
  });
  renderWorkbench({publicFolderWorkflowContext: context});
  const user = userEvent.setup();
  const shortcut = screen.getByRole("button", {name: "Open Closed Folder"});
  await user.click(shortcut);

  const dialog = within(await screen.findByRole("dialog", {name: "Could not open public folder"}));
  expect(dialog.getByRole("alert").textContent).toBe(error);
  expect(dialog.getByText(context.public_closed_path!)).toBeTruthy();
  await user.click(dialog.getByRole("button", {name: "Close"}));
  expect(screen.queryByRole("dialog")).toBeNull();
  await waitFor(() => expect(document.activeElement).toBe(shortcut));
});

it("opens confirmation in a dialog and cancels the prepared operation without executing", async () => {
  const onCancel = vi.fn();
  const onConfirm = vi.fn();
  const message = "The approved folder is unavailable.";
  renderWorkbench({
    publicFolderWorkflowConfirmingOperation: "pull",
    publicFolderWorkflowFeedbackOperation: "pull",
    publicFolderWorkflowError: message,
    onCancelPublicFolderWorkflowOperation: onCancel,
    onConfirmPublicFolderWorkflowOperation: onConfirm,
  });
  expect(screen.queryByText(message)).toBeNull();
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", {name: "Backup Closed"}));
  const dialog = within(screen.getByRole("dialog", {name: "Backup Closed"}));
  expect(dialog.getByRole("alert").textContent).toBe(message);
  await user.click(dialog.getByRole("button", {name: "Cancel"}));
  expect(onCancel).toHaveBeenCalledExactlyOnceWith("pull");
  expect(onConfirm).not.toHaveBeenCalled();
  expect(screen.queryByText(message)).toBeNull();
});

it("keeps old completed generation issues separate from basic folder availability", () => {
 renderWorkbench({basicWorkspace:basicDirectory({directoryAvailable:true}),officialWorkspaceIssues:[{key:"ir",label:"IR",message:"Old template failure"}]});
 expect(screen.queryByText("Old template failure")).toBeNull();
 expect(screen.getByRole("button", {name:"Create Files"})).toHaveProperty("disabled", false);
});
it("shows archive issues and the next step in the usable project folder row", () => {
  const basic = basicDirectory({directoryAvailable:true, result:{
    operation_id:"basic", status:"completed", directory_available:true,
    official_project_folder_path:"D:/isolated/basic", issues:["Attachment could not be read"], message:null,
  }});
  renderWorkbench({basicWorkspace:basic});
  const row = within(screen.getByRole("heading", {name:"Project folder"}).closest("article")!);
  expect(row.getByRole("status").textContent).toContain("Attachment could not be read");
  expect(row.getByText("Open the project folder to review the files. After fixing the issue, retry archiving.")).toBeTruthy();
  expect(row.getByRole("button", {name:"Retry archiving materials"})).toHaveProperty("disabled",false);
  expect(screen.queryByText(/some materials could not be archived/)).toBeNull();
  expect(screen.getByRole("button", {name:"Create Files"})).toHaveProperty("disabled",false);
});

it("keeps archive issues visible for a read-only folder without offering a write", () => {
  const basic = basicDirectory({directoryAvailable:true});
  basic.preview = {...basic.preview!, status:"available", directory_available:true, material_issues:["Attachment needs review"]};
  renderWorkbench({basicWorkspace:basic,lifecycle:lifecycleResponse({registry_state:"history",readonly:true,allowed_actions:[]})});
  const row = within(screen.getByRole("heading", {name:"Project folder"}).closest("article")!);
  expect(row.getByRole("status").textContent).toContain("Attachment needs review");
  expect(row.queryByText("Open the project folder to review the files. After fixing the issue, retry archiving.")).toBeNull();
  expect(screen.queryByRole("button", {name:"Retry archiving materials"})).toBeNull();
});

vi.mock("./ProjectFolderCreationPanel", () => ({
  ProjectFolderCreationPanel: () => <section>Folder setup panel</section>,
}));

vi.mock('../../api/temporaryProjectRegistration', () => ({
  prepareTemporaryRegistration: vi.fn(() => new Promise(() => {})),
  previewTemporaryRegistration: vi.fn(), commitTemporaryRegistration: vi.fn(),
}));

vi.mock("./ProjectSection2SyncPanel", () => ({
  ProjectSection2SyncPanel: () => <section>Section 2 dates panel</section>,
}));

vi.mock("./ProjectPackagePreviewPanel", () => ({
  ProjectPackagePreviewPanel: () => <section>Project package panel</section>,
}));

vi.mock("./ProjectWorkbenchMatrixProjectionPanel", () => ({
  ProjectWorkbenchMatrixProjectionPanel: () => <section>Matrix projection panel</section>,
}));

vi.mock("./FeeEvaluationStatusSummary", () => ({
  FeeEvaluationStatusSummary: () => <section>Fee summary panel</section>,
}));

vi.mock("./TestReportDraftButton", () => ({
  TestReportDraftButton: ({ onOpen }: { onOpen: () => void }) => (
    <button onClick={onOpen} type="button">Report</button>
  ),
}));

vi.mock("../../api/client", () => ({
  previewProjectFiles: vi.fn(),
  openLocalProjectFolder: vi.fn().mockResolvedValue({status: "opened"}),
  openPublicProjectFolder: vi.fn().mockResolvedValue({status: "opened"}),
  openClosedProjectFolder: vi.fn().mockResolvedValue({status: "opened"}),
  previewTemporaryProjectDelete: vi.fn(() => new Promise(() => {})),
  fetchOfficialWorkspaceRelocationPreview: vi.fn().mockResolvedValue({ status: "not_needed" }),
  relocateOfficialWorkspace: vi.fn().mockResolvedValue({ workspace_id: "updated" }),
  getProjectFolderGeneration: vi.fn().mockResolvedValue(null),
  deleteTemporaryProject: vi.fn().mockResolvedValue({
    project_id: "2cd4b0e7ff6f4df99448c9ffdd78629f",
    deleted: true,
    deleted_temporary_context: true,
  }),
  stopProject: vi.fn().mockResolvedValue({
    project_id: "2cd4b0e7ff6f4df99448c9ffdd78629f",
    previous_status: "draft",
    status: "cancelled",
    status_label: "Stopped",
    reason: "Project will not continue.",
    audit_recorded: true,
  }),
}));

function getProjectFolderCommandButton(): HTMLButtonElement {
  const folderActions = screen.getByRole("region", {name: "Project folder setup"});
  return within(folderActions).getByRole("button", {
    name: /^(Create folder|Open folder|Link existing folder|Review folder)$/,
  }) as HTMLButtonElement;
}

beforeEach(() => {
  vi.mocked(openLocalProjectFolder).mockClear();
  vi.mocked(openPublicProjectFolder).mockClear();
  vi.mocked(openClosedProjectFolder).mockClear();
  vi.mocked(fetchOfficialWorkspaceRelocationPreview).mockReset().mockResolvedValue({
    status: "not_needed", current_path: null, suggested_path: null, candidate_path: null,
    blockers: [], warnings: [], expected_context: null, actions: [],
  });
  vi.mocked(relocateOfficialWorkspace).mockReset().mockResolvedValue({ workspace_id: "updated" } as never);
  vi.mocked(getProjectFolderGeneration).mockReset().mockResolvedValue(null);
});

describe("ProjectWorkbenchLayout lifecycle modes", () => {
  it('closes the registration dialog when navigation selects a different project', async () => {
    const view = renderWorkbench({ latestLtr: null }, { project_no: null });
    await userEvent.setup().click(screen.getByRole('button', { name: 'Apply LTR Number' }));
    expect(screen.getByRole('dialog', { name: 'Apply LTR Number' })).toBeTruthy();
    const other = { ...project, project_id: 'different-project', project_no: null };
    view.rerender(<ProjectWorkbenchLayout project={other} runtimeModel={buildRuntimeModel({ latestLtr: null }, other)}
      onBack={vi.fn()} onOpenMatrixEditor={vi.fn()} onOpenFeeEvaluation={vi.fn()}
      onOpenBasicInformation={vi.fn()} onOpenReportWorkspace={vi.fn()} onOpenSettings={vi.fn()} />);
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Apply LTR Number' })).toBeNull());
  });
  it("offers LTR registration only on an active temporary project", () => {
    const temporary = renderWorkbench({ latestLtr: null }, { project_no: null });
    expect(screen.getByRole('button', { name: 'Apply LTR Number' })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "LTR" })).toBeNull();
    temporary.unmount();
    const formal = renderWorkbench({ latestLtr: 'DL-2026-11-001' });
    expect(screen.queryByRole('button', { name: 'Apply LTR Number' })).toBeNull();
    formal.unmount();
    renderWorkbench({ latestLtr: null, lifecycle: lifecycleResponse({ lifecycle_state: 'closed' }) }, { project_no: null, status: 'closed' });
    expect(screen.queryByRole('button', { name: 'Apply LTR Number' })).toBeNull();
  });
  it.each([false, true])("keeps imported projects empty without fictitious steps (empty saved draft: %s)", async hasEmptyDraft => {
    const onOpenMatrixEditor = vi.fn();
    renderWorkbench({ matrixDraft: hasEmptyDraft ? testPlanDraft : null }, { library_member_id: "imported-member" }, { onOpenMatrixEditor });
    expect(screen.getByLabelText("No active Matrix workspace")).toBeTruthy();
    expect(screen.getByText("No confirmed Matrix")).toBeTruthy();
    expect(screen.queryByText("Draft preview")).toBeNull();
    expect(screen.getByText("Starter example (unsaved)").closest("details")?.open).toBe(false);
    await userEvent.setup().click(screen.getByText("Starter example (unsaved)"));
    const example = within(screen.getByRole("region", { name: "Starter Matrix example" }));
    expect(example.getByText("Visual Examination")).toBeTruthy();
    expect(example.getByText("EIA-364-18B")).toBeTruthy();
    expect(example.queryByRole("button")).toBeNull();
    await userEvent.setup().click(screen.getByRole("button", { name: "Matrix", exact: true }));
    expect(onOpenMatrixEditor).toHaveBeenCalledOnce();
  });

  it("keeps actual imported draft steps visible for review", () => {
    renderWorkbench({ matrixDraft: noMatrixPreviewDraft }, { library_member_id: "imported-member" });
    expect(screen.getByText("Visual Examination")).toBeTruthy();
    expect(screen.getByText("Draft preview")).toBeTruthy();
    expect(screen.queryByText("No confirmed Matrix")).toBeNull();
  });

  it.each([false, true])("keeps Workbench actions visible without a hide/show toggle (shell: %s)", async (withShell) => {
    await act(async () => { renderWorkbench({ activeMatrixPreview: confirmedMatrixPreview }, {}, {}, withShell ? AppShellWrapper : undefined); });
    expect(screen.queryByRole("complementary", { name: "Step workspace" })).toBeNull();
    expect(screen.queryByText("Step Actions")).toBeNull();
    expect(screen.getByLabelText("Folder Actions")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Hide Actions" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Show Actions" })).toBeNull();
    expect(screen.getByText("Matrix projection panel")).toBeTruthy();
  });

  it("keeps an existing Matrix in the unified workspace before LTR identity arrives", () => {
    renderWorkbench({
      latestLtr: null,
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
    });

    expect(screen.queryByRole("region", { name: "Temporary planning" })).toBeNull();
    expect(screen.queryByText("Shape the request before formal registration")).toBeNull();
    expect(screen.getByLabelText("Project Workbench actions")).toBeTruthy();
    expect(screen.getByText("Matrix projection panel")).toBeTruthy();
    expect(getProjectFolderCommandButton()).toHaveProperty("disabled", true);
  });

  it("labels the topbar back button as the Projects overview navigation", async () => {
    const user = userEvent.setup();
    const onBack = vi.fn();
    renderWorkbench({}, undefined, { onBack });

    const backButton = screen.getByRole("button", { name: "Back to projects" });
    expect(backButton.getAttribute("title")).toBe("Back to Projects");
    expect(screen.queryByText("Project Workbench")).toBeNull();

    await user.click(backButton);
    expect(onBack).toHaveBeenCalledTimes(1);
  });

  it("shows temporary projects in the unified no-Matrix Workbench shell", async () => {
    const user = userEvent.setup();
    const onOpenFeeEvaluation = vi.fn();
    const onOpenMatrixEditor = vi.fn();
    renderWorkbench({
      latestLtr: null,
      matrixAuthorityDraft: null,
      packagePreview: null,
    }, undefined, { onOpenFeeEvaluation, onOpenMatrixEditor });

    const actionBar = screen.getByLabelText("Project Workbench actions");
    expect(actionBar.textContent).toMatch(
      /Matrix\s*Fee\s*Project Info\s*Create Files\s*Report/
    );
    expect(screen.getByRole("button", { name: "Matrix" })).toHaveProperty(
      "disabled",
      false
    );
    expect(screen.getByRole("button", { name: "Fee" })).toHaveProperty(
      "disabled",
      true
    );
    expect(actionBar.textContent).not.toContain("Create project folder");
    expect(getProjectFolderCommandButton()).toHaveProperty("disabled", true);
    expect(screen.getByRole("region", { name: "No active Matrix workspace" })).toBeTruthy();
    expect(screen.getByText("No confirmed Matrix")).toBeTruthy();
    expect(screen.queryByText(/Open Matrix Editor to prepare the authority map/)).toBeNull();
    expect(screen.queryByText("Temporary Planning")).toBeNull();
    expect(screen.queryByText(/This project has no registered LTR Number yet/)).toBeNull();
    expect(screen.queryByText("Project lifecycle")).toBeNull();
    expect(screen.getByRole("button", { name: "Close project" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Delete temporary project" })).toBeNull();
    expect(onOpenFeeEvaluation).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Matrix" }));
    expect(onOpenMatrixEditor).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Folder setup panel")).toBeNull();
    expect(screen.queryByText("Section 2 dates panel")).toBeNull();
    expect(screen.queryByText("Project package panel")).toBeNull();
    expect(screen.queryByText("Matrix projection panel")).toBeNull();
    expect(screen.queryByLabelText("Step workspace")).toBeNull();
    expect(screen.getByLabelText("Folder Actions")).toBeTruthy();
  });

  it("previews draft details on demand without opening results", async () => {
    const user = userEvent.setup();
    const onOpenReportWorkspace = vi.fn();
    renderWorkbench({ matrixDraft: noMatrixInteractiveDraft }, {}, { onOpenReportWorkspace });

    expect(screen.queryByLabelText("Step workspace")).toBeNull();
    const token = screen.getByRole("button", { name: /Group 1 .*Step 2 .*Contact Resistance/ });
    expect(token.getAttribute("aria-expanded")).toBe("false");
    await user.click(token);
    const detail = within(screen.getByLabelText("Draft step details"));
    expect(detail.getByText("EIA-364-23")).toBeTruthy();
    expect(detail.getByText("100 mOhm max")).toBeTruthy();
    expect(detail.getByText("Low level signal")).toBeTruthy();
    expect(token.getAttribute("aria-expanded")).toBe("true");
    await user.keyboard("{Escape}");
    expect(screen.queryByLabelText("Draft step details")).toBeNull();
    expect(onOpenReportWorkspace).not.toHaveBeenCalled();
  });

  it("keeps repeated and suffixed draft steps for the same test and group", () => {
    const draft = structuredClone(noMatrixPreviewDraft);
    const steps = draft.payload.groups![0].steps!;
    steps.push({ ...steps[0], raw_token: "1(a)" });
    renderWorkbench({ matrixDraft: draft });
    expect(screen.getByRole("button", { name: /Step 1 · Visual Examination/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Step 1\(a\) · Visual Examination/ })).toBeTruthy();
  });

  it("previews the current Matrix Editor draft and labels the step overrides separately", async () => {
    const onOpenReportWorkspace = vi.fn();
    renderWorkbench({
      matrixEditorDraft: {
        groups: [{ draft_group_id: "d1", group_key: "g1", group_label: "Aa", group_order: 1, is_selected: true }],
        rows: [{ draft_row_id: "r2", row_order: 1, test_item: "Mis-mating", is_sample_row: false, requirement: "Row criterion" }],
        cells: [{ draft_group_id: "d1", draft_row_id: "r2", cell_value: "2" }],
        step_text_overrides: [{ draft_group_id: "d1", draft_row_id: "r2", step_sequence: 2, step_suffix_note: "",
          description: "Verify orientation", requirement: "Do not engage" }],
      },
    }, {}, { onOpenReportWorkspace });
    expect(screen.getByText("Draft preview")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Fee" })).toHaveProperty("disabled", true);
    await userEvent.click(screen.getByRole("button", { name: /Group Aa .*Step 2 .*Mis-mating/ }));
    const detail = screen.getByLabelText("Draft step details");
    expect(detail.textContent).toContain("Row criterion");
    expect(detail.textContent).toContain("Do not engage");
    expect(detail.textContent).toContain("Verify orientation");
    expect(onOpenReportWorkspace).not.toHaveBeenCalled();
  });

  it("distinguishes a loading or unavailable Matrix from an empty one", () => {
    const view = renderWorkbench({ activeConfirmedMatrixLoading: true });
    expect(screen.getByText("Loading Matrix…")).toBeTruthy();
    expect(screen.queryByText("No confirmed Matrix")).toBeNull();
    view.unmount();
    renderWorkbench({ activeConfirmedMatrixError: "Unable to verify the current Matrix.", matrixDraft: noMatrixInteractiveDraft });
    expect(screen.getByRole("alert").textContent).toContain("Unable to verify");
    expect(screen.queryByText("No confirmed Matrix")).toBeNull();
    expect(screen.queryByText("Draft preview")).toBeNull();
    expect(screen.getByLabelText("Folder Actions")).toBeTruthy();
  });

  it("keeps temporary no-Matrix lifecycle copy coherent when delete is unavailable", async () => {
    vi.mocked(previewTemporaryProjectDelete).mockResolvedValueOnce({
      project_id: "2cd4b0e7ff6f4df99448c9ffdd78629f",
      can_delete: false,
      blockers: ["Project is not a temporary planning project."],
      warnings: [],
      recommended_action: "stop",
    });

    renderWorkbench({
      latestLtr: null,
      matrixAuthorityDraft: null,
      packagePreview: null,
    });

    expect(screen.getByText("No confirmed Matrix")).toBeTruthy();
    await waitFor(() => expect(previewTemporaryProjectDelete).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: "Delete temporary project" })).toBeNull();

    expect(screen.queryByText("Stop or safely remove this temporary record")).toBeNull();
    expect(screen.queryByText("Project is not a temporary planning project.")).toBeNull();
    expect(screen.queryByText("Stop this temporary project lifecycle")).toBeNull();
    expect(screen.queryByText("Temporary deletion is unavailable for this project state.")).toBeNull();
  });

  it("enables temporary Fee planning only when a Matrix draft exists", async () => {
    const user = userEvent.setup();
    const onOpenFeeEvaluation = vi.fn();
    renderWorkbench({
      latestLtr: null,
      matrixDraft: testPlanDraft,
      packagePreview: null,
    }, undefined, { onOpenFeeEvaluation });

    const feeButton = screen.getByRole("button", { name: "Fee" });
    expect(feeButton).toHaveProperty("disabled", false);
    await user.click(feeButton);
    expect(onOpenFeeEvaluation).toHaveBeenCalledTimes(1);
  });

  it("keeps cancelled no-DL projects in the unified shell without planning writes", () => {
    renderWorkbench(
      {
        latestLtr: null,
        matrixAuthorityDraft: null,
        packagePreview: null,
      },
      { status: "cancelled" }
    );

    expect(screen.getByLabelText("Project Workbench actions")).toBeTruthy();
    expect(screen.getByText("No confirmed Matrix")).toBeTruthy();
    expect(screen.queryByText(/Open Matrix Editor/)).toBeNull();
    expect(screen.queryByLabelText("Step workspace")).toBeNull();
    expect(screen.getByLabelText("Folder Actions")).toBeTruthy();
    expect(screen.queryByText("Temporary Planning")).toBeNull();
    expect(screen.queryByText("Temporary planning")).toBeNull();
    expect(screen.queryByText("Read-only project")).toBeNull();
    expect(screen.queryByRole("button", { name: "Stop project" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete temporary project" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Matrix" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Convert to Formal Project" })).toBeNull();
  });

  it("discards a close form when navigation selects another independent record with the same display identity", async () => {
    const user = userEvent.setup();
    const first = buildRuntimeModel({lifecycle: lifecycleResponse({project_id: "record-A", allowed_actions: ["close"]})}, {...project, project_id: "record-A"});
    const props = {runtimeModel: first, project: first.project!, onBack: vi.fn(), onOpenMatrixEditor: vi.fn(),
      onOpenFeeEvaluation: vi.fn(), onOpenBasicInformation: vi.fn(), onOpenReportWorkspace: vi.fn(), onOpenSettings: vi.fn()};
    const {rerender} = render(<ProjectWorkbenchLayout {...props} />);
    await user.click(screen.getByRole("button", {name: "Close project"}));
    await user.click(screen.getByRole("button", {name: "Add note"}));
    await user.type(screen.getByLabelText(/Additional note/), "For first record");
    const second = buildRuntimeModel({lifecycle: lifecycleResponse({project_id: "record-B", allowed_actions: ["close"]})}, {...project, project_id: "record-B"});
    rerender(<ProjectWorkbenchLayout {...props} runtimeModel={second} project={second.project!} />);
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(screen.getByRole("button", {name: "Close project"}));
    expect(screen.getByLabelText("Close reason")).toHaveProperty("value", "completed");
    expect(screen.queryByLabelText(/Additional note/)).toBeNull();
  });

  it("opens one close dialog and keeps the operator in the Workbench", async () => {
    const user = userEvent.setup();
    const onBack = vi.fn();
    const onCloseLifecycle = vi.fn().mockResolvedValue(undefined);

    renderWorkbench(
      {
        lifecycle: lifecycleResponse({ allowed_actions: ["stop", "close"] }),
        onCloseLifecycle,
      },
      {},
      { onBack }
    );

    await user.click(screen.getByRole("button", { name: "Close project" }));

    expect(screen.getByRole("dialog")).toBeTruthy();
    await user.click(screen.getByRole("button", {name: "Add note"}));
    await user.type(screen.getByLabelText(/Additional note/), "Business work ended.");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Close project" }));

    expect(onCloseLifecycle).toHaveBeenCalledWith("completed", "Business work ended.");
    expect(onBack).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Stop project" })).toBeNull();
  });

  it("shows Close when an active registered project allows close without stop", () => {
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      matrixAuthorityDraft: null,
      matrixCandidateDraft: testPlanDraft,
      lifecycle: lifecycleResponse({ allowed_actions: ["close"] }),
    });

    expect(screen.queryByRole("button", { name: "Stop project" })).toBeNull();
    expect(screen.getByRole("button", { name: "Close project" })).toBeTruthy();
  });

  it.each(["trash", "history"] as const)("opens %s records as read-only without offering Reopen or Close", (registryState) => {
    renderWorkbench({activeMatrixPreview: confirmedMatrixPreview, matrixAuthorityDraft: testPlanDraft,
      lifecycle: lifecycleResponse({registry_state: registryState, readonly: true, allowed_actions: []})});
    expect(screen.queryByRole("button", {name: "Reopen project"})).toBeNull();
    expect(screen.queryByRole("button", {name: "Close project"})).toBeNull();
    const writeAction = getProjectFolderCommandButton();
    expect(writeAction).toHaveProperty("disabled", true);
    expect(writeAction.getAttribute("title")).toContain("Restore it from the project list");
  });

  it("uses lifecycle readonly state to block active Matrix write actions", async () => {
    const user = userEvent.setup();
    const onUpdateOfficialWorkspace = vi.fn();
    renderWorkbench({
      activeMatrixPreview: confirmedMatrixPreview,
      lifecycle: {
        project_id: "2cd4b0e7ff6f4df99448c9ffdd78629f",
        lifecycle_state: "closed",
        closure_type: "completed",
        status: "closed",
        status_label: "Closed",
        stopped_at: null,
        closed_at: "2026-06-27T09:00:00Z",
        allowed_actions: [],
        readonly: true,
        warnings: [],
      },
      matrixAuthorityDraft: testPlanDraft,
      officialWorkspacePreview: {
        project_id: "2cd4b0e7ff6f4df99448c9ffdd78629f",
        status: "ready",
        official_project_folder_path: "D:/ConnLab/Projects/DL-2026-06-001",
        blockers: [],
        warnings: [],
        planned_paths: [],
        conflict_paths: [],
      },
      onUpdateOfficialWorkspace,
    });

    const projectState = screen.getByRole("region", { name: "Project State" });
    expect(projectState.textContent).toContain("DL-2026-06-001");
    expect(screen.queryByLabelText("Workbench state")).toBeNull();
    expect(projectState.querySelector(".runtime-console-state-context")).toBeNull();
    expect(screen.queryByRole("region", { name: "Lifecycle state" })).toBeNull();
    const folderButton = getProjectFolderCommandButton();
    expect(folderButton).toHaveProperty("disabled", true);
    expect(folderButton.getAttribute("title")).toBe(
      "This project is closed with reason Completed. Reopen it before making changes."
    );
    await user.click(folderButton);
    expect(onUpdateOfficialWorkspace).not.toHaveBeenCalled();
  });

  it("hides lifecycle write controls for closed projects without active Matrix authority", () => {
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: null,
      matrixAuthorityDraft: null,
      matrixCandidateDraft: testPlanDraft,
      packagePreview: null,
      lifecycle: {
        project_id: "2cd4b0e7ff6f4df99448c9ffdd78629f",
        lifecycle_state: "closed",
        closure_type: "completed",
        close_reason_category: "completed",
        close_reason_label: "Completed",
        status: "closed",
        status_label: "Closed",
        stopped_at: null,
        closed_at: "2026-06-27T09:00:00Z",
        allowed_actions: ["activate"],
        readonly: true,
        warnings: [],
      },
    });

    expect(screen.getAllByText("Project closed: Completed").length).toBeGreaterThan(0);
    expect(screen.getByText("Read-only project")).toBeTruthy();
    expect(
      screen.getAllByText(
        "This project is closed with reason Completed. Reopen it before making changes."
      ).length
    ).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: "Stop project" })).toBeNull();
    expect(screen.getByRole("button", { name: "Reopen project" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Edit Matrix" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Confirm Matrix authority" })).toBeNull();
    expect(screen.queryByText("Project lifecycle")).toBeNull();
  });

  it("uses project_no as DL fallback when latest LTR lookup is unavailable", () => {
    renderWorkbench(
      {
        latestLtr: null,
        activeMatrixPreview: confirmedMatrixPreview,
        matrixAuthorityDraft: testPlanDraft,
        packagePreview: readyPackagePreview,
      },
      {
        project_no: "DL-2026-06-777",
        sample_description: "Coolpower HDF 3.40mm pin",
        test_item: "Qualification Testing",
      }
    );

    expect(screen.getByRole("region", { name: "Test Execution Workspace" })).toBeTruthy();
    expect(screen.getByLabelText("Project Workbench actions")).toBeTruthy();
    expect(
      screen.getByText("DL-2026-06-777 Coolpower HDF 3.40mm pin Qualification Testing")
    ).toBeTruthy();
    expect(screen.queryByText("Temporary planning")).toBeNull();
  });

  it("shows registered no-Matrix projects in the unified no-Matrix Workbench shell", () => {
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      matrixAuthorityDraft: null,
      matrixCandidateDraft: noMatrixPreviewDraft,
      packagePreview: null,
    });

    const actionBar = screen.getByLabelText("Project Workbench actions");
    expect(actionBar.textContent).toMatch(
      /Matrix\s*Fee\s*Project Info\s*Create Files\s*Report/
    );
    expect(screen.getByRole("button", { name: "Matrix" })).toHaveProperty(
      "disabled",
      false
    );
    expect(screen.getByRole("button", { name: "Fee" })).toHaveProperty(
      "disabled",
      false
    );
    const folderButton = getProjectFolderCommandButton();
    expect(folderButton).toHaveProperty("disabled", false);
    expect(folderButton.getAttribute("title")).toBeNull();
    expect(screen.getByRole("region", { name: "No active Matrix workspace" })).toBeTruthy();
    expect(screen.getByText("Visual Examination")).toBeTruthy();
    expect(screen.getAllByText("EIA-364-18B").length).toBeGreaterThan(0);
    expect(screen.getAllByText("10x min magnification").length).toBeGreaterThan(0);
    expect(screen.getAllByText("No detrimental condition").length).toBeGreaterThan(0);
    expect(screen.queryByText(/Open Matrix Editor to prepare the authority map/)).toBeNull();
    expect(screen.queryByText("Matrix authority missing")).toBeNull();
    expect(screen.queryByRole("button", { name: "Confirm Matrix authority" })).toBeNull();
    expect(screen.getByRole("button", { name: "Close project" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Delete temporary project" })).toBeNull();
    expect(screen.queryByText("Project package panel")).toBeNull();
    expect(screen.queryByLabelText("Step workspace")).toBeNull();
    expect(screen.getByLabelText("Folder Actions")).toBeTruthy();
  });

  it("uses header actions and Matrix workspace once active Matrix exists", async () => {
    const user = userEvent.setup();
    const onOpenBasicInformation = vi.fn();
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      packagePreview: readyPackagePreview,
      requestMaterialPreview: collectedRequestMaterialPreview,
      folderReady: true,
      basicInformation: confirmedBasicInformation,
    }, {}, { onOpenBasicInformation });

    expect(screen.getByRole("region", { name: "Test Execution Workspace" })).toBeTruthy();
    expect(screen.queryByLabelText("Project commands")).toBeNull();
    const actionBar = screen.getByLabelText("Project Workbench actions");
    expect(actionBar).toBeTruthy();
    expect(screen.getByRole("button", { name: "Matrix" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Fee" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Project Info" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Report" })).toHaveProperty(
      "disabled",
      false
    );
    expect(actionBar.textContent).toMatch(
      /Matrix\s*Fee\s*Project Info\s*Create Files\s*Report/
    );
    const projectInfo = screen.getByRole("button", { name: "Project Info" });
    expect(projectInfo.getAttribute("title")).toBeNull();
    expect(projectInfo.getAttribute("aria-description")).toBeNull();
    expect(projectInfo.className).not.toContain("source-review-action");
    await user.click(projectInfo);
    expect(onOpenBasicInformation).toHaveBeenCalledTimes(1);
    expect(onOpenBasicInformation).toHaveBeenCalledWith();
    expect(screen.queryByRole("button", { name: "Folder ready" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Generate folder" })).toBeNull();
    expect(actionBar.textContent).not.toContain("project folder");
    expect(getProjectFolderCommandButton().textContent).toBe("Create folder");
    expect(screen.queryByText("Matrix confirmed")).toBeNull();
    expect(screen.queryByText("Fee confirmed")).toBeNull();
    expect(screen.queryByText("Folder generated")).toBeNull();
    expect(screen.getByText("Matrix projection panel")).toBeTruthy();
    expect(screen.queryByLabelText("Step workspace")).toBeNull();
    expect(screen.getByLabelText("Folder Actions")).toBeTruthy();
    expect(screen.queryByText("Project folder details")).toBeNull();
    expect(screen.queryByText("Project package panel")).toBeNull();
    expect(screen.queryByText("Folder setup panel")).toBeNull();
    expect(screen.queryByRole("tab", { name: "Project Folder" })).toBeNull();
    expect(screen.queryByRole("tab", { name: "Execution" })).toBeNull();
  });

  it("renders the active Matrix workspace without duplicate shell summary regions", () => {
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      packagePreview: readyPackagePreview,
      requestMaterialPreview: collectedRequestMaterialPreview,
      folderReady: true,
      basicInformation: confirmedBasicInformation,
      requiredFormsPreview: readyRequiredFormsPreview,
      publicDriveUploadPreview: readyPublicDriveUploadPreview,
    });

    const projectState = screen.getByRole("region", { name: "Project State" });
    const matrix = screen.getByRole("region", { name: "Matrix" });

    expect(
      projectState.querySelector(".runtime-console-project-title .eyebrow")
    ).toBeNull();
    expect(projectState.textContent).toContain("DL-2026-06-001");
    expect(screen.queryByLabelText("Workbench state")).toBeNull();
    expect(matrix.textContent).toContain("Matrix projection panel");
    expect(matrix.textContent).not.toContain("Active Matrix workspace");
    expect(matrix.querySelector(".runtime-console-region-heading")).toBeNull();
    expect(screen.queryByRole("region", { name: "Lifecycle state" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Outputs" })).toBeNull();
    expect(screen.queryByRole("region", { name: "History" })).toBeNull();
    expect(screen.queryByText("View activity history")).toBeNull();
  });

  it("keeps stopped no-active-Matrix projects in the unified shell without write actions", () => {
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: null,
      matrixAuthorityDraft: null,
      matrixCandidateDraft: testPlanDraft,
      packagePreview: null,
      lifecycle: lifecycleResponse({
        lifecycle_state: "stopped",
        status: "cancelled",
        status_label: "Stopped",
        stopped_at: "2026-06-26T08:00:00Z",
        stopped_reason: "Customer requested pause.",
        allowed_actions: ["resume", "close"],
        readonly: true,
      }),
    });

    const projectState = screen.getByRole("region", { name: "Project State" });
    expect(projectState.textContent).toContain("DL-2026-06-001");
    expect(screen.queryByLabelText("Workbench state")).toBeNull();
    expect(projectState.querySelector(".runtime-console-state-context")).toBeNull();
    const actionBar = screen.getByLabelText("Project Workbench actions");
    expect(actionBar.textContent).toMatch(
      /Fee\s*Project Info\s*Create Files\s*Report/
    );
    expect(within(actionBar).queryByRole("button", { name: "Matrix" })).toBeNull();
    expect(screen.getByRole("button", { name: "Fee" })).toHaveProperty(
      "disabled",
      true
    );
    expect(screen.getByRole("button", { name: "Fee" }).getAttribute("title")).toBe(
      "This project is stopped. Reopen it before making changes. Review and preview actions remain available."
    );
    expect(screen.getByText("No confirmed Matrix")).toBeTruthy();
    expect(screen.queryByText(/Open Matrix Editor/)).toBeNull();
    expect(screen.queryByText("Matrix authority setup")).toBeNull();
    expect(screen.queryByLabelText("Step workspace")).toBeNull();
    expect(screen.getByLabelText("Folder Actions")).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Lifecycle state" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Outputs" })).toBeNull();
    expect(screen.queryByRole("region", { name: "History" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Stop project" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete temporary project" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Matrix" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit Matrix" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Confirm Matrix authority" })).toBeNull();
  });

  it("reopens a stopped project directly without a reason form", async () => {
    const user = userEvent.setup();
    const onActivateLifecycle = vi.fn().mockResolvedValue(undefined);

    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: null,
      matrixAuthorityDraft: null,
      matrixCandidateDraft: testPlanDraft,
      packagePreview: null,
      onActivateLifecycle,
      lifecycle: lifecycleResponse({
        lifecycle_state: "stopped",
        status: "cancelled",
        status_label: "Stopped",
        stopped_at: "2026-06-26T08:00:00Z",
        stopped_reason: "Customer requested pause.",
        allowed_actions: ["activate", "resume", "close"],
        readonly: true,
      }),
    });

    const projectState = screen.getByRole("region", { name: "Project State" });
    expect(projectState.textContent).toContain("DL-2026-06-001");
    expect(screen.queryByLabelText("Workbench state")).toBeNull();
    expect(projectState.querySelector(".runtime-console-state-context")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Reopen project" }));

    expect(screen.queryByText("Confirm reopen project")).toBeNull();
    expect(screen.queryByLabelText("Reopening note")).toBeNull();
    expect(onActivateLifecycle).toHaveBeenCalledWith("");
    expect(screen.queryByRole("button", { name: "Stop project" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Close project" })).toBeNull();
  });

  it("keeps closed-project reopening compact, blocks duplicate clicks and permits retry after failure", async () => {
    let reject!: (error: Error) => void;
    const onActivateLifecycle = vi.fn()
      .mockImplementationOnce(() => new Promise<void>((_resolve, fail) => {reject = fail;}))
      .mockResolvedValueOnce(undefined);
    renderWorkbench({
      onActivateLifecycle,
      lifecycle: lifecycleResponse({lifecycle_state: "closed", status: "closed", readonly: true,
        close_reason_category: "completed", allowed_actions: ["activate"]}),
    });
    const user = userEvent.setup();
    const panel = within(screen.getByRole("region", {name: "Project lifecycle"}));
    expect(panel.queryByText("Project lifecycle")).toBeNull();
    expect(panel.queryByText(/Reopen restores/)).toBeNull();
    expect(panel.queryByText(/This project is closed/)).toBeNull();
    const reopen = panel.getByRole("button", {name: "Reopen project"});
    await user.dblClick(reopen);
    expect(onActivateLifecycle).toHaveBeenCalledTimes(1);
    expect(onActivateLifecycle).toHaveBeenCalledWith("");
    expect(reopen).toHaveProperty("disabled", true);
    reject(new Error("Could not reopen. Try again."));
    expect(await panel.findByRole("alert")).toHaveProperty("textContent", "Could not reopen. Try again.");
    expect(reopen).toHaveProperty("disabled", false);
    await user.click(reopen);
    expect(onActivateLifecycle).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(panel.queryByRole("alert")).toBeNull());
  });

  it("opens unified close confirmation for active formal projects when close is allowed", async () => {
    const user = userEvent.setup();
    const onCloseLifecycle = vi.fn().mockResolvedValue(undefined);

    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      packagePreview: readyPackagePreview,
      requestMaterialPreview: collectedRequestMaterialPreview,
      folderReady: true,
      outputStatusSummary,
      onCloseLifecycle,
      lifecycle: lifecycleResponse({
        allowed_actions: ["stop", "close"],
      }),
    });

    const lifecycleDock = screen.getByRole("region", { name: "Project lifecycle" });
    expect(lifecycleDock.classList.contains("is-compact-bottom")).toBe(true);
    expect(screen.queryByText("Project lifecycle")).toBeNull();
    expect(screen.queryByText("Stop this project lifecycle")).toBeNull();
    expect(screen.queryByText("Archive project")).toBeNull();
    expect(screen.queryByText(/Close archives this project as read-only/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Stop project" })).toBeNull();
    expect(screen.getByRole("button", { name: "Close project" })).toBeTruthy();
    expect(screen.queryByText("Close as completed")).toBeNull();
    expect(screen.queryByText("Close administratively")).toBeNull();

    await user.click(screen.getByRole("button", { name: "Close project" }));

    expect(screen.queryByText("Recorded outputs are current.")).toBeNull();
    await user.click(screen.getByRole("button", {name: "Add note"}));
    await user.selectOptions(screen.getByLabelText("Close reason"), "cannot_test");
    await user.type(screen.getByLabelText(/Additional note/), "Outputs reviewed.");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Close project" }));

    expect(onCloseLifecycle).toHaveBeenCalledWith("cannot_test", "Outputs reviewed.");
  });

  it("allows a selected Other reason for the temporary no-LTR compatibility path", async () => {
    const user = userEvent.setup();
    const onCloseLifecycle = vi.fn().mockResolvedValue(undefined);

    renderWorkbench({
      latestLtr: null,
      matrixAuthorityDraft: null,
      packagePreview: null,
      onCloseLifecycle,
      lifecycle: lifecycleResponse({
        allowed_actions: ["stop", "close"],
      }),
    });

    expect(screen.queryByText("Close as completed")).toBeNull();
    expect(screen.queryByText("Close administratively")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Close project" }));
    expect(screen.getByLabelText("Close reason")).toHaveProperty("value", "completed");
    await user.click(screen.getByRole("button", {name: "Add note"}));

    await user.selectOptions(screen.getByLabelText("Close reason"), "other");
    await user.type(screen.getByLabelText(/Additional note/), "Duplicate request.");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Close project" }));

    expect(onCloseLifecycle).toHaveBeenCalledWith("other", "Duplicate request.");
  });

  it("renders closed completed projects with Activate when backend allows recovery", () => {
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      packagePreview: readyPackagePreview,
      lifecycle: lifecycleResponse({
        lifecycle_state: "closed",
        closure_type: "completed",
        close_reason_category: "completed",
        close_reason_label: "Completed",
        status: "closed",
        status_label: "Closed",
        closed_at: "2026-06-27T09:00:00Z",
        closed_reason: "All outputs accepted.",
        allowed_actions: ["activate"],
        readonly: true,
      }),
    });

    const projectState = screen.getByRole("region", { name: "Project State" });
    expect(projectState.textContent).toContain("DL-2026-06-001");
    expect(screen.queryByLabelText("Workbench state")).toBeNull();
    expect(screen.getByRole("region", { name: "Matrix" }).textContent).toContain(
      "Project closed: Completed"
    );
    expect(screen.queryByRole("region", { name: "Lifecycle state" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Resume project" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Stop project" })).toBeNull();
    expect(screen.getByRole("button", { name: "Reopen project" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Close project" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Close as completed" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Close administratively" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete temporary project" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit Matrix" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Confirm Matrix authority" })).toBeNull();
  });

  it("renders closed non-completed projects without raw enum or future-scope copy", () => {
    const { container } = renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: null,
      matrixAuthorityDraft: null,
      matrixCandidateDraft: null,
      packagePreview: null,
      lifecycle: lifecycleResponse({
        lifecycle_state: "closed",
        closure_type: "administrative",
        close_reason_category: "other",
        close_reason_label: "Other",
        status: "closed",
        status_label: "Closed",
        closed_at: "2026-06-27T09:00:00Z",
        closed_reason: "Business close.",
        allowed_actions: ["activate"],
        readonly: true,
      }),
    });

    const projectState = screen.getByRole("region", { name: "Project State" });
    expect(projectState.textContent).toContain("DL-2026-06-001");
    expect(screen.queryByLabelText("Workbench state")).toBeNull();
    expect(screen.getByRole("button", { name: "Reopen project" })).toBeTruthy();
    expect(container.textContent).not.toMatch(
      /closed_completed|closed_administrative|lifecycle_state|closure_type/
    );
    expect(container.textContent).not.toMatch(
      /Report generation|StepInstance|AI|permissions|LAN|multi-user/
    );
  });

  it.each(["starter", "draft", "imported-empty"] as const)("keeps the LTR command beside Report before Matrix confirmation (%s)", (matrixState) => {
    renderWorkbench({
      activeMatrixPreview: null,
      matrixDraft: matrixState === "draft" ? noMatrixPreviewDraft : null,
      basicInformation: confirmedBasicInformation,
    }, matrixState === "imported-empty" ? { library_member_id: "imported-member" } : {});

    const commands = within(screen.getByRole("group", {name: "Project Workbench actions"}));
    const ltr = commands.getByRole("button", {name: "LTR"});
    expect(commands.getByRole("button", {name: "Report"}).nextElementSibling).toBe(ltr);
    expect(ltr).toHaveProperty("disabled", false);
    expect(screen.getAllByRole("button", {name: "LTR"})).toEqual([ltr]);
    expect(screen.getByRole("button", {name: "Project Info"})).toBeTruthy();
    expect(screen.queryByRole("region", {name: "Test Execution Workspace"})).toBeNull();
    expect(screen.getByText(matrixState === "draft" ? "Draft preview" : "No confirmed Matrix")).toBeTruthy();
    expect(screen.queryByLabelText("Step workspace")).toBeNull();
  });

  it.each([
    { fields: ["results_format"], separateLabel: "Review Results Format", reminder: "1 field needs review." },
    { fields: ["requested_by", "results_format"], separateLabel: "Review 2 fields", reminder: "2 fields need review." },
    { fields: ["sample_information"], separateLabel: "Review Sample Information", reminder: "1 field needs review." },
  ])("opens the first changed field from Project Info ($separateLabel)", async ({ fields, separateLabel, reminder }) => {
    const user = userEvent.setup();
    const onOpenBasicInformation = vi.fn();
    renderWorkbench({
      basicInformation: { ...confirmedBasicInformation, project_id: project.project_id, status: "needs_review", changed_source_fields: fields },
    }, {}, { onOpenBasicInformation });
    const commands = within(screen.getByLabelText("Project Workbench actions"));
    const projectInfo = commands.getByRole("button", { name: "Project Info" });
    expect(projectInfo.getAttribute("title")).toBe(reminder + " Click to go to the first changed field.");
    expect(projectInfo.getAttribute("aria-description")).toBe(projectInfo.getAttribute("title"));
    expect(projectInfo.className).toContain("source-review-action");
    expect(commands.queryByRole("button", { name: separateLabel })).toBeNull();
    await user.click(projectInfo);
    expect(onOpenBasicInformation).toHaveBeenCalledExactlyOnceWith(fields[0]);
  });

  it("puts the on-demand LTR command after Report in the shared header", () => {
    const { container } = renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      packagePreview: readyPackagePreview,
      requestMaterialPreview: collectedRequestMaterialPreview,
      folderReady: true,
      basicInformation: confirmedBasicInformation,
    }, {}, {}, AppShellWrapper);

    const header = within(screen.getByLabelText("Page actions"));
    const ltr = header.getByRole("button", {name: "LTR"});
    expect(header.getByRole("button", {name: "Report"}).nextElementSibling).toBe(ltr);
    expect(screen.getAllByRole("button", {name: "LTR"})).toEqual([ltr]);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Review .*fields?$/ })).toBeNull();
    const summaryLabels = Array.from(
      container.querySelectorAll(".runtime-console-basic-information-list.is-summary dt")
    ).map((item) => item.textContent);
    expect(summaryLabels).toEqual([]);
    expect(screen.queryByText("In progress")).toBeNull();
    expect(screen.queryByText("1630.00")).toBeNull();
    expect(screen.queryByText("PO-123")).toBeNull();
    expect(screen.queryByText("NPD")).toBeNull();
    expect(screen.queryByText("Qualification")).toBeNull();
    expect(screen.queryByText("MP Cao")).toBeNull();
    expect(screen.queryByText("Even Yang")).toBeNull();
    expect(screen.queryByText("None")).toBeNull();
    expect(screen.queryByText("DL")).toBeNull();
    expect(screen.queryByText("DL/LTR Number")).toBeNull();
    expect(screen.queryByText("Product Description")).toBeNull();
    expect(screen.queryByText("Description P/N")).toBeNull();
    expect(screen.queryByText("Test Item")).toBeNull();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.queryByRole("button", { name: "View" })).toBeNull();
    expect(screen.getByRole("button", { name: "LTR" }).hasAttribute("disabled")).toBe(false);
  });

  it("does not show mode tabs when the active Matrix workspace is the main task", () => {
    const { container } = renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      folderReady: true,
      packagePreview: feeBlockedPackagePreview,
      requestMaterialPreview: collectedRequestMaterialPreview,
    });

    expect(screen.queryByRole("tab", { name: "Overview" })).toBeNull();
    expect(screen.queryByRole("tab", { name: "Project Folder" })).toBeNull();
    expect(screen.queryByRole("tab", { name: "Execution" })).toBeNull();
    expect(screen.getByRole("region", { name: "Test Execution Workspace" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Project folder" })).toBeNull();
    expect(container.querySelectorAll(".folder-action-button-slot")).toHaveLength(4);
    expect(screen.queryByText("Project package panel")).toBeNull();
    expect(screen.getByText("Matrix projection panel")).toBeTruthy();
    expect(screen.queryByLabelText("Step workspace")).toBeNull();
  });

  it("keeps basic creation available when derived forms need Basic Information confirmation", async () => {
 const basic=basicDirectory();renderWorkbench({basicWorkspace:basic,requiredFormsPreview:basicInformationBlockedRequiredFormsPreview});
 expect(getProjectFolderCommandButton()).toHaveProperty("disabled",false);await userEvent.click(getProjectFolderCommandButton());expect(basic.create).toHaveBeenCalledOnce();
});

  it("keeps an existing folder openable despite incomplete forms", () => {
 renderWorkbench({basicWorkspace:basicDirectory({directoryAvailable:true}),requiredFormsPreview:basicInformationBlockedRequiredFormsPreview});
 expect(screen.getByRole("button",{name:"Open project folder",exact:true})).toHaveProperty("disabled",false);
});

  it("ignores legacy full-output blockers during initial basic directory creation", () => {
 renderWorkbench({officialWorkspacePreview:{...folderReview().preview.workspace_preview,status:"blocked",blockers:["Confirm Basic Information before generating files."]}});
 expect(getProjectFolderCommandButton()).toHaveProperty("disabled",false);expect(screen.queryByText("Confirm Basic Information before generating files.")).toBeNull();
});

  it("preserves the actual legacy recovery error and offers only resume", async () => {
 const resume=vi.fn();const basic=basicDirectory();renderWorkbench({basicWorkspace:basic,officialWorkspaceCanResume:true,officialWorkspaceError:"Confirm Basic Information.",onResumeLegacyWorkspace:resume});
 expect(screen.getByRole("alert").textContent).toContain("Confirm Basic Information.");await userEvent.click(screen.getByRole("button",{name:"Resume folder operation"}));
 expect(resume).toHaveBeenCalledOnce();expect(basic.create).not.toHaveBeenCalled();expect(screen.queryByRole("button",{name:"Backup and Rebuild"})).toBeNull();
});

  it("keeps the project folder button enabled when package template readiness is blocked", () => {
    const onOpenSettings = vi.fn();
    renderWorkbench(
      {
        latestLtr: "DL-2026-06-001",
        activeMatrixPreview: confirmedMatrixPreview,
        matrixAuthorityDraft: testPlanDraft,
        packagePreview: folderTemplateBlockedPackagePreview,
      },
      {},
      { onOpenSettings }
    );

    expect(getProjectFolderCommandButton()).toHaveProperty(
      "disabled",
      false
    );
    expect(screen.queryByRole("button", { name: "Open Settings" })).toBeNull();
    expect(onOpenSettings).not.toHaveBeenCalled();
  });

  it("uses active confirmed Matrix authority even when legacy test-plan drafts are absent", async () => {
    const user = userEvent.setup();
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: null,
      matrixCandidateDraft: testPlanDraft,
      packagePreview: readyPackagePreview,
      requestMaterialPreview: collectedRequestMaterialPreview,
      folderReady: true,
    });

    expect(screen.getByRole("region", { name: "Test Execution Workspace" })).toBeTruthy();
    expect(screen.queryByText("Project package panel")).toBeNull();
    expect(screen.queryByText("Matrix authority setup")).toBeNull();
    expect(screen.getByText("Matrix projection panel")).toBeTruthy();
    expect(screen.queryByLabelText("Step workspace")).toBeNull();
    expect(user).toBeTruthy();
  });

  it("keeps Project Folder details out of the active Matrix workspace", () => {
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      packagePreview: blockedPackagePreview,
      requestMaterialPreview: readyRequestMaterialPreview,
      folderReady: true,
    });

    expect(screen.getByRole("region", { name: "Test Execution Workspace" })).toBeTruthy();
    expect(screen.getByText("Matrix projection panel")).toBeTruthy();
    expect(screen.queryByText("Request material")).toBeNull();
    expect(screen.queryByLabelText("Project Folder progress")).toBeNull();
    expect(screen.queryByText("Project folder details")).toBeNull();
    expect(screen.queryByRole("button", { name: "Collect request material" })).toBeNull();
    expect(screen.queryByText("Project package panel")).toBeNull();
    expect(screen.queryByText("Secondary links")).toBeNull();
    expect(screen.getByRole("button", { name: "Matrix" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Open Matrix" })).toBeNull();
    expect(screen.getByRole("button", { name: "Fee" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Open Fee" })).toBeNull();
    expect(screen.queryByText("Folder setup panel")).toBeNull();
    expect(screen.queryByText("Section 2 dates panel")).toBeNull();
    expect(screen.queryByText("Fee summary panel")).toBeNull();
  });

  it("maps Confirmed Fee latest status into Project Folder authority readiness", async () => {
    const cases: Array<{
      confirmedFeeLatest: ConfirmedFeeLatestResponse;
      selectedTask: string;
      expectedStatus: string;
    }> = [
      {
        confirmedFeeLatest: confirmedFeeLatest("missing"),
        selectedTask: "Confirmed Fee authority",
        expectedStatus: "Missing",
      },
      {
        confirmedFeeLatest: confirmedFeeLatest("stale"),
        selectedTask: "Confirmed Fee authority",
        expectedStatus: "Stale",
      },
      {
        confirmedFeeLatest: confirmedFeeLatest("current"),
        selectedTask: "Required forms",
        expectedStatus: "Ready to generate",
      },
    ];

    for (const item of cases) {
      const { unmount } = renderWorkbench({
        latestLtr: "DL-2026-06-001",
        activeMatrixPreview: confirmedMatrixPreview,
        matrixAuthorityDraft: testPlanDraft,
        folderReady: true,
        packagePreview: readyPackagePreview,
        requestMaterialPreview: collectedRequestMaterialPreview,
        officialFolderCheckPreview: customerFeedbackDeferredOfficialFolderCheckPreview,
        requiredFormsPreview: readyRequiredFormsPreview,
        confirmedFeeLatest: item.confirmedFeeLatest,
      });

      expect(screen.getByLabelText("Folder Actions").textContent).toContain(
        "Move to Closed"
      );
      expect(screen.getByLabelText("Folder Actions").textContent).not.toContain(
        item.selectedTask
      );
      expect(screen.queryByText(item.expectedStatus)).toBeNull();
      const feeButton = screen.getByRole("button", { name: "Fee" });
      if (item.confirmedFeeLatest.status !== "current") {
        expect(screen.queryByRole("button", { name: "Generate required forms" })).toBeNull();
        expect(feeButton.className).not.toContain("is-review-required");
        expect(feeButton.getAttribute("title")).toBeNull();
      } else {
        expect(feeButton.className).not.toContain("is-review-required");
        expect(feeButton.getAttribute("title")).toBeNull();
        expect(screen.queryByRole("button", { name: "Generate required forms" })).toBeNull();
      }
      unmount();
    }
  });

  it("highlights Fee Evaluation when the current confirmed Fee has auto-rebased rows to review", () => {
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      folderReady: true,
      packagePreview: readyPackagePreview,
      requestMaterialPreview: collectedRequestMaterialPreview,
      confirmedFeeLatest: confirmedFeeLatest("current", { feeReviewRequiredCount: 2 }),
    });

    const feeButton = screen.getByRole("button", { name: "Fee" });

    expect(feeButton.className).toContain("is-review-required");
    expect(feeButton.getAttribute("title")).toBe(
      "2 Fee Evaluation rows need pricing review."
    );
  });

  it("shows official workspace workflow errors from the project folder action", () => {
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      officialWorkspaceError: "Official project folder is missing.",
    });

    const alert = screen.getByRole("alert");

    expect(alert.textContent).toContain("Project folder workflow");
    expect(alert.textContent).toContain("Official project folder is missing.");
  });

  it("keeps folder structure repair out of the default Folder Actions surface", () => {
    const onRepairOfficialFolderStructure = vi.fn();
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      packagePreview: readyPackagePreview,
      requestMaterialPreview: collectedRequestMaterialPreview,
      officialFolderCheckPreview: missingOfficialFolderCheckPreview,
      folderReady: true,
      onRepairOfficialFolderStructure,
    });

    const folderActions = screen.getByLabelText("Folder Actions");
    expect(within(folderActions).queryByRole("heading", { name: "Project folder" })).toBeNull();
    expect(folderActions.textContent).not.toContain("Local project folder");
    expect(folderActions.textContent).not.toContain("Needs repair");
    expect(screen.queryByRole("button", { name: "Repair folder structure" })).toBeNull();
    expect(onRepairOfficialFolderStructure).not.toHaveBeenCalled();
  });

  it("routes Project folder Open without triggering create/update folder", async () => {
    const user = userEvent.setup();
    const onUpdateOfficialWorkspace = vi.fn();
    const onOpenLocalProjectFolder = vi.fn();
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      packagePreview: readyPackagePreview,
      requestMaterialPreview: collectedRequestMaterialPreview,
      folderReady: false,
      onUpdateOfficialWorkspace,
      onOpenLocalProjectFolder,
    });

    const folderActions = screen.getByLabelText("Folder Actions");
    expect(folderActions.textContent).not.toContain("D:/Test Project/DL-2026-06-001");

    await user.click(screen.getByRole("button", { name: "Open project folder" }));

    expect(onOpenLocalProjectFolder).toHaveBeenCalledTimes(1);
    expect(onUpdateOfficialWorkspace).not.toHaveBeenCalled();
  });

  it("keeps Project folder Open actionable while close confirmation is expanded", async () => {
    const user = userEvent.setup();
    const onUpdateOfficialWorkspace = vi.fn();
    const onOpenLocalProjectFolder = vi.fn();
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      packagePreview: readyPackagePreview,
      requestMaterialPreview: collectedRequestMaterialPreview,
      folderReady: false,
      onUpdateOfficialWorkspace,
      onOpenLocalProjectFolder,
    });

    await user.click(screen.getByRole("button", { name: "Close project" }));
    expect(screen.getByRole("dialog")).toBeTruthy();

    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("button", { name: "Open project folder" }));

    expect(onOpenLocalProjectFolder).toHaveBeenCalledTimes(1);
    expect(onUpdateOfficialWorkspace).not.toHaveBeenCalled();
  });

  it("does not use package preview Customer Feedback as the Project Folder source", () => {
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      packagePreview: customerFeedbackReadyPackagePreview,
      requestMaterialPreview: collectedRequestMaterialPreview,
      officialFolderCheckPreview: customerFeedbackDeferredOfficialFolderCheckPreview,
      folderReady: true,
    });

    expect(screen.queryByText("Required forms")).toBeNull();
    expect(screen.queryByText("Deferred")).toBeNull();
    expect(screen.queryByText("Customer Feedback form")).toBeNull();
    expect(screen.queryByText("Customer Feedback form ready from package preview")).toBeNull();
  });

  it("keeps public-drive upload checklist details out of the active Matrix workspace", () => {
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      packagePreview: readyPackagePreview,
      requestMaterialPreview: collectedRequestMaterialPreview,
      officialFolderCheckPreview: customerFeedbackDeferredOfficialFolderCheckPreview,
      publicDriveUploadPreview: readyPublicDriveUploadPreview,
      folderReady: true,
    });

    expect(screen.queryByRole("button", { name: /Public drive upload/ })).toBeNull();
    expect(screen.queryByLabelText("Selected Project Folder task")).toBeNull();
    expect(
      screen.queryByText(
        "D:/PublicProjects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test"
      )
    ).toBeNull();
    expect(screen.queryByText("Submitted Material/application.docx")).toBeNull();
    expect(screen.getByLabelText("Folder Actions")).toBeTruthy();
  });

  it("shows one basic folder creation action before package preparation", async () => {
 const basic=basicDirectory();renderWorkbench({basicWorkspace:basic,packagePreview:feeBlockedPackagePreview});
 expect(screen.getAllByRole("button",{name:"Create folder"})).toHaveLength(1);await userEvent.click(getProjectFolderCommandButton());expect(basic.create).toHaveBeenCalledOnce();
 expect(screen.getByRole("button",{name:"Create Files"})).toHaveProperty("disabled",true);
});

  it.each([null,"missing","stale","current"])("allows basic creation independently of Fee authority %s", status => {
 renderWorkbench({confirmedFeeLatest:status ? {...buildRuntimeModel({}).confirmedFeeLatest,status} as ConfirmedFeeLatestResponse : null});expect(getProjectFolderCommandButton()).toHaveProperty("disabled",false);
});

  it("blocks basic creation for its actual save-location blocker", () => {
 const basic=basicDirectory();basic.preview={...basic.preview!,status:"blocked",blockers:["Save location is not writable"]};renderWorkbench({basicWorkspace:basic});
 expect(getProjectFolderCommandButton()).toHaveProperty("disabled",true);expect(screen.getByRole("alert").textContent).toContain("Save location is not writable");
});

  it("keeps the reported material archive retry separate from the inline Open action", async () => {
 const basic = basicDirectory({directoryAvailable: true});
 basic.preview = {...basic.preview!, status:"available", directory_available:true, material_issues:["Attachment needs review"]};
 const open = vi.fn();
 renderWorkbench({basicWorkspace:basic,onOpenLocalProjectFolder:open});
 expect(screen.getByText("Attachment needs review")).toBeTruthy();
 await userEvent.click(screen.getByRole("button",{name:"Open project folder",exact:true}));expect(open).toHaveBeenCalledOnce();expect(basic.create).not.toHaveBeenCalled();
 await userEvent.click(screen.getByRole("button", {name:"Retry archiving materials"}));
 expect(basic.create).toHaveBeenCalledOnce();
 expect(open).toHaveBeenCalledOnce();
});

  it("keeps saved legacy recovery behind a resume-only Folder Actions entry", async () => {
 const resume=vi.fn();const basic=basicDirectory();renderWorkbench({basicWorkspace:basic,officialWorkspaceCanResume:true,onResumeLegacyWorkspace:resume});
 await userEvent.click(screen.getByRole("button",{name:"Resume folder operation"}));expect(resume).toHaveBeenCalledOnce();expect(basic.create).not.toHaveBeenCalled();
 expect(screen.getByRole("button",{name:"Create Files"})).toHaveProperty("disabled",true);expect(screen.queryByRole("button",{name:"Backup and Rebuild"})).toBeNull();
});

  it("keeps the recovery blocker visible when the initial preview check fails", async () => {
    let rejectPreview!: (error: Error) => void;
    renderWorkbench({
      officialWorkspaceError: "Folder storage is unavailable",
      officialWorkspaceCanResume: true, officialWorkspaceCanRestart: true,
      onRefreshOfficialWorkspacePreview: () => new Promise<void>((_resolve, reject) => { rejectPreview = reject; }),
    });
    expect(screen.getByRole("status").textContent).toContain("Checking project folder generation status...");
    rejectPreview(new Error("Preview unavailable"));
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("Folder storage is unavailable"));
    expect(screen.queryByRole("button", { name: "Resume generation" })).toBeNull();
  });

  it("blocks navigation clicks while the project folder workflow is running", () => {
    renderWorkbench({
      latestLtr: "DL-2026-06-001",
      activeMatrixPreview: confirmedMatrixPreview,
      matrixAuthorityDraft: testPlanDraft,
      folderReady: true,
      officialWorkspaceCreating: true,
      officialWorkspaceProgressLabel: "Updating Application Form",
      officialWorkspacePreview: {
        project_id: "project-1",
        dl_number: "DL-2026-06-001",
        status: "completed",
        local_workspace_root: "D:/Projects",
        local_workspace_path: "D:/Projects/DL-2026-06-001",
        source_book_path: "D:/Projects/DL-2026-06-001/Source Book",
        template_path: "D:/Template/DL-XXXX-YY-ZZZ project",
        official_project_folder_path:
          "D:/Projects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test",
        manifest_path: "D:/Projects/DL-2026-06-001/.connlab/manifest.json",
        template_root_mode: "template_root",
        blockers: [],
        warnings: [],
        planned_paths: [],
      },
      packagePreview: readyPackagePreview,
    });

    const dialog = screen.getByRole("dialog", {
      name: "Project folder update in progress",
    });
    expect(dialog).toBeTruthy();
    expect(dialog.textContent).toContain("Current step");
    expect(dialog.textContent).toContain("Updating Application Form");
    expect(dialog.textContent).not.toContain("Keep this page open until the operation finishes.");
    expect(dialog.textContent).not.toContain("Updating Customer Feedback Form");
    expect(dialog.textContent).not.toContain("Updating Fee Form");
    expect(screen.getByRole("button", { name: "Create folder" })).toHaveProperty(
      "disabled",
      true
    );
  });
});

it.each([
  "[Stage: folder_fee_form; Diagnostic ID: plain-stage]",
  "[Windows error: 5; Stage: folder_fee_form; Diagnostic ID: windows-error]",
  "[Office HRESULT: -2147467259; Stage: folder_fee_form; Diagnostic ID: office-error]",
])("keeps %s behind collapsed diagnostic details", async (diagnostic) => {
  const user = userEvent.setup();
  renderWorkbench({ officialWorkspaceError: `Fee Form is unavailable. ${diagnostic}` });
  const alert = screen.getByRole("alert");
  expect(within(alert).getByText("Fee Form is unavailable.").textContent).toBe("Fee Form is unavailable.");
  const details = within(alert).getByText("Diagnostic details").closest("details");
  expect(details).toHaveProperty("open", false);
  await user.click(within(alert).getByText("Diagnostic details"));
  expect(details).toHaveProperty("open", true);
  expect(within(details!).getByText(diagnostic)).toBeTruthy();
});

it("explains the saved legacy folder archive failure without exposing its diagnostic suffix", () => {
  renderWorkbench({ officialWorkspaceError:
    "Windows denied access to the existing project folder. Check permissions or file locks, then resume, or start a new generation and choose a rebuild option after resolving file access. [Windows error: 5; Stage: folder_workspace; Diagnostic ID: saved-operation]" });
  const alert = screen.getByRole("alert");
  const guidance = within(alert).getByText(/could not be moved to History/);
  expect(guidance.textContent).toContain("documents opened from this folder");
  expect(guidance.textContent).toContain("File Explorer windows or tabs");
  expect(guidance.textContent).toContain("subfolders");
  expect(guidance.textContent).toContain("Create folder again");
  expect(guidance.textContent).toContain("permission");
  expect(guidance.textContent).not.toMatch(/Windows error|Diagnostic ID|Stage:/);
  expect(within(alert).getByText("Diagnostic details").closest("details")).toHaveProperty("open", false);
});

it("does not reinterpret unrelated permission errors or hide ordinary bracketed guidance", () => {
  const message = "Folder storage is unavailable. [Check access permissions] [Stage: inspect folder]";
  renderWorkbench({ officialWorkspaceError: message });
  const alert = screen.getByRole("alert");
  expect(within(alert).getByText(message)).toBeTruthy();
  expect(within(alert).queryByText("Diagnostic details")).toBeNull();
  expect(alert.textContent).not.toContain("History");
});

it("does not treat a generic Windows error 5 as a folder archive failure", () => {
  renderWorkbench({ officialWorkspaceError: "Folder storage is unavailable. [Windows error: 5; Stage: folder_test_record; Diagnostic ID: other-operation]" });
  const alert = screen.getByRole("alert");
  expect(within(alert).getByText("Folder storage is unavailable.")).toBeTruthy();
  expect(alert.textContent).not.toContain("File Explorer");
  expect(alert.textContent).not.toContain("History");
});

it.each(["ready", "completed"] as const)("keeps %s folder preflight details out of the normal Workbench", (status) => {
  renderWorkbench({ activeMatrixPreview: confirmedMatrixPreview, officialWorkspacePreview: {
    ...folderReview().preview.workspace_preview, project_id: project.project_id, status,
    file_preflight: { directory_status: "ready", package_ready: false, items: [
      { key: "test_record", label: "Test Record", status: "ready", action: "generate", message: "Ready to generate." },
      { key: "ir_dwv_record", label: "IR&DWV blank record", status: "current", action: "skip", message: "Confirm explicit measurement pairs in Matrix Editor first." },
      { key: "fee_form", label: "Fee Form", status: "current", action: "skip", message: "Fee Form is already current." },
      { key: "application_form", label: "Application Form", status: "waiting", action: "wait", message: "After materials are collected." },
    ] },
  } });
  expect(screen.queryByLabelText("Create folder outputs")).toBeNull();
  expect(screen.queryByText("Files created with folder")).toBeNull();
  expect(screen.queryByText("Confirm explicit measurement pairs in Matrix Editor first.")).toBeNull();
  expect(screen.queryByText("Ready to generate.")).toBeNull();
  expect(screen.queryByText("Fee Form is already current.")).toBeNull();
  expect(screen.queryByText("After materials are collected.")).toBeNull();
});

it("shows an actual generation failure while omitting ready and skipped file details", () => {
  const guidance = "IR/DWV form could not be generated. Check the configured template in Settings.";
  renderWorkbench({ activeMatrixPreview: confirmedMatrixPreview,
    officialWorkspaceError: `${guidance} [Windows error: 5; Stage: folder_llcr_cr_records; Diagnostic ID: failed-generation]`,
    officialWorkspacePreview: { ...folderReview().preview.workspace_preview, project_id: project.project_id, status: "completed",
      file_preflight: { directory_status: "completed", package_ready: true, items: [
        { key: "test_record", label: "Test Record", status: "ready", action: "generate", message: "Ready to generate." },
        { key: "cr_record", label: "CR blank record", status: "current", action: "skip", message: "Confirm explicit Test points first." },
      ] } },
  });
  const alert = screen.getByRole("alert");
  expect(within(alert).getByText(guidance)).toBeTruthy();
  expect(within(alert).getByText("Diagnostic details").closest("details")).toHaveProperty("open", false);
  expect(screen.queryByText("Files created with folder")).toBeNull();
  expect(screen.queryByText("Ready to generate.")).toBeNull();
  expect(screen.queryByText("Confirm explicit Test points first.")).toBeNull();
});

it("does not duplicate the operation status with a permanent readiness panel", async () => {
  renderWorkbench({ officialWorkspacePreview: {
    ...folderReview().preview.workspace_preview,
    file_preflight: { directory_status: "ready", package_ready: false, items: [
      { key: "fee_form", label: "Fee Form", status: "blocked", action: "blocked", message: "Fee template is missing." },
      { key: "test_status", label: "Test Status", status: "ready", action: "generate", message: "Ready to generate." },
    ] },
  } });
  expect(screen.queryByText(/Project folder readiness/)).toBeNull();
  expect(screen.queryByRole("button", {name: /retry this|retry failed/i})).toBeNull();
});

function folderReview() {
  return {
    operationId: null, resumeRebuild: false,
    preview: { expected_context: "reviewed-token", recovery: null, workspace_preview: {
      project_id: "project-1", dl_number: "DL-001", status: "exists" as const,
      local_workspace_root: "D:/Projects", local_workspace_path: "D:/Projects/DL-001",
      source_book_path: "D:/Projects/DL-001/Source Book", template_path: "D:/Template",
      official_project_folder_path: "D:/Projects/DL-001/Official",
      manifest_path: "D:/Projects/DL-001/.connlab/manifest.json", template_root_mode: "template_root" as const,
      blockers: [], warnings: [], planned_paths: [], conflict_paths: ["D:/Projects/DL-001/Official"],
    } },
  };
}

function renderWorkbench(
  overrides: Partial<ProjectRuntimeConsoleModel> = {},
  projectOverrides: Partial<Project> = {},
  callbacks: Partial<Pick<
    ProjectWorkbenchLayoutPropsForTest,
    "onBack" | "onOpenMatrixEditor" | "onOpenFeeEvaluation"
    | "onOpenBasicInformation" | "onOpenReportWorkspace" | "onOpenSettings"
  >> = {},
  wrapper?: ComponentType<{ children: ReactNode }>
): ReturnType<typeof render> {
  const currentProject = { ...project, ...projectOverrides };
  return render(
    <ProjectWorkbenchLayout
      runtimeModel={buildRuntimeModel(overrides, currentProject)}
      project={currentProject}
      onBack={callbacks.onBack ?? vi.fn()}
      onOpenMatrixEditor={callbacks.onOpenMatrixEditor ?? vi.fn()}
      onOpenFeeEvaluation={callbacks.onOpenFeeEvaluation ?? vi.fn()}
      onOpenBasicInformation={callbacks.onOpenBasicInformation ?? vi.fn()}
      onOpenReportWorkspace={callbacks.onOpenReportWorkspace ?? vi.fn()}
      onOpenSettings={callbacks.onOpenSettings ?? vi.fn()}
    />,
    { wrapper }
  );
}

function AppShellWrapper({ children }: { children: ReactNode }): ReactElement {
  return (
    <AppShell activeRoute="workbench" interactionLocked={false}>
      {children}
    </AppShell>
  );
}

/**
 * Guards the top-bar slot contract. Every other case in this file renders the layout on its own and
 * therefore takes the in-place fallback branch, so without these two cases nothing pins where the
 * command bar actually lands.
 */
describe("ProjectWorkbenchLayout top bar action slot", () => {
  it.each([false, true])("places a single folder shortcut beside Workspace with active Matrix=%s", async (hasMatrix) => {
    const open = vi.fn();
    renderWorkbench({
      activeMatrixPreview: hasMatrix ? confirmedMatrixPreview : null,
      onOpenLocalProjectFolder: open,
    }, {}, {}, AppShellWrapper);
    const slot = screen.getByRole("heading", { name: "Workspace" }).parentElement!;
    const shortcut = within(slot).getByRole("button", { name: "Open project folder" });
    expect(shortcut.textContent).toBe("");
    expect(shortcut.title).toContain("D:/Test Project/DL-2026-06-001");
    expect(screen.queryByRole("heading", { name: "Project folder" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Open" })).toBeNull();
    await userEvent.click(shortcut);
    expect(open).toHaveBeenCalledOnce();
  });

  it.each([false, true])("places Close project first in the bottom dock with active Matrix=%s and retains confirmation", async (hasMatrix) => {
    const onCloseLifecycle = vi.fn().mockResolvedValue(undefined);
    renderWorkbench({
      activeMatrixPreview: hasMatrix ? confirmedMatrixPreview : null,
      onCloseLifecycle,
    }, {}, {}, AppShellWrapper);
    const user = userEvent.setup();
    const banner = within(screen.getByLabelText("Page actions"));
    const dock = screen.getByRole("region", {name: "Project lifecycle"});
    expect(banner.queryByRole("button", {name: "Close project"})).toBeNull();
    const close = within(dock).getByRole("button", {name: "Close project"});
    expect(within(dock).getAllByRole("button")[0]).toBe(close);
    expect(screen.getAllByRole("button", {name: "Close project"})).toHaveLength(1);
    expect(dock.classList.contains("is-compact-bottom")).toBe(true);
    await user.click(close);
    expect(onCloseLifecycle).not.toHaveBeenCalled();
    await user.click(within(screen.getByRole("dialog")).getByRole("button", {name: "Cancel"}));
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(close);
    await user.click(within(screen.getByRole("dialog")).getByRole("button", {name: "Close project"}));
    expect(onCloseLifecycle).toHaveBeenCalledWith("completed", "");
  });

  it("renders the workbench command bar inside the shell slot when the app shell is mounted", () => {
    renderWorkbench({}, {}, {}, AppShellWrapper);

    const slot = document.querySelector<HTMLElement>("[data-top-bar-actions]");
    expect(slot).not.toBeNull();
    expect(slot?.querySelector('[aria-label="Project Workbench actions"]')).toBeTruthy();
    expect(document.querySelector(".runtime-console-shell > .runtime-console-topbar")).toBeNull();
  });

  it("renders the workbench command bar in place when no shell slot is mounted", () => {
    renderWorkbench();

    expect(document.querySelector("[data-top-bar-actions]")).toBeNull();
    expect(
      screen.getByLabelText("Project Workbench actions").closest(".runtime-console-topbar")
    ).not.toBeNull();
  });
});

type ProjectWorkbenchLayoutPropsForTest = Parameters<typeof ProjectWorkbenchLayout>[0];

function buildRuntimeModel(
  overrides: Partial<ProjectRuntimeConsoleModel>,
  currentProject: Project = project
): ProjectRuntimeConsoleModel {
  return {
    basicWorkspace: basicDirectory(),
    onResumeLegacyWorkspace: vi.fn().mockResolvedValue(undefined),
    officialWorkspaceCanResume: Boolean(overrides.officialWorkspaceError),
    baselineItems: [],
    error: null,
    folderReady: false,
    folderResources: {
      outputRoot: null,
      template: null,
    },
    latestLtr: "DL-2026-06-001",
    activeMatrixPreview: null,
    activeConfirmedMatrixLoading: false,
    activeConfirmedMatrixError: null,
    confirmedFeeLatest: {
      status: "current",
      current_confirmed_matrix_id: "CM1",
      current_confirmed_revision: 1,
      current_fee_rule_version_id: "fee-rule-1",
      confirmed_fee: null,
    },
    matrixAuthorityDraft: null,
    matrixCandidateDraft: null,
    matrixDraft: null,
    matrixEditorDraft: null,
    matrixDraftError: null,
    matrixDraftLoading: false,
    message: null,
    packagePreview: null,
    packagePreviewError: null,
    packagePreviewLoading: false,
    project: currentProject,
    projectId: currentProject.project_id,
    section2SyncError: null,
    section2SyncLoading: false,
    section2SyncPreview: null,
    section2SyncSyncing: false,
    officialWorkspacePreview: null,
    officialWorkspaceLoading: false,
    officialWorkspaceCreating: false,
    officialWorkspaceProgressLabel: null,
    officialWorkspaceError: null,
    officialWorkspaceResult: null,
    officialFolderCheckPreview: null,
    officialFolderCheckLoading: false,
    officialFolderCheckRepairing: false,
    officialFolderCheckError: null,
    officialFolderRepairResult: null,
    publicDriveUploadPreview: null,
    publicDriveUploadLoading: false,
    publicDriveUploading: false,
    publicDriveUploadError: null,
    publicDriveUploadResult: null,
    publicFolderWorkflowContext: {
      project_id: currentProject.project_id,
      auto_sync_enabled: false,
      sync_locked: false,
      submitted_at: null,
      public_root: "D:/PublicProject",
      public_root_class: "open",
      public_folder_year: 2026,
      year_source: "project",
      year_evidence: "created_on",
      local_official_folder_path: "D:/Test Project/DL-2026-06-001",
      local_official_folder_available: true,
      public_open_path: "D:/PublicProject/Open/2026/DL-2026-06-001",
      public_closed_path: "D:/PublicProject/Closed/2026/DL-2026-06-001",
      blockers: [],
      warnings: [],
    },
    publicFolderWorkflowContextLoading: false,
    publicFolderWorkflowContextError: null,
    publicFolderWorkflowPreviews: { sync: null, submit: null, pull: null },
    publicFolderWorkflowResults: { sync: null, submit: null, pull: null },
    publicFolderWorkflowBusyOperation: null,
    publicFolderWorkflowConfirmingOperation: null,
    publicFolderWorkflowFeedbackOperation: null,
    publicFolderWorkflowError: null,
    publicFolderWorkflowMessage: null,
    publicFolderWorkflowAutoSyncBusy: false,
    requestMaterialPreview: null,
    requestMaterialLoading: false,
    requestMaterialCollecting: false,
    requestMaterialError: null,
    lifecycle:
      currentProject.status === "cancelled"
        ? lifecycleResponse({
            lifecycle_state: "stopped",
            status: "cancelled",
            status_label: "Stopped",
            readonly: true,
            allowed_actions: ["activate"],
          })
        : lifecycleResponse(),
    lifecycleLoading: false,
    lifecycleError: null,
    basicInformation: null,
    basicInformationLoading: false,
    basicInformationError: null,
    onFolderCreated: vi.fn(),
    onRefreshLifecycle: vi.fn(),
    onActivateLifecycle: vi.fn(),
    onCloseLifecycle: vi.fn(),
    outputStatusSummary: null,
    onRefreshPackagePreview: vi.fn(),
    onRefreshOfficialWorkspacePreview: vi.fn(),
    onUpdateOfficialWorkspace: vi.fn().mockResolvedValue(undefined),
    onCreateOfficialWorkspace: vi.fn(),
    onRefreshOfficialFolderCheck: vi.fn(),
    onRefreshRequiredForms: vi.fn(),
    onRepairOfficialFolderStructure: vi.fn(),
    onRefreshPublicDriveUploadPreview: vi.fn(),
    onRefreshPublicFolderWorkflowContext: vi.fn(),
    onSetPublicFolderWorkflowAutoSync: vi.fn(),
    onOpenLocalProjectFolder: vi.fn(),
    onPreviewPublicFolderWorkflowOperation: vi.fn(),
    onConfirmPublicFolderWorkflowOperation: vi.fn(),
    onCancelPublicFolderWorkflowOperation: vi.fn(),
    onRefreshBasicInformation: vi.fn(),
    onUploadPublicDriveProjectFolder: vi.fn(),
    onRefreshRequestMaterial: vi.fn(),
    onCollectRequestMaterial: vi.fn(),
    onRefreshSection2Sync: vi.fn(),
    onSyncSection2: vi.fn(),
    versionStatus: {
      upstream: [],
      downstream: [],
    },
    ...overrides,
  } as ProjectRuntimeConsoleModel;
}

const project: Project = {
  project_id: "2cd4b0e7ff6f4df99448c9ffdd78629f",
  product_name: "Connector Sample",
  requestor: "Lab User",
  status: "active",
};

function lifecycleResponse(
  overrides: Partial<ProjectLifecycleResponse> = {}
): ProjectLifecycleResponse {
  return {
    project_id: project.project_id,
    lifecycle_state: "active",
    closure_type: null,
    status_label: "Active",
    readonly: false,
    allowed_actions: ["stop", "close"],
    status: "active",
    stopped_at: null,
    stopped_reason: null,
    closed_at: null,
    closed_reason: null,
    completion_summary: null,
    warnings: [],
    ...overrides,
  };
}

const confirmedBasicInformation: ProjectBasicInformationResponse = {
  project_id: "P1",
  status: "confirmed",
  draft: {
    values: {
      dl_number: "DL-2026-05-011",
      project_type: "NPD",
      product_description: "Coolpower HDF",
      description_pn: "HDF-34",
      test_item: "Qualification Testing",
      test_type: "Product/Process Qualification",
      test_type_in_sheet: "Qualification",
      requested_by: "MP Cao",
      location: "Dongguan",
      project_leader: "Even Yang",
      lab_performing_tests: "Dongguan",
      test_result: "In progress",
      failed_item: "None",
      sample_deposition: "Send Back",
      sub_contract: "Yes",
      test_fee: "1630.00",
      remarks_po: "PO-123",
    },
  },
  latest_confirmed: {
    record_id: "BASIC-1",
    project_id: "P1",
    status: "confirmed",
    version: 1,
    values: {
      dl_number: "DL-2026-05-011",
      project_type: "NPD",
      product_description: "Coolpower HDF",
      description_pn: "HDF-34",
      test_item: "Qualification Testing",
      test_type: "Product/Process Qualification",
      test_type_in_sheet: "Qualification",
      requested_by: "MP Cao",
      location: "Dongguan",
      project_leader: "Even Yang",
      lab_performing_tests: "Dongguan",
      test_result: "In progress",
      failed_item: "None",
      sample_deposition: "Send Back",
      sub_contract: "Yes",
      test_fee: "1630.00",
      remarks_po: "PO-123",
    },
    source_signature: "{}",
    created_at: "2026-06-20T09:00:00+00:00",
    updated_at: "2026-06-20T09:00:00+00:00",
    confirmed_at: "2026-06-20T09:00:00+00:00",
    confirmed_by: "Lab User",
  },
  field_suggestions: {},
  changed_source_fields: [],
  missing_required_fields: [],
  missing_required_labels: [],
  blockers: [],
  warnings: [],
};

const testPlanDraft: ProjectTestPlanDraft = {
  draft_id: "draft-1",
  project_id: project.project_id,
  source_document_path: "C:/Specs/spec.docx",
  source_document_name: "spec.docx",
  source_format: "docx",
  source_asset_id: null,
  source_case_id: null,
  source_draft_id: null,
  status: "draft",
  version: 1,
  payload: {
    groups: [],
    warnings: [],
    blockers: [],
  },
  created_at: "2026-06-11T00:00:00Z",
  updated_at: "2026-06-11T00:00:00Z",
  reviewed_at: null,
};

const noMatrixPreviewDraft: ProjectTestPlanDraft = {
  ...testPlanDraft,
  draft_id: "draft-preview-1",
  payload: {
    groups: [
      {
        group_key: "group-1",
        group_label: "1",
        sample_size: 1,
        steps: [
          {
            raw_token: "1",
            sequence: 1,
            test_item: "Visual Examination",
            method_summary: "EIA-364-18B",
            condition_summary: "10x min magnification",
            judgement_criteria: "No detrimental condition",
          },
        ],
      },
    ],
    warnings: [],
    blockers: [],
  },
};

const noMatrixInteractiveDraft: ProjectTestPlanDraft = {
  ...noMatrixPreviewDraft,
  draft_id: "draft-preview-interactive",
  payload: {
    groups: [
      {
        group_key: "group-1",
        group_label: "1",
        sample_size: 1,
        steps: [
          {
            raw_token: "1",
            sequence: 1,
            test_item: "Visual Examination",
            method_summary: "EIA-364-18B",
            condition_summary: "10x min magnification",
            judgement_criteria: "No detrimental condition",
          },
          {
            raw_token: "2",
            sequence: 2,
            test_item: "Contact Resistance",
            method_summary: "EIA-364-23",
            condition_summary: "Low level signal",
            judgement_criteria: "100 mOhm max",
          },
        ],
      },
    ],
    warnings: [],
    blockers: [],
  },
};

const readyPackagePreview: ProjectPackagePreview = {
  project_id: project.project_id,
  status: "ready",
  project_folder: {
    status: "ready",
    path: "C:/Projects/DL-2026-06-001",
    message: "Latest project folder is available.",
  },
  authority_context: {
    confirmed_matrix_id: "CM1",
    confirmed_revision: 1,
    matrix_source: "confirmed",
    project_matrix_draft_id: "D1",
    confirmed_fee_id: "CF1",
    confirmed_fee_revision: 1,
    confirmed_fee_status: "current",
  },
  required_items: [],
  optional_items: [],
  blockers: [],
  warnings: [],
};

const blockedPackagePreview: ProjectPackagePreview = {
  ...readyPackagePreview,
  status: "blocked",
  project_folder: {
    status: "blocked",
    path: null,
    message: "Create the project folder before previewing package targets.",
  },
  blockers: [
    "Create the project folder before previewing package targets.",
    "Confirm Fee before preparing the project package.",
  ],
  warnings: ["One Section 2 source date is missing."],
};

const feeBlockedPackagePreview: ProjectPackagePreview = {
  ...readyPackagePreview,
  status: "blocked",
  blockers: ["Confirm Fee before preparing the project folder."],
};

const folderTemplateBlockedPackagePreview: ProjectPackagePreview = {
  ...blockedPackagePreview,
  blockers: ["Enable project folder template in Settings."],
};

const customerFeedbackReadyPackagePreview: ProjectPackagePreview = {
  ...readyPackagePreview,
  required_items: [
    {
      key: "customer_feedback_form",
      label: "Customer Feedback form",
      status: "ready",
      message: "Customer Feedback form ready from package preview",
      target_path: "D:/Projects/DL-2026-06-001/Customer Feedback.docx",
    },
  ],
};

const readyRequestMaterialPreview: RequestMaterialPreview = {
  project_id: project.project_id,
  local_workspace_path: "D:/Projects/DL-2026-06-001",
  source_book_path: "D:/Projects/DL-2026-06-001/Source Book",
  official_project_folder_path:
    "D:/Projects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test",
  status: "ready",
  items: [
    {
      source_asset_id: "asset-1",
      source_asset_type: "application_form",
      source_role: "selected_application_form",
      source_name: "application.docx",
      source_path: "D:/Intake/application.docx",
      dedupe_key: "path:d:/intake/application.docx",
      target_area: "submitted_material",
      target_path:
        "D:/Projects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test/Submitted Material/application.docx",
      action: "copy",
      status: "planned",
      message: "Ready to copy.",
      review_required: false,
      size_bytes: 100,
      sha256: "a".repeat(64),
    },
  ],
  blockers: [],
  warnings: [],
};

const collectedRequestMaterialPreview: RequestMaterialPreview = {
  ...readyRequestMaterialPreview,
  status: "collected",
  items: readyRequestMaterialPreview.items.map((item) => ({
    ...item,
    status: "copied",
    message: "Copied.",
  })),
};

const missingOfficialFolderCheckPreview: OfficialFolderCheckPreview = {
  project_id: project.project_id,
  status: "missing",
  local_workspace_path: "D:/Projects/DL-2026-06-001",
  official_project_folder_path:
    "D:/Projects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test",
  required_folders: [
    {
      key: "photos",
      label: "Photos",
      kind: "folder",
      status: "missing",
      path:
        "D:/Projects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test/Photos",
      message: "Folder is missing.",
      repairable: true,
    },
  ],
  required_files: [
    {
      key: "submitted_material",
      label: "Submitted Material",
      kind: "file",
      status: "ready",
      path:
        "D:/Projects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test/Submitted Material/application.docx",
      message: "Confirmed collected files are present.",
      repairable: false,
    },
  ],
  blockers: [],
  warnings: [],
  next_action: "repair_folders",
};

const customerFeedbackDeferredOfficialFolderCheckPreview: OfficialFolderCheckPreview = {
  ...missingOfficialFolderCheckPreview,
  status: "ready",
  required_folders: [],
  required_files: [
    {
      key: "submitted_material",
      label: "Submitted Material",
      kind: "file",
      status: "ready",
      path:
        "D:/Projects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test/Submitted Material/application.docx",
      message: "Confirmed collected files are present.",
      repairable: false,
    },
    {
      key: "customer_feedback",
      label: "Customer Feedback form",
      kind: "file",
      status: "deferred",
      path: null,
      message: "Customer Feedback generation is handled by a later task.",
      repairable: false,
    },
  ],
  next_action: "none",
};

const readyRequiredFormsPreview: ProjectFolderRequiredFormsPreview = {
  project_id: project.project_id,
  status: "ready",
  official_project_folder_path:
    "D:/Projects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test",
  confirmed_matrix_id: "CM1",
  confirmed_revision: 1,
  confirmed_fee_id: "CF1",
  confirmed_fee_revision: 1,
  confirmed_fee_pricing_draft_edit_id: "fed-current",
  confirmed_basic_information_version: 1,
  confirmed_basic_information_source_signature_hash: "basic-hash",
  customer_feedback_template_path: "D:/Template/Customer Feedback.xlsx",
  items: [
    {
      key: "fee_form",
      label: "Fee Form",
      target_path:
        "D:/Projects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test/DL-2026-06-001_Fee_Form.xls",
      status: "ready",
      action: "generate",
      message: "Fee Form can be generated.",
    },
  ],
  blockers: [],
  warnings: [],
};

const basicInformationBlockedRequiredFormsPreview: ProjectFolderRequiredFormsPreview = {
  ...readyRequiredFormsPreview,
  status: "blocked",
  official_project_folder_path: null,
  confirmed_matrix_id: null,
  confirmed_revision: null,
  confirmed_fee_id: null,
  confirmed_fee_revision: null,
  confirmed_fee_pricing_draft_edit_id: null,
  confirmed_basic_information_version: null,
  confirmed_basic_information_source_signature_hash: null,
  customer_feedback_template_path: null,
  items: [],
  blockers: ["Confirm Basic Information before generating Project Folder outputs."],
};

function confirmedFeeLatest(
  status: ConfirmedFeeLatestResponse["status"],
  options: { feeReviewRequiredCount?: number } = {}
): ConfirmedFeeLatestResponse {
  return {
    status,
    current_confirmed_matrix_id: "CM1",
    current_confirmed_revision: 1,
    current_fee_rule_version_id: "fee-rule-1",
    fee_review_required_count: options.feeReviewRequiredCount ?? 0,
    confirmed_fee:
      status === "missing"
        ? null
        : {
            confirmed_fee_id: "CF1",
            project_id: project.project_id,
            confirmed_fee_revision: 1,
            confirmed_matrix_id: "CM1",
            confirmed_revision: 1,
            fee_rule_version_id: "fee-rule-1",
            pricing_draft_edit_id:
              status === "current" ? "fed-current" : "fed-old",
            pricing_effective_from: null,
            summary: {
              testing_fee_total: "100.00",
              working_hours: "1.0",
              lab_manpower_cost: "50",
              external_cost: "0",
              grand_cost: "150.00",
            },
            confirmed_by: "Lab User",
            confirmed_at: "2026-06-15T00:00:00+00:00",
            confirmation_note: null,
          },
  };
}

const readyPublicDriveUploadPreview: PublicDriveUploadPreview = {
  project_id: project.project_id,
  status: "ready",
  local_official_folder_path:
    "D:/Projects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test",
  public_project_folder_path:
    "D:/PublicProjects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test",
  items: [
    {
      kind: "file",
      relative_path: "Submitted Material/application.docx",
      local_path:
        "D:/Projects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test/Submitted Material/application.docx",
      public_path:
        "D:/PublicProjects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test/Submitted Material/application.docx",
      action: "add",
      status: "ready",
      message: "Ready to add.",
    },
    {
      kind: "directory",
      relative_path: "Photos",
      local_path:
        "D:/Projects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test/Photos",
      public_path:
        "D:/PublicProjects/DL-2026-06-001/DL-2026-06-001 Connector Qualification test/Photos",
      action: "skip",
      status: "current",
      message: "Already exists.",
    },
  ],
  blockers: [],
  warnings: [],
  counts: {
    add: 1,
    update: 0,
    skip: 1,
    conflict: 0,
    deferred: 0,
  },
  next_action: "upload",
};

const outputStatusSummary: ProjectOutputStatusSummary = {
  project_id: project.project_id,
  active_draft_id: "draft-1",
  active_draft_version: 3,
  items: [
    {
      output_kind: "test_record_form",
      status: "current",
      output_path: "D:/Projects/DL-2026-06-001/Test Record.docx",
      source: "system_generated",
      draft_id: "draft-1",
      draft_version: 3,
      reason: "Generated from active Matrix.",
      updated_at: "2026-06-27T08:00:00Z",
    },
  ],
};

const confirmedMatrixPreview: ConfirmedMatrixTestRecordPreview = {
  confirmed_matrix_id: "CM1",
  project_id: project.project_id,
  preview_status: "ready",
  groups: [],
};
