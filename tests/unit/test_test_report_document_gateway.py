from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import shutil
from statistics import mean, stdev
from time import sleep
from zipfile import ZipFile

from docx import Document
from docx.enum.section import WD_SECTION
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
import pytest

from backend.application.confirmed_matrix_test_record_preview_service import (
    ConfirmedMatrixTestRecordPreviewGroup,
    ConfirmedMatrixTestRecordPreviewStep,
)
from backend.application.test_report_draft_service import TestReportDraftData
from backend.application.equipment_report_update_service import EquipmentListReportRow
from backend.application.project_basic_information_service import (
    ProjectBasicInformationSampleRow,
)
from backend.domain.result_dataset_models import (
    LlcrDatasetPayload,
    LlcrMeasurement,
    LlcrResultEntry,
    LlcrSummaryRow,
    ResultDatasetRevision,
    ResultDatasetSourceIdentity,
)
from backend.infrastructure.office.test_report_document_gateway import (
    TestReportDocumentGateway,
)
from backend.infrastructure.office.office_protected_document_gateway import (
    WordPackageProtectionState,
)


def test_generates_e3707_draft_without_mutating_approved_template(tmp_path: Path) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    template_hash = sha256(template.read_bytes()).hexdigest()
    output = tmp_path / "draft.docx"
    output.touch()

    written = TestReportDocumentGateway().generate(
        template_path=template,
        output_path=output,
        report=_report(),
    )

    assert written == output
    assert sha256(template.read_bytes()).hexdigest() == template_hash
    document = Document(output)
    paragraphs = [paragraph.text for paragraph in document.paragraphs]
    assert any(
        "qualification testing conducted on Coolpower HDF" in text
        and "GS-12-2113 Rev.7" in text
        for text in paragraphs
    )
    assert any("DRAFT" in text and "testing and review" in text for text in paragraphs)
    assert any("May 20, 2026" in text for text in paragraphs)
    assert all("[PRODUCT NAME]" not in text for text in paragraphs)

    headers = [
        text_node.text or ""
        for section in document.sections
        for header in (section.header, section.first_page_header)
        for text_node in header._element.xpath(".//w:t")
    ]
    assert any("DL-2026-05-011" in text for text in headers)
    assert all("WW-XXXX-YY-ZZZ" not in text for text in headers)
    assert document.sections[0].first_page_header.tables[0].cell(1, 0).text == "mp.cao@example.test"
    assert any("Even Yang" in text for text in headers)
    assert any("Coolpower HDF qualification testing" in text for text in headers)
    assert any("05/Dec/2025 to 03/Mar/2026" in text for text in headers)
    assert all("TBD" not in text for text in headers)

    sample = document.tables[0]
    assert len(sample.rows) == 3
    assert [cell.text for cell in sample.rows[1].cells] == [
        "Pin",
        "PN-PIN",
        "202510",
        "C1100",
        "Ag",
        "No",
        "NA",
    ]
    assert [cell.text for cell in sample.rows[2].cells] == [
        "Socket",
        "PN-SOCKET",
        "202511",
        "C19010",
        "Au",
        "Yes",
        "LCP",
    ]

    description = document.tables[1]
    assert [cell.text for cell in description.rows[1].cells] == [
        "Test Items",
        "1",
        "2",
    ]
    assert _cell_fill(description.cell(1, 1)) == "B2B2B2"
    assert _cell_fill(description.cell(1, 2)) == "B2B2B2"
    assert [cell.text for cell in description.rows[-1].cells] == [
        "Samples Size(sets)",
        "5",
        "3",
    ]
    assert all(_cell_fill(cell) == "8DB3E2" for cell in description.rows[-1].cells)
    assert description.cell(2, 2)._tc.tcPr.find(qn("w:tcBorders")) is not None

    all_tables = list(document.tables)
    for section in document.sections:
        for header in (section.header, section.first_page_header):
            all_tables.extend(header.tables)
        for footer in (section.footer, section.first_page_footer):
            all_tables.extend(footer.tables)
    populated_table_runs = [
        run
        for table in all_tables
        for row in table.rows
        for cell in row.cells
        for paragraph in cell.paragraphs
        for run in paragraph.runs
        if run.text
    ]
    assert populated_table_runs
    assert all(run.font.name == "Arial" for run in populated_table_runs)
    body_table_runs = [
        run
        for table in document.tables
        for row in table.rows
        for cell in row.cells
        for paragraph in cell.paragraphs
        for run in paragraph.runs
        if run.text
    ]
    assert all(run.font.size == Pt(11) for run in body_table_runs)

    chapter_headings = [
        paragraph
        for paragraph in document.paragraphs
        if paragraph.text in {
            "1. PURPOSE",
            "2. CONCLUSIONS",
            "3. SAMPLE DESCRIPTION",
            "4. TEST DESCRIPTION",
            "5. TEST METHODS/REQUIREMENTS",
            "6. TEST RESULTS",
            "7. EQUIPMENTS",
            "8. REVISION RECORD",
            "Group 1 Test Results",
            "Group 2 Test Results",
        }
    ]
    assert len(chapter_headings) == 10
    assert all(
        run.font.size == Pt(12)
        for paragraph in chapter_headings
        for run in paragraph.runs
        if run.text
    )
    assert all(
        run.font.size == Pt(11)
        for paragraph in document.paragraphs
        if paragraph.text not in {heading.text for heading in chapter_headings}
        for run in paragraph.runs
        if run.text.strip()
    )
    assert not document.element.body.xpath(".//w:keepNext")

    test_description_heading = next(
        paragraph
        for paragraph in document.paragraphs
        if paragraph.text == "4. TEST DESCRIPTION"
    )
    assert test_description_heading.paragraph_format.keep_with_next is None

    methods = document.tables[2]
    method_rows = [[cell.text for cell in row.cells] for row in methods.rows]
    assert [
        "Visual Examination",
        "EIA-364-18",
        "10x",
        "No detrimental condition",
    ] in method_rows
    assert ["LLCR", "EIA-364-23", "20mV max", "Initial ≤0.25mΩ; ΔR ≤0.17mΩ"] in method_rows

    result_tables = [
        table
        for table in document.tables
        if [cell.text for cell in table.rows[0].cells]
        == ["Step", "Test", "Requirement", "Step Description", "Result", "Comment"]
    ]
    assert len(result_tables) == 2
    assert [cell.text for cell in result_tables[0].rows[1].cells] == [
        "1",
        "Visual Examination",
        "No detrimental condition",
        "Visual Examination",
        "",
        "",
    ]
    assert all([cell.text for cell in row.cells[-2:]] == ["", ""]
               for table in result_tables for row in table.rows[1:])
    assert "Group 1 Test Results" in paragraphs
    assert "Group 2 Test Results" in paragraphs

    revision = document.tables[-1]
    assert [cell.text for cell in revision.rows[1].cells] == [
        "A",
        "All",
        "Initial draft - not released",
        "28/Aug/2026",
    ]
    equipment_heading = next(
        paragraph
        for paragraph in document.paragraphs
        if paragraph.text == "7. EQUIPMENTS"
    )
    assert equipment_heading._p.getprevious().xpath('.//w:br[@w:type="page"]')


def test_generates_initial_report_through_a_short_working_copy(
    tmp_path: Path,
) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    project_folder = tmp_path / "DL-2026-09-002 PwrBlade Ultra Pro Rec.R-A TYPE WITH 2HP+20S Qualification test"
    project_folder.mkdir()
    output = project_folder / "DL-2026-09-002 PwrBlade Ultra Pro Rec.R-A TYPE WITH 2HP+20S Qualification test Report_Rev_A.docx"
    output.touch()
    staged_paths: list[Path] = []

    class _ProtectedPackageGateway:
        def stage_editable_copy(self, source_path: Path, output_path: Path):
            staged_paths.append(output_path)
            shutil.copy2(source_path, output_path)
            return WordPackageProtectionState(was_password_protected=False)

        def restore_password_protection(self, editable_path: Path, state) -> None:
            assert state.was_password_protected is False

    written = TestReportDocumentGateway(
        protected_package_gateway=_ProtectedPackageGateway(),
    ).generate(
        template_path=template,
        output_path=output,
        report=_report(),
    )

    assert written == output
    assert Document(output).paragraphs
    assert staged_paths[0].parent != output.parent
    assert staged_paths[0].name == "report.docx"


def test_synchronize_equipment_list_updates_only_the_equipment_table(
    tmp_path: Path,
) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    source = tmp_path / "current.docx"
    TestReportDocumentGateway().generate(
        template_path=template,
        output_path=source,
        report=_report(),
    )
    document = Document(source)
    purpose = next(
        paragraph
        for paragraph in document.paragraphs
        if "qualification testing" in paragraph.text
    )
    purpose.text = "Reviewer-edited purpose text"
    result_table = _result_tables(document)[0]
    result_table.cell(1, 4).text = "Reviewer result"
    document.save(source)
    source_hash = sha256(source.read_bytes()).hexdigest()
    output = tmp_path / "updated.docx"

    TestReportDocumentGateway().synchronize_equipment_list(
        source_path=source,
        output_path=output,
        rows=(
            EquipmentListReportRow(
                source_reference="DG-Q-0033",
                status="matched",
                item="Digital multimeter",
                manufacturer="Keysight",
                id_number="DG-Q-0033",
                last_calibration="01 Jan 2025",
                calibration_due="01 Jan 2026",
                source_sheet="All Equip.",
                expired=True,
            ),
            EquipmentListReportRow(
                source_reference="DG-L-0002",
                status="matched",
                item="Stereo Microscope",
                manufacturer="Nikon (SMZ645)",
                id_number="DG-L-0002",
                last_calibration="Not calibrated",
                calibration_due="Not applicable",
                source_sheet="All Equip.",
                expired=False,
            ),
            EquipmentListReportRow(
                source_reference="Customer fixture A",
                status="external",
                item="Customer fixture",
                manufacturer="Customer supplied",
                id_number="N/A",
                last_calibration="N/A",
                calibration_due="N/A",
                source_sheet=None,
                expired=False,
                external_reason="Customer-owned fixture",
            ),
        ),
    )

    assert sha256(source.read_bytes()).hexdigest() == source_hash
    updated = Document(output)
    equipment = next(
        table
        for table in updated.tables
        if [cell.text for cell in table.rows[0].cells]
        == ["Item", "Manufacturer", "ID Number", "Last Cal.", "Cal. Due"]
    )
    assert [[cell.text for cell in row.cells] for row in equipment.rows[1:]] == [
        ["Digital multimeter", "Keysight", "DG-Q-0033", "01 Jan 2025", "01 Jan 2026"],
        [
            "Stereo Microscope",
            "Nikon (SMZ645)",
            "DG-L-0002",
            "Not calibrated",
            "Not applicable",
        ],
        ["Customer fixture", "Customer supplied", "N/A", "N/A", "N/A"],
    ]
    assert all(str(run.font.color.rgb) == "FF0000"
               for paragraph in equipment.rows[1].cells[4].paragraphs
               for run in paragraph.runs if run.text)
    assert all(str(run.font.color.rgb) != "FF0000"
               for paragraph in equipment.rows[2].cells[4].paragraphs
               for run in paragraph.runs if run.text)
    assert any(
        paragraph.text == "Reviewer-edited purpose text"
        for paragraph in updated.paragraphs
    )
    assert _result_tables(updated)[0].cell(1, 4).text == "Reviewer result"
    original_equipment = next(t for t in Document(source).tables
        if [c.text for c in t.rows[0].cells]
        == ["Item", "Manufacturer", "ID Number", "Last Cal.", "Cal. Due"])
    for row in equipment.rows[1:]:
        for index, cell in enumerate(row.cells):
            original_runs = original_equipment.rows[1].cells[index].paragraphs[0].runs
            expected_size = original_runs[0].font.size if original_runs else None
            expected_name = original_runs[0].font.name if original_runs else None
            assert all(run.font.size == expected_size for p in cell.paragraphs for run in p.runs)
            assert all(run.font.name == expected_name for p in cell.paragraphs for run in p.runs)
    id_width = int(equipment._tbl.tblGrid.gridCol_lst[2].get(qn("w:w"), "0"))
    assert id_width >= 1800
    assert all(
        row.cells[2]._tc.get_or_add_tcPr().find(qn("w:noWrap")) is not None
        for row in equipment.rows
    )
    assert not updated.element.body.xpath(".//w:keepNext")


@pytest.mark.parametrize("cell_content", ["no_runs", "empty_run", "color_only", "explicit_override"])
def test_equipment_update_preserves_cleared_cell_typography(tmp_path: Path, cell_content: str) -> None:
    source, output = tmp_path / "source.docx", tmp_path / "updated.docx"
    document = Document()
    document.add_paragraph("7. EQUIPMENTS")
    table = document.add_table(rows=2, cols=5)
    for cell, label in zip(table.rows[0].cells,
                           ("Item", "Manufacturer", "ID Number", "Last Cal.", "Cal. Due")):
        cell.text = label
    for cell in table.rows[1].cells:
        paragraph = cell.paragraphs[0]
        run = paragraph.add_run("old equipment")
        run.font.name, run.font.size = "Arial", Pt(11)
        paragraph._p.get_or_add_pPr().append(deepcopy(run._r.rPr))
        paragraph.clear()
        if cell_content != "no_runs":
            run = paragraph.add_run("" if cell_content == "empty_run" else "old")
            if cell_content == "color_only":
                color = OxmlElement("w:color")
                color.set(qn("w:val"), "000000")
                run._r.get_or_add_rPr().append(color)
            elif cell_content == "explicit_override":
                run.font.name, run.font.size, run.italic = "Calibri", Pt(9), True
    document.save(source)
    original = source.read_bytes()
    header_xml = table.rows[0]._tr.xml
    row = EquipmentListReportRow(source_reference="DG-Q-0033", status="matched", item="Meter",
        manufacturer="Maker", id_number="DG-Q-0033", last_calibration="01-Jan-2025",
        calibration_due="01-Jan-2026", source_sheet="All", expired=False)
    gateway = TestReportDocumentGateway()
    gateway.synchronize_equipment_list(source_path=source, output_path=output, rows=(row, row))

    updated = Document(output).tables[0]
    assert updated.rows[0]._tr.xml == header_xml
    expected_font, expected_size = ("Calibri", 9) if cell_content == "explicit_override" else ("Arial", 11)
    for updated_row in updated.rows[1:]:
        for cell in updated_row.cells:
            run = cell.paragraphs[0].runs[0]
            assert run.font.name == expected_font
            assert run.font.size.pt == expected_size
            if cell_content == "explicit_override":
                assert run.italic is True
    assert source.read_bytes() == original
    repeated = tmp_path / "repeated.docx"
    gateway.synchronize_equipment_list(source_path=output, output_path=repeated, rows=(row, row))
    assert repeated.read_bytes() == output.read_bytes()


@pytest.mark.parametrize("operation", ["llcr", "equipment"])
def test_section_update_preserves_approved_content_and_package_parts(tmp_path: Path, operation: str) -> None:
    gateway = TestReportDocumentGateway()
    source = tmp_path / "approved.docx"
    gateway.generate(template_path=_build_template(tmp_path / "template.docx"),
                     output_path=source, report=_report())
    document = Document(source)
    # Deliberately different from initial-generation defaults, as in an approved/manual draft.
    for paragraph in document.paragraphs:
        paragraph.paragraph_format.keep_with_next = True
        paragraph.paragraph_format.space_after = Pt(9)
        for run in paragraph.runs:
            run.font.size = Pt(10)
            run.font.name = "Times New Roman"
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    paragraph.paragraph_format.keep_with_next = True
                    for run in paragraph.runs:
                        run.font.size = Pt(9)
    document.sections[0].footer.paragraphs[0].text = "Approved fixed footer"
    document.save(source)
    # Word's XML declaration differs from python-docx's serialization. Untouched
    # parts must retain their original bytes, not just equivalent parsed text.
    with ZipFile(source) as package:
        parts = [(entry, package.read(entry.filename)) for entry in package.infolist()]
    with ZipFile(source, "w") as package:
        for entry, payload in parts:
            if entry.filename == "word/footer1.xml":
                payload = payload.replace(b"<?xml version='1.0' encoding='UTF-8' standalone='yes'?>",
                                          b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>')
            package.writestr(entry, payload)
    original = source.read_bytes()
    original_mtime = source.stat().st_mtime_ns
    output = tmp_path / "updated.docx"
    row = EquipmentListReportRow(source_reference="DG-Q-0033", status="matched", item="Meter",
        manufacturer="Maker", id_number="DG-Q-0033", last_calibration="01-Jan-2025",
        calibration_due="01-Jan-2026", source_sheet="All", expired=False)
    if operation == "llcr":
        gateway.synchronize_llcr_results(source_path=source, output_path=output, dataset=_llcr_dataset())
    else:
        gateway.synchronize_equipment_list(source_path=source, output_path=output, rows=(row,))

    def outside_owned_region(path):
        doc = Document(path)
        if operation == "equipment":
            table = next(t for t in doc.tables if [c.text for c in t.rows[0].cells]
                         == ["Item", "Manufacturer", "ID Number", "Last Cal.", "Cal. Due"])
            table._tbl.getparent().remove(table._tbl)
        else:
            for cell in _result_tables(doc)[0].rows[2].cells[4:6]:
                cell._tc.clear_content()
            for paragraph in list(doc.paragraphs):
                if paragraph.text.startswith("Appendix A:"):
                    previous = paragraph._p.getprevious()
                    if previous is not None and previous.xpath('.//w:br[@w:type="page"]'):
                        previous.getparent().remove(previous)
                    table_xml = paragraph._p.getnext()
                    table_xml.getparent().remove(table_xml)
                    paragraph._p.getparent().remove(paragraph._p)
        return doc.element.body.xml

    assert outside_owned_region(output) == outside_owned_region(source)
    with ZipFile(source) as before, ZipFile(output) as after:
        assert before.namelist() == after.namelist()
        for name in before.namelist():
            if name != "word/document.xml":
                assert after.read(name) == before.read(name), name
    assert source.read_bytes() == original
    assert source.stat().st_mtime_ns == original_mtime
    repeated = tmp_path / "repeated.docx"
    if operation == "llcr":
        gateway.synchronize_llcr_results(source_path=output, output_path=repeated, dataset=_llcr_dataset())
    else:
        gateway.synchronize_equipment_list(source_path=output, output_path=repeated, rows=(row,))
    assert repeated.read_bytes() == output.read_bytes()


@pytest.mark.parametrize("operation", ["llcr", "equipment"])
def test_section_update_preserves_existing_owned_table_layout(tmp_path: Path, operation: str) -> None:
    gateway = TestReportDocumentGateway()
    initial = tmp_path / "initial.docx"
    source = tmp_path / "approved.docx"
    gateway.generate(template_path=_build_template(tmp_path / "template.docx"),
                     output_path=initial, report=_report())
    gateway.synchronize_llcr_results(source_path=initial, output_path=source, dataset=_llcr_dataset())
    doc = Document(source)
    table = (_appendix_a_table(doc) if operation == "llcr" else next(t for t in doc.tables
             if [c.text for c in t.rows[0].cells] == ["Item", "Manufacturer", "ID Number", "Last Cal.", "Cal. Due"]))
    table._tbl.tblGrid.gridCol_lst[0].set(qn("w:w"), "1500")
    for row in table.rows:
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.keep_with_next = True
                p.paragraph_format.space_after = Pt(7)
                if not p.runs:
                    p.add_run("old")
                for run in p.runs:
                    run.font.name = "Calibri"
                    run.font.size = Pt(9)
    if operation == "llcr":
        table.cell(2, 2).paragraphs[0].runs[0].text = "9.999"
        heading = next(p for p in doc.paragraphs if p.text.startswith("Appendix A:"))
        preceding = heading._p.getprevious()
        preceding.getparent().remove(preceding)
        heading.paragraph_format.keep_with_next = True
        heading.runs[0].font.size = Pt(10)
        heading_xml = heading._p.xml
    header_count = 2 if operation == "llcr" else 1
    headers = [r._tr.xml for r in table.rows[:header_count]]
    properties, grid = table._tbl.tblPr.xml, table._tbl.tblGrid.xml
    cell = table.cell(header_count, 2 if operation == "llcr" else 0)
    paragraph_properties = cell.paragraphs[0]._p.pPr.xml
    run_properties = cell.paragraphs[0].runs[0]._r.rPr.xml
    doc.save(source)
    output = tmp_path / "updated.docx"
    if operation == "llcr":
        gateway.synchronize_llcr_results(source_path=source, output_path=output, dataset=_llcr_dataset())
    else:
        gateway.synchronize_equipment_list(source_path=source, output_path=output, rows=(
            EquipmentListReportRow(source_reference="DG-Q-0033", status="matched", item="Meter",
                manufacturer="Maker", id_number="DG-Q-0033", last_calibration="01-Jan-2025",
                calibration_due="01-Jan-2026", source_sheet="All", expired=False),))
    updated = Document(output)
    table = (_appendix_a_table(updated) if operation == "llcr" else next(t for t in updated.tables
             if [c.text for c in t.rows[0].cells] == ["Item", "Manufacturer", "ID Number", "Last Cal.", "Cal. Due"]))
    assert [r._tr.xml for r in table.rows[:header_count]] == headers
    assert table._tbl.tblPr.xml == properties
    assert table._tbl.tblGrid.xml == grid
    cell = table.cell(header_count, 2 if operation == "llcr" else 0)
    assert cell.paragraphs[0]._p.pPr.xml == paragraph_properties
    assert cell.paragraphs[0].runs[0]._r.rPr.xml == run_properties
    if operation == "llcr":
        assert cell.text == "0.158"
        assert next(p for p in updated.paragraphs if p.text.startswith("Appendix A:"))._p.xml == heading_xml
    else:
        assert cell.text == "Meter"
    repeated = tmp_path / "repeated.docx"
    if operation == "llcr":
        gateway.synchronize_llcr_results(source_path=output, output_path=repeated, dataset=_llcr_dataset())
        assert repeated.read_bytes() == output.read_bytes()


@pytest.mark.parametrize("mismatch", ["stage", "row_count", "merged_statistics", "duplicate_stage"])
def test_llcr_update_does_not_rebuild_an_incompatible_manual_appendix(tmp_path: Path, mismatch: str) -> None:
    gateway = TestReportDocumentGateway()
    initial = tmp_path / "initial.docx"
    source = tmp_path / "approved.docx"
    report, dataset = _two_stage_llcr()
    gateway.generate(template_path=_build_template(tmp_path / "template.docx"),
                     output_path=initial, report=report)
    gateway.synchronize_llcr_results(source_path=initial, output_path=source, dataset=dataset)
    doc = Document(source)
    appendix = _appendix_a_table(doc)
    if mismatch == "stage":
        appendix.cell(3, 1).text = "Final R"
    elif mismatch == "row_count":
        appendix.add_row()
    elif mismatch == "duplicate_stage":
        appendix.cell(3, 1).text = appendix.cell(2, 1).text
    else:
        appendix.cell(2, 2).merge(appendix.cell(2, 3))
    doc.save(source)
    original = source.read_bytes()
    output = tmp_path / "updated.docx"
    with pytest.raises(ValueError, match="Existing Appendix A layout or Group/Stage mapping differs"):
        gateway.synchronize_llcr_results(source_path=source, output_path=output, dataset=dataset)
    assert source.read_bytes() == original
    assert not output.exists()
    assert not list(tmp_path.glob(".*.tmp.docx"))


def test_report_update_restores_password_protection_after_edit(
    tmp_path: Path,
) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    source = tmp_path / "protected-current.docx"
    TestReportDocumentGateway().generate(
        template_path=template,
        output_path=source,
        report=_report(),
    )
    calls: list[tuple[str, Path]] = []

    class _ProtectedPackageGateway:
        def stage_editable_copy(self, source_path: Path, output_path: Path):
            calls.append(("stage", source_path))
            shutil.copy2(source_path, output_path)
            return WordPackageProtectionState(was_password_protected=True)

        def restore_password_protection(self, editable_path: Path, state) -> None:
            assert state.was_password_protected is True
            calls.append(("restore", editable_path))

    output = tmp_path / "updated.docx"
    TestReportDocumentGateway(
        protected_package_gateway=_ProtectedPackageGateway(),
    ).synchronize_equipment_list(
        source_path=source,
        output_path=output,
        rows=(
            EquipmentListReportRow(
                source_reference="DG-Q-0033",
                status="matched",
                item="Digital multimeter",
                manufacturer="Keysight",
                id_number="DG-Q-0033",
                last_calibration="01 Jan 2025",
                calibration_due="01 Jan 2026",
                source_sheet="All Equip.",
                expired=False,
            ),
        ),
    )

    assert calls[0] == ("stage", source)
    assert calls[1][0] == "restore"
    assert output.is_file()


def test_equipment_unchanged_protected_report_keeps_original_package_bytes(tmp_path: Path) -> None:
    from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway

    protection = ProtectedWordPackageGateway(password="isolated-equipment-test")
    gateway = TestReportDocumentGateway(protected_package_gateway=protection)
    initial = tmp_path / "report.docx"
    gateway.generate(template_path=_build_template(tmp_path / "template.docx"), output_path=initial, report=_report())
    row = EquipmentListReportRow(source_reference="DG-Q-0033", status="matched", item="Meter",
        manufacturer="Maker", id_number="DG-Q-0033", last_calibration="01-Jan-2025",
        calibration_due="01-Jan-2026", source_sheet="All", expired=False)
    source = tmp_path / "protected.docx"
    gateway.synchronize_equipment_list(source_path=initial, output_path=source, rows=(row,))
    protection.restore_password_protection(source, WordPackageProtectionState(was_password_protected=True))
    original = source.read_bytes()

    output = tmp_path / "unchanged.docx"
    gateway.synchronize_equipment_list(source_path=source, output_path=output, rows=(row,))

    assert source.read_bytes() == original
    assert output.read_bytes() == original


def test_equipment_same_dates_change_only_color_then_repeat_is_byte_identical(tmp_path: Path) -> None:
    from dataclasses import replace
    gateway = TestReportDocumentGateway()
    source = tmp_path / "report.docx"
    gateway.generate(template_path=_build_template(tmp_path / "template.docx"), output_path=source, report=_report())
    row = EquipmentListReportRow(source_reference="DG-Q-0033", status="matched", item="Meter",
        manufacturer="Maker", id_number="DG-Q-0033", last_calibration="01-Jan-2025",
        calibration_due="01-Jan-2026", source_sheet="All", expired=True)
    red = tmp_path / "red.docx"
    black = tmp_path / "black.docx"
    repeated = tmp_path / "repeated.docx"
    gateway.synchronize_equipment_list(source_path=source, output_path=red, rows=(row,))
    gateway.synchronize_equipment_list(source_path=red, output_path=black, rows=(replace(row, expired=False),))
    gateway.synchronize_equipment_list(source_path=black, output_path=repeated, rows=(replace(row, expired=False),))
    assert red.read_bytes() != black.read_bytes()
    assert black.read_bytes() == repeated.read_bytes()
    table = next(table for table in Document(black).tables if [cell.text for cell in table.rows[0].cells]
                 == ["Item", "Manufacturer", "ID Number", "Last Cal.", "Cal. Due"])
    assert all(str(run.font.color.rgb) == "000000" for p in table.rows[1].cells[4].paragraphs for run in p.runs if run.text)


def test_synchronizes_only_managed_llcr_result_cells_into_a_new_draft(tmp_path: Path) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    source = tmp_path / "revision-1.docx"
    gateway = TestReportDocumentGateway()
    report, dataset = _two_stage_llcr()
    gateway.generate(template_path=template, output_path=source, report=report)
    document = Document(source)
    for paragraph in document.paragraphs:
        if "This report summarizes" in paragraph.text:
            paragraph.text = "Operator-maintained purpose text."
            break
    first_results = _result_tables(document)[0]
    first_results.cell(1, 4).text = "Operator visual result"
    first_results.cell(1, 5).text = "Reviewed"
    document.save(source)
    source_hash = sha256(source.read_bytes()).hexdigest()
    output = tmp_path / "revision-2.docx"

    written = gateway.synchronize_llcr_results(
        source_path=source,
        output_path=output,
        dataset=dataset,
    )

    assert written == output
    assert sha256(source.read_bytes()).hexdigest() == source_hash
    synchronized = Document(output)
    assert any(
        paragraph.text == "Operator-maintained purpose text."
        for paragraph in synchronized.paragraphs
    )
    result_table = _result_tables(synchronized)[0]
    assert result_table.cell(1, 4).text == "Operator visual result"
    assert result_table.cell(1, 5).text == "Reviewed"
    assert result_table.cell(2, 4).text == "Initial ≤0.198mΩ"
    assert result_table.cell(2, 5).text == "Pass"
    assert result_table.cell(3, 4).text == "Final ≤0.039mΩ"
    headings = [
        paragraph
        for paragraph in synchronized.paragraphs
        if paragraph.text.startswith("Appendix A:")
    ]
    assert len(headings) == 1
    assert headings[0].text == (
        "Appendix A: Statistical Summary of LLCR Measurements (Unit: mΩ)"
    )
    assert headings[0].paragraph_format.page_break_before is None
    assert headings[0]._p.getprevious().xpath('.//w:br[@w:type="page"]')
    assert all(run.font.size == Pt(12) for run in headings[0].runs if run.text)
    assert all(run.font.name == "Arial" for run in headings[0].runs)
    assert all(run.bold is True and run.underline is True for run in headings[0].runs)
    appendix = _appendix_a_table(synchronized)
    assert len(appendix.rows) == 4
    assert [cell.text for cell in appendix.rows[0].cells] == [
        "Test Step", "Test Step", "Statistics", "Statistics", "Statistics", "Statistics"
    ]
    assert [cell.text for cell in appendix.rows[1].cells] == [
        "Test Step", "Test Step", "Min", "Max", "Avg", "Stdev"
    ]
    assert [cell.text for cell in appendix.rows[2].cells] == [
        "Group 1", "Initial LLCR", "0.158", "0.198", "0.178", "0.028"
    ]
    assert [cell.text for cell in appendix.rows[3].cells] == [
        "Group 1", "Final LLCR", "0.013", "0.039", "0.028", "0.011"
    ]
    assert _cell_fill(appendix.cell(2, 2)) in {"auto", "FFFFFF"}
    assert _cell_fill(appendix.cell(3, 2)) == "FFFFCC"
    assert appendix.cell(2, 3).paragraphs[0].runs[0].bold is True
    assert all(
        run.font.size == Pt(11)
        for row in appendix.rows
        for cell in row.cells
        for paragraph in cell.paragraphs
        for run in paragraph.runs
        if run.text
    )
    assert not synchronized.element.body.xpath(".//w:keepNext")
    assert all(
        run.font.name == "Arial"
        for row in appendix.rows
        for cell in row.cells
        for paragraph in cell.paragraphs
        for run in paragraph.runs
    )
    assert appendix.rows[0]._tr.get_or_add_trPr().find(qn("w:tblHeader")) is not None
    assert appendix.rows[1]._tr.get_or_add_trPr().find(qn("w:tblHeader")) is not None
    assert sum(
        int(column.get(qn("w:w"), "0"))
        for column in appendix._tbl.tblGrid.gridCol_lst
    ) <= min(
        int((section.page_width - section.left_margin - section.right_margin) / 635)
        for section in synchronized.sections
    )
    assert _body_index(synchronized, headings[0]._p) < _body_index(
        synchronized,
        next(p._p for p in synchronized.paragraphs if p.text == "*** End of Report ***"),
    )


@pytest.mark.parametrize("label", ["Final LLCR", "After MFG", "Final ∆R"])
def test_llcr_appendix_preserves_source_quantity_label_and_values(tmp_path: Path, label: str) -> None:
    gateway = TestReportDocumentGateway()
    source = tmp_path / "source.docx"
    gateway.generate(template_path=_build_template(tmp_path / "template.docx"),
                     output_path=source, report=_report())
    dataset = _llcr_dataset()
    entry = replace(dataset.payload.entries[0], stage_label=label,
                    stage="delta" if "∆R" in label else "initial")
    entry, summary = _llcr_readings(entry, ("0.410", "0.520"))
    dataset = replace(dataset, payload=LlcrDatasetPayload((entry,), (summary,)))
    output = tmp_path / "updated.docx"
    gateway.synchronize_llcr_results(source_path=source, output_path=output, dataset=dataset)
    assert [c.text for c in _appendix_a_table(Document(output)).rows[2].cells] == [
        "Group 1", label, "0.410", "0.520", "0.465", "0.078"]


def test_llcr_legacy_payload_without_summary_labels_derived_delta_explicitly(tmp_path: Path) -> None:
    gateway = TestReportDocumentGateway()
    source = tmp_path / "source.docx"
    gateway.generate(template_path=_build_template(tmp_path / "template.docx"),
                     output_path=source, report=_report())
    dataset = _llcr_dataset()
    entry = replace(dataset.payload.entries[0], stage="delta", stage_label="Final LLCR")
    dataset = replace(dataset, payload=LlcrDatasetPayload((entry,)))
    output = tmp_path / "updated.docx"
    gateway.synchronize_llcr_results(source_path=source, output_path=output, dataset=dataset)
    assert _appendix_a_table(Document(output)).cell(2, 1).text == "Final ∆R"
    assert _result_tables(Document(output))[0].cell(2, 4).text == "∆R ≤0.198mΩ"


@pytest.mark.parametrize("header_rows", [1, 2])
def test_llcr_updates_approved_appendix_by_group_and_stage_without_rebuilding(tmp_path: Path, header_rows: int) -> None:
    gateway = TestReportDocumentGateway()
    source = tmp_path / "source.docx"
    report, dataset = _two_stage_llcr()
    gateway.generate(template_path=_build_template(tmp_path / "template.docx"),
                     output_path=source, report=report)
    doc = Document(source)
    heading = doc.add_paragraph("Appendix A: Approved LLCR Statistics")
    appendix = doc.add_table(rows=header_rows + 2, cols=6)
    if header_rows == 2:
        for cell, value in zip(appendix.rows[0].cells, ("Test Step", "Test Step", "Statistics", "Statistics", "Statistics", "Statistics")):
            cell.text = value
    for cell, value in zip(appendix.rows[header_rows-1].cells,
                           (("", "") if header_rows == 1 else ("Test Step", "Test Step")) + ("Min", "Max", "Avg", "Stdev")):
        cell.text = value
    # Approved row order differs from imported order; identity must win over position.
    for row, label in zip(appendix.rows[header_rows:], ("Final LLCR", "Initial LLCR")):
        for cell, value in zip(row.cells, ("Group 1", label, "9.999", "9.999", "9.999", "9.999")):
            cell.text = value
            cell.paragraphs[0].runs[0].font.size = Pt(9)
    headers = [row._tr.xml for row in appendix.rows[:header_rows]]
    heading_xml = heading._p.xml
    doc.save(source)
    output = tmp_path / "updated.docx"
    gateway.synchronize_llcr_results(source_path=source, output_path=output, dataset=dataset)
    updated = Document(output)
    table = updated.tables[-1]
    assert [row._tr.xml for row in table.rows[:header_rows]] == headers
    assert next(p for p in updated.paragraphs if p.text.startswith("Appendix A:"))._p.xml == heading_xml
    assert [cell.text for cell in table.rows[header_rows].cells] == ["Group 1", "Final LLCR", "0.013", "0.039", "0.028", "0.011"]
    assert table.rows[header_rows+1].cells[2].text == "0.158"
    assert all(run.font.size == Pt(9) for row in table.rows[header_rows:] for cell in row.cells
               for p in cell.paragraphs for run in p.runs)


@pytest.mark.parametrize("header", ["Step", "No."])
def test_final_only_absolute_llcr_is_not_relabelled_initial_or_delta(tmp_path: Path, header: str) -> None:
    gateway = TestReportDocumentGateway()
    source = tmp_path / "source.docx"
    gateway.generate(template_path=_build_template(tmp_path / "template.docx"),
                     output_path=source, report=_report())
    doc = Document(source)
    table = _result_tables(doc)[0]
    table.cell(0, 0).text = header
    table.cell(2, 2).text = "≤0.25mΩ"
    header_xml = table.rows[0]._tr.xml
    doc.save(source)
    dataset = _llcr_dataset()
    entry = replace(dataset.payload.entries[0], stage_label="Final LLCR", requirement="≤0.25mΩ")
    dataset = replace(dataset, payload=LlcrDatasetPayload((entry,)))
    output = tmp_path / "updated.docx"
    gateway.synchronize_llcr_results(source_path=source, output_path=output, dataset=dataset)
    updated = Document(output)
    table = next(t for t in updated.tables if t.cell(0, 0).text == header and len(t.columns) == 6)
    assert table.rows[0]._tr.xml == header_xml
    assert table.cell(2, 4).text == "Final ≤0.198mΩ"
    assert _appendix_a_table(updated).cell(2, 1).text == "Final LLCR"


@pytest.mark.parametrize("profile", ["connlab-llcr-macro-v1", "connlab-llcr-macro-v2"])
@pytest.mark.parametrize("summary_label", ["Final LLCR", "Final", "final"])
def test_ambiguous_legacy_summary_requires_reimport_before_report_write(tmp_path: Path, profile: str, summary_label: str) -> None:
    gateway = TestReportDocumentGateway()
    source = tmp_path / "source.docx"
    gateway.generate(template_path=_build_template(tmp_path / "template.docx"), output_path=source, report=_report())
    original = source.read_bytes()
    dataset = _llcr_dataset()
    delta = replace(dataset.payload.entries[0], stage="delta", stage_label="Final LLCR")
    summary = replace(dataset.payload.summary_rows[-1], stage_label=summary_label)
    dataset = replace(dataset, parser_profile_version=profile,
                      payload=LlcrDatasetPayload((delta,), (summary,)))
    output = tmp_path / "updated.docx"
    if profile.endswith("v1"):
        with pytest.raises(ValueError, match="Reimport.*LLCR"):
            gateway.synchronize_llcr_results(source_path=source, output_path=output, dataset=dataset)
        assert not output.exists()
    else:
        gateway.synchronize_llcr_results(source_path=source, output_path=output, dataset=dataset)
        assert _appendix_a_table(Document(output)).cell(2, 1).text == summary_label
    assert source.read_bytes() == original


def test_llcr_sync_is_byte_identical_when_managed_values_are_already_current(
    tmp_path: Path,
) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    source = tmp_path / "revision-1.docx"
    first_sync = tmp_path / "revision-2.docx"
    second_sync = tmp_path / "revision-3.docx"
    gateway = TestReportDocumentGateway()
    gateway.generate(template_path=template, output_path=source, report=_report())
    gateway.synchronize_llcr_results(
        source_path=source,
        output_path=first_sync,
        dataset=_llcr_dataset(),
    )
    # DOCX ZIP entry timestamps have two-second resolution. Crossing that boundary
    # proves a no-op avoids a fresh Word serialization rather than matching by chance.
    sleep(2.1)

    gateway.synchronize_llcr_results(
        source_path=first_sync,
        output_path=second_sync,
        dataset=_llcr_dataset(),
    )

    assert second_sync.read_bytes() == first_sync.read_bytes()


def test_llcr_sync_replaces_only_appendix_a_and_preserves_later_manual_appendix(
    tmp_path: Path,
) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    source = tmp_path / "revision-1.docx"
    first_sync = tmp_path / "revision-2.docx"
    output = tmp_path / "revision-3.docx"
    gateway = TestReportDocumentGateway()
    gateway.generate(template_path=template, output_path=source, report=_report())
    gateway.synchronize_llcr_results(
        source_path=source,
        output_path=first_sync,
        dataset=_llcr_dataset(),
    )
    document = Document(first_sync)
    _appendix_a_table(document).cell(2, 2).text = "stale"
    end = next(p for p in document.paragraphs if p.text == "*** End of Report ***")
    manual_heading = document.add_paragraph("Appendix B: Operator-maintained evidence")
    manual_table = document.add_table(rows=1, cols=1)
    manual_table.cell(0, 0).text = "Do not replace"
    end._p.addprevious(manual_heading._p)
    end._p.addprevious(manual_table._tbl)
    document.save(first_sync)

    gateway.synchronize_llcr_results(
        source_path=first_sync,
        output_path=output,
        dataset=_llcr_dataset(),
    )

    updated = Document(output)
    assert sum(p.text.startswith("Appendix A:") for p in updated.paragraphs) == 1
    assert _appendix_a_table(updated).cell(2, 2).text == "0.158"
    appendix_heading = next(
        paragraph
        for paragraph in updated.paragraphs
        if paragraph.text.startswith("Appendix A:")
    )
    assert appendix_heading._p.getprevious().xpath('.//w:br[@w:type="page"]')
    assert not appendix_heading._p.getprevious().getprevious().xpath(
        './/w:br[@w:type="page"]'
    )
    assert any(
        paragraph.text == "Appendix B: Operator-maintained evidence"
        for paragraph in updated.paragraphs
    )
    assert any(
        table.cell(0, 0).text == "Do not replace"
        for table in updated.tables
        if table.rows and table.columns
    )


def test_llcr_sync_fails_without_partial_output_when_target_is_ambiguous(tmp_path: Path) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    source = tmp_path / "revision-1.docx"
    gateway = TestReportDocumentGateway()
    gateway.generate(template_path=template, output_path=source, report=_report())
    document = Document(source)
    first_results = _result_tables(document)[0]
    first_results._tbl.append(deepcopy(first_results.rows[2]._tr))
    document.save(source)
    output = tmp_path / "revision-2.docx"

    with pytest.raises(ValueError, match="uniquely locate"):
        gateway.synchronize_llcr_results(
            source_path=source,
            output_path=output,
            dataset=_llcr_dataset(),
        )

    assert not output.exists()


def test_generates_from_approved_numbered_heading_without_separator_space(
    tmp_path: Path,
) -> None:
    template = _build_template(
        tmp_path / "E-3707_H.docx",
        compact_numbered_headings=True,
    )
    output = tmp_path / "draft.docx"

    TestReportDocumentGateway().generate(
        template_path=template,
        output_path=output,
        report=_report(),
    )

    document = Document(output)
    assert "1.PURPOSE" in [paragraph.text for paragraph in document.paragraphs]
    test_description_heading = next(
        paragraph
        for paragraph in document.paragraphs
        if paragraph.text == "4.TEST DESCRIPTION"
    )
    assert test_description_heading.paragraph_format.keep_with_next is None


def test_generates_when_first_page_header_placeholders_are_split_across_runs(
    tmp_path: Path,
) -> None:
    template = _build_template(
        tmp_path / "E-3707_H.docx",
        split_first_page_header_placeholders=True,
    )
    output = tmp_path / "draft.docx"

    TestReportDocumentGateway().generate(
        template_path=template,
        output_path=output,
        report=_report(),
    )

    document = Document(output)
    first_page_text = "".join(
        text_node.text or ""
        for text_node in document.sections[0].first_page_header._element.xpath(
            ".//w:t"
        )
    )
    assert "DL-2026-05-011" in first_page_text
    assert "WW-XXXX-YY-ZZZ" not in first_page_text
    assert "28/Aug/2026" in first_page_text
    assert "05/Dec/2025 to 03/Mar/2026" in first_page_text
    assert "TBD" not in first_page_text


@pytest.mark.parametrize("staff,signer,expected", [
    ({}, "Name", ("Even Yang", "[To be confirmed]", "[To be confirmed]")),
    ({"tested_by": "T. Chen", "prepared_by": "P. Wu", "approved_by": "A. Li"},
     "Name", ("T. Chen", "P. Wu", "A. Li")),
    ({"approved_by": "A. Li"}, "Template signer", ("Even Yang", "[To be confirmed]", "A. Li")),
    ({}, "Template signer", ("Even Yang", "[To be confirmed]", "Template signer")),
    ({}, "", ("Even Yang", "[To be confirmed]", "[To be confirmed]")),
])
def test_confirmed_names_take_precedence_for_each_header_staff_role(tmp_path: Path, staff, signer, expected) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    template_document = Document(template)
    section = template_document.sections[0]
    table = section.first_page_header.tables[0]
    top, bottom = table.rows
    for row, labels in [(top, ["REPORT NO.", "DATE OF REPORT", "DATES TESTED", "TESTED BY"]),
                        (bottom, ["REQUESTOR", "TITLE", "Prepared By/Title", "Approved By/Title"])]:
        label_row = table.add_row()
        for cell, label in zip(label_row.cells, labels, strict=True):
            cell.text = label
        row._tr.addprevious(label_row._tr)
    if staff.get("tested_by"):
        top.cells[3].text = "Template tester"
        _set_cell_runs(bottom.cells[2], "Template ", "preparer")
    else:
        _set_cell_runs(bottom.cells[2], "Name", "(s)")
    bottom.cells[2].add_paragraph("Lab Test Engineer")
    bottom.cells[3].text = signer
    if signer == "Template signer":
        bottom.cells[3].paragraphs[0].add_run().add_break()
        bottom.cells[3].paragraphs[0].add_run("Lab Manager")
    else:
        bottom.cells[3].add_paragraph("Lab Manager")
    page = OxmlElement("w:fldSimple")
    page.set(qn("w:instr"), " PAGE ")
    section.header.tables[0].cell(0, 0).paragraphs[0]._p.append(page)
    template_document.save(template)
    output = tmp_path / "draft.docx"

    TestReportDocumentGateway().generate(
        template_path=template,
        output_path=output,
        report=replace(_report(), **staff),
    )

    section = Document(output).sections[0]
    table = section.first_page_header.tables[0]
    assert [table.cell(i, j).paragraphs[0].text.split("\n")[0] for i, j in ((1, 3), (3, 2), (3, 3))] == list(expected)
    assert table.cell(3, 2).paragraphs[1].text == "Lab Test Engineer"
    assert table.cell(3, 3).text.split("\n") == [expected[2], "Lab Manager"]
    assert section.header._element.xpath(".//w:fldSimple/@w:instr") == [" PAGE "]


def test_confirmed_name_keeps_a_field_controlled_signature_and_its_title(tmp_path: Path) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    document = Document(template)
    table = document.sections[0].first_page_header.tables[0]
    values = table.rows[1]
    labels = table.add_row()
    labels.cells[3].text = "Approved By/Title"
    values._tr.addprevious(labels._tr)
    line = values.cells[3].paragraphs[0]
    line.clear()
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), " DOCPROPERTY Approver ")
    run, cached = OxmlElement("w:r"), OxmlElement("w:t")
    cached.text = "Controlled signer"
    run.append(cached)
    field.append(run)
    line._p.append(field)
    line.add_run().add_break()
    line.add_run("Lab Manager")
    document.save(template)

    output = tmp_path / "draft.docx"
    TestReportDocumentGateway().generate(
        template_path=template, output_path=output, report=replace(_report(), approved_by="A. Li"),
    )
    line = Document(output).sections[0].first_page_header.tables[0].cell(2, 3).paragraphs[0]
    assert line._p.xpath(".//w:fldSimple/@w:instr") == [" DOCPROPERTY Approver "]
    assert line._p.xpath(".//w:t/text()") == ["Controlled signer", "Lab Manager"]


def test_populates_legacy_purpose_and_received_date_placeholders(
    tmp_path: Path,
) -> None:
    template = _build_template(
        tmp_path / "E-3707_H.docx",
        legacy_body_placeholders=True,
    )
    output = tmp_path / "draft.docx"

    TestReportDocumentGateway().generate(
        template_path=template,
        output_path=output,
        report=_report(),
    )

    paragraphs = [paragraph.text for paragraph in Document(output).paragraphs]
    assert any(
        text
        == (
            "This report summarizes the qualification testing conducted on Coolpower HDF "
            "to assess the conformance to AFCI product specification GS-12-2113 Rev.7."
        )
        for text in paragraphs
    )
    assert any("May 20, 2026" in text for text in paragraphs)
    assert all("XXXXXXXXXXXXXXXX" not in text for text in paragraphs)
    assert all("DDMMMYYYY" not in text for text in paragraphs)


def test_generates_result_headings_from_numeric_confirmed_group_labels(
    tmp_path: Path,
) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    output = tmp_path / "draft.docx"
    report = _report()
    numeric_groups = tuple(
        replace(group, group_label=str(index))
        for index, group in enumerate(report.groups, start=1)
    )

    TestReportDocumentGateway().generate(
        template_path=template,
        output_path=output,
        report=replace(report, groups=numeric_groups),
    )

    paragraphs = [paragraph.text for paragraph in Document(output).paragraphs]
    assert "Group 1 Test Results" in paragraphs
    assert "Group 2 Test Results" in paragraphs


def test_result_groups_flow_without_forced_page_breaks(tmp_path: Path) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    output = tmp_path / "draft.docx"

    TestReportDocumentGateway().generate(
        template_path=template,
        output_path=output,
        report=_report(),
    )

    document = Document(output)
    group_headings = [
        paragraph
        for paragraph in document.paragraphs
        if paragraph.text.startswith("Group ")
        and paragraph.text.endswith(" Test Results")
    ]

    assert [paragraph.text for paragraph in group_headings] == [
        "Group 1 Test Results",
        "Group 2 Test Results",
    ]
    assert all(
        paragraph.paragraph_format.keep_with_next is None
        for paragraph in group_headings
    )
    assert all(
        not paragraph._p.getprevious().xpath('.//w:br[@w:type="page"]')
        for paragraph in group_headings[1:]
    )


def test_large_matrix_description_uses_consistent_fixed_geometry(
    tmp_path: Path,
) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    template_document = Document(template)
    _set_fixture_table_geometry(template_document.tables[1], (3024, 7857))
    template_document.save(template)
    output = tmp_path / "draft.docx"
    report = _report()
    groups = tuple(
        replace(
            report.groups[0],
            group_key=f"g{index}",
            group_label=f"Group {index}",
        )
        for index in range(1, 13)
    )

    TestReportDocumentGateway().generate(
        template_path=template,
        output_path=output,
        report=replace(report, groups=groups),
    )

    description = Document(output).tables[1]
    grid_widths = [
        int(column.get(qn("w:w")))
        for column in description._tbl.tblGrid.gridCol_lst
    ]
    table_width = description._tbl.tblPr.find(qn("w:tblW"))
    table_layout = description._tbl.tblPr.find(qn("w:tblLayout"))

    assert [cell.text for cell in description.rows[1].cells][-3:] == [
        "10",
        "11",
        "12",
    ]
    assert len(grid_widths) == 13
    assert table_width is not None
    assert table_width.get(qn("w:type")) == "dxa"
    assert int(table_width.get(qn("w:w"))) == sum(grid_widths) == 10881
    assert table_layout is not None
    assert table_layout.get(qn("w:type")) == "fixed"
    assert 2500 <= grid_widths[0] <= 3024
    assert min(grid_widths[1:]) >= 690
    assert max(grid_widths[1:]) - min(grid_widths[1:]) <= 1

    for row in description.rows:
        grid_index = 0
        for cell_xml in row._tr.tc_lst:
            span_xml = cell_xml.tcPr.find(qn("w:gridSpan"))
            span = 1 if span_xml is None else int(span_xml.get(qn("w:val")))
            cell_width = int(cell_xml.tcPr.tcW.get(qn("w:w")))
            assert cell_width == sum(grid_widths[grid_index : grid_index + span])
            grid_index += span
        assert grid_index == len(grid_widths)


def test_rejects_template_contract_drift_without_replacing_reserved_output(
    tmp_path: Path,
) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    document = Document(template)
    document.tables[2].cell(0, 0).text = "Changed heading"
    document.save(template)
    output = tmp_path / "draft.docx"
    output.touch()

    with pytest.raises(ValueError, match="Test Methods/Requirements table"):
        TestReportDocumentGateway().generate(
            template_path=template,
            output_path=output,
            report=_report(),
        )

    assert output.read_bytes() == b""


def test_generates_llcr_stage_descriptions_without_inventing_observations_or_pass(
    tmp_path: Path,
) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    output = tmp_path / "draft.docx"
    group = ConfirmedMatrixTestRecordPreviewGroup(
        group_key="g1",
        group_label="Group 1",
        sample_quantity_expression="5",
        step_count=5,
        steps=(
            _step(1, "Contact Resistance (Low Level)", "≤0.25mΩ"),
            _step(2, "Pe-Durability", "No damage"),
            _step(3, "Contact Resistance (Low Level)", "ΔR ≤0.17mΩ"),
            _step(4, "Thermal Shock", "No damage"),
            _step(5, "Contact Resistance (Low Level)", "ΔR ≤0.17mΩ"),
        ),
    )

    TestReportDocumentGateway().generate(
        template_path=template,
        output_path=output,
        report=replace(_report(), groups=(group,)),
    )

    document = Document(output)
    results = next(
        table
        for table in document.tables
        if [cell.text for cell in table.rows[0].cells]
        == ["Step", "Test", "Requirement", "Step Description", "Result", "Comment"]
    )
    assert [row.cells[3].text for row in results.rows[1:]] == [
        "Initial LLCR",
        "Pe-Durability",
        "After Pe-Durability",
        "Thermal Shock",
        "Final ΔR",
    ]
    assert results.rows[1].cells[2].text == "≤0.25mΩ"
    assert all(not cell.text for row in results.rows[1:] for cell in row.cells[4:6])


def test_rejects_first_page_header_contract_drift(tmp_path: Path) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    document = Document(template)
    first_page = document.sections[0].first_page_header
    first_page.tables[0].cell(0, 0).text = "REPORT NUMBER"
    document.save(template)
    output = tmp_path / "draft.docx"
    output.touch()

    with pytest.raises(ValueError, match="first-page header placeholder"):
        TestReportDocumentGateway().generate(
            template_path=template,
            output_path=output,
            report=_report(),
        )

    assert output.read_bytes() == b""


def test_refuses_to_replace_nonempty_output(tmp_path: Path) -> None:
    template = _build_template(tmp_path / "E-3707_H.docx")
    output = tmp_path / "manual.docx"
    output.write_bytes(b"manual")

    with pytest.raises(FileExistsError, match="already exists"):
        TestReportDocumentGateway().generate(
            template_path=template,
            output_path=output,
            report=_report(),
        )

    assert output.read_bytes() == b"manual"


def _build_template(
    path: Path,
    *,
    compact_numbered_headings: bool = False,
    split_first_page_header_placeholders: bool = False,
    legacy_body_placeholders: bool = False,
) -> Path:
    document = Document()
    header = document.sections[0].header
    header.add_table(rows=1, cols=2, width=7 * 914400).cell(0, 0).text = "XX-YY-ZZZ"
    document.sections[0].different_first_page_header_footer = True
    first_page = document.sections[0].first_page_header.add_table(
        rows=2,
        cols=4,
        width=7 * 914400,
    )
    for cell, value in zip(
        first_page.rows[0].cells,
        ["WW-XXXX-YY-ZZZ", "DDMMMYYYY", "DDMMMYYYY-DDMMMYYYY", "Name(s)"],
        strict=True,
    ):
        cell.text = value
    for cell, value in zip(
        first_page.rows[1].cells,
        ["NAME", "PRODUCT NAME/TEST DESCRIPTION ", "Name", "(s)"],
        strict=True,
    ):
        cell.text = value
    if split_first_page_header_placeholders:
        _set_cell_runs(first_page.rows[0].cells[0], "WW-XX", "XX-YY-ZZZ")
        _set_cell_runs(first_page.rows[0].cells[1], "DD", "MMM", "YYYY")
        _set_cell_runs(
            first_page.rows[0].cells[2],
            "DD",
            "MMM",
            "YYYY-DD",
            "MMM",
            "YYYY",
        )

    heading = (
        (lambda value: value.replace(". ", "."))
        if compact_numbered_headings
        else (lambda value: value)
    )

    document.add_paragraph(heading("1. PURPOSE"))
    if legacy_body_placeholders:
        document.add_paragraph(
            "This report summarizes theXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX assess "
            "the conformance to product specification GS-XX-XXXX(Rev.)"
        )
    else:
        document.add_paragraph(
            "This report summarizes the [TEST DESCRIPTION] conducted on [PRODUCT NAME] "
            "to assess the conformance to AFCI product specification "
            "[GS-XX-XXXX (Rev.X, DATE)]."
        )
    document.add_paragraph(heading("2. CONCLUSIONS"))
    document.add_paragraph(
        "The [PRODUCT NAME] successfully completed the tested items and met the specified "
        "requirements of AFCI product specification [GS-XX-XXXX (Rev.X, DATE)]."
    )
    document.add_paragraph(heading("3. SAMPLE DESCRIPTION"))
    received_date_placeholder = (
        "DDMMMYYYY" if legacy_body_placeholders else "[RECEIVED SAMPLES DATE]"
    )
    document.add_paragraph(
        f"Samples were received at the laboratory on {received_date_placeholder}. Prior to "
        "testing, the samples were examined at low magnification and judged to be acceptable "
        "for testing."
    )
    sample = document.add_table(rows=2, cols=7)
    for cell, value in zip(
        sample.rows[0].cells,
        [
            "Description",
            "Part #",
            "Lot#",
            "Base Mat’l",
            "Contact Plating",
            "Contact Lubricant",
            "Housing Material",
        ],
        strict=True,
    ):
        cell.text = value
    document.add_paragraph("Figure 1:")
    document.add_paragraph(heading("4. TEST DESCRIPTION"))
    description = document.add_table(rows=3, cols=2)
    description.cell(0, 0).text = "Test Items"
    description.cell(0, 1).text = "Test Sequence"
    for row in description.rows:
        _add_direct_cell_borders(row.cells[1])
    document.add_paragraph(heading("5. TEST METHODS/REQUIREMENTS"))
    methods = document.add_table(rows=2, cols=4)
    for cell, value in zip(
        methods.rows[0].cells,
        ["Item", "Test Method", "Condition", "Requirement"],
        strict=True,
    ):
        cell.text = value
    document.add_paragraph(heading("6. TEST RESULTS"))
    document.add_paragraph(
        "Unless otherwise specified, assessment of conformity to requirements is based on "
        "simple acceptance."
    )
    document.add_paragraph("Group # Test Results")
    results = document.add_table(rows=3, cols=6)
    for cell, value in zip(
        results.rows[0].cells,
        ["Step", "Test", "Requirement", "Step Description", "Result", "Comment"],
        strict=True,
    ):
        cell.text = value
    document.add_paragraph(heading("7. EQUIPMENTS"))
    equipment = document.add_table(rows=2, cols=5)
    for cell, value in zip(
        equipment.rows[0].cells,
        ["Item", "Manufacturer", "ID Number", "Last Cal.", "Cal. Due"],
        strict=True,
    ):
        cell.text = value
    document.add_paragraph(heading("8. REVISION RECORD"))
    revision = document.add_table(rows=4, cols=4)
    for cell, value in zip(
        revision.rows[0].cells,
        ["Revision Level", "Affected Pages", "Description", "Revision Date"],
        strict=True,
    ):
        cell.text = value
    revision.rows[1].cells[0].text = "A"
    revision.rows[1].cells[1].text = "All"
    revision.rows[1].cells[2].text = "Original Release"
    document.add_paragraph("*** End of Report ***")

    second = document.add_section(WD_SECTION.NEW_PAGE)
    second.header.is_linked_to_previous = False
    second.header.add_table(rows=1, cols=2, width=7 * 914400).cell(0, 0).text = (
        "Report No. WW-XXXX-YY-ZZZ"
    )
    document.save(path)
    return path


def test_report_preserves_explicit_step_text_instead_of_deriving_llcr_defaults(tmp_path: Path):
    report = _report()
    group = report.groups[0]
    changed_step = replace(group.steps[1], description="Custom final-stage description",
                           requirement="Initial custom; Delta custom", requirement_is_override=True)
    report = replace(report, groups=(replace(group, steps=(group.steps[0], changed_step)),))
    output = tmp_path / "report.docx"
    TestReportDocumentGateway().generate(
        template_path=_build_template(tmp_path / "template.docx"), output_path=output, report=report)
    texts = [cell.text for table in Document(output).tables for row in table.rows for cell in row.cells]
    assert "Custom final-stage description" in texts
    assert "Initial custom; Delta custom" in texts
    assert "LLCR" in texts


def _report() -> TestReportDraftData:
    group1 = ConfirmedMatrixTestRecordPreviewGroup(
        group_key="g1",
        group_label="Group 1",
        sample_quantity_expression="5",
        step_count=2,
        steps=(
            ConfirmedMatrixTestRecordPreviewStep(
                sequence=1,
                raw_token="1",
                test_item="Visual Examination",
                section="6.1",
                method="EIA-364-18",
                condition="10x",
                requirement="No detrimental condition",
            ),
            ConfirmedMatrixTestRecordPreviewStep(
                sequence=2,
                raw_token="2",
                test_item="LLCR",
                section="6.2",
                method="EIA-364-23",
                condition="20mV max",
                requirement="Initial ≤0.25mΩ",
            ),
        ),
    )
    group2 = ConfirmedMatrixTestRecordPreviewGroup(
        group_key="g2",
        group_label="Group 2",
        sample_quantity_expression="3",
        step_count=2,
        steps=(
            ConfirmedMatrixTestRecordPreviewStep(
                sequence=1,
                raw_token="1",
                test_item="Visual Examination",
                section="6.1",
                method="EIA-364-18",
                condition="10x",
                requirement="No detrimental condition",
            ),
            ConfirmedMatrixTestRecordPreviewStep(
                sequence=4,
                raw_token="4",
                test_item="LLCR",
                section="6.2",
                method="EIA-364-23",
                condition="20mV max",
                requirement="ΔR ≤0.17mΩ",
            ),
        ),
    )
    return TestReportDraftData(
        project_id="P1",
        report_number="DL-2026-05-011",
        product_name="Coolpower HDF",
        test_description="qualification testing",
        applicable_specification="GS-12-2113 Rev.7",
        received_samples_date="2026-05-20",
        start_test_date="2025-12-05",
        finish_test_date="2026-03-03",
        description_part_number="10179696-0001LF",
        requestor="mp.cao@example.test",
        project_leader="Even Yang",
        confirmed_matrix_id="cmv-1",
        groups=(group1, group2),
        generated_on=date(2026, 8, 28),
        sample_rows=(
            ProjectBasicInformationSampleRow(
                product_name="Pin",
                part_number="PN-PIN",
                lot_or_traceability="202510",
                material="C1100",
                plating="Ag",
                lubricant="No",
                housing_material="NA",
                row_index=0,
            ),
            ProjectBasicInformationSampleRow(
                product_name="Socket",
                part_number="PN-SOCKET",
                lot_or_traceability="202511",
                material="C19010",
                plating="Au",
                lubricant="Yes",
                housing_material="LCP",
                row_index=1,
            ),
        ),
    )


def _step(
    sequence: int,
    test_item: str,
    requirement: str,
) -> ConfirmedMatrixTestRecordPreviewStep:
    return ConfirmedMatrixTestRecordPreviewStep(
        sequence=sequence,
        raw_token=str(sequence),
        test_item=test_item,
        section="6.1",
        method="EIA-364",
        condition="Condition",
        requirement=requirement,
    )


def _llcr_dataset() -> ResultDatasetRevision:
    measurement = LlcrMeasurement(
        1, "SIG1", Decimal("0.198"), "mΩ", "SIG", "K10",
        Decimal("0.248"), "mΩ", "D10",
    )
    entry = LlcrResultEntry(
        result_id="group-1:row-llcr:2",
        confirmed_group_id="group-1",
        group_label="1",
        confirmed_row_id="row-llcr",
        matrix_step_sequence=2,
        matrix_step_token="2",
        stage="initial",
        stage_label="Initial LLCR",
        requirement="Initial ≤0.25mΩ",
        requirement_comparator="<=",
        requirement_limit=Decimal("0.25"),
        requirement_unit="mΩ",
        measurements=(measurement, replace(measurement, sample_index=2, value=Decimal("0.158"),
                                           source_cell="L10", raw_value=Decimal("0.208"), raw_source_cell="E10")),
        summary_min=Decimal("0.158"),
        summary_max=Decimal("0.198"),
        summary_average=Decimal("0.178"),
        provisional_outcome="pass",
        confirmed_outcome="pass",
        source_range="SIG!K10:L10",
    )
    return ResultDatasetRevision(
        dataset_id="dataset-1",
        dataset_type="llcr",
        revision=1,
        project_id="P1",
        confirmed_matrix_id="cmv-1",
        confirmed_matrix_revision=1,
        source=ResultDatasetSourceIdentity("LLCR.xlsx", "a" * 64, 100),
        imported_at="2026-08-29T08:00:00Z",
        imported_by="Even Yang",
        confirmed_at="2026-08-29T08:01:00Z",
        confirmed_by="Even Yang",
        parser_profile_version="connlab-llcr-macro-v1",
        validation_status="confirmed",
        payload=LlcrDatasetPayload(
            (entry,),
            (
                LlcrSummaryRow(
                    group_label="1",
                    stage_label="Initial LLCR",
                    summary_min=entry.summary_min,
                    summary_max=entry.summary_max,
                    summary_average=entry.summary_average,
                    summary_stdev=Decimal("0.0282842712474619"),
                    source_row=3,
                    fill_color=None,
                ),
            ),
        ),
    )


def _llcr_readings(entry, values, row=3):
    values = tuple(map(Decimal, values))
    measurements = tuple(replace(entry.measurements[0], sample_index=i, value=value,
                                 source_cell=f"K{10 + i}", raw_value=None, raw_source_cell="")
                         for i, value in enumerate(values, 1))
    entry = replace(entry, measurements=measurements, summary_min=min(values),
                    summary_max=max(values), summary_average=mean(values))
    return entry, LlcrSummaryRow(
        entry.group_label, entry.stage_label, min(values), max(values), mean(values), stdev(values),
        source_row=row, fill_color="FFFFCC" if row == 4 else None,
    )


def _two_stage_llcr():
    # The two-row layout needs a corresponding body target and readings for each row.
    report, dataset = _report(), _llcr_dataset()
    group = report.groups[0]
    step = replace(group.steps[-1], sequence=3, raw_token="3", requirement="Final ≤0.25mΩ")
    group = replace(group, step_count=3, steps=(*group.steps, step))
    final = replace(dataset.payload.entries[0], result_id="group-1:row-llcr:3",
                    matrix_step_sequence=3, matrix_step_token="3", stage_label="Final LLCR",
                    requirement=step.requirement)
    final, summary = _llcr_readings(final, ("0.013", "0.021", "0.031", "0.036", "0.039"), row=4)
    payload = LlcrDatasetPayload((*dataset.payload.entries, final), (*dataset.payload.summary_rows, summary))
    return replace(report, groups=(group, *report.groups[1:])), replace(dataset, payload=payload)


def _result_tables(document):
    headers = ["Step", "Test", "Requirement", "Step Description", "Result", "Comment"]
    return [
        table
        for table in document.tables
        if [cell.text for cell in table.rows[0].cells] == headers
    ]


def _appendix_a_table(document):
    return next(
        table
        for table in document.tables
        if len(table.rows) >= 2
        and len(table.columns) == 6
        and table.cell(0, 0).text == "Test Step"
        and table.cell(0, 2).text == "Statistics"
    )


def _body_index(document, element) -> int:
    return list(document.element.body.iterchildren()).index(element)


def _add_direct_cell_borders(cell) -> None:
    borders = OxmlElement("w:tcBorders")
    for edge_name in ("top", "left", "bottom", "right", "insideH", "insideV"):
        edge = OxmlElement(f"w:{edge_name}")
        edge.set(qn("w:val"), "single")
        edge.set(qn("w:sz"), "4")
        borders.append(edge)
    cell._tc.get_or_add_tcPr().append(borders)


def _cell_fill(cell) -> str | None:
    shading = cell._tc.get_or_add_tcPr().find(qn("w:shd"))
    return shading.get(qn("w:fill")) if shading is not None else None


def _set_cell_runs(cell, *values: str) -> None:
    paragraph = cell.paragraphs[0]
    for run in list(paragraph.runs):
        paragraph._p.remove(run._r)
    for value in values:
        paragraph.add_run(value)


def _set_fixture_table_geometry(table, widths: tuple[int, ...]) -> None:
    table.autofit = False
    table_width = table._tbl.tblPr.find(qn("w:tblW"))
    assert table_width is not None
    table_width.set(qn("w:type"), "dxa")
    table_width.set(qn("w:w"), str(sum(widths)))
    for column, width in zip(
        table._tbl.tblGrid.gridCol_lst,
        widths,
        strict=True,
    ):
        column.set(qn("w:w"), str(width))
    for row in table.rows:
        for cell, width in zip(row.cells, widths, strict=True):
            cell._tc.tcPr.tcW.set(qn("w:type"), "dxa")
            cell._tc.tcPr.tcW.set(qn("w:w"), str(width))
