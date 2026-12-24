from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from backend.infrastructure.office.word_document_gateway import WordDocumentGateway


def test_word_readback_cannot_certify_a_placeholder_in_the_package(tmp_path, monkeypatch):
    path = tmp_path / "form.docx"
    doc = Document()
    for section, value in ((1, "12/16/2026"), (2, "Click here to enter a date.")):
        doc.add_paragraph(f"SECTION {section}")
        row = doc.add_table(rows=1, cols=2).rows[0]
        row.cells[0].text = "Date Lab Received Samples:"
        cell = row.cells[1]
        cell.text = value
        if section == 2:
            wrapper = OxmlElement("w:sdt")
            props = OxmlElement("w:sdtPr")
            props.append(OxmlElement("w:showingPlcHdr"))
            date = OxmlElement("w:date")
            date.set(qn("w:fullDate"), "2026-12-16T00:00:00Z")
            props.append(date)
            wrapper.append(props)
            body = OxmlElement("w:sdtContent")
            cell._tc.addprevious(wrapper)
            body.append(cell._tc)
            wrapper.append(body)
    doc.save(path)
    monkeypatch.setattr("backend.infrastructure.office.word_document_gateway.read_saved_lab_values_with_com",
                        lambda *_: {"received_date": "12/16/2026"})
    checked = WordDocumentGateway().verify_saved_lab_fields(path, {"received_date": "2026-12-16"})
    assert checked.values["received_date"] == ""
    assert [issue.field_key for issue in checked.issues] == ["received_date"]
