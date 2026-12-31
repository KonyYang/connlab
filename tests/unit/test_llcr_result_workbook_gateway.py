from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from unittest.mock import Mock

import pytest

from openpyxl import load_workbook
from openpyxl.styles import PatternFill

from backend.application.confirmed_matrix_llcr_cr_record_projection import (
    LlcrCrRecordProjection,
    LlcrCrRecordDiagnostic,
    LlcrCrRecordRow,
    LlcrCrRecordSection,
    LlcrCrRecordStage,
)
from backend.infrastructure.office.llcr_cr_specialized_record_workbook_gateway import (
    LlcrCrSpecializedRecordWorkbookGateway,
)
from backend.infrastructure.office.llcr_result_workbook_gateway import (
    LlcrResultWorkbookGateway,
    LocalLlcrImportSourceStore,
)
from backend.application.llcr_result_dataset_service import (
    ConfirmLlcrImportCommand, InspectLlcrImportCommand, LlcrImportConflictError,
    LlcrImportPreviewRegistry, LlcrResultDatasetService,
)


def test_inspect_reads_original_precision_and_maps_stages_to_matrix_steps(tmp_path) -> None:
    source = tmp_path / "completed-llcr.xlsx"
    projection = _projection()
    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=source,
        projection=projection,
    )
    workbook = load_workbook(source, data_only=False)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = Decimal("0.05"), Decimal("0.05"), Decimal("0.05")
    sheet["D10"], sheet["D11"] = Decimal("0.219"), Decimal("0.248")
    sheet["D12"], sheet["D13"] = Decimal("0.220"), Decimal("0.270")
    workbook["Summary"]["B4"] = "Final ∆R"
    workbook["Summary"]["C3"] = Decimal("0.169")
    workbook["Summary"]["D3"] = Decimal("0.198")
    workbook["Summary"]["E3"] = Decimal("0.1835")
    workbook["Summary"]["F3"] = Decimal("0.0205060966544099")
    workbook["Summary"]["C3"].fill = PatternFill("solid", fgColor="FFFACD")
    for column, value in zip("CDEF", ("0.001", "0.022", "0.0115", "0.0148492424049175"), strict=True):
        workbook["Summary"][f"{column}4"] = Decimal(value)
    workbook.save(source)

    inspection = LlcrResultWorkbookGateway().inspect(
        source_path=source,
        projection=projection,
    )

    assert inspection.parser_profile_version == "connlab-llcr-macro-v3"
    assert inspection.detected_sheets == ("Summary", "SIG")
    assert inspection.diagnostics == ()
    initial, final = inspection.entries
    assert (initial.group_label, initial.matrix_step_sequence, initial.stage) == (
        "1",
        2,
        "initial",
    )
    assert [value.value for value in initial.measurements] == [
        Decimal("0.169"),
        Decimal("0.198"),
    ]
    assert [value.raw_value for value in initial.measurements] == [
        Decimal("0.219"),
        Decimal("0.248"),
    ]
    assert [value.raw_source_cell for value in initial.measurements] == ["D10", "D11"]
    assert initial.summary_max == Decimal("0.198")
    assert initial.provisional_outcome == "pass"
    assert final.matrix_step_sequence == 4
    assert [value.value for value in final.measurements] == [
        Decimal("0.001"),
        Decimal("0.022"),
    ]
    assert final.summary_max == Decimal("0.022")
    assert final.provisional_outcome == "pass"
    assert final.source_range == "SIG!K12:K13"
    assert [row.stage_label for row in inspection.summary_rows] == [
        "Initial LLCR",
        "Final ∆R",
    ]
    assert inspection.summary_rows[0].group_label == "1"
    assert inspection.summary_rows[0].summary_min == Decimal("0.169")
    assert inspection.summary_rows[0].summary_max == Decimal("0.198")
    assert inspection.summary_rows[0].summary_average == Decimal("0.1835")
    assert abs(inspection.summary_rows[0].summary_stdev - Decimal("0.0205060966544099")) < Decimal("1e-14")
    assert inspection.summary_rows[0].fill_color == "FFFACD"
    assert inspection.summary_rows[0].source_row == 3
    assert inspection.summary_rows[1].summary_max == Decimal("0.022")


@pytest.mark.parametrize("label,code", [
    ("Final LLCR", "summary_quantity_unresolved"),
    ("Final ΔR", "summary_statistics_conflict"),
])
def test_new_import_blocks_incompatible_stored_statistics_without_rewriting_workbook(tmp_path, label, code):
    source = tmp_path / "old-summary.xlsx"
    projection = _projection()
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=source, projection=projection)
    workbook = load_workbook(source)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    sheet["D10"], sheet["D11"], sheet["D12"], sheet["D13"] = 0.219, 0.248, 0.220, 0.270
    workbook["Summary"]["B4"] = label
    for column, value in zip("CDEF", ("0.170", "0.220", "0.195", "0.035355"), strict=True):
        workbook["Summary"][f"{column}4"] = Decimal(value)
    workbook.save(source)
    workbook.close()
    original = source.read_bytes()
    inspection = LlcrResultWorkbookGateway().inspect(source_path=source, projection=projection)
    assert original == source.read_bytes()
    assert not inspection.entries
    assert any(d.code == code and d.severity == "blocked" for d in inspection.diagnostics)


def test_mixed_point_category_statistics_are_not_silently_combined_into_one_appendix(tmp_path):
    source = tmp_path / "two-categories.xlsx"
    projection = _projection()
    signal = projection.sections[0]
    power = replace(signal, category_id="p", category_label="Power", record_prefix="PWR")
    projection = replace(projection, sections=(signal, power))
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=source, projection=projection)
    workbook = load_workbook(source)
    for name in ("SIG", "PWR"):
        sheet = workbook[name]
        sheet["D10"], sheet["D11"], sheet["D12"], sheet["D13"] = 0.219, 0.248, 0.220, 0.270
    workbook.save(source)
    workbook.close()
    inspection = LlcrResultWorkbookGateway().inspect(source_path=source, projection=projection)
    assert not inspection.entries
    assert any(d.code == "multiple_summary_categories" for d in inspection.diagnostics)


@pytest.mark.parametrize("label,allowed", [("Final LLCR", False), ("Final R", False),
                                          ("Final ∆R", True), ("Final delta R", True)])
def test_summary_without_cache_never_substitutes_delta_for_absolute_resistance(tmp_path, label, allowed) -> None:
    source = tmp_path / "completed.xlsx"
    projection = _projection()
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=source, projection=projection)
    workbook = load_workbook(source)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    sheet["D10"], sheet["D11"], sheet["D12"], sheet["D13"] = 0.219, 0.248, 0.220, 0.270
    workbook["Summary"]["B4"] = label
    workbook.save(source)
    workbook.close()
    original = source.read_bytes()
    inspection = LlcrResultWorkbookGateway().inspect(source_path=source, projection=projection)
    assert source.read_bytes() == original
    if allowed:
        assert inspection.diagnostics == ()
        assert inspection.summary_rows[1].summary_max == Decimal("0.022")
        assert inspection.summary_rows[1].stage_label == label
    else:
        assert not inspection.entries
        assert any(d.code == "summary_quantity_unresolved" and d.severity == "blocked"
                   for d in inspection.diagnostics)


@pytest.mark.parametrize("delta_columns", [True, False])
@pytest.mark.parametrize("follow", ["After ≤ 0.35mΩ", "R ≤ 0.35mΩ", "≤ 0.35mΩ"])
def test_follow_up_absolute_resistance_controls_excel_and_dataset(tmp_path, follow, delta_columns):
    source = tmp_path / "absolute.xlsx"
    requirement = f"Initial ≤ 0.20mΩ; {follow}"
    projection = replace(
        _projection(initial_requirement=requirement, final_requirement=requirement),
        delta_r_enabled=delta_columns,
    )
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=source, projection=projection)
    workbook = load_workbook(source)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    sheet["D10"], sheet["D11"], sheet["D12"], sheet["D13"] = 0.23, 0.24, 0.45, 0.36
    workbook.save(source)
    workbook.close()
    original = source.read_bytes()
    inspection = LlcrResultWorkbookGateway().inspect(source_path=source, projection=projection)
    assert inspection.diagnostics == ()
    assert source.read_bytes() == original
    assert workbook["Summary"]["B4"].value == "Final LLCR"
    assert "MAX(J12:J13)" in sheet["M12" if delta_columns else "L12"].value
    initial, final = inspection.entries
    assert initial.provisional_outcome == "pass"
    assert final.requirement == follow
    assert final.stage != "delta"
    assert final.source_range == "SIG!J12:J13"
    assert final.summary_max == inspection.summary_rows[1].summary_max == Decimal("0.40")
    assert final.provisional_outcome == "fail"


def test_mixed_stages_calculate_change_from_initial_only_and_respect_explicit_labels(tmp_path):
    source = tmp_path / "mixed.xlsx"
    projection = _projection()
    section = projection.sections[0]
    initial, final = section.stages
    middle = replace(final, source_step="3", label="After shock", requirement="After ≤ 0.35mΩ")
    final = replace(final, label="Final", description_is_override=True, requirement="ΔR ≤ 0.17mΩ")
    projection = replace(projection, sections=(replace(section, stages=(initial, middle, final)),))
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=source, projection=projection)
    workbook = load_workbook(source)
    sheet = workbook["SIG"]
    # The raw readings include the same 0.05 mΩ cable contribution at all three stages.
    sheet["D10"], sheet["D11"], sheet["D12"], sheet["D13"] = 0.23, 0.24, 0.39, 0.40
    sheet["D14"], sheet["D15"] = 0.45, 0.21
    workbook.save(source)
    incomplete = LlcrResultWorkbookGateway().inspect(source_path=source, projection=projection)
    assert [issue.code for issue in incomplete.diagnostics] == ["bulk_resistance_missing"]
    assert not incomplete.entries

    sheet["B2"], sheet["B3"], sheet["B4"] = 0.04, 0.05, 0.06
    workbook.save(source)
    workbook.close()
    inspection = LlcrResultWorkbookGateway().inspect(source_path=source, projection=projection)
    assert inspection.diagnostics == ()
    assert sheet["B14"].value == "Final"
    assert [s.summary_max for s in inspection.summary_rows] == [
        Decimal("0.19"), Decimal("0.35"), Decimal("0.22")
    ]
    assert inspection.entries[-1].stage == "delta"
    assert inspection.entries[-1].summary_min == Decimal("-0.03")
    assert inspection.entries[-1].provisional_outcome == "fail"


@pytest.mark.parametrize("case,code", [
    ("delta-disabled", "stage_not_supported"),
    ("inconsistent-column", "measurement_columns_conflict"),
    ("mislabeled", "summary_quantity_unresolved"),
    ("initial-only", "requirement_not_interpretable"),
    ("no-baseline", "initial_measurement_missing"),
    ("megohm", "requirement_not_interpretable"),
])
def test_conflicting_or_missing_step_basis_blocks_import(tmp_path, case, code):
    source = tmp_path / "conflict.xlsx"
    projection = _projection()
    if case == "no-baseline":
        projection = _projection(initial_requirement="ΔR ≤0.20mΩ")
    elif case == "megohm":
        projection = _projection(final_requirement="After ≤0.35 MΩ")
    elif case == "initial-only":
        projection = _projection(final_requirement="Initial ≤0.20mΩ")
    if case == "delta-disabled":
        projection = replace(projection, delta_r_enabled=False)
    if case == "mislabeled":
        section = projection.sections[0]
        initial, final = section.stages
        final = replace(final, label="Final ΔR", description_is_override=True, requirement="After ≤0.35mΩ")
        projection = replace(projection, sections=(replace(section, stages=(initial, final)),))
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=source, projection=projection)
    workbook = load_workbook(source)
    sheet = workbook["SIG"]
    if case == "mislabeled":
        assert sheet["B12"].value == "Final ΔR"  # Retain the conflicting manual wording for review.
        assert workbook["Summary"]["C4"].value is None
    if case == "inconsistent-column":
        sheet["K9"] = "1#"
    sheet["D10"], sheet["D11"], sheet["D12"], sheet["D13"] = 0.18, 0.19, 0.40, 0.20
    workbook.save(source)
    workbook.close()
    inspection = LlcrResultWorkbookGateway().inspect(source_path=source, projection=projection)
    assert not inspection.entries
    assert any(d.code == code and d.severity == "blocked" for d in inspection.diagnostics)


@pytest.mark.parametrize("cell,raw,code", [
    ("A9", "unit:Ω", "measurement_columns_conflict"),
    ("G9", "unit:MΩ", "measurement_columns_conflict"),
    ("D10", 0.01, "negative_corrected_resistance"),
    ("D12", 0.01, "negative_corrected_resistance"),
    ("A9", "unit:mΩ", ""),
    ("B1", "Cable bulk Resistance", ""),
    ("B1", "  CABLE   BULK   resistance  ", ""),
])
def test_confirmed_record_units_and_corrected_resistances_must_be_valid(tmp_path, cell, raw, code):
    source = tmp_path / "readings.xlsx"
    projection = _projection()
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=source, projection=projection)
    book = load_workbook(source)
    sheet = book["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    sheet["D10"], sheet["D11"], sheet["D12"], sheet["D13"] = 0.23, 0.23, 0.20, 0.20
    sheet[cell] = raw
    book.save(source)
    book.close()
    result = LlcrResultWorkbookGateway().inspect(source_path=source, projection=projection)
    if code:
        assert not result.entries
        assert any(d.code == code and d.severity == "blocked" for d in result.diagnostics)
    else:
        assert result.entries[1].summary_max == Decimal("-0.03")


def test_final_only_matrix_stage_retains_absolute_quantity_and_final_label(tmp_path) -> None:
    source = tmp_path / "final-only.xlsx"
    projection = _projection()
    section = projection.sections[0]
    final = replace(section.stages[0], label="Final", requirement="≤0.25mΩ")
    projection = replace(projection, sections=(replace(section, stages=(final,)),))
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=source, projection=projection)
    workbook = load_workbook(source)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    sheet["D10"], sheet["D11"] = 0.219, 0.248
    workbook.save(source)
    workbook.close()
    inspection = LlcrResultWorkbookGateway().inspect(source_path=source, projection=projection)
    assert inspection.diagnostics == ()
    assert inspection.entries[0].stage == "initial"  # Legacy absolute-value tag, not chronology.
    assert inspection.entries[0].stage_label == "Final LLCR"
    assert inspection.entries[0].summary_max == Decimal("0.198")
    assert inspection.summary_rows[0].stage_label == "Final LLCR"
    assert inspection.summary_rows[0].summary_max == Decimal("0.198")


def test_inspect_returns_blocking_diagnostic_for_a_corrupt_xlsx(tmp_path) -> None:
    source = tmp_path / "corrupt-llcr.xlsx"
    source.write_bytes(b"not-an-openxml-workbook")

    inspection = LlcrResultWorkbookGateway().inspect(
        source_path=source,
        projection=_projection(),
    )

    assert inspection.entries == ()
    assert any(
        item.code == "unsupported_workbook_structure"
        and item.severity == "blocked"
        for item in inspection.diagnostics
    )


def test_inspect_blocks_duplicate_matrix_mapping_before_reading_results(tmp_path) -> None:
    source = tmp_path / "duplicate-mapping-llcr.xlsx"
    projection = _projection()
    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=source,
        projection=projection,
    )

    inspection = LlcrResultWorkbookGateway().inspect(
        source_path=source,
        projection=replace(
            projection,
            sections=(projection.sections[0], projection.sections[0]),
        ),
    )

    assert inspection.entries == ()
    assert any(item.code == "duplicate_mapping" for item in inspection.diagnostics)


def test_inspect_blocks_confirmation_when_required_measurement_is_missing(tmp_path) -> None:
    source = tmp_path / "incomplete-llcr.xlsx"
    projection = _projection()
    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=source,
        projection=projection,
    )
    workbook = load_workbook(source, data_only=False)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    sheet["D10"], sheet["D11"] = 0.219, 0.248
    sheet["D12"] = 0.220
    workbook.save(source)

    inspection = LlcrResultWorkbookGateway().inspect(
        source_path=source,
        projection=projection,
    )

    assert inspection.entries == ()
    assert any(item.code == "required_measurement_missing" for item in inspection.diagnostics)
    assert any(item.severity == "blocked" for item in inspection.diagnostics)


def test_partial_readings_identify_every_missing_sample_and_preserve_later_values(tmp_path) -> None:
    source = tmp_path / "partial.xlsx"
    projection = _projection()
    section = replace(projection.sections[0], sample_count=2)
    projection = replace(projection, sections=(section,))
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=source, projection=projection)
    workbook = load_workbook(source)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    sheet["D10"], sheet["E10"] = None, 2.01
    sheet["D11"], sheet["E11"] = 1.11, 2.11
    sheet["D12"], sheet["E12"] = 1.21, "?"
    sheet["D13"], sheet["E13"] = 1.31, 0
    workbook.save(source)
    workbook.close()
    original = source.read_bytes()

    repository = Mock()
    service = LlcrResultDatasetService(
        preview_service=Mock(preview=Mock(return_value=projection)),
        workbook_gateway=LlcrResultWorkbookGateway(),
        source_store=LocalLlcrImportSourceStore(tmp_path / "staged"),
        preview_registry=LlcrImportPreviewRegistry(),
        repository=repository,
        clock=lambda: "2026-01-01T00:00:00Z",
    )
    inspection = service.inspect(InspectLlcrImportCommand("P1", source.name, original, "Tester"))
    assert not inspection.can_confirm
    with pytest.raises(LlcrImportConflictError, match="blockers"):
        service.confirm(ConfirmLlcrImportCommand("P1", inspection.preview_id, "Tester", ()))
    repository.create_dataset.assert_not_called()
    assert source.read_bytes() == original
    messages = [item.message for item in inspection.diagnostics if item.severity == "blocked"]
    for cell, stage, sample in [("D10", "Initial LLCR", 1), ("E12", "Final LLCR", 2)]:
        assert any(all(token in message for token in
                       (f"SIG!{cell}", stage, f"sample {sample}", "SIG1", "Group 1"))
                   for message in messages), messages
    observations = {r.measurement.raw_source_cell: r for r in inspection.partial_readings}
    assert len(observations) == 8
    assert observations["D10"].measurement.raw_value is None
    assert observations["E12"].measurement.raw_value is None
    assert observations["D10"].raw_status == "missing"
    assert observations["E12"].raw_status == "invalid"
    assert observations["D12"].raw_status == "present"
    assert observations["D12"].measurement.raw_value == Decimal("1.21")
    assert observations["D12"].measurement.value is None
    last = observations["E13"]
    assert last.raw_status == "invalid"
    assert any(d.code == "negative_corrected_resistance" for d in inspection.diagnostics)
    assert (last.group_label, last.stage_label, last.step_token, last.stage) == (
        "1", "Final LLCR", "4", "delta",
    )
    assert (last.measurement.sample_index, last.measurement.position,
            last.measurement.raw_value, last.measurement.value) == (2, "SIG2", 0, Decimal("-2.11"))


@pytest.mark.parametrize("initial_points", [("SIG1", "SIG2"), ("SIG2",)])
def test_stage_specific_points_distinguish_unused_cells_from_missing_baselines(tmp_path, initial_points):
    source = tmp_path / "stage-points.xlsx"
    projection = _projection()
    section = projection.sections[0]
    initial, final = section.stages
    stages = (replace(initial, point_ids=initial_points), replace(final, point_ids=("SIG1",)))
    projection = replace(projection, sections=(replace(section, stages=stages),))
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=source, projection=projection)
    workbook = load_workbook(source)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    if "SIG1" in initial_points:
        sheet["D10"] = 2.01
    sheet["D11"], sheet["D12"] = 3.1, 2.11
    workbook.save(source)
    workbook.close()

    inspection = LlcrResultWorkbookGateway().inspect(source_path=source, projection=projection)
    if "SIG1" in initial_points:
        assert not inspection.diagnostics
        assert [m.value for m in inspection.entries[1].measurements] == [Decimal("0.10")]
    else:
        assert not inspection.entries
        assert [d.code for d in inspection.diagnostics] == ["initial_measurement_missing"]
        assert "SIG!D12" in inspection.diagnostics[0].message
        assert all(r.measurement.raw_value is not None for r in inspection.partial_readings)


@pytest.mark.parametrize(("sheet_name", "cell", "code"), [
    ("SIG", "B12", "stage_mapping_conflict"),
    ("SIG", "C13", "point_mapping_conflict"),
    ("Summary", "B4", "summary_mapping_conflict"),
])
@pytest.mark.parametrize("blank_first", [False, True])
def test_late_layout_conflict_returns_diagnostics_only(tmp_path, sheet_name, cell, code, blank_first):
    source = tmp_path / "misaligned.xlsx"
    projection = _projection()
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=source, projection=projection)
    workbook = load_workbook(source)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    sheet["D10"], sheet["D11"], sheet["D12"], sheet["D13"] = 2.1, 2.2, 2.3, 2.4
    if blank_first:
        sheet["D10"] = None
    workbook[sheet_name][cell] = "unexpected"
    workbook.save(source)
    workbook.close()

    inspection = LlcrResultWorkbookGateway().inspect(source_path=source, projection=projection)
    assert any(item.code == code and item.severity == "blocked" for item in inspection.diagnostics)
    assert not inspection.entries
    assert not inspection.partial_readings


def test_inspect_selects_initial_and_delta_clauses_from_combined_requirement(tmp_path) -> None:
    source = tmp_path / "combined-requirement-llcr.xlsx"
    projection = _projection(
        initial_requirement="Initial ≤ 0.25 mΩ; ΔR ≤ 0.17 mΩ",
        final_requirement="Initial ≤ 0.25 mΩ; ΔR ≤ 0.17 mΩ",
    )
    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=source,
        projection=projection,
    )
    workbook = load_workbook(source, data_only=False)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    sheet["D10"], sheet["D11"] = 0.219, 0.248
    sheet["D12"], sheet["D13"] = 0.220, 0.270
    workbook.save(source)

    inspection = LlcrResultWorkbookGateway().inspect(
        source_path=source,
        projection=projection,
    )

    assert inspection.diagnostics == ()
    initial, final = inspection.entries
    assert initial.requirement == "Initial ≤ 0.25 mΩ"
    assert initial.requirement_limit == Decimal("0.25")
    assert final.requirement == "ΔR ≤ 0.17 mΩ"
    assert final.requirement_limit == Decimal("0.17")


@pytest.mark.parametrize("requirement,label", [
    ("After ≤ 0.35mΩ", "Initial"), ("Final ≤ 0.35mΩ", "Initial"), ("R ≤ 0.35mΩ", "After ageing"),
])
def test_follow_up_cannot_supply_initial_reference_for_later_delta(tmp_path, requirement, label):
    source = tmp_path / "no-baseline.xlsx"
    projection = _projection(initial_requirement=requirement)
    section = projection.sections[0]
    first, final = section.stages
    first = replace(first, label=label, description_is_override=label != "Initial")
    projection = replace(projection, sections=(replace(section, stages=(first, final)),))
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=source, projection=projection)
    workbook = load_workbook(source)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    sheet["D10"], sheet["D11"], sheet["D12"], sheet["D13"] = 0.219, 0.248, 0.220, 0.270
    workbook.save(source)
    workbook.close()

    inspection = LlcrResultWorkbookGateway().inspect(source_path=source, projection=projection)
    assert not inspection.entries
    assert any(d.code == "initial_measurement_missing" for d in inspection.diagnostics)
    assert sheet["L10"].value and workbook["Summary"]["C3"].value
    assert not sheet["K12"].value and not sheet["L12"].value
    assert not workbook["Summary"]["C4"].value


def test_inspect_blocks_delta_stage_without_delta_requirement(tmp_path) -> None:
    source = tmp_path / "missing-delta-requirement-llcr.xlsx"
    projection = _projection(
        initial_requirement="Initial ≤0.25mΩ",
        final_requirement="Initial ≤0.25mΩ",
    )
    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=source,
        projection=projection,
    )
    workbook = load_workbook(source, data_only=False)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    sheet["D10"], sheet["D11"] = 0.219, 0.248
    sheet["D12"], sheet["D13"] = 0.220, 0.270
    workbook.save(source)

    inspection = LlcrResultWorkbookGateway().inspect(
        source_path=source,
        projection=projection,
    )

    assert inspection.entries == ()
    assert any(
        item.code == "requirement_not_interpretable"
        and item.group_label == "1"
        and item.step_token == "4"
        for item in inspection.diagnostics
    )


def test_inspect_supports_strict_less_than_and_converts_micro_ohms(tmp_path) -> None:
    source = tmp_path / "strict-comparator-llcr.xlsx"
    projection = _projection(
        initial_requirement="Initial < 250 µΩ",
        final_requirement="ΔR < 170 µΩ",
    )
    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=source,
        projection=projection,
    )
    workbook = load_workbook(source, data_only=False)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    sheet["D10"], sheet["D11"] = 0.219, 0.248
    sheet["D12"], sheet["D13"] = 0.220, 0.270
    workbook.save(source)

    inspection = LlcrResultWorkbookGateway().inspect(
        source_path=source,
        projection=projection,
    )

    assert inspection.diagnostics == ()
    initial, final = inspection.entries
    assert initial.requirement_comparator == "<"
    assert initial.requirement_limit == Decimal("0.250")
    assert initial.provisional_outcome == "pass"
    assert final.requirement_comparator == "<"
    assert final.requirement_limit == Decimal("0.170")
    assert final.provisional_outcome == "pass"


def test_inspect_surfaces_partial_projection_omissions_as_blockers(tmp_path) -> None:
    source = tmp_path / "partial-compatible-llcr.xlsx"
    projection = replace(
        _projection(),
        status="partial_compatible",
        diagnostics=(
            LlcrCrRecordDiagnostic(
                code="measurement_plan_omission",
                severity="review_required",
                message="One LLCR target is omitted from the effective measurement plan.",
            ),
        ),
        omission_diagnostics=("One LLCR target is omitted.",),
    )
    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=source,
        projection=projection,
    )
    workbook = load_workbook(source, data_only=False)
    sheet = workbook["SIG"]
    sheet["B2"], sheet["B3"], sheet["B4"] = 0.05, 0.05, 0.05
    sheet["D10"], sheet["D11"] = 0.219, 0.248
    sheet["D12"], sheet["D13"] = 0.220, 0.270
    workbook.save(source)

    inspection = LlcrResultWorkbookGateway().inspect(
        source_path=source,
        projection=projection,
    )

    assert len(inspection.entries) == 2
    assert any(
        item.code == "measurement_plan_omission"
        and item.severity == "blocked"
        for item in inspection.diagnostics
    )


def _projection(
    *,
    initial_requirement: str = "Initial ≤0.25mΩ",
    final_requirement: str = "ΔR ≤0.17mΩ",
) -> LlcrCrRecordProjection:
    stages = (
        LlcrCrRecordStage(
            label="Initial",
            source_step="2",
            confirmed_row_id="row-llcr",
            test_item="LLCR",
            condition="100 mA max",
            requirement=initial_requirement,
            test_current_ampere="0.1",
        ),
        LlcrCrRecordStage(
            label="Final",
            source_step="4",
            confirmed_row_id="row-llcr",
            test_item="LLCR",
            condition="100 mA max",
            requirement=final_requirement,
            test_current_ampere="0.1",
        ),
    )
    rows = (
        LlcrCrRecordRow(1, "SIG1", "Signal contact"),
        LlcrCrRecordRow(1, "SIG2", "Signal contact"),
    )
    section = LlcrCrRecordSection(
        record_type="llcr",
        confirmed_group_id="group-1",
        confirmed_row_id="row-llcr",
        step_sequence=2,
        step_suffix_note="",
        group_label="1",
        source_step="2, 4",
        sample_count=1,
        readings_per_sample=2,
        rows=rows,
        category_id="category-sig",
        category_label="Signal contact",
        point_expression="SIG1-SIG2",
        stages=stages,
        record_prefix="SIG",
    )
    return LlcrCrRecordProjection(
        project_id="P1",
        confirmed_matrix_id="matrix-1",
        confirmed_revision=3,
        status="ready",
        sections=(section,),
        diagnostics=(),
        preview_fingerprint="projection-hash",
        ltr_number="DL-001",
        record_type="llcr",
        delta_r_enabled=True,
    )
