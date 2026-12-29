"""R1: Chapter 6 confirmations at the same public boundary used by both worksheet views."""
import json
from uuid import uuid4

import pytest

from backend.application.project_library.automatic_snapshot import AutomaticPortableSnapshotService, AutomaticSnapshotResult
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel,
)
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_worksheet_batch import BATCH, PLAN, count, leader
from tests.integration.test_worksheet_drafts import CONFIRM, DRAFTS, RECOVER, confirm, edit


OLD_VISUAL = 'No detrimental condition observed.'


@pytest.fixture
def shock(lab):
    with lab['factory']() as db:
        first = db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1')
        first.cell_value = '1,3'
        db.get(ConfirmedMatrixGroupModel, first.confirmed_group_id).sample_quantity_expression = '17'
        second = db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-2')
        db.add(ConfirmedMatrixCellModel(
            confirmed_cell_id='step-two', confirmed_matrix_id='cmv-1', confirmed_row_id=second.confirmed_row_id,
            confirmed_group_id=first.confirmed_group_id, draft_row_id=second.draft_row_id,
            draft_group_id=first.draft_group_id, cell_value='2',
        ))
        visual = db.get(ConfirmedMatrixRowModel, first.confirmed_row_id)
        visual.test_item = 'Visual Examination'
        visual.method = 'EIA-364-18B'
        visual.condition = '10x min magnification'
        visual.requirement = 'No detrimental condition'
        thermal = db.get(ConfirmedMatrixRowModel, second.confirmed_row_id)
        thermal.test_item = 'Thermal Shock'
        thermal.method = 'USCAR-2  5.6.1'
        thermal.condition = '-40℃~125℃, \n30minutes/dwell time, 100cycles'
        thermal.requirement = 'No damage'
        db.commit()
    leader(lab)
    return lab['client']


def _cell(step, version=0, **fields):
    thermal = step == '2'
    text = 'No damage' if thermal else 'No detriment'
    return edit(version, step_token=step, row_id='cmr-cmv-1-2' if thermal else 'cmr-cmv-1-1',
                result=text, observation=text, observation_mode='result') | fields


def _batch(client, rows, action='accept'):
    return dict(action=action, batch_id=str(uuid4()), review_token=ok(client.get(RECOVER))['review_token'],
                rows=rows, confirmed_by='Test Owner')


def test_one_group_one_transaction_replay_and_attributed_individual_revocation(lab, shock, monkeypatch):
    plan = ok(shock.get(PLAN))['groups'][0]['rows']
    assert [r.get('normal_result') for r in plan] == ['No detriment', 'No damage', 'No detriment']
    assert OLD_VISUAL in plan[0]['normal_alternatives']
    assert 'transfer' in plan[1]['condition_review'].lower()
    command = _batch(shock, [_cell(k) for k in '123'])
    calls = []

    def refresh(self, project, *, project_locked):
        assert project_locked
        calls.append(count(lab)[0])
        return AutomaticSnapshotResult('updated')

    monkeypatch.setattr(AutomaticPortableSnapshotService, 'refresh', refresh)
    assert count(lab)[0] == 0
    signed = ok(shock.post(BATCH, json=command))
    assert not signed['skipped'] and len(signed['rows']) == 3
    assert all(row['decision']['outcome'] == 'pass' and row['decision']['confirmed_by'] == 'Test Owner'
               and row['version'] == 1 for row in signed['rows'])
    assert ok(shock.post(BATCH, json=command))['rows'] == signed['rows']
    assert calls == [3] and count(lab)[0] == 3
    assert shock.post(BATCH, json=_batch(shock, [_cell('1', 1), _cell('3', 1)], 'revoke')).status_code == 422
    action = _batch(shock, [_cell('2', 1)], 'revoke')
    revoked = ok(shock.post(BATCH, json=action))
    assert ok(shock.post(BATCH, json=action))['rows'] == revoked['rows']
    row, = revoked['rows']
    assert not row['decision'] and row['version'] == 2 and row['result'] == 'No damage' and row['comment'] == 'Pass'
    assert row['revocation']['confirmed_by'] == 'Test Owner' and row['revocation']['confirmed_at']
    # Group confirmation must never silently re-adopt an explicit withdrawal.
    again = ok(shock.post(BATCH, json=_batch(shock, [_cell('2', 2), _cell('1', 1)])))
    assert not again['rows'] and len(again['skipped']) == 2
    recovered = {r['step_token']: r for r in ok(shock.get(RECOVER))['rows']}
    assert recovered['1']['decision'] and not recovered['2']['decision'] and recovered['3']['decision']
    assert count(lab)[0] == 4 and calls == [3, 4]
    assert ok(shock.post(BATCH, json=_batch(shock, [_cell('2', 2)])))['rows'][0]['decision']


def test_exact_user_text_is_preserved_and_conflicts_skip_only_the_affected_row(lab, shock):
    old = _cell('1', result=OLD_VISUAL, observation=OLD_VISUAL)
    ok(shock.post(DRAFTS, json=old))
    ok(shock.post(DRAFTS, json=_cell('2', result=' No damage.', comment='PASS', observation='',
                                           observation_mode='separate')))
    protected = ok(shock.post(DRAFTS, json=_cell('3', result='Hairline crack', observation='Hairline crack',
                                                comment='Accept.')))
    command = _batch(shock, [_cell('1', 1, result=OLD_VISUAL, observation=OLD_VISUAL),
                             _cell('2', 1, result=' No damage.', comment='PASS', observation=' No damage.'),
                             _cell('3', 1)])
    reply = ok(shock.post(BATCH, json=command))
    assert [r['step_token'] for r in reply['skipped']] == ['3']
    assert [r['result'] for r in reply['rows']] == [OLD_VISUAL, ' No damage.']
    assert reply['rows'][1]['comment'] == 'PASS'
    current = {r['step_token']: r for r in ok(shock.get(RECOVER))['rows']}
    assert current['3'] == protected and all(current[s]['decision'] for s in '12')
    assert count(lab)[0] == 5


def test_single_and_batch_review_matrix_facts_independently(lab, shock):
    signed = ok(shock.post(CONFIRM, json=confirm(**_cell('2'), confirmed_by='Test Owner')))
    assert signed['decision']['outcome'] == 'pass'
    other = ok(shock.post(BATCH, json=_batch(shock, [_cell('1'), _cell('3')])))
    assert len(other['rows']) == 2
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-2').method = 'Different test method'
        db.commit()
    rows = {r['step_token']: r for r in ok(shock.get(RECOVER))['rows']}
    assert rows['1']['decision'] and rows['3']['decision'] and not rows['2']['decision']
    assert rows['2']['result'] == 'No damage' and count(lab)[0] == 3


@pytest.mark.parametrize('field,value', [
    ('requirement', 'No damage and LLCR ≤ 0.35 mΩ'),
    ('requirement', 'No damage, voltage drop to be measured'),
    ('test_item', 'Thermal Shock + DWV'),
    ('condition', '-40℃~125℃, 100 cycles; IR ≥ 1 MΩ'),
    ('condition', 'Not tested'), ('condition', 'Only 6 of 7 pcs tested'),
])
def test_environmental_name_cannot_override_measurements_or_incomplete_testing(lab, shock, field, value):
    with lab['factory']() as db:
        setattr(db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-2'), field, value)
        db.commit()
    assert shock.post(CONFIRM, json=confirm(**_cell('2'), confirmed_by='Test Owner')).status_code == 422
    result = ok(shock.post(BATCH, json=_batch(shock, [_cell('1'), _cell('2')])))
    assert [r['step_token'] for r in result['skipped']] == ['2']
    assert [r['step_token'] for r in result['rows']] == ['1']


def test_legacy_scope_keeps_signed_original_and_rechecks_recorded_facts(lab, shock):
    from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel

    # An actual pre-R1 batch signed six scope fields and the then-current normal wording.
    values = _cell('1', result=OLD_VISUAL, observation=OLD_VISUAL)
    saved = ok(shock.post(DRAFTS, json=values))
    old = dict(saved, batch_id=str(uuid4()), decision=dict(confirmed_by='Previous leader',
               confirmed_at='2026-12-16T16:11:49+00:00', outcome='pass'),
               reviewed_scope=dict(category='Visual', phase='Initial', samples='17', sample_note='',
                                   condition='10x min magnification', requirement='No detrimental condition'))
    with lab['factory']() as db:
        db.query(ResultsWorksheetRevisionModel).one().payload_json = json.dumps(old)
        db.commit()
    assert ok(shock.get(PLAN))['groups'][0]['rows'][0]['normal_result'] == 'No detriment'
    restored, = ok(shock.get(RECOVER))['rows']
    assert restored['decision'] == old['decision'] and restored['result'] == OLD_VISUAL
    with lab['factory']() as db:
        db.get(ConfirmedMatrixGroupModel, old['group_id']).sample_quantity_expression = '18'
        db.commit()
    invalid, = ok(shock.get(RECOVER))['rows']
    assert not invalid['decision'] and invalid['result'] == OLD_VISUAL and count(lab)[0] == 1


def test_transfer_warning_uses_saved_request_data_without_changing_matrix_or_draft(lab, shock):
    from docx import Document
    from backend.infrastructure.storage.repositories.intake import ApplicationFormRepository
    from tests.fixtures.real_style_application_forms import build_real_style_application_form

    path = build_real_style_application_form(lab['settings'].data_dir / 'application.docx')
    doc = Document(path)
    doc.add_paragraph('Thermal Shock')
    doc.add_paragraph('驻留时间：30 min')
    paragraph = doc.add_paragraph('转移时间：')
    paragraph.add_run('≤45 s')
    doc.save(path)
    response = lab['client'].post('/api/projects/P1/application-form', files={"file": (path.name, path.read_bytes())})
    assert response.status_code == 201, response.text
    with lab['factory']() as db:
        from backend.infrastructure.storage.repositories.records import FileAssetRepository

        forms = ApplicationFormRepository(db)
        form, = forms.list_by_project("P1")
        assert form.transfer_time_hint == '≤45 s'
        assert forms.current_original("P1") is None
        source, = FileAssetRepository(db).list_by_project("P1")

    rows = ok(shock.get(PLAN))['groups'][0]['rows']
    assert '45 s' in rows[1]['condition_review'] and '≤' in rows[1]['condition_review']
    assert '45' not in rows[1]['condition'] and 'condition_review' not in rows[0]
    doc.add_paragraph('Changed outside the app')
    doc.save(path)
    source.path.unlink()
    path.unlink()
    # This disposable lab database no longer has the legacy store at all.
    with lab['factory'].begin() as db:
        db.connection().exec_driver_sql("DROP TABLE application_form_originals")
    assert '45 s' in ok(shock.get(PLAN))['groups'][0]['rows'][1]['condition_review']
    assert ok(lab['client'].post(f"/api/application-forms/{form.form_id}/precheck/run"))["application_form_id"] == form.form_id
    assert count(lab)[0] == 0


def test_invalidated_observation_cannot_revive_through_save_or_sign_replay(lab, shock):
    original = confirm(**_cell('1'), confirmed_by='Test Owner')
    signed = ok(shock.post(CONFIRM, json=original))
    assert signed['decision']['outcome'] == 'pass'
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1').condition = '20x min magnification'
        db.commit()
    assert shock.post(CONFIRM, json=original).status_code == 422
    assert ok(shock.post(DRAFTS, json=_cell('1', 1)))['decision'] is None
    assert not ok(shock.get(RECOVER))['rows'][0]['decision'] and count(lab)[0] == 1


@pytest.mark.parametrize('action', ['save', 'batch', 'confirm'])
def test_reposting_verified_blank_word_baseline_does_not_erase_or_duplicate_decision(lab, action):
    from tests.integration.test_worksheet_adoption import original

    client = lab['client']
    leader(lab)
    first = ok(client.post(CONFIRM, json=confirm(confirmed_by='Test Owner')))
    original(lab)  # New blank chapter 6 table, after a no-Word confirmation.
    projected, = ok(client.get(RECOVER))['rows']
    assert projected['basis'] != first['basis'] and projected['decision'] == first['decision']
    values = edit(1, basis=projected['basis'])
    if action == 'batch':
        response = ok(client.post(BATCH, json=_batch(client, [values], 'save')))['rows'][0]
    elif action == 'confirm':
        response = ok(client.post(CONFIRM, json=confirm(**values, confirmed_by='Test Owner')))
    else:
        response = ok(client.post(DRAFTS, json=values))
    assert response['decision'] == first['decision']
    assert response['basis'] == projected['basis'] and response['version'] == 1
    assert count(lab)[0] == 1


@pytest.mark.parametrize('note', ['Test aborted', '测试中止', 'Test cancelled', '复测'])
def test_stopped_or_repeated_test_blocks_sample_scope_and_legacy_decisions(lab, shock, note):
    from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel

    # A legacy single-row signature has no recorded sample note to compare.
    signed = ok(shock.post(CONFIRM, json=confirm(**_cell('1'), confirmed_by='Test Owner')))
    del signed['reviewed_scope']
    with lab['factory']() as db:
        db.query(ResultsWorksheetRevisionModel).one().payload_json = json.dumps(signed)
        db.get(ConfirmedMatrixGroupModel, signed['group_id']).sample_note = note
        db.commit()
    command = _batch(shock, [_cell('1', 1), _cell('2'), _cell('3')])
    response = ok(shock.post(BATCH, json=command))
    assert not response['rows'] and len(response['skipped']) == 3
    assert shock.post(CONFIRM, json=confirm(**_cell('2'), confirmed_by='Test Owner')).status_code == 422
    row = ok(shock.get(PLAN))['groups'][0]['rows'][1]
    assert 'Sample note' in row['execution_issue'] and not row.get('normal_result')
    restored, = ok(shock.get(RECOVER))['rows']
    assert not restored['decision'] and restored['result'] == 'No detriment' and count(lab)[0] == 1


@pytest.mark.parametrize('field,text', [
    ('comment', 'Pass, test aborted'), ('observation', '测试中止'), ('result', 'Test canceled'),
    ('comment', 'Pass, Previous report: “Test not aborted”; this test was terminated'),
])
def test_interrupted_observation_cannot_be_confirmed_or_restored(lab, shock, field, text):
    from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel

    item = _cell('2', observation_mode='separate', **{field: text})
    saved = ok(shock.post(DRAFTS, json=item))
    command = confirm(**{**item, 'expected_version': 1, 'request_id': str(uuid4())}, confirmed_by='Test Owner')
    assert shock.post(CONFIRM, json=command).status_code == 422
    old = dict(saved, decision=dict(confirmed_by='Historical engineer', confirmed_at='2026-12-17', outcome='pass'))
    with lab['factory']() as db:
        db.query(ResultsWorksheetRevisionModel).one().payload_json = json.dumps(old)
        db.commit()
    restored, = ok(shock.get(RECOVER))['rows']
    assert not restored['decision'] and restored[field] == text and count(lab)[0] == 1


def test_denial_and_quoted_history_do_not_prevent_confirmation(lab, shock):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixGroupModel, 'cmg-cmv-1-1').sample_note = 'Test was not aborted. 无需复测'
        db.commit()
    reply = ok(shock.post(BATCH, json=_batch(shock, [_cell('1'), _cell('2')])))
    assert len(reply['rows']) == 2 and not reply['skipped']
    item = _cell('3', comment='Pass, Previous report: “Test aborted”. 本次试验未中止。No retest required.')
    signed = ok(shock.post(CONFIRM, json=confirm(**item, confirmed_by='Test Owner')))
    assert signed['decision']['outcome'] == 'pass'



@pytest.mark.parametrize(('note', 'status'), [
    ('100 cycles', 200), ('30 minutes dwell time', 200), ('30min/dwell time', 200),
    ('10 cycles', 422), ('20 minutes dwell time', 422), ('30 minutes transfer time', 422),
    ('100 cycles, 50 V', 422), ('Not tested for 100 cycles', 422),
])
def test_exposure_comment_is_checked_against_same_condition(shock, note, status):
    request = confirm(**_cell('2', comment='Pass, ' + note), confirmed_by='Test Owner')
    assert shock.post(CONFIRM, json=request).status_code == status



@pytest.mark.parametrize(('condition', 'note'), [
    ('> 100 cycles', '100 cycles'), ('>100 cycles', '100 cycles'),
    ('> 30 minutes dwell time', '30 minutes dwell time'), ('80 - 100 cycles', '100 cycles'),
])
def test_exposure_comment_does_not_turn_a_range_or_comparison_into_equality(lab, shock, condition, note):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-2').condition = condition
        db.commit()
    request = confirm(**_cell('2', comment='Pass, ' + note), confirmed_by='Test Owner')
    assert shock.post(CONFIRM, json=request).status_code == 422
