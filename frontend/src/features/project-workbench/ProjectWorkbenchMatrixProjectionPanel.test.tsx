import {bindRuntime,clearRuntimeBinding} from '../../runtimeEnvironment';
import {LaunchWorksheet} from './worksheetNavigation';
import {GroupEditGuard} from "./groupEditGuard";
import {ProjectWorkbenchCloseConfirmation} from "./ProjectWorkbenchCloseConfirmation";
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import {publishTested,type TestedSnapshot} from "../../api/tested";
import { ApiRequestError } from "../../api/client";
import { ProjectWorkbenchMatrixProjectionPanel } from "./ProjectWorkbenchMatrixProjectionPanel";

const apiMocks = vi.hoisted(() => ({
  fetchConfirmedMatrixTestRecordPreview: vi.fn(),
  getGroupCompletion: vi.fn(),
  getWorksheetDrafts: vi.fn(),
  getTested: vi.fn(),
  getReportCoverage: vi.fn(),
  getProjectLifecycle: vi.fn(),
  updateGroupCompletion: vi.fn(),
}));

vi.mock("../../api/reportAuthoringBatch", () => ({getReportCoverage: apiMocks.getReportCoverage}));
vi.mock("../../api/resultsWorksheet", () => ({getWorksheetDrafts: apiMocks.getWorksheetDrafts}));
vi.mock("../../api/tested", async importOriginal => ({
  ...await importOriginal<typeof import("../../api/tested")>(),getTested:apiMocks.getTested,
}));
vi.mock("../../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/client")>();
  return {
    ...actual,
    fetchConfirmedMatrixTestRecordPreview: apiMocks.fetchConfirmedMatrixTestRecordPreview,
    getGroupCompletion: apiMocks.getGroupCompletion,
    getProjectLifecycle: apiMocks.getProjectLifecycle,
    updateGroupCompletion: apiMocks.updateGroupCompletion,
  };
});

describe("ProjectWorkbenchMatrixProjectionPanel", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    apiMocks.getTested.mockResolvedValue({project_id:"P1",matrix_id:"cm-1",revision:0,rows:[]});
    apiMocks.getWorksheetDrafts.mockResolvedValue({project_id:"P1", matrix_id:"cm-1", rows:[]});
    apiMocks.getProjectLifecycle.mockResolvedValue({readonly: false, registry_state: "active"});
    apiMocks.getGroupCompletion.mockResolvedValue({confirmed_matrix_id: "cm-1", groups: [
      {group_key: "g1", group_label: "Group 1", completed: false, needs_review: false},
      {group_key: "g2", group_label: "Group 2", completed: false, needs_review: false},
    ], completed_count: 0, total_count: 2});
  });
  function descriptionPreview() {
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P1", confirmed_matrix_id: "cm-1", preview_status: "ready",
      groups: [{group_key: "g1", group_label: "Group 1", sample_quantity_expression: "3", step_count: 1,
        steps: [{sequence: 1, raw_token: "1", test_item: "Visual", section: "6.1", method: "Visual", condition: "", requirement: ""}]}],
    });
  }

  it("saves description explicitly without changing completion and retains failed drafts", async () => {
    descriptionPreview();
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);
    const description = await screen.findByRole("textbox", {name: "Group 1 description"}) as HTMLTextAreaElement;
    await waitFor(() => expect(description.disabled).toBe(false));
    expect(description.maxLength).toBe(2000);
    expect(screen.queryByRole("button", {name: "Save Group 1 description"})).toBeNull();
    fireEvent.change(description, {target: {value: "Waiting for inspection"}});
    fireEvent.blur(description);
    expect(apiMocks.updateGroupCompletion).not.toHaveBeenCalled();
    apiMocks.updateGroupCompletion.mockRejectedValueOnce(new Error("offline"));
    fireEvent.click(screen.getByRole("button", {name: "Save Group 1 description"}));
    await screen.findByRole("alert");
    expect(description.value).toBe("Waiting for inspection");
    expect((screen.getByRole("checkbox", {name: "Group 1 completed"}) as HTMLInputElement).checked).toBe(false);
    apiMocks.updateGroupCompletion.mockResolvedValue({confirmed_matrix_id: "cm-1", groups: [
      {group_key: "g1", group_label: "Group 1", completed: false, needs_review: true, description: "Waiting for inspection"},
    ], completed_count: 0, total_count: 1});
    fireEvent.click(screen.getByRole("button", {name: "Save Group 1 description"}));
    await waitFor(() => expect(screen.queryByRole("button", {name: "Save Group 1 description"})).toBeNull());
    expect(apiMocks.updateGroupCompletion).toHaveBeenLastCalledWith("P1", "g1", "cm-1", {description: "Waiting for inspection"});
    expect(screen.getByText("Review needed")).toBeTruthy();
    fireEvent.change(description, {target: {value: "Inspection complete"}});
    apiMocks.updateGroupCompletion.mockResolvedValue({confirmed_matrix_id: "cm-1", groups: [
      {group_key: "g1", group_label: "Group 1", completed: true, needs_review: false, description: "Inspection complete"},
    ], completed_count: 1, total_count: 1});
    fireEvent.click(screen.getByRole("checkbox", {name: "Group 1 completed"}));
    await waitFor(() => expect(screen.queryByRole("button", {name: "Save Group 1 description"})).toBeNull());
    expect(apiMocks.updateGroupCompletion).toHaveBeenLastCalledWith("P1", "g1", "cm-1", {completed: true, description: "Inspection complete"});
  });

  it.each([{readonly: true, registry_state: "active"}, {readonly: false, registry_state: "trash"}])("disables descriptions when the project cannot be edited: %j", async (lifecycle) => {
    descriptionPreview();
    apiMocks.getProjectLifecycle.mockResolvedValue(lifecycle);
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);
    const description = await screen.findByRole("textbox", {name: "Group 1 description"}) as HTMLTextAreaElement;
    expect(description.disabled).toBe(true);
    expect((screen.getByRole("checkbox", {name: "Group 1 completed"}) as HTMLInputElement).disabled).toBe(true);
  });

  it("retains a draft when the save response belongs to a changed Matrix", async () => {
    descriptionPreview();
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);
    const description = await screen.findByRole("textbox", {name: "Group 1 description"}) as HTMLTextAreaElement;
    await waitFor(() => expect(description.disabled).toBe(false));
    fireEvent.change(description, {target: {value: "Unsaved review"}});
    apiMocks.updateGroupCompletion.mockResolvedValue({confirmed_matrix_id: "cm-2", groups: [
      {group_key: "g1", group_label: "Group 1", completed: true, description: "Different Matrix"},
    ]});
    fireEvent.click(screen.getByRole("button", {name: "Save Group 1 description"}));
    await screen.findByText("Matrix changed. Refresh the project before saving again.");
    expect(description.value).toBe("Unsaved review");
    expect((screen.getByRole("checkbox", {name: "Group 1 completed"}) as HTMLInputElement).checked).toBe(false);
  });

  it("ignores a late save after switching project", async () => {
    descriptionPreview();
    const {rerender} = render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);
    const description = await screen.findByRole("textbox", {name: "Group 1 description"}) as HTMLTextAreaElement;
    await waitFor(() => expect(description.disabled).toBe(false));
    fireEvent.change(description, {target: {value: "Old project draft"}});
    let finish!: (value: unknown) => void;
    apiMocks.updateGroupCompletion.mockReturnValue(new Promise((resolve) => {finish = resolve;}));
    fireEvent.click(screen.getByRole("button", {name: "Save Group 1 description"}));
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P2", confirmed_matrix_id: "cm-2", preview_status: "empty", groups: [],
    });
    apiMocks.getGroupCompletion.mockResolvedValue({confirmed_matrix_id: "cm-2", groups: [
      {group_key: "g1", group_label: "Group 1", completed: false, description: "New project note"},
    ]});
    rerender(<ProjectWorkbenchMatrixProjectionPanel projectId="P2" />);
    const nextDescription = await screen.findByDisplayValue("New project note") as HTMLTextAreaElement;
    await act(async () => finish({confirmed_matrix_id: "cm-1", groups: [
      {group_key: "g1", group_label: "Group 1", completed: true, description: "Old saved response"},
    ]}));
    expect(nextDescription.value).toBe("New project note");
    expect((screen.getByRole("checkbox", {name: "Group 1 completed"}) as HTMLInputElement).checked).toBe(false);
  });

  it("keeps every preview step at its initial status until execution data exists", async () => {
    const onTokenSelect = vi.fn();
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P1", confirmed_matrix_id: "cm-1", preview_status: "ready",
      groups: [{
        group_key: "g1", group_label: "Group 1", sample_quantity_expression: "3",
        step_count: 6,
        steps: [1, 2, 3, 4, 5, 6].map((sequence) => ({
          sequence, raw_token: String(sequence), test_item: "Visual",
          section: "6.1", method: "Visual", condition: "Ambient", requirement: "No damage",
        })),
      }],
    });
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" onTokenSelect={onTokenSelect} />);
    await screen.findByRole("button", { name: "6" });
    for (const number of ["1", "2", "3", "4", "5", "6"]) {
      fireEvent.click(screen.getByRole("button", { name: number }));
      expect(onTokenSelect).toHaveBeenLastCalledWith(expect.objectContaining({
        rawToken: number, statusTone: "unknown",
      }));
    }
  });

  afterEach(() => {
    cleanup();
    clearRuntimeBinding();
    history.replaceState(null, "", "/");
    vi.clearAllMocks();
  });

  it("renders confirmed groups as matrix columns and step tokens as clickable cells", async () => {
    const onTokenSelect = vi.fn();
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P1",
      confirmed_matrix_id: "cm-1",
      preview_status: "ready",
      groups: [
        {
          group_key: "g1",
          group_label: "Group 1",
          sample_quantity_expression: "3",
          step_count: 1,
          steps: [
            {
              sequence: 1,
              raw_token: "1",
              test_item: "Visual",
              description: "Confirmed group-one description",
              section: "6.1",
              method: "EIA-364-18B",
              condition: "10x",
              requirement: "No damage",
            },
          ],
        },
        {
          group_key: "g2",
          group_label: "Group 2",
          sample_quantity_expression: "5",
          step_count: 1,
          steps: [
            {
              sequence: 1,
              raw_token: "1",
              test_item: "Visual",
              section: "6.1",
              method: "EIA-364-18B",
              condition: "10x",
              requirement: "No damage",
            },
          ],
        },
      ],
    });
    render(
      <ProjectWorkbenchMatrixProjectionPanel
        projectId="P1"
        onTokenSelect={onTokenSelect}
      />
    );

    await waitFor(() => {
      expect(apiMocks.fetchConfirmedMatrixTestRecordPreview).toHaveBeenCalledWith("P1");
    });
    await screen.findByRole("columnheader", { name: "Group 1" });
    expect(screen.queryByRole("button", { name: "Matrix" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Test record" })).toBeNull();
    expect(screen.queryByText("Authority Change History")).toBeNull();
    expect(screen.queryByRole("button", { name: "Generate Test Record Draft" })).toBeNull();
    expect(screen.queryByText("Confirmed: cm-1")).toBeNull();
    expect(screen.queryByText("Rows: 1")).toBeNull();
    expect(screen.queryByText("Tokens: 2")).toBeNull();
    expect(screen.queryByText("Not started")).toBeNull();
    expect(screen.queryByText("In progress")).toBeNull();
    expect(screen.queryByText("Pass")).toBeNull();
    expect(screen.queryByText("Failed")).toBeNull();
    expect(screen.getByRole("columnheader", { name: "Group 1" })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Group 2" })).toBeTruthy();
    expect(screen.queryByRole("columnheader", { name: "Seq" })).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "Section" })).toBeNull();
    expect(screen.queryByText("Samples: 3")).toBeNull();
    expect(screen.queryByText("Samples: 5")).toBeNull();
    expect(screen.getByText("Sample sizes")).toBeTruthy();
    expect(screen.queryByText("Estimated completion date")).toBeNull();
    expect(screen.getByText("Status")).toBeTruthy();
    const sampleSizesRow = screen.getByText("Sample sizes").closest("tr");
    expect(sampleSizesRow).toBeTruthy();
    expect(within(sampleSizesRow as HTMLElement).getByText("3")).toBeTruthy();
    expect(within(sampleSizesRow as HTMLElement).getByText("5")).toBeTruthy();
    expect(screen.queryByText("Not scheduled")).toBeNull();
    expect(await screen.findAllByRole("checkbox", {name: /completed/i})).toHaveLength(2);
    const groupOne = screen.getByRole("checkbox", {name: "Group 1 completed"}) as HTMLInputElement;
    await waitFor(() => expect(groupOne.disabled).toBe(false));
    apiMocks.updateGroupCompletion.mockResolvedValue({confirmed_matrix_id: "cm-1", groups: [
      {group_key: "g1", group_label: "Group 1", completed: true, needs_review: false},
      {group_key: "g2", group_label: "Group 2", completed: false, needs_review: false},
    ], completed_count: 1, total_count: 2});
    fireEvent.click(groupOne);
    await waitFor(() => expect(groupOne.checked).toBe(true));
    expect(apiMocks.updateGroupCompletion).toHaveBeenCalledWith("P1", "g1", "cm-1", {completed: true});
    expect(screen.queryByText("Review required")).toBeNull();
    expect(screen.queryByText("Reopened / retest")).toBeNull();

    const tokens = screen.getAllByRole("button", { name: "1" });
    fireEvent.click(tokens[0]);
    expect(screen.queryByLabelText("Record Step Workspace")).toBeNull();
    expect(screen.queryByText("Selected token: Group 1 / 1")).toBeNull();
    expect(onTokenSelect.mock.calls.length).toBeGreaterThanOrEqual(2);
    const lastCall = onTokenSelect.mock.calls[onTokenSelect.mock.calls.length - 1];
    expect(lastCall[0].description).toBe("Confirmed group-one description");
    expect(lastCall?.[0]?.groupLabel).toBe("Group 1");
    expect(lastCall?.[0]?.rawToken).toBe("1");
  });



  it("blocks closing the project until local notes and the in-flight save are resolved", async () => {
    descriptionPreview();
    const guard = {current:null};
    const close = vi.fn();
    const user = userEvent.setup();
    let complete!: (value:unknown)=>void;
    apiMocks.updateGroupCompletion.mockReturnValueOnce(new Promise(resolve => {complete=resolve;}));
    render(<GroupEditGuard.Provider value={guard}>
      <ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>
      <ProjectWorkbenchCloseConfirmation lifecycleActions={{canClose:true} as never} lifecycleBusy={false}
        projectIdentity="P1" projectReference="P1" outputStatusSummary={null} onCloseProject={close}/>
    </GroupEditGuard.Provider>);
    const note = await screen.findByRole("textbox",{name:"Group 1 description"});
    const action = screen.getByRole("button",{name:"Close project"});
    await user.type(note,"Keep this");
    await user.click(action);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(note).toHaveProperty("value","Keep this");
    await user.click(screen.getByRole("button",{name:"Save Group 1 description"}));
    await user.click(action);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(close).not.toHaveBeenCalled();
    await act(async () => complete({confirmed_matrix_id:"cm-1",groups:[
      {group_key:"g1",group_label:"Group 1",description:"Keep this",completed:false}]}));
    await user.click(action);
    await user.click(within(screen.getByRole("dialog")).getByRole("button",{name:"Close project"}));
    expect(close).toHaveBeenCalledWith("completed","");
  });

  it("retains local notes when another group save brings a concurrent server change", async () => {
    descriptionPreview();
    const user = userEvent.setup();
    apiMocks.updateGroupCompletion.mockResolvedValue({confirmed_matrix_id:"cm-1",groups:[
      {group_key:"g1",group_label:"Group 1",completed:false,description:"Other window"},
      {group_key:"g2",group_label:"Group 2",completed:true},
    ]});
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const note = await screen.findByRole("textbox",{name:"Group 1 description"});
    await user.type(note,"Local observation");
    const other = screen.getByRole("checkbox",{name:"Group 2 completed"});
    await user.click(other);
    await waitFor(() => expect(other).toHaveProperty("checked",true));
    expect(note).toHaveProperty("value","Local observation");
    expect(screen.getByText(/Other window/)).toBeTruthy();
    expect(screen.getByRole("checkbox",{name:"Group 1 completed"})).toHaveProperty("disabled",true);
    await user.click(screen.getByRole("button",{name:"Revert Group 1 description"}));
    expect(note).toHaveProperty("value","Other window");
    expect(apiMocks.updateGroupCompletion).toHaveBeenCalledTimes(1);
  });

  function progressPreview(matrix = "cm-1", tokens = ["3", "3(a)", "4", "5", "6", "7"]) {
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P1", confirmed_matrix_id: matrix, preview_status: "ready",
      groups: [{group_key:"g1",group_label:"Group 1",sample_quantity_expression:"3+3",step_count:tokens.length,
        steps:tokens.map(raw_token => ({sequence:parseInt(raw_token),raw_token,confirmed_group_id:"ga",
          confirmed_row_id:"r1",report_step_token:raw_token,test_item:"Visual",section:"6",method:"Inspect",
          condition:"10x",requirement:"No damage"}))}],
    });
    const base = {group_id:"ga", row_id:"r1", basis:"none", result:"OK"};
    const summary = {project_id:"P1",matrix_id:matrix,rows:[
      {...base,step_token:"3",decision:{outcome:"pass"}},
      {...base,step_token:"3(a)",decision:{outcome:"fail"}},
      {...base,step_token:"4",decision:null,comment:"Pass"},
      {...base,step_token:"5",decision:null,suggestion_id:"auto"},
      {...base,step_token:"6",decision:{outcome:"pending"}},
      {...base,step_token:"7",decision:{outcome:"pass"},basis:"old-word"},
    ]};
    apiMocks.getWorksheetDrafts.mockResolvedValue(summary);
    return summary;
  }

  it("refreshes Tested on return without losing the exact step or filter, independent of decisions, text and completion", async () => {
    bindRuntime({schema_version:1,environment:"development",instance_id:"test",default_output_paths:{}});
    progressPreview("cm-1", ["3","3(a)","4"]);
    const key = {group_id:"ga",row_id:"r1"};
    const row = {...key,step_token:"3(a)"};
    const before = {project_id:"P1",matrix_id:"cm-1",revision:1,rows:[
      {...row,state:"tested"}, {...key,step_token:"3",state:"not_tested"}, {...key,step_token:"4",state:"unknown"},
    ]};
    apiMocks.getTested.mockResolvedValue(before);
    apiMocks.getWorksheetDrafts.mockResolvedValue({...before,rows:[
      {...key,step_token:"3",word_state:"written",decision:{outcome:"fail"}},
      {...key,step_token:"4",result:"20N~30N",comment:"Pass",basis:"word",body_written:true,decision:null},
    ]});
    const open = vi.fn();
    const view = <LaunchWorksheet.Provider value={open}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>;
    const page = render(view);
    await screen.findByText("1/3 tested · 1 unknown");
    expect(screen.getByText(/1 decision · 0 drafts/)).toBeTruthy();
    expect(screen.getByText(/2 written to Word/)).toBeTruthy();
    expect(screen.getByText(/0\/2 groups completed/)).toBeTruthy();
    const token = (name:string) => screen.getByRole("button",{name});
    expect(token("4").getAttribute("aria-description")).toContain("Written to Word");
    expect(token("3").getAttribute("aria-description")).toContain("Not tested");
    fireEvent.change(screen.getByRole("combobox"),{target:{value:"tested"}});
    expect(screen.queryByRole("button",{name:"3"})).toBeNull();
    fireEvent.click(token("3(a)"));
    expect(open).toHaveBeenCalledWith({projectId:"P1",matrix:"cm-1",group:"ga",row:"r1",token:"3(a)"});
    page.unmount();

    apiMocks.getTested.mockResolvedValue({...before,revision:2,rows:[{...row,state:"not_tested"},...before.rows.slice(1)]});
    render(view);
    await screen.findByText("0/3 tested · 1 unknown");
    expect(screen.getByRole("combobox")).toHaveProperty("value","tested");
    expect(document.activeElement).toBe(token("3(a)"));
    expect(screen.getByText(/outside the filter/)).toBeTruthy();
    expect(screen.getByText(/2 written to Word/)).toBeTruthy();
    expect(screen.getByText(/1 decision · 0 drafts/)).toBeTruthy();
  });

  it("keeps a Tested record visible but flags only the blocked step for review after N/A", async () => {
    bindRuntime({schema_version:1,environment:"development",instance_id:"test",default_output_paths:{}});
    progressPreview("cm-1",["3","3(a)"]);
    const identity = {project_id:"P1",matrix_id:"cm-1"};
    const base = {group_id:"ga",row_id:"r1"};
    const blocked = "Marked not applicable. Review this step before marking it Tested.";
    const rows = [{...base,step_token:"3"}, {...base,step_token:"3(a)"}];
    apiMocks.getWorksheetDrafts.mockResolvedValue({...identity,rows:rows.map((row,i) => ({
      ...row, basis:"none", decision:{outcome:i ? "not_applicable" : "pass"},
    }))});
    apiMocks.getTested.mockResolvedValue({...identity,revision:2,rows:[
      {...rows[0],state:"tested"},{...rows[1],state:"tested",blocked},
    ]});
    const open = vi.fn();
    render(<LaunchWorksheet.Provider value={open}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>);
    await screen.findByText("2/2 tested · 1 conflict");
    fireEvent.click(screen.getByRole("button",{name:"1 to review"}));
    expect(screen.queryByRole("button",{name:"3"})).toBeNull();
    const target = screen.getByRole("button",{name:"3(a)"});
    expect(target.getAttribute("aria-description")).toContain(blocked);
    fireEvent.click(target);
    expect(open).toHaveBeenCalledWith({projectId:"P1",matrix:"cm-1",group:"ga",row:"r1",token:"3(a)"});
    act(()=>publishTested({...identity,revision:3,rows:[
      {...rows[0],state:"tested"},{...rows[1],state:"not_tested",blocked},
    ]}));
    expect(screen.getByText("1/2 tested")).toBeTruthy();
    expect(screen.queryByRole("button",{name:"1 to review"})).toBeNull();
  });

  it("keeps the latest Tested progress when a focus refresh races another tab", async () => {
    progressPreview("cm-1", ["3(a)"]);
    const identity = {project_id:"P1",matrix_id:"cm-1"};
    const row = {group_id:"ga",row_id:"r1",step_token:"3(a)"};
    const initial:TestedSnapshot = {...identity, revision:0, rows:[{...row,state:"unknown"}]};
    const latest:TestedSnapshot = {...identity, revision:2, rows:[{...row,state:"tested"}]};
    let finish!: () => void;
    apiMocks.getTested.mockResolvedValueOnce(initial).mockReturnValueOnce(new Promise(resolve => {
      finish = () => resolve(initial);
    }));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    await screen.findByText("0/1 tested · 1 unknown");
    fireEvent(window,new Event("focus"));
    const notify = (detail:TestedSnapshot) => act(()=>publishTested(detail));
    notify(latest);
    notify({...initial,revision:1});
    notify({...initial,revision:3,matrix_id:"other"});
    notify({...initial,revision:4,project_id:"other"});
    await act(async () => finish());
    expect(screen.getByText("1/1 tested")).toBeTruthy();
    apiMocks.getTested.mockRejectedValueOnce(new Error("Unavailable"));
    fireEvent(window,new Event("focus"));
    await screen.findByText("Tested unavailable");
    expect(screen.getByRole("button",{name:"3(a)"}).getAttribute("aria-description")).toContain("Execution unknown");
    apiMocks.getTested.mockResolvedValueOnce({...identity,revision:3,rows:[{...row,state:"not_tested"}]});
    fireEvent(window,new Event("focus"));
    await screen.findByText("0/1 tested");
  });

  it("keeps recorded decisions, suggestions and incomplete execution distinct, even on completed groups", async () => {
    const summary = progressPreview();
    let deliver!: () => void;
    apiMocks.getWorksheetDrafts.mockReturnValueOnce(new Promise(resolve => {
      deliver = () => resolve(summary);
    }));
    apiMocks.getGroupCompletion.mockResolvedValue({confirmed_matrix_id:"cm-1", groups:[
      {group_key:"g1",group_label:"Group 1",completed:true,needs_review:true},
    ]});
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" matrixId="cm-1" lifecycle={null}/>);
    await screen.findByText("Review needed");
    expect(apiMocks.getProjectLifecycle).not.toHaveBeenCalled();
    expect(screen.getByRole("checkbox")).toHaveProperty("disabled", true);
    expect(screen.getByText(/0\/1 group completed/i)).toBeTruthy();
    const token = (name:string) => screen.getByRole("button",{name});
    // Group completion may arrive before the independent Chapter 6 overview.
    await waitFor(() => expect(apiMocks.getWorksheetDrafts).toHaveBeenCalledOnce());
    expect(token("3").getAttribute("aria-description")).toContain("Chapter 6 · Unknown");
    await act(async () => deliver());
    for (const [step,report] of [["3","Recorded Pass"],["3(a)","Recorded Fail"],["4","Draft"],
       ["5","Suggestion"],["6","Pending"],["7","Check Word"]]) {
      expect(token(step).getAttribute("aria-description")).toContain("Execution unknown");
      expect(token(step).getAttribute("aria-description")).toContain(report);
    }
    fireEvent.focus(token("3"));
    expect(await screen.findByText("10x")).toBeTruthy();
    expect(screen.getByText("No damage")).toBeTruthy();
    expect(screen.getByText("Inspect")).toBeTruthy();
    fireEvent.keyDown(token("3"), {key:"Escape"});
    expect(screen.queryByText("10x")).toBeNull();
  });


  it("checks evidence only on demand and preserves the same origin and note guard for full Report", async () => {
    bindRuntime({schema_version:1,environment:"development",instance_id:"test",default_output_paths:{}});
    progressPreview();
    apiMocks.getReportCoverage.mockResolvedValue({matrix_id:"cm-1",pending_mappings:[],rows:[
      {group_id:"ga",row_id:"r1",step_token:"3(a)",status:"missing",reasons:[],result_ids:[]},
    ]});
    const proto = HTMLDialogElement.prototype;
    const original = {showModal:proto.showModal,close:proto.close};
    Object.assign(proto,{showModal(this:HTMLDialogElement){this.open=true;},close(this:HTMLDialogElement){this.open=false;}});
    const launch = vi.fn();
    try {
      const user = userEvent.setup();
      render(<LaunchWorksheet.Provider value={launch}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>);
      const note = await screen.findByRole("textbox",{name:"Group 1 description"});
      const token = await screen.findByRole("button",{name:"3(a)"});
      fireEvent.change(screen.getByRole("searchbox"),{target:{value:"Visual"}});
      fireEvent.change(note,{target:{value:"unsaved"}});
      expect(apiMocks.getReportCoverage).not.toHaveBeenCalled();
      for (const blocked of [true,false]) {
        if (!blocked) fireEvent.change(note,{target:{value:""}});
        fireEvent.keyDown(token,{key:"F2"});
        await user.click(await screen.findByRole("link",{name:"View this step in Report Workspace"}));
        expect(launch).toHaveBeenCalledTimes(blocked ? 0 : 1);
      }
      expect(launch).toHaveBeenCalledWith({projectId:"P1",matrix:"cm-1",group:"ga",row:"r1",token:"3(a)"});
      expect(history.state.worksheetOrigin.view.search).toBe("Visual");
    } finally { Object.assign(proto,original); }
  });

  it("names one worksheet draft without implying a decision", async () => {
    progressPreview("cm-1",["4"]);
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    expect(await screen.findByText(/0 decisions · 1 draft$/)).toBeTruthy();
    expect(screen.getByText("1 step")).toBeTruthy();
  });

  it("still finds a recorded Fail and Pending that require Word review and distinguishes specialist links", async () => {
    progressPreview();
    const base = {group_id:"ga",row_id:"r1",basis:"old",result:"As recorded"};
    apiMocks.getWorksheetDrafts.mockResolvedValue({project_id:"P1",matrix_id:"cm-1",
      blocked:[{group_id:"ga",row_id:"r1",step_token:"4"}],rows:[
        {...base,step_token:"3",decision:{outcome:"fail"}},
        {...base,step_token:"3(a)",decision:{outcome:"pending"}},
    ]});
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const filter = await screen.findByRole("combobox");
    await waitFor(() => expect(screen.getByRole("button",{name:"4"}).getAttribute("aria-description")).toContain("Check mapping"));
    for (const [value,name,label] of [["fail","3","Recorded Fail"],["pending","3(a)","Pending"]]) {
      fireEvent.change(filter,{target:{value}});
      const row = screen.getByRole("button",{name});
      expect(row.getAttribute("aria-description")).toContain(label+" · Check Word");
    }
    fireEvent.change(filter,{target:{value:"signed"}});
    expect(screen.getByText(/No matches/)).toBeTruthy();
  });

  it("restores search, filter and exact suffix even if a new decision removes the row from that filter", async () => {
    bindRuntime({schema_version:1,environment:'development',instance_id:'test',default_output_paths:{}});
    progressPreview();
    const open = vi.fn();
    const view = <LaunchWorksheet.Provider value={open}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>;
    const page = render(view);
    const search = await screen.findByRole("searchbox");
    const note = screen.getByRole("textbox",{name:"Group 1 description"});
    fireEvent.change(note,{target:{value:"Still here"}});
    fireEvent.change(search,{target:{value:"not found"}});
    expect(screen.queryByRole("button",{name:"3(a)"})).toBeNull();
    expect(screen.getByDisplayValue("Still here")).toBe(note);
    fireEvent.change(note,{target:{value:""}});
    fireEvent.change(search,{target:{value:"10x"}});
    fireEvent.change(screen.getByRole("combobox"),{target:{value:"fail"}});
    expect(screen.queryByRole("button",{name:"3"})).toBeNull();
    fireEvent.click(await screen.findByRole("button",{name:"3(a)"}));
    expect(open).toHaveBeenCalledTimes(1);
    page.unmount();
    apiMocks.getWorksheetDrafts.mockResolvedValue({project_id:"P1",matrix_id:"cm-1",rows:[]});
    const returned = render(view);
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button",{name:"3(a)"})));
    expect(screen.getByRole("searchbox")).toHaveProperty("value","10x");
    expect(screen.getByRole("combobox")).toHaveProperty("value","fail");
    expect(screen.getByText(/outside the filter/)).toBeTruthy();
    returned.unmount();
    progressPreview("cm-2");
    render(view);
    await screen.findByText(/previous step is no longer unique|Matrix changed since/);
    expect(screen.getByRole("searchbox")).toHaveProperty("value","");
    expect(screen.getByRole("combobox")).toHaveProperty("value","all");
    expect(open).toHaveBeenCalledTimes(1);
  });

  it("does not open an ambiguous target or reuse another matrix's draft", async () => {
    bindRuntime({schema_version:1,environment:'development',instance_id:'test',default_output_paths:{}});
    progressPreview("cm-1",["3", "3", "3(a)"]);
    apiMocks.getWorksheetDrafts.mockResolvedValue({project_id:"P1",matrix_id:"other",rows:[]});
    const open=vi.fn();
    render(<LaunchWorksheet.Provider value={open}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>);
    fireEvent.click((await screen.findAllByRole("button",{name:"3"}))[0]);
    expect(open).not.toHaveBeenCalled();
    expect(screen.getByRole("button",{name:"3(a)"}).getAttribute("aria-description")).toContain("Unknown");
  });

  it("selects the first available Matrix step by default", async () => {
    const onTokenSelect = vi.fn();
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P1",
      confirmed_matrix_id: "cm-1",
      preview_status: "ready",
      groups: [
        {
          group_key: "g1",
          group_label: "Group 1",
          sample_quantity_expression: "3",
          step_count: 2,
          steps: [
            {
              sequence: 2,
              raw_token: "2",
              test_item: "LLCR",
              section: "6.1",
              method: "EIA-364-23",
              condition: "",
              requirement: "Initial resistance",
            },
          ],
        },
        {
          group_key: "g2",
          group_label: "Group 2",
          sample_quantity_expression: "5",
          step_count: 1,
          steps: [
            {
              sequence: 1,
              raw_token: "1",
              test_item: "Visual",
              section: "6.1",
              method: "EIA-364-18B",
              condition: "10x",
              requirement: "No damage",
            },
          ],
        },
      ],
    });

    render(
      <ProjectWorkbenchMatrixProjectionPanel
        projectId="P1"
        onTokenSelect={onTokenSelect}
      />
    );

    await waitFor(() => {
      expect(onTokenSelect).toHaveBeenCalledWith(
        expect.objectContaining({
          groupLabel: "Group 2",
          rawToken: "1",
          testItem: "Visual",
        })
      );
    });
    expect(screen.getByRole("button", { name: "1" }).className).toContain(
      "is-selected"
    );
  });

  it("renders not-ready state for missing active confirmed matrix", async () => {
    apiMocks.getGroupCompletion.mockRejectedValue(new ApiRequestError("Not Found", 404, null));
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockRejectedValue(
      new ApiRequestError("Not Found", 404, null)
    );

    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);

    expect(
      await screen.findByText("No active confirmed matrix yet. Confirm Matrix authority first.")
    ).toBeTruthy();
    expect(screen.queryByText("Group completion is unavailable.")).toBeNull();
    expect(screen.queryByRole("button", { name: "Test record" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Generate Test Record Draft" })).toBeNull();
  });

  it("keeps transient projection loading copy hidden", async () => {
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockImplementation(
      () => new Promise(() => {})
    );

    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);

    await act(async () => {});
    expect(screen.getByLabelText("Matrix Projection").getAttribute("aria-busy")).toBe("true");
    expect(screen.queryByText("Loading Matrix projection...")).toBeNull();
  });

  it("merges same row context across groups even when token sequence differs", async () => {
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P1",
      confirmed_matrix_id: "cm-1",
      preview_status: "ready",
      groups: [
        {
          group_key: "g1",
          group_label: "Group 1",
          sample_quantity_expression: "3",
          step_count: 1,
          steps: [
            {
              sequence: 1,
              raw_token: "1",
              test_item: "Visual",
              section: "6.1",
              method: "EIA-364-18B",
              condition: "10x",
              requirement: "No damage",
            },
          ],
        },
        {
          group_key: "g2",
          group_label: "Group 2",
          sample_quantity_expression: "5",
          step_count: 1,
          steps: [
            {
              sequence: 3,
              raw_token: "3",
              test_item: "Visual",
              section: "6.1",
              method: "EIA-364-18B",
              condition: "10x",
              requirement: "No damage",
            },
          ],
        },
      ],
    });

    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);

    await screen.findByRole("columnheader", { name: "Group 1" });
    expect(screen.queryByRole("button", { name: "Matrix" })).toBeNull();
    const table = await screen.findByRole("table");
    const visualRows = within(table).getAllByRole("row").filter((row) => within(row).queryByText("Visual"));
    expect(visualRows).toHaveLength(1);
    expect(screen.getAllByText("Visual")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "1" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "3" })).toBeTruthy();
  });

  it('activates the full identity only on click/Enter and protects the group draft', async () => {
    bindRuntime({schema_version:1,environment:'development',instance_id:'test',default_output_paths:{}});
    history.replaceState({other:'retained'},'', '/projects/P1?batch=selected');
    const user = userEvent.setup();
    const open = vi.fn();
    const link = {projectId:'P1',matrix:'cm-1',group:'ga',row:'r1',token:'3(a)'};
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P1", confirmed_matrix_id: "cm-1", preview_status: "ready",
      groups: [{group_key:"g1",group_label:"Group 1",sample_quantity_expression:"3",step_count:2,
        steps:['3','3(a)'].map(raw_token => ({sequence:3,raw_token,confirmed_group_id:'ga',
          confirmed_row_id:'r1',report_step_token:raw_token,test_item:"Visual",section:"6",method:"View",condition:"",requirement:""}))}],
    });
    const view = <LaunchWorksheet.Provider value={open}>
      <ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>
    </LaunchWorksheet.Provider>;
    const page = render(view);
    const target = await screen.findByRole('button',{name:'3(a)'});
    act(() => target.focus());
    await user.hover(target);
    await user.keyboard(' ');
    expect(open).not.toHaveBeenCalled();
    const note = screen.getByRole('textbox',{name:'Group 1 description'}) as HTMLTextAreaElement;
    fireEvent.change(note,{target:{value:'Keep this draft'}});
    await user.click(target);
    expect(open).not.toHaveBeenCalled();
    expect(note.value).toBe('Keep this draft');
    expect(apiMocks.updateGroupCompletion).not.toHaveBeenCalled();
    fireEvent.change(note,{target:{value:''}});
    await user.click(target);
    expect(open).toHaveBeenCalledWith(link);
    expect(history.state.other).toBe('retained');
    expect(location.search).toBe('?batch=selected');
    page.unmount();
    render(view);
    const returned = await screen.findByRole('button',{name:'3(a)'});
    await waitFor(() => expect(document.activeElement).toBe(returned));
    expect(open).toHaveBeenCalledTimes(1);
    await user.keyboard('{Enter}');
    expect(open).toHaveBeenCalledTimes(2);
    expect(open).toHaveBeenLastCalledWith(link);
  });

  it("retains the full suffix even if the preview has no deep-link identity", async () => {
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P1",
      confirmed_matrix_id: "cm-1",
      preview_status: "ready",
      groups: [
        {
          group_key: "g1",
          group_label: "Group 1",
          sample_quantity_expression: "3",
          step_count: 1,
          steps: [
            {
              sequence: 3,
              raw_token: "3(a)",
              test_item: "Durability",
              section: "8.1",
              method: "EIA-364-09",
              condition: "",
              requirement: "No damage",
            },
          ],
        },
      ],
    });

    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);

    await screen.findByRole("columnheader", { name: "Group 1" });
    expect(screen.getByRole("button", { name: "3(a)" })).toBeTruthy();
  });

  it("keeps LLCR in one row when step requirements differ", async () => {
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P1",
      confirmed_matrix_id: "cm-1",
      preview_status: "ready",
      groups: [
        {
          group_key: "g1",
          group_label: "Group 1",
          sample_quantity_expression: "3",
          step_count: 2,
          steps: [
            {
              sequence: 2,
              raw_token: "2",
              test_item: "LLCR",
              section: "6.1",
              method: "EIA-364-23",
              condition: "",
              requirement: "≤ 20mΩ",
            },
            {
              sequence: 5,
              raw_token: "5",
              test_item: "LLCR",
              section: "6.1",
              method: "EIA-364-23",
              condition: "",
              requirement: "Initial ≤ 20mΩ",
            },
          ],
        },
      ],
    });

    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);

    const table = await screen.findByRole("table");
    const llcrRows = within(table).getAllByRole("row").filter((row) => within(row).queryByText("LLCR"));
    expect(llcrRows).toHaveLength(1);
    expect(within(llcrRows[0]).getByRole("button", { name: "2" })).toBeTruthy();
    expect(within(llcrRows[0]).getByRole("button", { name: "5" })).toBeTruthy();
  });

  it("renders empty state for active matrix with no previewable tokens", async () => {
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P1",
      confirmed_matrix_id: "cm-1",
      preview_status: "empty",
      groups: [],
    });

    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);

    expect(
      await screen.findByText("Active confirmed matrix found, but no previewable Matrix tokens are available.")
    ).toBeTruthy();
  });

  it("renders error state for unexpected API failure", async () => {
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockRejectedValue(
      new Error("boom")
    );

    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);

    expect(
      await screen.findByText("Unable to load Matrix projection. Try again after confirming Matrix authority.")
    ).toBeTruthy();
  });
});
