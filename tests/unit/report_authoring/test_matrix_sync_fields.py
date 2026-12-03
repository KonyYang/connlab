"""Selective Matrix synchronization through the Word adapter."""
from dataclasses import replace
from io import BytesIO

from docx import Document
from PIL import Image
import pytest

from backend.infrastructure.office.report_authoring.matrix_sync import sync_matrix
from tests.unit.test_report_matrix_sync import apply_defaults, results
from tests.unit.test_test_report_document_gateway import _build_template, _report


@pytest.fixture
def working(tmp_path):
    path = _build_template(tmp_path / 'template.docx')
    template, document, report = Document(path), Document(path), _report()
    apply_defaults(document, template, report, initial=True)
    return document, template, report


def preview(doc, template, report):
    original = doc.element.xml
    changes, warnings = sync_matrix(doc, template, report)
    assert doc.element.xml == original
    return {c['id']: c for c in changes}, warnings


def test_select_one_sequence_and_one_requirement_without_touching_styled_neighbors(working):
    doc, template, report = working
    sequence, methods = doc.tables[1:3]
    sequence.cell(2, 1).text = 'Manual sequence'
    sequence.cell(2, 1).paragraphs[0].runs[0].bold = True
    sequence.cell(-1, 2).text = 'Manual sample size'
    methods.cell(1, 3).text = 'Manual requirement'
    methods.cell(2, 3).text = 'Retain this requirement'
    methods.cell(2, 3).paragraphs[0].runs[0].italic = True
    preserved = [sequence.cell(-1, 2)._tc.xml, methods.cell(2, 3)._tc.xml]
    changes, _ = preview(doc, template, report)
    details = {f['current']: f for key in ('matrix:4','matrix:5') for f in changes[key]['fields']}
    assert set(details) == {'Manual sequence','Manual sample size','Manual requirement','Retain this requirement'}
    sync_matrix(doc, template, report, {details[name]['id'] for name in ('Manual sequence','Manual requirement')})
    assert sequence.cell(2, 1).text == '1' and sequence.cell(2, 1).paragraphs[0].runs[0].bold
    assert methods.cell(1, 3).text == report.groups[0].steps[0].requirement
    assert preserved == [sequence.cell(-1, 2)._tc.xml, methods.cell(2, 3)._tc.xml]
    sync_matrix(doc, template, report, {'matrix:4','matrix:5'})
    assert preview(doc, template, report)[0] == {}


def test_structural_change_shows_whole_table_only(working):
    doc, template, report = working
    revised = replace(report, groups=report.groups[:1])
    changes, _ = preview(doc, template, revised)
    change = changes['matrix:4']
    assert not change.get('fields') and 'whole table' in change['label'].lower()
    assert 'Visual Examination' in change['current'] and 'LLCR' in change['proposed']


def test_method_dependencies_are_scoped_to_the_selected_item_and_original_evidence(working):
    doc, template, report = working
    for table in results(doc):
        table.cell(1,4).text = 'Visual result'
        table.cell(2,4).text = 'LLCR result'
    groups = tuple(replace(g, steps=(replace(g.steps[0],method='New visual method'),
                                     replace(g.steps[1],condition='New LLCR condition'))) for g in report.groups)
    revised = replace(report, groups=groups)
    changes, _ = preview(doc, template, revised)
    methods = changes['matrix:5']
    visual = next(f for f in methods['fields'] if f['proposed']=='New visual method')
    assert len(visual['requires']) == 2 and len(methods['requires']) == 4
    assert {(changes[i]['group_label'],changes[i]['step_token']) for i in visual['requires']} == {('1','1'),('2','1')}
    before = doc.element.xml
    with pytest.raises(ValueError, match='Group 2'):
        sync_matrix(doc, template, revised, {visual['id'],visual['requires'][0]})
    assert doc.element.xml == before
    lost = []
    sync_matrix(doc, template, revised, {visual['id'],*visual['requires']}, invalidated_steps=lost)
    assert lost == [dict(group_label=g,step_token='1') for g in ('1','2')]
    assert all(not t.cell(1,4).text and t.cell(2,4).text == 'LLCR result' for t in results(doc))
    assert doc.tables[2].cell(2,2).text == report.groups[0].steps[1].condition
    assert len(preview(doc, template, revised)[0]['matrix:5']['requires']) == 2


def test_requirement_change_blocks_only_the_affected_group_and_requires_its_row(working):
    doc, template, report = working
    first, second = report.groups
    revised = replace(report, groups=(replace(first, steps=(
        replace(first.steps[0], requirement='New acceptance limit'), first.steps[1])), second))
    changes, _ = preview(doc, template, revised)
    field = changes['matrix:5']['fields'][0]
    assert not field['blocking']
    [required] = field['requires']
    row = changes[required]
    assert row['blocking'] and row['invalidates_results']
    assert row['group_label'] == '1' and row['step_token'] == '1'
    with pytest.raises(ValueError, match='Group 1'):
        sync_matrix(doc, template, revised, {field['id']})
    lost = []
    sync_matrix(doc, template, revised, {field['id'], required}, invalidated_steps=lost)
    assert lost == [dict(group_label='1',step_token='1')]
    assert not preview(doc, template, revised)[0]


def test_embedded_evidence_and_appendix_survive_and_unsafe_method_is_not_silently_adopted(working):
    doc, template, report = working
    stream = BytesIO()
    Image.new('RGB',(10,10),'blue').save(stream,'PNG')
    results(doc)[0].cell(1,4).paragraphs[0].add_run().add_picture(stream)
    doc.add_heading('Appendix A: supporting observations', level=1)
    doc.add_paragraph('Retain my evidence')
    methods = doc.tables[2]
    methods.cell(1,1).text = 'Prior method'
    before = doc.element.xml
    issues = []
    changes, _ = sync_matrix(doc, template, report, blocking_issues=issues)
    assert any(i.get('group_label')=='1' and i.get('step_token')=='1' for i in issues)
    with pytest.raises(ValueError, match='Group 1'):
        sync_matrix(doc, template, report, {c['id'] for c in changes})
    assert doc.element.xml == before and len(doc.inline_shapes) == 1


def test_missing_group_heading_never_reassigns_an_existing_table(working):
    doc, template, report = working
    for p in doc.paragraphs:
        if p.text.startswith('Group '):
            p.text = 'Unidentified test group'
    # Even a single remaining unlabelled table cannot prove a Group identity.
    retired = results(doc)[1]._tbl
    retired.getparent().remove(retired)
    results(doc)[0].cell(1,4).text = 'Do not relabel'
    issues = []
    changes, _ = sync_matrix(doc, template, replace(report, groups=report.groups[1:]), blocking_issues=issues)
    assert any(i['chapter']==6 for i in issues)
    assert not any(c['id'].startswith('matrix:6') for c in changes)


def test_wording_difference_can_be_confirmed_without_replacing_matching_results(working):
    doc, template, report = working
    doc.tables[2].cell(1,1).text = 'Expanded visual method wording'
    results(doc)[0].cell(1,4).text = 'Retain reading'
    changes, _ = preview(doc, template, report)
    assert not changes['matrix:5']['blocking']
    assert all(not changes[key]['blocking'] and changes[key]['invalidates_results']
               for key in changes['matrix:5']['requires'])
    lost = []
    sync_matrix(doc, template, report, set(), invalidated_steps=lost)
    assert not lost and results(doc)[0].cell(1,4).text == 'Retain reading'


def test_equivalent_method_spacing_does_not_invalidate_results(working):
    doc, template, report = working
    doc.tables[2].cell(2,2).text = '20mV   max'
    changes, _ = preview(doc, template, report)
    assert not changes['matrix:5'].get('requires')
    assert not any(c.get('invalidates_results') for c in changes.values())


def test_unlabelled_table_before_a_known_group_is_not_silently_duplicated(working):
    doc, template, report = working
    next(p for p in doc.paragraphs if p.text.startswith('Group 1')).text = 'Manual heading'
    issues = []
    changes, _ = sync_matrix(doc, template, report, blocking_issues=issues)
    assert not any(c['id'].startswith('matrix:6') for c in changes)
    assert any(issue['chapter']==6 for issue in issues)


def test_insert_missing_methods_requires_only_rows_with_existing_evidence(working):
    doc, template, report = working
    table = doc.tables[2]._tbl
    table.getparent().remove(table)
    results(doc)[0].cell(1, 4).text = 'Original measurement'
    results(doc)[1].cell(2, 5).text = 'Verified by reviewer'
    changes, _ = preview(doc, template, report)
    required = changes['matrix:5']['requires']
    assert not changes['matrix:5']['default']
    assert {(changes[k]['group_label'], changes[k]['step_token']) for k in required} == {('1','1'),('2','4')}
    original = doc.element.xml
    with pytest.raises(ValueError, match='Group'):
        sync_matrix(doc, template, report, {'matrix:5'})
    assert doc.element.xml == original
    lost = []
    sync_matrix(doc, template, report, {'matrix:5', *required}, invalidated_steps=lost)
    assert lost == [dict(group_label='1',step_token='1'), dict(group_label='2',step_token='4')]
    assert 'Original measurement' not in doc.element.xml and 'Verified by reviewer' not in doc.element.xml
    assert not preview(doc, template, report)[0]


def test_insert_missing_methods_refuses_to_hide_attached_results(working):
    doc, template, report = working
    table = doc.tables[2]._tbl
    table.getparent().remove(table)
    results(doc)[1].cell(2, 5).add_table(rows=1, cols=1)
    changes, _ = preview(doc, template, report)
    assert not changes['matrix:5']['default']
    original = doc.element.xml
    with pytest.raises(ValueError, match='Group 2'):
        sync_matrix(doc, template, report, {'matrix:5'})
    assert doc.element.xml == original


@pytest.mark.parametrize('heading', ['Item', 'Items', 'Test Item', 'Test Items'])
def test_direct_method_edit_cannot_hide_pending_difference_with_evidence(working, tmp_path, heading):
    from backend.infrastructure.office.report_authoring.matrix_sync import guard_method_edit

    doc, _, report = working
    source, target = tmp_path/'before.docx', tmp_path/'after.docx'
    table = doc.tables[2]
    table.cell(0,0).text = heading
    table.cell(1,1).text = 'Earlier method'
    results(doc)[1].cell(1,5).text = 'Reviewed observation'
    doc.save(source)
    table.cell(1,1).text = report.groups[0].steps[0].method
    doc.save(target)
    with pytest.raises(ValueError, match='Matrix'):
        guard_method_edit(source, target, report)
    table.cell(1,1).text = 'Earlier method'
    table.cell(0,0).text = 'Unrecognizable'
    doc.save(target)
    with pytest.raises(ValueError, match='Matrix'):
        guard_method_edit(source, target, report)


def test_direct_method_edit_does_not_block_empty_or_unrelated_steps(working, tmp_path):
    from backend.infrastructure.office.report_authoring.matrix_sync import guard_method_edit

    doc, _, report = working
    source, target = tmp_path/'before.docx', tmp_path/'after.docx'
    table = doc.tables[2]
    table.cell(1,1).text = 'Earlier method'
    table.cell(2,2).text = 'Earlier condition'
    results(doc)[0].cell(2,4).text = 'LLCR only'
    doc.save(source)
    table.cell(1,1).text = report.groups[0].steps[0].method
    doc.save(target)
    guard_method_edit(source, target, report)


def test_guard_reads_protected_copies_and_detects_embedded_evidence(working, tmp_path):
    from backend.infrastructure.office.office_protected_document_gateway import (
        ProtectedWordPackageGateway, WordPackageProtectionState,
    )
    from backend.infrastructure.office.report_authoring.matrix_sync import guard_method_edit

    doc, _, report = working
    source, target = tmp_path/'before.docx', tmp_path/'after.docx'
    stream = BytesIO()
    Image.new('RGB',(10,10),'blue').save(stream,'PNG')
    results(doc)[1].cell(2,4).paragraphs[0].add_run().add_picture(stream)
    table = doc.tables[2]
    table.cell(2,2).text = 'Different condition'
    doc.save(source)
    table.cell(2,2).text = report.groups[1].steps[1].condition
    doc.save(target)
    for path in (source,target):
        ProtectedWordPackageGateway().restore_password_protection(path, WordPackageProtectionState(True))
    original = [p.read_bytes() for p in (source,target)]
    with pytest.raises(ValueError, match='Matrix'):
        guard_method_edit(source, target, report)
    assert original == [p.read_bytes() for p in (source,target)]


def test_legacy_number_column_is_located_and_attachment_order_conflict_is_scoped(working):
    doc, template, report = working
    tables = results(doc)
    for table in tables:
        table.cell(0,0).text = 'No.'
    assert preview(doc, template, report) == ({}, [])
    tables[0]._tbl.addnext(doc.add_paragraph('Supporting photo notes')._p)
    issues = []
    sync_matrix(doc, template, replace(report, groups=report.groups[::-1]), blocking_issues=issues)
    assert any(i['chapter']==6 and 'order' in i['message'] for i in issues)
