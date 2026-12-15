"""Independent Chapter 6 revisions, on an isolated project with a real confirmed Matrix."""
from dataclasses import replace
import json
from uuid import uuid4

import pytest

from backend.api import dependencies
from backend.api.main import app
from backend.infrastructure.project_library.ownership import capture
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixRowModel, ConfirmedMatrixVersionModel,
)
from backend.infrastructure.storage.repositories.public_folder_workflow import PublicFolderWorkflowRepository
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.fixtures.project_library.full_graph import _seed_owned_sources
from tests.integration.test_internal_report_generation_api import lab, official_report
from tests.integration.test_live_report import ok, sync
from tests.integration.test_results_worksheet import PLAN, WORD, _source, _stored


DRAFTS = PLAN + '/drafts'
RECOVER = DRAFTS + '?matrix_id=cmv-1'
CONFIRM = PLAN + '/confirm'


def edit(version=0, **overrides):
    return dict(matrix_id='cmv-1', group_id='cmg-cmv-1-1', row_id='cmr-cmv-1-1',
                step_token='1', expected_version=version, request_id=str(uuid4()),
                result='No visible damage\nSamples 1–6', comment='Pass', observation='未见损伤',
                basis='none', base_result='', base_comment='') | overrides


def confirm(version=0, **overrides):
    return edit(version, outcome='pass', confirmed_by='Engineer') | overrides


def test_no_word_separate_drafts_replay_and_explicit_confirmation(lab, monkeypatch):
    client = lab['client']
    assert ok(client.get(WORD))['basis'] == 'none'
    assert ok(client.get(RECOVER)) == dict(project_id='P1', matrix_id='cmv-1', editable=True, reason='', rows=[], blocked=[])
    original = _stored(lab)
    with monkeypatch.context() as patch:
        patch.setattr(ReportAuthoringRepository, 'get', lambda *args: pytest.fail('Loaded the entire report'))
        initial = edit(observation='')
        saved = ok(client.post(DRAFTS, json=initial))
        assert ok(client.post(DRAFTS, json=initial)) == saved
        assert saved['version'] == 1 and saved['decision'] is None
        assert ok(client.get(RECOVER))['rows'] == [saved]
    assert client.post(DRAFTS, json={**initial, 'result': 'Different'}).status_code == 409
    assert client.post(CONFIRM, json=confirm()).status_code == 409
    request = confirm(1)
    recorded = ok(client.post(CONFIRM, json=request))
    assert ok(client.post(CONFIRM, json=request)) == recorded
    assert client.post(CONFIRM, json=confirm(1)).status_code == 409
    assert recorded['version'] == 2 and recorded['observation'] == '未见损伤'
    assert recorded['decision']['outcome'] == 'pass' and recorded['decision']['confirmed_by'] == 'Engineer'
    assert recorded['decision']['confirmed_at']
    assert ok(client.get(RECOVER))['rows'] == [recorded]
    assert ok(client.post(DRAFTS, json=edit(2))) == recorded
    assert ok(client.post(CONFIRM, json=confirm(2))) == recorded
    assert client.post(DRAFTS, json=initial).status_code == 409
    edited = ok(client.post(DRAFTS, json=edit(2, result='Cracks observed', comment='Fail')))
    assert edited['version'] == 3 and edited['decision'] is None
    assert client.post(CONFIRM, json=request).status_code == 409
    assert ok(client.get(RECOVER))['rows'] == [edited]
    assert _stored(lab) == original and not lab['writer'].reports
    # Complete the lab fixture's synthetic Matrix source lineage before portable capture.
    _seed_owned_sources(lab)
    with lab['factory']() as session:
        revisions = capture(session, 'P1')['results_worksheet_revisions']
    assert {r['version']: json.loads(r['payload_json']) for r in revisions} == {
        1: saved, 2: recorded, 3: edited,
    }


def test_step_identity_suffix_and_supersession(lab):
    client = lab['client']
    with lab['factory']() as session:
        session.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '1(a),1(b)'
        session.commit()
    for invalid in [dict(), dict(step_token='1(c)'), dict(step_token='1(b)', row_id='other'),
                    dict(step_token='1(b)', group_id='other'), dict(matrix_id='older')]:
        assert client.post(DRAFTS, json=edit(**invalid)).status_code == 409
    for token in ['1(b)', '1(a)']:
        assert ok(client.post(DRAFTS, json=edit(step_token=token, result=token)))['version'] == 1
    assert {r['step_token']: r['result'] for r in ok(client.get(RECOVER))['rows']} == {'1(a)': '1(a)', '1(b)': '1(b)'}
    with lab['factory']() as session:
        session.get(ConfirmedMatrixVersionModel, 'cmv-1').is_active_authority = False
        session.commit()
    assert client.get(RECOVER).status_code == 409
    assert client.post(DRAFTS, json=edit(1, step_token='1(a)')).status_code == 409


def test_all_decision_states_require_deliberate_valid_inputs(lab):
    client = lab['client']
    for change in [dict(observation=''), dict(confirmed_by='   '), dict(observation='Pass'),
                   dict(observation='T.B.D.'), dict(comment='Fail'), dict(observation='Cracks found'),
                   dict(result='不合格'), dict(result='Pending'), dict(observation='No damage, but cracks found'),
                   dict(result=''), dict(outcome='unexpected')]:
        assert client.post(CONFIRM, json=confirm(**change)).status_code == 422, change
    assert ok(client.get(RECOVER))['rows'] == []
    for version, (outcome, report, reason) in enumerate([
        ('fail', 'Damage observed', 'Cracked housing'), ('not_applicable', 'N/A', 'Excluded by customer scope'),
        ('pending', 'Under review', 'Need a second inspection'),
    ]):
        saved = ok(client.post(CONFIRM, json=confirm(version, result=report, comment='', observation=reason, outcome=outcome)))
        assert saved['decision']['outcome'] == outcome


def test_specialist_and_compound_plans_never_accept_plain_observations(lab):
    client = lab['client']
    for name, rule in [('LLCR', 'R1'), ('Visual inspection / IR', 'R1'), ('Mis-mating', 'Force ≤ 30 N'),
                       ('Visual inspection', 'No damage and DWV test'), ('Unknown', 'No damage')]:
        with lab['factory']() as session:
            row = session.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1')
            row.test_item, row.requirement = name, rule
            session.commit()
        assert not ok(client.get(PLAN))['groups'][0]['rows'][0]['qualitative']
        assert client.post(CONFIRM, json=confirm()).status_code == 422
    assert ok(client.post(DRAFTS, json=edit()))['decision'] is None


def test_submitted_project_is_read_only_for_both_writes(lab):
    client = lab['client']
    ok(client.post(DRAFTS, json=edit()))
    with lab['factory']() as session:
        store = PublicFolderWorkflowRepository(session)
        store.save_state(replace(store.get_state('P1'), sync_locked=True))
        session.commit()
    current = ok(client.get(RECOVER))
    assert not current['editable'] and current['reason'] and current['rows'][0]['version'] == 1
    for route, payload in ((DRAFTS, edit(1)), (CONFIRM, confirm(1))):
        assert client.post(route, json=payload).status_code == 423


def test_specialist_source_blocks_confirmation_and_retires_old_decision(lab):
    client = lab['client']
    ok(client.post(CONFIRM, json=confirm()))
    with lab['factory']() as session:
        store = ReportAuthoringRepository(session)
        target = {k: edit()[k] for k in ('group_id', 'row_id', 'step_token')}
        result = dict(matrix_id='cmv-1', result_id='existing', target=target, kind='mechanical_qualitative')
        store.save(replace(store.get('P1'), results=(result,)), 0)
        session.commit()
    assert client.post(CONFIRM, json=confirm(1)).status_code == 409
    recovered = ok(client.get(RECOVER))
    assert recovered['blocked'] == [target]
    assert recovered['rows'][0]['decision'] is None
    assert _stored(lab).results == (result,)


def test_external_edit_during_confirmation_keeps_new_bytes_and_no_decision(lab):
    path, _ = official_report(lab)
    path.write_bytes(_source())
    client = lab['client']
    sync(client)
    basis = ok(client.get(WORD))['basis']
    read = dependencies.get_worksheet_reader()
    replacement = _source('Edited during review')

    def edit_while_parsing(data):
        path.write_bytes(replacement)
        return read(data)

    app.dependency_overrides[dependencies.get_worksheet_reader] = lambda: edit_while_parsing
    payload = confirm(basis=basis, base_result='No damage after test', base_comment='Pass')
    assert client.post(CONFIRM, json=payload).status_code == 409
    assert ok(client.get(RECOVER))['rows'] == []
    assert path.read_bytes() == replacement


def test_word_basis_late_arrival_changed_and_duplicate_rows_do_not_adopt_word(lab):
    client = lab['client']
    ok(client.post(DRAFTS, json=edit()))
    path, _ = official_report(lab)
    content = _source()
    path.write_bytes(content)
    unbound = ok(client.get(WORD))
    assert client.post(CONFIRM, json=confirm(1)).status_code == 409
    sync(client)
    original = _stored(lab)
    word = ok(client.get(WORD))
    assert word['basis'] == unbound['basis'] and word['basis'] != 'none'
    baseline = dict(basis=word['basis'], base_result='No damage after test', base_comment='Pass')
    assert client.post(CONFIRM, json=confirm(1, basis=word['basis'])).status_code == 409
    assert ok(client.post(CONFIRM, json=confirm(1, **baseline)))['decision']['outcome'] == 'pass'
    changed = _source('Changed by author')
    path.write_bytes(changed)
    assert client.post(CONFIRM, json=confirm(2, **baseline)).status_code == 409
    assert ok(client.post(DRAFTS, json=edit(2, **baseline)))['basis'] == word['basis']
    content = _source(duplicate=True)
    path.write_bytes(content)
    duplicate = ok(client.get(WORD))
    assert client.post(CONFIRM, json=confirm(3, **(baseline | dict(basis=duplicate['basis'])))).status_code == 409
    assert path.read_bytes() == content and _stored(lab) == original
