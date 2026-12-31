"""Coverage has the same meaning for Tested, progress, preview and ordinary output."""
from uuid import uuid4

import pytest

from backend.domain.results_worksheet import execution_restriction
from tests.integration.test_current_matrix_workspace import PREVIEW, _current, request, workspace
from backend.infrastructure.storage.models_confirmed_matrix_authority import (
    ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel,
)
from tests.integration.test_current_applicability import counts
from tests.integration.test_current_execution import mark, read
from tests.integration.test_current_execution_output import (
    DRAFTS, TESTED, action, cells, command, edit, empty, enter, lab, ok, preview, render, reviewed,
    step, temperature, watermark,
)
from tests.integration.test_current_matrix_steps import editor, publish, snapshot, target
from tests.integration.test_current_step_samples import set_notes


@pytest.mark.parametrize('label', ['本次仅测试了2/5样品', '本次已测2/5样品', '本次已测试2/5样品',
                                   '本次仅测了2/5样品', '本次已测2/5样品，3/5未测',
                                   '本次仅测试了2/5个样品', '本次仅测试了 2/5 件样品', '本次仅测试了 2/5 的样品',
                                   '本次，已测试了 2/5 样品。', 'This run: tested 2/5 samples.',
                                   'Current run, tested 2/5 samples.', '本次仅测试2/5样品',
                                   'Last run, tested 5/5 samples. This run: tested 2/5 samples.'])
def test_counts_for_this_run_in_notes_conditions_and_methods(label):
    for step_data, note in (({}, label), ({'condition': label}, ''), ({'method': label}, '')):
        assert execution_restriction(step_data, note)[0] == 'incomplete'


@pytest.mark.parametrize('note', ['上次，已测2/5样品', 'Last run, tested 2/5 samples.',
                                  '上次，仅测了2/5样品，3/5未测', '上次已测2/5样品，3/5未测',
                                  '本次已测1,000/1,000样品', '示例中本次仅测了2/5样品',
                                  '上次测试，已测试了2/5样品；本次已测试5/5样品',
                                  'This run: tested 5/5 samples.', 'Figure 2/5.'])
def test_past_or_complete_counts_do_not_block_execution(note):
    assert execution_restriction({}, note) == (None, None)


@pytest.mark.parametrize('note,partial', [
    ('本次仅测了2/5样品', {1, 2, 3}),
    ('本次已测2/5样品，3/5未测', {1, 2, 3}),
    ('Step 1: 上次，仅测了2/5样品，3/5未测; Step 3: 本次已测2/5样品，3/5未测', {3}),
    ('本次仅测试了2/5样品', {1, 2, 3}),
    ('本次仅测试了2/5个样品', {1, 2, 3}),
    ('Step 1: This run: tested 2/5 samples.; Step 3: 上次，已测2/5样品', {1}),
    ('Last run, tested 2/5 samples.', set()),
])
def test_coverage_in_current_plan_through_generated_word(workspace, render, note, partial):
    client, factory = workspace['client'], workspace['factory']
    set_notes(client, note)
    plan = snapshot(factory)
    state = enter(client)
    expected, accepted = [], 0
    for number in (1, 2, 3):
        identity = dict(target(plan, number), current_execution=True)
        result = '20' if number == 3 else 'No detriment'
        ok(client.post(DRAFTS, json=edit(**identity, result=result, comment='Pass',
                                         observation='', comment_edited=True)))
        saved = client.post(TESTED, json=command(accepted, **identity))
        assert saved.status_code in (200, 409)
        accepted += int(saved.is_success)
        expected.append(['', ''] if number in partial else [result, 'Pass'])
    fields = _current(workspace)
    report = ok(client.post(PREVIEW, json=request(workspace, 'save', matrix_id=plan.version.confirmed_matrix_id,
                                                  **fields)))
    dest = ok(action(client, 'inspect-output', state, **fields))
    generated = ok(action(client, 'generate', state, target_review=dest['target_review'],
                          request_id=str(uuid4()), **fields))
    doc = (workspace['folder'] / dest['file_name']).read_bytes()
    assert (report['working_copy'], dest['working_copy'], generated['live']['generated_working_copy'],
            watermark(doc)) == (bool(partial),) * 4
    assert cells(doc) == cells(render.docs[-1]) == expected
    assert accepted == 3 - len(partial)
    rows = counts(client, plan, (3, accepted, 0))
    assert [r['verified_pass'] for r in rows] == [i not in partial for i in (1, 2, 3)]


@pytest.mark.parametrize('note', [
    'Previous run tested 2/5 samples.', 'Previous run: 2 of 5 samples tested.',
    'Previous run, tested 2/5 samples.', '上次测试，已测2/5样品',
    'Photo 2 of 5 samples tested in the training example.',
])
def test_narrative_counts_do_not_record_the_current_sample_coverage(editor, note):
    client, factory = editor
    set_notes(client, note)
    plan = snapshot(factory)
    mark(client, 0, target(plan, 1))
    mark(client, 1, target(plan, 3))
    counts(client, plan, (3, 2, 0))


def test_partial_coverage_preserves_prior_execution_without_crediting_a_complete_run(editor):
    client, factory = editor
    mark(client, 0, target(snapshot(factory), 1))
    set_notes(client, 'Previous run tested 5/5 samples; Step 1: 2 of 5 samples tested')
    plan = snapshot(factory)
    row = counts(client, plan, (3, 0, 0))[0]
    assert row['state'] == 'tested' and row['restriction'] == 'conflict'
    assert not row['verified_pass'] and not row['effective_tested']
    original, = read(client, plan)[1]
    assert (original['result'], original['comment']) == ('No detriment', 'Pass')


def test_local_coverage_in_a_measurement_step_and_a_description(editor):
    client, factory = editor

    def change(data):
        data['step_text_overrides'] = [dict(
            draft_group_id=data['groups'][0]['draft_group_id'], draft_row_id=data['rows'][0]['draft_row_id'],
            step_sequence=1, step_suffix_note='', description='Initial; Only some samples tested', requirement=None)]
        data['rows'][1]['method'] = '5/5 samples tested'
        data['rows'][2]['condition'] = '450 A; tested 2/5 samples'

    publish(client, change)
    plan = snapshot(factory)
    mark(client, 0, target(plan, 2))
    rows = counts(client, plan, (3, 1, 0))
    assert [r['restriction'] for r in rows] == ['incomplete', None, 'incomplete']


@pytest.mark.parametrize('field,text,partial', [
    ('sample_note', 'Previous run tested 2/5 samples.', False),
    ('sample_note', 'tested 2/5 samples', True),
    ('condition', 'tested 2/5 samples', True),
    ('method', 'tested 2/5 samples', True),
    ('sample_note', 'Previous run, tested 2/5 samples.', False),
    ('sample_note', '上次测试，已测2/5样品', False),
    ('sample_note', 'Current run: tested 2/5 samples.', True),
    ('sample_note', 'Tested 2/5 samples only.', True),
    ('sample_note', '本次仅测试2/5样品', True),
    ('condition', 'Current run: tested 2/5 samples.', True),
    ('method', 'Current run: tested 2/5 samples.', True),
])
def test_manual_pass_is_current_only_for_an_executed_scope(lab, render, field, text, partial):
    client = lab['client']
    with lab['factory']() as db:
        visual = db.get(ConfirmedMatrixRowModel, step(1)['row_id'])
        rise = db.get(ConfirmedMatrixRowModel, step(2)['row_id'])
        visual.test_item, visual.requirement = 'Visual Examination', 'No detriment'
        rise.test_item, rise.method, rise.condition, rise.requirement = 'T-rise', 'EIA-364-70D', '450 A', '< 30°C'
        subject = db.get(ConfirmedMatrixGroupModel, step(1)['group_id']) if field == 'sample_note' else visual
        setattr(subject, field, text)
        db.commit()
    folder, _ = empty(lab)
    state = enter(client)
    ok(client.post(DRAFTS, json=edit(**step(1), result='No detriment', comment='Pass',
                                     comment_edited=True, observation='Private observation')))
    temperature(client, 0, '20')
    ok(client.post(TESTED, json=command(0, **step(2))))
    attempt = client.post(TESTED, json=command(1, **step(1)))
    workspace = ok(client.get('/api/projects/P1/group-completion'))
    visual, = workspace['groups'][0]['steps']
    report = preview(lab)
    destination, request = reviewed(client, state)
    generated = ok(action(client, 'generate', state, **request))
    output = (folder / destination['file_name']).read_bytes()
    assert cells(output) == cells(render.docs[-1])
    assert (report['working_copy'], destination['working_copy'], generated['live']['generated_working_copy'],
            watermark(output)) == (partial,) * 4
    assert attempt.status_code == (409 if partial else 200)
    assert visual['verified_pass'] == visual['effective_tested'] == (not partial)
    assert workspace['summary']['tested'] == (1 if partial else 2)
    assert cells(output) == [['', ''] if partial else ['No detriment', 'Pass'], ['20', 'Pass']]
