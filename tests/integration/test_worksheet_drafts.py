"""Independent Chapter 6 revisions, on an isolated project with a real confirmed Matrix."""
from dataclasses import replace
import json
from uuid import uuid4

import pytest

from backend.infrastructure.project_library.ownership import capture
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixRowModel, ConfirmedMatrixVersionModel,
)
from backend.infrastructure.storage.repositories.public_folder_workflow import PublicFolderWorkflowRepository
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.fixtures.project_library.full_graph import _seed_owned_sources
from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_results_worksheet import PLAN, WORD, _stored


DRAFTS = PLAN + '/drafts'
RECOVER = DRAFTS + '?matrix_id=cmv-1'
CONFIRM = PLAN + '/confirm'


@pytest.fixture(autouse=True)
def configured_profile(lab):
    from backend.api.routes_local_identity import get_profile_service
    get_profile_service(lab['settings']).save('Engineer')


def edit(version=0, **overrides):
    return dict(matrix_id='cmv-1', group_id='cmg-cmv-1-1', row_id='cmr-cmv-1-1',
                step_token='1', expected_version=version, request_id=str(uuid4()),
                result='No visible damage\nSamples 1–6', comment='Pass', observation='未见损伤',
                basis='none', base_result='', base_comment='') | overrides


def confirm(version=0, **overrides):
    return edit(version, outcome='pass', confirmed_by='Engineer') | overrides


def test_direct_edits_are_replayable_and_never_issue_a_signature(lab, monkeypatch):
    client = lab['client']
    assert ok(client.get(WORD))['basis'] == 'none'
    recovered = ok(client.get(RECOVER))
    assert recovered.pop('review_token')
    assert len(recovered.pop('merge_token')) == 64
    assert recovered == dict(project_id='P1', matrix_id='cmv-1', editable=True, reason='', rows=[], blocked=[],
                             current_execution=True)
    original = _stored(lab)
    with monkeypatch.context() as patch:
        patch.setattr(ReportAuthoringRepository, 'get', lambda *args: pytest.fail('Loaded the entire report'))
        initial = edit(observation='')
        saved = ok(client.post(DRAFTS, json=initial))
        assert ok(client.post(DRAFTS, json=initial)) == saved
        assert saved['version'] == 1 and saved['decision'] is None
        assert ok(client.get(RECOVER))['rows'] == [saved]
    assert client.post(DRAFTS, json={**initial, 'result': 'Different'}).status_code == 409
    assert client.post(CONFIRM, json=confirm()).status_code == 404
    edited = ok(client.post(DRAFTS, json=edit(1, result='Cracks observed', comment='Fail')))
    assert edited['version'] == 2 and edited['decision'] is None and edited['current_execution']
    assert ok(client.get(RECOVER))['rows'] == [edited]
    assert client.post(DRAFTS, json=initial).status_code == 409
    assert _stored(lab) == original and not lab['writer'].reports
    # Complete the lab fixture's synthetic Matrix source lineage before portable capture.
    _seed_owned_sources(lab)
    with lab['factory']() as session:
        revisions = capture(session, 'P1')['results_worksheet_revisions']
    assert {r['version']: json.loads(r['payload_json']) for r in revisions} == {
        1: saved, 2: edited,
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


def test_submitted_project_is_read_only_for_both_writes(lab):
    client = lab['client']
    ok(client.post(DRAFTS, json=edit()))
    with lab['factory']() as session:
        store = PublicFolderWorkflowRepository(session)
        store.save_state(replace(store.get_state('P1'), sync_locked=True))
        session.commit()
    current = ok(client.get(RECOVER))
    assert not current['editable'] and current['reason'] and current['rows'][0]['version'] == 1
    assert client.post(DRAFTS, json=edit(1)).status_code == 423
    assert client.post(CONFIRM, json=confirm(1)).status_code == 404


def test_draft_and_confirmation_obey_the_project_registry_and_busy_lock(lab):
    from backend.infrastructure.files.generation_journal import GenerationJournal
    from backend.infrastructure.storage.models import ProjectModel

    client = lab['client']
    journal = GenerationJournal(lab['settings'].data_dir / 'project_folder_generation')
    with journal.lock('P1'):
        for url, payload in [(DRAFTS, edit())]:
            busy = client.post(url, json=payload)
            assert busy.status_code == 409 and busy.json()['detail']['code'] == 'project_registry_busy'
    assert not ok(client.get(RECOVER))['rows']
    with lab['factory']() as session:
        previous = session.get(ProjectModel, 'P1').registry_revision
    request = edit()
    ok(client.post(DRAFTS, json=request))
    ok(client.post(DRAFTS, json=request))
    with lab['factory']() as session:
        project = session.get(ProjectModel, 'P1')
        assert project.registry_revision == previous + 1
        project.registry_state = 'trash'
        session.commit()
    for url, payload in [(DRAFTS, edit(1))]:
        response = client.post(url, json=payload)
        assert response.status_code == 409 and response.json()['detail']['code'] == 'project_registry_read_only'
    recovered = ok(client.get(RECOVER))
    assert not recovered['editable'] and recovered['rows'][0]['version'] == 1


# 001 Rev.6, with wording independently seen in the released 018 and 021 reports.
CODES = 'Not be engaged with different codes'
REVERSE = 'Not be engaged in the wrong way with same code'
LOAD = '80N max,Keep 6 second'


def inspection(lab, title, criterion, condition=LOAD):
    with lab['factory']() as session:
        row = session.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1')
        row.test_item, row.method = title, 'IEC 60512-13-5'
        row.requirement, row.condition = criterion, condition
        session.commit()
    return ok(lab['client'].get(PLAN))['groups'][0]['rows'][0]




@pytest.mark.parametrize('criterion,change', [
    (CODES, dict(comment='6/7 pcs tested')),
    (CODES, dict(comment='Only 6 of 7 pcs tested')),
    (CODES, dict(comment='未执行测试')),
    (CODES, dict(comment='未执行试验')),
    (CODES, dict(observation=CODES)),
    (REVERSE, dict(observation=REVERSE)),
    (CODES, dict(outcome='pending', comment='Pass, 80N for 6s')),
    (CODES, dict(outcome='pending', comment='Pass, 7/7 samples')),
    (REVERSE, dict(outcome='not_applicable', comment='Fail, reverse insertion possible')),
])
def test_current_and_legacy_signatures_require_observed_facts_and_consistent_verdicts(lab, criterion, change):
    from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel

    client = lab['client']
    title = 'Mis-mating' if criterion == REVERSE else 'Polarisation and coding'
    inspection(lab, title, criterion, '80N max, Keep 6 second')
    request = confirm(result=REVERSE if criterion == REVERSE else 'No engagement with different codes',
                      observation='同编码反向无法插合' if criterion == REVERSE else '不同编码无法插合')
    if 'outcome' in change:
        request.update(observation='Awaiting a retest' if change['outcome'] == 'pending' else 'Outside customer scope')
    request.update(change)
    assert client.post(CONFIRM, json=request).status_code == 404
    history = seed_signed(lab, request)
    assert history['decision']
    recovered, = ok(client.get(RECOVER))['rows']
    assert recovered['decision'] is None
    with lab['factory']() as db:
        assert json.loads(db.query(ResultsWorksheetRevisionModel).one().payload_json) == history


@pytest.mark.parametrize('condition,comment,outcome,valid', [
    ('Keep 6 seconds', 'Pass, 6 s', 'pass', True),
    ('Keep 6 seconds', 'Pass, inspected for 6 s', 'pass', True),
    ('保持6秒', 'Pass，保持6秒', 'pass', True),
    ('Keep 6 seconds', 'Fail, inspected for 6 s', 'fail', True),
    ('Keep 6 seconds', 'Pass, 2 s', 'pass', False),
    ('保持6秒', 'Fail，保持2秒', 'fail', False),
])
def test_visual_duration_rechecks_legacy_decisions_without_rewriting_history(lab, condition, comment, outcome, valid):
    from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel

    client = lab['client']
    requirement = 'Housing shall remain intact'
    result = 'No damage' if outcome == 'pass' else 'Cracked housing'
    # Earlier worksheets omitted this non-suggested visual condition at sign-off.
    inspection(lab, 'Visual Inspection', requirement, '')
    values = dict(result=result, observation=result, comment=comment)
    request = confirm(outcome=outcome, **values)
    signed = seed_signed(lab, request)
    assert signed['decision']['outcome'] == outcome
    # Reproduce the legacy payload, not the new condition-bound signature.
    signed.pop('reviewed_scope')
    with lab['factory']() as session:
        session.query(ResultsWorksheetRevisionModel).one().payload_json = json.dumps(signed)
        session.commit()
    row = inspection(lab, 'Visual Inspection', requirement, condition)
    assert row['condition'] == condition and not row.get('normal_result')

    row, = ok(client.get(RECOVER))['rows']
    assert row['decision'] is None and row['historical_decision']['outcome'] == outcome
    assert row['historical_decision']['reviewed_scope'] == {}
    from backend.application.report_authoring.worksheet_drafts import current_decision
    assert bool(current_decision(signed, inspection(lab, 'Visual Inspection', requirement, condition), set())['decision']) is valid
    assert client.post(CONFIRM, json=request).status_code == 404
    with lab['factory']() as session:
        assert json.loads(session.query(ResultsWorksheetRevisionModel).one().payload_json) == signed
