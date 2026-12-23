"""Exercise full Application Form tables through the native DOCX writer."""

from docx import Document
import pytest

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

    with pytest.raises(ValueError, match="field location not found: project_leader"):
        WordDocumentGateway().write_application_form_fields(path, {
            "product_description": "Confirmed connector", "project_leader": "New Assignee",
        }, sample_rows=())

    result = WordDocumentGateway().write_application_form_fields(
        path, {"product_description": "Confirmed connector"}, sample_rows=(),
    )
    output = Document(path)
    assert [cell.text for cell in output.tables[0].rows[0].cells] == ["Product Name", "Part Number"]
    assert output.tables[1].cell(0, 1).text == "Previous Signer"
    assert result.warnings == ("Application Form field location not found: product_description",)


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


@pytest.mark.parametrize("rows, failure", [
    ([], "field location not found: lab"),
    ([["Lab Performing the Tests", "First"], ["Lab Performing the Tests", "Second"]], "field location is ambiguous: lab"),
])
def test_full_form_never_publishes_if_section_two_target_cannot_be_proven(tmp_path, rows, failure):
    path = tmp_path / "application.docx"
    document = Document()
    _table(document, [["Lab Performing the Tests", "Earlier reference"]])
    document.add_paragraph("Section 2")
    _table(document, rows or [["Unrelated field", "Value"]])
    document.save(path)
    before = path.read_bytes()

    with pytest.raises(ValueError, match=f"Section 2 {failure}"):
        WordDocumentGateway().write_application_form_fields(path, {"lab": "New laboratory"}, sample_rows=())

    assert path.read_bytes() == before
