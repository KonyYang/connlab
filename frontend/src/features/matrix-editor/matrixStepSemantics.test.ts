import { describe, expect, it } from "vitest";
import cases from "../../../../tests/fixtures/matrix_step_semantics.json";
import type { EditableMatrixRow, GroupColumn } from "./matrixEditorDraftModel";
import { buildSelectedGroupStepPreviewRows as preview, buildStepTextOverrides, remapStepCell, restoreStepTextOverrides } from "./matrixStepWorkspaceModel";

const group: GroupColumn = { id: "g", name: "Aa", draftGroupId: null, sourceGroupSnapshotId: null,
  groupKey: "g", isSelected: true, isSourceBacked: false, sampleNote: null };

function row(item: string, requirement: string, token: string): EditableMatrixRow {
  return { item, requirement, groups: { g: token }, id: item, draftRowId: null, sourceRowSnapshotId: null,
    isSampleRow: false, section: "", method: "", condition: "", dayExpression: "", initialMethod: "",
    initialCondition: "", initialRequirement: requirement, detailExtractionStatus: null, detailExtractionNotes: [] };
}

describe("step intent before Matrix confirmation", () => {
  it.each(cases)("shares the output projection for $test_item / $requirement", c => {
    const steps = preview([row(c.test_item, c.requirement, c.tokens)], group, {});
    expect(steps.map(s => s.requirementValue)).toEqual(c.expected);
  });

  it("keeps suffixes separate even while correcting conflicting sequences", () => {
    const steps = preview([row("Visual", "Retain", "1(a), 1(b)")], group, {});
    expect(steps.map(s => s.rawToken)).toEqual(["1(a)", "1(b)"]);
    expect(new Set(steps.map(s => s.key)).size).toBe(2);
  });
  it.each(["(b)", ""])("keeps only matching text, points and duration when removing duplicate 10%s", suffix => {
    const item = row("LLCR", "Retain", "10(a),10" + suffix);
    const edits = ["(a)", suffix].map(step_suffix_note => ({
      draft_group_id: "g", draft_row_id: item.id, step_sequence: 10, step_suffix_note,
      description: "Inspect " + step_suffix_note, requirement: "",
    }));
    const overrides = restoreStepTextOverrides(edits, [item], [group]);
    const durations = edits.map((entry, i) => ({
      ...entry, duration_value: String(i + 1), duration_unit: "hours", normalized_hours: String(i + 1),
      source_kind: "import_structured", source_field: "duration", source_fingerprint: "source",
      lineage_fingerprint: "lineage", authority_revision: "1", status: "usable",
    }));
    const pointOverrides = edits.map(entry => ({ ...entry, categories: [{prefix: "HP", point_expression: "1"}] }));
    const result = remapStepCell({ row: item, groupId: group.id, overrides, durations, pointOverrides }, "10(a)");
    item.groups.g = "10(a)";
    expect(buildStepTextOverrides([item], [group], result.overrides)).toEqual([edits[0]]);
    expect(result.durations).toEqual([durations[0]]);
    expect(result.pointOverrides).toEqual([pointOverrides[0]]);
    const moved = remapStepCell({ row: item, groupId: group.id, ...result }, "12(b)");
    expect(moved.pointOverrides).toEqual([{ ...pointOverrides[0], step_sequence: 12, step_suffix_note: "(b)" }]);
    expect(moved.durations).toEqual([{ ...durations[0], step_sequence: 12, step_suffix_note: "(b)" }]);
  });
  it.each([["10(a)", "9,10(a)"], ["9,10(a)", "10(a)"]])(
    "keeps edited step text and explicit blanks when the cell changes from %s to %s", (from, to) => {
      const rows = [row("Visual", "Retain", from)];
      const entry = {
        draft_group_id: "g", draft_row_id: "Visual", step_sequence: 10, step_suffix_note: "(a)",
        description: "Inspect both sides", requirement: "",
      };
      const manual = restoreStepTextOverrides([entry], rows, [group]);
      rows[0].groups.g = to;
      expect(buildStepTextOverrides(rows, [group], manual)).toEqual([entry]);
    },
  );
  it.each(["10(a)", "9,10(a)"])("keeps a manual requirement when only the marker changes in %s", cell => {
    const rows = [row("Visual", "Retain", cell)];
    const manual = restoreStepTextOverrides([{
      draft_group_id: "g", draft_row_id: "Visual", step_sequence: 10, step_suffix_note: "(a)",
      description: "Inspect", requirement: "No damage",
    }], rows, [group]);
    rows[0].groups.g = cell.replace("(a)", "(b)");
    expect(preview(rows, group, manual).find(s => s.stepNo === 10)).toMatchObject({
      requirementValue: "No damage", descriptionValue: "Inspect", suffixNote: "(b)",
    });
    expect(buildStepTextOverrides(rows, [group], manual)).toEqual([
      expect.objectContaining({step_sequence: 10, step_suffix_note: "(b)", requirement: "No damage"}),
    ]);
  });
  it.each(["2 (a)", "2（a）"])("keeps a canonical suffix for %s and follows a manual final limit", token => {
    const rows = [row("LLCR", "Initial ≤0.2 mΩ; After ≤0.35 mΩ", "1," + token)];
    const step = preview(rows, group, {})[1];
    const requirement = "Initial ≤0.3 mΩ; Final ΔR ≤0.5 mΩ";
    expect(preview(rows, group, {[step.key]:{requirement}})[1]).toMatchObject({
      suffixNote: "(a)", descriptionValue: "Final ΔR", requirementValue: requirement,
    });
  });

  it("restores legacy full-width markers only on the matching group, row and token", () => {
    const rows = [row("Visual", "Retain", "1（a）,2(b),3")];
    const entries = ["（a）", "", "（a）"].map((step_suffix_note, i) => ({
      draft_group_id: "g", draft_row_id: "Visual", step_sequence: i + 1, step_suffix_note,
      description: "Manual", requirement: "",
    }));
    const steps = preview(rows, group, restoreStepTextOverrides(entries, rows, [group]));
    expect(steps.map(s => s.descriptionValue)).toEqual(["Manual","Visual","Visual"]);
    expect(steps.map(s => s.requirementValue)).toEqual(["","Retain","Retain"]);
  });

  it("retains the actual test name and each direction", () => {
    const items = ["Mis-mating", "Mis mating", "MIS–MATING", "Mating/Withdraw force", "Mating Force", "Un-mating", "Dielectric Withstanding Voltage", "Insulation Resistance", "Contact Resistance"];
    const steps = preview(items.map((name, i) => row(name, "Original", String(i+1))), group, {});
    expect(steps.map(step => step.descriptionValue)).toEqual(items);
  });

  it.each([
    ["After ≤ 0.35mΩ", "Final LLCR"], ["R≤ 0.35mΩ", "Final LLCR"], ["≤ 0.35mΩ", "Final LLCR"],
    ["ΔR ≤ 0.35mΩ", "Final ΔR"], ["∆R ≤ 0.35mΩ", "Final ΔR"], ["Delta R < 350 µΩ", "Final ΔR"],
  ])("keeps %s distinct from other quantities", (follow, label) => {
    const rows = [row("Contact Resistance, Low Level (LLCR)", "Initial ≤ 0.20mΩ;    " + follow, "2,4")];
    const [first, last] = preview(rows, group, {});
    expect(first.requirementValue).toBe("Initial ≤ 0.20mΩ");
    expect(last).toMatchObject({ requirementValue: follow, descriptionValue: label });
    const override = { [last.key]: { requirement: "", description: "Reviewed wording" } };
    expect(preview(rows, group, override)[1]).toMatchObject({ requirementValue: "", descriptionValue: "Reviewed wording" });
  });

  it("does not assume the first measured step is an initial reading", () => {
    const [first] = preview([row("LLCR", "Final ≤ 0.35mΩ", "1")], group, {});
    expect(first.descriptionValue).toBe("Final LLCR");
    const raw = "Initial ≤ 0.20mΩ; After change ≤ 0.35mΩ";
    expect(preview([row("LLCR", raw, "1,2")], group, {})[1].requirementValue).toBe(raw);
  });

  it.each(["After ≤0.35mΩ or > 0.15 mΩ", "After ≤0.35mΩ (not ΔR)", "After ≤0.35 MΩ"])(
    "keeps ambiguous or unsupported %s visible", follow => {
      const raw = "Initial ≤0.20mΩ; " + follow;
      const last = preview([row("LLCR", raw, "1,2")], group, {})[1];
      expect(last).toMatchObject({ requirementValue: raw, descriptionValue: "Final LLCR" });
    });

  it("keeps non-LLCR limits and ambiguous multi-channel limits verbatim", () => {
    const raw = "Initial ≤ 0.2 mΩ; After ≤ 0.35 mΩ; ΔR ≤ 0.15 mΩ";
    const steps = preview([row("LLCR", raw, "1,2"), row("IR", "Initial ≥ 10 MΩ; After ≥ 5 MΩ", "3")], group, {});
    expect(steps.map(s => s.requirementValue)).toEqual([raw, raw, "Initial ≥ 10 MΩ; After ≥ 5 MΩ"]);
  });
});
