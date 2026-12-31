"""Report and Workbench agree on what was actually typed, observed and confirmed."""
from uuid import uuid4

import pytest

from tests.integration.test_group_management import manage
from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_live_report import ok
from tests.integration.test_internal_authoring import enter
from tests.integration.test_incremental_report_save import BASE, SAVE, empty, snapshot, submit
from tests.integration.test_report_preview_api import PREVIEW, render
from tests.integration.test_results_worksheet import PLAN, WORD
from tests.integration.test_worksheet_batch import BATCH, count, leader, scope
from tests.integration.test_worksheet_drafts import DRAFTS, RECOVER, edit
from tests.integration.test_worksheet_tested import GROUP, PROGRESS, TESTED, command, states
from tests.integration.test_worksheet_tested_confirmation import CONFIRM, _request


@pytest.fixture
def client(lab):
    scope(lab)
    leader(lab)
    return lab['client']


def step_status(client, token='1'):
    steps = ok(client.get('/api/projects/P1/group-completion'))['groups'][0]['steps']
    return next(row for row in steps if row['step_token'] == token)


def typed(token, text, comment, version=0, **kwargs):
    return edit(version, step_token=token, result=text, comment=comment,
                observation=text, observation_mode='result', **kwargs)


def test_current_pass_failure_pending_are_independent_and_idempotent(lab, client):
    first = ok(client.post(CONFIRM, json=_request(client, '1')))['confirmed'][0]
    crack = typed('10(a)', 'Crack at latch', 'Failed')
    pending = typed('10(b)', 'Under investigation', 'Pending')
    ok(client.post(DRAFTS, json=crack))
    ok(client.post(DRAFTS, json=pending))
    before = count(lab)
    request = _request(client, '1', '10(a)', '10(b)')
    request['rows'] = [request['rows'][0] | dict(outcome='pass'),
                       crack | dict(expected_version=1, request_id=str(uuid4()), outcome='fail'),
                       pending | dict(expected_version=1, request_id=str(uuid4()))]
    receipt = ok(client.post(CONFIRM, json=request))
    retained, failure = receipt['confirmed']
    assert retained == first
    assert failure['decision']['outcome'] == 'fail' and failure['comment'] == 'Failed'
    assert [row['step_token'] for row in receipt['skipped']] == ['10(b)']
    assert states(receipt) == {'1': 'tested', '10(a)': 'tested', '10(b)': 'unknown'}
    assert count(lab)[0] == before[0] + 1
    assert ok(client.post(CONFIRM, json=request))['confirmed'] == receipt['confirmed']
    assert count(lab)[0] == before[0] + 1
    assert step_status(client, '10(a)')['verified_fail']
    assert step_status(client, '10(b)')['pending']
    assert not step_status(client, '10(b)')['verified_pass']
    assert ok(client.get(PROGRESS))['revision'] == 2


@pytest.mark.parametrize('comment', ('Pass', 'Fail', 'Failed', 'Pending', 'N/A', 'Refer', 'Acceptable', 'Ref.'))
def test_unconfirmed_comment_visible_without_an_inferred_verdict(client, comment):
    manual = typed('1', 'Inspection entry', comment)
    ok(client.post(DRAFTS, json=manual))
    state = step_status(client)
    assert state['saved_comment'] == comment
    assert state['pending'] is (comment == 'Pending')
    assert state['reported_fail'] is (comment in ('Fail', 'Failed'))
    assert not (state['verified_pass'] or state['verified_fail'] or state['not_applicable'])
    assert state['state'] == 'unknown'


def test_pending_comment_survives_result_only_edit_and_reopen(lab, client):
    empty(lab)
    enter(client)
    basis = ok(client.get(WORD))['basis']
    original = typed('1', 'Awaiting review', 'Pending', basis=basis)
    ok(client.post(DRAFTS, json=original))
    ok(client.post(TESTED, json=command(0, token='1')))
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    old = ok(client.get(WORD))
    assert old['groups'][0]['rows'][0][-2:] == ['Awaiting review', 'Pending']
    edited = typed('1', 'No visible damage', 'Pending', version=1, basis=old['basis'],
                   base_result='Awaiting review', base_comment='Pending')
    ok(client.post(DRAFTS, json=edited))
    for stage in ('editing', 'saved'):
        if stage == 'saved':
            ok(client.post(SAVE, json=submit(snapshot(lab))))
        current = step_status(client)
        assert current['saved_comment'] == 'Pending' and current['pending']
        assert current['state'] == 'tested' and not current['verified_pass']
        assert current['review_required'] and current['pending_only']


def test_not_applicable_needs_individual_reason_and_never_marks_tested(client):
    request = _request(client, '1')
    row = request['rows'][0]
    row.update(result='N/A', comment='N/A', observation='N/A', outcome='not_applicable')
    assert ok(client.post(CONFIRM, json=request))['skipped']
    row.update(reviewed=True, observation='No locking feature on this variant.', observation_mode='separate')
    assert not ok(client.post(CONFIRM, json=request | dict(mode='group')))['confirmed']
    response = ok(client.post(CONFIRM, json=request))
    assert response['confirmed'][0]['decision']['outcome'] == 'not_applicable'
    assert states(response)['1'] == 'unknown' and response['changed'] == 0
    assert response['group_counts'][GROUP]['applicable'] == 2
    assert response['group_counts'][GROUP] == ok(client.get(PROGRESS))['group_counts'][GROUP]
    assert step_status(client)['not_applicable']
    replay = ok(client.post(CONFIRM, json=request))
    assert replay['confirmed'] == response['confirmed'] and replay['revision'] == 0


def test_individual_na_with_explicitly_cleared_result_keeps_reason_and_denominator(lab):
    from tests.integration.test_internal_authoring import adopt
    from tests.integration.test_worksheet_write_plan import manual

    client = lab['client']
    leader(lab)
    path, base = manual(lab)
    original = path.read_bytes()
    adopt(lab)
    base['basis'] = ok(client.get(WORD))['basis']
    reason = 'This sample has no locking feature.'
    values = dict(result='', comment='N/A', observation=reason, observation_mode='separate', **base)
    draft = ok(client.post(DRAFTS, json=edit(**values)))
    assert draft['body_fields'] == {'result': 'clear', 'comment': 'set'}
    request = _request(client, '1')
    request['rows'][0].update(**values, reviewed=True, outcome='not_applicable')
    confirmed = ok(client.post(CONFIRM, json=request))
    assert confirmed['confirmed'], confirmed['skipped']
    assert confirmed['changed'] == 0 and states(confirmed)['1'] == 'unknown'
    assert confirmed['group_counts'][GROUP]['applicable'] == 0
    assert step_status(client)['not_applicable']
    saved = ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert not saved['plan']['excluded']
    after = ok(client.get(RECOVER))['rows'][0]
    assert after['result'] == '' and after['comment'] == 'N/A' and after['observation'] == reason
    assert after['decision']['outcome'] == 'not_applicable'
    assert ok(client.get(PROGRESS))['group_counts'][GROUP]['applicable'] == 0
    status = step_status(client)
    assert status['not_applicable'] and not status['verified_pass'] and not status['verified_fail']
    assert path.read_bytes() == original


def test_retest_requires_individual_confirmation_and_keeps_the_rechecked_decision(client):
    saved = ok(client.post(CONFIRM, json=_request(client, '1')))
    assert saved['changed'] == 1
    manage(client, 'request', ['1'], reason='Verify latch again.')
    manage(client, 'complete', ['1'])
    request = _request(client, '1')
    assert ok(client.post(CONFIRM, json=request))['skipped']
    request['rows'][0].update(reviewed=True, outcome='pass')
    result = ok(client.post(CONFIRM, json=request))
    assert not result['skipped']
    row = ok(client.get(RECOVER))['rows'][0]
    assert row['decision']['outcome'] == 'pass' and not row.get('quick_issue')
    assert row['version'] > saved['confirmed'][0]['version'] and row['retest_completion']
    assert step_status(client)['verified_pass']
    manage(client, 'request', ['1'], reason='Check another round.')
    assert not step_status(client)['verified_pass']


def test_only_recognised_wording_or_an_explicit_individual_review_can_pass(client):
    request = _request(client, '1')
    row = request['rows'][0]
    row.update(outcome='pass', comment='Acceptable', result='Inspection completed', observation='Inspection completed')
    assert ok(client.post(CONFIRM, json=request))['skipped']
    row.update(reviewed=True, observation='Inspection complete, no damage found.', observation_mode='separate')
    assert ok(client.post(CONFIRM, json=request | dict(mode='group')))['skipped']
    signed = ok(client.post(CONFIRM, json=request))['confirmed'][0]
    assert signed['comment'] == 'Acceptable' and signed['decision']['outcome'] == 'pass'
    assert step_status(client)['verified_pass']


@pytest.mark.parametrize('revision,accepted', ((2, True), (3, False)))
def test_original_unsigned_text_needs_unbroken_step_identity_for_group_review(lab, revision, accepted):
    from docx import Document
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
    from tests.integration.test_internal_authoring import adopt
    from tests.integration.test_live_report import sync
    from tests.integration.test_worksheet_basis import supersede, with_scope

    client = lab['client']
    leader(lab)
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1').requirement = 'No damage'
        db.commit()
    # Same English in both cases. A gap in the physical lineage cannot be
    # bridged by matching a display token, a test label or the result text.
    path = with_scope(lab)
    doc = Document(path)
    method = next(t for t in doc.tables if len(t.columns) == 4)
    method.cell(1, 3).text = 'No damage'
    result = next(t for t in doc.tables if len(t.columns) == 6)
    result.cell(1, 2).text = 'No damage'
    result.cell(1, 4).text, result.cell(1, 5).text = 'No damage.', 'Pass'
    doc.save(path)
    sync(client)
    adopt(lab)
    identity = supersede(lab, revision)
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, identity['row_id']).requirement = 'No damage'
        db.commit()
    params = dict(matrix_id=identity['matrix_id'])
    check = ok(client.get(PLAN + '/check', params=params))
    progress = ok(client.get(TESTED, params=params))
    values = typed('1', 'No damage.', 'Pass', basis=check['word']['basis'], base_result='No damage.',
                   base_comment='Pass', outcome='pass', **identity)
    request = dict(request_id=str(uuid4()), **params, group_id=identity['group_id'], mode='group',
                   review_token=check['drafts']['review_token'], scope=progress['scopes'][identity['group_id']],
                   management_revision=progress['management_revision'], revision=progress['revision'],
                   rows=[values], confirmed_by='Test Owner')
    receipt = ok(client.post(CONFIRM, json=request))
    assert bool(receipt['confirmed']) is accepted, receipt['skipped']
    if accepted:
        row = receipt['confirmed'][0]
        assert row['result'] == 'No damage.' and not row.get('continued_from')
    else:
        assert not receipt['changed'] and not ok(client.get(DRAFTS, params=params))['rows']


@pytest.mark.parametrize('command_name', ('apply', 'batch'))
def test_disjoint_edit_token_rechecked_inside_write_guard(client, command_name):
    ok(client.post(TESTED, json=command(0, token='1')))
    original = ok(client.get(RECOVER))
    stamp = original['merge_token']
    ok(client.post(DRAFTS, json=typed('1', 'First value', '')))
    second = ok(client.get(PLAN + '/check?matrix_id=cmv-1'))['drafts']
    assert second['merge_token'] == stamp

    def send(version, token):
        item = typed('1', 'First value', 'Pending', version, merge_token=token)
        if command_name == 'batch':
            return client.post(BATCH, json=dict(action='save', batch_id=str(uuid4()),
                                                review_token=original['review_token'], rows=[item]))
        return client.post(DRAFTS, json=item)

    manage(client, 'request', ['1'], reason='Check again')
    blocked = send(1, stamp)
    if command_name == 'batch':
        assert ok(blocked)['skipped'] and not ok(blocked)['rows']
    else:
        assert blocked.status_code == 409
    current = ok(client.get(RECOVER))
    assert current['merge_token'] != stamp and current['rows'][0]['comment'] == ''
    manage(client, 'cancel', ['1'], reason='Resolved')
    ok(client.post(TESTED, json=command(1, 'clear', token='1')))
    after = ok(client.get(RECOVER))
    assert after['merge_token'] not in {stamp, current['merge_token']}
    ok(send(1, after['merge_token']))
    assert ok(client.get(RECOVER))['rows'][0]['comment'] == 'Pending'


@pytest.fixture
def thermal(lab):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import (
        ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel,
    )
    client = lab['client']
    leader(lab)
    with lab['factory']() as db:
        db.get(ConfirmedMatrixGroupModel, GROUP).sample_quantity_expression = '3'
        target = db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1')
        target.test_item, target.method = 'T-rise', 'EIA-364-70D'
        target.condition, target.requirement = '450 A', '<30 °C'
        db.commit()
    folder, _ = empty(lab)
    enter(client)
    before = ok(client.get(RECOVER))['temperature_checks'][0]
    assert before['unit'] == '°C' and before['issue'] and 'source_token' not in before
    return client, folder


def temperature_source(lab, maximum=20, *, name='test.csv', samples=('S1', 'S2', 'S3')):
    from tests.integration.test_report_authoring_api import upload

    client = lab['client']
    state = ok(client.get(BASE))
    high = f'20,450,38,39,{20 + maximum}\n'
    content = 'Ambient,I,T1,T2,T3\n20,100,26,27,28\n20,100,26,27,28\n' + high * 2
    source = ok(upload(lab, role='temperature', name=name, revision=state['revision'], content=content.encode()))
    selection = dict(header_row=1, start_row=2, end_row=5, ambient_column=1, current_column=2,
                     temperature_columns=[3, 4, 5][:len(samples)], thermocouples_per_sample=1, sample_count=len(samples))
    record = dict(expected_revision=source['revision'], source_id=source['sources'][-1]['source_id'],
                  kind='temperature', group_id=GROUP, row_id='cmr-cmv-1-1', step_token='1',
                  sample_ids=list(samples), temperature_selection=selection, outcome='pass',
                  acceptance_reason='All three samples below 30 °C', confirmed_by='Test Owner')
    preview = ok(client.post(BASE + '/results/preview', json=record))
    saved = ok(client.post(BASE + '/results/confirm', json=dict(record, preview_sha256=preview['preview_sha256'])))
    return saved['results'][-1]['result_id']


@pytest.mark.parametrize('comment', ('', 'Pass'))
def test_linked_temperature_marks_only_typed_unconfirmed_values_in_private_output(lab, thermal, comment):
    from tests.integration.test_current_report_output import action, pending_cells, result_cells, reviewed, watermark

    client, folder = thermal
    temperature_source(lab)
    info = ok(client.get(PLAN + '/check?matrix_id=cmv-1'))
    item = typed('1', '20 °C', comment, basis=info['word']['basis'])
    ok(client.post(DRAFTS, json=item))
    state = ok(client.get(BASE))
    target, request = reviewed(client, state)
    generated = ok(action(client, 'generate', state, **request))
    content = (folder / target['file_name']).read_bytes()
    assert generated['live']['generated_working_copy'] and watermark(content)
    assert result_cells(folder / target['file_name']) == ['20 °C', comment]
    assert pending_cells(content) == ['20 °C'] + ([comment] if comment else [])
    assert not step_status(client)['verified_pass']
    assert not pending_cells(client.get(generated['outputs'][-1]['download_url']).content)



def test_temperature_retest_requires_one_reviewed_reading_from_the_new_round(lab, thermal):
    client, _ = thermal
    temperature_source(lab)
    initial = ok(client.get(PLAN + '/check?matrix_id=cmv-1'))
    old = initial['drafts']['temperature_checks'][0]
    assert not old.get('after_retest')
    first = typed('1', '20 °C', 'Pass', outcome='pass', basis=initial['word']['basis'],
                  source_token=old['source_token'])
    ok(client.post(CONFIRM, json=_request(client, '1') | dict(rows=[first])))
    assert step_status(client)['verified_pass']
    manage(client, 'request', ['1'], reason='Repeat measurement')
    manage(client, 'complete', ['1'])
    retired = ok(client.get(RECOVER))['temperature_checks'][0]
    assert retired['after_retest'] and 'source_token' not in retired and not step_status(client)['verified_pass']
    new_id = temperature_source(lab, 24, name='second.csv')
    info = ok(client.get(PLAN + '/check?matrix_id=cmv-1'))
    draft = info['drafts']['rows'][0]
    item = typed('1', '24 °C', 'Pass', version=draft['version'], basis=info['word']['basis'],
                 base_result=draft['base_result'], base_comment=draft['base_comment'])
    ok(client.post(DRAFTS, json=item))
    refreshed = ok(client.get(RECOVER))
    check = refreshed['temperature_checks'][0]
    assert check['after_retest'] and check['source'] == 'second.csv' and check['max_rise'] == '24'
    proposed = dict(item, expected_version=refreshed['rows'][0]['version'], request_id=str(uuid4()),
                    source_token=check['source_token'], outcome='pass')

    def attempt(mode='row', **overrides):
        payload = _request(client, '1') | dict(mode=mode, rows=[dict(proposed, **overrides)])
        return ok(client.post(CONFIRM, json=payload))

    for blocked in (attempt('group'), attempt(), attempt(reviewed=True, source_token=old['source_token'])):
        assert blocked['skipped'] and not blocked['confirmed']
    assert not step_status(client)['verified_pass']
    confirmed = attempt(reviewed=True)['confirmed']
    assert len(confirmed) == 1 and confirmed[0]['temperature_basis']['result_id'] == new_id
    assert step_status(client)['verified_pass']


@pytest.mark.parametrize('save_prior', (False, True))
def test_competing_temperature_sources_bind_the_explicit_choice_to_this_set_and_step(lab, thermal, save_prior):
    from tests.integration.test_worksheet_adoption import coverage

    client, _ = thermal
    first = temperature_source(lab)
    old = ok(client.get(RECOVER))['temperature_checks'][0]
    second = temperature_source(lab, 24, name='second.csv')
    check = ok(client.get(PLAN + '/check?matrix_id=cmv-1'))
    choice = check['drafts']['temperature_checks'][0]
    assert 'source_token' not in choice and 'max_rise' not in choice and choice['issue']
    options = {o['source']: o for o in choice['options']}
    assert options['test.csv']['max_rise'] == '20' and options['second.csv']['max_rise'] == '24'
    request = _request(client, '1')
    attempt = typed('1', '24 °C', 'Pass', basis=check['word']['basis']) | dict(outcome='pass')
    for invalid in (old['source_token'], options['test.csv']['source_token']):
        denied = ok(client.post(CONFIRM, json=request | dict(rows=[attempt | dict(source_token=invalid)])))
        assert not denied['confirmed'] and denied['skipped']
    pick = options['second.csv']['source_token']
    request['rows'] = [attempt | dict(source_token=pick)]
    confirmed = ok(client.post(CONFIRM, json=request))
    assert confirmed['confirmed'][0]['temperature_basis']['result_id'] == second
    assert step_status(client)['verified_pass']
    assert ok(client.get(RECOVER))['temperature_checks'][0]['source_token'] == pick
    for stage in (('pending', 'saved') if save_prior else ('pending',)):
        if stage == 'saved':
            ok(client.post(SAVE, json=submit(snapshot(lab))))
        row = coverage(client)
        assert row['result_ids'] == [first, second] and row['usable_result_ids'] == [second]
        assert not row['applied_result_ids'] and row['status'] == 'ready'
    temperature_source(lab, 26, name='third.csv')
    current = ok(client.get(RECOVER))
    assert 'source_token' not in current['temperature_checks'][0]
    assert not current['rows'][0]['decision']
    assert not step_status(client)['verified_pass']
    assert coverage(client)['status'] == 'needs_review'
    retry = _request(client, '1')
    signed = current['rows'][0]
    chosen = next(o for o in current['temperature_checks'][0]['options'] if o['source'] == 'second.csv')
    same = typed('1', '24 °C', 'Pass', version=signed['version'], basis=signed['basis'],
                 base_result=signed['base_result'], base_comment=signed['base_comment'], outcome='pass')
    retry['rows'] = [same | dict(source_token=pick)]
    assert ok(client.post(CONFIRM, json=retry))['skipped']
    retry['rows'] = [same | dict(source_token=chosen['source_token'])]
    renewed = ok(client.post(CONFIRM, json=retry))
    assert not renewed['skipped'] and not renewed['changed']
    assert renewed['confirmed'][0]['temperature_basis']['result_id'] == second
    assert step_status(client)['verified_pass']


def test_temperature_choices_require_the_same_sample_scope(lab, thermal):
    client, _ = thermal
    temperature_source(lab)
    temperature_source(lab, 27, name='b.csv', samples=('B1', 'B2', 'B3'))
    check = ok(client.get(RECOVER))['temperature_checks'][0]
    assert check['issue'] and not check.get('options') and 'source_token' not in check


def test_supplemental_mapping_never_competes_with_a_temperature_source(lab, thermal):
    client, _ = thermal
    temperature_source(lab)
    before = ok(client.get(RECOVER))['temperature_checks']
    state = ok(client.get(BASE))
    ok(client.post(BASE + '/mappings', json=dict(expected_revision=state['revision'],
        source_id=state['sources'][-1]['source_id'], kind='specification', label='GS-12-2181 Rev.2',
        source_locator='test.csv row 5', value='450 A', status='confirmed', reason='Test condition')))
    assert ok(client.get(RECOVER))['temperature_checks'] == before


@pytest.fixture
def held_temperature(lab, thermal):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel

    client, folder = thermal
    temperature_source(lab)
    path = PLAN + '/check?matrix_id=cmv-1'
    first = ok(client.get(path))
    change = typed('1', '20 °C', 'Pass', outcome='pass', basis=first['word']['basis'],
                   source_token=first['drafts']['temperature_checks'][0]['source_token'])
    signed = ok(client.post(CONFIRM, json=_request(client, '1') | dict(rows=[change])))
    row = signed['confirmed'][0]
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert step_status(client)['verified_pass']
    before = count(lab)
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1').condition = '500 A'
        db.commit()
    return client, folder, path, change, row, before


def test_matching_signed_cells_show_a_changed_basis_without_reusing_the_decision(lab, held_temperature):
    client, folder, path, change, row, before = held_temperature
    current = ok(client.get(path))
    kept = current['drafts']['rows'][0]
    assert kept['word_state'] == 'conflict' and not kept.get('decision')
    assert '450 A' in kept['word_reason'] and '500 A' in kept['word_reason']
    assert kept.get('body_basis_review') and kept['version'] == row['version']
    assert kept['basis'] == current['word']['basis']
    assert kept['base_result'] == kept['result'] == '20 °C'
    assert kept['base_comment'] == kept['comment'] == 'Pass'
    state = step_status(client)
    assert state['state'] == 'tested' and state['body_basis_review'] and state['review_required']
    assert not state['verified_pass'] and not state['decision']
    assert 'source_token' not in current['drafts']['temperature_checks'][0]
    retry = change | dict(expected_version=kept['version'], request_id=str(uuid4()),
                          basis=kept['basis'], base_result=kept['result'], base_comment=kept['comment'])
    rejected = ok(client.post(CONFIRM, json=_request(client, '1') | dict(rows=[retry])))
    assert rejected['skipped'] and not rejected['confirmed']
    assert not list(folder.iterdir()) and count(lab) == before
    edit_reading = typed('1', '21 °C', 'Pass', version=kept['version'], basis=kept['basis'],
                         base_result=kept['result'], base_comment=kept['comment'])
    ok(client.post(DRAFTS, json=edit_reading))
    edited = ok(client.get(path))['drafts']['rows'][0]
    assert edited['result'] == '21 °C' and edited['base_result'] == '20 °C'
    assert edited.get('body_basis_review') and edited['word_reason'] == kept['word_reason']
    assert not step_status(client)['verified_pass'] and step_status(client)['body_basis_review']
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == ['20 °C', 'Pass']


@pytest.mark.parametrize('reading', ['20 °C', '21 °C'])
def test_output_inspection_locates_changed_conditions_even_without_new_input(lab, held_temperature, reading, render):
    from tests.integration.test_current_report_output import action, current

    client, folder, path, *_ = held_temperature
    if reading != '20 °C':
        _edit_held(client, path, reading, 'Pass')
    draft = ok(client.get(path))['drafts']['rows'][0]
    before = count(lab)
    state = ok(client.get(BASE))
    blocked = action(client, 'inspect-output', state, **current(client))
    assert blocked.status_code == 409
    review = blocked.json()['detail']
    assert isinstance(review, dict) and review['code'] == 'report_step_review'
    assert review['message'].endswith(draft['word_reason'])
    assert '450 A' in review['message'] and '500 A' in review['message']
    assert review['project_id'] == 'P1' and review['matrix_id'] == 'cmv-1'
    assert all(review[k] == draft[k] for k in ('group_id', 'row_id', 'step_token'))
    preview = client.post(PREVIEW, json=snapshot(lab, **current(client)))
    assert preview.status_code == 409 and preview.json()['detail'] == review['message']
    assert not render.docs
    generation = action(client, 'generate', state, request_id=str(uuid4()), **current(client))
    assert generation.status_code == 409 and generation.json()['detail'] == review
    assert not list(folder.iterdir()) and count(lab) == before
    assert ok(client.get(BASE))['revision'] == state['revision']
    assert ok(client.get(path))['drafts']['rows'][0]['result'] == reading
    assert not step_status(client)['verified_pass']


def _edit_held(client, path, result, comment):
    saved = ok(client.get(path))['drafts']['rows'][0]
    change = typed('1', result, comment, version=saved['version'], basis=saved['basis'],
                   base_result=saved['base_result'], base_comment=saved['base_comment'])
    ok(client.post(DRAFTS, json=change))
    return ok(client.get(path))['drafts']['rows'][0]


def test_reported_failure_on_changed_basis_does_not_credit_unconfirmed_or_untouched_text(held_temperature):
    client, folder, path, *_ = held_temperature
    updated = _edit_held(client, path, '20 °C', 'Failed')
    assert updated.get('body_fields') == {'comment': 'set'}
    step = step_status(client)
    assert step['draft'] and step['reported_fail'] and step['saved_comment'] == 'Failed'
    assert step['review_required'] and step['body_basis_review'] and step['state'] == 'tested'
    assert not step['saved_result'] and not step.get('decision')
    assert not step['written'] and not step['verified_fail'] and not step['verified_pass']
    _edit_held(client, path, '21 °C', 'Pending')
    step = step_status(client)
    assert step['pending'] and not step['reported_fail'] and not step['pending_only']
    assert step['saved_result'] == '21 °C' and step['saved_comment'] == 'Pending'
    assert not list(folder.iterdir()) and ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == ['20 °C', 'Pass']


def test_pending_condition_survives_independent_chapter_change_and_retyping_the_original(lab, held_temperature):
    from tests.integration.test_live_report import edit as chapter_edit

    client, folder, path, *_ = held_temperature
    edited = _edit_held(client, path, '21 °C', 'Pass')
    _, purpose = chapter_edit(client, ok(client.get(BASE)), 'New purpose', send=False)
    ok(client.post(SAVE, json=submit(snapshot(lab, dict(kind='chapter', request=purpose)))))
    current = ok(client.get(path))
    exposed = current['drafts']['rows'][0]
    assert exposed['version'] == edited['version'] and exposed['result'] == '21 °C'
    assert exposed['basis'] == current['word']['basis'] != edited['basis']
    assert exposed.get('body_basis_review') and step_status(client)['body_basis_review']
    restored = _edit_held(client, path, '20 °C', 'Pass')
    assert not restored.get('body_fields') and restored.get('body_basis_review')
    step = step_status(client)
    assert step['body_basis_review'] and step['review_required']
    assert not step['verified_pass'] and not step['written'] and not step['decision']
    assert not list(folder.iterdir())


def test_changed_current_is_named_with_the_current_and_prior_value(lab, thermal):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel

    client, _ = thermal
    temperature_source(lab)
    check = ok(client.get(PLAN + '/check?matrix_id=cmv-1'))
    item = typed('1', '20 °C', '', basis=check['word']['basis'])
    ok(client.post(DRAFTS, json=item))
    with lab['factory']() as db:
        db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1').condition = '500 A'
        db.commit()
    after = ok(client.get(PLAN + '/check?matrix_id=cmv-1'))['drafts']
    row = after['rows'][0]
    assert not row.get('decision') and row['result'] == '20 °C'
    assert '450 A' in row['word_reason'] and '500 A' in row['word_reason']
    assert 'Word' not in row['word_reason']
    assert 'source_token' not in after['temperature_checks'][0]


@pytest.mark.parametrize('case', ('one_sample', 'strict_limit', 'unknown_unit', 'changed_current'))
def test_temperature_requirement_changes_and_incomplete_sources_cannot_supply_pass(lab, thermal, case):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel

    client, _ = thermal
    samples = ('S1',) if case == 'one_sample' else ('S1', 'S2', 'S3')
    temperature_source(lab, maximum=30 if case == 'strict_limit' else 20, samples=samples)
    if case in ('unknown_unit', 'changed_current'):
        with lab['factory']() as db:
            step = db.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1')
            if case == 'unknown_unit':
                step.requirement = '<30'
            else:
                step.condition = '500 A'
            db.commit()
    check = ok(client.get(RECOVER))['temperature_checks'][0]
    assert check['issue'] and 'source_token' not in check
    assert bool(check.get('unit')) is (case != 'unknown_unit')
    request = _request(client, '1')
    item = typed('1', '20 °C', 'Pass', outcome='pass', basis=ok(client.get(WORD))['basis'])
    verdict = ok(client.post(CONFIRM, json=request | dict(rows=[item | dict(source_token='a' * 64)])))
    assert verdict['skipped'] and not verdict['confirmed'] and not verdict['changed']


@pytest.mark.parametrize('save_first', (False, True))
def test_direct_t_rise_uses_single_verified_peak_and_distinguishes_changed_source(lab, thermal, save_first):
    client, folder = thermal
    temperature_source(lab)
    info = ok(client.get(PLAN + '/check?matrix_id=cmv-1'))
    check = info['drafts']['temperature_checks'][0]
    assert check['max_rise'] == '20' and check['limit'] == '30' and not check.get('issue')
    assert ok(client.get(RECOVER))['temperature_checks'] == [check]
    item = typed('1', '20 °C', '', basis=info['word']['basis'])
    ok(client.post(DRAFTS, json=item))
    if save_first:
        ok(client.post(SAVE, json=submit(snapshot(lab))))
        saved = ok(client.get(PLAN + '/check?matrix_id=cmv-1'))['drafts']['rows'][0]
        assert saved['base_result'] == saved['result'] == '20 °C'
        item.update(basis=saved['basis'], base_result=saved['result'])
    typed_status = step_status(client)
    request = _request(client, '1')
    attempt = item | dict(expected_version=1, request_id=str(uuid4()), comment='Pass', outcome='pass')
    for fail in (dict(source_token='0' * 64), {}, dict(result='30 °C', observation='30 °C'),
                 dict(result='21 °C', observation='21 °C')):
        row = attempt | (dict(source_token=check['source_token']) if 'result' in fail else {}) | fail
        assert ok(client.post(CONFIRM, json=request | dict(rows=[row])))['skipped']
    assert not ok(client.get(PROGRESS))['revision']
    signed = ok(client.post(CONFIRM, json=request | dict(rows=[attempt | dict(source_token=check['source_token'])])))
    assert not signed['skipped'] and signed['changed'] == 1
    assert signed['confirmed'][0]['decision']['outcome'] == 'pass'
    assert not typed_status['verified_pass'] and not typed_status['decision']
    assert not list(folder.iterdir())
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == ['20 °C', 'Pass']
    assert step_status(client)['verified_pass']
    # A sound professional source is retained. Its old verdict must not sign
    # the new typed observation, even when the current text happens to fit.
    original = ok(client.get(PLAN + '/check?matrix_id=cmv-1'))['drafts']['rows'][0]
    revised = typed('1', '21 °C', 'Pass', version=2, basis=original['basis'],
                    base_result=original['result'], base_comment=original['comment'])
    ok(client.post(DRAFTS, json=revised))
    current = step_status(client)
    assert current['state'] == 'tested'
    assert current['saved_result'] == '21 °C' and current['saved_comment'] == 'Pass'
    assert not current['verified_pass'] and not current['decision']


def test_current_internal_text_can_be_confirmed_after_edit_without_replacing_observation(lab, client):
    folder, _ = empty(lab)
    enter(client)
    first = typed('1', 'No damage.', 'Pass', basis=ok(client.get(WORD))['basis'])
    ok(client.post(DRAFTS, json=first))
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    before = ok(client.get(WORD))
    assert before['groups'][0]['rows'][0][-2:] == ['No damage.', 'Pass']
    changed = typed('1', 'No damage', 'Pass', version=1, basis=before['basis'],
                    base_result='No damage.', base_comment='Pass')
    ok(client.post(DRAFTS, json=changed))
    request = _request(client, '1')
    row = changed | dict(request_id=str(uuid4()), outcome='pass', expected_version=2)
    wrong = dict(row, result='No visible damage', observation='No visible damage')
    assert ok(client.post(CONFIRM, json=request | dict(rows=[wrong])))['skipped']
    wrong_base = dict(row, base_result='Not checked')
    mismatch, = ok(client.post(CONFIRM, json=request | dict(rows=[wrong_base])))['skipped']
    assert mismatch['reason'] == 'The current report values differ. Review Result and Comment before confirming.'
    recorded = ok(client.post(CONFIRM, json=request | dict(rows=[row])))
    assert not recorded['skipped'] and recorded['changed'] == 1
    assert step_status(client)['verified_pass']
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == ['No damage', 'Pass']
    assert step_status(client)['verified_pass'] and not list(folder.iterdir())


def test_internal_save_between_review_and_confirmation_checks_the_actual_step(lab, client):
    empty(lab)
    enter(client)
    basis = ok(client.get(WORD))['basis']
    observed = typed('1', 'No damage', 'Pass', basis=basis)
    ok(client.post(DRAFTS, json=observed))
    other = typed('10(a)', 'Not inspected', 'Pending', basis=basis)
    ok(client.post(DRAFTS, json=other))
    request = _request(client, '1', '10(a)', '10(b)')
    request['rows'] = [observed | dict(request_id=str(uuid4()), expected_version=1, outcome='pass'),
                       other | dict(request_id=str(uuid4()), expected_version=1),
                       typed('10(b)', 'No damage', 'Pass', basis=basis, outcome='pass')]
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    assert ok(client.get(WORD))['basis'] != basis
    latest = ok(client.get(WORD))['basis']
    # A competing edit to one of the frozen inputs must never be signed.
    ok(client.post(DRAFTS, json=typed('10(a)', 'Damaged', 'Fail', version=1, basis=latest,
                                      base_result='Not inspected', base_comment='Pending')))
    receipt = ok(client.post(CONFIRM, json=request))
    assert [s['step_token'] for s in receipt['confirmed']] == ['1', '10(b)']
    assert receipt['changed'] == 2
    assert [s['step_token'] for s in receipt['skipped']] == ['10(a)']
    assert step_status(client, '10(a)')['reported_fail']
    drafts_before, _ = count(lab)
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    # Saving the internal document advances the registry. The following
    # repeated confirmation must not advance either the registry or drafts.
    before = count(lab)
    assert before[0] == drafts_before
    replay = ok(client.post(CONFIRM, json=request))
    assert [s['step_token'] for s in replay['confirmed']] == ['1', '10(b)']
    assert count(lab) == before
