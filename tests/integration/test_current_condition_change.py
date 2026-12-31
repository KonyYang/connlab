"""Only an explicit choice can move an ordinary observation to a corrected test condition."""
import json

import pytest

from backend.infrastructure.storage.repositories.current_matrix import enable_current_copy
from tests.integration.test_current_matrix_blank_steps import _empty, _change
from tests.integration.test_current_execution import read
from tests.integration.test_current_applicability import applicability, counts
from tests.integration.test_current_matrix_workspace import (
    PREVIEW, _current, cells, enter, generate, publish, render, request, swap_temperature, workspace,
)
from tests.integration.test_current_matrix_steps import (
    DRAFTS, EDITOR, TESTED, command, confirm_response, editor, ok, snapshot, target,
)


def proposal(client):
    first = confirm_response(client, _change)
    assert first.status_code == 409
    detail = first.json()['detail']
    assert detail['code'] == 'matrix_condition_change'
    step, = detail['steps']
    assert '450 A' in step and '500 A' in step
    return json.loads(first.request.content) | {'condition_token': detail['change_token']}


@pytest.mark.parametrize('action', ['correct', 'retest'])
@pytest.mark.parametrize('with_result', [True, False])
def test_recorded_execution_can_be_corrected_or_retested(editor, action, with_result):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, 'P1')
    old = target(snapshot(factory), 3)
    if with_result:
        ok(client.post(DRAFTS, json=_empty(old, result='20', comment='Pending', comment_edited=True)))
    ok(client.post(TESTED, json=command(0, **old, current_execution=True)))
    request = proposal(client)
    assert ok(client.get(EDITOR))['current_plan']
    ok(client.post(EDITOR + '/confirm', json=dict(request, condition_action=action)))
    plan = snapshot(factory)
    new = target(plan, 3)
    assert new['row_id'] != old['row_id'] and plan.rows[2].condition == '500 A'
    progress, rows = read(client, plan)
    step, = [r for r in progress['rows'] if r['step_token'] == '3']
    assert step['effective_tested'] == (action == 'correct')
    if action == 'correct' and with_result:
        assert (rows[0]['result'], rows[0]['comment']) == ('20', 'Pending')
    if action == 'retest':
        assert not (rows[0]['result'] or rows[0]['comment'] or rows[0]['observation'])
        recorded = rows[0]['prior_execution']
        assert recorded['condition'] == '450 A' and recorded['tested_at']
    assert client.post(DRAFTS, json=_empty(old, result='99')).status_code == 409
    version = rows[0]['version'] if rows else 0
    ok(client.post(DRAFTS, json=_empty(new, version, result='25')))
    assert read(client, plan)[1][0]['result'] == '25'


def test_one_condition_decision_covers_the_affected_groups(editor):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, 'P1')

    def second_group(data):
        data['groups'].append(dict(data['groups'][0], draft_group_id='g2', group_key='g2',
                                   group_order=2, group_label='2', source_group_snapshot_id=None))
        data['cells'] += [dict(cell, draft_group_id='g2') for cell in data['cells']]

    publish(client, second_group)
    plan = snapshot(factory)
    values = {}
    for i, group in enumerate(plan.groups):
        key = dict(matrix_id=plan.version.confirmed_matrix_id, group_id=group.confirmed_group_id,
                   row_id=plan.rows[2].confirmed_row_id, step_token='3')
        values[key['group_id']] = str(21 + i)
        ok(client.post(DRAFTS, json=_empty(key, result=values[key['group_id']])))
        ok(client.post(TESTED, json=command(i, **key, current_execution=True)))
    first = confirm_response(client, _change)
    assert first.status_code == 409
    choice = first.json()['detail']
    assert len(choice['steps']) == 2 and all('450 A → 500 A' in s for s in choice['steps'])
    data = json.loads(first.request.content)
    data.update(condition_token=choice['change_token'], condition_action='correct')
    ok(client.post(EDITOR + '/confirm', json=data))
    progress, drafts = read(client, snapshot(factory))
    assert {d['group_id']: d['result'] for d in drafts} == values
    assert {r['group_id'] for r in progress['rows'] if r['effective_tested']} == values.keys()


def test_changed_result_requires_a_fresh_choice(editor):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, 'P1')
    plan = snapshot(factory)
    old = target(plan, 3)
    ok(client.post(DRAFTS, json=_empty(old, result='23')))
    request = proposal(client)
    ok(client.post(DRAFTS, json=_empty(old, 1, result='35')))
    response = client.post(EDITOR + '/confirm', json=dict(request, condition_action='correct'))
    assert response.status_code == 409
    assert snapshot(factory) == plan
    assert read(client, plan)[1][0]['result'] == '35'


@pytest.mark.parametrize('action', ['correct', 'retest'])
def test_reopen_workspace_and_generate_after_condition_choice(workspace, render, action):
    client, factory = workspace['client'], workspace['factory']
    enter(client)
    plan = snapshot(factory)
    original = target(plan, 3)
    for i in (1, 2, 3):
        ok(client.post(TESTED, json=command(i - 1, **target(plan, i), current_execution=True)))
    ok(client.post(DRAFTS, json=_empty(original, result='20')))
    ok(client.post(DRAFTS, json=_empty(original, 1, result='22.5', comment='Pass')))
    ok(client.post(DRAFTS, json=applicability(original, 2)))
    counts(client, plan, (2, 2, 1))
    ok(client.post(DRAFTS, json=applicability(original, 3, 'restore')))
    counts(client, plan, (3, 3, 0))
    choice = proposal(client)
    ok(client.post(EDITOR + '/confirm', json=dict(choice, condition_action=action)))
    publish(client, swap_temperature)
    enter(client)
    plan = snapshot(factory)
    rise = target(plan, 1)
    counts(client, plan, (3, 2 if action == 'retest' else 3, 0))

    def preview():
        data = request(workspace, 'save', matrix_id=rise['matrix_id'], **_current(workspace))
        return ok(client.post(PREVIEW, json=data))

    assert preview()['working_copy'] == (action == 'retest')
    if action == 'retest':
        assert cells(render.docs[-1])[0] == ['', '']
        progress, drafts = read(client, plan)
        blank, = [d for d in drafts if d['step_token'] == '1']
        ok(client.post(DRAFTS, json=_empty(rise, blank['version'], result='26')))
        ok(client.post(TESTED, json=command(progress['revision'], **rise, current_execution=True)))
    assert not preview()['working_copy']
    word = generate(workspace).read_bytes()
    assert cells(word) == cells(render.docs[-1]) == [
        ['26' if action == 'retest' else '22.5', 'Pass'], ['No detriment', 'Pass'], ['No detriment', 'Pass']]
    publish(client, lambda draft: draft['groups'][0].update(sample_note='Photos optional'))
    enter(client)
    counts(client, snapshot(factory), (3, 3, 0))
