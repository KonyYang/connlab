import { previewIntakeMaterials, saveIntakeMaterials } from "../api/intakeMaterials";
vi.mock("../api/intakeMaterials", () => ({previewIntakeMaterials: vi.fn(),saveIntakeMaterials:vi.fn(),openMaterialsFolder:vi.fn()}));
import { useState } from "react";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  ApiRequestError,
  completeNewProject,
  createManualIntake,
  createTemporaryProject,
  ensureNewProjectApplicationDraft,
  getIntakeCaseReview,
  getIntakePackageDetail,
  getIntakePrecheckLookupOptions,
  getNewProjectCompletionOptions,
  selectIntakeApplicationForm,
  uploadEmailPackageApplicationForm,
  validateIntakeAssetApplicationForm,
  updateIntakeCaseReviewFields,
  previewSpecifiedLtrWorkbookAuthority,
  type IntakeCaseReview,
  type IntakeCaseReviewItem,
  type IntakePackageImport,
  type LocalLtrDuplicateConflictDetail
} from "../api/client";
import {
  EMPTY_INTAKE_SESSION,
  type IntakeSessionState
} from "../features/intake/intakeSession";
import { IntakeInboxPage } from "./IntakeInboxPage";
let currentProfile = { profile: null as { display_name: string } | null, loaded: true, busy: false, error: null as string | null };
vi.mock('../currentUser', () => ({ useCurrentProfile: () => currentProfile, bootstrapCurrentProfile: () => Promise.resolve() }));

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return {
    ...actual,
    completeNewProject: vi.fn(),
    createManualIntake: vi.fn(),
    createTemporaryProject: vi.fn(),
    ensureNewProjectApplicationDraft: vi.fn(),
    getIntakeCaseReview: vi.fn(),
    getIntakePackageDetail: vi.fn(),
    getIntakePrecheckLookupOptions: vi.fn(),
    getNewProjectCompletionOptions: vi.fn(),
    selectIntakeApplicationForm: vi.fn(),
    uploadEmailPackageApplicationForm: vi.fn(),
    validateIntakeAssetApplicationForm: vi.fn(),
    previewSpecifiedLtrWorkbookAuthority: vi.fn(),
    updateIntakeCaseReviewFields: vi.fn()
  };
});

describe("IntakeInboxPage local LTR duplicate cancel recovery", () => {
  const locationAssign = vi.fn();

  beforeEach(() => {
    currentProfile = { profile: null, loaded: true, busy: false, error: null };
    vi.clearAllMocks();
    vi.mocked(createTemporaryProject).mockResolvedValue({ project_id: 'temporary-current', display_project_id: 'TMP-CURRENT', display_project_id_kind: 'temporary', has_registered_ltr: false, status: 'draft', next_route: '/projects/temporary-current' });
    locationAssign.mockReset();
    vi.stubGlobal("location", {
      ...window.location,
      assign: locationAssign
    });
    vi.mocked(getIntakePrecheckLookupOptions).mockResolvedValue({
      business_unit: [],
      manufacturing_site: [],
      results_format: [],
      test_type: [],
      sample_status: [],
      project_type: [],
      post_testing_disposition: []
    });
    vi.mocked(getNewProjectCompletionOptions).mockResolvedValue({
      location_options: [],
      test_type_in_sheet_options: ["Qualification"],
      default_project_leader: "Lab User"
    });
    vi.mocked(getIntakeCaseReview).mockResolvedValue(reviewWithCase);
    vi.mocked(updateIntakeCaseReviewFields).mockImplementation(async (_caseId, request) => ({ ...activeCase, project_setup: request.project_setup }));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("opens the existing application editor for a manual request without an attachment", async () => {
    const manualPackage = {
      ...testMail([]),
      package_id: "manual-1",
      source_type: "manual",
      source_original_name: "manual_intake.json",
      subject: "Manual intake draft",
      source_stored: true,
      case_count: 1,
      candidate_assets: [],
      cases: []
    };
    vi.mocked(createManualIntake).mockResolvedValue({
      package_id: manualPackage.package_id,
      case_id: "case-1",
      draft_id: "draft-1",
      package_status: "ready_for_review",
      selected_form_asset_id: null,
      missing_required_fields: ["product_name", "requester"],
      next_action: "complete_required_manual_fields"
    });
    vi.mocked(getIntakePackageDetail).mockResolvedValue(manualPackage);
    vi.mocked(getIntakeCaseReview).mockResolvedValue({
      ...reviewWithCase,
      cases: [{ ...activeCase, selected_form_asset_id: null, selected_asset_name: null }]
    });

    render(<Harness initialSession={EMPTY_INTAKE_SESSION} />);
    await userEvent.click(screen.getByRole("button", { name: "Fill in application manually" }));

    expect(await screen.findByText("Application information")).toBeTruthy();
    expect(screen.getByText("Manual application")).toBeTruthy();
    expect(createManualIntake).toHaveBeenCalledWith({});
    expect(selectIntakeApplicationForm).not.toHaveBeenCalled();
  });

  it("imports the first recognized request in mail order and displays its revision warning separately", async () => {
    const mail = testMail(["specification.docx", "Z first request.docx", "A later request.docx", "Another request.DOC"]);
    vi.mocked(validateIntakeAssetApplicationForm).mockImplementation(async id => eligibility(id !== "doc-0"));
    vi.mocked(selectIntakeApplicationForm).mockImplementation(async (_packageId, id) => {
      if (id !== "doc-1") throw new Error("Wrong attachment selected");
      return { package_id: mail.package_id, selected_form_asset_id: id, case_id: "case-1",
        draft_id: "draft-1", package_status: "reviewed", next_action: "review" };
    });
    vi.mocked(getIntakePackageDetail).mockResolvedValue({ ...mail, assets: [...mail.assets].reverse(), source_stored: true,
      case_count: 1, candidate_assets: [], cases: [] });
    const warning = "Application form revision G differs from the E-3718 template revision H.";
    vi.mocked(getIntakeCaseReview).mockResolvedValue({ ...reviewWithCase, cases: [{ ...activeCase,
      selected_form_asset_id: "doc-1", selected_asset_name: "Z first request.docx",
      precheck_issues: [{ field_key: "revision", level: "warning", message: warning }] }] });
    render(<Harness initialSession={{ ...EMPTY_INTAKE_SESSION, packageImport: mail }} />);
    await screen.findByText("Application information");
    expect(await screen.findByText(warning)).toBeTruthy();
    expect(vi.mocked(validateIntakeAssetApplicationForm).mock.calls.map(([id]) => id)).toEqual(["doc-0", "doc-1"]);
    expect(selectIntakeApplicationForm).toHaveBeenCalledTimes(1);
    expect(screen.queryByText(/not recognized|no .*request .*found/i)).toBeNull();
    expect(screen.queryByText(/save .*as.*\.docx/i)).toBeNull();
    expect(screen.getByRole<HTMLButtonElement>("button", { name: /Apply LTR Number/ }).disabled).toBe(false);
    expect(within(screen.getByRole("list")).getAllByRole("button", {name: /DOC /}).map(button => button.textContent))
      .toEqual(["DOCspecification.docx", "DOCZ first request.docx", "DOCA later request.docx", "DOCAnother request.DOC"]);
  });

  it("shows one actionable notice after all Word attachments fail recognition", async () => {
    const mail = testMail(["A.docx", "B.docx"]);
    vi.mocked(validateIntakeAssetApplicationForm).mockResolvedValue(eligibility(false));
    render(<Harness initialSession={{ ...EMPTY_INTAKE_SESSION, packageImport: mail }} />);
    expect(await screen.findByText(/no .*laboratory testing request .*found/i)).toBeTruthy();
    expect(validateIntakeAssetApplicationForm).toHaveBeenCalledTimes(2);
    expect(selectIntakeApplicationForm).not.toHaveBeenCalled();
    expect(screen.queryByText(/CATEGORY/)).toBeNull();
    expect(screen.getByRole<HTMLButtonElement>("button", {name: "Save materials"}).disabled).toBe(false);
  });

  it("identifies unreadable attachments if no request matched and lets the user attach a readable form to the same email", async () => {
    const mail = testMail(["Spec.docx", "Damaged request.docx"]);
    const request = { ...mail.assets[1], asset_id: "supplement", original_name: "Completed.docx" };
    vi.mocked(validateIntakeAssetApplicationForm).mockImplementation(async id => ({
      ...eligibility(false), reason_code: id === "doc-1" ? "word_header_unreadable" : "header_cell_mismatch"
    }));
    vi.mocked(uploadEmailPackageApplicationForm).mockResolvedValue({ package_id: mail.package_id,
      selected_form_asset_id: request.asset_id, case_id: "case-1", draft_id: "draft-1", package_status: "reviewed", next_action: "review" });
    vi.mocked(getIntakePackageDetail).mockResolvedValue({ ...mail, source_stored: true,
      assets: [...mail.assets, request], case_count: 1, candidate_assets: [], cases: [] });
    vi.mocked(getIntakeCaseReview).mockResolvedValue({ ...reviewWithCase, cases: [{
      ...activeCase, selected_form_asset_id: request.asset_id, selected_asset_name: request.original_name
    }] });
    const user = userEvent.setup();
    render(<Harness initialSession={{ ...EMPTY_INTAKE_SESSION, packageImport: mail }} />);
    expect(await screen.findByText(/could not verify.*Damaged request\.docx/i)).toBeTruthy();
    const chooser = screen.getByLabelText<HTMLInputElement>("Completed request form");
    const click = vi.spyOn(chooser, "click");
    await user.click(screen.getByRole("button", {name: "Choose request form…"}));
    expect(click).toHaveBeenCalledOnce();
    const file = new File(["stand-in"], request.original_name);
    await user.upload(chooser, file);
    await screen.findByText("Application information");
    expect(uploadEmailPackageApplicationForm).toHaveBeenCalledWith(mail.package_id, file);
    expect(screen.queryByText(/could not verify/i)).toBeNull();
    expect(screen.queryByRole("button", {name: "Choose request form…"})).toBeNull();
    expect(screen.getByRole("button", {name: /DOC Spec\.docx/})).toBeTruthy();
  });

  it("keeps a selection conflict on the first matching request and preserves the duplicate choices", async () => {
    const mail = testMail(["A spec.docx", "B request.docx", "C request.docx"]);
    vi.mocked(validateIntakeAssetApplicationForm).mockImplementation(async id => eligibility(id !== "doc-0"));
    vi.mocked(selectIntakeApplicationForm).mockRejectedValue(new ApiRequestError("Duplicate", 409, {
      classification: "exact_existing_application_draft", existing_case_id: "old-case",
      incoming_application_form_name: "B request.docx", allowed_actions: ["open_existing", "replace_existing"]
    }));
    render(<Harness initialSession={{ ...EMPTY_INTAKE_SESSION, packageImport: mail }} />);
    expect(await screen.findByRole("button", {name: "Load existing"})).toBeTruthy();
    expect(screen.getByRole("button", {name: "Reinitialize"})).toBeTruthy();
    expect(selectIntakeApplicationForm).toHaveBeenCalledWith(mail.package_id, "doc-1");
    expect(vi.mocked(validateIntakeAssetApplicationForm).mock.calls.map(([id]) => id)).toEqual(["doc-0", "doc-1"]);
  });

  it("keeps an editable blank draft for email without a Word attachment", async () => {
    const mail = testMail([]);
    vi.mocked(ensureNewProjectApplicationDraft).mockResolvedValue({ package_id: mail.package_id,
      case_id: "case-1", draft_id: "blank", selected_form_asset_id: null, package_status: "reviewed", next_action: "review" });
    vi.mocked(getIntakeCaseReview).mockResolvedValue({ ...reviewWithCase, cases: [{
      ...activeCase, fields: [], selected_form_asset_id: null, selected_asset_name: null
    }] });
    render(<Harness initialSession={{ ...EMPTY_INTAKE_SESSION, packageImport: mail }} />);
    await screen.findByText(/no .*laboratory testing request .*found/i);
    expect(screen.getByText("Application information")).toBeTruthy();
    expect(screen.getByRole<HTMLButtonElement>("button", {name: "Save materials"}).disabled).toBe(false);
    expect(validateIntakeAssetApplicationForm).not.toHaveBeenCalled();
    expect(selectIntakeApplicationForm).not.toHaveBeenCalled();
  });

  it.each([["Old request.DOC"], ["Old request.DOC", "Specification.docx"]])(
    "names an unchecked legacy Word attachment and explains how to supply a readable copy (%s)",
    async (...names: string[]) => {
      const mail = testMail(names);
      vi.mocked(validateIntakeAssetApplicationForm).mockResolvedValue(eligibility(false));
      vi.mocked(ensureNewProjectApplicationDraft).mockResolvedValue({ package_id: mail.package_id,
        case_id: "case-1", draft_id: "blank", selected_form_asset_id: null, package_status: "reviewed", next_action: "review" });
      vi.mocked(getIntakeCaseReview).mockResolvedValue({ ...reviewWithCase, cases: [{
        ...activeCase, selected_form_asset_id: null, selected_asset_name: null, fields: []
      }] });
      render(<Harness initialSession={{ ...EMPTY_INTAKE_SESSION, packageImport: mail }} />);
      expect(await screen.findByText(/Old request\.DOC.*save .*as .*\.docx/i)).toBeTruthy();
      expect(screen.getByRole("button", {name: "Choose request form…"})).toBeTruthy();
      expect(validateIntakeAssetApplicationForm).not.toHaveBeenCalledWith("doc-0");
      expect(selectIntakeApplicationForm).not.toHaveBeenCalled();
    }
  );

  it("uses the same supplemental file for an explicit duplicate decision and allows cancelling first", async () => {
    const mail = testMail(["Spec.docx"]);
    const user = userEvent.setup();
    vi.mocked(validateIntakeAssetApplicationForm).mockResolvedValue(eligibility(false));
    const conflict = new ApiRequestError("Duplicate draft", 409, { classification: "exact_existing_application_draft",
      existing_case_id: "case-1", incoming_application_form_name: "Extra.docx", allowed_actions: ["open_existing", "replace_existing"] });
    vi.mocked(uploadEmailPackageApplicationForm).mockRejectedValueOnce(conflict).mockRejectedValueOnce(conflict)
      .mockResolvedValueOnce({ package_id: mail.package_id, selected_form_asset_id: "doc-supplement", case_id: "case-1",
        draft_id: "draft-1", package_status: "reviewed", next_action: "review" });
    vi.mocked(getIntakePackageDetail).mockResolvedValue({ ...mail, source_stored: true, case_count: 1, candidate_assets: [], cases: [] });
    render(<Harness initialSession={{ ...EMPTY_INTAKE_SESSION, packageImport: mail }} />);
    await screen.findByText(/no .*laboratory testing request .*found/i);
    const chooser = screen.getByLabelText<HTMLInputElement>("Completed request form");
    const file = new File(["test"], "Extra.docx");
    await user.upload(chooser, file);
    await user.click(await screen.findByRole("button", {name: "Cancel"}));
    expect(screen.queryByRole("button", {name: "Load existing"})).toBeNull();
    await user.upload(chooser, file);
    await user.click(await screen.findByRole("button", {name: "Load existing"}));
    await screen.findByText("Application information");
    expect(uploadEmailPackageApplicationForm).toHaveBeenLastCalledWith(mail.package_id, file, { action: "open_existing", caseId: "case-1" });
    expect(selectIntakeApplicationForm).not.toHaveBeenCalled();
  });

  it("distinguishes a service failure from an unrecognized attachment", async () => {
    const mail = testMail(["A.docx", "B.docx"]);
    vi.mocked(validateIntakeAssetApplicationForm).mockRejectedValue(new Error("Connection interrupted"));
    render(<Harness initialSession={{ ...EMPTY_INTAKE_SESSION, packageImport: mail }} />);
    expect(await screen.findByText(/A\.docx.*Connection interrupted/)).toBeTruthy();
    expect(screen.queryByText(/no .*laboratory testing request .*found/i)).toBeNull();
    expect(selectIntakeApplicationForm).not.toHaveBeenCalled();
  });

  it("does not select a stale request when a different draft is restored during inspection", async () => {
    const mail = testMail(["A.docx"]);
    let finish!: (result: ReturnType<typeof eligibility>) => void;
    vi.mocked(validateIntakeAssetApplicationForm).mockReturnValue(new Promise(resolve => { finish = resolve; }));
    const onSessionChange = vi.fn();
    const callbacks = { onSessionChange, onProjectCreated: vi.fn(), onExit: vi.fn() };
    const view = render(<IntakeInboxPage {...callbacks} session={{ ...EMPTY_INTAKE_SESSION, packageImport: mail }} />);
    await waitFor(() => expect(validateIntakeAssetApplicationForm).toHaveBeenCalledTimes(1));
    view.rerender(<IntakeInboxPage {...callbacks} session={loadedSession} />);
    await screen.findByText("Application information");
    await act(async () => finish(eligibility(true)));
    expect(selectIntakeApplicationForm).not.toHaveBeenCalled();
    expect(onSessionChange).not.toHaveBeenCalled();
  });

  it('saves materials without navigating away or discarding current form edits', async () => {
    HTMLDialogElement.prototype.showModal = function() { this.setAttribute('open', ''); };
    vi.mocked(previewIntakeMaterials).mockResolvedValue({root:'D:/Materials',folder_name:'Email subject',files:['request.msg','request.docx']});
    vi.mocked(saveIntakeMaterials).mockResolvedValue({path:'D:/Materials/Email subject',folder_name:'Email subject',files:['request.msg','request.docx']});
    const user = userEvent.setup();
    render(<Harness />);
    const phone = await screen.findByDisplayValue('123456');
    const quantity = screen.getByLabelText('Quantity row 1');
    await user.clear(phone); await user.type(phone, '999');
    await user.clear(quantity); await user.type(quantity, '7');
    await user.click(screen.getByRole('button', {name:'Save materials'}));
    const folder = await screen.findByLabelText('Folder name');
    await waitFor(() => expect(document.activeElement).toBe(folder));
    await user.click(screen.getByRole('button', {name:'Save', exact:true}));
    await screen.findByText('Saved to D:/Materials/Email subject');
    await user.click(screen.getByRole('button', {name:'Close', exact:true}));
    expect((phone as HTMLInputElement).value).toBe('999');
    expect((quantity as HTMLInputElement).value).toBe('7');
    expect(locationAssign).not.toHaveBeenCalled();
    expect(createTemporaryProject).not.toHaveBeenCalled();
    expect(completeNewProject).not.toHaveBeenCalled();
    expect(screen.queryByRole('button',{name:'Create Temporary Project'})).toBeNull();
  });

  it('uses the local profile for a new unassigned project and sends that leader to completion', async () => {
    currentProfile = { ...currentProfile, profile: { display_name: '张三' } };
    const project_setup = { ...activeCase.project_setup };
    delete project_setup.project_leader;
    vi.mocked(getIntakeCaseReview).mockResolvedValue({ ...reviewWithCase, cases: [{ ...activeCase, project_setup }] });
    vi.mocked(completeNewProject).mockRejectedValue(new Error('Captured completion request'));
    const user = userEvent.setup();
    render(<Harness />);
    const leader = await screen.findByLabelText(/Project Leader/);
    await waitFor(() => expect((leader as HTMLInputElement).value).toBe('张三'));
    await user.click(screen.getByRole('button', { name: /Apply LTR Number/ }));
    await waitFor(() => expect(completeNewProject).toHaveBeenCalledWith('case-1', expect.objectContaining({ project_leader: '张三' })));
  });

  it.each(['MPcao', ''])('preserves the stored leader %j including explicit blank across profile and options changes', async name => {
    currentProfile = { ...currentProfile, profile: { display_name: '张三' } };
    vi.mocked(getIntakeCaseReview).mockResolvedValue({ ...reviewWithCase,
      cases: [{ ...activeCase, project_setup: { ...activeCase.project_setup, project_leader: name } }] });
    const view = render(<Harness />);
    const leader = await screen.findByLabelText(/Project Leader/);
    await waitFor(() => expect((leader as HTMLInputElement).value).toBe(name));
    currentProfile = { ...currentProfile, profile: { display_name: '李四' } }; view.rerender(<Harness />);
    expect((leader as HTMLInputElement).value).toBe(name);
  });

  it('does not overwrite a manually cleared new leader when profile and options arrive late', async () => {
    currentProfile = { ...currentProfile, loaded: false };
    const project_setup = { ...activeCase.project_setup }; delete project_setup.project_leader;
    vi.mocked(getIntakeCaseReview).mockResolvedValue({ ...reviewWithCase, cases: [{ ...activeCase, project_setup }] });
    let finishOptions!: (value: Awaited<ReturnType<typeof getNewProjectCompletionOptions>>) => void;
    vi.mocked(getNewProjectCompletionOptions).mockReturnValue(new Promise(resolve => { finishOptions = resolve; }));
    const view = render(<Harness />);
    const user = userEvent.setup();
    const leader = await screen.findByLabelText(/Project Leader/);
    await user.type(leader, 'Manual'); await user.clear(leader);
    currentProfile = { ...currentProfile, loaded: true, profile: { display_name: 'Late profile' } };
    view.rerender(<Harness />);
    await act(async () => finishOptions({ location_options: [], test_type_in_sheet_options: [], default_project_leader: 'Late options' }));
    expect((leader as HTMLInputElement).value).toBe('');
    expect((screen.getByRole('button', { name: /Apply LTR Number/ }) as HTMLButtonElement).disabled).toBe(true);
    await waitFor(() => expect(updateIntakeCaseReviewFields).toHaveBeenCalledWith('case-1', expect.objectContaining({
      project_setup: expect.objectContaining({ project_leader: '' }),
    })));
  });

  it('fills only an unassigned new leader from late profile without resetting other inputs', async () => {
    currentProfile = { ...currentProfile, loaded: false };
    const project_setup = { ...activeCase.project_setup }; delete project_setup.project_leader;
    vi.mocked(getIntakeCaseReview).mockResolvedValue({ ...reviewWithCase, cases: [{ ...activeCase, project_setup }] });
    const view = render(<Harness />);
    const leader = await screen.findByLabelText(/Project Leader/);
    const testItem = screen.getByLabelText(/Sample Description/);
    await waitFor(() => {
      expect((testItem as HTMLInputElement).disabled).toBe(false);
      expect((testItem as HTMLInputElement).value).toBe('Connector sample');
    });
    const user = userEvent.setup(); await user.clear(testItem); await user.type(testItem, 'Manual sample');
    currentProfile = { ...currentProfile, loaded: true, profile: { display_name: 'Late profile' } }; view.rerender(<Harness />);
    await waitFor(() => expect((leader as HTMLInputElement).value).toBe('Late profile'));
    expect((testItem as HTMLInputElement).value).toBe('Manual sample');
    currentProfile = { ...currentProfile, profile: { display_name: 'Changed profile' } }; view.rerender(<Harness />);
    expect((leader as HTMLInputElement).value).toBe('Late profile');
  });

  it('does not fill a missing leader on an already confirmed or frozen project', async () => {
    currentProfile = { ...currentProfile, profile: { display_name: '张三' } };
    const project_setup = { ...activeCase.project_setup }; delete project_setup.project_leader;
    vi.mocked(getIntakeCaseReview).mockResolvedValue({ ...reviewWithCase,
      cases: [{ ...activeCase, project_setup, base_editing_frozen: true }] });
    render(<Harness />);
    const leader = await screen.findByLabelText(/Project Leader/);
    await waitFor(() => expect((leader as HTMLInputElement).value).toBe(''));
  });

  it('snapshots a changed profile only for the next imported case, not the existing draft', async () => {
    currentProfile = { ...currentProfile, profile: { display_name: 'First leader' } };
    const project_setup = { ...activeCase.project_setup }; delete project_setup.project_leader;
    vi.mocked(getIntakeCaseReview).mockResolvedValue({ ...reviewWithCase, cases: [{ ...activeCase, project_setup }] });
    const view = render(<Harness />);
    const user = userEvent.setup();
    await waitFor(() => expect((screen.getByLabelText(/Project Leader/) as HTMLInputElement).value).toBe('First leader'));
    currentProfile = { ...currentProfile, profile: { display_name: 'Next leader' } }; view.rerender(<Harness />);
    expect((screen.getByLabelText(/Project Leader/) as HTMLInputElement).value).toBe('First leader');
    vi.mocked(getIntakeCaseReview).mockResolvedValue({ ...reviewWithCase, cases: [{ ...activeCase, case_id: 'case-2', project_setup }] });
    await user.click(screen.getByRole('button', { name: 'Simulate review refresh without cases' }));
    await waitFor(() => expect((screen.getByLabelText(/Project Leader/) as HTMLInputElement).value).toBe('Next leader'));
  });

  it("shows the backend completion blocker beside Apply LTR and prevents repeat submission", async () => {
    const user = userEvent.setup();
    vi.mocked(completeNewProject).mockRejectedValueOnce(
      new Error("LTR workbook path is not configured.")
    );

    render(<Harness />);

    const applyButton = await screen.findByRole("button", { name: /Apply LTR Number/ });
    await waitFor(() => {
      expect((applyButton as HTMLButtonElement).disabled).toBe(false);
    });

    await user.click(applyButton);

    const blocker = await screen.findByRole("alert");
    expect(blocker.textContent).toBe("LTR workbook path is not configured.");
    expect((applyButton as HTMLButtonElement).disabled).toBe(true);
    await user.click(applyButton);
    expect(completeNewProject).toHaveBeenCalledTimes(1);
  });

  it("restores the imported case and apply readiness when local duplicate cancel closes the conflict", async () => {
    const user = userEvent.setup();
    vi.mocked(completeNewProject).mockRejectedValueOnce(
      new ApiRequestError("Local LTR duplicate", 409, duplicateConflict)
    );

    render(<Harness />);

    const applyButton = await screen.findByRole("button", { name: /Apply LTR Number/ });
    await waitFor(() => {
      expect((applyButton as HTMLButtonElement).disabled).toBe(false);
    });

    await user.click(applyButton);

    expect(await screen.findByRole("alertdialog")).toBeTruthy();
    expect(
      screen.getByText("DL-2026-05-777 Existing sample assembly Qualification")
    ).toBeTruthy();

    vi.mocked(getIntakeCaseReview).mockResolvedValueOnce(reviewWithoutCases);
    await user.click(screen.getByRole("button", { name: "Simulate review refresh without cases" }));

    await waitFor(() => {
      expect((screen.getByRole("button", { name: /Apply LTR Number/ }) as HTMLButtonElement).disabled)
        .toBe(true);
    });

    await user.click(screen.getByRole("button", { name: "Cancel" }));

    await waitFor(() => {
      expect(screen.queryByRole("alertdialog")).toBeNull();
    });
    const restoredApplyButton = await screen.findByRole("button", { name: /Apply LTR Number/ });
    expect((restoredApplyButton as HTMLButtonElement).disabled).toBe(false);
    expect(screen.getAllByDisplayValue("Connector sample").length).toBeGreaterThan(0);
    expect(vi.mocked(completeNewProject)).toHaveBeenCalledTimes(1);
  });

  it("opens the existing project without clearing the current intake session", async () => {
    const user = userEvent.setup();
    const onSessionChange = vi.fn();
    vi.mocked(completeNewProject).mockRejectedValueOnce(
      new ApiRequestError("Local LTR duplicate", 409, duplicateConflict)
    );

    render(<Harness onSessionChangeSpy={onSessionChange} />);

    const applyButton = await screen.findByRole("button", { name: /Apply LTR Number/ });
    await waitFor(() => {
      expect((applyButton as HTMLButtonElement).disabled).toBe(false);
    });

    await user.click(applyButton);
    await screen.findByRole("alertdialog");

    vi.mocked(getIntakeCaseReview).mockResolvedValueOnce(reviewWithoutCases);
    await user.click(screen.getByRole("button", { name: "Simulate review refresh without cases" }));

    await waitFor(() => {
      expect((screen.getByRole("button", { name: /Apply LTR Number/ }) as HTMLButtonElement).disabled)
        .toBe(true);
    });

    await user.click(screen.getByRole("button", { name: "Open existing project" }));

    expect(locationAssign).toHaveBeenCalledWith("/projects/project-old");
    expect(onSessionChange).not.toHaveBeenCalledWith(EMPTY_INTAKE_SESSION);
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect((await screen.findByRole("button", { name: /Apply LTR Number/ }) as HTMLButtonElement).disabled)
      .toBe(false);
    expect(screen.getAllByDisplayValue("Connector sample").length).toBeGreaterThan(0);
  });

  it("previews the workbook row before completing a full specified LTR", async () => {
    const user = userEvent.setup();
    vi.mocked(getIntakeCaseReview).mockResolvedValue(reviewWithSpecifiedCase);
    vi.mocked(previewSpecifiedLtrWorkbookAuthority).mockResolvedValue(workbookPreviewFound);
    vi.mocked(completeNewProject).mockResolvedValue({
      project_id: "project-new",
      project_status: "ltr_registered",
      ltr_number: "DL-2026-05-011",
      workbook_path: "D:/PublicProject/LTR.xlsx",
      workbook_sheet_name: "2026",
      workbook_row_number: 12,
      workbook_backup_path: "D:/PublicProject/backups/LTR.xlsx"
    });

    render(<Harness />);

    const applyButton = await screen.findByRole("button", { name: /Apply LTR Number/ });
    await waitFor(() => {
      expect((applyButton as HTMLButtonElement).disabled).toBe(false);
    });

    await user.click(applyButton);

    await waitFor(() => {
      expect(previewSpecifiedLtrWorkbookAuthority).toHaveBeenCalledWith("case-1", {
        specified_ltr_number: "DL-2026-05-011",
        plan_date: expect.any(String),
        test_item: "Qualification",
        sample_description: "Connector sample",
        test_type_in_sheet: "Qualification",
        project_leader: "Lab User"
      });
    });
    expect(completeNewProject).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("dialog", { name: "DL-2026-05-011" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(dialog.closest(".specified-ltr-preview-modal")).toBeTruthy();
    expect(screen.getAllByText("PwrBlade Ultra Pro")).toHaveLength(2);
    await waitFor(() => {
      expect(document.activeElement).toBe(screen.getByRole("button", { name: "Replace row and use this LTR number" }));
    });
    expect((screen.getByRole("button", { name: /Apply LTR Number/ }) as HTMLButtonElement).disabled)
      .toBe(true);

    await user.click(screen.getByRole("button", { name: "Replace row and use this LTR number" }));

    await waitFor(() => {
      expect(completeNewProject).toHaveBeenCalledWith(
        "case-1",
        expect.objectContaining({
          ltr_mode: "specified",
          specified_ltr_number: "DL-2026-05-011",
          specified_ltr_workbook_preview_ack: workbookPreviewFound.preview_ack
        })
      );
    });
    expect(completeNewProject).toHaveBeenCalledWith(
      "case-1",
      expect.objectContaining({
        plan_date: vi.mocked(previewSpecifiedLtrWorkbookAuthority).mock.calls[0][1].plan_date
      })
    );
  });

  it("compares workbook values in one aligned table with each English field label shown once", async () => {
    const user = userEvent.setup();
    const blankFee = { field_name: "test_fee", label: "Test Fee", value: null, is_blank: true };
    vi.mocked(getIntakeCaseReview).mockResolvedValue(reviewWithSpecifiedCase);
    vi.mocked(previewSpecifiedLtrWorkbookAuthority).mockResolvedValue({
      ...workbookPreviewFound,
      row_values: [...workbookPreviewFound.row_values, blankFee],
      proposed_row_values: [
        workbookPreviewFound.proposed_row_values[0],
        {
          field_name: "description_pn",
          label: "Description P/N",
          value: "Coolpower HD3.5mm",
          is_blank: false
        },
        blankFee
      ]
    });

    render(<Harness />);
    const applyButton = await screen.findByRole("button", { name: /Apply LTR Number/ });
    await waitFor(() => expect((applyButton as HTMLButtonElement).disabled).toBe(false));
    await user.click(applyButton);

    const comparison = await screen.findByRole("table", { name: "LTR workbook row comparison" });
    expect(within(comparison).getAllByRole("columnheader").map((header) => header.textContent)).toEqual([
      "Field",
      "Existing row — will be replaced",
      "Proposed replacement row"
    ]);
    expect(within(comparison).getAllByText("Description P/N")).toHaveLength(1);
    const changedRow = within(comparison).getByRole("row", { name: /Description P\/N/ });
    expect(within(changedRow).getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
      "PwrBlade Ultra Pro",
      "Coolpower HD3.5mm"
    ]);
    expect(within(comparison).queryByText("Changed")).toBeNull();
    expect(within(comparison).getByRole("row", { name: /Project Type/ }).textContent)
      .not.toContain("Changed");
    expect(within(within(comparison).getByRole("row", { name: /Test Fee/ }))
      .getAllByRole("cell").map((cell) => cell.textContent))
      .toEqual(["Blank", "Blank"]);
  });

  it("compares a missing associated LTR with its base and appends only after confirmation", async () => {
    const user = userEvent.setup();
    vi.mocked(getIntakeCaseReview).mockResolvedValue(reviewWithAssociatedSpecifiedCase);
    vi.mocked(previewSpecifiedLtrWorkbookAuthority).mockResolvedValue(workbookPreviewAssociatedCandidate);
    vi.mocked(completeNewProject).mockResolvedValue({
      project_id: "project-new",
      project_status: "ltr_registered",
      ltr_number: "DL-2026-05-011A"
    });

    render(<Harness />);
    const applyButton = await screen.findByRole("button", { name: /Apply LTR Number/ });
    await waitFor(() => expect((applyButton as HTMLButtonElement).disabled).toBe(false));
    await user.click(applyButton);

    expect(await screen.findByRole("dialog", { name: "DL-2026-05-011A" })).toBeTruthy();
    const comparison = screen.getByRole("table", { name: "LTR workbook row comparison" });
    expect(within(comparison).getByRole("columnheader", { name: "Existing base — DL-2026-05-011" }))
      .toBeTruthy();
    expect(within(comparison).getByRole("columnheader", { name: "Proposed new associated row" }))
      .toBeTruthy();
    expect(within(within(comparison).getByRole("row", { name: /LTR Number/ }))
      .getAllByRole("cell").map((cell) => cell.textContent))
      .toEqual(["DL-2026-05-011", "Not in preview"]);
    expect(within(within(comparison).getByRole("row", { name: /Description P\/N/ }))
      .getAllByRole("cell").map((cell) => cell.textContent))
      .toEqual(["Not in preview", "Connector sample"]);

    await user.click(screen.getByRole("button", { name: "Create associated LTR number" }));
    await waitFor(() => expect(completeNewProject).toHaveBeenCalledWith(
      "case-1",
      expect.objectContaining({
        specified_ltr_number: "DL-2026-05-011A",
        specified_ltr_workbook_preview_ack: workbookPreviewAssociatedCandidate.preview_ack
      })
    ));
  });

  it("blocks completion when the specified LTR is missing from the workbook", async () => {
    const user = userEvent.setup();
    vi.mocked(getIntakeCaseReview).mockResolvedValue(reviewWithSpecifiedCase);
    vi.mocked(previewSpecifiedLtrWorkbookAuthority).mockResolvedValue(workbookPreviewNotFound);

    render(<Harness />);

    const applyButton = await screen.findByRole("button", { name: /Apply LTR Number/ });
    await waitFor(() => {
      expect((applyButton as HTMLButtonElement).disabled).toBe(false);
    });

    await user.click(applyButton);

    const alertDialog = await screen.findByRole("alertdialog", { name: "DL-2026-05-011" });
    expect(alertDialog.getAttribute("aria-modal")).toBe("true");
    expect(alertDialog.closest(".specified-ltr-preview-modal")).toBeTruthy();
    expect(await screen.findByText("LTR workbook 中不存在该编号")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Replace row and use this LTR number" })).toBeNull();
    await waitFor(() => {
      expect(document.activeElement).toBe(screen.getByRole("button", { name: "Close" }));
    });
    expect(completeNewProject).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Close" }));

    await waitFor(() => {
      expect(screen.queryByText("LTR workbook 中不存在该编号")).toBeNull();
    });
    expect((await screen.findByRole("button", { name: /Apply LTR Number/ }) as HTMLButtonElement).disabled)
      .toBe(false);
  });

  it("closes the specified LTR workbook modal with Escape without completing", async () => {
    const user = userEvent.setup();
    vi.mocked(getIntakeCaseReview).mockResolvedValue(reviewWithSpecifiedCase);
    vi.mocked(previewSpecifiedLtrWorkbookAuthority).mockResolvedValue(workbookPreviewFound);

    render(<Harness />);

    const applyButton = await screen.findByRole("button", { name: /Apply LTR Number/ });
    await waitFor(() => {
      expect((applyButton as HTMLButtonElement).disabled).toBe(false);
    });

    await user.click(applyButton);

    const dialog = await screen.findByRole("dialog", { name: "DL-2026-05-011" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");

    await user.keyboard("{Escape}");

    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: "DL-2026-05-011" })).toBeNull();
    });
    expect(completeNewProject).not.toHaveBeenCalled();
    expect((await screen.findByRole("button", { name: /Apply LTR Number/ }) as HTMLButtonElement).disabled)
      .toBe(false);
  });

  it("hands off to local duplicate conflict after workbook preview confirmation", async () => {
    const user = userEvent.setup();
    vi.mocked(getIntakeCaseReview).mockResolvedValue(reviewWithSpecifiedCase);
    vi.mocked(previewSpecifiedLtrWorkbookAuthority).mockResolvedValue(workbookPreviewFound);
    vi.mocked(completeNewProject)
      .mockRejectedValueOnce(new ApiRequestError("Local LTR duplicate", 409, duplicateConflict))
      .mockResolvedValueOnce({
        project_id: "project-new",
        project_status: "ltr_registered",
        ltr_number: "DL-2026-05-011"
      });

    render(<Harness />);

    const applyButton = await screen.findByRole("button", { name: /Apply LTR Number/ });
    await waitFor(() => {
      expect((applyButton as HTMLButtonElement).disabled).toBe(false);
    });

    await user.click(applyButton);
    await screen.findByText("DL-2026-05-011");
    await user.click(screen.getByRole("button", { name: "Replace row and use this LTR number" }));

    expect(await screen.findByRole("alertdialog")).toBeTruthy();
    expect(screen.queryByText("DL-2026-05-011")).toBeNull();
    expect(screen.getByText("DL-2026-05-777 Existing sample assembly Qualification"))
      .toBeTruthy();

    const replaceButton = screen.getByRole("button", { name: "Replace local owner" });
    expect(replaceButton).toHaveProperty("disabled", true);

    await user.type(screen.getByLabelText("Confirmation note"), "Confirmed by lab coordinator");
    expect(replaceButton).toHaveProperty("disabled", false);
    await user.click(replaceButton);

    await waitFor(() => {
      expect(completeNewProject).toHaveBeenCalledTimes(2);
    });
    expect(completeNewProject).toHaveBeenLastCalledWith(
      "case-1",
      expect.objectContaining({
        specified_ltr_workbook_preview_ack: workbookPreviewFound.preview_ack,
        duplicate_resolution: {
          action: "replace_local_association",
          token: "token-1",
          acknowledged: true,
          reason: "Confirmed by lab coordinator"
        }
      })
    );
  });
});

function Harness({
  onSessionChangeSpy,
  initialSession = loadedSession
}: {
  onSessionChangeSpy?: (session: IntakeSessionState) => void;
  initialSession?: IntakeSessionState;
}) {
  const [session, setSession] = useState<IntakeSessionState>(initialSession);
  const handleSessionChange = (nextSession: IntakeSessionState) => {
    onSessionChangeSpy?.(nextSession);
    setSession(nextSession);
  };
  return (
    <>
      <button
        type="button"
        onClick={() =>
          setSession((current) => ({
            ...current,
            selectedPrecheckCaseId: "missing-case"
          }))
        }
      >
        Simulate review refresh without cases
      </button>
      <IntakeInboxPage
        session={session}
        onExit={vi.fn()}
        onProjectCreated={vi.fn()}
        onSessionChange={handleSessionChange}
      />
    </>
  );
}

function testMail(names: string[]): IntakePackageImport {
  return { ...packageImport, source_type: "outlook_msg", assets: names.map((name, index) => ({
    ...packageImport.assets[0], asset_id: "doc-" + index, original_name: name,
    extension: name.slice(name.lastIndexOf("."))
  })) };
}

function eligibility(eligible: boolean) {
  return { eligible, expected_text: "Laboratory Testing Request", reason_code: eligible ? "ok" : "header_cell_mismatch",
    message: eligible ? "Ready" : 'Header cell (1,2): "CATEGORY"' };
}

const packageImport: IntakePackageImport = {
  package_id: "package-1",
  source_type: "msg",
  package_status: "reviewed",
  source_original_name: "request.msg",
  subject: "Connector qualification",
  sender_name: "Lab Requester",
  sender_email: "requester@example.test",
  received_at: "2026-07-03T01:00:00Z",
  asset_count: 1,
  candidate_count: 1,
  next_action: "review",
  assets: [
    {
      asset_id: "asset-1",
      original_name: "request.docx",
      extension: ".docx",
      mime_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      size_bytes: 128,
      asset_role: "application_form",
      candidate_score: 1
    }
  ]
};

const loadedSession: IntakeSessionState = {
  packageImport,
  selectedAssetId: "asset-1",
  selectedWordAssetId: "asset-1",
  selectedPrecheckCaseId: "case-1",
  sourceMode: "msg",
  directWordName: null
};

const activeCase: IntakeCaseReviewItem = {
  case_id: "case-1",
  status: "ready",
  selected_form_asset_id: "asset-1",
  selected_asset_name: "request.docx",
  confirmed_project_id: null,
  operator_notes: null,
  missing_required_fields: [],
  confirm_allowed: true,
  fields: [
    field("requester", "Requested By", "Bob"),
    field("phone", "Phone #", "123456"),
    field("request_date", "Date", "2026-07-03"),
    field("email", "Email", "bob@example.test"),
    field("business_unit", "Business Unit", "BU"),
    field("manufacturing_site", "Mfg. Site", "DG"),
    field("results_format", "Results Format", "Report"),
    field("requested_completion_date", "Requested Completion Date", "2026-07-30"),
    field("test_type", "Test Type", "Qualification"),
    field("sample_status", "Test Sample Status", "New"),
    field("project_type", "Project Type", "Qualification"),
    field("post_testing_disposition", "Post-Testing Sample Disposition", "Return"),
    field("send_copies_recipients", "Send copies of test results/reports to", "Bob"),
    field("confidential", "Confidential", "No"),
    field("subcontract", "Subcontract", "No")
  ],
  sample_rows: [
    {
      product_name: "Connector sample",
      part_number: "PN-1",
      lot_or_traceability: "LOT-1",
      material: "Copper",
      plating: "Tin",
      lubricant: "",
      housing_material: "Plastic",
      quantity: "5"
    }
  ],
  requested_testing_rows: [
    {
      test_to_be_performed: "Qualification testing",
      applicable_specification: "EIA-364"
    }
  ],
  project_setup: {
    ltr_mode: "auto",
    test_item: "Qualification",
    sample_description: "Connector sample",
    test_type_in_sheet: "Qualification",
    project_leader: "Lab User",
    lab_performing_tests: "Dongguan"
  },
  precheck_issues: []
};

const reviewWithCase: IntakeCaseReview = {
  package_id: "package-1",
  source_type: "msg",
  package_status: "reviewed",
  source_original_name: "request.msg",
  subject: "Connector qualification",
  sender_name: "Lab Requester",
  sender_email: "requester@example.test",
  cases: [activeCase]
};

const reviewWithSpecifiedCase: IntakeCaseReview = {
  ...reviewWithCase,
  cases: [
    {
      ...activeCase,
      project_setup: {
        ...activeCase.project_setup,
        ltr_mode: "specified",
        specified_ltr_number: "DL-2026-05-011"
      }
    }
  ]
};

const reviewWithAssociatedSpecifiedCase: IntakeCaseReview = {
  ...reviewWithSpecifiedCase,
  cases: [
    {
      ...reviewWithSpecifiedCase.cases[0],
      project_setup: {
        ...reviewWithSpecifiedCase.cases[0].project_setup,
        specified_ltr_number: "DL-2026-05-011A"
      }
    }
  ]
};

const reviewWithoutCases: IntakeCaseReview = {
  ...reviewWithCase,
  cases: []
};

const duplicateConflict: LocalLtrDuplicateConflictDetail = {
  code: "LOCAL_LTR_DUPLICATE",
  message: "This LTR number already has a local ConnLab owner.",
  ltr_number: "DL-2026-05-777",
  existing: {
    ltr_id: "ltr-old",
    project_id: "project-old",
    display_project_id: "DL-2026-05-777",
    project_name: "Existing project",
    product_name: "Existing Connector",
    sample_description: "Existing sample assembly",
    test_item: "Qualification",
    requester: "Alice",
    registered_on: "2026-05-07",
    project_status: "ltr_registered",
    lifecycle_state: "active",
    has_local_folder: true,
    has_matrix: false,
    has_outputs: false
  },
  current: {
    case_id: "case-1",
    project_id: "project-new",
    project_name: "Current project",
    requester: "Bob"
  },
  resolution: {
    token: "token-1",
    expires_at: "2026-07-03T12:00:00Z",
    allowed_actions: ["open_existing", "cancel", "replace_local_association"],
    requires_second_confirmation: true
  }
};

const workbookPreviewFound = {
  status: "found" as const,
  ltr_number: "DL-2026-05-011",
  message: "LTR workbook row found.",
  workbook_path: "D:/PublicProject/LTR.xlsx",
  sheet_name: "2026",
  row_number: 12,
  row_values: [
    {
      field_name: "project_type",
      label: "Project Type",
      value: "Qualification",
      is_blank: false
    },
    {
      field_name: "description_pn",
      label: "Description P/N",
      value: "PwrBlade Ultra Pro",
      is_blank: false
    }
  ],
  proposed_row_values: [
    {
      field_name: "project_type",
      label: "Project Type",
      value: "Qualification",
      is_blank: false
    },
    {
      field_name: "description_pn",
      label: "Description P/N",
      value: "PwrBlade Ultra Pro",
      is_blank: false
    }
  ],
  preview_ack: {
    acknowledged: true,
    ltr_number: "DL-2026-05-011",
    sheet_name: "2026",
    row_number: 12,
    preview_token: "preview-token",
    row_fingerprint: "row-fingerprint",
    action: "replace_existing" as const,
    proposed_fingerprint: "proposed-fingerprint"
  },
  blockers: [],
  warnings: []
};

const workbookPreviewNotFound = {
  status: "not_found" as const,
  ltr_number: "DL-2026-05-011",
  message: "LTR workbook 中不存在该编号",
  workbook_path: "D:/PublicProject/LTR.xlsx",
  sheet_name: "2026",
  row_number: null,
  row_values: [],
  proposed_row_values: [],
  preview_ack: null,
  blockers: [],
  warnings: []
};

const workbookPreviewAssociatedCandidate = {
  status: "associated_candidate" as const,
  ltr_number: "DL-2026-05-011A",
  message: "将基于 DL-2026-05-011 信息新增独立关联编号行；不会改写主编号。",
  workbook_path: "D:/PublicProject/LTR.xlsx",
  sheet_name: "2026",
  row_number: 12,
  related_ltr_number: "DL-2026-05-011",
  row_values: [
    {
      field_name: "ltr_number",
      label: "LTR Number",
      value: "DL-2026-05-011",
      is_blank: false
    }
  ],
  proposed_row_values: [
    {
      field_name: "description_pn",
      label: "Description P/N",
      value: "Connector sample",
      is_blank: false
    }
  ],
  preview_ack: {
    acknowledged: true,
    ltr_number: "DL-2026-05-011A",
    sheet_name: "2026",
    row_number: 12,
    preview_token: "append-preview-token",
    row_fingerprint: "base-row-fingerprint",
    action: "append_associated" as const,
    base_ltr_number: "DL-2026-05-011",
    base_sheet_name: "2026",
    base_row_number: 12,
    base_fingerprint: "base-row-fingerprint",
    proposed_fingerprint: "associated-proposed-fingerprint"
  },
  blockers: [],
  warnings: []
};

function field(key: string, label: string, value: string) {
  return {
    key,
    label,
    value,
    required: true,
    missing: false
  };
}
