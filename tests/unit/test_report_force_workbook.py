from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

from docx import Document
from openpyxl import Workbook
import pytest

from backend.application.report_authoring.force_adoption import keep_word, write_selected
from backend.application.report_authoring.force_workbook import decide
from backend.application.report_authoring.results import ReportResultReader
from backend.application.report_authoring.service import ReportAuthoringService
from backend.domain.report_authoring import ReportAuthoringState, ReportAuthoringConflict
from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets
from backend.infrastructure.office.report_authoring.batch_document import ReportBatchDocument
from backend.infrastructure.office.report_authoring.results_document import ReportResultsDocument
from backend.infrastructure.office.report_authoring.word_copy import ReportCopyWriter
from backend.infrastructure.office.temperature_workbook_gateway import TemperatureWorkbookGateway


def workbook():
    book = Workbook()
    sheet = book.active
    sheet.title = 'MF_UMF'
    for cell, value in {'M2':'Unit:kgf', 'N2':'Group 3', 'M3':'SN', 'N3':'Initial', 'P3':'Final',
                        'N4':'MF', 'O4':'UMF', 'P4':'MF', 'Q4':'UMF'}.items():
        sheet[cell] = value
    rows = [(12.44, 8.80, 14.29, 14.07), (13.68, 9.02, 14.55, 13.73), (12.92, 9.65, 14.15, 13.84),
            (13.18, 8.58, 14.74, 15.74), (13.15, 8.68, 14.28, 15.84)]
    for n, readings in enumerate(rows, 5):
        sheet.cell(n, 13, f'#{n-4}')
        for index, reading in enumerate(readings, 14):
            sheet.cell(n, index, reading)
    sheet['M10'] = 'Min'
    sheet['Q10'] = 0
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def report():
    doc = Document()
    doc.add_paragraph('2. Conclusion')
    doc.add_paragraph('The original conclusion.')
    doc.add_paragraph('Group 3 Test Results')
    table = doc.add_table(rows=0, cols=4)
    for values in [('Step', 'Test Item', 'Result', 'Comment'), ('5', 'Mating / Un-mating force', '', ''),
                   ('8', 'Mating / Un-mating force', '', '')]:
        row = table.add_row()
        for cell, value in zip(row.cells, values):
            cell.text = value
    return doc


def as_bytes(doc):
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


class Repository:
    def __init__(self):
        self.state = ReportAuthoringState(project_id='project')

    def get(self, project):
        return self.state

    def save(self, state, revision):
        assert revision == self.state.revision
        self.state = replace(state, revision=revision+1)
        return self.state


@pytest.fixture
def lab(tmp_path):
    repository = Repository()
    steps = [dict(group_label='3', group_id='g', row_id='force', step_token=str(n), test_item='Mating / Un-mating force') for n in (5, 8)]
    def update(project, dl, source, generate, check, **kw):
        revision = uuid4().hex
        path = tmp_path / (revision+'.docx')
        generate(source, path)
        check()
        return SimpleNamespace(file_path=path, file_name=path.name, report_revision_id=revision)
    return ReportAuthoringService(repository=repository, assets=ReportAuthoringAssets(tmp_path/'assets'),
        inspect_upload=lambda *args:'DL-2026-07-115', drafts=SimpleNamespace(update=update),
        writer=ReportCopyWriter(), results=ReportResultReader(TemperatureWorkbookGateway(), None),
        project_context=lambda project:dict(matrix_id='m', dl_number='DL-2026-07-115', steps=steps),
        result_writer=ReportResultsDocument())


def source(lab, role, name, content):
    state = lab.repository.state
    saved = lab.add_source('project', role=role, file_name=name, content=content, expected_revision=state.revision)
    return saved.sources[-1].source_id


def select(lab, doc):
    sid = source(lab, 'original', 'project.docx', as_bytes(doc))
    return lab.select_base('project', sid, lab.repository.state.revision)


def write_request(state, **values):
    return {'expected_revision':state.revision, 'expected_sha256':state.outputs[-1]['artifact']['sha256'], **values}


def review(lab):
    sheet = source(lab, 'mechanical', 'force.xlsx', workbook())
    rev = lab.repository.state.revision
    preview = lab.force_workbook.preview('project', {'expected_revision':rev, 'source_id':sheet})
    results = preview['components']
    assert [(c['extreme'], c['source_cell']) for c in results] == [('13.68','N6'),('8.58','O8'),('14.74','P8'),('13.73','Q6')]
    assert all(len(c['rows']) == 5 and len(c['candidates']) == 2 for c in results)
    selections = []
    for c in results:
        selections.append({'key':c['key'],'group_id':'g','row_id':'force', 'step_token':'5' if c['stage']=='Initial' else '8',
            'precision':1,'bounded':False,'limit':'15' if c['direction']=='mating' else '2','basis':'Approved project requirement'})
    request = {'expected_revision':rev, 'preview_sha256':preview['preview_sha256'], 'selections':selections, 'source_id':sheet, 'confirmed_by':'Engineer'}
    state = lab.force_workbook.confirm('project', request)
    assert len(state.results) == 4 and all(r['outcome'] == 'pass' for r in state.results)
    assert lab.force_workbook.confirm('project',{**request,'expected_revision':state.revision}) == state
    return state.results


def test_project_force_precision_and_raw_failure():
    for direction, raw, limit, ordinary, bound in [('mating','14.74','14.7','14.7','14.8'),('unmating','8.58','8.6','8.6','8.5')]:
        component = dict(direction=direction,extreme=raw,unit='kgf')
        for bounded, shown in [(False, ordinary), (True, bound)]:
            decision = decide(component,limit,1,bounded)
            assert decision['outcome'] == 'fail' and decision['display'].endswith(shown+' kgf')


def test_review_once_and_reconcile_word_per_component(lab):
    results = review(lab)
    ids = [r['result_id'] for r in results]
    state = select(lab, report())
    written = write_selected(lab,'project',write_request(state,result_ids=ids))
    assert set(lab.active_result_ids(written)) == set(ids)
    assert write_selected(lab,'project',write_request(written,result_ids=ids)) == written
    _, content = lab.output_content('project', written.outputs[-1]['output_id'])
    modified = Document(BytesIO(content))
    modified.paragraphs[1].text = 'Conclusion revised in Word.'
    reopened = select(lab, modified)
    assert set(lab.active_result_ids(reopened)) == set(ids)
    assert all(row['status'] == 'ready' for row in lab.coverage('project')['rows'])
    modified = Document(BytesIO(content))
    modified.tables[0].rows[1].cells[2].paragraphs[1].text = 'Minimum un-mating force: 9.9 kgf'
    reopened = select(lab, modified)
    assert set(lab.active_result_ids(reopened)) == set(ids)-{ids[1]}
    rows = lab.coverage('project')['rows']
    assert rows[0]['status']=='needs_review' and rows[1]['status']=='ready'
    difference, = rows[0]['word_differences']
    assert (difference['source_cell'], difference['actual'], difference['expected']) == (
        'MF_UMF!O8','Minimum un-mating force: 9.9 kgf','Minimum un-mating force: 8.6 kgf')
    with pytest.raises(ReportAuthoringConflict):
        keep_word(lab, 'project', write_request(reopened, result_id=ids[1], actual='stale', confirmed_by='Engineer'))
    kept = keep_word(lab, 'project', write_request(reopened, result_id=ids[1], actual=difference['actual'], confirmed_by='Engineer'))
    assert set(lab.active_result_ids(kept)) == set(ids)
    assert lab.coverage('project')['rows'][0]['word_differences'][0]['resolution']=='keep_word'
    restored = write_selected(lab,'project',write_request(kept,result_ids=[ids[1]]))
    assert not lab.coverage('project')['rows'][0]['word_differences']
    assert restored.outputs[-1]['evidence']['resolved'][0]['resolution']=='restore_source'
    assert restored.results == results


def test_unrelated_word_with_identical_text_is_not_adopted(lab):
    results = review(lab)
    ids = [r['result_id'] for r in results]
    base = select(lab, report())
    write_selected(lab, 'project', write_request(base, result_ids=ids))
    # A separate report can have the same DL, step labels and readings.
    # Without the previously written document's anchors none are adopted.
    unrelated = report()
    for index, pair in enumerate((results[:2], results[2:]), 1):
        cell = unrelated.tables[0].rows[index].cells[2]
        cell.text = pair[0]['data']['display']
        cell.add_paragraph(pair[1]['data']['display'])
    selected = select(lab, unrelated)
    assert lab.active_result_ids(selected) == []
    assert selected.results == results
    assert all(not row['applied_result_ids'] for row in lab.coverage('project')['rows'])


def test_batch_combines_directions_in_shared_cell(lab, tmp_path):
    results = review(lab)
    source_doc = tmp_path/'base.docx'
    report().save(source_doc)
    writer = ReportBatchDocument()
    requests = dict(fact_replacements=[], results=[{'result':r, 'target':None} for r in results], photos=[])
    plan = writer.preview(source_doc, **requests)
    assert plan['ready'], plan['conflicts']
    target = tmp_path/'batch.docx'
    writer.update(source_doc,target,plan,**requests)
    assert Document(target).tables[0].rows[2].cells[2].text.splitlines() == [
        'Maximum mating force: 14.7 kgf', 'Minimum un-mating force: 13.7 kgf']

def test_manual_verdict_is_one_row_difference_and_notes_survive(lab):
    from backend.application.report_authoring.word_verdicts import restore
    results = review(lab)
    ids = [r['result_id'] for r in results]
    document = report()
    document.tables[0].rows[1].cells[3].text = 'Hold for customer waiver.'
    state = select(lab, document)
    written = write_selected(lab,'project', write_request(state,result_ids=ids))
    assert sorted(len(row['measurement_ids']) for row in written.outputs[-1]['evidence']['written_verdicts']) == [2,2]
    _, raw = lab.output_content('project', written.outputs[-1]['output_id'])
    doc = Document(BytesIO(raw))
    comment = doc.tables[0].rows[1].cells[3]
    assert comment.text.splitlines() == ['Hold for customer waiver.','Pass']
    comment.paragraphs[1].text = 'Fail'
    reopened = select(lab,doc)
    coverage = lab.coverage('project')
    assert set(lab.active_result_ids(reopened)) == set(ids)
    assert not coverage['complete'] and coverage['rows'][0]['status']=='needs_review'
    diff, = coverage['rows'][0]['word_differences']
    assert (diff['direction'], diff['expected'], diff['actual']) == ('verdict','Pass','Fail')
    assert len(diff['measurement_ids']) == 2 and not coverage['rows'][1]['word_differences']
    choice = dict(result_id=diff['result_id'],actual='Fail',confirmed_by='Engineer')
    kept = keep_word(lab,'project',write_request(reopened,**choice))
    assert lab.coverage('project')['complete']
    assert lab.coverage('project')['rows'][0]['word_differences'][0]['resolution']=='keep_word'
    fixed = restore(lab,'project',write_request(kept,**choice))
    assert lab.coverage('project')['complete']
    assert not lab.coverage('project')['rows'][0]['word_differences']
    _, raw = lab.output_content('project',fixed.outputs[-1]['output_id'])
    assert Document(BytesIO(raw)).tables[0].rows[1].cells[3].text.splitlines()==['Hold for customer waiver.','Pass']

@pytest.mark.parametrize('direction,sibling', [('mating','Un-mating Force ≥8.93N'),('unmating','Mating Force ≤18.61N')])
def test_force_fields_in_one_paragraph_preserve_sibling_breaks_style_and_note(tmp_path, direction, sibling):
    from lxml import etree
    from zipfile import ZipFile
    from backend.infrastructure.office.report_authoring.results_document import NS
    from backend.infrastructure.office.report_authoring.force_document import _row
    from backend.infrastructure.office.report_authoring.force_word_fields import locate
    doc = report()
    paragraph = doc.tables[0].rows[1].cells[2].paragraphs[0]
    for start, bound, value in [('Mating Force ','≤','18.61'),('Un-mating Force ','≥','8.93')]:
        if paragraph.text:
            paragraph.add_run(';  ').italic = True
        paragraph.add_run(start).bold = True
        paragraph.add_run().add_break()
        paragraph.add_run(bound)
        paragraph.add_run(value).italic = True
        paragraph.add_run('N')
    paragraph.add_run('; Waiver held for verification.').underline = True
    file = tmp_path/'source.docx'
    doc.save(file)
    display = 'Maximum mating force: 18.5 N' if direction=='mating' else 'Minimum un-mating force: 8.5 N'
    reading=dict(kind='mechanical',outcome='pass',result_id=uuid4().hex,data={'force_component':direction,'display':display,
        'sheet_name':'record','source_cell':'A2'},target={'group_label':'3','step_token':'5','test_item':'Mating / Un-mating force'})
    writer = ReportBatchDocument()
    request = dict(fact_replacements=[],results=[{'result':reading,'target':None}],photos=[])
    plan = writer.preview(file, **request)
    assert plan['ready']
    out = tmp_path/'result.docx'
    writer.update(file, out, plan, **request)
    def root(path):
        with ZipFile(path) as z:
            return etree.fromstring(z.read('word/document.xml'))
    current = _row(root(out),reading)[1]
    assert locate(current,reading).value == display
    actual = Document(out).tables[0].rows[1].cells[2]
    assert len(actual.paragraphs)==1 and len(current.xpath('.//w:br',namespaces=NS))==2
    assert sibling in ''.join(actual.text.splitlines()) and actual.text.endswith('; Waiver held for verification.')
    assert actual.paragraphs[0].runs[-1].underline
    oldstyles = _row(root(file),reading)[1].xpath('.//w:rPr', namespaces=NS)
    assert [etree.tostring(p,method='c14n') for p in oldstyles] == [
        etree.tostring(p,method='c14n') for p in current.xpath('.//w:rPr',namespaces=NS)]
    assert ReportResultsDocument().inspect_force(out,[reading])[0]['matches']


def test_force_ambiguous_inline_readings_block_in_preview(tmp_path):
    doc=report()
    doc.tables[0].rows[1].cells[2].text = 'Mating Force ≤18.61N with Un-mating Force ≥8.93N (waiver pending)'
    source=tmp_path/'source.docx'
    doc.save(source)
    result=dict(kind='mechanical',outcome='pass',result_id=uuid4().hex,data={'force_component':'unmating','display':'Minimum un-mating force: 8.9 N'},
                target={'group_label':'3','step_token':'5','test_item':'Mating / Un-mating force'})
    plan=ReportBatchDocument().preview(source,fact_replacements=[],results=[{'result':result,'target':None}],photos=[])
    assert not plan['ready'] and 'Separate the readings' in plan['conflicts'][0]['message']
