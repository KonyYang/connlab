"""Keep manual notes during first import and when a revised measurement replaces it."""
from hashlib import sha256
from uuid import uuid4

from docx import Document

from backend.domain.electrical_workbook_blocks import electrical_reading
from backend.domain.electrical_workbook_summary import result_text
from backend.infrastructure.office.report_authoring.batch_document import ReportBatchDocument
from backend.infrastructure.office.report_authoring.results_document import ReportResultsDocument


def reviewed_ir():
    reading = {**electrical_reading('ir','>290','GΩ','500','60'),
               'stage':'Initial','pair':'A/B','sample_id':'SN1','source_cells':{'value':'C22'}}
    return {'result_id':uuid4().hex,'kind':'electrical','matrix_id':'matrix','source_id':'source',
            'target':{'test_item':'Insulation Resistance','group_label':'1','group_id':'g','row_id':'r','step_token':'3'},
            'profile':{'anchor':'B10','sheet_name':'Group 1'},'data':{'sheet_name':'Group 1','workbook_component':'ir',
                'workbook_metric':'ir','rows':[reading],'missing':False,'selection_confirmed':True},
            'outcome':'pass','acceptance_reason':'The project minimum is 5 GΩ.'}


def word(path, result, comment):
    doc=Document()
    doc.add_paragraph('6. TEST RESULTS')
    doc.add_paragraph('Group 1 Test Results')
    table=doc.add_table(rows=2,cols=4)
    for cell,value in zip(table.rows[0].cells,['Step','Test','Result','Comment']):
        cell.text=value
    for cell,value in zip(table.rows[1].cells,['3','IR',result,comment]):
        cell.text=value
    doc.save(path)


def preview_write(source, output, result):
    writer=ReportBatchDocument()
    inputs={'fact_replacements': [],'results':[{'result':result,'target':None}],'photos':[]}
    plan=writer.preview(source,**inputs)
    assert plan['ready'],plan['conflicts']
    writer.update(source,output,plan,**inputs)
    return plan


def test_first_electrical_write_keeps_manual_result_and_waiver(tmp_path):
    source=tmp_path/'source.docx'
    output=tmp_path/'edited.docx'
    note='Operator exception recorded on sample 3.'
    waiver='Hold for customer waiver.'
    word(source,note,waiver)
    result=reviewed_ir()
    preview_write(source,output,result)
    row=Document(output).tables[0].rows[1]
    assert note in [p.text for p in row.cells[2].paragraphs]
    assert result_text(result['data']) in [p.text for p in row.cells[2].paragraphs]
    assert waiver in [p.text for p in row.cells[3].paragraphs]
    assert 'Pass' in [p.text for p in row.cells[3].paragraphs]
    assert ReportResultsDocument().inspect_electrical(output,[result])[0]['matches']
    revised={**result,'result_id':uuid4().hex}
    updated=tmp_path/'revision.docx'
    preview_write(output,updated,revised)
    row=Document(updated).tables[0].rows[1]
    assert [p.text for p in row.cells[2].paragraphs].count(note)==1
    assert [p.text for p in row.cells[3].paragraphs].count(waiver)==1


def test_legacy_numeric_ir_and_mixed_engineering_note_need_different_destinations(tmp_path):
    source=tmp_path/'old.docx'
    word(source,'>0.6 TΩ','Pass')
    result=reviewed_ir()
    output=tmp_path/'edited.docx'
    preview_write(source,output,result)
    assert Document(output).tables[0].rows[1].cells[2].text==result_text(result['data'])
    source=tmp_path/'mixed.docx'
    word(source,'IR >0.6 TΩ before removing the short on sample 3.','Hold for customer waiver.')
    digest=sha256(source.read_bytes()).hexdigest()
    plan=ReportBatchDocument().preview(source,fact_replacements=[],results=[{'result':result,'target':None}],photos=[])
    assert not plan['ready']
    assert sha256(source.read_bytes()).hexdigest()==digest



def test_edit_only_word_verdict_keeps_electrical_measurement_adopted_and_blocks_coverage(tmp_path):
    from dataclasses import replace
    from types import SimpleNamespace
    from backend.application.report_authoring.coverage import report_coverage
    from backend.application.report_authoring.service import ReportAuthoringService
    from backend.application.report_authoring.word_verdicts import reconcile
    from backend.domain.report_authoring import ReportAuthoringState
    from backend.infrastructure.office.report_authoring.word_verdicts import restore
    result=reviewed_ir()
    source, written, edited=tmp_path/'source.docx',tmp_path/'written.docx',tmp_path/'manual.docx'
    word(source,'>0.6 TΩ','Hold for customer waiver.')
    preview_write(source,written,result)
    document=Document(written)
    comment=document.tables[0].rows[1].cells[3]
    next(p for p in comment.paragraphs if p.text=='Pass').text='Fail'
    document.save(edited)
    writer=ReportResultsDocument()
    observations=writer.inspect_electrical(edited,[result])
    assert observations[0]['matches']
    state=ReportAuthoringState('p',results=(result,))
    differences=reconcile(SimpleNamespace(result_writer=writer),state,edited,observations)
    verdict,=differences
    assert (verdict['direction'], verdict['expected'], verdict['actual'])==('verdict','Pass','Fail')
    assert verdict['measurement_ids']==[result['result_id']]
    state=replace(state,outputs=({'operation':'prepare_base','evidence':{
        'electrical_reconciliation':observations,'word_verdicts':differences}},))
    ids=ReportAuthoringService.active_result_ids(state)
    coverage=report_coverage(state,{'matrix_id':'matrix','steps':[result['target']]},applied_result_ids=ids,result_errors={})
    assert coverage['rows'][0]['applied_result_ids']==[result['result_id']] and not coverage['complete']
    assert coverage['rows'][0]['word_differences']==differences
    fixed=tmp_path/'restored.docx'
    restore(writer.protected,edited,fixed,result,'Fail','Pass')
    assert [p.text for p in Document(fixed).tables[0].rows[1].cells[3].paragraphs]==['Hold for customer waiver.', 'Pass']
    assert not reconcile(SimpleNamespace(result_writer=writer),state,fixed,writer.inspect_electrical(fixed,[result]))

