import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ProjectFolderActionsSurface, ProjectFolderTaskList, WorkspaceFolderActions } from "./ProjectFolderTaskList";
import * as api from "../../api/client";
import type {
  ProjectFolderTaskActionTarget,
  ProjectFolderTaskKey,
  ProjectFolderTaskRow,
} from "./projectFolderTaskSelectors";

describe("ProjectFolderTaskList", () => {
  it("opens the public folder from a completed sync", async () => {
    const onTaskAction = vi.fn();
    const open = vi.spyOn(api, "openPublicProjectFolder").mockResolvedValue({
      project_id: "P1", status: "opened", message: "", local_official_folder_path: null,
    });
    render(<ProjectFolderActionsSurface tasks={[{ ...tasks[1], folderShortcut: {
      label: "Open public folder", location: "open", available: true, projectId: "P1",
    } }]} onTaskAction={onTaskAction} />);
    const button = screen.getByRole("button", { name: "Open public folder" });
    expect(button.getAttribute("title")).toBe("Open public folder");
    const sync = screen.getByRole("button", { name: "同步到公共目录" });
    expect(sync.getAttribute("title")).toBe("同步到公共目录");
    expect(sync.textContent).toBe("");
    expect(sync.querySelector("svg")).toBeTruthy();
    await userEvent.setup().click(button);
    expect(open).toHaveBeenCalledWith("P1");
    expect(onTaskAction).not.toHaveBeenCalled();
    open.mockRestore();
  });
  it("disables the public folder icon when the folder is unavailable", () => {
    render(<ProjectFolderActionsSurface tasks={[{ ...tasks[1], folderShortcut: {
      label: "Open public folder", location: "open", available: false, projectId: "P1",
    } }]} />);
    expect((screen.getByRole("button", { name: "Open public folder" }) as HTMLButtonElement).disabled).toBe(true);
  });
  it("shows a missing directory once and retries through the sync action", async () => {
    const message = "Required public directory is missing or not a folder: D:/PublicProject/Open. Check or create it manually.";
    const onTaskAction = vi.fn();
    render(<ProjectFolderActionsSurface tasks={[{ ...tasks[1], blockers: [message], detailMessages: [message] }]} onTaskAction={onTaskAction} />);
    expect(screen.getAllByText(message)).toHaveLength(1);
    expect(screen.getByRole("alert").textContent).toBe(message);
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    const retry = screen.getByRole("button", { name: "同步到公共目录" });
    expect(retry.getAttribute("title")).toBe("同步到公共目录");
    await userEvent.setup().click(retry);
    expect(onTaskAction).toHaveBeenCalledWith(tasks[1].actionTarget);
  });
  it("shows the failed file and keeps technical diagnostics collapsed for one file", async () => {
    const error = "Sync failed. Review the file details before retrying.";
    const step = "Skipped request.docx. Could not copy the file to Public Open.";
    const raw = "request.docx: [WinError 3] The system cannot find the path specified.";
    render(<WorkspaceFolderActions tasks={[{ ...tasks[1], title: "Sync to Open", operation: "sync", error,
      detailMessages: ["Sync failed. 1 conflict.", step], technicalMessages: [raw],
    }]} dialogOperation="sync" dialogSuspended={false} onOpenDialog={vi.fn()} onCloseDialog={vi.fn()}
      onTaskAction={vi.fn()} onTaskConfirm={vi.fn()} />);
    const dialog = within(screen.getByRole("dialog", { name: "Sync to Open" }));
    expect(dialog.getByRole("alert").textContent).toBe(error);
    expect(dialog.getByText(step).closest("details")).toBeNull();
    const disclosure = dialog.getByText("Technical details");
    expect(disclosure.closest("details")?.open).toBe(false);
    await userEvent.setup().click(disclosure);
    expect(disclosure.closest("details")?.open).toBe(true);
    expect(dialog.getAllByText(raw)).toHaveLength(1);
  });

  it("shows all conflict details and the existing-folder confirmation", () => {
    render(<ProjectFolderActionsSurface tasks={[{ ...tasks[1], confirming: true, operation: "sync", confirmLabel: "Confirm folder and sync", detailMessages: ["Existing folder: P1", "Skip a", "Skip b", "Skip c"] }]} />);
    expect(screen.getByText("Existing folder: P1")).toBeTruthy();
    expect(screen.getByText("Skip c")).toBeTruthy();
    expect((screen.getByRole("button", { name: "同步到公共目录" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByRole("button", { name: "Confirm folder and sync" })).toBeTruthy();
  });

  it("keeps every public file by default and authorizes only the selected replacements", async () => {
    const onTaskConfirm = vi.fn();
    const openVersion = vi.spyOn(api, "inspectPublicSyncConflict").mockResolvedValue({ message: "Opened" });
    const user = userEvent.setup();
    const changed = { kind: "file", local_path: null, public_path: null, message: null, status: "ready" };
    const plan = { projectId: "P1", previewHash: "latest", targetPath: "X:/Open/2026/DL-2026-11-004A2 Long Product Description", createsFolder: false,
      additions: ["new.txt"], replacements: [
        { ...changed, action: "update", change_kind: "local_only" as const, relative_path: "doc/local-edit.txt" },
        { ...changed, action: "conflict", reason: "content_differs", change_kind: "public_only" as const,
          local_modified_at: "2026-12-17T14:15:00+00:00", local_size_bytes: 251904,
          public_modified_at: "2026-12-17T13:42:00+00:00", public_size_bytes: 257024, relative_path: "public-edit.txt" },
      ] };
    render(<ProjectFolderActionsSurface tasks={[{ ...tasks[1], confirming: true, syncPlan: plan }]}
      onTaskConfirm={onTaskConfirm} />);
    const local = screen.getByRole<HTMLInputElement>("checkbox", { name: "Replace doc/local-edit.txt" });
    const conflict = screen.getByRole<HTMLInputElement>("checkbox", { name: "Replace public-edit.txt" });
    expect(local.checked).toBe(false);
    expect(conflict.checked).toBe(false);
    expect(conflict.disabled).toBe(true);
    expect(screen.getByTitle("X:/Open/2026/DL-2026-11-004A2 Long Product Description").textContent)
      .toMatch(/2026\s*›\s*DL-2026-11-004A2$/);
    expect(screen.getByText("Only the local copy changed.")).toBeTruthy();
    expect(screen.getByText("The public copy changed.")).toBeTruthy();
    expect(screen.queryByText("Both copies changed.")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Copy 1 New File" }));
    await user.click(local);
    expect(local.closest("li")?.dataset.selected).toBe("true");
    await user.click(screen.getByRole("button", { name: "Copy 1 & Replace 1" }));
    expect(onTaskConfirm.mock.calls).toEqual([["sync", []], ["sync", ["doc/local-edit.txt"]]]);
    const conflictRow = within(conflict.closest("li")!);
    await user.click(conflictRow.getByRole("button", { name: "Compare first" }));
    expect(conflictRow.getByText(/246 KB/)).toBeTruthy();
    expect(conflictRow.getByText(/251 KB/)).toBeTruthy();
    expect(conflictRow.getByText("Open both copies to enable Replace.")).toBeTruthy();
    expect(conflict.disabled).toBe(true);
    await user.click(conflictRow.getByRole("button", { name: "Open local file" }));
    expect(conflict.disabled).toBe(true);
    await user.click(conflictRow.getByRole("button", { name: "Open public file" }));
    expect(conflict.disabled).toBe(false);
    expect(conflictRow.queryByText("Open both copies to enable Replace.")).toBeNull();
    expect(conflictRow.getByText("Opened")).toBeTruthy();
    expect(openVersion.mock.calls).toEqual([["P1", "public-edit.txt", "local_file"], ["P1", "public-edit.txt", "public_file"]]);
    openVersion.mockRestore();
  });

  it("offers a separate confirmed archive recovery when a submitted folder cannot be opened", async () => {
    const review = vi.spyOn(api, "previewPublicClosedArchive").mockResolvedValue({
      status: "recoverable", paths: [], message: "A verified local copy is available.",
      source_path: "D:/local/verified-copy", target_path: "X:/Closed/P1", preview_hash: "closed-plan",
    });
    const recover = vi.spyOn(api, "recoverPublicClosedArchive").mockResolvedValue({
      status: "found", paths: ["X:/Closed/P1"], message: "The archive has been restored.",
    });
    const onArchiveChange = vi.fn();
    render(<WorkspaceFolderActions tasks={[{ ...tasks[1], title: "Move to Closed", operation: "submit",
      dockActionDisabledReason: "Already moved", dockFolderShortcut: { label: "Open Closed Folder",
        location: "closed", projectId: "P1", available: false, canReviewArchive: true } }]}
      dialogOperation={null} dialogSuspended={false} onOpenDialog={vi.fn()} onCloseDialog={vi.fn()}
      onTaskAction={vi.fn()} onTaskConfirm={vi.fn()} onArchiveChange={onArchiveChange} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Check Closed archive" }));
    expect(recover).not.toHaveBeenCalled();
    const restore = await screen.findByRole("button", { name: "Restore to Closed" });
    expect(screen.getByText("Restore to: X:/Closed/P1")).toBeTruthy();
    await user.click(restore);
    expect(recover).toHaveBeenCalledWith("P1", "closed-plan");
    expect(await screen.findByRole("button", { name: "Open Closed folder" })).toBeTruthy();
    expect(onArchiveChange).toHaveBeenCalledOnce();
    review.mockRestore();
    recover.mockRestore();
  });

  it("does not offer cancellation or a second confirmation while a write is running", () => {
    render(<ProjectFolderActionsSurface tasks={[{ ...tasks[1], confirming: true, confirmationBusy: true, operation: "sync", confirmLabel: "Confirm folder and sync" }]} />);
    expect((screen.getByRole("button", { name: "Confirm folder and sync" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Cancel" }) as HTMLButtonElement).disabled).toBe(true);
  });
  it("renders the fixed folder command in the Folder Actions header and routes it", async () => {
    const user = userEvent.setup();
    const onCreateFolder = vi.fn();
    render(
      <ProjectFolderActionsSurface
        tasks={tasks}
        headerAction={{
          label: "Create folder",
          disabled: false,
          onClick: onCreateFolder,
        }}
      />
    );

    const surface = screen.getByRole("region", { name: "Folder Actions" });
    const header = surface.querySelector("header");
    expect(header).toBeTruthy();
    expect(within(header as HTMLElement).getByText("Folder Actions")).toBeTruthy();
    const button = within(header as HTMLElement).getByRole("button", {
      name: "Create folder",
    });

    await user.click(button);

    expect(onCreateFolder).toHaveBeenCalledTimes(1);
    expect(surface.querySelectorAll(".runtime-console-folder-operation")).toHaveLength(4);
  });

  it("renders the quiet four-operation Folder Actions surface", () => {
    const { container } = render(<ProjectFolderTaskListHarness />);

    expect(screen.getByRole("region", { name: "Folder Actions" })).toBeTruthy();
    expect(container.querySelector(".runtime-console-folder-operation-list")).toBeTruthy();
    expect(container.querySelectorAll(".runtime-console-folder-operation")).toHaveLength(4);
    expect(
      Array.from(container.querySelectorAll(".runtime-console-folder-operation h3")).map(
        (item) => item.textContent
      )
    ).toEqual(["Project folder", "Public working copy", "Approval package", "Approved folder"]);
    expect(
      screen.getByText("Closed output can be pulled without overwriting local history.")
    ).toBeTruthy();
    expect((screen.getByRole("button", { name: "Open" }) as HTMLButtonElement).disabled).toBe(false);
    expect(screen.queryByRole("checkbox", { name: "Auto sync public working copy" })).toBeNull();
    expect((screen.getByRole("button", { name: "同步到公共目录" }) as HTMLButtonElement).disabled).toBe(false);
    expect((screen.getByRole("button", { name: "Submit" }) as HTMLButtonElement).disabled).toBe(false);
    expect((screen.getByRole("button", { name: "Pull" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("does not render old readiness task details", () => {
    render(<ProjectFolderTaskListHarness />);

    const surfaceText = screen.getByRole("region", { name: "Folder Actions" }).textContent ?? "";
    expect(surfaceText).not.toMatch(
      /Next step|Project Folder progress|Request material|Source Book|Public drive upload|Ready to upload|Already current|Upload to public drive|Refresh public-drive preview/
    );
  });

  it("routes the four manual folder actions", async () => {
    const user = userEvent.setup();
    const onTaskAction = vi.fn();

    render(
      <ProjectFolderTaskListHarness
        onTaskAction={onTaskAction}

      />
    );

    await user.click(screen.getByRole("button", { name: "Open" }));
    await user.click(screen.getByRole("button", { name: "同步到公共目录" }));
    await user.click(screen.getByRole("button", { name: "Submit" }));
    await user.click(screen.getByRole("button", { name: "Pull" }));


    expect(onTaskAction).toHaveBeenCalledWith("project_folder_open");
    expect(onTaskAction).toHaveBeenCalledWith("public_folder_workflow_sync");
    expect(onTaskAction).toHaveBeenCalledWith("public_folder_workflow_submit");
    expect(onTaskAction).toHaveBeenCalledWith("public_folder_workflow_pull");

  });

  it("keeps Open visible and disabled beside the project title during folder recovery", async () => {
    const open = vi.fn();
    const recheck = vi.fn();
    render(<ProjectFolderActionsSurface tasks={[tasks[0]]} onTaskAction={open}
      headerAction={{ label: "Resolve folder", disabled: false, onClick: vi.fn(),
        resolution: { registeredPath: "D:/Missing", recheckDisabled: false, onRecheck: recheck } }} />);

    const row = within(screen.getByRole("heading", { name: "Project folder" }).closest("article")!);
    const button = row.getByRole("button", { name: "Open" });
    expect(button).toHaveProperty("disabled", true);
    await userEvent.click(button);
    await userEvent.click(row.getByRole("button", { name: "Recheck" }));
    expect(open).not.toHaveBeenCalled();
    expect(recheck).toHaveBeenCalledOnce();
  });

  it("routes Project folder Open from keyboard Enter and Space activation", async () => {
    const user = userEvent.setup();
    const onTaskAction = vi.fn();
    render(<ProjectFolderTaskListHarness onTaskAction={onTaskAction} />);

    const openButton = screen.getByRole("button", { name: "Open" });

    openButton.focus();
    expect(document.activeElement).toBe(openButton);
    await user.keyboard("{Enter}");

    expect(onTaskAction).toHaveBeenCalledTimes(1);
    expect(onTaskAction).toHaveBeenLastCalledWith("project_folder_open");

    await user.keyboard(" ");

    expect(onTaskAction).toHaveBeenCalledTimes(2);
    expect(onTaskAction).toHaveBeenLastCalledWith("project_folder_open");
  });

  it("renders operation confirmation controls", async () => {
    const user = userEvent.setup();
    const onTaskConfirm = vi.fn();
    const onTaskCancel = vi.fn();
    render(
      <ProjectFolderActionsSurface
        tasks={[
          {
            ...tasks[2],
            confirming: true,
            operation: "submit",
            confirmLabel: "Confirm submit",
            cancelLabel: "Cancel",
          },
        ]}
        onTaskConfirm={onTaskConfirm}
        onTaskCancel={onTaskCancel}
      />
    );

    await user.click(screen.getByRole("button", { name: "Confirm submit" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));

    expect(onTaskConfirm).toHaveBeenCalledWith("submit");
    expect(onTaskCancel).toHaveBeenCalledWith("submit");
  });

  it("reviews replacement materials before enabling the Closed move", async () => {
    const user = userEvent.setup();
    const onReviewSubmitMaterials = vi.fn();
    const onTaskConfirm = vi.fn();
    const path = "Submitted Material/Renamed test record.docx";
    const row = {
      ...tasks[2],
      operation: "submit" as const,
      confirmLabel: "Move to Closed",
      submitMaterials: {candidates: [{relative_path: path, label: "Test Record"}], selectedPaths: []},
    };
    function view(ready: boolean) {
      return (
        <WorkspaceFolderActions
          tasks={[ready ? {...row, confirming: true, submitMaterials: {candidates: [...row.submitMaterials.candidates], selectedPaths: [path]}} : row]}
          dialogOperation="submit" dialogSuspended={false} onOpenDialog={vi.fn()} onCloseDialog={vi.fn()}
          onTaskAction={vi.fn()} onTaskConfirm={onTaskConfirm} onReviewSubmitMaterials={onReviewSubmitMaterials}
        />
      );
    }
    const {rerender} = render(view(false));
    const checkbox = () => within(screen.getByRole("dialog")).getByRole("checkbox", {name: /Test Record.*Renamed test record/});
    expect(checkbox()).toHaveProperty("checked", false);
    await user.click(checkbox());
    await user.click(screen.getByRole("button", {name: "Review selection"}));
    expect(onReviewSubmitMaterials).toHaveBeenCalledExactlyOnceWith([path]);
    expect(checkbox()).toHaveProperty("checked", true);
    expect(onTaskConfirm).not.toHaveBeenCalled();

    rerender(view(true));
    const move = screen.getByRole("button", {name: "Move to Closed"});
    expect(checkbox()).toHaveProperty("checked", true);
    await user.click(checkbox());
    expect(move).toHaveProperty("disabled", true);
    await user.click(checkbox());
    await user.click(move);
    expect(onTaskConfirm).toHaveBeenCalledExactlyOnceWith("submit");
  });

  it("applies readonly reasons to the shared surface", () => {
    render(
      <ProjectFolderActionsSurface
        tasks={tasks}
        readonlyReason="Activate project before editing is restored."
      />
    );

    expect(screen.getAllByText("Activate project before editing is restored.")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Open" }).getAttribute("title")).toBeNull();
    expect((screen.getByRole("button", { name: "Open" }) as HTMLButtonElement).disabled).toBe(
      false
    );
    const sync = screen.getByRole("button", { name: "同步到公共目录" });
    expect(sync.getAttribute("title")).toBe("同步到公共目录");
    expect(sync.getAttribute("aria-description")).toBe("Activate project before editing is restored.");
  });

  it("disables public folder operations when the project folder is unavailable", () => {
    render(
      <ProjectFolderActionsSurface
        tasks={[
          {
            ...tasks[0],
            status: "blocked",
            context: "Project folder is not available yet.",
            actionTarget: null,
            blockers: ["Project folder is not available yet."],
          },
          ...tasks.slice(1).map((task) => ({
            ...task,
            actionTarget: null,
            blockers: ["Project folder is not available yet."],
          })),
        ]}
      />
    );

    for (const label of ["Open", "同步到公共目录", "Submit", "Pull"]) {
      const button = screen.getByRole("button", { name: label }) as HTMLButtonElement;
      expect(button.disabled).toBe(true);
      const reason = label === "同步到公共目录" ? "aria-description" : "title";
      expect(button.getAttribute(reason)).toBe("Project folder is not available yet.");
    }
    expect(screen.queryByRole("checkbox", { name: "Auto sync public working copy" })).toBeNull();
  });
});

function ProjectFolderTaskListHarness({
  onTaskAction = vi.fn(),

}: {
  onTaskAction?: (actionTarget: ProjectFolderTaskActionTarget) => void;

}) {
  return (
    <ProjectFolderTaskList
      tasks={tasks}
      currentTaskKey="project_folder"
      selectedTaskKey="project_folder"
      onSelectTask={vi.fn() as (taskKey: ProjectFolderTaskKey) => void}
      onTaskAction={onTaskAction}

      requestMaterialPreview={null}
      requestMaterialError={null}
      requestMaterialLoading={false}
      requiredFormsPreview={null}
      requiredFormsError={null}
      requiredFormsLoading={false}
      publicDriveUploadPreview={null}
      publicDriveUploadError={null}
      publicDriveUploadLoading={false}
    />
  );
}

const tasks: ProjectFolderTaskRow[] = [
  {
    key: "project_folder",
    title: "Project folder",
    iconName: "folder",
    statusLabel: "Open",
    status: "neutral",
    summary: "Folder access.",
    context: "Open is not connected yet.",
    actionLabel: "Open",
    actionTarget: "project_folder_open",
    blockers: [],
    warnings: [],
  },
  {
    key: "public_working_copy",
    title: "Public working copy",
    iconName: "cloud-sync",
    statusLabel: "Sync",
    status: "neutral",
    summary: "Keep the lab working copy aligned.",
    context: "Public Open working copy.",
    actionLabel: "同步到公共目录",
    actionTarget: "public_folder_workflow_sync",
    blockers: [],
    warnings: [],
    operation: "sync",
  },
  {
    key: "approval_package",
    title: "Approval package",
    iconName: "folder-move",
    statusLabel: "Submit",
    status: "neutral",
    summary: "Submit controlled output.",
    context: "Preview moves Open output to Closed after confirmation.",
    actionLabel: "Submit",
    actionTarget: "public_folder_workflow_submit",
    blockers: [],
    warnings: [],
    operation: "submit",
  },
  {
    key: "approved_folder",
    title: "Approved folder",
    iconName: "download",
    statusLabel: "Pull",
    status: "neutral",
    summary: "Bring approved public results back.",
    context: "Closed output can be pulled without overwriting local history.",
    actionLabel: "Pull",
    actionTarget: "public_folder_workflow_pull",
    blockers: [],
    warnings: [],
    operation: "pull",
  },
];
