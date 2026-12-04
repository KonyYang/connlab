import "../../api/runtime.testHelpers";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as authoring from "../../api/reportAuthoring";
import * as customerContent from "../../api/customerContent";
import { getPurposeDraft } from "../../api/reportPurpose";
vi.mock("../../api/reportPurpose", async () => ({
  ...await vi.importActual<typeof import("../../api/reportPurpose")>("../../api/reportPurpose"),
  getPurposeDraft: vi.fn().mockResolvedValue({revision:0, text:"", template_id:null})
}));
vi.mock("../../api/customerContent", () => ({inspectUploadedCustomerSource:vi.fn(),inspectProjectCustomerSource:vi.fn(),startInspectedCustomerReport:vi.fn(),discardCustomerInput:vi.fn().mockResolvedValue(undefined)}));
import * as api from "../../api/client";
import { ReportWorkspace } from "./ReportWorkspace";
import { AppShell } from "../../components/layout/AppShell";
import { ProjectReportWorkspacePage } from "../../pages/ProjectReportWorkspacePage";

vi.mock("../../api/client", async () => {
  const actual = await vi.importActual<typeof import("../../api/client")>("../../api/client");
  return {
    ...actual,
    getProject: vi.fn(),
    listProjectLtrs: vi.fn(),
    getProjectBasicInformation: vi.fn(),
    fetchReportWorkspace: vi.fn(),
    fetchCurrentReport: vi.fn(),
    fetchReportUpdateSource: vi.fn(), updateReportDraftLlcr: vi.fn(), updateReportDraftEquipment: vi.fn(),
    selectReportUpdateSource: vi.fn(), downloadReportWorkingDraft: vi.fn(),
    fetchCurrentCustomerReport: vi.fn(),
    startStandaloneCustomerReport: vi.fn(),
    readStandaloneCustomerReportJob: vi.fn(),
    downloadStandaloneCustomerReport: vi.fn(),
    inspectLlcrResultWorkbook: vi.fn(),
    confirmLlcrResultImport: vi.fn(),
    generateInitialReportRevision: vi.fn(),
    previewInternalReportGeneration: vi.fn(),
    generateInternalReport: vi.fn(),
    downloadInternalReportDraft: vi.fn(),
    openLocalProjectFolder: vi.fn(),
    getPublicFolderWorkflowContext: vi.fn(),
    previewCurrentReportLlcrUpdate: vi.fn(),
    updateCurrentReportLlcr: vi.fn(),
    previewCurrentReportEquipmentList: vi.fn(),
    updateCurrentReportEquipmentList: vi.fn(),
    updateEquipmentListOneClick: vi.fn(),
    publishManagedReport: vi.fn(),
    downloadCurrentReport: vi.fn(),
    generateCurrentCustomerReport: vi.fn(),
    startProjectCustomerReportJob: vi.fn(),
    fetchLatestProjectCustomerReportJob: vi.fn(),
    readProjectCustomerReportJob: vi.fn(),
    downloadProjectCustomerReportJob: vi.fn(),
    downloadCurrentCustomerReport: vi.fn(),
    cancelLlcrResultPreview: vi.fn(),
  };
});

vi.mock("../../api/reportAuthoring", async () => ({
  ...await vi.importActual<typeof import('../../api/reportAuthoring')>('../../api/reportAuthoring'),
  syncLiveReport:vi.fn(), getLiveStatus:vi.fn(),updateWorkingCopyEquipment:vi.fn(),findReportCandidates: async () => ({items:[],warnings:[],total:0,next_offset:null}),
  getReportProjectInformation: async () => ({template_name:'Standard.docx', fields:[], warnings:[], update_available:false}),
  getReportAuthoring: vi.fn(), selectReportBase: vi.fn(), adoptCurrentReportWorkingCopy: vi.fn(),
}));

const state: api.ReportWorkspaceState = {
  project_id: "project-1",
  basic_information_status: "confirmed",
  confirmed_basic_information_version: 2,
  active_confirmed_matrix_id: "matrix-1",
  active_confirmed_matrix_revision: 4,
  latest_report_revision: null,
  datasets: [],
  report_revisions: [],
};

const currentReport: api.CurrentReport = {
  status: "ready",
  mode: "official",
  file_name: "DL-001 Qualification Testing Report_Rev_A.docx",
  file_path: "D:\\Test Project\\DL-001\\Official Test\\DL-001 Qualification Testing Report_Rev_A.docx",
  file_sha256: "a".repeat(64),
  report_revision_id: null,
  folder_path: "D:\\Test Project\\DL-001\\Official Test",
  official_folder_path: "D:\\Test Project\\DL-001\\Official Test",
  can_publish_to_official: false,
  download_url: "/api/projects/project-1/report-workspace/current-report/download",
};

const customerReport: api.CustomerReportState = {
  project_id: "project-1",
  status: "stale",
  mode: "official",
  file_name: "DL-001-CR Qualification Testing Report_Rev_A.docx",
  file_sha256: "b".repeat(64),
  internal_report_sha256: "a".repeat(64),
  generated_from_internal_sha256: "c".repeat(64),
  can_generate: true,
  blockers: [],
  warnings: ["The current Internal Report changed after this customer report was generated."],
  download_url: "/api/projects/project-1/report-workspace/current-customer-report/download",
};

const completedJob = {
  operation_id: "operation-1", project_id: "project-1", status: "completed" as const,
  stage: "completed", elapsed_seconds: 22, message: null, error_code: null,
};

const preview: api.LlcrImportPreview = {
  preview_id: "preview-1",
  project_id: "project-1",
  confirmed_matrix_id: "matrix-1",
  confirmed_matrix_revision: 4,
  source: { file_name: "LLCR.xlsx", sha256: "sha", size_bytes: 500 },
  parser_profile_version: "connlab-llcr-v1",
  detected_sheets: ["Summary", "P"],
  can_confirm: true,
  sample_count: 6,
  test_point_count: 24,
  result_count: 1,
  diagnostics: [],
  entries: [
    {
      result_id: "result-1",
      group_label: "1",
      matrix_step_token: "2",
      stage: "initial",
      stage_label: "Initial",
      requirement: "≤ 0.198 mΩ",
      unit: "mΩ",
      measurement_count: 24,
      summary_min: "0.031",
      summary_max: "0.082",
      summary_average: "0.0565",
      provisional_outcome: "pass",
      confirmed_outcome: null,
      override_reason: null,
      source_range: "P!B10:Y10",
      report_target: "Group 1 / Step 2",
    },
  ],
};

const equipmentPreview: api.EquipmentListPreview = {
  project_id: "project-1",
  status: "ready",
  current_report: currentReport,
  source_file_name: "EquipmentID.docx",
  source_sha256: "b".repeat(64),
  catalog_file_name: "equipment.xlsx",
  catalog_sha256: "c".repeat(64),
  rows: [
    {
      source_reference: "DG-Q-0033",
      status: "matched",
      item: "Digital multimeter",
      manufacturer: "Keysight",
      id_number: "DG-Q-0033",
      last_calibration: "01 Jan 2025",
      calibration_due: "01 Jan 2026",
      source_sheet: "All Equip.",
      expired: true,
      external_reason: null,
    },
  ],
  blockers: [],
  warnings: ["Calibration is expired for DG-Q-0033 (01 Jan 2026)."],
  requires_expired_acknowledgement: true,
};

vi.mock("../../api/reportChapters",async () => ({
  ...await vi.importActual<typeof import('../../api/reportChapters')>('../../api/reportChapters'),
  getReportChapters:async () => ({chapters:[]}),
}));

const linked:authoring.ReportAuthoringState={
  project_id:'project-1',revision:1,sources:[],mappings:[],base_source_id:'base',
  context:{dl_number:'DL-001',matrix_id:'matrix-1',steps:[]},
  live:{status:'current',message:'',file_name:currentReport.file_name!,protected:false,versions:[],legacy_purpose:''},
  outputs:[{output_id:'word',file_name:currentReport.file_name!,operation:'select_base',status:'needs_review',
    issues:[],base_source_id:'base',download_url:'/word',artifact:{sha256:'sha'}}],
};
const equipment = vi.fn<(project:string,input?:{file?:File;referencesText?:string})=>Promise<api.EquipmentListOneClickResult>>();
describe("ReportWorkspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    vi.mocked(authoring.syncLiveReport).mockImplementation(async project_id => ({...linked,project_id}));
    vi.mocked(authoring.getLiveStatus).mockResolvedValue({revision:1,status:'current',message:''});
    vi.mocked(authoring.updateWorkingCopyEquipment).mockImplementation(async (project_id,_,input) => {
      const result=await equipment(project_id,input);
      if(result.status==='source_required') return result;
      return {...linked,project_id,revision:2,outputs:[{...linked.outputs[0],output_id:result.changed?'next':'word',evidence:{statistics:result.statistics}}]};
    });
    vi.mocked(authoring.adoptCurrentReportWorkingCopy).mockImplementation(async id => authoring.getReportAuthoring(id));
    vi.mocked(authoring.getReportAuthoring).mockResolvedValue({ project_id: 'project-1', revision: 0,
      sources: [], mappings: [], outputs: [], base_source_id: null,
      context: { dl_number: 'DL-001', matrix_id: 'matrix-1', steps: [] } });
    sessionStorage.clear();
    vi.mocked(api.fetchLatestProjectCustomerReportJob).mockResolvedValue(null);
    vi.mocked(api.startProjectCustomerReportJob).mockReset();
    vi.mocked(api.downloadProjectCustomerReportJob).mockResolvedValue({ blob: new Blob(["customer"]), fileName: "Customer.docx" });
    Object.defineProperty(URL, "createObjectURL", {
      configurable: true,
      value: vi.fn(() => "blob:customer-report"),
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      configurable: true,
      value: vi.fn(),
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    vi.mocked(api.fetchReportWorkspace).mockResolvedValue(state);
    vi.mocked(api.fetchCurrentReport).mockResolvedValue(currentReport);
    vi.mocked(api.fetchReportUpdateSource).mockResolvedValue(currentReport);
    vi.mocked(api.fetchCurrentCustomerReport).mockResolvedValue(customerReport);
    vi.mocked(api.previewInternalReportGeneration).mockResolvedValue({
      project_id: "project-1", status: "ready", preview_token: "c".repeat(64), requires_confirmation: true,
      mode: "official", current_path: currentReport.file_path!, target_path: currentReport.file_path!, blockers: [],
    });
    vi.mocked(api.generateInternalReport).mockResolvedValue({ project_id: "project-1", mode: "official", file_name: currentReport.file_name!,
      file_path: currentReport.file_path!, file_sha256: "d".repeat(64), archive_path: "History/Report/old.docx" });
    vi.mocked(api.inspectLlcrResultWorkbook).mockResolvedValue(preview);
    vi.mocked(api.previewCurrentReportEquipmentList).mockResolvedValue(equipmentPreview);
    vi.mocked(equipment).mockResolvedValue({
      status: "completed", project_id: "project-1", file_name: currentReport.file_name!,
      changed: true, current_sha256: "d".repeat(64), archive_path: "History/Report/old.docx",
      statistics: { filled: 1, unmatched: [], incomplete: [], expired: ["DG-Q-0033"] },
    });
    vi.mocked(api.updateCurrentReportEquipmentList).mockResolvedValue({
      project_id: "project-1",
      file_name: currentReport.file_name!,
      mode: "official",
      changed: true,
      current_sha256: "d".repeat(64),
      archive_path: "C:\\Project\\History\\Report\\old.docx",
      updated_by: "Lab User",
    });
    vi.mocked(api.confirmLlcrResultImport).mockResolvedValue({
      dataset_id: "dataset-1",
      dataset_type: "llcr",
      revision: 1,
      project_id: "project-1",
      confirmed_matrix_id: "matrix-1",
      confirmed_matrix_revision: 4,
      source_file_name: "LLCR.xlsx",
      source_sha256: "sha",
      parser_profile_version: "connlab-llcr-v1",
      validation_status: "confirmed",
      confirmed_at: "2026-08-29T09:00:00Z",
      confirmed_by: "Lab User",
      entries: [{ ...preview.entries[0], confirmed_outcome: "pass" }],
    });
  });

  it("places a visible Back button after the project identity", async () => {
    const user = userEvent.setup();
    const onBack = vi.fn();
    render(<ReportWorkspace projectId="project-1" identityLabel="DL-001 Connector Testing" onBack={onBack} />);
    await screen.findByText(currentReport.file_name!);
    expect(screen.getByRole("heading", { name: "Report", exact: true })).toBeTruthy();
    const actions = screen.getByLabelText("Report Workspace actions");
    const back = within(actions).getByRole("button", { name: "Back To Workspace", exact: true });
    expect(back.textContent?.trim()).toBe("Back");
    expect(back.title).toBe("Back To Workspace");
    expect(actions.lastElementChild).toBe(back);
    expect(within(actions).queryByRole("button", { name: "Open Project Folder", exact: true })).toBeNull();
    await user.click(back);
    expect(onBack).toHaveBeenCalledOnce();
  });

  it("shows the registered LTR and confirmed Basic Information, not draft or stale project descriptions", async () => {
    vi.mocked(api.getProject).mockResolvedValue({
      project_id: "project-1", project_no: "OLD-REF", product_name: "Stale product",
      sample_description: "Stale description", test_item: "Stale test", requestor: "Lab User", status: "active",
    });
    vi.mocked(api.listProjectLtrs).mockResolvedValue([
      { ltr_id: "ltr-1", project_id: "project-1", ltr_number: "DL-001", status: "registered" },
    ]);
    vi.mocked(api.getProjectBasicInformation).mockResolvedValue({
      project_id: "project-1", status: "confirmed",
      draft: { values: { product_description: "Unconfirmed edit", test_item: "Draft test" } },
      latest_confirmed: {
        record_id: "basic-2", project_id: "project-1", status: "confirmed", version: 2,
        values: { product_description: "Confirmed connector", test_item: "Qualification Testing" },
        source_signature: "basic-sha", created_at: "2026-10-02", updated_at: "2026-10-02",
      },
      field_suggestions: {}, changed_source_fields: [], missing_required_fields: [],
      missing_required_labels: [], blockers: [], warnings: [],
    });
    render(<AppShell activeRoute="workbench" topBarTitle="Report">
      <ProjectReportWorkspacePage projectId="project-1" onBackToWorkbench={vi.fn()} />
    </AppShell>);
    expect(await screen.findByText("DL-001 Confirmed connector Qualification Testing")).toBeTruthy();
    expect(screen.queryByText(/Unconfirmed edit|Stale description/)).toBeNull();
    expect(screen.getAllByRole("heading", { name: "Report" })).toHaveLength(1);
  });

  it("keeps report operations available when optional identity lookups fail", async () => {
    vi.mocked(api.getProject).mockRejectedValue(new Error("Project label unavailable"));
    vi.mocked(api.listProjectLtrs).mockResolvedValue([
      { ltr_id: "ltr-1", project_id: "project-1", ltr_number: "DL-001", status: "registered" },
    ]);
    vi.mocked(api.getProjectBasicInformation).mockRejectedValue(new Error("Basic label unavailable"));
    render(<ProjectReportWorkspacePage projectId="project-1" onBackToWorkbench={vi.fn()} />);
    expect(await screen.findByText("DL-001 Connector Project")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("keeps LLCR inspection independent of initial report generation without inventing a missing folder", async () => {
    vi.mocked(api.fetchCurrentReport).mockResolvedValue({
      ...currentReport, status: "missing", mode: null, file_name: null, file_sha256: null,
      folder_path: null, download_url: null,
    });
    vi.mocked(api.fetchCurrentCustomerReport).mockResolvedValue({
      ...customerReport, status: "blocked", mode: "managed_download", file_name: null,
      can_generate: false, internal_report_sha256: null, warnings: [],
      blockers: ["A single current Internal Report is required."], download_url: null,
    });
    render(<ReportWorkspace projectId="project-1" onBack={vi.fn()} />);
    await screen.findByLabelText("LLCR result workbook");
    expect(screen.queryByText("Browser download (no official project folder)")).toBeNull();
    expect(screen.queryByRole("button", { name: "Update LLCR Results" })).toBeNull();
    fireEvent.click(await screen.findByRole("button",{name:"LLCR results"}));
    fireEvent.change(await screen.findByLabelText("LLCR result workbook"), {
      target: { files: [new File(["xlsx"], "LLCR.xlsx")] },
    });
    expect(await screen.findByRole("dialog", { name: "LLCR import preview" })).toBeTruthy();
    expect(api.inspectLlcrResultWorkbook).toHaveBeenCalledOnce();
    expect(api.generateInitialReportRevision).not.toHaveBeenCalled();
  });

  it("shows the workbook readings and locates a missing stage before confirmation", async () => {
    const point = {
      group_label: "A", sample_index: 2, position: "P1", raw_unit: "mΩ", unit: "mΩ", source_sheet: "P",
    };
    vi.mocked(api.inspectLlcrResultWorkbook).mockResolvedValue({
      ...preview, can_confirm: false, entries: [],
      readings: [
        { ...point, step_token: "2", stage_label: "Initial", stage: "initial",
          raw_source_cell: "D12", raw_value: "2.10", source_cell: "M12", value: "0.20" },
        { ...point, step_token: "5", stage_label: "Final", stage: "delta",
          raw_source_cell: "D20", raw_value: null, source_cell: "M20", value: null },
      ],
      diagnostics: [{code:"missing", severity:"blocked", group_label:"A", step_token:"5",
        message:"Group A, Final, sample 2, P1: fill in P!D20."}],
    });
    render(<ReportWorkspace projectId="project-1" onBack={vi.fn()} />);
    fireEvent.change(await screen.findByLabelText("LLCR result workbook"), {
      target: { files: [new File(["xlsx"], "LLCR.xlsx")] },
    });
    const dialog = await screen.findByRole("dialog", { name: "LLCR import preview" });
    const table = within(dialog).getByRole("table", { name: /Group A/ });
    expect(within(table).getByRole("columnheader", { name: /Final/ })).toBeTruthy();
    expect(within(table).getByRole("cell", { name: /2.10 mΩ/ })).toBeTruthy();
    expect(within(table).getByRole("cell", { name: /Missing.*P!D20/ })).toBeTruthy();
    expect(within(dialog).getByText(/fill in P!D20/)).toBeTruthy();
    expect(within(dialog).getByRole("button", { name: "Confirm LLCR Dataset" })).toHaveProperty("disabled", true);
  });

  it("exposes the current report, LLCR import preview, and confirmation", async () => {
    const user = userEvent.setup();
    const onBack = vi.fn();
    render(<ReportWorkspace projectId="project-1" onBack={onBack} />);

    expect(await screen.findByRole("heading", { name: "Report" })).toBeTruthy();
    expect(screen.queryByText("Project project-1")).toBeNull();
    await screen.findByLabelText("LLCR result workbook");
    expect(screen.getAllByText(currentReport.file_name!).length).toBe(1);
    expect(screen.queryByText("Confirmed Matrix r4")).toBeNull();
    expect(screen.queryByText("Basic Information v2")).toBeNull();
    expect(screen.queryByRole("button", {name:"Create report"})).toBeNull();

    fireEvent.click(await screen.findByRole("button",{name:"LLCR results"}));
    const fileInput = screen.getByLabelText("LLCR result workbook");
    fireEvent.change(fileInput, {
      target: { files: [new File(["xlsx"], "LLCR.xlsx")] },
    });
    expect(await screen.findByRole("dialog", { name: "LLCR import preview" })).toBeTruthy();
    expect(screen.getByText("Group 1 / Step 2")).toBeTruthy();
    expect(screen.getByText("0.031 / 0.082 / 0.0565 mΩ")).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "Confirm LLCR Dataset" }));
    await waitFor(() => expect(api.confirmLlcrResultImport).toHaveBeenCalledTimes(1));
    expect(api.confirmLlcrResultImport).toHaveBeenCalledWith(
      "project-1",
      expect.objectContaining({
        preview_id: "preview-1",
        decisions: [{ result_id: "result-1", outcome: "pass", override_reason: null }],
      })
    );
  });

  it("blocks an outcome override until a reason is supplied", async () => {
    const user = userEvent.setup();
    render(<ReportWorkspace projectId="project-1" onBack={vi.fn()} />);
    await screen.findByRole("heading", { name: "Report" });
    fireEvent.click(await screen.findByRole("button",{name:"LLCR results"}));
    fireEvent.change(await screen.findByLabelText("LLCR result workbook"), {
      target: { files: [new File(["xlsx"], "LLCR.xlsx")] },
    });
    await user.selectOptions(await screen.findByLabelText("Final outcome for Group 1 / Step 2"), "fail");

    expect(screen.getByRole("button", { name: "Confirm LLCR Dataset" })).toHaveProperty("disabled", true);
    await user.type(screen.getByLabelText("Override reason for Group 1 / Step 2"), "Visual damage");
    expect(screen.getByRole("button", { name: "Confirm LLCR Dataset" })).toHaveProperty("disabled", false);
  });

  it("cancels the staged preview before closing the dialog", async () => {
    const user = userEvent.setup();
    vi.mocked(api.cancelLlcrResultPreview).mockResolvedValue(undefined);
    render(<ReportWorkspace projectId="project-1" onBack={vi.fn()} />);
    await screen.findByRole("heading", { name: "Report" });
    fireEvent.click(await screen.findByRole("button",{name:"LLCR results"}));
    fireEvent.change(await screen.findByLabelText("LLCR result workbook"), {
      target: { files: [new File(["xlsx"], "LLCR.xlsx")] },
    });
    await user.click(await screen.findByRole("button", { name: /^Cancel$/ }));

    await waitFor(() => expect(api.cancelLlcrResultPreview).toHaveBeenCalledWith(
      "project-1",
      "preview-1"
    ));
    expect(screen.queryByRole("dialog", { name: "LLCR import preview" })).toBeNull();
  });

  it.each([false, true])("finishes a healthy equipment update without opening a completion dialog (changed=%s)", async (changed) => {
    const user = userEvent.setup();
    vi.mocked(equipment).mockResolvedValue({
      status: "completed", project_id: "project-1", file_name: currentReport.file_name!,
      changed, current_sha256: "a".repeat(64), archive_path: changed ? "History/Report/old.docx" : null,
      statistics: { filled: 9, unmatched: [], incomplete: [], expired: [] },
    });
    render(<ReportWorkspace projectId="project-1" onBack={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button",{name:"Equipment list"}));
    await user.click(await screen.findByRole("button", { name: "Update Equipment List" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Update Equipment List" })).toHaveProperty("disabled", false));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("status", { name: "Equipment List update status" }).textContent).toBe(
      changed ? "Equipment List Updated." : "Equipment List Is Up To Date.",
    );
  });

  it("shows only actual equipment issues with guidance after updating", async () => {
    const user = userEvent.setup();
    vi.mocked(equipment).mockResolvedValue({
      status: "completed", project_id: "project-1", file_name: currentReport.file_name!,
      changed: true, current_sha256: "d".repeat(64), archive_path: "History/Report/old.docx",
      statistics: { filled: 3, unmatched: ["DG-Q-9999"], incomplete: ["DG-Q-0022"], expired: [] },
    });
    render(<ReportWorkspace projectId="project-1" onBack={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button",{name:"Equipment list"}));
    await user.click(await screen.findByRole("button", { name: "Update Equipment List" }));
    const dialog = await screen.findByRole("dialog", { name: "Equipment List Needs Review" });
    expect(within(dialog).getByText(/DG-Q-9999/).textContent).toBe(
      "Equipment IDs not found in the calibration workbook: DG-Q-9999. Use DG-Q-XXXX or DG-L-XXXX with four digits (e.g., DG-Q-0913). If an ID is correct but missing, add it to the workbook.",
    );
    expect(within(dialog).getByText(/DG-Q-0022/).textContent).toContain("Complete equipment details");
    expect(within(dialog).queryByText(/Expired Calibration/)).toBeNull();
    expect(within(dialog).queryByText(/Equipment rows filled|History\/Report|Report_Rev_A/)).toBeNull();
    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.getByRole("status", { name: "Equipment List update status" }).textContent).toBe("Equipment List Updated.");
  });

  it("clears equipment completion on retry and project change without claiming a failed request succeeded", async () => {
    const user = userEvent.setup();
    const completed: api.EquipmentListOneClickResult = {
      status: "completed", project_id: "project-1", file_name: currentReport.file_name!,
      changed: true, current_sha256: "d".repeat(64), archive_path: "History/Report/old.docx",
      statistics: { filled: 3, unmatched: [], incomplete: [], expired: [] },
    };
    vi.mocked(equipment).mockResolvedValue(completed);
    const view = render(<ReportWorkspace projectId="project-1" onBack={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button",{name:"Equipment list"}));
    await user.click(await screen.findByRole("button", { name: "Update Equipment List" }));
    expect(await screen.findByRole("status", { name: "Equipment List update status" })).toBeTruthy();
    await waitFor(() => expect(screen.getByRole("button", { name: "Update Equipment List" })).toHaveProperty("disabled", false));
    let rejectRequest!: (reason: Error) => void;
    vi.mocked(equipment).mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectRequest = reject; }));
    await user.click(screen.getByRole("button", { name: "Update Equipment List" }));
    expect(screen.queryByRole("status", { name: "Equipment List update status" })).toBeNull();
    await act(async () => rejectRequest(new Error("Report is locked. Close it and retry.")));
    expect(await screen.findByText("Report is locked. Close it and retry.")).toBeTruthy();
    expect(screen.queryByRole("status", { name: "Equipment List update status" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Update Equipment List" }));
    expect(await screen.findByRole("status", { name: "Equipment List update status" })).toBeTruthy();
    await waitFor(() => expect(screen.getByRole("button", { name: "Update Equipment List" })).toHaveProperty("disabled", false));
    view.rerender(<ReportWorkspace projectId="project-2" onBack={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button",{name:"Equipment list"}));
    expect(screen.queryByRole("status", { name: "Equipment List update status" })).toBeNull();
    await waitFor(() => expect(screen.getByRole("button", { name: "Update Equipment List" })).toHaveProperty("disabled", false));
  });

  it("updates equipment in one click and shows expired statistics only afterwards", async () => {
    const user = userEvent.setup();
    render(<ReportWorkspace projectId="project-1" onBack={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button",{name:"Equipment list"}));
    await user.click(await screen.findByRole("button", { name: "Update Equipment List" }));
    const dialog = await screen.findByRole("dialog", { name: "Equipment List Needs Review" });
    expect(within(dialog).getByText(/Expired Calibration.*DG-Q-0033/)).toBeTruthy();
    expect(within(dialog).queryByText(/Equipment IDs not found|Incomplete Information/)).toBeNull();
    expect(equipment).toHaveBeenCalledWith("project-1", undefined);
    expect(api.previewCurrentReportEquipmentList).not.toHaveBeenCalled();
    expect(screen.queryByLabelText("I reviewed the expired calibration warning")).toBeNull();
  });

  it("asks for missing equipment IDs, saves pasted selection and then updates", async () => {
    const user = userEvent.setup();
    vi.mocked(equipment).mockResolvedValueOnce({ status: "source_required", project_id: "project-1" });
    render(<ReportWorkspace projectId="project-1" onBack={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button",{name:"Equipment list"}));
    await user.click(await screen.findByRole("button", { name: "Update Equipment List" }));
    const dialog = await screen.findByRole("dialog", { name: "Provide equipment IDs" });
    await user.type(within(dialog).getByLabelText("Equipment IDs"), "DG-Q-0033");
    await user.click(within(dialog).getByRole("button", { name: "Update report" }));
    expect(equipment).toHaveBeenLastCalledWith("project-1", { referencesText: "DG-Q-0033" });
    expect(await screen.findByRole("dialog", { name: "Equipment List Needs Review" })).toBeTruthy();
  });

  it("canceling missing equipment selection makes no second request", async () => {
    const user = userEvent.setup();
    vi.mocked(equipment).mockResolvedValueOnce({ status: "source_required", project_id: "project-1" });
    render(<ReportWorkspace projectId="project-1" onBack={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button",{name:"Equipment list"}));
    await user.click(await screen.findByRole("button", { name: "Update Equipment List" }));
    await user.click(within(await screen.findByRole("dialog", { name: "Provide equipment IDs" })).getByRole("button", { name: "Cancel" }));
    expect(equipment).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("sends a selected equipment DOCX only when the default source is missing", async () => {
    const user = userEvent.setup();
    vi.mocked(equipment).mockResolvedValueOnce({ status: "source_required", project_id: "project-1" });
    render(<ReportWorkspace projectId="project-1" onBack={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button",{name:"Equipment list"}));
    await user.click(await screen.findByRole("button", { name: "Update Equipment List" }));
    const file = new File(["equipment"], "EquipmentID.docx", { type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" });
    await user.upload(within(await screen.findByRole("dialog", { name: "Provide equipment IDs" })).getByLabelText("EquipmentID document"), file);
    await user.click(screen.getByRole("button", { name: "Update report" }));
    expect(equipment).toHaveBeenLastCalledWith("project-1", { file });
  });

  it("starts one equipment request on double click and ignores a delayed result after changing projects", async () => {
    let finish!: (result: api.EquipmentListOneClickResult) => void;
    vi.mocked(equipment).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const view = render(<ReportWorkspace projectId="project-1" onBack={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button",{name:"Equipment list"}));
    const button = await screen.findByRole("button", { name: "Update Equipment List" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(equipment).toHaveBeenCalledTimes(1);
    view.rerender(<ReportWorkspace projectId="project-2" onBack={vi.fn()} />);
    await act(async () => finish({ status: "source_required", project_id: "project-1" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("does not display a delayed equipment failure after unmount", async () => {
    let fail!: (reason: Error) => void;
    vi.mocked(equipment).mockImplementationOnce(() => new Promise((_resolve, reject) => { fail = reject; }));
    const view = render(<ReportWorkspace projectId="project-1" onBack={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button",{name:"Equipment list"}));
    fireEvent.click(await screen.findByRole("button", { name: "Update Equipment List" }));
    view.unmount();
    await act(async () => fail(new Error("Equipment update failed")));
    expect(screen.queryByText("Equipment update failed")).toBeNull();
  });

});
