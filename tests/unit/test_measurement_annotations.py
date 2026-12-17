"""A finding follows its own test, phase and identity across workbook layouts."""
from dataclasses import replace

import pytest

from backend.domain.measurement_facts import measurement_clauses
from backend.domain.resistance_evidence import extract_measurements
from tests.unit.test_measurement_import import sample
from tests.unit.test_resistance_import import raw, sheet, summary


def _affected(blocks):
    return {(b["group"], b["metric"], b["stage"]) for b in blocks if b["issues"] or b["retest"]}


def _two_groups(note, *, stages=None):
    other = raw(A10="Group B")
    first = raw(**(dict(B10=stages[0], B12=stages[1], B14=stages[2]) if stages else {}))
    table = replace(first, rows=first.rows + other.rows[9:])
    return extract_measurements([table, sheet("Notes", [[note]])])["blocks"]


_STAGES = (
    "Initial LLCR",
    "∆R After Thermal Shock",
    "∆R After Cyclic Temperature & Humidity",
    "Final ∆R",
)


def _multi_stage(note, *, stages=_STAGES, dual=False, electrical=False, group="2"):
    def stage_table(name):
        table = raw(name=name, A10=f"Group {group}")
        readings = tuple(row for i, stage in enumerate(stages) for row in (
            (f"Group {group}" if i == 0 else None, stage, "1",
             .2767 if i == 0 else .326, .2794 if i == 0 else .398),
            (None, None, "2", .2746 if i == 0 else .308, .277 if i == 0 else .335),
        ))
        return replace(table, rows=(*table.rows[:9], *readings))

    tables = [stage_table("HP")]
    if dual:
        tables.append(stage_table("S"))
    if electrical:
        tables.append(sample())
    stats = summary(labels=stages, categories=("Power", "Signal") if dual else ("Statistics",))
    stats = replace(stats, rows=(
        *stats.rows[:2], (f"Group {group}", *stats.rows[2][1:]), *stats.rows[3:],
    ))
    return extract_measurements([*tables, stats, sheet("Notes", [[note]])])["blocks"]


def _stage(stage):
    return {("2", "llcr", stage)}


@pytest.mark.parametrize("symbol", ["∆R", "ΔR", "Delta R"])
@pytest.mark.parametrize("message", [
    "Group 2 Final {r} passed, {r} After Thermal Shock failed",
    "Group 2 {r} After Thermal Shock failed, Final {r} passed",
    "Group 2 Final {r} passed; {r} After Thermal Shock failed",
    "Group 2 Final {r} passed and {r} After Thermal Shock failed",
])
def test_compound_delta_findings_follow_the_named_stage_regardless_of_order(symbol, message):
    assert _affected(_multi_stage(message.format(r=symbol))) == _stage(_STAGES[1])


def test_07_013_multi_stage_dual_category_note_affects_only_thermal_shock():
    rows = _multi_stage("Group 2 Final ∆R passed, ∆R After Thermal Shock failed", dual=True)
    assert _affected(rows) == _stage(_STAGES[1])
    thermal = next(b for b in rows if b["stage"] == _STAGES[1])
    assert thermal["categories"] == ["Power", "Signal"] and len(thermal["records"]) == 8
    for row, original in zip(rows, _multi_stage("", dual=True), strict=True):
        if row["stage"] != _STAGES[1]:
            assert row == original


@pytest.mark.parametrize("stage", _STAGES[1:3])
def test_each_intermediate_stage_owns_only_its_own_finding(stage):
    note = f"Group 2 Final ∆R passed, ∆R After {stage.removeprefix('∆R After ')} failed"
    assert _affected(_multi_stage(note)) == _stage(stage)


@pytest.mark.parametrize("finding", ["failed", "not tested", "retest"])
def test_failure_untested_and_retest_do_not_cross_independent_stages(finding):
    note = f"Group 2 Final ∆R passed, ∆R After Thermal Shock {finding}"
    assert _affected(_multi_stage(note)) == _stage(_STAGES[1])


def test_delta_failure_and_retest_remain_on_the_same_intermediate_stage():
    rows = _multi_stage("Group 2 Final ∆R passed, ∆R After Thermal Shock failed; retest passed")
    assert _affected(rows) == _stage(_STAGES[1])
    thermal = next(b for b in rows if b["stage"] == _STAGES[1])
    assert thermal["issues"] and thermal["retest"]


def test_final_delta_failure_and_retest_remain_on_final_only():
    rows = _multi_stage("Group 2 Final ∆R failed; retest passed")
    assert _affected(rows) == _stage(_STAGES[3])
    final = next(b for b in rows if b["stage"] == _STAGES[3])
    assert final["issues"] and final["retest"]


@pytest.mark.parametrize("finding", ["failed", "not tested"])
def test_delta_and_ir_sharing_an_adverse_verdict_both_remain_reviewable(finding):
    rows = _multi_stage(f"Group 2 Final ∆R and IR {finding}", electrical=True)
    assert _affected(rows) == _stage(_STAGES[3]) | {("2", "ir", "Step 10(a)")}


@pytest.mark.parametrize("metric", ["LLCR", "CR"])
def test_shared_measurement_family_survives_an_explicit_delta_subject(metric):
    clauses = list(measurement_clauses(f"Group 2 Final {metric} passed, ∆R After Thermal Shock failed"))
    assert len(clauses) == 2 and metric in clauses[1]
    clauses = list(measurement_clauses("Group 2 IR passed, ∆R After Thermal Shock failed"))
    assert len(clauses) == 2 and "IR" not in clauses[1]


@pytest.mark.parametrize("metric", ["IR", "DWV"])
def test_explicit_delta_replaces_electrical_context_for_following_phases(metric):
    stages = ("Initial LLCR", "∆R After Thermal Shock", "∆R After Vibration", "Final ∆R")
    note = f"Group 2 {metric} passed, ∆R After Thermal Shock failed, After Vibration failed"
    rows = _multi_stage(note, stages=stages, electrical=True)
    assert _affected(rows) == _stage(stages[1]) | _stage(stages[2])


@pytest.mark.parametrize(("first", "second"), [
    ("Group 2 and Group 3", "Group 4 and Group 5"),
    ("Group 2 and Group 3", "Group 4"),
    ("Group 2", "Group 3 and Group 4"),
])
def test_explicit_group_set_change_clears_the_previous_measurement_family(first, second):
    clauses = list(measurement_clauses(
        f"{first} Final LLCR passed, {second} ∆R After Thermal Shock failed"))
    assert len(clauses) == 2
    assert second in clauses[1] and "∆R After Thermal Shock" in clauses[1]
    assert "LLCR" not in clauses[1]


def test_explicit_group_change_does_not_inherit_llcr_for_a_cr_stage():
    first = raw(name="HP", A10="Group 2")
    other = raw(name="CR", heading="Voltage", A10="Group 3", B10="Initial CR", B12="∆R After Thermal Shock", B14="Final CR")
    stages = ("Initial LLCR", "∆R After durability", "Final LLCR", "Initial CR", "∆R After Thermal Shock", "Final CR")
    stats = summary(labels=stages)
    rows = list(stats.rows)
    rows[2] = ("Group 2", *rows[2][1:])
    rows[5] = ("Group 3", *rows[5][1:])
    stats = replace(stats, rows=rows)
    baseline_blocks = extract_measurements([first, other, stats, sheet("Notes", [[""]])])["blocks"]
    note = "Group 2 Final LLCR passed, Group 3 ∆R After Thermal Shock failed"
    blocks = extract_measurements([first, other, stats, sheet("Notes", [[note]])])["blocks"]
    baseline = {b["block_id"]: (b["facts"], b["issues"], b["retest"]) for b in baseline_blocks}
    changed = {b["block_id"] for b in blocks if (b["facts"], b["issues"], b["retest"]) != baseline[b["block_id"]]}
    assert changed == {"CR!B12:cr"}


def test_ambiguous_intermediate_treatment_blocks_every_possible_stage():
    assert _affected(_multi_stage("Group 2 Final ∆R passed, ∆R After failed")) == {
        *(_stage(_STAGES[1]) | _stage(_STAGES[2])),
    }


@pytest.mark.parametrize("treatment", ["Thermal Shock", "Thermal Shock Chamber"])
def test_nested_stage_names_use_the_explicit_complete_treatment(treatment):
    stages = ("Initial LLCR", "∆R After Thermal Shock", "∆R After Thermal Shock Chamber", "Final ∆R")
    note = f"Group 2 Final ∆R passed, ∆R After {treatment} failed"
    assert _affected(_multi_stage(note, stages=stages)) == _stage(f"∆R After {treatment}")


@pytest.mark.parametrize("reverse", [False, True])
def test_compound_nested_stage_names_keep_each_independent_occurrence(reverse):
    short = "∆R After Thermal Shock"
    long = "∆R After Thermal Shock Chamber"
    stages = ("Initial LLCR", short, long, "Final ∆R")
    first, second = (short, long) if reverse else (long, short)
    rows = _multi_stage(f"Group 2 {first} and {second} failed", stages=stages)
    assert _affected(rows) == _stage(short) | _stage(long)


@pytest.mark.parametrize("separator", ["-", "_"])
def test_hyphenated_long_stage_name_does_not_exonerate_the_explicit_stage(separator):
    stages = ("Initial LLCR", "∆R After Thermal Shock", "∆R After Thermal Shock Chamber", "Final ∆R")
    rows = _multi_stage(f"Group 2 Final ∆R passed, ∆R After Thermal Shock{separator}Chamber failed", stages=stages)
    assert _affected(rows) == _stage("∆R After Thermal Shock Chamber")


def test_shared_after_with_multiple_treatments_blocks_all_candidates():
    rows = _multi_stage(
        "Group 2 Final ∆R passed, ∆R After Thermal Shock and Cyclic Temperature & Humidity failed",
    )
    assert _affected(rows) == _stage(_STAGES[1]) | _stage(_STAGES[2])


def test_two_complete_after_references_do_not_affect_an_unnamed_third_stage():
    stages = (*_STAGES[:3], "∆R After Vibration", _STAGES[3])
    rows = _multi_stage(
        "Group 2 ∆R After Thermal Shock and ∆R After Cyclic Temperature & Humidity failed",
        stages=stages,
    )
    assert _affected(rows) == _stage(_STAGES[1]) | _stage(_STAGES[2])


def test_unknown_intermediate_treatment_cannot_exonerate_any_candidate():
    rows = _multi_stage("Group 2 Final ∆R passed, ∆R After Humidity failed")
    assert _affected(rows) == _stage(_STAGES[1]) | _stage(_STAGES[2])


def test_shared_test_name_and_treatment_conjunction_keep_their_scope():
    rows = _multi_stage("Group 2 Final LLCR passed, After Cyclic Temperature & Humidity failed")
    assert _affected(rows) == _stage(_STAGES[2])


def test_treatment_after_an_endpoint_does_not_become_an_intermediate_stage():
    rows = _multi_stage("Group 2 Final ∆R after Thermal Shock failed")
    assert _affected(rows) == _stage(_STAGES[3])


def test_delta_finding_does_not_cross_into_ir_or_dwv():
    table = raw(A10="Group 2", B10=_STAGES[0], B12=_STAGES[1], B14=_STAGES[2])
    table = replace(table, rows=(*table.rows, (None, _STAGES[3], "1", .326, .398)))
    stats = summary(labels=_STAGES)
    stats = replace(stats, rows=(*stats.rows[:2], ("Group 2", *stats.rows[2][1:]), *stats.rows[3:]))
    note = "Group 2 Final ∆R passed, ∆R After Thermal Shock failed, IR and DWV passed"
    blocks = extract_measurements([table, stats, sample(), sheet("Notes", [[note]])])["blocks"]
    assert _affected(blocks) == _stage(_STAGES[1])


@pytest.mark.parametrize("message", [
    "Initial LLCR passed, Final LLCR failed", "Initial LLCR passed, Final LLCR not tested",
    "Initial LLCR passed, Final LLCR retest", "Final LLCR test aborted",
    "Final LLCR result: NG", "Final LLCR canceled", "Final LLCR cancelled",
    "Final LLCR skipped", "Final LLCR was terminated", "Final LLCR 终止测试",
    "Final LLCR 测试中止", "Final LLCR 试验中止", "Final LLCR 测试取消",
    "Initial LLCR passed; Final LLCR failed", "Initial LLCR passed. Final LLCR failed",
    "Initial LLCR passed; Notes: Final LLCR failed", "Initial LLCR passed, Result: Final LLCR failed",
    "LLCR Initial passed but Final failed", "LLCR: Initial passed, Final result: NG",
    "Initial LLCR passed / Final LLCR failed", "Initial LLCR passed, but Final failed",
    "Initial LLCR passed, however Final LLCR was aborted", "Initial LLCR passed and Final LLCR failed",
    "Initial LLCR 通过，Final LLCR 不合格", "初测 LLCR 合格，但终测 LLCR 测试中止",
    "Initial LLCR passed\nFinal LLCR not tested", "Final LLCR failed, Initial LLCR passed",
    "Initial LLCR passed，Final LLCR复测", "Initial LLCR passed, Final LLCR failed, retest passed",
    "Initial LLCR passed, After durability LLCR passed, Final LLCR retest",
])
def test_only_named_group_and_final_stage_lose_their_original_facts(message):
    rows = _two_groups("Group D " + message)
    assert _affected(rows) == {("D", "llcr", "Final LLCR")}
    for row, original in zip(rows, _two_groups(""), strict=True):
        if row["group"] == "D" and row["stage"] == "Final LLCR":
            assert row["facts"]["Notes!A1"] == "Group D " + message
            if "failed" in message:
                assert row["issues"]
            if "retest" in message:
                assert row["retest"]
        else:
            assert row == original


@pytest.mark.parametrize(("message", "expected"), [
    ("说明：Group D Initial LLCR passed, Final LLCR failed", {("D", "Final LLCR")}),
    ("Group D Initial LLCR shall be tested, but Final LLCR failed", {("D", "Final LLCR")}),
    ("Group D Initial LLCR failed, Final LLCR normal", {("D", "Initial LLCR")}),
    ("Group D Initial LLCR passed, Group B Final LLCR failed", {("B", "Final LLCR")}),
    ("Group B Initial LLCR failed, Group D Final LLCR retest", {("B", "Initial LLCR"), ("D", "Final LLCR")}),
    ("Group D Initial LLCR passed, After durability LLCR failed", {("D", "After durability")}),
    ("Group D Initial and Final LLCR failed", {("D", "Initial LLCR"), ("D", "Final LLCR")}),
    ("Group B and Group D Final LLCR failed", {("D", "Final LLCR"), ("B", "Final LLCR")}),
    ("Group D Initial LLCR failed but Final LLCR passed", {("D", "Initial LLCR")}),
])
def test_explicit_or_shared_owners(message, expected):
    assert _affected(_two_groups(message)) == {(g, "llcr", s) for g, s in expected}


def test_after_retest_is_not_a_named_intermediate_stage():
    rows = _two_groups("Group D LLCR failed after retest")
    assert _affected(rows) == {("D", "llcr", s) for s in ("Initial LLCR", "After durability", "Final LLCR")}


def test_steps_and_suffixes_are_local_to_each_statement():
    steps = ["Step 2 Initial LLCR", "Step 6(a) LLCR", "Step 6(b) LLCR"]
    rows = _two_groups("Group D Step 6(a) LLCR passed, Step 6(b) LLCR aborted", stages=steps)
    assert _affected(rows) == {("D", "llcr", steps[-1])}


@pytest.mark.parametrize("note", [
    "Group D Final LLCR no failure observed, no retest required",
    "Group D Final LLCR passed, no abnormalities", "Group D Final LLCR was not aborted",
    "Group D Final LLCR not cancelled", "Group D Final LLCR retest not needed",
    "Group D Final LLCR 无异常，无需复测", "Group D Final LLCR 未中止",
    "Group D Final LLCR 没有异常，不需要复测", "Group D Final LLCR no NG observed",
    "Template: Group D Initial LLCR passed, Final LLCR failed",
    "Instructions: if Final LLCR test fails, record NG", "LLCR Requirement: no failure or abnormality",
    "Final LLCR failure criteria: record NG if above limit", "Group D Final LLCR shall not fail",
    "说明：如发生异常，须复测", "说明：模板：Final LLCR 测试中止",
    "要求：如发生异常，须复测", "模板：Final LLCR 测试中止", "打印机取消打印",
])
def test_guidance_and_absence_are_not_evidence_of_an_issue(note):
    assert _two_groups(note) == _two_groups("")


@pytest.mark.parametrize("note", ["Final LLCR failed", "Initial LLCR passed, Final LLCR test aborted",
                                  "Initial LLCR passed, Final LLCR retest"])
def test_footer_in_stage_column_is_not_a_new_empty_measurement(note):
    table = raw()
    tail = replace(table, rows=(*table.rows, (None, note)))
    result = extract_measurements([tail, summary()])["blocks"]
    assert len(result) == 3
    assert _affected(result) == {("D", "llcr", "Final LLCR")}


@pytest.mark.parametrize(("note", "affected"), [
    ("Initial LLCR passed, Final LLCR failed, IR passed", {"llcr"}),
    ("Group 2 IR passed; Result: DWV failed", {"dwv"}),
    ("IR passed; Result: Final LLCR failed", {"llcr"}),
    ("Group 2 IR failed; retest passed", {"ir"}),
    ("Group 2 DWV failed; retest passed", {"dwv"}),
    ("LLCR failed / IR passed", {"llcr"}),
    ("IR test passed; Final LLCR test aborted", {"llcr"}),
    ("Initial LLCR passed, Final LLCR failed, DWV test aborted", {"llcr", "dwv"}),
    ("LLCR Initial passed, Final failed but IR and DWV passed", {"llcr"}),
    ("LLCR passed, IR result: NG, DWV passed", {"ir"}),
    ("IR passed; DWV 测试中止; LLCR passed", {"dwv"}),
    ("Final LLCR passed, IR not tested", {"ir"}),
    ("LLCR/IR failed", {"llcr", "ir"}),
    ("DWV: no breakdown observed, Final LLCR failed", {"llcr"}),
])
def test_mixed_professional_notes_use_the_same_evidence_owner(note, affected):
    blocks = extract_measurements([raw(), sample(), sheet("Notes", [[note]])])["blocks"]
    assert {b["metric"] for b in blocks if b["issues"] or b["retest"]} == affected
    if "Final" in note:
        assert all(not b["issues"] for b in blocks if b["metric"] == "llcr" and b["stage"] != "Final LLCR")


@pytest.mark.parametrize("prefix", ["说明：", "Notes: "])
def test_existing_electrical_facts_retain_the_original_explanation_prefix(prefix):
    ir, dwv = extract_measurements([sample(note=prefix + "IR passed, DWV passed")])["blocks"]
    assert ir["facts"]["A2"] == prefix + "IR passed"
    assert dwv["facts"]["A2"] == "DWV passed"


@pytest.mark.parametrize("placement", ["header", "notes"])
def test_explanation_label_does_not_hide_an_electrical_failure(placement):
    note = "说明：IR passed, DWV failed"
    tables = [sample(note=note)] if placement == "header" else [sample(), sheet("Notes", [[note]])]
    assert {b["metric"] for b in extract_measurements(tables)["blocks"] if b["issues"]} == {"dwv"}


def test_independent_steps_in_an_electrical_form_are_not_crossed():
    first = sample()
    second = (("Item/Process: Group 2 IR&DWV-Step 10(b)",), *first.rows[1:])
    table = replace(first, rows=first.rows + (("Max",),) + second)
    notes = sheet("Notes", [["Group 2 Step 10(a) IR passed, Step 10(b) IR test failed"]])
    assert _affected(extract_measurements([table, notes])["blocks"]) == {("2", "ir", "Step 10(b)")}


@pytest.mark.parametrize("finding", [
    "Initial LLCR passed, Final LLCR failed after retest",
    "Initial LLCR passed, Final LLCR test failed; retest passed",
    "Initial LLCR passed; Final LLCR not tested. Retest required",
    "Initial LLCR passed, Final LLCR retested; result: NG",
])
def test_failure_and_repeat_of_one_measurement_remain_together(finding):
    rows = _two_groups("Group D " + finding)
    assert _affected(rows) == {("D", "llcr", "Final LLCR")}
    assert rows[2]["issues"] and rows[2]["retest"]


@pytest.mark.parametrize("finding", [
    "Initial LLCR passed, Final LLCR after Thermal Shock failed",
    "Initial LLCR passed, Final LLCR test interrupted",
    "Initial LLCR passed，Final LLCR 测试终止",
    "LLCR shall pass, but Final LLCR failed",
    "Initial LLCR no defects, Final LLCR aborted",
])
def test_treatment_qualifiers_and_introductory_text_do_not_mask_the_finding(finding):
    assert _affected(_two_groups("Group D " + finding)) == {("D", "llcr", "Final LLCR")}


def test_no_point_or_reading_still_surfaces_an_empty_named_stage():
    table = raw()
    tail = replace(table, rows=(*table.rows, (None, "Final LLCR")))
    blocks = extract_measurements([tail, summary()])["blocks"]
    assert len(blocks) == 4 and blocks[-1]["issues"]


def test_final_note_in_a_non_final_metadata_cell_follows_the_named_stage():
    table = raw()
    rows = [list(row) for row in table.rows]
    rows[8].append("Remarks")
    rows[9] += [None] * (12-len(rows[9])) + ["Initial LLCR passed, Final LLCR failed"]
    tail = replace(table, rows=tuple(map(tuple, rows)))
    blocks = extract_measurements([tail, summary()])["blocks"]
    assert blocks[:-1] == extract_measurements([table, summary()])["blocks"][:-1]
    assert _affected(blocks) == {("D","llcr","Final LLCR")}
