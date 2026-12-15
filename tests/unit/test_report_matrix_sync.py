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


def test_generated_summary_headers_repeat_and_ordinary_description_stays_together(tmp_path):
    template = Document(_build_template(tmp_path / "template.docx"))
    doc = Document(_build_template(tmp_path / "report.docx"))
    apply_defaults(doc, template, _report(), initial=True)
    description, methods = doc.tables[1:3]
    for table, count in ((description, 2), (methods, 1)):
        assert len(table._tbl.xpath("./w:tr/w:trPr/w:tblHeader")) == count
        assert table._tbl.xpath("./w:tr[2]/w:trPr/w:cantSplit")
    assert all(row.cells[0].paragraphs[0].paragraph_format.keep_with_next
               for row in description.rows[:-1])
    assert not description.rows[-1].cells[0].paragraphs[0].paragraph_format.keep_with_next


@pytest.mark.parametrize("heading", ["Test Sequence", "Group 1\nTest Sequence"])
def test_single_group_flat_table_compares_first_step_without_replacing_table(tmp_path, heading):
    template = Document(_build_template(tmp_path / "template.docx"))
    doc = Document(_build_template(tmp_path / "report.docx"))
    report = replace(_report(), groups=_report().groups[:1])
    apply_defaults(doc, template, report, initial=True)
    previous = doc.tables[1]._tbl
    flat = doc.add_table(4, 2)
    for row, values in zip(flat.rows, [("Test Items", heading), ("Visual Examination", "1, 5"),
                                      ("LLCR", "2"), ("Samples Size(sets)", "5")]):
        for cell, value in zip(row.cells, values):
            cell.text = value
    previous.getparent().replace(previous, flat._tbl)
    changes, _ = sync_matrix(doc, template, report)
    change, = changes
    field, = change["fields"]
    assert (field["id"], field["current"], field["proposed"]) == ("matrix:4:r1:c1", "1, 5", "1")
    sync_matrix(doc, template, report, {field["id"]})
    assert [row.cells[1].text for row in flat.rows] == [heading, "1", "2", "5"]


def test_single_group_without_explicit_group_does_not_match_multiple_groups(tmp_path):
    template = Document(_build_template(tmp_path / "template.docx"))
    doc = Document(_build_template(tmp_path / "report.docx"))
    report = _report()
    apply_defaults(doc, template, report, initial=True)
    previous = doc.tables[1]._tbl
    flat = doc.add_table(2, 2)
    flat.cell(0, 0).text = "Test Items"
    flat.cell(0, 1).text = "Test Sequence"
    flat.cell(1, 0).text = "Visual Examination"
    flat.cell(1, 1).text = "1"
    previous.getparent().replace(previous, flat._tbl)
    original = flat._tbl.xml
    issues = []
    changes, _ = sync_matrix(doc, template, report, {"matrix:4"}, blocking_issues=issues)
    assert any(issue["chapter"] == 4 for issue in issues)
    assert not any(item["id"] == "matrix:4" for item in changes)
    assert doc.tables[1]._tbl.xml == original


def test_two_sequence_systems_cannot_be_rebuilt_by_single_matrix(tmp_path):
    template = Document(_build_template(tmp_path / "template.docx"))
    doc = Document(_build_template(tmp_path / "report.docx"))
    report = _report()
    apply_defaults(doc, template, report, initial=True)
    other = doc.add_table(2, 2)
    other.cell(0, 0).text = "Test Item"
    other.cell(0, 1).text = "Test Group according to USCAR-2"
    other.cell(1, 1).text = "J"
    doc.tables[1]._tbl.addnext(other._tbl)
    doc.tables[1].cell(2, 1).text = "3"
    original = doc.element.xml
    issues = []
    changes, _ = sync_matrix(doc, template, report, {"matrix:4"}, blocking_issues=issues)
    assert any(issue["chapter"] == 4 for issue in issues)
    assert not any(c["id"] == "matrix:4" for c in changes)
    assert doc.element.xml == original


def test_linked_sequence_footnotes_survive_real_adjustment_without_false_change(tmp_path):
    template = Document(_build_template(tmp_path / "template.docx"))
    doc = Document(_build_template(tmp_path / "report.docx"))
    report = _report()
    apply_defaults(doc, template, report, initial=True)
    table = doc.tables[1]
    table.cell(1, 1).text = "1*"
    table.cell(-1, 1).text = "5*"
    note = doc.add_paragraph("*. Confirmed sample selection")
    table._tbl.addnext(note._p)
    assert sync_matrix(doc, template, report) == ([], [])
    table.cell(-1, 1).text = "3+2*"
    changes, _ = sync_matrix(doc, template, report)
    change, = changes
    field, = change["fields"]
    assert field["blocking"] and field["proposed"] == "5*"
    sync_matrix(doc, template, report, {field["id"]})
    assert table.cell(-1, 1).text == "5*"
    assert table.cell(1, 1).text == "1*"
    assert note.text == "*. Confirmed sample selection"


def test_final_revisions_and_native_exponents_participate_in_matrix_comparison(tmp_path):
    template = Document(_build_template(tmp_path / "template.docx"))
    doc = Document(_build_template(tmp_path / "report.docx"))
    report = _report()
    apply_defaults(doc, template, report, initial=True)
    methods = doc.tables[2]
    cell = methods.cell(1, 1)
    p = cell.paragraphs[0]
    ins = OxmlElement("w:ins")
    ins.append(p.runs[0]._r)
    p._p.append(ins)
    old = doc.add_table(1, 4)
    for c, title in zip(old.rows[0].cells, methods.rows[0].cells):
        c.text = title.text
    old.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:del"))
    methods._tbl.addnext(old._tbl)
    assert sync_matrix(doc, template, report) == ([], [])
    requirement = methods.cell(1, 3)
    requirement.text = "0.1×10"
    p = requirement.paragraphs[0]
    p.add_run("6").font.superscript = True
    p.add_run(" nA")
    changes, _ = sync_matrix(doc, template, report)
    change, = changes
    field, = change["fields"]
    assert field["current"] == "0.1×10⁶ nA"
    assert old._tbl.getparent() is not None


@pytest.mark.parametrize("column", [0, 1, 2, 3])
def test_linked_method_marker_is_not_a_plan_or_result_change(tmp_path, column):
    template = Document(_build_template(tmp_path / "template.docx"))
    doc = Document(_build_template(tmp_path / "report.docx"))
    report = _report()
    apply_defaults(doc, template, report, initial=True)
    methods = doc.tables[2]
    methods.cell(1, column).paragraphs[0].add_run("*").font.superscript = True
    methods._tbl.addnext(doc.add_paragraph("*. Only for group 1.")._p)
    results(doc)[0].cell(1, 4).text = "Existing evidence"
    assert sync_matrix(doc, template, report) == ([], [])


def test_method_requirement_adoption_retains_link_and_refuses_unsafe_layout_change(tmp_path):
    template = Document(_build_template(tmp_path / "template.docx"))
    doc = Document(_build_template(tmp_path / "report.docx"))
    report = _report()
    group = report.groups[0]
    group = replace(group, steps=(replace(group.steps[0], requirement="0.2 N"), *group.steps[1:]))
    report = replace(report, groups=(group,))
    apply_defaults(doc, template, report, initial=True)
    methods = doc.tables[2]
    methods.cell(1, 3).text = "0.1 N"
    methods.cell(1, 3).paragraphs[0].add_run("*").font.superscript = True
    note = doc.add_paragraph("*. Only for group 1.")
    methods._tbl.addnext(note._p)
    changes, _ = sync_matrix(doc, template, report)
    change, = changes
    field, = change["fields"]
    assert field["id"] == "matrix:5:r1:c3" and field["proposed"] == "0.2 N*"
    assert "0.2 N*" in change["proposed"]
    sync_matrix(doc, template, report, {field["id"]})
    saved = methods.cell(1, 3)
    assert saved.text == "0.2 N*" and saved.paragraphs[0].runs[-1].font.superscript
    assert sync_matrix(doc, template, report) == ([], [])
    methods.cell(2, 0).text = "Manual procedure"
    original = methods._tbl.xml
    issues = []
    changed, _ = sync_matrix(doc, template, report, {"matrix:5"}, blocking_issues=issues)
    assert not any(item["id"] == "matrix:5" for item in changed)
    assert any(item["chapter"] == 5 and "linked" in item["message"] for item in issues)
    assert doc.tables[2]._tbl.xml == original
    assert methods._tbl.getnext().text == note.text


def test_import_methods_never_transfers_or_detaches_footnotes(tmp_path):
    from backend.infrastructure.office.report_authoring.project_word import prepare_word
    from tests.unit.report_authoring.test_project_word import apply

    template = _build_template(tmp_path / "template.docx")
    current, reference, target = (tmp_path / name for name in ("current.docx", "old.docx", "updated.docx"))
    report = _report()
    apply(template, template, current, report, "standard")
    doc = Document(current)
    methods = doc.tables[2]
    methods.cell(1, 1).text = "Historical procedure#"
    methods.cell(1, 2).text = "Other condition"
    methods.cell(1, 3).text = "Other requirement"
    methods._tbl.addnext(doc.add_paragraph("#. Historical group only.")._p)
    doc.save(reference)
    doc = Document(current)
    methods = doc.tables[2]
    methods.cell(1, 3).text = "0.2 N*"
    methods._tbl.addnext(doc.add_paragraph("*. Current group only.")._p)
    doc.save(current)
    preview = prepare_word(current, template, None, report, "import", None, {}, reference=reference)
    fields = {item["id"] for item in preview["changes"] if item["id"].startswith("reuse.method.1.")}
    assert fields == {"reuse.method.1.2"}
    assert not any("Historical group only" in str(item) for item in preview["changes"])
    prepare_word(current, template, target, report, "import", fields, {}, reference=reference)
    updated = Document(target)
    assert updated.tables[2].cell(1, 3).text == "0.2 N*"
    assert updated.tables[2].cell(1, 2).text == "Other condition"
    assert "Current group only" in updated.element.xml and "Historical group only" not in updated.element.xml
    similar = prepare_word(reference, template, None, report, "similar", None, {})
    assert not any("Historical procedure#" in str(item) for item in similar["changes"])
