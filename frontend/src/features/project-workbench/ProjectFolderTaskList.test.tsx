import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ProjectFolderActionsSurface, ProjectFolderTaskList } from "./ProjectFolderTaskList";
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
  it("shows all conflict details and the existing-folder confirmation", () => {
    render(<ProjectFolderActionsSurface tasks={[{ ...tasks[1], confirming: true, operation: "sync", confirmLabel: "Confirm folder and sync", detailMessages: ["Existing folder: P1", "Skip a", "Skip b", "Skip c"] }]} />);
    expect(screen.getByText("Existing folder: P1")).toBeTruthy();
    expect(screen.getByText("Skip c")).toBeTruthy();
    expect((screen.getByRole("button", { name: "同步到公共目录" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByRole("button", { name: "Confirm folder and sync" })).toBeTruthy();
  });

  it("offers copying only additions alongside explicit backup approval for a mixed sync", async () => {
    const onTaskConfirm = vi.fn();
    const user = userEvent.setup();
    render(<ProjectFolderActionsSurface tasks={[{ ...tasks[1], confirming: true, confirmUpdates: true,
      allowAddOnly: true, confirmLabel: "备份并更新" }]} onTaskConfirm={onTaskConfirm} />);
    await user.click(screen.getByRole("button", { name: "仅复制新增" }));
    await user.click(screen.getByRole("button", { name: "备份并更新" }));
    expect(onTaskConfirm.mock.calls).toEqual([["sync", false], ["sync", true]]);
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
