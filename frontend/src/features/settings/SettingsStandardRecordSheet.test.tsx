import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { listExternalResources, pickExternalResourcePath, validateExternalResource, type ExternalResource } from "../../api/client";
import { listStandardWorksheets, saveCheckedResource } from "../../api/settingsResources";
import { SettingsPage } from "../../pages/SettingsPage";
import { bindRuntime, clearRuntimeBinding } from "../../runtimeEnvironment";

vi.mock("../../api/client", () => ({
  listExternalResources: vi.fn(), pickExternalResourcePath: vi.fn(), validateExternalResource: vi.fn()
}));
vi.mock("../../api/settingsResources", () => ({listStandardWorksheets: vi.fn(), saveCheckedResource: vi.fn()}));

const standard: ExternalResource = {
  resource_id:"id", resource_type:"standard_record_excel", path:"D:/standard.xlsx",
  worksheet_name:"Methods", active:true, validation_status:"valid", validation_failure_reason:null, last_validated_at:null
};
beforeEach(() => {
  bindRuntime({environment:"development", schema_version:1, instance_id:"test", default_output_paths:{}});
  vi.resetAllMocks();
  vi.mocked(listExternalResources).mockResolvedValue([standard]);
  vi.mocked(validateExternalResource).mockResolvedValue(standard);
  vi.mocked(listStandardWorksheets).mockResolvedValue({sheet_names:["Methods"]});
});
afterEach(() => {clearRuntimeBinding(); vi.unstubAllGlobals();});

const label = "Standards workbook path";
async function open() {
  render(<SettingsPage />);
  fireEvent.click(await screen.findByLabelText(label));
  return screen.getByLabelText(label);
}

it("keeps the LTR password hidden and saves the worksheet with its path only on explicit submission", async () => {
  const input = await open();
  expect(screen.queryByLabelText(/password/i)).toBeNull();
  vi.mocked(saveCheckedResource).mockResolvedValue({...standard,path:"D:/other.xls",worksheet_name:"认可标准"});
  vi.mocked(pickExternalResourcePath).mockResolvedValue({path:"D:/other.xls"});
  fireEvent.click(screen.getByLabelText("Browse file"));
  await waitFor(() => expect(input).toHaveProperty("value", "D:/other.xls"));
  fireEvent.change(screen.getByLabelText("Worksheet"),{target:{value:""}});
  fireEvent.blur(input);
  expect(saveCheckedResource).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Save"));
  await screen.findByText("other.xls");
  expect(saveCheckedResource).toHaveBeenCalledWith("standard_record_excel",{path:"D:/other.xls",active:true,worksheet_name:null});
});

it("ignores late sheet responses, offers manual editing and never silently substitutes a sheet", async () => {
  let finish!: (value:{sheet_names:string[]})=>void;
  vi.mocked(listStandardWorksheets).mockReturnValueOnce(new Promise(resolve=>{finish=resolve;}))
    .mockResolvedValue({sheet_names:["New"]});
  const input = await open();
  await waitFor(()=>expect(listStandardWorksheets).toHaveBeenCalledTimes(1));
  fireEvent.change(input,{target:{value:"D:/updated.xlsx"}});
  await screen.findByText(/Worksheet not found/);
  finish({sheet_names:["Old"]});
  expect(screen.getByLabelText("Worksheet")).toHaveProperty("value","Methods");
  fireEvent.change(screen.getByLabelText("Choose worksheet"),{target:{value:"New"}});
  await waitFor(()=>expect(screen.queryByText("Old")).toBeNull());
  expect(screen.getByLabelText("Worksheet")).toHaveProperty("value","New");
  fireEvent.keyDown(input,{key:"Escape"});
  expect(saveCheckedResource).not.toHaveBeenCalled();
  expect(screen.getByText("standard.xlsx")).toBeTruthy();
});

it("retains a failed draft across focus, row switches and another row's cancellation", async () => {
  vi.mocked(saveCheckedResource).mockRejectedValue(new Error("Not readable"));
  const input = await open();
  fireEvent.change(input,{target:{value:"D:/draft.xlsx"}});
  fireEvent.keyDown(input,{key:"Enter"});
  await screen.findByText("Not readable");
  fireEvent.click(screen.getByLabelText("Equipment calibration path"));
  expect(screen.getByText("Unsaved")).toBeTruthy();
  fireEvent.focus(window);
  await waitFor(()=>expect(listExternalResources).toHaveBeenCalledTimes(2));
  fireEvent.click(screen.getByText("Cancel"));
  fireEvent.click(screen.getByLabelText(label));
  expect(screen.getByLabelText(label)).toHaveProperty("value","D:/draft.xlsx");
  fireEvent.click(screen.getByText("Cancel"));
  expect(screen.getByText("standard.xlsx")).toBeTruthy();
});

it("copies the complete file path and offers a manual fallback", async () => {
  const writeText = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error("Denied"));
  vi.stubGlobal("navigator", {...navigator,clipboard:{writeText}});
  render(<SettingsPage />);
  const copy = await screen.findByLabelText("Copy path: Standards workbook");
  fireEvent.click(copy);
  await screen.findByText("Copied");
  expect(writeText).toHaveBeenCalledWith(standard.path);
  fireEvent.click(copy);
  expect(await within(copy.closest("article")!).findByLabelText(/Copy manually/)).toHaveProperty("value",standard.path);
});

it("keeps manual input intact when the desktop picker is cancelled", async () => {
  const pick = vi.fn().mockResolvedValue(null);
  window.connlabDesktopPathPicker = {pickExternalResourcePath: pick};
  try {
    const path = await open();
    fireEvent.change(path,{target:{value:"D:/manual.xls"}});
    fireEvent.click(screen.getByLabelText("Browse file"));
    await waitFor(()=>expect(path).toHaveProperty("disabled",false));
    expect(pick).toHaveBeenCalledWith("standard_record_excel");
    expect(pickExternalResourcePath).not.toHaveBeenCalled();
    expect(path).toHaveProperty("value","D:/manual.xls");
    expect(saveCheckedResource).not.toHaveBeenCalled();
  } finally {delete window.connlabDesktopPathPicker;}
});

it("retries one saved location without losing another draft or saving either row", async () => {
  const missing = {...standard, validation_status:"invalid" as const, validation_failure_reason:"Expected an existing file: D:/standard.xlsx"};
  vi.mocked(validateExternalResource).mockResolvedValueOnce(missing).mockResolvedValue(standard);
  render(<SettingsPage />);
  await screen.findByText(/File not found/);
  fireEvent.click(screen.getByLabelText("Public project folder path"));
  const path = screen.getByLabelText("Public project folder path");
  fireEvent.change(path,{target:{value:"P:/draft"}});
  fireEvent.click(screen.getByLabelText("Retry Standards workbook"));
  await waitFor(()=>expect(screen.queryByText(/File not found/)).toBeNull());
  expect(validateExternalResource).toHaveBeenCalledTimes(2);
  expect(path).toHaveProperty("value","P:/draft");
  expect(saveCheckedResource).not.toHaveBeenCalled();
});

it("saves one changed row while preserving another row's unsaved worksheet and path", async () => {
  const first = await open();
  fireEvent.change(first,{target:{value:"D:/new.xls"}});
  fireEvent.change(screen.getByLabelText("Worksheet"),{target:{value:"Review"}});
  vi.mocked(saveCheckedResource).mockResolvedValue({...standard, resource_type:"official_public_drive_root",
    path:"P:/Projects",worksheet_name:null});
  fireEvent.click(screen.getByLabelText("Public project folder path"));
  fireEvent.change(screen.getByLabelText("Public project folder path"),{target:{value:"P:/Projects"}});
  fireEvent.click(screen.getByText("Save"));
  await screen.findByText("P:/Projects");
  fireEvent.click(screen.getByLabelText(label));
  expect(screen.getByLabelText(label)).toHaveProperty("value","D:/new.xls");
  expect(screen.getByLabelText("Worksheet")).toHaveProperty("value","Review");
  expect(saveCheckedResource).toHaveBeenCalledTimes(1);
});

it("does not submit on blur or double-submit while a checked save is pending", async () => {
  let finish!: (value:ExternalResource)=>void;
  vi.mocked(saveCheckedResource).mockReturnValue(new Promise(resolve=>{finish=resolve;}));
  const input = await open();
  fireEvent.change(input,{target:{value:"D:/updated.xls"}});
  fireEvent.blur(input);
  expect(saveCheckedResource).not.toHaveBeenCalled();
  const save = screen.getByRole("button",{name:"Save"});
  fireEvent.click(save);
  fireEvent.keyDown(input,{key:"Enter"});
  fireEvent.click(save);
  await waitFor(()=>expect(saveCheckedResource).toHaveBeenCalledTimes(1));
  finish({...standard,path:"D:/updated.xls"});
  await screen.findByText("updated.xls");
  expect(saveCheckedResource).toHaveBeenCalledTimes(1);
});

it("restores Retry after both the path and worksheet return to their saved values", async () => {
  vi.mocked(validateExternalResource).mockResolvedValueOnce({
    ...standard, validation_status:"invalid", validation_failure_reason:"Expected an existing file: D:/standard.xlsx"
  });
  render(<SettingsPage />);
  await screen.findByText(/File not found/);
  fireEvent.click(screen.getByLabelText(label));
  const path = screen.getByLabelText(label);
  const worksheet = screen.getByLabelText("Worksheet");
  fireEvent.change(path,{target:{value:"D:/draft.xls"}});
  fireEvent.change(worksheet,{target:{value:"Other"}});
  fireEvent.change(path,{target:{value:standard.path}});
  expect(worksheet).toHaveProperty("value","Other");
  fireEvent.change(worksheet,{target:{value:standard.worksheet_name}});
  fireEvent.click(screen.getByLabelText("Public project folder path"));
  expect(screen.queryByText("Unsaved")).toBeNull();
  fireEvent.click(screen.getByLabelText("Retry Standards workbook"));
  await waitFor(()=>expect(screen.queryByText(/File not found/)).toBeNull());
  expect(validateExternalResource).toHaveBeenCalledTimes(2);
  expect(saveCheckedResource).not.toHaveBeenCalled();
});
