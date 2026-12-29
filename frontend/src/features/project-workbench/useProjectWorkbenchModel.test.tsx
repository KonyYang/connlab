import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useProjectWorkbenchModel } from "./useProjectWorkbenchModel";

vi.mock("../../currentUser", () => ({getCurrentUserDisplayName: () => "Lab Operator"}));

const MockApiRequestError = vi.hoisted(
  () =>
    class MockApiRequestError extends Error {
      status: number;

      constructor(status: number, message: string) {
        super(message);
        this.status = status;
      }
    }
);

const apiMocks = vi.hoisted(() => ({
  previewBasicProjectWorkspace: vi.fn(),
  createBasicProjectWorkspace: vi.fn(),
  resumeBasicProjectWorkspace: vi.fn(),
  previewPublicProjectFolderBinding: vi.fn(),
  confirmPublicProjectFolderBinding: vi.fn(),
  getProjectFolderGeneration: vi.fn(),
  previewProjectFolderGeneration: vi.fn(),
  startProjectFolderGeneration: vi.fn(),
  resumeProjectFolderGeneration: vi.fn(),
  activateProjectLifecycle: vi.fn(),
  collectRequestMaterial: vi.fn(),
  closeProjectLifecycle: vi.fn(),
  closeProjectAdministrativeLifecycle: vi.fn(),
  closeProjectCompletedLifecycle: vi.fn(),
  confirmProjectTestPlanMatrixDraft: vi.fn(),
  createProjectTestPlanDraft: vi.fn(),
  executePublicFolderWorkflowPull: vi.fn(),
  executePublicFolderWorkflowSubmit: vi.fn(),
  executePublicFolderWorkflowSync: vi.fn(),
  restorePublicSyncMissing: vi.fn(),
  executeApprovalPackage: vi.fn(),
  fetchConfirmedMatrixTestRecordPreview: vi.fn(),
  fetchMatrixEditorSession: vi.fn(),
  fetchActiveConfirmedMatrixSnapshot: vi.fn(),
  fetchConfirmedMatrixRuntimeProjectionSnapshot: vi.fn(),
  fetchOfficialFolderCheck: vi.fn(),
  fetchOfficialWorkspacePreview: vi.fn(),
  fetchProjectBasicInformation: vi.fn(),
  fetchProjectFolderRequiredFormsPreview: vi.fn(),
  fetchProjectPackagePreview: vi.fn(),
  fetchProjectSection2SyncPreview: vi.fn(),
  fetchPublicDriveUploadPreview: vi.fn(),
  fetchRequestMaterialPreview: vi.fn(),
  generateProjectFolderRequiredForms: vi.fn(),
  getConfirmedFeeLatest: vi.fn(),
  getLatestProjectFolder: vi.fn(),
  getProject: vi.fn(),
  getProjectBasicInformation: vi.fn(),
  getProjectLifecycle: vi.fn(),
  getProjectOutputStatusSummary: vi.fn(),
  getProjectTestPlanDraft: vi.fn(),
  getPublicFolderWorkflowContext: vi.fn(),
  getRuntimeProjectionReadOnlySnapshot: vi.fn(),
  listExternalResources: vi.fn(),
  listProjectLtrs: vi.fn(),
  listProjectTestPlanDrafts: vi.fn(),
  listProjectTestPlanSourceCandidates: vi.fn(),
  openLocalProjectFolder: vi.fn(),
  openPublicProjectFolder: vi.fn(),
  openClosedProjectFolder: vi.fn(),
  placeEvidence: vi.fn(),
  previewApprovalPackage: vi.fn(),
  previewEvidencePlacement: vi.fn(),
  previewProjectTestPlanMatrixFromPath: vi.fn(),
  previewProjectTestPlanMatrixFromSourceCandidate: vi.fn(),
  previewPublicFolderWorkflowPull: vi.fn(),
  previewPublicFolderWorkflowSubmit: vi.fn(),
  previewPublicFolderWorkflowSync: vi.fn(),
  repairOfficialFolderStructure: vi.fn(),
  resumeProjectLifecycle: vi.fn(),
  stopProjectLifecycle: vi.fn(),
  syncProjectSection2FromConfirmedMatrix: vi.fn(),
  setPublicFolderWorkflowAutoSync: vi.fn(),
  updateProjectTestPlanMatrixDraft: vi.fn(),
  uploadPublicDriveProjectFolder: vi.fn(),
  validateProjectTestPlanMatrixDraft: vi.fn(),
  writeBackProjectApplicationForm: vi.fn(),
  createOfficialWorkspace: vi.fn(),
}));

vi.mock("../../api/client", () => ({
  ApiRequestError: MockApiRequestError,
  ...apiMocks,
}));

describe("useProjectWorkbenchModel", () => {
  const emptySession = {
    project_id: "project-1", active_confirmed_matrix_id: null, active_confirmed_revision: null,
    loaded_source: "authority", draft_status: "missing", stale_draft_present: false,
    editor_draft_id: null, editor_draft: null,
  };
  const savedSession = {
    ...emptySession, editor_draft_id: "saved", loaded_source: "draft", draft_status: "current",
    editor_draft: {
      groups: [{draft_group_id:"g", group_label:"Group Aa", group_key:"Aa", group_order:1, is_selected:true}],
      rows: [{draft_row_id:"r", row_order:1, test_item:"Visual", is_sample_row:false}],
      cells: [{draft_group_id:"g", draft_row_id:"r", cell_value:"3(a), 3(b)"}],
    },
  };

  beforeEach(() => {
    vi.clearAllMocks();
    for (const mock of [apiMocks.openPublicProjectFolder, apiMocks.openClosedProjectFolder]) {
      mock.mockResolvedValue({project_id: "project-1", status: "opened", message: "", local_official_folder_path: null});
    }
    apiMocks.createBasicProjectWorkspace.mockResolvedValue({operation_id:"basic-op",status:"completed",directory_available:true,official_project_folder_path:"D:/isolated/project",issues:[],message:null});
    apiMocks.previewBasicProjectWorkspace.mockResolvedValue({project_id:"project-1", status:"ready", directory_available:false, official_project_folder_path:"D:/isolated/project", target_identity:null, blockers:[], operation_id:null, expected_context:"basic"});
    apiMocks.previewPublicProjectFolderBinding.mockResolvedValue({project_id:"project-1", status:"bound", expected_context:"binding", public_folder_year:2026, full_ltr_number:"DL-2026-01-001", current_path:"D:/isolated/public", proposed_path:null, candidates:[], can_create:false, blockers:[]});
    apiMocks.getProjectFolderGeneration.mockResolvedValue(null);
    apiMocks.previewProjectFolderGeneration.mockImplementation(async () => ({ expected_context: "preview",
      workspace_preview: { ...await apiMocks.fetchOfficialWorkspacePreview(), generation_context: "preview" },
    }));
    apiMocks.startProjectFolderGeneration.mockResolvedValue({
      project_id: "project-1", operation_id: "operation", status: "completed", step: 8,
      completed_steps: [], message: "Project folder generation completed.",
    });
    apiMocks.getProject.mockResolvedValue({
      project_id: "project-1",
      product_name: "Connector Sample",
      requestor: "Lab User",
      status: "active",
    });
    apiMocks.getProjectBasicInformation.mockResolvedValue({
      project_id: "project-1",
      status: "empty",
      draft: null,
      latest_confirmed: null,
      field_suggestions: {},
      changed_source_fields: [],
      missing_required_fields: [],
      missing_required_labels: [],
      blockers: [],
      warnings: [],
    });
    apiMocks.getProjectLifecycle.mockResolvedValue(lifecycleResponse());
    apiMocks.activateProjectLifecycle.mockResolvedValue(lifecycleResponse());
    apiMocks.closeProjectLifecycle.mockResolvedValue(
      lifecycleResponse({
        lifecycle_state: "closed",
        closure_type: null,
        close_reason_category: "failed",
        close_reason_label: "Failed",
        status: "closed",
        status_label: "Closed",
        readonly: true,
        allowed_actions: ["activate"],
      })
    );
    apiMocks.listProjectLtrs.mockResolvedValue([]);
    apiMocks.listExternalResources.mockResolvedValue([]);
    apiMocks.getLatestProjectFolder.mockResolvedValue({
      project_folder_path: "D:/Projects/DL-2026-06-001",
    });
    apiMocks.getProjectOutputStatusSummary.mockResolvedValue({
      project_id: "project-1",
      active_draft_id: null,
      active_draft_version: null,
      items: [],
    });
    apiMocks.getConfirmedFeeLatest.mockResolvedValue({
      status: "current",
      current_confirmed_matrix_id: "CM1",
      current_confirmed_revision: 1,
      current_fee_rule_version_id: "fee-rule-1",
      fee_review_required_count: 0,
      confirmed_fee: null,
    });
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockRejectedValue(new MockApiRequestError(404, "No Matrix"));
    apiMocks.getProjectTestPlanDraft.mockRejectedValue(
      new MockApiRequestError(404, "No Matrix draft")
    );
    apiMocks.listProjectTestPlanDrafts.mockResolvedValue([]);
    apiMocks.fetchMatrixEditorSession.mockResolvedValue(emptySession);
    apiMocks.fetchProjectSection2SyncPreview.mockResolvedValue({
      project_id: "project-1",
      status: "blocked",
      blockers: [],
      warnings: [],
    });
    apiMocks.fetchProjectPackagePreview.mockResolvedValue({
      project_id: "project-1",
      status: "ready",
      project_folder: { status: "ready", path: "D:/Projects", message: "Ready." },
      authority_context: {
        matrix_source: "missing",
        confirmed_fee_status: "missing",
      },
      required_items: [],
      optional_items: [],
      blockers: [],
      warnings: [],
    });
    apiMocks.fetchOfficialWorkspacePreview.mockResolvedValue({
      project_id: "project-1",
      dl_number: "DL-2026-06-001",
      status: "completed",
      local_workspace_root: "D:/Projects",
      local_workspace_path: "D:/Projects/DL-2026-06-001",
      source_book_path: "D:/Projects/DL-2026-06-001/Source Book",
      template_path: "D:/Template",
      official_project_folder_path: "D:/Projects/DL-2026-06-001/Official",
      manifest_path: "D:/Projects/DL-2026-06-001/.connlab/manifest.json",
      template_root_mode: "template_root",
      blockers: [],
      warnings: [],
      planned_paths: [],
    });
    apiMocks.fetchRequestMaterialPreview.mockResolvedValue({
      project_id: "project-1",
      status: "collected",
      local_workspace_path: "D:/Projects/DL-2026-06-001",
      source_book_path: "D:/Projects/DL-2026-06-001/Source Book",
      official_project_folder_path: "D:/Projects/DL-2026-06-001/Official",
      items: [],
      blockers: [],
      warnings: [],
    });
    apiMocks.fetchProjectFolderRequiredFormsPreview.mockResolvedValue(
      blockedRequiredFormsPreview
    );
    apiMocks.fetchOfficialFolderCheck.mockResolvedValue({
      project_id: "project-1",
      status: "ready",
      local_workspace_path: "D:/Projects/DL-2026-06-001",
      official_project_folder_path: "D:/Projects/DL-2026-06-001/Official",
      required_folders: [],
      required_files: [],
      blockers: [],
      warnings: [],
      next_action: "none",
    });
    apiMocks.fetchPublicDriveUploadPreview.mockResolvedValue({
      project_id: "project-1",
      status: "ready",
      public_project_folder_path: "D:/Public/DL-2026-06-001",
      counts: {},
      items: [],
      blockers: [],
      warnings: [],
    });
    apiMocks.getPublicFolderWorkflowContext.mockResolvedValue(
      publicFolderWorkflowContext()
    );
    apiMocks.setPublicFolderWorkflowAutoSync.mockResolvedValue({
      project_id: "project-1",
      auto_sync_enabled: true,
      sync_locked: false,
      submitted_at: null,
      submit_operation_id: null,
      last_sync_operation_id: null,
      last_pull_operation_id: null,
      created_at: "2026-06-30T00:00:00Z",
      updated_at: "2026-06-30T00:00:00Z",
    });
    apiMocks.previewPublicFolderWorkflowSync.mockResolvedValue(
      publicFolderWorkflowPreview("sync")
    );
    apiMocks.previewPublicFolderWorkflowSubmit.mockResolvedValue(
      publicFolderWorkflowPreview("submit")
    );
    apiMocks.previewPublicFolderWorkflowPull.mockResolvedValue(
      publicFolderWorkflowPreview("pull")
    );
    apiMocks.executePublicFolderWorkflowSync.mockResolvedValue(
      publicFolderWorkflowResult("sync")
    );
    apiMocks.executePublicFolderWorkflowSubmit.mockResolvedValue(
      publicFolderWorkflowResult("submit")
    );
    apiMocks.executePublicFolderWorkflowPull.mockResolvedValue(
      publicFolderWorkflowResult("pull")
    );
    apiMocks.fetchProjectBasicInformation.mockResolvedValue({
      project_id: "project-1",
      status: "unconfirmed",
      draft: { values: {} },
      latest_confirmed: null,
      field_suggestions: {},
      changed_source_fields: [],
      missing_required_fields: ["project_leader"],
      missing_required_labels: ["Project Leader"],
      blockers: [],
      warnings: [],
    });
    apiMocks.listProjectTestPlanSourceCandidates.mockResolvedValue({
      candidates: [],
      warnings: [],
    });
    apiMocks.createOfficialWorkspace.mockResolvedValue({
      project_id: "project-1",
      status: "completed",
      local_workspace_path: "D:/Projects/DL-2026-06-001",
      official_project_folder_path: "D:/Projects/DL-2026-06-001/Official",
      manifest_path: "D:/Projects/DL-2026-06-001/.connlab/manifest.json",
      copied_paths: [],
      skipped_paths: [],
      warnings: [],
    });
    apiMocks.collectRequestMaterial.mockResolvedValue({
      project_id: "project-1",
      status: "collected",
      local_workspace_path: "D:/Projects/DL-2026-06-001",
      source_book_path: "D:/Projects/DL-2026-06-001/Source Book",
      official_project_folder_path: "D:/Projects/DL-2026-06-001/Official",
      items: [],
      blockers: [],
      warnings: [],
      collection_id: "collection-1",
      copied_paths: [],
      already_present_paths: [],
      skipped_paths: [],
      missing_source_paths: [],
      conflict_paths: [],
    });
    apiMocks.writeBackProjectApplicationForm.mockResolvedValue({
      project_id: "project-1",
      target_path: "D:/Projects/DL-2026-06-001/Official/Submitted Material/request.docx",
      status: "updated",
      changed_fields: [],
      unchanged_fields: [],
      warnings: [],
      output_record_id: "application-form-output-1",
    });
  });

  const entryProject = {project_id: "project-1", status: "active", product_name: "Connector", requestor: "Lab"};
  const activeMatrix = (projectId: string, id: string) => ({
    project_id: projectId, confirmed_matrix_id: id, preview_status: "empty", groups: [],
  });

  it("reuses only the current route's project and checks Matrix, LTR and access on each visit", async () => {
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValueOnce(activeMatrix("project-1", "A"));
    apiMocks.listProjectLtrs.mockResolvedValueOnce([{ltr_number: "DL-2026-09-001"}]);
    const first = renderHook(() => useProjectWorkbenchModel("project-1", entryProject));
    await waitFor(() => expect(first.result.current.confirmedFeeLatest?.status).toBe("current"));
    expect(first.result.current.latestLtr).toBe("DL-2026-09-001");
    expect(first.result.current.activeMatrixPreview?.confirmed_matrix_id).toBe("A");
    expect(first.result.current.basicWorkspace?.preview?.project_id).toBe("project-1");
    expect(first.result.current.publicFolderWorkflowContext?.project_id).toBe("project-1");
    expect(first.result.current.basicInformation?.project_id).toBe("project-1");
    expect(first.result.current.outputStatusSummary?.project_id).toBe("project-1");
    first.unmount();

    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValueOnce(activeMatrix("project-1", "B"));
    apiMocks.getProjectLifecycle.mockResolvedValueOnce(lifecycleResponse({readonly:true, lifecycle_state:"closed"}));
    const second = renderHook(() => useProjectWorkbenchModel("project-1", entryProject));
    await waitFor(() => expect(second.result.current.confirmedFeeLatest?.status).toBe("current"));
    expect(second.result.current.lifecycle?.readonly).toBe(true);
    expect(second.result.current.activeMatrixPreview?.confirmed_matrix_id).toBe("B");
    expect(second.result.current.latestLtr).toBeNull();
    expect(apiMocks.getProject).not.toHaveBeenCalled();
    expect(apiMocks.fetchConfirmedMatrixTestRecordPreview).toHaveBeenCalledTimes(2);
    expect(apiMocks.getProjectLifecycle).toHaveBeenCalledTimes(2);
    expect(apiMocks.listProjectLtrs).toHaveBeenCalledTimes(2);
    expect(apiMocks.getProjectFolderGeneration).toHaveBeenCalledTimes(2);
    expect(apiMocks.fetchActiveConfirmedMatrixSnapshot).not.toHaveBeenCalled();
    expect(apiMocks.fetchMatrixEditorSession).not.toHaveBeenCalled();
    expect(apiMocks.listProjectTestPlanDrafts).not.toHaveBeenCalled();
    expect(apiMocks.fetchConfirmedMatrixRuntimeProjectionSnapshot).not.toHaveBeenCalled();
    expect(apiMocks.listProjectTestPlanSourceCandidates).not.toHaveBeenCalled();
    expect(apiMocks.fetchProjectSection2SyncPreview).not.toHaveBeenCalled();
    expect(apiMocks.fetchProjectPackagePreview).not.toHaveBeenCalled();
    expect(apiMocks.fetchRequestMaterialPreview).not.toHaveBeenCalled();
    expect(apiMocks.fetchProjectFolderRequiredFormsPreview).not.toHaveBeenCalled();
    expect(apiMocks.fetchOfficialFolderCheck).not.toHaveBeenCalled();
    expect(apiMocks.fetchPublicDriveUploadPreview).not.toHaveBeenCalled();
    await act(() => second.result.current.onRefreshRequiredForms());
    expect(apiMocks.fetchProjectFolderRequiredFormsPreview).toHaveBeenCalledWith("project-1");
    expect(apiMocks.generateProjectFolderRequiredForms).not.toHaveBeenCalled();
  });

  it("reads only the saved Matrix Editor plan when a confirmed version is missing", async () => {
    apiMocks.fetchMatrixEditorSession.mockResolvedValueOnce(savedSession);
    const {result} = renderHook(() => useProjectWorkbenchModel("project-1", entryProject));
    await waitFor(() => expect(result.current.matrixDraftLoading).toBe(false));
    expect(result.current.activeMatrixPreview).toBeNull();
    expect(result.current.matrixEditorDraft).toEqual(savedSession.editor_draft);
    expect(result.current.matrixDraft).toBeNull();
    expect(apiMocks.fetchMatrixEditorSession).toHaveBeenCalledTimes(1);
    expect(apiMocks.listProjectTestPlanDrafts).not.toHaveBeenCalled();
    expect(apiMocks.createProjectTestPlanDraft).not.toHaveBeenCalled();
  });

  it.each([
    {...savedSession, project_id:"project-2"},
    {...savedSession, active_confirmed_matrix_id:"changed"},
    {...savedSession, draft_status:"stale"},
    {...savedSession, editor_draft_id:null},
    {...emptySession, stale_draft_present:true},
  ])("never falls through to a legacy plan when the session conflicts (%#)", async seed => {
    apiMocks.fetchMatrixEditorSession.mockResolvedValueOnce(seed);
    const {result} = renderHook(() => useProjectWorkbenchModel("project-1", entryProject));
    await waitFor(() => expect(result.current.matrixDraftLoading).toBe(false));
    expect(result.current.matrixDraftError).toBeTruthy();
    expect(result.current.matrixEditorDraft).toBeNull();
    expect(result.current.matrixDraft).toBeNull();
    expect(apiMocks.listProjectTestPlanDrafts).not.toHaveBeenCalled();
  });

  it("does not replace a new project with a delayed editor draft from the previous one", async () => {
    let finish!: (value: unknown) => void;
    apiMocks.fetchMatrixEditorSession.mockImplementationOnce(() => new Promise(resolve => {finish = resolve;}));
    const {result, rerender} = renderHook(({id}) => useProjectWorkbenchModel(id, {...entryProject, project_id:id}), {
      initialProps:{id:"project-1"},
    });
    await waitFor(() => expect(apiMocks.fetchMatrixEditorSession).toHaveBeenCalledTimes(1));
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValueOnce(activeMatrix("project-2", "new"));
    apiMocks.getProjectLifecycle.mockResolvedValueOnce(lifecycleResponse({project_id:"project-2"}));
    rerender({id:"project-2"});
    await waitFor(() => expect(result.current.activeMatrixPreview?.confirmed_matrix_id).toBe("new"));
    await act(async () => finish(savedSession));
    expect(result.current.matrixEditorDraft).toBeNull();
    expect(result.current.matrixDraft).toBeNull();
    expect(result.current.matrixDraftError).toBeNull();
  });

  it("keeps a draft preview when there is no confirmed Matrix and never runs the old projection", async () => {
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockRejectedValueOnce(new MockApiRequestError(404, "No Matrix"));
    const draft = {project_id:"project-1", draft_id:"draft", status:"draft", payload:{groups:[{group_key:"Aa", steps:[{test_item:"Visual"}]}]}};
    apiMocks.listProjectTestPlanDrafts.mockResolvedValueOnce([draft]);
    const {result} = renderHook(() => useProjectWorkbenchModel("project-1", entryProject));
    await waitFor(() => expect(result.current.matrixCandidateDraft?.draft_id).toBe("draft"));
    expect(result.current.activeConfirmedMatrixError).toBeNull();
    expect(result.current.matrixEditorDraft).toBeNull();
    expect(apiMocks.getProjectTestPlanDraft).not.toHaveBeenCalled();
    expect(result.current.activeMatrixPreview).toBeNull();
    expect(apiMocks.getRuntimeProjectionReadOnlySnapshot).not.toHaveBeenCalled();
  });

  it("ignores obsolete Matrix reads and discards an entry belonging to another project", async () => {
    let release!: (value: unknown) => void;
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockImplementationOnce(() => new Promise(resolve => {release = resolve;}));
    const {result, rerender} = renderHook(({id}) => useProjectWorkbenchModel(id, entryProject), {
      initialProps: {id: "project-1"},
    });
    expect(result.current.activeConfirmedMatrixLoading).toBe(true);
    apiMocks.getProject.mockResolvedValueOnce({...entryProject, project_id:"project-2"});
    apiMocks.getProjectLifecycle.mockResolvedValueOnce(lifecycleResponse({project_id:"project-2"}));
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValueOnce(activeMatrix("project-2", "new"));
    rerender({id:"project-2"});
    await waitFor(() => expect(result.current.project?.project_id).toBe("project-2"));
    await act(async () => release(activeMatrix("project-1", "old")));
    expect(result.current.activeMatrixPreview?.confirmed_matrix_id).toBe("new");
    expect(apiMocks.getProject).toHaveBeenCalledTimes(1);
    expect(apiMocks.getProject).toHaveBeenCalledWith("project-2");
  });

  it.each(["offline", "foreign", "unversioned"])("keeps an %s Matrix distinct from a missing Matrix", async reason => {
    if (reason === "offline") {
      apiMocks.fetchConfirmedMatrixTestRecordPreview.mockRejectedValueOnce(new MockApiRequestError(503, "Offline"));
    } else {
      apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValueOnce(
        reason === "foreign" ? activeMatrix("project-2", "B") : activeMatrix("project-1", "")
      );
    }
    const {result} = renderHook(() => useProjectWorkbenchModel("project-1", entryProject));
    await waitFor(() => expect(result.current.activeConfirmedMatrixLoading).toBe(false));
    expect(result.current.activeConfirmedMatrixError).toMatch(/Unable to verify/);
    expect(result.current.activeMatrixPreview).toBeNull();
    expect(apiMocks.listProjectTestPlanDrafts).not.toHaveBeenCalled();
  });

  it("retains completed legacy issues after its resume-only recovery in the Workbench model", async () => {
    const issues=[{key:"ir_dwv_record",label:"IR&DWV blank record",message:"Record template is missing."}];
    const saved={project_id:"project-1",operation_id:"legacy",status:"interrupted",step:3,completed_steps:[],message:"Resume saved generation."};
    apiMocks.getProjectFolderGeneration.mockResolvedValue(saved);
    apiMocks.resumeProjectFolderGeneration.mockResolvedValue({...saved,status:"completed",issues,outcome:"partial"});
    const {result}=renderHook(()=>useProjectWorkbenchModel("project-1"));
    await waitFor(()=>expect(result.current.officialWorkspaceCanResume).toBe(true));await act(()=>result.current.onResumeLegacyWorkspace!());
    expect(result.current.officialWorkspaceCanResume).toBe(false);expect(result.current.legacyWorkspaceCompletion).toEqual({operationId:"legacy",issues,error:null});
    expect(apiMocks.startProjectFolderGeneration).not.toHaveBeenCalled();expect(apiMocks.createBasicProjectWorkspace).not.toHaveBeenCalled();
  });
  it("cancels first-time sync without creating the public folder", async () => {
    apiMocks.previewPublicProjectFolderBinding.mockResolvedValue({project_id:"project-1",status:"review_required",has_previous_binding:false,expected_context:"new",candidates:[],can_create:true,proposed_path:"D:/isolated/new",blockers:[]});
    const {result}=renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.project).toBeTruthy());
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("sync"));
    expect(result.current.publicFolderWorkflowConfirmingOperation).toBe("sync");
    expect(result.current.publicFolderBinding?.preview).toBeNull();
    act(() => result.current.onCancelPublicFolderWorkflowOperation("sync"));
    expect(apiMocks.confirmPublicProjectFolderBinding).not.toHaveBeenCalled();
    expect(apiMocks.executePublicFolderWorkflowSync).not.toHaveBeenCalled();
  });
  it("locks ordinary sync while a selected restore is pending and ignores results from another project", async () => {
    const {result, rerender} = renderHook(({id}) => useProjectWorkbenchModel(id), {initialProps:{id:"project-1"}});
    await waitFor(() => expect(result.current.project).toBeTruthy());
    const selection = [{relative_path:"Submitted Material/a.pdf", restore_token:"reviewed"}];
    let resolve!: (value: {items: never[]}) => void;
    apiMocks.restorePublicSyncMissing.mockImplementationOnce(() => new Promise(done => {resolve=done;}));
    let pending!: Promise<unknown>;
    act(() => {pending = result.current.onRestorePublicSyncMissing!(selection);});
    expect(result.current.publicFolderWorkflowBusyOperation).toBe("sync");
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("sync"));
    expect(apiMocks.previewPublicFolderWorkflowSync).not.toHaveBeenCalled();
    expect(apiMocks.restorePublicSyncMissing).toHaveBeenCalledWith("project-1", selection);
    rerender({id:"project-2"});
    await act(async () => {resolve({items:[]}); expect(await pending).toBeNull();});
    expect(result.current.publicFolderWorkflowBusyOperation).toBeNull();
    expect(apiMocks.executePublicFolderWorkflowSync).not.toHaveBeenCalled();
  });

  it("copies new files in a bound folder immediately and requires approval for local edits", async () => {
    const add = {kind:"file", relative_path:"new.txt", action:"add", status:"ready"};
    apiMocks.previewPublicFolderWorkflowSync.mockResolvedValueOnce(publicFolderWorkflowPreview("sync", {items:[add]}));
    const {result}=renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.project).toBeTruthy());
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("sync"));
    expect(apiMocks.executePublicFolderWorkflowSync).toHaveBeenCalledTimes(1);
    expect(apiMocks.executePublicFolderWorkflowSync.mock.calls[0][1]).toMatchObject({replace_paths: []});
    apiMocks.previewPublicFolderWorkflowSync.mockResolvedValue(publicFolderWorkflowPreview("sync", {
      items:[add,{...add,relative_path:"changed.txt",action:"update"}],required_confirmations:["confirm_updates"],
    }));
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("sync"));
    expect(result.current.publicFolderWorkflowConfirmingOperation).toBe("sync");
    expect(apiMocks.executePublicFolderWorkflowSync).toHaveBeenCalledTimes(1);
    await act(() => result.current.onConfirmPublicFolderWorkflowOperation("sync", []));
    expect(apiMocks.executePublicFolderWorkflowSync.mock.calls[1][1]).toMatchObject({replace_paths: []});
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("sync"));
    await act(() => result.current.onConfirmPublicFolderWorkflowOperation("sync", ["changed.txt"]));
    expect(apiMocks.executePublicFolderWorkflowSync).toHaveBeenLastCalledWith("project-1",expect.objectContaining({replace_paths:["changed.txt"]}));
  });
  it("remembers matching managed copies when there is nothing to upload", async () => {
    apiMocks.previewPublicFolderWorkflowSync.mockResolvedValue(publicFolderWorkflowPreview("sync", {
      items: [{kind: "file", relative_path: "reviewed.docx", action: "reconcile", status: "ready"}],
    }));
    const {result} = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.project).toBeTruthy());
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("sync"));
    expect(apiMocks.executePublicFolderWorkflowSync).toHaveBeenCalledTimes(1);
    expect(apiMocks.executePublicFolderWorkflowSync.mock.calls[0][1]).not.toHaveProperty("confirm_updates");
  });

  it.each([null, "D:/isolated/old"])("offers reassociation after losing a registered folder (%s)", async oldPath => {
    apiMocks.previewPublicProjectFolderBinding.mockResolvedValue({
      project_id: "project-1", status: "review_required", expected_context: "relink",
      has_previous_binding: true, candidates: [], can_create: true, current_path: oldPath,
      proposed_path: "D:/isolated/replacement", blockers: [],
    });
    const {result} = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.project).toBeTruthy());
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("sync"));
    expect(result.current.publicFolderBinding?.preview?.expected_context).toBe("relink");
    expect(apiMocks.previewPublicFolderWorkflowSync).not.toHaveBeenCalled();
    expect(apiMocks.executePublicFolderWorkflowSync).not.toHaveBeenCalled();
  });

  it("blocks inaccessible public discovery instead of offering a new folder", async () => {
    apiMocks.previewPublicProjectFolderBinding.mockResolvedValue({project_id:"project-1",status:"blocked",expected_context:"blocked",candidates:[],can_create:false,blockers:["Cannot access D:/isolated/public/2026"]});
    const {result}=renderHook(() => useProjectWorkbenchModel("project-1"));await waitFor(() => expect(result.current.project).toBeTruthy());
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("sync"));
    expect(result.current.publicFolderBinding?.preview).toBeNull();expect(result.current.publicFolderWorkflowError).toContain("Cannot access");expect(apiMocks.previewPublicFolderWorkflowSync).not.toHaveBeenCalled();
  });
  it("ignores late public binding discovery after switching projects", async () => {
    let resolve!: (value: unknown) => void;apiMocks.previewPublicProjectFolderBinding.mockReturnValueOnce(new Promise(r => {resolve=r;}));
    const {result,rerender}=renderHook(({id}) => useProjectWorkbenchModel(id),{initialProps:{id:"project-1"}});await waitFor(() => expect(result.current.project).toBeTruthy());
    let pending!:Promise<void>;act(() => {pending=result.current.onPreviewPublicFolderWorkflowOperation("sync");});
    apiMocks.getProject.mockResolvedValue({project_id:"project-2",product_name:"Second",requestor:"Lab",status:"active"});rerender({id:"project-2"});await waitFor(() => expect(result.current.project?.project_id).toBe("project-2"));
    await act(async () => {resolve({project_id:"project-1",status:"review_required",expected_context:"old",candidates:[],can_create:true,blockers:[]});await pending;});
    expect(result.current.publicFolderBinding?.preview).toBeNull();expect(apiMocks.previewPublicFolderWorkflowSync).not.toHaveBeenCalled();
  });
  it("does not continue sync after an old project's binding confirmation returns", async () => {
    const binding={project_id:"project-1",status:"review_required",expected_context:"review",candidates:[{candidate_id:"one",path:"D:/isolated/one"}],can_create:false,blockers:[]};
    apiMocks.previewPublicProjectFolderBinding.mockResolvedValue(binding);let resolve!:(value:unknown)=>void;apiMocks.confirmPublicProjectFolderBinding.mockReturnValueOnce(new Promise(r=>{resolve=r;}));
    const {result,rerender}=renderHook(({id}) => useProjectWorkbenchModel(id),{initialProps:{id:"project-1"}});await waitFor(() => expect(result.current.project).toBeTruthy());
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("sync"));let pending!:Promise<void>;act(()=>{pending=result.current.publicFolderBinding!.onConfirm("one");});
    apiMocks.getProject.mockResolvedValue({project_id:"project-2",product_name:"Second",requestor:"Lab",status:"active"});rerender({id:"project-2"});await waitFor(() => expect(result.current.project?.project_id).toBe("project-2"));
    await act(async()=>{resolve({...binding,status:"bound"});await pending;});expect(result.current.publicFolderBinding?.preview).toBeNull();expect(apiMocks.previewPublicFolderWorkflowSync).not.toHaveBeenCalled();
  });
  it("requires explicit confirmation even for one public folder candidate before sync preview", async () => {
    const binding = {project_id:"project-1", status:"review_required", expected_context:"reviewed", public_folder_year:2026, full_ltr_number:"DL-2026-01-001", current_path:null, proposed_path:null, candidates:[{candidate_id:"candidate",path:"D:/isolated/public/old description"}],can_create:false,blockers:[]};
    apiMocks.previewPublicProjectFolderBinding.mockResolvedValue(binding);
    apiMocks.confirmPublicProjectFolderBinding.mockResolvedValue({...binding,status:"bound"});
    const {result} = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.project).toBeTruthy());
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("sync"));
    expect(apiMocks.previewPublicFolderWorkflowSync).not.toHaveBeenCalled();
    expect(result.current.publicFolderBinding?.preview?.status).toBe("review_required");
    await act(() => result.current.publicFolderBinding!.onConfirm("candidate"));
    expect(apiMocks.confirmPublicProjectFolderBinding).toHaveBeenCalledWith("project-1",{expected_context:"reviewed",candidate_id:"candidate"});
    expect(apiMocks.previewPublicFolderWorkflowSync).toHaveBeenCalledTimes(1);
  });
  it("does not silently turn on auto sync before public binding is confirmed", async () => {
    apiMocks.previewPublicProjectFolderBinding.mockResolvedValue({project_id:"project-1",status:"review_required",has_previous_binding:false,expected_context:"new",candidates:[],can_create:true,proposed_path:"D:/isolated/new",blockers:[]});
    const {result} = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.project).toBeTruthy());
    await act(() => result.current.onSetPublicFolderWorkflowAutoSync(true));
    expect(apiMocks.setPublicFolderWorkflowAutoSync).not.toHaveBeenCalled();
    expect(result.current.publicFolderBinding?.preview?.status).toBe("review_required");
  });
  it("loads and saves backend-owned public folder Auto sync state", async () => {
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));

    await waitFor(() =>
      expect(result.current.publicFolderWorkflowContext?.auto_sync_enabled).toBe(false)
    );

    await act(async () => {
      await result.current.onSetPublicFolderWorkflowAutoSync(true);
    });

    expect(apiMocks.setPublicFolderWorkflowAutoSync).toHaveBeenCalledWith(
      "project-1",
      true
    );
    expect(result.current.publicFolderWorkflowMessage).toBe("Auto sync enabled.");
  });

  it("uses preview-first Submit before executing with the preview hash", async () => {
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));

    await waitFor(() => expect(apiMocks.getProject).toHaveBeenCalledTimes(1));

    await act(async () => {
      await result.current.onPreviewPublicFolderWorkflowOperation("submit");
    });

    expect(apiMocks.previewPublicFolderWorkflowSubmit).toHaveBeenCalledWith("project-1");
    expect(result.current.publicFolderWorkflowConfirmingOperation).toBe("submit");
    expect(apiMocks.executePublicFolderWorkflowSubmit).not.toHaveBeenCalled();

    await act(async () => {
      await result.current.onConfirmPublicFolderWorkflowOperation("submit");
    });

    expect(apiMocks.executePublicFolderWorkflowSubmit).toHaveBeenCalledWith(
      "project-1",
      {
        preview_hash: "submit-preview-hash",
        confirmed: true,
        confirm_directory_creation: true,
        operator: null,
      }
    );
    expect(result.current.publicFolderWorkflowConfirmingOperation).toBeNull();
    expect(apiMocks.openClosedProjectFolder).toHaveBeenCalledExactlyOnceWith("project-1");
  });

  it("submits only the material selection reviewed by the server", async () => {
    const path = "Submitted Material/Renamed test record.docx";
    const candidate = {relative_path: path, label: "Test Record"};
    apiMocks.previewPublicFolderWorkflowSubmit
      .mockResolvedValueOnce(publicFolderWorkflowPreview("submit", {
        status: "conflict", conflicts: ["Review materials for this submission."], material_candidates: [candidate],
      }))
      .mockResolvedValueOnce(publicFolderWorkflowPreview("submit", {
        preview_hash: "selected-materials-hash", material_candidates: [candidate], selected_material_paths: [path],
      }));
    const {result} = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(apiMocks.getProject).toHaveBeenCalledTimes(1));

    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("submit"));
    expect(result.current.publicFolderWorkflowConfirmingOperation).toBeNull();
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("submit", {selectedMaterialPaths: [path]}));
    expect(apiMocks.previewPublicFolderWorkflowSubmit).toHaveBeenLastCalledWith("project-1", [path]);
    expect(apiMocks.executePublicFolderWorkflowSubmit).not.toHaveBeenCalled();

    await act(() => result.current.onConfirmPublicFolderWorkflowOperation("submit"));
    expect(apiMocks.executePublicFolderWorkflowSubmit).toHaveBeenCalledWith("project-1", expect.objectContaining({
      preview_hash: "selected-materials-hash", selected_material_paths: [path], confirmed: true,
    }));
  });

  it("allows a partial sync only after explicit existing-folder confirmation and allows cancel", async () => {
    apiMocks.previewPublicFolderWorkflowSync.mockResolvedValue(publicFolderWorkflowPreview("sync", {
      status: "partial", conflicts: ["conflict"], required_confirmations: ["confirm_existing_public_folder"],
    }));
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(apiMocks.getProject).toHaveBeenCalledTimes(1));
    await act(async () => { await result.current.onPreviewPublicFolderWorkflowOperation("sync"); });
    expect(result.current.publicFolderWorkflowConfirmingOperation).toBe("sync");
    act(() => result.current.onCancelPublicFolderWorkflowOperation("sync"));
    expect(apiMocks.executePublicFolderWorkflowSync).not.toHaveBeenCalled();
    await act(async () => { await result.current.onPreviewPublicFolderWorkflowOperation("sync"); });
    await act(async () => { await result.current.onConfirmPublicFolderWorkflowOperation("sync"); });
    expect(apiMocks.executePublicFolderWorkflowSync).toHaveBeenCalledWith("project-1", expect.objectContaining({ confirmed: true, confirm_existing_public_folder: true }));
  });

  it("reports a partial sync without claiming all files completed", async () => {
    apiMocks.previewPublicFolderWorkflowSync.mockResolvedValue(publicFolderWorkflowPreview("sync", { status: "partial", conflicts: ["Conflict"] }));
    apiMocks.executePublicFolderWorkflowSync.mockResolvedValue({ ...publicFolderWorkflowResult("sync"), status: "partial", counts: { add: 1, conflict: 1 }, items: [{ kind: "file", relative_path: "conflict.txt", local_path: null, public_path: null, action: "conflict", status: "conflict", message: "Manual review" }] });
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(apiMocks.getProject).toHaveBeenCalledTimes(1));
    await act(async () => { await result.current.onPreviewPublicFolderWorkflowOperation("sync"); });
    await act(async () => { await result.current.onConfirmPublicFolderWorkflowOperation("sync"); });
    expect(result.current.publicFolderWorkflowMessage).toBeNull();
    expect(result.current.publicFolderWorkflowResults.sync?.counts.conflict).toBe(1);
    expect(apiMocks.openPublicProjectFolder).not.toHaveBeenCalled();
    expect(result.current.publicFolderWorkflowResults.sync?.items?.[0].relative_path).toBe("conflict.txt");
  });

  it.each(["sync", "pull"] as const)("opens the matching registered folder once after confirmed %s", async operation => {
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.project).toBeTruthy());
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation(operation));
    expect(apiMocks.openPublicProjectFolder).not.toHaveBeenCalled();
    expect(apiMocks.openClosedProjectFolder).not.toHaveBeenCalled();
    await act(() => result.current.onConfirmPublicFolderWorkflowOperation(operation));
    const opener = operation === "sync" ? apiMocks.openPublicProjectFolder : apiMocks.openClosedProjectFolder;
    expect(opener).toHaveBeenCalledExactlyOnceWith("project-1");
  });

  it("keeps successful sync separate from a folder-open error", async () => {
    apiMocks.openPublicProjectFolder.mockResolvedValueOnce({project_id: "project-1", status: "blocked", message: "Reconnect the drive."});
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.project).toBeTruthy());
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("sync"));
    await act(() => result.current.onConfirmPublicFolderWorkflowOperation("sync"));
    expect(result.current.publicFolderWorkflowResults.sync?.status).toBe("completed");
    expect(result.current.publicFolderWorkflowFeedbackOperation).toBe("sync");
    expect(result.current.publicFolderWorkflowError).toMatch(/completed.*Reconnect the drive/);
    expect(apiMocks.executePublicFolderWorkflowSync).toHaveBeenCalledTimes(1);
  });

  it("does not supersede an Auto sync change with another preview", async () => {
    let finish!: (value: { project_id: string; auto_sync_enabled: boolean; sync_locked: boolean; submitted_at: null }) => void;
    apiMocks.setPublicFolderWorkflowAutoSync.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.project).toBeTruthy());
    let pending!: Promise<void>;
    act(() => { pending = result.current.onSetPublicFolderWorkflowAutoSync(true); });
    await waitFor(() => expect(apiMocks.setPublicFolderWorkflowAutoSync).toHaveBeenCalledTimes(1));
    await act(async () => { await result.current.onPreviewPublicFolderWorkflowOperation("sync"); });
    expect(apiMocks.previewPublicFolderWorkflowSync).not.toHaveBeenCalled();
    await act(async () => { finish({project_id:"project-1", auto_sync_enabled:true, sync_locked:false, submitted_at:null}); await pending; });
    expect(result.current.publicFolderWorkflowAutoSyncBusy).toBe(false);
    await act(async () => { await result.current.onPreviewPublicFolderWorkflowOperation("sync"); });
    expect(result.current.publicFolderWorkflowConfirmingOperation).toBe("sync");
  });

  it("creates the first public folder and copies files with one confirmation", async () => {
    const binding = {project_id:"project-1", status:"review_required", expected_context:"new-folder", has_previous_binding:false, candidates:[], can_create:true, blockers:[]};
    apiMocks.previewPublicProjectFolderBinding.mockResolvedValue(binding);
    apiMocks.previewPublicFolderWorkflowSync.mockResolvedValueOnce(publicFolderWorkflowPreview("sync", {required_confirmations:["create_missing_public_directories"],items:[{kind:"directory",action:"add",relative_path:"."}]}));
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.project).toBeTruthy());
    await act(() => result.current.onPreviewPublicFolderWorkflowOperation("sync"));
    expect(result.current.publicFolderBinding?.preview).toBeNull();
    expect(result.current.publicFolderWorkflowConfirmingOperation).toBe("sync");
    expect(apiMocks.confirmPublicProjectFolderBinding).not.toHaveBeenCalled();
    expect(apiMocks.executePublicFolderWorkflowSync).not.toHaveBeenCalled();
    await act(() => result.current.onConfirmPublicFolderWorkflowOperation("sync"));
    expect(apiMocks.executePublicFolderWorkflowSync).toHaveBeenCalledWith("project-1",expect.objectContaining({confirm_directory_creation:true}));
  });

  it("keeps sync confirmation reachable when Auto sync is clicked during a slow preview", async () => {
    let resolvePreview!: (value: ReturnType<typeof publicFolderWorkflowPreview>) => void;
    apiMocks.previewPublicFolderWorkflowSync.mockReturnValueOnce(new Promise(resolve => { resolvePreview = resolve; }));
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.project).toBeTruthy());
    let pending!: Promise<void>;
    act(() => { pending = result.current.onPreviewPublicFolderWorkflowOperation("sync"); });
    await waitFor(() => expect(apiMocks.previewPublicFolderWorkflowSync).toHaveBeenCalledTimes(1));
    await act(async () => { await result.current.onSetPublicFolderWorkflowAutoSync(true); });
    await act(async () => { resolvePreview(publicFolderWorkflowPreview("sync")); await pending; });
    expect(result.current.publicFolderWorkflowBusyOperation).toBeNull();
    expect(result.current.publicFolderWorkflowConfirmingOperation).toBe("sync");
    expect(apiMocks.setPublicFolderWorkflowAutoSync).not.toHaveBeenCalled();
    expect(apiMocks.executePublicFolderWorkflowSync).not.toHaveBeenCalled();
    await act(async () => { await result.current.onConfirmPublicFolderWorkflowOperation("sync"); });
    expect(apiMocks.executePublicFolderWorkflowSync).toHaveBeenCalledTimes(1);
  });

  it("ignores a late sync preview after switching projects", async () => {
    let resolvePreview!: (value: ReturnType<typeof publicFolderWorkflowPreview>) => void;
    apiMocks.previewPublicFolderWorkflowSync.mockImplementationOnce(() => new Promise((resolve) => { resolvePreview = resolve; }));
    const { result, rerender } = renderHook(({ id }) => useProjectWorkbenchModel(id), { initialProps: { id: "project-1" } });
    await waitFor(() => expect(result.current.project?.project_id).toBe("project-1"));
    let pending!: Promise<void>;
    act(() => { pending = result.current.onPreviewPublicFolderWorkflowOperation("sync"); });
    await waitFor(() => expect(apiMocks.previewPublicFolderWorkflowSync).toHaveBeenCalled());
    apiMocks.getProject.mockResolvedValue({ project_id: "project-2", product_name: "Second", requestor: "Lab", status: "active" });
    rerender({ id: "project-2" });
    await waitFor(() => expect(result.current.project?.project_id).toBe("project-2"));
    await act(async () => { resolvePreview(publicFolderWorkflowPreview("sync")); await pending; });
    expect(result.current.publicFolderWorkflowConfirmingOperation).toBeNull();
    expect(result.current.publicFolderWorkflowPreviews.sync).toBeNull();
  });

  it("allows the next project to preview while an old request is pending without releasing its new owner", async () => {
    let finishOld!: (value: ReturnType<typeof publicFolderWorkflowPreview>) => void;
    let finishNew!: (value: ReturnType<typeof publicFolderWorkflowPreview>) => void;
    apiMocks.previewPublicFolderWorkflowSync
      .mockReturnValueOnce(new Promise(resolve => { finishOld = resolve; }))
      .mockReturnValueOnce(new Promise(resolve => { finishNew = resolve; }));
    const { result, rerender } = renderHook(({id}) => useProjectWorkbenchModel(id), {initialProps:{id:"project-1"}});
    await waitFor(() => expect(result.current.project).toBeTruthy());
    let oldRequest!: Promise<void>;
    act(() => { oldRequest = result.current.onPreviewPublicFolderWorkflowOperation("sync"); });
    await waitFor(() => expect(apiMocks.previewPublicFolderWorkflowSync).toHaveBeenCalledTimes(1));
    apiMocks.getProject.mockResolvedValue({project_id:"project-2", product_name:"Second", requestor:"Lab", status:"active"});
    apiMocks.previewPublicProjectFolderBinding.mockResolvedValue({project_id:"project-2",status:"bound",blockers:[]});
    rerender({id:"project-2"});
    await waitFor(() => expect(result.current.project?.project_id).toBe("project-2"));
    let newRequest!: Promise<void>;
    act(() => { newRequest = result.current.onPreviewPublicFolderWorkflowOperation("sync"); });
    await waitFor(() => expect(apiMocks.previewPublicFolderWorkflowSync).toHaveBeenCalledTimes(2));
    await act(async () => { finishOld(publicFolderWorkflowPreview("sync")); await oldRequest; });
    await act(async () => { await result.current.onSetPublicFolderWorkflowAutoSync(true); });
    expect(apiMocks.setPublicFolderWorkflowAutoSync).not.toHaveBeenCalled();
    await act(async () => { finishNew(publicFolderWorkflowPreview("sync", {project_id:"project-2"})); await newRequest; });
    expect(result.current.publicFolderWorkflowBusyOperation).toBeNull();
    expect(result.current.publicFolderWorkflowConfirmingOperation).toBe("sync");
    expect(result.current.publicFolderWorkflowPreviews.sync?.project_id).toBe("project-2");
    expect(apiMocks.executePublicFolderWorkflowSync).not.toHaveBeenCalled();
  });

  it("does not execute when a workflow preview reports conflicts", async () => {
    apiMocks.previewPublicFolderWorkflowSubmit.mockResolvedValueOnce(
      publicFolderWorkflowPreview("submit", {
        status: "conflict",
        conflicts: ["Unmanaged public files require review."],
      })
    );
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));

    await waitFor(() => expect(apiMocks.getProject).toHaveBeenCalledTimes(1));

    await act(async () => {
      await result.current.onPreviewPublicFolderWorkflowOperation("submit");
    });

    expect(result.current.publicFolderWorkflowConfirmingOperation).toBeNull();
    expect(result.current.publicFolderWorkflowMessage).toBe(
      "Unmanaged public files require review."
    );
    expect(apiMocks.executePublicFolderWorkflowSubmit).not.toHaveBeenCalled();
  });

  it("treats an already current sync as up to date, without asking for confirmation", async () => {
    apiMocks.previewPublicFolderWorkflowSync.mockResolvedValueOnce({ ...publicFolderWorkflowPreview("sync"), status: "current", next_action: "none" });
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.project?.project_id).toBe("project-1"));
    await act(async () => { await result.current.onPreviewPublicFolderWorkflowOperation("sync"); });
    expect(result.current.publicFolderWorkflowConfirmingOperation).toBeNull();
    expect(result.current.publicFolderWorkflowMessage).toBeNull();
    expect(result.current.publicFolderWorkflowPreviews.sync?.status).toBe("current");
    expect(apiMocks.executePublicFolderWorkflowSync).not.toHaveBeenCalled();
  });

  it("opens the backend-resolved local project folder", async () => {
    apiMocks.openLocalProjectFolder.mockResolvedValueOnce({
      project_id: "project-1",
      status: "opened",
      message: "Project folder opened.",
      local_official_folder_path: "D:/Projects/DL-2026-06-001/Official",
    });
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));

    await waitFor(() => expect(apiMocks.getProject).toHaveBeenCalledTimes(1));

    await act(async () => {
      await result.current.onOpenLocalProjectFolder();
    });

    expect(apiMocks.openLocalProjectFolder).toHaveBeenCalledWith("project-1");
    expect(result.current.publicFolderWorkflowMessage).toBe("Project folder opened.");
    expect(result.current.publicFolderWorkflowError).toBeNull();
  });

  it("rechecks after a blocked folder view without announcing a folder change", async () => {
    const {result} = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.publicFolderWorkflowContext?.project_id).toBe("project-1"));
    const onChange = vi.fn();
    window.addEventListener("connlab:project-folder-changed", onChange);
    try {
      await act(() => result.current.onRefreshPublicFolderWorkflowContext("browse_only"));
      expect(apiMocks.getPublicFolderWorkflowContext).toHaveBeenLastCalledWith("project-1", "browse_only");
      expect(onChange).not.toHaveBeenCalled();
      await act(() => result.current.onRefreshPublicFolderWorkflowContext());
      expect(onChange).toHaveBeenCalledOnce();
    } finally {
      window.removeEventListener("connlab:project-folder-changed", onChange);
    }
  });

  it("refreshes Folder Actions after creating the project folder", async () => {
    apiMocks.getPublicFolderWorkflowContext
      .mockResolvedValueOnce(
        publicFolderWorkflowContext({ local_official_folder_path: null })
      )
      .mockResolvedValue(publicFolderWorkflowContext());
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));

    await waitFor(() =>
      expect(result.current.publicFolderWorkflowContext?.local_official_folder_path).toBeNull()
    );

    await act(async () => {
      await result.current.basicWorkspace!.create();
    });

    expect(apiMocks.getPublicFolderWorkflowContext).toHaveBeenCalledTimes(2);
    expect(result.current.publicFolderWorkflowContext?.local_official_folder_path).toBe(
      "D:/Projects/DL-2026-06-001/Official"
    );
  });

  it("shows the local folder path fallback when the open bridge is blocked", async () => {
    apiMocks.openLocalProjectFolder.mockResolvedValueOnce({
      project_id: "project-1",
      status: "blocked",
      message: "Project folder is not available yet.",
      local_official_folder_path: "D:/Projects/DL-2026-06-001/Official",
    });
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));

    await waitFor(() => expect(apiMocks.getProject).toHaveBeenCalledTimes(1));

    await act(async () => {
      await result.current.onOpenLocalProjectFolder();
    });

    expect(result.current.publicFolderWorkflowMessage).toBe(
      "Project folder is not available yet. D:/Projects/DL-2026-06-001/Official"
    );
    expect(result.current.publicFolderWorkflowError).toBeNull();
  });

  it("shows backend blockers without driving any generation writes in the browser", async () => {
    apiMocks.startProjectFolderGeneration.mockResolvedValueOnce({
      project_id: "project-1", operation_id: "op", status: "blocked", step: 3,
      completed_steps: ["workspace", "materials", "check"], message: "Confirm Basic Information.",
    });
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));
    await act(async () => { await result.current.onRefreshOfficialWorkspacePreview(); });
    await waitFor(() => expect(result.current.officialWorkspacePreview?.generation_context).toBeTruthy());
    await act(async () => { await result.current.onCreateOfficialWorkspace(); });
    expect(result.current.officialWorkspaceError).toBe("Confirm Basic Information.");
    expect(result.current.officialWorkspaceCanResume).toBe(true);
    expect(apiMocks.createOfficialWorkspace).not.toHaveBeenCalled();
    expect(apiMocks.collectRequestMaterial).not.toHaveBeenCalled();
    expect(apiMocks.generateProjectFolderRequiredForms).not.toHaveBeenCalled();
    expect(apiMocks.writeBackProjectApplicationForm).not.toHaveBeenCalled();
    expect(apiMocks.startProjectFolderGeneration).toHaveBeenCalledTimes(1);
  });

  it("clears an old preview error when the fresh check finds a completed folder", async () => {
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));
    await act(async () => { await result.current.onRefreshOfficialWorkspacePreview(); });
    await waitFor(() => expect(result.current.officialWorkspacePreview?.generation_context).toBeTruthy());
    apiMocks.previewProjectFolderGeneration.mockRejectedValueOnce(new Error("Old storage error"));
    await act(async () => { await result.current.onRefreshOfficialWorkspacePreview(); });
    expect(result.current.officialWorkspaceError).toBe("Old storage error");
    let review: unknown;
    await act(async () => { review = await result.current.onUpdateOfficialWorkspace(); });
    expect(review).toMatchObject({
      operationId: null,
      resumeRebuild: false,
      preview: {
        expected_context: "preview",
        workspace_preview: { status: "completed" },
      },
    });
    expect(result.current.officialWorkspaceError).toBeNull();
  });

  it("activates lifecycle in place and refreshes project status", async () => {
    apiMocks.getProject.mockResolvedValueOnce({
      project_id: "project-1",
      product_name: "Connector Sample",
      requestor: "Lab User",
      status: "cancelled",
    });
    apiMocks.getProjectLifecycle.mockResolvedValueOnce(
      lifecycleResponse({
        lifecycle_state: "stopped",
        status: "cancelled",
        status_label: "Stopped",
        readonly: true,
        allowed_actions: ["activate", "resume", "close"],
      })
    );
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));

    await waitFor(() => expect(result.current.project?.status).toBe("cancelled"));
    apiMocks.getProject.mockResolvedValueOnce({
      project_id: "project-1",
      product_name: "Connector Sample",
      requestor: "Lab User",
      status: "active",
    });

    await act(async () => {
      await result.current.onActivateLifecycle("  Business work continues.  ");
    });

    expect(apiMocks.activateProjectLifecycle).toHaveBeenCalledWith("project-1", {
      reason: "Business work continues.",
      operator: "Lab Operator",
    });
    expect(result.current.project?.status).toBe("active");
    expect(result.current.lifecycle?.lifecycle_state).toBe("active");
  });

  it("permits reopening without a note and includes the current operator display name", async () => {
    const {result} = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(result.current.project?.project_id).toBe("project-1"));
    await act(async () => { await result.current.onActivateLifecycle(""); });
    expect(apiMocks.activateProjectLifecycle).toHaveBeenCalledWith("project-1", {
      reason: "", operator: "Lab Operator",
    });
    expect(result.current.lifecycle?.lifecycle_state).toBe("active");
  });

  it("ignores a late reopen response after navigation to another project", async () => {
    let resolveReopen!: (value: ReturnType<typeof lifecycleResponse>) => void;
    apiMocks.activateProjectLifecycle.mockImplementationOnce(() => new Promise((resolve) => {resolveReopen = resolve;}));
    const {result, rerender} = renderHook(({id}) => useProjectWorkbenchModel(id), {initialProps: {id: "project-1"}});
    await waitFor(() => expect(result.current.project?.project_id).toBe("project-1"));
    let reopening!: Promise<void>;
    act(() => {reopening = result.current.onActivateLifecycle("");});
    apiMocks.getProject.mockResolvedValue({project_id: "project-2", product_name: "Second", requestor: "Lab", status: "closed"});
    apiMocks.getProjectLifecycle.mockResolvedValue(lifecycleResponse({project_id: "project-2", lifecycle_state: "closed"}));
    rerender({id: "project-2"});
    await waitFor(() => expect(result.current.lifecycle?.project_id).toBe("project-2"));
    await act(async () => {resolveReopen(lifecycleResponse({project_id: "project-1"})); await reopening;});
    expect(result.current.project?.project_id).toBe("project-2");
    expect(result.current.lifecycle?.lifecycle_state).toBe("closed");
  });

  it("closes a project with unified business reason and refreshes Workbench state", async () => {
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));

    await waitFor(() => expect(apiMocks.getProject).toHaveBeenCalledTimes(1));
    apiMocks.getProject.mockResolvedValueOnce({
      project_id: "project-1",
      product_name: "Connector Sample",
      requestor: "Lab User",
      status: "closed",
    });
    apiMocks.getProjectOutputStatusSummary.mockResolvedValueOnce({
      project_id: "project-1",
      active_draft_id: "draft-1",
      active_draft_version: 2,
      items: [],
    });

    await act(async () => {
      await result.current.onCloseLifecycle("failed", "  Testing cannot continue.  ");
    });

    expect(apiMocks.closeProjectLifecycle).toHaveBeenCalledWith("project-1", {
      reason_category: "failed",
      note: "Testing cannot continue.",
      operator: null,
    });
    expect(apiMocks.closeProjectCompletedLifecycle).not.toHaveBeenCalled();
    expect(apiMocks.closeProjectAdministrativeLifecycle).not.toHaveBeenCalled();
    expect(apiMocks.getProject).toHaveBeenCalledTimes(2);
    expect(apiMocks.getProjectOutputStatusSummary).toHaveBeenCalledTimes(2);
    expect(result.current.project?.status).toBe("closed");
    expect(result.current.lifecycle?.lifecycle_state).toBe("closed");
    expect(result.current.lifecycle?.close_reason_category).toBe("failed");
  });

  it("does not apply a late close response to another project", async () => {
    let resolveClose!: (value: ReturnType<typeof lifecycleResponse>) => void;
    apiMocks.closeProjectLifecycle.mockImplementationOnce(() => new Promise((resolve) => {resolveClose = resolve;}));
    const {result, rerender} = renderHook(({id}) => useProjectWorkbenchModel(id), {initialProps: {id: "project-1"}});
    await waitFor(() => expect(result.current.project?.project_id).toBe("project-1"));
    let closing!: Promise<void>;
    act(() => {closing = result.current.onCloseLifecycle("completed", "");});
    apiMocks.getProject.mockResolvedValue({project_id: "project-2", product_name: "Second", requestor: "Lab", status: "active"});
    apiMocks.getProjectLifecycle.mockResolvedValue(lifecycleResponse({project_id: "project-2"}));
    rerender({id: "project-2"});
    await waitFor(() => expect(result.current.lifecycle?.project_id).toBe("project-2"));
    await act(async () => {resolveClose(lifecycleResponse({project_id: "project-1", lifecycle_state: "closed"})); await closing;});
    expect(result.current.lifecycle?.project_id).toBe("project-2");
    expect(result.current.lifecycle?.lifecycle_state).toBe("active");
  });

  it("closes with a standard reason without requiring a redundant note", async () => {
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));
    await waitFor(() => expect(apiMocks.getProject).toHaveBeenCalledTimes(1));
    await act(async () => { await result.current.onCloseLifecycle("completed", "   "); });
    expect(apiMocks.closeProjectLifecycle).toHaveBeenCalledWith("project-1", {
      reason_category: "completed", note: "", operator: null,
    });
  });

  it("allows an empty optional Other note through the real Workbench model", async () => {
    const { result } = renderHook(() => useProjectWorkbenchModel("project-1"));

    await waitFor(() => expect(apiMocks.getProject).toHaveBeenCalledTimes(1));

    await act(async () => { await result.current.onCloseLifecycle("other", "   "); });
    expect(apiMocks.closeProjectLifecycle).toHaveBeenCalledWith("project-1", {
      reason_category: "other", note: "", operator: null,
    });
  });
});

const blockedRequiredFormsPreview = {
  project_id: "project-1",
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
  warnings: [],
};

const requiredFormsPreviewContext = {
  project_id: "project-1",
  status: "ready",
  official_project_folder_path: "D:/Projects/DL-2026-06-001/Official",
  confirmed_matrix_id: "CM1",
  confirmed_revision: 1,
  confirmed_fee_id: "CF1",
  confirmed_fee_revision: 1,
  confirmed_fee_pricing_draft_edit_id: "PD1",
  confirmed_basic_information_version: 2,
  confirmed_basic_information_source_signature_hash: "basic-info-hash",
  customer_feedback_template_path: "D:/Template/E-4243 Customer Feedback Form.xlsx",
  blockers: [],
  warnings: [],
};

function publicFolderWorkflowContext(overrides = {}) {
  return {
    project_id: "project-1",
    auto_sync_enabled: false,
    sync_locked: false,
    submitted_at: null,
    public_root: "D:/PublicProject",
    public_root_class: "open",
    public_folder_year: 2026,
    year_source: "project_created_on",
    year_evidence: "2026-06-30",
    local_official_folder_path: "D:/Projects/DL-2026-06-001/Official",
    public_open_path: "D:/PublicProject/Open/2026/DL-2026-06-001",
    public_closed_path: "D:/PublicProject/Closed/2026/DL-2026-06-001",
    blockers: [],
    warnings: [],
    ...overrides,
  };
}

function publicFolderWorkflowPreview(operation: "sync" | "submit" | "pull", overrides = {}) {
  return {
    project_id: "project-1",
    operation_type: operation,
    status: "ready",
    local_official_folder_path: "D:/Projects/DL-2026-06-001/Official",
    public_root: "D:/PublicProject",
    public_root_class: "open",
    public_folder_year: 2026,
    year_source: "project_created_on",
    year_evidence: "2026-06-30",
    public_open_path: "D:/PublicProject/Open/2026/DL-2026-06-001",
    public_closed_path: "D:/PublicProject/Closed/2026/DL-2026-06-001",
    target_path:
      operation === "pull"
        ? "D:/Projects/DL-2026-06-001/Official"
        : "D:/PublicProject/Open/2026/DL-2026-06-001",
    items: [],
    blockers: [],
    warnings: [],
    conflicts: [],
    required_confirmations:
      operation === "submit" ? ["create_missing_public_directories"] : [],
    counts: {},
    preview_hash: `${operation}-preview-hash`,
    next_action: operation,
    auto_sync_enabled: false,
    sync_locked: false,
    ...overrides,
  };
}

function publicFolderWorkflowResult(operation: "sync" | "submit" | "pull") {
  return {
    project_id: "project-1",
    operation_id: "operation-12",
    operation_type: operation,
    status: "completed",
    counts: {},
    errors: [],
    preview: publicFolderWorkflowPreview(operation),
  };
}

function lifecycleResponse(overrides = {}) {
  return {
    project_id: "project-1",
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

const readyRequiredFormsPreview = {
  ...requiredFormsPreviewContext,
  items: [
    {
      key: "test_record",
      label: "Test Record",
      target_path: "D:/Projects/DL-2026-06-001/Official/Submitted Material/DL Test Record.docx",
      status: "ready",
      action: "generate",
      message: "Ready to generate.",
      output_kind: "test_record_form",
      existing_sha256: null,
    },
    {
      key: "test_status",
      label: "Test Status",
      target_path: "D:/Projects/DL-2026-06-001/Official/Submitted Material/DL test status.xlsx",
      status: "ready",
      action: "generate",
      message: "Ready to generate.",
      output_kind: "test_status",
      existing_sha256: null,
    },
    {
      key: "fee_form",
      label: "Fee Form",
      target_path: "D:/Projects/DL-2026-06-001/Official/DL Fee Form.xlsx",
      status: "ready",
      action: "generate",
      message: "Ready to generate.",
      output_kind: "fee_evaluation",
      existing_sha256: null,
    },
    {
      key: "customer_feedback_form",
      label: "Customer Feedback Form",
      target_path: "D:/Projects/DL-2026-06-001/Official/DL Customer Feedback Form.xlsx",
      status: "ready",
      action: "generate",
      message: "Ready to generate.",
      output_kind: "customer_feedback_form",
      existing_sha256: null,
    },
  ],
};

const currentRequiredFormsPreview = {
  ...requiredFormsPreviewContext,
  status: "current",
  items: readyRequiredFormsPreview.items.map((item) => ({
    ...item,
    status: "current",
    action: "skip",
    message: "Current.",
  })),
};
