"""Read-only Chapter 6 access must not enter the report synchronization lifecycle."""
from copy import deepcopy
from dataclasses import replace
from io import BytesIO

from docx import Document
from docx.oxml import OxmlElement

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
                                    requirement='R1', description='Visual')
    assert [r['token'] for r in first['rows']] == ['1', '10(a)', '10(b)']
    for group, original in zip(plan['groups'], projection['groups'], strict=True):
        for row, raw in zip(group['rows'], original['steps'], strict=True):
            assert (group['id'], row['row_id'], row['token']) == (
                raw['confirmed_group_id'], raw['confirmed_row_id'], raw['report_step_token'])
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
    assert draft['status'] == 'preparing' and not draft['groups']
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
