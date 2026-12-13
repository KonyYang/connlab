from hashlib import sha256
from types import SimpleNamespace
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement
import pytest

from backend.application.report_authoring.chapters import _review_record, _snapshot, _word_snapshot, conclusion_status
from backend.domain.report_authoring import ReportAuthoringState, ReportSource
from backend.infrastructure.files.report_chapter_patterns import ChapterPatterns, candidates
from backend.infrastructure.office.report_authoring.chapters import PART, WordChapters


def document(path):
    doc = Document()
    doc.add_paragraph('1. PURPOSE')
    purpose = doc.add_paragraph('Inspect the ')
    purpose.add_run('connector').bold = True
    purpose.add_run(' samples.')
    doc.add_paragraph('2. CONCLUSIONS')
    doc.add_paragraph('The test conditions are summarized below.')
    table = doc.add_table(rows=4, cols=3)
    table.cell(0, 0).merge(table.cell(1, 0)).text = 'Test Condition'
    table.cell(0, 1).merge(table.cell(0, 2)).text = 'Maximum T-Rise'
    table.cell(1, 1).text = '@500 A'
    table.cell(3, 2).text = '21.02 °C'
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_paragraph('Figure 1. Connector').add_run()._r.append(OxmlElement('w:drawing'))
    doc.add_paragraph('6. TEST RESULTS')
    doc.add_paragraph('Group 1 Test Results')
    doc.add_paragraph('9. NONSTANDARD CHAPTER')
    doc.add_paragraph('Appendix A: results')
    doc.sections[0].header.paragraphs[0].text = 'REPORT HEADER'
    doc.save(path)


def test_chapter_copy_changes_one_target_and_preserves_native_structure(tmp_path):
    src, dst = tmp_path / 'original.docx', tmp_path / 'updated.docx'
    document(src)
    initial = src.read_bytes()
    office = WordChapters()
    cs = office.inspect(src)
    assert [c['number'] for c in cs] == [1, 2, 3, 6, 9, None]
    assert not cs[2]['blocks'][0]['editable']
    assert not cs[3]['blocks'][0]['editable']
    original = cs[0]['blocks'][0]
    assert office.apply(src, dst, cs[0]['id'], [{'id':original['id'], 'text':'Inspect the connector housings.'}])
    assert src.read_bytes() == initial
    assert office.inspect(dst)[1:] == cs[1:]
    assert Document(dst).paragraphs[1].runs[1].bold
    assert Document(dst).paragraphs[1].runs[1].text == 'connector'
    with ZipFile(src) as old, ZipFile(dst) as new:
        assert old.namelist() == new.namelist()
        assert all(old.read(k) == new.read(k) for k in old.namelist() if k != PART)
    with pytest.raises(ValueError, match='changed'):
        office.apply(dst, tmp_path/'stale.docx', cs[0]['id'], [{'id':original['id'], 'text':'stale'}])
    with pytest.raises(ValueError, match='editable chapter'):
        office.apply(src, tmp_path/'wrong.docx', cs[3]['id'], [{'id':cs[3]['blocks'][0]['id'], 'text':'Fail'}])


def test_historical_summary_reuses_merged_structure_without_project_values(tmp_path):
    src, dst = tmp_path/'before.docx', tmp_path/'after.docx'
    document(src)
    office = WordChapters()
    cs = office.inspect(src)
    historical = candidates(cs, 'Approved_Rev_A.docx', sha256(src.read_bytes()).hexdigest(), 2)[0]
    assert '500 A' not in str(historical) and '21.02' not in str(historical)
    assert historical['rows'][0] == ['Test Condition', 'Maximum T-Rise']
    assert historical['layout'][0][1]['span'] == 2
    assert historical['layout'][1][0]['merge'] == 'continue'
    library = ChapterPatterns(tmp_path)
    first = library.save(historical)
    assert ChapterPatterns(tmp_path).save(historical)['id'] == first['id']
    assert len(library.list(2)) == 1
    values = [[cell.replace('{{r2_c2}}','@200 A').replace('{{r4_c3}}','19.3 °C') for cell in row]
              for row in historical['rows']]
    original = cs[1]
    office.apply(src, dst, original['id'], [{'id':original['blocks'][0]['id'], 'table_after':values, 'layout':historical['layout']}])
    new = office.inspect(dst)
    assert new[1]['blocks'][1]['rows'] == values
    assert new[1]['blocks'][1]['layout'] == historical['layout']
    assert new[1]['blocks'][2]['rows'] == original['blocks'][1]['rows']


def test_equipment_outline_excludes_deleted_word_rows_without_touching_source(tmp_path):
    source = tmp_path / 'equipment.docx'
    document = Document()
    document.add_paragraph('7. EQUIPMENTS')
    table = document.add_table(rows=3, cols=5)
    for row, values in zip(table.rows, (
        ('Item', 'Manufacturer', 'ID Number', 'Last Cal.', 'Cal. Due'),
        ('Retained', 'Maker', 'DG-Q-0148', '', ''),
        ('Deleted', 'Maker', 'DG-Q-0286', '', ''),
    )):
        for cell, value in zip(row.cells, values):
            cell.text = value
    table.rows[2]._tr.get_or_add_trPr().append(OxmlElement('w:del'))
    document.save(source)
    original = source.read_bytes()

    chapter, = WordChapters().inspect(source)

    assert [row[2] for row in chapter['blocks'][0]['rows']] == ['ID Number', 'DG-Q-0148']
    assert source.read_bytes() == original


def test_review_follows_selected_measurements_and_current_word_only():
    step = dict(group_id='g', row_id='r', step_token='5')
    other = {**step, 'step_token':'8'}
    row = dict(**step, status='ready', reasons=[], usable_result_ids=['m'], applied_result_ids=['m'])
    rows = [row, dict(**other, status='missing')]
    result = {'result_id':'m','source_sha256':'a','outcome':'pass'}
    chapter = dict(number=2, blocks=[{'kind':'paragraph','id':'p','text':'Qualified within the specified scope.'}])
    service = SimpleNamespace(working_coverage=lambda state, context: {'rows':rows}, read_information=None)
    context = dict(matrix_id='m1')
    state = ReportAuthoringState('p1', results=(result,))
    fingerprint, missing = _snapshot(service,state,context,[step],[])
    assert not missing
    record = dict(scope=[step], source_ids=[], fingerprint=fingerprint, fingerprint_version=2,
                  word_fingerprint=_word_snapshot(chapter))
    output = dict(output_id='w', operation='chapter_update', evidence={'conclusion_review':record})
    state = ReportAuthoringState('p1', results=(result,), outputs=(output,))
    def status(): return conclusion_status(service,state,context,output,chapter)['status']
    assert status() == 'current'
    rows[1]['status'] = 'ready'
    assert status() == 'current'
    row['word_differences'] = [{'actual':'8.4','expected':'8.6','resolution':'keep_word'}]
    assert status() == 'stale'
    row.pop('word_differences')
    chapter['blocks'][0]['text'] = 'Handwritten new interpretation.'
    assert status() == 'stale'


@pytest.mark.parametrize('has_blank', [True, False])
def test_empty_chapter_accepts_first_paragraph_without_consuming_next_heading(tmp_path, has_blank):
    src, dst = tmp_path/'blank.docx', tmp_path/'started.docx'
    doc = Document()
    doc.add_paragraph('2. CONCLUSIONS')
    if has_blank:
        doc.add_paragraph('')
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_paragraph('Manual wording')
    doc.save(src)
    office = WordChapters()
    before = office.inspect(src)[0]
    assert before['blocks'][0]['text'] == ''
    office.apply(src,dst,before['id'],[dict(id=before['blocks'][0]['id'],text='The lot was reviewed.')])
    cs = office.inspect(dst)
    assert [c['title'] for c in cs] == ['2. CONCLUSIONS', '3. SAMPLE DESCRIPTION']
    assert cs[0]['blocks'][0]['text'] == 'The lot was reviewed.'
    assert cs[1]['blocks'][0]['text'] == 'Manual wording'


def test_legacy_null_and_electrical_reimport_follow_the_owned_document_lineage():
    review = {'scope':[{'group_id':'g','row_id':'r','step_token':'2'}], 'source_ids':['ir-workbook']}
    base = dict(operation='prepare_base', output_id='original', artifact={'sha256':'orig'})
    owned = dict(operation='result_update',output_id='electrical',parent_output_id='original',
                 artifact={'sha256':'written'},evidence={'result_id':'ir-42'},conclusion_review=review)
    legacy = dict(operation='chapter_update',output_id='prior-edited',parent_output_id='electrical',
                  evidence={'conclusion_review':None}, artifact={'sha256':'chapter-edit'})
    unrelated = dict(operation='prepare_base',output_id='external',artifact={'sha256':'independent'})
    history = (base,owned,legacy,unrelated)
    state = ReportAuthoringState('p',outputs=history)
    assert _review_record(state, unrelated) is None
    assert _review_record(state, legacy)['needs_recheck']
    for matched in (False, True):
        imported = dict(operation='prepare_base', output_id='from-word', artifact={'sha256':'changed'},
                        evidence={'electrical_reconciliation':[{'result_id':'ir-42','matches':matched}]})
        restored = _review_record(ReportAuthoringState('p',outputs=(*history,imported)), imported)
        assert restored == {**review, 'reviewed_output_id':'electrical','needs_recheck':True}
    identical = dict(operation='prepare_base', output_id='identical', artifact={'sha256':'written'})
    assert _review_record(ReportAuthoringState('p',outputs=(*history,identical)), identical) == {
        **review,'reviewed_output_id':'electrical'}
    layout = ReportSource('layout', 'layout_reference', 'History.docx', 'digest', 1, '')
    as_layout = {**identical, 'base_source_id':layout.source_id}
    assert _review_record(ReportAuthoringState('p',sources=(layout,),outputs=(*history,as_layout)), as_layout) is None
