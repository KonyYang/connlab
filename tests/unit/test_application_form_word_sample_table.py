"""Exercise full Application Form tables through the native DOCX writer."""

from docx import Document
import pytest

from backend.infrastructure.office.models import WordApplicationFormIssue, WordApplicationFormReplayRequired
from backend.infrastructure.office import word_document_gateway
from backend.infrastructure.office.word_document_gateway import WordDocumentGateway


def _table(document, rows):
    table = document.add_table(rows=len(rows), cols=len(rows[0]))
    for row, values in zip(table.rows, rows):
        for cell, value in zip(row.cells, values):
            cell.text = value
    return table


def _sample(**updates):
    return {
        "product_name": "Confirmed connector", "part_number": "P-201", "revision": "B",
        "lot_or_traceability": "New lot", "material": "", "plating": "", "lubricant": "",
        "housing_material": "", "quantity": "2", **updates,
    }


def test_full_form_writes_combined_samples_and_parallel_tests_and_specs(tmp_path):
    path = tmp_path / "application.docx"
    document = Document()
    _table(document, [["Project Type", "Legacy Project", "Requested By", "Legacy Requester"]])
    _table(document, [["Test Type", "Sample Status"], ["Legacy Test", "Legacy Status"]])
    _table(document, [
        ["Product Name", "Part Number / Revision", "Traceability Manufacturing Lot Info", "Quantity", "Notes"],
        ["Old one", "P-101 / A", "Old lot", "1", "Keep this note"],
        ["Old two", "P-102 / A", "Old lot", "1", ""],
    ])
    _table(document, [
        ["Tests to be Performed", "Applicable Specifications"],
        ["Old test one", "Old spec one"],
        ["Old test two", "Old spec two"],
    ])
    _table(document, [["Test Results", "Test Complete Date"], ["", ""]])
    document.save(path)
    old_request = ("New Project", "New Requester")
    result = WordDocumentGateway().write_application_form_fields(path, {
        "project_type": old_request[0], "requested_by": old_request[1], "test_type": "New Test",
        "test_sample_status": "New Status", "test_item": "Heat test\nInspection",
        "applicable_specifications": "Specification one", "test_result": "Pass",
    }, sample_rows=(_sample(),))
    reopened = Document(path)
    assert [c.text for c in reopened.tables[0].rows[0].cells] == [
        "Project Type", "New Project", "Requested By", "New Requester",
    ]
    assert [c.text for c in reopened.tables[1].rows[1].cells] == ["New Test", "New Status"]
    assert [c.text for c in reopened.tables[2].rows[1].cells] == [
        "Confirmed connector", "P-201 / B", "New lot", "2", "Keep this note",
    ]
    assert [c.text for c in reopened.tables[2].rows[2].cells] == ["", "", "", "", ""]
    assert [c.text for c in reopened.tables[3].rows[1].cells] == ["Heat test", "Specification one"]
    assert [c.text for c in reopened.tables[3].rows[2].cells] == ["Inspection", ""]
    assert reopened.tables[4].cell(0, 1).text == "Test Complete Date"
    assert result.warnings == ("Application Form field location not found: test_result",)


@pytest.mark.parametrize("rows,error", [
    ((_sample(), _sample()), "table has 1 rows for 2 confirmed rows"),
    ((_sample(lubricant="Unavailable column"),), "no column for a confirmed sample field"),
])
def test_word_with_unrepresentable_confirmed_samples_preserves_prior_document(tmp_path, rows, error):
    path = tmp_path / "application.docx"
    document = Document()
    _table(document, [
        ["Product Name", "Part Number / Revision", "Traceability Manufacturing Lot Info", "Quantity"],
        ["Original", "P-101 / A", "Old lot", "1"],
    ])
    document.save(path)
    before = path.read_bytes()

    with pytest.raises(ValueError, match=error):
        WordDocumentGateway().write_application_form_fields(path, {}, sample_rows=rows)

    assert path.read_bytes() == before


def test_full_form_keeps_small_sample_headers_and_personnel_signoff(tmp_path):
    path = tmp_path / "application.docx"
    document = Document()
    _table(document, [["Product Name", "Part Number"]])
    _table(document, [["Tested By", "Previous Signer"]])
    document.save(path)

    result = WordDocumentGateway().write_application_form_fields(path, {
        "product_description": "Confirmed connector", "project_leader": "New Assignee",
    }, sample_rows=())
    output = Document(path)
    assert [cell.text for cell in output.tables[0].rows[0].cells] == ["Product Name", "Part Number"]
    assert output.tables[1].cell(0, 1).text == "Previous Signer"
    assert [issue.field_key for issue in result.issues] == ["product_description", "project_leader"]


_LAB_VALUES = (
    ("lab", "Lab Performing the Tests", "QA Laboratory"),
    ("project_leader", "Lab Personnel Assigned", "QA Personnel"),
    ("received_date", "Date Lab Received Samples", "2026-10-02"),
    ("estimated_completion_date", "Estimated Completion Date", "2026-10-06"),
    ("sample_condition", "Condition of Samples when Received", "Accepted"),
)


@pytest.mark.parametrize("marker", ["paragraph", "merged table", "first row"])
def test_reopened_full_form_contains_confirmed_laboratory_values_under_section_two(tmp_path, marker):
    path = tmp_path / "application.docx"
    document = Document()
    document.add_paragraph("Section 1 to be completed by the requestor")
    lookalike = [[label, "Earlier reference"] for _, label, _ in _LAB_VALUES]
    _table(document, lookalike)
    _table(document, [
        ["Product Name", "Part Number / Revision", "Traceability Manufacturing Lot Info", "Quantity"],
        ["Old product", "P-101 / A", "Old lot", "1"],
    ])
    section_two = "SECTION  2  TO BE COMPLETED BY THE TESTING LABORATORY"
    if marker == "paragraph":
        document.add_paragraph(section_two)
    elif marker == "merged table":
        heading = document.add_table(rows=1, cols=2)
        heading.cell(0, 0).merge(heading.cell(0, 1)).text = section_two
    first_row = [[section_two, ""]] if marker == "first row" else []
    lab = _table(document, first_row + [[label, "Old Section 2 value"] for _, label, _ in _LAB_VALUES])
    if first_row:
        lab.cell(0, 0).merge(lab.cell(0, 1))
    lab_index = len(document.tables) - 1
    _table(document, [
        ["Product Name", "Part Number / Revision", "Traceability Manufacturing Lot Info", "Quantity"],
        ["Lab sample reference", "P-303 / A", "Lab lot", "4"],
    ])
    document.add_paragraph("Section 3: Historical reference")
    _table(document, lookalike)
    document.save(path)

    WordDocumentGateway().write_application_form_fields(
        path, {key: value for key, _, value in _LAB_VALUES}, sample_rows=(_sample(),),
    )

    reopened = Document(path)
    assert [row.cells[1].text for row in reopened.tables[0].rows] == ["Earlier reference"] * 5
    assert [row.cells[1].text for row in reopened.tables[-1].rows] == ["Earlier reference"] * 5
    assert [[cell.text for cell in row.cells] for row in reopened.tables[lab_index].rows[len(first_row):]] == [
        [label, value] for _, label, value in _LAB_VALUES
    ]
    assert reopened.tables[1].cell(1, 0).text == "Confirmed connector"
    assert reopened.tables[lab_index + 1].cell(1, 0).text == "Lab sample reference"


@pytest.mark.parametrize("rows, reason", [
    ([], "No matching editable Word field was found."),
    ([["Lab Performing the Tests", "First"], ["Lab Performing the Tests", "Second"]],
     "The Word field has more than one possible target."),
])
def test_full_form_preserves_missing_or_ambiguous_section_two_target_and_updates_other_fields(tmp_path, rows, reason):
    path = tmp_path / "application.docx"
    document = Document()
    _table(document, [["Lab Performing the Tests", "Earlier reference"]])
    document.add_paragraph("Section 2")
    _table(document, [*rows, ["Lab Personnel Assigned", "Old personnel"]])
    document.save(path)

    result = WordDocumentGateway().write_application_form_fields(
        path, {"lab": "New laboratory", "project_leader": "New personnel"}, sample_rows=(),
    )

    reopened = Document(path)
    assert reopened.tables[0].cell(0, 1).text == "Earlier reference"
    assert [row.cells[1].text for row in reopened.tables[1].rows] == [
        *(row[1] for row in rows), "New personnel",
    ]
    assert result.issues == (WordApplicationFormIssue("lab", reason),)
    assert [change.field_key for change in result.changed_fields] == ["project_leader"]


def test_partial_test_rows_preserve_merged_and_trailing_rows_with_position_and_capacity(tmp_path):
    path = tmp_path / "application.docx"
    document = Document()
    first_plan = _table(document, [
        ["Tests to be Performed", "Applicable Specifications"],
        ["Old test", "Old spec"],
        ["Original merged test", "Original merged spec"],
        ["Already matches", "Keep third spec"],
        ["Old test four", "Keep fourth spec"],
    ])
    first_plan.cell(2, 0).merge(first_plan.cell(2, 1))
    document.save(path)

    result = WordDocumentGateway().write_application_form_fields(path, {
        "test_item": "New test\nSkip merged row\nAlready matches\n\nOut of capacity",
        "applicable_specifications": "New spec\nDo not write this\n",
    }, sample_rows=())

    rows = [[cell.text for cell in row.cells] for row in Document(path).tables[0].rows]
    assert rows[1] == ["New test", "New spec"]
    assert rows[2] == ["Original merged test\nOriginal merged spec"] * 2
    assert rows[3] == ["Already matches", "Keep third spec"]
    assert rows[4] == ["Old test four", "Keep fourth spec"]
    assert (result.updated_rows, result.unchanged_rows) == (1, 1)
    assert result.updated_row_numbers == (1,)
    assert result.unchanged_row_numbers == (3,)
    assert [issue.row_number for issue in result.issues] == [2, 5]
    assert {issue.field_key for issue in result.issues} == {"tests_and_specifications"}



def test_paired_requirements_keep_cell_content_and_report_unmatched_word_rows(tmp_path):
    from backend.domain.test_requirement import TestRequirementRow as RequirementRow

    path = tmp_path / "application.docx"
    document = Document()
    _table(document, [
        ["Tests to be Performed", "Applicable Specifications"],
        ["Thermal; cycling Electrical verification", "IEC 62368-1; Annex G"],
        ["Incomplete prior", "Incomplete prior spec"],
        ["Third prior", "Third prior spec"],
        ["Unmatched manual", "Unmatched manual spec"],
        ["", ""],
    ])
    document.save(path)
    first = RequirementRow("Thermal; cycling\nElectrical verification", "IEC 62368-1; Annex G")
    third = RequirementRow("Visual check", "EIA-364")

    writer = WordDocumentGateway()
    result = writer.write_application_form_fields(
        path, {"test_item": "Unpaired projection", "applicable_specifications": "Old scalar"},
        sample_rows=(), test_requirement_rows=(first, RequirementRow("Incomplete test", ""), third),
    )

    rows = [[cell.text for cell in row.cells] for row in Document(path).tables[0].rows[1:]]
    assert rows == [
        [first.tests_to_be_performed, first.applicable_specifications],
        ["Incomplete prior", "Incomplete prior spec"],
        [third.tests_to_be_performed, third.applicable_specifications],
        ["Unmatched manual", "Unmatched manual spec"],
        ["", ""],
    ]
    assert (result.updated_rows, result.unchanged_rows) == (2, 0)
    assert [issue.row_number for issue in result.issues] == [2, 4]

    after_removal = writer.write_application_form_fields(path, {}, sample_rows=(), test_requirement_rows=(first,))
    assert [[cell.text for cell in row.cells] for row in Document(path).tables[0].rows[1:]] == rows
    assert (after_removal.updated_rows, after_removal.unchanged_rows) == (0, 1)
    assert [issue.row_number for issue in after_removal.issues] == [2, 3, 4]


def test_paired_requirements_do_not_write_scalar_lookalikes_without_a_plan_table(tmp_path):
    from backend.domain.test_requirement import TestRequirementRow as RequirementRow

    path = tmp_path / "application.docx"
    document = Document()
    _table(document, [["Tests to be Performed", "Earlier reference"], ["Project Type", "Earlier type"]])
    document.save(path)

    result = WordDocumentGateway().write_application_form_fields(
        path, {"test_item": "Do not overwrite", "project_type": "Qualification"},
        sample_rows=(), test_requirement_rows=(RequirementRow("Tests", "Reference spec"),),
    )

    assert Document(path).tables[0].cell(0, 1).text == "Earlier reference"
    assert Document(path).tables[0].cell(1, 1).text == "Qualification"
    assert [issue.field_key for issue in result.issues] == ["tests_and_specifications"]


def test_partial_plain_docx_replay_retains_both_cells_of_failed_row(tmp_path, monkeypatch):
    path = tmp_path / "application.docx"
    document = Document()
    _table(document, [
        ["Tests to be Performed", "Applicable Specifications"],
        ["Original test", "Original spec"],
        ["Other original test", "Other original spec"],
        ["Trailing test", "Trailing spec"],
    ])
    document.save(path)
    original = path.read_bytes()
    write = word_document_gateway._write_plain_cell

    def refuse_after_writing(cell, value):
        write(cell, "Truncated" if value == "Request first spec" else value)

    monkeypatch.setattr(word_document_gateway, "_write_plain_cell", refuse_after_writing)
    fields = {"test_item": "Request first test\nRequest other test", "applicable_specifications": "Request first spec"}
    with pytest.raises(WordApplicationFormReplayRequired) as replay:
        WordDocumentGateway().write_application_form_fields(path, fields, sample_rows=())

    assert path.read_bytes() == original
    assert replay.value.issue.row_number == 1
    result = WordDocumentGateway().write_application_form_fields(
        path, fields, sample_rows=(), skip_issues=(replay.value.issue, replay.value.issue),
    )
    table = Document(path).tables[0]
    assert [[cell.text for cell in row.cells] for row in table.rows[1:]] == [
        ["Original test", "Original spec"], ["Request other test", "Other original spec"], ["Trailing test", "Trailing spec"],
    ]
    assert result.issues == (replay.value.issue,)
    assert (result.updated_rows, result.unchanged_rows) == (1, 0)


def test_partial_plain_docx_retains_all_rows_when_plan_columns_are_ambiguous(tmp_path):
    path = tmp_path / "application.docx"
    document = Document()
    _table(document, [
        ["Tests to be Performed", "Applicable Specifications", "Applicable Specifications"],
        ["Old test", "Spec A", "Spec B"],
    ])
    document.save(path)

    result = WordDocumentGateway().write_application_form_fields(
        path, {"test_item": "New test", "applicable_specifications": "New spec"}, sample_rows=(),
    )

    assert [cell.text for cell in Document(path).tables[0].rows[1].cells] == ["Old test", "Spec A", "Spec B"]
    assert result.issues == (WordApplicationFormIssue(
        "tests_and_specifications", "The Word tests and specifications table or its columns are ambiguous."
    ),)


def test_partial_plain_docx_deduplicates_personnel_and_site_aliases_but_writes_independent_fields(tmp_path):
    path = tmp_path / "application.docx"
    document = Document()
    _table(document, [["Mfg Site", "Old site", "Business Unit", "Old business unit"]])
    document.add_paragraph("Section 2")
    _table(document, [["Lab Personnel Assigned", "Old personnel"]])
    document.save(path)

    result = WordDocumentGateway().write_application_form_fields(path, {
        "location": "New site", "manufacturing_site": "New site", "business_unit": "New business unit",
        "project_leader": "New personnel", "assigned_personnel": "New personnel",
    }, sample_rows=())

    assert result.issues == ()
    assert [change.field_key for change in result.changed_fields] == ["location", "business_unit", "project_leader"]
    reopened = Document(path)
    assert [cell.text for cell in reopened.tables[0].rows[0].cells] == [
        "Mfg Site", "New site", "Business Unit", "New business unit",
    ]
    assert reopened.tables[1].cell(0, 1).text == "New personnel"


@pytest.mark.parametrize("other_header", ["", "Reference documents"])
def test_partial_document_preserves_incomplete_plan_table_header(tmp_path, other_header):
    path = tmp_path / "application.docx"
    document = Document()
    _table(document, [["Tests to be Performed", other_header], ["Existing test", "Existing reference"]])
    _table(document, [["Business Unit", "Old unit"]])
    document.save(path)

    result = WordDocumentGateway().write_application_form_fields(path, {
        "test_item": "New test", "applicable_specifications": "New spec", "business_unit": "New unit",
    }, sample_rows=())

    reopened = Document(path)
    assert [[cell.text for cell in row.cells] for row in reopened.tables[0].rows] == [
        ["Tests to be Performed", other_header], ["Existing test", "Existing reference"],
    ]
    assert reopened.tables[1].cell(0, 1).text == "New unit"
    assert [issue.field_key for issue in result.issues] == ["tests_and_specifications"]


def test_partial_document_writes_tests_scalar_in_ordinary_label_value_table(tmp_path):
    path = tmp_path / "application.docx"
    document = Document()
    _table(document, [["Tests to be Performed", "Old test"], ["Business Unit", "Old unit"]])
    document.save(path)

    result = WordDocumentGateway().write_application_form_fields(
        path, {"test_item": "New test", "business_unit": "New unit"}, sample_rows=(),
    )

    assert [[cell.text for cell in row.cells] for row in Document(path).tables[0].rows] == [
        ["Tests to be Performed", "New test"], ["Business Unit", "New unit"],
    ]
    assert result.issues == ()
    assert [change.field_key for change in result.changed_fields] == ["test_item", "business_unit"]


@pytest.mark.parametrize("another_project_type", [False, True])
def test_partial_docx_rejects_ltr_cell_shared_with_a_scalar(tmp_path, another_project_type):
    path = tmp_path / "application.docx"
    document = Document()
    _table(document, [["Reference", "Project Type"], ["LTR Number", "Prior value"]])
    if another_project_type:
        _table(document, [["Project Type", "Another prior value"]])
    document.save(path)
    original = path.read_bytes()

    with pytest.raises(ValueError, match="Application Form LTR field location is ambiguous"):
        WordDocumentGateway().write_application_form_fields(
            path, {"ltr_number": "DL-2030-01-001", "project_type": "New type"}, sample_rows=(),
        )

    assert path.read_bytes() == original


@pytest.mark.parametrize("heading_position", ["paragraph", "merged first row"])
def test_partial_docx_preserves_a_titled_custom_sample_table(tmp_path, heading_position):
    path = tmp_path / "application.docx"
    document = Document()
    if heading_position == "paragraph":
        document.add_paragraph("Test Sample Information:")
    heading = [["Test Sample Information", ""]] if heading_position == "merged first row" else []
    sample = _table(document, heading + [["Product Name", "Internal Trace Ref"], ["Hand-entered sample", "AB-12"]])
    if heading:
        sample.cell(0, 0).merge(sample.cell(0, 1))
    _table(document, [["Product Description", "Prior product description"]])
    _table(document, [["Business Unit", "Prior unit"]])
    document.save(path)

    result = WordDocumentGateway().write_application_form_fields(
        path, {"product_description": "New description", "business_unit": "New unit"}, sample_rows=(),
    )

    reopened = Document(path)
    assert [cell.text for cell in reopened.tables[0].rows[len(heading)].cells] == ["Product Name", "Internal Trace Ref"]
    assert [cell.text for cell in reopened.tables[0].rows[len(heading) + 1].cells] == ["Hand-entered sample", "AB-12"]
    assert reopened.tables[1].cell(0, 1).text == "New description"
    assert reopened.tables[2].cell(0, 1).text == "New unit"
    assert result.issues == ()



def test_partial_docx_does_not_treat_sample_content_as_a_section_heading(tmp_path):
    path = tmp_path / "application.docx"
    document = Document()
    document.add_paragraph("Section 1")
    document.add_paragraph("Test Sample Information")
    _table(document, [["Product Name", "Internal Trace Ref"], ["Section 2", ""]])
    _table(document, [["Lab Performing the Tests", "Earlier reference"]])
    document.add_paragraph("Section 2")
    _table(document, [["Lab Performing the Tests", "Prior lab"]])
    document.save(path)

    result = WordDocumentGateway().write_application_form_fields(
        path, {"lab": "New lab"}, sample_rows=(),
    )

    reopened = Document(path)
    assert reopened.tables[0].cell(1, 0).text == "Section 2"
    assert reopened.tables[1].cell(0, 1).text == "Earlier reference"
    assert reopened.tables[2].cell(0, 1).text == "New lab"
    assert result.issues == ()
