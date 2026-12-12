from dataclasses import replace

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
import pytest

from backend.infrastructure.office.report_authoring.matrix_sync import sync_matrix
from tests.unit.report_authoring.test_matrix_sync_fields import preview, working
from tests.unit.test_report_matrix_sync import results


@pytest.mark.parametrize("flat", [True, False], ids=["EK200-style", "EK500-style"])
def test_sequence_updates_one_historical_cell_and_preserves_word_layout(working, flat):
    doc, template, report = working
    sequence = doc.tables[1]
    if flat:
        sequence._tbl.remove(sequence._tbl.tr_lst[0])
        cell = sequence._tbl.tr_lst[0].tc_lst[0]
        cell.tcPr.remove(cell.tcPr.find(qn("w:vMerge")))
        sequence.cell(0, 0).text = "Test Items"
    else:
        sequence.cell(0, 0).text = "Test"
    sequence.cell(-1, 0).text = "Sample size(sets)"
    before_header = sequence._tbl.tr_lst[0].xml
    sequence.cell(-1, 2).text = "Manual quantity"
    revised = replace(report, groups=(replace(report.groups[0], sample_quantity_expression="6"), report.groups[1]))
    changes, _ = preview(doc, template, revised)
    [quantity] = [field for field in changes["matrix:4"]["fields"] if field["proposed"] == "6"]
    assert "Group 1" in quantity["label"]
    before_other = sequence.cell(-1, 2)._tc.xml
    sync_matrix(doc, template, revised, {quantity["id"]})
    assert sequence._tbl.tr_lst[0].xml == before_header
    assert sequence.cell(-1, 0).text == "Sample size(sets)"
    assert sequence.cell(-1, 1).text == "6"
    assert sequence.cell(-1, 2)._tc.xml == before_other


def test_condition_comparison_names_the_specific_protected_result(working):
    doc, template, report = working
    second_result = results(doc)[1]
    second_result.cell(2, 4).text = "Existing LLCR evidence"
    second_result.cell(2, 4).paragraphs[0]._p.append(OxmlElement("w:ins"))
    first, second = report.groups
    revised = replace(report, groups=(first, replace(second, steps=(
        second.steps[0], replace(second.steps[1], condition="Changed LLCR condition"),
    ))))
    changes, warnings = preview(doc, template, revised)
    linked = [message for message in warnings if "Chapter 5 method or condition differs" in message]
    assert len(linked) == 1 and "Group 2 / Step 4 (LLCR:" in linked[0]
    assert changes["matrix:5"]
    before = doc.element.xml
    with pytest.raises(ValueError, match="Group 2 / Step 4"):
        sync_matrix(doc, template, revised, {"matrix:5"})
    assert doc.element.xml == before


def test_reordered_groups_are_visible_in_the_chapter_four_comparison(working):
    doc, template, report = working
    revised = replace(report, groups=tuple(reversed(report.groups)))
    changes, _ = preview(doc, template, revised)
    assert "matrix:4" in changes
    sync_matrix(doc, template, revised, {"matrix:4"})
    assert [cell.text for cell in doc.tables[1].rows[1].cells[1:]] == ["2", "1"]
