from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from docx.shared import Inches

from backend.infrastructure.office.report_authoring.project_word import prepare_word
from tests.unit.test_test_report_document_gateway import _build_template, _report


def apply(source, template, target, report, mode, baseline=None, choices=None):
    preview = prepare_word(source, template, None, report, mode, None, baseline or {})
    assert not target.exists()
    ids = {change['id'] for change in preview['changes'] if change['default']}
    if choices:
        ids.update(change['id'] for change in preview['changes'] if choices(change))
    return prepare_word(source, template, target, report, mode, ids, baseline or {})


def test_ambiguous_sample_cell_requires_review_before_standard_creation(tmp_path):
    template = _build_template(tmp_path / 'template.docx')
    doc = Document(template)
    doc.tables[0].cell(1, 1).add_paragraph('Confirm this sample manually')
    doc.save(template)
    plan = prepare_word(template, template, None, replace(_report(), groups=()), 'standard', None, {})
    assert plan['requires_review']
    assert any('structured cell' in warning for warning in plan['warnings'])


def test_missing_template_share_still_returns_project_wording(tmp_path):
    from types import SimpleNamespace
    from backend.application.report_authoring.project_information import ProjectInformation

    info = ProjectInformation(_report(), False, tmp_path / 'unavailable.docx', None, ())
    summary = info.summary(SimpleNamespace(outputs=[]))
    assert summary['template_sha256'] is None and summary['template_error']
    assert summary['resolved_purpose']


def test_method_reuse_matches_actual_summary_rows_including_merged_requirements(tmp_path):
    template = _build_template(tmp_path / 'template.docx')
    source = tmp_path / 'history.docx'
    report = _report()
    first, second = report.groups
    second = replace(second, steps=(replace(second.steps[0], condition='20x'), second.steps[1]))
    report = replace(report, groups=(first, second))
    apply(template, template, source, report, 'standard')
    old = Document(source)
    table = next(t for t in old.tables if t.cell(0, 1).text.strip().lower() == 'test method')
    expected = {}
    for row in table.rows[1:]:
        condition = row.cells[2].text
        expected[condition] = 'Reviewed procedure\n' + str(len(expected))
        row.cells[1].text = expected[condition]
    old.save(source)
    target = tmp_path / 'selected.docx'
    apply(source, template, target, report, 'similar', choices=lambda c: c['id'].startswith('reuse.method.'))
    table = next(t for t in Document(target).tables if t.cell(0, 1).text.strip().lower() == 'test method')
    assert {r.cells[2].text: r.cells[1].text for r in table.rows[1:]} == expected


def test_similar_method_requires_selection_and_keeps_current_conditions(tmp_path):
    template = _build_template(tmp_path / 'template.docx')
    source = tmp_path / 'history.docx'
    report = _report()
    apply(template, template, source, report, 'standard')
    old = Document(source)
    table = next(t for t in old.tables if t.cell(0, 1).text.strip().lower() == 'test method')
    original = [c.text for c in table.rows[1].cells]
    table.cell(1, 1).text = 'Historical inspection procedure'
    table.cell(1, 2).text = 'Old condition'
    old_table = table
    old.save(source)
    plan = prepare_word(source, template, None, report, 'similar', None, {})
    choice = next(c for c in plan['changes'] if c['id'].startswith('reuse.method.'))
    assert not choice['default'] and 'Old condition' in choice['label']
    target = tmp_path / 'selected.docx'
    apply(source, template, target, report, 'similar', choices=lambda c: c == choice)
    table = next(t for t in Document(target).tables if t.cell(0, 1).text.strip().lower() == 'test method')
    assert [c.text for c in table.rows[1].cells] == [original[0], choice['proposed'], *original[2:]]
    duplicate = old_table.add_row()
    duplicate.cells[0].text = original[0]
    duplicate.cells[1].text = 'Different historical procedure'
    old.save(source)
    ambiguous = prepare_word(source, template, None, report, 'similar', None, {})
    assert not any(c['id'].startswith('reuse.method.') for c in ambiguous['changes'])


def test_method_change_retires_only_affected_force_links_in_saved_package(tmp_path):
    import json
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from tests.unit.test_report_matrix_sync import results

    template = _build_template(tmp_path / 'template.docx')
    original, updated = tmp_path / 'original.docx', tmp_path / 'updated.docx'
    report = _report()
    apply(template, template, original, report, 'standard')
    doc = Document(original)
    for table in results(doc):
        table.cell(1, 4).text = 'Previously reviewed'
    variables = OxmlElement('w:docVars')
    link = OxmlElement('w:docVar')
    link.set(qn('w:name'), 'ConnLabStepForces')
    retained = json.dumps(['1', '2', 'mating'])
    link.set(qn('w:val'), json.dumps({retained: 'keep', json.dumps(['1', '1', 'mating']): 'retire'}))
    variables.append(link)
    doc.settings.element.append(variables)
    doc.save(original)
    groups = tuple(replace(g, steps=(replace(g.steps[0], method='Changed method'), *g.steps[1:]))
                   for g in report.groups)
    result = apply(original, template, updated, replace(report, groups=groups), 'update',
                   choices=lambda change: change['id'].startswith('matrix:'))
    assert result['matrix_invalidated_steps']
    saved = Document(updated).settings.element.xpath('./w:docVars/w:docVar')[0]
    assert json.loads(saved.get(qn('w:val'))) == {retained: 'keep'}


def test_early_copy_updates_project_chapters_and_keeps_word_owned_header_text(tmp_path):
    template = _build_template(tmp_path / 'template.docx', split_first_page_header_placeholders=True)
    original = template.read_bytes()
    early = replace(_report(), groups=(), sample_rows=(), product_name='', applicable_specification='',
                    received_samples_date='', start_test_date='', finish_test_date='', generated_on=None,
                    description_part_number='', requestor='', purpose_text='Evaluate {{product}} to {{specification}}.')
    first = tmp_path / 'early.docx'
    created = apply(template, template, first, early, 'standard')
    assert template.read_bytes() == original
    doc = Document(first)
    assert 'judged to be acceptable' not in doc._element.xml
    assert any('inspection statement' in warning for warning in created['warnings'])
    header = doc.sections[0].first_page_header.tables[0]
    assert header.cell(0, 0).text == early.report_number
    assert first.exists()
    header.cell(1, 0).text = 'My manual requestor'
    header.cell(1, 1).text = 'My manual title'
    doc.add_paragraph('Manual appendix preserved')
    doc.save(first)
    updated = replace(_report(), groups=(), purpose_text=early.purpose_text)
    preview = prepare_word(first, template, None, updated, 'update', None, created['baseline'])
    assert not any(change['current'] in ('My manual requestor', 'My manual title')
                   for change in preview['changes'])
    out = tmp_path / 'updated.docx'
    apply(first, template, out, updated, 'update', created['baseline'])
    doc = Document(out)
    text = '\n'.join(p.text for p in doc.paragraphs)
    assert 'Evaluate Coolpower HDF to GS-12-2113 Rev.7.' in text
    assert 'May 20, 2026' in text and 'Manual appendix preserved' in text
    assert doc.tables[0].cell(2, 1).text == 'PN-SOCKET'
    header = doc.sections[0].first_page_header.tables[0]
    assert header.cell(1, 0).text == 'My manual requestor'
    assert header.cell(1, 1).text == 'My manual title'


def test_multiline_revision_header_does_not_copy_a_template_release(tmp_path):
    template = _build_template(tmp_path / 'template.docx')
    doc = Document(template)
    revision = doc.tables[-1]
    revision.cell(0, 0).text = 'Revision\nLevel'
    revision.cell(1, 3).add_paragraph('26/Jul/2024')
    doc.save(template)
    target = tmp_path / 'draft.docx'
    apply(template, template, target, _report(), 'standard')
    revision = Document(target).tables[-1]
    assert 'Original Release' not in revision._tbl.xml
    assert '26/Jul/2024' not in revision._tbl.xml
    assert 'not released' in revision.cell(1, 2).text
    draft = Document(target)
    heading = next(p for p in draft.paragraphs if p.text == '4. TEST DESCRIPTION')
    assert heading.paragraph_format.keep_with_next


def test_historical_product_matching_ignores_case_and_spacing_but_not_longer_names(tmp_path):
    template = _build_template(tmp_path / 'template.docx')
    source = tmp_path / 'similar.docx'
    doc = Document(template)
    doc.tables[0].cell(1, 0).text = 'Legacy connector'
    doc.paragraphs[1].text = 'Evaluation of Legacy  Connector using the Legacy ConnectorX fixture.'
    doc.save(source)
    target = tmp_path / 'draft.docx'
    apply(source, template, target, _report(), 'similar', choices=lambda c: c['id'] == 'reuse.purpose')
    assert 'Evaluation of Coolpower HDF using the Legacy ConnectorX fixture.' in Document(target)._element.xml


def test_six_column_sample_table_uses_housing_material_instead_of_lubricant(tmp_path):
    template = _build_template(tmp_path / 'template.docx')
    doc = Document(template)
    table = doc.tables[0]
    for row in table.rows:
        row._tr.remove(row.cells[5]._tc)
    table._tbl.tblGrid.remove(table._tbl.tblGrid.gridCol_lst[5])
    table.cell(0, 5).text = 'Housing\nMaterial'
    doc.save(template)
    target = tmp_path / 'draft.docx'
    apply(template, template, target, _report(), 'standard')
    assert Document(target).tables[0].cell(2, 5).text == 'LCP'


def test_historical_layout_and_reviewed_wording_never_copy_old_evidence_parts(tmp_path):
    template = _build_template(tmp_path / 'template.docx')
    source = tmp_path / 'other.docx'
    doc = Document(template)
    doc.sections[0].left_margin = Inches(1.37)
    doc.paragraphs[1].text = 'Qualification of the connector family.'
    doc.paragraphs[3].text = 'The following table summarizes the results.'
    summary = doc.add_table(rows=2, cols=2)
    summary.cell(0, 0).merge(summary.cell(0, 1)).text = 'Results'
    summary.cell(1, 0).text = 'OLD-MEASUREMENT'
    summary.cell(1, 1).text = 'Pass'
    doc.paragraphs[3]._p.addnext(summary._tbl)
    doc.add_paragraph('Appendix A: OLD-APPENDIX')
    doc.core_properties.author = 'OLD-SIGNER'
    from base64 import b64decode
    doc.add_picture(BytesIO(b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')))
    doc.save(source)
    original = source.read_bytes()
    out = tmp_path / 'reuse.docx'
    result = apply(source, template, out, replace(_report(), groups=()), 'similar', choices=lambda c: c['id'].startswith('reuse.'))
    assert source.read_bytes() == original
    assert any('Appendix A' in warning for warning in result['warnings'])
    doc = Document(out)
    assert doc.sections[0].left_margin == Document(source).sections[0].left_margin
    assert any('connector family' in p.text for p in doc.paragraphs)
    assert any('following table' in p.text for p in doc.paragraphs)
    assert any(t.cell(0, 0).text == 'Results' and t.cell(0, 0)._tc is t.cell(0, 1)._tc for t in doc.tables)
    with ZipFile(out) as archive:
        assert not any(name.startswith('word/media/') for name in archive.namelist())
        assert b'OLD-' not in b''.join(archive.read(name) for name in archive.namelist() if name.endswith('.xml'))


def test_existing_form_updates_registration_without_replacing_word_owned_header_fields(tmp_path):
    from tests.unit.report_authoring.test_word_headers import sample
    from backend.infrastructure.office.report_authoring.word_headers import WordHeaders

    source = tmp_path / 'manual.docx'
    sample(source)
    document = Document(source)
    document.add_paragraph('2. CONCLUSIONS')
    document.add_paragraph('Manual conclusion')
    document.add_paragraph('3. SAMPLE DESCRIPTION')
    document.add_paragraph('Samples received on 10/May/2025.')
    document.save(source)
    original = source.read_bytes()
    report = replace(_report(), groups=(), prepared_by='New engineer')
    preview = prepare_word(source, None, None, report, 'update', None, {})
    assert not any(c['proposed'] == 'New engineer' for c in preview['changes'])
    assert all(c['id'].endswith('.report_number') for c in preview['changes'] if c['id'].startswith('header.'))
    wanted = [c for c in preview['changes'] if c['proposed'] in (report.report_number, 'May 20, 2026')]
    assert len(wanted) == 2
    assert all(not c['default'] for c in wanted)
    target = tmp_path / 'updated.docx'
    prepare_word(source, None, target, report, 'update', {c['id'] for c in wanted}, {})
    assert source.read_bytes() == original
    headers = WordHeaders().inspect(target)['blocks']
    assert any(c['field_key'] == 'prepared_by' and c['text'] == 'Engineer' for c in headers)
    assert any(c['field_key'] == 'report_date' and c['text'] == '01/Dec/2026' for c in headers)
    assert any(c['field_key'] == 'title' and c['text'] == 'Qualification' for c in headers)
    assert any(c['field_key'] == 'requestor' and c['text'] == 'Requester' for c in headers)
    assert sum(report.report_number in c['text'] for c in headers) == 3
    assert any(c['text'] == 'Manager' for c in headers)
    assert 'May 20, 2026' in Document(target).paragraphs[-1].text
    with ZipFile(source) as before, ZipFile(target) as after:
        assert before.namelist() == after.namelist()
        assert all(before.read(name) == after.read(name) for name in before.namelist()
                   if not name.startswith('word/header') and name != 'word/document.xml')


def test_standard_with_matrix_uses_current_facts_and_empty_result_cells(tmp_path):
    template = _build_template(tmp_path / 'template.docx')
    target = tmp_path / 'current.docx'
    report = _report()
    apply(template, template, target, report, 'standard')
    document = Document(target)
    assert any(report.applicable_specification in p.text for p in document.paragraphs)
    results = [table for table in document.tables if table.cell(0, 0).text == 'Step']
    assert len(results) == len(report.groups)
    assert all(not cell.text for table in results for row in table.rows[1:] for cell in row.cells[-2:])


def test_similar_can_retain_reviewed_custom_sections_and_empty_photo_locations(tmp_path):
    from base64 import b64decode
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    template = _build_template(tmp_path / 'template.docx')
    source = tmp_path / 'similar.docx'
    document = Document(template)
    anchor = next(p for p in document.paragraphs if p.text == '4. TEST DESCRIPTION')
    paragraph = anchor.insert_paragraph_before('Inspect the connector under magnification before conditioning.')
    paragraph.runs[0].italic = True
    image = anchor.insert_paragraph_before()
    image.add_run().add_picture(BytesIO(b64decode(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')))
    from lxml import etree
    alternate = etree.fromstring(b'<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><mc:Choice/><mc:Fallback/></mc:AlternateContent>')
    alternate[0].append(image.runs[0]._r.xpath('./w:drawing')[0])
    fallback = OxmlElement('w:pict')
    etree.SubElement(fallback, '{urn:schemas-microsoft-com:vml}imagedata')
    alternate[1].append(fallback)
    image.runs[0]._r.append(alternate)
    # A nearby Word text box is a label, not another photo.
    label = OxmlElement('w:pict')
    label.append(OxmlElement('w:txbxContent'))
    image.runs[0]._r.append(label)
    extra = document.add_table(rows=2, cols=2)
    extra.cell(0, 0).text = 'Sample'
    extra.cell(1, 0).text = 'OLD-LOT'
    shading = OxmlElement('w:shd')
    shading.set(qn('w:fill'), 'AABBCC')
    extra.cell(0, 0)._tc.get_or_add_tcPr().append(shading)
    anchor._p.addprevious(extra._tbl)
    document.save(source)
    target = tmp_path / 'new.docx'
    result = apply(source, template, target, _report(), 'similar', choices=lambda c: c['id'].startswith('reuse.'))
    assert any('illustration' in w for w in result['warnings'])
    updated = Document(target)
    assert any('magnification before conditioning' in p.text and p.runs[0].italic for p in updated.paragraphs)
    assert sum('Sample photo' in p.text for p in updated.paragraphs) == 1
    assert next(i for i,p in enumerate(updated.paragraphs) if 'Sample photo' in p.text) < next(
        i for i,p in enumerate(updated.paragraphs) if p.text == 'Figure 1:')
    shell = next(t for t in updated.tables if t.cell(0, 0).text == 'Sample')
    assert shell.cell(1, 0).text == ''
    assert shell.cell(0, 0)._tc.xpath('./w:tcPr/w:shd/@w:fill') == ['AABBCC']
    assert not updated.inline_shapes



def test_corrupt_template_is_actionable_and_leaves_no_copy(tmp_path):
    template = tmp_path / 'broken.docx'
    with ZipFile(template, 'w') as archive:
        archive.writestr('unexpected.txt', 'not a Word package')
    output = tmp_path / 'working.docx'
    with pytest.raises(ValueError, match='valid Word'):
        prepare_word(template, template, output, _report(), 'standard', set(), {})
    assert not output.exists()


def test_multiple_receipt_paragraphs_are_review_only(tmp_path):
    source = tmp_path / 'batches.docx'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    dates = ['First samples received on 02/May/2025.', 'Second samples received on 10/May/2025.']
    for text in dates:
        doc.add_paragraph(text)
    doc.save(source)
    report = replace(_report(), groups=())
    preview = prepare_word(source, None, None, report, 'update', None, {})
    assert not any(c['proposed'] == 'May 20, 2026' for c in preview['changes'])
    assert any('multiple' in w.lower() and 'receipt' in w for w in preview['warnings'])
    out = tmp_path / 'updated.docx'
    prepare_word(source, None, out, report, 'update', {'received'}, {})
    assert [p.text for p in Document(out).paragraphs[1:]] == dates


def test_narrative_tracks_early_blanks_and_later_changes_without_guessing_after_manual_edits(tmp_path):
    template = _build_template(tmp_path / 'template.docx')
    doc = Document(template)
    receipt = next(p for p in doc.paragraphs if '[RECEIVED SAMPLES DATE]' in p.text)
    receipt.add_run(' Product [PRODUCT NAME], test [TEST DESCRIPTION], standard [GS-XX-XXXX (Rev.X, DATE)].')
    doc.save(template)
    early = replace(_report(), groups=(), product_name='', test_description='', applicable_specification='',
                    received_samples_date='')
    first = tmp_path / 'early.docx'
    created = apply(template, template, first, early, 'standard')
    doc = Document(first)
    receipt = next(p for p in doc.paragraphs if 'Samples were received' in p.text)
    assert receipt.text.count('[To be confirmed]') == 4
    receipt.insert_paragraph_before('Operator note.')
    doc.save(first)
    report = replace(_report(), groups=(), applicable_specification='IEC 60512')
    second = tmp_path / 'filled.docx'
    filled = apply(first, template, second, report, 'update', created['baseline'])
    receipt = next(p for p in Document(second).paragraphs if 'Samples were received' in p.text)
    assert all(v in receipt.text for v in ('May 20, 2026', report.product_name, report.test_description, 'IEC 60512'))
    assert '[To be confirmed]' not in receipt.text
    third = tmp_path / 'changed.docx'
    changed = apply(second, template, third, replace(report, product_name='New part',
                    applicable_specification='IEC 60512-2'), 'update', filled['baseline'])
    doc = Document(third)
    receipt = next(p for p in doc.paragraphs if 'Samples were received' in p.text)
    assert 'New part' in receipt.text and 'IEC 60512-2' in receipt.text
    receipt.text = receipt.text.replace('New part', 'Manual sample')
    doc.save(third)
    fourth = tmp_path / 'manual.docx'
    review = apply(third, template, fourth, report, 'update', changed['baseline'])
    assert any('Manual sample' in p.text for p in Document(fourth).paragraphs)
    assert any('relocate' in warning for warning in review['warnings'])


@pytest.mark.parametrize('width', [6, 7])
def test_samples_only_uses_chapter_three_table_and_preserves_other_content(tmp_path, width):
    source = tmp_path / 'source.docx'
    target = tmp_path / 'target.docx'
    doc = Document()
    doc.add_paragraph('1. PURPOSE')
    doc.add_paragraph('Keep this wording.')
    headers = ['Description', 'Part #', 'Lot #', 'Base Material', 'Contact Plating', 'Contact Lubricant', 'Housing Material']
    for number, heading in [(3, 'SAMPLE DESCRIPTION'), (4, 'TEST DESCRIPTION')]:
        doc.add_paragraph(f'{number}. {heading}')
        table = doc.add_table(rows=2, cols=width)
        for cell, label in zip(table.rows[0].cells,headers):
            cell.text = label
        table.cell(1,0).text = 'Manual sample'
    doc.save(source)
    original = source.read_bytes()
    report = _report()
    preview = prepare_word(source,None,None,report,'samples',None,{})
    ids = {item['id'] for item in preview['changes']}
    assert 'sample.1.0' in ids and all(i.startswith('sample.') for i in ids)
    prepare_word(source,None,target,report,'samples',{'sample.1.0'}, {})
    updated = Document(target)
    assert updated.tables[0].cell(1,0).text == preview['changes'][0]['proposed']
    assert updated.tables[1].cell(1,0).text == 'Manual sample'
    assert updated.paragraphs[1].text == 'Keep this wording.' and source.read_bytes() == original


def _tracked_suffix(paragraph, deleted, inserted):
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    paragraph._p.append(parse_xml(
        f'<w:del {nsdecls("w")} w:id="1" w:author="Lab"><w:r><w:delText>{deleted}</w:delText></w:r></w:del>'))
    paragraph._p.append(parse_xml(
        f'<w:ins {nsdecls("w")} w:id="2" w:author="Lab"><w:r><w:t>{inserted}</w:t></w:r></w:ins>'))


def test_sample_preview_reads_revised_receipt_date_and_keeps_its_location(tmp_path):
    source = tmp_path / 'receipt.docx'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    receipt = doc.add_paragraph('Samples received on ')
    _tracked_suffix(receipt, '01/May/2025', '02/May/2025')
    receipt.add_run('.')
    doc.save(source)
    report = _report()

    preview = prepare_word(source, None, None, report, 'samples', None, {})
    change, = preview['changes']
    assert change['id'] == 'received' and change['current'] == '02/May/2025'
    assert not change['default']
    target = tmp_path / 'updated.docx'
    result = prepare_word(source, None, target, report, 'samples', {'received'}, {})
    later = replace(report, received_samples_date='2026-10-21')
    changed, = prepare_word(target, None, None, later, 'samples', None, result['baseline'])['changes']
    assert changed['current'] == change['proposed'] and changed['default']


def test_sample_preview_uses_visible_word_revisions_for_current_and_part_matching(tmp_path):
    source = tmp_path / 'samples.docx'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    table = doc.add_table(rows=3, cols=3)
    for row, values in zip(table.rows, [('Description', 'Part #', 'Base Material'),
                                        ('Mounting ', '10158889-', 'Copper'),
                                        ('Mating ', '10158889-20', 'Copper')]):
        for cell, value in zip(row.cells, values):
            cell.text = value
    _tracked_suffix(table.cell(1, 0).paragraphs[0], 'Busbar', 'Plate')
    _tracked_suffix(table.cell(1, 1).paragraphs[0], '20', '19')
    _tracked_suffix(table.cell(2, 0).paragraphs[0], 'Plate', 'Busbar')
    table.cell(2, 2).add_paragraph('Second line')
    doc.save(source)
    original = source.read_bytes()
    report = _report()
    plate = replace(report.sample_rows[0], product_name='Mounting Busbar', part_number='10158889-19', material='Copper')
    busbar = replace(report.sample_rows[1], product_name='Mating Busbar', part_number='10158889-20')
    report = replace(report, sample_rows=(busbar, plate))

    preview = prepare_word(source, None, None, report, 'samples', None, {})
    change, = preview['changes']
    assert change['id'] == 'sample.1.0'
    assert change['current'] == 'Mounting Plate'
    assert change['proposed'] == 'Mounting Busbar'
    assert not change['default']
    assert '10158889-19' in change['label'] and 'Description' in change['label']
    assert any('10158889-20' in w and 'structured cell' in w for w in preview['warnings'])
    assert source.read_bytes() == original

    target = tmp_path / 'selected.docx'
    prepare_word(source, None, target, report, 'samples', {change['id']}, {})
    assert not prepare_word(target, None, None, report, 'samples', None, {})['changes']
    updated = Document(target).tables[0]
    assert updated.cell(1, 0)._tc.xpath('.//w:delText/text()') == ['Busbar']
    assert updated.cell(2, 0)._tc.xml == table.cell(2, 0)._tc.xml
    assert updated.cell(1, 1)._tc.xml == table.cell(1, 1)._tc.xml
    assert source.read_bytes() == original


def test_chapter_three_matches_reordered_parts_and_skips_ambiguous_material(tmp_path):
    source = tmp_path / 'samples.docx'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    table = doc.add_table(rows=4, cols=3)
    for row, values in zip(table.rows, [('Description','Part #','Housing Material'),('Socket','PN-SOCKET',''),
                                        ('Header','PN-HEADER',''),('Extra header','PN-HEADER','')]):
        for cell,value in zip(row.cells,values):
            cell.text=value
    doc.save(source)
    report = _report()
    one = replace(report.sample_rows[0],part_number='PN-HEADER',housing_material='nylon')
    two = replace(report.sample_rows[1],part_number='PN-SOCKET',housing_material='LCP')
    report = replace(report,sample_rows=(one,two))
    preview = prepare_word(source,None,None,report,'samples',None,{})
    changes = {item['id']:item['proposed'] for item in preview['changes']}
    assert changes.get('sample.1.2') == 'LCP'
    assert 'nylon' not in changes.values()
    assert any('PN-HEADER' in warning for warning in preview['warnings'])
