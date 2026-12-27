"""Retest time limits at the API boundary, with isolated SQL and a controlled management clock."""
import io
import logging
from uuid import uuid4
import zipfile

import pytest

from backend.api import dependencies
from backend.infrastructure.storage.models_group_completion import ManagementEvent
from tests.integration.test_group_management import MANAGE, manage, proposal
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_workspace_progress import STATUS, seven
from tests.integration.test_worksheet_tested import PROGRESS, TESTED, command, group_command


@pytest.fixture
def clock(monkeypatch):
    now = ['2026-12-27T01:15:02.615944+00:00']
    original = dependencies._group_completion

    def service(*args, **kwargs):
        instance = original(*args, **kwargs)
        instance.clock = lambda: now[0]
        return instance

    monkeypatch.setattr(dependencies, '_group_completion', service)

    def advance(time):
        now[0] = f'2026-12-27T{time}+00:00'

    return advance


@pytest.fixture
def tested(lab, clock):
    client = seven(lab)
    ok(client.post(TESTED, json=group_command(client, 0)))
    return client


def records(lab):
    with lab['factory']() as db:
        return [e.payload_json for e in db.query(ManagementEvent).order_by(ManagementEvent.sequence)]


@pytest.mark.parametrize('mode', ['hold', 'stop'])
def test_second_round_time_conflict_rejects_whole_batch_then_accepts_correction(lab, tested, clock, mode):
    client = tested
    manage(client, 'request', ['4'], reason='Check')
    first = manage(client, 'complete', ['4'])['groups'][0]['management']['history'][-1]
    clock('01:20:00')
    manage(client, 'request', ['2', '4'], reason='Second round')
    clock('01:26:00')
    manage(client, mode, reason='Customer request' if mode == 'hold' else 'Sample damage', confirmed=True)
    before = ok(client.get(STATUS))
    saved = records(lab)
    progress = ok(client.get(PROGRESS))
    change = proposal(client, 'complete', ['2', '4'], confirmed=True, occurred_at='2026-12-26T09:12:00+08:00')
    assert change['steps'][1]['retest_id'] != first['steps'][0]['retest_id']
    stale = dict(change['steps'][1], retest_id=first['steps'][0]['retest_id'])
    assert client.post(MANAGE, json=change | dict(steps=[stale])).status_code == 409
    result = client.post(MANAGE, json=change)
    assert result.status_code == 422, (result.status_code, result.json().get('management_revision'), len(saved))
    assert 'Step 4' in result.json()['detail'] and 'previous retest' in result.json()['detail']
    assert records(lab) == saved and ok(client.get(STATUS)) == before
    assert ok(client.get(PROGRESS)) == progress

    # Both operations are possible in the same local minute, before the late request was registered.
    corrected = change | dict(occurred_at='2026-12-27T09:15:00+08:00', request_id=str(uuid4()))
    view = ok(client.post(MANAGE, json=corrected))
    group = view['groups'][0]
    assert not group['management']['pending'] and not group['completed']
    assert group['status'] == ('on_hold' if mode == 'hold' else 'stopped')
    assert ok(client.post(MANAGE, json=corrected))['management_revision'] == len(saved) + 1
    assert client.post(MANAGE, json=corrected | dict(occurred_at='2026-12-27T01:16:00Z')).status_code == 409
    assert client.post(MANAGE, json=change).status_code == 409
    assert len(records(lab)) == len(saved) + 1


def test_stop_does_not_reset_hold_and_reopening_preserves_closed_intervals(tested, clock):
    client = tested
    manage(client, 'request', ['4'], reason='Check')
    manage(client, 'hold', reason='Customer request')
    clock('01:30:00')
    manage(client, 'stop', reason='Sample damage', confirmed=True)
    clock('01:34:00')
    change = proposal(client, 'complete', ['4'], confirmed=True, occurred_at='2026-12-27T01:20:00Z')
    assert client.post(MANAGE, json=change).status_code == 422
    manage(client, 'reopen', reason='Replacement')
    clock('01:40:00')
    manage(client, 'hold', reason='Awaiting equipment')
    for time in ['01:20:00', '01:31:00', '01:41:00']:
        change = proposal(client, 'complete', ['4'], confirmed=True, occurred_at=f'2026-12-27T{time}Z')
        assert client.post(MANAGE, json=change).status_code == 422
    manage(client, 'complete', ['4'], confirmed=True, occurred_at='2026-12-27T01:38:00Z')
    assert manage(client, 'resume')['groups'][0]['completed']


@pytest.mark.parametrize('first_time', [None, '2026-12-27T09:17:00+08:00', '2026-12-27T01:17:00Z'])
def test_backfill_at_registration_time_distinguishes_explicit_input(lab, tested, clock, first_time):
    client = tested
    manage(client, 'request', ['2', '4'], reason='First')
    clock('01:17:00')
    manage(client, 'hold', reason='Awaiting equipment')
    manage(client, 'complete', ['2', '4'], confirmed=True, detail='Both verified', occurred_at=first_time)
    clock('01:22:00')
    manage(client, 'resume')
    manage(client, 'request', ['4'], reason='Second')
    clock('01:27:00')
    manage(client, 'hold', reason='Awaiting samples')
    before = records(lab)
    change = proposal(client, 'complete', ['4'], confirmed=True, occurred_at='2026-12-26T09:15:00+08:00')
    result = client.post(MANAGE, json=change)
    if first_time:
        assert result.status_code == 422 and 'Step 4' in result.json()['detail']
        assert records(lab) == before
    else:
        assert not ok(result)['groups'][0]['management']['pending']


def test_three_rounds_use_the_latest_known_time_after_resume(tested, clock):
    client = tested
    manage(client, 'request', ['4'], reason='First')
    manage(client, 'complete', ['4'])
    manage(client, 'request', ['4'], reason='Second')
    clock('01:22:00')
    manage(client, 'hold', reason='Awaiting samples')
    manage(client, 'complete', ['4'], confirmed=True, occurred_at='2026-12-27T09:19:31+08:00')
    clock('01:25:00')
    manage(client, 'resume')
    manage(client, 'request', ['4'], reason='Third')
    clock('01:39:00')
    manage(client, 'hold', reason='Customer request')
    change = proposal(client, 'complete', ['4'], confirmed=True, occurred_at='2026-12-27T01:18:00Z')
    rejected = client.post(MANAGE, json=change)
    assert rejected.status_code == 422 and '09:19:31+08:00' in rejected.json()['detail']
    manage(client, 'complete', ['4'], confirmed=True, occurred_at='2026-12-27T01:28:59Z')
    group = manage(client, 'resume')['groups'][0]
    assert group['completed'] and group['summary']['tested'] == 7
    rounds = [e['steps'][0]['retest_id'] for e in group['management']['history'] if e['action'] == 'complete']
    assert len(set(rounds)) == 3


def test_undated_and_cancelled_rounds_keep_only_the_known_completion_bound(tested, clock):
    client = tested
    manage(client, 'request', ['4'], reason='First')
    manage(client, 'hold', reason='Awaiting equipment')
    manage(client, 'complete', ['4'], confirmed=True, occurred_at='2026-12-27T08:44:20.450+08:00')
    clock('01:25:00')
    manage(client, 'resume')
    manage(client, 'request', ['4'], reason='Second')
    manage(client, 'cancel', ['4'], reason='Withdrawn')
    manage(client, 'request', ['4'], reason='Third')
    manage(client, 'stop', reason='Sample damage', confirmed=True)
    clock('01:40:00')
    manage(client, 'complete', ['4'], confirmed=True)
    clock('01:45:00')
    manage(client, 'reopen', reason='More samples')
    manage(client, 'request', ['4'], reason='Fourth')
    manage(client, 'hold', reason='Equipment issue')
    for when in ('2026-12-27T00:44:20.449Z', '2026-12-26T19:43:00-05:00', '2026-12-27T01:18:00Z'):
        change = proposal(client, 'complete', ['4'], confirmed=True, occurred_at=when)
        assert client.post(MANAGE, json=change).status_code == 422
    # A real completion from before the first pause was recorded late.
    view = manage(client, 'complete', ['4'], confirmed=True, occurred_at='2026-12-26T19:53:00-05:00')
    history = view['groups'][0]['management']['history']
    assert [e['action'] for e in history if e['action'] in ('complete', 'cancel')] == [
        'complete', 'cancel', 'complete', 'complete']


def test_unrelated_tokens_and_groups_are_independent(tested):
    client = tested
    other = ok(client.get(STATUS))['groups'][1]
    key, token = other['group_id'], other['steps'][0]['step_token']
    ok(client.post(TESTED, json=command(1, group_id=key, scope=ok(client.get(PROGRESS))['scopes'][key])))
    manage(client, 'request', [token], reason='Customer')
    manage(client, 'complete', [token])
    for group, step in [(key, token), (None, '7')]:
        target = dict(group_id=group) if group else {}
        manage(client, 'request', [step], reason='Verify', **target)
        manage(client, 'hold', reason='Equipment issue', **target)
        manage(client, 'complete', [step], confirmed=True, occurred_at='2026-12-26T01:15:00Z', **target)


def test_time_error_is_diagnosable_without_private_notes(tested, clock, caplog, tmp_path, monkeypatch):
    logs = tmp_path / 'logs'
    logs.mkdir()
    monkeypatch.setattr('backend.api.routes_diagnostics.log_destination', lambda: (logs, None))
    caplog.set_level(logging.INFO, logger='connlab.operations')
    client = tested
    manage(client, 'request', ['4'], reason='First')
    manage(client, 'complete', ['4'])
    manage(client, 'request', ['4'], reason='Second')
    manage(client, 'hold', reason='Awaiting samples')
    clock('01:30:00')
    change = proposal(client, 'complete', ['4'], confirmed=True, detail='PRIVATE_RETEST_NOTE')
    for when in ('2026-12-26T01:15:00Z', '2026-12-28T00:00:00Z', '2026-12-27T01:16:00Z'):
        assert client.post(MANAGE, json=change | dict(occurred_at=when)).status_code == 422
    messages = [r.getMessage() for r in caplog.records if r.name == 'connlab.operations']
    (logs / 'connlab.log').write_text('\n'.join(messages), encoding='utf-8')
    with zipfile.ZipFile(io.BytesIO(client.get('/api/support/diagnostics').content)) as archive:
        text = archive.read('logs/connlab.log').decode('utf-8')
        assert all(s in text for s in ('group_management_complete', 'check_retest_time',
                                       'RetestBeforePreviousCompletion', 'RetestInFuture', 'RetestDuringRestriction'))
        assert 'PRIVATE_RETEST_NOTE' not in text and 'previous retest' not in text


def test_revised_matrix_carries_only_continuous_step_time_bounds(tmp_path, clock):
    from backend.api.main import app
    from backend.api.routes_local_identity import get_profile_service
    from tests.integration.test_group_completion_api import _client, _confirm_group

    client, engine, _ = _client(tmp_path)
    try:
        matrix = _confirm_group(client, tmp_path)
        get_profile_service(app.dependency_overrides[dependencies.get_settings]()).save('Engineer')
        first = ok(client.get(STATUS))['groups'][0]
        token = first['steps'][0]['step_token']
        target = dict(group_id=first['group_id'])
        ok(client.put(STATUS + '/g1', json=dict(confirmed_matrix_id=matrix, completed=True)))
        manage(client, 'request', [token], reason='First', confirmed=True, **target)
        manage(client, 'complete', [token], **target)
        for index in range(3):
            revision = ok(client.post('/api/projects/P1/matrix-revisions'))
            if index == 1:
                original = revision['rows'][0]['method']
                revision['rows'][0]['method'] = 'Revised procedure'
            if index == 2:
                revision['rows'][0]['method'] = original
            endpoint = '/api/projects/P1/matrix-drafts/' + revision['record']['project_matrix_draft_id']
            ok(client.put(endpoint, json=dict(post_test_buffer_days='0', planned_test_start_date='2026-06-02',
               planned_test_complete_date='2026-06-04', estimated_completion_date=f'2026-06-0{index+5}',
               groups=revision['groups'], rows=revision['rows'], cells=revision['cells'])))
            ok(client.post(endpoint + '/confirm-revision', json=dict(confirmed_by='owner', superseded_reason='Review')))
            if index == 1:
                continue
            view = ok(client.get(STATUS))
            target = dict(group_id=view['groups'][0]['group_id'])
            assert target['group_id'] != first['group_id']
            ok(client.put(STATUS + '/g1', json=dict(confirmed_matrix_id=view['confirmed_matrix_id'], completed=True)))
            manage(client, 'request', [token], reason='Again', confirmed=True, **target)
            manage(client, 'hold', reason='Awaiting samples', **target)
            change = proposal(client, 'complete', [token], confirmed=True, occurred_at='2026-12-25T03:00:00Z', **target)
            result = client.post(MANAGE, json=change)
            if index == 0:
                assert result.status_code == 422 and 'previous retest' in result.json()['detail']
                manage(client, 'resume', **target)
                manage(client, 'cancel', [token], reason='Recheck scope', **target)
            else:
                assert not ok(result)['groups'][0]['management']['pending']
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
