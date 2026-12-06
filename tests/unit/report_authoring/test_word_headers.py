from zipfile import ZipFile

from docx import Document
from docx.enum.section import WD_SECTION
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches
from lxml import etree
import pytest

from backend.infrastructure.office.report_authoring.word_headers import WordHeaders


def form(header, number):
    tbl = header.add_table(rows=4, cols=4, width=Inches(7))
    for index, (labels, values) in enumerate((
        (('REPORT NO.', 'DATE OF REPORT', 'DATES TESTED', 'TESTED BY'), (number, '01/Dec/2026', '27–30 Nov', 'Engineer')),
        (('REQUESTOR', 'TITLE', 'Prepared By/Title', 'Approved By/Title'), ('Requester', 'Qualification', 'Engineer', 'Manager')),
    )):
        for col, (label, value) in enumerate(zip(labels, values)):
            tbl.cell(index*2, col).text = label
            tbl.cell(index*2+1, col).text = value
    for cell, job in ((tbl.cell(3,2), 'Lab Test Engineer'), (tbl.cell(3,3), 'Lab Manager')):
        p = cell.add_paragraph(job)
        p.runs[0].italic = True
        sdt = OxmlElement('w:sdt')
        props = OxmlElement('w:sdtPr')
        props.append(OxmlElement('w:comboBox'))
        sdt.append(props)
        content = OxmlElement('w:sdtContent')
        content.append(p._p)
        sdt.append(content)
        cell._tc.append(sdt)
    return tbl


def field(paragraph, kind):
    run = paragraph.add_run()
    node = OxmlElement('w:fldChar')
    node.set(qn('w:fldCharType'), kind)
    run._r.append(node)


def sample(path):
    doc = Document()
    first = doc.sections[0]
    first.different_first_page_header_footer = True
    doc.settings.odd_and_even_pages_header_footer = True
    form(first.first_page_header, 'DL-2026-07-115')
    first.header.paragraphs[0].text = 'DL-2026-07-115'
    first.even_page_header.paragraphs[0].text = 'Even page applies to Group 1'
    second = doc.add_section(WD_SECTION.NEW_PAGE)
    second.header.is_linked_to_previous = False
    p = second.header.paragraphs[0]
    p.add_run('Report No. ').italic = True
    p.add_run('DL-2026-').bold = True
    p.add_run('07-115')
    p.add_run('\tPage ')
    field(p,'begin')
    code = OxmlElement('w:instrText')
    code.text = ' PAGE '
    p.add_run()._r.append(code)
    field(p,'separate')
    p.add_run('3')
    field(p,'end')
    first.even_page_header.paragraphs[0].add_run()._r.append(OxmlElement('w:drawing'))
    second.header.add_paragraph('Internal copy')
    second.footer.paragraphs[0].text = 'DL-2026-07-115'
    doc.add_paragraph('1. PURPOSE')
    doc.add_paragraph('Keep DL-2026-07-115 in the history.')
    doc.save(path)


def part_bytes(path):
    with ZipFile(path) as archive:
        return {name:archive.read(name) for name in archive.namelist()}


def test_unlinked_report_number_uses_supported_registration_suffix(tmp_path):
    path = tmp_path / 'legacy-suffix.docx'
    word = Document()
    header = word.sections[0].header
    number = 'DL-2026-09-002A Rev.B'
    header.paragraphs[0].text = 'Report No. ' + number
    header.add_paragraph(f'{number} | Page 2')
    header.add_paragraph(f'Review notes for {number}')
    word.save(path)

    fields = WordHeaders().inspect(path)['blocks']
    assert [field['text'] for field in fields if field.get('report_number_alias')] == [
        'Report No. ' + number, f'{number} | Page 2']


def test_native_first_and_linked_continuation_headers_preserve_fields_formatting_and_body(tmp_path):
    src, out = tmp_path/'base.docx', tmp_path/'updated.docx'
    sample(src)
    original = src.read_bytes()
    writer = WordHeaders()
    blocks = writer.inspect(src)['blocks']
    first = {b['field_key']:b for b in blocks if b['header_area']=='first'}
    assert len(first) == 10 and 'Sections 1, 2' in first['approved_title']['header_variant']
    linked = [b for b in blocks if b['field_key']=='linked_report_number']
    assert len(linked) == 2 and all(not b['editable'] and b['linked_field_id']==first['report_number']['id'] for b in linked)
    note = next(b for b in blocks if b['text']=='Internal copy')
    assert writer.apply(src,out,'header',[
        {'id':first['report_number']['id'], 'text':'DL-2026-12-004A'},
        {'id':first['approved_by']['id'], 'text':'Reviewer Two'},
        {'id':first['approved_title']['id'], 'text':'Lab Team Leader'},
        {'id':note['id'], 'text':'Customer copy'},
    ])
    assert src.read_bytes() == original
    changed = writer.inspect(out)['blocks']
    current = {b['field_key']:b['text'] for b in changed if b['header_area']=='first'}
    assert current['tested_by'] == current['prepared_by'] == 'Engineer'
    assert (current['prepared_title'],current['approved_by'],current['approved_title']) == ('Lab Test Engineer','Reviewer Two','Lab Team Leader')
    assert all('DL-2026-12-004A' in b['text'] for b in changed if b['field_key']=='linked_report_number')
    assert any(b['text']=='Customer copy' for b in changed)
    old, new = part_bytes(src), part_bytes(out)
    changed_parts = [n for n in old if old[n]!=new[n]]
    assert len(changed_parts) == 3 and all(n.startswith('word/header') for n in changed_parts)
    assert old.keys()==new.keys()
    ns = {'w':qn('w:r').split('}')[0][1:]}
    for name in changed_parts:
        before, after = etree.fromstring(old[name]), etree.fromstring(new[name])
        for expr in ('//w:sdtPr','//w:rPr','//w:drawing','//w:fldChar','//w:instrText'):
            assert [etree.tostring(t) for t in before.xpath(expr,namespaces=ns)] == [
                etree.tostring(t) for t in after.xpath(expr,namespaces=ns)]
    with pytest.raises(ValueError, match='changed'):
        writer.apply(out,tmp_path/'stale.docx','header',[{'id':first['report_number']['id'],'text':'other'}])
    preserved = out.read_bytes()
    with pytest.raises(ValueError, match='editable'):
        writer.apply(src,out,'header',[{'id':first['tested_by']['id'],'text':'unexpected'},{'id':linked[0]['id'],'text':'other'}])
    assert out.read_bytes() == preserved


def test_noop_and_different_first_page_are_respected(tmp_path):
    doc = Document()
    doc.sections[0].first_page_header.paragraphs[0].text = 'Inactive first-page text'
    doc.sections[0].even_page_header.paragraphs[0].text = 'Inactive even-page text'
    doc.sections[0].header.paragraphs[0].text = 'Running header'
    path, out = tmp_path/'src.docx', tmp_path/'out.docx'
    doc.save(path)
    office = WordHeaders()
    blocks = office.inspect(path)['blocks']
    assert [b['text'] for b in blocks] == ['Running header']
    assert not office.apply(path,out,'header',[{'id':blocks[0]['id'],'text':'Running header'}])
    assert path.read_bytes()==out.read_bytes()


def test_explicit_later_form_preserves_its_own_fields_and_shared_number_preview(tmp_path):
    doc = Document()
    first = doc.sections[0]
    first.different_first_page_header_footer=True
    form(first.first_page_header,'DL-2026-07-115')
    second=doc.add_section(WD_SECTION.NEW_PAGE)
    second.header.is_linked_to_previous=False
    form(second.header,'DL-2026-07-115')
    path, out = tmp_path/'src.docx',tmp_path/'out.docx'
    doc.save(path)
    office=WordHeaders()
    blocks=office.inspect(path)['blocks']
    template=next(b for b in blocks if b['field_key']=='report_number')
    assert any(b['field_key']=='linked_report_number' and b['header_area']=='continuation' for b in blocks)
    assert any(b['field_key']=='approved_by' and b['header_area']=='continuation' for b in blocks)
    office.apply(path,out,'header',[{'id':template['id'],'text':'DL-2026-07-115B'}])
    assert [b['text'] for b in office.inspect(out)['blocks'] if b['field_key'] in ('report_number','linked_report_number')] == ['DL-2026-07-115B']*2


@pytest.mark.parametrize('cover_number', ['WW-XXXX-YY-ZZZ','DL-2026-07-013'])
def test_e3707_number_placeholders_bind_only_in_number_slots(tmp_path, cover_number):
    doc=Document()
    first=doc.sections[0]
    first.different_first_page_header_footer=True
    form(first.first_page_header,cover_number)
    first.header.paragraphs[0].text='XX-YY-ZZZ'
    first.header.add_paragraph('Do not use XX-YY-ZZZ as an approval code.')
    first.header.add_paragraph(f'Report No. {cover_number}-CR')
    first.header.add_paragraph(f'Report No. {cover_number} Rev.A')
    second=doc.add_section(WD_SECTION.NEW_PAGE)
    second.header.is_linked_to_previous=False
    second.header.paragraphs[0].text=f'Report No. {cover_number}'
    src, target=tmp_path/'template.docx',tmp_path/'report.docx'
    doc.save(src)
    office=WordHeaders()
    blocks=office.inspect(src)['blocks']
    owner=next(b for b in blocks if b['field_key']=='report_number')
    assert [b['text'] for b in blocks if b.get('linked_field_id')==owner['id']] == ['XX-YY-ZZZ', f'Report No. {cover_number}']
    office.apply(src,target,'header',[{'id':owner['id'],'text':'DL-2026-12-004'}])
    updated=[b['text'] for b in office.inspect(target)['blocks']]
    assert 'DL-2026-12-004' in updated and 'Report No. DL-2026-12-004' in updated
    assert 'Do not use XX-YY-ZZZ as an approval code.' in updated
    assert f'Report No. {cover_number}-CR' in updated
    assert f'Report No. {cover_number} Rev.A' in updated


@pytest.mark.parametrize('wrong_part',['document.xml','footer1.xml'])
def test_header_relationship_cannot_expose_body_or_footer(tmp_path, wrong_part):
    doc=Document()
    doc.sections[0].header.paragraphs[0].text='Old Header'
    doc.sections[0].footer.paragraphs[0].text='Protected footer'
    doc.add_paragraph('Protected body')
    src, bad=tmp_path/'src.docx',tmp_path/'wrong-rel.docx'
    doc.save(src)
    with ZipFile(src) as old, ZipFile(bad,'w') as new:
        for part in old.infolist():
            data=old.read(part)
            if part.filename == 'word/_rels/document.xml.rels':
                xml=etree.fromstring(data)
                next(r for r in xml if r.get('Type').endswith('/header')).set('Target',wrong_part)
                data=etree.tostring(xml)
            new.writestr(part,data)
    assert WordHeaders().inspect(bad)['blocks'] == []
