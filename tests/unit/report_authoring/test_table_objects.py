"""Public Word-package regression for table notes and method illustrations."""
import base64
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

from docx import Document
from docx.shared import Inches
from lxml import etree
from PIL import Image
import pytest

from backend.infrastructure.office.report_authoring.chapters import _directory, _root, PART
from backend.infrastructure.office.report_authoring.photo_slots import NS
from backend.infrastructure.office.report_authoring.table_objects import inspect_objects, linked_markers, write_objects


def _png(color):
    image = BytesIO()
    Image.new('RGB', (80, 30), color).save(image, format='PNG')
    return image.getvalue()


def _data(color):
    return 'data:image/png;base64,' + base64.b64encode(_png(color)).decode()


def _word():
    doc = Document()
    doc.add_heading('4. Test description', 1)
    doc.add_table(1, 2).cell(0, 1).text = '3+2*'
    p = doc.add_paragraph()
    p.add_run('*').bold = True
    p.add_run('3pcs for LLCR.')
    doc.add_table(1, 2).cell(0, 1).text = '6#'
    doc.add_paragraph('# Raw strip.')
    doc.add_heading('5. Test methods/requirements', 1)
    doc.add_table(1, 4).cell(0, 0).text = 'Temperature rise'
    pictures = doc.add_paragraph()
    for _ in range(2):
        pictures.add_run().add_picture(BytesIO(_png('red')), width=Inches(2))
    doc.add_picture(BytesIO(_png('blue')), width=Inches(2))
    doc.add_paragraph('Figure 3~7 Illustration of Thermocouples Location')
    doc.add_heading('6. Test results', 1)
    doc.add_paragraph('See Figure 4 for probe placement.')
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _chapter(raw, number, change=None, evidence=None):
    with ZipFile(BytesIO(raw)) as archive:
        root = _root(archive)
        body = root.find('w:body', NS)
        chapters = _directory(body)
        inspect_objects(archive, root, chapters)
        chapter = next(c for c in chapters if c['number'] == number)
        tables = [b for b in chapter['blocks'] if b['kind'] == 'table']
        if change is None:
            return tables
        edits = change(deepcopy(tables))
        nodes = {b['id']: body[int(b['id'].split('-')[0])] for b in chapter['blocks']}
        for edit in edits:
            if edit.get('rows') is not None:
                from backend.infrastructure.office.report_authoring.table_cells import write_rows
                write_rows(nodes[edit['id']], edit['rows'])
        parts, removed = {}, set()
        assert write_objects(archive, root, chapter, edits, nodes, parts, removed, evidence)
        output = BytesIO()
        with ZipFile(output, 'w') as result:
            parts[PART] = etree.tostring(root)
            for path in archive.namelist():
                if path not in removed:
                    result.writestr(path, parts.pop(path, archive.read(path)))
            for path, content in parts.items():
                result.writestr(path, content)
        return output.getvalue()


def test_notes_use_their_own_table_and_keep_style_and_multiline_identity():
    raw = _word()
    first, second = _chapter(raw, 4)
    assert first['notes'][0]['links'] == [{'row': 0, 'column': 1}]
    assert first['notes'][0]['marker'] == '*'
    assert first['notes'][0]['text'] == '3pcs for LLCR.'
    assert second['notes'][0]['marker'] == '#'

    def edit(tables):
        first, second = tables
        first['notes'][0]['text'] = '3pcs for LLCR.\n2pcs for IR/DWV.'
        second['notes'].append({'id': 'local-1', 'text': 'Sponsor scope.', 'editable': True})
        return [{'id': t['id'], 'notes': t['notes']} for t in tables]

    output = _chapter(raw, 4, edit)
    doc = Document(BytesIO(output))
    assert doc.paragraphs[1].runs[0].bold
    assert [p.text for p in doc.paragraphs[1:4]] == [
        '*3pcs for LLCR.\n2pcs for IR/DWV.', '# Raw strip.', 'Sponsor scope.']
    note, = _chapter(output, 4)[0]['notes']
    assert note['text'] == '3pcs for LLCR.\n2pcs for IR/DWV.'
    assert note['links'] == [{'row': 0, 'column': 1}]


def _independent(text, key=1):
    return dict(id=f'local-{key}', text=text, editable=True)


@pytest.mark.parametrize('number', [4, 5])
def test_literal_notes_and_cell_suffixes_survive_edit_reorder_clear_and_reopen(number):
    doc = Document()
    doc.add_heading(f'{number}. Test description', 1)
    doc.add_table(rows=1, cols=4)
    doc.add_heading('6. Test results', 1)
    source = BytesIO()
    doc.save(source)
    values = ['*LLCR', '* LLCR = Low Level Contact Resistance', '# 样品说明',
              '\n** ① Mating & Unmating\n\n  ^ 任意文字  \n', '1. LLCR']
    cells = [['LLCR*', 'Group 1#', 'Mating & Unmating**', '①^']]
    raw = _chapter(source.getvalue(), number, lambda tables: [
        dict(id=tables[0]['id'], rows=cells, notes=[_independent(v, i) for i, v in enumerate(values)])])
    table, = _chapter(raw, number)
    assert table['rows'] == cells
    assert [n['text'] for n in table['notes']] == values
    assert all(n['editable'] and not n['marker'] and not n['links'] for n in table['notes'])
    assert linked_markers(Document(BytesIO(raw)).tables[0]._tbl) == {}

    def change(tables):
        first, second, third, fourth, fifth = tables[0]['notes']
        first['text'] = '*LLCR\n**\n^'
        second['text'] = ''
        return [dict(id=tables[0]['id'], notes=[fourth, second, _independent('&'), first, third])]

    updated = _chapter(raw, number, change)
    expected = [values[3], '&', '*LLCR\n**\n^', values[2]]
    assert [n['text'] for n in _chapter(updated, number)[0]['notes']] == expected
    assert [p.text for p in Document(BytesIO(updated)).paragraphs[1:-1]] == expected
    removed = _chapter(updated, number, lambda ts: [dict(id=ts[0]['id'], notes=[])])
    assert _chapter(removed, number)[0]['notes'] == []
    assert _chapter(removed, number)[0]['rows'] == cells


def test_matching_literal_symbols_do_not_extend_or_delete_a_real_footnote():
    def change(tables):
        table = tables[0]
        table['rows'][0][0] = 'LLCR*'
        return [dict(id=table['id'], rows=table['rows'],
                     notes=[*table['notes'], _independent('*LLCR')])]

    updated = _chapter(_word(), 4, change)
    linked, independent = _chapter(updated, 4)[0]['notes']
    assert linked['links'] == [{'row': 0, 'column': 1}]
    assert not independent['links'] and independent['text'] == '*LLCR'
    assert linked_markers(Document(BytesIO(updated)).tables[0]._tbl) == {(0, 1): '*'}
    final = _chapter(updated, 4, lambda ts: [
        dict(id=ts[0]['id'], rows=[['LLCR*', '3+2']], notes=[independent])])
    remaining, = _chapter(final, 4)[0]['notes']
    assert remaining['text'] == '*LLCR' and not remaining['links']
    assert _chapter(final, 4)[0]['rows'] == [['LLCR*', '3+2']]


def test_existing_literal_prefix_is_not_stripped_or_relinked_by_later_cell_entry():
    doc = Document()
    doc.add_heading('5. Test methods/requirements', 1)
    doc.add_table(rows=1, cols=1)
    doc.add_paragraph('*LLCR')
    raw = BytesIO()
    doc.save(raw)
    note, = _chapter(raw.getvalue(), 5)[0]['notes']
    assert note['text'] == '*LLCR' and not note['marker']
    saved = _chapter(raw.getvalue(), 5, lambda ts: [dict(id=ts[0]['id'], rows=[['LLCR*']])])
    assert _chapter(saved, 5)[0]['notes'] == [note]


def test_managed_notes_keep_literal_content_before_new_method_illustration():
    doc = Document()
    doc.add_heading('5. Test methods/requirements', 1)
    doc.add_table(rows=1, cols=1)
    doc.add_heading('6. Test results', 1)
    raw = BytesIO()
    doc.save(raw)
    group = dict(id='local-figure', caption='Fixture', editable=True,
                 images=[dict(id='local-png', row=0, content=_data('green'), editable=True)])
    saved = _chapter(raw.getvalue(), 5, lambda ts: [
        dict(id=ts[0]['id'], notes=[_independent('** LLCR\u2028# Sample')], figures=[group])])
    methods, = _chapter(saved, 5)
    assert [note['text'] for note in methods['notes']] == ['** LLCR\n# Sample']
    assert [item['caption'] for item in methods['figures']] == ['Figure 1: Fixture']
    paragraphs = Document(BytesIO(saved)).paragraphs
    assert paragraphs[1].text == '** LLCR\n# Sample'
    assert paragraphs[2]._p.xpath('./w:r/w:drawing')


def test_managed_note_has_stable_native_bookmark_and_rejects_unsafe_word_edits():
    saved = _chapter(_word(), 4, lambda ts: [
        dict(id=ts[0]['id'], notes=[*ts[0]['notes'], _independent('*LLCR')])])
    doc = Document(BytesIO(saved))
    original = doc.paragraphs[2]._p.xpath('./w:bookmarkStart/@w:name')
    assert len(original) == 1 and len(original[0]) <= 40
    updated = _chapter(saved, 4, lambda ts: [
        dict(id=ts[0]['id'], notes=[ts[0]['notes'][0], {**ts[0]['notes'][1], 'text': '*Updated'}])])
    doc = Document(BytesIO(updated))
    paragraph = doc.paragraphs[2]
    assert paragraph._p.xpath('./w:bookmarkStart/@w:name') == original
    paragraph.add_run().add_picture(BytesIO(_png('orange')), width=Inches(1))
    raw = BytesIO()
    doc.save(raw)
    assert not _chapter(raw.getvalue(), 4)[0]['notes'][1]['editable']
    with pytest.raises(ValueError, match='protected note'):
        _chapter(raw.getvalue(), 4, lambda ts: [dict(id=ts[0]['id'], notes=ts[0]['notes'][:1])])


def test_customer_review_keeps_independent_symbols_and_checks_ambiguous_prefixes(tmp_path):
    from backend.infrastructure.office.report_authoring.customer_table_notes import reviewed_table_notes
    from backend.infrastructure.office.report_authoring.customer_copy import CustomerReportCopy

    source, target = tmp_path/'internal.docx', tmp_path/'review.docx'
    descriptions = ['*LLCR', '# 样品说明', '** ① Mating & Unmating\n^', '#. Sample material\nMethod scope.']
    raw = _chapter(_word(), 4, lambda ts: [
        dict(id=ts[0]['id'], notes=[*ts[0]['notes'], *[_independent(v,i) for i,v in enumerate(descriptions)]])])
    source.write_bytes(raw)
    review = CustomerReportCopy(converter=None, template=None).inspect_content(source)
    field, = review['linked_table_notes']
    assert field['text'] == '# Sample material\nMethod scope.'
    with pytest.raises(ValueError, match='linked table notes'):
        reviewed_table_notes(source, target, {})
    reviewed_table_notes(source, target, {field['id']: 'include'})
    actual = [p.text for p in Document(target).paragraphs[2:6]]
    assert actual == [*descriptions[:3], field['text']]
    assert source.read_bytes() == raw


@pytest.mark.parametrize('private', [
    '#. Internal use only.', '* Results given in Appendix A',
    'performed and results reported under another report.',
    'This Laboratory Test Report shall not be reproduced except in full.',
])
def test_private_line_in_a_freely_authored_note_cannot_be_approved_as_a_marker(tmp_path, private):
    from backend.infrastructure.office.report_authoring.customer_table_notes import reviewed_table_notes
    from backend.infrastructure.office.report_authoring.customer_copy import CustomerReportCopy

    source = tmp_path / 'internal.docx'
    raw = _chapter(_word(), 5, lambda ts: [
        dict(id=ts[0]['id'], notes=[_independent('*LLCR\n' + private)])])
    source.write_bytes(raw)
    with pytest.raises(ValueError, match='internal references'):
        CustomerReportCopy(converter=None, template=None).inspect_content(source)
    with pytest.raises(ValueError, match='internal references'):
        reviewed_table_notes(source, tmp_path / 'review.docx', {})


def _linked_word(marker, description):
    doc = Document()
    doc.add_heading('4. Test description', 1)
    doc.add_table(rows=1, cols=1)
    raw = BytesIO()
    doc.save(raw)
    note = dict(id='local-1', text=description, editable=True,
                marker=marker, links=[dict(row=0, column=0)])
    return _chapter(raw.getvalue(), 4, lambda tables: [
        dict(id=tables[0]['id'], rows=[['1' + marker]], notes=[note])])


@pytest.mark.parametrize('marker, text', [
    ('*', 'LLCR\n#. Internal use only.'),
    ('*', 'LLCR\nInter\nnal use only.'),
    ('*', 'LLCR\nInter\nnal use\nonly.'),
    ('*', 'LLCR\nResul\nts given\nin Appen\ndix B.'),
    ('*', 'LLCR\nThis Labora\ntory Test\nReport shall not be reproduced except in full.'),
    ('*', 'LLCR\nThis Laboratory Test\nReport shall not be reproduced except in full.'),
    ('**', 'LLCR\n\n*: Results given in Appendix A.'),
    ('#', 'LLCR\n*: Internal\nuse only.'),
    ('##', 'LLCR\n#. performed and results reported under another project.'),
    ('^', 'LLCR\n*: This Laboratory Test Report shall not be reproduced except in full.'),
    ('^^', 'LLCR\n#. 样品说明\n*: 内部资料'),
])
def test_customer_blocks_internal_disclosures_in_linked_note_continuations(tmp_path, marker, text):
    from backend.infrastructure.office.report_authoring.customer_table_notes import reviewed_table_notes
    from backend.infrastructure.office.report_authoring.customer_copy import CustomerReportCopy

    source, target = tmp_path/'internal.docx', tmp_path/'reviewed.docx'
    raw = _linked_word(marker, text)
    source.write_bytes(raw)
    assert Document(source).paragraphs[1].text == marker + ' ' + text
    with pytest.raises(ValueError, match='internal references'):
        CustomerReportCopy(converter=None, template=None).inspect_content(source)
    with pytest.raises(ValueError, match='internal references'):
        reviewed_table_notes(source, target, {'table-note-old': 'include'})
    assert source.read_bytes() == raw and not target.exists()


def test_customer_review_of_linked_note_covers_every_line_and_preserves_ordinary_symbols(tmp_path):
    from backend.infrastructure.office.report_authoring.customer_table_notes import reviewed_table_notes
    from backend.infrastructure.office.report_authoring.customer_copy import CustomerReportCopy

    source, target = tmp_path/'internal.docx', tmp_path/'reviewed.docx'
    adapter = CustomerReportCopy(converter=None, template=None)
    ordinary = 'LLCR\n*LLCR\n# 样品说明\n** ① Mating & Unmating\n^'
    source.write_bytes(_linked_word('*', ordinary))
    assert not adapter.inspect_content(source).get('linked_table_notes')
    assert reviewed_table_notes(source, target, {}) == source
    source.write_bytes(_linked_word('*', ordinary + '\n#. Fixture\n*: Method'))
    field, = adapter.inspect_content(source)['linked_table_notes']
    assert field['text'] == '* ' + ordinary + '\n# Fixture\n* Method'
    with pytest.raises(ValueError, match='linked table notes'):
        reviewed_table_notes(source, target, {})
    reviewed_table_notes(source, target, {field['id']: 'include'})
    assert Document(target).paragraphs[1].text == field['text']
    source.write_bytes(_linked_word('*', ordinary + '\n#. Fixture\n*: Changed'))
    with pytest.raises(ValueError, match='linked table notes'):
        reviewed_table_notes(source, tmp_path/'stale.docx', {field['id']: 'include'})
    source.write_bytes(_linked_word('*', ordinary + '\n#. Fixture\n*:'))
    with pytest.raises(ValueError, match='ambiguous'):
        adapter.inspect_content(source)


def test_linked_notes_cannot_leave_orphaned_marks():
    raw = _word()
    with pytest.raises(ValueError, match='marker'):
        _chapter(raw, 4, lambda ts: [{'id': ts[0]['id'], 'notes': []}])
    output = _chapter(raw, 4, lambda ts: [{'id': ts[0]['id'], 'rows': [['', '3+2']], 'notes': []}])
    assert _chapter(output, 4)[0]['notes'] == []
    assert len(_chapter(output, 4)[1]['notes']) == 1


def test_new_marker_after_independent_note_stays_on_its_own_native_docx_table():
    def add(tables):
        second = tables[1]
        second['rows'][0][0] = '15^'
        second['notes'].extend([
            {'id': 'local-1', 'text': 'Scope agreed with the sponsor.', 'editable': True},
            {'id': 'local-2', 'text': 'Raw material experimental block', 'marker': '^',
             'links': [{'row': 0, 'column': 0}], 'editable': True},
        ])
        return [{'id': second['id'], 'rows': second['rows'], 'notes': second['notes']}]

    updated = _chapter(_word(), 4, add)
    first, second, _ = Document(BytesIO(updated)).tables
    assert linked_markers(first._tbl) == {(0, 1): '*'}
    assert linked_markers(second._tbl) == {(0, 0): '^', (0, 1): '#'}
    assert _chapter(updated, 4)[1]['notes'][-1]['text'] == 'Raw material experimental block'


def test_protected_notes_and_figure_captions_cannot_be_removed_by_client_flags():
    doc = Document(BytesIO(_word()))
    for paragraph in [doc.paragraphs[1], doc.paragraphs[-3]]:
        paragraph.paragraph_format.page_break_before = True
    fixture = BytesIO()
    doc.save(fixture)
    raw = fixture.getvalue()
    assert not _chapter(raw, 4)[0]['notes'][0]['editable']
    assert not _chapter(raw, 5)[0]['figures'][0]['editable']

    def forge(tables):
        first = tables[0]
        first['notes'][0].update(editable=True, text='Unapproved scope.')
        return [{'id': first['id'], 'notes': first['notes']}]

    with pytest.raises(ValueError, match='protected note'):
        _chapter(raw, 4, forge)
    with pytest.raises(ValueError, match='protected method'):
        _chapter(raw, 5, lambda ts: [{'id': ts[0]['id'], 'figures': []}])


def test_method_figure_keeps_merged_caption_and_shared_media_on_replacement():
    raw = _word()
    figure, = _chapter(raw, 5)[0]['figures']
    assert [i['row'] for i in figure['images']] == [0, 0, 1]
    assert all(i['preview'].startswith('data:image/') for i in figure['images'])

    def edit(tables):
        group, = tables[0]['figures']
        group['images'][1]['content'] = _data('green')
        return [{'id': tables[0]['id'], 'figures': [group]}]

    evidence = {}
    updated = _chapter(raw, 5, edit, evidence)
    assert evidence['photo_slot_remap'] == {'photo-1': 'photo-1', 'photo-3': 'photo-3'}
    saved, = _chapter(updated, 5)[0]['figures']
    assert saved['caption'] == figure['caption']
    assert saved['images'][0]['preview'] == figure['images'][0]['preview']
    assert saved['images'][1]['preview'] != figure['images'][1]['preview']
    assert Document(BytesIO(updated)).paragraphs[-1].text == 'See Figure 4 for probe placement.'


def test_method_figure_delete_guards_references_and_new_figure_round_trips():
    doc = Document(BytesIO(_word()))
    doc.add_picture(BytesIO(_png('orange')), width=Inches(2))
    fixture = BytesIO()
    doc.save(fixture)
    raw = fixture.getvalue()
    with pytest.raises(ValueError, match='referenced'):
        _chapter(raw, 5, lambda ts: [{'id': ts[0]['id'], 'figures': []}])

    def add(tables):
        group = {'id': 'local-1', 'caption': 'Airflow setup', 'editable': True,
                 'images': [{'id': 'local-2', 'row': 0, 'content': _data('green'), 'editable': True}]}
        return [{'id': tables[0]['id'], 'figures': [*tables[0]['figures'], group]}]

    evidence = {}
    saved = _chapter(raw, 5, add, evidence)
    assert evidence['photo_slot_remap']['photo-4'] == 'photo-5'
    groups = _chapter(saved, 5)[0]['figures']
    assert groups[1]['caption'] == 'Figure 8: Airflow setup'
    cleaned = _chapter(saved, 5, lambda ts: [{'id': ts[0]['id'], 'figures': ts[0]['figures'][:1]}], evidence)
    assert evidence['photo_slot_remap']['photo-5'] == 'photo-4'
    assert [g['caption'] for g in _chapter(cleaned, 5)[0]['figures']] == [groups[0]['caption']]


@pytest.mark.parametrize("phrase", ["Figures 1, 2 and 4", "Figs. 1, 2, 4–6 and 8", "Figures 1 & 2, 4"])
def test_removing_a_method_group_checks_the_full_reference_list(phrase):
    doc = Document(BytesIO(_word()))
    doc.paragraphs[-1].text = f"See {phrase} for probe placement."
    raw = BytesIO()
    doc.save(raw)
    with pytest.raises(ValueError, match='referenced'):
        _chapter(raw.getvalue(), 5, lambda ts: [{'id': ts[0]['id'], 'figures': []}])
