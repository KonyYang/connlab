import type { ExternalResourceType } from "../../api/client";
import type { UiIconName } from "../../components/common/UiIcon";

export type SettingsResourceCategory = "Storage & folders" | "Templates & reference files";

export type SettingsResourceConfig = {
  resourceType: ExternalResourceType;
  label: string;
  icon: UiIconName;
  category: SettingsResourceCategory;
  expectedKind: "Folder" | "Excel file";
};

const storage = "Storage & folders";
const references = "Templates & reference files";

export const SHARED_RESOURCE_CONFIGS: SettingsResourceConfig[] = [
  {resourceType: "temporary_materials_root", label: "Temporary materials", icon: "folder-clock", category: storage, expectedKind: "Folder"},
  {resourceType: "project_output_root", label: "Project save location", icon: "folder", category: storage, expectedKind: "Folder"},
  {resourceType: "official_public_drive_root", label: "Public project folder", icon: "network", category: storage, expectedKind: "Folder"},
  {resourceType: "project_folder_template", label: "Project template folder", icon: "templates", category: references, expectedKind: "Folder"},
  {resourceType: "ltr_workbook", label: "LTR registration workbook", icon: "reports", category: references, expectedKind: "Excel file"},
  {resourceType: "standard_record_excel", label: "Standards workbook", icon: "sheet", category: references, expectedKind: "Excel file"},
  {resourceType: "equipment_calibration_excel", label: "Equipment calibration", icon: "gauge", category: references, expectedKind: "Excel file"}
];
