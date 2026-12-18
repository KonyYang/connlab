"""Chapter 6 photographs belong to one verified Word results grid, never its cells."""

from io import BytesIO
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement
import pytest

from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.photo_slots import read_photo_slot
from backend.infrastructure.office.report_authoring.results_worksheet import read_result_tables
from tests.unit.report_authoring.test_sample_photo_plan import _group


def _grid(doc, label):
    doc.add_paragraph(f'Group {label} Test Results')
    table = doc.add_table(2, 6)
    for row, values in zip(table.rows, (
        ('Step', 'Test', 'Requirement', 'Step Description', 'Result', 'Comment'),
        ('1a', 'Visual Examination', 'No damage', 'Final', 'No detriment', 'Pass'),
    )):
        for cell, value in zip(row.cells, values):
            cell.text = value
    return table


def _base(path, *labels, sample=False):
    doc = Document()
    if sample:
        doc.add_paragraph('3. SAMPLE DESCRIPTION')
        doc.add_paragraph('Details of the submitted samples are given in the table below.')
    doc.add_paragraph('6. TEST RESULTS')
    for label in labels:
        _grid(doc, label)
    doc.add_paragraph('7. TEST EQUIPMENT')
    doc.save(path)


def _chapter(source):
    return next(c for c in WordChapters().inspect(source) if c['number'] == 6)


def _write(source, target, label, groups):
    receipt = {}
    WordChapters().apply(source, target, _chapter(source)['id'], [], photo_result=receipt,
                         sample_photos={'group_label': label, 'groups': groups})
    return receipt


def test_results_photos_follow_the_report_order_and_keep_the_next_grid_separate(tmp_path):
    source, samples, initial, updated = [tmp_path / name for name in ('a.docx', 'b.docx', 'c.docx', 'd.docx')]
    _base(source, '1', '2a', sample=True)
    office = WordChapters()
    office.apply(source, samples, office.inspect(source)[0]['id'], [], sample_photos={
        'groups': [_group(['orange', 'pink'], 'CPI-500 Rec Receptacles')]})
    _write(samples, initial, '2a', [_group(['purple'], 'Later')])
    setup = _group(['black', 'yellow'], 'Setup of Thermal Shock Testing')
    final = _group(['red', 'blue', 'green'], 'Visual Examination of Samples after Thermal Shock Testing')
    receipt = _write(initial, updated, '1', [setup, final])
    assert receipt['remap'] == {'photo-1': 'photo-1', 'photo-2': 'photo-2', 'photo-3': 'photo-8'}
    assert receipt['slot_ids'] == [f'photo-{i}' for i in range(3, 8)]
    assert read_result_tables(updated.read_bytes()) == read_result_tables(samples.read_bytes())
    doc = Document(updated)
    assert [p.text for p in doc.paragraphs if p.text.startswith('Figure')] == [
        'Figures 1&2: CPI-500 Rec Receptacles', 'Figures 3&4: Setup of Thermal Shock Testing',
        'Figures 5~7: Visual Examination of Samples after Thermal Shock Testing', 'Figure 8: Later',
    ]
    assert [len(t.columns) for t in doc.tables] == [2, 6, 2, 3, 6, 2]
    assert [len(t._tbl.xpath('.//w:drawing')) for t in doc.tables] == [2, 0, 2, 3, 0, 1]
    assert doc.tables[2]._tbl.getprevious().tag.endswith('}p')
    assert doc.tables[3]._tbl.getnext().getnext().xpath('./w:r/w:t/text()') == ['Group 2a Test Results']
    assert all(cell.paragraphs[0].paragraph_format.keep_with_next for cell in doc.tables[3].rows[0].cells)
    assert doc.tables[3]._tbl.xpath('./w:tr/w:trPr/w:cantSplit')
    assert all(abs(shape.width / shape.height - 210 / 90) < 0.001 for shape in doc.inline_shapes)
    result = _chapter(updated)['result_photos']
    assert [(item['group_label'], item['photo_plan']['start']) for item in result] == [('1', 3), ('2a', 8)]
    assert [p['caption'] for p in result[0]['photo_plan']['groups'][1]['photos']] == ['red', 'blue', 'green']
    outline, _ = office.report_outline(updated, updated.read_bytes())
    assert next(c for c in outline if c['number'] == 6)['result_photos'] == result
    assert len([b for b in _chapter(updated)['blocks'] if b['kind'] == 'table']) == 2
    reopened = tmp_path / 'again.docx'
    repeat = _write(updated, reopened, '1', result[0]['photo_plan']['groups'])
    assert repeat['slot_ids'] == receipt['slot_ids']
    with ZipFile(updated) as before, ZipFile(reopened) as after:
        assert before.read('word/document.xml') == after.read('word/document.xml')
        assert sorted(before.namelist()) == sorted(after.namelist())


def test_one_group_can_move_replace_rotate_and_remove_photos_without_reimport(tmp_path):
    source, first, second, third = [tmp_path / name for name in ('a.docx', 'b.docx', 'c.docx', 'd.docx')]
    _base(source, '1', '2')
    one, two = _group(['green', 'blue'], 'First'), _group(['red'], 'Second')
    one['photos'][0]['rotation_degrees'] = 90
    _write(source, first, '1', [one, two])
    groups = _chapter(first)['result_photos'][0]['photo_plan']['groups']
    assert groups[0]['photos'][0]['rotation'] == 90 * 60000
    assert not any(g.get('locked') for g in groups)
    groups[0]['photos'][0]['rotation_degrees'] = 270
    replacement = dict(_group(['black'])['photos'][0], replaced_slot_id='photo-2')
    groups[0]['photos'][1] = replacement
    receipt = _write(first, second, '1', groups[::-1])
    assert receipt['remap'] == {'photo-1': 'photo-2', 'photo-3': 'photo-1'}
    assert receipt['slot_changes']['photo-1']['rotation'] == [90 * 60000, 0]
    assert read_photo_slot(second, 'photo-2')[0] == one['photos'][0]['content']
    assert read_photo_slot(second, 'photo-3')[0] == replacement['content']
    assert [p.text for p in Document(second).paragraphs if p.text.startswith('Figure')] == [
        'Figure 1: Second', 'Figures 2&3: First']
    _write(second, third, '1', [])
    assert not _chapter(third)['result_photos'][0]['photo_plan']['groups']
    with ZipFile(third) as archive:
        assert not any(name.startswith('word/media/sample-') for name in archive.namelist())


@pytest.mark.parametrize('tag', ['sym', 'footnoteReference', 'endnoteReference', 'instrText', 'moveFrom'])
def test_manual_run_inside_a_managed_gallery_is_never_silently_discarded(tmp_path, tag):
    from docx.oxml import OxmlElement
    source, edited, appended = (tmp_path / name for name in ('source.docx', 'edited.docx', 'added.docx'))
    _base(source, '1')
    _write(source, edited, '1', [_group(['red'])])
    manual = Document(edited)
    manual.tables[-1].cell(0, 0).paragraphs[0].add_run()._r.append(OxmlElement('w:' + tag))
    manual.save(edited)
    group, = _chapter(edited)['result_photos'][0]['photo_plan']['groups']
    assert group['locked']
    for plan in ([], [dict(group, photos=[dict(group['photos'][0], rotation_degrees=90)])]):
        with pytest.raises(ValueError, match='Word'):
            _write(edited, tmp_path / 'unsafe.docx', '1', plan)
    _write(edited, appended, '1', [group, _group(['blue'])])
    assert len(Document(appended)._element.xpath('//w:' + tag)) == 1


def test_manual_photo_tables_are_visible_and_protected(tmp_path):
    source = tmp_path / 'manual.docx'
    doc = Document()
    doc.add_paragraph('6. TEST RESULTS')
    _grid(doc, '2')
    doc.add_paragraph('')
    table = doc.add_table(1, 3)
    for cell, photo in zip(table.rows[0].cells, _group(['red', 'green', 'blue'])['photos']):
        cell.paragraphs[0].add_run().add_picture(BytesIO(photo['content']))
    doc.add_paragraph('Figures 1~3: Hand caption')
    doc.save(source)
    plan = _chapter(source)['result_photos'][0]['photo_plan']
    assert plan['groups'][0]['locked']
    assert plan['groups'][0]['caption'] == 'Hand caption'
    assert plan['groups'][0]['layout'] == 'triples'
    for groups in ([], [{**plan['groups'][0], 'caption': 'Changed'}]):
        with pytest.raises(ValueError, match='Word'):
            _write(source, tmp_path / 'unsafe.docx', '2', groups)


def test_bad_group_identity_or_slot_cannot_write_another_table(tmp_path):
    source, first = tmp_path / 'source.docx', tmp_path / 'a.docx'
    _base(source, '1', '2')
    _write(source, first, '1', [_group(['pink'])])
    groups = _chapter(first)['result_photos'][0]['photo_plan']['groups']
    with pytest.raises(ValueError, match='photo'):
        _write(first, tmp_path / 'other.docx', '2', groups)
    with pytest.raises(ValueError, match='Group'):
        _write(first, tmp_path / 'unknown.docx', '3', groups)
    with pytest.raises(ValueError, match='chapter|Chapter'):
        WordChapters().apply(first, tmp_path / 'unsafe.docx', _chapter(first)['id'], [],
                             sample_photos={'groups': groups})
    repeated = tmp_path / 'repeated.docx'
    _base(repeated, 'A', 'a')
    assert _chapter(repeated).get('result_photos_warning')
    with pytest.raises(ValueError, match='Group'):
        _write(repeated, tmp_path / 'duplicate.docx', 'A', [_group(['pink'])])


def test_drawing_without_caption_is_not_assumed_to_belong_to_the_group_editor(tmp_path):
    source = tmp_path / 'source.docx'
    doc = Document()
    doc.add_paragraph('6. TEST RESULTS')
    _grid(doc, '1')
    doc.add_picture(BytesIO(_group(['red'])['photos'][0]['content']))
    _grid(doc, '2')
    doc.save(source)
    entries = _chapter(source)['result_photos']
    assert entries[0].get('issue')
    assert entries[1].get('photo_plan')
    with pytest.raises(ValueError, match='Word'):
        _write(source, tmp_path / 'unsafe.docx', '1', [_group(['pink'])])


def test_result_cell_protection_is_preserved_when_reading_only_the_photo_boundaries(tmp_path):
    source = tmp_path / 'protected.docx'
    doc = Document()
    doc.add_paragraph('6. TEST RESULTS')
    grid = _grid(doc, '1')
    paragraph = grid.cell(1, 4).paragraphs[0]
    paragraph._p.append(OxmlElement('w:fldSimple'))
    doc.save(source)
    assert _chapter(source)['result_photos'][0]['group_label'] == '1'
    with pytest.raises(ValueError, match='result cell'):
        read_result_tables(source.read_bytes())


def test_chapter_three_can_request_triples_and_rotate_an_existing_photo(tmp_path):
    source, first, final = (tmp_path / name for name in ('source.docx', 'a.docx', 'b.docx'))
    _base(source, '1', sample=True)
    office = WordChapters()
    plan = {'groups': [_group(['red', 'green', 'blue'], layout='triples')]}
    office.apply(source, first, office.inspect(source)[0]['id'], [], sample_photos=plan)
    chapter = office.inspect(first)[0]
    group = chapter['photo_plan']['groups'][0]
    assert group['layout'] == 'triples'
    group['photos'][1]['rotation_degrees'] = 90
    office.apply(first, final, chapter['id'], [], sample_photos={'groups': [group]})
    doc = Document(final)
    assert len(doc.tables[0].columns) == 3
    assert doc.tables[0]._tbl.xpath('.//a:xfrm/@rot') == ['5400000']
    assert read_photo_slot(first, 'photo-2') == read_photo_slot(final, 'photo-2')
    assert _chapter(final)['result_photos'][0]['photo_plan']['start'] == 4


@pytest.mark.parametrize('count', [4, 5])
def test_triples_with_a_partial_row_keep_the_same_grid_after_word_merges_tables(tmp_path, count):
    source, first = tmp_path / 'a.docx', tmp_path / 'b.docx'
    _base(source, 'A')
    colors = ['red', 'green', 'blue', 'orange', 'yellow'][:count]
    _write(source, first, 'A', [_group(colors, layout='triples')])
    doc = Document(first)
    _, upper, lower = doc.tables
    assert upper._tbl.xpath('./w:tblGrid/w:gridCol/@w:w') == lower._tbl.xpath('./w:tblGrid/w:gridCol/@w:w')
    assert [len(t._tbl.xpath('./w:tr/w:tc')) for t in (upper, lower)] == [3, count-3]
    for table in (upper, lower):
        widths = table._tbl.xpath('./w:tr/w:tc/w:tcPr/w:tcW/@w:w')
        assert sum(map(int, widths)) == int(table._tbl.xpath('./w:tblPr/w:tblW/@w:w')[0])
    upper._tbl.append(lower._tbl.xpath('./w:tr')[0])
    lower._tbl.getparent().remove(lower._tbl)
    merged = tmp_path / 'merged.docx'
    doc.save(merged)
    group, = _chapter(merged)['result_photos'][0]['photo_plan']['groups']
    assert group['layout'] == 'triples'
    assert [p['caption'] for p in group['photos']] == colors


def test_result_reference_tracks_an_image_and_prevents_deleting_it(tmp_path):
    source, first, second = [tmp_path / name for name in ('s.docx', 'a.docx', 'b.docx')]
    _base(source, 'B')
    _write(source, first, 'B', [_group(['green', 'orange'])])
    doc = Document(first)
    doc.tables[0].cell(1, 4).text = 'See Figure 1.'
    doc.save(first)
    groups = _chapter(first)['result_photos'][0]['photo_plan']['groups']
    groups[0]['photos'].reverse()
    receipt = _write(first, second, 'B', groups)
    assert receipt['figure_result_changes'] == [
        dict(group_label='B', step='1a', field='result', before='See Figure 1.', after='See Figure 2.')]
    assert Document(second).tables[0].cell(1, 4).text == 'See Figure 2.'
    with pytest.raises(ValueError, match='referenced'):
        _write(second, tmp_path / 'blocked.docx', 'B', [])


@pytest.mark.parametrize('number', [3, 6])
def test_gallery_reflow_keeps_standard_result_opening_together_without_forcing_a_page(tmp_path, number):
    source, saved = tmp_path / 'source.docx', tmp_path / 'saved.docx'
    doc = Document()
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_paragraph('Samples.')
    doc.add_paragraph('6.TEST RESULTS')
    doc.add_paragraph('Unless otherwise specified, assessment of conformity to requirements '
                      'is based on simple acceptance.')
    table = _grid(doc, '1')
    table.add_row()
    _grid(doc, '2')
    doc.paragraphs[-1].paragraph_format.keep_with_next = False
    doc.save(source)
    plan = {'groups': [_group(['orange'])]}
    if number == 6:
        plan['group_label'] = '1'
    office = WordChapters()
    chapter = next(c for c in office.inspect(source) if c['number'] == number)
    office.apply(source, saved, chapter['id'], [], sample_photos=plan)
    final = Document(saved)
    paragraphs = {p.text: p for p in final.paragraphs}
    for text in ('6.TEST RESULTS', doc.paragraphs[3].text, 'Group 1 Test Results'):
        assert paragraphs[text].paragraph_format.keep_with_next
    assert paragraphs['Group 2 Test Results'].paragraph_format.keep_with_next is False
    grid = next(t for t in final.tables if len(t.columns) == 6)
    assert all(row._tr.xpath('./w:trPr/w:cantSplit') for row in grid.rows[:2])
    assert all(cell.paragraphs[0].paragraph_format.keep_with_next for cell in grid.rows[0].cells)
    assert not grid.rows[2]._tr.xpath('./w:trPr/w:cantSplit')
    assert not final._element.xpath('//w:pageBreakBefore | //w:br[@w:type="page"]')
    assert read_result_tables(source.read_bytes()) == read_result_tables(saved.read_bytes())
