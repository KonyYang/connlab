import "../api/runtime.testHelpers";
import { render, screen, within, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type {
  ProjectLifecycleResponse,
  ProjectRegistryRow,
} from "../api/client";
import {
  getProjectLifecycle,
  listProjectRegistryRows,
} from "../api/client";
import { ProjectListPage } from "./ProjectListPage";
import { AppShell } from "../components/layout/AppShell";
import * as libraryApi from "../api/projectLibrary";
import { listLegacyProjects } from "../api/legacyProjects";
vi.mock("../api/projectLibrary", () => ({ listLibraryMembers: vi.fn() }));
vi.mock("../api/legacyProjects", () => ({ listLegacyProjects: vi.fn() }));
import * as managementApi from "../api/projectRegistryManagement";
vi.mock("../api/projectRegistryManagement", () => ({listManagedProjects: vi.fn(), previewProjectRegistryAction: vi.fn(), moveProjectToTrash: vi.fn(), restoreManagedProject: vi.fn()}));

vi.mock("../api/client", async () => {
  const actual = await vi.importActual<typeof import("../api/client")>("../api/client");
  return {
    ...actual,
    listProjectRegistryRows: vi.fn(),
    getProjectLifecycle: vi.fn(),
  };
});

const listProjectRegistryRowsMock = vi.mocked(listProjectRegistryRows);
const getProjectLifecycleMock = vi.mocked(getProjectLifecycle);

describe("ProjectListPage lifecycle registry views", () => {
  it("shows the current number once and keeps transferred projects openable", async () => {
    const number = "DL-2026-07-009";
    const onOpenProject = vi.fn();
    mockRows([
      registryRow({ project_id: "owner", display_project_id: number, ltr_number: number, registered_ltr_number: number }),
      registryRow({
        project_id: "former", display_project_id: "Project FORMER", display_project_id_kind: "transferred",
        sample_description: "Former workspace", ltr_number: null, registered_ltr_number: null,
        has_registered_ltr: false, has_confirmed_matrix: true,
      }),
    ]);
    mockLifecycle({
      owner: lifecycle({ project_id: "owner" }),
      former: lifecycle({ project_id: "former" }),
    });

    render(<ProjectListPage onOpenProject={onOpenProject} />);
    expect(await screen.findAllByText(number, { exact: true })).toHaveLength(1);
    expect(screen.getByText("Former workspace")).toBeTruthy();
    expect(screen.queryByText("Temporary Planning")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Open Workbench for Project FORMER/ }));
    expect(onOpenProject).toHaveBeenCalledWith("former");
  });

  it("shows an imported project once with its historical LTR and normal workspace and recycle actions", async () => {
    const number = "DL-2026-09-032A1", onOpenProject = vi.fn();
    mockRows([registryRow({ project_id: "imported-id", display_project_id: number, ltr_number: number,
      display_project_id_kind: "imported", has_registered_ltr: false, registered_ltr_number: null,
      temporary_project_id: null, status: "draft", test_item: null, total_group_count: null })]);
    mockLifecycle({ "imported-id": lifecycle({ project_id: "imported-id", lifecycle_state: "active", readonly: false }) });
    vi.mocked(libraryApi.listLibraryMembers).mockResolvedValue({ items: [{ member_id: "member-import", project_id: "imported-id",
      ltr_number: number, title: "Connector sample", folder_path: `D:/Projects/${number}`, revision: 1, batch_id: "batch-import",
      snapshot_status: "missing", snapshot_created_at: null, warnings: [], can_continue: true }] });
    render(<ProjectListPage onOpenProject={onOpenProject} />);
    expect(await screen.findByText(number)).toBeTruthy();
    expect(screen.queryByText("Imported · Review Needed")).toBeNull();
    expect(screen.getByText("Matrix needed")).toBeTruthy();
    expect(screen.queryByText("Files Only", { exact: true, selector: "span" })).toBeNull();
    expect(screen.queryByText("Project Files", { exact: true })).toBeNull();
    expect(screen.queryByRole("button", { name: "Browse Files" })).toBeNull();
    expect(screen.getAllByRole("row")).toHaveLength(2);
    expect(await screen.findByRole("button", { name: `Delete project ${number}` })).toBeTruthy();
    await userEvent.setup().click(screen.getByRole("button", { name: new RegExp(`Open Workbench.*${number}`) }));
    expect(onOpenProject).toHaveBeenCalledWith("imported-id");
  });

  it("offers library navigation only in Projects and restores the entry after leaving Recycle", async () => {
    mockRows([]);
    const onImport = vi.fn(), user = userEvent.setup();
    render(<ProjectListPage onOpenProject={vi.fn()} onImport={onImport} />);
    expect(await screen.findByRole("button", { name: "Open library" })).toBeTruthy();
    await user.click(screen.getByRole("button", {name: "Recycle", exact: true}));
    expect(screen.queryByRole("button", {name: "Open library", exact: true})).toBeNull();
    expect(screen.getByRole("button", {name: "Back to Projects"})).toBeTruthy();
    await user.click(screen.getByRole("button", {name: "Back to Projects"}));
    await user.click(await screen.findByRole("button", { name: "Open library" }));
    expect(onImport).toHaveBeenCalledOnce();
  });

  beforeEach(() => {
    window.sessionStorage.clear();
    listProjectRegistryRowsMock.mockReset();
    getProjectLifecycleMock.mockReset();
    vi.mocked(managementApi.listManagedProjects).mockResolvedValue([]);
    vi.mocked(libraryApi.listLibraryMembers).mockResolvedValue({ items: [] });
    vi.mocked(listLegacyProjects).mockResolvedValue([]);
  });

  it("finds registered, received and linked projects through one homepage search with one library entry", async () => {
    mockRows([registryRow({ requestor: "Ada Operator" })]);
    mockLifecycle({ P1: lifecycle() });
    vi.mocked(libraryApi.listLibraryMembers).mockResolvedValue({ items: [{ member_id: "same-id", project_id: null, ltr_number: "DL-2022-01-001", title: "Received connector", folder_path: "D:/old/received", revision: 1, batch_id: null, snapshot_status: "missing", snapshot_created_at: null, warnings: [], can_continue: false }] });
    vi.mocked(listLegacyProjects).mockResolvedValue([{ record_id: "same-id", name: "Linked connector", number: "DL-2022-01-001", number_evidence: [], folder_path: "D:/old/linked", notes: [], revision: 1, imported_at: "", updated_at: "" }]);
    const user = userEvent.setup(), onOpenMember = vi.fn(), onOpenLinked = vi.fn();
    render(<ProjectListPage onOpenProject={vi.fn()} onImport={vi.fn()} onOpenMember={onOpenMember} onOpenLinked={onOpenLinked} />);
    await user.selectOptions(screen.getByLabelText("Project view"), "all");
    expect(await screen.findByText("Received connector")).toBeTruthy();
    expect(screen.getByText("Linked connector")).toBeTruthy();
    expect(screen.getByLabelText("Project view")).toHaveProperty("value", "all");
    expect(screen.queryByRole("button", { name: "Project Library" })).toBeNull();
    expect(screen.getAllByRole("button", { name: "Open library" })).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "Open Received connector" }));
    await user.click(screen.getByRole("button", { name: "Open Linked connector" }));
    expect(onOpenMember).toHaveBeenCalledWith("same-id");
    expect(onOpenLinked).toHaveBeenCalledWith("same-id");
    const search = screen.getByRole("searchbox", { name: "Search projects" });
    await user.type(search, "D:/old/linked");
    expect(screen.getByText("Linked connector")).toBeTruthy();
    expect(screen.queryByText("Received connector")).toBeNull();
    await user.clear(search); await user.type(search, "Ada Operator");
    expect(screen.getByText("Connector sample")).toBeTruthy();
    expect(screen.queryByText("Linked connector")).toBeNull();
  });

  it("keeps retained controls directly available beside the unified project controls", async () => {
    mockRows([]);
    render(<ProjectListPage onOpenProject={vi.fn()} />);

    const active = await screen.findByRole("button", { name: "Recycle", exact: true });
    const search = screen.getByRole("searchbox", { name: "Search projects" });
    const projectView = screen.getByRole("combobox", { name: "Project view" });
    const toolbar = search.closest(".register-toolbar");

    expect(active).toBeTruthy();
    expect(screen.queryByRole("button", { name: "History", exact: true })).toBeNull();
    expect(screen.queryByText("More", { exact: true })).toBeNull();
    expect(screen.queryByRole("button", { name: "Projects" })).toBeNull();
    expect(toolbar).not.toBeNull();
    expect(toolbar?.contains(projectView)).toBe(true);
    expect(toolbar?.contains(active)).toBe(true);
    expect(Boolean(search.compareDocumentPosition(active) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true);
    expect(Boolean(projectView.compareDocumentPosition(active) & Node.DOCUMENT_POSITION_FOLLOWING)).toBe(true);
  });

  it("keeps available folders visible on a partial failure and recovers the complete list on Retry", async () => {
    listProjectRegistryRowsMock.mockRejectedValueOnce(new Error("Registry unavailable"));
    vi.mocked(listLegacyProjects).mockResolvedValue([{ record_id: "linked", name: "Available folder", number: null, number_evidence: [], folder_path: "D:/old/available", notes: [], revision: 1, imported_at: "", updated_at: "" }]);
    const user = userEvent.setup();
    render(<ProjectListPage onOpenProject={vi.fn()} onOpenLinked={vi.fn()} />);
    await user.selectOptions(screen.getByLabelText("Project view"), "all");
    expect(await screen.findByText("Available folder")).toBeTruthy();
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(screen.queryByText("No projects yet")).toBeNull();
    mockRows([registryRow()]); mockLifecycle({ P1: lifecycle() });
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Connector sample")).toBeTruthy();
    expect(screen.getByText("Available folder")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("keeps each batch and the normal homepage's search and page independent", async () => {
    mockRows([]);
    vi.mocked(libraryApi.listLibraryMembers).mockResolvedValue({ items: Array.from({ length: 21 }, (_, i) => ({ member_id: String(i), project_id: null, ltr_number: null, title: `Folder ${i + 1}`, folder_path: `D:/old/${i}`, revision: 1, batch_id: i === 20 ? "recent" : "other", snapshot_status: "missing", snapshot_created_at: null, warnings: [], can_continue: false })) });
    const props = { onOpenProject: vi.fn(), onOpenMember: vi.fn() }, user = userEvent.setup();
    const { rerender } = render(<ProjectListPage {...props} />);
    await user.selectOptions(screen.getByLabelText("Project view"), "all");
    await user.type(await screen.findByLabelText("Search projects"), "Folder");
    await user.click(await screen.findByRole("button", { name: "Next" }));
    expect(screen.getByText("Page 2 / 2")).toBeTruthy();
    rerender(<ProjectListPage {...props} batchId="recent" />);
    await user.selectOptions(screen.getByLabelText("Project view"), "all");
    expect(await screen.findByText("Folder 21")).toBeTruthy();
    expect(screen.getByLabelText("Search projects")).toHaveProperty("value", "");
    expect(screen.getByText("Page 1 / 1")).toBeTruthy();
    expect(screen.queryByText("Folder 1")).toBeNull();
    rerender(<ProjectListPage {...props} />);
    expect(await screen.findByText("Page 2 / 2")).toBeTruthy();
    expect(screen.getByLabelText("Search projects")).toHaveProperty("value", "Folder");
  });

  it("places registry controls in the shell top-bar action slot", async () => {
    mockRows([]);
    render(
      <AppShell activeRoute="projects" interactionLocked={false}>
        <ProjectListPage onOpenProject={vi.fn()} />
      </AppShell>
    );

    await screen.findByRole("button", { name: "Recycle", exact: true });

    const slot = document.querySelector<HTMLElement>("[data-top-bar-actions]");
    expect(slot).not.toBeNull();
    expect(slot?.querySelector(".register-toolbar")).toBeTruthy();
    expect(document.querySelector(".project-register-panel > .register-toolbar")).toBeNull();
  });

  it("moves an exact record into the recycle bin, exits the normal view and safely previews Undo", async () => {
    const user = userEvent.setup();
    mockRows([registryRow({project_id: "original-A", display_project_id: "DL-2026-01-002"})]);
    mockLifecycle({"original-A": lifecycle({project_id: "original-A", allowed_actions: ["close"]})});
    const entry: managementApi.ProjectRegistryEntry = {project_id: "original-A", display_project_id: "DL-2026-01-002",
      sample_description: "Original connector", test_item: "LLCR", requestor: "Lab", created_on: "2026-01-01",
      lifecycle_state: "active", close_reason_label: null, registry_state: "active", registry_revision: 0, changed_at: null, reason: null};
    vi.mocked(managementApi.previewProjectRegistryAction).mockResolvedValue({project: entry, action: "trash", token: "token-A", conflicts: [], blockers: [], warnings: [], retained_data: []});
    vi.mocked(managementApi.moveProjectToTrash).mockResolvedValue({...entry, registry_state: "trash", registry_revision: 1});
    render(<ProjectListPage onOpenProject={vi.fn()} />);
    await user.click(await screen.findByRole("button", {name: "Delete project DL-2026-01-002"}));
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText("Original connector")).toBeTruthy();
    expect(dialog.queryByRole("combobox")).toBeNull();
    listProjectRegistryRowsMock.mockResolvedValue([]);
    await user.click(dialog.getByRole("button", {name: "Move to recycle bin"}));
    expect(managementApi.moveProjectToTrash).toHaveBeenCalledWith("original-A", {token: "token-A", reason: "User confirmed move to recycle bin."});
    await waitFor(() => expect(screen.queryByRole("table")).toBeNull());
    await user.click(screen.getByRole("button", {name: "Undo"}));
    expect(managementApi.previewProjectRegistryAction).toHaveBeenLastCalledWith("original-A", "restore");
  });

  it("offers one Recycle list for deleted and conflict-retained records with original restore identities", async () => {
    const user = userEvent.setup(); mockRows([]);
    const deleted: managementApi.ProjectRegistryEntry = {project_id: "unique-deleted-A", display_project_id: "DL-2026-01-002",
      sample_description: "Deleted connector", test_item: "LLCR", requestor: "Lab", created_on: "2026-01-01",
      lifecycle_state: "closed", close_reason_label: "Completed", registry_state: "trash", registry_revision: 1, changed_at: "2026-01-02", reason: "Duplicate"};
    const retained: managementApi.ProjectRegistryEntry = {...deleted, project_id: "unique-retained-B", sample_description: "Retained connector", registry_state: "history", reason: "Retained while restoring project A."};
    vi.mocked(managementApi.listManagedProjects).mockImplementation(async location => location === "trash" ? [deleted] : [retained]);
    vi.mocked(managementApi.previewProjectRegistryAction).mockResolvedValue({project: retained, action: "restore", token: "retained-token", conflicts: [], blockers: [], warnings: [], retained_data: []});
    const onOpenProject = vi.fn();
    render(<ProjectListPage onOpenProject={onOpenProject} />);
    await user.click(screen.getByRole("button", {name: "Recycle"}));
    expect(await screen.findByText("Deleted connector")).toBeTruthy();
    expect(screen.getByText("Retained connector")).toBeTruthy();
    expect(screen.getByText("Deleted", {exact:true})).toBeTruthy();
    expect(screen.getByText("Retained after conflict", {exact:true})).toBeTruthy();
    expect(screen.queryByRole("button", {name:"History", exact:true})).toBeNull();
    const retainedRow = screen.getByText("Retained connector").closest("article")!;
    await user.click(within(retainedRow).getByRole("button", {name:"View read-only details"}));
    expect(onOpenProject).toHaveBeenCalledWith("unique-retained-B");
    await user.click(within(retainedRow).getByRole("button", {name:"Restore", exact:true}));
    expect(await screen.findByRole("dialog", {name:"Restore project"})).toBeTruthy();
    expect(managementApi.previewProjectRegistryAction).toHaveBeenLastCalledWith("unique-retained-B", "restore");
    await user.click(screen.getByRole("button", {name:"Cancel"}));
  });

  it("keeps project closing in Workbench instead of exposing it in the registry", async () => {
    mockRows([registryRow({project_id: "A", display_project_id: "DL-2026-01-002"})]);
    mockLifecycle({"A": lifecycle({project_id: "A", allowed_actions: ["close"]})});
    render(<ProjectListPage onOpenProject={vi.fn()} />);
    const row = await screen.findByText("DL-2026-01-002");
    const actions = row.closest("tr")?.querySelector(".project-registry-action-buttons");
    expect(actions?.querySelector('[aria-label="Close project DL-2026-01-002"]')).toBeNull();
    expect(screen.queryByRole("dialog", {name: /Close project/})).toBeNull();
  });

  it("defaults to On-going while keeping All Projects available as an explicit filter", async () => {
    mockRows([
      registryRow({ project_id: "P-ACTIVE", display_project_id: "DL-2026-06-001" }),
      registryRow({
        project_id: "P-CLOSED",
        display_project_id: "DL-2026-06-002",
        status: "closed",
      }),
    ]);
    mockLifecycle({
      "P-ACTIVE": lifecycle({ project_id: "P-ACTIVE" }),
      "P-CLOSED": lifecycle({
        project_id: "P-CLOSED",
        lifecycle_state: "closed",
        closure_type: "completed",
        status: "closed",
      }),
    });

    render(<ProjectListPage onOpenProject={vi.fn()} />);

    expect(await screen.findByText("DL-2026-06-001")).toBeTruthy();
    expect(screen.getByLabelText("Project view")).toHaveProperty("value", "ongoing");
    expect(screen.queryByText("DL-2026-06-002")).toBeNull();
    await userEvent.setup().selectOptions(screen.getByLabelText("Project view"), "all");
    expect(screen.getByText("DL-2026-06-002")).toBeTruthy();
  });

  it("defaults Project IDs to newest first and lets the operator switch to oldest first", async () => {
    const user = userEvent.setup();
    mockRows([
      registryRow({ project_id: "P-OLD", display_project_id: "DL-2026-06-001" }),
      registryRow({ project_id: "P-NEW", display_project_id: "DL-2026-07-003" }),
    ]);
    mockLifecycle({
      "P-OLD": lifecycle({ project_id: "P-OLD" }),
      "P-NEW": lifecycle({ project_id: "P-NEW" }),
    });

    render(<ProjectListPage onOpenProject={vi.fn()} />);

    expect(await projectIdsInTable()).toEqual(["DL-2026-07-003", "DL-2026-06-001"]);
    const sortButton = screen.getByRole("button", { name: "Sort Project ID ascending" });

    await user.click(sortButton);

    expect(await projectIdsInTable()).toEqual(["DL-2026-06-001", "DL-2026-07-003"]);
    expect(screen.getByRole("button", { name: "Sort Project ID descending" })).toBeTruthy();
  });

  it("shows completed and administrative closed projects in the Closed view", async () => {
    const user = userEvent.setup();
    mockRows([
      registryRow({ project_id: "P-CLOSED-C", display_project_id: "DL-2026-06-010", status: "closed" }),
      registryRow({ project_id: "P-CLOSED-A", display_project_id: "DL-2026-06-011", status: "closed" }),
    ]);
    mockLifecycle({
      "P-CLOSED-C": lifecycle({
        project_id: "P-CLOSED-C",
        lifecycle_state: "closed",
        closure_type: "completed",
        status: "closed",
      }),
      "P-CLOSED-A": lifecycle({
        project_id: "P-CLOSED-A",
        lifecycle_state: "closed",
        closure_type: "administrative",
        status: "closed",
      }),
    });

    render(<ProjectListPage onOpenProject={vi.fn()} />);
    await user.selectOptions(await screen.findByLabelText("Project view"), "closed");

    expect(await screen.findByText("DL-2026-06-010")).toBeTruthy();
    expect(screen.getByText("Closed: Completed")).toBeTruthy();
    expect(screen.getByText("DL-2026-06-011")).toBeTruthy();
    expect(screen.getByText("Closed: Administrative")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /Open archive/ })).toHaveLength(2);
  });

  it("keeps stopped temporary projects in Planning and stopped registered projects in On-going", async () => {
    const user = userEvent.setup();
    mockRows([
      registryRow({
        project_id: "P-STOP-TMP",
        display_project_id: "TMP-AABBCCDD",
        display_project_id_kind: "temporary",
        has_registered_ltr: false,
        ltr_number: null,
        registered_ltr_number: null,
        status: "cancelled",
      }),
      registryRow({
        project_id: "P-STOP-DL",
        display_project_id: "DL-2026-06-012",
        status: "cancelled",
      }),
    ]);
    mockLifecycle({
      "P-STOP-TMP": lifecycle({
        project_id: "P-STOP-TMP",
        lifecycle_state: "stopped",
        status: "cancelled",
        readonly: true,
      }),
      "P-STOP-DL": lifecycle({
        project_id: "P-STOP-DL",
        lifecycle_state: "stopped",
        status: "cancelled",
        readonly: true,
      }),
    });

    render(<ProjectListPage onOpenProject={vi.fn()} />);

    await user.selectOptions(await screen.findByLabelText("Project view"), "ongoing");
    expect(await screen.findByText("DL-2026-06-012")).toBeTruthy();
    expect(screen.queryByText("TMP-AABBCCDD")).toBeNull();
    expect(screen.getByRole("button", { name: /Open Workbench.*DL-2026-06-012/ })).toBeTruthy();

    await user.selectOptions(screen.getByLabelText("Project view"), "planning");

    expect(await screen.findByText("TMP-AABBCCDD")).toBeTruthy();
    expect(screen.queryByText("DL-2026-06-012")).toBeNull();
    expect(screen.getByText("Stopped")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open Workbench.*TMP-AABBCCDD/ })).toBeTruthy();
  });

  it("keeps Recycle available for a stopped project without exposing lifecycle write actions", async () => {
    mockRows([
      registryRow({
        project_id: "P-STOP-DL",
        display_project_id: "DL-2026-06-013",
        status: "cancelled",
      }),
    ]);
    mockLifecycle({
      "P-STOP-DL": lifecycle({
        project_id: "P-STOP-DL",
        lifecycle_state: "stopped",
        status: "cancelled",
        readonly: true,
        allowed_actions: ["resume", "close"],
      }),
    });

    render(<ProjectListPage onOpenProject={vi.fn()} />);

    expect(await screen.findByRole("button", { name: /Open Workbench/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Delete project DL-2026-06-013" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Stop|Resume|Close/i })).toBeNull();
  });

  it("exposes priority row markers for narrow-width status next step and action visibility", async () => {
    const onOpenProject = vi.fn();
    mockRows([
      registryRow({
        project_id: "P-NARROW",
        display_project_id: "DL-2026-06-020",
        status: "folder_created",
      }),
    ]);
    mockLifecycle({
      "P-NARROW": lifecycle({ project_id: "P-NARROW" }),
    });

    render(<ProjectListPage onOpenProject={onOpenProject} />);

    expect(await screen.findByText("DL-2026-06-020")).toBeTruthy();
    const actionButton = screen.getByRole("button", { name: /Open Workbench.*DL-2026-06-020/ });
    const row = actionButton.closest("tr");
    expect(row).not.toBeNull();
    expect(row?.classList.contains("project-registry-row")).toBe(true);

    const labels = Array.from(row?.querySelectorAll("td") ?? []).map((cell) =>
      cell.getAttribute("data-label")
    );
    expect(labels).toEqual([
      "Project ID",
      "Sample Description",
      "Test Item",
      "Group completion",
      "Estimated completion",
      "Action",
    ]);

    expect(row?.querySelector(".registry-project-id-cell")?.getAttribute("data-label")).toBe("Project ID");
    expect(row?.querySelector(".registry-status-cell")?.getAttribute("data-label")).toBe("Group completion");
    expect(row?.querySelector(".registry-next-step-cell")?.getAttribute("data-label")).toBe("Estimated completion");
    expect(row?.querySelector(".registry-action-cell")?.getAttribute("data-label")).toBe("Action");
    expect(row?.querySelector(".registry-action-cell .project-registry-action-buttons")).toBeTruthy();
    expect(row?.querySelector(".registry-action-cell .project-registry-icon-action")).toBe(actionButton);
    expect(screen.queryByRole("button", { name: "Manage project DL-2026-06-020" })).toBeNull();

    await userEvent.click(actionButton);
    expect(onOpenProject).toHaveBeenCalledWith("P-NARROW");
  });

  it("shows group completion and estimated completion from the registry", async () => {
    mockRows([registryRow({project_id: "P-COUNT", display_project_id: "DL-2026-06-099", completed_group_count: 1, total_group_count: 3, estimated_completion_date: "2026-11-05"})]);
    mockLifecycle({"P-COUNT": lifecycle({project_id: "P-COUNT"})});
    render(<ProjectListPage onOpenProject={vi.fn()} />);
    expect(await screen.findByText("1 / 3")).toBeTruthy();
    expect(screen.getByText("2026-11-05")).toBeTruthy();
  });

  it("keeps historical completion, applicable steps and unverified sources separate on focus refresh",async()=>{
    const counts={tested:6,applicable:7,total:8,not_applicable:1,eligible:6,unknown:0,not_tested:0,
      conflict:0,incomplete:1,historical:1,na_groups:1,pending_review:3,verified_fail:1,verified_pass:2,
      reported_fail:1,review_required:1,evidence_pending:true};
    const row=registryRow({project_id:"P-COUNT",display_project_id:"DL-2026-06-099",progress:100,
      completed_group_count:2,total_group_count:3,test_progress:counts});
    mockRows([row]);
    mockLifecycle({"P-COUNT":lifecycle({project_id:"P-COUNT"})});
    render(<ProjectListPage onOpenProject={vi.fn()}/>);
    await screen.findByText("2/3 groups · 1 historical");
    for(const label of ["6/7 tested","1 N/A group","1 failed","1 reported","Review required"]) {
      expect(screen.getByText(label)).toBeTruthy();
    }
    expect(screen.queryByText("100%")).toBeNull();
    mockRows([{...row,test_progress:{...counts,tested:5,verified_fail:0}}]);
    window.dispatchEvent(new Event("focus"));
    await screen.findByText("5/7 tested");
    expect(screen.queryByText("1 failed")).toBeNull();
  });

  it("shows an elapsed planned-date hint and sorts scheduled projects first", async () => {
    mockRows([
      registryRow({project_id: "P-EARLY", display_project_id: "DL-2026-06-001", estimated_completion_date: "2000-01-01"}),
      registryRow({project_id: "P-LATE", display_project_id: "DL-2026-06-002", estimated_completion_date: "2099-01-01"}),
      registryRow({project_id: "P-NONE", display_project_id: "DL-2026-06-003", estimated_completion_date: null}),
    ]);
    mockLifecycle({"P-EARLY": lifecycle({project_id: "P-EARLY"}), "P-LATE": lifecycle({project_id: "P-LATE"}), "P-NONE": lifecycle({project_id: "P-NONE"})});
    render(<ProjectListPage onOpenProject={vi.fn()} />);
    expect(await screen.findByText("Past planned date")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", {name: "Sort estimated completion"}));
    expect(await projectIdsInTable()).toEqual(["DL-2026-06-001", "DL-2026-06-002", "DL-2026-06-003"]);
  });

  it("uses Workbench route copy for active planning and folder-created rows", async () => {
    const user = userEvent.setup();
    const onOpenProject = vi.fn();
    mockRows([
      registryRow({
        project_id: "P-FOLDER",
        display_project_id: "DL-2026-06-015",
        status: "folder_created",
      }),
      registryRow({
        project_id: "P-TMP",
        display_project_id: "TMP-ROUTE01",
        display_project_id_kind: "temporary",
        has_registered_ltr: false,
        ltr_number: null,
        registered_ltr_number: null,
      }),
    ]);
    mockLifecycle({
      "P-FOLDER": lifecycle({ project_id: "P-FOLDER" }),
      "P-TMP": lifecycle({ project_id: "P-TMP" }),
    });

    render(<ProjectListPage onOpenProject={onOpenProject} />);

    expect(await screen.findByText("DL-2026-06-015")).toBeTruthy();
    await user.selectOptions(screen.getByLabelText("Project view"), "all");
    expect(screen.getAllByText("Not scheduled")).toHaveLength(2);
    await user.click(screen.getByRole("button", { name: /Open Workbench.*DL-2026-06-015/ }));
    expect(onOpenProject).toHaveBeenCalledWith("P-FOLDER");

    await user.selectOptions(screen.getByLabelText("Project view"), "planning");

    expect(await screen.findByText("TMP-ROUTE01")).toBeTruthy();
    expect(screen.getByText("Not scheduled")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: /Open Workbench.*TMP-ROUTE01/ }));
    expect(onOpenProject).toHaveBeenCalledWith("P-TMP");
  });

  it("keeps rows visible with compatibility labels when lifecycle overlay loading fails", async () => {
    mockRows([
      registryRow({
        project_id: "P-FALLBACK",
        display_project_id: "DL-2026-06-014",
        status: "cancelled",
      }),
    ]);
    getProjectLifecycleMock.mockRejectedValue(new Error("Lifecycle service unavailable"));

    render(<ProjectListPage onOpenProject={vi.fn()} />);

    expect(await screen.findByText("DL-2026-06-014")).toBeTruthy();
    expect(screen.getByText("Stopped")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Open Workbench.*DL-2026-06-014/ })).toBeTruthy();
    expect(screen.getByText(/Lifecycle status unavailable/)).toBeTruthy();
    expect(screen.queryByText(/cancelled|lifecycle_state|closure_type|closed_completed|closed_administrative/)).toBeNull();
  });
});

function mockRows(rows: ProjectRegistryRow[]): void {
  listProjectRegistryRowsMock.mockResolvedValue(rows);
}

async function projectIdsInTable(): Promise<string[]> {
  await screen.findByRole("button", { name: /Sort Project ID/ });
  return screen
    .getAllByRole("row")
    .slice(1)
    .map((row) => row.querySelector<HTMLElement>("[data-label='Project ID']")?.textContent ?? "");
}

function mockLifecycle(overlays: Record<string, ProjectLifecycleResponse>): void {
  getProjectLifecycleMock.mockImplementation((projectId: string) => {
    const overlay = overlays[projectId];
    if (!overlay) {
      return Promise.reject(new Error(`No lifecycle mock for ${projectId}`));
    }
    return Promise.resolve(overlay);
  });
}

function registryRow(overrides: Partial<ProjectRegistryRow> = {}): ProjectRegistryRow {
  return {
    project_id: "P1",
    ltr_number: "DL-2026-06-001",
    sample_description: "Connector sample",
    test_item: "Qualification",
    requestor: "Lab User",
    business_unit: null,
    status: "active",
    progress: 0,
    notes: null,
    display_project_id: "DL-2026-06-001",
    display_project_id_kind: "registered",
    has_registered_ltr: true,
    temporary_project_id: null,
    registered_ltr_number: "DL-2026-06-001",
    temporary_source_asset_ids: [],
    ...overrides,
  };
}

function lifecycle(
  overrides: Partial<ProjectLifecycleResponse> = {}
): ProjectLifecycleResponse {
  return {
    project_id: "P1",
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
