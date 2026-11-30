import type {
  ExternalResource,
  ExternalResourceType
} from "../../api/client";
import { SHARED_RESOURCE_CONFIGS, type SettingsResourceConfig } from "./settingsResourceConfig";

export type SettingsResourceRow = SettingsResourceConfig & {
  resource: ExternalResource | null;
  path: string;
  active: boolean;
  worksheetName: string | null;
};

export function visibleSettingsResourceConfigs(showDefaultLocations: boolean): SettingsResourceConfig[] {
  if (showDefaultLocations) return SHARED_RESOURCE_CONFIGS;
  return SHARED_RESOURCE_CONFIGS.filter(
    config => config.expectedKind !== "Folder" || config.resourceType === "official_public_drive_root"
  );
}

export function buildSettingsResourceRows(
  resources: ExternalResource[], showDefaultLocations: boolean
): SettingsResourceRow[] {
  const byType = new Map<ExternalResourceType, ExternalResource>(
    resources.map((resource) => [resource.resource_type, resource])
  );

  return visibleSettingsResourceConfigs(showDefaultLocations).map((config) => {
    const resource = byType.get(config.resourceType) ?? null;
    return {
      ...config,
      resource,
      path: resource?.path ?? "",
      active: resource?.active ?? true,
      worksheetName:
        config.resourceType === "standard_record_excel"
          ? resource?.worksheet_name ?? "认可标准"
          : null
    };
  });
}
