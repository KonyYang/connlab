"""Chapter 6 adoption stays local to unique, non-conflicting physical Word cells."""
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from backend.infrastructure.office.office_protected_document_gateway import (
    ProtectedWordPackageGateway, WordPackageProtectionState,
)
from backend.infrastructure.office.report_authoring.results_worksheet import read_result_tables
from backend.infrastructure.office.report_authoring.worksheet_writer import (
    read_step_context, read_worksheet, write_worksheet,
)


def _table(doc, *rows):
    table = doc.add_table(rows=0, cols=len(rows[0]))
    for row in rows:
        for cell, value in zip(table.add_row().cells, row, strict=True):
            cell.text = value
    return table


def _book():
    doc = Document()
    doc.add_paragraph('1. PURPOSE')
    doc.add_paragraph('Keep this manually edited text.')
    doc.add_paragraph('4. TEST DESCRIPTION')
    _table(doc, ['Test Items', '1', 'Aa'], ['Visual Examination', '1, 2(a)', '2(a)'],
           ['Thermal Shock', '2(b)', ''], ['Samples Size(sets)', '17', '3+2'])
    doc.add_paragraph('5. TEST METHODS/REQUIREMENTS')
    _table(doc, ['Item', 'Test  Method', 'Condition', 'Requirement'],
           ['Visual Examination', 'EIA-364-18B', '10x min magnification', 'No detrimental condition'],
           ['Thermal Shock', 'USCAR-2  5.6.1', '-40℃~125℃,\n30minutes/dwell time, 100cycles', 'No damage'])
    doc.add_paragraph('6. TEST RESULTS')
    for group in ('1', 'Aa'):
        doc.add_paragraph(f'Group {group} Test Results')
        table = _table(doc, ['Step', 'Test', 'Requirement', 'Step Description', 'Result', 'Comment'],
                       ['2(a)', 'Visual Examination', 'No detrimental condition', 'Visual Examination', '人工', 'Accept.'])
        if group == '1':
            for row in (
                ['1', 'Visual Examination', 'No detrimental condition', 'Visual Examination', '', ''],
                ['2(b)', 'Thermal Shock', 'No damage', 'Thermal Shock', '', ''],
            ):
                for cell, value in zip(table.add_row().cells, row, strict=True):
                    cell.text = value
    doc.add_paragraph('7. TEST EQUIPMENT')
    doc.sections[0].header.paragraphs[0].text = 'Leave header unchanged.'
    return doc


def _bytes(doc):
    output = BytesIO()
    doc.save(output)
    return output.getvalue()


def _row(step='2(b)', **changes):
    visual = step != '2(b)'
    test = 'Visual Examination' if visual else 'Thermal Shock'
    return dict(group_label='Group #1', step_token=step, test=test, description=test,
                requirement='No detrimental condition' if visual else 'No damage',
                base_result='', base_comment='', result='No detriment' if visual else 'No damage',
                comment='Pass') | changes


def test_only_selected_cells_change_and_read_back_in_approved_font():
    doc = _book()
    doc.tables[2].cell(2, 4).paragraphs[0].alignment = 1
    original = _bytes(doc)
    before, context = read_worksheet(original)
    changes = [_row('1'), _row(result='No damage\n≤ 1.20 mΩ\u2028检查完成')]
    written = write_worksheet(original, changes)
    after, next_context = read_worksheet(written)
    assert context == next_context == read_step_context(original)
    assert after == read_result_tables(written)
    assert before[0]['rows'][1][4:] == ['', '']
    assert after[0]['rows'][1][4:] == ['No detriment', 'Pass']
    assert after[0]['rows'][2][4:] == [changes[1]['result'], 'Pass']
    assert after[1] == before[1] and after[0]['rows'][0] == before[0]['rows'][0]
    with ZipFile(BytesIO(original)) as a, ZipFile(BytesIO(written)) as b:
        assert a.namelist() == b.namelist()
        assert all(a.read(name) == b.read(name) for name in a.namelist() if name != 'word/document.xml')
    updated = Document(BytesIO(written))
    assert updated.tables[2].cell(2, 4).paragraphs[0].alignment == 1
    for row in updated.tables[2].rows[2:]:
        for cell in row.cells[4:]:
            runs = [r for p in cell.paragraphs for r in p.runs if r.text]
            assert runs and all(r.font.name == 'Arial' and r.font.size.pt == 11 for r in runs)
    replay = [r | dict(base_result=r['result'], base_comment=r['comment']) for r in changes]
    assert write_worksheet(written, replay) == written
    assert write_worksheet(written, []) == written


@pytest.mark.parametrize('overrides', [
    dict(step_token='2'), dict(group_label='2'), dict(test='Visual'), dict(requirement='Other'),
    dict(description='After shock'), dict(base_result='Manual'), dict(base_comment='Fail'),
])
def test_original_values_and_identity_are_mandatory(overrides):
    with pytest.raises(ValueError):
        write_worksheet(_bytes(_book()), [_row('1'), _row(**overrides)])


@pytest.mark.parametrize('case', ['twice', 'duplicate_group', 'duplicate_sdt_row', 'revision', 'symbol', 'field'])
def test_ambiguous_or_protected_result_cannot_be_replaced(case):
    doc = _book()
    table = doc.tables[2]
    row = _row()
    cell = table.cell(3, 4)
    if case == 'duplicate_group':
        doc.add_paragraph('6. TEST RESULTS')
        doc.add_paragraph('Group 1 Test Results')
        doc._element.body.insert(-1, deepcopy(table._tbl))
    if case == 'duplicate_sdt_row':
        extra = OxmlElement('w:sdt')
        data = OxmlElement('w:sdtContent')
        extra.append(data)
        data.append(deepcopy(table.rows[3]._tr))
        table._tbl.append(extra)
    if case == 'revision':
        insertion = OxmlElement('w:ins')
        insertion.append(cell.paragraphs[0].add_run('Edited')._r)
        cell.paragraphs[0]._p.append(insertion)
        row['base_result'] = 'Edited'
    if case == 'symbol':
        symbol = OxmlElement('w:sym')
        symbol.set(qn('w:font'), 'Symbol')
        symbol.set(qn('w:char'), 'F0A3')
        cell.paragraphs[0].add_run()._r.append(symbol)
        row['base_result'] = '≤'
    if case == 'field':
        cell.paragraphs[0]._p.append(OxmlElement('w:fldSimple'))
    with pytest.raises(ValueError):
        write_worksheet(_bytes(doc), [row, row] if case == 'twice' else [row])


def test_context_tracks_only_affected_group_and_test_and_detects_ambiguity():
    doc = _book()
    initial = read_step_context(_bytes(doc))
    assert initial['1', '2(b)'] == dict(
        test='Thermal Shock', method='USCAR-2  5.6.1', condition='-40℃~125℃,\u202830minutes/dwell time, 100cycles',
        requirement='No damage', samples='17', issue='',
    )
    assert initial['aa', '2(a)']['samples'] == '3+2'
    doc.paragraphs[1].text = 'Other purpose'
    doc.tables[1].cell(1, 1).paragraphs[0].runs[0].font.name = 'Cambria'
    assert read_step_context(_bytes(doc)) == initial
    doc.tables[1].cell(2, 2).text = 'New condition'
    latest = read_step_context(_bytes(doc))
    assert [k for k in latest if latest[k] != initial[k]] == [('1', '2(b)')]
    doc.tables[0].cell(3, 2).text = '3+3'
    changed = read_step_context(_bytes(doc))
    assert [k for k in changed if latest[k] != changed[k]] == [('aa', '2(a)')]
    doc.tables[1]._tbl.append(deepcopy(doc.tables[1].rows[2]._tr))
    ambiguous = read_step_context(_bytes(doc))
    assert ambiguous['1', '2(b)']['issue']
    assert ambiguous['1', '1'] == initial['1', '1']


def test_protected_copy_stays_encrypted_and_readable(tmp_path):
    source = tmp_path / 'isolated.docx'
    source.write_bytes(_bytes(_book()))
    ProtectedWordPackageGateway().restore_password_protection(source, WordPackageProtectionState(True))
    original = source.read_bytes()
    output = write_worksheet(original, [_row()])
    assert not output.startswith(b'PK')
    assert read_result_tables(output)[0]['rows'][2][4:] == ['No damage', 'Pass']
    assert source.read_bytes() == original


def test_reopening_same_path_rechecks_body_headers_and_keeps_edits_local(tmp_path):
    from backend.infrastructure.office.report_authoring.chapters import WordChapters
    from backend.infrastructure.office.report_authoring.word_headers import WordHeaders

    doc = _book()
    file = tmp_path/'report.docx'
    doc.save(file)
    chapters = WordChapters()
    original = chapters.inspect(file)
    first = deepcopy(original)
    original[0]['blocks'].clear()
    rows, context = read_worksheet(file.read_bytes())
    rows[0]['rows'].clear()
    context.clear()
    assert chapters.inspect(file) == first
    current, facts = read_worksheet(file.read_bytes())
    assert current == read_result_tables(file.read_bytes()) and facts

    # The package can change while document.xml stays identical.
    doc.sections[0].header.paragraphs[0].text = 'DL-2026-12-003'
    doc.save(file)
    numbers = []
    assert chapters.inspect(file, header_reader=WordHeaders(numbers=numbers))[1:] == first
    assert numbers == ['DL-2026-12-003']

    doc.tables[1].cell(2, 2).text = 'Only ten cycles'
    doc.tables[2].cell(3, 5).text = 'Fail'
    doc.save(file)
    changed, next_facts = read_worksheet(file.read_bytes())
    assert chapters.inspect(file) != first
    assert changed[0]['rows'][2][-1] == 'Fail' and next_facts != facts
    assert current[0]['rows'][2][-1] == ''


def test_report_outline_keys_the_entire_package_and_never_shares_annotations(tmp_path):
    from backend.infrastructure.office.report_authoring.chapters import WordChapters
    from backend.infrastructure.office.report_authoring.word_headers import WordHeaders

    file = tmp_path / 'internal.docx'
    doc = _book()
    reader = WordChapters()
    for number in ('DL-2026-12-003', 'DL-2026-12-009'):
        doc.sections[0].header.paragraphs[0].text = number
        doc.save(file)
        data = file.read_bytes()
        expected = reader.inspect(file, header_reader=WordHeaders(), table_objects=True)
        chapters, numbers = reader.report_outline(file, data)
        assert (chapters, numbers) == (expected, [number])
        chapters[0]['blocks'].clear()
        numbers.clear()
        assert reader.report_outline(file, data) == (expected, [number])
