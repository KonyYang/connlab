import type {
  MatrixEditorSessionDurationAuthority, MatrixPreviewResponse, MatrixPreviewStep, MatrixStepTextOverride,
  MatrixTestPointOverride, ProjectMatrixDraft,
} from "../../api/client";
import {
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
  draftRowId: string;
  sourceRowSnapshotId: string | null;
  singleOccurrence: boolean;
  manualDescription: boolean;
  manualRequirement: boolean;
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

function stepOutputKey(groupId: string, rowId: string, token: ParsedStepToken, tokens: ParsedStepToken[]): string {
  // Footnotes label a number. Only disambiguate invalid duplicate numbers while the user repairs the cell.
  const duplicate = tokens.some(other => other !== token && other.sequence === token.sequence);
  return JSON.stringify([groupId, rowId, token.sequence, duplicate ? token.suffixNote ?? "" : null]);
}

export type StepCellEdit = {
  row: EditableMatrixRow;
  groupId: string;
  overrides: Record<string, StepOutputOverride>;
  durations: MatrixEditorSessionDurationAuthority[];
  pointOverrides: MatrixTestPointOverride[];
};

export function remapStepCell({ row, groupId, overrides, durations, pointOverrides }: StepCellEdit, value: string) {
  const before = parseStepTokens(row.groups[groupId] ?? "").tokens;
  const { tokens: after, isValid } = parseStepTokens(value);
  if (!isValid) return { overrides, durations, pointOverrides };
  // With multiple occurrences, only unchanged numbers are unambiguous.
  const match = (sequence: number, suffix: string | null) => {
    if (before.length === 1 && after.length === 1 && before[0].sequence === sequence) return after[0];
    const original = before.filter(token => token.sequence === sequence);
    const matches = after.filter(token => token.sequence === sequence);
    if (original.length === 1 && matches.length === 1) return matches[0];
    // While repairing duplicate numbers, never collapse (a) and (b) onto one output.
    const sameMarker = (token: ParsedStepToken) => (token.suffixNote ?? "") === (suffix ?? "");
    const exact = matches.filter(sameMarker);
    return original.filter(sameMarker).length === 1 && exact.length === 1 ? exact[0] : undefined;
  };
  const nextText = { ...overrides };
  for (const token of before) {
    const key = stepOutputKey(groupId, row.id, token, before);
    if (!overrides[key]) continue;
    const target = match(token.sequence, token.suffixNote);
    delete nextText[key];
    if (target) nextText[stepOutputKey(groupId, row.id, target, after)] = overrides[key];
  }
  const remap = <T extends MatrixEditorSessionDurationAuthority | MatrixTestPointOverride>(item: T): T[] => {
    if (item.draft_group_id !== groupId || item.draft_row_id !== (row.draftRowId ?? row.id)) return [item];
    const target = match(item.step_sequence, item.step_suffix_note);
    return target ? [{ ...item, step_sequence: target.sequence, step_suffix_note: target.suffixNote ?? "" }] : [];
  };
  return { overrides: nextText, durations: durations.flatMap(remap), pointOverrides: pointOverrides.flatMap(remap) };
}

export function restoreStepTextOverrides(
  items: MatrixStepTextOverride[], rows: EditableMatrixRow[], groups: GroupColumn[],
): Record<string, StepOutputOverride> {
  const result: Record<string, StepOutputOverride> = {};
  for (const item of items) {
    const group = groups.find((candidate) => (candidate.draftGroupId ?? candidate.id) === item.draft_group_id);
    const row = rows.find((candidate) => (candidate.draftRowId ?? candidate.id) === item.draft_row_id);
    if (!group || !row) continue;
    const raw = item.step_suffix_note ?? "";
    const suffix = raw.replace(/^（(\d+|[a-zA-Z])）$/, "($1)");
    const { tokens } = parseStepTokens(row.groups[group.id] ?? "");
    const token = tokens.find(t => t.sequence === item.step_sequence && (t.suffixNote ?? "") === suffix);
    if (!token) continue;
    const key = stepOutputKey(group.id, row.id, token, tokens);
    // A canonical entry has priority over its legacy full-width equivalent.
    if (raw !== suffix && (result[key] || !(row.groups[group.id] ?? "").includes(raw))) continue;
    result[key] = {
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
        const override = overrides[stepOutputKey(group.id, row.id, token, parsed.tokens)];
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
  if (index && /^initial\b/i.test(clause)) return;
  const match = clause.match(/^(?:(?:initial|final|after(?:\s+(?:test|testing|treatment|ageing|aging))?)\b[ :,–-]*)?(?:[Δ∆]\s*r|delta\s*r|r|llcr)?[ :,–-]*(?:<=|≤|<)\s*[+-]?(?:\d+(?:\.\d+)?|\.\d+)\s*(.*)$/i);
  if (!match || !/^[muµμ]?(?:Ω|Ω|[oO][hH][mM][sS]?)$/.test(match[1])) return;
  return clause;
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
      return parsed.tokens.map((token) => {
        const stepNo = token.sequence;
        const key = stepOutputKey(selectedGroup.id, row.id, token, parsed.tokens);
        const override = stepOutputOverrides[key];
        const itemSectionMarker = row.section.match(/([*#]|[\uFF08(](?:\d+|[a-zA-Z])[\uFF09)])/)?.[1] ?? row.item.match(/([*#]|[\uFF08(](?:\d+|[a-zA-Z])[\uFF09)])/)?.[1] ?? null;
        const stepMarker = token?.suffixNote ?? token?.rawToken.match(/([*#]|[\uFF08(](?:\d+|[a-zA-Z])[\uFF09)])/)?.[1] ?? null;
        return {
          key,
          stepNo,
          rawToken: token?.rawToken ?? `${stepNo}`,
          suffixNote: token?.suffixNote ?? null,
          rowId: row.id,
          draftRowId: row.draftRowId ?? row.id,
          sourceRowSnapshotId: row.sourceRowSnapshotId,
          singleOccurrence: parsed.tokens.length === 1,
          manualDescription: override?.description !== undefined,
          manualRequirement: override?.requirement !== undefined,
          sourceRequirement: row.requirement,
          sourceTestItem: row.item,
          sourceSection: row.section,
          sourceItemSectionNote: itemSectionMarker ? `Section: ${row.section}` : null,
          sourceStepNote: stepMarker ? `Step ${stepNo}${stepMarker}` : null,
          requirementValue: override?.requirement ?? row.requirement,
          descriptionValue: override?.description ?? row.item,
          rowIndex
        };
      });
    })
    .sort((left, right) => left.stepNo - right.stepNo || left.rowIndex - right.rowIndex);
  const seen = new Set<string>();
  const dedupedBaseRows = baseRows.filter(({ key }) => {
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });

  projectLlcrSteps(dedupedBaseRows, stepOutputOverrides);
  return dedupedBaseRows.map(({ rowIndex: _rowIndex, ...row }) => row);
}

export function extractMarkerKey(token: string | null | undefined): string | null {
  if (!token) {
    return null;
  }
  const markerMatch = token.match(/[（(](\d+|[a-zA-Z])[）)]|([*#])/);
  if (!markerMatch) {
    return null;
  }
  if (markerMatch[1]) {
    return markerMatch[1].toLowerCase();
  }
  return markerMatch[2] ?? null;
}

export function linkImportedStepNotes(preview: MatrixPreviewResponse, draft: ProjectMatrixDraft): MatrixPreviewResponse {
  // The commit response preserves the complete input row order, including sample rows.
  // Use that correspondence only here, before any edits, never when reopening a draft.
  if (!preview.rows.length || preview.rows.length !== draft.rows.length) return preview;
  const byIndex = new Map<number, string | null>();
  for (const row of draft.rows) {
    const index = preview.rows[row.row_order - 1]?.source_row_index;
    if (index == null) continue;
    byIndex.set(index, byIndex.has(index) ? null : row.source_row_snapshot_id ?? null);
  }
  return { ...preview, groups: preview.groups.map(group => ({
    ...group,
    steps: group.steps.map(step => ({
      ...step, source_row_snapshot_id: byIndex.get(step.source_row_index) ?? null,
    })),
  })) };
}

export function buildPreviewStepNoteLookup(
  importPreview: MatrixPreviewResponse | null, selectedGroup: GroupColumn | null, rows: StepPreviewRow[],
) {
  const previewGroup = selectedGroup?.isSourceBacked
    ? importPreview?.groups.find(group => group.group_key === selectedGroup.groupKey) : undefined;
  const steps = previewGroup?.steps ?? [];
  const linked = steps.some(step => "source_row_snapshot_id" in step);
  const legacySingleRow = !linked && new Set(rows.map(row => row.sourceRowSnapshotId).filter(Boolean)).size === 1
    && new Set(steps.map(step => step.source_row_index)).size === 1;
  const bySourceRow = new Map<string, MatrixPreviewStep[]>();
  for (const step of steps) {
    if (!step.source_row_snapshot_id) continue;
    const entries = bySourceRow.get(step.source_row_snapshot_id) ?? [];
    entries.push(step);
    bySourceRow.set(step.source_row_snapshot_id, entries);
  }
  const forStep = (row: StepPreviewRow): PreviewStepNotePayload | null => {
    if (!row.sourceRowSnapshotId || (!linked && !legacySingleRow)) return null;
    const available = linked ? bySourceRow.get(row.sourceRowSnapshotId) ?? [] : steps;
    const candidates = linked && available.length === 1 && row.singleOccurrence
      ? available : available.filter(step => step.sequence === row.stepNo);
    const marker = extractMarkerKey(row.suffixNote);
    const markerOf = (step: MatrixPreviewStep) => extractMarkerKey(step.raw_token) ?? extractMarkerKey(step.suffix_note);
    const matches = candidates.length > 1 ? candidates.filter(step => markerOf(step) === marker) : candidates;
    if (matches.length !== 1) return null;
    const step = matches[0];
    const originalMarker = markerOf(step);
    return {
      sourceNote: !originalMarker || originalMarker === marker ? step.source_note ?? null : null,
      sourceItemSectionNote: step.source_item_section_note ?? null,
    };
  };
  const itemSectionByMarker = new Map<string, string>();
  if (legacySingleRow && previewGroup) importPreview?.groups.forEach((group) => {
    group.steps.forEach((step) => {
      const itemSectionNote = step.source_item_section_note ?? null;
      const sectionMarker = extractMarkerKey(step.source_section ?? null);
      if (itemSectionNote && sectionMarker && !itemSectionByMarker.has(sectionMarker)) {
        itemSectionByMarker.set(sectionMarker, itemSectionNote);
      }
    });
  });
  // The current group already includes any import defaults. A cleared note stays cleared.
  return { forStep, itemSectionByMarker, sampleNote: selectedGroup?.sampleNote || null };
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
