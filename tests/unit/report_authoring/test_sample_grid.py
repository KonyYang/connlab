"""Acceptance at the Word boundary for Chapter 3 structural editing."""
from copy import deepcopy
from dataclasses import replace

from docx import Document
from docx.oxml.ns import qn
import pytest

from backend.infrastructure.office.report_authoring.chapters import WordChapters


def fixture(tmp_path, *, merged=False):
    src = tmp_path / 'internal.docx'
    document = Document()
    document.add_paragraph("3. Sample description")
    rows = [
        ["Description", "Part #", "Lot Info.", "Base Mat’l", "Contact\nPlating", "Housing Material"],
        ["Header", "P01", "LOT-A", "C1100", "Gold", "LCP"],
        ["Receptacle", "P02", "LOT-B", "C18150", "Gold", "LCP"],
    ]
    table = document.add_table(rows=len(rows), cols=6)
    for row, data in zip(table.rows, rows):
        for cell, value in zip(row.cells, data):
            cell.text = value
    table.cell(1, 0).add_paragraph("Manual note").runs[0].italic = True
    if merged:
        table.cell(1, 4).merge(table.cell(1, 5))
    document.add_paragraph("4. Test description")
    document.add_paragraph("Keep this chapter.")
    document.save(src)
    ch = WordChapters().inspect(src)[0]
    return src, ch['id'], ch['blocks'][0]


def test_word_grid_moves_rows_columns_and_preserves_manual_content(tmp_path):
    src, chapter, block = fixture(tmp_path)
    grid = deepcopy(block['sample_grid'])
    assert block['rows'][1][0] == 'Header\nManual note'
    grid['row_ids'].reverse()
    grid['row_ids'].append('new-row')
    cols = grid['columns']
    cols[3].update(label='Alloy', width=31)
    cols[2].update(hidden=True, values=['LOT-B', 'LOT-A', 'LOT-C'])
    cols.insert(0, cols.pop(1))
    cols.append(dict(id='test', role='custom', hidden=False, label='Notes', width=None))
    rows = [[c['label'] for c in cols if not c['hidden']],
            ['P02', 'Receptacle', 'C18150', 'Gold', 'LCP', 'Long\ncomment'],
            ['P01', 'Header\nManual note', 'C1100', 'Gold', 'LCP', ''],
            ['P03', 'PCB', 'NA', 'OSP', 'FR-4', '']]
    target = tmp_path / 'out.docx'
    edit = dict(id=block['id'], rows=rows, sample_grid=grid)
    assert WordChapters().apply(src, target, chapter, [edit])
    updated = WordChapters().inspect(target)[0]['blocks'][0]
    assert updated['rows'] == rows
    assert updated['sample_grid']['columns'][2]['role'] == 'base'
    doc = Document(target)
    table = doc.tables[0]
    assert 'LOT-' not in table._tbl.xml
    assert table.cell(2, 1).paragraphs[1].runs[0].italic
    assert abs(table.columns[2].width.mm - 31) < 0.1
    assert table.rows[0]._tr.trPr.find(qn('w:tblHeader')) is not None
    assert all(r._tr.trPr.find(qn('w:cantSplit')) is not None for r in table.rows)
    assert doc.paragraphs[-1].text == 'Keep this chapter.'


def test_reordered_aliases_still_compare_and_redact_customer_materials(tmp_path):
    from backend.infrastructure.office.customer_content_review import inspect_document, prepare_document
    from backend.infrastructure.office.report_authoring.project_word import prepare_word
    from tests.unit.test_test_report_document_gateway import _report

    src, chapter, block = fixture(tmp_path)
    grid = deepcopy(block['sample_grid'])
    cols = grid['columns']
    cols[0]['label'] = 'Product'
    cols[1]['label'] = 'Identifier'
    cols[3]['label'] = 'Contact alloy'
    cols[5]['label'] = 'Resin'
    order = [4, 1, 2, 0, 5, 3]
    grid['columns'] = [cols[i] for i in order]
    data = [[c['label'] for c in grid['columns']]]
    data += [[line[i] for i in order] for line in block['rows'][1:]]
    output, public = tmp_path/'renamed.docx', tmp_path/'customer.docx'
    edit = dict(id=block['id'], rows=data, sample_grid=grid)
    WordChapters().apply(src, output, chapter, [edit])
    report = _report()
    part = replace(report.sample_rows[0], part_number='P02', material='C5100')
    plan = prepare_word(output, None, None, replace(report, sample_rows=(part,)), 'samples', None, {})
    assert any(c['id'] == 'sample.2.5' and c['current'] == 'C18150' and c['proposed'] == 'C5100'
               for c in plan['changes'])
    preview = inspect_document(output, select_samples=True)
    assert [cell['part_number'] for cell in preview['samples']] == ['P01', 'P02']
    choices = {cell['decision_id']: 'keep' if cell['part_number']=='P01' else 'omit' for cell in preview['samples']}
    prepare_document(output, public, choices, select_samples=True)
    table = Document(public).tables[0]
    assert len(table.rows) == 2
    assert 'C1100' not in table._tbl.xml and 'LCP' not in table._tbl.xml
    assert table.cell(1, 5).text == 'Copper Alloy'
    assert table.cell(1, 4).text == 'High Temperature Resin'


def test_hidden_values_restore_only_to_bound_rows_and_stay_out_of_word(tmp_path):
    from backend.application.report_authoring.sample_grid import restore_grid, record_grid, sample_rows, sample_ids
    src, chapter, block = fixture(tmp_path)
    current = {'blocks':[block]}
    grid = deepcopy(block['sample_grid'])
    grid['columns'][2].update(hidden=True, values=['LOT-A','LOT-B'])
    data = [line[:2] + line[3:] for line in block['rows']]
    edits = [dict(id=block['id'], rows=data, sample_grid=grid)]
    evidence = {}
    record_grid(current, edits, evidence)
    out = tmp_path / 'hidden.docx'
    WordChapters().apply(src, out, chapter, edits)
    reopened = WordChapters().inspect(out)[0]
    assert 'LOT-A' not in str(reopened)
    # Simulate a Word sort between saves.
    rows = reopened['blocks'][0]['rows']
    rows[1], rows[2] = rows[2], rows[1]
    restore_grid(reopened, [{'evidence':{}},{'evidence':evidence}])
    column = reopened['blocks'][0]['sample_grid']['columns'][2]
    assert column['values'] == ['LOT-B', 'LOT-A'] and column['hidden']
    assert sample_ids(reopened) == {1:'r2', 2:'r1'}
    assert sample_rows(reopened)[1][1] == 'P02'
    changed = WordChapters().inspect(out)[0]
    changed['blocks'][0]['rows'][1][1] = 'Different part'
    restore_grid(changed, [{'evidence':evidence}])
    assert 'LOT-A' not in str(changed)


def test_shape_or_role_change_cannot_bypass_structural_checks(tmp_path):
    src, chapter, block = fixture(tmp_path)
    grid = deepcopy(block['sample_grid'])
    grid['columns'][3]['role'] = 'custom'
    out = tmp_path / 'bad.docx'
    with pytest.raises(ValueError, match='meaning changed'):
        WordChapters().apply(src, out, chapter, [dict(id=block['id'],rows=block['rows'],sample_grid=grid)])
    src, chapter, merged = fixture(tmp_path, merged=True)
    assert 'sample_grid' not in merged
    with pytest.raises(ValueError, match='structure'):
        WordChapters().apply(src, tmp_path/'bad2.docx', chapter,
                             [dict(id=merged['id'],rows=block['rows'],sample_grid=grid)])


def test_grid_only_edits_can_restore_hidden_column_after_reopen(tmp_path):
    from backend.application.report_authoring.sample_grid import restore_grid, record_grid
    src, chapter, block = fixture(tmp_path)
    state = deepcopy(block['sample_grid'])
    state['columns'][2].update(hidden=True, values=['LOT-A', 'LOT-B'])
    rows = [row[:2] + row[3:] for row in block['rows']]
    edits = [dict(id=block['id'], rows=rows, sample_grid=state)]
    record = {}
    record_grid({'blocks': [block]}, edits, record)
    hidden = tmp_path/'masked.docx'
    WordChapters().apply(src, hidden, chapter, edits)
    loaded = WordChapters().inspect(hidden)[0]
    restore_grid(loaded, [{'evidence':record}])
    origin = loaded['blocks'][0]
    grid = deepcopy(origin['sample_grid'])
    col = grid['columns'][2]
    col['hidden'] = False
    data = [col['label'], *col.pop('values')]
    rows = [row[:2] + [value] + row[2:] for row, value in zip(origin['rows'], data)]
    edits = [dict(id=origin['id'], rows=rows, sample_grid=grid)]
    record_grid(loaded, edits, {})
    restored = tmp_path/'restored.docx'
    WordChapters().apply(hidden, restored, loaded['id'], edits)
    assert WordChapters().inspect(restored)[0]['blocks'][0]['rows'] == block['rows']


def test_word_bookmarks_disallow_structure_but_keep_plain_cells_editable(tmp_path):
    from docx.oxml import OxmlElement
    src, _, _ = fixture(tmp_path)
    document = Document(src)
    paragraph = document.tables[0].cell(2, 1).paragraphs[0]._p
    begin = OxmlElement('w:bookmarkStart')
    begin.set(qn('w:name'), 'ManualMark')
    end = OxmlElement('w:bookmarkEnd')
    begin.set(qn('w:id'), '31')
    end.set(qn('w:id'), '31')
    paragraph.insert(0, begin)
    paragraph.append(end)
    document.save(src)
    chapter = WordChapters().inspect(src)[0]
    block = chapter['blocks'][0]
    assert block['sample_grid']['locked']
    rows = deepcopy(block['rows'])
    rows[1][0] = "Long line\nsecond line\nanother line"
    output = tmp_path/'changed.docx'
    WordChapters().apply(src, output, chapter['id'], [dict(id=block['id'],rows=rows)])
    assert 'ManualMark' in Document(output).tables[0]._tbl.xml
    assert WordChapters().inspect(output)[0]['blocks'][0]['rows'] == rows
    grid = deepcopy(block['sample_grid'])
    grid['row_ids'].reverse()
    with pytest.raises(ValueError, match='protected Word content'):
        WordChapters().apply(src, tmp_path/'decline.docx',chapter['id'],
                             [dict(id=block['id'],rows=rows,sample_grid=grid)])
