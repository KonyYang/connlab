"""Public Word round trips of complete Chapter 3 photo groups."""

from io import BytesIO
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement
import pytest

from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.photo_slots import read_photo_slot
from tests.unit.report_authoring.test_sample_photos import image


LEAD = 'Details of the submitted samples are given in the table below'
COLORS = ['red', 'green', 'orange', 'yellow', 'brown', 'blue']


def _base(path):
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_paragraph(LEAD + '.')
    doc.add_paragraph('Above information was supplied by the requestor.')
    doc.add_paragraph('4. TEST DESCRIPTION')
    doc.add_picture(BytesIO(image('purple')))
    doc.add_paragraph('Figure 1: Setup')
    doc.add_table(1, 1).cell(0, 0).text = 'See Fig. 1.'
    doc.save(path)


def _group(colors, title='Pin & socket', layout='auto'):
    return dict(caption=title, layout=layout, photos=[
        dict(content=image(color, (210, 90)), caption=color) for color in colors])


@pytest.mark.parametrize('parts,counts', [
    ([1], [1]), ([3], [1, 2]), ([4], [2, 2]), ([5], [1, 2, 2]), ([6], [2, 2, 2]), ([2, 2], [2, 2]),
])
def test_groups_number_and_fit_without_cropping_or_losing_later_references(tmp_path, parts, counts):
    source, target = tmp_path/'in.docx', tmp_path/'out.docx'
    _base(source)
    office = WordChapters()
    chapter = office.inspect(source)[0]
    groups, count = [], 0
    for size in parts:
        groups.append(_group(COLORS[count:count + size]))
        count += size
    result = {}
    office.apply(source, target, chapter['id'], [], sample_photos={'groups': groups}, photo_result=result)
    assert result['remap'] == {'photo-1': f'photo-{count + 1}'}
    doc = Document(target)
    assert len(doc.inline_shapes) == count + 1
    assert [len(t._tbl.xpath('.//w:drawing')) for t in doc.tables[:-1]] == counts
    assert len({t._tbl.xpath('./w:tblPr/w:tblW/@w:w')[0] for t in doc.tables[:-1]}) == 1
    for table, size in zip(doc.tables, counts):
        if size == 1:
            assert table._tbl.xpath('./w:tr/w:tc/w:tcPr/w:gridSpan/@w:val') == ['2']
    for t in doc.tables[:-1]:
        assert t.rows[0]._tr.xpath('./w:trPr/w:cantSplit')
        for cell in t.rows[0].cells:
            assert cell.paragraphs[0].paragraph_format.keep_with_next
    for shape in list(doc.inline_shapes)[:-1]:
        assert abs(shape.width / shape.height - 210 / 90) < 0.001
    assert not doc._element.xpath('//a:srcRect')
    assert doc.paragraphs[1].text == LEAD + ' and illustrated in ' + ('Figure 1.' if count == 1 else f'Figures 1~{count}.')
    assert doc.paragraphs[-1].text == f'Figure {count + 1}: Setup'
    assert doc.tables[-1].cell(0, 0).text == f'See Fig. {count + 1}.'
    if len(parts) == 2:
        assert 'Figures 1&2: Pin & socket' in [p.text for p in doc.paragraphs]
        assert 'Figures 3&4: Pin & socket' in [p.text for p in doc.paragraphs]
    reopened = office.inspect(target)[0]['photo_plan']
    assert [len(group['photos']) for group in reopened['groups']] == parts
    assert [p['caption'] for g in reopened['groups'] for p in g['photos']] == COLORS[:count]
    assert read_photo_slot(target, f'photo-{count + 1}')[0] == image('purple')


def test_reference_update_keeps_external_specification_and_edited_suffix(tmp_path):
    src, target = tmp_path/'a.docx', tmp_path/'b.docx'
    _base(src)
    doc = Document(src)
    doc.add_paragraph('Figure 1 of EIA-364-xx. See Figure 1. IEC 60512, Figure 7.')
    doc.save(src)
    office = WordChapters()
    chapter = office.inspect(src)[0]
    edit = dict(id=chapter['blocks'][0]['id'], text=LEAD + '. Supplied by the customer.')
    office.apply(src, target, chapter['id'], [edit], sample_photos={'groups': [_group(['red', 'blue'])]})
    saved = Document(target)
    assert saved.paragraphs[1].text == LEAD + ' and illustrated in Figures 1&2. Supplied by the customer.'
    assert saved.paragraphs[-1].text == 'Figure 1 of EIA-364-xx. See Figure 3. IEC 60512, Figure 7.'
    doc.add_paragraph('Refer to Figure 2a and 2b.')
    doc.save(src)
    with pytest.raises(ValueError, match='special figure'):
        office.apply(src, tmp_path/'c.docx', chapter['id'], [], sample_photos={'groups': [_group(['red'])]})


def test_existing_slots_are_reordered_replaced_removed_and_renumbered(tmp_path):
    src, first, second, final = (tmp_path/name for name in ['a.docx', 'b.docx', 'c.docx', 'd.docx'])
    _base(src)
    office = WordChapters()
    chapter = office.inspect(src)[0]
    office.apply(src, first, chapter['id'], [], sample_photos={'groups': [_group(COLORS[:3])]})
    chapter = office.inspect(first)[0]
    group = chapter['photo_plan']['groups'][0]
    group.update(layout='single', photos=[
        group['photos'][2], dict(content=image('black'), replaced_slot_id='photo-2', caption='replacement')])
    result = {}
    office.apply(first, second, chapter['id'], [], sample_photos={'groups': [group]}, photo_result=result)
    assert result['remap'] == {'photo-3': 'photo-1', 'photo-4': 'photo-3'}
    assert read_photo_slot(second, 'photo-1')[0] == image('orange', (210, 90))
    assert read_photo_slot(second, 'photo-2')[0] == image('black')
    assert [len(t._tbl.xpath('./w:tr/w:tc')) for t in Document(second).tables] == [1, 1, 1]
    chapter = office.inspect(second)[0]
    office.apply(second, final, chapter['id'], [], sample_photos={'groups': []}, photo_result=result)
    doc = Document(final)
    assert result['remap'] == {'photo-3': 'photo-1'}
    assert len(doc.inline_shapes) == 1
    assert doc.paragraphs[1].text == LEAD + '.'
    assert doc.paragraphs[-1].text == 'Figure 1: Setup'
    with ZipFile(final) as package:
        assert not any(name.startswith('word/media/sample-') for name in package.namelist())


def test_historical_markups_are_kept_while_caption_is_edited(tmp_path):
    src, target = tmp_path/'source.docx', tmp_path/'target.docx'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_paragraph(LEAD + ' and illustrated in Figure 1.')
    doc.add_picture(BytesIO(image('green')))
    crop = OxmlElement('a:srcRect')
    crop.set('l', '1500')
    doc._element.xpath('.//pic:blipFill')[0].insert(1, crop)
    doc.add_paragraph('Figure 1: Hand caption')
    doc.save(src)
    office = WordChapters()
    chapter = office.inspect(src)[0]
    group = chapter['photo_plan']['groups'][0]
    assert group['locked']
    group['caption'] = 'Updated title'
    office.apply(src, target, chapter['id'], [], sample_photos={'groups': [group]})
    assert Document(target)._element.xpath('.//a:srcRect/@l') == ['1500']
    assert Document(target).paragraphs[-1].text == 'Figure 1: Updated title'
    with pytest.raises(ValueError, match='Word'):
        office.apply(src, tmp_path/'invalid.docx', chapter['id'], [], sample_photos={'groups': []})


def test_regroup_keeps_manual_phrasing_and_follows_specific_photo_references(tmp_path):
    src, first, merged = (tmp_path/name for name in ('source.docx', 'first.docx', 'merged.docx'))
    _base(src)
    office = WordChapters()
    chapter = office.inspect(src)[0]
    office.apply(src, first, chapter['id'], [], sample_photos={'groups': [_group(['red', 'green']), _group(['blue'])]})
    doc = Document(first)
    doc.paragraphs[1].text = 'The plated contacts are visible in Figure 1. Keep this customer note.'
    doc.add_paragraph('See Figures 1&3 before mating.')
    doc.save(first)
    chapter = office.inspect(first)[0]
    groups = chapter['photo_plan']['groups']
    photos = groups[1]['photos'] + groups[0]['photos']
    office.apply(first, merged, chapter['id'], [], sample_photos={'groups': [
        dict(photos=photos, caption='Combined views', layout='pairs')]})
    doc = Document(merged)
    assert doc.paragraphs[1].text == 'The plated contacts are visible in Figure 2. Keep this customer note.'
    assert doc.paragraphs[-1].text == 'See Figures 2&1 before mating.'
    assert [len(table._tbl.xpath('./w:tr/w:tc')) for table in doc.tables[:-1]] == [2, 1]
    assert office.inspect(merged)[0]['photo_plan']['groups'][0]['caption'] == 'Combined views'
    with pytest.raises(ValueError, match='still referenced'):
        office.apply(first, tmp_path/'deleted.docx', chapter['id'], [], sample_photos={'groups': []})


def test_later_auto_number_fields_require_manual_review(tmp_path):
    source = tmp_path/'complex.docx'
    _base(source)
    doc = Document(source)
    field = OxmlElement('w:instrText')
    field.text = ' SEQ Figure '
    doc.add_paragraph().add_run()._r.append(field)
    doc.save(source)
    office = WordChapters()
    chapter = office.inspect(source)[0]
    with pytest.raises(ValueError, match='Figure fields'):
        office.apply(source, tmp_path/'blocked.docx', chapter['id'], [],
                     sample_photos={'groups': [_group(['red', 'green'])]})


def test_only_owned_presentation_changes_follow_a_photo_that_moves():
    from backend.application.report_authoring.photo_evidence import active_photos

    prior = dict(slot_id='photo-4', caption='Figure 4: Verified title', height_emu=100, media_sha256='original')
    approved = {'evidence': {'assignments': [{'slot_id': 'photo-4', 'source_id': 'S1'}],
                             'photo_plan': {'matrix_id': 'reviewed'}, 'applied_photo_slots': [prior]}}
    changes = dict(caption=['Figure 4: External title', 'Figure 5: External title'],
                   height_emu=[100, 95], media_sha256=['original', 'wrong'])
    moved = {'evidence': {'photo_slot_remap': {'photo-4': 'photo-5'}, 'sample_slot_changes': {'photo-4': changes}}}
    _, snapshot, matrix = active_photos([moved, approved])['photo-5']
    assert matrix == 'reviewed'
    assert snapshot == {**prior, 'height_emu': 95, 'slot_id': 'photo-5'}


def test_later_caption_sharing_drawing_and_deleted_revision_only_changes_active_digits(tmp_path):
    source, target = tmp_path/'mixed.docx', tmp_path/'new.docx'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_paragraph(LEAD + '.')
    doc.add_paragraph('4. TEST DESCRIPTION')
    mixed = doc.add_paragraph()
    mixed.add_run().add_picture(BytesIO(image('purple')))
    mixed.add_run().add_break()
    mixed.add_run('Figure ')
    mixed.add_run('9~1').bold = True
    mixed.add_run('1: Setup')
    moved = OxmlElement('w:moveFrom')
    old = mixed.add_run('Figure 7: Old')
    moved.append(old._r)
    mixed._p.append(moved)
    doc.save(source)
    office = WordChapters()
    chapter = office.inspect(source)[0]
    office.apply(source, target, chapter['id'], [], sample_photos={'groups': [_group(['red'])]})
    final = Document(target)
    assert 'Figure 10~12: Setup' in final.paragraphs[-1].text
    assert final._element.xpath('//w:moveFrom//w:t/text()') == ['Figure 7: Old']
    assert read_photo_slot(target, 'photo-2')[0] == image('purple')
