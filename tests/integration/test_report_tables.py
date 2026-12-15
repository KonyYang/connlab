"""Exercise the retained Word route with a single commit across both chapters."""
from io import BytesIO

from docx import Document
from fastapi import HTTPException
import pytest

from backend.api.dependencies import get_report_authoring_service
from backend.api.routes_report_chapters import read_chapters, write_tables, TableWrite
from tests.integration.test_internal_report_generation_api import lab


def _draft(service):
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = 'DL-2026-05-001'
    doc.sections[0].footer.paragraphs[0].text = 'E-3707'
    for number, name, rows in [
        (4, 'TEST DESCRIPTION', [['Test item','Group 1'],['Humidity','1'],['Sample size (sets)','3+2']]),
        (5, 'TEST METHODS / REQUIREMENTS', [
            ['Test item','Test method','Condition','Requirement'],
            ['Humidity','Custom method','Room','Visual inspection']])]:
        doc.add_paragraph(f'{number}. {name}')
        table = doc.add_table(rows=len(rows), cols=len(rows[0]))
        for row, vals in zip(table.rows, rows):
            for cell, value in zip(row.cells, vals):
                cell.text = value
    table.cell(1, 3).add_paragraph('Inspect contacts')
    doc.add_paragraph('6. TEST RESULTS')
    doc.add_paragraph('Retained observations')
    raw = BytesIO()
    doc.save(raw)
    state = service.add_source('P1', role='original', file_name='Original.docx',
                               content=raw.getvalue(), expected_revision=0)
    base = service.select_base('P1', state.sources[-1].source_id, state.revision)
    oid = base.outputs[-1]['output_id']
    chapters = read_chapters('P1', oid, base.revision, service)['chapters']
    changes = []
    for n in (4, 5):
        chapter = next(c for c in chapters if c['number'] == n)
        block = chapter['blocks'][0]
        rows = block['rows']
        if n == 4:
            rows[-1][-1] = '3+2*'
            extra = dict(notes=[dict(id='local-1',text='Two additional samples.',editable=True,
                                     marker='*',links=[dict(row=2,column=1)])])
        else:
            assert rows[-1][-1] == 'Visual inspection\nInspect contacts'
            rows[-1][-1] = 'Visual check\nInspect contacts'
            extra = {}
        changes.append(dict(chapter_id=chapter['id'], edits=[dict(id=block['id'],rows=rows,**extra)]))
    return oid, TableWrite(expected_revision=base.revision, chapters=changes)


def test_save_both_tables_once_and_preserve_results(lab):
    with lab['factory']() as session:
        service = get_report_authoring_service(session, lab['settings'])
        oid, batch = _draft(service)
        new = write_tables('P1', oid, batch, service)
        assert new['revision'] == batch.expected_revision + 1
        latest = new['outputs'][-1]['output_id']
        result = read_chapters('P1', latest, new['revision'], service)['chapters']
        blocks = {c['number']: c['blocks'][0] for c in result if c['number'] in (4,5,6)}
        aliases = blocks[5]['method_aliases']
        assert any('llcr' in group and 'low level contact resistance' in group for group in aliases)
        assert not any('random vibration' in group and 'sinusoidal vibration' in group for group in aliases)
        assert blocks[4]['rows'][-1][-1] == '3+2*'
        assert 'Two additional samples.' in blocks[4]['notes'][0]['text']
        assert blocks[5]['rows'][-1][-1] == 'Visual check\nInspect contacts'
        assert blocks[6]['text'] == 'Retained observations'
        with pytest.raises(HTTPException):
            write_tables('P1', oid, batch, service)


def test_malformed_table_leaves_both_chapters_intact(lab):
    with lab['factory']() as session:
        service = get_report_authoring_service(session, lab['settings'])
        oid, batch = _draft(service)
        batch.chapters[0].edits[0].rows.pop()
        with pytest.raises(HTTPException):
            write_tables('P1', oid, batch, service)
        original = read_chapters('P1', oid, batch.expected_revision, service)['chapters']
        assert next(c for c in original if c['number'] == 5)['blocks'][0]['rows'][-1][-1].startswith('Visual inspection')


def test_note_confirmation_is_bound_to_final_linked_word_text(tmp_path):
    from backend.infrastructure.office.report_authoring.customer_table_notes import (
        inspect_linked_notes, reviewed_table_notes,
    )
    from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway

    source = tmp_path / 'internal.docx'
    doc = Document()
    doc.add_paragraph('4. TEST DESCRIPTION')
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = 'Test Item'
    table.cell(0, 1).text = '1*'
    doc.add_paragraph('*. Cancelled as requested.')
    doc.add_paragraph('#. Internal use only.')
    doc.add_paragraph('5. TEST METHODS')
    doc.save(source)
    original = source.read_bytes()
    field, = inspect_linked_notes(source, ProtectedWordPackageGateway())
    assert field['text'] == '* Cancelled as requested.'
    from backend.infrastructure.office.report_authoring.customer_copy import CustomerReportCopy
    adapter = CustomerReportCopy(converter=None, template=None)
    assert adapter.inspect_content(source)['linked_table_notes'] == [field]
    with pytest.raises(ValueError, match='linked table notes'):
        adapter.generate(source, tmp_path / 'unreviewed.docx', ())
    target = tmp_path / 'review.docx'
    with pytest.raises(ValueError, match='linked table notes'):
        reviewed_table_notes(source, target, {})
    reviewed_table_notes(source, target, {field['id']: 'include'})
    assert Document(target).paragraphs[1].text == field['text']
    assert Document(target).paragraphs[2].text == '#. Internal use only.'
    assert source.read_bytes() == original
    doc.paragraphs[1].text = '*. Test repeated.'
    doc.save(source)
    with pytest.raises(ValueError, match='linked table notes'):
        reviewed_table_notes(source, tmp_path / 'stale.docx', {field['id']: 'include'})


def test_matrix_distinguishes_an_editorial_choice_from_test_basis_or_criteria():
    from types import SimpleNamespace as Obj
    from backend.application.report_authoring.table_comparison import compare_tables

    group = Obj(group_label='1', sample_quantity_expression='3+2', steps=[
        Obj(test_item='Force', display_token='1', method='Per EIA-364', condition='44 A', requirement='≤ 3 N')])

    def plan(method='Per EIA-364.', condition='44 A', requirement='≤ 3 N', kept=(), matrix='M1'):
        block = dict(kind='table', id='t5', rows=[['Item','Test Method','Condition','Requirement'],
                     ['Force', method, condition, requirement]], editable_cells=[[True]*4]*2)
        sequence = dict(kind='table', id='t4', rows=[['Test Items','Test Sequence'],['','1*'],
                        ['Force','1'],['Samples Size(sets)','3+2#']],editable_cells=[[True]*2]*4,
                        notes=[dict(marker='*',links=[dict(row=1,column=1)]),
                               dict(marker='#',links=[dict(row=3,column=1)])])
        description = dict(number=4,blocks=[sequence])
        stamps = compare_tables([description, dict(number=5,blocks=[block])], [group], matrix, kept)
        assert 'table_notice' not in description and 'differences' not in sequence
        return block.get('differences', []), set(stamps.values())

    diffs, decisions = plan()
    assert len(decisions) == 1 and 'impact' not in diffs[0]
    assert not plan(kept=decisions)[0]
    assert plan(kept=decisions, matrix='M2')[0]
    for change in [dict(method='Per EIA-364D'),dict(condition='44 mA'),dict(condition='44 A AC'),
                   dict(requirement='< 3 N'),dict(requirement='≤ 3 N after test')]:
        diffs, _ = plan(**change, kept=decisions)
        assert diffs[0]['impact']


def test_table_introduction_does_not_silently_raise_plain_digit_to_power(tmp_path):
    from backend.infrastructure.office.report_authoring.chapters import WordChapters
    from backend.infrastructure.office.report_authoring.table_document import write_tables as apply

    doc = Document()
    doc.add_heading('5. Test methods/requirements', 1)
    p = doc.add_paragraph('Limit 10')
    p.add_run('6').font.superscript = True
    p.add_run(' nA')
    doc.add_table(2, 4)
    path = tmp_path / 'source.docx'
    doc.save(path)
    chapter = next(c for c in WordChapters().inspect(path) if c['number'] == 5)
    paragraph = chapter['blocks'][0]
    assert paragraph['text'] == 'Limit 10⁶ nA'

    def change(value, target):
        return apply(path, target, {chapter['id']: [{'id': paragraph['id'], 'text': value}]}, {})

    with pytest.raises(ValueError, match='superscript'):
        change('Limit 107 nA', tmp_path / 'unsafe.docx')
    target = tmp_path / 'safe.docx'
    change('Limit 10⁷ nA', target)
    assert Document(target).paragraphs[1].runs[1].font.superscript
    assert Document(target).paragraphs[1].text == 'Limit 107 nA'


def test_customer_keeps_short_method_rows_and_respects_explicit_pagination(tmp_path):
    from backend.infrastructure.office.report_authoring.customer_copy import preserve_customer_table_starts
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    doc = Document()
    doc.add_heading('5. Test methods/requirements', 1)
    table = doc.add_table(4, 4)
    for cell, label in zip(table.rows[0].cells, ('Test Items','Test Method','Condition','Requirement')):
        cell.text = label
    table.cell(3, 0).text = 'Current Rating'
    table.rows[2]._tr.get_or_add_trPr().append(parse_xml(f'<w:cantSplit {nsdecls("w")} w:val="0"/>'))
    doc.add_heading('6. Test results', 1)
    doc.add_table(2, 4)
    source, target = tmp_path / 'source.docx', tmp_path / 'customer.docx'
    doc.save(source)
    preserve_customer_table_starts(source, target)
    method, result = Document(target).tables
    assert method.rows[3]._tr.xpath('./w:trPr/w:cantSplit')
    assert method.rows[2]._tr.xpath('./w:trPr/w:cantSplit/@w:val') == ['0']
    assert not result.rows[1]._tr.xpath('./w:trPr/w:cantSplit')


def test_editorial_approval_is_independent_of_purpose_but_bound_to_plan():
    from types import SimpleNamespace
    from backend.application.report_authoring.project_information import ProjectInformation

    def key(**values):
        data = dict(confirmed_matrix_id="M1", applicable_specification="S", groups=(), purpose_text="A")
        return ProjectInformation(SimpleNamespace(**{**data, **values}), True, None, None, ()).table_signature

    assert key() == key(purpose_text="B")
    assert key() != key(confirmed_matrix_id="M2")
    assert key() != key(applicable_specification="S2")
    assert key() != key(groups=("1",))
