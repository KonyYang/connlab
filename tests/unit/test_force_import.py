"""Workbook boundaries for force imports. No real project file is needed."""
import pytest

from backend.domain.force_import import extract_force
from backend.domain.temperature_data import WorkbookTable


def sheet(title, *rows):
    return WorkbookTable("evidence.xlsx", (title,), title, tuple(tuple(row) for row in rows))


def test_paired_phases_keep_group_specific_curves_signs_precision_and_competing_final():
    detail = sheet("Test",
        ["Equipment: T-003"],
        [None, None, "Initial Test date: April 1", None, "Final Test date: April 7"],
        [None, "Unit: N", "Group 1"],
        [None, "S/N", "Initial", None, "Final"],
        ["Initial ID", None, "MF", "UMF", "MF", "UMF", "Final ID"],
        [73, "#1", "68.30", " -70.30", "35", "31.1", 83],
        [None, "Min", 68.3, -70.3, 35, 31.1])
    summary = sheet("Copy",
        ["Unit:N", "Group 1", None, "Group 6a"],
        ["SN", "Final", None, "Final"],
        [None, "MF", "UMF", "MF", "UMF"],
        ["#1", 76, 64, 57.2, 61.9])
    result = extract_force([detail, summary])
    assert result["sheet_names"] == {"Test", "Copy"}
    blocks = result["blocks"]
    assert [(b["group"], b["stage"]) for b in blocks] == [
        ("1", "Initial"), ("1", "Final"), ("1", "Final"), ("6a", "Final")]
    assert len(set(b["block_id"] for b in blocks)) == 4
    assert all(len(b["records"]) == 2 and b["kind"] == "mating" for b in blocks)
    assert {r["curve"] for r in blocks[0]["records"]} == {"73"}
    assert {r["curve"] for r in blocks[1]["records"]} == {"83"}
    second = blocks[0]["records"][1]
    assert second["direction"] == "unmating"
    assert (second["raw_value"], second["value"], second["unit"]) == (" -70.30", "-70.30", "N")
    assert second["source_cells"]["value"] == "D6"
    assert "Equipment: T-003" in blocks[0]["facts"].values()
    assert "Final Test date: April 7" not in blocks[0]["facts"].values()
    assert not blocks[0]["issues"]
    assert result["warnings"]


def test_merged_and_compound_samples_do_not_lose_their_colour_or_reuse_unrelated_ids():
    summary = sheet("Mating&Withdraw",
        [None, "Unit: N", None, "Group Ab"],
        [None, None, None, "Orange"],
        ["Curve", "SN", None, "Mating", "Wtihdraw"],
        ["1.20", "#1", "Orange", 107, 310],
        ["1.21", None, "Black", 82.8, 304],
        ["1.22", "#2-Orange", None, 86.5, 325],
        ["Min", None, None, 82.8, 304],
        ["LTR:", None, "DL-2025-12-345"],
        ["Test Date:", None, "2025-12-29"],
        ["Test Equipment ID:", None, "T-009"],
        ["Test Condition:", None, "50 mm/min; floating grips"],
        ["Item/Process:", None, "Group Ab / Mating & Withdraw"])
    result = extract_force([summary])
    block, = result["blocks"]
    assert block["condition"] == "50 mm/min; floating grips"
    assert block["group"] == "Ab" and not block["issues"]
    assert block["project_labels"] == ["DL-2025-12-345"]
    assert all(any(token in v for v in block["facts"].values()) for token in ("T-009", "2025-12-29"))
    assert [(r["curve"], r["sample_id"], r["colour"], r["value"]) for r in block["records"]
            if r["direction"] == "unmating"] == [
        ("1.20", "#1", "Orange", "310"), ("1.21", "#1", "Black", "304"),
        ("1.22", "#2", "Orange", "325")]
    assert block["records"][2]["source_cells"]["sample_id"] == "B4"


def test_peak_and_hold_are_scoped_separately_conditions_are_not_measurements():
    table = sheet("Contact Retention",
        [None, "Unit: N", None, "Group Ab"],
        ["Header Curve", None, None, "Retention Force"],
        ["Curve", "SN", None, "Mating"],
        [1, "#1", "Orange", 2760],
        [2, None, "Black", 2530],
        [None, "Min", None, 2530],
        ["Test Condition:", "25 mm/min; floating grips"],
        ["Item/Process:", "Group Ab / Peak retention force"],
        ["Receptacle Keep 6s with 240N"],
        ["Curve", "SN", "Part", "Hold Force (N)"],
        ["1.20", "#1", "Receptacle", "241.070"],
        ["Min", None, None, 241.07],
        ["Test Condition:", "25 mm/min; 240 N / 6 s; no floating"],
        ["Item/Process:", "Group Ab / Receptacle hold force"],
        ["Remark:", "FEnd section 1 (N)"])
    peak, hold = extract_force([table])["blocks"]
    assert (peak["kind"], hold["kind"]) == ("retention", "hold")
    assert len(peak["records"]) == 2
    assert all(r["part"] == "Header" for r in peak["records"])
    assert "240 N" not in peak["condition"]
    assert hold["group"] == "Ab"
    assert hold["condition"] == "25 mm/min; 240 N / 6 s; no floating"
    record, = hold["records"]
    assert (record["part"], record["curve"], record["value"]) == ("Receptacle", "1.20", "241.070")
    assert not record.get("duration_s") and not record.get("observation")
    assert not peak["issues"] and not hold["issues"]


@pytest.mark.parametrize("bad", [None, ">12", "1e99999999", "NaN", "12 kgf", False])
def test_bad_cells_duplicate_identity_and_adverse_notes_are_not_filtered_out(bad):
    table = sheet("Force",
        ["Unit: N", "Group 4"],
        ["SN", "MF", "UMF", "Remarks"],
        ["#1", 20, 10, "Abnormal"],
        ["#1", 21, bad, "retest passed"],
        ["Avg", 100, 100])
    block, = extract_force([table])["blocks"]
    assert len(block["records"]) == 4
    assert block["retest"]
    assert any("duplicate" in i.lower() for i in block["issues"])
    assert any("D3" in i for i in block["issues"])
    assert any("C4" in i for i in block["issues"])
    assert block["records"][-1]["missing"] and not block["records"][-1]["value"]


def test_non_force_workbook_does_not_claim_generic_headers():
    tables = [sheet("Group B LLCR", ["Units", "mΩ"], ["Sample ID", "Pin"], ["#1", 99]),
              sheet("Group A DWV", ["Item/Process: Initial DWV"], ["UNITS", "mA"],
                    ["SAMPLE ID", "Mating"], ["1", 0.12])]
    assert extract_force(tables) == {"blocks": [], "warnings": [], "sheet_names": set()}


def test_transposed_point_grid_keeps_both_parts_and_never_uses_statistics_as_a_sample():
    table = sheet("Power Contact",
        ["Group 9 / Power Contact Retention Force"],
        ["Unit: N", "Header", None, "Receptacle"],
        ["Test point", "#1", "#2", "#1", "#2"],
        ["P1", 60, 55, 80, 75],
        ["PE", 56, 49, 60, 61],
        ["Min", 49, None, 60],
        ["ID range", "1–2", "3–4", "1–2", "3–4"])
    item, = extract_force([table])["blocks"]
    assert item["kind"] == "retention" and item["group"] == "9"
    assert len(item["records"]) == 8
    assert not item["issues"]
    last = item["records"][-1]
    assert (last["position"], last["part"], last["sample_id"], last["value"]) == (
        "PE", "Receptacle", "#2", "61")
    assert last["source_cells"]["value"] == "E5"
    assert "1–2" in item["facts"].values()


def test_retention_instrument_has_parts_down_rows_and_statistics_across_columns():
    table = sheet("Contact Retention",
        ["Unit(N)"],
        ["S/N", None, "1#", "2#", "Min", "Max", "Avg", "Stdev", "Curve"],
        ["Recept", "P1L", 23.3, 24.2, 18.9, 24.2, 21.4, None, "1-4"],
        [None, "P1R", 18.9, 21.1],
        ["Header", "P1L", 67.5, 68.5, 67.5, 68.5, 68, None, "5-6"])
    result, = extract_force([table])["blocks"]
    assert len(result["records"]) == 6
    assert {r["part"] for r in result["records"]} == {"Header", "Receptacle"}
    assert result["records"][3]["position"] == "P1R"
    assert result["records"][3]["source_cells"]["part"] == "A3"
    assert not result["issues"]


def test_instrument_statistics_do_not_open_another_peak_table_or_turn_into_measurements():
    table = sheet("Contact Retention",
        ["Group Ab, 25 mm/min", None, None, None, "Unit: N", "Group Ab"],
        ["Specimen No.", "Sample ID", "Fmax (N)", None, "Curve", "SN", "Retention Force"],
        [1, "#1-Orange", 2900, None, 1, "#1-Orange", 2901],
        [None, None, None, None, "Min", None, 2901],
        ["Original statistics (n = 1)"],
        [None, "Specimen No.", "Fmax (N)"],
        ["x", 4, 2830])
    results = extract_force([table])
    assert [b["records"][0]["value"] for b in results["blocks"]] == ["2900", "2901"]
    assert all(len(b["records"]) == 1 for b in results["blocks"])
    assert results["warnings"]


def test_cable_rotation_and_offset_remain_measured_quantities_and_preserve_zero():
    tables = [
        sheet("Cable offset", ["Unit: mm", "Cable"], ["#1", 0], ["#2", 0.01],
              ["Avg", 0.005], ["Test Condition:", "200 N / 10 s"], ["Item/Process:", "Group Ab / Pull"]),
        sheet("Cable Torsion", ["Unit: ⁰", "Cable1"], ["#1", -44.91], ["#2", 0], ["Min", -44.91],
              ["Test Condition:", "Torque: 1.2 N·m"], ["Item/Process:", "Group Ab / Torsion"]),
    ]
    pull, twist = extract_force(tables)["blocks"]
    assert (pull["kind"], pull["condition"], pull["group"]) == ("pull", "200 N / 10 s", "Ab")
    assert [r["value"] for r in pull["records"]] == ["0", "0.01"]
    assert (twist["kind"], twist["condition"]) == ("torsion", "Torque: 1.2 N·m")
    assert [(r["value"], r["unit"]) for r in twist["records"]] == [("-44.91", "°"), ("0", "°")]


def test_polarisation_force_requires_explicit_curve_identity_and_excludes_mis_mating():
    table = sheet("Polarisation & Mis-mating",
        ["Polarisation", None, "Orange Header", None, "Mis-mating", "Sample"],
        [None, None, "1#", "2#", None, "1#", "2#"],
        ["Cable Recept", "1#", "Pass", None, "Result", "Pass", "Pass"],
        [None, "2#", None, "Fail", "Curve", 1, 2],
        [None, "Curve", 3, 4],
        ["Specification", None, "Max", "Max"],
        [None, None, "[N]", "[mm]"],
        ["Upper"], ["Lower"],
        [1, None, 80, 2], [2, None, 81, 3], [3, None, " 82.00", 4], [4, None, 83, 5],
        ["Maxi", None, 83, 5],
        ["Test Condition:", "100 N / 6 s; 1500 VDC"],
        ["Item/Process:", "Group Aa / Polarisation and coding"],
        ["Test Condition:", "100 N maintained 6 s"],
        ["Item/Process:", "Group Aa / Mis-mating"])
    item, = extract_force([table])["blocks"]
    assert item["kind"] == "polarisation" and item["group"] == "Aa"
    assert item["condition"] == "100 N / 6 s; 1500 VDC"
    assert [(r["curve"], r["raw_value"], r["observation"]) for r in item["records"]] == [
        ("3", " 82.00", "Pass"), ("4", "83", "Fail")]
    assert item["issues"] and all(not r.get("duration_s") for r in item["records"])
    assert all(r["quantity"] == "peak" for r in item["records"])


def test_header_only_keep_caption_does_not_create_completed_hold_or_contaminate_peak():
    table = sheet("Contact Retention", ["Unit: N", "Group Ab"], ["SN", "Header"],
                  ["#1", 2200], ["Max", 2200], ["Receptacle Keep 6s with 240N"])
    result = extract_force([table])
    item, = result["blocks"]
    assert item["kind"] == "retention" and item["requires_hold"] and not item["issues"]
    assert any("hold" in warning.lower() for warning in result["warnings"])


def test_holding_time_only_from_explicit_reading_and_trace_each_source():
    table = sheet("Hold", ["Unit: N", "Group Ab"],
                  ["SN", "Hold Force", "Duration (s)", "Observation"],
                  ["#1", 241, "6.1", "No damage"],
                  ["Avg", 241], ["Test Condition:", "240 N / 6 s"],
                  ["Requirement:", "≥240 N"])
    item, = extract_force([table])["blocks"]
    record, = item["records"]
    assert record["duration_s"] == "6.1" and record["observation"] == "No damage"
    assert record["source_cells"]["duration_s"] == "C3"
    assert item["specifications"] == {"Hold!B6": "≥240 N"}


def test_fend_variants_are_independent_choices_peak_is_never_a_third_hold():
    table = sheet("Contact Retention", ["Receptacle 240 N maintained 6 s"],
                  ["Curve", "Specimen ID", "FEnd section (N)", "FEnd section 1 (N)", "Fmax (N)"],
                  ["1.20", "1#-Rec", 239, 241, 248])
    result = extract_force([table])
    assert [b["kind"] for b in result["blocks"]] == ["hold", "hold"]
    assert [b["records"][0]["value"] for b in result["blocks"]] == ["239", "241"]
    assert result["warnings"]


def test_notes_and_cached_statistics_must_not_compromise_other_groups_or_stages():
    table = sheet("Paired",
        ["Unit:N", "Group 3", None, None, None, "Group 4"],
        ["SN", "Initial", None, "Final", None, "Final"],
        [None, "MF", "UMF", "MF", "UMF", "MF", "UMF"],
        ["#1", 72, 52, 81, 36, 69, 20],
        ["#2", 76, 53, 86, 38, 71, 21],
        ["Max", 76, 53, 86, 38, 71, 21],
        ["Avg", 74, 52.5, 83.5, 37, 70, 21.5])
    notes = sheet("Notes", ["Group 3 Final MF abnormal; retest passed"], ["Group 3 Initial DWV failed"])
    first, final, other = extract_force([table, notes])["blocks"]
    assert not first["issues"] and not first["retest"]
    assert final["retest"] and any("Notes!A1" in issue for issue in final["issues"])
    assert not other["retest"] and any("G7" in issue for issue in other["issues"])
    assert len(other["records"]) == 4


def test_signed_instrument_with_explicit_curve_links_preserves_both_sources():
    table = sheet("MF_UMF",
        ["Specification", "Max", "rMax", None, "Unit:kgf", "Group 3"],
        [None, "[kgf]", "[kgf]", None, "SN", "Initial"],
        ["Upper", None, None, "Curve", None, "MF", "UMF"],
        ["Lower", None, None, 2, "#1", 12.44, 8.8],
        [None, None, None, 1, "#2", 13.68, 9.02],
        [1, " 13.68", " -9.02", None, "Min", 12.44, 8.8],
        [2, " 12.44", " -8.80", None, "Max", 13.68, 9.02])
    block, = extract_force([table])["blocks"]
    assert not block["issues"]
    row = block["records"][1]
    assert (row["raw_value"], row["value"], row["unit"]) == (" -8.80", "-8.80", "kgf")
    assert row["source_cells"]["value"] == "C7"
    assert row["source_cells"]["summary"] == "G4"
    assert row["sample_id"] == "#1" and row["curve"] == "2"


def test_mixed_numeric_and_blank_rows_do_not_silently_reuse_samples():
    table = sheet("Force", ["Unit:N", "Group 1"], ["SN", "MF", "UMF"],
                  ["#1", 25, 15], [None, 26, 19], ["#2", 27, 21])
    item, = extract_force([table])["blocks"]
    assert len(item["records"]) == 6
    assert item["records"][2]["sample_id"] == ""
    assert any("A4" in issue for issue in item["issues"])


def test_pin_and_socket_bands_pair_both_directions_without_merging_stages():
    table = sheet("MF_UMF", ["Unit:N", "Group 2"],
                  [None, "Pin", None, "Socket"],
                  ["SN", "MF", "UMF", "MF", "UMF"],
                  ["#1", 10, 2, 15, 5])
    result, = extract_force([table])["blocks"]
    assert [(r["direction"], r["part"]) for r in result["records"]] == [
        ("mating", "Pin"), ("unmating", "Pin"), ("mating", "Socket"), ("unmating", "Socket")]
    assert not result["issues"]


def test_conflicting_colour_and_incompatible_header_units_block_confirmation():
    table = sheet("Retention", ["Unit:N", "Group A"],
                  ["SN", "Colour", "Retention Force (kgf)"],
                  ["#1-Orange", "Black", 22])
    item, = extract_force([table])["blocks"]
    assert any("colour" in issue.lower() for issue in item["issues"])
    assert any("unit" in issue.lower() for issue in item["issues"])


def test_phase_rows_and_explicit_groups_before_samples_preserve_after_treatment():
    table = sheet("Force", ["Unit:N"],
                  ["Group", "Stage", "Curve", "SN", "MF", "UMF"],
                  ["A", "Initial", 1, "#1", 21, 5],
                  ["A", "After vibration", 2, "#1", 23, 7],
                  ["B", "Final", 3, "#1", 24, 7])
    items = extract_force([table])["blocks"]
    assert [(b["group"], b["stage"]) for b in items] == [
        ("A", "Initial"), ("A", "After vibration"), ("B", "Final")]
    assert len({b["block_id"] for b in items}) == 3


def test_mis_mating_and_other_electrical_workbooks_remain_unclaimed():
    table = sheet("Mis-mating", ["Unit:N", "Group Aa"], ["SN", "Mating"], ["#1", 100])
    assert not extract_force([table])["blocks"]


def test_empty_row_between_records_flags_incomplete_coverage_before_statistics():
    table = sheet("Force", ["Unit:N"], ["SN", "MF", "UMF"],
                  ["#1", 30, 39], [], ["#3", 62, 47], ["Min", 30, 39])
    item, = extract_force([table])["blocks"]
    assert len(item["records"]) == 4
    assert item["issues"] and any("4" in issue for issue in item["issues"])


def _phases(*footer):
    return sheet("Test", ["Unit: N", "Group 6a"], ["SN", "Initial", None, "Final"],
                 [None, "MF", "UMF", "MF", "UMF"], ["#1", 25, 14, 27, 15],
                 ["Min", 25, 14, 27, 15], *footer)


@pytest.mark.parametrize("note", [
    "Group 6a Initial LLCR passed, Final MF failed", "IR/DWV passed, Final UMF failed",
    "Group 6a. Final MF failed", "Group 6a Initial MF passed, Final MF failed/retest",
    "Group 6a Initial MF passed, Final MF retest", "Final MF failed to hold 100N",
])
def test_force_findings_follow_their_own_subject_and_phase(note):
    for tables in ([_phases(), sheet("Notes", [note])], [_phases([note])]):
        first, last = extract_force(tables, compare_scopes=False)["blocks"]
        assert not first["issues"] and not first["retest"]
        assert not any("Final MF" in v for v in first["facts"].values())
        assert bool(last["issues"]) == ("failed" in note)
        assert last["retest"] == ("retest" in note)


def _polar_form(*footer):
    return sheet("Polarisation & Mis-mating", ["Polarisation", None, "Board"],
                 [None, None, "1#"], ["Cable", "1#", "Pass"], [None, "Curve", "1"],
                 ["Specification", "Max", "Max"], [None, "[N]", "[mm]"], [1, 105, 4],
                 ["Test Condition:", "100 N / 6 s; 1500 VDC"],
                 ["Item/Process:", "Group Aa / Polarisation and coding"], [], *footer)


@pytest.mark.parametrize("note", [
    "Group Aa Step 3 Polarisation DWV failed", "Group Aa Polarisation 1500VDC breakdown observed",
    "Group Aa Polarisation flashover observed", "Group Aa Polarisation: 击穿",
    "Remarks: Group Aa Polarisation failed", "Group Aa: DWV failure",
])
def test_polarisation_keeps_adverse_dielectric_evidence_after_the_process_row(note):
    for tables in ([_polar_form(), sheet("Notes", [note])], [_polar_form([note])]):
        item, = extract_force(tables)["blocks"]
        assert item["issues"]
        assert any("A11" in issue or "Notes!A1" in issue for issue in item["issues"])


@pytest.mark.parametrize("note", [
    "Group Aa Polarisation no breakdown or flashover", "Group Aa Polarisation: 未发现击穿或闪络",
    "Group Ab Polarisation: 击穿", "Group Aa Mis-mating failed", "Group Aa IR failed",
    "No damage or separation observed", "Test not skipped", "No abnormality",
])
def test_polarisation_ignores_negations_and_other_scopes(note):
    item, = extract_force([_polar_form([note]), sheet("Notes", [note])])["blocks"]
    assert not item["issues"]


@pytest.mark.parametrize("note", [
    "Damage observed", "Separation observed", "Test skipped", "Not tested", "Test not performed",
    "1/2 pcs tested", "未测", "Remarks: Damage observed", "Remarks: Not tested",
])
def test_force_damage_or_incomplete_testing_blocks_local_and_external_sources(note):
    for tables in ([_phases(), sheet("Notes", [note])], [_phases([note])]):
        items = extract_force(tables)["blocks"]
        assert all(b["issues"] for b in items)


def test_project_code_with_letter_and_digit_suffix_is_not_dropped():
    first, last = extract_force([_phases(["Source: DL-2026-08-012A1"])])["blocks"]
    assert first["project_labels"] == last["project_labels"] == ["DL-2026-08-012A1"]
