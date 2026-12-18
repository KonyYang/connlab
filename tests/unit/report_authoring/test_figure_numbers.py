"""Public Word flows share a single figure sequence, including result-table references."""

from io import BytesIO

from docx import Document
from docx.oxml import OxmlElement
import pytest

from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.table_document import write_tables
from tests.unit.report_authoring.test_sample_photo_plan import LEAD, _group
from tests.unit.report_authoring.test_sample_photos import image
from tests.unit.report_authoring.test_table_objects import _data


def _report(path, *, reference='See figure 3', protected=False):
    doc = Document()
    doc.add_heading('2. Conclusions', 1)
    doc.add_paragraph('See Figure 3. Follow Figure 3 of IEC 60512. SAE/USCAR-2, Figure 3.')
    doc.add_heading('3. Sample description', 1)
    doc.add_paragraph(LEAD + ' and illustrated in Figure 1.')
    doc.add_picture(BytesIO(image('orange')))
    doc.add_paragraph('Figure 1: Sample')
    doc.add_heading('5. Test methods/requirements', 1)
    doc.add_table(1, 2).cell(0, 0).text = 'Refer to Fig. 2.'
    row = doc.add_paragraph()
    for color in ('red', 'blue'):
        row.add_run().add_picture(BytesIO(image(color)))
    doc.add_paragraph('Figure 2: Composite method view')
    doc.add_heading('6. Test results', 1)
    doc.add_paragraph('Group 4 Test Results')
    results = doc.add_table(2, 6)
    for cell, name in zip(results.rows[0].cells, ('Step', 'Test', 'Requirement', 'Step Description',
                                                'Result', 'Comment'), strict=True):
        cell.text = name
    results.cell(1, 0).text = '6.1a'
    result = results.cell(1, 4)
    result.text = 'Discoloration.'
    paragraph = result.add_paragraph(reference)
    if protected:
        field = OxmlElement('w:fldSimple')
        field.append(paragraph.runs[0]._r)
        paragraph._p.append(field)
    results.cell(1, 5).text = 'Accept. Fig. 4'
    doc.add_picture(BytesIO(image('green')))
    doc.add_picture(BytesIO(image('purple')))
    doc.add_paragraph('Figures 3&4: After testing')
    doc.save(path)


def _sample_change(source, target):
    chapters = WordChapters()
    sample = next(c for c in chapters.inspect(source) if c['number'] == 3)
    evidence = {}
    groups = [*sample['photo_plan']['groups'], _group(['brown'])]
    chapters.apply(source, target, sample['id'], [], sample_photos=dict(groups=groups), photo_result=evidence)
    return evidence


def _method_change(source, target, *, add):
    method = next(c for c in WordChapters().inspect(source, table_objects=True) if c['number'] == 5)
    table = next(b for b in method['blocks'] if b['kind'] == 'table')
    figures = table['figures'][:1]
    if add:
        figures.append(dict(id='local-1', caption='Test setup',
                            images=[dict(id='local-2', content=_data('cyan'))]))
    evidence = {}
    write_tables(source, target, {method['id']: [dict(id=table['id'], figures=figures)]}, evidence)
    return evidence


def _check_shifted(target, evidence):
    doc = Document(target)
    assert doc.paragraphs[1].text == 'See Figure 4. Follow Figure 3 of IEC 60512. SAE/USCAR-2, Figure 3.'
    assert doc.paragraphs[-1].text == 'Figures 4&5: After testing'
    assert doc.tables[-1].cell(1, 4).text == 'Discoloration.\nSee figure 4'
    assert doc.tables[-1].cell(1, 5).text == 'Accept. Fig. 5'
    assert evidence['figure_result_changes'] == [
        dict(group_label='4', step='6.1a', field='result', before='Discoloration.\nSee figure 3',
             after='Discoloration.\nSee figure 4'),
        dict(group_label='4', step='6.1a', field='comment', before='Accept. Fig. 4', after='Accept. Fig. 5'),
    ]


def test_sample_insertion_renumbers_prior_references_composite_methods_and_results(tmp_path):
    source, target = tmp_path/'original.docx', tmp_path/'revised.docx'
    _report(source)
    evidence = _sample_change(source, target)
    _check_shifted(target, evidence)
    assert evidence['figure_remap'] == {'2': 3, '3': 4, '4': 5}
    doc = Document(target)
    assert 'Figure 3: Composite method view' in [p.text for p in doc.paragraphs]
    assert doc.tables[-2].cell(0, 0).text == 'Refer to Fig. 3.'


def test_method_insertion_and_removal_keep_later_results_attached(tmp_path):
    source, target, restored = (tmp_path/f'{n}.docx' for n in range(3))
    _report(source)
    evidence = _method_change(source, target, add=True)
    _check_shifted(target, evidence)
    assert evidence['figure_remap'] == {'3': 4, '4': 5}
    assert 'Figure 3: Test setup' in [p.text for p in Document(target).paragraphs]
    undo = _method_change(target, restored, add=False)
    assert undo['figure_remap'] == {'3': None, '4': 3, '5': 4}
    assert Document(restored).tables[-1].cell(1, 4).text == 'Discoloration.\nSee figure 3'
    assert Document(restored).paragraphs[-1].text == 'Figures 3&4: After testing'


@pytest.mark.parametrize(('reference', 'protected'), [
    ('See Figure 3a', False), ('See Figure 3', True), ('See Figures 3, and 4', False), ('Figures 3 or 4', False),
])
def test_method_insertion_requires_review_when_a_reference_cannot_follow(tmp_path, reference, protected):
    source, target = tmp_path/'original.docx', tmp_path/'revised.docx'
    _report(source, reference=reference, protected=protected)
    prior = source.read_bytes()
    with pytest.raises(ValueError, match='figure reference'):
        _method_change(source, target, add=True)
    assert source.read_bytes() == prior


def test_same_group_references_follow_slots_and_replacements_but_block_referenced_deletion(tmp_path):
    from backend.infrastructure.office.report_authoring.photo_slots import read_photo_slot
    from backend.infrastructure.office.report_authoring.results_worksheet import read_result_tables
    from tests.unit.report_authoring.test_group_photos import _base, _chapter, _write

    source, initial, annotated, changed = (tmp_path/f'{name}.docx' for name in range(4))
    _base(source, '5')
    pictures = _group(['red', 'green', 'purple'], 'Final inspection')
    _write(source, initial, '5', [pictures])
    doc = Document(initial)
    row = doc.tables[0].rows[1]
    row.cells[4].text = 'Wear trace.'
    p = row.cells[4].add_paragraph()
    p.add_run('Details see fi')
    revision = OxmlElement('w:ins')
    revision.append(p.add_run('gure 2')._r)
    p._p.append(revision)
    deleted = OxmlElement('w:del')
    old = OxmlElement('w:delText')
    old.text = 'Details see figure 1'
    deleted.append(OxmlElement('w:r'))
    deleted[0].append(old)
    p._p.append(deleted)
    row.cells[5].text = 'Accept.'
    doc.add_paragraph('Earlier: Fig. 3 and Figure 2 of EIA-364-05.')
    doc.save(annotated)
    group, = _chapter(annotated)['result_photos'][0]['photo_plan']['groups']
    first, second, third = group['photos']
    with pytest.raises(ValueError, match='still referenced'):
        _write(annotated, tmp_path/'refused.docx', '5', [{**group, 'photos': [first, third]}])
    replacement = dict(replaced_slot_id=third['slot_id'], content=image('cyan'), caption='Corrected')
    receipt = _write(annotated, changed, '5', [{**group, 'photos': [replacement, first, second]}])
    assert receipt['figure_remap'] == {'1': 2, '2': 3, '3': 1}
    assert read_photo_slot(changed, 'photo-3')[0] == pictures['photos'][1]['content']
    assert read_photo_slot(changed, 'photo-1')[0] == replacement['content']
    assert read_result_tables(changed.read_bytes())[0]['rows'][0][4:] == [
        'Wear trace.\nDetails see figure 3', 'Accept.']
    reopened = Document(changed)
    assert reopened._element.xpath('//w:delText/text()') == ['Details see figure 1']
    assert reopened.paragraphs[-1].text == 'Earlier: Fig. 1 and Figure 2 of EIA-364-05.'


def test_same_save_method_illustration_and_test_description_use_final_figure_number(tmp_path):
    source, target = tmp_path/'source.docx', tmp_path/'target.docx'
    _report(source)
    doc = Document(source)
    heading = next(p for p in doc.paragraphs if p.text.startswith('5.'))
    heading.insert_paragraph_before('4. TEST DESCRIPTION')
    table = doc.add_table(1, 2)
    table.cell(0, 0).text = 'See Fig. 3'
    heading._p.addprevious(table._tbl)
    doc.save(source)
    chapters = {c['number']: c for c in WordChapters().inspect(source, table_objects=True)}
    desc = chapters[4]['blocks'][0]
    methods = chapters[5]['blocks'][0]
    illustration = dict(id='local-A', caption='Test setup', images=[dict(id='local-B', content=_data('cyan'))])
    changes = {
        chapters[4]['id']: [dict(id=desc['id'], rows=[['See Fig. 3', 'Updated text']])],
        chapters[5]['id']: [dict(id=methods['id'], figures=[*methods['figures'], illustration])],
    }
    write_tables(source, target, changes, {})
    assert [c.text for c in Document(target).tables[0].rows[0].cells] == ['See Fig. 4', 'Updated text']


def test_sample_insertion_only_changes_local_reference_beside_parenthesized_standard(tmp_path):
    source, target = tmp_path/'source.docx', tmp_path/'target.docx'
    _report(source, reference='Refer to Fig. 3 (IEC 60512-1) and Figure 3.')
    evidence = _sample_change(source, target)
    after = 'Discoloration.\nRefer to Fig. 3 (IEC 60512-1) and Figure 4.'
    assert Document(target).tables[-1].cell(1, 4).text == after
    assert evidence['figure_result_changes'][0]['after'] == after


def test_edited_sample_prose_with_moving_reference_requires_separate_saves(tmp_path):
    source, initial, target = (tmp_path/f'{n}.docx' for n in range(3))
    _report(source)
    _sample_change(source, initial)
    doc = Document(initial)
    lead = next(p for p in doc.paragraphs if p.text.startswith(LEAD))
    lead.text = 'Contacts are shown in Figure 1.'
    doc.save(initial)
    office = WordChapters()
    chapter = next(c for c in office.inspect(initial) if c['number'] == 3)
    photos = dict(groups=chapter['photo_plan']['groups'][::-1])
    edit = dict(id=chapter['blocks'][0]['id'], text='Plated contacts are shown in Figure 1.')
    with pytest.raises(ValueError, match='separately'):
        office.apply(initial, tmp_path/'refused.docx', chapter['id'], [edit], sample_photos=photos)
    edit['text'] = 'Compare Figure 1 (IEC 60512-1) with Figure 5.'
    office.apply(initial, target, chapter['id'], [edit], sample_photos=photos)
    assert edit['text'] in [p.text for p in Document(target).paragraphs]


def test_draft_reference_check_uses_old_numbers_and_skips_external_standards():
    from backend.infrastructure.office.report_authoring.sample_photo_numbers import has_changed_reference

    changes = {'2': 3, '4': None}
    assert has_changed_reference('See Fig.2.', changes)
    assert has_changed_reference('Removed photo in Figures 1&4.', changes)
    assert has_changed_reference('Figures 1~3', changes)
    assert has_changed_reference('Figures 1, 3 and 4', changes)
    assert not has_changed_reference('Figures 1&3', changes)
    assert not has_changed_reference('Fig. 2 (IEC 60512-1) and Figure 3.', changes)
    assert not has_changed_reference('See Figure 4 of EIA-364 and Figure 2 (SAE/USCAR-2 Rev.7).', changes)
    assert not has_changed_reference('No damage, 2 samples.', changes)
    assert has_changed_reference('Figure 2 and Figure 4 of the product specification.', changes)
    assert not has_changed_reference('Per IEC 60512-1.2 Rev. 2, Figure 2.', changes)
    assert not has_changed_reference('See IEC 60512-1:2022, Figure 2.', changes)
    assert not has_changed_reference('See IEC 60512-1, Clause 5.2, Figure 2.', changes)
    assert has_changed_reference('Tested to IEC 60512. Figure 2 shows damage.', changes)
    assert has_changed_reference('Sample per IEC 60512. For details, Figure 2 shows wear.', changes)
    assert has_changed_reference('Test per SAE/USCAR-2 Rev.7. Figure 2.', changes)


@pytest.mark.parametrize('reference', [
    'Figure 3 of product specification GS-12-2226',
    'Figure 3 in Section 8.3 of the product specification GS-12-2226',
    'Figure 3 of the test specification GS-12-2226',
    'Figure 3 in the AFCI product specification GS-12-2226 (Rev.1, 2025/12/18)',
    'SAE/USCAR-2 (Rev.7, February 2020), Figure 3',
    'AFCI product specification GS-12-2226 (Rev.1, 2025/12/18) Section 8.3, Figure 3',
    'Customer drawing 87442 Rev. A, Figure 3',
    'Customer drawing ABC-123, Sheet 2, Figure 3',
    '产品规范 GS-12-2226 第8.3条中的图3',
    '客户图纸 DWG-1302（Rev. B）中的图3',
    '见客户图纸第2页图3',
    'GS-12-2226 (Rev.1, 18-Dec-2025), Section 8.3, Figure 3',
    '图3（见客户图纸 ABC-123）',
    'Figure 3 of the customer’s drawing 81121 Rev. B',
    '见客户图纸中的图3',
])
def test_each_citation_is_scoped_independently_for_word_and_drafts(tmp_path, reference):
    from backend.infrastructure.office.report_authoring.sample_photo_numbers import has_changed_reference

    source, target = tmp_path/'source.docx', tmp_path/'target.docx'
    _report(source, reference=f'See Figure 3 for the setup and {reference}. 本报告图3。')
    evidence = _sample_change(source, target)
    assert Document(target).tables[-1].cell(1, 4).text == (
        f'Discoloration.\nSee Figure 4 for the setup and {reference}. 本报告图4。')
    assert not has_changed_reference(reference, evidence['figure_remap'])
    assert has_changed_reference(f'{reference}. See Figure 3.', evidence['figure_remap'])


@pytest.mark.parametrize('local', [
    'Per SAE/USCAR-2, Figure 3 of this report shows the setup.',
    'See Figure 3 of the test setup per IEC 60512.',
    'See Figure 3 of samples per IEC 60512.',
    'See Figure 3 in Section 6.1 of this report.',
])
def test_local_photo_qualified_by_a_test_method_still_moves_and_cannot_be_deleted(tmp_path, local):
    from backend.infrastructure.office.report_authoring.sample_photo_numbers import has_changed_reference

    source, target = tmp_path/'source.docx', tmp_path/'target.docx'
    _report(source, reference=local)
    _sample_change(source, target)
    assert local.replace('Figure 3', 'Figure 4') in Document(target).tables[-1].cell(1, 4).text
    assert has_changed_reference(local, {'3': None})


def test_external_number_does_not_block_method_removal_but_local_reference_does(tmp_path):
    source, added, target = (tmp_path/f'{n}.docx' for n in range(3))
    _report(source)
    _method_change(source, added, add=True)
    doc = Document(added)
    note = doc.add_paragraph('Figure 3 of the product specification GS-12-2226')
    doc.save(added)
    _method_change(added, target, add=False)
    assert Document(target).paragraphs[-1].text == note.text
    note.add_run(' and Figure 3 of this report.')
    doc.save(added)
    with pytest.raises(ValueError, match='still referenced'):
        _method_change(added, tmp_path/'blocked.docx', add=False)


@pytest.mark.parametrize('ref', ['See Figure 3 of Annex B.', 'See Figure 3(a).',
                                 'See Figure 3 of the manual.',
                                 'SAE/USCAR-2 (customer addendum pending), Figure 3.',
                                 'GS-12-2226 (unknown addendum) Section 8.3, Figure 3.',
                                 'See IEC 60512, Figure 2 and Figure 3.'])
def test_unclear_figure_stops_the_edit_with_location_and_context(tmp_path, ref):
    source = tmp_path/'source.docx'
    _report(source, reference=ref)
    original = source.read_bytes()
    with pytest.raises(ValueError, match=r'(?i)(table 2.*row 2.*column 5|group 4.*6\.1a)') as issue:
        _sample_change(source, tmp_path/'blocked.docx')
    assert 'Figure 3' in str(issue.value)
    assert source.read_bytes() == original
