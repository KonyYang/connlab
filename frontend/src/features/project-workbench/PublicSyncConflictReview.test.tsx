import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as api from "../../api/client";
import { ProjectFolderActionsSurface } from "./ProjectFolderTaskList";
import type { ProjectFolderTaskRow, SyncConflictReview } from "./projectFolderTaskSelectors";

function missing(name: string, token: string): api.PublicFolderWorkflowItem {
  return { kind: "file", action: "conflict", status: "conflict", relative_path: `Submitted Material/${name}`,
    local_path: null, public_path: null, message: "", reason: "public_missing", restore_token: token };
}
const pdf = missing("需求.pdf", "original-pdf");
const ppt = missing("需求.pptx", "original-pptx");
const base: SyncConflictReview = {projectId: "P1", version: "P1/a", summary: "已新增 1 个，15 个未变", items: [pdf, ppt]};
function surface(review: SyncConflictReview) {
  const row: ProjectFolderTaskRow = {title:"Public working copy", key:"public_working_copy", iconName:"cloud-sync",
    statusLabel:"", status:"neutral", summary:"", context:"", blockers:[], warnings:[], operation:"sync",
    actionTarget:"public_folder_workflow_sync", syncReview: review};
  return <ProjectFolderActionsSurface tasks={[row]} />;
}
afterEach(() => {vi.restoreAllMocks();});

describe("resolving sync conflicts in the working-copy row", () => {
  it("waits for the operator, confines selection to one dialog and returns focus on Escape", async () => {
    const user = userEvent.setup();
    const restore = vi.fn();
    render(surface({...base, restore}));
    const trigger = screen.getByRole("button", {name:"处理 2 个文件"});
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
    await user.click(trigger);
    const dialog = screen.getByRole("dialog", {name:"公共目录缺少 2 个文件"});
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(dialog.contains(document.activeElement)).toBe(true);
    const selectPdf = within(dialog).getByRole("checkbox", {name:"需求.pdf"});
    expect(selectPdf).toHaveProperty("checked", false);
    await user.click(selectPdf);
    expect(within(dialog).getByRole("button", {name:"补回所选文件（1）"})).toHaveProperty("disabled", false);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);
    expect(restore).not.toHaveBeenCalled();
    await user.click(trigger);
    expect(within(screen.getByRole("dialog")).getByRole("button", {name:"补回所选文件（0）"})).toHaveProperty("disabled", true);
  });

  it("keeps keyboard dismissal available after only one file is restored", async () => {
    const user = userEvent.setup();
    let finishRestore!: (value: api.PublicSyncRestoreResult) => void;
    const restore = vi.fn(() => new Promise<api.PublicSyncRestoreResult>(resolve => { finishRestore = resolve; }));
    render(surface({...base, restore}));
    await user.click(screen.getByRole("button", {name:"处理 2 个文件"}));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("checkbox", {name:"需求.pdf"}));
    const confirm = within(dialog).getByRole("button", {name:"补回所选文件（1）"});
    await user.click(confirm);
    expect(dialog.getAttribute("aria-busy")).toBe("true");
    // Browsers blur the focused button when it is disabled. jsdom retains its focus.
    confirm.blur();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("dialog")).toBe(dialog);

    await act(async () => {
      finishRestore({items:[{relative_path:pdf.relative_path, status:"restored", message:"done"}]});
    });
    expect(screen.getByRole("dialog", {name:"公共目录缺少 1 个文件"})).toBe(dialog);
    expect(dialog.contains(document.activeElement)).toBe(true);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", {name:"处理 1 个文件"}));
  });

  it("shows a recoverable error in the same dialog and retries the original selection", async () => {
    const user = userEvent.setup();
    const restore = vi.fn().mockRejectedValueOnce(new Error("公共目录暂时离线"))
      .mockResolvedValueOnce({items:[{relative_path:pdf.relative_path, status:"restored", message:"done"}]});
    render(surface({...base, items:[pdf], restore}));
    await user.click(screen.getByRole("button", {name:"处理 1 个文件"}));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("checkbox", {name:"需求.pdf"}));
    const confirm = within(dialog).getByRole("button", {name:"补回所选文件（1）"});
    await user.click(confirm);
    expect(within(dialog).getByRole("alert").textContent).toBe("公共目录暂时离线");
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    await user.click(confirm);
    expect(restore).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("status"));
    expect(screen.getByRole("status").textContent).toContain("已补回 1 个文件");
  });

  it("groups the missing files, opens their parent, dismisses without writing, and restores only the next selection", async () => {
    const user = userEvent.setup();
    const inspect = vi.spyOn(api, "inspectPublicSyncConflict").mockResolvedValue({message:"opened"});
    const restore = vi.fn().mockResolvedValue({items:[{relative_path:pdf.relative_path,status:"restored",message:"done"}]});
    render(surface({...base, restore}));
    await user.click(screen.getByRole("button", {name:"处理 2 个文件"}));
    expect(screen.getAllByRole("group", {name:"Submitted Material"})).toHaveLength(1);
    expect(screen.getByRole("button", {name:"补回所选文件（0）"})).toHaveProperty("disabled",true);
    await user.click(screen.getByRole("button", {name:"打开所在目录"}));
    expect(inspect).toHaveBeenCalledWith("P1",pdf.relative_path,"public_parent");
    await user.click(screen.getByRole("checkbox", {name:"需求.pptx"}));
    await user.click(screen.getByRole("button", {name:"稍后处理"}));
    expect(restore).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", {name:"处理 2 个文件"}));
    expect(screen.getByRole("checkbox",{name:"需求.pptx"})).toHaveProperty("checked",false);
    await user.click(screen.getByRole("checkbox",{name:"需求.pdf"}));
    await user.click(screen.getByRole("button",{name:/补回所选文件/}));
    expect(restore).toHaveBeenCalledWith([{relative_path:pdf.relative_path,restore_token:"original-pdf"}]);
    expect(within(screen.getByRole("dialog", {name:"公共目录缺少 1 个文件"})).getByRole("status").textContent).toContain("已补回 1 个文件");
    expect(screen.queryByRole("checkbox",{name:"需求.pdf"})).toBeNull();
    const recheck = vi.spyOn(api,"recheckPublicSyncConflicts").mockResolvedValue({items:[
      {relative_path:ppt.relative_path,status:"changed",message:"可补回",item:{...ppt,restore_token:"fresh"}}
    ]});
    await user.click(screen.getByRole("checkbox",{name:"需求.pptx"}));
    await user.click(screen.getByRole("button",{name:"重新检查"}));
    expect(recheck).toHaveBeenCalledWith("P1",[ppt.relative_path]);
    expect(screen.getByRole("checkbox",{name:"需求.pptx"})).toHaveProperty("checked",false);
    expect(restore).toHaveBeenCalledTimes(1);
  });
  it("only offers viewing the two files after a colleague creates a different public copy and retains blocked outcomes", async () => {
    const user = userEvent.setup();
    const inspect = vi.spyOn(api, "inspectPublicSyncConflict").mockResolvedValue({message:"opened"});
    const restore = vi.fn().mockResolvedValue({items:[
      {relative_path:pdf.relative_path,status:"changed",message:"同名文件已出现",item:{...pdf,reason:"content_differs",restore_token:null}},
      {relative_path:ppt.relative_path,status:"blocked",message:"公共目录暂时不可用"}]});
    render(surface({...base,restore}));
    await user.click(screen.getByRole("button",{name:"处理 2 个文件"}));
    for (const box of screen.getAllByRole("checkbox")) await user.click(box);
    await user.click(screen.getByRole("button",{name:/补回所选文件/}));
    expect(restore.mock.calls[0][0]).toHaveLength(2);
    expect(within(screen.getByRole("dialog")).getByText("同名文件已出现")).toBeTruthy();
    expect(screen.queryByRole("checkbox")).toBeNull();
    await user.click(screen.getByRole("button",{name:"查看本地文件"}));
    await user.click(screen.getByRole("button",{name:"查看公共文件"}));
    expect(inspect.mock.calls).toEqual([["P1",pdf.relative_path,"local_file"],["P1",pdf.relative_path,"public_file"]]);
    expect(screen.getByText("公共目录暂时不可用")).toBeTruthy();
    const fresh = {...ppt,restore_token:"new-pptx"};
    const recheck = vi.spyOn(api, "recheckPublicSyncConflicts").mockResolvedValue({items:[
      {relative_path:pdf.relative_path,status:"changed",message:"两个版本内容不同",item:{...pdf,reason:"content_differs",restore_token:null}},
      {relative_path:ppt.relative_path,status:"changed",message:"可从本地补回",item:fresh}
    ]});
    await user.click(screen.getByRole("button",{name:"重新检查"}));
    expect(recheck).toHaveBeenCalledWith("P1",[pdf.relative_path,ppt.relative_path]);
    expect(screen.getByRole("checkbox",{name:"需求.pptx"})).toHaveProperty("checked",false);
  });
  it("rechecks a content difference directly and recognizes a manual reconciliation", async () => {
    const user = userEvent.setup();
    const restore = vi.fn();
    const recheck = vi.spyOn(api,"recheckPublicSyncConflicts").mockResolvedValue({items:[
      {relative_path:pdf.relative_path,status:"current",message:"两边内容已一致"}
    ]});
    render(surface({...base,items:[{...pdf,reason:"content_differs",restore_token:null}],restore}));
    await user.click(screen.getByRole("button",{name:"处理 1 个文件"}));
    await user.click(screen.getByRole("button",{name:"重新检查"}));
    expect(recheck).toHaveBeenCalledWith("P1",[pdf.relative_path]);
    expect(restore).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("status"));
    expect(screen.getByRole("status").textContent).toContain("1 个文件两边已一致");
    expect(screen.queryByRole("button",{name:"查看本地文件"})).toBeNull();
  });
  it("explains an unavailable restore and reports when viewing a file opens its folder", async () => {
    const user = userEvent.setup();
    const note = "公共父目录已变化，请打开项目公共目录核对。";
    vi.spyOn(api, "inspectPublicSyncConflict").mockResolvedValue({message:"已打开所在目录，可在其中查看 需求.pptx。"});
    render(surface({...base,restore:vi.fn(),items:[
      {...pdf,restore_token:null,message:note},{...ppt,reason:"content_differs",restore_token:null}
    ]}));
    await user.click(screen.getByRole("button",{name:"处理 2 个文件"}));
    expect(screen.getByRole("checkbox",{name:"需求.pdf"})).toHaveProperty("disabled",true);
    expect(screen.getByText(note)).toBeTruthy();
    await user.click(screen.getByRole("button",{name:"查看公共文件"}));
    expect(screen.getByText("已打开所在目录，可在其中查看 需求.pptx。")).toBeTruthy();
  });

  it("locks restore on double click and clears selections and late responses when the review changes", async () => {
    const user = userEvent.setup();
    let resolve!: (value: api.PublicSyncRestoreResult) => void;
    const restore = vi.fn().mockImplementation(() => new Promise(done => {resolve=done;}));
    const {rerender}=render(surface({...base,restore}));
    await user.click(screen.getByRole("button",{name:"处理 2 个文件"}));
    await user.click(screen.getByRole("checkbox",{name:"需求.pdf"}));
    await user.dblClick(screen.getByRole("button",{name:/补回所选文件/}));
    expect(restore).toHaveBeenCalledTimes(1);
    await user.keyboard("{Escape}");
    expect(screen.getByRole("dialog")).toBeTruthy();
    rerender(surface({...base,projectId:"P2",version:"P2/new",restore}));
    await act(async () => {resolve({items:[{relative_path:pdf.relative_path,status:"restored",message:"done"}]});});
    expect(screen.queryByText(/已补回/)).toBeNull();
    await user.click(screen.getByRole("button",{name:"处理 2 个文件"}));
    await waitFor(() => expect(screen.getByRole("checkbox",{name:"需求.pdf"})).toHaveProperty("checked",false));
  });
});
