import { describe, expect, it } from "vitest";
import type { ProjectFolderRequiredFormsPreview, PublicFolderWorkflowResult } from "../../api/client";
import {
  deriveProjectFolderTasks,
  selectCurrentProjectFolderTaskKey,
  selectProjectFolderOneClickBlocker,
} from "./projectFolderTaskSelectors";
import type { WorkbenchVersionStatus } from "./projectWorkbenchVersionSelectors";

describe("deriveProjectFolderTasks", () => {
  it("offers opening an existing public folder without requiring a new sync", () => {
    const input = readyInput();
    expect(deriveProjectFolderTasks(input)[1].folderShortcut?.available).toBe(false);
    const context = { ...input.publicFolderWorkflowContext!, public_open_folder_available: true };
    expect(deriveProjectFolderTasks({ ...input, publicFolderWorkflowContext: context })[1].folderShortcut?.available).toBe(true);
  });
  it("shows only the first missing directory on its own operation", () => {
    const first = "Required public directory is missing or not a folder: D:/PublicProject/Open. Check or create it manually.";
    const second = "Required public directory is missing or not a folder: D:/PublicProject/Open/2026. Check or create it manually.";
    const input = readyInput();
    const tasks = deriveProjectFolderTasks({ ...input,
      publicFolderWorkflowPreviews: { sync: { operation_type: "sync", status: "blocked", blockers: [first, second], conflicts: [], warnings: [], items: [], required_confirmations: [] } as never, submit: null, pull: null },
      publicFolderWorkflowMessage: first,
    });
    expect(tasks[1].detailMessages).toEqual([first]);
    expect(tasks[1].actionTarget).toBe("public_folder_workflow_sync");
    expect(tasks[2].detailMessages).toEqual([]);
    expect(tasks[3].detailMessages).toEqual([]);
  });
  it("summarizes copied files and identifies conflicts and recoverable backups", () => {
    const item = (relative_path: string, action: string, status: string) => ({
      relative_path, action, status, kind: "file", local_path: null, public_path: null, message: null,
    });
    const result = {
      project_id: "project-1", operation_id: "op", operation_type: "sync", status: "partial",
      counts: { add: 2, update: 1, conflict: 1, skip: 1 }, errors: [], preview: {},
      items: [item("a.txt", "add", "completed"), item("b.txt", "add", "completed"),
        item("c.txt", "skip", "current"), item("d.txt", "conflict", "conflict"), {...item("e.txt", "update", "completed"), message:"Backup: archived/e.txt"}],
    } as PublicFolderWorkflowResult;
    const input = readyInput();
    const tasks = deriveProjectFolderTasks({
      ...input, publicFolderWorkflowContext: { ...input.publicFolderWorkflowContext!, public_open_folder_available: true },
      publicFolderWorkflowResults: { sync: result, submit: null, pull: null },
    });
    expect(tasks[1].folderShortcut?.available).toBe(true);
    expect(tasks[1].detailMessages).toEqual(expect.arrayContaining([
      expect.stringContaining("2 added · 1 replaced · 1 unchanged · 1 conflicts"),
      expect.stringContaining("History\\Sync backups"), expect.stringContaining("d.txt"),
    ]));
  });
  it("uses refreshed conflict facts without duplicating outcomes or inventing a restore action", () => {
    const input = readyInput();
    const item = {kind:"file", action:"conflict", status:"conflict", relative_path:"A/report.pdf",
      local_path:"D:/A/report.pdf", public_path:"N:/A/report.pdf", message:"backend detail", reason:"public_missing", restore_token:"old"};
    const preview = {project_id:"project-1", operation_type:"sync", status:"conflict", preview_hash:"hash", warnings:[],
      required_confirmations:[], items:[{...item, reason:"content_differs", restore_token:null}], blockers:[], conflicts:["backend detail"]} as never;
    const result = {project_id:"project-1", operation_id:"op", operation_type:"sync", status:"partial",
      counts:{add:1, conflict:1}, items:[item], errors:[], preview} as never;
    const row = deriveProjectFolderTasks({...input, publicFolderWorkflowPreviews:{sync:preview,submit:null,pull:null},
      publicFolderWorkflowResults:{sync:result,submit:null,pull:null}})[1];
    expect(row.syncReview?.items).toMatchObject([{reason:"content_differs", restore_token:null}]);
    expect(row.detailMessages?.join(" ")).not.toMatch(/backend detail|核对冲突文件的两个版本/);
    const onlyPreview = deriveProjectFolderTasks({...input, publicFolderWorkflowPreviews:{sync:preview,submit:null,pull:null}})[1];
    expect(onlyPreview.syncReview?.items).toHaveLength(1);
    expect(onlyPreview.blockers).not.toContain("backend detail");
  });

  it.each([false, true])("retains individual conflict details outside the displayed review (blocked %s)", blocked => {
    const input = readyInput();
    const missing = {kind:"file", action:"conflict", status:"conflict", relative_path:"first.pdf", reason:"public_missing", message:"Missing copy"};
    const differs = {...missing, relative_path:"second.pdf", reason:"content_differs", message:"Both versions changed"};
    const preview = {project_id:"project-1",operation_type:"sync",status:"partial",preview_hash:"fresh",items:[missing],
      blockers:blocked ? ["Check access"] : [],conflicts:[],warnings:[],required_confirmations:[]} as never;
    const result = {project_id:"project-1",operation_id:"op",operation_type:"sync",status:"partial",
      counts:{conflict:2},items:[missing,differs],errors:["second.pdf: Both versions changed","Other error"],preview} as never;
    const task = deriveProjectFolderTasks({...input, publicFolderWorkflowPreviews:{sync:preview,submit:null,pull:null},
      publicFolderWorkflowResults:{sync:result,submit:null,pull:null}})[1];
    expect(task.syncReview?.items.length ?? 0).toBe(blocked ? 0 : 1);
    expect(task.detailMessages?.filter(message => message.includes("first.pdf"))).toHaveLength(blocked ? 1 : 0);
    expect(task.error).toBe("Sync completed with issues. Review the file details before retrying.");
    expect(task.detailMessages?.filter(message => message.includes("second.pdf"))).toEqual(["Skipped second.pdf · Both versions changed"]);
    expect(task.technicalMessages).toEqual(["Other error"]);
  });

  it("separates one failed file and its copy step from the technical diagnostic", () => {
    const item = { relative_path: "Submitted Material/request.docx", kind: "file", action: "conflict", status: "conflict",
      message: "Could not copy the file to Public Open." };
    const error = "Submitted Material/request.docx: [WinError 3] The system cannot find the path specified.";
    const result = { operation_type: "sync", status: "failed", counts: { conflict: 1 },
      items: [item], errors: [error], preview: {} } as never;
    const task = deriveProjectFolderTasks({ ...readyInput(),
      publicFolderWorkflowResults: { sync: result, submit: null, pull: null },
    })[1];

    expect(task.error).toBe("Sync failed. Review the file details before retrying.");
    expect(task.detailMessages).toEqual([
      "Sync failed · 0 added · 0 replaced · 0 unchanged · 1 conflicts.",
      "Skipped Submitted Material/request.docx · Could not copy the file to Public Open.",
    ]);
    expect(task.technicalMessages).toEqual([error]);
  });

  it("reports an up-to-date sync without repeating messages in other operations", () => {
    const input = readyInput();
    const preview = { operation_type: "sync", status: "current", blockers: [], conflicts: [], warnings: [], items: [], required_confirmations: [] } as never;
    const tasks = deriveProjectFolderTasks({ ...input, publicFolderWorkflowPreviews: { sync: preview, submit: null, pull: null } });
    expect(tasks[1].detailMessages?.join(" ")).toContain("Already up to date");
    expect(tasks[2].detailMessages).toEqual([]);
    expect(tasks[3].detailMessages).toEqual([]);
  });

  it("shows the actual required file and keeps the selected replacement in its review list", () => {
    const requiredPath = "Submitted Material/Confirmed request.pdf";
    const replacementPath = "Submitted Material/Reviewed test record.docx";
    const submit = {
      operation_type: "submit", project_id: "project-1", status: "ready", blockers: [], conflicts: [], warnings: [],
      material_candidates: [{relative_path: replacementPath, label: "Test Record"}], selected_material_paths: [replacementPath],
      items: [requiredPath, replacementPath].map(relative_path => ({kind: "file", status: "ready", relative_path})),
    } as never;
    const row = deriveProjectFolderTasks({...readyInput(),
      publicFolderWorkflowPreviews: {sync: null, submit, pull: null},
      publicFolderWorkflowConfirmingOperation: "submit",
    })[2];

    expect(row.detailMessages).toEqual([`Included · ${requiredPath}`]);
    expect(row.submitMaterials?.selectedPaths).toEqual([replacementPath]);
  });
  it("shows a repeated approval blocker once and identifies every public file to review", () => {
    const blocker = "Complete final delivery checks in Report Workbench before submitting.";
    const message = "Public Open file is not managed by ConnLab.";
    const files = ["report.docx", "Test results/record.xlsx"];
    const preview = { operation_type: "submit", status: "blocked", blockers: [blocker],
      conflicts: [message, message], warnings: [], required_confirmations: [],
      items: files.map(relative_path => ({kind: "file", status: "conflict", relative_path, message})),
    } as never;
    const task = deriveProjectFolderTasks({...readyInput(),
      publicFolderWorkflowPreviews: {sync: null, submit: preview, pull: null},
      publicFolderWorkflowFeedbackOperation: "submit",
      publicFolderWorkflowMessage: blocker,
    })[2];

    expect(task.blockers).toEqual([blocker]);
    expect(task.detailMessages).toEqual([blocker, message, ...files]);
  });

  it("shows the actual local save destination while reviewing a Closed copy", () => {
    const target = "D:/Test Project/DL-2026-06-001 - Pull Closed (2)";
    const preview = {operation_type: "pull", status: "ready", target_path: target,
      blockers: [], conflicts: [], warnings: [], required_confirmations: [],
    } as never;
    const task = deriveProjectFolderTasks({...readyInput(),
      publicFolderWorkflowPreviews: {sync: null, submit: null, pull: preview},
      publicFolderWorkflowConfirmingOperation: "pull",
    })[3];

    expect(task.context).toBe("Save to " + target);
    expect(task.confirmLabel).toBe("Save Local Copy");
  });

  it("keeps the original move reachable after an interrupted submission", () => {
    const input = readyInput();
    const rows = deriveProjectFolderTasks({ ...input,
      publicFolderWorkflowContext: { ...input.publicFolderWorkflowContext!, sync_locked: true,
        closed_archive_status: "blocked", submit_resume_available: true, blockers: ["Interrupted move"] },
      publicFolderWorkflowConfirmingOperation: "submit",
    });
    expect(rows[1].dockActionDisabledReason).toContain("Closed could not be verified");
    expect(rows[2].dockActionDisabledReason).toBeUndefined();
    expect(rows[2].actionTarget).toBe("public_folder_workflow_submit");
    expect(rows[2].confirmLabel).toBe("Finish Move");
  });

  it("reports a completed sync", () => {
    const input = readyInput();
    const result = { operation_type: "sync", status: "completed", counts: { add: 1 }, errors: [], items: [], preview: {} } as never;
    const tasks = deriveProjectFolderTasks({ ...input, publicFolderWorkflowResults: { sync: result, submit: null, pull: null } });
    expect(tasks[1].detailMessages?.join(" ")).toContain("1 added");
  });
  it("returns the quiet four-operation Folder Actions model", () => {
    const tasks = deriveProjectFolderTasks(readyInput());

    expect(tasks.map((task) => task.title)).toEqual([
      "Project folder",
      "Sync to Open",
      "Move to Closed",
      "Backup Closed",
    ]);
    expect(tasks.map((task) => task.actionLabel)).toEqual([
      "Open",
      "同步到公共目录",
      "Submit",
      "Pull",
    ]);
    expect(tasks.map((task) => task.iconName)).toEqual([
      "folder",
      "cloud-sync",
      "folder-move",
      "download",
    ]);
    expect(tasks.map((task) => task.context)).toEqual([
      "D:/Test Project/DL-2026-06-001",
      "D:/PublicProject/Open/2026/DL-2026-06-001",
      "Preview required before moving the package.",
      "D:/PublicProject/Closed/2026/DL-2026-06-001 · keep local history",
    ]);
    expect(selectCurrentProjectFolderTaskKey(tasks)).toBe("project_folder");
  });

  it("wires workflow operations as preview-first actions", () => {
    const tasks = deriveProjectFolderTasks(readyInput());

    expect(tasks.map((task) => task.actionTarget)).toEqual([
      "project_folder_open",
      "public_folder_workflow_sync",
      "public_folder_workflow_submit",
      "public_folder_workflow_pull",
    ]);
  });

  it("does not expose old readiness or public upload vocabulary", () => {
    const text = JSON.stringify(deriveProjectFolderTasks(readyInput()));

    expect(text).not.toMatch(
      /Request material|Source Book|Public drive upload|Ready to upload|Already current|Upload to public drive|Refresh public-drive preview|Partial|Waiting|Not current/
    );
  });

  it("keeps incomplete forms independent of available folder actions", () => {
    const tasks = deriveProjectFolderTasks({
      ...readyInput(),
      requiredFormsPreview: basicInformationBlockedRequiredFormsPreview,
    });

    expect(selectProjectFolderOneClickBlocker(tasks, true)).toBeNull();
    expect(tasks[0].actionTarget).toBe("project_folder_open");
    expect(tasks[1].actionTarget).toBe("public_folder_workflow_sync");
    expect(selectProjectFolderOneClickBlocker(tasks, false)).toBeNull();
  });

  it("uses a short unavailable blocker before the folder exists", () => {
    const tasks = deriveProjectFolderTasks({
      ...readyInput(),
      folderReady: false,
      publicFolderWorkflowContext: {
        ...readyInput().publicFolderWorkflowContext,
        local_official_folder_path: null,
      },
    });

    expect(tasks[0].title).toBe("Project folder");
    expect(tasks[0].context).toBe("Project folder is not available yet.");
    expect(tasks[0].blockers[0]).toBe("Project folder is not available yet.");
    expect(tasks.slice(1).map((task) => task.actionTarget)).toEqual([null, null, null]);
    expect(tasks.slice(1).flatMap((task) => task.blockers)).toEqual([
      "Project folder is not available yet.",
      "Project folder is not available yet.",
      "Project folder is not available yet.",
    ]);
  });

  it("does not require legacy folderReady for project folder Open", () => {
    const tasks = deriveProjectFolderTasks({
      ...readyInput(),
      folderReady: false,
    });

    expect(tasks[0]).toMatchObject({
      title: "Project folder",
      context: "D:/Test Project/DL-2026-06-001",
      actionLabel: "Open",
      actionTarget: "project_folder_open",
      blockers: [],
    });
  });

  it("disables project folder Open when workflow context has no local path", () => {
    const tasks = deriveProjectFolderTasks({
      ...readyInput(),
      publicFolderWorkflowContext: {
        ...readyInput().publicFolderWorkflowContext,
        local_official_folder_path: null,
      },
    });

    expect(tasks[0]).toMatchObject({
      title: "Project folder",
      context: "Project folder is not available yet.",
      actionTarget: null,
      blockers: ["Project folder is not available yet."],
    });
  });

  it("disables project folder Open when a recorded local path is no longer available", () => {
    const tasks = deriveProjectFolderTasks({
      ...readyInput(),
      publicFolderWorkflowContext: {
        ...readyInput().publicFolderWorkflowContext,
        local_official_folder_available: false,
      },
    });

    expect(tasks[0]).toMatchObject({
      title: "Project folder",
      context: "Project folder is not available yet.",
      actionTarget: null,
      blockers: ["Project folder is not available yet."],
    });
  });
});

function readyInput() {
  return {
    folderReady: true,
    matrixAuthorityReady: true,
    officialFolderCheckPreview: null,
    requestMaterialPreview: null,
    requestMaterialError: null,
    publicDriveUploadPreview: null,
    publicDriveUploadError: null,
    publicFolderWorkflowContext: {
      project_id: "project-1",
      auto_sync_enabled: true,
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
    publicFolderWorkflowError: null,
    publicFolderWorkflowMessage: null,
    requiredFormsPreview: currentRequiredFormsPreview,
    requiredFormsError: null,
    section2SyncPreview: null,
    versionStatus: readyVersionStatus,
    confirmedFeeAuthorityStatus: "confirmed" as const,
  };
}

const readyVersionStatus: WorkbenchVersionStatus = {
  activeDraftVersion: 1,
  trackedDraftVersion: 1,
  hasStaleOutputs: false,
  downstream: [],
};

const currentRequiredFormsPreview: ProjectFolderRequiredFormsPreview = {
  project_id: "project-1",
  status: "current",
  official_project_folder_path: null,
  confirmed_matrix_id: "matrix-1",
  confirmed_revision: 1,
  confirmed_fee_id: "fee-1",
  confirmed_fee_revision: 1,
  confirmed_fee_pricing_draft_edit_id: "pricing-1",
  confirmed_basic_information_version: 1,
  confirmed_basic_information_source_signature_hash: "basic-hash",
  customer_feedback_template_path: "D:/Source/Template/Customer Feedback.xlsx",
  items: [],
  blockers: [],
  warnings: [],
};

const basicInformationBlockedRequiredFormsPreview: ProjectFolderRequiredFormsPreview = {
  ...currentRequiredFormsPreview,
  status: "blocked",
  confirmed_matrix_id: null,
  confirmed_revision: null,
  confirmed_fee_id: null,
  confirmed_fee_revision: null,
  confirmed_fee_pricing_draft_edit_id: null,
  confirmed_basic_information_version: null,
  confirmed_basic_information_source_signature_hash: null,
  customer_feedback_template_path: null,
  blockers: ["Confirm Basic Information before generating Project Folder outputs."],
};
