"""Unified imports cross the real HTTP, report and worksheet persistence seams."""
from io import BytesIO
import json
from uuid import uuid4

import pytest
from openpyxl import Workbook

from backend.api.routes_local_identity import get_profile_service
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixRowModel, ConfirmedMatrixGroupModel, ConfirmedMatrixVersionModel,
)
from backend.application.project_library.automatic_snapshot import AutomaticPortableSnapshotService, AutomaticSnapshotResult
from tests.integration.test_internal_report_generation_api import lab, official_report
from tests.integration.test_worksheet_drafts import edit
from tests.integration.test_worksheet_batch import count
from tests.integration.test_report_inventory_api import material
from tests.integration.test_live_report import ok
from tests.integration.test_results_worksheet import PLAN, _stored

BASE = PLAN + '/import'
MATRIX = 'cmv-1'


def book(value='>0.5', leakage=800, note=''):
    result = BytesIO()
    wb = Workbook()
    for index, (metric, condition, unit, reading) in enumerate([
        ('IR', '500 VDC 120s', 'GΩ', value), ('DWV', '1500 VAC 60s', 'µA', leakage)
    ], 1):
        sheet = wb.active if index == 1 else wb.create_sheet()
        sheet.title = f'Group G{index}'
        sheet.append([f'Item/Process: Group G{index} {metric}-Step {index}'])
        sheet.append(['Remarks: ' + (note if index == 2 else '')])
        sheet.append([f'1. {metric} testing/ 1# {condition}'])
        sheet.append(['UNITS', unit])
        sheet.append(['SAMPLE ID', '1#'])
        sheet.append(['A&B', reading])
        sheet.append(['Min'])
    wb.save(result)
    wb.close()
    return result.getvalue()


@pytest.fixture
def electrical(lab):
    get_profile_service(lab['settings']).save('Engineer')
    with lab['factory']() as db:
        for i, (test, condition, requirement) in enumerate([
            ('Insulation Resistance', '500VDC 120s', '≥500 MΩ'),
            ('Dielectric Withstanding Voltage', '1500 VAC, 60s',
             'No evidence of arc-over, insulation breakdown, or leakage current >1mA')
        ], 1):
            row = db.get(ConfirmedMatrixRowModel, f'cmr-cmv-1-{i}')
            row.test_item, row.condition, row.requirement = test, condition, requirement
            db.get(ConfirmedMatrixGroupModel, f'cmg-cmv-1-{i}').sample_quantity_expression = '1'
        db.commit()
    return lab['client']


def upload(client, *items):
    return ok(client.post(BASE+'/sources', data={'matrix_id':MATRIX, 'request_id':str(uuid4())},
                          files=[('files', item) for item in items]))


def review(client):
    return ok(client.get(BASE, params={'matrix_id': MATRIX}))


def choice(row, **updates):
    return {k:row[k] for k in ('id','target_id','observation','reason','verify_scope')} | updates


def command(view, rows, selected=()):
    return dict(matrix_id=MATRIX, token=view['token'], request_id=str(uuid4()), rows=rows,
                selected=list(selected), leader=view['leader'])


def test_one_source_two_steps_save_reopen_confirm_and_replay_without_report(electrical, lab):
    original = _stored(lab)
    data = book()
    first = upload(electrical, ('IR-DWV.xlsx',data), ('Same.xlsx',data))
    assert len(first['sources']) == 1 and first['leader'] == 'Engineer'
    assert len(first['rows']) == 2
    ir, dwv = sorted(first['rows'], key=lambda x: x['metric'], reverse=True)
    assert ir['target_id'] and dwv['target_id'] and ir['target_id'] != dwv['target_id']
    assert dwv['needs_observation'] and dwv['status'] == 'review'
    assert ok(electrical.get(BASE+'/blocks/'+ir['id'], params={'matrix_id':MATRIX}))['records'][0]['source_cells']['value']=='B6'
    edits = [choice(ir, verify_scope=True),choice(dwv, verify_scope=True, observation='no_breakdown')]
    preview = ok(electrical.post(BASE+'/preview', json=command(first, edits)))
    assert [r['status'] for r in preview['rows']] == ['ready','ready'], preview['rows']
    assert review(electrical)['rows']==first['rows']
    ok(electrical.post(BASE+'/review', json=command(preview, edits)))
    reopened = review(electrical)
    assert all(r['status']=='ready' for r in reopened['rows'])
    sign = command(reopened, edits, [r['id'] for r in edits])
    signed = ok(electrical.post(BASE+'/confirm', json=sign))
    assert signed['saved'] == 2 and not signed['skipped']
    assert ok(electrical.post(BASE+'/confirm', json=sign))['saved'] == 2
    again = upload(electrical, ('IR-DWV.xlsx', data))
    assert len(again['sources']) == 1 and all(r['status']=='confirmed' for r in again['rows'])
    drafts = ok(electrical.get(PLAN+'/drafts',params={'matrix_id':MATRIX}))
    assert len(drafts['measurements'])==len(drafts['rows'])==2
    assert all(r['version']==1 and r['comment']=='Pass' and not r['decision'] for r in drafts['rows'])
    assert all(r['confirmed_by']=='Engineer' for r in drafts['measurements'])
    assert _stored(lab)==original and not lab['writer'].reports


def prepare(client, data=None, name='test.xlsx', observe=True):
    first = upload(client, (name, data or book()))
    edits = [choice(r, verify_scope=True,
                    observation='no_breakdown' if observe and r['metric']=='dwv' else '') for r in first['rows']]
    result = ok(client.post(BASE+'/preview', json=command(first, edits)))
    return result, command(result, edits, [r['id'] for r in result['rows']])


def test_unknown_dwv_does_not_block_ir_and_snapshot_retry_never_resigns(electrical, lab, monkeypatch):
    view, sign = prepare(electrical, observe=False)
    assert [r['status'] for r in view['rows']]==['ready','review']
    attempts = []
    def refresh(*args, **kwargs):
        attempts.append(kwargs['project_locked'])
        return AutomaticSnapshotResult('failed' if len(attempts)==1 else 'updated')
    monkeypatch.setattr(AutomaticPortableSnapshotService, 'refresh', refresh)
    result = ok(electrical.post(BASE+'/confirm',json=sign))
    assert result['saved']==1 and len(result['skipped'])==1 and result['snapshot_failed']
    committed = count(lab)
    assert attempts == [True] and committed[0]==1
    assert ok(electrical.post(PLAN+'/snapshot-retry')) == {'snapshot_failed':False}
    assert ok(electrical.post(BASE+'/confirm',json=sign))['skipped']==result['skipped']
    assert attempts == [True, True] and count(lab)==committed
    assert electrical.post(BASE+'/confirm',json=sign|{'selected':sign['selected'][:1]}).status_code==409


def test_independent_draft_conflict_and_later_manual_edit_revoke_only_affected_signature(electrical, lab):
    _, sign = prepare(electrical)
    ok(electrical.post(PLAN+'/drafts',json=edit(result='My IR text',comment='Pending',observation='')))
    reply = ok(electrical.post(BASE+'/confirm',json=sign))
    assert len(reply['skipped'])==1 and reply['saved']==1 and reply['rows'][1]['status']=='confirmed'
    assert reply['rows'][0]['draft_result']=='My IR text'
    ok(electrical.post(PLAN+'/drafts',json=edit(1, group_id='cmg-cmv-1-2',row_id='cmr-cmv-1-2',
       step_token='2',result='Amended',comment='Fail',observation='')))
    data=ok(electrical.get(PLAN+'/drafts', params={'matrix_id':MATRIX}))
    assert all(r['status']=='review' for r in data['measurements'])
    assert {r['result'] for r in data['rows']}=={'My IR text','Amended'}


def test_replacement_preserves_only_identical_facts_and_fail_is_an_individual_action(electrical, lab):
    _, sign = prepare(electrical)
    old = ok(electrical.post(BASE+'/confirm',json=sign))
    changed = upload(electrical, ('test.xlsx',book(leakage=2000)))
    assert [s['current'] for s in changed['sources']]==[False,True]
    assert changed['rows'][0]['status']=='confirmed' and changed['rows'][0]['confirmed_at']==old['rows'][0]['confirmed_at']
    assert changed['rows'][1]['status']=='review' and not changed['rows'][1]['observation']
    update=choice(changed['rows'][1],verify_scope=True,observation='no_breakdown')
    view=ok(electrical.post(BASE+'/preview',json=command(changed,[update])))
    assert view['rows'][1]['status']=='fail'
    assert electrical.post(BASE+'/confirm',json=command(view,[update],[update['id']])).status_code==422
    update['reason']='Leakage exceeds the limit. Verified original reading.'
    view=ok(electrical.post(BASE+'/preview',json=command(changed,[update])))
    signed=ok(electrical.post(BASE+'/confirm',json=command(view,[update],[update['id']])))
    assert signed['saved']==1 and signed['rows'][1]['suggested']=='fail'
    data=ok(electrical.get(PLAN+'/drafts', params={'matrix_id':MATRIX}))
    assert {(r['version'],r['comment']) for r in data['rows']}=={(1,'Pass'),(2,'Fail')}


def test_protected_word_leader_and_matrix_changes_reject_stale_commands(electrical, lab):
    _, sign = prepare(electrical)
    get_profile_service(lab['settings']).save('Other')
    assert electrical.post(BASE+'/confirm',json=sign).status_code==409
    get_profile_service(lab['settings']).save('Engineer')
    path, _=official_report(lab)
    data=path.read_bytes()
    assert electrical.post(BASE+'/confirm',json=sign).status_code==409
    assert all(r['status']=='review' for r in review(electrical)['rows'])
    assert path.read_bytes()==data and count(lab)[0]==0
    with lab['factory']() as db:
        db.get(ConfirmedMatrixVersionModel,MATRIX).is_active_authority=False
        db.commit()
    assert electrical.post(BASE+'/confirm',json=sign).status_code==409


def test_folder_existing_manual_and_renamed_sources_share_one_parse(electrical,lab,monkeypatch):
    from backend.api import routes_measurement_import as api
    seen=[]
    read=api.measurement_tables
    def count_reads(name, *args):
        seen.append(name)
        return read(name,*args)
    monkeypatch.setattr(api,'measurement_tables',count_reads)
    data=book()
    _, paths=material(lab,[('Test results/current.xlsx',data)])
    scan=ok(electrical.get(BASE+'/inventory'))
    item=next(i for i in scan['items'] if i['name']=='current.xlsx')
    saved=ok(electrical.post(PLAN.removesuffix('/worksheet')+'/sources',
             data={'role':'evidence','expected_revision':0},files={'file':('existing.xlsx',data)}))
    source=saved['sources'][0]['source_id']
    selection=dict(root_token=scan['root_token'],items=[{k:item[k] for k in ('relative_path','file_token')}],
                   source_ids=[source])
    def register():
        return electrical.post(BASE+'/sources',data=dict(matrix_id=MATRIX,request_id=str(uuid4()),
                                                        selection=json.dumps(selection)))
    assert len(ok(register())['sources'])==1
    assert len(upload(electrical,('manual.xlsx', data))['sources'])==1
    assert review(electrical)['sources'][0]['aliases']==['existing.xlsx','manual.xlsx']
    assert seen==['current.xlsx'] and paths[0].read_bytes()==data
    paths[0].write_bytes(book(leakage=256))
    assert register().status_code in (409,422)
    assert len(review(electrical)['sources'])==1


@pytest.mark.parametrize('name',['Copied_DL-2026-09-001.xlsx','资料DL-2026-09-001.xlsx','DL-2026-09-032A1.xlsx'])
def test_cross_project_names_are_not_auto_eligible(electrical,name):
    view,_=prepare(electrical,name=name)
    assert all(r['status']=='review' and not r['can_verify'] for r in view['rows'])


def test_conflicting_readings_cannot_disappear_by_clearing_a_mapping(electrical):
    upload(electrical, ('first.xlsx',book()))
    current=upload(electrical, ('second.xlsx',book(value='0.02')))
    good,_,bad,_=current['rows']
    edits=[choice(good,verify_scope=True),choice(bad,target_id='')]
    reply=ok(electrical.post(BASE+'/preview',json=command(current,edits)))
    assert reply['rows'][0]['status']=='review'
    edits[1].update(excluded=True,reason='Duplicate test outside the authorized scope')
    reply=ok(electrical.post(BASE+'/preview',json=command(current,edits)))
    assert reply['rows'][0]['status']=='ready'


def test_mixed_requirement_never_signs_an_ir_component_alone(electrical,lab):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel,'cmr-cmv-1-1').test_item = 'IR + LLCR'
        db.commit()
    view,_=prepare(electrical)
    assert [r['status'] for r in view['rows']]==['review','ready']


def test_overview_reads_no_evidence_or_word_and_a_removed_block_cannot_leave_a_bare_pass(electrical,lab,monkeypatch):
    from openpyxl import load_workbook
    from backend.application.report_authoring import measurement_review as measurement
    from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets
    data=book()
    _, sign=prepare(electrical,data=data)
    assert ok(electrical.post(BASE+'/confirm',json=sign))['saved']==2
    with monkeypatch.context() as m:
        def unexpected(*args, **kwargs):
            pytest.fail('No original or reading tables on the overview route')
        m.setattr(ReportAuthoringAssets,'read',unexpected)
        m.setattr(measurement,'worksheet_word',unexpected)
        result=ok(electrical.get(PLAN+'/drafts',params={'matrix_id':MATRIX,'overview':True}))
        assert len(result['blocked'])==2 and 'measurements' not in result
    wb=load_workbook(BytesIO(data))
    del wb['Group G2']
    out=BytesIO()
    wb.save(out)
    wb.close()
    upload(electrical, ('test.xlsx',out.getvalue()))
    rows=ok(electrical.get(PLAN+'/drafts',params={'matrix_id':MATRIX}))['measurements']
    assert {(r['step_token'],r['status']) for r in rows}=={('1','confirmed'),('2','review')}


def test_manual_word_protects_text_rejects_opposite_verdict_and_rechecks_the_reason(electrical,lab):
    from docx import Document
    from tests.integration.test_report_authoring_api import docx_bytes
    path,_=official_report(lab)
    plan=ok(electrical.get(PLAN))
    row=plan['groups'][0]['rows'][0]
    def report(comment):
        doc=Document(BytesIO(docx_bytes('DL-2026-05-001')))
        doc.add_paragraph('6. TEST RESULTS')
        doc.add_paragraph('Group G1 Test Results')
        table=doc.add_table(rows=0,cols=6)
        for values in (['Step','Test','Requirement','Step Description','Result','Comment'],
                       ['1',row['test'],row['requirement'],row['description'],'Manual observation',comment]):
            for cell,value in zip(table.add_row().cells,values):
                cell.text=value
        doc.save(path)
        return path.read_bytes()
    original=report('Pass')
    view=upload(electrical,('manual.xlsx',book()))
    ir=view['rows'][0]
    edits=[choice(ir,verify_scope=True,reason='Original reviewed by operator')]
    ready=ok(electrical.post(BASE+'/preview',json=command(view,edits)))
    assert ready['rows'][0]['status']=='ready',ready['rows'][0]
    assert ok(electrical.post(BASE+'/confirm',json=command(ready,edits,[ir['id']])))['saved']==1
    assert path.read_bytes()==original and count(lab)[0]==0
    updated=report('Fail, leakage')
    changed=review(electrical)
    assert changed['rows'][0]['status']=='review' and not changed['rows'][0]['reason']
    conflict=ok(electrical.post(BASE+'/preview',json=command(changed,edits)))
    assert conflict['rows'][0]['status']=='review'
    assert path.read_bytes()==updated and count(lab)[0]==0


def test_changed_source_skips_only_its_steps_not_an_independent_workbook(electrical):
    from openpyxl import load_workbook
    def single(group, data):
        wb=load_workbook(BytesIO(data))
        del wb['Group G'+str(3-group)]
        out=BytesIO()
        wb.save(out)
        wb.close()
        return out.getvalue()
    view=upload(electrical, ('IR.xlsx',single(1,book())),('DWV.xlsx',single(2,book())))
    edits=[choice(view['rows'][0],verify_scope=True),
           choice(view['rows'][1],verify_scope=True,observation='no_breakdown')]
    ready=ok(electrical.post(BASE+'/preview',json=command(view,edits)))
    sign=command(ready,edits,[r['id'] for r in edits])
    upload(electrical,('IR.xlsx',single(1,book(value='0.1'))))
    answer=ok(electrical.post(BASE+'/confirm',json=sign))
    assert answer['saved']==1 and len(answer['skipped'])==1
    assert next(r for r in answer['rows'] if r['metric']=='dwv')['status']=='confirmed'


def test_registered_project_disagrees_with_latest_basic_information(electrical,lab):
    from backend.infrastructure.storage.models import ProjectBasicInformationRecordModel
    path,_=official_report(lab)
    path.unlink()  # Disposable fixture, no Word. Workspace still has its registered DL.
    _,sign=prepare(electrical)
    with lab['factory']() as db:
        row=db.get(ProjectBasicInformationRecordModel,'basic-1')
        row.values_json=json.dumps(json.loads(row.values_json)|{'dl_number':'DL-2026-09-031'})
        db.commit()
    assert electrical.post(BASE+'/confirm',json=sign).status_code==409
    assert count(lab)[0]==0


def test_reselect_historical_bytes_reuses_parse_without_reviving_superseded_signature(electrical,monkeypatch):
    from backend.api import routes_measurement_import as api
    data=book()
    _,sign=prepare(electrical,data=data)
    ok(electrical.post(BASE+'/confirm',json=sign))
    changed=upload(electrical,('test.xlsx',book(leakage=1800)))
    assert any('changed' in text.lower() for text in changed['warnings'])
    def unexpected(*args):
        pytest.fail('Previously parsed content must not be parsed again.')
    monkeypatch.setattr(api,'measurement_tables',unexpected)
    again=upload(electrical,('test.xlsx',data))
    assert len(again['sources'])==3
    assert again['rows'][0]['status']=='confirmed'
    assert again['rows'][1]['status']=='review'


def test_explicit_other_project_reference_blocks_only_the_affected_region(electrical):
    from openpyxl import load_workbook
    wb=load_workbook(BytesIO(book()))
    sheet=wb['Group G2']
    sheet['B1']='Request No.:'
    sheet['C1']='DL-2026-09-021'
    out=BytesIO()
    wb.save(out)
    wb.close()
    view,sign=prepare(electrical,data=out.getvalue())
    assert [r['status'] for r in view['rows']]==['ready','review']
    assert ok(electrical.post(BASE+'/confirm',json=sign))['saved']==1


def test_suffix_exact_and_conflicting_phase_need_verification(electrical,lab):
    from openpyxl import load_workbook
    def tagged(title):
        wb=load_workbook(BytesIO(book()))
        wb['Group G1']['A1']='Item/Process: Group G1 IR-'+title
        out=BytesIO()
        wb.save(out)
        wb.close()
        return out.getvalue()
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixCellModel
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel,'cmc-cmv-1-1').cell_value='1,10(a),10(b)'
        db.commit()
    view=upload(electrical,('record.xlsx',tagged('Step 10(a)')))
    ir=view['rows'][0]
    assert next(t for t in view['targets'] if t['id']==ir['target_id'])['step_token']=='10(a)'
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel,'cmc-cmv-1-1').cell_value='1'
        db.get(ConfirmedMatrixRowModel,'cmr-cmv-1-1').test_item='Initial insulation resistance'
        db.commit()
    final=upload(electrical, ('record.xlsx', tagged('Final')))
    ir=final['rows'][0]
    assert not ir['target_id']
    edits=[choice(ir,target_id=ir['choices'][0],reason='Operator checked',verify_scope=True)]
    preview=ok(electrical.post(BASE+'/preview',json=command(final,edits)))
    assert preview['rows'][0]['status']=='review'


def test_project_identity_suffix_cannot_be_shortened():
    from backend.application.report_authoring.measurement_sources import project_mismatch
    block={'project_labels':['Request No.: DL-2026-09-032A1']}
    assert project_mismatch(block, [], 'DL-2026-09-032A')
    assert not project_mismatch(block, [], 'DL-2026-09-032A1')


def test_no_signatures_or_drafts_survive_a_failed_atomic_flush(electrical,lab,monkeypatch):
    from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository
    _,sign=prepare(electrical)
    def fail(*args):
        raise OSError('fixture disk failure')
    monkeypatch.setattr(WorksheetRepository,'append_many',fail)
    assert electrical.post(BASE+'/confirm',json=sign).status_code==503
    assert all(r['status']!='confirmed' for r in review(electrical)['rows'])
    assert count(lab)[0]==0


def test_in_memory_protected_copy_keeps_ciphertext_and_does_not_prompt_for_password(electrical,lab):
    from msoffcrypto.format.ooxml import OOXMLFile
    from backend.modules.ltr import excel_password_for_dl_number
    from hashlib import sha256
    raw=BytesIO(book())
    out=BytesIO()
    OOXMLFile(raw).encrypt(excel_password_for_dl_number('DL-2026-05-001'),out)
    cipher=out.getvalue()
    result=upload(electrical,('protected.xlsx',cipher))
    assert len(result['rows'])==2 and result['sources'][0]['sha256']==sha256(cipher).hexdigest()
    assert _stored(lab).revision==0 and not lab['writer'].reports


def test_unexplained_reassignment_cannot_release_conflict_during_save_or_recovery(electrical, lab):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixCellModel
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel,'cmc-cmv-1-1').cell_value='1,10(a),10(b)'
        db.commit()
    upload(electrical, ('regular.xlsx',book()))
    current=upload(electrical, ('alternate.xlsx',book(value='0.02')))
    good,_,bad,_=current['rows']
    alternate=next(t['id'] for t in current['targets'] if t['step_token']=='10(a)')
    edits=[choice(good,verify_scope=True),choice(bad,target_id=alternate)]
    reply=ok(electrical.post(BASE+'/preview',json=command(current,edits)))
    assert reply['rows'][0]['status']=='review'
    signed=ok(electrical.post(BASE+'/confirm',json=command(reply,edits,[good['id']])))
    assert signed['saved']==0 and signed['skipped']
    assert review(electrical)['rows'][0]['status']=='review'
    assert count(lab)[0]==0
