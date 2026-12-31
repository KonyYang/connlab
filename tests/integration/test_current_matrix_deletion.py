"""Removing an empty step must not detach a lab result or revive an old editor."""
import json

import pytest

from tests.integration.test_current_matrix_blank_steps import _empty, applicability, counts, enable_current_copy, read
from tests.integration.test_current_matrix_roundtrip import _packet, _use_restored_project
from tests.integration.test_current_matrix_steps import (
    DRAFTS, TESTED, command, confirm_response, editor, ok, publish, snapshot, target,
)
from tests.integration.test_current_step_portability import _export_project
from tests.integration.test_project_library_portability import app_at
from tests.integration.test_project_library_step_execution import _restore_and_prepare


def remove_temperature(data):
    row = data['rows'].pop()
    data['cells'] = [cell for cell in data['cells'] if cell['draft_row_id'] != row['draft_row_id']]


def add_temperature(data):
    data['rows'].append(dict(data['rows'][-1], draft_row_id='new-rise', row_order=3,
                             test_item='T-rise', method='EIA-364-70D', condition='450 A', requirement='< 30°C'))
    data['cells'].append(dict(data['cells'][-1], draft_row_id='new-rise', cell_value='3'))


def _prepare(editor, action):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, 'P1')
    plan = snapshot(factory)
    other, rise = target(plan, 1), target(plan, 3)
    ok(client.post(TESTED, json=command(0, **other, current_execution=True)))
    if action in ('typed', 'slow', 'saved_no'):
        parts = {'typed': ['N/A'], 'slow': ['N', 'No', 'Not', 'Not applicable'],
                 'saved_no': ['No', 'Not applicable']}[action]
        for version, text in enumerate(parts):
            payload = _empty(rise, version, comment=text, comment_edited=True,
                             comment_continues=version > 0 and action == 'slow')
            ok(client.post(DRAFTS, json=payload))
        ok(client.post(DRAFTS, json=applicability(rise, len(parts))))
        ok(client.post(DRAFTS, json=applicability(rise, len(parts) + 1, 'restore')))
    elif action in ('restored', 'excluded'):
        ok(client.post(DRAFTS, json=applicability(rise)))
        if action == 'restored':
            ok(client.post(DRAFTS, json=applicability(rise, 1, 'restore')))
    elif action in ('unchecked', 'undo', 'tested'):
        test = command(1, **rise, current_execution=True)
        ok(client.post(TESTED, json=test))
        if action == 'unchecked':
            ok(client.post(TESTED, json=command(2, 'clear', **rise, current_execution=True)))
        if action == 'undo':
            ok(client.post(TESTED, json=command(2, 'undo', matrix_id=rise['matrix_id'], group_id=rise['group_id'],
                                                undo_request_id=test['request_id'], current_execution=True)))
    elif action == 'blank':
        ok(client.post(DRAFTS, json=_empty(rise)))
    elif action in ('result', 'cleared'):
        ok(client.post(DRAFTS, json=_empty(rise, result='20')))
        if action == 'cleared':
            ok(client.post(DRAFTS, json=_empty(rise, 1, comment_edited=True)))
    elif action == 'observation':
        ok(client.post(DRAFTS, json=_empty(rise, observation='Keep the independent observation')))
    return plan, rise


@pytest.mark.parametrize('action', ['untouched', 'restored', 'unchecked', 'undo', 'blank', 'typed', 'slow'])
def test_removed_empty_step_does_not_come_back_under_the_same_number(editor, action):
    client, factory = editor
    plan, old = _prepare(editor, action)
    revision = read(client, plan)[0]['revision']
    publish(client, remove_temperature)
    current = snapshot(factory)
    counts(client, current, (2, 1, 0))
    progress, drafts = read(client, current)
    assert progress['revision'] == revision
    assert [(r['step_token'], r['comment']) for r in drafts] == [('1', 'Pass')]
    publish(client, add_temperature)
    new = snapshot(factory)
    assert target(new, 3)['row_id'] != old['row_id']
    counts(client, new, (3, 1, 0))
    assert client.post(DRAFTS, json=_empty(old, result='99')).status_code == 409
    assert client.post(TESTED, json=command(revision, **old, current_execution=True)).status_code == 409
    # The untouched row can still be checked by a peer using its original counter.
    ok(client.post(TESTED, json=command(1, **target(plan, 2), current_execution=True)))
    ok(client.post(DRAFTS, json=_empty(target(new, 3), result='21')))
    assert read(client, new)[0]['revision'] == revision + 1


@pytest.mark.parametrize('action', ['tested', 'excluded', 'result', 'observation', 'cleared', 'saved_no'])
def test_removed_step_with_lab_data_is_protected(editor, action):
    client, factory = editor
    plan, _ = _prepare(editor, action)
    before = read(client, plan)
    assert confirm_response(client, remove_temperature).status_code == 409
    assert snapshot(factory) == plan and read(client, plan) == before


def test_removed_step_stays_removed_after_restore(editor, tmp_path, monkeypatch):
    client, factory = editor
    plan, old = _prepare(editor, 'restored')
    ok(client.post(TESTED, json=command(1, **old, current_execution=True)))
    ok(client.post(TESTED, json=command(2, 'clear', **old, current_execution=True)))
    publish(client, remove_temperature)
    source = _export_project(client, factory, tmp_path, expected_records=0)
    packet = _packet(source)['rows']
    assert len(packet['confirmed_matrix_versions']) == 1
    assert 'Customer scope, internal only' in json.dumps(packet)
    library, settings, engine = app_at(tmp_path / 'restored')
    try:
        _restore_and_prepare(library, source, expected_records=0)
        with monkeypatch.context() as overrides:
            other = _use_restored_project(overrides, settings, engine)
            current = snapshot(other)
            counts(client, current, (2, 1, 0))
            assert read(client, current)[0]['revision'] == 3
            publish(client, add_temperature)
            assert client.post(DRAFTS, json=_empty(old, result='99')).status_code == 409
            counts(client, snapshot(other), (3, 1, 0))
    finally:
        library.close()
        engine.dispose()
