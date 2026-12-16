import { saveCheckedResource } from "../api/settingsResources";
vi.mock("../api/settingsResources", () => ({saveCheckedResource: vi.fn(), listStandardWorksheets: vi.fn()}));

async function edit(label: string) {
  const row = await screen.findByLabelText(label);
  fireEvent.click(row);
  return screen.findByLabelText(label);
}
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { downloadSupportDiagnosticBundle, listExternalResources, validateExternalResource, type ExternalResource } from "../api/client";
import * as receipts from "../api/materialReceipts";
import { SettingsPage } from "./SettingsPage";
import { bindRuntime, clearRuntimeBinding } from "../runtimeEnvironment";

vi.mock("../api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../api/client")>()),
  listExternalResources: vi.fn(),
  validateExternalResource: vi.fn(),
  pickExternalResourcePath: vi.fn(),
  downloadSupportDiagnosticBundle: vi.fn()
}));

vi.mock("../api/materialReceipts", () => ({ getReceiptRuntime: vi.fn(), setReceiptDestination: vi.fn(), pickReceiptFolder: vi.fn() }));
function useTestRuntime(environment: "development" | "release") {
  const root = environment === "release" ? "D:/ConnLab" : "D:/ConnLabDevFiles";
  bindRuntime({schema_version: 1, environment, instance_id: "settings-test",
    default_output_paths: {Projects: root + "/Projects", TemporaryMaterials: root + "/temp"}});
}
beforeEach(() => {
  useTestRuntime("release");
  vi.mocked(receipts.getReceiptRuntime).mockClear().mockResolvedValue({
    root_path: "D:/received", revision: 1, configured: true, available: true
  });
});
afterEach(clearRuntimeBinding);

describe("SettingsPage", () => {
  beforeEach(() => {
    vi.mocked(validateExternalResource).mockReset();
    vi.mocked(saveCheckedResource).mockReset();
    vi.mocked(listExternalResources).mockReset();
    vi.mocked(listExternalResources).mockResolvedValue([]);
    vi.mocked(downloadSupportDiagnosticBundle).mockResolvedValue({
      blob: new Blob(["diagnostics"]),
      fileName: "ConnLab_Diagnostics_20260825.zip"
    });
  });

  it.each([null, "Q:/ConnLabFiles"])("hides managed paths, keeps warnings and allows public folder edits (root %s)", async storage_root => {
    bindRuntime({
      schema_version: 1, environment: "release", instance_id: "portable", default_output_paths: {},
      storage_root, storage_locations: {Projects: "P:/work", TemporaryProjects: "T:/incoming", Library: "L:/archives", Template: "F:/forms"},
      storage_warnings: ["Multiple fee templates in F:/forms: fee-A.xlsx, fee-B.xlsx."]
    });
    render(<SettingsPage />);
    expect(await screen.findByLabelText("Public project folder path")).toBeTruthy();
    expect(screen.getByText("Multiple fee templates in F:/forms: fee-A.xlsx, fee-B.xlsx.")).toBeTruthy();
    expect(screen.queryByText("Business files")).toBeNull();
    expect(screen.queryByText("View folder locations")).toBeNull();
    for (const path of ["Q:/ConnLabFiles", "P:/work", "T:/incoming", "L:/archives", "F:/forms"]) {
      expect(screen.queryByText(path, {exact: false, selector: "span"})).toBeNull();
    }
    expect(screen.queryByRole("button", {name: /^Open folder:/})).toBeNull();
    expect(await screen.findByLabelText("LTR registration workbook path")).toBeTruthy();
    for (const label of ["Project template folder", "Project save location", "Materials library", "Temporary materials"]) {
      expect(screen.queryByLabelText(label + " path")).toBeNull();
    }
    expect(receipts.getReceiptRuntime).not.toHaveBeenCalled();
  });

  it("loads only non-secret external resource settings", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        configured: false,
        overridden_by_environment: false,
        password: null
      })
    } as Response);

    render(<SettingsPage />);

    expect(await screen.findByText("Templates & reference files")).toBeTruthy();
    await waitFor(() => expect(listExternalResources).toHaveBeenCalledTimes(1));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.queryByLabelText("LTR workbook password")).toBeNull();
    fetchMock.mockRestore();
  });

  it("downloads a privacy-bounded diagnostic package from support settings", async () => {
    const createObjectURL = vi.fn(() => "blob:diagnostics");
    const revokeObjectURL = vi.fn();
    const clickDownload = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);
    Object.defineProperty(window.URL, "createObjectURL", { configurable: true, value: createObjectURL });
    Object.defineProperty(window.URL, "revokeObjectURL", { configurable: true, value: revokeObjectURL });

    render(<SettingsPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Export diagnostics" }));

    await waitFor(() => expect(downloadSupportDiagnosticBundle).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("Diagnostic package downloaded.")).toBeTruthy();
    expect(createObjectURL).toHaveBeenCalledTimes(1);
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:diagnostics");
    expect(clickDownload).toHaveBeenCalledTimes(1);
    clickDownload.mockRestore();
  });

  it.each(["development", "portable"] as const)("saves and reloads a changed public project directory in %s", async mode => {
    if (mode === "portable") {
      bindRuntime({
        schema_version: 1, environment: "release", instance_id: "portable", default_output_paths: {},
        storage_locations: {Projects: "Q:/Projects", Library: "Q:/Library", TemporaryProjects: "Q:/TemporaryProjects", Template: "Q:/Template"}
      });
    } else {
      useTestRuntime("development");
    }
    let saved = locationResource({
      resource_type: "official_public_drive_root", path: "D:/Debug/PublicA",
      validation_status: "valid", validation_failure_reason: null
    });
    vi.mocked(listExternalResources).mockImplementation(async () => [saved]);
    vi.mocked(validateExternalResource).mockImplementation(async () => saved);
    vi.mocked(saveCheckedResource).mockImplementation(async (_type, input) => {
      saved = {...saved, path: input.path};
      return saved;
    });
    const view = render(<SettingsPage />);
    const label = "Public project folder path";
    const field = await edit(label);
    expect(field).toHaveProperty("value", "D:/Debug/PublicA");
    const newPath = "D:/Debug/PublicB";
    fireEvent.change(field, {target: {value: newPath}});
    fireEvent.keyDown(field, {key: "Enter"});
    await waitFor(() => expect(saveCheckedResource).toHaveBeenCalledWith(
      "official_public_drive_root", {path: newPath, active: true}
    ));
    view.unmount();
    render(<SettingsPage />);
    expect(await edit(label)).toHaveProperty("value", newPath);
  });

  it("does not repeat a missing file path in the validation message", async () => {
    vi.mocked(listExternalResources).mockResolvedValue([
      {
        resource_id: "standard-version",
        resource_type: "standard_record_excel",
        path: "D:\\Source\\Foreign file directory.xls",
        active: true,
        validation_status: "invalid",
        last_validated_at: null,
        validation_failure_reason:
          "Expected an existing file: D:\\Source\\Foreign file directory.xls",
        worksheet_name: "认可标准"
      }
    ]);

    render(<SettingsPage />);

    vi.mocked(validateExternalResource).mockImplementation(async () => (await listExternalResources())[0]);
    const input = await screen.findByLabelText("Standards workbook path");
    expect(input.getAttribute("aria-invalid")).toBe("true");
    expect(await screen.findByText(/File not found/)).not.toHaveProperty("textContent", expect.stringContaining("D:\\Source"));
  });
});


function locationResource(overrides: Partial<ExternalResource> = {}): ExternalResource {
  return {resource_id: "temp", resource_type: "temporary_materials_root", path: "D:/Materials",
    active: true, validation_status: "invalid", last_validated_at: null,
    validation_failure_reason: "Expected an existing directory: D:/Materials", worksheet_name: null, ...overrides};
}

it.each([true, false])("development exposes the public project folder and validates only visible settings (separate override: %s)", async independent => {
  useTestRuntime("development");
  const folderTypes = ["project_folder_template", "temporary_materials_root", "project_output_root", "official_public_drive_root"] as const;
  const folders = folderTypes.map(resource_type => locationResource({resource_type, path: "D:/Template"}));
  const override = locationResource({resource_type: "ir_dwv_record_template",
    path: independent ? "D:/Custom/override.xlsx" : "D:/Template/IR&DWV Template.xlsx"});
  const workbook = locationResource({resource_type: "ltr_workbook", path: "D:/Source/register.xlsx"});
  const rows = [...folders, override, workbook];
  vi.mocked(listExternalResources).mockResolvedValue(rows);
  vi.mocked(validateExternalResource).mockReset().mockImplementation(async type => rows.find(row => row.resource_type === type)!);
  render(<SettingsPage />);
  const recordFiles = (await screen.findByRole("heading", {name: "Templates & reference files"})).parentElement!;
  expect(within(recordFiles).getByLabelText("LTR registration workbook path")).toBeTruthy();
  expect(within(recordFiles).getByLabelText("Standards workbook path")).toBeTruthy();
  expect(within(recordFiles).getByLabelText("Equipment calibration path")).toBeTruthy();
  expect(screen.getByLabelText("Public project folder path")).toBeTruthy();
  for (const label of ["Temporary materials", "Materials library", "Project save location", "Project template folder"]) {
    expect(screen.queryByLabelText(label + " path")).toBeNull();
  }
  expect(screen.queryByLabelText("IR/DWV record template override path")).toBeNull();
  await waitFor(() => expect(validateExternalResource).toHaveBeenCalledWith("ltr_workbook"));
  expect(vi.mocked(validateExternalResource).mock.calls.map(([type]) => type)).toEqual(["official_public_drive_root", "ltr_workbook"]);
  expect(receipts.getReceiptRuntime).not.toHaveBeenCalled();
});

it("release keeps all five folder settings and loads the receiver location", async () => {
  vi.mocked(listExternalResources).mockResolvedValue([]);
  render(<SettingsPage />);
  await screen.findByRole("heading", {name: "Storage & folders"});
  for (const label of ["Temporary materials", "Materials library", "Project save location", "Project template folder", "Public project folder"]) {
    expect(await screen.findByLabelText(label + " path")).toBeTruthy();
  }
  expect(receipts.getReceiptRuntime).toHaveBeenCalledTimes(1);
});

describe("Automatic location validation", () => {
  beforeEach(() => {vi.mocked(listExternalResources).mockReset(); vi.mocked(validateExternalResource).mockReset(); vi.mocked(saveCheckedResource).mockReset();});

it.each([null, "D:/Source/Template/IR&DWV Template.xlsx", "D:/Legacy/ir.xlsx"])("uses Project template folder without editing or validating a legacy IR/DWV file (%s)", async (legacyPath) => {
  const folder = locationResource({resource_id:"tpl", resource_type:"project_folder_template", path:"D:\\Source\\Template"});
  const template = locationResource({resource_id:"ir", resource_type:"ir_dwv_record_template", path:legacyPath ?? ""});
  vi.mocked(listExternalResources).mockResolvedValue(legacyPath ? [folder, template] : [folder]);
  vi.mocked(validateExternalResource).mockResolvedValue({...folder, validation_status:"valid", validation_failure_reason:null});
  render(<SettingsPage />);
  expect(await screen.findByLabelText("Project template folder path")).toBeTruthy();
  await waitFor(() => expect(validateExternalResource).toHaveBeenCalledWith("project_folder_template"));
  expect(screen.queryByLabelText(/IR\/DWV record template/)).toBeNull();
  expect(validateExternalResource).not.toHaveBeenCalledWith("ir_dwv_record_template");
  expect(saveCheckedResource).not.toHaveBeenCalled();
});

it("rechecks saved locations on entry without saving paths or requiring Enter", async () => {
  const resource = locationResource();
  vi.mocked(listExternalResources).mockResolvedValue([resource]);
  vi.mocked(validateExternalResource).mockResolvedValue({...resource, validation_status: "valid", validation_failure_reason: null});
  render(<SettingsPage />);
  const input = await screen.findByLabelText("Temporary materials path");
  await waitFor(() => expect(input.getAttribute("aria-invalid")).toBe("false"));
  expect(validateExternalResource).toHaveBeenCalledWith("temporary_materials_root");
  expect(saveCheckedResource).not.toHaveBeenCalled();
});

it("refreshes validation when returning to the window and coalesces repeated focus", async () => {
  const resource = locationResource();
  vi.mocked(listExternalResources).mockResolvedValue([resource]);
  vi.mocked(validateExternalResource).mockResolvedValue(resource);
  render(<SettingsPage />);
  const input = await screen.findByLabelText("Temporary materials path");
  await waitFor(() => expect(validateExternalResource).toHaveBeenCalledTimes(1));
  expect(input.getAttribute("aria-invalid")).toBe("true");
  vi.mocked(validateExternalResource).mockResolvedValue({...resource, validation_status: "valid", validation_failure_reason: null});
  fireEvent.focus(window); fireEvent.focus(window); fireEvent.focus(window);
  await waitFor(() => expect(input.getAttribute("aria-invalid")).toBe("false"));
  expect(validateExternalResource).toHaveBeenCalledTimes(2);
});

it("keeps unrelated unsaved edits while a slow background check completes", async () => {
  const resource = locationResource();
  const standard = locationResource({resource_id:"std", resource_type:"standard_record_excel", path:"D:/standard.xlsx", worksheet_name:"Methods"});
  let finish!: (value: ExternalResource) => void;
  vi.mocked(listExternalResources).mockResolvedValue([resource, standard]);
  vi.mocked(validateExternalResource).mockReturnValue(new Promise(resolve => {finish=resolve;}));
  render(<SettingsPage />);
  const input = await edit("Standards workbook path");
  await waitFor(() => expect(validateExternalResource).toHaveBeenCalledTimes(1));
  fireEvent.change(input, {target:{value:"D:/edited.xlsx"}});
  finish({...resource, validation_status:"valid", validation_failure_reason:null});
  await waitFor(() => expect(screen.getByLabelText("Temporary materials path").getAttribute("aria-invalid")).toBe("false"));
  expect((input as HTMLInputElement).value).toBe("D:/edited.xlsx");
  expect(input.getAttribute("aria-invalid")).toBe("false");
  expect(validateExternalResource).toHaveBeenCalledTimes(1);
});

it("serializes full validation and continues after one resource fails", async () => {
  const resource = locationResource();
  const standard = locationResource({resource_id:"std", resource_type:"standard_record_excel", path:"D:/standard.xlsx"});
  const output = locationResource({resource_id:"output", resource_type:"project_output_root", path:"D:/projects"});
  const equipment = locationResource({resource_id:"eq", resource_type:"equipment_calibration_excel", path:"D:/Equipment.xlsx"});
  let finish!: (value: ExternalResource) => void;
  vi.mocked(listExternalResources).mockResolvedValue([resource, standard, output, equipment]);
  vi.mocked(validateExternalResource).mockReturnValueOnce(new Promise(resolve => {finish=resolve;}))
    .mockResolvedValueOnce({...output, validation_status:"valid", validation_failure_reason:null})
    .mockRejectedValueOnce(new Error("Workbook could not be checked"))
    .mockResolvedValueOnce({...equipment, validation_status:"valid", validation_failure_reason:null});
  render(<SettingsPage />);
  await screen.findByLabelText("Temporary materials path");
  await waitFor(() => expect(validateExternalResource).toHaveBeenCalledTimes(1));
  finish({...resource, validation_status:"valid", validation_failure_reason:null});
  await waitFor(() => expect(validateExternalResource).toHaveBeenCalledTimes(4));
  expect(await screen.findByText("Workbook could not be checked")).toBeTruthy();
  await waitFor(() => expect(screen.getByLabelText("Equipment calibration path").getAttribute("aria-invalid")).toBe("false"));
});

it("does not apply an old validation result to a newly edited and saved path", async () => {
  const resource = locationResource();
  const changed = {...resource, path:"D:/NewMaterials", validation_status:"valid" as const, validation_failure_reason:null};
  let finish!: (value: ExternalResource) => void;
  vi.mocked(listExternalResources).mockResolvedValue([resource]);
  vi.mocked(validateExternalResource).mockReturnValueOnce(new Promise(resolve => {finish=resolve;})).mockResolvedValue(changed);
  vi.mocked(saveCheckedResource).mockResolvedValue(changed);
  render(<SettingsPage />);
  const input = await edit("Temporary materials path");
  await waitFor(() => expect(validateExternalResource).toHaveBeenCalledTimes(1));
  fireEvent.change(input, {target:{value:changed.path}});
  fireEvent.blur(input);
  expect(saveCheckedResource).not.toHaveBeenCalled();
  fireEvent.keyDown(input, {key:"Enter"});
  finish(resource);
  await waitFor(() => expect(saveCheckedResource).toHaveBeenCalled());
  expect(await screen.findByText(changed.path)).toBeTruthy();
});



it("stops queued background validation after leaving Settings", async () => {
  const resource = locationResource();
  const output = locationResource({resource_id:"output", resource_type:"project_output_root", path:"D:/projects"});
  let finish!: (value: ExternalResource) => void;
  vi.mocked(listExternalResources).mockResolvedValue([resource, output]);
  vi.mocked(validateExternalResource).mockReturnValue(new Promise(resolve => {finish=resolve;}));
  const view = render(<SettingsPage />);
  await screen.findByLabelText("Temporary materials path");
  await waitFor(() => expect(validateExternalResource).toHaveBeenCalledTimes(1));
  view.unmount();
  finish(resource);
  await new Promise(resolve => setTimeout(resolve, 0));
  expect(validateExternalResource).toHaveBeenCalledTimes(1);
});
});


it("maintains the receive destination independently from the project default location", async () => {
  vi.mocked(listExternalResources).mockResolvedValue([locationResource({resource_type:"project_output_root", path:"D:/Projects"})]);
  vi.mocked(receipts.setReceiptDestination).mockResolvedValue({root_path:"D:/NewReceived",revision:2,configured:true,available:true});
  render(<SettingsPage />);
  await screen.findByText("D:/received");
  const input = await edit("Materials library path");
  await waitFor(() => expect((input as HTMLInputElement).value).toBe("D:/received"));
  fireEvent.change(input, {target:{value:"D:/NewReceived"}});
  fireEvent.blur(input);
  fireEvent.click(screen.getByText("Save"));
  await waitFor(() => expect(receipts.setReceiptDestination).toHaveBeenCalledWith("D:/NewReceived"));
  expect(screen.getByText("D:/Projects")).toBeTruthy();
  expect(saveCheckedResource).not.toHaveBeenCalled();
});

it("keeps an invalid receive destination editable and shows its save failure", async () => {
  vi.mocked(receipts.setReceiptDestination).mockRejectedValue(new Error("Choose an existing folder."));
  render(<SettingsPage />);
  await screen.findByText("D:/received");
  const input = await edit("Materials library path");
  await waitFor(() => expect((input as HTMLInputElement).value).toBe("D:/received"));
  fireEvent.change(input, {target:{value:"D:/Missing"}});
  fireEvent.keyDown(input,{key:"Enter"});
  expect(await screen.findByText("Choose an existing folder.")).toHaveProperty("textContent","Choose an existing folder.");
  expect((input as HTMLInputElement).value).toBe("D:/Missing");
  expect(input.hasAttribute("disabled")).toBe(false);
});


it("saves a chosen receive folder and loads the saved value when Settings reopens", async () => {
 vi.mocked(receipts.getReceiptRuntime).mockResolvedValue({root_path:"D:/received",revision:1,configured:true,available:true});
 vi.mocked(receipts.pickReceiptFolder).mockResolvedValue("D:/ChosenReceived");
 vi.mocked(receipts.setReceiptDestination).mockImplementation(async root_path=>{
  const value={root_path,revision:2,configured:true,available:true};
  vi.mocked(receipts.getReceiptRuntime).mockResolvedValue(value); return value;
 });
 const view=render(<SettingsPage/>);
 await screen.findByText("D:/received");
 const input=await edit("Materials library path");
 await waitFor(()=>expect((input as HTMLInputElement).value).toBe("D:/received"));
 const row=input.closest("article")!;
 fireEvent.click(within(row).getByRole("button",{name:"Browse folder"}));
 await waitFor(()=>expect((input as HTMLInputElement).value).toBe("D:/ChosenReceived"));
 fireEvent.click(screen.getByText("Save"));
 await waitFor(()=>expect(receipts.setReceiptDestination).toHaveBeenCalledWith("D:/ChosenReceived"));
 view.unmount(); render(<SettingsPage/>);
 await screen.findByText("D:/ChosenReceived");
});

it("can retry loading the receive destination without saving a path",async()=>{
 vi.mocked(receipts.getReceiptRuntime).mockRejectedValueOnce(new Error("Location settings could not be loaded."));
 const saves=vi.mocked(receipts.setReceiptDestination).mock.calls.length;
 render(<SettingsPage/>);
 expect(await screen.findByText("Location settings could not be loaded.")).toBeTruthy();
 fireEvent.click(screen.getByRole("button",{name:"Retry Materials library"}));
 await screen.findByText("D:/received");
 expect(vi.mocked(receipts.setReceiptDestination).mock.calls.length).toBe(saves);
});


it("shows an unconfigured lazy materials default without a false offline warning",async()=>{
 vi.mocked(listExternalResources).mockResolvedValue([]);
 vi.mocked(receipts.getReceiptRuntime).mockResolvedValue({root_path:"D:/ConnLab/Materials",revision:0,configured:false,available:false});
 render(<SettingsPage/>);
 const input=await screen.findByLabelText("Materials library path");
 await screen.findByText("D:/ConnLab/Materials");
 expect(input.getAttribute("aria-invalid")).toBe("false");
 expect(screen.queryByText("Choose an available Materials library.")).toBeNull();
});
