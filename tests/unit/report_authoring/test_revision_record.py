"""The report's revision evidence comes only from one identifiable Chapter 8 table."""
from io import BytesIO

from docx import Document
from docx.oxml import OxmlElement
import pytest

from backend.infrastructure.office.report_authoring.revision_record import read_revision_record


def _table(document, *levels):
    table = document.add_table(rows=1, cols=4)
    for cell, title in zip(table.rows[0].cells, ('Revision', 'Affected\nPages', 'Description', 'Revision Date')):
        cell.text = title
    table.cell(0, 0).add_paragraph('Level')
    for level in levels:
        table.add_row().cells[0].text = level
    return table


def _read(document):
    content = BytesIO()
    document.save(content)
    return read_revision_record(content.getvalue())


def test_reads_only_revision_levels_in_document_order():
    doc = Document()
    _table(doc, 'X')
    doc.add_paragraph('8.REVISION RECORD')
    table = _table(doc, ' b ', 'Rev.', 'A', '', '[To be confirmed]')
    table.cell(2, 0).paragraphs[0].add_run(' C')
    doc.add_heading('Appendix A', level=1)
    _table(doc, 'Y')
    assert _read(doc) == ('B', 'C', 'A')


@pytest.mark.parametrize('fault', ['absent', 'wrong chapter', 'duplicate chapter', 'duplicate table',
                                   'wrong headings', 'duplicate level', 'unknown level', 'missing level',
                                   'merged', 'hidden'])
def test_does_not_guess_a_revision(fault):
    doc = Document()
    if fault != 'absent':
        doc.add_paragraph('8. OTHER INFORMATION' if fault == 'wrong chapter' else 'REVISION RECORD')
    table = _table(doc, 'A', 'B')
    if fault == 'duplicate chapter':
        doc.add_paragraph('8. REVISION RECORD')
    elif fault == 'duplicate table':
        _table(doc, 'C')
    elif fault == 'wrong headings':
        table.cell(0, 3).text = 'Release notes'
    elif fault == 'duplicate level':
        table.cell(2, 0).text = 'a'
    elif fault == 'unknown level':
        table.cell(2, 0).text = 'B or C'
    elif fault == 'missing level':
        table.cell(2, 0).text = ''
        table.cell(2, 2).text = 'Updated drawing'
    elif fault == 'merged':
        table.cell(1, 0).merge(table.cell(2, 0))
    elif fault == 'hidden':
        table.cell(2, 0).paragraphs[0].runs[0].font.hidden = True
    assert _read(doc) == ()


def test_rejects_unreadable_packages():
    with pytest.raises(ValueError):
        read_revision_record(b'not a Word file')


def test_ignores_tables_beyond_explicit_end_of_report():
    doc = Document()
    doc.add_paragraph('8. REVISION RECORD')
    table = _table(doc, 'A', 'B')
    table.cell(2, 0).paragraphs[0].runs[0].font.hidden = False
    doc.add_paragraph('*** End of Report ***')
    _table(doc, 'C')
    assert _read(doc) == ('A', 'B')


def test_pending_row_deletion_makes_the_record_ambiguous():
    doc = Document()
    doc.add_paragraph('8. REVISION RECORD')
    table = _table(doc, 'A', 'B')
    table.rows[2]._tr.get_or_add_trPr().append(OxmlElement('w:del'))
    assert _read(doc) == ()
