"""Real project-locked requests in the disposable report fixture."""
from uuid import uuid4

import pytest

from backend.api.routes_local_identity import get_profile_service
from backend.application.project_library.automatic_snapshot import AutomaticPortableSnapshotService, AutomaticSnapshotResult
from backend.infrastructure.storage.models import ProjectModel
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixCellModel, ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel,
    ConfirmedMatrixStepTextOverrideModel,
)
from backend.infrastructure.storage.models_report_authoring import ResultsWorksheetRevisionModel
from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_results_worksheet import PLAN
from tests.integration.test_worksheet_drafts import DRAFTS, RECOVER, confirm, edit

BATCH = PLAN + '/batch'


def leader(lab, name='Test Owner'):
    get_profile_service(lab['settings']).save(name)


def scope(lab):
    with lab['factory']() as db:
        db.get(ConfirmedMatrixCellModel, 'cmc-cmv-1-1').cell_value = '1,10(a),10(b)'
        db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1').requirement = 'No damage'
        db.commit()
    return ok(lab['client'].get(RECOVER))['review_token']


def prepare(token, action='suggest', steps=('1', '10(a)', '10(b)'), version=0):
    return dict(action=action, batch_id=str(uuid4()), review_token=token,
                rows=[edit(version, step_token=step, result='No damage', observation='No damage',
                           observation_mode='result') for step in steps],
                **({'confirmed_by': 'Test Owner'} if action == 'confirm' else {}))


def count(lab):
    with lab['factory']() as db:
        return db.query(ResultsWorksheetRevisionModel).count(), db.get(ProjectModel, 'P1').registry_revision


@pytest.mark.parametrize('action', ['save', 'suggest', 'confirm', 'accept', 'revoke', 'remove', 'undo'])
def test_retired_batch_actions_do_not_change_records_or_done(lab, action):
    client = lab['client']
    token = scope(lab)
    leader(lab)
    before = count(lab)
    assert client.post(BATCH, json=prepare(token, action)).status_code == 404
    assert count(lab) == before
    assert not ok(client.get(RECOVER))['rows']
    progress = ok(client.get(PLAN + '/tested', params={'matrix_id': 'cmv-1'}))
    assert progress['revision'] == 0


def test_autosave_is_atomic_under_storage_failure_and_supports_single_row_replay(lab):
    from sqlalchemy import event
    client = lab['client']
    token = scope(lab)
    command = prepare(token, 'save')['rows'][0]
    with lab['factory']() as db:
        engine = db.get_bind()

    def fail_after_insert(connection, cursor, statement, parameters, context, many):
        if 'insert into results_worksheet_revisions' in statement.lower():
            raise OSError('Simulated local disk error')
    event.listen(engine, 'after_cursor_execute', fail_after_insert)
    try:
        assert client.post(DRAFTS, json=command).status_code == 503
    finally:
        event.remove(engine, 'after_cursor_execute', fail_after_insert)
    assert not count(lab)[0]
    reply = ok(client.post(DRAFTS, json=command))
    assert reply['current_execution'] and not reply['decision']
    assert ok(client.post(DRAFTS, json=command)) == reply
    assert count(lab)[0] == 1


def test_snapshot_failure_is_post_commit_and_retry_only_refreshes_snapshot(lab, monkeypatch):
    client = lab['client']
    token = scope(lab)
    command = prepare(token, 'save')['rows'][0]
    outcomes = iter(['failed', 'updated'])
    monkeypatch.setattr(AutomaticPortableSnapshotService, 'refresh',
                        lambda *a, **kw: AutomaticSnapshotResult(next(outcomes)))
    reply = ok(client.post(DRAFTS, json=command))
    assert reply.pop('snapshot_failed') and reply['version'] == 1
    committed = count(lab)
    assert ok(client.post(PLAN + '/snapshot-retry')) == {'snapshot_failed': False}
    assert count(lab) == committed
    assert ok(client.get(RECOVER))['rows'] == [reply]


def test_lost_acknowledgement_during_repair_does_not_republish_current_snapshot(lab, monkeypatch):
    from backend.infrastructure.project_library.portability import ProjectPortability
    from backend.infrastructure.storage.repositories.project_library import ProjectLibraryRepository

    token = scope(lab)
    client = lab['client']
    # Only the snapshot boundary is substituted. All writes use the registered routes.
    monkeypatch.setattr(ProjectLibraryRepository, 'member_for_project', lambda *a: {'project_id': 'P1'})
    monkeypatch.setattr(ProjectLibraryRepository, 'workspace', lambda *a: True)
    calls = []

    def refresh(*args, **kwargs):
        calls.append(count(lab))
        return AutomaticSnapshotResult('failed' if len(calls) == 1 else 'updated')

    monkeypatch.setattr(AutomaticPortableSnapshotService, 'refresh', refresh)
    monkeypatch.setattr(ProjectPortability, 'status', lambda *a: {'status': 'current' if len(calls) > 1 else 'stale'})
    command = prepare(token, 'save')['rows'][0]
    reply = ok(client.post(DRAFTS, json=command))
    assert reply['snapshot_failed'] and ok(client.post(DRAFTS, json=command)) == reply
    assert len(calls) == 1
    for _ in range(2):
        assert ok(client.post(PLAN + '/snapshot-retry')) == {'snapshot_failed': False}
    assert len(calls) == 2 and calls[0] == calls[1] == count(lab)


def _set_inspection_context(lab, field, text):
    # Simulate current Matrix facts for already-signed rows in this disposable project only.
    with lab['factory']() as db:
        if field == 'sample_note':
            db.get(ConfirmedMatrixGroupModel, 'cmg-cmv-1-1').sample_note = text
        elif field == 'description':
            for sequence, suffix in ((1, ''), (10, '(a)'), (10, '(b)')):
                db.add(ConfirmedMatrixStepTextOverrideModel(
                    confirmed_matrix_id='cmv-1', confirmed_group_id='cmg-cmv-1-1',
                    confirmed_row_id='cmr-cmv-1-1', step_sequence=sequence,
                    step_suffix_note=suffix, description=text,
                ))
        else:
            setattr(db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1'), field, text)
        db.commit()


@pytest.mark.parametrize('field,text', [
    ('sample_note', '未测'), ('sample_note', '未完成'),
    ('sample_note', 'Not tested'), ('sample_note', 'Test not performed'),
    ('sample_note', 'To be tested'),
    ('condition', '未执行测试'), ('description', '6/7 pcs tested'), ('method', 'Not tested'),
])
def test_incomplete_matrix_context_blocks_new_and_recovered_verdicts(lab, field, text):
    client = lab['client']
    leader(lab)
    scope(lab)
    passed = confirm(confirmed_by='Test Owner', result='No damage', observation='No damage')
    signed = seed_signed(lab, passed)
    assert signed['decision']['outcome'] == 'pass'
    _set_inspection_context(lab, field, text)
    plan = ok(client.get(PLAN))
    rows = plan['groups'][0]['rows']
    assert all(r['qualitative'] and not r.get('normal_result') for r in rows)
    recovered = ok(client.get(RECOVER))
    old, = recovered['rows']
    assert old['decision'] is None and old['historical_decision']['outcome'] == 'pass'
    assert old['historical_decision']['reviewed_scope'] == signed['reviewed_scope']
    assert all(r[field] == text and r['execution_issue'] for r in rows)
    assert count(lab)[0] == 1 and not lab['writer'].reports
