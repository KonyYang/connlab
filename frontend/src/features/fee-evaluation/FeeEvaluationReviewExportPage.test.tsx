import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import {
  ApiRequestError,
  type FeeEvaluationDraft,
  type FeeEvaluationEditedFileExportRequest,
  type FeeEvaluationLineItem,
} from "../../api/client";
import { AppShell } from "../../components/layout/AppShell";
import { FeeEvaluationReviewExportPage } from "./FeeEvaluationReviewExportPage";
import {
  applyFeeEvaluationPreviewEdits,
  buildFeeEvaluationEditedExportPayload,
  buildFeeEvaluationPreviewRows,
  feeEvaluationPricingDraftSignature,
  hydrateFeeEvaluationPreviewEditsFromSavedDraft,
} from "./feeEvaluationPreviewModel";

const FEE_FORM_ACTION_NAME = /^(?:Download Draft|Generate Official) Fee Form$/;

const originalConsoleError = console.error.bind(console);
let unexpectedActWarnings: string[] = [];

const apiMocks = vi.hoisted(() => ({
  inspectFeeForm: vi.fn(),
  fetchConfirmedMatrixFeeDraft: vi.fn(),
  generateConfirmedMatrixFeeFileDownload: vi.fn(),
  previewFeeFormPublication: vi.fn(),
  publishFeeForm: vi.fn(),
  confirmFeeVersion: vi.fn(),
  getConfirmedFeeLatest: vi.fn(),
  getFeeEvaluationPricingDraft: vi.fn(),
  getProjectLifecycle: vi.fn(),
  getProject: vi.fn(),
  listProjectLtrs: vi.fn(),
  discardFeeEvaluationPricingDraft: vi.fn(),
  saveFeeEvaluationPricingDraft: vi.fn(),
}));

vi.mock("../../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/client")>();
  return {
    ...actual,
    inspectFeeForm: apiMocks.inspectFeeForm,
    confirmFeeVersion: apiMocks.confirmFeeVersion,
    fetchConfirmedMatrixFeeDraft: apiMocks.fetchConfirmedMatrixFeeDraft,
    generateConfirmedMatrixFeeFileDownload:
      apiMocks.generateConfirmedMatrixFeeFileDownload,
    previewFeeFormPublication: apiMocks.previewFeeFormPublication,
    publishFeeForm: apiMocks.publishFeeForm,
    getConfirmedFeeLatest: apiMocks.getConfirmedFeeLatest,
    getFeeEvaluationPricingDraft: apiMocks.getFeeEvaluationPricingDraft,
    getProjectLifecycle: apiMocks.getProjectLifecycle,
    getProject: apiMocks.getProject,
    listProjectLtrs: apiMocks.listProjectLtrs,
    discardFeeEvaluationPricingDraft: apiMocks.discardFeeEvaluationPricingDraft,
    saveFeeEvaluationPricingDraft: apiMocks.saveFeeEvaluationPricingDraft,
  };
});

describe("FeeEvaluationReviewExportPage", () => {
  it("places Fee identity and form actions in the shared Workbench top bar", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraft());

    render(
      <AppShell activeRoute="workbench">
        <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />
      </AppShell>
    );

    const actionBar = await screen.findByLabelText("Fee Evaluation actions");
    expect(screen.getByLabelText("Page actions").contains(actionBar)).toBe(true);
    expect(
      within(actionBar).getByText(
        "DL-2026-001 Coolpower HDF 3.40mm pin Qualification Testing"
      )
    ).toBeTruthy();
    expect(within(actionBar).getByRole("button", { name: "Download Draft Fee Form" })).toBeTruthy();
    expect(within(actionBar).getByRole("button", { name: "Import Fee Form" })).toBeTruthy();
    expect(screen.getByLabelText("Testing Prices preview").querySelector(".fee-evaluation-preview-title")).toBeNull();
  });

  it.each([
    ["Spend Time for group Group 1 step 1", "0.25", "4.8", "950"],
    ["Units for Sample preparation", "7", "4.5", "900"],
    ["Units for Visual Examination", "7", "4.5", "900"],
    ["Base Fee for Visual Examination", "", "4.5", "900"],
    ["Discount for Visual Examination", "", "4.5", "900"],
    ["Notes for Visual Examination", " operator note ", "4.5", "900"],
  ])("confirms edited %s and remains official on re-entry", async (label, value, hours, cost) => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    let payload = currentAuthorityPricingDraftPayload();
    let generation = 1;
    const response = () => currentPricingDraftResponse({status: "current_v2", saved_generation: generation,
      saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: `p${generation}`,
      saved_validation_token: `t${generation}`, payload});
    apiMocks.getFeeEvaluationPricingDraft.mockImplementation(async () => response());
    apiMocks.saveFeeEvaluationPricingDraft.mockImplementation(async (_projectId, input) => {
      // The HTTP DTO trims strings, just like the real endpoint.
      payload = JSON.parse(JSON.stringify(input, (_key, entry) => typeof entry === "string" ? entry.trim() : entry));
      generation += 1;
      return response();
    });
    apiMocks.confirmFeeVersion.mockImplementation(async () => {
      const confirmed = createConfirmedFeeLatest({status: "current"});
      apiMocks.getConfirmedFeeLatest.mockResolvedValue(confirmed);
      return confirmed;
    });
    const onBack = vi.fn();
    const view = render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBack} />);
    const input = await screen.findByLabelText(label);
    await waitFor(() => expect(screen.getByRole("button", {name: "Confirm"})).toHaveProperty("disabled", false));
    fireEvent.change(input, {target: {value}});
    fireEvent.click(screen.getByRole("button", {name: "Confirm"}));
    await waitFor(() => expect(onBack).toHaveBeenCalledTimes(1));
    expect(apiMocks.confirmFeeVersion).toHaveBeenCalledWith("P1", expect.objectContaining({
      summary: expect.objectContaining({working_hours: hours, lab_manpower_cost: cost}),
    }));
    view.unmount();
    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);
    expect(await screen.findByRole("button", {name: "Generate Official Fee Form"})).toBeTruthy();
    if (label.startsWith("Units for ")) {
      expect(screen.getByLabelText(label)).toHaveProperty("value", value);
    }
  });

  it.each([false, true])("confirms a man-hour edit equal to the automatic default after save and reload (autosaved: %s)", async (autosaved) => {
    arrangeSuccessfulContext();
    const draft = createDraftWithEditableSingleLine();
    draft.groups[0].line_items[0].spend_time = "0.5";
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(draft);
    let payload = currentAuthorityPricingDraftPayload();
    let generation = 1;
    const response = () => currentPricingDraftResponse({
      status: "current_v2",
      saved_generation: generation,
      saved_source_context_fingerprint: "context-1",
      saved_payload_fingerprint: `payload-${generation}`,
      saved_validation_token: `token-${generation}`,
      payload,
      // The backend no longer marks a field as overridden once it equals its default.
      operator_row_provenance: {
        [payload.rows[0].source_line_id]: payload.rows[0].spend_time === "0.5"
          ? ["unit_type"] : ["spend_time", "unit_type"],
      },
    });
    apiMocks.getFeeEvaluationPricingDraft.mockImplementation(async () => response());
    apiMocks.saveFeeEvaluationPricingDraft.mockImplementation(async (_projectId, input) => {
      payload = input;
      generation += 1;
      return response();
    });
    apiMocks.confirmFeeVersion.mockResolvedValue(createConfirmedFeeLatest({ status: "current" }));
    const onBackToWorkbench = vi.fn();
    const view = render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBackToWorkbench} />);

    const manHours = await screen.findByLabelText("Spend Time for group Group 1 step 1");
    await waitFor(() => expect(manHours).toHaveProperty("value", "0"));
    fireEvent.change(manHours, { target: { value: "0.5" } });
    if (autosaved) {
      await waitFor(() => expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1), { timeout: 1600 });
    }
    const confirm = screen.getByRole("button", { name: "Confirm" });
    await waitFor(() => expect(confirm).toHaveProperty("disabled", false));
    fireEvent.click(confirm);

    await waitFor(() => expect(apiMocks.confirmFeeVersion).toHaveBeenCalledWith("P1", expect.objectContaining({
      expected_generation: generation,
      summary: expect.objectContaining({ working_hours: "5.0", lab_manpower_cost: "1000" }),
    })));
    expect(payload.rows[0].spend_time).toBe("0.5");
    expect(onBackToWorkbench).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Unable to confirm Fee.")).toBeNull();
    view.unmount();
    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBackToWorkbench} />);
    await waitFor(() => expect(screen.getByLabelText("Spend Time for group Group 1 step 1"))
      .toHaveProperty("value", "0.5"));
  });

  it("locks editable values during Confirm and unlocks them if saving fails", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.confirmFeeVersion.mockResolvedValue({ status: "current" });
    let rejectSave!: (reason: Error) => void;
    apiMocks.saveFeeEvaluationPricingDraft.mockReturnValue(new Promise((_resolve, reject) => { rejectSave = reject; }));
    const onBack = vi.fn();
    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBack} />);
    const price = await screen.findByLabelText("Unit Price for Visual Examination");
    await waitFor(() => expect(apiMocks.getFeeEvaluationPricingDraft).toHaveBeenCalled());
    fireEvent.change(price, { target: { value: "37" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1));
    expect(price).toHaveProperty("disabled", true);
    expect(screen.getByLabelText("External Cost preview")).toHaveProperty("disabled", true);
    expect(onBack).not.toHaveBeenCalled();
    await act(async () => { rejectSave(new Error("Save unavailable")); });
    expect(price).toHaveProperty("disabled", false);
    expect(price).toHaveProperty("value", "37");
    expect(screen.getByLabelText("External Cost preview")).toHaveProperty("disabled", false);
    expect(apiMocks.confirmFeeVersion).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty("disabled", false);
    expect(await screen.findByText("Save unavailable")).toBeTruthy();

    apiMocks.saveFeeEvaluationPricingDraft.mockImplementation(async (_projectId, payload) => {
      const saved = currentPricingDraftResponse({status: "current_v2", saved_generation: 2,
        saved_payload_fingerprint: "p2", saved_validation_token: "t2", payload});
      apiMocks.getFeeEvaluationPricingDraft.mockResolvedValue(saved);
      return saved;
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(apiMocks.confirmFeeVersion).toHaveBeenCalledTimes(1));
    expect(onBack).toHaveBeenCalledTimes(1);
  });

  it("applies reused prices to editable draft and autosaves without confirming Fee", async () => {
    HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open", ""); };
    HTMLDialogElement.prototype.close = function () { this.removeAttribute("open"); };
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.saveFeeEvaluationPricingDraft.mockResolvedValue(
      currentPricingDraftResponse({
        status: "current_v2",
        saved_generation: 1,
        saved_source_context_fingerprint: "context-1",
        saved_payload_fingerprint: "payload-1",
        saved_validation_token: "token-1",
      })
    );
    apiMocks.inspectFeeForm.mockResolvedValue({rows: [{group: "Other", description: "Visual Examination", rowKind: "matrix_step",
      values: {unitPrice: "37", unitType: "per photo", baseFee: "0", units: "999", spendTime: "99", discount: "20", notes: "source"}}]});
    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);
    const price = await screen.findByLabelText("Unit Price for Visual Examination");
    const units = (screen.getByLabelText("Units for Visual Examination") as HTMLInputElement).value;
    const importFeeFormButton = screen.getByRole("button", {name: "Import Fee Form"});
    await waitFor(() => expect(importFeeFormButton).toHaveProperty("disabled", false));
    fireEvent.click(importFeeFormButton);
    fireEvent.change(screen.getByLabelText("Import mode"), {target: {value: "prices"}});
    fireEvent.change(screen.getByLabelText("Fee Form file"), {target: {files: [new File(["xls"], "fee.xls")]}});
    fireEvent.click(screen.getByRole("button", {name: "Inspect file"}));
    fireEvent.click(await screen.findByRole("button", {name: "Apply 1 rows to draft"}));
    expect(price).toHaveProperty("value", "37");
    expect(screen.getByLabelText("Units for Visual Examination")).toHaveProperty("value", units);
    await waitFor(() => expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalled(), {timeout: 3000});
    await waitFor(() => expect(importFeeFormButton).toHaveProperty("disabled", false));
    expect(apiMocks.confirmFeeVersion).not.toHaveBeenCalled();
    expect(apiMocks.publishFeeForm).not.toHaveBeenCalled();
  });
  beforeEach(() => {
    unexpectedActWarnings = [];
    vi.spyOn(console, "error").mockImplementation((...args: unknown[]) => {
      const message = String(args[0] ?? "");
      if (message.includes("was not wrapped in act")) {
        unexpectedActWarnings.push(message);
        return;
      }
      originalConsoleError(...args);
    });
  });

  afterEach(() => {
    cleanup();
    const actWarnings = [...unexpectedActWarnings];
    vi.clearAllMocks();
    vi.restoreAllMocks();
    vi.useRealTimers();
    vi.unstubAllGlobals();
    expect(actWarnings).toEqual([]);
  });

  it("renders the editable Fee Evaluation preview without the removed review details surface", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraft());
    const onBackToWorkbench = vi.fn();

    const { container } = render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBackToWorkbench} />
    );

    const feeEvaluationTitle = await screen.findByText(
      "DL-2026-001 Coolpower HDF 3.40mm pin Qualification Testing"
    );
    expect(feeEvaluationTitle).toBeTruthy();
    expect(feeEvaluationTitle.className).toContain("fee-evaluation-preview-title");
    expect(feeEvaluationTitle.getAttribute("title")).toBe(
      "DL-2026-001 Coolpower HDF 3.40mm pin Qualification Testing"
    );
    expect(screen.queryByText(/Matrix line\(s\)/)).toBeNull();
    expect(container.querySelector(".fee-evaluation-topbar")).toBeNull();
    expect(screen.queryByLabelText("Fee summary")).toBeNull();
    expect(screen.queryByLabelText("Matrix basic fill export")).toBeNull();
    expect(screen.queryByText("Excel output")).toBeNull();
    expect(screen.queryByText("Output directory")).toBeNull();
    expect(screen.queryByText("Selected total")).toBeNull();
    expect(screen.queryByText("Output freshness")).toBeNull();
    expect(screen.queryByText("Rule version")).toBeNull();
    expect(screen.queryByText("Review details")).toBeNull();
    expect(screen.queryByLabelText("Confirmed by")).toBeNull();
    expect(screen.queryByText("Confirmed by")).toBeNull();
    expect(
      screen.queryByText(
        "Current page values are not confirmed. Select Confirm to establish the current Fee; Fee Form downloads as a draft until then."
      )
    ).toBeNull();

    const tables = screen.getAllByRole("table");
    expect(tables).toHaveLength(1);
    expect(tables[0].getAttribute("aria-label")).toBe("Testing Prices preview rows");

    const previewTable = screen.getByRole("table", {
      name: "Testing Prices preview rows",
    });
    const previewFilter = screen.getByLabelText("Preview group");
    expect((previewFilter as HTMLSelectElement).value).toBe("all");
    expect(screen.getByText("Preview group").className).toContain(
      "fee-evaluation-sr-only"
    );
    expect(screen.queryByText("Fee")).toBeNull();
    expect(screen.getByLabelText("Selected group fee")).toBeTruthy();
    expect(screen.getByText("Total Testing Fee")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Download Draft Fee Form" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Back to Workbench" })).toBeNull();
    const completionDock = screen.getByLabelText("Fee Evaluation completion actions");
    expect(completionDock.classList.contains("fee-evaluation-completion-dock")).toBe(true);
    const cancelButton = screen.getByRole("button", { name: "Back" });
    expect(within(completionDock).getByRole("button", { name: "Confirm" })).toBeTruthy();
    fireEvent.click(cancelButton);
    expect(onBackToWorkbench).toHaveBeenCalledTimes(1);
    expect(screen.queryByLabelText("Testing Prices header")).toBeNull();
    for (const column of [
      "Group",
      "Step",
      "Man-hour",
      "Description",
      "Unit Price",
      "Unit Type",
      "Units",
      "Base Fee",
      "Discount",
      "Testing Fee",
      "Notes",
    ]) {
      expect(within(previewTable).getByRole("columnheader", { name: column })).toBeTruthy();
    }
    expect(within(previewTable).queryByRole("columnheader", { name: "Price Percent Off" })).toBeNull();
    expect(within(previewTable).getAllByText("1").length).toBeGreaterThan(0);
    expect(within(previewTable).getAllByText("Visual Examination").length).toBeGreaterThan(0);
    expect(
      within(previewTable).getAllByText(
        "Review: Photo count is not available from Matrix authority."
      ).length
    ).toBeGreaterThan(0);
    expect(within(previewTable).getByText("Report preparation")).toBeTruthy();
    expect(within(previewTable).queryByText("Condition confirmation")).toBeNull();
    expect(within(previewTable).queryByText("External Cost (tooling / purchase cost)")).toBeNull();
    expect(screen.getByLabelText("Condition confirmation spend time")).toBeTruthy();
    expect(screen.getByLabelText("External Cost preview")).toBeTruthy();
    expect(screen.getByLabelText("Lab manpower hourly rate")).toBeTruthy();
    expect(screen.getByLabelText("Unit Price for Fixture setup")).toBeTruthy();
    expect(screen.getByLabelText("Units for Fixture setup")).toBeTruthy();
    expect(screen.getAllByLabelText("Unit Type").length).toBeGreaterThan(0);
  });

  it("filters the Testing Prices preview by group and updates the group fee card", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithTwoGroups());

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    const previewTable = await screen.findByRole("table", {
      name: "Testing Prices preview rows",
    });
    await waitForFeeEvaluationPageReady();
    expect(within(previewTable).getByText("Group 2 calculated")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Preview group"), {
      target: { value: "Group 1" },
    });

    expect(within(previewTable).getByText("Fixture setup")).toBeTruthy();
    expect(within(previewTable).queryByText("Group 2 calculated")).toBeNull();
    expect(within(previewTable).getByText("Report preparation")).toBeTruthy();
    expect(screen.queryByText("Selected total")).toBeNull();
    expect(screen.queryByText("Fee")).toBeNull();
    expect(screen.getByLabelText("Selected group fee").textContent).toContain("120.00");
  });

  it("updates Working hours and the selected group total when the group filter changes", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(
      createDraftWithTwoCalculatedGroups()
    );

    const onBackToWorkbench = vi.fn();

    render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBackToWorkbench} />
    );

    await screen.findByRole("table", { name: "Testing Prices preview rows" });
    await waitForFeeEvaluationPageReady();
    fireEvent.change(screen.getByLabelText("Spend Time for group Group 1 step 1"), {
      target: { value: "1" },
    });
    fireEvent.change(screen.getByLabelText("Spend Time for group Group 2 step 1"), {
      target: { value: "2" },
    });

    const totals = screen.getByLabelText("Testing Prices totals");
    expect(within(totals).getByText("Working hours")).toBeTruthy();
    expect(within(totals).getByText("8.0")).toBeTruthy();
    expect(within(totals).getByText("125.00")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Preview group"), {
      target: { value: "Group 1" },
    });

    expect(within(totals).getByLabelText("Selected group fee").textContent).toContain("100.00");
    expect(within(totals).getByText("1.5")).toBeTruthy();
  });

  it("clears local cost preview values when the project draft reloads", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());

    const { rerender } = render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />
    );

    const externalCostInput = await screen.findByLabelText("External Cost preview");
    fireEvent.change(externalCostInput, { target: { value: "500" } });
    fireEvent.change(screen.getByLabelText("Lab manpower hourly rate"), {
      target: { value: "125" },
    });
    fireEvent.change(screen.getByLabelText("Condition confirmation spend time"), {
      target: { value: "2" },
    });

    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithTwoCalculatedGroups());
    rerender(<FeeEvaluationReviewExportPage projectId="P2" onBackToWorkbench={vi.fn()} />);

    await waitFor(() => {
      expect(apiMocks.fetchConfirmedMatrixFeeDraft).toHaveBeenCalledWith("P2");
    });
    await waitFor(() => {
      expect(
        (screen.getByLabelText("External Cost preview") as HTMLInputElement).value
      ).toBe("0");
      expect(
        (screen.getByLabelText("Lab manpower hourly rate") as HTMLInputElement).value
      ).toBe("200");
      expect(
        (screen.getByLabelText("Condition confirmation spend time") as HTMLInputElement)
          .value
      ).toBe("0");
    });
  });

  it("sends current edited preview values to the Fee Form download", async () => {
    const initial = currentPricingDraftResponse({ status: "current_v2", saved_generation: 1, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-1", saved_validation_token: "token-1" });
    let savedPayload: Record<string, unknown> | null = null;
    arrangeSuccessfulContext({ pricingDraft: initial });
    apiMocks.getFeeEvaluationPricingDraft.mockResolvedValueOnce(initial).mockImplementation(async () =>
      currentPricingDraftResponse({ status: "current_v2", saved_generation: 2, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-2", saved_validation_token: "token-2", payload: savedPayload })
    );
    apiMocks.saveFeeEvaluationPricingDraft.mockImplementation(async (_projectId, payload) => {
      savedPayload = payload;
      return currentPricingDraftResponse({ status: "current_v2", saved_generation: 2, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-2", saved_validation_token: "token-2", payload });
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.generateConfirmedMatrixFeeFileDownload.mockResolvedValue({
      blob: new Blob(["xlsx"], {
        type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      }),
      fileName: "Fee-P1.xlsx",
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    vi.stubGlobal("URL", {
      createObjectURL: vi.fn(() => "blob:fee-file"),
      revokeObjectURL: vi.fn(),
    });

    render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />
    );

    fireEvent.change(await screen.findByLabelText("Unit Price for Visual Examination"), {
      target: { value: "10" },
    });
    fireEvent.change(screen.getByLabelText("Units for Visual Examination"), {
      target: { value: "3" },
    });
    fireEvent.change(screen.getByLabelText("Base Fee for Visual Examination"), {
      target: { value: "2" },
    });
    fireEvent.change(screen.getByLabelText("Discount for Visual Examination"), {
      target: { value: "10%" },
    });
    fireEvent.change(screen.getByLabelText("Notes for Visual Examination"), {
      target: { value: "discount approved" },
    });
    expect(screen.getAllByText("29").length).toBeGreaterThan(0);

    fireEvent.change(screen.getByLabelText("Spend Time for group Group 1 step 1"), {
      target: { value: "1" },
    });
    fireEvent.change(screen.getByLabelText("Condition confirmation spend time"), {
      target: { value: "0.5" },
    });
    fireEvent.change(screen.getByLabelText("External Cost preview"), {
      target: { value: "150" },
    });
    fireEvent.change(screen.getByLabelText("External Cost note"), {
      target: { value: "tooling" },
    });
    fireEvent.change(screen.getByLabelText("Lab manpower hourly rate"), {
      target: { value: "125" },
    });

    expect(
      screen.getByText("Lab manpower cost exceeds Grand Cost. Review pricing before sending the fee form.")
    ).toBeTruthy();

    const feeFormButton = screen.getByRole("button", { name: FEE_FORM_ACTION_NAME });
    expect((feeFormButton as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(feeFormButton);

    const dialog = await screen.findByRole("alertdialog", {
      name: "Download Fee Form draft preview?",
    });
    expect(apiMocks.generateConfirmedMatrixFeeFileDownload).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Download draft preview" }));

    await waitFor(() => {
      expect(apiMocks.generateConfirmedMatrixFeeFileDownload).toHaveBeenCalled();
    });
    const payload = apiMocks.generateConfirmedMatrixFeeFileDownload.mock.calls[0][1];
    expect(apiMocks.generateConfirmedMatrixFeeFileDownload).toHaveBeenCalledWith(
      "P1",
      expect.any(Object)
    );
    expect(payload.rows[0]).toMatchObject({
      source_line_id: "cmv-1:g1:row-1:1:0",
      confirmed_group_id: "cmg-1",
      confirmed_row_id: "row-1",
      step_token: "1",
      step_index: 0,
      spend_time: "1",
    });
    expect(payload.rows[0].notes).toBe("discount approved");
    expect(payload.summary).toMatchObject({
      condition_confirmation_spend_time: "0.5",
      external_cost: "150",
      external_cost_note: "tooling",
      lab_manpower_hourly_rate: "125",
    });
    expect(payload).not.toHaveProperty("pricing_draft_edit_id");
    expect(payload.preview_token).toBe("draft-preview");
    expect(payload.manual_rows[0]).toMatchObject({
      row_kind: "sample_preparation",
      confirmed_group_id: "cmg-1",
      group_key: "g1",
      group_label: "Group 1",
      spend_time: "0.5",
      unit_price: "50",
      unit_type: "per sample",
      units: "5",
      base_fee: "0",
      discount: "100%",
      notes: "",
    });
    expect(payload.manual_rows[1]).toMatchObject({
      row_kind: "report_preparation",
      spend_time: "4",
      unit_price: "600",
      unit_type: "per report",
      units: "1",
      discount: "100%",
    });
    expect(
      await screen.findByText(
        "DL-2026-001 Fee Form draft.xlsx downloaded."
      )
    ).toBeTruthy();
  });

  it("autosaves current pricing draft edits through the pricing draft endpoint", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.saveFeeEvaluationPricingDraft.mockResolvedValue(currentPricingDraftResponse());

    const onBackToWorkbench = vi.fn();

    render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBackToWorkbench} />
    );

    expect(await screen.findByRole("table", { name: "Testing Prices preview rows" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
    fireEvent.change(await screen.findByLabelText("Unit Price for Visual Examination"), {
      target: { value: "12" },
    });
    expect(screen.queryByText("Unsaved changes.")).toBeNull();
    expect(apiMocks.saveFeeEvaluationPricingDraft).not.toHaveBeenCalled();

    await waitFor(() => {
      expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledWith(
        "P1",
        expect.objectContaining({
          rows: expect.arrayContaining([
            expect.objectContaining({
              source_line_id: "cmv-1:g1:row-1:1:0",
              unit_price: "12",
            }),
          ]),
        }),
        expect.objectContaining({ signal: expect.any(AbortSignal) })
      );
    }, { timeout: 1600 });
    expect(screen.queryByText("Saved pricing draft.")).toBeNull();
  });

  it("seeds a missing pricing draft from defaults and confirms without an extra save", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithTwoCalculatedGroups());

    render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />
    );

    await screen.findByRole("table", { name: "Testing Prices preview rows" });
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty("disabled", true);
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(apiMocks.saveFeeEvaluationPricingDraft).not.toHaveBeenCalled();
    expect(apiMocks.confirmFeeVersion).not.toHaveBeenCalled();
  });

  it("publishes Fee Form when the current page matches confirmed Fee authority", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.previewFeeFormPublication.mockResolvedValue({
      mode: "official",
      status: "ready",
      authority_status: "confirmed",
      existing_file: false,
      existing_modified_at: null,
      blockers: [],
      preview_token: "preview-1",
    });
    apiMocks.publishFeeForm.mockResolvedValue({
      file_name: "DL-2026-001 Fee Form.xlsx",
      archive_path: null,
    });

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    fireEvent.click(await screen.findByRole("button", { name: FEE_FORM_ACTION_NAME }));

    expect(
      await screen.findByText("DL-2026-001 Fee Form.xlsx saved to the project folder.")
    ).toBeTruthy();
    expect(apiMocks.publishFeeForm).toHaveBeenCalledWith(
      "P1",
      expect.objectContaining({ preview_token: "preview-1", conflict_action: "none" })
    );
    expect(apiMocks.generateConfirmedMatrixFeeFileDownload).not.toHaveBeenCalled();
  });

  it("shows when the current Fee values are already confirmed", async () => {
    const draft = createDraftWithResolvedSingleLine();
    const savedPayload = currentAuthorityPricingDraftPayload();
    savedPayload.manual_rows?.reverse();
    const sourceRows = buildFeeEvaluationPreviewRows(draft);
    const hydrated = hydrateFeeEvaluationPreviewEditsFromSavedDraft(
      sourceRows,
      savedPayload
    );
    const currentPayload = buildFeeEvaluationEditedExportPayload(
      applyFeeEvaluationPreviewEdits(sourceRows, hydrated.edits),
      hydrated.costPreviewValues
    );
    expect(feeEvaluationPricingDraftSignature(currentPayload)).toBe(
      feeEvaluationPricingDraftSignature(savedPayload)
    );
    arrangeSuccessfulContext({
      pricingDraft: currentPricingDraftResponse({
        status: "current_v2",
        saved_draft_edit_id: "fed-1",
        saved_generation: 1,
        saved_source_context_fingerprint: "context-1",
        saved_payload_fingerprint: "payload-1",
        saved_validation_token: "token-1",
        payload: savedPayload,
      }),
      confirmedFee: createConfirmedFeeLatest({
        status: "current",
        pricingDraftEditId: "fed-1",
      }),
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(
      draft
    );

    render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />
    );

    expect(
      screen.queryByText(
        "Current Fee is confirmed. Fee Form will save to the project folder when available."
      )
    ).toBeNull();
    expect(
      await screen.findByRole("button", { name: "Generate Official Fee Form" })
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty("disabled", true);
  });

  it("explains unavailable project-folder storage on the draft download button", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithResolvedSingleLine());
    apiMocks.previewFeeFormPublication.mockResolvedValue({
      mode: "download",
      status: "ready",
      authority_status: "unconfirmed",
      official_folder_unavailable_reason: "No official project folder is linked to this project. Fee Form can only be downloaded as a draft.",
      existing_file: false,
      existing_modified_at: null,
      blockers: [],
      preview_token: "draft-preview",
    });

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    await waitFor(() => expect(screen.getByRole("button", { name: "Download Draft Fee Form" }).getAttribute("title"))
      .toContain("No official project folder is linked to this project"));
  });

  it("shows a draft-download action when confirmed Fee has lost its official folder", async () => {
    arrangeSuccessfulContext({
      pricingDraft: currentPricingDraftResponse({
        status: "current_v2",
        saved_draft_edit_id: "fed-1",
        saved_generation: 1,
        saved_source_context_fingerprint: "context-1",
        saved_payload_fingerprint: "payload-1",
        saved_validation_token: "token-1",
        payload: currentAuthorityPricingDraftPayload(),
      }),
      confirmedFee: createConfirmedFeeLatest({ status: "current", pricingDraftEditId: "fed-1" }),
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithResolvedSingleLine());
    apiMocks.previewFeeFormPublication.mockResolvedValue({
      mode: "download",
      status: "ready",
      authority_status: "confirmed",
      official_folder_unavailable_reason: "The recorded official project folder is unavailable. Fee Form can only be downloaded as a draft.",
      existing_file: false,
      existing_modified_at: null,
      blockers: [],
      preview_token: "draft-preview",
    });

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    await waitFor(() => expect(screen.getByRole("button", { name: "Download Draft Fee Form" }).getAttribute("title"))
      .toContain("The recorded official project folder is unavailable"));
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty("disabled", true);
  });

  it("refreshes Matrix-aligned Sample preparation units during reviewed rebase", async () => {
    const draft = createDraftWithResolvedSingleLine();
    const stalePayload = currentAuthorityPricingDraftPayload();
    const staleSamplePreparation = stalePayload.manual_rows?.find(
      (row) => row.row_kind === "sample_preparation"
    );
    if (!staleSamplePreparation) {
      throw new Error("Sample preparation fixture is missing.");
    }
    staleSamplePreparation.units = "70";
    const normalizedPayload = currentAuthorityPricingDraftPayload();
    const staleResponse = currentPricingDraftResponse({
      status: "rebase_required",
      saved_draft_edit_id: "fed-1",
      saved_generation: 1,
      saved_source_context_fingerprint: "context-1",
      saved_payload_fingerprint: "payload-1",
      saved_validation_token: "token-1",
      payload: stalePayload,
    });
    const normalizedResponse = currentPricingDraftResponse({
      status: "current_v2",
      saved_draft_edit_id: "fed-2",
      saved_generation: 2,
      saved_source_context_fingerprint: "context-1",
      saved_payload_fingerprint: "payload-2",
      saved_validation_token: "token-2",
      payload: normalizedPayload,
    });
    arrangeSuccessfulContext({
      pricingDraft: staleResponse,
      confirmedFee: createConfirmedFeeLatest({
        status: "current",
        pricingDraftEditId: "fed-1",
      }),
    });
    apiMocks.getFeeEvaluationPricingDraft
      .mockResolvedValueOnce(staleResponse)
      .mockResolvedValue(normalizedResponse);
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(draft);
    apiMocks.saveFeeEvaluationPricingDraft.mockResolvedValue(normalizedResponse);
    apiMocks.confirmFeeVersion.mockResolvedValue(
      createConfirmedFeeLatest({
        status: "current",
        pricingDraftEditId: "fed-2",
      })
    );
    const onBackToWorkbench = vi.fn();

    render(
      <FeeEvaluationReviewExportPage
        projectId="P1"
        onBackToWorkbench={onBackToWorkbench}
      />
    );

    expect(
      await screen.findByRole("button", { name: "Download Draft Fee Form" })
    ).toBeTruthy();
    const confirmButton = screen.getByRole("button", { name: "Confirm" });
    await waitFor(() => {
      expect(confirmButton).toHaveProperty("disabled", false);
    });
    fireEvent.click(confirmButton);

    await waitFor(() => {
      expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1);
    });
    const savedPayload = apiMocks.saveFeeEvaluationPricingDraft.mock.calls[0]?.[1];
    expect(
      savedPayload?.manual_rows?.find(
        (row: { row_kind: string }) => row.row_kind === "sample_preparation"
      )?.units
    ).toBe("5");
    await waitFor(() => {
      expect(apiMocks.confirmFeeVersion).toHaveBeenCalledWith(
        "P1",
        expect.objectContaining({ expected_pricing_draft_edit_id: "fed-2" })
      );
    });
    expect(onBackToWorkbench).toHaveBeenCalledTimes(1);
  });

  it("does not restore saved Units from an older Matrix when pricing responses lag the current Fee draft", async () => {
    const draft = createDraftWithResolvedSingleLine();
    draft.header.confirmed_matrix_id = "cmv-2";
    draft.header.confirmed_revision = 2;
    draft.groups[0].sample_quantity_expression = "7";
    draft.groups[0].manual_line_items[0].units = "7";
    draft.groups[0].line_items[0].units = "15";
    const oldPayload = currentAuthorityPricingDraftPayload();
    oldPayload.manual_rows![0].units = "99";
    const oldResponse = currentPricingDraftResponse({
      status: "current_v2",
      saved_generation: 1,
      saved_source_context_fingerprint: "old-context",
      saved_payload_fingerprint: "old-payload",
      saved_validation_token: "old-token",
      payload: oldPayload,
    });
    arrangeSuccessfulContext({ pricingDraft: oldResponse });
    let resolvePricingDraft!: (response: Record<string, unknown>) => void;
    apiMocks.getFeeEvaluationPricingDraft.mockReturnValue(
      new Promise<Record<string, unknown>>((resolve) => {
        resolvePricingDraft = resolve;
      })
    );
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(draft);

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    expect(await screen.findByLabelText("Units for Sample preparation")).toHaveProperty("value", "7");
    await waitFor(() => expect(apiMocks.getFeeEvaluationPricingDraft).toHaveBeenCalled());
    await act(async () => {
      resolvePricingDraft(oldResponse);
    });
    expect(screen.getByLabelText("Units for Sample preparation")).toHaveProperty("value", "7");
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty("disabled", true);
    });
    expect(await screen.findByText(/Matrix or Fee rules changed while loading Fee Evaluation/)).toBeTruthy();
  });

  it("shows revised Matrix sample and reading defaults instead of old Fee values on re-entry", async () => {
    const draft = createDraftWithResolvedSingleLine();
    draft.header.confirmed_matrix_id = "cmv-2";
    draft.header.confirmed_revision = 2;
    draft.groups[0].sample_quantity_expression = "7";
    draft.groups[0].manual_line_items[0].units = "7";
    draft.groups[0].line_items[0].test_item = "Contact Resistance at Low Level";
    draft.groups[0].line_items[0].units = "21";
    arrangeSuccessfulContext({
      pricingDraft: currentPricingDraftResponse({
        status: "blocked",
        current_confirmed_matrix_id: "cmv-2",
        current_confirmed_revision: 2,
        saved_confirmed_matrix_id: "cmv-1",
        saved_confirmed_revision: 1,
        saved_draft_edit_id: null,
        payload: null,
      }),
      confirmedFee: createConfirmedFeeLatest({ status: "stale" }),
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(draft);

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    expect(await screen.findByLabelText("Units for Sample preparation")).toHaveProperty("value", "7");
    await screen.findByText("Saved pricing draft belongs to an older Matrix or fee rule version. Current defaults are shown.");
    expect(screen.getByLabelText("Units for Contact Resistance at Low Level")).toHaveProperty("value", "21");
    expect(screen.getByRole("button", { name: "Download Draft Fee Form" })).toBeTruthy();
  });

  it("requires an explicit replacement choice for an existing official Fee Form", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.previewFeeFormPublication.mockResolvedValue({
      mode: "official",
      status: "conflict",
      authority_status: "confirmed",
      existing_file: true,
      existing_modified_at: "2026-08-28T10:30:00+08:00",
      blockers: [],
      preview_token: "preview-conflict",
    });
    apiMocks.publishFeeForm.mockResolvedValue({
      file_name: "DL-2026-001 Fee Form.xlsx",
      archive_path: "D:/Projects/DL-2026-001/History/Fee Form/DL-2026-001 Fee Form_20260828-103000.xlsx",
    });

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    fireEvent.click(await screen.findByRole("button", { name: FEE_FORM_ACTION_NAME }));

    expect(await screen.findByRole("alertdialog", { name: "Replace existing Fee Form?" })).toBeTruthy();
    expect(screen.getAllByRole("alertdialog")).toHaveLength(1);
    expect(apiMocks.publishFeeForm).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Archive old file" }));

    await waitFor(() =>
      expect(apiMocks.publishFeeForm).toHaveBeenCalledWith(
        "P1",
        expect.objectContaining({
          preview_token: "preview-conflict",
          conflict_action: "archive",
        })
      )
    );
    expect(
      await screen.findByText("DL-2026-001 Fee Form.xlsx saved to the project folder.")
    ).toBeTruthy();
  });

  it("explains a confirmed Fee preview when the project folder is unavailable", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.previewFeeFormPublication.mockResolvedValue({
      mode: "download",
      status: "ready",
      authority_status: "confirmed",
      existing_file: false,
      existing_modified_at: null,
      blockers: [],
      preview_token: "confirmed-download-preview",
    });
    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    fireEvent.click(await screen.findByRole("button", { name: FEE_FORM_ACTION_NAME }));

    const dialog = await screen.findByRole("alertdialog", {
      name: "Download Fee Form preview?",
    });
    expect(within(dialog).getByText(/no available project folder/i)).toBeTruthy();
    expect(within(dialog).getByRole("button", { name: "Download preview" })).toBeTruthy();
    expect(apiMocks.generateConfirmedMatrixFeeFileDownload).not.toHaveBeenCalled();
  });

  it("cancels a Fee Form preview without generating a file", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    const feeFormButton = await screen.findByRole("button", { name: FEE_FORM_ACTION_NAME });
    await act(async () => {
      fireEvent.click(feeFormButton);
    });
    const dialog = await screen.findByRole("alertdialog", {
      name: "Download Fee Form draft preview?",
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));

    expect(apiMocks.generateConfirmedMatrixFeeFileDownload).not.toHaveBeenCalled();
    expect(apiMocks.publishFeeForm).not.toHaveBeenCalled();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("confirms Fee Evaluation with the latest autosaved draft id and returns to Workbench", async () => {
    let savedPayload: Record<string, unknown> | null = null;
    arrangeSuccessfulContext();
    apiMocks.getFeeEvaluationPricingDraft
      .mockResolvedValueOnce(currentPricingDraftResponse({ status: "missing", saved_draft_edit_id: null, payload: null }))
      .mockImplementation(async () => currentPricingDraftResponse({ status: "current_v2", saved_draft_edit_id: "fed-current", saved_generation: 2, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-2", saved_validation_token: "token-2", payload: savedPayload }));
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithTwoCalculatedGroups());
    apiMocks.saveFeeEvaluationPricingDraft.mockImplementation(async (_projectId, payload) => {
      savedPayload = payload;
      return currentPricingDraftResponse({ status: "current_v2", saved_draft_edit_id: "fed-current", saved_generation: 2, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-2", saved_validation_token: "token-2", payload });
    });
    apiMocks.confirmFeeVersion.mockResolvedValue(
      createConfirmedFeeLatest({
        status: "current",
        pricingDraftEditId: "fed-current",
        testingFeeTotal: "150.00",
      })
    );

    const onBackToWorkbench = vi.fn();

    render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBackToWorkbench} />
    );

    await screen.findByRole("table", { name: "Testing Prices preview rows" });
    await waitFor(() => expect(apiMocks.getFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText("Preview group"), {
      target: { value: "Group 1" },
    });
    fireEvent.change(screen.getByLabelText("Unit Price for Group 1 calculated"), {
      target: { value: "120" },
    });
    fireEvent.change(screen.getByLabelText("External Cost preview"), {
      target: { value: "5" },
    });
    expect(
      (screen.getByRole("button", { name: "Confirm" }) as HTMLButtonElement)
        .disabled
    ).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));

    await waitFor(() => {
      expect(apiMocks.confirmFeeVersion).toHaveBeenCalledWith("P1", expect.objectContaining({
        confirmed_by: "Lab User",
        expected_pricing_draft_edit_id: "fed-current",
        summary: {
          testing_fee_total: "145.00",
          working_hours: "5.0",
          lab_manpower_cost: "1000",
          external_cost: "5",
          grand_cost: "150.00",
        },
      }));
    });
    expect(onBackToWorkbench).toHaveBeenCalledTimes(1);
    expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1);
  });

  it("stays on Fee Evaluation when Confirm fails", async () => {
    arrangeSuccessfulContext({
      pricingDraft: currentPricingDraftResponse({
        status: "current_v2", saved_generation: 1, saved_payload_fingerprint: "p1",
        saved_source_context_fingerprint: "c1", saved_validation_token: "t1",
        payload: currentAuthorityPricingDraftPayload(),
      }),
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(
      createDraftWithEditableSingleLine()
    );
    apiMocks.confirmFeeVersion.mockRejectedValue(
      new Error("Fee authority confirmation failed.")
    );
    const onBackToWorkbench = vi.fn();

    render(
      <FeeEvaluationReviewExportPage
        projectId="P1"
        onBackToWorkbench={onBackToWorkbench}
      />
    );

    const confirmButton = await screen.findByRole("button", { name: "Confirm" });
    await waitFor(() => expect(confirmButton).toHaveProperty("disabled", false));
    fireEvent.click(confirmButton);

    expect(await screen.findByText("Fee authority confirmation failed.")).toBeTruthy();
    expect(onBackToWorkbench).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Confirm" })).toBeTruthy();
  });

  it("saves a reviewed rebase candidate before updating Fee", async () => {
    let savedPayload: Record<string, unknown> | null = null;
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(
      createDraftWithEditableSingleLine()
    );
    apiMocks.getFeeEvaluationPricingDraft
      .mockResolvedValueOnce(currentPricingDraftResponse({ status: "rebase_required", saved_generation: 4, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-4", saved_validation_token: "token-4", payload: promotedPricingDraftPayload({ unit_type: "per photo", units: "15", testing_fee: "150" }) }))
      .mockImplementation(async () => currentPricingDraftResponse({ status: "current_v2", saved_draft_edit_id: "fed-rebased", saved_generation: 5, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-5", saved_validation_token: "token-5", payload: savedPayload }));
    apiMocks.saveFeeEvaluationPricingDraft.mockImplementation(async (_projectId, payload) => {
      savedPayload = payload;
      return currentPricingDraftResponse({ status: "current_v2", saved_draft_edit_id: "fed-rebased", saved_generation: 5, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-5", saved_validation_token: "token-5", payload });
    });
    apiMocks.confirmFeeVersion.mockResolvedValue(
      createConfirmedFeeLatest({
        status: "current",
        pricingDraftEditId: "fed-rebased",
        testingFeeTotal: "10.00",
      })
    );
    const onBackToWorkbench = vi.fn();

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBackToWorkbench} />);

    const updateButton = await screen.findByRole("button", { name: "Confirm" });
    await waitFor(() => {
      expect(screen.getByLabelText("Unit Price for Visual Examination")).toHaveProperty("value", "10");
      expect(screen.getByLabelText("Units for Visual Examination")).toHaveProperty("value", "15");
    });
    expect(screen.queryByRole("button", { name: "Save reviewed defaults" })).toBeNull();
    await waitFor(() => expect(updateButton).toHaveProperty("disabled", false));
    fireEvent.click(updateButton);

    await waitFor(() => {
      expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledWith(
        "P1",
        expect.objectContaining({
          expected_pricing_draft_edit_id: "fed-1",
          expected_generation: 4,
          expected_payload_fingerprint: "payload-4",
          expected_updated_at: "2026-06-14T09:00:00+00:00",
          rows: expect.arrayContaining([
            expect.objectContaining({
              unit_price: "10",
              units: "15",
              testing_fee: "150",
            }),
          ]),
        }),
      );
    });
    await waitFor(() => {
      expect(apiMocks.confirmFeeVersion).toHaveBeenCalledWith(
        "P1",
        expect.objectContaining({
          expected_pricing_draft_edit_id: "fed-rebased",
          expected_generation: 5,
          expected_payload_fingerprint: "payload-5",
          expected_validation_token: "token-5",
        })
      );
    });
    expect(onBackToWorkbench).toHaveBeenCalledTimes(1);
  });

  it("blocks Confirm at the incomplete Report preparation row without duplicate alerts", async () => {
    arrangeSuccessfulContext({
      pricingDraft: currentPricingDraftResponse({ status: "current_v2", saved_generation: 1, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-1", saved_validation_token: "token-1" }),
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(
      createDraftWithIncompleteReportPreparation()
    );

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    await screen.findByRole("table", { name: "Testing Prices preview rows" });
    expect(apiMocks.saveFeeEvaluationPricingDraft).not.toHaveBeenCalled();

    const blockerMessage =
      "Complete Fee Evaluation pricing before Confirm. First blocker: Report preparation has incomplete Unit Type.";
    await screen.findByText(blockerMessage);
    expect(screen.getAllByText(blockerMessage)).toHaveLength(1);
    expect(screen.getByText("Review: Complete Unit Type.")).toBeTruthy();
    expect(screen.queryByText("testing_fee_total must be numeric.")).toBeNull();
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
      "disabled",
      true
    );

    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(apiMocks.confirmFeeVersion).not.toHaveBeenCalled();
  });

  it("keeps status card hidden when saved pricing draft id differs from confirmed fee id", async () => {
    arrangeSuccessfulContext({
      pricingDraft: {
        status: "current",
        current_confirmed_matrix_id: "cmv-1",
        current_confirmed_revision: 1,
        current_fee_rule_version_id: "fee_rules_v2026_06_03",
        saved_draft_edit_id: "fed-newer",
        payload: null,
      },
      confirmedFee: createConfirmedFeeLatest({
        status: "current",
        pricingDraftEditId: "fed-confirmed",
      }),
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    await screen.findByRole("table", { name: "Testing Prices preview rows" });
    expect(screen.queryByText("Unconfirmed saved changes")).toBeNull();
  });

  it("loads a promoted current pricing draft and allows Confirm when authority is missing", async () => {
    arrangeSuccessfulContext({
      pricingDraft: currentPricingDraftResponse({
        status: "current_v2",
        saved_draft_edit_id: "fed-promoted",
        saved_generation: 1,
        saved_source_context_fingerprint: "context-1",
        saved_payload_fingerprint: "payload-1",
        saved_validation_token: "token-1",
        payload: promotedPricingDraftPayload({
          unit_price: "33",
          units: "2",
          testing_fee: "66",
          notes: "promoted pricing note",
        }),
      }),
      confirmedFee: createConfirmedFeeLatest({ status: "missing" }),
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.saveFeeEvaluationPricingDraft.mockResolvedValue(
      currentPricingDraftResponse({
        status: "current_v2",
        saved_draft_edit_id: "fed-promoted-resaved",
        saved_generation: 2,
        saved_source_context_fingerprint: "context-1",
        saved_payload_fingerprint: "payload-2",
        saved_validation_token: "token-2",
      })
    );
    apiMocks.confirmFeeVersion.mockResolvedValue(
      createConfirmedFeeLatest({
        status: "current",
        pricingDraftEditId: "fed-promoted",
        testingFeeTotal: "66.00",
      })
    );

    const onBackToWorkbench = vi.fn();

    render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBackToWorkbench} />
    );

    expect(await screen.findByDisplayValue("promoted pricing note")).toBeTruthy();
    expect(screen.queryByText("Not confirmed")).toBeNull();
    expect(screen.queryByText("Save pricing draft before updating Fee.")).toBeNull();
    expect(screen.queryByText(/fee_rebase|payload_signature|\/api\//i)).toBeNull();
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
      "disabled",
      false
    );

    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));

    await waitFor(() => {
      expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1);
    });
    await waitFor(() => {
      expect(apiMocks.confirmFeeVersion).toHaveBeenCalledWith(
        "P1",
        expect.objectContaining({
          expected_pricing_draft_edit_id: "fed-promoted",
        })
      );
    });
  });

  it("normalizes blank unit type from promoted pricing draft before autosave", async () => {
    arrangeSuccessfulContext({
      pricingDraft: currentPricingDraftResponse({
        saved_draft_edit_id: "fed-promoted-blank-unit",
        payload: promotedPricingDraftPayload({
          unit_type: "",
          notes: "promoted pricing note",
        }),
      }),
      confirmedFee: createConfirmedFeeLatest({ status: "missing" }),
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());

    const { unmount } = render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />
    );

    expect(await screen.findByDisplayValue("promoted pricing note")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Notes for Visual Examination"), {
      target: { value: "operator note survives" },
    });

    await waitFor(() => {
      expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1);
    }, { timeout: 1600 });
    const payload = apiMocks.saveFeeEvaluationPricingDraft.mock.calls[0]?.[1];
    expect(payload.rows[0]).toMatchObject({
      unit_type: "per photo",
      notes: "operator note survives",
    });
    unmount();
  });

  it("normalizes pending numeric values from promoted pricing draft before confirming", async () => {
    const pendingPayload = promotedPricingDraftPayload({
      spend_time: "Pending",
      unit_price: "Pending",
      units: "Pending",
      base_fee: "Pending",
      discount: "Pending",
      testing_fee: "Pending",
      notes: "promoted numeric note",
    });
    let normalizedPayload: Record<string, unknown> | null = null;
    arrangeSuccessfulContext({
      pricingDraft: currentPricingDraftResponse({
        status: "current_v2",
        saved_draft_edit_id: "fed-promoted-pending-numeric",
        saved_generation: 1,
        saved_source_context_fingerprint: "context-1",
        saved_payload_fingerprint: "payload-1",
        saved_validation_token: "token-1",
        payload: pendingPayload,
      }),
      confirmedFee: createConfirmedFeeLatest({ status: "missing" }),
    });
    apiMocks.getFeeEvaluationPricingDraft
      .mockResolvedValueOnce(
        currentPricingDraftResponse({
          status: "current_v2",
          saved_draft_edit_id: "fed-promoted-pending-numeric",
          saved_generation: 1,
          saved_source_context_fingerprint: "context-1",
          saved_payload_fingerprint: "payload-1",
          saved_validation_token: "token-1",
          payload: pendingPayload,
        })
      )
      .mockImplementation(async () =>
        currentPricingDraftResponse({
          status: "current_v2",
          saved_draft_edit_id: "fed-promoted-pending-numeric",
          saved_generation: 2,
          saved_source_context_fingerprint: "context-1",
          saved_payload_fingerprint: "payload-2",
          saved_validation_token: "token-2",
          payload: normalizedPayload,
        })
      );
    apiMocks.saveFeeEvaluationPricingDraft.mockImplementation(
      async (_projectId, payload) => {
        normalizedPayload = payload;
        return currentPricingDraftResponse({
          status: "current_v2",
          saved_draft_edit_id: "fed-promoted-pending-numeric",
          saved_generation: 2,
          saved_source_context_fingerprint: "context-1",
          saved_payload_fingerprint: "payload-2",
          saved_validation_token: "token-2",
          payload,
        });
      }
    );
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.confirmFeeVersion.mockResolvedValue(
      createConfirmedFeeLatest({
        status: "current",
        pricingDraftEditId: "fed-promoted-pending-numeric",
        testingFeeTotal: "10.00",
      })
    );

    const onBackToWorkbench = vi.fn();

    render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBackToWorkbench} />
    );

    expect(await screen.findByDisplayValue("promoted numeric note")).toBeTruthy();
    expect(screen.getByLabelText("Selected group fee").textContent).toContain("10.00");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
        "disabled",
        false
      )
    );

    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));

    await waitFor(() => {
      expect(apiMocks.confirmFeeVersion).toHaveBeenCalledWith("P1", expect.objectContaining({
        confirmed_by: "Lab User",
        expected_pricing_draft_edit_id: "fed-promoted-pending-numeric",
        summary: {
          testing_fee_total: "10.00",
          working_hours: "4.5",
          lab_manpower_cost: "900",
          external_cost: "0",
          grand_cost: "10.00",
        },
      }));
    });
    expect(onBackToWorkbench).toHaveBeenCalledTimes(1);
  });

  it("allows Confirm refresh when confirmed fee is stale and promoted draft is current", async () => {
    arrangeSuccessfulContext({
      pricingDraft: currentPricingDraftResponse({
        status: "current_v2",
        saved_draft_edit_id: "fed-promoted-updated",
        saved_generation: 1,
        saved_source_context_fingerprint: "context-1",
        saved_payload_fingerprint: "payload-1",
        saved_validation_token: "token-1",
        payload: promotedPricingDraftPayload({
          unit_price: "10",
          testing_fee: "10",
          notes: "stale authority refresh",
        }),
      }),
      confirmedFee: createConfirmedFeeLatest({
        status: "stale",
        pricingDraftEditId: "fed-old",
      }),
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.saveFeeEvaluationPricingDraft.mockResolvedValue(
      currentPricingDraftResponse({
        status: "current_v2",
        saved_draft_edit_id: "fed-promoted-updated-resaved",
        saved_generation: 2,
        saved_source_context_fingerprint: "context-1",
        saved_payload_fingerprint: "payload-2",
        saved_validation_token: "token-2",
      })
    );
    apiMocks.confirmFeeVersion.mockResolvedValue(
      createConfirmedFeeLatest({
        status: "current",
        pricingDraftEditId: "fed-promoted-updated",
      })
    );

    const onBackToWorkbench = vi.fn();

    render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBackToWorkbench} />
    );

    expect(await screen.findByDisplayValue("stale authority refresh")).toBeTruthy();
    expect(screen.queryByText("Confirmed Fee stale")).toBeNull();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
        "disabled",
        false
      );
    });

    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));

    await waitFor(() => {
      expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1);
    });
    await waitFor(() => {
      expect(apiMocks.confirmFeeVersion).toHaveBeenCalledWith(
        "P1",
        expect.objectContaining({
          expected_pricing_draft_edit_id: "fed-promoted-updated",
        })
      );
    });
  });

  it("keeps status card hidden when confirmed fee is current but no current pricing draft is loaded", async () => {
    arrangeSuccessfulContext({
      pricingDraft: {
        status: "missing",
        current_confirmed_matrix_id: "cmv-1",
        current_confirmed_revision: 1,
        current_fee_rule_version_id: "fee_rules_v2026_06_03",
        saved_draft_edit_id: null,
        payload: null,
      },
      confirmedFee: createConfirmedFeeLatest({
        status: "current",
        pricingDraftEditId: "fed-confirmed",
      }),
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    await screen.findByRole("table", { name: "Testing Prices preview rows" });
    expect(screen.queryByText("Unconfirmed pricing draft")).toBeNull();
  });

  it("keeps status card hidden while autosave disables Confirm for local pricing changes", async () => {
    arrangeSuccessfulContext({
      pricingDraft: {
        status: "current",
        current_confirmed_matrix_id: "cmv-1",
        current_confirmed_revision: 1,
        current_fee_rule_version_id: "fee_rules_v2026_06_03",
        saved_draft_edit_id: "fed-1",
        payload: null,
      },
      confirmedFee: createConfirmedFeeLatest({
        status: "current",
        pricingDraftEditId: "fed-1",
      }),
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    let completeAutosave: (() => void) | null = null;
    const autosave = new Promise<Record<string, unknown>>((resolve) => {
      completeAutosave = () => resolve(currentPricingDraftResponse());
    });
    apiMocks.saveFeeEvaluationPricingDraft.mockReturnValue(autosave);

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    await screen.findByRole("table", { name: "Testing Prices preview rows" });
    await waitForFeeEvaluationPageReady();
    expect(screen.queryByText("Confirmed")).toBeNull();
    fireEvent.change(screen.getByLabelText("Unit Price for Visual Examination"), {
      target: { value: "12" },
    });
    expect(screen.queryByText("Unconfirmed local changes")).toBeNull();
    await waitFor(
      () => expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1),
      { timeout: 2_000 }
    );
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
      "disabled",
      true
    );
    await act(async () => {
      completeAutosave?.();
      await autosave;
    });
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
        "disabled",
        false
      )
    );
  });

  it("does not confirm when autosave succeeds without a pricing draft id", async () => {
    arrangeSuccessfulContext();
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.saveFeeEvaluationPricingDraft.mockResolvedValue({
      status: "current_v2",
      current_confirmed_matrix_id: "cmv-1",
      current_confirmed_revision: 1,
      current_fee_rule_version_id: "fee_rules_v2026_06_03",
      saved_draft_edit_id: null,
      saved_generation: 1,
      saved_source_context_fingerprint: "context-1",
      saved_payload_fingerprint: "payload-1",
      saved_updated_at: "2026-06-14T09:00:00+00:00",
      saved_validation_token: "token-1",
      payload: null,
    });

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    await waitForFeeEvaluationPageReady();
    vi.useFakeTimers();
    fireEvent.change(screen.getByLabelText("Unit Price for Visual Examination"), {
      target: { value: "12" },
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(800);
    });

    expect(
      screen.getAllByText(
        "Save returned no pricing draft id. Retry before updating."
      )
    ).toHaveLength(1);
    expect(
      (screen.getByRole("button", { name: "Confirm" }) as HTMLButtonElement)
        .disabled
    ).toBe(false);
    expect(apiMocks.confirmFeeVersion).not.toHaveBeenCalled();
  });

  it("returns to Workbench without deleting the current pricing draft when unchanged", async () => {
    arrangeSuccessfulContext({
      pricingDraft: currentPricingDraftResponse({
        payload: promotedPricingDraftPayload(),
      }),
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    const onBackToWorkbench = vi.fn();

    render(
      <FeeEvaluationReviewExportPage
        projectId="P1"
        onBackToWorkbench={onBackToWorkbench}
      />
    );

    await screen.findByRole("table", { name: "Testing Prices preview rows" });
    expect(screen.queryByText("Loaded saved pricing draft.")).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: "Back" }));

    expect(apiMocks.discardFeeEvaluationPricingDraft).not.toHaveBeenCalled();
    expect(apiMocks.saveFeeEvaluationPricingDraft).not.toHaveBeenCalled();
    expect(onBackToWorkbench).toHaveBeenCalledTimes(1);
  });

  it("keeps closed projects read-only while allowing a Fee Form draft preview", async () => {
    arrangeSuccessfulContext({
      pricingDraft: currentPricingDraftResponse(),
      lifecycle: lifecycleResponse({
        lifecycle_state: "closed",
        closure_type: "completed",
        status: "closed",
        readonly: true,
        allowed_actions: [],
      }),
    });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraft());
    apiMocks.generateConfirmedMatrixFeeFileDownload.mockResolvedValue({
      blob: new Blob(["xlsx"], {
        type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      }),
      fileName: "Fee-P1.xlsx",
    });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    vi.stubGlobal("URL", {
      createObjectURL: vi.fn(() => "blob:fee-file"),
      revokeObjectURL: vi.fn(),
    });

    render(
      <FeeEvaluationReviewExportPage
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    expect(await screen.findByText("Project closed: Completed")).toBeTruthy();
    expect(
      screen
        .getAllByLabelText("Unit Price for Visual Examination")
        .every((input) => (input as HTMLInputElement).disabled)
    ).toBe(true);
    const updateButton = screen.getByRole("button", { name: "Confirm" });
    expect(updateButton).toHaveProperty("disabled", true);
    fireEvent.click(updateButton);
    const feeForm = screen.getByRole("button", { name: FEE_FORM_ACTION_NAME });
    expect((feeForm as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(feeForm);
    expect(apiMocks.confirmFeeVersion).not.toHaveBeenCalled();
    expect(apiMocks.saveFeeEvaluationPricingDraft).not.toHaveBeenCalled();
    const previewDialog = await screen.findByRole("alertdialog", {
      name: "Download Fee Form draft preview?",
    });
    fireEvent.click(
      within(previewDialog).getByRole("button", { name: "Download draft preview" })
    );
    await waitFor(() =>
      expect(apiMocks.generateConfirmedMatrixFeeFileDownload).toHaveBeenCalledWith(
        "P1",
        expect.any(Object)
      )
    );
  });

  it("retains the latest pricing edit on immediate Back without restoring the baseline", async () => {
    arrangeSuccessfulContext({pricingDraft: currentPricingDraftResponse({
      status:"current_v2", payload:promotedPricingDraftPayload({notes:"original price note"})
    })});
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.saveFeeEvaluationPricingDraft.mockResolvedValueOnce(currentPricingDraftResponse({
      status:"current_v2", payload:promotedPricingDraftPayload({notes:"new price note"})
    }));
    const back = vi.fn();
    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={back} />);
    await screen.findByDisplayValue("original price note");
    fireEvent.change(screen.getByLabelText("Notes for Visual Examination"), {target:{value:"new price note"}});
    fireEvent.click(screen.getByRole("button", {name:"Back"}));
    expect(back).not.toHaveBeenCalled();
    await waitFor(() => expect(back).toHaveBeenCalledOnce(), {timeout:2000});
    expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledOnce();
    expect(apiMocks.discardFeeEvaluationPricingDraft).not.toHaveBeenCalled();
  });

  it("restores the entry baseline before leaving when autosave already saved edits", async () => {
    const baseline = promotedPricingDraftPayload({ notes: "baseline note", unit_price: "10", testing_fee: "10" });
    const dirty = promotedPricingDraftPayload({ notes: "dirty note", unit_price: "10", testing_fee: "10" });
    arrangeSuccessfulContext({
      pricingDraft: currentPricingDraftResponse({ status: "current_v2", saved_generation: 1, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-1", saved_validation_token: "token-1", payload: baseline }),
    });
    apiMocks.getFeeEvaluationPricingDraft
      .mockResolvedValueOnce(currentPricingDraftResponse({ status: "current_v2", saved_generation: 1, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-1", saved_validation_token: "token-1", payload: baseline }))
      .mockResolvedValueOnce(currentPricingDraftResponse({ status: "current_v2", saved_generation: 2, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-2", saved_validation_token: "token-2", payload: dirty }))
      .mockResolvedValueOnce(currentPricingDraftResponse({ status: "current_v2", saved_generation: 3, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-3", saved_validation_token: "token-3", payload: baseline }));
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.saveFeeEvaluationPricingDraft
      .mockResolvedValueOnce(currentPricingDraftResponse({ status: "current_v2", saved_generation: 2, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-2", saved_validation_token: "token-2", payload: dirty }))
      .mockResolvedValueOnce(currentPricingDraftResponse({ status: "current_v2", saved_generation: 3, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-3", saved_validation_token: "token-3", payload: baseline }));
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const onBackToWorkbench = vi.fn();

    render(
      <FeeEvaluationReviewExportPage
        projectId="P1"
        onBackToWorkbench={onBackToWorkbench}
      />
    );

    expect(await screen.findByDisplayValue("baseline note")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Notes for Visual Examination"), {
      target: { value: "dirty note" },
    });
    await waitFor(() => expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1), { timeout: 1600 });

    fireEvent.click(screen.getByRole("button", { name: "Discard edits" }));
    await waitFor(() => expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(2));

    const restorePayload = apiMocks.saveFeeEvaluationPricingDraft.mock.calls[1]?.[1];
    expect(restorePayload).toMatchObject({
      expected_confirmed_matrix_id: "cmv-1",
      expected_confirmed_revision: 1,
      expected_fee_rule_version_id: "fee_rules_v2026_06_03",
      expected_pricing_draft_edit_id: "fed-1",
      expected_generation: 2,
      expected_payload_fingerprint: "payload-2",
    });
    expect(restorePayload.rows[0]).toMatchObject({
      notes: "baseline note",
      unit_price: "10",
      testing_fee: "10",
    });
    expect(apiMocks.discardFeeEvaluationPricingDraft).not.toHaveBeenCalled();
    expect(onBackToWorkbench).toHaveBeenCalledTimes(1);
  });

  it("stays on Fee Evaluation when baseline restore fails", async () => {
    const baseline = promotedPricingDraftPayload();
    const dirty = promotedPricingDraftPayload({ unit_price: "12", testing_fee: "12" });
    arrangeSuccessfulContext({
      pricingDraft: currentPricingDraftResponse({ status: "current_v2", saved_generation: 1, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-1", saved_validation_token: "token-1", payload: baseline }),
    });
    apiMocks.getFeeEvaluationPricingDraft
      .mockResolvedValueOnce(currentPricingDraftResponse({ status: "current_v2", saved_generation: 1, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-1", saved_validation_token: "token-1", payload: baseline }))
      .mockResolvedValueOnce(currentPricingDraftResponse({ status: "current_v2", saved_generation: 2, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-2", saved_validation_token: "token-2", payload: dirty }));
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.saveFeeEvaluationPricingDraft
      .mockResolvedValueOnce(currentPricingDraftResponse({ status: "current_v2", saved_generation: 2, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-2", saved_validation_token: "token-2", payload: dirty }))
      .mockRejectedValueOnce(new Error("Unable to restore Fee Evaluation pricing before leaving."));
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const onBackToWorkbench = vi.fn();

    render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBackToWorkbench} />
    );

    await screen.findByRole("table", { name: "Testing Prices preview rows" });
    await waitFor(() => {
      expect(apiMocks.getFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1);
    });
    fireEvent.change(screen.getByLabelText("Unit Price for Visual Examination"), {
      target: { value: "12" },
    });
    await waitFor(() => expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1), { timeout: 1600 });
    fireEvent.click(screen.getByRole("button", { name: "Discard edits" }));

    await waitFor(() => {
      expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(2);
    });
    expect(apiMocks.discardFeeEvaluationPricingDraft).not.toHaveBeenCalled();
    expect(onBackToWorkbench).not.toHaveBeenCalled();
    expect(
      await screen.findAllByText(
        "Unable to restore Fee Evaluation pricing before leaving."
      )
    ).toHaveLength(1);
  });

  it("stays on Fee Evaluation when in-flight autosave cannot be confirmed safe", async () => {
    arrangeSuccessfulContext({ pricingDraft: currentPricingDraftResponse() });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.saveFeeEvaluationPricingDraft.mockReturnValue(new Promise(() => undefined));
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const abortSpy = vi.spyOn(AbortController.prototype, "abort");
    const onBackToWorkbench = vi.fn();

    render(
      <FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBackToWorkbench} />
    );

    await screen.findByRole("table", { name: "Testing Prices preview rows" });
    vi.useFakeTimers();
    fireEvent.change(screen.getByLabelText("Unit Price for Visual Examination"), {
      target: { value: "12" },
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(800);
    });
    expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Discard edits" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500);
    });
    vi.useRealTimers();

    expect(abortSpy).not.toHaveBeenCalled();
    expect(apiMocks.discardFeeEvaluationPricingDraft).not.toHaveBeenCalled();
    expect(onBackToWorkbench).not.toHaveBeenCalled();
    expect(
      await screen.findAllByText(
        "Fee Evaluation is still saving. Wait a moment and retry Discard edits."
      )
    ).toHaveLength(1);
  });

  it("stays on Fee Evaluation when the Matrix or fee context changed before restore", async () => {
    const baseline = promotedPricingDraftPayload();
    const dirty = promotedPricingDraftPayload({ unit_price: "12", testing_fee: "12" });
    arrangeSuccessfulContext({ pricingDraft: currentPricingDraftResponse({ status: "current_v2", saved_generation: 1, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-1", saved_validation_token: "token-1", payload: baseline }) });
    apiMocks.getFeeEvaluationPricingDraft
      .mockResolvedValueOnce(currentPricingDraftResponse({ status: "current_v2", saved_generation: 1, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-1", saved_validation_token: "token-1", payload: baseline }))
      .mockResolvedValueOnce(currentPricingDraftResponse({ status: "current_v2", current_confirmed_matrix_id: "cmv-2", current_confirmed_revision: 2, saved_generation: 2, saved_source_context_fingerprint: "context-2", saved_payload_fingerprint: "payload-2", saved_validation_token: "token-2", payload: dirty }));
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraftWithEditableSingleLine());
    apiMocks.saveFeeEvaluationPricingDraft.mockResolvedValue(currentPricingDraftResponse({ status: "current_v2", saved_generation: 2, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-2", saved_validation_token: "token-2", payload: dirty }));
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const onBackToWorkbench = vi.fn();

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={onBackToWorkbench} />);

    await screen.findByRole("table", { name: "Testing Prices preview rows" });
    await waitFor(() => expect(apiMocks.getFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText("Unit Price for Visual Examination"), {
      target: { value: "12" },
    });
    await waitFor(() => expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1), { timeout: 1600 });
    fireEvent.click(screen.getByRole("button", { name: "Discard edits" }));

    await waitFor(() => expect(apiMocks.getFeeEvaluationPricingDraft).toHaveBeenCalledTimes(2));
    expect(apiMocks.saveFeeEvaluationPricingDraft).toHaveBeenCalledTimes(1);
    expect(apiMocks.discardFeeEvaluationPricingDraft).not.toHaveBeenCalled();
    expect(onBackToWorkbench).not.toHaveBeenCalled();
    expect(await screen.findByText("Fee Evaluation pricing changed. Refresh before leaving.")).toBeTruthy();
  });

  it("keeps the Fee file action enabled when the project folder path is missing", async () => {
    arrangeSuccessfulContext({ folderPath: null, pricingDraft: currentPricingDraftResponse({ status: "current_v2", saved_generation: 1, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-1", saved_validation_token: "token-1" }) });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraft());

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    const exportButton = await screen.findByRole("button", { name: FEE_FORM_ACTION_NAME });
    await waitFor(() => expect((exportButton as HTMLButtonElement).disabled).toBe(false));
    expect(
      screen.queryByText("Create the project folder before generating the workbook.")
    ).toBeNull();
  });

  it("downloads the generated Fee file through the direct download endpoint", async () => {
    arrangeSuccessfulContext({ folderPath: null, pricingDraft: currentPricingDraftResponse({ status: "current_v2", saved_generation: 1, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-1", saved_validation_token: "token-1" }) });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraft());
    apiMocks.generateConfirmedMatrixFeeFileDownload.mockResolvedValue({
      blob: new Blob(["xlsx"], {
        type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      }),
      fileName: "Fee-P1.xlsx",
    });
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);
    vi.stubGlobal("URL", {
      createObjectURL: vi.fn(() => "blob:fee-file"),
      revokeObjectURL: vi.fn(),
    });

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    const feeForm = await screen.findByRole("button", { name: FEE_FORM_ACTION_NAME });
    await waitFor(() => expect((feeForm as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(feeForm);
    const previewDialog = await screen.findByRole("alertdialog", {
      name: "Download Fee Form draft preview?",
    });
    fireEvent.click(
      within(previewDialog).getByRole("button", { name: "Download draft preview" })
    );

    await waitFor(() => {
      expect(apiMocks.generateConfirmedMatrixFeeFileDownload).toHaveBeenCalledWith(
        "P1",
        expect.any(Object)
      );
    });
    expect(clickSpy).toHaveBeenCalledTimes(1);
    expect(
      await screen.findByText("DL-2026-001 Fee Form draft.xlsx downloaded.")
    ).toBeTruthy();
  });

  it("shows timeout cleanup guidance from structured API detail", async () => {
    arrangeSuccessfulContext({ pricingDraft: currentPricingDraftResponse({ status: "current_v2", saved_generation: 1, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-1", saved_validation_token: "token-1" }) });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraft());
    apiMocks.generateConfirmedMatrixFeeFileDownload.mockRejectedValue(
      new ApiRequestError("Fee Evaluation export timed out after 90 seconds.", 503, {
        message: "Fee Evaluation export timed out after 90 seconds.",
        elapsed_seconds: 90,
        manual_cleanup_warning: "Close the Excel instance opened by ConnLab if it remains.",
      })
    );

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    const feeForm = await screen.findByRole("button", { name: FEE_FORM_ACTION_NAME });
    await waitFor(() => expect((feeForm as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(feeForm);
    const previewDialog = await screen.findByRole("alertdialog", {
      name: "Download Fee Form draft preview?",
    });
    fireEvent.click(
      within(previewDialog).getByRole("button", { name: "Download draft preview" })
    );

    expect(
      await screen.findByText("Fee Evaluation export timed out after 90 seconds.")
    ).toBeTruthy();
    expect(screen.getByText("Close the Excel instance opened by ConnLab if it remains.")).toBeTruthy();
  });

  it("shows the template-missing download error instead of a Matrix blocker", async () => {
    arrangeSuccessfulContext({ pricingDraft: currentPricingDraftResponse({ status: "current_v2", saved_generation: 1, saved_source_context_fingerprint: "context-1", saved_payload_fingerprint: "payload-1", saved_validation_token: "token-1" }) });
    apiMocks.fetchConfirmedMatrixFeeDraft.mockResolvedValue(createDraft());
    apiMocks.generateConfirmedMatrixFeeFileDownload.mockRejectedValue(
      new ApiRequestError(
        "Template does not exist: D:\\Source\\Template\\Testing Fee Evaluation-Even.optimized-v1.xls",
        404,
        "Template does not exist: D:\\Source\\Template\\Testing Fee Evaluation-Even.optimized-v1.xls"
      )
    );

    render(<FeeEvaluationReviewExportPage projectId="P1" onBackToWorkbench={vi.fn()} />);

    const feeForm = await screen.findByRole("button", { name: FEE_FORM_ACTION_NAME });
    await waitFor(() => expect((feeForm as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(feeForm);
    const previewDialog = await screen.findByRole("alertdialog", {
      name: "Download Fee Form draft preview?",
    });
    fireEvent.click(
      within(previewDialog).getByRole("button", { name: "Download draft preview" })
    );

    expect(
      await screen.findByText(
        "Template does not exist: D:\\Source\\Template\\Testing Fee Evaluation-Even.optimized-v1.xls"
      )
    ).toBeTruthy();
    expect(
      screen.queryByText("Confirm Matrix authority before generating the Fee file.")
    ).toBeNull();
  });
});

async function waitForFeeEvaluationPageReady(): Promise<void> {
  await screen.findByText(
    "DL-2026-001 Coolpower HDF 3.40mm pin Qualification Testing"
  );
  await waitFor(() => {
    const disabledReason = screen
      .getByRole("button", { name: "Confirm" })
      .getAttribute("title");
    expect(disabledReason?.startsWith("Waiting for") ?? false).toBe(false);
  });
}

function arrangeSuccessfulContext(
  input: {
    folderPath?: string | null;
    pricingDraft?: Record<string, unknown>;
    confirmedFee?: Record<string, unknown>;
    lifecycle?: Record<string, unknown>;
  } = {}
): void {
  apiMocks.getProject.mockResolvedValue({
    project_id: "P1",
    project_no: "CP-001",
    product_name: "CoolPower HDF",
    sample_description: "Coolpower HDF 3.40mm pin",
    test_item: "Qualification Testing",
    requestor: "Lab User",
    status: "folder_created",
  });
  apiMocks.listProjectLtrs.mockResolvedValue([{ ltr_number: "DL-2026-001" }]);
  apiMocks.getProjectLifecycle.mockResolvedValue(
    input.lifecycle ?? lifecycleResponse()
  );
  apiMocks.getFeeEvaluationPricingDraft.mockResolvedValue(
    input.pricingDraft ?? {
      status: "missing",
      current_confirmed_matrix_id: "cmv-1",
      current_confirmed_revision: 1,
      current_fee_rule_version_id: "fee_rules_v2026_06_03",
      saved_draft_edit_id: null,
      payload: null,
    }
  );
  apiMocks.saveFeeEvaluationPricingDraft.mockResolvedValue(currentPricingDraftResponse());
  apiMocks.getConfirmedFeeLatest.mockResolvedValue(
    input.confirmedFee ?? createConfirmedFeeLatest({ status: "missing" })
  );
  apiMocks.previewFeeFormPublication.mockResolvedValue({
    mode: "download",
    status: "ready",
    authority_status: "unconfirmed",
    existing_file: false,
    existing_modified_at: null,
    blockers: [],
    preview_token: "draft-preview",
  });
}

function lifecycleResponse(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    project_id: "P1",
    lifecycle_state: "active",
    closure_type: null,
    status: "folder_created",
    previous_project_status: null,
    stopped_at: null,
    closed_at: null,
    updated_at: "2026-06-27T09:00:00Z",
    allowed_actions: ["stop"],
    readonly: false,
    warnings: [],
    ...overrides,
  };
}

function currentPricingDraftResponse(
  overrides: Record<string, unknown> = {}
): Record<string, unknown> {
  return {
    status: "current",
    current_confirmed_matrix_id: "cmv-1",
    current_confirmed_revision: 1,
    current_fee_rule_version_id: "fee_rules_v2026_06_03",
    saved_confirmed_matrix_id: "cmv-1",
    saved_confirmed_revision: 1,
    saved_fee_rule_version_id: "fee_rules_v2026_06_03",
    saved_draft_edit_id: "fed-1",
    saved_updated_at: "2026-06-14T09:00:00+00:00",
    payload: null,
    ...overrides,
  };
}

function promotedPricingDraftPayload(
  rowOverrides: Record<string, unknown> = {}
): Record<string, unknown> {
  return {
    rows: [
      {
        source_line_id: "cmv-1:g1:row-1:1:0",
        confirmed_group_id: "cmg-1",
        confirmed_row_id: "row-1",
        step_token: "1",
        step_index: 0,
        spend_time: "1",
        unit_price: "10",
        unit_type: "sample",
        units: "1",
        base_fee: "0",
        discount: "0%",
        testing_fee: "10",
        notes: "",
        ...rowOverrides,
      },
    ],
    manual_rows: [],
    summary: {
      condition_confirmation_spend_time: "0",
      external_cost: "0",
      external_cost_note: "",
      lab_manpower_hourly_rate: "200",
    },
  };
}

function currentAuthorityPricingDraftPayload(): FeeEvaluationEditedFileExportRequest {
  return {
    rows: [
      {
        source_line_id: "cmv-1:g1:row-1:1:0",
        confirmed_group_id: "cmg-1",
        confirmed_row_id: "row-1",
        step_token: "1",
        step_index: 0,
        spend_time: "0",
        unit_price: "10",
        unit_type: "per photo",
        units: "1",
        base_fee: "0",
        discount: "0%",
        testing_fee: "10",
        notes: "",
      },
    ],
    manual_rows: [
      {
        row_kind: "sample_preparation",
        confirmed_group_id: "cmg-1",
        group_key: "g1",
        group_label: "Group 1",
        spend_time: "0.5",
        unit_price: "50",
        unit_type: "per sample",
        units: "5",
        base_fee: "0",
        discount: "100%",
        testing_fee: "0",
        notes: "",
      },
      {
        row_kind: "report_preparation",
        confirmed_group_id: "",
        group_key: "",
        group_label: "",
        spend_time: "4",
        unit_price: "600",
        unit_type: "per report",
        units: "1",
        base_fee: "0",
        discount: "100%",
        testing_fee: "0",
        notes: "",
      },
    ],
    summary: {
      condition_confirmation_spend_time: "0",
      external_cost: "0",
      external_cost_note: "",
      lab_manpower_hourly_rate: "200",
    },
  };
}

function createConfirmedFeeLatest(input: {
  status: "missing" | "current" | "stale";
  pricingDraftEditId?: string;
  testingFeeTotal?: string;
}): Record<string, unknown> {
  return {
    status: input.status,
    current_confirmed_matrix_id: "cmv-1",
    current_confirmed_revision: 1,
    current_fee_rule_version_id: "fee_rules_v2026_06_03",
    confirmed_fee:
      input.status === "missing"
        ? null
        : {
            confirmed_fee_id: "cfv-1",
            project_id: "P1",
            confirmed_fee_revision: 1,
            confirmed_matrix_id: "cmv-1",
            confirmed_revision: 1,
            fee_rule_version_id: "fee_rules_v2026_06_03",
            pricing_draft_edit_id: input.pricingDraftEditId ?? "fed-1",
            pricing_effective_from: null,
            confirmed_by: "Lab User",
            confirmed_at: "2026-06-10T09:00:00+00:00",
            confirmation_note: null,
            summary: {
              testing_fee_total: input.testingFeeTotal ?? "100.00",
              working_hours: "0.0",
              lab_manpower_cost: "0",
              external_cost: "0",
              grand_cost: input.testingFeeTotal ?? "100.00",
            },
          },
  };
}

function createDraft(): FeeEvaluationDraft {
  return {
    header: {
      project_id: "P1",
      confirmed_matrix_id: "cmv-1",
      confirmed_revision: 1,
      pricing_rule_version_id: "fee_rules_v2026_06_03",
      pricing_source_file_name: "Testing Fee Evaluation-Even.xls",
      pricing_source_hash: "sha256:abc",
      pricing_effective_from: "2026-06-03",
      generated_at: "2026-06-04T10:00:00+08:00",
    },
    draft_status: "needs_review",
    total_fee: null,
    review_required_count: 2,
    warnings: [],
    groups: [
      {
        group_key: "g1",
        group_label: "Group 1",
        sample_quantity_expression: "5",
        manual_line_items: [createSamplePreparationLine()],
        line_items: [
          createLine({
            line_id: "fixture",
            status: "calculated",
            review_required: false,
            test_item: "Fixture setup",
            matched_rule_name: "Fixture setup",
            matched_rule_id: "fee_rule_fixture",
            calculation_strategy: "fixed_per_group",
            unit_label: "group",
            unit_price: "100.00",
            testing_fee: "100.00",
          }),
          createLine({
            line_id: "cmv-1:g1:row-1",
            status: "review_required",
            review_required: true,
            review_reason: "Photo count is not available from Matrix authority.",
            test_item: "Visual Examination",
            matched_rule_name: "Visual Examination",
            matched_rule_id: "fee_rule_visual_exam",
            calculation_strategy: "per_photo",
            unit_label: "photo",
            unit_price: "10.00",
            step_tokens: ["2", "3"],
            testing_fee: null,
          }),
          createLine({
            line_id: "unknown",
            status: "no_rule_match",
            review_required: true,
            review_reason: "No deterministic fee rule matched this Matrix row.",
            test_item: "Unknown specialized test",
            matched_rule_name: null,
            matched_rule_id: null,
            calculation_strategy: null,
            unit_label: "manual",
            unit_price: null,
            testing_fee: null,
          }),
        ],
      },
    ],
    manual_line_items: [createReportPreparationLine()],
  };
}

function createDraftWithTwoGroups() {
  const draft = createDraft();
  return {
    ...draft,
    groups: [
      draft.groups[0],
      {
        group_key: "g2",
        group_label: "Group 2",
        sample_quantity_expression: "3",
        manual_line_items: [
          createSamplePreparationLine({
            line_id: "sample-preparation:g2",
            group_key: "g2",
            group_label: "Group 2",
            confirmed_group_id: "cmg-2",
            units: "3",
          }),
        ],
        line_items: [
          createLine({
            line_id: "g2-calculated",
            group_key: "g2",
            group_label: "Group 2",
            confirmed_group_id: "cmg-2",
            confirmed_row_id: "row-2",
            test_item: "Group 2 calculated",
            testing_fee: "25.00",
            unit_price: "25.00",
            units: "1",
          }),
        ],
      },
    ],
  };
}

function createDraftWithTwoCalculatedGroups() {
  return {
    ...createDraft(),
    groups: [
      {
        group_key: "g1",
        group_label: "Group 1",
        sample_quantity_expression: "5",
        manual_line_items: [createSamplePreparationLine()],
        line_items: [
          createLine({
            line_id: "g1-calculated",
            test_item: "Group 1 calculated",
            unit_price: "100.00",
            units: "1",
            base_fee: "0.00",
            discount_percent: "0",
            testing_fee: "100.00",
          }),
        ],
      },
      {
        group_key: "g2",
        group_label: "Group 2",
        sample_quantity_expression: "3",
        manual_line_items: [
          createSamplePreparationLine({
            line_id: "sample-preparation:g2",
            group_key: "g2",
            group_label: "Group 2",
            confirmed_group_id: "cmg-2",
            units: "3",
          }),
        ],
        line_items: [
          createLine({
            line_id: "g2-calculated",
            group_key: "g2",
            group_label: "Group 2",
            confirmed_group_id: "cmg-2",
            confirmed_row_id: "row-2",
            test_item: "Group 2 calculated",
            unit_price: "25.00",
            units: "1",
            base_fee: "0.00",
            discount_percent: "0",
            testing_fee: "25.00",
          }),
        ],
      },
    ],
  };
}

function createDraftWithEditableSingleLine() {
  return {
    ...createDraft(),
    groups: [
      {
        group_key: "g1",
        group_label: "Group 1",
        sample_quantity_expression: "5",
        manual_line_items: [createSamplePreparationLine()],
        line_items: [
          createLine({
            line_id: "cmv-1:g1:row-1",
            status: "review_required",
            review_required: true,
            review_reason: "Photo count is not available from Matrix authority.",
            test_item: "Visual Examination",
            matched_rule_name: "Visual Examination",
            matched_rule_id: "fee_rule_visual_exam",
            calculation_strategy: "per_photo",
            unit_label: "photo",
            unit_price: "10.00",
            units: null,
            base_fee: null,
            discount_percent: null,
            testing_fee: null,
          }),
        ],
      },
    ],
  };
}

function createDraftWithResolvedSingleLine() {
  return {
    ...createDraft(),
    groups: [
      {
        group_key: "g1",
        group_label: "Group 1",
        sample_quantity_expression: "5",
        manual_line_items: [createSamplePreparationLine()],
        line_items: [
          createLine({
            line_id: "cmv-1:g1:row-1",
            test_item: "Visual Examination",
            matched_rule_name: "Visual Examination",
            matched_rule_id: "fee_rule_visual_exam",
            calculation_strategy: "per_photo",
            spend_time: "0",
            unit_label: "photo",
            unit_price: "10.00",
            units: "1",
            base_fee: "0",
            discount_percent: "0",
            testing_fee: "10",
          }),
        ],
      },
    ],
  };
}

function createDraftWithIncompleteReportPreparation() {
  return {
    ...createDraftWithEditableSingleLine(),
    manual_line_items: [
      createReportPreparationLine({
        unit_price: "",
        unit_label: "",
        calculation_strategy: "",
        units: "",
        base_fee: "",
        discount_percent: "",
        testing_fee: "",
      }),
    ],
  };
}

function createSamplePreparationLine(
  overrides: Partial<FeeEvaluationLineItem> = {}
): FeeEvaluationLineItem {
  return createLine({
    line_id: "sample-preparation:g1",
    confirmed_row_id: "",
    source_row_id: null,
    row_order: 0,
    test_item: "Sample preparation",
    step_tokens: [],
    spend_time: "0.5",
    matched_rule_id: "fee_rule_sample_preparation",
    matched_rule_name: "Sample preparation",
    match_reason: "backend_manual_default",
    calculation_strategy: "per_sample",
    unit_label: "sample",
    unit_price: "50",
    units: "5",
    base_fee: "0",
    discount_percent: "100",
    testing_fee: "0",
    field_metadata: [
      {
        field: "unit_price",
        state: "auto_filled",
        source: "Sample preparation",
        message: null,
      },
    ],
    ...overrides,
  });
}

function createReportPreparationLine(
  overrides: Partial<FeeEvaluationLineItem> = {}
): FeeEvaluationLineItem {
  return createLine({
    line_id: "manual-report-preparation",
    group_key: "",
    group_label: "",
    confirmed_group_id: "",
    sample_quantity_expression: "",
    confirmed_row_id: "",
    source_row_id: null,
    row_order: 0,
    test_item: "Report preparation",
    step_tokens: [],
    spend_time: "4",
    matched_rule_id: "fee_rule_report_preparation",
    matched_rule_name: "Report preparation",
    match_reason: "backend_manual_default",
    calculation_strategy: "fixed_per_group",
    unit_label: "report",
    unit_price: "600",
    units: "1",
    base_fee: "0",
    discount_percent: "100",
    testing_fee: "0",
    field_metadata: [
      {
        field: "unit_price",
        state: "auto_filled",
        source: "Report preparation",
        message: null,
      },
    ],
    ...overrides,
  });
}

function createLine(overrides: Partial<FeeEvaluationLineItem>): FeeEvaluationLineItem {
  return {
    ...baseLine(),
    ...overrides,
  };
}

function baseLine(): FeeEvaluationLineItem {
  return {
    line_id: "line",
    status: "calculated" as const,
    review_required: false,
    review_reason: null,
    confirmed_matrix_id: "cmv-1",
    confirmed_revision: 1,
    group_key: "g1",
    group_label: "Group 1",
    confirmed_group_id: "cmg-1",
    sample_quantity_expression: "5",
    confirmed_row_id: "row-1",
    source_row_id: "source-row-1",
    row_order: 1,
    test_item: "Fixture setup",
    section: "6.1",
    method: "Fixture",
    condition: "",
    requirement: "",
    step_tokens: ["1"],
    matched_rule_id: "fee_rule_fixture",
    matched_rule_version_id: "fee_rules_v2026_06_03",
    matched_rule_name: "Fixture setup",
    match_reason: "exact",
    calculation_strategy: "fixed_per_group",
    spend_time: "",
    unit_label: "group",
    unit_price: "100.00",
    units: "1",
    base_fee: "0.00",
    discount_percent: "0",
    testing_fee: "100.00",
    warnings: [],
  };
}
