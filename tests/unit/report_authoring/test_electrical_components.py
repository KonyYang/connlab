from dataclasses import replace
from uuid import uuid4
from zipfile import ZipFile
from docx import Document
from lxml import etree
import pytest
from backend.domain.report_authoring import ReportAuthoringState
from backend.application.report_authoring.service import ReportAuthoringService
from backend.application.report_authoring.coverage import report_coverage
from backend.infrastructure.office.report_authoring.batch_document import ReportBatchDocument
from backend.infrastructure.office.report_authoring.results_document import ReportResultsDocument, NS, summary

STEP = dict(group_id='g',row_id='electrical',group_label='1',step_token='3',test_item='IR & DWV')


def reading(metric, value, outcome='pass'):
    unit = 'MΩ' if metric == 'ir' else 'µA'
    row = dict(sample_id='SN1', pair='1-2', stage='Initial', measurement=metric, value=value,
        source_unit=unit, unit=unit, comparator='=', voltage_v='100', duration_s='60',
        breakdown='no_breakdown', source_cells={'value':'E9'}, missing=False)
    return dict(kind='electrical',data={'workbook_metric':metric,'workbook_component':metric,'rows':[row],
        'missing':False,'selection_confirmed':True, 'sheet_name':'Record'}, source_id='s', source_sha256='123',
        matrix_id='matrix',target=STEP,profile=dict(anchor='E9',sheet_name='Record'), result_id=uuid4().hex,
        outcome=outcome,acceptance_reason='Confirmed requirement')


def base(path):
    doc = Document()
    doc.add_paragraph('Group 1 Test Results')
    table = doc.add_table(rows=0,cols=4)
    for values in [['Step','Test Item','Result','Comment'],['3','IR & DWV','','']]:
        for cell, val in zip(table.add_row().cells,values):
            cell.text = val
    doc.save(path)


def batch(writer, source, output, values):
    args = dict(fact_replacements=[], results=[dict(result=v,target=None) for v in values],photos=[])
    plan = writer.preview(source, **args)
    assert plan['ready'], plan['conflicts']
    writer.update(source,output,plan,**args)


def test_shared_cell_appendix_replacement_and_word_reimport(tmp_path):
    first, second = reading('ir','500'), reading('dwv','2','fail')
    corrected = reading('ir','600')
    paths = [tmp_path/f'{n}.docx' for n in range(4)]
    base(paths[0])
    writer=ReportBatchDocument()
    batch(writer,paths[0],paths[1],[first])
    assert Document(paths[1]).tables[0].rows[1].cells[3].text == 'Pending'
    batch(writer,paths[1],paths[2],[second])
    assert Document(paths[2]).tables[0].rows[1].cells[3].text == 'Fail'
    batch(writer,paths[2],paths[3],[corrected])
    actual=Document(paths[3]).tables[0].rows[1].cells[2].text.splitlines()
    assert actual == [summary(corrected),summary(second)]
    assert ReportResultsDocument().inspect_electrical(paths[3],[first]) == []
    assert [r['matches'] for r in ReportResultsDocument().inspect_electrical(paths[3],[corrected,second])] == [True,True]
    with ZipFile(paths[3]) as package:
        root=etree.fromstring(package.read('word/document.xml'))
        tags=root.xpath('//w:sdtPr/w:tag/@w:val',namespaces=NS)
    assert set(tags) == {'connlab-report-result:'+r['result_id'] for r in (corrected,second)}
    doc=Document(paths[3])
    doc.tables[0].rows[1].cells[2].paragraphs[0].text='Insulation resistance 2 Ω'
    changed=tmp_path/'changed.docx'
    doc.save(changed)
    assert [r['matches'] for r in ReportResultsDocument().inspect_electrical(changed,[corrected,second])] == [False,True]


def test_batch_coexists_but_rejects_competing_quantity(tmp_path):
    first, second, alternative = reading('ir','500'),reading('dwv','1'),reading('ir','10')
    source = tmp_path/'base.docx'
    base(source)
    writer=ReportBatchDocument()
    batch(writer,source,tmp_path/'out.docx',[first,second])
    plan=writer.preview(source, fact_replacements=[], results=[dict(result=v,target=None) for v in (first,alternative)],photos=[])
    assert not plan['ready'] and any(i['code']=='target_overlap' for i in plan['conflicts'])


def test_coverage_requires_each_component_and_preserves_acceptance():
    ir,dwv=reading('ir','500'),reading('dwv','1')
    state=ReportAuthoringState(project_id='project',results=(ir,dwv))
    context=dict(matrix_id='matrix',steps=[STEP])
    def coverage(records,ids):
        return report_coverage(replace(state,results=records),context,applied_result_ids=ids,result_errors={})
    ids=[ir['result_id'],dwv['result_id']]
    assert not coverage((ir,),ids[:1])['complete']
    assert not coverage((ir,dwv),ids[:1])['complete']
    assert coverage((ir,dwv),ids)['complete']
    assert not coverage((ir,{**dwv,'outcome':'pending'}),ids)['complete']
    assert not coverage((ir,{**dwv,'data':{**dwv['data'],'missing':True}}),ids)['complete']
    state=replace(state,outputs=({'operation':'batch_assembly','evidence':{'result_ids':ids}},))
    assert ReportAuthoringService.active_result_ids(state)==ids

def test_power_and_signal_resistance_share_row_with_distinct_appendices(tmp_path):
    target = {**STEP, 'test_item':'LLCR'}
    source = tmp_path/'llcr.docx'
    base(source)
    doc = Document(source)
    doc.tables[0].rows[1].cells[1].text = 'LLCR'
    doc.save(source)
    readings = []
    for key, value in [('llcr:power','0.52'),('llcr:signal','2.4')]:
        row = dict(sample_id='SN1',pair='1-2',stage='Final',quantity='absolute',value=value,baseline_mohm=None,
                   raw_value=value,source_unit='mΩ',source_cells={'value':'B9'},circuit=key.split(':')[1])
        readings.append({**reading('ir','500'), 'target':target, 'kind':'resistance_stages',
            'profile':{'anchor':'B9','sheet_name':'LLCR','required_components':['llcr:power','llcr:signal']},
            'data':{'workbook_metric':'llcr','workbook_component':key,'rows':[row],'sheet_name':'LLCR'}})
    writer = ReportBatchDocument()
    output = tmp_path/'combined.docx'
    batch(writer,source,output,readings)
    cell = Document(output).tables[0].rows[1].cells[2]
    assert 'Power' in cell.paragraphs[0].text and 'Signal' in cell.paragraphs[1].text
    assert all(r['matches'] for r in ReportResultsDocument().inspect_electrical(output, readings))
    word = Document(output)
    assert sum('Power pins' in p.text for p in word.paragraphs) == 1
    assert sum('Signal pins' in p.text for p in word.paragraphs) == 1

def test_electrical_verdict_change_keeps_both_readings_and_free_notes(tmp_path):
    from types import SimpleNamespace
    from backend.application.report_authoring.word_verdicts import reconcile
    ir, dwv = reading('ir','500'), reading('dwv','1')
    source, output, returned = (tmp_path/f'{name}.docx' for name in ('source','working','returned'))
    base(source)
    document = Document(source)
    original = document.tables[0].rows[1]
    original.cells[2].text = 'Operator exception recorded on sample 3.'
    original.cells[3].text = 'Hold for customer waiver.'
    document.save(source)
    batch(ReportBatchDocument(), source, output, [ir,dwv])
    document = Document(output)
    row = document.tables[0].rows[1]
    assert row.cells[2].paragraphs[0].text == 'Operator exception recorded on sample 3.'
    assert row.cells[3].text.splitlines() == ['Hold for customer waiver.', 'Pass']
    row.cells[3].paragraphs[1].text = 'Fail'
    document.save(returned)
    adapter = ReportResultsDocument()
    measurements = adapter.inspect_electrical(returned,[ir,dwv])
    assert all(r['matches'] for r in measurements)
    state = ReportAuthoringState(project_id='project',results=(ir,dwv))
    verdict, = reconcile(SimpleNamespace(result_writer=adapter), state, returned, measurements)
    assert (verdict['direction'],verdict['expected'],verdict['actual']) == ('verdict','Pass','Fail')
    ids = [ir['result_id'],dwv['result_id']]
    state = replace(state,outputs=({'operation':'prepare_base','evidence':{'electrical_reconciliation':measurements,
                     'word_verdicts':[verdict]}},))
    coverage = report_coverage(state,dict(matrix_id='matrix',steps=[STEP]),applied_result_ids=ids,result_errors={})
    assert not coverage['complete'] and coverage['rows'][0]['word_differences'] == [verdict]


@pytest.mark.parametrize("prior_result", [
    "No evidence of arc-over, insulation breakdown ,Leakage current≤7nA",
    "No evidence of arc-over or insulation breakdown; Leakage current≤7nA",
    "No evidence of arc-over or insulation breakdown.\nLeakage current≤7nA",
])
def test_dwv_preview_and_word_update_preserve_original_observations(tmp_path, prior_result):
    source, output, revised = (tmp_path / name for name in ("base.docx", "working.docx", "revised.docx"))
    base(source)
    report = Document(source)
    cell = report.tables[0].cell(1, 2)
    first, separator, rest = prior_result.partition('\n')
    cell.text = first
    if separator:
        cell.add_paragraph(rest)
    report.save(source)
    result = reading('dwv', '3.4')
    args = dict(fact_replacements=[], results=[dict(result=result, target=None)], photos=[])
    writer = ReportBatchDocument()
    plan = writer.preview(source, **args)
    assert plan['ready'], plan['conflicts']
    entry, = plan['results']
    observation = prior_result.partition('Leakage')[0]
    assert observation.strip() in entry['new_result']
    assert 'Maximum leakage 3.4 µA' in entry['new_result']
    assert '7nA' not in entry['new_result']

    writer.update(source, output, plan, **args)
    second = reading('dwv', '2.1')
    batch(writer, output, revised, [second])
    for path, value, imported in [(output, '3.4', result), (revised, '2.1', second)]:
        text = Document(path).tables[0].cell(1, 2).text
        assert text.count(observation.strip()) == 1
        assert f'Maximum leakage {value} µA' in text
        assert '7nA' not in text
        assert ReportResultsDocument().inspect_electrical(path, [imported])[0]['matches']
    assert Document(source).tables[0].cell(1, 2).text == prior_result


@pytest.mark.parametrize(("metric", "outcome", "missing", "reason"), [
    ('dwv', 'pending', False, 'engineering acceptance is pending'),
    ('dwv', 'pass', True, 'observations are incomplete'),
    ('ir', 'pending', False, 'engineering acceptance is pending'),
])
def test_blocked_electrical_result_cannot_write_word(tmp_path, metric, outcome, missing, reason):
    source, output = tmp_path / 'base.docx', tmp_path / 'blocked.docx'
    base(source)
    original = source.read_bytes()
    result = reading(metric, '2', outcome)
    if missing:
        result['data']['rows'][0]['breakdown'] = 'not_recorded'
    args = dict(fact_replacements=[], results=[dict(result=result, target=None)], photos=[])
    writer = ReportBatchDocument()
    plan = writer.preview(source, **args)
    assert not plan['ready']
    assert any(reason in item['message'] and item['result_id'] == result['result_id'] for item in plan['conflicts'])
    with pytest.raises(ValueError):
        writer.update(source, output, plan, **args)
    with pytest.raises(ValueError, match=reason):
        ReportResultsDocument().update(source, output, result, result_table=0, result_row=1,
                                       appendix_table=None, appendix_title='Appendix A')
    assert not output.exists()
    assert source.read_bytes() == original



def test_manual_dwv_result_keeps_existing_word_observation(tmp_path):
    source, output = tmp_path / 'base.docx', tmp_path / 'manual.docx'
    base(source)
    report = Document(source)
    observation = 'No arc-over, no insulation breakdown'
    report.tables[0].cell(1, 2).text = observation + '; Leakage current 7 nA'
    report.save(source)
    result = reading('dwv', '3.4')
    del result['data']['workbook_component']
    del result['data']['workbook_metric']
    args = dict(fact_replacements=[], results=[dict(result=result, target=None)], photos=[])
    writer = ReportBatchDocument()
    plan = writer.preview(source, **args)
    assert plan['ready'], plan['conflicts']
    assert observation in plan['results'][0]['new_result']
    writer.update(source, output, plan, **args)
    assert Document(output).tables[0].cell(1, 2).text == plan['results'][0]['new_result']
