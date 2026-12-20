from io import BytesIO
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement
from PIL import Image
import pytest

from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.photo_slots import read_photo_slot


def image(color, size=(120, 80)):
    stream = BytesIO()
    Image.new('RGB', size, color).save(stream, 'PNG')
    return stream.getvalue()


def report(path, *, caption=True):
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_paragraph('Sample photo 1 · [To be confirmed]')
    doc.add_picture(BytesIO(image('red')))
    if caption:
        doc.add_paragraph('Figure 1: Samples')
    doc.add_paragraph('4. TEST DESCRIPTION')
    doc.add_picture(BytesIO(image('red')))
    doc.sections[0].header.paragraphs[0].text = 'unchanged'
    doc.save(path)


def item(target, color, caption='', **extra):
    return dict(target_id=target, content=image(color), caption=caption, **extra)


def test_exact_placeholder_and_replacement_with_multiple_additions_remap_all_slots(tmp_path):
    src, out = tmp_path/'original.docx', tmp_path/'out.docx'
    report(src)
    original = src.read_bytes()
    office = WordChapters()
    chapter, other = office.inspect(src)
    assert not other.get('sample_photos')
    slots = {s['kind']:s for s in chapter['sample_photos']}
    placeholder, figure = chapter['blocks']
    assert slots['placeholder']['id'] == placeholder['id']
    assert slots['existing']['slot_id'] == 'photo-1'
    assert slots['insert']['id'] == figure['id']
    result = {}
    assert office.apply(src, out, chapter['id'], [dict(id=figure['id'], text='Figure 1: Current samples')],
        sample_photos=[item(figure['id'], 'green', 'Front'), item('photo-1', 'blue', 'New view'),
                       item(placeholder['id'], 'orange'), item(figure['id'], 'yellow', 'Back')], photo_result=result)
    assert src.read_bytes() == original
    assert result.pop('paragraph_remap') == {'1':None, '2':3, '3':6, '4':7, '5':8}
    updated, following = office.inspect(out)
    caption = next(block for block in updated['blocks'] if block.get('text') == 'Figure 1: Current samples')
    assert result.pop('block_remap') == {
        placeholder['id']: [], figure['id']: [caption['id']],
        other['id']: [following['id']], other['blocks'][0]['id']: [following['blocks'][0]['id']],
    }
    assert result == {'slot_ids':['photo-3','photo-2','photo-1','photo-4'], 'remap':{'photo-2':'photo-5'}}
    for i, color in enumerate(['orange', 'blue', 'green', 'yellow', 'red'], 1):
        assert read_photo_slot(out, f'photo-{i}')[0] == image(color)
    doc = Document(out)
    assert not any('confirmed' in p.text for p in doc.paragraphs)
    assert any(p.text == 'Figure 1: Current samples' for p in doc.paragraphs)
    assert any('Front' in row.cells[0].text and 'Back' in row.cells[1].text for t in doc.tables for row in t.rows)
    with ZipFile(src) as before, ZipFile(out) as after:
        for name in before.namelist():
            if name not in ('word/document.xml','word/_rels/document.xml.rels','[Content_Types].xml'):
                assert before.read(name) == after.read(name)


def test_append_creates_editable_group_caption_then_pairs_next_addition_and_preserves_aspect(tmp_path):
    src, first, out = tmp_path/'src.docx', tmp_path/'first.docx', tmp_path/'out.docx'
    report(src, caption=False)
    office = WordChapters()
    chapter = office.inspect(src)[0]
    append = next(s['id'] for s in chapter['sample_photos'] if s['kind'] == 'insert')
    assert append.startswith('append-')
    office.apply(src, first, chapter['id'], [], sample_photos=[item(append,'green','A',group_caption='Sample views')])
    chapter = office.inspect(first)[0]
    group = next(b for b in chapter['blocks'] if b.get('text') == 'Sample views')
    assert group['editable']
    replacement = dict(target_id='photo-2', content=image('blue',(80,160)), caption='Updated')
    result = {}
    office.apply(first, out, chapter['id'], [], sample_photos=[replacement, item(group['id'],'orange','B')], photo_result=result)
    assert result['remap'] == {'photo-1':'photo-1','photo-3':'photo-4'}
    doc = Document(out)
    shape = doc.inline_shapes[1]
    assert abs(shape.width / shape.height - 0.5) < .001
    assert len(doc.tables) == 1
    row = doc.tables[0].rows[0]
    assert [c.text.strip() for c in row.cells] == ['Updated','B']
    assert row._tr.xpath('./w:trPr/w:cantSplit')
    assert all(c.paragraphs[-1].paragraph_format.keep_with_next for c in row.cells)


def test_rejects_cross_chapter_and_ambiguous_writes_and_protected_placeholder(tmp_path):
    src = tmp_path/'src.docx'
    report(src)
    doc = Document(src)
    doc.paragraphs[1].add_run()._r.append(OxmlElement('w:drawing'))
    doc.save(src)
    office = WordChapters()
    chapter = office.inspect(src)[0]
    placeholder = next(s for s in chapter['sample_photos'] if s['kind']=='placeholder')
    assert not placeholder['editable'] and placeholder['reason']
    for index, items in enumerate(([item('photo-2','red')], [item(placeholder['id'],'red')],
                                   [item('photo-1','red'), item('photo-1','green')])):
        with pytest.raises(ValueError):
            office.apply(src, tmp_path/f'{index}.docx', chapter['id'], [], sample_photos=items)


@pytest.mark.parametrize('header_uses_image', [False, True])
def test_only_unreferenced_replaced_media_is_removed(tmp_path, header_uses_image):
    src, out = tmp_path/'src.docx', tmp_path/'out.docx'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_picture(BytesIO(image('red')))
    if header_uses_image:
        doc.sections[0].header.paragraphs[0].add_run().add_picture(BytesIO(image('red')))
    doc.save(src)
    office = WordChapters()
    chapter = office.inspect(src)[0]
    office.apply(src, out, chapter['id'], [], sample_photos=[item('photo-1','blue')])
    with ZipFile(out) as archive:
        assert ('word/media/image1.png' in archive.namelist()) == header_uses_image
        assert b'media/image1.png' not in archive.read('word/_rels/document.xml.rels')
        if header_uses_image:
            assert archive.read('word/media/image1.png') == image('red')


def test_two_placeholders_share_one_row_even_in_reverse_request_order(tmp_path):
    src, out = tmp_path/'src.docx', tmp_path/'out.docx'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    for index in (1, 2):
        doc.add_paragraph(f'Sample photo {index} · [To be confirmed]')
    doc.add_paragraph('Figure 1: Samples')
    doc.save(src)
    office = WordChapters()
    chapter = office.inspect(src)[0]
    first, second, _ = chapter['sample_photos']
    result = {}
    office.apply(src, out, chapter['id'], [], sample_photos=[
        item(second['id'],'blue','B'), item(first['id'],'red','A')], photo_result=result)
    assert result['slot_ids'] == ['photo-2','photo-1']
    doc = Document(out)
    assert len(doc.tables) == 1
    assert [c.text.strip() for c in doc.tables[0].rows[0].cells] == ['A','B']
    assert all(c.paragraphs[0]._p.xpath('.//w:drawing') and len(c.paragraphs) == 1
               for c in doc.tables[0].rows[0].cells)


def test_cropped_photo_is_preview_only_and_source_is_unchanged(tmp_path):
    from docx.oxml.ns import qn

    src = tmp_path/'src.docx'
    report(src)
    doc = Document(src)
    fill = doc.element.xpath('.//pic:blipFill')[0]
    crop = OxmlElement('a:srcRect')
    crop.set('l', '1000')
    fill.insert(1, crop)
    assert fill.find(qn('a:blip')) is not None
    doc.save(src)
    original = src.read_bytes()
    office = WordChapters()
    chapter = office.inspect(src)[0]
    existing = next(s for s in chapter['sample_photos'] if s['kind']=='existing')
    assert not existing['editable'] and existing['reason']
    with pytest.raises(ValueError):
        office.apply(src, tmp_path/'out.docx', chapter['id'], [], sample_photos=[item(existing['id'],'blue')])
    assert src.read_bytes() == original


@pytest.mark.parametrize('count,reference,titles', [
    (1, 'Figure 1', ['Figure 1: Sample views']),
    (2, 'Figures 1&2', ['Figures 1&2: Sample views']),
    (3, 'Figures 1~3', ['Figures 1~3: Sample views']),
    (4, 'Figures 1~4', ['Figures 1&2: Sample views', 'Figures 3&4: Mounted']),
])
def test_new_photo_groups_build_titles_and_reference_together(tmp_path, count, reference, titles):
    src, target = tmp_path / 'form.docx', tmp_path / 'samples.docx'
    lead = 'Details of the submitted samples are given in the table below'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_paragraph(lead + '.')
    doc.add_paragraph('4. TESTS')
    doc.add_paragraph('See Figure 5.')
    doc.save(src)
    office = WordChapters()
    chapter = next(c for c in office.inspect(src) if c['number'] == 3)
    assert 'Figure 5' in chapter['sample_reference_warning']
    append = chapter['sample_photos'][-1]['id']
    requests = [item(append, color) for color in ('red','black','blue','green')[:count]]
    if count == 4:
        requests[2]['group_caption'] = 'Mounted'
    office.apply(src, target, chapter['id'], [], sample_photos=requests)
    output = Document(target)
    assert [p.text for p in output.paragraphs][1:-2] == [lead + ' and illustrated in ' + reference + '.', *titles]
    assert len(output.inline_shapes) == count
    assert len(output.tables) == (count+1)//2
    assert len(output.tables[-1].columns) == (1 if count % 2 else 2)
    assert output.paragraphs[-1].text == 'See Figure 5.'
    if count == 4:
        with pytest.raises(ValueError, match='Figure 5'):
            office.apply(src, tmp_path / 'bad.docx', chapter['id'], [], sample_photos=requests+[item(append,'red')])
