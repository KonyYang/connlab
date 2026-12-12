"""Matrix revisions are applied to the selected Word copy, preserving reviewed evidence."""
from dataclasses import replace
from io import BytesIO
import json

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from backend.infrastructure.office.report_authoring.matrix_sync import sync_matrix
from tests.unit.test_test_report_document_gateway import _build_template, _report


def apply_defaults(doc, template, report, **options):
    original = doc.element.xml
    changes, warnings = sync_matrix(doc, template, report, **options)
    assert doc.element.xml == original
    selected = {item["id"] for item in changes if item["default"]}
    sync_matrix(doc, template, report, selected, **options)
    return changes, warnings


def results(doc):
    return [table for table in doc.tables if table.cell(0, 0).text == "Step"]


def test_start_early_then_fill_confirmed_matrix_without_template_results(tmp_path):
    template = _build_template(tmp_path / "template.docx")
    doc = Document(template)
    doc.tables[3].cell(1, 4).text = "Example result"
    report = _report()
    sync_matrix(doc, Document(template), replace(report, groups=()), set(), initial=True)
    assert "Group # Test Results" not in doc.element.xml
    assert "Example result" not in doc.element.xml
    assert all(f"{number}. TEST" in doc.element.xml for number in (4, 5, 6))
    apply_defaults(doc, Document(template), report)
    assert doc.tables[1].cell(1, 2).text == "2"
    assert doc.tables[2].cell(1, 1).text == "EIA-364-18"
    assert len(results(doc)) == 2
    for table in results(doc):
        for row in table.rows[1:]:
            assert [cell.text for cell in row.cells[-2:]] == ["", ""]
    stream = BytesIO()
    doc.save(stream)
    reread = Document(stream)
    assert sync_matrix(reread, Document(template), report) == ([], [])


def test_report_rows_use_complete_confirmed_matrix_step_identifiers(tmp_path):
    template = Document(_build_template(tmp_path / 'template.docx'))
    doc = Document(_build_template(tmp_path / 'report.docx'))
    report = _report()
    group = report.groups[0]
    steps = tuple(replace(group.steps[0], sequence=10, raw_token='10', suffix_note=suffix)
                  for suffix in (None, '(a)', '(b)'))
    report = replace(report, groups=(replace(group, steps=steps, step_count=3),))
    apply_defaults(doc, template, report, initial=True)
    tables = results(doc)
    assert len(tables) == 1
    assert [r.cells[0].text for r in tables[0].rows[1:]] == ['10', '10(a)', '10(b)']
    assert sync_matrix(doc, template, report) == ([], [])


def test_add_group_and_step_without_losing_formatted_result_or_handwritten_notes(tmp_path):
    template = _build_template(tmp_path / "template.docx")
    doc = Document(template)
    report = _report()
    first = report.groups[0]
    early = replace(report, groups=(replace(first, steps=first.steps[:1], step_count=1),))
    apply_defaults(doc, Document(template), early, initial=True)
    row = results(doc)[0].rows[1]
    row.cells[4].paragraphs[0].add_run("Reviewed observation").bold = True
    bookmark = OxmlElement("w:bookmarkStart")
    bookmark.set(qn("w:name"), "measurement")
    bookmark.set(qn("w:id"), "321")
    row.cells[4].paragraphs[0]._p.insert(0, bookmark)
    row.cells[5].text = "Pass"
    original = row._tr.xml
    doc.add_paragraph("Manual appendix")
    changes, _ = sync_matrix(doc, Document(template), report)
    sync_matrix(doc, Document(template), report, {change["id"] for change in changes})
    assert results(doc)[0].rows[1]._tr.xml == original
    assert len(results(doc)) == 2
    assert results(doc)[0].cell(2, 4).text == ""
    assert doc.paragraphs[-1].text == "Manual appendix"


def test_changed_step_and_retired_group_require_explicit_decisions(tmp_path):
    template = _build_template(tmp_path / "template.docx")
    doc = Document(template)
    report = _report()
    apply_defaults(doc, Document(template), report, initial=True)
    results(doc)[0].cell(1, 4).text = "Old observation"
    results(doc)[1].cell(1, 4).text = "Retired observation"
    first = report.groups[0]
    revised = replace(report, groups=(replace(first, steps=(
        replace(first.steps[0], test_item="Temperature rise"), first.steps[1])),))
    changes, warnings = apply_defaults(doc, Document(template), revised)
    assert any("Group 1" in item for item in warnings)
    assert "Old observation" in doc.element.xml and "Retired observation" in doc.element.xml
    assert any("Retired observation" in change["current"] for change in changes)
    variables = OxmlElement("w:docVars")
    forces = OxmlElement("w:docVar")
    forces.set(qn("w:name"), "ConnLabStepForces")
    kept = json.dumps(["1", "2", "mating"])
    forces.set(qn("w:val"), json.dumps({kept: "keep", json.dumps(["Group 1", "1", "mating"]): "old"}))
    variables.append(forces)
    doc.settings.element.append(variables)
    removed = []
    sync_matrix(doc, Document(template), revised, {change["id"] for change in changes}, invalidated_steps=removed)
    assert json.loads(forces.get(qn("w:val"))) == {kept: "keep"}
    assert removed == [
        {"group_label": "1", "step_token": "1"},
        {"group_label": "2", "step_token": "1"},
        {"group_label": "2", "step_token": "4"},
    ]
    assert len(results(doc)) == 1
    assert results(doc)[0].cell(1, 1).text == "Temperature rise"
    assert results(doc)[0].cell(1, 4).text == ""
    assert "Retired observation" not in doc.element.xml

def test_reorder_groups_and_steps_keeps_results_with_their_original_labels(tmp_path):
    template = _build_template(tmp_path / "template.docx")
    doc = Document(template)
    report = _report()
    apply_defaults(doc, Document(template), report, initial=True)
    results(doc)[0].cell(1, 4).text = "Verified with Group 1 Step 1"
    first, second = report.groups
    revised = replace(report, groups=(second, replace(first, steps=first.steps[::-1])))
    changes, _ = sync_matrix(doc, Document(template), revised)
    sync_matrix(doc, Document(template), revised, {change["id"] for change in changes})
    headings = [p.text for p in doc.paragraphs if p.text.startswith("Group ")]
    assert headings == ["Group 2 Test Results", "Group 1 Test Results"]
    assert results(doc)[1].cell(2, 4).text == "Verified with Group 1 Step 1"
    assert sync_matrix(doc, Document(template), revised) == ([], [])


def test_method_change_requires_review_and_duplicate_step_never_gets_guessed(tmp_path):
    template = _build_template(tmp_path / "template.docx")
    doc = Document(template)
    report = _report()
    apply_defaults(doc, Document(template), report, initial=True)
    first, second = report.groups
    edited = replace(first, steps=(replace(first.steps[0], method="New method"), first.steps[1]))
    revised = replace(report, groups=(edited, second))
    results(doc)[0].cell(1, 4).text = "Measured"
    results(doc)[1].cell(2, 0).text = "1"
    changes, warnings = apply_defaults(doc, Document(template), revised)
    assert any("method changed" in item["label"] and not item["default"] for item in changes)
    assert any("Group 2" in warning and "repeated" in warning for warning in warnings)
    assert results(doc)[0].cell(1, 4).text == "Measured"
    assert results(doc)[1].cell(2, 0).text == "1"


def test_report_without_template_keeps_its_existing_content(tmp_path):
    doc = Document(_build_template(tmp_path / "template.docx"))
    original = doc.element.xml
    changes, warnings = sync_matrix(doc, None, _report(), set())
    assert not changes and warnings
    assert doc.element.xml == original


def test_method_update_cannot_hide_unresolved_result_replacement(tmp_path):
    template = _build_template(tmp_path / "template.docx")
    doc = Document(template)
    report = _report()
    apply_defaults(doc, Document(template), report, initial=True)
    first, second = report.groups
    revised = replace(report, groups=(replace(first, steps=(
        replace(first.steps[0], method="New method"), first.steps[1])), second))
    results(doc)[0].cell(1, 4).text = "Measured with previous method"
    original = doc.element.xml
    changes, _ = sync_matrix(doc, Document(template), revised)
    method = next(row["id"] for row in changes if row["label"].startswith("5."))
    with pytest.raises(ValueError, match="Group 1 / Step 1"):
        sync_matrix(doc, Document(template), revised, {method})
    assert doc.element.xml == original
    assert sync_matrix(doc, Document(template), revised)[0] == changes
    removed = []
    sync_matrix(doc, Document(template), revised, {row["id"] for row in changes}, invalidated_steps=removed)
    assert removed == [{"group_label": "1", "step_token": "1"}]
    assert "Measured with previous method" not in doc.element.xml
    assert sync_matrix(doc, Document(template), revised) == ([], [])


def test_collapsing_two_methods_requires_review_of_both_indistinguishable_rows(tmp_path):
    template = _build_template(tmp_path / "template.docx")
    doc = Document(template)
    report = _report()
    first, second = report.groups
    old = replace(report, groups=(replace(first, steps=(
        replace(first.steps[0], method="Alternate method"), first.steps[1])), second))
    apply_defaults(doc, Document(template), old, initial=True)
    for table in results(doc):
        table.cell(1, 4).text = "Old reading"
        table.cell(2, 4).text = "Independent LLCR"
    changes, _ = apply_defaults(doc, Document(template), report)
    method = next(row["id"] for row in changes if row["label"].startswith("5."))
    affected = [row for row in changes if "Old reading" in row["current"]]
    assert len(affected) == 2 and all(not row["default"] for row in affected)
    assert all(table.cell(1, 4).text == "Old reading" for table in results(doc))
    with pytest.raises(ValueError, match="Group 2 / Step 1"):
        sync_matrix(doc, Document(template), report, {method, affected[0]["id"]})
    removed = []
    sync_matrix(doc, Document(template), report, {row["id"] for row in changes}, invalidated_steps=removed)
    assert removed == [{"group_label": group, "step_token": "1"} for group in ("1", "2")]
    assert all(table.cell(1, 4).text == "" and table.cell(2, 4).text == "Independent LLCR"
               for table in results(doc))
    assert sync_matrix(doc, Document(template), report) == ([], [])
