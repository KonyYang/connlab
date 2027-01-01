"""Chapter 6 Done, observation safety and read-only interpretation of older receipts."""
from uuid import uuid4

import pytest

from backend.application.project_library.automatic_snapshot import AutomaticPortableSnapshotService, AutomaticSnapshotResult
from backend.application.report_authoring.worksheet_drafts import current_decision
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel,
)
from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_results_worksheet import PLAN
from tests.integration.test_worksheet_batch import count, leader
from tests.integration.test_worksheet_drafts import DRAFTS, RECOVER, confirm, edit
from tests.integration.test_worksheet_tested import TESTED, group_command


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


def _done(client):
    return dict(group_command(client, 0), current_execution=True)


def _performed(client):
    # The prior release recorded execution independently of the saved observation.
    ok(client.post(TESTED, json=group_command(client, 0)))


def _passed(client):
    steps = ok(client.get('/api/projects/P1/group-completion'))['groups'][0]['steps']
    return {step['step_token'] for step in steps if step['verified_pass']}


def _history(lab, cell, **fields):
    return seed_signed(lab, confirm(**cell, confirmed_by='Test Owner'), extra=fields)


def test_group_done_adopts_only_normal_values_once_without_signing(lab, shock, monkeypatch):
    plan = ok(shock.get(PLAN))['groups'][0]['rows']
    assert [r.get('normal_result') for r in plan] == ['No detriment', 'No damage', 'No detriment']
    assert OLD_VISUAL in plan[0]['normal_alternatives']
    assert 'transfer' in plan[1]['condition_review'].lower()
    command = _done(shock)
    calls = []

    def refresh(self, project, *, project_locked):
        assert project_locked
        calls.append(count(lab)[0])
        return AutomaticSnapshotResult('updated')

    monkeypatch.setattr(AutomaticPortableSnapshotService, 'refresh', refresh)
    assert count(lab)[0] == 0
    saved = ok(shock.post(TESTED, json=command))
    assert saved['changed'] == 3
    assert {r['step_token']: r['result'] for r in saved['adopted']} == {
        '1': 'No detriment', '2': 'No damage', '3': 'No detriment'}
    assert all(not r['decision'] and r['comment'] == 'Pass' and r['version'] == 1 for r in saved['adopted'])
    replay = ok(shock.post(TESTED, json=command))
    assert {r['step_token']: r for r in replay['adopted']} == {r['step_token']: r for r in saved['adopted']}
    assert calls == [3] and count(lab)[0] == 3


def test_group_done_preserves_exact_user_text_and_separate_observation(lab, shock):
    for item in (
        _cell('1', result=OLD_VISUAL, observation=OLD_VISUAL, observation_mode='separate'),
        _cell('2', result=' No damage.', comment='PASS', observation='', observation_mode='separate'),
        _cell('3', result='Hairline crack', observation='Hairline crack', comment='Fail'),
    ):
        ok(shock.post(DRAFTS, json=dict(item, comment_edited=True)))
    before = ok(shock.get(RECOVER))['rows']
    saved = ok(shock.post(TESTED, json=_done(shock)))
    assert saved['changed'] == 3 and not saved['adopted']
    current = {r['step_token']: r for r in ok(shock.get(RECOVER))['rows']}
    assert current == {r['step_token']: r for r in before}
    assert current['1']['result'] == current['1']['observation'] == OLD_VISUAL
    assert current['1']['observation_mode'] == 'separate'
    assert current['2']['result'] == ' No damage.' and current['2']['comment'] == 'PASS'
    assert current['2']['observation'] == '' and current['2']['observation_mode'] == 'separate'
    assert current['3']['result'] == 'Hairline crack' and current['3']['comment'] == 'Fail'
    assert '3' not in _passed(shock) and count(lab)[0] == 3


def test_matrix_method_invalidates_only_affected_historical_pass(lab, shock):
    _performed(shock)
    for token in '123':
        _history(lab, _cell(token))
    assert _passed(shock) == set('123')
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-2').method = 'Different test method'
        db.commit()
    rows = {r['step_token']: r for r in ok(shock.get(RECOVER))['rows']}
    assert _passed(shock) == {'1', '3'}
    assert rows['2']['historical_decision']['outcome'] == 'pass'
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
    assert not ok(shock.get(PLAN))['groups'][0]['rows'][1].get('normal_result')
    saved = ok(shock.post(TESTED, json=_done(shock)))
    assert {r['step_token'] for r in saved['adopted']} == {'1', '3'}
    assert '2' not in _passed(shock)


def test_legacy_scope_keeps_signed_original_and_rechecks_recorded_facts(lab, shock):
    _performed(shock)
    old = _history(lab, _cell('1', result=OLD_VISUAL, observation=OLD_VISUAL), batch_id=str(uuid4()),
                   reviewed_scope=dict(category='Visual', phase='Initial', samples='17', sample_note='',
                                       condition='10x min magnification', requirement='No detrimental condition'))
    assert ok(shock.get(PLAN))['groups'][0]['rows'][0]['normal_result'] == 'No detriment'
    restored, = ok(shock.get(RECOVER))['rows']
    assert _passed(shock) == {'1'} and restored['result'] == OLD_VISUAL
    with lab['factory']() as db:
        db.get(ConfirmedMatrixGroupModel, old['group_id']).sample_quantity_expression = '18'
        db.commit()
    invalid, = ok(shock.get(RECOVER))['rows']
    assert not _passed(shock) and invalid['result'] == OLD_VISUAL and count(lab)[0] == 1
    assert invalid['historical_decision'] == restored['historical_decision']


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


def test_invalidated_observation_cannot_revive_through_save(lab, shock):
    _performed(shock)
    _history(lab, _cell('1'))
    assert _passed(shock) == {'1'}
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1').condition = '20x min magnification'
        db.commit()
    assert shock.post(DRAFTS, json=_cell('1', 1)).status_code == 409
    assert not _passed(shock) and count(lab)[0] == 1


def test_new_blank_word_does_not_erase_or_duplicate_historical_observation(lab):
    from tests.integration.test_worksheet_adoption import original

    client = lab['client']
    leader(lab)
    first = seed_signed(lab, confirm(confirmed_by='Test Owner'))
    original(lab)
    projected, = ok(client.get(RECOVER))['rows']
    assert projected['basis'] != first['basis']
    assert projected['historical_decision']['result'] == first['result']
    assert client.post(DRAFTS, json=edit(1, basis=projected['basis'])).status_code == 409
    assert ok(client.get(RECOVER))['rows'] == [projected] and count(lab)[0] == 1


@pytest.mark.parametrize('note', ['Test aborted', '测试中止', 'Test cancelled', '复测'])
def test_stopped_or_repeated_test_blocks_sample_scope_and_legacy_decisions(lab, shock, note):
    _performed(shock)
    signed = _history(lab, _cell('1'), reviewed_scope=None)
    with lab['factory']() as db:
        db.get(ConfirmedMatrixGroupModel, signed['group_id']).sample_note = note
        db.commit()
    row = ok(shock.get(PLAN))['groups'][0]['rows'][1]
    assert 'Sample note' in row['execution_issue'] and not row.get('normal_result')
    assert not _passed(shock)
    restored, = ok(shock.get(RECOVER))['rows']
    assert restored['result'] == 'No detriment' and count(lab)[0] == 1


@pytest.mark.parametrize('field,text', [
    ('comment', 'Pass, test aborted'), ('observation', '测试中止'), ('result', 'Test canceled'),
    ('comment', 'Pass, Previous report: “Test not aborted”; this test was terminated'),
])
def test_interrupted_observation_keeps_text_without_reviving_a_pass(lab, shock, field, text):
    _performed(shock)
    _history(lab, _cell('2', observation_mode='separate', **{field: text}))
    restored, = ok(shock.get(RECOVER))['rows']
    assert not _passed(shock) and restored[field] == text and count(lab)[0] == 1


def test_denial_and_quoted_history_do_not_invalidate_otherwise_valid_results(lab, shock):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixGroupModel, 'cmg-cmv-1-1').sample_note = 'Test was not aborted. 无需复测'
        db.commit()
    item = _cell('3', comment='Pass, Previous report: “Test aborted”. 本次试验未中止。No retest required.')
    signed = _history(lab, item)
    row = ok(shock.get(PLAN))['groups'][0]['rows'][2]
    assert current_decision(signed, row, set())['decision'] == signed['decision']
    saved = ok(shock.post(TESTED, json=_done(shock)))
    assert {r['step_token'] for r in saved['adopted']} == {'1', '2'}
    assert _passed(shock) == {'1', '2'}  # A narrative comment is not an automatic Pass.


@pytest.mark.parametrize(('note', 'valid'), [
    ('100 cycles', True), ('30 minutes dwell time', True), ('30min/dwell time', True),
    ('10 cycles', False), ('20 minutes dwell time', False), ('30 minutes transfer time', False),
    ('100 cycles, 50 V', False), ('Not tested for 100 cycles', False),
])
def test_exposure_comment_is_checked_against_same_condition(lab, shock, note, valid):
    signed = _history(lab, _cell('2', comment='Pass, ' + note))
    row = ok(shock.get(PLAN))['groups'][0]['rows'][1]
    assert bool(current_decision(signed, row, set())['decision']) is valid


@pytest.mark.parametrize(('condition', 'note'), [
    ('> 100 cycles', '100 cycles'), ('>100 cycles', '100 cycles'),
    ('> 30 minutes dwell time', '30 minutes dwell time'), ('80 - 100 cycles', '100 cycles'),
])
def test_exposure_comment_does_not_turn_a_range_or_comparison_into_equality(lab, shock, condition, note):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-2').condition = condition
        db.commit()
    signed = _history(lab, _cell('2', comment='Pass, ' + note))
    row = ok(shock.get(PLAN))['groups'][0]['rows'][1]
    assert current_decision(signed, row, set())['decision'] is None
