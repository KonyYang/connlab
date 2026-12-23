import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  ProjectBasicInformationResponse,
  ProjectLifecycleResponse,
} from "../../api/client";
import { AppShell } from "../../components/layout/AppShell";
import { ProjectBasicInformationWorkspace } from "./ProjectBasicInformationWorkspace";

const api = vi.hoisted(() => ({
  getProject: vi.fn(),
  getProjectBasicInformation: vi.fn(),
  getProjectLifecycle: vi.fn(),
  getNewProjectCompletionOptions: vi.fn(),
  isProjectLifecycleReadonlyErrorDetail: vi.fn((detail: unknown) => {
    return (
      Boolean(detail) &&
      typeof detail === "object" &&
      (detail as { code?: unknown }).code === "project_lifecycle_readonly"
    );
  }),
  listProjectLtrs: vi.fn(),
  saveProjectBasicInformationDraft: vi.fn(),
  confirmProjectBasicInformation: vi.fn(),
}));

vi.mock("../../api/client", () => api);

describe("ProjectBasicInformationWorkspace", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getProject.mockResolvedValue(project());
    api.getProjectLifecycle.mockResolvedValue(lifecycleResponse());
    api.getNewProjectCompletionOptions.mockResolvedValue(completionOptions());
    api.listProjectLtrs.mockResolvedValue([{ ltr_number: "DL-2026-05-011" }]);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("keeps a legacy pair in row one and confirms added and deleted requirement rows", async () => {
    const first = {
      tests_to_be_performed: "Measure contact resistance; verify stability\nKeep the specified fixture.",
      applicable_specifications: "EIA-364-23; customer drawing",
    };
    const second = {
      tests_to_be_performed: "Thermal cycling",
      applicable_specifications: "EIA-364-32",
    };
    const rows = [first, second];
    const original = response(first, "confirmed");
    const paired = response({
      tests_to_be_performed: [first.tests_to_be_performed, second.tests_to_be_performed].join("\n"),
      applicable_specifications: [first.applicable_specifications, second.applicable_specifications].join("\n"),
    }, "confirmed");
    paired.draft.test_requirement_rows = rows;
    paired.latest_confirmed!.test_requirement_rows = rows;
    const single = response(first, "confirmed");
    single.draft.test_requirement_rows = [first];
    single.latest_confirmed!.test_requirement_rows = [first];

    api.getProjectBasicInformation.mockResolvedValueOnce(original).mockResolvedValueOnce(paired);
    api.saveProjectBasicInformationDraft.mockResolvedValue(original);
    api.confirmProjectBasicInformation.mockResolvedValueOnce(paired).mockResolvedValueOnce(single);
    const user = userEvent.setup();
    const view = render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
    expect(await screen.findByLabelText("Tests to be Performed")).toHaveProperty("value", first.tests_to_be_performed);
    expect(screen.getByLabelText("Applicable Specifications")).toHaveProperty("value", first.applicable_specifications);
    expect(screen.queryByRole("table", {name: "Test requirements"})).toBeNull();

    await user.click(screen.getByRole("button", {name: "Add test requirement"}));
    expect(screen.getByLabelText("Applicable Specifications, row 1")).toHaveProperty("value", first.applicable_specifications);
    const secondTest = screen.getByLabelText("Tests to be Performed, row 2");
    expect(document.activeElement).toBe(secondTest);
    fireEvent.change(secondTest, {target: {value: second.tests_to_be_performed}});
    fireEvent.change(screen.getByLabelText("Applicable Specifications, row 2"), {
      target: {value: second.applicable_specifications},
    });
    await waitFor(() => expect(api.saveProjectBasicInformationDraft).toHaveBeenLastCalledWith(
      "P1", expect.objectContaining(paired.draft.values), rows,
    ));
    await user.click(screen.getByRole("button", {name: "Confirm"}));
    await waitFor(() => expect(api.confirmProjectBasicInformation).toHaveBeenLastCalledWith(
      "P1", expect.objectContaining(paired.draft.values), expect.any(String), rows,
    ));
    view.unmount();

    render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
    expect(await screen.findByLabelText("Tests to be Performed, row 2")).toHaveProperty("value", second.tests_to_be_performed);
    expect(screen.getByLabelText("Applicable Specifications, row 2")).toHaveProperty("value", second.applicable_specifications);
    await user.click(screen.getByRole("button", {name: "Remove test requirement, row 2"}));
    expect(screen.queryByRole("table", {name: "Test requirements"})).toBeNull();
    expect(screen.getByLabelText("Tests to be Performed")).toHaveProperty("value", first.tests_to_be_performed);
    expect(screen.getByLabelText("Applicable Specifications")).toHaveProperty("value", first.applicable_specifications);
    await user.click(screen.getByRole("button", {name: "Confirm"}));
    await waitFor(() => expect(api.confirmProjectBasicInformation).toHaveBeenLastCalledWith(
      "P1", expect.objectContaining(first), expect.any(String), [first],
    ));
  });

  it("focuses the changed field and shows its confirmed and current source values without saving", async () => {
    const record = response({ results_format: "" }, "confirmed");
    api.getProjectBasicInformation.mockResolvedValue({
      ...record, status: "needs_review", changed_source_fields: ["results_format", "requested_by"],
      field_suggestions: { ...record.field_suggestions, results_format: {
        field_key: "results_format", source: "application_form", source_value: "Formal Report (Internal)", needs_review: true,
      } },
    });
    const user = userEvent.setup();
    render(<ProjectBasicInformationWorkspace projectId="P1" reviewField="results_format" onBackToWorkbench={vi.fn()} />);
    const format = await screen.findByRole("combobox", { name: "Results Format" });
    expect(document.activeElement).toBe(format);
    const values = format.getAttribute("aria-describedby");
    expect(document.getElementById(values!)?.textContent).toContain("ConfirmedNot provided");
    expect(document.getElementById(values!)?.textContent).toContain("Current sourceFormal Report (Internal)");
    await user.click(screen.getByRole("button", { name: "Requested by" }));
    const requester = screen.getByRole("textbox", { name: "Requested by" });
    expect(document.activeElement).toBe(requester);
    expect(requester).toHaveProperty("value", "MP Cao");
    expect(api.saveProjectBasicInformationDraft).not.toHaveBeenCalled();
    expect(api.confirmProjectBasicInformation).not.toHaveBeenCalled();
  });

  it("shows a cleared source while preserving the confirmed field and ordinary entry focus", async () => {
    const record = response({}, "confirmed");
    api.getProjectBasicInformation.mockResolvedValue({
      ...record, status: "needs_review", changed_source_fields: ["requested_by"], field_suggestions: {},
    });
    const back = vi.fn();
    render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={back} />);
    const requester = await screen.findByRole("textbox", { name: "Requested by" });
    expect(document.activeElement).not.toBe(requester);
    expect(requester).toHaveProperty("value", "MP Cao");
    const description = document.getElementById(requester.getAttribute("aria-describedby")!);
    expect(description?.textContent).toContain("ConfirmedMP Cao");
    expect(description?.textContent).toContain("Current sourceNot provided");
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(back).toHaveBeenCalledWith({ refreshBasicInformation: false });
    expect(api.confirmProjectBasicInformation).not.toHaveBeenCalled();
  });

  it("locates a change to a sample row and shows the particular values that differ", async () => {
    const record = response({}, "confirmed");
    const row = { product_name: "Connector", part_number: "ABC", material: "", lot_or_traceability: "",
      plating: "", lubricant: "", housing_material: "", revision: "A", quantity: 2, row_index: 0, source_form_id: null };
    api.getProjectBasicInformation.mockResolvedValue({
      ...record, status: "needs_review", changed_source_fields: ["sample_information"],
      latest_confirmed: { ...record.latest_confirmed!, sample_rows: [row] },
      current_source_sample_rows: [{ ...row, quantity: 3 }],
    });
    render(<ProjectBasicInformationWorkspace projectId="P1" reviewField="sample_information" onBackToWorkbench={vi.fn()} />);
    const samples = await screen.findByRole("region", { name: "Sample Information" });
    expect(document.activeElement).toBe(samples);
    expect(within(samples).getByText(/Sample 1.*Quantity/)).toBeTruthy();
    expect(within(samples).getByText("2")).toBeTruthy();
    expect(within(samples).getByText("3")).toBeTruthy();
  });

  it("allows read-only review without enabling the field or confirmation", async () => {
    const record = response({}, "confirmed");
    api.getProjectBasicInformation.mockResolvedValue({
      ...record, status: "needs_review", changed_source_fields: ["requested_by"],
    });
    api.getProjectLifecycle.mockResolvedValue(lifecycleResponse({
      lifecycle_state: "closed", closure_type: "completed", status: "closed", readonly: true, allowed_actions: [],
    }));
    render(<ProjectBasicInformationWorkspace projectId="P1" reviewField="requested_by" onBackToWorkbench={vi.fn()} />);
    const requester = await screen.findByRole("textbox", { name: "Requested by" });
    expect(requester).toHaveProperty("disabled", true);
    expect(document.activeElement?.contains(requester)).toBe(true);
    expect(document.activeElement).not.toBe(document.body);
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty("disabled", true);
    expect(api.saveProjectBasicInformationDraft).not.toHaveBeenCalled();
  });

  it("opens normally when a review link refers to a field that is already confirmed", async () => {
    api.getProjectBasicInformation.mockResolvedValue(response({}, "confirmed"));
    render(<ProjectBasicInformationWorkspace projectId="P1" reviewField="results_format" onBackToWorkbench={vi.fn()} />);
    const format = await screen.findByRole("combobox", { name: "Results Format" });
    expect(document.activeElement).not.toBe(format);
    expect(format.getAttribute("aria-describedby")).toBeNull();
    expect(screen.queryByRole("navigation", { name: "Fields to review" })).toBeNull();
    expect(api.confirmProjectBasicInformation).not.toHaveBeenCalled();
  });

  it("places the LTR identity in the shared Basic Information top bar", async () => {
    api.getProjectBasicInformation.mockResolvedValue(response());

    render(
      <AppShell activeRoute="workbench" topBarTitle="Basic Information">
        <ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />
      </AppShell>
    );

    const identity = await screen.findByLabelText("Basic Information LTR");
    expect(identity.textContent).toBe("DL-2026-05-011");
    expect(screen.getByLabelText("Page actions").contains(identity)).toBe(true);
    expect(screen.queryByRole("region", { name: "LTR information" })).toBeNull();
  });

  it("waits for the last edit on Back and resumes only the matching draft", async () => {
    const back = vi.fn();
    const original = response({project_leader:"Original"}, "confirmed");
    const edited = {...original, draft:{...original.draft, values:{...original.draft.values, project_leader:"Retained"}}};
    api.getProjectBasicInformation.mockResolvedValueOnce(original).mockResolvedValueOnce(edited)
      .mockResolvedValueOnce({...edited, latest_confirmed:response({project_leader:"Updated"}, "confirmed").latest_confirmed});
    api.saveProjectBasicInformationDraft.mockResolvedValueOnce(edited);
    const open = () => render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={back}/>);
    const first = open();
    fireEvent.change(await screen.findByDisplayValue("Original"), {target:{value:"Retained"}});
    fireEvent.click(screen.getByRole("button", {name:"Back"}));
    expect(back).not.toHaveBeenCalled();
    await waitFor(() => expect(back).toHaveBeenCalledOnce(), {timeout:2000});
    expect(api.confirmProjectBasicInformation).not.toHaveBeenCalled();
    first.unmount();
    const second = open();
    expect(await screen.findByDisplayValue("Retained")).toBeTruthy();
    second.unmount();
    open();
    expect(await screen.findByDisplayValue("Updated")).toBeTruthy();
  });

  it("imports the latest confirmed values for an authority-mode entry", async () => {
    const savedDraft = response({ project_leader: "Cancelled draft" }, "confirmed");
    api.getProjectBasicInformation.mockResolvedValue({
      ...savedDraft,
      latest_confirmed: {
        ...savedDraft.latest_confirmed!,
        values: { ...savedDraft.draft.values, project_leader: "Confirmed leader" },
      },
    });

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        initialValuesMode="authoritative"
        onBackToWorkbench={vi.fn()}
      />
    );

    expect(await screen.findByDisplayValue("Confirmed leader")).toBeTruthy();
    expect(screen.queryByDisplayValue("Cancelled draft")).toBeNull();
    expect(api.saveProjectBasicInformationDraft).not.toHaveBeenCalled();
  });

  it.each([
    ["", "Formal Report (Customer)", "Formal Report (Customer)"],
    ["Presentation Summary", "Formal Report (Customer)", "Presentation Summary"],
    ["", "", ""],
  ])("shows confirmed format %s or the request selection %s", async (saved, imported, expected) => {
    const data = response({ results_format: saved }, "confirmed");
    api.getProjectBasicInformation.mockResolvedValue({
      ...data,
      draft: { values: { ...data.draft.values, results_format: "Data and Observations" } },
      field_suggestions: imported ? { results_format: {
        field_key: "results_format", source: "application_form", source_value: imported, needs_review: false,
      } } : {},
    });
    render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
    expect(await screen.findByRole("combobox", { name: "Results Format" })).toHaveProperty("value", expected);
    expect(api.saveProjectBasicInformationDraft).not.toHaveBeenCalled();
  });

  it.each([
    [undefined, "CP.Mao"],
    ["Manually chosen", "Manually chosen"],
    ["", ""],
  ] as const)("shows report recipients on reopening (saved %s)", async (saved, expected) => {
    const data = response({ send_copies_recipients: saved ?? "" }, "confirmed");
    if (saved === undefined) delete data.latest_confirmed!.values.send_copies_recipients;
    api.getProjectBasicInformation.mockResolvedValue({
      ...data,
      field_suggestions: { send_copies_recipients: {
        field_key: "send_copies_recipients", source: "application_form", source_value: "CP.Mao", needs_review: true,
      } },
    });
    render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
    expect(await screen.findByRole("textbox", { name: "Send copies of test results/reports to" })).toHaveProperty("value", expected);
    expect(api.saveProjectBasicInformationDraft).not.toHaveBeenCalled();
  });

  it("preserves saved initialization when no confirmed version exists", async () => {
    const savedDraft = response({ requested_by: "Cancelled draft" });
    api.getProjectBasicInformation.mockResolvedValue({
      ...savedDraft,
      field_suggestions: {
        requested_by: {
          field_key: "requested_by",
          source: "application_form",
          source_value: "Current request owner",
          needs_review: false,
        },
      },
    });

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        initialValuesMode="authoritative"
        onBackToWorkbench={vi.fn()}
      />
    );

    expect(await screen.findByDisplayValue("Cancelled draft")).toBeTruthy();
    expect(api.saveProjectBasicInformationDraft).not.toHaveBeenCalled();
  });

  it("loads authority normally and enables Confirm only for material changes", async () => {
    const user = userEvent.setup();
    const authority = response({}, "confirmed");
    api.getProjectBasicInformation.mockResolvedValue({
      ...authority,
      draft: { values: { ...authority.draft.values, project_leader: "Old saved draft" } },
    });
    api.saveProjectBasicInformationDraft.mockImplementation(async (_id, values) => ({
      ...authority, draft: { values },
    }));
    render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);

    const leader = await screen.findByLabelText("Project Leader");
    const confirm = screen.getByRole("button", { name: "Confirm" });
    expect(leader).toHaveProperty("value", "MP Cao");
    expect(confirm).toHaveProperty("disabled", true);
    expect(screen.getByText("No Basic Information changes to confirm.")).toBeTruthy();
    await user.clear(leader);
    await user.type(leader, "Revised leader");
    await waitFor(() => expect(confirm).toHaveProperty("disabled", false));
    await user.clear(leader);
    await user.type(leader, "MP Cao");
    await waitFor(() => expect(confirm).toHaveProperty("disabled", true));
    await user.click(confirm);
    expect(api.confirmProjectBasicInformation).not.toHaveBeenCalled();
  });

  it("treats equivalent dates and blank whitespace as unchanged", async () => {
    const user = userEvent.setup();
    const authority = response({}, "confirmed");
    api.getProjectBasicInformation.mockResolvedValue(authority);
    api.saveProjectBasicInformationDraft.mockImplementation(async (_id, values) => ({
      ...authority, draft: { values },
    }));
    render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
    await screen.findByLabelText("Lab Received Samples");
    // The confirmed value is "20 Jun 2026"; the same day entered as ISO is not a change.
    fireEvent.change(screen.getByLabelText("Lab Received Samples"), {
      target: { value: "2026-06-20" },
    });
    await user.type(screen.getByLabelText("Remarks (PO)"), "  ");
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty("disabled", true);
  });

  it("allows source or sample review even when visible authority values are unchanged", async () => {
    const authority = response({}, "confirmed");
    api.getProjectBasicInformation.mockResolvedValue({
      ...authority, status: "needs_review", changed_source_fields: ["sample_information"],
    });
    render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
    await screen.findByRole("region", { name: "Sample Information" });
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty("disabled", false);
  });

  it("restores saved session edits in draft mode without changing confirmed authority", async () => {
    const authority = response({}, "confirmed");
    api.getProjectBasicInformation.mockResolvedValue({
      ...authority, draft: { values: { ...authority.draft.values, project_leader: "Saved session leader" } },
    });
    render(
      <ProjectBasicInformationWorkspace
        projectId="P1" initialValuesMode="draft" onBackToWorkbench={vi.fn()}
      />
    );
    expect(await screen.findByDisplayValue("Saved session leader")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty("disabled", false);
    expect(api.saveProjectBasicInformationDraft).not.toHaveBeenCalled();
    expect(api.confirmProjectBasicInformation).not.toHaveBeenCalled();
  });

  it("marks refresh recovery only after the current edit is successfully saved", async () => {
    const user = userEvent.setup();
    const onDraftSaved = vi.fn();
    api.getProjectBasicInformation.mockResolvedValue(response({}, "confirmed"));
    let resolveSave!: (value: ProjectBasicInformationResponse) => void;
    api.saveProjectBasicInformationDraft.mockReturnValue(new Promise((resolve) => { resolveSave = resolve; }));
    render(
      <ProjectBasicInformationWorkspace
        projectId="P1" onDraftSaved={onDraftSaved} onBackToWorkbench={vi.fn()}
      />
    );
    const leader = await screen.findByLabelText("Project Leader");
    expect(onDraftSaved).not.toHaveBeenCalled();
    await user.clear(leader);
    await user.type(leader, "Saved session leader");
    await waitFor(() => expect(api.saveProjectBasicInformationDraft).toHaveBeenCalled());
    expect(onDraftSaved).not.toHaveBeenCalled();
    resolveSave(response({ project_leader: "Saved session leader" }));
    await waitFor(() => expect(onDraftSaved).toHaveBeenCalledOnce());
  });

  it("does not mark a new editing session when a departed page finishes saving", async () => {
    const user = userEvent.setup();
    const onDraftSaved = vi.fn();
    api.getProjectBasicInformation.mockResolvedValue(response({}, "confirmed"));
    let resolveSave!: (value: ProjectBasicInformationResponse) => void;
    const pendingSave = new Promise<ProjectBasicInformationResponse>((resolve) => { resolveSave = resolve; });
    api.saveProjectBasicInformationDraft.mockReturnValue(pendingSave);
    const mounted = render(
      <ProjectBasicInformationWorkspace
        projectId="P1" onDraftSaved={onDraftSaved} onBackToWorkbench={vi.fn()}
      />
    );
    await user.type(await screen.findByLabelText("Project Leader"), " changed");
    await waitFor(() => expect(api.saveProjectBasicInformationDraft).toHaveBeenCalled());
    mounted.unmount();
    resolveSave(response({ project_leader: "MP Cao changed" }));
    await pendingSave;
    expect(onDraftSaved).not.toHaveBeenCalled();
  });

  it("does not carry a pending save into another project entry", async () => {
    const user = userEvent.setup();
    const authority = response({}, "confirmed");
    api.getProjectBasicInformation.mockResolvedValue(authority);
    api.saveProjectBasicInformationDraft.mockReturnValue(new Promise(() => {}));
    const mounted = render(
      <ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />
    );
    await user.type(await screen.findByLabelText("Project Leader"), " changed");
    await screen.findByText("Saving draft automatically...");
    mounted.rerender(
      <ProjectBasicInformationWorkspace projectId="P2" onBackToWorkbench={vi.fn()} />
    );
    await waitFor(() => expect(screen.getByLabelText("Project Leader")).toHaveProperty("value", "MP Cao"));
    expect(screen.queryByText("Saving draft automatically...")).toBeNull();
    await user.type(screen.getByLabelText("Project Leader"), " new");
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty("disabled", false);
  });

  it("loads draft values, auto-saves edits, and keeps DL number in confirm payload", async () => {
    const user = userEvent.setup();
    const onBackToWorkbench = vi.fn();
    api.getProjectBasicInformation.mockResolvedValue(response());
    api.saveProjectBasicInformationDraft.mockResolvedValue(
      response({ project_leader: "Even Yang" })
    );
    api.confirmProjectBasicInformation.mockResolvedValue(
      response({ project_leader: "Even Yang" }, "confirmed")
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={onBackToWorkbench}
      />
    );

    expect(await screen.findByText("DL-2026-05-011")).toBeTruthy();
    expect(screen.queryByText("DL/LTR Number *")).toBeNull();
    expect(screen.queryByText("Project Type *")).toBeNull();
    expect(screen.getByText("Product Description *")).toBeTruthy();
    expect(screen.getByText("Test Item *")).toBeTruthy();
    expect(screen.getByText("Tests to be Performed *")).toBeTruthy();
    expect(screen.getByText("Applicable Specifications *")).toBeTruthy();
    expect(screen.getByText("Lab Received Samples *")).toBeTruthy();
    expect(screen.queryByLabelText("Estimated Completion")).toBeNull();
    expect(screen.queryByLabelText("Start Test Date")).toBeNull();
    expect(screen.queryByLabelText("Finish Test Date")).toBeNull();
    expect(screen.queryByLabelText("Report Date")).toBeNull();
    expect(screen.getByDisplayValue("2026-06-20")).toHaveProperty("type", "date");
    const projectTypeSelect = screen.getByLabelText("Project Type");
    expect(projectTypeSelect.tagName).toBe("SELECT");
    expect(
      Array.from(projectTypeSelect.querySelectorAll("option")).map(
        (option) => option.value
      )
    ).toEqual([
      "New Product Development",
      "Product Extension",
      "Innovation",
      "Lab Activities (Lab Use Only)",
      "Operational Support",
      "Cost Reduction",
    ]);
    const testTypeSelect = screen.getByLabelText("Test Type");
    expect(testTypeSelect.tagName).toBe("SELECT");
    expect(
      Array.from(testTypeSelect.querySelectorAll("option")).map(
        (option) => option.value
      )
    ).toEqual([
      "Product/Process Development",
      "Product/Process Qualification",
      "Lab/Failure Analysis",
      "Customer Specific Testing",
    ]);
    const locationSelect = screen.getByLabelText("Mfg. Site");
    expect(locationSelect.tagName).toBe("SELECT");
    expect(
      Array.from(locationSelect.querySelectorAll("option")).map(
        (option) => option.value
      )
    ).toEqual(expect.arrayContaining(["ARFOB", "ASAA", "ASCA", "Dongguan"]));
    const businessUnitSelect = screen.getByLabelText("Business Unit");
    expect(businessUnitSelect.tagName).toBe("SELECT");
    expect(
      Array.from(businessUnitSelect.querySelectorAll("option")).map(
        (option) => option.value
      )
    ).toEqual(expect.arrayContaining(["AAPG", "Power Solutions", "Valley Green"]));
    expect(screen.getByDisplayValue("1252502")).toBeTruthy();
    const resultsFormatSelect = screen.getByLabelText("Results Format");
    expect(resultsFormatSelect.tagName).toBe("SELECT");
    expect(
      Array.from(resultsFormatSelect.querySelectorAll("option")).map(
        (option) => option.value
      )
    ).toEqual(
      expect.arrayContaining([
        "Data and Observations",
        "Formal Report (Internal)",
        "Formal Report (Customer)",
      ])
    );
    expect(screen.getByLabelText("Requested Completion Date")).toHaveProperty(
      "value",
      "2026-07-02"
    );
    expect(screen.getByLabelText("Requested Completion Date")).toHaveProperty(
      "type",
      "date"
    );
    expect(screen.getByLabelText("Test Sample Status").tagName).toBe("SELECT");
    const postTestingDispositionSelect = screen.getByLabelText(
      "Post-Testing Sample Disposition"
    );
    expect(postTestingDispositionSelect.tagName).toBe("SELECT");
    expect(
      Array.from(postTestingDispositionSelect.querySelectorAll("option")).map(
        (option) => option.value
      )
    ).toEqual(["Send Back to Requestor", "Scrap", "Keep in the Lab"]);
    const testFeeInput = screen.getByLabelText("Test Fee");
    expect(testFeeInput).toHaveProperty("placeholder", "CNY");
    expect(testFeeInput).toHaveProperty("value", "");
    const testResultSelect = screen.getByLabelText("Test Result");
    expect(testResultSelect.tagName).toBe("SELECT");
    expect(
      Array.from(testResultSelect.querySelectorAll("option")).map(
        (option) => option.value
      )
    ).toEqual(["OK", "Ref", "NG", "In progress", "In-waiting"]);
    const testTypeInSheetSelect = screen.getByLabelText("Test Type in sheet");
    expect(testTypeInSheetSelect.tagName).toBe("SELECT");
    expect(
      Array.from(testTypeInSheetSelect.querySelectorAll("option")).map(
        (option) => option.value
      )
    ).toEqual(["Qualification", "Partial Qualification", "Reliability"]);
    const labPerformingSelect = screen.getByLabelText("Lab Performing");
    expect(labPerformingSelect.tagName).toBe("SELECT");
    expect(
      Array.from(labPerformingSelect.querySelectorAll("option")).map(
        (option) => option.value
      )
    ).toEqual(["Dongguan", "Valley Green"]);
    expect(labPerformingSelect).toHaveProperty("value", "Dongguan");
    const sampleConditionSelect = screen.getByLabelText("Condition of Samples");
    expect(sampleConditionSelect.tagName).toBe("SELECT");
    expect(
      Array.from(sampleConditionSelect.querySelectorAll("option")).map(
        (option) => option.value
      )
    ).toEqual(["Acceptable", "Not Acceptable"]);
    expect(sampleConditionSelect).toHaveProperty("value", "Acceptable");
    expect(
      screen.getByDisplayValue("Peter.Hu@fci.com/Yi-Peng.Wu@fci.com")
    ).toBeTruthy();
    const subContractGroup = screen.getByRole("group", { name: "Sub-contract" });
    expect(within(subContractGroup).getByRole("radio", { name: "No" })).toHaveProperty(
      "checked",
      true
    );
    expect(within(subContractGroup).getByRole("radio", { name: "Yes" })).toHaveProperty(
      "checked",
      false
    );
    const confidentialGroup = screen.getByRole("group", {
      name: "Confidential test or samples",
    });
    expect(within(confidentialGroup).getByRole("radio", { name: "Yes" })).toHaveProperty(
      "checked",
      true
    );
    expect(screen.queryByRole("button", { name: "Save Draft" })).toBeNull();
    expect(screen.queryByText(/Draft saves automatically/)).toBeNull();
    await user.selectOptions(projectTypeSelect, "Product Extension");
    await user.selectOptions(testTypeSelect, "Customer Specific Testing");
    await user.selectOptions(locationSelect, "Nantong");
    await user.selectOptions(labPerformingSelect, "Valley Green");
    await user.click(within(subContractGroup).getByRole("radio", { name: "Yes" }));
    await user.clear(screen.getByLabelText("Project Leader"));
    await user.type(screen.getByLabelText("Project Leader"), "Even Yang");

    await waitFor(() =>
      expect(api.saveProjectBasicInformationDraft).toHaveBeenCalledWith("P1", {
        ...response().draft.values,
        remarks_po: "N/A",
        project_type: "Product Extension",
        test_type: "Customer Specific Testing",
        location: "Nantong",
        lab_performing_tests: "Valley Green",
        condition_of_samples_when_received: "Acceptable",
        sample_deposition: "Send Back",
        sub_contract: "Yes",
        project_leader: "Even Yang",
      })
    );
    expect(screen.queryByText("Draft saved automatically.")).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();

    await user.click(screen.getByRole("button", { name: "Confirm" }));

    await waitFor(() =>
      expect(api.confirmProjectBasicInformation).toHaveBeenCalledWith(
        "P1",
        {
          ...response().draft.values,
          remarks_po: "N/A",
          project_type: "Product Extension",
          test_type: "Customer Specific Testing",
          location: "Nantong",
          lab_performing_tests: "Valley Green",
          condition_of_samples_when_received: "Acceptable",
          sample_deposition: "Send Back",
          sub_contract: "Yes",
          project_leader: "Even Yang",
        },
        "Lab User"
      )
    );
    expect(onBackToWorkbench).toHaveBeenCalledWith({ refreshBasicInformation: true });
  });

  it.each([[null, "N/A"], ["", "N/A"], ["  ", "N/A"], ["NA", "NA"], ["PO-123", "PO-123"]])("initializes Remarks (PO) %s as %s without overwriting existing notes or saving on entry", async (value, expected) => {
    const initial = response();
    if (value === null) delete initial.draft.values.remarks_po;
    else initial.draft.values.remarks_po = value;
    api.getProjectBasicInformation.mockResolvedValue(initial);
    render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
    expect(await screen.findByLabelText("Remarks (PO)")).toHaveProperty("value", expected);
    expect(api.saveProjectBasicInformationDraft).not.toHaveBeenCalled();
    expect(api.confirmProjectBasicInformation).not.toHaveBeenCalled();
  });

  it.each([null, "", "Choose an item."])("defaults an unset Test Result (%s) to In progress without saving on entry", async value => {
    const initial = response();
    if (value === null) delete initial.draft.values.test_result;
    else initial.draft.values.test_result = value;
    api.getProjectBasicInformation.mockResolvedValue(initial);
    render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
    expect(await screen.findByLabelText("Test Result")).toHaveProperty("value", "In progress");
    expect(api.saveProjectBasicInformationDraft).not.toHaveBeenCalled();
    expect(api.confirmProjectBasicInformation).not.toHaveBeenCalled();
  });

  it.each(["OK", "Ref", "NG", "In progress", "In-waiting"])("preserves the authoritative Test Result %s instead of applying the default", async value => {
    const initial = response({ test_result: value }, "confirmed");
    initial.draft = { values: { ...initial.draft.values, test_result: "" } };
    api.getProjectBasicInformation.mockResolvedValue(initial);
    render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
    expect(await screen.findByLabelText("Test Result")).toHaveProperty("value", value);
    expect(api.saveProjectBasicInformationDraft).not.toHaveBeenCalled();
  });

  it("defaults legacy Lab Performing values to Dongguan", async () => {
    api.getProjectBasicInformation.mockResolvedValue(
      response({ lab_performing_tests: "ConnLab" })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    const labPerformingSelect = await screen.findByLabelText("Lab Performing");
    expect(
      Array.from(labPerformingSelect.querySelectorAll("option")).map(
        (option) => option.value
      )
    ).toEqual(["Dongguan", "Valley Green"]);
    expect(labPerformingSelect).toHaveProperty("value", "Dongguan");
  });

  it("defaults legacy sample condition placeholders to Acceptable", async () => {
    api.getProjectBasicInformation.mockResolvedValue(
      response({ condition_of_samples_when_received: "Choose an item." })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    const sampleConditionSelect = await screen.findByLabelText("Condition of Samples");
    expect(
      Array.from(sampleConditionSelect.querySelectorAll("option")).map(
        (option) => option.value
      )
    ).toEqual(["Acceptable", "Not Acceptable"]);
    expect(sampleConditionSelect).toHaveProperty("value", "Acceptable");
  });

  it("defaults missing Confidential test or samples source values to No", async () => {
    api.getProjectBasicInformation.mockResolvedValue(response({ confidential: "" }));

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    const confidentialGroup = await screen.findByRole("group", {
      name: "Confidential test or samples",
    });
    expect(
      within(confidentialGroup).getByRole("radio", { name: "No" })
    ).toHaveProperty("checked", true);
    expect(
      within(confidentialGroup).getByRole("radio", { name: "Yes" })
    ).toHaveProperty("checked", false);
  });

  it("defaults missing Sub-contract source values to No", async () => {
    api.getProjectBasicInformation.mockResolvedValue(response({ sub_contract: "" }));

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    const subContractGroup = await screen.findByRole("group", {
      name: "Sub-contract",
    });
    expect(
      within(subContractGroup).getByRole("radio", { name: "No" })
    ).toHaveProperty("checked", true);
    expect(
      within(subContractGroup).getByRole("radio", { name: "Yes" })
    ).toHaveProperty("checked", false);
  });

  it("defaults Sample deposition from Post-Testing Sample Disposition", async () => {
    api.getProjectBasicInformation.mockResolvedValue(
      response({
        post_testing_disposition: "Keep in the Lab",
        sample_deposition: "",
      })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    expect(await screen.findByLabelText("Sample deposition")).toHaveProperty(
      "value",
      "Keep in the Lab"
    );
  });

  it("shortens the automatically filled return disposition and keeps it aligned", async () => {
    const user = userEvent.setup();
    api.getProjectBasicInformation.mockResolvedValue(response({ post_testing_disposition: "Send Back to Requestor", sample_deposition: "" }));
    render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
    const disposition = await screen.findByLabelText("Post-Testing Sample Disposition");
    expect(screen.getByLabelText("Sample deposition")).toHaveProperty("value", "Send Back");
    await user.selectOptions(disposition, "Keep in the Lab");
    expect(screen.getByLabelText("Sample deposition")).toHaveProperty("value", "Keep in the Lab");
    await user.selectOptions(disposition, "Send Back to Requestor");
    expect(screen.getByLabelText("Sample deposition")).toHaveProperty("value", "Send Back");
  });

  it("displays an application-form US completion date in the date input", async () => {
    api.getProjectBasicInformation.mockResolvedValue(
      response({ requested_completion_date: "6/19/2023" })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    expect(await screen.findByLabelText("Requested Completion Date")).toHaveProperty(
      "value",
      "2023-06-19"
    );
  });

  it("keeps Sample deposition aligned while it still mirrors the disposition", async () => {
    const user = userEvent.setup();
    api.getProjectBasicInformation.mockResolvedValue(
      response({
        post_testing_disposition: "Send Back to Requestor",
        sample_deposition: "",
      })
    );
    api.saveProjectBasicInformationDraft.mockResolvedValue(
      response({
        post_testing_disposition: "Keep in the Lab",
        sample_deposition: "Keep in the Lab",
      })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    const dispositionSelect = await screen.findByLabelText(
      "Post-Testing Sample Disposition"
    );
    await user.selectOptions(dispositionSelect, "Keep in the Lab");

    expect(screen.getByLabelText("Sample deposition")).toHaveProperty(
      "value",
      "Keep in the Lab"
    );
  });

  it("does not overwrite manually edited Sample deposition when disposition changes", async () => {
    const user = userEvent.setup();
    api.getProjectBasicInformation.mockResolvedValue(
      response({
        post_testing_disposition: "Send Back to Requestor",
        sample_deposition: "Manual sample handling note",
      })
    );
    api.saveProjectBasicInformationDraft.mockResolvedValue(
      response({
        post_testing_disposition: "Keep in the Lab",
        sample_deposition: "Manual sample handling note",
      })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    const dispositionSelect = await screen.findByLabelText(
      "Post-Testing Sample Disposition"
    );
    await user.selectOptions(dispositionSelect, "Keep in the Lab");

    expect(screen.getByLabelText("Sample deposition")).toHaveProperty(
      "value",
      "Manual sample handling note"
    );
  });

  it("keeps execution and report dates out of Basic Information", async () => {
    api.getProjectBasicInformation.mockResolvedValue(
      response({ finish_test_date: "", report_date: "" })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    await screen.findByLabelText("Lab Received Samples");
    expect(screen.queryByLabelText("Estimated Completion")).toBeNull();
    expect(screen.queryByLabelText("Start Test Date")).toBeNull();
    expect(screen.queryByLabelText("Finish Test Date")).toBeNull();
    expect(screen.queryByLabelText("Report Date")).toBeNull();
  });

  it("disables confirm while an automatic draft save is pending", async () => {
    const user = userEvent.setup();
    api.getProjectBasicInformation.mockResolvedValue(response());
    api.saveProjectBasicInformationDraft.mockReturnValue(new Promise(() => {}));

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    await screen.findByText("DL-2026-05-011");
    await user.clear(screen.getByLabelText("Project Leader"));
    await user.type(screen.getByLabelText("Project Leader"), "Even Yang");

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
        "disabled",
        true
      )
    );
  });

  it("returns to Workbench on Cancel without saving or confirming", async () => {
    const user = userEvent.setup();
    const onBackToWorkbench = vi.fn();
    api.getProjectBasicInformation.mockResolvedValue(response());

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={onBackToWorkbench}
      />
    );

    await screen.findByText("DL-2026-05-011");
    await user.click(screen.getByRole("button", { name: "Back" }));

    expect(api.saveProjectBasicInformationDraft).not.toHaveBeenCalled();
    expect(api.confirmProjectBasicInformation).not.toHaveBeenCalled();
    expect(onBackToWorkbench).toHaveBeenCalledWith({ refreshBasicInformation: false });
  });

  it("highlights missing required fields and blocks confirm while keeping source review hints", async () => {
    api.getProjectBasicInformation.mockResolvedValue(
      response(
        { project_leader: "" },
        "needs_review",
        ["Project Leader"],
        ["requested_by"]
      )
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    const projectLeaderInput = await screen.findByLabelText("Project Leader");
    expect(screen.queryByText("Missing required fields")).toBeNull();
    expect(
      projectLeaderInput
        .closest(".basic-information-field")
        ?.classList.contains("is-missing-required")
    ).toBe(true);
    expect(screen.getByText("Current source")).toBeTruthy();
    expect(screen.getByText("Changed Requester")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
      "disabled",
      true
    );
  });

  it.each([
    ["", "IEC 62368-1 Clause 5.6.6."],
    ["Project specification", "Project specification"],
  ])("keeps a saved specification or prefills it from the request", async (saved, expected) => {
    const data = response({ applicable_specifications: saved }, "confirmed");
    api.getProjectBasicInformation.mockResolvedValue({
      ...data,
      field_suggestions: {
        applicable_specifications: {
          field_key: "applicable_specifications",
          source: "application_form",
          source_value: "IEC 62368-1 Clause 5.6.6.",
          needs_review: false,
        },
      },
    });
    render(<ProjectBasicInformationWorkspace projectId="P1" onBackToWorkbench={vi.fn()} />);
    expect(await screen.findByLabelText("Applicable Specifications")).toHaveProperty("value", expected);
    expect(api.saveProjectBasicInformationDraft).not.toHaveBeenCalled();
  });

  it("treats Applicable Specifications as a required blocking field", async () => {
    api.getProjectBasicInformation.mockResolvedValue(
      response({ applicable_specifications: "" })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    const applicableSpecificationsInput = await screen.findByLabelText(
      "Applicable Specifications"
    );
    expect(screen.getByText("Applicable Specifications *")).toBeTruthy();
    expect(
      applicableSpecificationsInput
        .closest(".basic-information-field")
        ?.classList.contains("is-missing-required")
    ).toBe(true);
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
      "disabled",
      true
    );
  });

  it("treats Product Description as a required blocking field", async () => {
    api.getProjectBasicInformation.mockResolvedValue(
      response({ product_description: "" })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    const productDescriptionInput = await screen.findByLabelText(
      "Product Description"
    );
    expect(screen.getByText("Product Description *")).toBeTruthy();
    expect(
      productDescriptionInput
        .closest(".basic-information-field")
        ?.classList.contains("is-missing-required")
    ).toBe(true);
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
      "disabled",
      true
    );
  });

  it("treats Requested Completion Date as a required blocking field", async () => {
    api.getProjectBasicInformation.mockResolvedValue(
      response({ requested_completion_date: "" })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    const requestedCompletionDateInput = await screen.findByLabelText(
      "Requested Completion Date"
    );
    expect(screen.getByText("Requested Completion Date *")).toBeTruthy();
    expect(
      requestedCompletionDateInput
        .closest(".basic-information-field")
        ?.classList.contains("is-missing-required")
    ).toBe(true);
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
      "disabled",
      true
    );
  });

  it("highlights invalid laboratory date sequence fields and blocks confirm", async () => {
    api.getProjectBasicInformation.mockResolvedValue(
      response({
        date_lab_received_samples: "2026-06-20",
        start_test_date: "2026-06-19",
        requested_completion_date: "2026-06-18",
        estimated_completion_date: "2026-06-18",
        finish_test_date: "2026-06-18",
        report_date: "2026-06-17",
      })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    const invalidDateLabels = ["Lab Received Samples", "Requested Completion Date"];
    for (const label of invalidDateLabels) {
      const field = await screen.findByLabelText(label);
      expect(
        field
          .closest(".basic-information-field")
        ?.classList.contains("is-invalid-sequence")
      ).toBe(true);
    }
    const dateChecks = screen.getByRole("status", { name: "Date validation" });
    expect(dateChecks.textContent).toContain(
      "Lab Received Samples must not be later than Requested Completion Date."
    );
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
      "disabled",
      true
    );
  });

  it("does not expose quantity defaults in Basic Information", async () => {
    api.getProjectBasicInformation.mockResolvedValue(
      response({
        test_points_per_sample: "many",
        readings_per_point: "-1",
        contact_points_per_sample: "4",
      })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    await screen.findByLabelText("Project Leader");
    expect(screen.queryByText("Quantity defaults")).toBeNull();
    expect(screen.queryByLabelText("Test points / sample")).toBeNull();
    expect(screen.queryByLabelText("Readings / point")).toBeNull();
    expect(screen.queryByLabelText("Contact points / sample")).toBeNull();
    expect(screen.queryByRole("status", { name: "Quantity default validation" })).toBeNull();
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
      "disabled",
      false
    );
  });

  it("blocks empty required received date and omits schedule-owned dates", async () => {
    api.getProjectBasicInformation.mockResolvedValue(
      response({
        date_lab_received_samples: "",
        estimated_completion_date: "",
        start_test_date: "",
        finish_test_date: "",
        report_date: "",
      })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    const requiredDate = await screen.findByLabelText("Lab Received Samples");
    expect(screen.getByText("Lab Received Samples *")).toBeTruthy();
    expect(
      requiredDate
        .closest(".basic-information-field")
        ?.classList.contains("is-missing-required")
    ).toBe(true);
    expect(
      requiredDate
        .closest(".basic-information-field")
        ?.classList.contains("is-missing-date")
    ).toBe(true);
    const missingDateLabels = [
      "Estimated Completion",
      "Start Test Date",
      "Finish Test Date",
      "Report Date",
    ];
    for (const label of missingDateLabels) {
      expect(screen.queryByLabelText(label)).toBeNull();
    }
    expect(screen.queryByRole("status", { name: "Date validation" })).toBeNull();
    expect(screen.getByRole("button", { name: "Confirm" })).toHaveProperty(
      "disabled",
      true
    );
  });

  it("splits Basic Information into product/request and laboratory execution panels", async () => {
    api.getProjectBasicInformation.mockResolvedValue(response());

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    const productPanel = await screen.findByRole("region", {
      name: "Product and request",
    });
    const laboratoryPanel = screen.getByRole("region", {
      name: "Laboratory execution",
    });

    expect(document.querySelector(".basic-information-header")).toBeNull();
    expect(
      screen.queryByRole("heading", { name: "Product and request" })
    ).toBeNull();
    expect(
      screen.queryByRole("heading", { name: "Laboratory execution" })
    ).toBeNull();
    expect(
      screen.queryByText(
        "Application-form source values for product scope and requester details."
      )
    ).toBeNull();
    expect(
      screen.queryByText(
        "Lab ownership, result/commercial status, and schedule dates."
      )
    ).toBeNull();
    const ltrCard = screen.getByRole("region", { name: "LTR information" });
    const identity = ltrCard.querySelector(".basic-information-panel-identity");
    expect(identity?.tagName).toBe("SPAN");
    expect(identity?.textContent).toBe("DL-2026-05-011");
    expect(productPanel.querySelector(".basic-information-panel-identity")).toBeNull();
    expect(
      within(ltrCard).queryByRole("button", { name: "Update LTR" })
    ).toBeNull();
    const productDescriptionField = screen
      .getByLabelText("Product Description")
      .closest(".basic-information-field");
    const testItemField = screen
      .getByLabelText("Test Item")
      .closest(".basic-information-field");
    const testsToBePerformedField = screen
      .getByLabelText("Tests to be Performed")
      .closest(".basic-information-field");
    const applicableSpecificationsField = screen
      .getByLabelText("Applicable Specifications")
      .closest(".basic-information-field");
    const descriptionPnField = screen
      .getByLabelText("Description P/N")
      .closest(".basic-information-field");
    const projectTypeField = screen
      .getByLabelText("Project Type")
      .closest(".basic-information-field");
    const testTypeField = screen
      .getByLabelText("Test Type")
      .closest(".basic-information-field");
    const subContractField = screen
      .getByRole("group", { name: "Sub-contract" })
      .closest(".basic-information-field");
    const requestedByField = screen
      .getByLabelText("Requested by")
      .closest(".basic-information-field");
    const phoneField = screen.getByLabelText("Phone").closest(".basic-information-field");
    const requestorEmailField = screen
      .getByLabelText("E-mail of Requestor")
      .closest(".basic-information-field");
    const locationField = screen
      .getByLabelText("Mfg. Site")
      .closest(".basic-information-field");
    const projectLeaderField = screen
      .getByLabelText("Project Leader")
      .closest(".basic-information-field");
    const labPerformingField = screen
      .getByLabelText("Lab Performing")
      .closest(".basic-information-field");
    const testResultField = screen
      .getByLabelText("Test Result")
      .closest(".basic-information-field");
    const dateLabReceivedSamplesField = screen
      .getByLabelText("Lab Received Samples")
      .closest(".basic-information-field");
    const testFeeField = screen
      .getByLabelText("Test Fee")
      .closest(".basic-information-field");
    const remarksPoField = screen
      .getByLabelText("Remarks (PO)")
      .closest(".basic-information-field");
    const failedItemField = screen
      .getByLabelText("Failed item")
      .closest(".basic-information-field");
    const testTypeInSheetField = screen
      .getByLabelText("Test Type in sheet")
      .closest(".basic-information-field");
    const sampleDepositionField = screen
      .getByLabelText("Sample deposition")
      .closest(".basic-information-field");
    const sampleConditionField = screen
      .getByLabelText("Condition of Samples")
      .closest(".basic-information-field");
    const productDescriptionInput = screen.getByLabelText("Product Description");
    const projectLeaderInput = screen.getByLabelText("Project Leader");
    const testFeeInput = screen.getByLabelText("Test Fee");
    const productPanelText = productPanel.textContent ?? "";
    const laboratoryPanelText = laboratoryPanel.textContent ?? "";
    expect(productDescriptionField?.classList.contains("is-compact")).toBe(true);
    expect(testItemField?.classList.contains("is-compact")).toBe(true);
    expect(testsToBePerformedField?.classList.contains("is-compact")).toBe(true);
    expect(applicableSpecificationsField?.classList.contains("is-compact")).toBe(
      true
    );
    expect(descriptionPnField?.classList.contains("is-compact")).toBe(true);
    expect(descriptionPnField?.classList.contains("is-full")).toBe(true);
    expect(projectTypeField?.classList.contains("is-third")).toBe(true);
    expect(testTypeField?.classList.contains("is-third")).toBe(true);
    expect(subContractField?.classList.contains("is-third")).toBe(true);
    expect(requestedByField?.classList.contains("is-quarter")).toBe(true);
    expect(phoneField?.classList.contains("is-quarter")).toBe(true);
    expect(requestorEmailField?.classList.contains("is-wide-quarter")).toBe(true);
    expect(locationField?.classList.contains("is-narrow-quarter")).toBe(true);
    expect(screen.getByLabelText("Send copies of test results/reports to").tagName).toBe("TEXTAREA");
    expect(projectLeaderField?.classList.contains("is-quarter")).toBe(true);
    expect(labPerformingField?.classList.contains("is-quarter")).toBe(true);
    expect(sampleConditionField?.classList.contains("is-quarter")).toBe(true);
    expect(testResultField?.classList.contains("is-quarter")).toBe(true);
    expect(dateLabReceivedSamplesField?.classList.contains("is-quarter")).toBe(true);
    expect(testFeeField?.classList.contains("is-quarter")).toBe(true);
    expect(remarksPoField?.classList.contains("is-quarter")).toBe(true);
    expect(failedItemField?.classList.contains("is-wide-remainder")).toBe(true);
    expect(testTypeInSheetField?.classList.contains("is-narrow-quarter")).toBe(true);
    expect(sampleDepositionField?.classList.contains("is-quarter")).toBe(true);
    expect(productDescriptionInput).toHaveProperty("rows", 1);
    expect(projectLeaderInput.tagName).toBe("TEXTAREA");
    expect(projectLeaderInput).toHaveProperty("rows", 1);
    expect(testFeeInput.tagName).toBe("TEXTAREA");
    expect(testFeeInput).toHaveProperty("rows", 1);
    expect(productPanelText.indexOf("Product Description")).toBeLessThan(
      productPanelText.indexOf("Test Item")
    );
    expect(productPanelText.indexOf("Test Item")).toBeLessThan(
      productPanelText.indexOf("Description P/N")
    );
    expect(productPanelText.indexOf("Description P/N")).toBeLessThan(
      productPanelText.indexOf("Tests to be Performed")
    );
    expect(productPanelText.indexOf("Tests to be Performed")).toBeLessThan(
      productPanelText.indexOf("Applicable Specifications")
    );
    expect(productPanelText.indexOf("Applicable Specifications")).toBeLessThan(
      productPanelText.indexOf("Project Type")
    );
    expect(productPanelText.indexOf("Project Type")).toBeLessThan(
      productPanelText.indexOf("Test Type")
    );
    expect(productPanelText.indexOf("Test Type")).toBeLessThan(
      productPanelText.indexOf("Sub-contract")
    );
    expect(productPanelText.indexOf("Sub-contract")).toBeLessThan(
      productPanelText.indexOf("Requested by")
    );
    expect(productPanelText.indexOf("Requested by")).toBeLessThan(
      productPanelText.indexOf("E-mail of Requestor")
    );
    expect(productPanelText.indexOf("E-mail of Requestor")).toBeLessThan(
      productPanelText.indexOf("Phone")
    );
    expect(productPanelText.indexOf("Phone")).toBeLessThan(
      productPanelText.indexOf("Mfg. Site")
    );
    expect(productPanelText.indexOf("Mfg. Site")).toBeLessThan(
      productPanelText.indexOf("Business Unit")
    );
    const applicationDetails = within(productPanel).getByLabelText("Results Format").closest("section")!;
    const labels = applicationDetails.querySelectorAll("label.basic-information-field > span, fieldset > legend");
    expect(Array.from(labels, (label) => label.textContent?.replace(/\s*\*$/, ""))).toEqual([
      "Business Unit", "Results Format",
      "Requested Completion Date", "Test Sample Status", "Post-Testing Sample Disposition",
      "Project #", "Send copies of test results/reports to", "Confidential test or samples",
    ]);
    expect(laboratoryPanelText.indexOf("Lab Performing")).toBeLessThan(
      laboratoryPanelText.indexOf("Project Leader")
    );
    expect(laboratoryPanelText.indexOf("Project Leader")).toBeLessThan(
      laboratoryPanelText.indexOf("Condition of Samples")
    );
    expect(laboratoryPanelText.indexOf("Condition of Samples")).toBeLessThan(
      laboratoryPanelText.indexOf("Test Result")
    );
    expect(laboratoryPanelText.indexOf("Test Result")).toBeLessThan(
      laboratoryPanelText.indexOf("Lab Received Samples")
    );
    expect(laboratoryPanelText.indexOf("Lab Received Samples")).toBeLessThan(
      laboratoryPanelText.indexOf("Sample deposition")
    );
    expect(laboratoryPanelText.indexOf("Sample deposition")).toBeLessThan(
      laboratoryPanelText.indexOf("Test Fee")
    );
    expect(laboratoryPanelText.indexOf("Test Fee")).toBeLessThan(
      laboratoryPanelText.indexOf("Remarks (PO)")
    );
    expect(laboratoryPanelText).not.toContain("Quantity defaults");
    expect(laboratoryPanelText).not.toContain("Test points / sample");
    expect(laboratoryPanelText).not.toContain("Readings / point");
    expect(laboratoryPanelText).not.toContain("Contact points / sample");
    expect(laboratoryPanelText.indexOf("Remarks (PO)")).toBeLessThan(
      laboratoryPanelText.indexOf("Failed item")
    );
    expect(laboratoryPanelText.indexOf("Failed item")).toBeLessThan(
      laboratoryPanelText.indexOf("Test Type in sheet")
    );
    expect(
      screen.queryByRole("heading", { name: "Product information" })
    ).toBeNull();
    expect(
      screen.queryByRole("heading", { name: "Requester information" })
    ).toBeNull();
    expect(
      screen.queryByRole("heading", { name: "Application details" })
    ).toBeNull();
    expect(
      screen.queryByRole("heading", { name: "Laboratory ownership" })
    ).toBeNull();
    expect(
      screen.queryByRole("heading", { name: "Result and commercial" })
    ).toBeNull();
    expect(screen.queryByRole("heading", { name: "Schedule" })).toBeNull();
    expect(productPanel.textContent).toContain("Requested by");
    expect(productPanel.textContent).toContain("Sub-contract");
    expect(laboratoryPanel.textContent).toContain("Project Leader");
    expect(laboratoryPanel.textContent).toContain("Test Result");
    expect(laboratoryPanel.textContent).toContain("Test Type in sheet");
    expect(laboratoryPanel.textContent).not.toContain("Estimated Completion");
    expect(laboratoryPanel.textContent).not.toContain("Start Test Date");
    expect(laboratoryPanel.textContent).not.toContain("Finish Test Date");
    expect(laboratoryPanel.textContent).not.toContain("Report Date");
  });

  it("keeps closed projects readable while blocking Basic Information writes", async () => {
    const user = userEvent.setup();
    api.getProjectBasicInformation.mockResolvedValue(response());
    api.getProjectLifecycle.mockResolvedValue(
      lifecycleResponse({
        lifecycle_state: "closed",
        closure_type: "completed",
        status: "closed",
        readonly: true,
        allowed_actions: [],
      })
    );

    render(
      <ProjectBasicInformationWorkspace
        projectId="P1"
        onBackToWorkbench={vi.fn()}
      />
    );

    expect(await screen.findByText("Project closed: Completed")).toBeTruthy();
    const projectLeader = screen.getByLabelText("Project Leader");
    expect(projectLeader).toHaveProperty("disabled", true);
    expect(screen.queryByLabelText("Test points / sample")).toBeNull();
    await user.type(projectLeader, "Blocked");
    expect(api.saveProjectBasicInformationDraft).not.toHaveBeenCalled();
    const confirmButton = screen.getByRole("button", { name: "Confirm" });
    expect(confirmButton).toHaveProperty("disabled", true);
    await user.click(confirmButton);
    expect(api.confirmProjectBasicInformation).not.toHaveBeenCalled();
  });
});

function completionOptions() {
  return {
    location_options: ["Dongguan"],
    test_type_in_sheet_options: [
      "Qualification",
      "Partial Qualification",
      "Reliability",
    ],
    default_project_leader: "Lab User",
  };
}

function response(
  overrides: Record<string, string> = {},
  status: ProjectBasicInformationResponse["status"] = "unconfirmed",
  missingLabels: string[] = [],
  changedFields: string[] = []
): ProjectBasicInformationResponse {
  const values = {
    dl_number: "DL-2026-05-011",
    project_type: "New Product Development",
    test_item: "Product qualification test",
    description_pn: "PN-123",
    product_description: "Coolpower HDF",
    tests_to_be_performed: "Qualification Testing",
    applicable_specifications: "EIA-364",
    requested_by: "MP Cao",
    project_leader: "MP Cao",
    lab_performing_tests: "Dongguan",
    date_lab_received_samples: "20 Jun 2026",
    estimated_completion_date: "2026-07-02",
    test_type: "Product/Process Qualification",
    test_type_in_sheet: "Qualification",
    sub_contract: "No",
    business_unit: "Power Solutions",
    project_no: "1252502",
    results_format: "Formal Report (Internal)",
    requested_completion_date: "2026-07-02",
    sample_status: "Pre-production",
    post_testing_disposition: "Send Back to Requestor",
    send_copies_recipients: "Peter.Hu@fci.com/Yi-Peng.Wu@fci.com",
    confidential: "Yes",
    test_result: "In progress",
    test_points_per_sample: "3",
    readings_per_point: "2",
    contact_points_per_sample: "4",
    ...overrides,
  };
  return {
    project_id: "P1",
    status,
    draft: { values },
    latest_confirmed:
      status === "confirmed"
        ? {
            record_id: "BASIC-1",
            project_id: "P1",
            status: "confirmed",
            version: 1,
            values,
            source_signature: "{}",
            created_at: "2026-06-20T09:00:00+00:00",
            updated_at: "2026-06-20T09:00:00+00:00",
            confirmed_at: "2026-06-20T09:00:00+00:00",
            confirmed_by: "Lab User",
          }
        : null,
    field_suggestions: {
      requested_by: {
        field_key: "requested_by",
        source: "application_form",
        source_value: "Changed Requester",
        needs_review: changedFields.includes("requested_by"),
      },
    },
    changed_source_fields: changedFields,
    missing_required_fields: missingLabels.map((label) => label.toLowerCase()),
    missing_required_labels: missingLabels,
    blockers: [],
    warnings: [],
  };
}

function project() {
  return {
    project_id: "P1",
    project_no: "DL-2026-05-011",
    sample_description: "Coolpower HDF 3.40mm pin",
    product_name: "Coolpower fallback",
    tests_to_be_performed: "Qualification Testing",
    requestor: "MP Cao",
    status: "ltr_registered",
  };
}

function lifecycleResponse(
  overrides: Partial<ProjectLifecycleResponse> = {}
): ProjectLifecycleResponse {
  return {
    project_id: "P1",
    lifecycle_state: "active",
    closure_type: null,
    status: "ltr_registered",
    status_label: "Active",
    stopped_at: null,
    closed_at: null,
    allowed_actions: ["stop", "close_completed", "close_administrative"],
    readonly: false,
    warnings: [],
    ...overrides,
  };
}
