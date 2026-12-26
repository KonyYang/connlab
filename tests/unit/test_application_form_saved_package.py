from contextlib import nullcontext
from types import SimpleNamespace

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


def test_word_opens_the_requested_path_and_reports_its_displayed_value(tmp_path, monkeypatch):
    submitted = tmp_path / "Submitted Material" / "request.docx"
    readable = tmp_path / "readable-package.docx"
    doc = Document()
    doc.add_paragraph("SECTION 2")
    label, value = doc.add_table(rows=1, cols=2).rows[0].cells
    label.text, value.text = "Date Lab Received Samples:", "12/18/2026"
    doc.save(readable)
    def open_word(path, keys):
        assert path == submitted
        return {"received_date": "12/16/2026"}

    monkeypatch.setattr("backend.infrastructure.office.word_document_gateway.application_form_requires_com", lambda _: True)
    monkeypatch.setattr("backend.infrastructure.office.word_document_gateway.read_saved_lab_values_with_com", open_word)
    gateway = WordDocumentGateway(protected_package_gateway=SimpleNamespace(readable_copy=lambda _: nullcontext(readable)))
    result = gateway.verify_saved_lab_fields(submitted, {"received_date": "2026-12-18"})
    assert result.values == {"received_date": "12/16/2026"}
    assert [issue.field_key for issue in result.issues] == ["received_date"]


def test_bound_date_that_reverts_on_reopen_is_blocked_without_exporting_values(tmp_path, monkeypatch):
    from backend.shared.office_trace import trace_scope

    path = tmp_path / "bound.docx"
    doc = Document()
    doc.add_paragraph("SECTION 2")
    label, value = doc.add_table(rows=1, cols=2).rows[0].cells
    label.text, value.text = "Date Lab Received Samples:", "12/18/2026"
    wrapper, props = OxmlElement("w:sdt"), OxmlElement("w:sdtPr")
    date = OxmlElement("w:date")
    date.set(qn("w:fullDate"), "2026-12-16T00:00:00Z")
    props.append(date)
    binding = OxmlElement("w:dataBinding")
    binding.set(qn("w:xpath"), "/confidential/custom/path")
    props.append(binding)
    wrapper.append(props)
    body = OxmlElement("w:sdtContent")
    value._tc.addprevious(wrapper)
    body.append(value._tc)
    wrapper.append(body)
    doc.save(path)
    monkeypatch.setattr("backend.infrastructure.office.word_document_gateway.read_saved_lab_values_with_com",
                        lambda *_: {"received_date": "12/16/2026"})
    events = []
    with trace_scope(observer=events.append):
        result = WordDocumentGateway().verify_saved_lab_fields(path, {"received_date": "2026-12-18"})
    assert [issue.field_key for issue in result.issues] == ["received_date"]
    saved, = [entry for entry in events if entry["phase"] == "saved_field"]
    assert saved["package_match"] and not saved["word_match"]
    assert saved["control"]["binding"] and not saved["control"]["placeholder"]
    assert saved["control"]["full_date_matches_display"] is False
    assert "confidential" not in str(events) and "2026-12-16" not in str(events) and "12/18/2026" not in str(events)
