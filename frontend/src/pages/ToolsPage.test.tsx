import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  downloadStandaloneCustomerReport,
  encryptLocalFile,
  readStandaloneCustomerReportJob,
  updateStandaloneEquipmentList,
} from "../api/client";
import { inspectUploadedCustomerSource, startInspectedCustomerReport } from "../api/customerContent";
import { inspectStandaloneReportHeader, saveStandaloneReportHeader } from "../api/reportChapters";
vi.mock("../api/reportChapters", () => ({
  inspectStandaloneReportHeader: vi.fn(),
  saveStandaloneReportHeader: vi.fn(),
}));
vi.mock("../api/customerContent", () => {
  const inspect = vi.fn();
  return {inspectUploadedCustomerSource:inspect, supportsLocalCustomerSelection:() => false,
    startInspectedCustomerReport:vi.fn(), discardCustomerInput:vi.fn().mockResolvedValue(undefined)};
});
import { ToolsPage } from "./ToolsPage";

vi.mock("../api/client", () => ({
  downloadStandaloneCustomerReport: vi.fn(),
  encryptStandaloneCopy: vi.fn(),
  encryptStandaloneFolder: vi.fn(),
  encryptLocalFolder: vi.fn(),
  encryptLocalFile: vi.fn(),
  readStandaloneCustomerReportJob: vi.fn(),
  startStandaloneCustomerReport: vi.fn(),
  updateStandaloneEquipmentList: vi.fn(),
}));

vi.mock("../api/mechanicalSummary", () => ({
  previewMechanicalFolder: vi.fn().mockResolvedValue({project: "", ready: false, sections: [], ignored: [], errors: []}),
  generateMechanicalFolder: vi.fn(),
}));

const startCustomerReportMock = vi.mocked(startInspectedCustomerReport);
const readCustomerReportMock = vi.mocked(readStandaloneCustomerReportJob);
const downloadCustomerReportMock = vi.mocked(downloadStandaloneCustomerReport);
const encryptCopyMock = vi.mocked(encryptLocalFile);
const savedEncryption = { cancelled: false as const, folder: "D:/Lab", summary: { succeeded: 1, failed: 0, skipped: 0 },
  entries: [{ file: "sample.docx", status: "Encrypted", reason: "", output: "sample_Secured.docx" }] };

describe("ToolsPage", () => {
  it("orders the tool actions by the laboratory workflow", async () => {
    render(<ToolsPage />);
    expect(screen.getAllByRole("button").map(button => button.getAttribute("aria-label") ?? button.textContent?.trim())).toEqual([
      "Matrix and Fee planning", "Updated Report Equipments", "Mechanical Summary", "Drawing T-rise",
      "Generate Customer Report", "Edit Report…", "Encrypt one file…", "Encryption options",
    ]);
    fireEvent.change(screen.getByLabelText("Select mechanical test folder"), {
      target: { files: [new File(["source"], "review.pdf", { type: "application/pdf" })] },
    });
    await act(async () => undefined);
    const actions = screen.getByRole("group", { name: "Tool actions" });
    const review = screen.getByRole("region", { name: "Mechanical Summary Review" });
    expect(actions.compareDocumentPosition(review) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(actions).queryByRole("region", { name: "Mechanical Summary Review" })).toBeNull();
  });
  it("keeps project receiving in Projects rather than exposing competing Tools entries", () => {
    render(<ToolsPage />);
    expect(screen.queryByRole("button", { name: "Import Projects" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Import Legacy Projects" })).toBeNull();
    expect(screen.queryByText("Keep Folders in Place")).toBeNull();
    expect(screen.getByRole("article", { name: "Mechanical Summary" })).toBeTruthy();
    expect(screen.queryAllByRole("heading")).toHaveLength(0);
  });

  beforeEach(() => {
    // jsdom does not implement the browser's native dialog lifecycle.
    HTMLDialogElement.prototype.showModal ??= function () { this.setAttribute("open", ""); };
    HTMLDialogElement.prototype.close ??= function () { this.removeAttribute("open"); };
    vi.clearAllMocks();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    vi.stubGlobal("URL", {
      createObjectURL: vi.fn(() => "blob:tools"),
      revokeObjectURL: vi.fn(),
    });
    vi.mocked(inspectUploadedCustomerSource).mockResolvedValue({source_sha256:'sha',input_id:'input',fields:[],decisions:{},samples:[],temperatures:[]});
    startCustomerReportMock.mockResolvedValue({
      operation_id: "operation-1",
      status: "queued",
      stage: "queued",
      elapsed_seconds: 0,
      message: null,
    });
    readCustomerReportMock
      .mockResolvedValueOnce({
        operation_id: "operation-1",
        status: "running",
        stage: "cleaning_content",
        elapsed_seconds: 4.2,
        message: null,
      })
      .mockResolvedValueOnce({
        operation_id: "operation-1",
        status: "completed",
        stage: "completed",
        elapsed_seconds: 7.4,
        message: null,
        file_name: "sample-CR.docx",
      });
    downloadCustomerReportMock.mockResolvedValue({
      blob: new Blob(["report"]),
      fileName: "sample-CR.docx",
    });
    encryptCopyMock.mockResolvedValue(savedEncryption);
  });

  it("edits the report number of a standalone Word copy from Tools", async () => {
    const field = {kind:"paragraph",editable:true,header_area:"first",header_variant:"First page"} as const;
    vi.mocked(inspectStandaloneReportHeader).mockResolvedValue({
      source_sha256:"original",chapter:{id:"header",number:0,title:"0. Header",blocks:[
        {...field,id:"n",field_key:"report_number",label:"Report no.",text:"DL-OLD"},
        {...field,id:"t",field_key:"title",label:"Title",text:"Original title"},
        {...field,id:"r",field_key:"requestor",label:"Requestor",text:"Original requestor"},
      ]},
    });
    vi.mocked(saveStandaloneReportHeader).mockResolvedValue({
      fileName:"Original_HeaderUpdated.docx",blob:new Blob(["new copy"]),
    });
    const user=userEvent.setup();
    render(<ToolsPage />);
    const file=new File(["source"],"Original.docx");
    await user.upload(screen.getByLabelText("Word report to edit"),file);
    const dialog=within(await screen.findByRole("dialog",{name:"Edit report header"}));
    const number=await dialog.findByRole("textbox",{name:"Report no."});
    expect(number).toMatchObject({value:"DL-OLD",readOnly:false});
    expect(dialog.getByRole("textbox",{name:"Title"})).toHaveProperty("value","Original title");
    const save=dialog.getByRole("button",{name:"Save a copy"});
    expect(save).toHaveProperty("disabled",true);
    fireEvent.change(number,{target:{value:"DL-NEW"}});
    await user.click(save);
    expect(await screen.findByText("Downloaded Original_HeaderUpdated.docx")).toBeTruthy();
    expect(saveStandaloneReportHeader).toHaveBeenCalledExactlyOnceWith(file,"original",[{id:"n",text:"DL-NEW"}]);
  });

  it("generates without review and offers the completed filename and download action", async () => {
    const user = userEvent.setup();
    render(<ToolsPage />);
    const file = new File(["internal"], "sample.docx", { type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document" });

    await user.upload(screen.getByLabelText("Select Internal Report"), file);

    expect((await screen.findByRole("status", { name: "Customer report ready" })).textContent).toBe("sample-CR.docx");
    expect(downloadCustomerReportMock).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Download Word report" }));
    await screen.findByRole("status", { name: "Downloaded File" });
    expect(screen.queryByText(/seconds elapsed/)).toBeNull();
    expect(inspectUploadedCustomerSource).toHaveBeenCalledWith(file);
    expect(startCustomerReportMock).toHaveBeenCalledWith('input',{});
    expect(readCustomerReportMock).toHaveBeenCalledWith("operation-1");
    expect(downloadCustomerReportMock).toHaveBeenCalledWith("operation-1");
  });

  it("offers to choose another report when upload inspection rejects the source", async () => {
    vi.mocked(inspectUploadedCustomerSource).mockRejectedValueOnce(new Error("Choose an internal Laboratory Test Report."));
    const user = userEvent.setup();
    render(<ToolsPage />);
    const picker = screen.getByLabelText("Select Internal Report");
    await user.upload(picker, new File(["wrong"], "Customer.docx"));
    expect((await screen.findByRole("alert")).textContent).toContain("Choose an internal Laboratory Test Report");
    expect(startCustomerReportMock).not.toHaveBeenCalled();
    const choose = vi.spyOn(picker, "click");
    await user.click(screen.getByRole("button", { name: "Choose another report…" }));
    expect(choose).toHaveBeenCalledTimes(1);
  });

  it("shows the backend generation stage and elapsed time while the report is running", async () => {
    let releaseStatus: ((value: {
      operation_id: string;
      status: "running";
      stage: "cleaning_content";
      elapsed_seconds: number;
      message: null;
    }) => void) | undefined;
    readCustomerReportMock.mockReset();
    readCustomerReportMock.mockReturnValue(new Promise((resolve) => {
      releaseStatus = resolve;
    }));
    const user = userEvent.setup();
    render(<ToolsPage />);
    const file = new File(["internal"], "large-report.docx");

    await user.upload(screen.getByLabelText("Select Internal Report"), file);
    expect(await screen.findByText(/Waiting for the previous customer-report task/)).toBeTruthy();

    releaseStatus?.({
      operation_id: "operation-1",
      status: "running",
      stage: "cleaning_content",
      elapsed_seconds: 18.6,
      message: null,
    });

    expect(await screen.findByText(/Cleaning internal-only content/)).toBeTruthy();
    expect(screen.getByText(/19 seconds elapsed/)).toBeTruthy();
  });

  it("selects a local Office file and reports the saved sibling without downloading", async () => {
    const user = userEvent.setup();
    render(<ToolsPage />);
    await user.click(screen.getByRole("button", { name: "Encrypt one file…", exact: true }));
    expect(encryptCopyMock).toHaveBeenCalledWith();
    expect((await screen.findByRole("status", { name: "Saved Encrypted File" })).textContent).toContain("sample_Secured.docx");
    expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
  });

  it("expands both encryption choices and leaves cancellation idle", async () => {
    const user = userEvent.setup();
    render(<ToolsPage />);
    encryptCopyMock.mockResolvedValueOnce({ cancelled: true });
    expect(screen.queryByRole("heading", { name: "Select Office File or Folder" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Encryption options" }));
    const action = screen.getByRole("menuitem", { name: /Encrypt one file/ });
    expect(screen.getByRole("menuitem", { name: /Encrypt files in a folder/ })).toBeTruthy();
    expect(screen.queryByLabelText("Select Office File")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Encrypt a Copy" })).toBeNull();
    await user.click(action);
    expect(encryptCopyMock).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).toBeNull();
    expect(screen.getByRole("button", { name: "Encrypt one file…", exact: true })).toBeTruthy();
    expect(screen.queryByRole("status", { name: "Saved Encrypted File" })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("keeps encryption failure feedback on cancellation and allows retrying the same Office file", async () => {
    encryptCopyMock.mockRejectedValueOnce(new Error("Close the Office file and try again."));
    const user = userEvent.setup();
    render(<ToolsPage />);
    const action = screen.getByRole("button", { name: "Encrypt one file…", exact: true });
    await user.click(action);
    expect((await screen.findByRole("alert")).textContent).toContain("Close the Office file");
    encryptCopyMock.mockResolvedValueOnce({ cancelled: true });
    await user.click(action);
    expect(screen.getByRole("alert").textContent).toContain("Close the Office file");
    expect(encryptCopyMock).toHaveBeenCalledTimes(2);
    await user.click(action);
    expect((await screen.findByRole("status", { name: "Saved Encrypted File" })).textContent).toContain("sample_Secured.docx");
    expect(encryptCopyMock).toHaveBeenCalledTimes(3);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("prevents repeated native selections and discards late saved-file feedback after leaving Tools", async () => {
    let complete!: (value: Awaited<ReturnType<typeof encryptLocalFile>>) => void;
    encryptCopyMock.mockReturnValueOnce(new Promise(done => { complete = done; }));
    const user = userEvent.setup();
    const rendered = render(<ToolsPage />);
    await user.click(screen.getByRole("button", { name: "Encrypt one file…", exact: true }));
    const pending = screen.getByRole("button", { name: "Working..." }) as HTMLButtonElement;
    expect(pending.disabled).toBe(true);
    await user.click(pending);
    expect(encryptCopyMock).toHaveBeenCalledTimes(1);
    rendered.unmount();
    await act(async () => complete(savedEncryption));
    expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
  });

  it("shows the customer report action without a redundant heading and does nothing when cancelled", async () => {
    const user = userEvent.setup();
    render(<ToolsPage />);
    const picker = screen.getByLabelText("Select Internal Report") as HTMLInputElement;
    const choose = vi.spyOn(picker, "click");

    expect(within(screen.getByRole("article", { name: "Internal Report → Customer Report" }))
      .queryByRole("heading", { name: "Select Internal Report" })).toBeNull();
    const action = screen.getByRole("button", { name: "Generate Customer Report" });
    await user.click(action);
    expect(choose).toHaveBeenCalledTimes(1);
    expect(picker.hidden).toBe(true);
    expect(screen.queryByRole("heading", { name: "Internal Report → Customer Report" })).toBeNull();
    fireEvent.change(picker, { target: { files: [] } });
    expect(startCustomerReportMock).not.toHaveBeenCalled();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("button", { name: "Generate Customer Report" })).toBeTruthy();
  });

  it("allows choosing the same report again after failure and preserves feedback when cancelled", async () => {
    startCustomerReportMock.mockRejectedValueOnce(Object.assign(new Error("Choose a compatible Internal Report."),{status:422}));
    const user = userEvent.setup();
    render(<ToolsPage />);
    const picker = screen.getByLabelText("Select Internal Report") as HTMLInputElement;
    const file = new File(["internal"], "sample.docx");
    await user.upload(picker, file);
    expect((await screen.findByRole("alert")).textContent).toContain("compatible Internal Report");
    expect(picker.value).toBe("");
    fireEvent.change(picker, { target: { files: [] } });
    expect(screen.getByRole("alert").textContent).toContain("compatible Internal Report");
    expect(startCustomerReportMock).toHaveBeenCalledTimes(1);
    await user.upload(picker, file);
    expect((await screen.findByRole("status", { name: "Customer report ready" })).textContent).toBe("sample-CR.docx");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(startCustomerReportMock).toHaveBeenCalledTimes(2);
    expect(inspectUploadedCustomerSource).toHaveBeenLastCalledWith(file);
    expect(startCustomerReportMock).toHaveBeenLastCalledWith('input',{});
  });

  it("blocks repeated selections while starting and discards report completion after leaving Tools", async () => {
    let complete!: (value: Awaited<ReturnType<typeof startInspectedCustomerReport>>) => void;
    startCustomerReportMock.mockReturnValueOnce(new Promise(done => { complete = done; }));
    const user = userEvent.setup();
    const rendered = render(<ToolsPage />);
    const picker = screen.getByLabelText("Select Internal Report") as HTMLInputElement;
    const file = new File(["internal"], "sample.docx");
    await user.upload(picker, file);
    expect(picker.disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Generate Customer Report" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(picker, { target: { files: [file] } });
    expect(startCustomerReportMock).toHaveBeenCalledTimes(1);
    rendered.unmount();
    await act(async () => complete({ operation_id: "operation-1", status: "completed", stage: "completed", elapsed_seconds: 1, message: null }));
    expect(downloadCustomerReportMock).not.toHaveBeenCalled();
    expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
  });

  it("discards a late customer report download after leaving Tools", async () => {
    startCustomerReportMock.mockResolvedValueOnce({ operation_id: "operation-1", status: "completed", stage: "completed", elapsed_seconds: 1, message: null });
    let complete!: (value: Awaited<ReturnType<typeof downloadStandaloneCustomerReport>>) => void;
    downloadCustomerReportMock.mockReturnValueOnce(new Promise(done => { complete = done; }));
    const user = userEvent.setup();
    const rendered = render(<ToolsPage />);
    await user.upload(screen.getByLabelText("Select Internal Report"), new File(["internal"], "sample.docx"));
    await user.click(await screen.findByRole("button", { name: "Download Word report" }));
    expect(downloadCustomerReportMock).toHaveBeenCalledWith("operation-1");
    rendered.unmount();
    await act(async () => complete({ blob: new Blob(["report"]), fileName: "late-CR.docx" }));
    expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
  });

  it("updates equipment in a downloaded report copy and shows only actual review items", async () => {
    vi.mocked(updateStandaloneEquipmentList).mockResolvedValue({
      blob: new Blob(["updated"]), fileName: "Internal_EquipmentUpdated.docx",
      review: { filled: 2, unmatched: ["DG-Q-9999"], incomplete: [], expired: [],
                omitted: { unmatched: 0, incomplete: 0, expired: 0 } },
    });
    render(<ToolsPage />);
    const report = new File(["original"], "Internal.docx");
    fireEvent.change(screen.getByLabelText("Internal Report for Equipment Update"), {
      target: { files: [report] },
    });
    const sourceDialog = screen.getByRole("dialog", { name: "Equipment Source" });
    expect(updateStandaloneEquipmentList).not.toHaveBeenCalled();
    fireEvent.click(screen.getByLabelText("Enter Equipment IDs"));
    fireEvent.change(screen.getByLabelText("Equipment IDs"), { target: { value: "Q-0033, Q-9999" } });
    fireEvent.click(within(sourceDialog).getByRole("button", { name: "Update" }));
    expect((await screen.findByRole("status", { name: "Downloaded File" })).textContent).toBe("Internal_EquipmentUpdated.docx");
    expect(screen.getByRole("alert").textContent).toContain(
      "Equipment IDs not found in the calibration workbook: DG-Q-9999. Use DG-Q-XXXX or DG-L-XXXX with four digits (e.g., DG-Q-0913). If an ID is correct but missing, add it to the workbook.",
    );
    expect(screen.queryByText(/Missing Information:/)).toBeNull();
    expect(updateStandaloneEquipmentList).toHaveBeenCalledWith(report, { referencesText: "Q-0033, Q-9999" });
    expect(HTMLAnchorElement.prototype.click).toHaveBeenCalled();
  });

  it("opens the equipment source dialog only after choosing a report and returns focus on cancellation", async () => {
    const user = userEvent.setup();
    render(<ToolsPage />);
    const card = screen.getByRole("article", { name: "Update Equipment List" });
    expect(within(card).queryByRole("heading", { name: "Select Internal Report" })).toBeNull();
    expect(within(card).getAllByRole("button")).toHaveLength(1);
    const opener = within(card).getByRole("button", { name: "Updated Report Equipments" });
    const picker = screen.getByLabelText("Internal Report for Equipment Update") as HTMLInputElement;
    const choose = vi.spyOn(picker, "click");
    await user.click(opener);
    expect(choose).toHaveBeenCalledTimes(1);
    expect(picker.hidden).toBe(true);
    fireEvent.change(picker, { target: { files: [] } });
    expect(screen.queryByRole("dialog")).toBeNull();
    const report = new File(["report"], "Internal.docx");
    fireEvent.change(picker, { target: { files: [report] } });
    expect(picker.value).toBe("");
    let sourceDialog = screen.getByRole("dialog", { name: "Equipment Source" });
    expect(within(sourceDialog).getByText("Internal.docx")).toBeTruthy();
    expect(document.activeElement).toBe(within(sourceDialog).getByLabelText("EquipmentID.docx"));
    await user.click(within(sourceDialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
    expect(document.body.style.overflow).not.toBe("hidden");
    fireEvent.change(picker, { target: { files: [report] } });
    sourceDialog = screen.getByRole("dialog", { name: "Equipment Source" });
    fireEvent(sourceDialog, new Event("cancel", { cancelable: true }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
    expect(updateStandaloneEquipmentList).not.toHaveBeenCalled();
  });

  it("uploads equipment selection and hides healthy review information", async () => {
    vi.mocked(updateStandaloneEquipmentList).mockResolvedValue({
      blob: new Blob(["copy"]), fileName: "copy.docx",
      review: { filled: 1, unmatched: [], incomplete: [], expired: [],
                omitted: { unmatched: 0, incomplete: 0, expired: 0 } },
    });
    render(<ToolsPage />);
    const report = new File(["report"], "report.docx");
    const selection = new File(["equipment"], "EquipmentID.docx");
    fireEvent.change(screen.getByLabelText("Internal Report for Equipment Update"), { target: { files: [report] } });
    const sourceDialog = screen.getByRole("dialog", { name: "Equipment Source" });
    fireEvent.change(screen.getByLabelText("Select EquipmentID.docx"), { target: { files: [selection] } });
    fireEvent.click(within(sourceDialog).getByRole("button", { name: "Update" }));
    expect(await screen.findByText("copy.docx")).toBeTruthy();
    expect(updateStandaloneEquipmentList).toHaveBeenCalledWith(report, { equipmentFile: selection });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.change(screen.getByLabelText("Internal Report for Equipment Update"), { target: { files: [report] } });
    fireEvent.click(screen.getByLabelText("Enter Equipment IDs"));
    expect(screen.queryByText("copy.docx")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Update" }));
    expect(screen.getByRole("alert").textContent).toContain("enter equipment IDs");
    expect(updateStandaloneEquipmentList).toHaveBeenCalledTimes(1);
  });

  it("shows failed update guidance without starting a download", async () => {
    vi.mocked(updateStandaloneEquipmentList).mockRejectedValue(new Error("Check the workbook in Settings."));
    render(<ToolsPage />);
    fireEvent.change(screen.getByLabelText("Internal Report for Equipment Update"), {
      target: { files: [new File(["report"], "report.docx")] },
    });
    fireEvent.click(screen.getByLabelText("Enter Equipment IDs"));
    fireEvent.change(screen.getByLabelText("Equipment IDs"), { target: { value: "Q-0033" } });
    fireEvent.click(screen.getByRole("button", { name: "Update" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Settings");
    expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
    expect(screen.queryByRole("status")).toBeNull();
    fireEvent.change(screen.getByLabelText("Equipment IDs"), { target: { value: "  Q-0034  " } });
    expect(screen.queryByRole("alert")).toBeNull();
    vi.mocked(updateStandaloneEquipmentList).mockResolvedValueOnce({ blob: new Blob(["updated"]), fileName: "retry.docx",
      review: { filled: 1, unmatched: [], incomplete: [], expired: [], omitted: { unmatched: 0, incomplete: 0, expired: 0 } } });
    fireEvent.click(screen.getByRole("button", { name: "Update" }));
    expect((await screen.findByRole("status", { name: "Downloaded File" })).textContent).toBe("retry.docx");
    expect(updateStandaloneEquipmentList).toHaveBeenLastCalledWith(expect.any(File), { referencesText: "Q-0034" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("prevents repeated requests and discards a completed download after leaving Tools", async () => {
    let resolve!: (value: Awaited<ReturnType<typeof updateStandaloneEquipmentList>>) => void;
    vi.mocked(updateStandaloneEquipmentList).mockReturnValue(new Promise((done) => { resolve = done; }));
    const rendered = render(<ToolsPage />);
    const reportInput = screen.getByLabelText("Internal Report for Equipment Update");
    fireEvent.change(reportInput, { target: { files: [new File(["report"], "report.docx")] } });
    fireEvent.click(screen.getByLabelText("Enter Equipment IDs"));
    fireEvent.change(screen.getByLabelText("Equipment IDs"), { target: { value: "Q-0033" } });
    fireEvent.click(screen.getByRole("button", { name: "Update" }));
    const pending = screen.getByRole("button", { name: "Updating..." }) as HTMLButtonElement;
    expect(pending.disabled).toBe(true);
    expect((reportInput as HTMLInputElement).disabled).toBe(true);
    fireEvent.click(pending);
    expect(updateStandaloneEquipmentList).toHaveBeenCalledTimes(1);
    const sourceDialog = screen.getByRole("dialog", { name: "Equipment Source" });
    expect((within(sourceDialog).getByRole("button", { name: "Cancel" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent(sourceDialog, new Event("cancel", { cancelable: true }));
    expect(screen.getByRole("dialog", { name: "Equipment Source" })).toBeTruthy();
    rendered.unmount();
    await act(async () => resolve({ blob: new Blob(["copy"]), fileName: "copy.docx",
      review: { filled: 1, unmatched: [], incomplete: [], expired: [],
                omitted: { unmatched: 0, incomplete: 0, expired: 0 } } }));
    expect(HTMLAnchorElement.prototype.click).not.toHaveBeenCalled();
    expect(document.body.style.overflow).not.toBe("hidden");
  });
});
