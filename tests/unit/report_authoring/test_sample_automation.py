from dataclasses import replace

from docx import Document
import pytest

from backend.infrastructure.office.report_authoring.project_word import prepare_word
from tests.unit.report_authoring.test_project_word import apply
from tests.unit.test_test_report_document_gateway import _build_template, _report


@pytest.mark.parametrize('original,expected', [
    ('Sep. 09, 2026', 'Dec. 08, 2026'),
    ('Sep.21, 2026', 'Dec.08, 2026'),
    ('July 3, 2026', 'December 8, 2026'),
    ('Jan. 21, Jan. 22 and May 07, 2026', None),
    ('May 07, 2026 and Jun. 02', None),
    ('Feb. 30, 2026', None),
    ('03/04/2026', None),
])
def test_receipt_preview_only_offers_a_complete_single_batch(tmp_path, original, expected):
    source = tmp_path / 'user.docx'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_paragraph(f'Samples were received at the laboratory on {original}. Keep my note.')
    doc.save(source)
    r = replace(_report(), received_samples_date='12/8/2026')
    plan = prepare_word(source, None, None, r, 'samples', None, {})
    if expected is None:
        assert not plan['changes'] and any('date' in w for w in plan['warnings'])
    else:
        change, = plan['changes']
        assert (change['current'], change['proposed'], change['default']) == (original, expected, False)
        target = tmp_path / 'reviewed.docx'
        prepare_word(source, None, target, r, 'samples', {'received'}, {})
        assert Document(target).paragraphs[1].text == f'Samples were received at the laboratory on {expected}. Keep my note.'


@pytest.mark.parametrize('route', ['standard', 'draft'])
def test_application_to_template_removes_example_findings_empty_rows_and_missing_figure(tmp_path, route):
    from backend.infrastructure.office.test_report_document_gateway import TestReportDocumentGateway

    template = _build_template(tmp_path / 'E-3707_H.docx')
    doc = Document(template)
    table = doc.tables[0]
    table.add_row()
    table.add_row()
    receipt = next(p for p in doc.paragraphs if 'received' in p.text)
    receipt.add_run(' The results of testing only apply to the samples as received in the laboratory.')
    table._tbl.addprevious(doc.add_paragraph(
        'Details of the submitted samples are given in the table below and illustrated in Figure 1.')._p)
    doc.save(template)
    r = _report()
    sample = replace(r.sample_rows[0], lot_or_traceability='/', lubricant='/')
    blank = type(sample)('', '', lot_or_traceability='/', lubricant='/')
    r = replace(r, received_samples_date='7/24/2026', sample_rows=(sample, blank, blank))
    target = tmp_path / 'new.docx'
    if route == 'standard':
        apply(template, template, target, r, route)
    else:
        target.touch()
        TestReportDocumentGateway().generate(template_path=template, output_path=target, report=r)
    result = Document(target)
    text = '\n'.join(p.text for p in result.paragraphs)
    assert 'on Jul 24, 2026. The results' in text
    assert 'examined at low magnification' not in text and 'illustrated in Figure' not in text
    assert 'Details of the submitted samples are given in the table below.' in text
    assert len(result.tables[0].rows) == 2
    assert result.tables[0].cell(1, 2).text == result.tables[0].cell(1, 5).text == '/'


def test_compare_matches_parent_parts_and_unique_lots_without_expanding_scope(tmp_path):
    src, out = tmp_path / 'manual.docx', tmp_path / 'result.docx'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    t = doc.add_table(rows=4, cols=4)
    for row, cells in zip(t.rows, [
        ['Description', 'Part #', 'Lot Info.', 'Contact Base Material'],
        ['Manual parent', 'P-10 (Cable Connector P/N: X-2)', 'L1', ''],
        ['Black', 'P-20', 'Black', ''],
        ['Red', 'P-20', 'Red', ''],
    ]):
        for cell, value in zip(row.cells, cells):
            cell.text = value
    doc.save(src)
    part = _report().sample_rows[0]
    r = replace(_report(), groups=(), sample_rows=tuple(
        replace(part, product_name=name, part_number=pn, lot_or_traceability=lot, material=material)
        for name, pn, lot, material in [('Red', 'P-20', 'Red', 'Cu'), ('Parent', 'P-10', 'L1', 'Brass'),
                                        ('Black', 'P-20', 'Black', 'Al'), ('Fixture', 'P-30', 'T', 'Steel')]))
    for mode in ('samples', 'update'):
        plan = prepare_word(src, None, None, r, mode, None, {})
        assert not any('unrecognized' in msg for msg in plan['warnings'])
        assert not any(c['current'].startswith('P-10') for c in plan['changes'])
        assert any('P-30' in c['label'] and not c['default'] for c in plan['changes'])
        assert not any(c['default'] and 'P-30' in c['label'] for c in plan['changes'])
        target = tmp_path / (mode + '.docx')
        apply(src, None, target, r, mode)
        t = Document(target).tables[0]
        assert [row.cells[3].text for row in t.rows[1:]] == ['Brass', 'Al', 'Cu']
        assert t.cell(1, 0).text == 'Manual parent'
        assert t.cell(1, 1).text == 'P-10 (Cable Connector P/N: X-2)'
    apply(src, None, out, r, 'samples', choices=lambda c: 'P-30' in c['label'])
    assert [c.text for c in Document(out).tables[0].rows[-1].cells] == ['Fixture', 'P-30', 'T', 'Steel']

@pytest.mark.parametrize('condition,expected', [
    ('Acceptable', False), ('Visual Pass', False),
    ('Prior to testing, the samples were examined at low magnification and judged to be acceptable for testing.', True),
])
def test_only_explicit_inspection_record_can_restore_example(tmp_path, condition, expected):
    template = _build_template(tmp_path / 'E-3707_H.docx')
    out = tmp_path / 'new.docx'
    apply(template, template, out, replace(_report(), sample_condition=condition), 'standard')
    assert any('low magnification' in p.text for p in Document(out).paragraphs) is expected


def test_new_form_extends_formatted_rows_and_clears_only_vacant_picture_space(tmp_path):
    template = _build_template(tmp_path / 'E-3707_H.docx')
    doc = Document(template)
    table = doc.tables[0]
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    table.rows[-1].cells[0].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    table._tbl.addprevious(doc.add_paragraph(
        'Details of the submitted samples are given in the table below and illustrated in Figure 1.')._p)
    caption = next(p for p in doc.paragraphs if p.text.strip() == 'Figure 1:')
    for _ in range(5):
        caption.insert_paragraph_before()
    caption.insert_paragraph_before('Keep this note.')
    for _ in range(4):
        caption.insert_paragraph_before()
    doc.save(template)
    out = tmp_path / 'new.docx'
    sample = _report().sample_rows[0]
    rows = tuple(replace(sample, part_number=f'A-{i}') for i in range(7))
    apply(template, template, out, replace(_report(), sample_rows=rows), 'standard')
    d = Document(out)
    assert d.tables[0].rows[-1].cells[0].paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert all(r._tr.xpath('./w:trPr/w:cantSplit') for r in d.tables[0].rows[1:])
    note = next(p for p in d.paragraphs if p.text == 'Keep this note.')
    assert note._p.getnext().xpath('.//w:t')
    assert not note._p.getprevious().xpath('.//w:t')


def test_no_defaults_for_ambiguous_lots_or_unconfirmed_receipt_and_no_foreign_table_edits(tmp_path):
    src = tmp_path / 'manual.docx'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_paragraph('Samples received on Jul 17, 2026.')
    for heading in (None, '4. TEST DESCRIPTION'):
        if heading:
            doc.add_paragraph(heading)
        table = doc.add_table(rows=3, cols=4)
        for row, items in zip(table.rows, [('Description','Part #','Lot Info.','Base Material'),
                                           ('One','A','NA',''), ('Two','A','NA','')]):
            for cell, value in zip(row.cells, items):
                cell.text = value
    doc.save(src)
    part = replace(_report().sample_rows[0], part_number='A', lot_or_traceability='NA')
    r = replace(_report(), groups=(), received_samples_date='', sample_rows=(part,part))
    for mode in ('update', 'samples'):
        view = prepare_word(src, None, None, r, mode, None, {})
        assert not any(c['id'].startswith(('sample.', 'received')) for c in view['changes'])
        assert any('repeated' in w for w in view['warnings'])
        assert sum('receipt date' in w for w in view['warnings']) == 1


def test_direct_generation_maps_five_columns_without_inserting_lot_or_lubricant(tmp_path):
    from backend.infrastructure.office.test_report_document_gateway import TestReportDocumentGateway
    from docx.oxml.ns import qn

    template = _build_template(tmp_path / 'five-column.docx')
    doc = Document(template)
    table = doc.tables[0]
    for i in (5, 2):
        for row in table.rows:
            row._tr.remove(row._tr.findall(qn('w:tc'))[i])
        table._tbl.tblGrid.remove(table._tbl.tblGrid.gridCol_lst[i])
    table.cell(0, 2).text = 'Contact Base Material'
    doc.save(template)
    out = tmp_path / 'generated.docx'
    out.touch()
    report = _report()
    TestReportDocumentGateway().generate(template_path=template, output_path=out, report=report)
    sample = report.sample_rows[0]
    assert [c.text for c in Document(out).tables[0].rows[1].cells] == [
        sample.product_name, sample.part_number, sample.material, sample.plating, sample.housing_material]
