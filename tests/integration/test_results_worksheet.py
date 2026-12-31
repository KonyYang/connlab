"""Read-only Chapter 6 access must not enter the report synchronization lifecycle."""
from copy import deepcopy
from dataclasses import replace
from io import BytesIO

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixCellModel
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_internal_report_generation_api import lab, official_report
from tests.integration.test_live_report import ok, sync
from tests.integration.test_report_authoring_api import BASE, docx_bytes

PLAN = BASE + '/worksheet'
WORD = PLAN + '/word?matrix_id=cmv-1'


def _source(observation='No damage', *, dl='DL-2026-05-001', duplicate=False):
    doc = Document(BytesIO(docx_bytes(dl)))
    doc.add_paragraph('6. TEST RESULTS')
    doc.add_paragraph('Group G1 Test Results')
    table = doc.add_table(rows=1, cols=6)
    for cell, label in zip(table.rows[0].cells, ['No.', 'Test', 'Requirement', 'Step Description', 'Result', 'Comment']):
        cell.text = label
    for token in (['1', '1', '1(a)'] if duplicate else ['1']):
        cells = table.add_row().cells
        for cell, value in zip(cells, [token, 'Visual', 'R1', 'Human description', observation, 'Pass']):
            cell.text = value
        p = cells[4].paragraphs[0]
        for tag, value in [('del', 'obsolete'), ('ins', ' after test')]:
            revision = OxmlElement('w:' + tag)
            revision.append(p.add_run(value)._r)
            p._p.append(revision)
    doc.add_paragraph('7. TEST EQUIPMENT')
    doc.add_paragraph('Group G2 Test Results')
    doc._element.body.insert(-1, deepcopy(table._tbl))
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


def _stored(lab):
    with lab['factory']() as session:
        return ReportAuthoringRepository(session).get('P1')


def test_worksheet_without_word_and_exact_projection_identity(lab):
    with lab['factory']() as session:
        session.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '1,10(a),10(b)'
        session.commit()
    client = lab['client']
    plan = ok(client.get(PLAN))
    assert (plan['project_id'], plan['matrix_id'], plan['revision']) == ('P1', 'cmv-1', 1)
    projection = ok(client.get('/api/projects/P1/confirmed-matrix/test-record-preview'))
    assert [g['label'] for g in plan['groups']] == ['G1', 'G2']
    first = plan['groups'][0]
    assert first['id'] == 'cmg-cmv-1-1'
    assert first['rows'][0] == dict(row_id='cmr-cmv-1-1', token='1', test='Visual',
                                    current_applicability=True,
                                    requirement='R1', description='Visual', method='M1', condition='C1', qualitative=True,
                                    category='Visual', phase='Initial', samples=projection['groups'][0]['sample_quantity_expression'])
    assert [r['token'] for r in first['rows']] == ['1', '10(a)', '10(b)']
    for group, original in zip(plan['groups'], projection['groups'], strict=True):
        for row, raw in zip(group['rows'], original['steps'], strict=True):
            assert (group['id'], row['row_id'], row['token']) == (
                raw['confirmed_group_id'], raw['confirmed_row_id'], raw['report_step_token'])
    assert first['rows'][1]['description'] == 'Visual (a)'
    assert ok(client.get(WORD))['status'] == 'none'
    assert client.get(PLAN + '/word?matrix_id=old').status_code == 409
    assert client.get(PLAN.replace('/P1/', '/other/')).status_code == 404
    assert _stored(lab).revision == 0
    assert not lab['writer'].reports


def test_unbound_word_is_not_adopted_and_ambiguous_reports_are_not_selected(lab):
    path, local = official_report(lab)
    content = _source(duplicate=True)
    path.write_bytes(content)
    client = lab['client']
    word = ok(client.get(WORD))
    assert word['status'] == 'unbound'
    assert word['notice'] and word['file_name'] == path.name
    assert len(word['groups']) == 1
    group = word['groups'][0]
    assert group['label'] == 'G1'
    assert group['headers'] == ['No.', 'Test', 'Requirement', 'Step Description', 'Result', 'Comment']
    assert [r[0] for r in group['rows']] == ['1', '1', '1(a)']
    assert group['rows'][0][-3:] == ['Human description', 'No damage after test', 'Pass']
    path.with_name(path.name.replace('Rev_A', 'Rev_B')).write_bytes(content)
    uncertain = ok(client.get(WORD))
    assert uncertain['status'] == 'unbound' and uncertain['notice'] and not uncertain['groups']
    assert _stored(lab).revision == 0
    assert path.read_bytes() == content and not (local / 'History').exists()


def test_bound_word_manual_edits_are_visible_without_sync_and_cross_project_replacement_is_rejected(lab):
    path, _ = official_report(lab)
    path.write_bytes(_source())
    client = lab['client']
    sync(client)
    before = _stored(lab)
    assert ok(client.get(WORD))['status'] == 'current'
    edited = _source('Operator change')
    path.write_bytes(edited)
    changed = ok(client.get(WORD))
    assert changed['status'] == 'changed' and changed['notice']
    assert changed['groups'][0]['rows'][0][4] == 'Operator change after test'
    assert path.read_bytes() == edited
    path.write_bytes(_source(dl='DL-2026-05-002'))
    blocked = ok(client.get(WORD))
    assert blocked['status'] == 'unavailable' and not blocked['groups']
    path.unlink()
    assert ok(client.get(WORD))['status'] == 'unavailable'
    assert _stored(lab) == before
    assert not path.exists()


def test_preparing_draft_cannot_obscure_or_impersonate_a_published_report(lab):
    path, _ = official_report(lab)
    path.write_bytes(_source('Published'))
    client = lab['client']
    sync(client)
    state = _stored(lab)
    marker = dict(preparing=True, folder_identity=state.live['folder_identity'], dl_number=state.live['dl_number'])
    with lab['factory']() as session:
        ReportAuthoringRepository(session).save(replace(state, live=marker), state.revision)
        session.commit()
    draft = ok(client.get(WORD))
    assert draft['status'] == 'unbound' and draft['basis'] not in ('none', '')
    assert draft['groups'][0]['rows'][0][4] == 'Published after test'
    marker['replacement'] = dict(binding=state.live, output_id=state.outputs[-1]['output_id'],
                                 sha256=state.outputs[-1]['artifact']['sha256'])
    with lab['factory']() as session:
        ReportAuthoringRepository(session).save(replace(state, live=marker), state.revision + 1)
        session.commit()
    assert ok(client.get(WORD))['groups'][0]['rows'][0][4] == 'Published after test'
    assert _stored(lab).revision == state.revision + 2


def test_numbered_group_heading_and_removed_word_rows_use_the_visible_chapter(lab):
    path, _ = official_report(lab)
    doc = Document(BytesIO(_source(duplicate=True)))
    next(p for p in doc.paragraphs if p.text.startswith('Group G1')).text = '6.1 Group G1 Test Results'
    doc.tables[0].rows[2]._tr.get_or_add_trPr().append(OxmlElement('w:del'))
    doc.save(path)
    word = ok(lab['client'].get(WORD))
    assert [(g['label'], [row[0] for row in g['rows']]) for g in word['groups']] == [('G1', ['1', '1(a)'])]
    assert _stored(lab).revision == 0


def test_merged_cells_cannot_supply_a_false_result_and_get_does_not_change_the_source(lab):
    path, _ = official_report(lab)
    doc = Document(BytesIO(_source(duplicate=True)))
    doc.tables[0].cell(1, 4).merge(doc.tables[0].cell(2, 4))
    doc.save(path)
    before = path.read_bytes()
    word = ok(lab['client'].get(WORD))
    assert word['status'] == 'unavailable' and not word['groups'] and word['notice']
    assert path.read_bytes() == before and _stored(lab).revision == 0


def test_shortened_group_heading_must_not_reassign_results_to_previous_group(lab):
    path, _ = official_report(lab)
    doc = Document(BytesIO(_source('Damaged')))
    table = doc.tables[0]
    table.cell(1, 5).text = 'Fail'
    table._tbl.addprevious(doc.add_paragraph('Group G2 Results')._p)
    doc.save(path)
    before = path.read_bytes()
    word = ok(lab['client'].get(WORD))
    assert word['status'] == 'unavailable' and not word['groups'] and word['notice']
    assert path.read_bytes() == before and _stored(lab).revision == 0


def test_modified_second_result_table_cannot_make_the_first_verdict_look_unique(lab):
    path, _ = official_report(lab)
    doc = Document(BytesIO(_source()))
    second = doc.tables[1]
    second.cell(0, 4).text = 'Results'
    second.cell(1, 4).text = 'Damaged'
    second.cell(1, 5).text = 'Fail'
    boundary = next(p for p in doc.paragraphs if p.text.startswith('7.'))
    boundary._p.addprevious(doc.add_paragraph('Group G1 Test Results')._p)
    boundary._p.addprevious(second._tbl)
    doc.save(path)
    before = path.read_bytes()
    word = ok(lab['client'].get(WORD))
    assert word['status'] == 'unavailable' and not word['groups'] and word['notice']
    assert path.read_bytes() == before and _stored(lab).revision == 0


def test_unrelated_six_column_measurements_below_group_do_not_hide_results(lab):
    path, _ = official_report(lab)
    doc = Document(BytesIO(_source()))
    summary = doc.add_table(rows=2, cols=6)
    for cell, label in zip(summary.rows[0].cells, ['No.', 'Sample', 'Max', 'Min', 'Avg', 'Stdev']):
        cell.text = label
    doc.tables[0]._tbl.addnext(summary._tbl)
    doc.save(path)
    word = ok(lab['client'].get(WORD))
    assert [(g['label'], g['rows'][0][-1]) for g in word['groups']] == [('G1', 'Pass')]


def _wrap(node, kind='sdt'):
    control = OxmlElement('w:' + kind)
    node.addprevious(control)
    if kind == 'sdt':
        content = OxmlElement('w:sdtContent')
        control.append(content)
        content.append(node)
    else:
        control.append(node)
    return control


def _symbol(paragraph, code, font='Symbol'):
    symbol = OxmlElement('w:sym')
    symbol.set(qn('w:font'), font)
    symbol.set(qn('w:char'), code)
    paragraph.add_run()._r.append(symbol)
    return symbol


def _llcr_conflict():
    doc = Document(BytesIO(_source()))
    table = doc.tables[0]
    first = table.rows[1]
    for cell, value in zip(first.cells, ['4', 'LLCR', '≤0.35 mΩ', 'Manual ((a))', '0.35 mΩ', 'Pass']):
        cell.text = value
    second = table.add_row()
    for cell, value in zip(second.cells, ['4', 'LLCR', '≤0.35 mΩ', 'Final LLCR', '0.72 mΩ', 'Fail']):
        cell.text = value
    return doc, second


def _read_copy(lab, doc):
    path, _ = official_report(lab)
    doc.save(path)
    original, before = path.read_bytes(), _stored(lab)
    word = ok(lab['client'].get(WORD))
    assert path.read_bytes() == original and _stored(lab) == before
    return word


@pytest.mark.parametrize('wrap', ['plain', 'sdt', 'nested', 'customXml', 'deleted'])
def test_result_rows_keep_both_verdicts_in_final_view(lab, wrap):
    doc, second = _llcr_conflict()
    if wrap == 'deleted':
        second._tr.get_or_add_trPr().append(OxmlElement('w:del'))
    if wrap == 'nested':
        _wrap(second.cells[5]._tc)
        _wrap(_wrap(second._tr))
        _wrap(doc.tables[0].rows[0]._tr)
    elif wrap != 'plain':
        _wrap(second._tr, 'customXml' if wrap == 'customXml' else 'sdt')
    group, = _read_copy(lab, doc)['groups']
    values = [(r[0], r[1], r[4], r[5]) for r in group['rows']]
    expected = [('4', 'LLCR', '0.35 mΩ', 'Pass'), ('4', 'LLCR', '0.72 mΩ', 'Fail')]
    assert values == (expected[:1] if wrap == 'deleted' else expected)
    assert group['rows'][0][3] == 'Manual ((a))'


def test_result_symbol_preserves_font_meaning_position_and_revisions(lab):
    doc = Document(BytesIO(_source()))
    cells = doc.tables[0].rows[1].cells
    cells[2].text = 'Initial '
    limit = cells[2].paragraphs[0]
    _symbol(limit, 'F0A3')
    limit.add_run('0.35 m')
    _symbol(limit, 'F057')
    limit.add_run().add_break()
    limit.add_run('After ')
    _symbol(limit, '00b3', 'symbol')
    limit.add_run('0.20 mΩ')
    measured = cells[4].paragraphs[0]
    removed = measured._p.find(qn('w:del'))
    removed.append(_symbol(measured, 'F0A3', 'Unknown').getparent())
    group, = _read_copy(lab, doc)['groups']
    assert group['rows'][0][2] == 'Initial ≤0.35 mΩ\u2028After ≥0.20 mΩ'
    assert group['rows'][0][4] == 'No damage after test'


@pytest.mark.parametrize('hazard', ['unknown-font', 'unknown-code', 'field', 'nested-table',
                                   'unknown-row', 'wrapped-merge', 'placeholder'])
def test_unreadable_word_details_never_leave_a_partial_pass(lab, hazard):
    doc, second = _llcr_conflict()
    cell = second.cells[4]
    if hazard == 'unknown-font':
        _symbol(cell.paragraphs[0], 'F0A3', 'Wingdings')
    elif hazard == 'unknown-code':
        _symbol(cell.paragraphs[0], 'F0FF')
    elif hazard == 'field':
        cell.paragraphs[0].add_run()._r.append(OxmlElement('w:fldChar'))
    elif hazard == 'nested-table':
        cell.add_table(rows=1, cols=1).cell(0, 0).text = 'Retest required'
    elif hazard == 'unknown-row':
        _wrap(second._tr, 'smartTag')
    elif hazard == 'wrapped-merge':
        cell._tc.get_or_add_tcPr().append(OxmlElement('w:vMerge'))
        _wrap(second._tr)
    else:
        control = _wrap(second._tr)
        props = OxmlElement('w:sdtPr')
        props.append(OxmlElement('w:showingPlcHdr'))
        control.insert(0, props)
    word = _read_copy(lab, doc)
    assert word['status'] == 'unavailable' and not word['groups']
    assert 'Word' in word['notice'] and 'original' in word['notice']


def test_second_table_inside_nested_controls_never_disappears(lab):
    doc = Document(BytesIO(_source()))
    second = doc.tables[1]
    second.cell(1, 5).text = 'Fail'
    boundary = next(p for p in doc.paragraphs if p.text.startswith('7.'))
    boundary._p.addprevious(doc.add_paragraph('Group G1 Test Results')._p)
    boundary._p.addprevious(second._tbl)
    _wrap(_wrap(second._tbl))
    word = _read_copy(lab, doc)
    assert [(g['label'], g['rows'][0][-1]) for g in word['groups']] == [('G1', 'Pass'), ('G1', 'Fail')]


def test_inserted_result_row_inside_control_is_still_visible(lab):
    doc, second = _llcr_conflict()
    second._tr.get_or_add_trPr().append(OxmlElement('w:ins'))
    _wrap(second._tr)
    word = _read_copy(lab, doc)
    assert [row[5] for row in word['groups'][0]['rows']] == ['Pass', 'Fail']


def test_automatic_result_descriptions_keep_suffix_and_explicit_overrides():
    from backend.application.confirmed_matrix_test_record_preview_service import (
        ConfirmedMatrixTestRecordPreviewGroup, ConfirmedMatrixTestRecordPreviewStep,
    )
    from backend.application.matrix_step_output_fields import report_results

    base = ConfirmedMatrixTestRecordPreviewStep(3, '3', 'Durability', '', '', '', '', '(a)')
    steps = (base, replace(base, test_item='High Temp. Life', raw_token='4', sequence=4, suffix_note='(b)'),
             replace(base, suffix_note='（c）'), replace(base, suffix_note='a'), replace(base, suffix_note='*'),
             replace(base, description='Manual ((a))'), replace(base, description=''),
             replace(base, test_item='LLCR'))
    group = ConfirmedMatrixTestRecordPreviewGroup('g', 'G1', '6', len(steps), steps)
    assert [(r[0], r[3]) for r in report_results(group)] == [
        ('3(a)', 'Durability (a)'), ('4(b)', 'High Temp. Life (b)'), ('3（c）', 'Durability （c）'),
        ('3a', 'Durability (a)'), ('3*', 'Durability (*)'), ('3(a)', 'Manual ((a))'),
        ('3(a)', ''), ('3(a)', 'LLCR'),
    ]


def test_same_matrix_id_does_not_reuse_changed_notes_or_previous_edits(lab):
    from backend.application.report_authoring.results_worksheet import worksheet_plan
    from backend.infrastructure.storage.repositories.confirmed_matrix_authority import ConfirmedMatrixAuthorityRepository

    with lab['factory']() as session:
        source = ConfirmedMatrixAuthorityRepository(session).get_active_by_project('P1')

    class Matrices:
        current = source

        def get_active_by_project(self, project_id):
            return self.current

    matrices = Matrices()
    def first():
        return worksheet_plan(matrices, 'P1')['groups'][0]['rows'][0]

    original = deepcopy(first())
    first()['description'] = 'Local annotation'
    assert first() == original
    group = replace(source.groups[0], sample_note='Test not performed')
    matrices.current = replace(source, groups=(group, *source.groups[1:]))
    assert first()['execution_issue']
    matrices.current = source
    assert first() == original
