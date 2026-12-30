import {act,cleanup,fireEvent,render,screen,within} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {afterEach,beforeEach,expect,it,vi} from "vitest";
import {ProjectWorkbenchMatrixProjectionPanel} from "./ProjectWorkbenchMatrixProjectionPanel";
import {LaunchWorksheet} from "./worksheetNavigation";
import {ApiRequestError} from "../../api/client";
import "../../api/runtime.testHelpers";

const api=vi.hoisted(()=>({getGroupCompletion:vi.fn(),manageGroup:vi.fn()}));
vi.mock("../../api/client",async original=>({...await original<typeof import("../../api/client")>(),...api}));
const counts={total:2,applicable:2,tested:1,unknown:1};
const identity={project_id:"p",confirmed_matrix_id:"m"};
const tokens=["4","4(a)"];
const preview={...identity,preview_status:"ready",groups:[{group_key:"key",group_label:"6a",step_count:2,
  sample_quantity_expression:"3",steps:tokens.map(raw_token=>({raw_token,confirmed_group_id:"g",confirmed_row_id:"r",
    report_step_token:raw_token,sequence:4,test_item:"Force",method:"Pull",section:"6",condition:"",requirement:""}))}]};
const steps=tokens.map((step_token,i)=>({group_id:"g",row_id:"r",step_token,state:i?"tested":"unknown",can_retest:!!i,reasons:[]}));
const management={revision:1,scope:"accepted",actions:["hold","stop","request"],history:[],pending:[]};
const group={group_key:"key",group_id:"g",group_label:"6a",status:"in_progress",summary:counts,steps,management,
  description:"Store separately"};
function snapshot(item={},summary={}) {
  return {...identity,revision:3,management_revision:1,completed_count:0,total_count:1,
    groups:[{...group,...item}],summary:{...counts,...summary}};
}

const proto=HTMLDialogElement.prototype;
const original={showModal:proto.showModal,close:proto.close};
beforeEach(()=>{
  Object.assign(proto,{showModal(this:HTMLDialogElement){this.open=true;},close(this:HTMLDialogElement){this.open=false;}});
  api.getGroupCompletion.mockResolvedValue(snapshot());
});
afterEach(()=>{cleanup();history.replaceState({},"");Object.assign(proto,original);vi.resetAllMocks();});
const open=vi.fn();
async function details(readonly=false) {
  render(<LaunchWorksheet.Provider value={open}>
    <ProjectWorkbenchMatrixProjectionPanel projectId="p" preview={preview as never} lifecycle={{readonly} as never}/>
  </LaunchWorksheet.Provider>);
  fireEvent.click(await screen.findByRole("button",{name:/Group 6a ·/}));
  return within(screen.getByRole("dialog"));
}

it("saves a hold with an idempotent retry, shows history and resumes without touching the note",async()=>{
  const panel=await details();
  const button=(name:string)=>panel.getByRole("button",{name}) as HTMLButtonElement;
  fireEvent.click(button("Put on hold"));
  const reason=panel.getByLabelText("Reason");
  fireEvent.change(reason,{target:{value:"Other"}});
  expect(button("Put on hold").disabled).toBe(true);
  fireEvent.change(reason,{target:{value:"Awaiting samples"}});
  api.manageGroup.mockRejectedValueOnce(new Error("receipt lost")).mockImplementationOnce(async(_,command)=>{
    const event={...command,actor:"Sam",recorded_at:"2026-12-26T12:30:00Z",steps:[]};
    return {...snapshot({status:"on_hold",management:{...management,actions:["resume","stop"],
      revision:2,history:[event],reason:command.reason,since:event.recorded_at}},{on_hold:1}),management_revision:2};
  });
  fireEvent.click(button("Put on hold"));
  fireEvent.click(await panel.findByRole("button",{name:"Retry"}));
  await panel.findByRole("button",{name:"Resume testing"});
  expect(panel.getByText("Saved").closest("header")).toBeTruthy();
  expect(api.manageGroup.mock.calls[0]).toEqual(api.manageGroup.mock.calls[1]);
  expect(api.manageGroup.mock.calls[0]).toMatchObject(["p",{action:"hold",group_id:"g",matrix_id:"m",
    scope:"accepted",revision:1,reason:"Awaiting samples",request_id:expect.any(String)}]);
  expect(panel.getByText("Store separately")).toBeTruthy();
  expect(screen.getByText(/1 on hold/)).toBeTruthy();
  fireEvent.click(button("View history"));
  expect(panel.getByText(/Sam/)).toBeTruthy();
  fireEvent.click(button("Back"));
  api.getGroupCompletion.mockResolvedValue({...snapshot(),management_revision:3});
  api.manageGroup.mockRejectedValueOnce(new ApiRequestError("Conflict",409,null));
  fireEvent.click(button("Resume testing"));
  expect(api.manageGroup.mock.calls[2][1]).toMatchObject({action:"resume",revision:2});
  await panel.findByRole("alert");
  expect(api.getGroupCompletion).toHaveBeenCalledTimes(2);
});

it("selects only eligible full identities and does not resubmit a stale selection",async()=>{
  const panel=await details();
  fireEvent.click(panel.getByRole("button",{name:"Request retest"}));
  const option=panel.getByRole("checkbox",{name:/Step 4\(a\)/});
  expect(panel.getAllByRole("checkbox")).toHaveLength(1);
  fireEvent.click(option);
  fireEvent.change(panel.getByLabelText("Reason"),{target:{value:"Customer request"}});
  api.getGroupCompletion.mockResolvedValue(snapshot({management:{...management,scope:"changed"}}));
  fireEvent.focus(window);
  await panel.findByRole("alert");
  fireEvent.click(panel.getByRole("button",{name:"Request retest"}));
  expect(api.manageGroup).not.toHaveBeenCalled();
});

it("locates a pending retest in Chapter 6 and preserves concurrent failures and execution",async()=>{
  const target={row_id:"r",step_token:"4(a)",retest_id:"round-2",reason:"Fixture replaced"};
  api.getGroupCompletion.mockResolvedValue(snapshot({status:"on_hold",summary:{...counts,verified_fail:1},
    steps:[steps[0],{...steps[1],...target,verified_fail:true}],management:{...management,pending:[target],
      actions:["resume","complete","cancel","stop"],reason:"Equipment issue"}},{on_hold:1,retest_required:1}));
  const panel=await details(true);
  expect(panel.queryByRole("button",{name:"Resume testing"})).toBeNull();
  expect(panel.getByText(/Fixture replaced/)).toBeTruthy();
  expect(panel.getByText(/Verified Fail/)).toBeTruthy();
  fireEvent.click(panel.getByRole("button",{name:/Step 4\(a\)/}));
  expect(open).toHaveBeenCalledWith({
    projectId:"p",matrix:"m",group:"g",row:"r",token:"4(a)",basis:true,retest:"round-2",
  });
});

it("keeps an open Test Status dialog neutral until the current retest is known",async()=>{
  const summary={...counts,tested:2,unknown:0,verified_pass:2};
  api.getGroupCompletion.mockResolvedValueOnce(snapshot({status:"completed",completed:true,summary,
    steps:steps.map(s=>({...s,state:"tested",verified_pass:true}))}));
  const panel=await details();
  expect(panel.getByText("2 passed")).toBeTruthy();
  const target={row_id:"r",step_token:"4(a)",retest_id:"round-3",reason:"Fixture replaced"};
  let finish!:()=>void;
  api.getGroupCompletion.mockReturnValueOnce(new Promise(resolve=>{
    finish=()=>resolve(snapshot({steps:[steps[0],{...steps[1],...target}],management:{...management,pending:[target]}}));
  }));
  fireEvent.focus(window);
  expect(panel.queryByText("2 passed")).toBeNull();
  expect(panel.getByText(/Loading status/)).toBeTruthy();
  expect(panel.queryByRole("button",{name:/Step 4/})).toBeNull();
  expect(panel.queryByRole("button",{name:"Request retest"})).toBeNull();
  await act(async()=>finish());
  fireEvent.click(panel.getByRole("button",{name:/Step 4\(a\)/}));
  expect(open).toHaveBeenCalledWith({projectId:"p",matrix:"m",group:"g",row:"r",token:"4(a)",basis:true,retest:"round-3"});
});

function delayedVisit() {
  const user=userEvent.setup();
  let deliver!:(current:ReturnType<typeof snapshot>)=>void;
  let reject!:()=>void;
  const hold=()=>api.getGroupCompletion.mockImplementationOnce(()=>new Promise((resolve,fail)=>{
    deliver=resolve;
    reject=()=>fail(new Error("Service unavailable"));
  }));
  hold();
  render(<LaunchWorksheet.Provider value={open}>
    <ProjectWorkbenchMatrixProjectionPanel projectId="p" preview={preview as never} lifecycle={{readonly:false} as never}/>
  </LaunchWorksheet.Provider>);
  const step=screen.getByRole("button",{name:"4(a)"});
  const finish=async()=>act(async()=>deliver(snapshot({steps:[steps[0],{...steps[1],retest_id:"round-5"}]})));
  const refresh=()=>{hold();fireEvent.focus(window);};
  const missing=()=>act(async()=>deliver(snapshot({steps:[steps[0]]})));
  return {user,step,hold,refresh,finish,missing,fail:()=>act(async()=>reject()),ordinary:()=>act(async()=>deliver(snapshot()))};
}

it.each(["first read","retry","new request","error click"])("honours one step activation during %s and opens the verified retest",async phase=>{
  const {user,step,hold,ordinary,fail,refresh,finish}=delayedVisit();
  if(phase!=="first read") {
    // A new retest can arrive even if the last successful read was ordinary.
    if(phase==="retry" || phase==="error click") await fail();
    else await ordinary();
    if(phase==="error click") hold();
    else refresh();
  }
  if(phase==="retry" || phase==="error click") await user.click(step);
  else {
    act(()=>step.focus());
    await user.keyboard("{Enter}");
  }
  expect(step.textContent).toBe("…4(a)");
  expect(open).not.toHaveBeenCalled();
  await finish();
  expect(open).toHaveBeenCalledTimes(1);
  expect(open).toHaveBeenCalledWith({projectId:"p",matrix:"m",group:"g",row:"r",token:"4(a)",basis:true,retest:"round-5"});
  expect(api.getGroupCompletion).toHaveBeenCalledTimes(phase==="first read"?1:2);
  expect(api.manageGroup).not.toHaveBeenCalled();
});

it("does not treat a missing step record as evidence that the delayed destination is ordinary",async()=>{
  const {user,step,missing}=delayedVisit();
  await user.click(step);
  await missing();
  expect(open).not.toHaveBeenCalled();
  expect(screen.getByRole("alert").textContent).toContain("Cannot verify this step");
});

it("only opens the last selected ordinary step when the read finishes",async()=>{
  const {user,step,finish}=delayedVisit();
  await user.click(step);
  await user.click(screen.getByRole("button",{name:"4"}));
  expect(open).not.toHaveBeenCalled();
  await finish();
  expect(open).toHaveBeenCalledExactlyOnceWith({projectId:"p",matrix:"m",group:"g",row:"r",token:"4"});
});

it.each(["escape","blur","filter","failure","leave"])("cancels a waiting step on %s without replay",async action=>{
  const {user,step,fail,refresh,finish}=delayedVisit();
  await user.click(step);
  if(action==="escape") await user.keyboard("{Escape}");
  if(action==="blur") await user.tab();
  if(action==="leave") fireEvent(window,new Event("blur"));
  if(action==="filter") fireEvent.change(screen.getByRole("combobox"),{target:{value:"tested"}});
  if(action==="failure") {
    await fail();
    expect(screen.getByRole("alert").textContent).toContain("Refresh");
    refresh();
  }
  await finish();
  expect(open).not.toHaveBeenCalled();
  expect(api.manageGroup).not.toHaveBeenCalled();
});

it("does not silently drop a retest target when its Matrix button is used during a refresh",async()=>{
  const target={row_id:"r",step_token:"4(a)",retest_id:"round-4"};
  api.getGroupCompletion.mockResolvedValueOnce(snapshot({steps:[steps[0],{...steps[1],...target}]}));
  const panel=await details();
  fireEvent.click(panel.getByRole("button",{name:"Close group details"}));
  api.getGroupCompletion.mockReturnValueOnce(new Promise(()=>{}));
  fireEvent.focus(window);
  const step=screen.getByRole("button",{name:"4(a)"});
  expect(step.textContent).toBe("…4(a)");
  fireEvent.click(step);
  expect(open).toHaveBeenCalledWith({projectId:"p",matrix:"m",group:"g",row:"r",token:"4(a)",basis:true,retest:"round-4"});
});

it("keeps a rejected backfill editable and shows the conflicting step and local time",async()=>{
  const target={row_id:"r",step_token:"4(a)",retest_id:"round-2",reason:"Second request"};
  api.getGroupCompletion.mockResolvedValue(snapshot({status:"on_hold",steps:[steps[0],{...steps[1],...target}],
    management:{...management,pending:[target],actions:["resume","complete","cancel"]}}));
  const panel=await details();
  const complete=()=>fireEvent.click(panel.getByRole("button",{name:"Record retest completion"}));
  complete();
  const step=panel.getByRole("checkbox",{name:/Step 4\(a\)/}) as HTMLInputElement;
  const verify=panel.getByRole("checkbox",{name:/I verified/}) as HTMLInputElement;
  const time=panel.getByLabelText(/Earlier completion time/) as HTMLInputElement;
  const note=panel.getByLabelText("Details (optional)") as HTMLTextAreaElement;
  fireEvent.click(step);
  fireEvent.change(time,{target:{value:"2026-12-26T09:12"}});
  fireEvent.change(note,{target:{value:"Check again"}});
  fireEvent.click(verify);
  const previous="2026-12-27T01:15:02.615944+00:00";
  const message=`Step 4(a) was completed in a previous retest at ${previous}. Check the completion time for this retest.`;
  api.manageGroup.mockRejectedValueOnce(new ApiRequestError(message,422,message));
  complete();
  const alert=await panel.findByRole("alert");
  expect(alert.textContent).toContain("Step 4(a) was completed in a previous retest");
  expect(alert.textContent).toContain(new Date(previous).toLocaleString("en-GB",{dateStyle:"medium",timeStyle:"short"}));
  expect(step.checked && verify.checked).toBe(true);
  expect(time.value).toBe("2026-12-26T09:12");
  expect(note.value).toBe("Check again");
  fireEvent.change(time,{target:{value:"2026-12-27T09:19"}});
  api.manageGroup.mockImplementationOnce(async(_,command)=>({...snapshot({status:"on_hold",
    management:{...management,actions:["resume"],history:[command],revision:2}}),management_revision:2}));
  complete();
  await panel.findByText("Saved");
  expect(api.manageGroup.mock.calls[1][1]).toMatchObject({confirmed:true,detail:"Check again",
    occurred_at:new Date("2026-12-27T09:19").toISOString(),steps:[{step_token:"4(a)",retest_id:"round-2"}]});
});
