"""Public report paths must retain the template and authored Word content."""
from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from backend.infrastructure.office.report_authoring.worksheet_writer import write_worksheet
from tests.unit.test_test_report_document_gateway import _build_template, _report
from tests.unit.report_authoring.test_project_word import apply
from tests.unit.report_authoring.test_r1_word import _book, _bytes, _row


def mark(cell, family='Arial', size=22):
    cell.vertical_alignment = 1
    paragraph = cell.paragraphs[0]
    paragraph.alignment = 1
    props = OxmlElement('w:rPr')
    fonts = OxmlElement('w:rFonts')
    for name in ('ascii', 'hAnsi', 'cs'):
        fonts.set(qn('w:' + name), family)
    props.append(fonts)
    for tag, value in [('color', 'FF0000'), ('sz', size), ('szCs', size)]:
        node = OxmlElement('w:' + tag)
        node.set(qn('w:val'), str(value))
        props.append(node)
    paragraph._p.get_or_add_pPr().append(props)


def assert_type(cell, family, size):
    runs = [run for p in cell.paragraphs for run in p.runs if run.text]
    assert runs
    assert all((r.font.name, r.font.size) == (family, Pt(size)) for r in runs)
    assert all(r.font.color.rgb is None for r in runs)
    assert cell.vertical_alignment == 1 and cell.paragraphs[0].alignment == 1


@pytest.mark.parametrize('family,size', [('Arial',22), ('Cambria',20)])
def test_standard_creation_uses_cell_role_not_global_override(tmp_path, family, size):
    template = _build_template(tmp_path / 'template.docx')
    doc = Document(template)
    for t, table in enumerate(doc.tables[:4]):
        for i, row in enumerate(table.rows):
            for j, cell in enumerate(row.cells):
                mark(cell, family, 21 if i and t == 3 and not j else size)
    doc.save(template)
    target = tmp_path / 'created.docx'
    apply(template, template, target, _report(), 'standard')
    created = Document(target)
    for table in created.tables:
        key = table.cell(0, 0).text
        if key not in ('Description', 'Test Items', 'Item', 'Step') or len(table.columns) == 5:
            continue
        for i, row in enumerate(table.rows[1:], 1):
            for j, cell in enumerate(row.cells):
                if cell.text and not (key == 'Test Items' and i == 1 and j == 0):
                    expected = 21 if key == 'Step' and not j and family != 'Arial' else size
                    assert_type(cell, family, expected / 2)


def test_adoption_respects_other_template_and_manual_override():
    doc = _book()
    table = doc.tables[2]
    result, comment = table.rows[3].cells[4:]
    mark(result, 'Cambria', 20)
    mark(comment)
    run = comment.paragraphs[0].add_run('Checked')
    run.font.name, run.font.size, run.italic = 'Tahoma', Pt(9), True
    changed = write_worksheet(_bytes(doc), [_row(base_comment='Checked', result='≤ 1 mΩ\nΔR ≥ 0 ℃')])
    result, comment = Document(BytesIO(changed)).tables[2].rows[3].cells[4:]
    assert_type(result, 'Cambria', 10)
    assert_type(comment, 'Tahoma', 9)
    assert any(r.italic for r in comment.paragraphs[0].runs if r.text)


def test_repair_is_idempotent_and_skips_manual_and_complex_cells(tmp_path):
    from backend.infrastructure.office.report_authoring.table_format import repair_table_format

    source, copy = tmp_path / 'original.docx', tmp_path / 'copy.docx'
    doc = _book()
    table = doc.tables[1]
    for row in table.rows[1:]:
        for cell in row.cells:
            mark(cell)
    a, b, c, d = table.rows[1].cells
    a.paragraphs[0].runs[0].font.name = 'Garamond'
    b.paragraphs[0].runs[0].font.superscript = True
    c.paragraphs[0]._p.append(OxmlElement('w:hyperlink'))
    d.paragraphs[0].runs[0]._r.append(OxmlElement('w:fldChar'))
    table.cell(2, 2).paragraphs[0].runs[0]._r.append(OxmlElement('w:drawing'))
    table.cell(2, 3).paragraphs[0].runs[0]._r.append(OxmlElement('w:sym'))
    doc.save(source)
    original = source.read_bytes()
    assert repair_table_format(source) == 2
    assert source.read_bytes() == original
    assert repair_table_format(source, copy) == 2
    assert repair_table_format(copy) == 0
    assert source.read_bytes() == original
    with pytest.raises(ValueError):
        repair_table_format(source, source)
    with ZipFile(source) as a, ZipFile(copy) as b:
        assert all(a.read(name) == b.read(name) for name in a.namelist() if name != 'word/document.xml')
    other = Document(copy).tables[1]
    for i, row in enumerate(other.rows):
        for j, cell in enumerate(row.cells):
            if i == 2 and j < 2:
                assert_type(cell, 'Arial', 11)
            else:
                assert cell._tc.xml == table.cell(i, j)._tc.xml


def test_standalone_initialization_respects_template_typography_and_pagination(tmp_path):
    from backend.infrastructure.office.test_report_document_gateway import TestReportDocumentGateway

    template = _build_template(tmp_path / 'template.docx')
    doc = Document(template)
    mark(doc.tables[2].cell(1, 0), 'Cambria', 20)
    title = doc.tables[0].cell(0, 0).paragraphs[0]
    title.runs[0].font.name, title.runs[0].font.size = 'Tahoma', Pt(12)
    title.paragraph_format.keep_with_next = True
    doc.save(template)
    target = tmp_path / 'initial.docx'
    TestReportDocumentGateway().generate(template_path=template, output_path=target, report=_report())
    generated = Document(target)
    assert_type(generated.tables[2].cell(1, 0), 'Cambria', 10)
    assert generated.tables[1].rows[1]._tr.xpath('./w:trPr/w:tblHeader')
    header = generated.tables[0].cell(0, 0).paragraphs[0]
    assert header.runs[0].font.name == 'Tahoma' and header.runs[0].font.size == Pt(12)
    assert header.paragraph_format.keep_with_next


def test_multiple_measurements_inherit_type_and_replace_only_the_owned_marker():
    from lxml import etree
    from backend.infrastructure.office.report_authoring.electrical_components import markers, render
    from tests.unit.report_authoring.test_electrical_components import reading, summary, NS

    table = Document().add_table(rows=1, cols=2)
    for cell in table.rows[0].cells:
        mark(cell, 'Cambria', 20)
    root = etree.fromstring(table._tbl.xml.encode())
    cell, comment = root.findall('.//w:tc', NS)
    first, second, revised = reading('ir', '500'), reading('dwv', '1'), reading('ir', '900')
    for result in (first, second, revised):
        render(root, result, cell, comment, summary(result))
    assert {m[8:] for m in markers(cell)} == {second['result_id'], revised['result_id']}
    assert len(cell.findall('w:p/w:bookmarkEnd', NS)) == 2
    assert cell.xpath('w:p/w:r/w:rPr/w:sz/@w:val', namespaces=NS) == ['20', '20']
    assert cell.xpath('w:p/w:pPr/w:jc/@w:val', namespaces=NS) == ['center', 'center']
    end = cell.find('w:p/w:bookmarkEnd', NS)
    end.set(qn('w:id'), '999')
    with pytest.raises(ValueError):
        render(root, revised, cell, comment, summary(revised))


def test_empty_run_takes_precedence_over_the_paragraph_mark():
    doc = _book()
    cell = doc.tables[2].cell(3, 4)
    mark(cell)
    p = cell.paragraphs[0]
    run = p.add_run()
    run.font.name, run.font.size, run.italic = 'Tahoma', Pt(9), True
    changed = write_worksheet(_bytes(doc), [_row()])
    updated = Document(BytesIO(changed)).tables[2].cell(3, 4)
    assert_type(updated, 'Tahoma', 9)
    assert all(r.italic for r in updated.paragraphs[0].runs if r.text)


def test_professional_verdict_keeps_fields_and_uses_the_cell_type():
    from lxml import etree
    from backend.infrastructure.office.report_authoring.word_verdicts import write

    doc = _book()
    cell = doc.tables[2].cell(3, 5)
    mark(cell, 'Cambria', 20)
    tc = etree.fromstring(cell._tc.xml.encode())
    write(tc, 'Pass')
    assert tc.find('w:p/w:r/w:rPr/w:rFonts', tc.nsmap).get(qn('w:ascii')) == 'Cambria'
    cell.paragraphs[0].add_run()._r.append(OxmlElement('w:drawing'))
    tc = etree.fromstring(cell._tc.xml.encode())
    with pytest.raises(ValueError):
        write(tc, 'Pass')
    assert tc.find('.//w:drawing', tc.nsmap) is not None


def test_template_closing_note_stays_with_end_marker_unless_manually_paginated(tmp_path):
    for forced in (True, False):
        template = _build_template(tmp_path / f'{forced}.docx')
        doc = Document(template)
        note = doc.add_paragraph('Note: Each new revision replaces/supersedes all previous revisions.')
        if forced:
            note.paragraph_format.keep_with_next = False
        doc.add_paragraph('')
        doc.add_paragraph('*** End of Report ***')
        doc.save(template)
        target = tmp_path / f'new-{forced}.docx'
        apply(template, template, target, _report(), 'standard')
        paragraphs = Document(target).paragraphs
        assert paragraphs[-3].paragraph_format.keep_with_next is (not forced)
        assert paragraphs[-2].paragraph_format.keep_with_next is (None if forced else True)
