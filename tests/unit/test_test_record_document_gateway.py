from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document

from backend.application.confirmed_matrix_test_record_document_generation_service import (
    TestRecordHeaderMetadata,
)
from backend.application.test_record_fee_dataset_preview_service import (
    TestRecordGroupDataset as RecordGroup,
    TestRecordStepDataset as RecordStep,
)
from backend.infrastructure.office.test_record_document_gateway import TestRecordDocumentGateway


def test_test_record_gateway_generates_docx(tmp_path: Path) -> None:
    template = tmp_path / "template.docx"
    Document().save(template)
    output = tmp_path / "generated.docx"

    step = RecordStep(
        sequence=1,
        test_item="LLCR",
        condition_summary="After conditioning",
        method_summary="Measure",
        reference_standard="EIA-364-23",
        judgement_criteria="20 mOhm max",
        duration_hint="1 day(s)",
        source_section="5.4",
        source_table_index=21,
        source_row_index=5,
        warnings=(),
    )
    group = RecordGroup(
        group_key="group_1",
        group_label="Group 1",
        source_table_index=21,
        steps=(step,),
        warnings=(),
    )

    result = TestRecordDocumentGateway().generate(
        template_path=template,
        output_path=output,
        source_document_name="spec.docx",
        groups=(group,),
        warnings=("missing duration",),
    )

    assert output.exists()
    assert result.status == "generated"


def test_unreadable_word_template_names_source_and_preserves_destination(tmp_path: Path) -> None:
    template = tmp_path / "FDQF-E-036 Test Record.docx"
    template.write_bytes(b"damaged Word document")
    output = tmp_path / "previous.docx"
    output.write_bytes(b"previous output")

    with pytest.raises(ValueError, match="Test Record template") as error:
        TestRecordDocumentGateway().generate(
            template_path=template, output_path=output, source_document_name="request.docx",
            groups=(), warnings=(),
        )

    assert str(template) in str(error.value)
    assert output.read_bytes() == b"previous output"


def test_test_record_gateway_rejects_non_docx_template(tmp_path: Path) -> None:
    template = tmp_path / "template.txt"
    template.write_text("x", encoding="utf-8")

    with pytest.raises(ValueError, match="Only .docx"):
        TestRecordDocumentGateway().generate(
            template_path=template,
            output_path=tmp_path / "out.docx",
            source_document_name="spec.docx",
            groups=(),
            warnings=(),
        )


def test_gateway_generates_confirmed_matrix_test_record_docx(tmp_path: Path) -> None:
    template = _build_confirmed_matrix_template(tmp_path / "template.docx")
    output = tmp_path / "confirmed-record.docx"
    group = _ConfirmedGroup()

    result = TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=template,
        output_path=output,
        project_id="P1",
        project_no="DL-001",
        product_description="Connector",
        applicable_specification="GS-12-1507",
        confirmed_matrix_id="cmv-1",
        groups=(group,),
        header_metadata=TestRecordHeaderMetadata(),
    )

    assert result == output
    document = Document(output)
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert (
        "Group Number 组别编号: 1 ;   "
        "Sample Quantity & Number 样品数量及编号: 5 sets (Group1-1#~5#)"
    ) in text
    assert len(document.tables) == 2
    step_table = document.tables[0]
    assert step_table.rows[1].cells[0].text == "1"
    assert step_table.rows[1].cells[1].text == "Visual"
    assert step_table.rows[1].cells[2].text == "EIA-364-18"
    assert step_table.rows[1].cells[3].text == "10x"
    assert step_table.rows[1].cells[8].text == ""
    assert step_table.rows[1].cells[4].text == ""
    assert step_table.rows[1].cells[7].text == ""
    equipment_table = document.tables[1]
    assert equipment_table.rows[1].cells[0].text == "EQUIPMENT USED 使用的设备:"


def test_gateway_renders_explicit_step_description_and_non_numeric_requirement(tmp_path: Path):
    from backend.application.confirmed_matrix_test_record_preview_service import ConfirmedMatrixTestRecordPreviewStep

    output = tmp_path / "record.docx"
    step = ConfirmedMatrixTestRecordPreviewStep(
        sequence=1, raw_token="1", test_item="LLCR", section="", method="", condition="",
        requirement="Check this specific stage", description="Specific stage description",
        requirement_is_override=True,
    )
    TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=_build_confirmed_matrix_template(tmp_path / "template.docx"),
        output_path=output, project_id="P1", project_no="DL-1", product_description="Connector",
        applicable_specification="SPEC", confirmed_matrix_id="v1",
        groups=(_ConfirmedGroup(steps=(step,)),), header_metadata=TestRecordHeaderMetadata(),
    )
    cells = Document(output).tables[0].rows[1].cells
    assert cells[1].text == "Specific stage description"
    assert cells[8].text == "Check this specific stage"


def test_gateway_matches_llcr_evidence_by_group_row_and_complete_step(tmp_path: Path) -> None:
    from dataclasses import replace

    from backend.application.confirmed_matrix_test_record_preview_service import ConfirmedMatrixTestRecordPreviewStep
    from backend.domain.llcr_record_results import (
        LlcrRecordReading, LlcrRecordResults, LlcrRecordRun, LlcrRecordStep,
    )

    step = ConfirmedMatrixTestRecordPreviewStep(
        sequence=2, raw_token="02", suffix_note="a", test_item="LLCR", section="", method="",
        condition="", requirement="20 m\u03a9 Max", requirement_is_override=True,
        confirmed_group_id="g1", confirmed_row_id="llcr1",
    )
    second = replace(step, suffix_note="b")
    third = replace(step, sequence=3, raw_token="3", suffix_note=None)
    visual = replace(step, sequence=4, raw_token="4", suffix_note=None, test_item="Visual",
                     confirmed_row_id="visual1", requirement="No damage")
    same_token_in_other_group = replace(step, confirmed_group_id="g2", confirmed_row_id="llcr2")
    current_reading = LlcrRecordReading(
        "Group1-3#", "SIG", "SIG7", "11.125", "m\u03a9", "0.011125", "\u03a9",
        "11.125", None, "LLCR source", (("value", "K12"), ("pair", "C12")),
        "<= 20 m\u03a9", "pass",
    )
    current = LlcrRecordRun(
        "raw2:block7", "receipt2", 2, "completion2", "raw2", "retest.xlsx", "2" * 64,
        "LLCR", "absolute", "pass", "Engineer", "2026-12-29T08:00:00Z",
        "Repeat after fixture check", (current_reading,),
    )
    historical = replace(
        current, review_id="raw1:block7", request_id="receipt1", version=1, completion_id="",
        source_id="raw1", source_file="initial.xlsx", source_sha256="1" * 64, stage="Initial LLCR", verdict="fail",
        readings=(replace(current_reading, value="23.875", raw_value="23.875",
                          source_unit="m\u03a9", outcome="fail"),),
    )
    projection = LlcrRecordResults(
        "P1", "cmv-1", 3, "DL-2026-05-003",
        (
            LlcrRecordStep("g1", "llcr1", "2a", "Group 1", "pass", current=current, history=(historical,)),
            LlcrRecordStep("g1", "llcr1", "2b", "Group 1", "missing_data"),
            LlcrRecordStep("g1", "llcr1", "3", "Group 1", "not_measured"),
            LlcrRecordStep("g2", "llcr2", "2a", "Group 2", "review_required"),
        ),
    )
    output = tmp_path / "confirmed.docx"
    TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=_build_confirmed_matrix_template(tmp_path / "template.docx"),
        output_path=output, project_id="P1", project_no="DL-2026-05-003",
        product_description="Connector", applicable_specification="", confirmed_matrix_id="cmv-1",
        groups=(_ConfirmedGroup(steps=(step, second, third, visual)),
                _ConfirmedGroup(group_key="g2", group_label="Group 2", steps=(same_token_in_other_group,))),
        header_metadata=TestRecordHeaderMetadata(), llcr_results=projection,
    )

    document = Document(output)
    first_group = document.tables[0]
    assert first_group.cell(1, 8).text == "20 m\u03a9 Max\nLLCR: Pass. See LLCR evidence."
    assert "Missing data" in first_group.cell(2, 8).text
    assert "Not measured" in first_group.cell(3, 8).text
    assert first_group.cell(4, 8).text == "No damage"
    assert "Review required" in document.tables[2].cell(1, 8).text
    text = "\n".join(p.text for p in document.paragraphs)
    for value in (projection.fingerprint, "Matrix revision 3", "DL-2026-05-003", "Current Retest",
                  "Historical Review", "Initial LLCR", "Engineer", "completion2", "initial.xlsx", "retest.xlsx"):
        assert value in text
    for table, reading in zip(document.tables[4:], (current_reading, historical.readings[0]), strict=True):
        assert [cell.text for cell in table.rows[1].cells[:2]] == ["Group1-3#", "SIG / SIG7"]
        assert reading.value in table.cell(1, 2).text
        assert reading.criterion == table.cell(1, 3).text
        assert reading.outcome.title() == table.cell(1, 4).text
        assert "LLCR source\nvalue: K12" in table.cell(1, 5).text



def test_gateway_preserves_reviewed_cr_inputs_and_history_alongside_llcr(tmp_path: Path) -> None:
    from dataclasses import replace

    from backend.application.confirmed_matrix_test_record_preview_service import ConfirmedMatrixTestRecordPreviewStep
    from backend.domain.llcr_record_results import (
        CrRecordReading, CrRecordResults, LlcrRecordResults, LlcrRecordRun, LlcrRecordStep,
    )

    cr_step = ConfirmedMatrixTestRecordPreviewStep(
        sequence=2, raw_token="02", suffix_note="a", test_item="Contact Resistance", section="", method="",
        condition="10 A", requirement="2 mOhm Max", requirement_is_override=True,
        confirmed_group_id="g1", confirmed_row_id="cr1",
    )
    llcr_step = replace(cr_step, sequence=3, suffix_note=None, test_item="LLCR", confirmed_row_id="llcr1")
    other_cr = replace(cr_step, confirmed_group_id="g2", confirmed_row_id="cr2")
    reading = CrRecordReading(
        "A1", "SIGNAL", "SIG7", "1.2", "m\u03a9", "12.5", "mV", "12", None,
        "Group 1 readings", (("value", "D10"), ("current", "B6"), ("bulk", "B2:B4"), ("specified_current", "B7")),
        "R <= 2 m\u03a9", "pass", specified_current_a="10", actual_current_a="10", bulk_voltage="0.5",
        calculation="(12.5 mV - 0.5 mV) / 10 A = 1.2 m\u03a9", source_specified_current_a="10",
    )
    current = LlcrRecordRun(
        "current:block", "request-2", 2, "retest-2", "source-2", "retest.xlsx", "2" * 64, "CR Retest",
        "absolute", "pass", "Engineer", "2026-12-29T08:00:00Z", "Reviewed scope", (reading,),
    )
    initial = replace(
        current, review_id="initial:block", request_id="request-1", version=1, completion_id="",
        source_id="source-1", source_file="initial.xlsx", source_sha256="1" * 64, stage="Initial CR", verdict="fail",
        readings=(replace(reading, value="2.1", raw_value="21.5", corrected_value="21", outcome="fail",
                          calculation="(21.5 mV - 0.5 mV) / 10 A = 2.1 m\u03a9"),),
    )
    cr = CrRecordResults(
        "P1", "cmv-1", 3, "DL-2026-05-003",
        (LlcrRecordStep("g1", "cr1", "2a", "Group 1", "pass", current=current, history=(initial,)),
         LlcrRecordStep("g2", "cr2", "2a", "Group 2", "missing_data")),
    )
    llcr = LlcrRecordResults(
        "P1", "cmv-1", 3, "DL-2026-05-003", (LlcrRecordStep("g1", "llcr1", "3", "Group 1", "review_required"),),
    )
    target = tmp_path / "contact-record.docx"
    TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=_build_confirmed_matrix_template(tmp_path / "template.docx"),
        output_path=target, project_id="P1", project_no=cr.ltr_number, product_description="Connector",
        applicable_specification="", confirmed_matrix_id="cmv-1",
        groups=(_ConfirmedGroup(steps=(llcr_step, cr_step)),
                _ConfirmedGroup(group_key="g2", group_label="Group 2", steps=(other_cr,))),
        header_metadata=TestRecordHeaderMetadata(), llcr_results=llcr, cr_results=cr,
    )

    document = Document(target)
    assert document.tables[0].cell(1, 8).text == "2 mOhm Max\nCR: Pass. See CR evidence."
    assert "LLCR: Review required." in document.tables[0].cell(2, 8).text
    assert "CR: Missing data." in document.tables[2].cell(1, 8).text
    paragraphs = "\n".join(paragraph.text for paragraph in document.paragraphs)
    for line in (f"LLCR evidence fingerprint {llcr.fingerprint}", f"CR evidence fingerprint {cr.fingerprint}",
                 "Current Retest", "Historical Review", "Initial CR", "initial.xlsx", "retest.xlsx", "retest-2"):
        assert line in paragraphs
    for table, run in zip(document.tables[4:], (current, initial), strict=True):
        row = run.readings[0]
        assert table.cell(0, 2).text == "Measurement and calculation"
        assert table.cell(1, 2).text.splitlines() == [
            f"Resistance {row.value} m\u03a9", f"Voltage drop {row.raw_value} mV", "Specified current 10 A",
            "Source specified current 10 A", "Measured current 10 A", "Bulk correction 0.5 mV",
            f"Calculation {row.calculation}",
        ]
        assert table.cell(1, 3).text == row.criterion
        assert table.cell(1, 4).text == row.outcome.title()
        assert table.cell(1, 5).text == (
            "Group 1 readings\nvalue: D10\ncurrent: B6\nbulk: B2:B4\nspecified_current: B7"
        )


def test_gateway_repeats_template_group_blocks_for_multiple_groups(tmp_path: Path) -> None:
    template = _build_confirmed_matrix_template(tmp_path / "template.docx")
    output = tmp_path / "confirmed-record.docx"
    group1 = _ConfirmedGroup()
    group2 = _ConfirmedGroup(group_key="g2", group_label="Group 2", sample_quantity_expression="7")

    TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=template,
        output_path=output,
        project_id="P1",
        project_no="DL-001",
        product_description="Connector",
        applicable_specification="GS-12-1507",
        confirmed_matrix_id="cmv-1",
        groups=(group1, group2),
        header_metadata=TestRecordHeaderMetadata(),
    )

    document = Document(output)
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert (
        "Group Number 组别编号: 1 ;   "
        "Sample Quantity & Number 样品数量及编号: 5 sets (Group1-1#~5#)"
    ) in text
    assert (
        "Group Number 组别编号: 2 ;   "
        "Sample Quantity & Number 样品数量及编号: 7 sets (Group2-1#~7#)"
    ) in text
    assert text.count("EQUIPMENT USED 使用的设备:") == 2
    assert document.element.xml.count('w:type="page"') >= 1
    assert len(document.tables) == 4
    assert document.tables[1].rows[1].cells[0].text == "EQUIPMENT USED 使用的设备:"
    assert document.tables[3].rows[1].cells[0].text == "EQUIPMENT USED 使用的设备:"


def test_gateway_preserves_real_group_labels_starting_with_g(tmp_path: Path) -> None:
    template = _build_confirmed_matrix_template(tmp_path / "template.docx")
    output = tmp_path / "confirmed-record.docx"
    group = _ConfirmedGroup(
        group_key="group_10",
        group_label="Ga",
        sample_quantity_expression="3+3",
    )

    TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=template,
        output_path=output,
        project_id="P1",
        project_no="DL-001",
        product_description="Connector",
        applicable_specification="GS-12-1507",
        confirmed_matrix_id="cmv-1",
        groups=(group,),
        header_metadata=TestRecordHeaderMetadata(),
    )

    text = "\n".join(paragraph.text for paragraph in Document(output).paragraphs)
    assert (
        "Group Number 组别编号: Ga ;   "
        "Sample Quantity & Number 样品数量及编号: 3+3 (GroupGa-1#~3#)"
    ) in text


def test_gateway_keeps_numeric_g_prefix_compatibility(tmp_path: Path) -> None:
    template = _build_confirmed_matrix_template(tmp_path / "template.docx")
    output = tmp_path / "confirmed-record.docx"
    group = _ConfirmedGroup(
        group_key="g1",
        group_label="G1",
        sample_quantity_expression="3",
    )

    TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=template,
        output_path=output,
        project_id="P1",
        project_no="DL-001",
        product_description="Connector",
        applicable_specification="GS-12-1507",
        confirmed_matrix_id="cmv-1",
        groups=(group,),
        header_metadata=TestRecordHeaderMetadata(),
    )

    text = "\n".join(paragraph.text for paragraph in Document(output).paragraphs)
    assert (
        "Group Number 组别编号: 1 ;   "
        "Sample Quantity & Number 样品数量及编号: 3 sets (Group1-1#~3#)"
    ) in text


def test_gateway_orders_group_steps_by_step_token(tmp_path: Path) -> None:
    template = _build_confirmed_matrix_template(tmp_path / "template.docx")
    output = tmp_path / "confirmed-record.docx"
    group = _ConfirmedGroup(
        steps=(
            _ConfirmedStep(sequence=9, raw_token="9", test_item="Examination"),
            _ConfirmedStep(sequence=2, raw_token="2", test_item="LLCR"),
            _ConfirmedStep(sequence=4, raw_token="4(b)", test_item="High temp"),
        )
    )

    TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=template,
        output_path=output,
        project_id="P1",
        project_no="DL-001",
        product_description="Connector",
        applicable_specification="GS-12-1507",
        confirmed_matrix_id="cmv-1",
        groups=(group,),
        header_metadata=TestRecordHeaderMetadata(),
    )

    step_table = Document(output).tables[0]
    assert [row.cells[0].text for row in step_table.rows[1:]] == ["2", "4", "9"]
    assert [row.cells[1].text for row in step_table.rows[1:]] == [
        "LLCR",
        "High temp",
        "Examination",
    ]


def test_gateway_writes_step_level_requirement_values_into_remark_column(tmp_path: Path) -> None:
    template = _build_confirmed_matrix_template(tmp_path / "template.docx")
    output = tmp_path / "confirmed-record.docx"
    group = _ConfirmedGroup(
        steps=(
            _ConfirmedStep(sequence=2, raw_token="2", test_item="LLCR"),
            _ConfirmedStep(sequence=5, raw_token="5", test_item="LLCR"),
        )
    )
    group.steps[0].requirement = "≤ 0.25 mΩ"
    group.steps[1].requirement = "ΔR ≤ 0.17 mΩ"

    TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=template,
        output_path=output,
        project_id="P1",
        project_no="DL-001",
        product_description="Connector",
        applicable_specification="GS-12-1507",
        confirmed_matrix_id="cmv-1",
        groups=(group,),
        header_metadata=TestRecordHeaderMetadata(),
    )

    step_table = Document(output).tables[0]
    assert step_table.rows[1].cells[8].text == "≤ 0.25 mΩ"
    assert step_table.rows[2].cells[8].text == "ΔR ≤ 0.17 mΩ"


def test_gateway_remark_only_keeps_numeric_requirement_content(tmp_path: Path) -> None:
    template = _build_confirmed_matrix_template(tmp_path / "template.docx")
    output = tmp_path / "confirmed-record.docx"
    group = _ConfirmedGroup(
        steps=(
            _ConfirmedStep(sequence=1, raw_token="1", test_item="Visual"),
            _ConfirmedStep(sequence=2, raw_token="2", test_item="LLCR"),
        )
    )
    group.steps[0].requirement = "No detrimental condition"
    group.steps[1].requirement = "Initial ≤ 25mΩ"

    TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=template,
        output_path=output,
        project_id="P1",
        project_no="DL-001",
        product_description="Connector",
        applicable_specification="GS-12-1507",
        confirmed_matrix_id="cmv-1",
        groups=(group,),
        header_metadata=TestRecordHeaderMetadata(),
    )

    step_table = Document(output).tables[0]
    assert step_table.rows[1].cells[8].text == ""
    assert step_table.rows[2].cells[8].text == "Initial ≤ 25mΩ"


def test_gateway_remark_drops_plain_numeric_reference_without_threshold(tmp_path: Path) -> None:
    template = _build_confirmed_matrix_template(tmp_path / "template.docx")
    output = tmp_path / "confirmed-record.docx"
    group = _ConfirmedGroup(
        steps=(
            _ConfirmedStep(sequence=1, raw_token="1", test_item="Reference"),
        )
    )
    group.steps[0].requirement = "See section 5.4 for details"

    TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=template,
        output_path=output,
        project_id="P1",
        project_no="DL-001",
        product_description="Connector",
        applicable_specification="GS-12-1507",
        confirmed_matrix_id="cmv-1",
        groups=(group,),
        header_metadata=TestRecordHeaderMetadata(),
    )

    step_table = Document(output).tables[0]
    assert step_table.rows[1].cells[8].text == ""


class _ConfirmedStep:
    def __init__(
        self,
        *,
        sequence: int = 1,
        raw_token: str = "1",
        test_item: str = "Visual",
    ) -> None:
        self.sequence = sequence
        self.raw_token = raw_token
        self.test_item = test_item
        self.section = "6.1"
        self.method = "EIA-364-18"
        self.condition = "10x"
        self.requirement = "No damage"


class _ConfirmedGroup:
    def __init__(
        self,
        *,
        group_key: str = "g1",
        group_label: str = "Group 1",
        sample_quantity_expression: str = "5",
        steps: tuple[_ConfirmedStep, ...] | None = None,
    ) -> None:
        self.group_key = group_key
        self.group_label = group_label
        self.sample_quantity_expression = sample_quantity_expression
        self.steps = steps or (_ConfirmedStep(),)
        self.step_count = len(self.steps)


def _build_confirmed_matrix_template(path: Path) -> Path:
    document = Document()
    paragraph = document.add_paragraph("Group Number 组别编号: ")
    paragraph.add_run("#")
    paragraph.add_run(" ;   Sample Quantity & Number 样品数量及编号: ")
    paragraph.add_run("#")
    step_table = document.add_table(rows=2, cols=9)
    step_table.rows[0].cells[0].text = "Step"
    step_table.rows[1].cells[0].text = "placeholder"
    document.add_paragraph("EQUIPMENT USED 使用的设备:")
    equipment_table = document.add_table(rows=2, cols=7)
    equipment_table.rows[0].cells[0].text = "Equipment ID No."
    equipment_table.rows[1].cells[0].text = "EQUIPMENT USED 使用的设备:"
    document.save(path)
    return path


def test_gateway_fills_test_record_header_metadata(tmp_path: Path) -> None:
    template = _build_template_with_header(tmp_path / "template.docx")
    output = tmp_path / "record.docx"

    TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=template,
        output_path=output,
        project_id="P1",
        project_no="DL-001",
        product_description="legacy",
        applicable_specification="legacy",
        confirmed_matrix_id="cmv-1",
        groups=(_ConfirmedGroup(),),
        header_metadata=TestRecordHeaderMetadata(
            lab_test_request_number="DL-2026-05-003",
            product_description="Coolpower HDF 3.40mm pin",
            applicable_specification="GS-12-1507",
        ),
    )

    document = Document(output)
    header_tables = document.sections[0].header.tables
    assert "Lab Test Request Number" in header_tables[0].cell(0, 2).text
    assert "DL-2026-05-003" in header_tables[0].cell(0, 2).text
    assert header_tables[1].cell(0, 1).text == "Coolpower HDF 3.40mm pin"
    assert header_tables[1].cell(0, 3).text == "GS-12-1507"
    assert header_tables[1].cell(0, 5).text == ""


def test_gateway_fills_default_first_even_and_linked_header_variants(
    tmp_path: Path,
) -> None:
    template = _build_template_with_header_variants(tmp_path / "template-variants.docx")
    output = tmp_path / "record-variants.docx"

    TestRecordDocumentGateway().generate_from_confirmed_matrix(
        template_path=template,
        output_path=output,
        project_id="P1",
        project_no="DL-001",
        product_description="legacy",
        applicable_specification="legacy",
        confirmed_matrix_id="cmv-1",
        groups=(_ConfirmedGroup(),),
        header_metadata=TestRecordHeaderMetadata(
            lab_test_request_number="DL-2026-05-003",
            product_description="Coolpower HDF 3.40mm pin",
            applicable_specification="GS-12-1507",
        ),
    )

    document = Document(output)
    first = document.sections[0]
    linked = document.sections[1]
    for header in (first.header, first.first_page_header, first.even_page_header):
        assert "DL-2026-05-003" in header.tables[0].cell(0, 2).text
        assert header.tables[1].cell(0, 1).text == "Coolpower HDF 3.40mm pin"
        assert header.tables[1].cell(0, 3).text == "GS-12-1507"
    assert linked.header.is_linked_to_previous is True
    assert "DL-2026-05-003" in linked.header.tables[0].cell(0, 2).text


def _build_template_with_header(path: Path) -> Path:
    section_width = 7 * 914400
    document = Document()
    header = document.sections[0].header
    table0 = header.add_table(rows=1, cols=3, width=section_width)
    table0.cell(0, 2).text = "Lab Test Request Number:\n实验室测试项目编号："
    table1 = header.add_table(rows=1, cols=6, width=section_width)
    table1.cell(0, 0).text = "Product Description\n产品描述"
    table1.cell(0, 2).text = "Applicable Specification\n适用的规范"
    table1.cell(0, 4).text = "Estimated Completion Date\n预计完成日期"
    document.add_paragraph("Group Number 组别编号: ")
    step_table = document.add_table(rows=1, cols=9)
    step_table.rows[0].cells[0].text = "Step"
    document.add_paragraph("EQUIPMENT USED 使用的设备:")
    equipment_table = document.add_table(rows=1, cols=7)
    equipment_table.rows[0].cells[0].text = "Equipment ID No."
    document.save(path)
    return path


def _build_template_with_header_variants(path: Path) -> Path:
    from docx.enum.section import WD_SECTION

    document = Document()
    document.settings.odd_and_even_pages_header_footer = True
    first = document.sections[0]
    first.different_first_page_header_footer = True
    for header in (first.header, first.first_page_header, first.even_page_header):
        _add_header_metadata_tables(header, first.page_width - first.left_margin - first.right_margin)
    document.add_paragraph("Group Number 组别编号: ")
    step_table = document.add_table(rows=1, cols=9)
    step_table.rows[0].cells[0].text = "Step"
    document.add_paragraph("EQUIPMENT USED 使用的设备:")
    equipment_table = document.add_table(rows=1, cols=7)
    equipment_table.rows[0].cells[0].text = "Equipment ID No."
    linked = document.add_section(WD_SECTION.NEW_PAGE)
    linked.header.is_linked_to_previous = True
    linked.first_page_header.is_linked_to_previous = True
    linked.even_page_header.is_linked_to_previous = True
    document.save(path)
    return path


def _add_header_metadata_tables(header, width) -> None:
    table0 = header.add_table(rows=1, cols=3, width=width)
    table0.cell(0, 2).text = "Lab Test Request Number:\n实验室测试项目编号："
    table1 = header.add_table(rows=1, cols=6, width=width)
    table1.cell(0, 0).text = "Product Description\n产品描述"
    table1.cell(0, 2).text = "Applicable Specification\n适用的规范"
    table1.cell(0, 4).text = "Estimated Completion Date\n预计完成日期"
