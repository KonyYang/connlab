"""Existing internal reports retain their source, journal and worksheet history."""
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import select

from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixVersionModel
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_current_matrix_steps import confirm_response
from tests.integration.test_current_matrix_sequence import (
    SAVE, _current, _legacy_first_confirmation, _stored, _text, action, editor, enter, ok,
    preview, render, request, submit, workspace,
)
from tests.integration.test_done_progress import mark, progress, put
from tests.integration.test_report_execution_details import (
    DETAILS, apply, detail, drafts, insert, read, save, tables, target,
)


@pytest.fixture
def legacy(workspace):
    _legacy_first_confirmation(workspace['factory'])
    enter(workspace['client'])
    return workspace


def _stored_plan(lab):
    with lab['factory']() as db:
        return db.scalar(select(ConfirmedMatrixVersionModel)).current_execution_json


def _retained(lab):
    client = lab['client']
    state = enter(client)
    plan = read(client)
    for index, (result, comment) in enumerate([('No damage', 'Pass'), ('Light mark', 'Acceptable')]):
        step = target(plan, index + 1)
        put(client, step, 0, result, comment)
        mark(client, index, step)
    body = request(lab, 'save', matrix_id=plan['matrix_id'], chapters=[_text(client, state, 1, 'Keep this text.')],
                   worksheet_versions=_current(lab)['worksheet_versions'])
    ok(client.post(SAVE, json=submit(body)))
    assert sum(bool(d.get('body_written')) for d in drafts(client, plan)) == 2
    return read(client)


def _children():
    return [detail('Visual Examination', done=False, condition='Initial', requirement='No damage'),
            detail('Inspection after cycling', done=False, condition='After cycling', requirement='No damage')]


def test_retained_parent_is_adopted_once_only_in_disposable_output(legacy, render):
    client = legacy['client']
    plan = _retained(legacy)
    original = _stored(legacy)
    assert _stored_plan(legacy) is None
    checked = ok(client.get(DETAILS.removesuffix('/details') + '/check', params={'matrix_id': plan['matrix_id']}))
    assert checked['drafts']['details_editable'] and not checked['drafts']['plan_editable']
    children = _children()
    command = save(plan, children, 1, number=1)
    assert client.post(DETAILS, json=command).status_code == 409
    command.update(adopt_into=children[1]['detail_id'], expected_done=True)
    data = ok(client.post(DETAILS, json=command))
    assert ok(client.post(DETAILS, json=command)) == data
    assert _stored(legacy) == original and _stored_plan(legacy) is None
    assert not data['done'] and data['execution_details'][1]['done']
    assert data['execution_details'][1]['result'] == 'No damage'
    first, other = sorted(drafts(client, plan), key=lambda d: d['step_token'])
    assert first['execution_details'] == data['execution_details'] and first.get('word_state') != 'conflict'
    assert other['result'] == 'Light mark' and other['body_written']
    assert progress(client)['summary']['finished'] == 1
    children[1].update(result='No damage', comment='Pass', done=True)
    children[0].update(result='No cracks', comment='Pass', done=True)
    ok(client.post(DETAILS, json=save(plan, children, 2, number=1)))
    assert progress(client)['summary']['finished'] == 2
    assert ok(preview(legacy))['working_copy']
    fields = _current(legacy)
    state = enter(client)
    output = ok(action(client, 'inspect-output', state, **fields))
    ok(action(client, 'generate', state, target_review=output['target_review'], request_id=str(uuid4()), **fields))
    content = (legacy['folder'] / output['file_name']).read_bytes()
    assert tables(content) == tables(render.docs[-1])
    rows = tables(content)[0]
    assert [row[0] for row in rows] == ['1-1', '1-2', '2', '3']
    assert [row[4] for row in rows[:3]] == ['No cracks', 'No damage', 'Light mark']
    assert _stored(legacy).outputs == original.outputs and _stored_plan(legacy) is None
    assert client.post(DETAILS, json=save(plan, [], 3, number=1)).status_code == 409


def test_legacy_blank_template_only_switches_on_successful_apply(legacy, render):
    client = legacy['client']
    plan = read(client)
    assert not plan.get('blocked')
    ok(client.post(DETAILS, json=save(plan, _children(), number=1)))
    assert _stored_plan(legacy) is None
    change = insert(plan, condition='After cycling', requirement='No damage')
    assert apply(client, plan, **dict(change, position=99)).status_code in (409, 422)
    assert _stored_plan(legacy) is None
    updated = ok(apply(client, plan, **dict(change, position=1)))
    assert updated['matrix_id'] == plan['matrix_id'] and _stored_plan(legacy) is not None
    assert drafts(client, updated)[0]['step_token'] == '2'
    ok(preview(legacy))
    assert [r[0] for r in tables(render.docs[-1])[0]] == ['1', '2-1', '2-2', '3', '4']


def test_legacy_new_version_cannot_orphan_the_existing_table(legacy, render):
    from tests.integration.test_current_matrix_workspace import swap_temperature
    client = legacy['client']
    plan = read(client)
    rows = _children()
    ok(client.post(DETAILS, json=save(plan, rows, number=1)))
    response = confirm_response(client, swap_temperature)
    assert response.status_code == 409 and 'Step 1' in response.text
    assert read(client)['matrix_id'] == plan['matrix_id'] and _stored_plan(legacy) is None
    rows[0]['result'] = 'No damage'
    ok(client.post(DETAILS, json=save(plan, rows, 1, number=1)))
    ok(preview(legacy))
    assert tables(render.docs[-1])[0][0][0] == '1-1'


@pytest.mark.parametrize('after_split', [False, True])
def test_retained_manual_text_never_becomes_an_owned_parent(legacy, render, after_split):
    client = legacy['client']
    plan = _retained(legacy)
    items = _children()
    command = save(plan, items, 1, number=1, adopt_into=items[0]['detail_id'], expected_done=True)
    if after_split:
        ok(client.post(DETAILS, json=command))
        command = save(plan, items, 2, number=1)
    with legacy['factory'].begin() as db:
        repo = ReportAuthoringRepository(db)
        state = repo.get('P1')
        receipt = next(row for row in state.outputs[-1]['evidence']['worksheet_body'] if row['step_token'] == '1')
        receipt['fields'] = {}
        repo.save(replace(state, outputs=state.outputs), state.revision)
    protected = _stored(legacy)
    blocked = client.post(DETAILS, json=command)
    assert blocked.status_code == 409 and 'original Chapter 6 text' in blocked.text
    if after_split:
        assert preview(legacy).status_code == 409 and not render.docs
    assert _stored(legacy) == protected
    assert max(d['version'] for d in drafts(client, plan)) == (2 if after_split else 1)
