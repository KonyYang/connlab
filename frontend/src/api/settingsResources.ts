import { requestJson, type ExternalResource, type ExternalResourceType } from "./client";

export function saveCheckedResource(
  type: ExternalResourceType,
  input: {path: string; active: boolean; worksheet_name?: string | null}
) {
  return requestJson<ExternalResource>(`/api/external-resources/${encodeURIComponent(type)}/checked-save`, {
    method: "POST", body: JSON.stringify(input)
  });
}

export function listStandardWorksheets(path: string) {
  return requestJson<{sheet_names: string[]}>("/api/external-resources/standard_record_excel/worksheets", {
    method: "POST", body: JSON.stringify({path})
  });
}
