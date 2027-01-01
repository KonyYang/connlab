"""Management actions never substitute for the actual execution or engineering record."""
from uuid import uuid4

import pytest

from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_workspace_progress import STATUS, check, seven, exclude
from tests.integration.test_worksheet_tested import GROUP, TESTED, PROGRESS, group_command, command

MANAGE = '/api/local-identity/projects/P1/group-management'


def proposal(client, action, tokens=(), **values):
    view = ok(client.get(STATUS))
    group_id = values.pop('group_id', GROUP)
    group = next(g for g in view['groups'] if g['group_id'] == group_id)
    current = group['management']
    steps = [dict(row_id=row['row_id'], step_token=row['step_token'],
                  **({'retest_id': row['retest_id']} if row.get('retest_id') else {}))
             for row in group['steps'] if row['step_token'] in tokens]
    return dict(action=action, request_id=str(uuid4()), matrix_id=view['confirmed_matrix_id'],
                group_id=group_id, revision=current['revision'], scope=current['scope'], steps=steps) | values


def manage(client, action, tokens=(), **values):
    return ok(client.post(MANAGE, json=proposal(client, action, tokens, **values)))


def test_hold_preserves_backfill_and_rejects_stale_bulk_then_resumes_from_facts(lab):
    client = seven(lab)
    old = group_command(client, 0)
    change = proposal(client, 'hold', reason='Awaiting samples')
    held = ok(client.post(MANAGE, json=change))
    assert held['groups'][0]['status'] == 'on_hold'
    assert held['revision'] == 0 and held['summary']['on_hold'] == 1
    assert client.post(TESTED, json=old).status_code == 409
    assert all(r['skip_next'] for r in ok(client.get(PROGRESS))['rows'] if r['group_id'] == GROUP)
    ok(client.post(TESTED, json=group_command(client, 0)))
    group = check(client)
    assert group['summary']['tested'] == 7 and not group['completed'] and group['status'] == 'on_hold'
    manage(client, 'resume')
    group = check(client)
    assert group['completed'] and not group['passed']
    again = ok(client.post(MANAGE, json=change))
    history = again['groups'][0]['management']['history']
    assert [e['action'] for e in history] == ['hold', 'resume']
    assert history[0]['actor'] == 'Engineer' and history[0]['reason'] == 'Awaiting samples'
    assert client.post(MANAGE, json=change | dict(reason='Equipment issue')).status_code == 409


def test_retest_rounds_are_selective_and_keep_the_original_seven(lab):
    client = seven(lab)
    original = ok(client.post(TESTED, json=group_command(client, 0)))
    group = manage(client, 'request', ['2', '4', '6'], reason='Customer request')['groups'][0]
    assert not group['completed'] and group['status'] == 'retest_required'
    assert group['summary']['tested'] == group['summary']['applicable'] == 7
    assert client.post(MANAGE, json=proposal(client, 'request', ['4'], reason='Duplicate')).status_code == 409
    stale = proposal(client, 'complete', ['2'])
    manage(client, 'hold', reason='Equipment issue')
    assert client.post(MANAGE, json=stale).status_code == 409
    assert client.post(MANAGE, json=proposal(client, 'complete', ['2'])).status_code == 422
    assert manage(client, 'resume')['groups'][0]['status'] == 'retest_required'
    group = manage(client, 'complete', ['2'])['groups'][0]
    assert len(group['management']['pending']) == 2
    stopped = manage(client, 'stop', reason='Customer cancellation', confirmed=True)
    assert stopped['summary']['stopped'] == 1 and stopped['summary']['retest_required'] == 1
    assert not stopped['completed_count'] and stopped['total_count'] == 2
    manage(client, 'cancel', ['4'], reason='Scope confirmed')
    assert manage(client, 'reopen', reason='Continue')['groups'][0]['status'] == 'retest_required'
    assert manage(client, 'complete', ['6'])['groups'][0]['completed']
    second = manage(client, 'request', ['2', '4'], reason='New samples')['groups'][0]
    new = proposal(client, 'complete', ['2'])
    assert new['steps'] != stale['steps']
    assert client.post(MANAGE, json=new | dict(steps=stale['steps'])).status_code == 409
    manage(client, 'cancel', ['2', '4'], reason='Withdrawn')
    assert check(client)['completed'] and not second['completed']
    current = ok(client.get(PROGRESS))
    assert current['revision'] == original['revision'] == 1
    assert [r['state'] for r in current['rows']] == [r['state'] for r in original['rows']]


def test_historical_retest_requires_verification_never_invents_tested(lab):
    client = seven(lab)
    key = check(client)['group_key']
    url = STATUS + '/' + key
    ok(client.put(url, json=dict(confirmed_matrix_id='cmv-1', completed=True)))
    change = proposal(client, 'request', ['4'], reason='Audit')
    assert client.post(MANAGE, json=change).status_code == 422
    ok(client.post(MANAGE, json=change | dict(confirmed=True)))
    for note in ['Keep separate', '']:
        status = ok(client.put(url, json=dict(confirmed_matrix_id='cmv-1', description=note)))
        assert not status['completed_count'] and status['summary']['retest_required'] == 1
    manage(client, 'complete', ['4'])
    result = check(client)
    assert result['historical'] and result['summary']['tested'] == 0


def test_reasons_and_guarded_stop_with_backfill(lab):
    client = seven(lab)
    assert client.post(MANAGE, json=proposal(client, 'hold', reason='Other')).status_code == 422
    assert client.post(MANAGE, json=proposal(client, 'stop', reason='Sample damage')).status_code == 422
    manage(client, 'hold', reason='Other', detail='Repair fixture')
    manage(client, 'stop', reason='Sample damage', confirmed=True)
    ok(client.post(TESTED, json=command(0, token='1')))
    assert check(client)['status'] == 'stopped'
    assert manage(client, 'reopen', reason='Replacements')['groups'][0]['status'] == 'in_progress'
    assert client.post(MANAGE, json=proposal(client, 'request', ['2'], reason='Never tested')).status_code == 409
    exclude(lab)
    assert client.post(MANAGE, json=proposal(client, 'request', ['7'], reason='Excluded')).status_code == 409
    manage(client, 'request', ['1'], reason='Check damage')
    manage(client, 'hold', reason='Customer request')
    assert manage(client, 'complete', ['1'], confirmed=True)['groups'][0]['status'] == 'on_hold'
    assert manage(client, 'resume')['groups'][0]['status'] == 'in_progress'


@pytest.mark.parametrize('family,field,value', [('rows', 'method', 'different method'),
                                                ('groups', 'sample_quantity_expression', '13'),
                                                ('rows', 'requirement', 'No damage')])
@pytest.mark.parametrize('legacy', [False, True], ids=['current', 'legacy'])
def test_scope_changes_never_reactivate_hold_and_history_remains_visible(tmp_path, family, field, value, legacy):
    from backend.api.main import app
    from backend.api.dependencies import get_settings
    from backend.api.routes_local_identity import get_profile_service
    from tests.integration.test_group_completion_api import _client, _confirm_group
    from tests.integration.test_matrix_editor_session_api import _legacy_first_confirmation

    client, engine, factory = _client(tmp_path)
    try:
        _confirm_group(client, tmp_path)
        if legacy:
            _legacy_first_confirmation(factory)
        get_profile_service(app.dependency_overrides[get_settings]()).save('Engineer')
        first = ok(client.get(STATUS))['groups'][0]
        retest = field == 'requirement'
        if retest:
            row = first['steps'][0]
            ok(client.post(TESTED, json=command(0, token=row['step_token'], row_id=row['row_id'],
                           group_id=first['group_id'], matrix_id=ok(client.get(STATUS))['confirmed_matrix_id'])))
            manage(client, 'request', [row['step_token']], group_id=first['group_id'], reason='Recheck')
        else:
            manage(client, 'hold', group_id=first['group_id'], reason='Customer request')
        before = ok(client.get(STATUS))['groups'][0]
        # Legacy plans can keep the historical scope. A single plan must not detach active records.
        for i in (range(3) if legacy else [1]):
            revision = ok(client.post('/api/projects/P1/matrix-revisions'))
            draft = revision['record']['project_matrix_draft_id']
            if i == 1:
                original = revision[family][0][field]
                revision[family][0][field] = value
            if i == 2:
                revision[family][0][field] = original
            endpoint = '/api/projects/P1/matrix-drafts/' + draft
            ok(client.put(endpoint, json=dict(post_test_buffer_days='0', planned_test_start_date='2026-06-02',
               planned_test_complete_date='2026-06-04', estimated_completion_date=f'2026-06-0{i+5}',
               groups=revision['groups'], rows=revision['rows'], cells=revision['cells'])))
            response = client.post(endpoint + '/confirm-revision', json=dict(confirmed_by='owner', superseded_reason='Review'))
            if not legacy:
                assert response.status_code == 409 and 'retests' in response.text
                assert ok(client.get(STATUS))['groups'][0] == before
                return
            ok(response)
            group = ok(client.get(STATUS))['groups'][0]
            expected = 'retest_required' if retest else 'on_hold'
            assert group['status'] == (expected if not i else 'review_required')
            if not i and retest:
                matrix = ok(client.get(STATUS))['confirmed_matrix_id']
                current = ok(client.get(TESTED + '?matrix_id=' + matrix))['rows'][0]
                assert current['state'] == 'unknown' and current['skip_next']
            assert len(group['management']['history']) == 1
        reviewed = manage(client, 'resolve', group_id=group['group_id'], reason='Scope ended', confirmed=True)
        assert not reviewed['management_review']
        assert reviewed['groups'][0]['status'] == 'unknown'
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_management_write_rollback_snapshot_retry_and_concurrent_requests(lab, monkeypatch, tmp_path, caplog):
    import io
    import logging
    import zipfile
    from sqlalchemy import event
    from backend.application.project_library.automatic_snapshot import AutomaticPortableSnapshotService, AutomaticSnapshotResult
    client = seven(lab)
    request = proposal(client, 'hold', reason='Failure investigation')
    stale = proposal(client, 'stop', reason='Customer cancellation', confirmed=True)
    other = ok(client.get(STATUS))['groups'][1]['group_id']
    second = proposal(client, 'hold', group_id=other, reason='Awaiting equipment')
    engine = lab['factory'].kw['bind']

    def interrupt(_conn, _cursor, sql, *_):
        if 'INSERT INTO group_management_events' in sql:
            raise OSError('Simulated disk failure')

    logs = tmp_path / 'isolated_logs'
    logs.mkdir()
    monkeypatch.setattr('backend.api.routes_diagnostics.log_destination', lambda: (logs, None))
    caplog.set_level(logging.INFO, logger='connlab.operations')
    request['detail'] = 'PRIVATE_TEST_REASON'
    event.listen(engine, 'after_cursor_execute', interrupt)
    try:
        assert client.post(MANAGE, json=request).status_code == 503
    finally:
        event.remove(engine, 'after_cursor_execute', interrupt)
    messages = [r.getMessage() for r in caplog.records if r.name == 'connlab.operations']
    (logs / 'connlab.log').write_text('\n'.join(messages), encoding='utf-8')
    with zipfile.ZipFile(io.BytesIO(client.get('/api/support/diagnostics').content)) as archive:
        text = archive.read('logs/connlab.log').decode('utf-8')
        assert all(s in text for s in ('group_management_hold', 'append_management_event', 'OSError'))
        assert 'PRIVATE_TEST_REASON' not in text and 'Simulated disk failure' not in text
    assert not ok(client.get(STATUS))['management_revision']
    monkeypatch.setattr(AutomaticPortableSnapshotService, 'refresh', lambda *a, **k: AutomaticSnapshotResult('failed'))
    assert ok(client.post(MANAGE, json=request))['snapshot_failed']
    assert ok(client.post(MANAGE, json=request))['management_revision'] == 1
    assert client.post(MANAGE, json=stale).status_code == 409
    assert ok(client.post(MANAGE, json=second))['summary']['on_hold'] == 2


@pytest.mark.parametrize('protected', ['closed', 'submitted', 'issued', 'history'])
def test_existing_write_guards_also_protect_group_events(lab, protected):
    from dataclasses import replace
    from backend.infrastructure.storage.models import ProjectModel
    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
    from backend.infrastructure.storage.repositories.public_folder_workflow import PublicFolderWorkflowRepository

    client = seven(lab)
    request = proposal(client, 'hold', reason='Customer request')
    with lab['factory']() as session:
        if protected == 'issued':
            repo = ReportAuthoringRepository(session)
            previous = repo.get('P1')
            delivery = dict(status='completed', scope={'kind': 'final'}, formal_release=True)
            repo.save_durable(replace(previous, delivery=delivery), previous.revision)
        elif protected == 'submitted':
            workflow = PublicFolderWorkflowRepository(session)
            workflow.save_state(replace(workflow.get_state('P1'), sync_locked=True))
        elif protected == 'history':
            session.get(ProjectModel, 'P1').registry_state = 'history'
        else:
            session.get(ProjectModel, 'P1').lifecycle_state = 'closed'
        session.commit()
    assert client.post(MANAGE, json=request).status_code in (409, 423)
    assert not ok(client.get(STATUS))['management_revision']


def test_twelve_group_mix_includes_two_historical_and_excludes_only_na(lab):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import (
        ConfirmedMatrixCellModel as Cell, ConfirmedMatrixGroupModel as Group)
    from backend.infrastructure.storage.models_project_matrix_draft import ProjectMatrixDraftGroupModel as Draft
    from tests.integration.test_worksheet_tested import ROW
    from tests.integration.test_worksheet_drafts import confirm

    client = seven(lab)
    with lab['factory']() as db:
        first = db.get(Group, GROUP)
        base = db.get(Draft, first.draft_group_id)
        original = db.get(Cell, 'cmc-cmv-1-1')
        for i in range(3, 13):
            draft_id, group_id = f'd{i}', f'g{i}'
            data = {c.name: getattr(base, c.name) for c in Draft.__table__.columns}
            data.update(draft_group_id=draft_id, group_order=i, group_key=group_id, group_label=str(i),
                        source_group_snapshot_id=None)
            db.add(Draft(**data))
            db.flush()
            db.add(Group(confirmed_group_id=group_id, confirmed_matrix_id='cmv-1',
                         draft_group_id=draft_id, group_order=i, group_key=group_id,
                         group_label=str(i), sample_quantity_expression='5'))
            db.flush()
            db.add(Cell(confirmed_cell_id=f'c{i}', confirmed_matrix_id='cmv-1', confirmed_row_id=ROW,
                        confirmed_group_id=group_id, draft_group_id=draft_id,
                        draft_row_id=original.draft_row_id, cell_value='1' if i == 11 else '1,2'))
        db.commit()
    groups = ok(client.get(STATUS))['groups']
    for revision, g in enumerate(groups[:4]):
        key = g['group_id']
        bulk = command(revision, group_id=key, scope=ok(client.get(PROGRESS))['scopes'][key])
        ok(client.post(TESTED, json=bulk))
    for i in (5, 6):
        ok(client.put(STATUS + f'/g{i}', json=dict(confirmed_matrix_id='cmv-1', completed=True)))
    for i in (7, 8):
        ok(client.post(TESTED, json=command(i-3, token='1', group_id=f'g{i}')))
    manage(client, 'hold', group_id='g9', reason='Awaiting samples')
    manage(client, 'stop', group_id='g10', reason='Project scope change', confirmed=True)
    seed_signed(lab, confirm(group_id='g11', outcome='not_applicable', result='N/A',
                                        comment='', observation='Customer scope'))
    check(client)
    view = ok(client.get(STATUS))
    assert (view['completed_count'], view['total_count']) == (6, 11)
    assert [view['summary'][k] for k in ('historical', 'on_hold', 'stopped', 'na_groups')] == [2, 1, 1, 1]
    assert view['groups'][-1]['status'] == 'unknown'


def test_old_database_upgrade_twice_and_undo_are_independent_of_exceptions(lab):
    from backend.infrastructure.storage.database import init_db
    from backend.infrastructure.storage.models_group_completion import ManagementEvent

    client = seven(lab)
    step = command(0, token='1')
    saved = ok(client.post(TESTED, json=step))
    engine = lab['factory'].kw['bind']
    ManagementEvent.__table__.drop(engine)  # disposable fixture with pre-W1-C data
    init_db(engine)
    assert ok(client.get(PROGRESS))['rows'] == saved['rows']
    manage(client, 'hold', reason='Awaiting samples')
    init_db(engine)
    undone = ok(client.post(TESTED, json=command(1, 'undo', undo_request_id=step['request_id'])))
    assert undone['management_revision'] == 1 and check(client)['status'] == 'on_hold'
    assert check(client)['summary']['tested'] == 0


def test_suffixes_sharing_a_row_and_similar_group_labels_do_not_alias(lab):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixGroupModel
    from tests.integration.test_worksheet_batch import leader, scope
    scope(lab)
    leader(lab)
    client = lab['client']
    with lab['factory']() as db:
        for g in db.query(ConfirmedMatrixGroupModel).all():
            g.group_label = '6a' if g.confirmed_group_id == GROUP else '6b'
        db.commit()
    ok(client.post(TESTED, json=group_command(client, 0)))
    manage(client, 'request', ['10(a)', '10(b)'], reason='Customer request')
    finish = proposal(client, 'complete', ['10(a)'])
    view = ok(client.get(STATUS))
    other = view['groups'][1]['group_id']
    forged = proposal(client, 'request', group_id=other, reason='Wrong group')
    assert client.post(MANAGE, json=forged | dict(steps=finish['steps'])).status_code == 409
    view = ok(client.post(MANAGE, json=finish))
    assert [s['step_token'] for s in view['groups'][0]['management']['pending']] == ['10(b)']
    assert view['groups'][1]['management']['revision'] == 0


def test_unlinked_split_and_merge_must_not_move_hold_to_another_group(lab):
    from dataclasses import replace
    from backend.api.dependencies import _group_completion
    client = seven(lab)
    manage(client, 'hold', reason='Customer request')
    with lab['factory']() as db:
        service = _group_completion(db)
        original = service.matrices.get_active_by_project('P1')
        first, second = original.groups
        for groups in (
            tuple(replace(g, draft_group_id='split-' + g.draft_group_id,
                          source_group_snapshot_id=first.source_group_snapshot_id) for g in original.groups),
            (replace(second, group_label=first.group_label, group_key=first.group_key),),
        ):
            revised = replace(original, groups=groups, version=replace(original.version, confirmed_revision=2),
                              cells=tuple(c for c in original.cells if any(
                                  c.confirmed_group_id == g.confirmed_group_id for g in groups)))

            class ChangedMatrices:
                def get_active_by_project(self, project_id):
                    return revised

                def list_by_project(self, project_id):
                    return original, revised

            service.matrices = ChangedMatrices()
            view = service.read('P1')
            assert view['management_review'] and len(view['unlinked_history']) == 1
            assert not view['summary']['on_hold']


@pytest.mark.parametrize('same_group', [True, False])
def test_simultaneous_windows_serialize_and_recheck_only_the_affected_group(lab, same_group):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    client = seven(lab)
    first = proposal(client, 'hold', reason='Awaiting samples')
    second = proposal(client, 'stop', confirmed=True, reason='Sample damage',
                      group_id=GROUP if same_group else ok(client.get(STATUS))['groups'][1]['group_id'])
    sync = Barrier(2)

    def submit(request):
        sync.wait(timeout=10)
        response = client.post(MANAGE, json=request)
        # The existing project file lock is deliberately nonblocking. Replaying
        # the exact request after a busy response must still recheck group scope.
        detail = response.json().get('detail')
        if isinstance(detail, dict) and detail.get('code') == 'project_registry_busy':
            return response.status_code, request
        return response.status_code, None

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(submit, [first, second]))
    codes = [client.post(MANAGE, json=retry).status_code if retry else code for code, retry in responses]
    assert sorted(codes) == ([200, 409] if same_group else [200, 200])
    assert ok(client.get(STATUS))['management_revision'] == (1 if same_group else 2)


def test_management_prefers_current_session_over_the_profile(lab):
    from fastapi.testclient import TestClient
    from backend.api.main import app
    from tests.integration.test_local_identity_api import HEADERS, USER

    seven(lab)
    with TestClient(app, base_url=HEADERS['Origin'], client=('127.0.0.1', 4321)) as client:
        signed_in = ok(client.post('/api/local-identity/register', headers=HEADERS, json=USER))
        assert signed_in['user']['display_name'] == 'Alice'
        change = proposal(client, 'hold', reason='Awaiting samples')
        assert client.post(MANAGE, json=change).status_code == 403
        view = ok(client.post(MANAGE, headers=HEADERS, json=change))
        entry = view['groups'][0]['management']['history'][0]
        assert entry['actor_source'] == 'session' and entry['actor'] == 'Alice'
        ok(client.post('/api/local-identity/logout', headers=HEADERS, json={}))
        restored = manage(client, 'resume')
        history = restored['groups'][0]['management']['history']
        assert history[0] == entry and history[1]['actor'] == 'Engineer'


def test_new_manual_word_failure_survives_a_retested_previous_fail(lab):
    from backend.api.routes_local_identity import get_profile_service
    from tests.integration.test_status_evidence import Document, evidence, key, original, sync
    from tests.integration.test_worksheet_adoption import WORD, confirm, adopt, command as adoption

    client = lab['client']
    get_profile_service(lab['settings']).save('Engineer')
    path = original(lab)
    failed = dict(result='Broken lock', observation='Broken lock', outcome='fail', comment='Fail')
    ok(client.post(TESTED, json=group_command(client, 0)))
    seed_signed(lab, confirm(**failed, basis=ok(client.get(WORD))['basis']))
    assert ok(adopt(client, adoption(client)))['saved'] == 1
    manage(client, 'request', ['1'], reason='Check fracture')
    manage(client, 'complete', ['1'])
    first = evidence(lab)[key()]
    assert first['previous_fail'] and not first['reported_fail']
    doc = Document(path)
    cells = next(t for t in doc.tables if len(t.columns) == 6).rows[1].cells
    cells[4].text, cells[5].text = 'New retest result, latch fractured', 'Fail, fresh fracture'
    doc.save(path)
    sync(client)
    updated = evidence(lab)[key()]
    assert updated['reported_fail'] and updated['previous_fail'] and not updated['verified_fail']


def test_corrupt_history_is_not_treated_as_empty_or_allowed_to_break_projects(lab):
    import json
    from backend.infrastructure.storage.models_group_completion import ManagementEvent

    client = seven(lab)
    manage(client, 'hold', reason='Awaiting samples')
    resume = proposal(client, 'resume')
    with lab['factory']() as session:
        record = session.get(ManagementEvent, ('P1', 1))
        record.payload_json = json.dumps(json.loads(record.payload_json) | {'reason': 'Equipment issue'})
        session.commit()
    registry = ok(client.get('/api/projects/registry'))
    project = next(r for r in registry if r['project_id'] == 'P1')
    assert project['test_progress']['management_review'] and not project['completed_group_count']
    assert client.get(STATUS).status_code == 409
    assert client.post(MANAGE, json=resume).status_code in (409, 422)
