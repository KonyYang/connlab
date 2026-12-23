import type { ProjectBasicInformationResponse, ProjectBasicInformationTestRequirementRow } from "../../api/client";
import {
  BASIC_INFORMATION_FIELD_LABELS,
  normalizeBasicInformationFieldValues,
  normalizeBasicInformationDateValue,
} from "./basicInformationFieldConfig";

export type BasicInformationDisplayItem = {
  key: string;
  label: string;
  value: string;
};

const SUMMARY_KEYS = [
  "test_result",
  "test_fee",
  "sub_contract",
  "remarks_po",
  "location",
  "sample_deposition",
  "project_type",
  "test_type_in_sheet",
  "requested_by",
  "project_leader",
  "failed_item",
];

const WORKBENCH_SUMMARY_LABELS: Record<string, string> = {
  location: "Location",
};

export function selectBasicInformationMissingLabels(
  response: ProjectBasicInformationResponse | null
): string[] {
  return response?.missing_required_labels ?? [];
}

export function sourceReviewFieldLabel(key: string): string {
  if (key === "sample_information") return "Sample Information";
  return BASIC_INFORMATION_FIELD_LABELS[key] ?? key.replaceAll("_", " ").replace(/^./, first => first.toUpperCase());
}

export function selectChangedSourceFieldLabels(
  response: ProjectBasicInformationResponse | null
): string[] {
  return response?.changed_source_fields.map(sourceReviewFieldLabel) ?? [];
}

export function selectWorkbenchSummaryItems(
  response: ProjectBasicInformationResponse | null
): BasicInformationDisplayItem[] {
  const confirmedValues = response?.latest_confirmed?.values;
  if (!confirmedValues) {
    return [];
  }
  const values = normalizeBasicInformationFieldValues(confirmedValues);
  return SUMMARY_KEYS.map((key) => {
    const value = values[key]?.trim() || "-";
    return {
      key,
      label: WORKBENCH_SUMMARY_LABELS[key] ?? BASIC_INFORMATION_FIELD_LABELS[key] ?? key,
      value,
    };
  });
}

export function selectConfirmedViewItems(
  response: ProjectBasicInformationResponse | null
): BasicInformationDisplayItem[] {
  const values = response?.latest_confirmed?.values;
  if (!values) {
    return [];
  }
  return Object.entries(values)
    .filter(([, value]) => value.trim())
    .map(([key, value]) => ({
      key,
      label: BASIC_INFORMATION_FIELD_LABELS[key] ?? key,
      value,
    }));
}

export function sourceReviewMessage(fieldLabel: string): string {
  return `${fieldLabel} changed in source material.`;
}

export function testRequirementRowFromValues(values: Record<string, string>): ProjectBasicInformationTestRequirementRow {
  return {
    tests_to_be_performed: values.tests_to_be_performed ?? "",
    applicable_specifications: values.applicable_specifications ?? "",
  };
}

export function requiresBasicInformationConfirmation(
  response: ProjectBasicInformationResponse | null,
  values: Record<string, string>,
  testRequirementRows?: ProjectBasicInformationTestRequirementRow[]
): boolean {
  if (!response) return false;
  if (!response.latest_confirmed || response.changed_source_fields.length > 0) return true;
  const current = normalizeBasicInformationFieldValues(values);
  const confirmed = normalizeBasicInformationFieldValues(response.latest_confirmed.values);
  const confirmedRows = response.latest_confirmed.test_requirement_rows;
  if (testRequirementRows || confirmedRows) {
    const comparableRows = (source: Record<string, string>, rows?: ProjectBasicInformationTestRequirementRow[] | null) =>
      (rows ?? [testRequirementRowFromValues(source)])
        .map(row => [row.tests_to_be_performed.trim(), row.applicable_specifications.trim()])
        .filter(([tests, specifications]) => tests || specifications);
    if (JSON.stringify(comparableRows(current, testRequirementRows)) !==
        JSON.stringify(comparableRows(confirmed, confirmedRows))) return true;
  }
  return Array.from(new Set([...Object.keys(current), ...Object.keys(confirmed)])).some((key) => {
    const normalize = key === "date_lab_received_samples" || key === "requested_completion_date"
      ? normalizeBasicInformationDateValue
      : (value: string) => value.trim();
    return normalize(current[key] ?? "") !== normalize(confirmed[key] ?? "");
  });
}
