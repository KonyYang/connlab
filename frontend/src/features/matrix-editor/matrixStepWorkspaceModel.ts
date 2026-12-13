import type { MatrixPreviewResponse, MatrixStepTextOverride } from "../../api/client";
import {
  normalizeGroupDisplayName,
  type EditableMatrixRow,
  type GroupColumn,
} from "./matrixEditorDraftModel";

export type StepOutputOverride = {
  requirement?: string;
  description?: string;
};

export type StepPreviewRow = {
  key: string;
  stepNo: number;
  rawToken: string;
  suffixNote: string | null;
  rowId: string;
  sourceRequirement: string;
  sourceTestItem: string;
  sourceSection: string;
  sourceItemSectionNote: string | null;
  sourceStepNote: string | null;
  requirementValue: string;
  descriptionValue: string;
};

type PreviewStepNotePayload = {
  sourceNote: string | null;
  sourceItemSectionNote: string | null;
};

type ParsedStepToken = {
  sequence: number;
  rawToken: string;
  suffixNote: string | null;
};

export function parseStepTokens(rawValue: string): { isValid: boolean; numbers: number[]; tokens: ParsedStepToken[]; errorMessage: string } {
  const normalized = rawValue
    .trim()
    .replaceAll("（", "(")
    .replaceAll("）", ")")
    .replaceAll("，", ",")
    .replaceAll("、", ",")
    .replaceAll("\u040e\u045e", ",");
  if (normalized === "") {
    return { isValid: true, numbers: [], tokens: [], errorMessage: "" };
  }
  const normalizedForSplit = normalized
    .replaceAll("\n", ",")
    .replaceAll(";", ",")
    .replace(/(\d|\)|[*#])\s+(?=\d)/g, "$1,");
  const parts = normalizedForSplit.split(",").map((part) => part.trim()).filter((part) => part.length > 0);
  const tokens: ParsedStepToken[] = [];
  for (const part of parts) {
    const match = part.match(/^(\d+)\s*(\((?:\d+|[a-zA-Z])\)|[*#])?$/);
    if (!match) {
      return {
        isValid: false,
        numbers: [],
        tokens: [],
        errorMessage: "Only digits, commas, Chinese commas, and spaces are allowed (extended tokens: 3(a), 4(1), 6#, 10*).",
      };
    }
    tokens.push({
      sequence: Number(match[1]),
      rawToken: part,
      suffixNote: match[2] ?? null
    });
  }
  return {
    isValid: true,
    numbers: tokens.map((token) => token.sequence),
    tokens,
    errorMessage: "",
  };
}

function stepOutputKey(groupId: string, stepNo: number, rowId: string, suffixNote: string | null): string {
  return JSON.stringify([groupId, rowId, stepNo, suffixNote ?? ""]);
}

export function restoreStepTextOverrides(
  items: MatrixStepTextOverride[], rows: EditableMatrixRow[], groups: GroupColumn[],
): Record<string, StepOutputOverride> {
  const result: Record<string, StepOutputOverride> = {};
  for (const item of items) {
    const group = groups.find((candidate) => (candidate.draftGroupId ?? candidate.id) === item.draft_group_id);
    const row = rows.find((candidate) => (candidate.draftRowId ?? candidate.id) === item.draft_row_id);
    if (!group || !row) continue;
    result[stepOutputKey(group.id, item.step_sequence, row.id, item.step_suffix_note)] = {
      description: item.description ?? undefined, requirement: item.requirement ?? undefined,
    };
  }
  return result;
}

export function buildStepTextOverrides(
  rows: EditableMatrixRow[], groups: GroupColumn[], overrides: Record<string, StepOutputOverride>,
): MatrixStepTextOverride[] {
  if (Object.keys(overrides).length === 0) return [];
  const result: MatrixStepTextOverride[] = [];
  for (const group of groups) {
    for (const row of rows.filter((candidate) => !candidate.isSampleRow)) {
      const parsed = parseStepTokens(row.groups[group.id] ?? "");
      for (const token of parsed.tokens) {
        const override = overrides[stepOutputKey(group.id, token.sequence, row.id, token.suffixNote)];
        if (!override || (override.description === undefined && override.requirement === undefined)) continue;
        result.push({
          draft_group_id: group.draftGroupId ?? group.id, draft_row_id: row.draftRowId ?? row.id,
          step_sequence: token.sequence, step_suffix_note: token.suffixNote ?? "",
          description: override.description ?? null, requirement: override.requirement ?? null,
        });
      }
    }
  }
  return result;
}

function isLlcr(item: string): boolean {
  const text = item.toLowerCase().replace(/[^a-z0-9]+/g, " ");
  return /\bllcr\b/.test(text) || (text.includes("low level") && text.includes("contact resistance"));
}

// Mirror the offline projection in backend/domain/step_semantics.py. The original
// wording is authoritative if a stage cannot be uniquely selected.
function llcrClause(raw: string, index: number): string | undefined {
  const clauses = raw.trim()
    .split(/[;；\n]+|,(?=\s*(?:after\b|final\b|(?:[Δ∆]|delta)?\s*r\b|[≤<]))|\s+(?=(?:after|final)\b)/i)
    .map(value => value.trim().replace(/\s+/g, " ")).filter(Boolean);
  if (clauses.length === 2 && /^initial\b/i.test(clauses[0]) &&
      /^(?:after\b|final\b|(?:[Δ∆]|delta)?\s*r\b|[≤<])/i.test(clauses[1])) {
    return validClause(clauses[index === 0 ? 0 : 1], index);
  }
  return clauses.length === 1 ? validClause(clauses[0], index) : undefined;
}

const deltaR = /[Δ∆]\s*r\b|\bdelta\s*r\b/i;

function validClause(clause: string, index: number): string | undefined {
  const limits = Array.from(clause.matchAll(/(?:<=|≤|<)\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)/g));
  if (limits.length !== 1 || /\b(change|increase|decrease|difference|variation)\b/i.test(clause)) return;
  const prefix = clause.slice(0, limits[0].index).replace(/^[ :,–-]+|[ :,–-]+$/g, "");
  if ((index && /^initial\b/i.test(prefix)) || (!index && deltaR.test(clause))) return;
  const metric = prefix.replace(/^(initial|after|final)\b/i, "").replace(/^[ :,–-]+|[ :,–-]+$/g, "");
  if (metric && !/^(?:[Δ∆]\s*r|delta\s*r|r|llcr)$/i.test(metric) && !/^after\b/i.test(prefix)) return;
  return clause;
}

function electricalLabel(item: string): string | undefined {
  const normalized = item.trim().toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  if (/^(ir|insulation resistance)$/.test(normalized)) return "IR";
  if (/^(dwv|dielectric withstanding voltage)$/.test(normalized)) return "DWV";
  if (/^(cr|contact resistance( power)?)$/.test(normalized)) return "CR";
}

function projectLlcrSteps(rows: StepPreviewRow[], overrides: Record<string, StepOutputOverride>) {
  const stages = rows.filter(row => isLlcr(row.sourceTestItem));
  stages.forEach((row, index) => {
    const override = overrides[row.key];
    const clause = llcrClause(row.sourceRequirement, index);
    if (override?.requirement === undefined && clause) row.requirementValue = clause;
    if (override?.description !== undefined) return;

    const firstPhase = index === 0 && row.requirementValue.match(/^\s*(after|final)\b/i);
    if (firstPhase) row.descriptionValue = firstPhase[1].toLowerCase() === "final" ? "Final LLCR" : "After";
    else if (stages.length === 1) row.descriptionValue = "LLCR";
    else if (index === 0) row.descriptionValue = "Initial LLCR";
    else if (index === stages.length - 1) {
      const selected = override?.requirement === undefined ? clause : llcrClause(override.requirement, index);
      row.descriptionValue = selected && deltaR.test(selected) ? "Final ΔR" : "Final LLCR";
    } else {
      const previous = rows[rows.indexOf(row) - 1];
      row.descriptionValue = previous && !isLlcr(previous.sourceTestItem)
        ? `After ${previous.sourceTestItem}` : "LLCR";
    }
  });
}

export function buildSelectedGroupStepPreviewRows(
  rows: EditableMatrixRow[],
  selectedGroup: GroupColumn | null,
  stepOutputOverrides: Record<string, StepOutputOverride>
): StepPreviewRow[] {
  if (!selectedGroup) {
    return [];
  }
  const baseRows = rows
    .filter((row) => !row.isSampleRow)
    .flatMap((row, rowIndex) => {
      const parsed = parseStepTokens(row.groups[selectedGroup.id] ?? "");
      if (!parsed.isValid) {
        return [];
      }
      return parsed.numbers.map((stepNo) => {
        const token = parsed.tokens.find((item) => item.sequence === stepNo);
        const key = stepOutputKey(selectedGroup.id, stepNo, row.id, token?.suffixNote ?? null);
        const override = stepOutputOverrides[key];
        const itemSectionMarker = row.section.match(/([*#]|[\uFF08(](?:\d+|[a-zA-Z])[\uFF09)])/)?.[1] ?? row.item.match(/([*#]|[\uFF08(](?:\d+|[a-zA-Z])[\uFF09)])/)?.[1] ?? null;
        const stepMarker = token?.suffixNote ?? token?.rawToken.match(/([*#]|[\uFF08(](?:\d+|[a-zA-Z])[\uFF09)])/)?.[1] ?? null;
        return {
          key,
          stepNo,
          rawToken: token?.rawToken ?? `${stepNo}`,
          suffixNote: token?.suffixNote ?? null,
          rowId: row.id,
          sourceRequirement: row.requirement,
          sourceTestItem: row.item,
          sourceSection: row.section,
          sourceItemSectionNote: itemSectionMarker ? `Section: ${row.section}` : null,
          sourceStepNote: stepMarker ? `Step ${stepNo}${stepMarker}` : null,
          requirementValue: override?.requirement ?? row.requirement,
          descriptionValue: override?.description ?? electricalLabel(row.item) ?? row.item,
          rowIndex
        };
      });
    })
    .sort((left, right) => left.stepNo - right.stepNo || left.rowIndex - right.rowIndex);
  const dedupedBaseRows = baseRows.filter((row, index, allRows) => allRows.findIndex((candidate) => candidate.stepNo === row.stepNo) === index);

  projectLlcrSteps(dedupedBaseRows, stepOutputOverrides);
  return dedupedBaseRows.map(({ rowIndex: _rowIndex, ...row }) => row);
}

export function extractMarkerKey(token: string | null | undefined): string | null {
  if (!token) {
    return null;
  }
  const markerMatch = token.match(/[锛?](\d+|[a-zA-Z])[锛?]|([*#])/);
  if (!markerMatch) {
    return null;
  }
  if (markerMatch[1]) {
    return markerMatch[1].toLowerCase();
  }
  return markerMatch[2] ?? null;
}

export function buildPreviewStepNoteLookup(
  importPreview: MatrixPreviewResponse | null,
  selectedGroup: GroupColumn | null
): {
  byStepAndMarker: Map<string, PreviewStepNotePayload>;
  byStep: Map<number, PreviewStepNotePayload>;
  itemSectionByMarker: Map<string, string>;
  sampleNote: string | null;
} {
  const empty = {
    byStepAndMarker: new Map<string, PreviewStepNotePayload>(),
    byStep: new Map<number, PreviewStepNotePayload>(),
    itemSectionByMarker: new Map<string, string>(),
    sampleNote: null,
  };
  if (!importPreview || !selectedGroup) {
    return empty;
  }
  let groupIndex = -1;
  const groupIdMatch = selectedGroup.id.match(/^group-(\d+)$/i);
  if (groupIdMatch) {
    const value = Number(groupIdMatch[1]);
    if (Number.isInteger(value) && value > 0) {
      groupIndex = value - 1;
    }
  }
  let previewGroup = groupIndex >= 0 ? importPreview.groups[groupIndex] : undefined;
  if (!previewGroup) {
    previewGroup = importPreview.groups.find(
      (group, index) =>
        normalizeGroupDisplayName(group.group_label, `${index + 1}`) === selectedGroup.name
    );
  }
  if (!previewGroup) {
    return empty;
  }
  const byStepAndMarker = new Map<string, PreviewStepNotePayload>();
  const byStep = new Map<number, PreviewStepNotePayload>();
  const itemSectionByMarker = new Map<string, string>();
  importPreview.groups.forEach((group) => {
    group.steps.forEach((step) => {
      const itemSectionNote = step.source_item_section_note ?? null;
      const sectionMarker = extractMarkerKey(step.source_section ?? null);
      if (itemSectionNote && sectionMarker && !itemSectionByMarker.has(sectionMarker)) {
        itemSectionByMarker.set(sectionMarker, itemSectionNote);
      }
    });
  });
  previewGroup.steps.forEach((step) => {
    const payload = {
      sourceNote: step.source_note ?? null,
      sourceItemSectionNote: step.source_item_section_note ?? null,
    };
    const marker = extractMarkerKey(step.raw_token) ?? extractMarkerKey(step.suffix_note ?? null);
    if (marker) {
      byStepAndMarker.set(`${step.sequence}|${marker}`, payload);
    }
    if (!byStep.has(step.sequence)) {
      byStep.set(step.sequence, payload);
    }
  });
  return { byStepAndMarker, byStep, itemSectionByMarker, sampleNote: previewGroup.sample_note ?? null };
}

export function formatConciseItemSectionNote(stepNo: number, noteText: string): string {
  const normalized = noteText.replace(/\s+/g, " ").trim();
  if (normalized.length === 0) {
    return "";
  }
  const withoutTestItem = normalized.replace(/^Test Item:\s*[^|]+(?:\|\s*)?/i, "");
  const sectionMatch = withoutTestItem.match(/^Section:\s*(.+)$/i);
  if (!sectionMatch) {
    return `Step ${stepNo} | ${withoutTestItem}`;
  }
  const sectionPayload = sectionMatch[1].trim().replace(/([*#])\s+/g, "$1");
  return `Step ${stepNo} | Section:${sectionPayload}`;
}

export function stripLeadingMarkerPrefix(noteText: string): string {
  return noteText
    .trim()
    .replace(/^\((?:\d*\s*)?[a-z]\)\s*/i, "")
    .replace(/^\(\d+\)\s*/, "")
    .replace(/^[*#]\s*/, "")
    .trim();
}

export function replaceItemSectionNoteSection(noteText: string, sourceSection: string): string {
  const body = noteText
    .replace(/^Section:\s*[^*#()]+(?:[*#]|\((?:\d*\s*)?[a-z]\))?\s*/i, "")
    .trim();
  return body.length > 0 ? `Section: ${sourceSection} ${body}` : `Section: ${sourceSection}`;
}
