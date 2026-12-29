from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook

from backend.application.confirmed_matrix_llcr_cr_record_projection import (
    LlcrCrRecordProjection,
    LlcrCrRecordRow,
    LlcrCrRecordSection,
    LlcrCrRecordStage,
)
from backend.domain.resistance_import import extract_resistance
from backend.domain.temperature_data import WorkbookTable
from backend.infrastructure.files.public_submit_material_reader import read_material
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
    assert [sheet.cell(row, 2).value for row in range(2, 5)] == [None, None, None]
    assert [sheet.cell(row, 2).number_format for row in range(2, 5)] == ["0.0"] * 3
    assert sheet["B5"].value == '=IF(COUNT(B2:B4)<3,"",AVERAGE(B2:B4))'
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
    assert sheet["D10"].value is None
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
    assert [sheet.cell(row, 1).value for row in range(1, 6)] == [
        "unit:mV", "bulk1", "bulk2", "bulk3", "Avg",
    ]
    assert sheet["B1"].value == "Voltage"
    assert [sheet.cell(row, 2).value for row in range(2, 5)] == [None, None, None]
    assert [sheet.cell(row, 2).number_format for row in range(2, 6)] == ["0.000"] * 4
    assert sheet["B5"].value == '=IF(COUNT(B2:B4)<3,"",AVERAGE(B2:B4))'
    assert sheet["R10"].value == sheet["R12"].value == 10
    assert sheet["S10"].value is None and sheet["S12"].value is None
    assert [sheet.cell(9, column).value for column in range(1, 18)] == [
        "=A1", None, "S/N", "1#", None, None,
        "unit:mΩ", None, "S/N", "1#",
        "Min", "Max", "Avg", "Stdev", "Test Date", "Amb Temp(°C)", "Rel. Hum.:%",
    ]
    assert sheet["A10"].value == "Group 1"
    assert sheet["B10"].value == "Initial CR"
    assert sheet["B12"].value == "Final CR"
    assert sheet["J10"].value == '=IF(OR(D10="",$B$5="",NOT(ISNUMBER($S$10)),$S$10<=0),"",(D10-$B$5)/$S$10)'
    assert sheet["K10"].value == '=IF(COUNT(J10:J11)=0,"",MIN(J10:J11))'
    assert sheet["N10"].value == '=IF(COUNT(J10:J11)<2,"",STDEV(J10:J11))'
    assert sheet["D10"].value is None
    assert sheet["D10"].number_format == "0.000"
    assert sheet["J10"].number_format == "0.000"
    assert all("ΔR" not in str(cell.value) for row in sheet.iter_rows() for cell in row if cell.value)


def test_cr_uses_matrix_current_for_each_category_and_leaves_actual_current_empty(tmp_path):
    source = _projection()
    signal = replace(source.sections[0], record_type="cr", category_label="Signal", category_id="sig")
    stages = tuple(replace(stage, condition="Power 10 A; Signal 2 A") for stage in signal.stages)
    signal = replace(signal, stages=stages[:1])
    power = replace(signal, category_label="Power", category_id="pwr", record_prefix="PWR")
    target = tmp_path / "cr-record.xlsx"
    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=target,
        projection=replace(source, sections=(signal, power), record_type="cr", delta_r_enabled=False),
    )

    workbook = load_workbook(target)
    try:
        assert workbook.sheetnames == ["Summary", "SIG", "PWR"]
        assert workbook["SIG"]["B6"].value == 2
        assert workbook["PWR"]["B6"].value == 10
        for sheet in (workbook["SIG"], workbook["PWR"]):
            assert sheet["B7"].value is None
            assert sheet["D10"].value is None
        assert workbook["SIG"]["A7"].value == "Measured Current (A)"
    finally:
        workbook.close()
    assert _submit_role(target) == "CR Test Record"


def test_generated_workbook_roundtrips_each_cr_stage_with_its_own_scope_and_current(tmp_path):
    source = _projection()
    initial, final = source.sections[0].stages
    first = replace(initial, test_item="CR", condition="Signal 2 A", requirement="≤ 1 mΩ", point_ids=("SIG1",))
    last = replace(final, test_item="CR", condition="Power 5 A", requirement="≤ 1 mΩ", point_ids=("PWR1",))
    signal = replace(source.sections[0], record_type="cr", stages=(first, replace(last, point_ids=())),
                     rows=(source.sections[0].rows[0],))
    power = replace(signal, category_id="power", category_label="Power", record_prefix="PWR",
                    stages=(replace(first, point_ids=()), last),
                    rows=(LlcrCrRecordRow(sample_index=1, contact_id="PWR1", contact_label="Power"),))
    target = tmp_path / "cr-record.xlsx"
    LlcrCrSpecializedRecordWorkbookGateway().write(
        output_path=target,
        projection=replace(source, sections=(signal, power), record_type="cr", delta_r_enabled=False),
    )

    with target.open("rb") as stream:
        workbook = load_workbook(stream)
    for name, row, current, drop in (("SIG", 10, 2, 1.2), ("PWR", 11, 5, 2.7)):
        sheet = workbook[name]
        columns = {cell.value: cell.column for cell in sheet[9] if cell.value}
        for bulk_row in (2, 3, 4):
            sheet.cell(bulk_row, 2, 0.2)
        sheet.cell(row, 4, drop)
        if name == "PWR":
            assert sheet.cell(10, 4).value is None
        assert sheet.cell(row, columns["Stage Test Condition"]).value.endswith(f"{current} A")
        assert sheet.cell(row, columns["Stage Specified Current (A)"]).value == current
        input_cell = sheet.cell(row, columns["Stage Measured Current (A)"])
        assert input_cell.value is None
        input_cell.value = current
    workbook.save(target)
    workbook.close()

    parsed_workbook = load_workbook(target, data_only=True)
    try:
        tables = [WorkbookTable(target.name, (sheet.title,), sheet.title, tuple(sheet.values))
                  for sheet in parsed_workbook]
    finally:
        parsed_workbook.close()
    result = extract_resistance(tables)
    assert not result["warnings"]
    blocks = result["blocks"]
    assert [block["categories"] for block in blocks] == [["Signal"], ["Power"]]
    assert all(not block["issues"] for block in blocks)
    for block, condition, current in zip(blocks, ("Signal 2 A", "Power 5 A"), ("2", "5"), strict=True):
        assert list(block["conditions"].values()) == [condition]
        recorded = [record for record in block["records"] if record["raw_value"]]
        assert len(recorded) == 1
        assert recorded[0]["current_a"] == current and recorded[0]["value"] == "0.5"
        assert recorded[0]["source_cells"]["current"] != recorded[0]["source_cells"]["specified_current"]
    assert _submit_role(target) == "CR Test Record"


def _submit_role(path):
    digest = sha256(path.read_bytes()).hexdigest()
    return read_material(path, Path("Test results") / path.name, digest, "DL-2025-11-073")[0]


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
