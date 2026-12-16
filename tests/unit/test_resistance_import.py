"""Workbook scope, raw evidence and statistical checks at the parser boundary."""
from dataclasses import replace
from decimal import Decimal
import json

import pytest

from backend.domain.resistance_workbook_blocks import llcr_blocks
from backend.domain.temperature_data import WorkbookTable


def sheet(name, rows):
    return WorkbookTable("readings.xlsx", (name,), name, tuple(tuple(row) for row in rows))


def raw(name="P", heading="Resistance", shift=0, unit="mΩ", **overrides):
    rows = [
        ["unit:" + unit, heading, None, "LTR", None, "DL-2026-07-013"],
        ["bulk1", .1, None, "Tested by", None, "Operator"],
        ["bulk2", .2, None, "Checked by/Date", None, "2026-09-20"],
        ["bulk3", .3, None, "Test Equipment ID", None, "Analyzer 1"],
        ["Avg", .2, None, "Test Condition", None, "20mV max,100mA max"],
        [None, None, None, "Test Reqirement", None, "Initial ≤0.30 mΩ"],
        [], [],
        ["unit:" + unit, None, "S/N", "1#", "2#", None, None, "unit:mΩ", None, "S/N", "1#", "2#"],
        ["Group D", "Initial LLCR", "1", .2767, .2794],
        [None, None, "2", .2746, .277],
        [None, "After durability", "2", .2886, .289],
        [None, None, "1", .2857, .2894],
        [None, "Final LLCR", "1", .326, .398],
        [None, None, "2", .308, .335],
    ]
    for coord, value in overrides.items():
        rows[int(coord[1:]) - 1][ord(coord[0]) - 65] = value
    return sheet(name, [[]] * shift + [[None] * shift + row for row in rows])


def summary(labels=("Initial LLCR", "∆R After durability", "Final LLCR"), categories=("Statistics",)):
    return sheet("Summary", [
        ["Test Step", None, *[x for name in categories for x in (name, None, None, None)]],
        [None, None, *(["Min", "Max", "Avg", "Stdev"] * len(categories))],
        *[["Group D" if i == 0 else "", label] for i, label in enumerate(labels)],
    ])


def parse(*tables):
    from backend.domain.resistance_import import extract_resistance
    result = extract_resistance(tables)
    json.dumps(result, allow_nan=False)
    return result


@pytest.mark.parametrize(("heading", "shift"), [
    ("Resistance", 0), ("Cable bulk Resistance", 0),
    ("  CABLE   Bulk   resistance  ", 1), ("Bulk Resistance", 2),
])
def test_raw_shape_is_identified_independently_of_exact_heading_and_location(heading, shift):
    blocks = llcr_blocks(raw(name="Signal", heading=heading, shift=shift), summary())
    assert [len(b["records"]) for b in blocks] == [4, 4, 4]
    initial, middle, final = blocks
    assert max(Decimal(v["value"]) for v in initial["records"]) == Decimal("0.0794")
    assert middle["records"][0]["value"] == "0.014"
    assert middle["records"][0]["source_cells"]["baseline"] == f"{chr(68 + shift)}{11 + shift}"
    assert max(Decimal(v["value"]) for v in final["records"]) == Decimal("0.198")


def test_categories_are_one_stage_and_blank_summary_caches_are_computed_from_source():
    book = (summary(categories=("HP", "Signal")), raw("HP"), raw("S", "Cable bulk Resistance"))
    imported = parse(*book)
    assert not imported["warnings"]
    assert set(imported["sheet_names"]) == {"HP", "S", "Summary"}
    assert len(imported["blocks"]) == 3
    initial, middle, final = imported["blocks"]
    assert all(not b["issues"] and len(b["records"]) == 8 for b in imported["blocks"])
    assert initial["categories"] == ["Power", "Signal"]
    assert [b["quantity"] for b in imported["blocks"]] == ["absolute", "delta", "absolute"]
    assert initial["statistics"][0]["max"] == "0.0794"
    assert final["statistics"][1]["max"] == "0.198"
    assert middle["statistics"][0]["summary_cells"]["stdev"] == "Summary!F4"
    row = middle["records"][0]
    assert row["raw_value"] == "0.2886" and row["bulk_value"] == "0.2"
    assert row["baseline"] == "0.0746" and row["corrected_value"] == "0.0886"
    assert row["source_cells"]["baseline"] == "D11" and row["source_cells"]["value"] == "D12"
    assert initial["specifications"]["S!F6"].startswith("Initial")
    assert initial["conditions"]["HP!F5"].startswith("20mV")


def test_baseline_and_test_identity_are_in_the_dependent_block_fingerprint():
    original = parse(summary(), raw())["blocks"]
    changed = parse(summary(), raw(D10=.2769))["blocks"]
    assert changed[0] != original[0] and changed[1] != original[1] and changed[2] == original[2]
    assert changed[1]["records"][2]["value"] == "0.0088"
    moved = parse(summary(), raw(F4="Analyzer 2"))["blocks"]
    assert all(a != b for a, b in zip(original, moved, strict=True))


@pytest.mark.parametrize("change", [{"C11": "1"}, {"C10": None}, {"D10": None}, {"D9": None}])
def test_non_unique_or_missing_initial_point_never_supplies_a_valid_delta(change):
    initial, middle, _ = parse(summary(), raw(**change))["blocks"]
    assert initial["issues"] and middle["issues"]
    assert any(v["missing"] for v in middle["records"]) or any("sample" in i for i in middle["issues"])


def test_repeated_point_retains_each_raw_measurement_and_blocks_only_its_stage():
    initial, middle, final = parse(summary(), raw(C13="2"))["blocks"]
    assert not initial["issues"] and not final["issues"]
    assert len(middle["records"]) == 4
    assert [r["pair"] for r in middle["records"]] == ["2"] * 4
    assert any("Repeated" in i for i in middle["issues"])


@pytest.mark.parametrize("missing", [None, "mislabeled heading"])
def test_missing_or_unreadable_sheet_cannot_leave_a_complete_power_only_result(missing):
    tables = [summary(categories=("Power", "Signal")), raw()]
    if missing:
        tables.append(raw(name="S", heading=missing))
    imported = parse(*tables)
    assert len(imported["blocks"]) == 3
    assert all(any("Signal" in issue for issue in b["issues"]) for b in imported["blocks"])


def test_conflicting_summary_stage_is_not_used_as_the_raw_identity():
    source = summary(labels=("Final LLCR", "∆R After durability", "Final LLCR"))
    first, _, _ = parse(source, raw())["blocks"]
    assert first["stage"] == "Initial LLCR"
    assert any("Summary!B3" in issue for issue in first["issues"])


def test_cached_statistics_use_sample_stdev_and_all_four_columns():
    from statistics import stdev
    source = summary()
    values = [.0767, .0794, .0746, .077]
    cached = [min(values), max(values), sum(values) / len(values), stdev(values)]
    for j in range(5):
        row = list(cached)
        if j < 4:
            row[j] += .00001
        edited = replace(source, rows=(*source.rows[:2], (*source.rows[2], *row), *source.rows[3:]))
        first, second, final = parse(edited, raw())["blocks"]
        assert bool(first["issues"]) == (j < 4)
        if j < 4:
            assert any(f"Summary!{chr(67 + j)}3" in issue for issue in first["issues"])
        assert not final["issues"]


def test_current_and_voltage_sources_remain_separate_for_each_current_band():
    source = sheet("CR", [[], [None, None, "Unit(mV)"], [None, None, "No.", "P1", "S7"],
                          [None, None, "1#", 21.1, 19.66], [],
                          [None, None, "Current(A)", "Power:", 140, "Signal:", 1],
                          [None, None, "Unit(mΩ)", "Group 8"], [None, None, None, "Power Pin", "Signal Pin"],
                          [None, None, "No.", "P1", "S7"]])
    cr, = parse(source)["blocks"]
    assert not cr["issues"] and cr["categories"] == ["Power", "Signal"]
    p, s = cr["records"]
    assert p["current_a"] == "140" and s["current_a"] == "1"
    assert p["value"].startswith("0.150714285714") and p["source_cells"]["current"] == "E6"
    assert s["value"] == "19.66" and s["source_cells"]["current"] == "G6"
    assert cr["statistics"][0]["stdev"] == "0"


def test_nominal_current_only_cannot_prove_actual_measurement():
    cr = sheet("CR", [[]] * 19 + [
        [None, None, "S/N", None, "Voltage (mV)"], [None, None, "Apply Amp(A)", "Test Point"],
        [None, None, "at:450A", "#1", 37.78], [None, None, None, "#2", 38.48]])
    result, = parse(cr)["blocks"]
    assert result["issues"] and len(result["records"]) == 2
    assert all(v["current_source"] == "specified" and not v["sample_id"] for v in result["records"])


def test_macro_cr_subtracts_bulk_voltage_before_dividing_by_recorded_current():
    cr = raw(heading="Voltage", unit="mV", A6="Current(Unit:A)", B6=10,
             B10="Initial CR", B14="Final CR")
    blocks = parse(summary(labels=("Initial CR", "After durability", "Final CR")), cr)["blocks"]
    assert len(blocks) == 3
    assert all(block["metric"] == "cr" for block in blocks)
    assert blocks[0]["records"][0]["value"] == "0.00767"
    assert blocks[0]["records"][0]["current_source"] == "template"


@pytest.mark.parametrize("text", ["Remarks: LLCR test failed", "Group D LLCR retest", "Notes: IR test failed"])
def test_notes_and_tail_text_do_not_invent_a_measurement_stage(text):
    original = raw()
    footer = replace(original, rows=(*original.rows, (), (None, text)))
    notes = sheet("Notes", [(text,)])
    book = parse(footer, summary(), notes)
    assert book == parse(original, summary())


def test_compatible_heading_variations_do_not_invalidate_independent_facts():
    before = parse(raw(), summary())
    assert parse(raw(heading="Cable bulk Resistance"), summary()) == before


@pytest.mark.parametrize("source", [
    raw(heading="Voltage", unit="mV", A6="Current(Unit:A)", B6=10, B10="Initial CR", B14="Final CR"),
    raw(B2=None), raw(B3=-.01), raw(B5=10), raw(D10="2e999999999"),
])
def test_invalid_inputs_or_template_current_do_not_support_a_normal_result(source):
    first = parse(source)["blocks"][0]
    assert first["issues"]


def test_current_and_voltage_grid_checks_conflicting_categories_and_cached_statistics():
    rows = [[], [None, None, "Unit(mV)"], [None, None, "No.", "P1", "S7"],
            [None, None, "1#", 21.1, 19.66], [],
            [None, None, "Current(A)", "Power:", 140, "Signal:", 1],
            [None, None, "Unit(mΩ)", "Group 8"], [None, None, None, "Power Pin", "Signal Pin"],
            [None, None, "No.", "P1", "S7"],
            [None, None, "1#", .15071428571428572, 19.66],
            [None, None, "Min", .15071428571428572, 19.66],
            [None, None, "Max", .15071428571428572, 19.66],
            [None, None, "Avg", .15071428571428572, 19.66]]
    cr, = parse(sheet("CR", rows))["blocks"]
    assert not cr["issues"]
    rows[11][3] = .149
    cr, = parse(sheet("CR", rows))["blocks"]
    assert any("CR!D12" in issue for issue in cr["issues"])
    rows[11][3] = .15071428571428572
    rows[5].extend(["Power:", 140])
    cr, = parse(sheet("CR", rows))["blocks"]
    assert cr["issues"]


def test_extra_numeric_reading_beyond_sample_columns_prevents_completion():
    source = raw()
    rows = [list(row) for row in source.rows]
    rows[9] = rows[9] + [0.288]
    changed = replace(source, rows=tuple(tuple(row) for row in rows))
    first, middle, final = parse(changed, summary())["blocks"]
    assert first["issues"] and middle["issues"] and not final["issues"]


def test_incomplete_summary_without_matching_source_is_reported():
    source = summary()
    extra = replace(source, rows=(*source.rows, ("Group Z", "Final LLCR", .15, .15, .15, 0)))
    result = parse(extra, raw())
    assert any("Summary!B6" in warning for warning in result["warnings"])
    assert all(not stage["issues"] for stage in result["blocks"])


def test_missing_summary_header_and_orphan_statistics_must_not_be_silently_ignored():
    source = summary()
    malformed = replace(source, rows=(("Steps", None, "Statistics"), *source.rows[1:]))
    assert all(item["issues"] for item in parse(malformed, raw())["blocks"])
    extra = replace(source, rows=(*source.rows, (None, None, .1, .2, .15, .002)))
    assert parse(extra, raw())["warnings"]


def test_an_unlabelled_raw_point_cannot_be_cut_off_at_the_header_width():
    origin = raw()
    data = [list(row[:5]) for row in origin.rows]
    data[10].append(.1)
    initial, *_ = parse(sheet("P", data), summary())["blocks"]
    assert any("F11" in issue for issue in initial["issues"])


def test_sparse_template_capacity_preserves_blank_dimensions_for_matrix_scope_checks():
    book = parse(raw(E10=None, E11=None, D12=None, E12=None), summary())["blocks"]
    assert len(book[0]["records"]) == 2
    assert book[0]["statistics"][0]["empty_samples"] == ["2#"]
    assert book[1]["statistics"][0]["empty_points"] == ["2"]
    assert book[1]["issues"]  # one remaining sample has no initial value
    assert not book[2]["issues"]
    partial = parse(raw(E10=None), summary())["blocks"][0]
    assert len(partial["records"]) == 4 and partial["issues"]
    empty = parse(raw(D10=None, D11=None, E10=None, E11=None), summary())["blocks"][0]
    assert empty["issues"] and empty["statistics"][0]["count"] == 0


def test_macro_voltage_does_not_treat_a_delta_label_as_absolute_resistance():
    cr = raw(heading="Voltage", unit="mV", A6="Measured Current(A)", B6=10,
             B10="Initial CR", B14="Final CR")
    first, _, final = parse(summary(labels=("Initial CR", "After durability", "Final ΔR")), cr)["blocks"]
    assert not first["issues"] and first["records"][0]["current_source"] == "measured"
    assert final["issues"]


def test_current_source_with_other_named_category_and_equipment_fact():
    table = sheet("Contact Resistance", [
        ["Instrument ID", "Meter 42"], [None, None, "Unit(mV)"],
        [None, None, "No.", "PE"], [None, None, "1#", 2.02],
        [None, None, "Current(A)", "Earth:", 20],
        [None, None, "Unit(mΩ)", "Group 1"], [None, None, None, "Earth Pin"],
        [None, None, "No.", "PE"]])
    cr, = parse(table)["blocks"]
    assert not cr["issues"]
    assert cr["records"][0]["category"].casefold() == "earth"
    assert cr["records"][0]["value"] == "0.101"
    assert any("Meter 42" in value for value in cr["facts"].values())


def test_setup_grid_does_not_conceal_rows_after_a_missing_point():
    table = sheet("CR", [[]] * 19 + [
        [None, None, "S/N", None, "Voltage (mV)"], [None, None, "Apply Amp(A)", "Test Point"],
        [None, None, "at:450A", "#1", 37.78], [None, None, None, None, 38.48],
        [None, None, None, "#3", 32.03]])
    cr, = parse(table)["blocks"]
    assert any("D23" in issue for issue in cr["issues"])
    assert {r["source_cells"]["value"] for r in cr["records"]} == {"E22", "E23", "E24"}


def test_raw_grid_has_no_cross_category_or_duplicate_summary_ownership():
    origin = summary(categories=("HP", "Power"))
    result = parse(origin, raw("P"), raw("HP"))
    assert all(b["issues"] for b in result["blocks"])


def test_extreme_cached_statistics_are_blocked_not_coerced():
    s = summary()
    edited = replace(s, rows=(*s.rows[:2], (*s.rows[2], "1e999999999", .0794, .0769, .003), *s.rows[3:]))
    first, *_ = parse(edited, raw())["blocks"]
    assert any("Summary!C3" in error for error in first["issues"])


def test_measured_current_takes_precedence_over_template_but_both_sources_are_retained():
    cr = raw(heading="Voltage", unit="mV", A6="Current(Unit:A)", B6=10,
             B10="Initial CR", B14="Final CR")
    cr = replace(cr, rows=(*cr.rows[:6], ("Measured Current(A)", 5), *cr.rows[7:]))
    first, *_ = parse(summary(labels=("Initial CR", "After durability", "Final CR")), cr)["blocks"]
    reading = first["records"][0]
    assert not first["issues"] and reading["value"] == "0.01534"
    assert reading["current_a"] == "5" and reading["specified_current_a"] == "10"
    assert reading["source_cells"]["current"] == "B7"
    assert reading["source_cells"]["specified_current"] == "B6"

    changed = replace(cr, rows=(*cr.rows[:7], ("Actual Current(A)", 6), *cr.rows[8:]))
    duplicate, *_ = parse(changed)["blocks"]
    assert duplicate["issues"] and duplicate["records"][0]["value"] is None


@pytest.mark.parametrize(("label", "caption"), [
    ("Final Absolute R", "Final ΔR"), ("Final ΔR", "Final Absolute R"),
])
def test_raw_and_summary_quantities_must_not_contradict_even_when_stage_matches(label, caption):
    book = parse(summary(labels=("Initial LLCR", "∆R After durability", caption)), raw(B14=label))
    initial, middle, last = book["blocks"]
    assert not initial["issues"] and not middle["issues"]
    assert any("Summary!B5" in err for err in last["issues"])


@pytest.mark.parametrize(("local_max", "summary_max", "conflicts"), [
    ("0.9", "0.2", {"P!F10": "0.9"}),
    ("0.2", "0.900000000000013", {"Summary!D3": "0.900000000000013"}),
    ("0.900000000000012", "0.799999999999998", {"P!F10": "0.900000000000012", "Summary!D3": "0.799999999999998"}),
])
def test_each_conflicting_cache_reports_its_own_exact_value_and_recalculation(local_max, summary_max, conflicts):
    measured = "0.200000000000012"
    source = raw(B2=0, B3=0, B4=0, B5=0, D10=measured, E10=measured, D11=measured, E11=measured)
    rows = list(source.rows)
    rows[8] = (*rows[8][:5], "Max", "Min", "Avg", "Stdev")
    rows[9] = (*rows[9], local_max, measured, measured, 0)
    overview = summary()
    overview = replace(overview, rows=(*overview.rows[:2], (*overview.rows[2], measured, summary_max, measured, 0),
                                       *overview.rows[3:]))
    first, *_ = parse(overview, replace(source, rows=tuple(rows)))["blocks"]
    issues = [msg for msg in first["issues"] if "does not match the raw readings" in msg]
    assert len(issues) == len(conflicts)
    for cell, supplied in conflicts.items():
        assert any(cell in issue and supplied in issue and measured in issue for issue in issues)


@pytest.mark.parametrize(("overrides", "expected"), [
    ({"C13": "2"}, ("S!D13", "S!E13")),
    ({"D10": "invalid"}, ("S!D10", "S!D13")),
    ({"E9": None}, ("S!E9", "S!E10")),
    ({"C15": None}, ("S!C15",)),
    ({"B2": None}, ("S!B2:B4",)),
])
def test_merged_issues_identify_the_real_source_sheet_and_cell(overrides, expected):
    result = parse(summary(categories=("HP", "Signal")), raw("HP"), raw("S", **overrides))
    assert all(block["sheet_name"] == "HP" for block in result["blocks"])
    messages = "\n".join(issue for block in result["blocks"] for issue in block["issues"])
    for location in expected:
        assert location in messages


@pytest.mark.parametrize(("header", "accepted"), [
    ("Current(Unit: A): ", True), ("Measured Current(Unit: A):", True),
    ("Required Current(Unit: A):", False), ("Rated Current(Unit: A):", False),
    ("Specified Current(Unit: A):", False),
])
def test_native_position_grid_current_caption_does_not_override_current_role(header, accepted):
    source = sheet("Contact Resistance", [[], [None, None, header, 44], [],
                     [None, None, "Group 6(Unit: mV)"], [None, None, "Position", "1#"], [None, None, "P1", 7.49]])
    block, = parse(source)["blocks"]
    reading, = block["records"]
    assert reading["source_cells"]["current"] == "D2"
    if accepted:
        assert not block["issues"]
        assert reading["current_source"] == "measured" and str(reading["current_a"]) == "44"
    else:
        assert block["issues"]
        assert reading["current_source"] == "specified" and reading["current_a"] is None
