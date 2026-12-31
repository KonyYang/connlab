"""A temporary edit or a cancelled check is not evidence of an experiment."""
import pytest

from backend.infrastructure.storage.repositories.current_matrix import enable_current_copy
from tests.integration.test_current_applicability import applicability, counts
from tests.integration.test_current_execution import read
from tests.integration.test_current_matrix_steps import (
    DRAFTS, TESTED, command, confirm_response, edit, editor, ok, publish, snapshot, target,
)


def _empty(step, version=0, **extra):
    return edit(version, **step, current_execution=True, result='', comment='', observation='') | extra


def _change(plan):
    plan['rows'][2].update(condition='500 A')


@pytest.mark.parametrize('action', ['untouched', 'restored', 'unchecked', 'undo', 'blank', 'cleared'])
def test_empty_temperature_can_change_condition_after_reopening(editor, action):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, 'P1')
    initial = snapshot(factory)
    other, step = target(initial, 1), target(initial, 3)
    ok(client.post(TESTED, json=command(0, **other, current_execution=True)))
    if action == 'restored':
        ok(client.post(DRAFTS, json=applicability(step)))
        ok(client.post(DRAFTS, json=applicability(step, 1, 'restore')))
    if action in ('unchecked', 'undo'):
        check = command(1, **step, current_execution=True)
        ok(client.post(TESTED, json=check))
        cancel = command(2, 'clear', **step) if action == 'unchecked' else command(
            2, 'undo', matrix_id=step['matrix_id'], group_id=step['group_id'], undo_request_id=check['request_id'])
        ok(client.post(TESTED, json=dict(cancel, current_execution=True)))
    if action == 'blank':
        ok(client.post(DRAFTS, json=_empty(step)))
    if action == 'cleared':
        ok(client.post(DRAFTS, json=_empty(step, result='20', comment='Pending', comment_edited=True)))
        ok(client.post(DRAFTS, json=_empty(step, 1, comment_edited=True)))
    before, _ = read(client, initial)
    publish(client, _change)
    plan = snapshot(factory)
    assert plan.rows[2].condition == '500 A'
    assert target(plan, 3)['row_id'] != step['row_id']
    after, rows = read(client, plan)
    assert before['revision'] == after['revision']
    counts(client, plan, (3, 1, 0))
    assert [(r['result'], r['comment']) for r in rows if r['step_token'] == '1'] == [('No detriment', 'Pass')]
    for row in rows:
        if row['step_token'] == '3':
            assert not row.get('excluded_from_execution')
            assert not (row['result'] or row['comment'] or row['observation'])
    if action == 'cleared':
        current, = [row for row in rows if row['step_token'] == '3']
        assert current['body_fields'] == {'result': 'clear', 'comment': 'clear'}
    assert client.post(TESTED, json=command(before['revision'], **step, current_execution=True)).status_code == 409
    assert client.post(DRAFTS, json=_empty(step, result='33')).status_code == 409
    publish(client, lambda d: d['rows'][2].update(condition='450 A'))
    again = snapshot(factory)
    assert client.post(TESTED, json=command(before['revision'], **step, current_execution=True)).status_code == 409
    assert client.post(DRAFTS, json=_empty(step, result='19')).status_code == 409
    current = target(again, 3)
    version = next((row['version'] for row in rows if row['step_token'] == '3'), 0)
    ok(client.post(DRAFTS, json=_empty(current, version, result='20')))
    ok(client.post(TESTED, json=command(after['revision'], **current, current_execution=True)))
    counts(client, again, (3, 2, 0))


@pytest.mark.parametrize('fact', ['observation', 'result', 'excluded', 'tested'])
def test_live_step_fact_does_not_follow_a_different_condition(editor, fact):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, 'P1')
    start = snapshot(factory)
    step = target(start, 3)
    if fact == 'tested':
        ok(client.post(TESTED, json=command(0, **step, current_execution=True)))
    else:
        payload = applicability(step) if fact == 'excluded' else _empty(step, **{fact: '20'})
        ok(client.post(DRAFTS, json=payload))
    before = read(client, start)
    assert confirm_response(client, _change).status_code == 409
    assert snapshot(factory) == start
    assert read(client, start) == before
