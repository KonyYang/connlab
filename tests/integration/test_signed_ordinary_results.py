"""Ordinary Chapter 6 edits retain the prior signed observation as history."""
from dataclasses import replace
import json
from uuid import uuid4

import pytest

from backend.api.routes_local_identity import get_profile_service
from backend.application.report_authoring.delivery_scope import step_key
from backend.infrastructure.project_library.ownership import capture, validate_explicit_references
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository
from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_current_matrix_sequence import SAVE, _current, _text, enter, request as save_request, submit
from tests.integration.test_current_matrix_steps import confirm_response, reorder, snapshot
from tests.integration.test_current_workspace_customer import BASE, conversions, customer_request
from tests.integration.test_done_progress import mark, put
from tests.integration.test_group_management import manage
from tests.integration.test_legacy_execution_details import (
    _children, _stored, action, editor, legacy, preview, progress, render, workspace,
)
from tests.integration.test_report_execution_details import (
    DETAILS, DRAFTS, TESTED, command, drafts, edit, ok, read, save, tables, target,
)
from tests.integration.test_report_batch_llcr_api import seed_llcr
from tests.integration.test_worksheet_batch import BATCH
from tests.integration.test_worksheet_drafts import CONFIRM, confirm
from tests.integration.test_worksheet_tested_confirmation import CONFIRM as TESTED_CONFIRM


@pytest.fixture
def signed(legacy, request):
    client = legacy['client']
    get_profile_service(legacy['settings']).save('Engineer')
    plan = read(client)
    step = target(plan, 1)
    ok(client.post(TESTED, json=command(0, **step)))
    basis = _stored(legacy).outputs[-1]['artifact']['sha256']
    failed = getattr(request, 'param', '') == 'failed'
    result, comment = ('Housing cracked', 'Fail') if failed else ('No detriment', 'Pass')
    signed = seed_signed(legacy, confirm(
        **step, basis=basis, observation=result, result=result, observation_mode='result',
        comment=comment, outcome=comment.lower()))
    if getattr(request, 'param', '') == 'blank':
        return plan, signed
    change = _text(client, enter(client), 1, 'Keep the original.')
    body = save_request(legacy, 'save', matrix_id=plan['matrix_id'], chapters=[change],
                        worksheet_versions=_current(legacy)['worksheet_versions'])
    ok(client.post(SAVE, json=submit(body)))
    if getattr(request, 'param', '') == 'template':
        return plan, signed
    # A retained internal report is backed by its verified source, not a generated grid.
    with legacy['factory'].begin() as db:
        repo = ReportAuthoringRepository(db)
        state = repo.get('P1')
        source = next(s for s in state.sources if s.source_id == state.base_source_id)
        migration = dict(choice='retained', review='reviewed', previous_id=state.outputs[0]['output_id'],
                         layout_origin=dict(source_id=source.source_id, sha256=source.sha256))
        document = dict(state.live['document_content'], template_origin_source_id=None)
        repo.save(replace(state, live=dict(state.live, migration=migration, document_content=document)),
                  state.revision)
    return plan, signed


def _check(client, plan):
    return ok(client.get(DETAILS.removesuffix('/details') + '/check', params={'matrix_id': plan['matrix_id']}))


def _history(row, parent):
    assert row['current_execution'] and not row.get('decision')
    assert row['historical_decision'] == dict(parent['decision'], version=parent['version'],
                                               result=parent['result'], comment=parent['comment'],
                                               reviewed_scope=parent['reviewed_scope'])
    assert not row.get('tested_confirmation') and not row.get('reviewed_scope')


def _record(lab, plan, version):
    with lab['factory']() as db:
        return WorksheetRepository(db).worksheet_revision(
            'P1', plan['matrix_id'], step_key(target(plan, 1)), version)


def _edit(plan, row, result, comment, **flags):
    return edit(row['version'], **target(plan, 1), basis=row['basis'], base_result=row['base_result'],
                base_comment=row['base_comment'], current_execution=True, result=result, comment=comment,
                observation=result, observation_mode='result', **flags)


def _generate(lab, render):
    client = lab['client']
    ok(preview(lab))
    fields, state = _current(lab), enter(client)
    output = ok(action(client, 'inspect-output', state, **fields))
    ok(action(client, 'generate', state, target_review=output['target_review'], request_id=str(uuid4()), **fields))
    content = (lab['folder'] / output['file_name']).read_bytes()
    assert tables(content) == tables(render.docs[-1])
    return tables(content)[0]


@pytest.mark.parametrize('signed', ['retained', 'template'], indirect=True)
def test_ordinary_result_correction_preserves_original_signature_and_recomputes_done(legacy, signed, render):
    plan, parent = signed
    client = legacy['client']
    get_profile_service(legacy['settings']).save('Another engineer')
    before = _stored(legacy)
    original = _record(legacy, plan, parent['version'])
    assert original['decision'] == parent['decision'] and original['decision']['confirmed_by'] == 'Engineer'
    checked = _check(client, plan)['drafts']
    row, = checked['rows']
    _history(row, parent)
    assert row['auto_comment'] and (row['result'], row['comment']) == ('No detriment', 'Pass')
    assert not checked.get('detail_blocks') and not checked.get('detail_originals')
    assert _stored(legacy) == before
    pending = _edit(plan, row, 'Housing split', '')
    saved = ok(client.post(DRAFTS, json=pending))
    assert saved == ok(client.post(DRAFTS, json=pending))
    _history(saved, parent)
    assert saved['comment'] in ('', 'Pending', 'Fail') and saved['result'] == 'Housing split'
    assert not progress(client)['steps'][0]['verified_pass']
    failed = ok(client.post(DRAFTS, json=_edit(plan, saved, 'Housing split', 'Fail', comment_edited=True)))
    _history(failed, parent)
    current, = drafts(client, plan)
    _history(current, parent)
    assert current['version'] == failed['version'] and current['comment'] == 'Fail'
    state = progress(client)
    assert state['steps'][0]['outcome'] == 'fail' and state['summary']['finished'] == 1
    assert not state['summary']['verified_pass'] and state['summary']['verified_fail'] == 1
    mark(client, 1, target(plan, 1), 'clear')
    assert not progress(client)['steps'][0]['finished']
    ok(preview(legacy))
    assert tables(render.docs[-1])[0][0][-2:] == ['', '']
    mark(client, 2, target(plan, 1))
    assert progress(client)['steps'][0]['outcome'] == 'fail'
    assert _generate(legacy, render)[0][-2:] == ['Housing split', 'Fail']
    assert _stored(legacy).outputs == before.outputs
    assert _record(legacy, plan, parent['version']) == original


@pytest.mark.parametrize('signed', ['failed'], indirect=True)
def test_corrected_current_pass_completes_the_report_and_retains_the_original_failure(legacy, signed, render, conversions):
    plan, parent = signed
    client = legacy['client']
    original = _record(legacy, plan, parent['version'])
    assert original['decision']['outcome'] == 'fail'
    row, = drafts(client, plan)
    _history(row, parent)
    saved = ok(client.post(DRAFTS, json=_edit(plan, row, 'No detriment', 'Pass', comment_edited=True)))
    _history(saved, parent)
    reopened, = drafts(client, plan)
    _history(reopened, parent)
    assert reopened['historical_decision']['result'] == 'Housing cracked'
    mark(client, 1, target(plan, 2))
    mark(client, 2, target(plan, 3))
    put(client, target(plan, 3), 0, '20', 'Pass')
    status = progress(client)['steps'][0]
    assert status['finished']
    assert not ok(preview(legacy))['working_copy']
    assert tables(render.docs[-1])[0][0][-2:] == ['No detriment', 'Pass']
    ok(client.post(BASE + '/customer/inspect', json=customer_request(enter(client))))
    first, second = _children()
    second.update(result='No damage', comment='Pass', done=True)
    split = save(plan, [first, second], reopened['version'], number=1,
                 adopt_into=first['detail_id'], expected_done=True)
    saved = ok(client.post(DETAILS, json=split))
    _history(saved, parent)
    assert saved['detail_summary']['passed'] == 2
    status = progress(client)['steps'][0]
    assert status['finished'] and status['verified_pass']
    assert not ok(preview(legacy))['working_copy']
    rows = _generate(legacy, render)
    assert [r[0] for r in rows] == ['1-1', '1-2', '2', '3']
    assert not enter(client)['live']['generated_working_copy']
    ok(client.post(BASE + '/customer/generate', json=customer_request(enter(client))))
    assert conversions
    assert _record(legacy, plan, parent['version']) == original


@pytest.mark.parametrize('done', [False, True])
def test_direct_split_reuses_only_observation_and_never_signed_pass_or_done(legacy, signed, render, done):
    plan, parent = signed
    client = legacy['client']
    if not done:
        ok(client.post(TESTED, json=command(1, 'clear', **target(plan, 1))))
    original = _record(legacy, plan, parent['version'])
    children = _children()
    command_body = save(plan, children, parent['version'], number=1)
    assert client.post(DETAILS, json=command_body).status_code == 409
    command_body.update(adopt_into=children[1]['detail_id'], expected_done=done)
    assert client.post(DETAILS, json=dict(command_body, expected_done=not done)).status_code == 409
    stored = ok(client.post(DETAILS, json=command_body))
    assert stored == ok(client.post(DETAILS, json=command_body))
    _history(stored, parent)
    first, second = stored['execution_details']
    assert not first['result'] and not first['done']
    assert second['result'] == 'No detriment' and second['comment'] == 'Pending' and not second['done']
    assert all(not d.get('decision') and not d.get('historical_decision') for d in (first, second))
    assert not progress(client)['summary']['finished']
    assert ok(preview(legacy))['working_copy']
    assert [r[0] for r in tables(render.docs[-1])[0]] == ['1-1', '1-2', '2', '3']
    assert all(not any(r[-2:]) for r in tables(render.docs[-1])[0][:2])
    children[0].update(result='Details see Table 2', comment='Refer', done=True)
    children[1].update(result='No detriment', comment='Pass', done=True)
    updated = ok(client.post(DETAILS, json=save(plan, children, stored['version'], number=1)))
    reopened, = drafts(client, plan)
    _history(reopened, parent)
    assert reopened['execution_details'] == updated['execution_details'] and reopened['done']
    group = progress(client)
    assert group['steps'][0]['outcome'] == 'refer' and group['summary']['finished'] == 1
    assert not group['summary']['verified_pass']
    rows = _generate(legacy, render)
    assert [r[0] for r in rows] == ['1-1', '1-2', '2', '3']
    assert [r[-2:] for r in rows[:2]] == [['Details see Table 2', 'Refer'], ['No detriment', 'Pass']]
    assert _record(legacy, plan, parent['version']) == original


@pytest.mark.parametrize('signed', ['retained', 'blank'], indirect=True)
def test_done_alone_uses_an_ordinary_entry_without_reissuing_the_signoff(legacy, signed, render):
    plan, parent = signed
    client = legacy['client']
    first = target(plan, 1)
    original = _record(legacy, plan, parent['version'])
    clear = command(1, 'clear', **first, current_execution=True)
    receipt = ok(client.post(TESTED, json=clear))
    current, = receipt['adopted']
    _history(current, parent)
    assert (current['result'], current['comment']) == ('No detriment', 'Pass')
    assert current['version'] == parent['version'] + 1
    assert ok(client.post(TESTED, json=clear))['adopted'] == [current]
    assert not progress(client)['steps'][0]['finished']
    ok(preview(legacy))
    assert tables(render.docs[-1])[0][0][-2:] == ['', '']
    assert not mark(client, 2, first)['adopted']
    reopened, = drafts(client, plan)
    _history(reopened, parent)
    assert reopened['version'] == current['version']
    assert progress(client)['steps'][0]['outcome'] == 'pass'
    ok(preview(legacy))
    assert tables(render.docs[-1])[0][0][-2:] == ['No detriment', 'Pass']
    assert _record(legacy, plan, parent['version']) == original


@pytest.mark.parametrize('action', ['change', 'clear'])
def test_legacy_matrix_confirmation_keeps_unsplit_correction_and_its_history(legacy, signed, render, action):
    plan, parent = signed
    client, factory = legacy['client'], legacy['factory']
    initial = snapshot(factory)
    row, = drafts(client, plan)
    if action == 'change':
        ok(client.post(DRAFTS, json=_edit(plan, row, 'Housing cracked', 'Fail', comment_edited=True)))
        expected = ['Housing cracked', 'Fail']
    else:
        mark(client, 1, target(plan, 1), 'clear')
        expected = ['', '']
    before, = drafts(client, plan)
    _history(before, parent)
    response = confirm_response(client, reorder)
    assert response.status_code == 409 and 'Step 1' in response.text, response.text
    assert snapshot(factory) == initial and read(client)['matrix_id'] == plan['matrix_id']
    current, = drafts(client, plan)
    assert current == before and not current.get('execution_details')
    ok(preview(legacy))
    table = tables(render.docs[-1])[0]
    assert table[0][-2:] == expected and table[1][-2:] != ['No detriment', 'Pass']


@pytest.mark.parametrize('already_edited', [False, True])
def test_legacy_save_cannot_drop_current_history_or_overwrite_another_edit(legacy, signed, already_edited):
    plan, parent = signed
    client = legacy['client']
    source, = _check(client, plan)['drafts']['rows']
    current = (ok(client.post(DRAFTS, json=_edit(plan, source, 'Housing split', 'Fail', comment_edited=True)))
               if already_edited else source)
    request = _edit(plan, current, 'See Table 3', 'Refer', comment_edited=True)
    request.pop('current_execution')
    assert client.post(DRAFTS, json=dict(request, base_result='Wrong original')).status_code == 409
    result = ok(client.post(DRAFTS, json=request))
    _history(result, parent)
    assert ok(client.post(DRAFTS, json=request)) == result
    assert result['historical_version'] == parent['version'] and result['detail_origin'] == current['detail_origin']
    assert result['version'] == current['version'] + 1
    for row in (drafts(client, plan)[0], _check(client, plan)['drafts']['rows'][0]):
        _history(row, parent)
        assert row['result'] == 'See Table 3' and row['comment'] == 'Refer'
    stale = _edit(plan, current, 'No detriment', 'Pass')
    assert client.post(DRAFTS, json=stale).status_code == 409
    latest = ok(client.post(DRAFTS, json=_edit(plan, result, 'Cracked', 'Fail', comment_edited=True)))
    assert client.post(DRAFTS, json=request).status_code == 409
    reopened, = drafts(client, plan)
    assert reopened['version'] == latest['version'] and reopened['result'] == 'Cracked'
    _history(reopened, parent)


@pytest.mark.parametrize('already_edited', [False, True])
def test_legacy_approval_and_batch_actions_cannot_replace_current_history(legacy, signed, already_edited):
    plan, parent = signed
    client = legacy['client']
    source, = drafts(client, plan)
    current = (ok(client.post(DRAFTS, json=_edit(plan, source, 'Housing cracked', 'Fail', comment_edited=True)))
               if already_edited else source)
    review = _check(client, plan)['drafts']
    item = _edit(plan, current, 'No detriment', 'Pass')
    item.pop('current_execution')
    assert client.post(CONFIRM, json=dict(item, confirmed_by='Engineer', outcome='pass')).status_code == 404
    for action in ('save', 'confirm', 'accept', 'revoke'):
        entry = dict(item, request_id=str(uuid4()))
        if action == 'save':
            entry.update(result='Edited via older client', observation='Edited via older client')
        command = dict(batch_id=str(uuid4()), action=action, review_token=review['review_token'],
                       confirmed_by='Engineer', rows=[entry])
        assert client.post(BATCH, json=command).status_code == 404
    status = ok(client.get(TESTED, params={'matrix_id': plan['matrix_id']}))
    proposal = dict(matrix_id=plan['matrix_id'], group_id=item['group_id'], request_id=str(uuid4()), mode='row',
                    revision=status['revision'], management_revision=status['management_revision'],
                    scope=status['scopes'][item['group_id']], confirmed_by='Engineer',
                    review_token=review['review_token'], rows=[dict(item, reviewed=True)])
    checked = ok(client.post(TESTED_CONFIRM, json=proposal))
    assert not checked['confirmed'] and checked['skipped'][0]['step_token'] == '1'
    reopened, = drafts(client, plan)
    _history(reopened, parent)
    assert reopened['version'] == current['version'] and reopened['result'] == current['result']
    assert not _record(legacy, plan, current['version'] + 1)


def test_later_confirmation_and_cleared_done_preserve_both_people_and_the_report_receipt(legacy, signed):
    """The retained report can carry an older receipt than the last signed worksheet observation."""
    plan, first = signed
    client = legacy['client']
    step = target(plan, 1)
    original = _record(legacy, plan, first['version'])
    basis = _check(client, plan)['word']['basis']
    values = dict(**step, basis=basis, base_result='No detriment', base_comment='Pass', comment='Pass',
                  observation_mode='result')
    # These two historical manual revisions predate current ordinary editing.
    # Reproduce their stored shape without asking the live API to discard a signature.
    with legacy['factory'].begin() as db:
        store = WorksheetRepository(db)
        for version, value in enumerate(('No visible damage', 'No detriment'), first['version'] + 1):
            draft = dict(original, basis=basis, base_result='No detriment', base_comment='Pass',
                         version=version, result=value, observation=value, decision=None, body_fields={})
            draft.pop('reviewed_scope')
            store.append('P1', plan['matrix_id'], draft, str(uuid4()), '0' * 64, first['decision']['confirmed_at'])
    leader = 'Second reviewer'
    row = confirm(draft['version'], **values, result='No detriment', observation='No detriment', confirmed_by=leader)
    latest = seed_signed(legacy, row, extra=dict(tested_confirmation=True))
    assert latest['decision']['confirmed_by'] == leader
    revision = ok(client.get(TESTED, params={'matrix_id': plan['matrix_id']}))['revision']
    ok(client.post(TESTED, json=command(revision, 'clear', **step)))
    reopened, = drafts(client, plan)
    _history(reopened, latest)
    children = _children()
    current = ok(client.post(DETAILS, json=save(plan, children, latest['version'], number=1,
                                                adopt_into=children[0]['detail_id'], expected_done=False)))
    _history(current, latest)
    assert current['execution_details'][0]['comment'] == 'Pending' and not current['done']
    assert _record(legacy, plan, first['version']) == original
    assert _record(legacy, plan, latest['version']) == latest
    assert _stored(legacy).outputs[-1]['evidence']['worksheet_rows'][0]['version'] == first['version']


def test_correct_then_split_uses_current_fail_for_progress_word_customer_and_packet(legacy, signed, render, conversions):
    plan, parent = signed
    client = legacy['client']
    original = _record(legacy, plan, parent['version'])
    checked, = drafts(client, plan)
    changed = _edit(plan, checked, 'Housing cracked', 'Fail', comment_edited=True)
    assert client.post(DRAFTS, json=dict(changed, base_result='Unrelated')).status_code == 409
    edited = ok(client.post(DRAFTS, json=changed))
    _history(edited, parent)
    first, second = _children()
    second.update(result='No damage', comment='Pass', done=True)
    split = save(plan, [first, second], edited['version'], number=1,
                 adopt_into=first['detail_id'], expected_done=True)
    assert client.post(DETAILS, json=dict(split, expected_version=parent['version'])).status_code == 409
    result = ok(client.post(DETAILS, json=split))
    _history(result, parent)
    adopted = result['execution_details'][0]
    assert adopted['done'] and adopted['result'] == 'Housing cracked' and adopted['comment'] == 'Fail'
    assert result['done'] and result['detail_summary']['failed'] == 1
    group = progress(client)
    assert group['steps'][0]['outcome'] == 'fail' and group['summary']['verified_fail'] == 1
    assert client.post(BASE + '/customer/generate', json=customer_request(enter(client))).status_code == 409
    assert not conversions
    mark(client, 1, target(plan, 2))
    mark(client, 2, target(plan, 3))
    put(client, target(plan, 3), 0, '20', 'Pass')
    assert progress(client)['completed'] and not progress(client)['passed']
    assert not ok(preview(legacy))['working_copy']
    rows = _generate(legacy, render)
    assert [r[0] for r in rows] == ['1-1', '1-2', '2', '3']
    assert [r[4:] for r in rows[:2]] == [['Housing cracked', 'Fail'], ['No damage', 'Pass']]
    ok(client.post(BASE + '/customer/generate', json=customer_request(enter(client))))
    assert tables(conversions[-1])[0] == rows
    assert _record(legacy, plan, parent['version']) == original
    with legacy['factory']() as db:
        packet = capture(db, 'P1')
    assert not validate_explicit_references(packet)
    history = {r['version']: r for r in packet['results_worksheet_revisions'] if r['step_token'] == '1'}
    assert json.loads(history[parent['version']]['payload_json']) == original
    current = history[result['version']]
    data = json.loads(current['payload_json'])
    assert data['historical_version'] == parent['version'] and 'historical_decision' not in data
    current['payload_json'] = json.dumps(dict(data, historical_version=edited['version']))
    assert validate_explicit_references(packet)


@pytest.mark.parametrize('protection', ['measurement', 'pending_retest', 'issued', 'mismatched_receipt'])
def test_ordinary_signature_does_not_bypass_protected_evidence(legacy, signed, protection):
    plan, parent = signed
    client = legacy['client']
    original = _record(legacy, plan, parent['version'])
    row, = drafts(client, plan)
    current_edit = _edit(plan, row, 'A different observation', 'Fail', comment_edited=True)
    if protection == 'measurement':
        dataset = seed_llcr(legacy, outcome='fail', all_steps=True)
        assert step_key(target(plan, 1)) in {(e.confirmed_group_id, e.confirmed_row_id, e.matrix_step_token)
                                             for e in dataset.payload.entries}
    elif protection == 'pending_retest':
        group_id = target(plan, 1)['group_id']
        manage(client, 'request', ['1'], group_id=group_id, reason='Verify a replacement sample')
    else:
        with legacy['factory'].begin() as db:
            repo = ReportAuthoringRepository(db)
            state = repo.get('P1')
            if protection == 'issued':
                issue = dict(status='completed', formal_release=True, output_id=state.outputs[-1]['output_id'])
                state = replace(state, delivery=issue)
            else:
                state.outputs[-1]['evidence']['worksheet_rows'][0]['signature'] = 'different original'
            repo.save(state, state.revision)
    before = _stored(legacy)
    checked = _check(client, plan)['drafts']
    archived = checked['rows'][0].get('historical_decision')
    if archived:
        assert archived['version'] == parent['version'] and archived['confirmed_by'] == original['decision']['confirmed_by']
    children = _children()
    split = save(plan, children, parent['version'], number=1, adopt_into=children[0]['detail_id'], expected_done=True)
    assert client.post(DRAFTS, json=current_edit).status_code in (409, 423)
    old_edit = dict(current_edit, result='Misleading result', observation='Misleading result', comment='Pass')
    old_edit.pop('current_execution')
    assert client.post(DRAFTS, json=old_edit).status_code in (409, 423)
    batch = dict(batch_id=str(uuid4()), action='save', review_token=checked['review_token'], rows=[old_edit])
    assert client.post(BATCH, json=batch).status_code == 404
    assert client.post(DETAILS, json=split).status_code in (409, 423)
    assert _record(legacy, plan, parent['version']) == original and _stored(legacy) == before
    assert not _record(legacy, plan, parent['version'] + 1)



def test_completed_retest_accepts_a_new_professional_observation_without_rewriting_the_old_signature(legacy, signed):
    plan, parent = signed
    client = legacy['client']
    target_row = target(plan, 1)
    group = target_row['group_id']
    manage(client, 'request', ['1'], group_id=group, reason='Qualification retest')
    manage(client, 'complete', ['1'], group_id=group)
    worksheet = _check(client, plan)
    original, = worksheet['drafts']['rows']
    progress = ok(client.get(TESTED, params={'matrix_id': plan['matrix_id']}))
    entry = edit(original['version'], **target_row, result='Housing cracked', comment='Fail', observation='Housing cracked',
                 observation_mode='result', basis=worksheet['word']['basis'], base_result='No detriment', base_comment='Pass')
    draft = ok(client.post(DRAFTS, json=dict(entry, current_execution=True)))
    assert not draft['decision'] and not draft.get('current_execution')
    reopened, = _check(client, plan)['drafts']['rows']
    assert reopened['historical_decision']['outcome'] == 'pass' and reopened['result'] == 'Housing cracked'
    item = dict(entry, expected_version=draft['version'], request_id=str(uuid4()), reviewed=True, outcome='fail')
    proposal = dict(matrix_id=plan['matrix_id'], group_id=group, request_id=str(uuid4()), mode='row',
                    revision=progress['revision'], management_revision=progress['management_revision'],
                    scope=progress['scopes'][group], confirmed_by='Engineer', review_token=worksheet['drafts']['review_token'],
                    rows=[item])
    result = ok(client.post(TESTED_CONFIRM, json=proposal))
    assert not result['skipped'], result['skipped']
    reviewed, = result['confirmed']
    assert reviewed['retest_completion'] and reviewed['decision']['outcome'] == 'fail'
    assert _record(legacy, plan, parent['version']) == parent
    assert _record(legacy, plan, reviewed['version'])['decision'] == reviewed['decision']


def test_retained_professional_failure_prevents_a_conflicting_legacy_pass_in_word(legacy, signed, render):
    plan, parent = signed
    client = legacy['client']
    row, = drafts(client, plan)
    seed_llcr(legacy, outcome='fail', all_steps=True)
    # Previously stored with the older text-only API. Its audit record stays recoverable.
    values = _edit(plan, row, 'Misleading result', 'Pass')
    for name in ('current_execution', 'request_id', 'matrix_id', 'expected_version'):
        values.pop(name)
    old = dict(values, version=parent['version'] + 1, decision=None, body_fields={'result': 'set', 'comment': 'set'})
    with legacy['factory'].begin() as db:
        WorksheetRepository(db).append('P1', plan['matrix_id'], old, str(uuid4()), '2' * 64,
                                       parent['decision']['confirmed_at'])
    assert progress(client)['steps'][0]['verified_fail']
    retained, = drafts(client, plan)
    assert retained['result'] == old['result'] and retained['comment'] == old['comment']
    blocked = preview(legacy)
    assert blocked.status_code == 409 and 'Step 1' in blocked.text, blocked.text[:400]
    assert action(client, 'inspect-output', enter(client), **_current(legacy)).status_code == 409
    assert not render.docs and _record(legacy, plan, old['version']) == old


@pytest.mark.parametrize('linked_failure', [False, True])
def test_customer_checks_the_untouched_signed_row_against_current_measurements(legacy, signed, conversions,
                                                                               linked_failure):
    plan, parent = signed
    client = legacy['client']
    if linked_failure:
        seed_llcr(legacy, outcome='fail', all_steps=True)
    request = customer_request(enter(client))
    review = client.post(BASE + '/customer/inspect', json=request)
    output = client.post(BASE + '/customer/generate', json=request)
    if linked_failure:
        for response in (review, output):
            assert response.status_code == 409 and 'Step 1' in response.text, response.text[:500]
        assert not conversions
    else:
        ok(review)
        ok(output)
        assert tables(conversions[-1])[0][0][4:] == ['No detriment', 'Pass']
    assert _record(legacy, plan, parent['version']) == parent
