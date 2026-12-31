"""Late Chapter 6 requests need a verified address, even under a stable Matrix ID."""
from backend.infrastructure.storage.repositories.current_matrix import enable_current_copy
from tests.integration.test_current_matrix_steps import (
    DRAFTS, TESTED, command, edit, editor, ok, publish, reorder, snapshot, target,
)


def test_same_plan_reordered_receipts_retain_the_submitted_request_and_actual_target(editor):
    client, factory = editor
    with factory.begin() as db:
        enable_current_copy(db, 'P1')
    old = snapshot(factory)
    first, second = target(old, 1), target(old, 2)
    publish(client, reorder)
    write = edit(**first, result='Housing cracked', comment='Fail', comment_edited=True,
                 observation='Housing cracked', current_execution=True)
    row = ok(client.post(DRAFTS, json=write))
    assert row['retargeted_request_id'] == write['request_id']
    assert row['step_token'] == '2' and row['row_id'] == first['row_id']
    mark = command(0, **second, current_execution=True)
    receipt = ok(client.post(TESTED, json=mark))
    params = {'matrix_id': first['matrix_id']}
    progress = ok(client.get(TESTED, params=params))
    assert progress['matrix_revision'] == snapshot(factory).version.confirmed_revision
    assert [r['row_id'] for r in progress['rows'] if r['effective_tested']] == [second['row_id']]
    assert sorted((r['step_token'], r['result'], r['comment']) for r in
                  ok(client.get(DRAFTS, params=params))['rows']) == [
        ('1', 'No detriment', 'Pass'), ('2', 'Housing cracked', 'Fail')]
    noop = command(1, **second, current_execution=True)
    for result in (receipt, ok(client.post(TESTED, json=mark)), ok(client.post(TESTED, json=noop))):
        assert result['matrix_id'] == first['matrix_id']
        assert result['retargeted_request_id'] == (mark if result['changed'] else noop)['request_id']
        assert result['retargeted_step'] == dict(group_id=second['group_id'], row_id=second['row_id'], step_token='1')
    clear = command(1, 'clear', **target(snapshot(factory), 1), current_execution=True)
    assert 'retargeted_request_id' not in ok(client.post(TESTED, json=clear))
    assert client.post(TESTED, json=mark).status_code == 409
