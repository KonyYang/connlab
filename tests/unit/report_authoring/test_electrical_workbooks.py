"""Regression cases for whole-record recognition, individual decisions, and Word aliases."""
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook

from backend.application.report_authoring.electrical_workbooks import confirm, preview, target_options
from backend.application.report_authoring.service import ReportAuthoringService
from backend.domain.electrical_workbook_blocks import electrical_blocks, electrical_reading
from backend.domain.electrical_workbook_summary import result_text
from backend.domain.report_authoring import ReportAuthoringConflict, ReportAuthoringState
from backend.domain.resistance_evidence import extract_measurements
from backend.domain.resistance_workbook_blocks import cr_blocks, llcr_blocks
from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets, inspect_upload
from backend.infrastructure.office.report_authoring.electrical_workbook import workbook_tables
from backend.infrastructure.office.report_authoring.results_document import _parts, prepare_result_update, apply_prepared_result


def book_bytes(book):
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def ir_sheet():
    book = Workbook()
    sheet = book.active
    sheet.title = 'Group 1'
    for j,group,stage in ((2,1,'Initial'), (8,2,'after reseating')):
        sheet.cell(1,j,f'Item/Process: Group {group} IR&DWV-{stage}')
        sheet.cell(2,j,'1. IR testing/ 1# 500VDC 2min. mated')
        sheet.cell(2,j+2,'2. DWV testing/ 1# 1500VAC 1min. Mated')
        sheet.cell(4,j,'UNITS')
        sheet.cell(4,j+1,'GΩ')
        sheet.cell(4,j+2,'nA')
        sheet.cell(5,j,'SAMPLE ID')
        sheet.cell(5,j+1,'1#')
        sheet.cell(5,j+2,'1#')
        sheet.cell(6,j,'Odd&Even')
        sheet.cell(6,j+1,'>290')
        sheet.cell(6,j+2,4.1 if group==1 else 18.3)
        sheet.cell(7,j,'Min')
    return book


def step(i,name='Insulation resistance',group='1'):
    return {'group_id':f'g{group}','row_id':f'r{i}','group_label':group,'step_token':str(i),'test_item':name}


class Repo:
    def __init__(self):
        self.state = ReportAuthoringState('p')

    def get(self,p):
        return self.state

    def save(self, state, revision):
        assert revision == self.state.revision
        self.state = replace(state, revision=revision+1)
        return self.state


@pytest.mark.parametrize(('stage', 'expected'), [
    ('Step 10', '10'), ('Step 10(a)', '10(a)'), ('STEP 10(B)', '10(b)'),
    ('Step 10a', '10a'), ('Step 10(c)', None), ('Step 10(a) / Step 10(b)', None),
    ('Step 10(a', None), ('Steps 10 and 11', None), ('Step 10(a) / (b)', None),
    ('Step #10(b)', '10(b)'), ('Step 10.1', None),
    ('Step 10 \uff08a\uff09', '10(a)'), ('Step 10\uff08b\uff09', '10(b)'),
    ('Step 10 [a]', None), ('Step 10 a', None), ('Step 10 \uff08a', None),
    ('Step 10 [b', None), ('Step 10 \uff08a\uff09 / \uff08b\uff09', None),
    ('Step 10 after conditioning', '10'), ('Step 10: a final reading', '10'),
    ('Step 10 a second reading', '10'), ('Step No.: 10(a)', '10(a)'), ('Step. 10(b)', '10(b)'),
])
def test_workbook_preview_matches_the_complete_step(tmp_path, stage, expected):
    steps = [step(token) for token in ('10', '10a', '10(a)', '10(b)')]
    workbook = ir_sheet()
    workbook.active['B1'] = 'Item/Process: Group 1 IR - ' + stage
    service = ReportAuthoringService(repository=Repo(), assets=ReportAuthoringAssets(tmp_path),
        inspect_upload=inspect_upload, project_context=lambda _: {'steps': steps, 'dl_number': 'DL-2026-07-013', 'matrix_id': 'M'})
    state = service.add_source('p', role='evidence', file_name='IR.xlsx', content=book_bytes(workbook), expected_revision=0)
    plan = preview(service, 'p', {'source_id': state.sources[0].source_id, 'expected_revision': state.revision}, workbook_tables)
    block = next(b for b in plan['blocks'] if b['metric'] == 'ir' and b['anchor'] == 'B1')
    assert (block['target'] and block['target']['step_token']) == expected
    if expected is None:
        assert block['reason']


def test_step_match_keeps_the_matrix_identity_and_rejects_equivalent_duplicates():
    source = {'metric': 'ir', 'group': '1', 'stage': 'Step 10(b)'}
    parent, narrow, wide = (step(token) for token in ('10', '10(b)', '10\uff08b\uff09'))
    assert target_options(source, [parent, wide])[1] == wide
    assert target_options(source, [parent, narrow, wide])[1] is None
    assert target_options(source, [parent])[1] is None


@pytest.mark.parametrize('stage', ['Initial — Step No.: 10(a)', 'Final, Step. 10(b)', 'Initial Step / 10(a)'])
@pytest.mark.parametrize('tokens', [('10',), ('10', '20')])
def test_explicit_substep_never_uses_singleton_or_stage_fallback(stage, tokens):
    source = {'metric': 'ir', 'group': '1', 'stage': stage}
    _, target, reason = target_options(source, [step(t) for t in tokens])
    assert target is None and reason


def test_preview_confirm_conflict_block_alone_and_retry(tmp_path):
    steps = [step(3), step(9), step(4,'DWV'), step(10,'DWV')]
    service = ReportAuthoringService(repository=Repo(),assets=ReportAuthoringAssets(tmp_path),
        inspect_upload=inspect_upload,project_context=lambda p:{'steps':steps,'dl_number':'DL-2026-07-115','matrix_id':'M'})
    state = service.add_source('p',role='evidence',file_name='readings.xlsx',content=book_bytes(ir_sheet()),expected_revision=0)
    base = {'source_id':state.sources[0].source_id, 'expected_revision':state.revision}
    p = preview(service,'p',base,workbook_tables)
    first,dwv,conflict,_ = p['blocks']
    assert first['target']==steps[0] and first['summary']=='Insulation resistance > 290 GΩ'
    assert dwv['summary']=='Maximum leakage 4.1 nA' and dwv['missing']
    assert conflict['target'] is None and 'disagree' in conflict['reason']
    assert first['records'][0]['source_cells']['value']=='C6' and first['records'][0]['duration_s']=='120'
    choice = {'block_id':conflict['block_id'],**steps[1], 'outcome':'pass','acceptance_reason':'Above project IR minimum.',
              'mapping_reason':''}
    req = {**base,'confirmed_by':'Engineer','blocks':[choice],'preview_sha256':p['preview_sha256']}
    with pytest.raises(ValueError,match='assignment'):
        confirm(service,'p',req,workbook_tables)
    choice['mapping_reason']='Checked the reseating record and sample log.'
    state = confirm(service,'p',req,workbook_tables)
    assert len(state.results)==1 and state.results[0]['target']==steps[1]
    assert service.coverage('p')['rows'][1]['status']=='ready'
    with pytest.raises(ReportAuthoringConflict):
        confirm(service,'p',req,workbook_tables)
    req['expected_revision']=state.revision
    req['preview_sha256']=preview(service,'p',req,workbook_tables)['preview_sha256']
    assert confirm(service,'p',req,workbook_tables)==state


@pytest.mark.parametrize(
    ('condition', 'metric', 'unit', 'reading', 'voltage', 'seconds'),
    [
        ('IR: 500VDC 2 minutes', 'ir', 'GΩ', '>290', '500', '120'),
        ('DWV testing/ 4000VAC 1min. Mated', 'dwv', 'nA', 51.59, '4000', '60'),
    ],
)
def test_block_conditions_are_traced_to_the_source_cell(
    condition, metric, unit, reading, voltage, seconds, tmp_path,
):
    book = Workbook()
    sheet = book.active
    sheet.title = 'Group 2'
    for cell, value in {
        'B10': 'Item/Process: IR DWV testing',
        'B16': condition,
        'B21': 'UNITS',
        'C21': unit,
        'D21': unit,
        'B22': 'SAMPLE ID',
        'C22': 'Group 2-#4',
        'D22': 'Group 2-#5',
        'B23': 'P1&PE',
        'C23': reading,
        'D23': reading,
        'B24': 'Min',
    }.items():
        sheet[cell] = value
    target = step(2, metric.upper(), group='2')
    service = ReportAuthoringService(
        repository=Repo(), assets=ReportAuthoringAssets(tmp_path), inspect_upload=inspect_upload,
        project_context=lambda _: {'steps': [target], 'dl_number': 'DL-2026-07-001', 'matrix_id': 'M'},
    )
    state = service.add_source(
        'p', role='evidence', file_name='readings.xlsx', content=book_bytes(book), expected_revision=0,
    )
    request = {'source_id': state.sources[0].source_id, 'expected_revision': state.revision}
    result = preview(service, 'p', request, workbook_tables)
    block, = result['blocks']
    assert block['target'] == target
    assert not block['other_gaps']
    for record, source in zip(block['records'], ('C23', 'D23'), strict=True):
        assert record['voltage_v'] == voltage and record['duration_s'] == seconds
        assert record['raw_condition'] == condition
        assert record['condition_locator'] == 'Group 2!B16'
        assert record['source_cells']['condition'] == 'B16' and record['source_cells']['value'] == source
    decision = {**target, 'block_id': block['block_id'], 'outcome': 'pass', 'mapping_reason': '',
                'acceptance_reason': 'Checked against the applicable test requirement.'}
    confirm_request = {**request, 'preview_sha256': result['preview_sha256'],
                       'confirmed_by': 'Engineer', 'blocks': [decision]}
    if metric == 'dwv':
        assert block['missing']
        with pytest.raises(ValueError, match='complete observations'):
            confirm(service, 'p', confirm_request, workbook_tables)
    else:
        confirmed = confirm(service, 'p', confirm_request, workbook_tables)
        assert confirmed.results[0]['data']['rows'][0]['condition_locator'] == 'Group 2!B16'


def test_shared_condition_preserves_unresolved_multiple_voltages():
    book = ir_sheet()
    sheet = book.active
    sheet['D2'] = 'DWV: Power Pin 3800VDC, Signal Pin 1000VDC, 1minute'
    _, dwv, *_ = electrical_blocks(workbook_tables(book_bytes(book), 'readings.xlsx')[0])
    row, = dwv['records']
    assert row['voltage_v'] is None and row['missing']
    assert row['raw_condition'] == sheet['D2'].value
    assert row['condition_locator'] == 'Group 1!D2'


@pytest.mark.parametrize('neighbor', [False, True])
def test_project_identity_belongs_to_its_own_workbook_block(tmp_path, neighbor):
    book = Workbook()
    sheet = book.active
    sheet.title = 'Group E'
    for cell, value in {
        'B10': 'Item/Process: Group E DWV',
        'I10': 'Request  No.:  DL-2026-07-002',
        'B14': 'DWV testing/ 4000VAC 1min. Mated',
        'B20': 'UNITS',
        'C20': 'nA',
        'B21': 'SAMPLE ID',
        'C21': '1#',
        'B22': 'P1&PE',
        'C22': 51.24,
        'B23': 'Min',
    }.items():
        sheet[cell] = value
    if neighbor:
        sheet['E10'] = 'Item/Process: Group F DWV'
    target = step(6, 'DWV', group='E')
    service = ReportAuthoringService(
        repository=Repo(), assets=ReportAuthoringAssets(tmp_path), inspect_upload=inspect_upload,
        project_context=lambda _: {'steps': [target], 'dl_number': 'DL-2026-07-001', 'matrix_id': 'M'},
    )
    state = service.add_source(
        'p', role='evidence', file_name='DL-2026-07-001 readings.xlsx',
        content=book_bytes(book), expected_revision=0,
    )
    request = {'source_id': state.sources[0].source_id, 'expected_revision': state.revision}
    result = preview(service, 'p', request, workbook_tables)
    block, = result['blocks']
    conflict = any('another project (DL-2026-07-002)' in issue for issue in block['issues'])
    assert conflict is not neighbor
    if neighbor:
        assert block['target'] == target
        return
    decision = {**target, 'block_id': block['block_id'], 'outcome': 'pending',
                'mapping_reason': '', 'acceptance_reason': ''}
    with pytest.raises(ValueError, match='resolve source errors'):
        confirm(service, 'p', {**request, 'preview_sha256': result['preview_sha256'],
                              'confirmed_by': 'Engineer', 'blocks': [decision]}, workbook_tables)


def test_same_voltage_with_conflicting_waveform_stays_unresolved():
    book = ir_sheet()
    sheet = book.active
    sheet['D2'] = 'DWV testing/ 4000VAC 1min. Mated'
    sheet['D3'] = 'DWV testing/ 4000VDC 1min. Mated'
    _, dwv, *_ = electrical_blocks(workbook_tables(book_bytes(book), 'readings.xlsx')[0])
    reading, = dwv['records']
    assert reading['voltage_v'] is None
    assert any('D2 and D3' in issue for issue in dwv['issues'])


def test_specific_condition_is_used_only_for_its_named_sample():
    book = ir_sheet()
    sheet = book.active
    sheet['B1'] = 'Item/Process: Group 1 IR-Initial'
    sheet['B2'] = 'IR: 500VDC 2 minutes'
    sheet['B3'] = 'Per sample: IR testing/ 1# 250VDC\n1min. mated'
    sheet['D2'] = None
    sheet['D4'] = 'GΩ'
    sheet['D5'] = '2#'
    sheet['D6'] = '>290'
    ir, *_ = electrical_blocks(workbook_tables(book_bytes(book), 'readings.xlsx')[0])
    first, second = ir['records']
    assert (first['voltage_v'], first['duration_s'], first['source_cells']['condition']) == ('250', '60', 'B3')
    assert (second['voltage_v'], second['duration_s'], second['source_cells']['condition']) == ('500', '120', 'B2')


def test_ir_only_matrix_and_mixed_limits():
    sheet = workbook_tables(book_bytes(ir_sheet()),'readings.xlsx')[0]
    ir,dwv,_,_=electrical_blocks(sheet)
    assert target_options(dwv,[step(1)])[0] == []
    assert target_options(ir,[step(1),step(2),step(3)])[1] is None
    a=electrical_reading('ir','>0.29 TΩ','TΩ','500','60')
    b=electrical_reading('ir','<=150','GΩ','500','60')
    assert a['source_unit']=='TΩ' and a['value']=='290000'
    assert 'individual values' in result_text({'workbook_metric':'ir','rows':[a,b]})
    assert electrical_reading('ir',0,'TΩ','500','60')['value']=='0'


def test_single_group_aliases_are_confined_to_section_six():
    doc=Document()
    doc.add_paragraph('6. Test Results')
    def add_table():
        t=doc.add_table(rows=2,cols=4)
        for cell,v in zip(t.rows[0].cells,['Step','Test item','Recorded result','Verdict']): cell.text=v
        for cell,v in zip(t.rows[1].cells,['3','IR','old result','old verdict']): cell.text=v
        return t
    first=add_table()
    doc.add_paragraph('7. References')
    second=add_table()
    record={**electrical_reading('ir','>290','GΩ','500','120'), 'stage':'Initial','sample_id':'1#','pair':'A-B',
            'source_cells':{'value':'C22'},'condition_locator':'Group 1!B14'}
    result={'kind':'electrical','result_id':'abcdef12'*4,'target':step(3),'profile':{'single_group_label':'1'},'outcome':'pass',
        'data':{'workbook_metric':'ir','rows':[record]},'acceptance_reason':'Project minimum IR.'}
    root=doc._element
    # The Office adapter parses plain lxml elements, as in the actual package writer.
    from lxml import etree
    root=etree.fromstring(etree.tostring(root))
    assert _parts(root,{**result,'profile':{}})[1]==[]
    _,rows,_=_parts(root,result)
    assert [(r['table_index'],r['row_index']) for r in rows]==[(0,1)]
    prepared=prepare_result_update(root,result,result_table=0,result_row=1,appendix_table=None,appendix_title='Appendix A')
    apply_prepared_result(root,prepared)
    from backend.infrastructure.office.report_authoring.word_copy import NS,text
    tables=root.findall('w:body/w:tbl',NS)
    assert 'Insulation resistance > 290 GΩ' in text(tables[0]) and 'Pass' in text(tables[0])
    assert 'old result' in text(tables[1])


def test_workbook_targets_use_the_same_low_level_family_as_the_results_worksheet():
    from backend.application.report_authoring.electrical_workbooks import target_options

    low = step(2, 'Contact Resistance (Low Level)')
    contact = step(3, 'Contact Resistance')
    item = {'metric': 'llcr', 'stage': 'Initial', 'group': '1', 'sheet_group': ''}
    assert target_options(item, [low, contact])[:2] == ([low], low)
    assert target_options({**item, 'metric': 'cr'}, [low, contact])[:2] == ([contact], contact)
    # A structured choice takes precedence over wording, multiple steps still require mapping.
    explicit = {**low, 'metrics': ['cr']}
    assert not target_options(item, [explicit])[0]
    assert not target_options(item, [low, step(4, 'LLCR'), step(6, 'LLCR')])[1]


def test_llcr_delta_has_same_point_and_missing_baseline():
    book=Workbook()
    s=book.active
    s.title='P'
    for cell,value in {'A1':'unit:mΩ','B1':'Resistance','A9':'unit:mΩ','C9':'S/N','D9':'1#',
            'B2':1,'B3':1,'B4':1,'A10':'Group A','B10':'Initial LLCR','C10':'P1','D10':3,
            'C11':'P2','D11':5,'B12':'Final LLCR','C12':'P2','D12':6,'C13':'P3','D13':7}.items():
        s[cell]=value
    t=book.create_sheet('Summary')
    t['A1']='Test Step';t['A3']='Group A';t['B3']='Initial LLCR';t['B4']='Final ΔR'
    raw, summary = workbook_tables(book_bytes(book),'llcr.xlsx')
    initial,delta=llcr_blocks(raw,summary)
    assert [r['value'] for r in initial['records']]==['2','4']
    row,missing=delta['records']
    assert row['value']=='1' and row['baseline_mohm']=='4' and row['source_cells']['baseline']=='D11'
    assert missing['missing'] and missing['value'] is None


@pytest.mark.skipif(not os.environ.get('CONNLAB_ELECTRICAL_REFERENCE_ROOT'), reason='Optional read-only local qualification workbooks')
def test_real_qualification_workbooks():
    root=Path(os.environ['CONNLAB_ELECTRICAL_REFERENCE_ROOT'])
    def workbook(dl,pattern):
        file=next(f for f in (root/('DL-2026-'+dl)).rglob(pattern) if f.parent.name=='Test results' and not f.name.startswith('~$'))
        return workbook_tables(file.read_bytes(),file.name)
    groups=workbook('07-115','*IR&DWV Results.xlsx')
    initial,dwv,_,ambiguous=electrical_blocks(groups[0])
    assert all(r['raw_value']=='>290' for r in initial['records'])
    assert max(float(r['raw_value']) for r in dwv['records'])==4.1
    assert max(float(r['raw_value']) for r in ambiguous['records'])==18.3
    assert target_options(ambiguous,[step(10,'DWV')])[1] is None
    summary,raw=workbook('07-115','*LLCR Summary.xlsx')
    blocks=llcr_blocks(raw,summary)
    assert len(blocks)==9 and all(len(b['records'])==70 and not b['issues'] for b in blocks)
    assert max(float(r['value']) for r in blocks[0]['records'])==0.312
    assert max(float(r['value']) for r in blocks[1]['records'])==0.007
    cr=next(b for s in workbook('07-013','*T-Rise and CR Summary.xlsx') for b in cr_blocks(s))
    assert cr['group']=='8' and len(cr['records'])==15
    assert cr['records'][0]['value'].startswith('0.1507142857142857')
    assert cr['records'][0]['source_cells']['current']=='E8' and cr['records'][-1]['source_cells']['current']=='H8'
    assert all(r['source_unit']=='mV' for r in cr['records'])
    wording=result_text({'workbook_metric':'cr','rows':cr['records']})
    assert 'Power pin: Maximum contact resistance 0.17143 mΩ' in wording
    assert 'Signal pin: Maximum contact resistance 19.66 mΩ' in wording
    cr115=next(b for s in workbook('07-115','*T-Rise Summary and CR.xlsx') for b in cr_blocks(s))
    assert not cr115['issues'] and cr115['records'][0]['source_cells']['current']=='D2'
    assert cr115['records'][0]['value'].startswith('0.1702272727')
    cr031=next(b for s in workbook('09-031','*T-Rise Summary and CR.xlsx') for b in cr_blocks(s))
    assert not cr031['issues'] and len(cr031['records'])==3
    assert cr031['records'][0]['value'].startswith('0.0839555555')
    assert all(r['missing'] and not r['sample_id'] for r in cr031['records'])
    ir013 = workbook('07-013', '*PBU CTB Connectors IR&DWV Results.xlsx')
    ir_blocks = [block for sheet in ir013 for block in electrical_blocks(sheet)]
    measured = [block for block in ir_blocks if block['metric'] == 'ir']
    assert len(ir_blocks) == 8 and len(measured) == 3
    assert all(len(block['records']) == 12 for block in measured)
    assert {block['records'][0]['condition_locator'] for block in measured} == {
        'Group 2!B16', 'Group 2!N16', 'Group 2!Z16',
    }
    assert all(record['voltage_v'] == '500' and record['duration_s'] == '120' and not record['missing']
               for block in measured for record in block['records'])
    ir031 = workbook('09-031', '*450 with Cable IR&DWV.xlsx')
    group_e, = electrical_blocks(next(sheet for sheet in ir031 if sheet.sheet_name == 'Group E'))
    assert group_e['project_labels'] == ['Request  No.:  DL-2026-09-021']
    assert [(record['voltage_v'], record['duration_s']) for record in group_e['records']] == [('4000', '60')] * 3


@pytest.mark.skipif(not os.environ.get('CONNLAB_ELECTRICAL_REFERENCE_ROOT'),
                    reason='Optional read-only local qualification workbooks')
def test_real_07_013_compound_delta_note_is_order_independent_on_an_in_memory_copy():
    root = Path(os.environ['CONNLAB_ELECTRICAL_REFERENCE_ROOT']) / 'project' / 'DL-2026-07-013'
    path = next(f for f in root.rglob('*LLCR Record.xlsx') if not f.name.startswith('~$'))
    original = path.read_bytes()
    digest = sha256(original).hexdigest()
    expected = ['Initial LLCR', 'After Thermal Shock', 'After Cyclic Temperature & Humidity', 'Final LLCR']

    def parse(note=None):
        wb = load_workbook(BytesIO(original), data_only=True)
        if note is not None:
            wb['HP']['B106'] = note
        payload = BytesIO()
        wb.save(payload)
        blocks = extract_measurements(workbook_tables(payload.getvalue(), 'DL-2026-07-013 LLCR Record.xlsx'))['blocks']
        return sorted((b for b in blocks if b['group'] == '2'), key=lambda b: expected.index(b['stage']))

    baseline = parse()
    assert [b['stage'] for b in baseline] == expected
    for note in (
        'Group 2 Final ∆R passed, ∆R After Thermal Shock failed',
        'Group 2 ∆R After Thermal Shock failed, Final ∆R passed',
    ):
        rows = parse(note)
        assert [b['stage'] for b in rows if any('HP!B106' in issue for issue in b['issues'])] == [expected[1]]
        thermal = rows[1]
        assert thermal['categories'] == ['Power', 'Signal'] and thermal['facts']['HP!B106'] == note
        for row, old in zip(rows, baseline, strict=True):
            if row['stage'] != expected[1]:
                assert row == old
    assert sha256(path.read_bytes()).hexdigest() == digest


@pytest.mark.skipif(not os.environ.get('CONNLAB_IR_ONLY_REFERENCE_ROOT'), reason='Optional read-only local single-group project')
def test_real_ir_only_report_preserves_temperature_and_refuses_older_wrong_step(tmp_path):
    from shutil import copyfile
    from zipfile import ZipFile
    from lxml import etree
    from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway
    from backend.infrastructure.office.report_authoring.results_document import ReportResultsDocument
    from backend.infrastructure.office.report_authoring.word_copy import NS, text
    base=Path(os.environ['CONNLAB_IR_ONLY_REFERENCE_ROOT'])
    sheet_file=next(p for p in base.rglob('*IR Record.xlsx') if p.parent.name=='Test results')
    table,=workbook_tables(sheet_file.read_bytes(),sheet_file.name)
    entries=electrical_blocks(table)
    assert len(entries)==2 and all(b['metric']=='ir' and len(b['records'])==10 for b in entries)
    assert entries[0]['records'][0]['source_cells']['value']=='C27'
    target=step(2)
    result={'kind':'electrical','result_id':'1234abcd'*4,'target':target,'profile':{'single_group_label':'1'},
        'outcome':'pass','data':{'workbook_metric':'ir','rows':entries[0]['records']},'acceptance_reason':'IR minimum 5 GΩ.'}
    expected='Insulation resistance > 0.6 TΩ'
    assert result_text(result['data'])==expected and result['data']['rows'][0]['value']=='600000'
    current=next(p for p in base.rglob('*Rev_A.docx') if p.parent.name!='Report')
    report=tmp_path/'current.docx'
    copyfile(current,report)
    writer=ReportResultsDocument()
    row,=writer.inspect(report,result)['result_rows']
    assert row['test_item']=='Insulation Resistance'
    output=tmp_path/'edited.docx'
    writer.update(report,output,result,result_table=row['table_index'],result_row=row['row_index'],
        appendix_table=None,appendix_title='Appendix X')
    def rows(path):
        with ProtectedWordPackageGateway().readable_copy(path) as readable, ZipFile(readable) as package:
            root=etree.fromstring(package.read('word/document.xml'))
            tbl=root.findall('w:body/w:tbl',NS)[row['table_index']]
            return [[text(c) for c in r.findall('w:tc',NS)] for r in tbl.findall('w:tr',NS)]
    before,after=rows(report),rows(output)
    assert after[2][4]==expected
    assert after[3:]==before[3:] and after[:2]==before[:2]
    old=next(base.rglob('*20261123-110424.docx'))
    copyfile(old,tmp_path/'older.docx')
    assert writer.inspect(tmp_path/'older.docx',result)['result_rows']==[]



def test_voltage_current_grid_skips_spacers_but_reports_unlabelled_data_and_zero_current():
    from decimal import Decimal
    book=Workbook()
    s=book.active
    s.title='Contact Resistance'
    for key,value in {'C2':'Current(Unit: A):','D2':2,'C4':'Group 2(Unit: V)','C5':'Position',
                      'D5':'1#','C6':'P1','D6':0.002,'C8':'P2','D8':0.001,'C10':'Contact Resistance'}.items():
        s[key]=value
    def detect():
        return cr_blocks(workbook_tables(book_bytes(book),'cr.xlsx')[0])[0]
    b=detect()
    assert [Decimal(r['value']) for r in b['records']]==[Decimal('1'),Decimal('0.5')]
    assert all(r['source_unit']=='V' for r in b['records'])
    assert result_text({'workbook_metric':'cr','rows':b['records'],'report_statistic':'mean'})=='Mean contact resistance 0.75 mΩ'
    s['D7']=0.004
    s['E6']=0.03
    broken=detect()
    assert len(broken['records'])==2 and any('C7' in i for i in broken['issues']) and any('E5' in i for i in broken['issues'])
    s['D2']=0
    assert any('positive' in i for i in detect()['issues'])


def test_false_label_is_not_breakdown_and_confirmed_failure_is_writable(tmp_path):
    b=ir_sheet()
    s=b.active
    s['B3']='Observation: breakdown'
    s['H3']='No breakdown permitted'
    service=ReportAuthoringService(repository=Repo(),assets=ReportAuthoringAssets(tmp_path),
        inspect_upload=inspect_upload,project_context=lambda p:{'steps':[step(4,'DWV')],'dl_number':'D','matrix_id':'M'})
    state=service.add_source('p',role='evidence',file_name='source.xlsx',content=book_bytes(b),expected_revision=0)
    base={'source_id':state.sources[0].source_id,'expected_revision':1}
    p=preview(service,'p',base,workbook_tables)
    left,right=[b for b in p['blocks'] if b['metric']=='dwv']
    assert left['breakdown_sources']['B3']['observation']=='breakdown' and not right['breakdown_sources']
    choice={'block_id':left['block_id'],**step(4,'DWV'),'mapping_reason':'','breakdown_cell':'B3',
            'acceptance_reason':'Breakdown observed under the project DWV condition.','outcome':'pass'}
    req={**base,'blocks':[choice],'confirmed_by':'Engineer','preview_sha256':p['preview_sha256']}
    with pytest.raises(ValueError,match='breakdown'):
        confirm(service,'p',req,workbook_tables)
    choice['outcome']='fail'
    updated=confirm(service,'p',req,workbook_tables)
    result=updated.results[0]
    assert result['data']['rows'][0]['breakdown']=='breakdown' and not result['data']['missing']
    assert service.coverage('p')['rows'][0]['status']=='ready'
    from lxml import etree
    from backend.infrastructure.office.report_authoring.word_copy import NS,text
    doc=Document()
    doc.add_paragraph('Group 1 Test Results')
    table=doc.add_table(rows=2,cols=4)
    for c,v in zip(table.rows[0].cells,['Step','Test','Result','Comment']): c.text=v
    for c,v in zip(table.rows[1].cells,['4','DWV','old','Pass']): c.text=v
    root=etree.fromstring(etree.tostring(doc._element))
    prepared=prepare_result_update(root,result,result_table=0,result_row=1,appendix_table=None,appendix_title='Appendix B')
    apply_prepared_result(root,prepared)
    row=root.find('w:body/w:tbl',NS).findall('w:tr',NS)[1]
    assert text(row.findall('w:tc',NS)[3])=='Fail'


def test_cross_project_and_changed_source_require_new_evidence(tmp_path):
    service = ReportAuthoringService(repository=Repo(),assets=ReportAuthoringAssets(tmp_path),
        inspect_upload=inspect_upload,project_context=lambda p:{'steps':[step(3)],'dl_number':'DL-2026-07-115','matrix_id':'M'})
    wb=ir_sheet()
    wb.active['C1']='Request No.: DL-2026-07-116'
    state=service.add_source('p',role='evidence',file_name='IR.xlsx',content=book_bytes(wb),expected_revision=0)
    original=state.sources[0]
    base={'source_id':original.source_id,'expected_revision':1}
    p=preview(service,'p',base,workbook_tables)
    assert all(any('another project' in issue for issue in b['issues']) for b in p['blocks'][:2])
    assert all(not b['issues'] for b in p['blocks'][2:])
    wb.active['C1']='Request No.: DL-2026-07-115'
    updated=service.add_source('p',role='evidence',file_name='IR.xlsx',content=book_bytes(wb),expected_revision=1)
    with pytest.raises(ReportAuthoringConflict,match='newer version'):
        preview(service,'p',{**base,'expected_revision':2},workbook_tables)
    with pytest.raises(ReportAuthoringConflict):
        confirm(service,'p',{**base,'preview_sha256':p['preview_sha256'],'blocks':[]},workbook_tables)
    assert not updated.results



def test_two_electrical_reviewers_share_one_transactional_result(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from backend.infrastructure.storage.models import ProjectModel
    from backend.infrastructure.storage.models_report_authoring import ReportAuthoringRevisionModel
    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
    engine=create_engine('sqlite:///'+str(tmp_path/'lab.sqlite'),connect_args={'check_same_thread':False,'timeout':8})
    ProjectModel.__table__.create(engine)
    ReportAuthoringRevisionModel.__table__.create(engine)
    barrier=Barrier(2)
    assets=ReportAuthoringAssets(tmp_path/'assets')
    def service(session):
        return ReportAuthoringService(repository=ReportAuthoringRepository(session),assets=assets,inspect_upload=inspect_upload,
            project_context=lambda p:{'steps':[step(3)],'dl_number':'DL-2026-07-115','matrix_id':'M'})
    try:
        with Session(engine) as session:
            svc=service(session)
            state=svc.add_source('p',role='evidence',file_name='IR.xlsx',content=book_bytes(ir_sheet()),expected_revision=0)
            session.commit()
            base={'source_id':state.sources[0].source_id,'expected_revision':1}
            p=preview(svc,'p',base,workbook_tables)
        choice={'block_id':p['blocks'][0]['block_id'],**step(3),'mapping_reason':'','acceptance_reason':'Meets minimum.','outcome':'pass'}
        request={**base,'blocks':[choice],'preview_sha256':p['preview_sha256']}
        def review(person):
            with Session(engine) as session:
                def read(content,name):
                    tables=workbook_tables(content,name)
                    barrier.wait(timeout=10)
                    return tables
                try:
                    confirm(service(session),'p',{**request,'confirmed_by':person},read)
                    session.commit()
                    return 'saved'
                except ReportAuthoringConflict:
                    return 'stale'
        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(review,['Alice','Bob']))==['saved','stale']
        with Session(engine) as session:
            current=service(session).state('p')[0]
            assert current.revision==2 and len(current.results)==1
    finally:
        engine.dispose()

