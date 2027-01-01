"""Current output follows the recorded Done state, while original signed observations remain traceable."""
import pytest

from tests.integration.test_current_execution import mark
from tests.integration.test_current_matrix_sequence import enter
from tests.integration.test_current_workspace_customer import BASE, conversions, customer_request
from tests.integration.test_legacy_execution_details import _stored, legacy, preview, progress, render, workspace
from tests.integration.test_report_execution_details import drafts, ok, read, tables, target
from tests.integration.test_signed_ordinary_results import _record, signed
from tests.integration.test_current_matrix_steps import editor, publish, snapshot, target as matrix_target
from tests.integration.test_done_progress import put
from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_worksheet_drafts import DRAFTS, RECOVER, confirm, edit, lab


@pytest.mark.parametrize('cleared', [True, False])
def test_signed_text_in_a_retained_report_obeys_the_current_done_event(legacy, signed, render, conversions, cleared):
    plan, original = signed
    client = legacy['client']
    step = target(plan, 1)
    if cleared:
        mark(client, 1, step, 'clear')
    record, = drafts(client, plan)
    assert not record.get('decision')
    assert record['historical_decision']['confirmed_at'] == original['decision']['confirmed_at']
    assert record['historical_decision']['reviewed_scope'] == original['reviewed_scope']
    row = progress(client)['steps'][0]
    assert row['decision'] is None
    assert row['effective_tested'] is (not cleared)
    assert row['verified_pass'] is (not cleared)
    ok(preview(legacy))
    assert tables(render.docs[-1])[0][0][4:] == (['', ''] if cleared else ['No detriment', 'Pass'])
    if cleared:
        request = customer_request(enter(client))
        for action in ('inspect', 'generate'):
            assert client.post(BASE + '/customer/' + action, json=request).status_code == 409
        assert not conversions
    assert _record(legacy, plan, original['version']) == original


def test_custom_manual_step_uses_done_without_an_inspection_template(editor):
    client, factory = editor
    publish(client, lambda data: data['rows'][1].update(test_item='Identification marking',
                                                      requirement='Marking remains legible'))
    step = matrix_target(snapshot(factory), 2)
    put(client, step, 0, 'Marking legible', 'Pass', comment_edited=True)
    assert not progress(client)['steps'][1]['finished']
    mark(client, 0, step)
    row = progress(client)['steps'][1]
    assert row['finished'] and row['outcome'] == 'pass' and row['decision'] is None
    put(client, step, 1, 'Marking illegible', 'Fail', comment_edited=True)
    assert progress(client)['steps'][1]['outcome'] == 'fail'


def test_old_pending_observation_preserves_history_and_renders_a_working_copy(legacy, render):
    client = legacy['client']
    plan = read(client)
    basis = _stored(legacy).outputs[-1]['artifact']['sha256']
    old = seed_signed(legacy, confirm(**target(plan, 1), basis=basis, observation='Checking color',
                                     result='Waiting for verification', comment='Pending', outcome='pending'))
    projected = ok(preview(legacy))
    assert projected['working_copy'] and tables(render.docs[-1])[0][0][4:] == ['', '']
    row, = drafts(client, plan)
    assert row['historical_decision']['outcome'] == 'pending' and not row['decision']
    assert _record(legacy, plan, old['version']) == old


def test_cleared_done_masks_preexisting_unsigned_temperature_draft_in_word(legacy, render):
    from backend.application.report_authoring.worksheet_drafts import _digest, _values, record_body
    from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository
    from tests.integration.test_report_execution_details import TESTED, command

    client = legacy['client']
    plan = read(client)
    step = target(plan, 3)
    ok(client.post(TESTED, json=command(0, **step)))
    mark(client, 1, step, 'clear')
    request = edit(**step, basis=_stored(legacy).outputs[-1]['artifact']['sha256'],
                   observation='', result='20', comment='Pass')
    old = dict(record_body(_values(request), None), version=1, decision=None)
    with legacy['factory'].begin() as db:
        WorksheetRepository(db).append('P1', plan['matrix_id'], old, request['request_id'], _digest(request),
                                       '2026-12-10T09:00:00+00:00')
    assert ok(preview(legacy))['working_copy']
    assert tables(render.docs[-1])[0][2][4:] == ['', '']
    row, = drafts(client, plan)
    assert (row['result'], row['comment']) == ('20', 'Pass') and not row['decision']
    assert not progress(client)['steps'][2]['effective_tested']


def test_working_copy_does_not_publish_a_pass_without_its_result(lab, render):
    from io import BytesIO

    from tests.integration.test_current_report_output import PREVIEW, WORD, adopt, current, result_cells, snapshot as output_request
    from tests.integration.test_worksheet_tested import TESTED, command
    from tests.integration.test_worksheet_write_plan import manual

    client = lab['client']
    path, base = manual(lab)
    saved_bytes = path.read_bytes()
    adopt(lab)
    base['basis'] = ok(client.get(WORD))['basis']
    saved = ok(client.post(DRAFTS, json=edit(result=base['base_result'], comment='Pass', observation='',
                                            comment_edited=True, **base)))
    assert saved['body_fields'] == {'comment': 'set'}
    ok(client.post(TESTED, json=command(0, token='1')))
    assert ok(client.post(PREVIEW, json=output_request(lab, **current(client))))['working_copy']
    assert result_cells(BytesIO(render.docs[-1])) == ['', '']
    assert path.read_bytes() == saved_bytes


def test_historical_observation_can_be_corrected_before_the_first_word_exists(lab):
    client = lab['client']
    original = seed_signed(lab, confirm(result='Clear surface', comment='Pass', observation='Checked under magnification'))
    before, = ok(client.get(RECOVER))['rows']
    assert before['decision'] is None
    history = before['historical_decision']
    assert history['observation'] == 'Checked under magnification' and history['outcome'] == 'pass'
    assert history['reviewed_scope'] == original['reviewed_scope']
    updated = ok(client.post(DRAFTS, json=edit(1, result='Surface scratched', comment='Fail',
                                              observation='Surface scratched', comment_edited=True)))
    assert updated['historical_decision'] == history and updated['decision'] is None
    assert not progress(client)['steps'][0]['effective_tested']
    reopened, = ok(client.get(RECOVER))['rows']
    assert reopened['result'] == 'Surface scratched' and reopened['historical_decision'] == history
