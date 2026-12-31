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


def test_no_word_separate_drafts_replay_and_explicit_confirmation(lab, monkeypatch):
    client = lab['client']
    assert ok(client.get(WORD))['basis'] == 'none'
    recovered = ok(client.get(RECOVER))
    assert recovered.pop('review_token')
    assert len(recovered.pop('merge_token')) == 64
    assert recovered == dict(project_id='P1', matrix_id='cmv-1', editable=True, reason='', rows=[], blocked=[],
                             result_confirmation=True, current_execution=True)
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


def test_preparation_rechecks_late_word_candidates_before_accepting_none(lab):
    from tests.integration.test_live_report import empty
    from tests.integration.test_report_first_entry import begin

    folder, _ = empty(lab)
    client = lab['client']
    begin(client)
    before = _stored(lab)
    assert ok(client.get(WORD))['basis'] == 'none'
    ok(client.post(CONFIRM, json=confirm()))

    path = folder / 'DL-2026-05-001 Qualification Testing Report_Rev_A.docx'
    source = _source('Operator original')
    path.write_bytes(source)
    assert client.post(CONFIRM, json=confirm(1)).status_code == 409
    candidate = ok(client.get(WORD))
    assert candidate['status'] == 'unbound' and candidate['basis'] not in ('none', '')
    assert candidate['groups'][0]['rows'][0][4] == 'Operator original after test'
    baseline = dict(basis=candidate['basis'], base_result='Operator original after test', base_comment='Pass')
    assert ok(client.post(CONFIRM, json=confirm(1, **baseline)))['version'] == 2

    another = path.with_name(path.name.replace('Rev_A', 'Rev_B'))
    another.write_bytes(_source('Other report'))
    for contents in (None, b'unreadable Word candidate'):
        if contents:
            another.write_bytes(contents)
        uncertain = ok(client.get(WORD))
        assert not uncertain['basis'] and not uncertain['groups'] and uncertain['notice']
        assert client.post(CONFIRM, json=confirm(2, **baseline)).status_code == 409
    assert path.read_bytes() == source and _stored(lab) == before


def test_imported_project_original_in_preparation_cannot_be_treated_as_empty(lab):
    from tests.integration.test_live_report import BASE, empty
    from tests.integration.test_report_authoring_api import upload
    from tests.integration.test_report_first_entry import begin

    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    uploaded = ok(upload(lab, revision=state['revision'], content=_source()))
    ok(client.post(BASE + '/base', json=dict(source_id=uploaded['sources'][-1]['source_id'],
                                            expected_revision=uploaded['revision'], confirm_replace=True)))
    before = _stored(lab)
    word = ok(client.get(WORD))
    assert not word['basis'] and not word['groups'] and word['notice']
    assert client.post(CONFIRM, json=confirm()).status_code == 409
    assert _stored(lab) == before and not list(folder.iterdir())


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


def test_draft_and_confirmation_obey_the_project_registry_and_busy_lock(lab):
    from backend.infrastructure.files.generation_journal import GenerationJournal
    from backend.infrastructure.storage.models import ProjectModel

    client = lab['client']
    journal = GenerationJournal(lab['settings'].data_dir / 'project_folder_generation')
    with journal.lock('P1'):
        for url, payload in [(DRAFTS, edit()), (CONFIRM, confirm())]:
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
    for url, payload in [(DRAFTS, edit(1)), (CONFIRM, confirm(1))]:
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


@pytest.mark.parametrize('title,criterion,report,observed,failure', [
    ('Polarisation and coding', CODES, 'No engagement with different codes', '不同编码无法插合', '不同编码可插合'),
    ('Mis-mating', REVERSE, REVERSE, '同编码反向无法插合', '同编码反向可以插合'),
])
def test_inspection_condition_is_preserved_without_inferring_a_verdict(lab, title, criterion, report, observed, failure):
    client = lab['client']
    row = inspection(lab, title, criterion)
    assert row['qualitative'] and row['condition'] == LOAD and row['requirement'] == criterion
    assert len(row['wordings']) == 2
    draft = ok(client.post(DRAFTS, json=edit(result=report, observation=observed)))
    assert draft['decision'] is None
    for field in ('result', 'observation', 'comment'):
        for contradiction in (failure, 'No damage' if field != 'comment' else 'Fail'):
            bad = confirm(1, result=report, observation=observed)
            bad[field] = contradiction
            assert client.post(CONFIRM, json=bad).status_code == 422, bad
    assert ok(client.get(RECOVER))['rows'] == [draft]
    signed = ok(client.post(CONFIRM, json=confirm(1, result=report, observation=observed)))
    assert signed['decision']['outcome'] == 'pass'
    assert client.post(CONFIRM, json=confirm(2, outcome='fail', result=report, observation=observed,
                                             comment='Fail')).status_code == 422
    assert ok(client.get(RECOVER))['rows'] == [signed]
    for version, (outcome, value) in enumerate([('fail', failure), ('pending', 'Only part of the samples checked'),
                                                ('not_applicable', 'Excluded by customer scope')], 2):
        saved = ok(client.post(CONFIRM, json=confirm(version, outcome=outcome, observation=value, comment='',
                                                   result=failure if outcome == 'fail' else '')))
        assert saved['decision']['outcome'] == outcome
    assert not lab['writer'].reports and not _stored(lab).revision


@pytest.mark.parametrize('title,criterion,condition', [
    # 031 manual draft has a second, dielectric criterion.
    ('Polarization and coding', CODES + ',1500 VDC no breakdown or flashover', '100N, Keep 6 second'),
    ('Mis-mating', REVERSE + ' and insulation resistance ≥ 100 MΩ', LOAD),
    ('Mis-mating', REVERSE, '80N max, Keep 6 second; DWV'),
    ('Mis-mating', CODES, LOAD),
    ('Mis-mating', 'No damage', LOAD),
    ('Polarization and coding', 'TBD', LOAD),
    ('Mating/Withdraw force', 'Mating force ≤120 N; Withdraw force ≥200 N', '50mm/min'),
    ('Connector Retention Force', '≥330N', '25mm/min'),
    ('LLCR', 'Initial ≤0.2mΩ; After ≤0.35mΩ', '20mV'),
])
def test_incomplete_or_specialist_steps_cannot_use_the_observation_route(lab, title, criterion, condition):
    client = lab['client']
    row = inspection(lab, title, criterion, condition)
    assert not row['qualitative'] and not row.get('wordings')
    assert client.post(CONFIRM, json=confirm(observation='No engagement', result='No engagement')).status_code == 422
    assert not ok(client.get(RECOVER))['rows']


def test_legacy_signature_is_rechecked_on_recovery_and_unchanged_save(lab):
    from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel

    client = lab['client']
    inspection(lab, 'Mis-mating', REVERSE, '')
    request = edit(result='No damage', observation='No damage')
    saved = ok(client.post(DRAFTS, json=request))
    # Emulate a row accepted by the older, title-based validator, in the fixture database only.
    with lab['factory']() as session:
        record = session.query(ResultsWorksheetRevisionModel).one()
        previous = dict(saved, decision=dict(confirmed_by='Earlier engineer', confirmed_at='2026-12-15', outcome='pass'))
        record.payload_json = json.dumps(previous)
        session.commit()
    assert ok(client.get(RECOVER))['rows'] == [saved]
    assert ok(client.post(DRAFTS, json=edit(1, result='No damage', observation='No damage'))) == saved
    assert client.post(CONFIRM, json=confirm(1, result='No damage', observation='No damage')).status_code == 422
    with lab['factory']() as session:
        assert json.loads(session.query(ResultsWorksheetRevisionModel).one().payload_json) == previous


def test_applied_load_in_a_visual_step_requires_a_consistent_comment(lab):
    client = lab['client']
    condition = 'Apply a force of 80 N for 6 s'
    row = inspection(lab, 'Visual inspection', 'No damage', condition)
    assert row['qualitative']
    assert client.post(CONFIRM, json=confirm(comment='Pass, 100 N, 2 seconds')).status_code == 422
    assert row['condition'] == condition
    assert ok(client.post(CONFIRM, json=confirm(comment='Pass, 80N for 6s')))['decision']['outcome'] == 'pass'


# Exercise the HTTP schema, service and recovery projection together. A newer
# validator may hide an old signature, never overwrite its source revision.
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
    response = client.post(CONFIRM, json=request)
    rows = ok(client.get(RECOVER))['rows']
    assert (response.status_code, [r['decision']['outcome'] for r in rows]) == (422, [])
    draft = {k: v for k, v in request.items() if k not in ('confirmed_by', 'outcome')}
    unsig = ok(client.post(DRAFTS, json=draft))
    assert unsig['decision'] is None
    previous = dict(unsig, decision=dict(confirmed_by='Prior', confirmed_at='2026-12-15', outcome=request['outcome']))
    with lab['factory']() as session:
        session.query(ResultsWorksheetRevisionModel).one().payload_json = json.dumps(previous)
        session.commit()
    assert ok(client.get(RECOVER))['rows'] == [unsig]
    assert ok(client.post(DRAFTS, json=draft)) == unsig
    with lab['factory']() as session:
        assert json.loads(session.query(ResultsWorksheetRevisionModel).one().payload_json) == previous


def test_factual_observations_allow_approved_report_phrasing_and_complete_coverage(lab):
    client = lab['client']
    inspection(lab, 'Mis-mating', REVERSE)
    row = ok(client.post(CONFIRM, json=confirm(result=REVERSE, observation='No reverse engagement.',
                                               comment='Pass, 7/7 pcs tested')))
    assert row['decision']['outcome'] == 'pass'
    assert ok(client.get(RECOVER))['rows'] == [row]
    for version, outcome, note in [(1, 'pending', 'Previous report: Pass, retest requested'),
                                   (2, 'not_applicable', 'Reference only: Fail in the earlier qualification')]:
        row = ok(client.post(CONFIRM, json=confirm(version, result='', observation='Scope under review',
                                                   outcome=outcome, comment=note)))
        assert row['decision']['outcome'] == outcome
        assert ok(client.get(RECOVER))['rows'] == [row]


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
    signed = ok(client.post(CONFIRM, json=request))
    assert signed['decision']['outcome'] == outcome
    # Reproduce the legacy payload, not the new condition-bound signature.
    signed.pop('reviewed_scope')
    with lab['factory']() as session:
        session.query(ResultsWorksheetRevisionModel).one().payload_json = json.dumps(signed)
        session.commit()
    row = inspection(lab, 'Visual Inspection', requirement, condition)
    assert row['condition'] == condition and not row.get('normal_result')

    expected = signed if valid else dict(signed, decision=None)
    assert ok(client.get(RECOVER))['rows'] == [expected]
    assert ok(client.post(DRAFTS, json=edit(1, **values))) == expected
    replay = client.post(CONFIRM, json=request)
    if valid:
        assert ok(replay) == signed
    else:
        assert replay.status_code == 422
    with lab['factory']() as session:
        assert json.loads(session.query(ResultsWorksheetRevisionModel).one().payload_json) == signed
