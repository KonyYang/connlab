import {bindRuntime,clearRuntimeBinding} from '../../runtimeEnvironment';
import {CaptureMatrixView, LaunchWorksheet} from './worksheetNavigation';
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

const counts={total:1,applicable:1,tested:0,eligible:1,unknown:1,not_tested:0,not_applicable:0,incomplete:0,
  conflict:0,verified_pass:0,verified_fail:0,reported_fail:0,review_required:0,historical:0,na_groups:0,pending_review:1};
const initial={group_key:"g1",group_id:"ga",group_label:"Group 1",completed:false,status:"unknown",summary:counts,
  needs_review:false,description:null,event_id:null,steps:[]};
const snapshot=(overrides={})=>({project_id:"P1",confirmed_matrix_id:"cm-1",revision:0,summary:counts,groups:[initial],
  completed_count:0,total_count:1,...overrides});
const saved=(description:string,event_id="e1")=>snapshot({groups:[{...initial,description,event_id}]});
const saveNote=()=>fireEvent.click(screen.getByRole("button",{name:"Save note"}));
async function editNote() {
  fireEvent.click(await screen.findByRole("button",{name:/Group 1 ·/}));
  fireEvent.click(await screen.findByRole("button",{name:"Edit note"}));
  return screen.getByRole("textbox",{name:"Group 1 description"}) as HTMLTextAreaElement;
}
const proto=HTMLDialogElement.prototype;
const original={showModal:proto.showModal,close:proto.close};

describe("ProjectWorkbenchMatrixProjectionPanel", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    apiMocks.getTested.mockResolvedValue({project_id:"P1",matrix_id:"cm-1",revision:0,rows:[]});
    apiMocks.getWorksheetDrafts.mockResolvedValue({project_id:"P1", matrix_id:"cm-1", rows:[]});
    apiMocks.getProjectLifecycle.mockResolvedValue({readonly: false, registry_state: "active"});
    Object.assign(proto,{showModal(this:HTMLDialogElement){this.open=true;},close(this:HTMLDialogElement){this.open=false;}});
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot());
  });
  function descriptionPreview() {
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P1", confirmed_matrix_id: "cm-1", preview_status: "ready",
      groups: [{group_key: "g1", group_label: "Group 1", sample_quantity_expression: "3", step_count: 1,
        steps: [{sequence: 1, raw_token: "1", test_item: "Visual", section: "6.1", method: "Visual", condition: "", requirement: ""}]}],
    });
  }

  it.each([
    {status:"check_matrix",total:0,na_groups:0,label:"Check Matrix"},
    {status:"not_applicable",total:1,na_groups:1,label:"Not applicable"},
  ])("distinguishes no reliable steps from an all-N/A Matrix · $status",async({status,total,na_groups,label})=>{
    descriptionPreview();
    const summary={...counts,total,applicable:0,eligible:0,unknown:0,not_applicable:total,na_groups};
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({summary,total_count:1-na_groups,groups:[{...initial,status,summary}]}));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const progress=within(await screen.findByLabelText("Matrix progress"));
    expect(progress.getByText(label)).toBeTruthy();
    expect(progress.queryByText("0/0 tested")).toBeNull();
  });

  it("opens the same group details from a keyboard-accessible heading without intercepting steps",async()=>{
    progressPreview("cm-1",["3"]);
    const user=userEvent.setup();
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const header=await screen.findByRole("columnheader",{name:"Group 1"});
    const trigger=await within(header).findByRole("button",{name:"Open Test Status for Group 1"});
    trigger.focus();
    await user.keyboard("{Enter}");
    const dialog=screen.getByRole("dialog",{name:"Group 1 · Test Status"});
    expect(within(dialog).getByRole("button",{name:"Edit note"})).toBeTruthy();
    expect(screen.getByRole("button",{name:"3"})).toBeTruthy();
    expect(screen.getAllByRole("button",{name:/^Group 1 ·/})).toHaveLength(1);
    expect(apiMocks.updateGroupCompletion).not.toHaveBeenCalled();
  });

  it("leaves headings static for groups without a reliable Matrix identity",async()=>{
    descriptionPreview();
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({groups:[{...initial,status:"check_matrix"}]}));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    await screen.findByRole("button",{name:/Group 1 · Check Matrix/});
    const header=screen.getByRole("columnheader",{name:"Group 1"});
    expect(within(header).queryByRole("button")).toBeNull();
  });

  it("saves description explicitly without changing completion and retains failed drafts", async () => {
    descriptionPreview();
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);
    const description = await editNote();
    await waitFor(() => expect(description.disabled).toBe(false));
    expect(description.maxLength).toBe(2000);
    expect(screen.getByRole("button",{name:"Save note"})).toHaveProperty("disabled",true);
    fireEvent.change(description, {target: {value: "Waiting for inspection"}});
    fireEvent.blur(description);
    expect(apiMocks.updateGroupCompletion).not.toHaveBeenCalled();
    apiMocks.updateGroupCompletion.mockRejectedValueOnce(new Error("offline"));
    fireEvent.click(screen.getByRole("button", {name: "Save note"}));
    await screen.findByRole("alert");
    expect(description.value).toBe("Waiting for inspection");
    expect(screen.queryByRole("checkbox")).toBeNull();
    apiMocks.updateGroupCompletion.mockResolvedValue(saved("Waiting for inspection"));
    saveNote();
    await screen.findByText("Waiting for inspection");
    expect(apiMocks.updateGroupCompletion).toHaveBeenLastCalledWith("P1","g1","cm-1",{description:"Waiting for inspection",expected_event_id:null});
    fireEvent.click(screen.getByRole("button",{name:"Edit note"}));
    fireEvent.click(screen.getByRole("button",{name:"Clear note"}));
    apiMocks.updateGroupCompletion.mockResolvedValue(saved("","e2"));
    saveNote();
    await screen.findByRole("button",{name:"Edit note"});
    expect(apiMocks.updateGroupCompletion).toHaveBeenLastCalledWith("P1","g1","cm-1",{description:"",expected_event_id:"e1"});
    expect(screen.queryByText("Waiting for inspection")).toBeNull();
  });

  it.each([{readonly: true, registry_state: "active"}, {readonly: false, registry_state: "trash"}])("disables descriptions when the project cannot be edited: %j", async (lifecycle) => {
    descriptionPreview();
    apiMocks.getProjectLifecycle.mockResolvedValue(lifecycle);
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);
    fireEvent.click(await screen.findByRole("button",{name:/Group 1 ·/}));
    expect(screen.queryByRole("button",{name:"Edit note"})).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("retains a draft when the save response belongs to a changed Matrix", async () => {
    descriptionPreview();
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);
    const description = await editNote();
    await waitFor(() => expect(description.disabled).toBe(false));
    fireEvent.change(description, {target: {value: "Unsaved review"}});
    apiMocks.updateGroupCompletion.mockResolvedValue({confirmed_matrix_id: "cm-2", groups: [
      {group_key: "g1", group_label: "Group 1", completed: true, description: "Different Matrix"},
    ]});
    fireEvent.click(screen.getByRole("button", {name: "Save note"}));
    await screen.findByText("Matrix changed. Refresh the project before saving again.");
    expect(description.value).toBe("Unsaved review");
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("ignores a late save after switching project", async () => {
    descriptionPreview();
    const {rerender} = render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" />);
    const description = await editNote();
    await waitFor(() => expect(description.disabled).toBe(false));
    fireEvent.change(description, {target: {value: "Old project draft"}});
    let finish!: (value: unknown) => void;
    apiMocks.updateGroupCompletion.mockReturnValue(new Promise((resolve) => {finish = resolve;}));
    fireEvent.click(screen.getByRole("button", {name: "Save note"}));
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P2", confirmed_matrix_id: "cm-2", preview_status: "empty", groups: [],
    });
    apiMocks.getGroupCompletion.mockResolvedValue({...saved("New project note"),project_id:"P2",confirmed_matrix_id:"cm-2"});
    rerender(<ProjectWorkbenchMatrixProjectionPanel projectId="P2" />);
    fireEvent.click(await screen.findByRole("button",{name:/Group 1 ·/}));
    await act(async()=>finish(saved("Old saved response")));
    expect(screen.getByText("New project note")).toBeTruthy();
    expect(screen.queryByRole("checkbox")).toBeNull();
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
    expect(onTokenSelect.mock.calls).toEqual([[null]]);
    const tokens = ["1", "2", "3", "4", "5", "6"].map(number => screen.getByRole("button", { name: number }));
    expect(tokens.every(token => !token.classList.contains("is-selected"))).toBe(true);
    for (const [index, token] of tokens.entries()) {
      const number = String(index + 1);
      fireEvent.click(token);
      expect(tokens.filter(item => item.classList.contains("is-selected"))).toEqual([token]);
      expect(onTokenSelect).toHaveBeenLastCalledWith(expect.objectContaining({
        rawToken: number, statusTone: "unknown",
      }));
    }
  });

  afterEach(() => {
    cleanup();
    Object.assign(proto,original);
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
    expect(screen.queryByRole("button",{name:"Failed"})).toBeNull();
    expect(screen.getByRole("columnheader", { name: "Group 1" })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Group 2" })).toBeTruthy();
    expect(screen.queryByRole("columnheader", { name: "Seq" })).toBeNull();
    expect(screen.queryByRole("columnheader", { name: "Section" })).toBeNull();
    expect(screen.queryByText("Samples: 3")).toBeNull();
    expect(screen.queryByText("Samples: 5")).toBeNull();
    expect(screen.getByText("Sample sizes")).toBeTruthy();
    expect(screen.queryByText("Estimated completion date")).toBeNull();
    expect(screen.getByText("Test Status")).toBeTruthy();
    const sampleSizesRow = screen.getByText("Sample sizes").closest("tr");
    expect(sampleSizesRow).toBeTruthy();
    expect(within(sampleSizesRow as HTMLElement).getByText("3")).toBeTruthy();
    expect(within(sampleSizesRow as HTMLElement).getByText("5")).toBeTruthy();
    expect(screen.queryByText("Not scheduled")).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByRole("button",{name:/Group 1 · Unknown/})).toBeTruthy();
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
    const note = await editNote();
    const action = screen.getByRole("button",{name:"Close project"});
    await user.type(note,"Keep this");
    await user.click(action);
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    expect(note).toHaveProperty("value","Keep this");
    await user.click(screen.getByRole("button",{name:"Save note"}));
    await user.click(action);
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    expect(close).not.toHaveBeenCalled();
    await act(async()=>complete(saved("Keep this")));
    await user.click(screen.getByRole("button",{name:"Close group details"}));
    await user.click(action);
    await user.click(within(screen.getByRole("dialog")).getByRole("button",{name:"Close project"}));
    expect(close).toHaveBeenCalledWith("completed","");
  });

  it("does not let an earlier focus read undo an acknowledged note with the same execution revision",async()=>{
    descriptionPreview();
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const note=await editNote();
    fireEvent.change(note,{target:{value:"New note"}});
    let finish!:()=>void;
    apiMocks.getGroupCompletion.mockReturnValueOnce(new Promise(resolve=>{finish=()=>resolve(saved("Earlier note"));}));
    fireEvent(window,new Event("focus"));
    apiMocks.updateGroupCompletion.mockResolvedValue(saved("New note","e2"));
    saveNote();
    await screen.findByText("New note");
    await act(async()=>finish());
    expect(screen.queryByText("Earlier note")).toBeNull();
    expect(screen.getByText("New note")).toBeTruthy();
  });

  it("compares concurrent notes, keeps unsaved edits, and needs explicit consent to replace", async () => {
    descriptionPreview();
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const note=await editNote();
    fireEvent.change(note,{target:{value:"Local observation"}});
    apiMocks.updateGroupCompletion.mockRejectedValueOnce(new ApiRequestError("Conflict",409,null));
    apiMocks.getGroupCompletion.mockResolvedValue(saved("Other window","remote"));
    saveNote();
    await screen.findByText(/Other window/);
    expect(note.value).toBe("Local observation");
    fireEvent.click(screen.getByRole("button",{name:"Keep mine"}));
    expect(apiMocks.updateGroupCompletion).toHaveBeenCalledTimes(1);
    apiMocks.updateGroupCompletion.mockResolvedValue(saved("Local observation","new"));
    saveNote();
    await screen.findByText("Local observation");
    expect(apiMocks.updateGroupCompletion).toHaveBeenLastCalledWith("P1","g1","cm-1",
      {description:"Local observation",expected_event_id:"remote"});
  });

  function progressPreview(matrix = "cm-1", tokens = ["3", "3(a)", "4", "5", "6", "7"]) {
    apiMocks.fetchConfirmedMatrixTestRecordPreview.mockResolvedValue({
      project_id: "P1", confirmed_matrix_id: matrix, preview_status: "ready",
      groups: [{group_key:"g1",group_label:"Group 1",sample_quantity_expression:"3+3",step_count:tokens.length,
        steps:tokens.map(raw_token => ({sequence:parseInt(raw_token),raw_token,confirmed_group_id:"ga",
          confirmed_row_id:"r1",report_step_token:raw_token,test_item:"Visual",section:"6",method:"Inspect",
          condition:"10x",requirement:"No damage"}))}],
    });
    const base = {group_id:"ga",row_id:"r1",state:"unknown",saved_result:"OK",reasons:[]};
    const steps=[
      {...base,step_token:"3",decision:"pass",verified_pass:true},
      {...base,step_token:"3(a)",decision:"fail",verified_fail:true},
      {...base,step_token:"4",draft:true},
      {...base,step_token:"5",suggestion:true,draft:true},
      {...base,step_token:"6",decision:"pending",pending:true},
      {...base,step_token:"7",word_state:"conflict",review_required:true},
    ].filter(step=>tokens.includes(step.step_token));
    const response=snapshot({confirmed_matrix_id:matrix,groups:[{...initial,steps}]});
    apiMocks.getGroupCompletion.mockResolvedValue(response);
    return steps;
  }

  it.each([
    ["in_progress","tested","◐"],
    ["not_tested","not_tested",""],
    ["unknown","unknown",""],
  ])("keeps group progress separate from individual steps: %s",async(status,state,stepIcon)=>{
    progressPreview("cm-1",["1","2"]);
    const base={group_id:"ga",row_id:"r1",reasons:[]};
    const steps=[{...base,step_token:"1",state},{...base,step_token:"2",state:status==="unknown"?"unknown":"not_tested"}];
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({groups:[{...initial,status,steps}]}));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const group=await screen.findByRole("button",{name:"Open Test Status for Group 1"});
    expect(group.textContent?.trim()).toBe("Group 1");
    expect(group.getAttribute("data-progress")).toBe(status==="in_progress"?"in_progress":"not_started");
    if (status!=="in_progress") expect(group.hasAttribute("title")).toBe(false);
    expect(screen.getByRole("button",{name:"1"}).textContent).toBe(stepIcon+"1");
    expect(screen.getByRole("button",{name:"2"}).textContent).toBe("2");
  });

  it("shows actual completion, ongoing work and matching check marks for Pass and Acceptable",async()=>{
    progressPreview("cm-1",["1","2","3(a)","4"]);
    const base={group_id:"ga",row_id:"r1",state:"tested",effective_tested:true,reasons:[]};
    const steps=[
      {...base,step_token:"1",finished:true,outcome:"acceptable",verified_pass:true,saved_comment:"Acceptable"},
      {...base,step_token:"2",finished:false,outcome:"ongoing",saved_comment:"On-going"},
      {...base,step_token:"3(a)",finished:true,outcome:"refer",saved_comment:"Refer"},
      {...base,step_token:"4",finished:true,outcome:"pass",verified_pass:true,saved_comment:"Pass"},
    ];
    const summary={...counts,total:4,applicable:4,tested:4,finished:3,unknown:0,verified_pass:2,pending_review:0};
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({summary,groups:[{...initial,summary,status:"in_progress",steps}]}));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const group=await screen.findByRole("button",{name:"Open Test Status for Group 1"});
    expect(group.textContent).toBe("Group 1");
    expect(group.getAttribute("data-progress")).toBe("in_progress");
    expect(group.getAttribute("title")?.split("\n")).toEqual([
      "Step 1 · Visual · Acceptable","Step 2 · Visual · On-going","Step 3(a) · Visual · Refer",
    ]);
    expect(screen.getByText("3/4 completed")).toBeTruthy();
    expect(screen.getByRole("button",{name:/Group 1 · In progress · 3\/4 completed/})).toBeTruthy();
    const first=screen.getByRole("button",{name:"1"});
    const pass=screen.getByRole("button",{name:"4"});
    expect(first.getAttribute("aria-description")).toContain("Acceptable");
    expect(first.textContent).toBe("✓1");
    expect(pass.textContent).toBe("✓4");
    expect(first.getAttribute("aria-description")).not.toMatch(/To confirm|To decide/);
    const ongoing=screen.getByRole("button",{name:"2"});
    expect(ongoing.textContent).toBe("◐2");
    expect(ongoing.querySelector(".wb-step-review")).toBeNull();
    expect(screen.getByRole("button",{name:"3(a)"}).textContent).toBe("●3(a)");
    fireEvent.change(screen.getByRole("combobox"),{target:{value:"remaining"}});
    expect(screen.getByRole("button",{name:"2"})).toBeTruthy();
    expect(screen.queryByRole("button",{name:"3(a)"})).toBeNull();
    fireEvent.click(group);
    const dialog=screen.getByRole("dialog");
    expect(dialog.textContent).toContain("3/4 completed");
    expect(dialog.textContent).not.toContain("Pending review");
    expect(within(dialog).getByRole("button",{name:/Step 2 ·/})).toBeTruthy();
  });

  it.each([
    ["in_progress","In progress",1,"ongoing"],["completed","Completed",2,"refer"],
  ] as const)("marks a current failure on the group number and keeps %s progress below",async(status,label,finished,other)=>{
    progressPreview("cm-1",["1","2"]);
    const base={group_id:"ga",row_id:"r1",state:"tested",effective_tested:true,reasons:[]};
    const steps=[
      {...base,step_token:"1",outcome:other,finished:other==="refer"},
      {...base,step_token:"2",outcome:"fail",finished:true,verified_fail:true,reported_fail:true},
    ];
    const summary={...counts,total:2,applicable:2,tested:2,finished,unknown:0,verified_fail:1,reported_fail:1};
    const group={...initial,summary,status,completed:status==="completed",steps};
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({summary,completed_count:Number(group.completed),groups:[group]}));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const header=await screen.findByRole("button",{name:"Open Test Status for Group 1"});
    expect(header.textContent).toBe("Group 1");
    expect(header.getAttribute("data-current-fail")).toBe("true");
    expect(header.getAttribute("aria-description")).toContain(label+" · Fail");
    expect(header.getAttribute("title")?.split("\n")).toEqual([
      "Step 2 · Visual · Fail", "Step 1 · Visual · "+(other==="refer"?"Refer":"On-going"),
    ]);
    const progress=screen.getByRole("button",{name:`Group 1 · ${label} · ${finished}/2 completed · 1 failed · 1 reported`});
    expect(progress.getAttribute("data-state")).toBe(status);
    expect(progress.textContent).toContain("× 1 failed");
    const failed=screen.getByRole("button",{name:"2"});
    expect(failed.textContent).toBe("×2");
    expect(failed.getAttribute("aria-description")).toContain("Reported failure");
    expect(screen.getByRole("button",{name:"1 reported"})).toBeTruthy();
  });

  it("keeps historical failures, active retests and unverified failure reports off the group number",async()=>{
    progressPreview("cm-1",["1","2","3","4","5"]);
    const base={group_id:"ga",row_id:"r1",state:"tested",effective_tested:true,reasons:[],finished:false};
    const steps=[
      {...base,step_token:"1",outcome:"review",verified_fail:true,retest_id:"new"},
      {...base,step_token:"2",outcome:"not_started",verified_fail:true,state:"not_tested",effective_tested:false},
      {...base,step_token:"3",outcome:"review",reported_fail:true},
      {...base,step_token:"4",outcome:"pending",previous_fail:true},
      {...base,step_token:"5",outcome:"review",retest_review:true,previous_fail:true},
    ];
    const summary={...counts,total:5,applicable:5,tested:4,finished:0,verified_fail:2,reported_fail:1};
    const group={...initial,summary,status:"retest_required",steps};
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({summary,groups:[group]}));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const header=await screen.findByRole("button",{name:"Open Test Status for Group 1"});
    expect(header.hasAttribute("data-current-fail")).toBe(false);
    expect(header.getAttribute("aria-description")).toMatch(/^Retest required/);
    expect(header.getAttribute("title")).toContain("Step 4 · Visual · Pending");
    expect(header.getAttribute("title")).not.toContain("Step 2");
    expect(screen.getByRole("button",{name:/Group 1 · Retest required · 0\/5 completed · 2 failed/})).toBeTruthy();
    for (const [index, label] of ["!1","2","!3","?4","!5"].entries()) {
      const token=screen.getByRole("button",{name:String(index+1)});
      expect(token.textContent).toBe(label);
    }
    expect(screen.getByRole("button",{name:"1"}).getAttribute("aria-description")).toContain("Retest required");
    expect(screen.getByRole("button",{name:"5"}).getAttribute("aria-description")).toContain("Review after retest");
    const key=screen.getByText("Step status");
    fireEvent.click(key);
    expect(key.parentElement?.textContent).not.toMatch(/[⚑↻◎]/);
  });

  it.each([
    ["pass", "completed", 1, null],
    ["acceptable", "completed_with_exceptions", 1, "Step 1 · Visual · Acceptable"],
    ["refer", "completed_with_exceptions", 0, "Step 1 · Visual · Refer"],
  ] as const)("colors the completed %s group while keeping its pass count",async(outcome,tone,passed,hint)=>{
    progressPreview("cm-1",["1"]);
    const steps=[{group_id:"ga",row_id:"r1",step_token:"1",state:"tested",outcome,finished:true,
      verified_pass:!!passed,reasons:[]}];
    const summary={...counts,tested:1,finished:1,unknown:0,verified_pass:passed};
    const group={...initial,summary,status:"completed",completed:true,passed:!!passed,steps};
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({summary,completed_count:1,groups:[group]}));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const header=await screen.findByRole("button",{name:"Open Test Status for Group 1"});
    expect(header.textContent).toBe("Group 1");
    expect(header.getAttribute("data-progress")).toBe(tone);
    expect(header.getAttribute("title")).toBe(hint);
    expect(header.hasAttribute("data-current-fail")).toBe(false);
    expect(screen.getByText(passed+" passed")).toBeTruthy();
    const status=screen.getByRole("button",{name:/Group 1 · Completed · 1\/1 completed/});
    expect(status.textContent).toContain(passed?"Pass":"Refer");
    expect(status.textContent).not.toContain("Review");
  });

  it("shares the review count and legend while preserving the recorded verdict",async()=>{
    bindRuntime({schema_version:1,environment:"development",instance_id:"test",default_output_paths:{}});
    const user=userEvent.setup();
    progressPreview("cm-1",["1","2","3"]);
    const base={group_id:"ga",row_id:"r1",state:"tested",effective_tested:true,reasons:[]};
    const steps=[
      {...base,step_token:"1",outcome:"fail",verified_fail:true,reported_fail:true,finished:true},
      {...base,step_token:"2",outcome:"review",saved_comment:"Pass",saved_result:"1",finished:false},
      {...base,step_token:"3",outcome:"ongoing",review_required:true,finished:false},
    ];
    const summary={...counts,total:3,applicable:3,tested:3,finished:1,unknown:0,verified_fail:1,review_required:2};
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({summary,groups:[{...initial,summary,status:"in_progress",steps}]}));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const review=await screen.findByRole("button",{name:"1 step to review"});
    expect(screen.getByRole("button",{name:"1"}).querySelector(".wb-step-review")).toBeNull();
    expect(screen.getByRole("button",{name:"3"}).querySelector(".wb-step-review")).toBeNull();
    const heading=screen.getByRole("button",{name:"Open Test Status for Group 1"});
    expect(heading.getAttribute("title")).toContain("Step 2 · Visual · Pass · Review required");
    await user.click(screen.getByText("Step status"));
    expect(screen.getByText("Review required",{selector:".wb-key .wb-step-review"}).querySelector("svg")).toBeTruthy();
    expect(document.querySelector('.wb-key [data-marker="review"]')).toBeNull();
    await user.click(screen.getByText("Details",{selector:".wb-chapter-progress summary"}));
    expect(screen.getByText("1 pending review")).toBeTruthy();
    await user.click(review);
    expect(screen.queryByRole("button",{name:"1"})).toBeNull();
    expect(screen.getByRole("button",{name:"2"})).toBeTruthy();
  });

  it("shows one conflict reason and opens conflict details on click or F2",async()=>{
    bindRuntime({schema_version:1,environment:"development",instance_id:"test",default_output_paths:{}});
    const user=userEvent.setup();
    progressPreview("cm-1",["1","2","6(1)"]);
    const base={group_id:"ga",row_id:"r1",finished:false,reasons:[]};
    const reason="Result and Comment conflict.";
    const steps=[
      {...base,state:"tested",step_token:"1",outcome:"review",result_conflict:reason,reasons:[reason],
        saved_result:"Damage",saved_comment:"Pass",review_required:true},
      {...base,state:"not_tested",step_token:"2",outcome:"not_started",pending:true,saved_comment:"Pending",
        word_state:"conflict",review_required:true,reasons:[reason]},
      {...base,state:"tested",step_token:"6(1)",outcome:"review",effective_tested:true,
        reported_not_applicable:true,word_state:"conflict",review_required:true,reasons:[reason]},
    ];
    const summary={...counts,total:3,applicable:3,tested:2,finished:0,unknown:0,review_required:2};
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({summary,groups:[{...initial,summary,status:"in_progress",steps}]}));
    apiMocks.getReportCoverage.mockResolvedValue({matrix_id:"cm-1",pending_mappings:[],rows:[
      {group_id:"ga",row_id:"r1",step_token:"1",status:"missing",reasons:[],result_ids:[]},
      {group_id:"ga",row_id:"r1",step_token:"2",status:"missing",reasons:[],result_ids:[]},
    ]});
    const launch=vi.fn();
    render(<LaunchWorksheet.Provider value={launch}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>);
    await screen.findByText("0/3 completed");
    const conflict=screen.getByRole("button",{name:"1"});
    expect(conflict.textContent).toBe("!1");
    expect(conflict.classList.contains("is-selected")).toBe(false);
    expect(conflict.hasAttribute("data-conflict")).toBe(true);
    expect(conflict.getAttribute("aria-description")).toContain(reason);
    const unconfirmed=screen.getByRole("button",{name:"2"});
    expect(unconfirmed.textContent).toBe("2");
    expect(unconfirmed.getAttribute("data-report")).toBe("not_tested");
    expect(unconfirmed.hasAttribute("data-conflict")).toBe(false);
    const reportedNA=screen.getByRole("button",{name:"6(1)"});
    expect(reportedNA.textContent).toBe("/6(1)");
    expect(reportedNA.getAttribute("data-report")).toBe("not_applicable");
    expect(reportedNA.hasAttribute("data-conflict")).toBe(false);
    expect(reportedNA.getAttribute("aria-description")).toContain("N/A entered");
    expect(reportedNA.querySelector(".wb-step-number + .wb-step-review svg")).toBeTruthy();
    const review=screen.getByRole("button",{name:"2 steps to review"});
    const bell=conflict.querySelector(".wb-step-number + .wb-step-review svg");
    expect(bell).toBeTruthy();
    expect(bell?.innerHTML).toBe(review.querySelector("svg")?.innerHTML);
    expect(unconfirmed.querySelector(".wb-step-review")).toBeNull();
    expect(screen.queryByText("Group 1 · Step 1 · "+reason)).toBeNull();
    expect(screen.queryByText(reason)).toBeNull();
    await user.hover(conflict);
    const hint=await screen.findByRole("tooltip");
    expect(hint.textContent).toBe(reason);
    expect(apiMocks.getReportCoverage).not.toHaveBeenCalled();
    const reviewLink={projectId:"P1",matrix:"cm-1",group:"ga",row:"r1",token:"1",basis:true,panel:"details"};
    await user.click(conflict);
    expect(launch).toHaveBeenCalledTimes(1);
    expect(launch).toHaveBeenLastCalledWith(reviewLink);
    fireEvent.keyDown(conflict,{key:"F2"});
    expect(launch).toHaveBeenCalledTimes(2);
    expect(launch).toHaveBeenLastCalledWith(reviewLink);
    fireEvent.click(unconfirmed);
    expect(launch).toHaveBeenLastCalledWith({projectId:"P1",matrix:"cm-1",group:"ga",row:"r1",token:"2"});
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(fireEvent.contextMenu(unconfirmed)).toBe(true);
    expect(apiMocks.getReportCoverage).not.toHaveBeenCalled();
    fireEvent.click(review);
    expect(screen.getByRole("button",{name:"1"}).querySelector(".wb-step-review")).toBeTruthy();
    expect(screen.getByRole("button",{name:"6(1)"}).querySelector(".wb-step-review")).toBeTruthy();
    expect(screen.queryByRole("button",{name:"2"})).toBeNull();
    fireEvent.change(screen.getByRole("combobox"),{target:{value:"pending"}});
    expect(screen.queryByRole("button",{name:"2"})).toBeNull();
  });

  it.each([
    {state:"not_tested",outcome:"not_started",saved_result:"Draft damage"},
    {state:"tested",outcome:"not_started",effective_tested:false,saved_result:"Previous damage"},
    {state:"tested",outcome:"review",effective_tested:true,saved_result:"  "},
  ])("shows a review reason even without a saved result and omits hints for unstarted steps (%j)",async record=>{
    progressPreview("cm-1",["1"]);
    const reasons=["Check the current result and its Matrix conditions in Report.","Review the previous decision."];
    const steps=[{group_id:"ga",row_id:"r1",step_token:"1",word_state:"conflict",reasons,...record}];
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({groups:[{...initial,steps}]}));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    await screen.findByText("0/1 tested");
    const button=await screen.findByRole("button",{name:"1"});
    expect(button.hasAttribute("data-conflict")).toBe(record.outcome==="review");
    expect(button.textContent).toBe(record.outcome==="review" ? "!1" : "1");
    const expected=record.outcome==="review" ? "Check report · Conflicting result" : undefined;
    fireEvent.focus(button);
    expect(screen.queryByRole("tooltip")?.textContent).toBe(expected);
    fireEvent.blur(button);
    vi.useFakeTimers();
    try {
      fireEvent.mouseEnter(button);
      act(()=>vi.advanceTimersByTime(300));
      expect(screen.queryByRole("tooltip")?.textContent).toBe(expected);
    } finally { vi.useRealTimers(); }
    const description=button.getAttribute("aria-description");
    if (record.outcome==="review") expect(description).toContain("Check report");
    else {
      expect(description).toContain("Not started");
      expect(description).not.toContain("Check report");
    }
  });

  it("puts the symbol before each full step number and leaves the wording in details and the key", async()=>{
    bindRuntime({schema_version:1,environment:"development",instance_id:"test",default_output_paths:{}});
    progressPreview("cm-1",["1","3(a)","2"]);
    const base={group_id:"ga",row_id:"r1",state:"tested",reasons:[]};
    const steps=[
      {...base,step_token:"1",pending:true,saved_comment:"Pending",review_required:true,reasons:["Check observation"]},
      {...base,step_token:"3(a)",verified_pass:true,saved_comment:"Pass"},
      {...base,step_token:"2",verified_fail:true,saved_comment:"Failed",saved_result:"Crack found"},
    ];
    let deliver!:()=>void;
    const summary={...counts,total:3,applicable:3,tested:3,unknown:0,review_required:1,verified_pass:1,verified_fail:1};
    apiMocks.getGroupCompletion.mockImplementationOnce(()=>new Promise(resolve=>{
      deliver=()=>resolve(snapshot({summary,groups:[{...initial,steps,summary}]}));
    }));
    const open=vi.fn();
    render(<LaunchWorksheet.Provider value={open}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>);
    const one=await screen.findByRole("button",{name:"1"});
    expect(one.textContent).toBe("…1");
    expect(screen.queryByText(/decision pending/)).toBeNull();
    expect(one.getAttribute("aria-description")).toContain("Loading status");
    expect(one.getAttribute("aria-description")).not.toContain("Unable to verify");
    fireEvent.focus(one);
    expect(screen.queryByRole("tooltip")).toBeNull();
    await act(async()=>deliver());
    expect(screen.getByText("3/3 tested · 1 decision pending")).toBeTruthy();
    expect(one.textContent).toBe("?1");
    expect(one.hasAttribute("data-conflict")).toBe(false);
    const marked=screen.getByRole("button",{name:"3(a)"});
    expect(marked.textContent).toBe("✓3(a)");
    expect(marked.querySelector("sup")?.textContent).toBe("(a)");
    expect(screen.getByRole("button",{name:"2"}).textContent).toBe("×2");
    expect(one.getAttribute("aria-description")?.match(/Pending/g)).toHaveLength(1);
    expect(one.getAttribute("aria-description")?.match(/Review required/g)).toHaveLength(1);
    expect(screen.queryByRole("tooltip")).toBeNull();
    const two=screen.getByRole("button",{name:"2"});
    fireEvent.focus(two);
    expect(screen.queryByRole("tooltip")).toBeNull();
    fireEvent.keyDown(two,{key:"Escape"});
    expect(screen.queryByRole("tooltip")).toBeNull();
    fireEvent.blur(two);
    const key=screen.getByText("Step status");
    fireEvent.click(key);
    expect(key.parentElement?.textContent).toMatch(/\?\s*Pending/);
    fireEvent.click(screen.getByRole("button",{name:"3(a)"}));
    expect(open).toHaveBeenCalledWith({projectId:"P1",matrix:"cm-1",group:"ga",row:"r1",token:"3(a)"});
  });

  it("raises numeric and symbol notes while continuing to match the full token in search",async()=>{
    progressPreview("cm-1",["10","5(1)","6#","7*"]);
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const plain=await screen.findByRole("button",{name:"10"});
    expect(plain.querySelector("sup")).toBeNull();
    for (const [token,note] of [["5(1)","(1)"],["6#","#"],["7*","*"]]) {
      const button=screen.getByRole("button",{name:token});
      expect(button.querySelector("sup")?.textContent).toBe(note);
    }
    fireEvent.change(screen.getByRole("searchbox",{name:"Search Matrix"}),{target:{value:"5(1)"}});
    expect(screen.getByRole("button",{name:"5(1)"})).toBeTruthy();
    expect(screen.queryByRole("button",{name:"10"})).toBeNull();
  });

  it("dismisses the review tooltip on window resize without changing keyboard focus",async()=>{
    progressPreview("cm-1",["3(a)"]);
    const steps=[{group_id:"ga",row_id:"r1",step_token:"3(a)",state:"tested",
      saved_result:"Damage",result_conflict:"Compare the saved result with the original reading."}];
    apiMocks.getGroupCompletion.mockResolvedValueOnce(snapshot({groups:[{...initial,steps}]}));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    await screen.findByText("0/1 tested");
    const step=screen.getByRole("button",{name:"3(a)"});
    act(()=>step.focus());
    const description=step.getAttribute("aria-description");
    const hint=screen.getByRole("tooltip");
    expect(hint.textContent).toBe("Compare the saved result with the original reading.");
    fireEvent.scroll(hint);
    expect(hint.isConnected).toBe(true);
    fireEvent(window,new Event("resize"));
    expect(hint.isConnected).toBe(false);
    expect(document.activeElement).toBe(step);
    expect(step.getAttribute("aria-description")).toBe(description);
  });

  it("keeps the filtered step in place without a stale pass or stale error during rechecks", async()=>{
    progressPreview("cm-1",["1"]);
    const steps=[{group_id:"ga",row_id:"r1",step_token:"1",state:"tested",verified_pass:true,reasons:[]}];
    const summary={...counts,total:1,applicable:1,tested:1,unknown:0,verified_pass:1};
    const current=snapshot({summary,groups:[{...initial,summary,steps}]});
    let fail!:()=>void, recover!:()=>void;
    apiMocks.getGroupCompletion.mockResolvedValueOnce(current)
      .mockImplementationOnce(()=>new Promise((_,reject)=>{ fail=()=>reject(new Error("offline")); }))
      .mockImplementationOnce(()=>new Promise(resolve=>{ recover=()=>resolve(current); }));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    await screen.findByText("1/1 tested");
    fireEvent.change(screen.getByRole("combobox"),{target:{value:"tested"}});
    const step=screen.getByRole("button",{name:"1"});
    expect(step.textContent).toBe("✓1");
    fireEvent(window,new Event("focus"));
    expect(step.isConnected).toBe(true);
    expect(step.textContent).toBe("…1");
    expect(screen.queryByText("1/1 tested")).toBeNull();
    await act(async()=>fail());
    expect(screen.getByRole("alert").textContent).toContain("Refresh");
    fireEvent.change(screen.getByRole("combobox"),{target:{value:"all"}});
    fireEvent(window,new Event("focus"));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("button",{name:"1"}).textContent).toBe("…1");
    await act(async()=>recover());
    expect(screen.getByRole("button",{name:"1"}).textContent).toBe("✓1");
  });

  it("counts matched Pending decisions across filters and clears the count when verification fails",async()=>{
    progressPreview("cm-1",["1","2","3"]);
    const base={group_id:"ga",row_id:"r1",state:"tested",review_required:true,reasons:[]};
    const steps=["1","2","3","unmatched"].map(step_token=>({...base,step_token,pending:step_token!=="3"}));
    const summary={...counts,total:3,applicable:3,tested:3,unknown:0,review_required:3};
    apiMocks.getGroupCompletion.mockResolvedValueOnce(snapshot({summary,groups:[{...initial,summary,steps}]}));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const total="3/3 tested · 2 decisions pending";
    await screen.findByText(total);
    fireEvent.change(screen.getByRole("combobox"),{target:{value:"pending"}});
    expect(screen.getByText("2/3 steps")).toBeTruthy();
    fireEvent.change(screen.getByRole("combobox"),{target:{value:"fail"}});
    expect(screen.getByText(total)).toBeTruthy();
    fireEvent.change(screen.getByRole("combobox"),{target:{value:"all"}});
    apiMocks.getGroupCompletion.mockRejectedValueOnce(new Error("offline"));
    fireEvent(window,new Event("focus"));
    await screen.findByText("Progress unavailable");
    expect(screen.queryByText(total)).toBeNull();
    const one=screen.getByRole("button",{name:"1"});
    expect(one.textContent).toBe("⊘1");
    fireEvent.focus(one);
    expect(screen.queryByRole("tooltip")).toBeNull();
    expect(one.getAttribute("aria-description")).toContain("Unable to verify");
    expect(screen.getByRole("alert").textContent).toContain("Refresh");
  });

  it("separates verified and reported failures from completion, preserves totals and locates a full suffix",async()=>{
    bindRuntime({schema_version:1,environment:"development",instance_id:"test",default_output_paths:{}});
    progressPreview("cm-1",["3","3(a)","4"]);
    const summary={total:3,applicable:2,tested:2,eligible:2,verified_pass:0,verified_fail:1,
      reported_fail:1,review_required:1,not_applicable:1,unknown:0,not_tested:0,conflict:0,incomplete:0,pending_review:1};
    const steps=["3","3(a)","4"].map((step_token,i)=>({group_id:"ga",row_id:"r1",step_token,state:"tested",
      effective_tested:i!==2,restriction:i===2?"not_applicable":null,verified_fail:i===0,reported_fail:i===1,
      review_required:i===1,reasons:i===1?["Check saved result"]:[]}));
    apiMocks.getGroupCompletion.mockResolvedValue({project_id:"P1",confirmed_matrix_id:"cm-1",revision:4,summary,
      groups:[{group_key:"g1",group_id:"ga",group_label:"Group 1",completed:true,status:"completed",summary,steps}],
      completed_count:1,total_count:1});
    const open=vi.fn();
    render(<LaunchWorksheet.Provider value={open}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>);
    const filter=await screen.findByRole("combobox");
    expect(screen.queryByRole("checkbox")).toBeNull();
    for(const [value,shown,hidden] of [["fail","3","3(a)"],["reported","3(a)","3"]]){
      fireEvent.change(filter,{target:{value}});
      expect(screen.getByRole("button",{name:shown}).textContent).toBe("×"+shown);
      expect(screen.queryByRole("button",{name:hidden})).toBeNull();
      expect(screen.getByText("2/2 tested")).toBeTruthy();
    }
    fireEvent.click(screen.getByRole("button",{name:"3(a)"}));
    expect(open).toHaveBeenCalledWith({projectId:"P1",matrix:"cm-1",group:"ga",row:"r1",token:"3(a)",basis:true,panel:"details"});
    open.mockClear();
    fireEvent.change(filter,{target:{value:"open"}});
    expect(screen.getByText(/No matches/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button",{name:/Group 1 · Completed/}));
    const details=within(screen.getByRole("dialog"));
    expect(details.getByText(/Check saved result/)).toBeTruthy();
    fireEvent.click(details.getByRole("button",{name:/Step 3\(a\)/}));
    expect(open).toHaveBeenCalledWith({projectId:"P1",matrix:"cm-1",group:"ga",row:"r1",token:"3(a)",basis:true});
  });

  it("refreshes Tested on return without losing the exact step or filter, independent of decisions, text and completion", async () => {
    bindRuntime({schema_version:1,environment:"development",instance_id:"test",default_output_paths:{}});
    progressPreview("cm-1", ["3","3(a)","4"]);
    const key = {group_id:"ga",row_id:"r1"};
    const row = {...key,step_token:"3(a)"};
    const before = {project_id:"P1",matrix_id:"cm-1",revision:1,rows:[
      {...row,state:"tested"}, {...key,step_token:"3",state:"not_tested"}, {...key,step_token:"4",state:"unknown"},
    ]};
    const summary={...counts,total:3,applicable:3,tested:1,unknown:1};
    const steps=before.rows.map((row,i)=>({...row,written:i>0,verified_fail:i===1,decision:i===1?"fail":null,reasons:[]}));
    const read=snapshot({revision:1,summary,groups:[{...initial,summary,steps}]});
    apiMocks.getGroupCompletion.mockResolvedValue(read);

    const open = vi.fn();
    const view = <LaunchWorksheet.Provider value={open}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>;
    const page = render(view);
    await screen.findByText("1/3 tested");
    expect(await screen.findByText(/1 decision · 0 drafts/)).toBeTruthy();
    expect(screen.getByText(/2 saved in report/)).toBeTruthy();
    expect(screen.getByText(/0\/1 group completed/)).toBeTruthy();
    const token = (name:string) => screen.getByRole("button",{name});
    expect(token("4").getAttribute("aria-description")).toContain("Saved in report");
    expect(token("3").getAttribute("aria-description")).toContain("Not tested");
    fireEvent.change(screen.getByRole("combobox"),{target:{value:"tested"}});
    expect(screen.queryByRole("button",{name:"3"})).toBeNull();
    fireEvent.click(token("3(a)"));
    expect(open).toHaveBeenCalledWith({projectId:"P1",matrix:"cm-1",group:"ga",row:"r1",token:"3(a)"});
    page.unmount();

    const changed={...summary,tested:0};
    apiMocks.getGroupCompletion.mockResolvedValue({...read,revision:2,summary:changed,
      groups:[{...initial,summary:changed,steps:[{...steps[0],state:"not_tested"},...steps.slice(1)]}]});
    render(view);
    await screen.findByText("0/3 tested");
    expect(screen.getByRole("combobox")).toHaveProperty("value","tested");
    expect(document.activeElement).toBe(token("3(a)"));
    expect(screen.getByText(/outside the filter/)).toBeTruthy();
    expect(screen.getByText(/2 saved in report/)).toBeTruthy();
    expect(await screen.findByText(/1 decision · 0 drafts/)).toBeTruthy();
  });

  it("keeps a Tested record visible but flags only the blocked step for review after N/A", async () => {
    bindRuntime({schema_version:1,environment:"development",instance_id:"test",default_output_paths:{}});
    progressPreview("cm-1",["3","3(a)"]);
    const identity = {project_id:"P1",matrix_id:"cm-1"};
    const base = {group_id:"ga",row_id:"r1"};
    const blocked = "Exclusion changed. Review before marking this step Tested.";
    const rows = [{...base,step_token:"3"}, {...base,step_token:"3(a)"}];

    const summary={...counts,applicable:2,total:2,tested:1,unknown:0,conflict:1};
    const steps=[{...rows[0],state:"tested"},{...rows[1],state:"tested",restriction:"conflict",blocked,saved_result:"Earlier reading"}];
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({revision:2,summary,groups:[{...initial,summary,steps,status:"check_execution"}]}));
    const open = vi.fn();
    render(<LaunchWorksheet.Provider value={open}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>);
    await screen.findByText("1/2 tested");
    fireEvent.click(screen.getByRole("button",{name:"1 step to review"}));
    expect(screen.queryByRole("button",{name:"3"})).toBeNull();
    const target = screen.getByRole("button",{name:"3(a)"});
    expect(target.getAttribute("aria-description")).toContain(blocked);
    expect(target.hasAttribute("data-conflict")).toBe(true);
    expect(screen.queryByText("Group 1 · Step 3(a) · "+blocked)).toBeNull();
    fireEvent.focus(target);
    expect(screen.getByRole("tooltip").textContent).toBe(blocked);
    fireEvent.click(target);
    expect(open).toHaveBeenCalledWith({projectId:"P1",matrix:"cm-1",group:"ga",row:"r1",token:"3(a)",panel:"details"});
    const current={...summary,conflict:0,applicable:1,not_applicable:1};
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({revision:3,summary:current,
      groups:[{...initial,summary:current,steps:[steps[0],{...rows[1],state:"not_tested",restriction:"not_applicable"}]}]}));
    act(()=>publishTested({...identity,revision:3,rows:[
      {...rows[0],state:"tested"},{...rows[1],state:"not_tested",blocked},
    ]}));
    await screen.findByText("1/1 tested");
    expect(screen.queryByRole("button",{name:"1 step to review"})).toBeNull();
  });

  it("keeps the latest Tested progress when a focus refresh races another tab", async () => {
    progressPreview("cm-1", ["3(a)"]);
    const identity = {project_id:"P1",matrix_id:"cm-1"};
    const row = {group_id:"ga",row_id:"r1",step_token:"3(a)"};
    const initial:TestedSnapshot = {...identity, revision:0, rows:[{...row,state:"unknown"}]};
    const latest:TestedSnapshot = {...identity, revision:2, rows:[{...row,state:"tested"}]};
    let finish!: () => void;
    apiMocks.getGroupCompletion.mockResolvedValueOnce(snapshot()).mockReturnValueOnce(new Promise(resolve => {
      finish = () => resolve(snapshot());
    })).mockResolvedValueOnce(snapshot({revision:2,summary:{...counts,unknown:0,tested:1}}));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    await screen.findByText("0/1 tested");
    fireEvent(window,new Event("focus"));
    const notify = (detail:TestedSnapshot) => act(()=>publishTested(detail));
    notify(latest);
    notify({...initial,revision:1});
    notify({...initial,revision:3,matrix_id:"other"});
    notify({...initial,revision:4,project_id:"other"});
    await act(async () => finish());
    expect(screen.getByText("1/1 tested")).toBeTruthy();
    apiMocks.getGroupCompletion.mockRejectedValueOnce(new Error("Unavailable"));
    fireEvent(window,new Event("focus"));
    await screen.findByText("Progress unavailable");
    expect(screen.getByRole("button",{name:"3(a)"}).getAttribute("aria-description")).toContain("Execution unknown");
    apiMocks.getGroupCompletion.mockResolvedValueOnce(snapshot({revision:3}));
    fireEvent(window,new Event("focus"));
    await screen.findByText("0/1 tested");
  });

  it("accepts a lower revision only from a new Matrix, and hides editing for a protected project",async()=>{
    const preview={project_id:"P1",confirmed_matrix_id:"cm-1",preview_status:"ready",
      groups:[{group_key:"g1",group_label:"1",sample_quantity_expression:"5",step_count:1,steps:[
        {sequence:1,raw_token:"1",test_item:"Visual",confirmed_group_id:"ga",confirmed_row_id:"r1",report_step_token:"1"},
      ]}]};
    const summary={...counts,tested:1,unknown:0};
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({revision:8,summary}));
    const page=render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" preview={preview}/>);
    await screen.findByText("1/1 tested");
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({confirmed_matrix_id:"cm-2",revision:0,read_only:"Protected",
      groups:[{...initial,group_label:"1",description:"Keep me"}]}));
    fireEvent(window,new Event("focus"));
    await screen.findByText(/Matrix changed/);
    page.rerender(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" preview={{...preview,confirmed_matrix_id:"cm-2"}}/>);
    await screen.findByText("0/1 tested");
    fireEvent.click(screen.getByRole("button",{name:/Group 1 · Unknown/}));
    expect(screen.getByText("Keep me")).toBeTruthy();
    expect(screen.getByText("Protected")).toBeTruthy();
    expect(screen.queryByRole("button",{name:"Edit note"})).toBeNull();
  });

  it("keeps recorded decisions, suggestions and incomplete execution distinct, even on completed groups", async () => {
    const steps=progressPreview();
    let deliver!:()=>void;
    apiMocks.getGroupCompletion.mockReturnValueOnce(new Promise(resolve=>{
      deliver=()=>resolve(snapshot({groups:[{...initial,steps,status:"check_completion",needs_review:true}]}));
    }));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1" lifecycle={null}/>);
    const token=(name:string)=>screen.getByRole("button",{name});
    await screen.findByRole("button",{name:"3"});
    expect(token("3").getAttribute("aria-description")).toContain("Loading status");
    await act(async()=>deliver());
    expect(apiMocks.getGroupCompletion).toHaveBeenCalledOnce();
    expect(apiMocks.getWorksheetDrafts).not.toHaveBeenCalled();
    expect(apiMocks.getTested).not.toHaveBeenCalled();
    expect(screen.getByText("Check completion")).toBeTruthy();
    expect(token("7").hasAttribute("data-conflict")).toBe(true);
    expect(token("6").hasAttribute("data-conflict")).toBe(false);
    expect(apiMocks.getProjectLifecycle).not.toHaveBeenCalled();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.getByText(/0\/1 group completed/i)).toBeTruthy();
    for (const [step,report] of [["3","Verified Pass"],["3(a)","Verified Fail"],["4","Draft"],
       ["5","Suggestion"],["6","Pending"],["7","Check report"]]) {
      expect(token(step).getAttribute("aria-description")).toContain("Execution unknown");
      expect(token(step).getAttribute("aria-description")).toContain(report);
    }
    fireEvent.focus(token("3"));
    expect(screen.getByRole("tooltip").textContent).toBe("Review required");
  });


  it("uses F2 for Chapter 6 details, preserving the note guard and origin without loading sources", async () => {
    bindRuntime({schema_version:1,environment:"development",instance_id:"test",default_output_paths:{}});
    progressPreview();
    const launch=vi.fn();
    render(<LaunchWorksheet.Provider value={launch}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>);
    const note=await editNote();
    const token=await screen.findByRole("button",{name:"3(a)"});
    fireEvent.change(screen.getByRole("searchbox"),{target:{value:"Visual"}});
    fireEvent.change(note,{target:{value:"unsaved"}});
    fireEvent.keyDown(token,{key:"F2"});
    expect(launch).not.toHaveBeenCalled();
    fireEvent.change(note,{target:{value:""}});
    fireEvent.keyDown(token,{key:"F2"});
    expect(launch).toHaveBeenCalledWith({projectId:"P1",matrix:"cm-1",group:"ga",row:"r1",token:"3(a)",basis:true,panel:"details"});
    expect(history.state.worksheetOrigin.view.search).toBe("Visual");
    expect(apiMocks.getReportCoverage).not.toHaveBeenCalled();
  });

  it("unifies review and missing records in one bell and routes each step to its details",async()=>{
    bindRuntime({schema_version:1,environment:"development",instance_id:"test",default_output_paths:{}});
    progressPreview("cm-1",["1","2","3","4","5","6"]);
    const base={group_id:"ga",row_id:"r1",state:"tested",effective_tested:true,finished:false,reasons:[]};
    const missing=[{label:"LLCR"},{label:"CR"}];
    const conflict="The report and original readings differ.";
    const steps=[
      {...base,step_token:"1",outcome:"pass",finished:true,saved_result:"20 mΩ",missing_records:missing},
      {...base,step_token:"2",outcome:"fail",finished:true,saved_result:"21 mΩ",missing_records:missing,reported_fail:true},
      {...base,step_token:"3",outcome:"pending"},
      {...base,step_token:"4",outcome:"not_started",state:"not_tested",effective_tested:false,missing_records:missing},
      {...base,step_token:"5",outcome:"review",result_conflict:conflict,review_required:true,missing_records:missing},
      {...base,step_token:"6",outcome:"ongoing",effective_tested:false,missing_records:missing},
    ];
    const summary={...counts,total:6,applicable:6,tested:4,finished:2,unknown:0,verified_pass:0};
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({summary,groups:[{...initial,summary,status:"in_progress",steps}]}));
    const launch=vi.fn();
    render(<LaunchWorksheet.Provider value={launch}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>);
    const review=await screen.findByRole("button",{name:"3 steps to review"});
    const filter=screen.getByRole("combobox",{name:"Filter steps"});
    expect(screen.queryByRole("button",{name:/Missing records/})).toBeNull();
    const token=(n:string)=>screen.getByRole("button",{name:n});
    const bell=(button:HTMLElement)=>button.querySelector<HTMLElement>(".wb-step-number + .wb-step-review");
    const pass=token("1"), fail=token("2"), check=token("5"), pending=token("3");
    expect(pass.getAttribute("data-report")).toBe("pass");
    expect(fail.getAttribute("data-report")).toBe("fail");
    for (const step of [pass,fail,check]) {
      expect(step.parentElement?.querySelectorAll("button")).toHaveLength(1);
      expect(step.querySelectorAll(".wb-step-review")).toHaveLength(1);
      expect(bell(step)?.querySelector("svg")?.innerHTML).toBe(review.querySelector("svg")?.innerHTML);
    }
    for (const step of [pass,fail]) {
      expect(step.hasAttribute("data-conflict")).toBe(false);
      expect(step.getAttribute("aria-description")).toContain("Original test data missing");
      expect(bell(step)?.hasAttribute("title")).toBe(false);
    }
    expect(check.hasAttribute("data-conflict")).toBe(true);
    expect(check.getAttribute("aria-description")).toContain(conflict);
    expect(pending.getAttribute("data-report")).toBe("pending");
    expect(pending.textContent).toContain("?");
    expect(token("4").getAttribute("data-report")).toBe("not_tested");
    for (const step of [pending,token("4"),token("6")]) expect(bell(step)).toBeNull();
    expect(screen.getByText("0 verified")).toBeTruthy();

    const user=userEvent.setup();
    await user.hover(pass.querySelector(".wb-step-number")!);
    expect((await screen.findByRole("tooltip")).textContent).toBe("Original test data missing");
    await user.hover(bell(pass)!);
    expect((await screen.findByRole("tooltip")).textContent).toBe("Original test data missing");
    await user.unhover(pass);
    expect(screen.queryByRole("tooltip")).toBeNull();
    fireEvent.click(pass);
    expect(launch).toHaveBeenCalledTimes(1);
    expect(launch).toHaveBeenLastCalledWith(expect.objectContaining({token:"1",panel:"sources"}));
    fireEvent.click(bell(fail)!.querySelector("svg")!);
    expect(launch).toHaveBeenCalledTimes(2);
    expect(launch).toHaveBeenLastCalledWith(expect.objectContaining({token:"2",panel:"sources",basis:true}));
    fireEvent.click(check);
    expect(launch).toHaveBeenLastCalledWith(expect.objectContaining({token:"5",panel:"details",basis:true}));
    fireEvent.click(pending);
    expect(launch).toHaveBeenLastCalledWith({projectId:"P1",matrix:"cm-1",group:"ga",row:"r1",token:"3"});

    fireEvent.click(review);
    expect(filter).toHaveProperty("value","attention");
    for (const n of ["1","2","5"]) expect(token(n)).toBeTruthy();
    for (const n of ["3","4","6"]) expect(screen.queryByRole("button",{name:n})).toBeNull();
    fireEvent.change(filter,{target:{value:"missing"}});
    for (const n of ["1","2"]) expect(token(n)).toBeTruthy();
    expect(screen.queryByRole("button",{name:"5"})).toBeNull();
    fireEvent.change(filter,{target:{value:"all"}});
    expect(token("3")).toBeTruthy();
    expect(apiMocks.getReportCoverage).not.toHaveBeenCalled();
  });

  it("names one worksheet draft without implying a decision", async () => {
    progressPreview("cm-1",["4"]);
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    expect(await screen.findByText(/0 decisions · 1 draft$/)).toBeTruthy();
    expect(screen.getByText("1 step")).toBeTruthy();
  });

  it("still finds a recorded Fail and Pending that require Word review and distinguishes specialist links", async () => {
    progressPreview();
    const base={group_id:"ga",row_id:"r1",state:"unknown",reasons:[]};
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({groups:[{...initial,steps:[
      {...base,step_token:"3",previous_fail:true,review_required:true,word_state:"conflict"},
      {...base,step_token:"3(a)",pending:true,word_state:"conflict"},
      {...base,step_token:"4",linked:true},
    ]}]}));
    render(<ProjectWorkbenchMatrixProjectionPanel projectId="P1"/>);
    const filter = await screen.findByRole("combobox");
    await waitFor(() => expect(screen.getByRole("button",{name:"4"}).getAttribute("aria-description")).toContain("Check mapping"));
    fireEvent.change(filter,{target:{value:"fail"}});
    expect(screen.queryByRole("button",{name:"3"})).toBeNull();
    for (const [value,name,label] of [["pending","3(a)","Pending"]]) {
      fireEvent.change(filter,{target:{value}});
      const row = screen.getByRole("button",{name});
      expect(row.getAttribute("aria-description")).toContain(label+" · Check report");
      expect(row.getAttribute("data-report")).toBe("pending");
      expect(row.hasAttribute("data-conflict")).toBe(true);
    }
    fireEvent.change(filter,{target:{value:"signed"}});
    expect(screen.getByText(/No matches/)).toBeTruthy();
  });

  it("restores search, filter and exact suffix even if a new decision removes the row from that filter", async () => {
    bindRuntime({schema_version:1,environment:'development',instance_id:'test',default_output_paths:{}});
    progressPreview();
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({groups:[{...initial,steps:[
      {group_id:"ga",row_id:"r1",step_token:"3(a)",state:"unknown",verified_fail:true,reasons:[]},
    ]}]}));
    const open = vi.fn();
    const view = <LaunchWorksheet.Provider value={open}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>;
    const page = render(view);
    const search = await screen.findByRole("searchbox");
    const note = await editNote();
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
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({revision:1}));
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

  it.each([false,true])("returns to current filters and scroll without carrying over a previous step · %s",async(previous)=>{
    bindRuntime({schema_version:1,environment:"development",instance_id:"test",default_output_paths:{}});
    progressPreview();
    const capture:{current:(()=>void)|null}={current:null};
    const launch=vi.fn();
    const view=<CaptureMatrixView.Provider value={capture}>
      <div role="region" aria-label="Matrix scroll" style={{overflowX:"auto"}}>
        <LaunchWorksheet.Provider value={launch}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>
      </div>
    </CaptureMatrixView.Provider>;
    if (previous) {
      const first=render(view);
      fireEvent.click(await screen.findByRole("button",{name:"3(a)"}));
      first.unmount();
    }
    const page=render(view);
    const search=await screen.findByRole("searchbox");
    fireEvent.change(search,{target:{value:"No damage"}});
    fireEvent.change(screen.getByRole("combobox"),{target:{value:"pending"}});
    await screen.findByRole("button",{name:"6"});
    const region=screen.getByRole("region",{name:"Matrix scroll"});
    region.scrollLeft=420;
    capture.current!();
    page.unmount();
    const back=render(view);
    const returned=screen.getByRole("region",{name:"Matrix scroll"});
    await waitFor(()=>expect(returned.scrollLeft).toBe(420));
    expect(screen.getByRole("searchbox")).toHaveProperty("value","No damage");
    expect(screen.getByRole("combobox")).toHaveProperty("value","pending");
    expect(screen.queryByRole("button",{name:"3(a)"})).toBeNull();
    expect(screen.queryByText(/outside the filter|previous step is no longer unique/)).toBeNull();
    expect(launch).toHaveBeenCalledTimes(previous?1:0);
    back.unmount();
    progressPreview("cm-2");
    render(view);
    expect(await screen.findByRole("searchbox")).toHaveProperty("value","");
    expect(screen.getByRole("combobox")).toHaveProperty("value","all");
  });

  it("does not open an ambiguous target or reuse another matrix's draft", async () => {
    bindRuntime({schema_version:1,environment:'development',instance_id:'test',default_output_paths:{}});
    progressPreview("cm-1",["3", "3", "3(a)"]);
    apiMocks.getGroupCompletion.mockResolvedValue(snapshot({confirmed_matrix_id:"other"}));
    const open=vi.fn();
    render(<LaunchWorksheet.Provider value={open}><ProjectWorkbenchMatrixProjectionPanel projectId="P1"/></LaunchWorksheet.Provider>);
    fireEvent.click((await screen.findAllByRole("button",{name:"3"}))[0]);
    expect(open).not.toHaveBeenCalled();
    expect(screen.getByRole("button",{name:"3(a)"}).getAttribute("aria-description")).toContain("Unknown");
  });

  it("selects an available Matrix step only after an explicit choice", async () => {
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

    const token = await screen.findByRole("button", { name: "1" });
    expect(onTokenSelect.mock.calls).toEqual([[null]]);
    expect(token.classList.contains("is-selected")).toBe(false);

    fireEvent.click(token);
    expect(onTokenSelect).toHaveBeenLastCalledWith(expect.objectContaining({
      groupLabel: "Group 2",
      rawToken: "1",
      testItem: "Visual",
    }));
    expect(token.classList.contains("is-selected")).toBe(true);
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
    const note = await editNote();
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
