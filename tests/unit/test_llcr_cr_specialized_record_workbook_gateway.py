from __future__ import annotations

from dataclasses import replace
from zipfile import ZipFile

from openpyxl import load_workbook
import pytest

from backend.application.confirmed_matrix_llcr_cr_record_projection import (
    LlcrCrRecordProjection,
    LlcrCrRecordRow,
    LlcrCrRecordSection,
    LlcrCrRecordStage,
)
from backend.domain.llcr_record_results import (
    CrRecordReading,
    CrRecordResults,
    LlcrRecordReading,
    LlcrRecordResults,
    LlcrRecordRun,
    LlcrRecordStep,
)
from backend.infrastructure.office.llcr_cr_specialized_record_workbook_gateway import (
    LlcrCrSpecializedRecordWorkbookGateway,
)


def test_gateway_writes_macro_style_llcr_category_and_summary_formulas(tmp_path) -> None:
    output_path = tmp_path / "llcr-record.xlsx"
    gateway = LlcrCrSpecializedRecordWorkbookGateway()

    written = gateway.write(output_path=output_path, projection=_projection())

    assert written == output_path
    assert output_path.suffix == ".xlsx"
    workbook = load_workbook(output_path, data_only=False, keep_vba=False)
    assert workbook.sheetnames == ["Summary", "SIG"]
    summary = workbook["Summary"]
    assert summary["A1"].value == "Test Step"
    assert summary["C1"].value == "Statistics"
    assert [summary.cell(2, column).value for column in range(3, 7)] == [
        "Min", "Max", "Avg", "Stdev",
    ]
    assert summary["A3"].value == "Group 1"
    assert summary["B3"].value == "Initial LLCR"
    assert summary["B4"].value == "Final ∆R"
    assert summary["C3"].value == '=IF(\'SIG\'!L10="","",\'SIG\'!L10)'
    assert summary["C4"].value == '=IF(\'SIG\'!L12="","",\'SIG\'!L12)'
    assert summary.sheet_format.defaultColWidth == 8.73046875
    assert summary.column_dimensions["B"].width == 20.59765625
    sheet = workbook["SIG"]
    assert sheet["A1"].value == "unit:mΩ"
    assert sheet["B1"].value == "Resistance"
    assert [sheet.cell(row, 1).value for row in range(2, 6)] == [
        "bulk1", "bulk2", "bulk3", "Avg",
    ]
    assert [sheet.cell(row, 2).value for row in range(2, 5)] == [0.0, 0.0, 0.0]
    assert [sheet.cell(row, 2).number_format for row in range(2, 5)] == ["0.0"] * 3
    assert sheet["B5"].value == '=IF(COUNT(B2:B4)=0,"",AVERAGE(B2:B4))'
    assert [sheet.cell(row, 4).value for row in range(1, 6)] == [
        "LTR", "Tested By", "Checked by/Date", "Test Equipment ID", "Test Condition",
    ]
    assert sheet["F1"].value == "DL-2025-11-073"
    assert sheet["F5"].value == "100 mA max"
    assert [sheet.cell(9, column).value for column in range(1, 19)] == [
        "=A1", None, "S/N", "1#", None, None,
        "unit:mΩ", None, "S/N", "1#", "1#ΔR",
        "Min", "Max", "Avg", "Stdev", "Test Date", "Amb Temp(°C)", "Rel. Hum.:%",
    ]
    assert sheet["A10"].value == "Group 1"
    assert sheet["B10"].value == "Initial LLCR"
    assert sheet["C10"].value == "SIG1"
    assert sheet["C11"].value == "SIG2"
    assert sheet["B12"].value == "Final LLCR"
    assert sheet["J10"].value == '=IF(OR(D10="",$B$5=""),"",D10-$B$5)'
    assert sheet["K10"].value == '=IF(J10="","",J10)'
    assert sheet["K12"].value == '=IF(OR(J12="",J10=""),"",J12-J10)'
    assert sheet["L10"].value == '=IF(COUNT(J10:J11)=0,"",MIN(J10:J11))'
    assert sheet["O10"].value == '=IF(COUNT(J10:J11)<2,"",STDEV(J10:J11))'
    assert sheet["D10"].number_format == "0.0"
    assert sheet["J10"].number_format == "0.0"
    assert sheet["P10"].number_format == "General"
    assert sheet.sheet_format.defaultColWidth == 8.73046875
    assert sheet.column_dimensions["B"].width == 12.59765625
    assert sheet.column_dimensions["H"].width == 14.1328125
    assert sheet.column_dimensions["P"].width == 10.53125
    assert sheet.column_dimensions["Q"].width == 10.59765625


def test_gateway_suppresses_excel_text_number_warnings_for_sn_identifiers(tmp_path) -> None:
    source = _projection()
    numeric_points = (
        LlcrCrRecordRow(sample_index=1, contact_id="1", contact_label="Signal contact"),
        LlcrCrRecordRow(sample_index=1, contact_id="2", contact_label="Signal contact"),
    )
    output_path = tmp_path / "numeric-sn-record.xlsx"

    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=output_path,
        projection=replace(
            source,
            sections=(replace(source.sections[0], rows=numeric_points),),
        ),
    )

    with ZipFile(output_path) as package:
        category_xml = package.read("xl/worksheets/sheet2.xml").decode("utf-8")

    assert '<ignoredError sqref="C10:C13 I10:I13" numberStoredAsText="1"/>' in category_xml


def test_llcr_summary_uses_delta_r_for_explicit_intermediate_and_final_changes(tmp_path) -> None:
    source = _projection()
    initial, final = source.sections[0].stages
    after_pre_durability = LlcrCrRecordStage(
        "After Pe-Durability",
        "2",
        "row-2",
        "LLCR",
        "100 mA max",
        "ΔR ≤0.17mΩ",
        None,
    )
    section = replace(
        source.sections[0],
        stages=(initial, after_pre_durability, replace(final, source_step="3")),
    )
    output_path = tmp_path / "llcr-summary-delta-r-stages.xlsx"

    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=output_path,
        projection=replace(source, sections=(section,)),
    )

    workbook = load_workbook(output_path, data_only=False)
    summary = workbook["Summary"]
    assert [summary.cell(row, 2).value for row in range(3, 6)] == [
        "Initial LLCR",
        "∆R After Pe-Durability",
        "Final ∆R",
    ]
    assert summary["C3"].value == '=IF(\'SIG\'!L10="","",\'SIG\'!L10)'
    assert summary["C4"].value == '=IF(\'SIG\'!L12="","",\'SIG\'!L12)'
    assert summary["C5"].value == '=IF(\'SIG\'!L14="","",\'SIG\'!L14)'

    sheet = workbook["SIG"]
    assert sheet["B12"].value == "After Pe-Durability"
    assert sheet["K12"].value == '=IF(OR(J12="",J10=""),"",J12-J10)'
    assert sheet["L12"].value == '=IF(COUNT(K12:K13)=0,"",MIN(K12:K13))'


def test_gateway_accepts_partial_compatible_llcr_projection(tmp_path) -> None:
    output_path = tmp_path / "partial-record.xlsx"
    projection = replace(
        _projection(),
        status="partial_compatible",
        measurement_plan_revision_id="revision-3",
        measurement_plan_revision_sequence=3,
        effective_measurement_plan_status="partial_compatible",
    )

    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=output_path,
        projection=projection,
    )

    workbook = load_workbook(output_path, data_only=False)
    assert workbook.sheetnames == ["Summary", "SIG"]


def test_llcr_category_uses_maximum_group_sample_columns_and_disables_excess_cells(tmp_path) -> None:
    source = _projection()
    first = replace(source.sections[0], sample_count=2)
    second = replace(
        source.sections[0],
        confirmed_group_id="group-2",
        group_label="2",
        sample_count=1,
    )
    output_path = tmp_path / "mixed-sample-counts.xlsx"

    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=output_path,
        projection=replace(source, sections=(first, second)),
    )

    workbook = load_workbook(output_path, data_only=False)
    sheet = workbook["SIG"]
    assert [sheet.cell(9, column).value for column in range(4, 6)] == ["1#", "2#"]
    assert [sheet.cell(9, column).value for column in range(11, 15)] == [
        "1#", "2#", "1#ΔR", "2#ΔR",
    ]
    assert sheet["A14"].value == "Group 2"
    assert sheet["K14"].value == '=IF(OR(D14="",$B$5=""),"",D14-$B$5)'
    assert sheet["L14"].value is None
    assert sheet["N14"].value is None
    assert sheet["E14"].fill.fgColor.rgb.endswith("E7E6E6")
    assert sheet["O14"].value == '=IF(COUNT(K14:K15)=0,"",MIN(K14:K15))'
    summary = workbook["Summary"]
    assert summary["A5"].value == "Group 2"
    assert summary["C5"].value == '=IF(\'SIG\'!O14="","",\'SIG\'!O14)'


def test_llcr_summary_places_requirement_parameters_over_category_statistics(tmp_path) -> None:
    source = _projection()
    signal = source.sections[0]
    power = replace(
        signal,
        category_id="ppc-2",
        category_label="Power",
        record_prefix="PWR",
        rows=(
            LlcrCrRecordRow(sample_index=1, contact_id="PWR1", contact_label="Power contact"),
            LlcrCrRecordRow(sample_index=1, contact_id="PWR2", contact_label="Power contact"),
        ),
    )
    output_path = tmp_path / "multiple-categories.xlsx"

    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=output_path,
        projection=replace(
            source,
            sections=(signal, power),
            summary_parameter_labels=("Signal Contact", "Power Contact"),
        ),
    )

    workbook = load_workbook(output_path, data_only=False)
    assert workbook.sheetnames == ["Summary", "SIG", "PWR"]
    summary = workbook["Summary"]
    assert summary["C1"].value == "Signal Contact"
    assert summary["G1"].value == "Power Contact"
    assert summary["C3"].value == '=IF(\'SIG\'!L10="","",\'SIG\'!L10)'
    assert summary["G3"].value == '=IF(\'PWR\'!L10="","",\'PWR\'!L10)'


def test_llcr_summary_supports_single_measurement_groups_with_one_point(tmp_path) -> None:
    source = _projection()
    one_point_rows = (
        LlcrCrRecordRow(sample_index=1, contact_id="SIG1", contact_label="Signal contact"),
    )
    first = replace(
        source.sections[0],
        rows=one_point_rows,
        readings_per_sample=1,
        stages=(source.sections[0].stages[0],),
    )
    second = replace(
        first,
        confirmed_group_id="group-2",
        group_label="Group 2",
    )
    output_path = tmp_path / "single-measurement-groups.xlsx"

    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=output_path,
        projection=replace(source, sections=(first, second)),
    )

    workbook = load_workbook(output_path, data_only=False)
    summary = workbook["Summary"]
    assert summary["B3"].value == "Initial LLCR"
    assert summary["B4"].value == "Initial LLCR"
    assert summary["C4"].value == '=IF(\'SIG\'!L11="","",\'SIG\'!L11)'
    assert summary["C4"].fill.fgColor.rgb.endswith("FFFFC8")


def test_llcr_without_delta_r_summarizes_corrected_measurements(tmp_path) -> None:
    source = _projection()
    section = source.sections[0]
    initial, final = section.stages
    section = replace(section, stages=(initial, replace(final, requirement="After ≤ 0.35 mΩ")))
    output_path = tmp_path / "llcr-without-delta.xlsx"

    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=output_path,
        projection=replace(source, delta_r_enabled=False, sections=(section,)),
    )

    workbook = load_workbook(output_path, data_only=False)
    sheet = workbook["SIG"]
    assert [sheet.cell(9, column).value for column in range(10, 15)] == [
        "1#", "Min", "Max", "Avg", "Stdev",
    ]
    assert all("ΔR" not in str(cell.value) for row in sheet.iter_rows() for cell in row if cell.value)
    assert sheet["K10"].value == '=IF(COUNT(J10:J11)=0,"",MIN(J10:J11))'
    summary = workbook["Summary"]
    assert summary["B4"].value == "Final LLCR"
    assert summary["C3"].value == '=IF(\'SIG\'!K10="","",\'SIG\'!K10)'


def test_unresolved_required_quantity_never_selects_a_fallback_statistics_column(tmp_path) -> None:
    source = _projection()
    section = source.sections[0]
    initial, final = section.stages
    for name, requirement, enabled in [
        ("unspecified", "", True), ("mixed", "Power ≤1mΩ; Signal ≤5mΩ", True),
        ("delta-disabled", "ΔR ≤0.17mΩ", False),
    ]:
        target = tmp_path / f"{name}.xlsx"
        section = replace(section, stages=(initial, replace(final, requirement=requirement)))
        LlcrCrSpecializedRecordWorkbookGateway().write(
            output_path=target, projection=replace(source, delta_r_enabled=enabled, sections=(section,)),
        )
        workbook = load_workbook(target)
        try:
            assert workbook["SIG"]["J12"].value  # Raw recording and correction stay available.
            assert workbook["Summary"]["C3"].value
            assert not workbook["Summary"]["C4"].value
            assert not workbook["SIG"]["L12" if enabled else "K12"].value
        finally:
            workbook.close()


def test_gateway_writes_macro_style_cr_workbook_without_delta_r(tmp_path) -> None:
    output_path = tmp_path / "cr-record.xlsx"
    source = _projection()
    cr_stages = tuple(
        replace(stage, test_item="CONTACT RESISTANCE (Power)", condition="10 A max", test_current_ampere="10")
        for stage in source.sections[0].stages
    )
    cr_section = replace(source.sections[0], record_type="cr", stages=cr_stages)
    projection = replace(source, record_type="cr", delta_r_enabled=False, sections=(cr_section,))

    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=output_path, projection=projection,
    )

    workbook = load_workbook(output_path, data_only=False)
    assert workbook.sheetnames == ["Summary", "SIG"]
    summary = workbook["Summary"]
    assert summary["A1"].value == "Test Step"
    assert summary["C1"].value == "Statistics"
    assert [summary.cell(2, column).value for column in range(3, 7)] == [
        "Min", "Max", "Avg", "Stdev",
    ]
    assert summary["A3"].value == "Group 1"
    assert summary["B3"].value == "Initial CR"
    assert summary["B4"].value == "Final CR"
    assert summary["C3"].value == '=IF(\'SIG\'!K10="","",\'SIG\'!K10)'
    assert summary["C4"].value == '=IF(\'SIG\'!K12="","",\'SIG\'!K12)'
    assert summary["C3"].number_format == "0.000"
    sheet = workbook["SIG"]
    assert [sheet.cell(row, 1).value for row in range(1, 7)] == [
        "unit:mV", "bulk1", "bulk2", "bulk3", "Avg", "Current(Unit:A)",
    ]
    assert sheet["B1"].value == "Voltage"
    assert [sheet.cell(row, 2).value for row in range(2, 5)] == [0.0, 0.0, 0.0]
    assert [sheet.cell(row, 2).number_format for row in range(2, 6)] == ["0.000"] * 4
    assert sheet["B5"].value == '=IF(COUNT(B2:B4)=0,"",AVERAGE(B2:B4))'
    assert sheet["B6"].value == 10
    assert [sheet.cell(9, column).value for column in range(1, 18)] == [
        "=A1", None, "S/N", "1#", None, None,
        "unit:mΩ", None, "S/N", "1#",
        "Min", "Max", "Avg", "Stdev", "Test Date", "Amb Temp(°C)", "Rel. Hum.:%",
    ]
    assert sheet["A10"].value == "Group 1"
    assert sheet["B10"].value == "Initial CR"
    assert sheet["B12"].value == "Final CR"
    assert sheet["J10"].value == '=IF(OR(D10="",$B$6=""),"",(D10-$B$5)/$B$6)'
    assert sheet["K10"].value == '=IF(COUNT(J10:J11)=0,"",MIN(J10:J11))'
    assert sheet["N10"].value == '=IF(COUNT(J10:J11)<2,"",STDEV(J10:J11))'
    assert sheet["D10"].number_format == "0.000"
    assert sheet["J10"].number_format == "0.000"
    assert all("ΔR" not in str(cell.value) for row in sheet.iter_rows() for cell in row if cell.value)


def test_confirmed_llcr_grid_keeps_reviewed_values_and_separate_attempt_evidence(tmp_path):
    initial = _run("current-1", "pass")
    historical = replace(_run("earlier-1", "fail"), source_file='=HYPERLINK("file", "formula")')
    final = replace(_run("current-2", "fail", quantity="delta"), baseline_review_id="current-1")
    results = _results(
        LlcrRecordStep("group-1", "row-1", "1", "Group 1", "pass", current=initial, history=(historical,)),
        LlcrRecordStep("group-1", "row-2", "2", "Group 1", "fail", current=final),
        LlcrRecordStep("group-1", "row-3", "3", "Group 1", "missing_data", message="Missing specimen"),
        LlcrRecordStep("group-1", "row-4", "4", "Group 1", "not_measured"),
    )
    path = tmp_path / "confirmed.xlsx"
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=path, projection=_with_results(results))
    with path.open("rb") as stream:
        workbook = load_workbook(stream, data_only=False)
        try:
            grid = workbook["SIG"]
            assert [grid[f"D{row}"].value for row in range(10, 14)] == [0.16, 0.15, 0.34, 0.31]
            assert [grid[f"J{row}"].value for row in range(10, 14)] == [0.12, 0.11, 0.30, 0.27]
            assert [grid[f"K{row}"].value for row in range(10, 14)] == [None, None, 0.18, 0.16]
            assert grid["D14"].value is None and grid["D16"].value is None
            assert grid["J14"].data_type == "f" and grid["J16"].data_type == "f"
            evidence = workbook["LLCR Evidence"]
            assert evidence["B1"].value == results.ltr_number
            assert evidence["B2"].value == results.matrix_id
            assert evidence["B4"].value == results.fingerprint
            records = _evidence_rows(evidence)
            assert [(row["Step"].value, row["Record"].value, row["Result"].value) for row in records] == [
                ("1", "Historical", "Fail"), ("1", "Historical", "Fail"),
                ("1", "Current", "Pass"), ("1", "Current", "Pass"),
                ("2", "Current", "Fail"), ("2", "Current", "Fail"),
                ("3", None, None), ("4", None, None),
            ]
            assert records[0]["Source file"].value == historical.source_file
            assert records[0]["Source file"].data_type == "s"
            assert records[2]["Raw reading"].value == "0.00016"
            assert records[2]["Source unit"].value == "Ω"
            assert records[2]["Source cells"].value == "value: D10; bulk: B2:B4"
            assert records[2]["Criterion"].value == "≤0.25 mΩ"
            assert records[4]["Confirmed value"].value == "0.18"
            assert records[4]["Baseline review ID"].value == "current-1"
            assert records[6]["Step status"].value == "Missing data"
            assert records[7]["Step status"].value == "Not measured"
        finally:
            workbook.close()


@pytest.mark.parametrize("sample", ["Serial 123", "Group2-1#"])
def test_reviewed_llcr_with_unmatched_numbered_specimen_stays_in_evidence_only(tmp_path, sample):
    original = _run("current", "pass")
    reviewed = replace(original, readings=(original.readings[0], replace(original.readings[1], sample_id=sample)))
    results = _results(
        LlcrRecordStep("group-1", "row-1", "1", "Group 1", "pass", current=reviewed),
    )
    projection = _with_results(results)
    projection = replace(projection, sections=(replace(projection.sections[0], record_prefix="llcr evidence"),))
    path = tmp_path / "reviewed.xlsx"
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=path, projection=projection)
    workbook = load_workbook(path)
    try:
        assert workbook.sheetnames == ["Summary", "llcr evidence_2", "LLCR Evidence"]
        assert workbook["llcr evidence_2"]["D10"].value is None
        assert workbook["llcr evidence_2"]["D11"].value is None
        first, second = _evidence_rows(workbook["LLCR Evidence"])
        assert first["Numbered grid"].value == second["Numbered grid"].value == "Review sample/point slots"
        assert second["Sample"].value == sample
    finally:
        workbook.close()


def test_confirmed_cr_grid_retains_raw_voltage_and_resistance_for_current_run(tmp_path):
    history = replace(_cr_run("initial-cr", "fail"), source_file='=HYPERLINK("source", "link")')
    current = replace(_cr_run("retest-cr", "pass"), completion_id="retest-completed")
    results = CrRecordResults(
        "project-1", "cmv-1", 4, "DL-2025-11-073",
        (
            LlcrRecordStep("group-1", "row-1", "1", "Group 1", "pass", current=current, history=(history,)),
            LlcrRecordStep("group-1", "row-2", "2", "Group 1", "missing_data", "Actual current missing"),
            LlcrRecordStep("group-1", "row-3", "3", "Group 1", "review_required"),
            LlcrRecordStep("group-1", "row-4", "4", "Group 1", "not_measured"),
        ),
    )
    path = tmp_path / "confirmed-cr.xlsx"
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=path, projection=_with_cr_results(results))
    workbook = load_workbook(path, data_only=False)
    try:
        assert workbook.sheetnames == ["Summary", "SIG", "CR Evidence"]
        grid = workbook["SIG"]
        assert grid["A6"].value == "Specified Current (Unit:A)"
        assert grid["B6"].value == 2
        assert [grid[f"D{row}"].value for row in (10, 11)] == [25.0, 25.0]
        assert [grid[f"J{row}"].value for row in (10, 11)] == [7.5, 7.5]
        assert all(grid[f"J{row}"].data_type == "n" for row in (10, 11))
        assert all(grid[f"D{row}"].value is None for row in (12, 14, 16))
        assert all(grid[f"J{row}"].data_type == "f" for row in (12, 14, 16))
        evidence = workbook["CR Evidence"]
        assert evidence["B4"].value == results.fingerprint
        records = _evidence_rows(evidence)
        assert [(row["Record"].value, row["Result"].value) for row in records[:4]] == [
            ("Historical", "Fail"), ("Historical", "Fail"), ("Current", "Pass"), ("Current", "Pass"),
        ]
        assert [row["Step status"].value for row in records[4:]] == [
            "Missing data", "Review required", "Not measured",
        ]
        assert records[0]["Source file"].data_type == "s"
        assert records[2]["Execution"].value == "Retest"
        assert records[2]["Raw reading"].value == "0.025"
        assert records[2]["Source unit"].value == "V"
        assert records[2]["Specified current (A)"].value == "2"
        assert records[2]["Measured current (A)"].value == "2"
        assert records[2]["Source specified current (A)"].value == "2"
        assert records[2]["Bulk voltage (source unit)"].value == "0.01"
        assert records[2]["Calculation"].value == "(0.025 V - 0.01 V) * 1000 / 2 A"
        assert records[2]["Confirmed value"].value == "7.5"
        assert records[2]["Criterion"].value == "R <= 8 mΩ"
        assert records[2]["Source cells"].value == "value: D10; current: B7; bulk: B2:B4; specified_current: B6"
        assert records[3]["Calculation"].value == "(25 mV - 10 mV) / 2 A"
    finally:
        workbook.close()


@pytest.mark.parametrize(
    "replace_reading",
    [{"sample_id": "SN-42"}, {"actual_current_a": None}],
    ids=["unmatched-specimen", "missing-current-proof"],
)
def test_cr_confirmed_grid_does_not_infer_missing_slots_or_use_specified_current_as_actual(tmp_path, replace_reading):
    run = _cr_run("latest", "pass")
    run = replace(run, readings=(run.readings[0], replace(run.readings[1], **replace_reading)))
    results = CrRecordResults(
        "project-1", "cmv-1", 4, "DL-2025-11-073", (
            LlcrRecordStep("group-1", "row-1", "1", "Group 1", "pass", current=run),
        ),
    )
    path = tmp_path / "unmatched-cr.xlsx"
    LlcrCrSpecializedRecordWorkbookGateway().write(output_path=path, projection=_with_cr_results(results))
    workbook = load_workbook(path, data_only=False)
    try:
        assert [workbook["SIG"][f"D{row}"].value for row in (10, 11)] == [None, None]
        rows = _evidence_rows(workbook["CR Evidence"])
        assert len(rows) == 2 and all(row["Numbered grid"].value == "Review sample/point slots" for row in rows)
    finally:
        workbook.close()


def _with_cr_results(results):
    projection = _with_results(results)
    sections = tuple(
        replace(section, record_type="cr", stages=tuple(
            replace(stage, test_item="CONTACT RESISTANCE", condition="2 A", test_current_ampere="2")
            for stage in section.stages
        ))
        for section in projection.sections
    )
    return replace(projection, record_type="cr", sections=sections, delta_r_enabled=False,
                   llcr_results=None, cr_results=results)


def _cr_run(review_id, verdict):
    failed = verdict == "fail"
    raw = ("0.03", "30") if failed else ("0.025", "25")
    resistance = "10" if failed else "7.5"
    readings = tuple(
        CrRecordReading(
            sample_id="Group1-1#", category="SIG", point_id=str(index), value=resistance, unit="mΩ",
            raw_value=voltage, source_unit=unit, corrected_value=resistance, baseline_value=None,
            sheet_name="SIG", source_cells=(("value", f"D{index + 9}"), ("current", "B7"),
                                             ("bulk", "B2:B4"), ("specified_current", "B6")),
            criterion="R <= 8 mΩ", outcome=verdict, specified_current_a="2", actual_current_a="2",
            bulk_voltage=bulk, calculation=f"({voltage} {unit} - {bulk} {unit}){scale} / 2 A",
            source_specified_current_a="2",
        )
        for index, (voltage, unit, bulk, scale) in enumerate(
            zip(raw, ("V", "mV"), ("0.01", "10"), (" * 1000", ""), strict=True), 1,
        )
    )
    return replace(_run(review_id, verdict), readings=readings)


def _evidence_rows(sheet):
    rows = iter(sheet)
    headers = next(row for row in rows if row[0].value == "Group")
    return [dict(zip((cell.value for cell in headers), row, strict=True)) for row in rows]


def _with_results(results):
    projection = _projection()
    section, = projection.sections
    initial, final = (replace(stage, step_token=stage.source_step, point_ids=("SIG1", "SIG2"))
                      for stage in section.stages)
    stages = (initial, final, replace(final, confirmed_row_id="row-3", source_step="3", step_token="3"),
              replace(final, confirmed_row_id="row-4", source_step="4", step_token="4"))
    return replace(projection, sections=(replace(section, stages=stages),), llcr_results=results)


def _results(*steps):
    return LlcrRecordResults("project-1", "cmv-1", 4, "DL-2025-11-073", steps)


def _run(review_id, verdict, *, quantity="absolute"):
    delta = quantity == "delta"
    readings = []
    values = (("0.00034", "0.30", "0.18", "0.12"), ("0.00031", "0.27", "0.16", "0.11")) if delta else (
        ("0.00016", "0.12", "0.12", None), ("0.00015", "0.11", "0.11", None),
    )
    for index, (raw, corrected, observed, baseline) in enumerate(values, start=1):
        readings.append(LlcrRecordReading(
            sample_id="Group1-1#", category="SIG", point_id=str(index), value=observed, unit="mΩ",
            raw_value=raw, source_unit="Ω", corrected_value=corrected, baseline_value=baseline,
            sheet_name="SIG", source_cells=(("value", f"D{index+9}"), ("bulk", "B2:B4")),
            criterion="≤0.17 mΩ" if delta else "≤0.25 mΩ", outcome=verdict,
        ))
    return LlcrRecordRun(
        review_id=review_id, request_id="request-" + review_id, version=2, completion_id="completion" if delta else "",
        source_id="source-" + review_id, source_file=review_id + ".xlsx", source_sha256="a" * 64,
        stage="Final" if delta else "Initial", quantity=quantity, verdict=verdict,
        confirmed_by="Engineer", confirmed_at="2026-12-29T09:00:00Z", reason="Reviewed source and scope",
        readings=tuple(readings),
    )


def _projection() -> LlcrCrRecordProjection:
    section = LlcrCrRecordSection(
        record_type="llcr",
        confirmed_group_id="group-1",
        confirmed_row_id="row-1",
        step_sequence=2,
        step_suffix_note="",
        group_label="Group 1",
        source_step="2",
        sample_count=1,
        readings_per_sample=2,
        rows=(
            LlcrCrRecordRow(sample_index=1, contact_id="SIG1", contact_label="Signal contact"),
            LlcrCrRecordRow(sample_index=1, contact_id="SIG2", contact_label="Signal contact"),
        ),
        category_id="ppc-1",
        category_label="Signal",
        point_expression="1-2",
        stages=(
            LlcrCrRecordStage("Initial", "1", "row-1", "LLCR", "100 mA max", "Initial ≤0.25mΩ", None),
            LlcrCrRecordStage("Final", "2", "row-2", "LLCR", "100 mA max", "ΔR ≤0.17mΩ", None),
        ),
        record_prefix="SIG",
    )
    return LlcrCrRecordProjection(
        project_id="project-1",
        confirmed_matrix_id="cmv-1",
        confirmed_revision=4,
        status="ready",
        sections=(section,),
        diagnostics=(),
        preview_fingerprint="fingerprint",
        record_type="llcr",
        point_profile_revision_id="profile-1",
        point_profile_revision_sequence=2,
        point_profile_fingerprint="profile-fingerprint",
        delta_r_enabled=True,
        ltr_number="DL-2025-11-073",
    )
