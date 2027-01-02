"""Exercise current Chapter 6 facts through preview and generation without an Office session."""
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest

from backend.api import dependencies
from backend.application.report_authoring.delivery_scope import step_key
from backend.application.report_authoring.internal_output import verify_output
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.office.report_authoring.worksheet_writer import read_worksheet
from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_current_report_output import (
    DRAFTS, PREVIEW, RECOVER, SAVE, action, current, edit, empty, enter, lab, ok, pending_cells, render,
    reviewed, snapshot, submit, watermark,
)
from tests.integration.test_worksheet_batch import leader
from tests.integration.test_worksheet_direct_entry import temperature_source, thermal
from tests.integration.test_worksheet_drafts import confirm
from tests.integration.test_worksheet_tested import TESTED, command


def step(number):
    return dict(group_id=f'cmg-cmv-1-{number}', row_id=f'cmr-cmv-1-{number}', step_token=str(number),
                current_execution=True)


def _configure_steps(lab):
    with lab['factory']() as session:
        visual, rise = [session.get(ConfirmedMatrixRowModel, f'cmr-cmv-1-{n}') for n in (1, 2)]
        visual.test_item, visual.requirement = 'Visual Examination', 'No detriment'
        rise.test_item, rise.method, rise.condition, rise.requirement = 'T-rise', 'EIA-364-70D', '450 A', '< 30°C'
        session.commit()


def begin(lab, *, mark_temperature=True):
    _configure_steps(lab)
    folder, _ = empty(lab)
    client = lab['client']
    state = enter(client)
    visual, = ok(client.post(TESTED, json=command(0, **step(1))))['adopted']
    assert visual['result'] == 'No detriment' and visual['comment'] == 'Pass'
    if mark_temperature:
        ok(client.post(TESTED, json=command(1, **step(2))))
    return client, state, folder


def temperature(client, version, result, comment='', **extra):
    body = edit(version, **step(2), result=result, comment=comment, observation='Internal note', **extra)
    return ok(client.post(DRAFTS, json=body))


def preview(lab):
    client = lab['client']
    return ok(client.post(PREVIEW, json=snapshot(lab, token='', **current(client))))


def cells(data):
    groups, _ = read_worksheet(data)
    return [row[-2:] for group in groups for row in group['rows']]


def assert_no_release(lab, reason='before delivery'):
    with lab['factory']() as db:
        service = dependencies.get_report_authoring_service(db, lab['settings'])
        with pytest.raises(ReportAuthoringConflict, match=reason):
            verify_output(service.live, service.repository.get('P1'))


def test_current_results_preview_and_generate_latest_input_without_granting_release(lab, render, monkeypatch):
    client, state, folder = begin(lab)
    temperature(client, 0, '20')
    reopened = enter(client)
    assert reopened['revision'] == state['revision']
    assert not any(row['decision'] for row in ok(client.get(RECOVER))['rows'])
    summaries = ok(client.get('/api/projects/P1/group-completion'))['groups']
    assert [group['summary']['tested'] for group in summaries] == [1, 1]
    assert not preview(lab)['working_copy'] and not list(folder.iterdir())
    assert cells(render.docs[-1]) == [['No detriment', 'Pass'], ['20', 'Pass']]
    temperature(client, 1, '30', 'Pass')
    target, request = reviewed(client, reopened)
    assert not target['working_copy'] and not target['exists']
    generated = ok(action(client, 'generate', reopened, **request))
    data = (folder / target['file_name']).read_bytes()
    assert cells(data) == [['No detriment', 'Pass'], ['30', 'Fail']]
    assert not watermark(data) and not pending_cells(data)
    assert not generated['live']['generated_working_copy']
    assert_no_release(lab)
    (folder / target['file_name']).write_bytes(b'Operator edits')
    monkeypatch.setattr('backend.infrastructure.office.report_authoring.live_files.LiveReportFiles.read',
                        lambda *args: pytest.fail('Preview must not read the generated file.'))
    assert not preview(lab)['working_copy']
    assert cells(render.docs[-1]) == cells(data)


@pytest.mark.parametrize('signed', [True, False])
def test_corrected_ordinary_failure_uses_current_done_and_result(lab, render, signed):
    _configure_steps(lab)
    client = lab['client']
    failed = dict(result='Broken lock', observation='Broken lock', comment='Fail.')
    if signed:
        leader(lab, 'Engineer')
        seed_signed(lab, confirm(outcome='fail', **failed))
    else:
        ok(client.post(DRAFTS, json=edit(**step(1), comment_edited=True, **failed)))
    folder, _ = empty(lab)
    enter(client)
    for n in (1, 2):
        ok(client.post(TESTED, json=command(n - 1, **step(n))))
    temperature(client, 0, '20')
    ok(client.post(DRAFTS, json=edit(1, **step(1), result='No detriment', comment='Pass',
                                    comment_edited=True, observation_mode='result', observation='No detriment')))
    state = enter(client)
    row = ok(client.get('/api/projects/P1/group-completion'))['groups'][0]['steps'][0]
    assert not row['previous_fail'] and row['finished'] and row['outcome'] == 'pass'
    view = preview(lab)
    target, request = reviewed(client, state)
    generated = ok(action(client, 'generate', state, **request))
    data = (folder / target['file_name']).read_bytes()
    assert cells(render.docs[-1]) == cells(data) == [['No detriment', 'Pass'], ['20', 'Pass']]
    assert (view['working_copy'], target['working_copy'], generated['live']['generated_working_copy'],
            watermark(render.docs[-1]), watermark(data)) == (False,) * 5


def test_done_ongoing_is_still_working_copy(lab, render):
    client, state, folder = begin(lab)
    temperature(client, 0, '20', 'On-going', comment_edited=True)
    assert preview(lab)['working_copy']
    assert cells(render.docs[-1])[1] == ['20', 'On-going']
    target, request = reviewed(client, state)
    assert target['working_copy']
    ok(action(client, 'generate', state, **request))
    assert watermark((folder / target['file_name']).read_bytes())
    assert_no_release(lab, 'working copy cannot be released')


def test_done_environment_preview_uses_only_active_authored_results(lab, render):
    with lab['factory']() as session:
        row = session.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-2')
        row.test_item, row.method = 'Thermal Shock', 'USCAR-2 5.6.1'
        row.condition, row.requirement = '100 cycles', 'No damage'
        visual = session.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1')
        visual.test_item, visual.requirement = 'Visual Examination', 'No detriment'
        session.commit()
    empty(lab)
    client = lab['client']
    enter(client)
    for n in (1, 2):
        ok(client.post(TESTED, json=command(n - 1, **step(n))))
    assert not preview(lab)['working_copy']
    assert cells(render.docs[-1])[1] == ['No damage', 'Pass']
    ok(client.post(TESTED, json=command(2, 'clear', **step(2))))
    assert preview(lab)['working_copy']
    assert cells(render.docs[-1])[1] == ['', '']
    ok(client.post(TESTED, json=command(3, **step(2))))
    assert not preview(lab)['working_copy']
    assert cells(render.docs[-1])[1] == ['No damage', 'Pass']


@pytest.mark.parametrize('reading', ['35', '35 °C Details see Table 2'])
def test_current_temperature_conflict_stays_draft_until_exemption(lab, render, reading):
    client, state, folder = begin(lab)
    temperature(client, 0, reading, 'Pass', comment_edited=True)
    assert preview(lab)['working_copy']
    target, request = reviewed(client, state)
    assert target['working_copy']
    generated = ok(action(client, 'generate', state, **request))
    data = (folder / target['file_name']).read_bytes()
    assert watermark(data) and pending_cells(data) == [reading, 'Pass']
    temperature(client, 1, reading, 'Pass', customer_exemption='Customer waiver W-5')
    assert not preview(lab)['working_copy']
    complete, request = reviewed(client, generated)
    assert not complete['working_copy'] and not complete['exists']
    ok(action(client, 'generate', generated, **request))
    output = (folder / complete['file_name']).read_bytes()
    assert cells(output)[1] == [reading, 'Pass'] and not watermark(output)
    with ZipFile(BytesIO(output)) as package:
        content = package.read('word/document.xml')
        assert b'Internal note' not in content and b'Customer waiver W-5' not in content
    changed = temperature(client, 2, reading.replace('35', '36'), 'Pass')
    assert changed['temperature_conflict'] and not changed.get('customer_exemption')
    assert preview(lab)['working_copy']


def test_old_output_cannot_skip_current_conflict_even_after_body_save(lab, render):
    client, _, folder = begin(lab)
    temperature(client, 0, '35', 'Pass', comment_edited=True)
    state = ok(client.post(SAVE, json=submit(snapshot(lab))))['state']
    assert preview(lab)['working_copy']
    inspected = action(client, 'inspect-output', state)
    generated = action(client, 'generate', state, request_id=str(uuid4()),
                       target_review=inspected.json().get('target_review', ''))
    assert (inspected.status_code, generated.status_code) == (409, 409)
    assert not list(folder.iterdir())
    assert reviewed(client, state)[0]['working_copy']


def test_unadopted_base_verdict_cannot_make_a_complete_report(lab, render):
    client, _, _ = begin(lab)
    row = temperature(client, 0, '21', 'Pass', basis='c' * 64, base_result='20', base_comment='Pass')
    assert row['body_fields'] == {'result': 'set'}
    assert preview(lab)['working_copy']
    assert cells(render.docs[-1])[1] == ['21', '']


def test_progress_without_a_result_cannot_generate_an_unmarked_copy_via_legacy_route(lab):
    folder, _ = empty(lab)
    client = lab['client']
    state = enter(client)
    assert not ok(client.post(TESTED, json=command(0, **step(2))))['adopted']
    assert not ok(client.get(RECOVER))['rows']
    group = ok(client.get('/api/projects/P1/group-completion'))['groups'][1]
    assert not group['completed'] and group['summary']['finished'] == 0
    assert group['steps'][0]['outcome'] == 'pending'
    project = next(row for row in ok(client.get('/api/projects/registry')) if row['project_id'] == 'P1')
    assert project['completed_group_count'] == 0
    assert reviewed(client, state)[0]['working_copy']
    inspected = action(client, 'inspect-output', state)
    generated = action(client, 'generate', state, request_id=str(uuid4()),
                       target_review=inspected.json().get('target_review', ''))
    assert (inspected.status_code, generated.status_code) == (409, 409)
    assert not list(folder.iterdir())


def test_clearing_tested_retains_manual_text_only_in_editor_and_rechecking_restores_it(lab, render):
    client, _, _ = begin(lab)
    temperature(client, 0, '20', 'Pending', comment_edited=True)
    assert preview(lab)['working_copy'] and pending_cells(render.docs[-1]) == ['20', 'Pending']
    temperature(client, 1, '32', 'Fail', comment_edited=True)
    ok(client.post(TESTED, json=command(2, 'clear', **step(2))))
    assert preview(lab)['working_copy']
    assert cells(render.docs[-1]) == [['No detriment', 'Pass'], ['', '']]
    ok(client.post(TESTED, json=command(3, **step(2))))
    assert not preview(lab)['working_copy']
    assert cells(render.docs[-1])[1] == ['32', 'Fail']
    temperature(client, 2, '', '', comment_edited=True)
    assert preview(lab)['working_copy'] and cells(render.docs[-1])[1] == ['', '']


def test_placeholder_reading_is_not_an_observation_even_if_done(lab, render):
    client, _, _ = begin(lab)
    for n, text in enumerate(('Pending', 'On-going', 'Enter result', 'TBD')):
        temperature(client, n, text, 'Pass', comment_edited=True)
        group = ok(client.get('/api/projects/P1/group-completion'))['groups'][1]
        assert not group['completed'] and not group['passed']
        assert group['steps'][0]['result_conflict']
    assert preview(lab)['working_copy']
    assert cells(render.docs[-1])[1] == ['TBD', 'Pass']


def test_template_requires_a_reading_and_done_before_appearing_in_output(lab, render):
    client, _, _ = begin(lab, mark_temperature=False)
    saved = temperature(client, 0, '< 23 °C')
    assert saved.get('auto_comment') and saved['comment'] == 'Pass'
    assert preview(lab)['working_copy'] and cells(render.docs[-1])[1] == ['', '']
    ok(client.post(TESTED, json=command(1, **step(2))))
    assert not preview(lab)['working_copy'] and cells(render.docs[-1])[1] == ['< 23 °C', 'Pass']
    temperature(client, 1, '< \u2007 °C', 'Pass', comment_edited=True)
    assert preview(lab)['working_copy'] and cells(render.docs[-1])[1] == ['', '']


@pytest.mark.parametrize('name,requirement,reading', [
    ('Dielectric Withstanding Voltage', 'No evidence of arc-over, insulation breakdown, or leakage current >1mA',
     'No arc-over or insulation breakdown, leakage current = 14 nA'),
    ('Mating/Un-mating Force', 'Mating Force ≤75N, Un-mating Force ≥8N',
     'Mating Force ≤ 34 N; Un-mating Force ≥ 18 N'),
])
def test_specialist_template_draft_is_not_a_measurement_or_a_confirmed_observation(
        lab, render, name, requirement, reading):
    with lab['factory']() as session:
        item = session.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-2')
        item.test_item, item.requirement = name, requirement
        session.commit()
    empty(lab)
    client = lab['client']
    enter(client)
    temperature(client, 0, reading, 'Pass', comment_edited=True)
    assert preview(lab)['working_copy'] and cells(render.docs[-1])[1] == ['', '']
    ok(client.post(TESTED, json=command(0, **step(2))))
    assert preview(lab)['working_copy'] and cells(render.docs[-1])[1] == [reading, 'Pass']
    group = ok(client.get('/api/projects/P1/group-completion'))['groups'][1]
    fact, = group['steps']
    assert fact['effective_tested'] and fact['outcome'] == 'pass' and fact['missing_records']
    assert not fact['verified_pass'] and not group['passed'] and not fact.get('result_conflict')
    incomplete = reading.replace('14 nA', '\u2007 nA').replace('18 N', '\u2007 N')
    temperature(client, 1, incomplete, 'Pass')
    assert preview(lab)['working_copy'] and cells(render.docs[-1])[1] == ['', '']
    group = ok(client.get('/api/projects/P1/group-completion'))['groups'][1]
    assert not group['passed'] and group['steps'][0]['result_conflict']
    # Deleting the reading after a reload can leave ordinary spaces rather than the original slot.
    for version, fragment in enumerate(('', '-', '.'), 2):
        temperature(client, version, incomplete.replace('\u2007', fragment), 'Pass')
        assert preview(lab)['working_copy'] and cells(render.docs[-1])[1] == ['', '']
        group = ok(client.get('/api/projects/P1/group-completion'))['groups'][1]
        assert not group['passed'] and group['steps'][0]['result_conflict']


def test_ordinary_preview_uses_current_versions_even_if_a_previous_adoption_token_remains(lab, render):
    client, _, _ = begin(lab)
    old = snapshot(lab, **current(client))
    assert old['token']
    temperature(client, 0, '22', 'Refer')
    assert client.post(PREVIEW, json=old).status_code == 409
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    fresh = snapshot(lab, **current(client))
    assert fresh['token'] != old['token']
    fresh['token'] = old['token']
    assert not ok(client.post(PREVIEW, json=fresh))['working_copy']
    assert cells(render.docs[-1])[1] == ['22', 'Refer']


def test_previously_saved_cells_never_restore_cleared_values_or_authorize_delivery(lab, render):
    client, _, _ = begin(lab)
    temperature(client, 0, '22', 'Acceptable')
    state = ok(client.post(SAVE, json=submit(snapshot(lab))))['state']
    target, request = reviewed(client, state)
    assert not target['working_copy']
    ok(action(client, 'generate', state, **request))
    assert_no_release(lab)
    temperature(client, 1, '', '', comment_edited=True)
    assert preview(lab)['working_copy'] and cells(render.docs[-1])[1] == ['', '']


def test_linked_measurement_cannot_be_promoted_by_ordinary_entry(lab, thermal, render):
    client, _ = thermal
    temperature_source(lab)
    ok(client.post(TESTED, json=command(0, **step(1))))
    ok(client.post(DRAFTS, json=edit(**step(1), result='20 °C', comment='Pass')))
    assert preview(lab)['working_copy']
    assert pending_cells(render.docs[-1]) == ['20 °C', 'Pass']


def applicability(client, number, choice):
    identity = step(number)
    draft = next((r for r in ok(client.get(RECOVER))['rows'] if step_key(r) == step_key(identity)), {})
    values = {name: draft.get(name, '') for name in ('result', 'comment', 'observation')}
    for field in ('basis', 'base_result', 'base_comment', 'observation_mode', 'customer_exemption'):
        if field in draft:
            values[field] = draft[field]
    if choice == 'exclude':
        values['exclusion_reason'] = 'Internal scope decision R10'
    saved = ok(client.post(DRAFTS, json=edit(draft.get('version', 0), **identity,
                                             applicability=choice, **values)))
    for name in ('basis', 'base_result', 'base_comment'):
        if name in draft:
            assert saved[name] == draft[name]
    return saved


def test_reopen_automatic_visual_result_and_change_only_applicability(lab):
    client, _, _ = begin(lab)
    for action in ('exclude', 'restore'):
        saved = applicability(client, 1, action)
        assert (saved['result'], saved['comment']) == ('No detriment', 'Pass')
        assert saved['auto_comment'] and not saved.get('decision')


def test_typed_na_restores_only_eligible_current_verdict_and_waiver(lab, render):
    client, _, _ = begin(lab)
    temperature(client, 0, '35', 'Pass', comment_edited=True, customer_exemption='Private waiver')
    temperature(client, 1, '35.0', 'N/A', comment_edited=True)
    applicability(client, 2, 'exclude')
    assert not preview(lab)['working_copy']
    assert cells(render.docs[-1])[1] == ['', 'N/A']
    saved = applicability(client, 2, 'restore')
    assert saved['customer_exemption'] == 'Private waiver' and saved['comment'] == 'Pass'
    assert not preview(lab)['working_copy']
    assert cells(render.docs[-1])[1] == ['35.0', 'Pass']
    temperature(client, 4, '36', 'N/A', comment_edited=True)
    applicability(client, 2, 'exclude')
    saved = applicability(client, 2, 'restore')
    assert saved.get('temperature_conflict') and not saved.get('customer_exemption')
    assert preview(lab)['working_copy']


@pytest.mark.parametrize("fragments", [("No", "Not", "Not applicabl"), ("Not appl",), ()])
def test_long_keyboard_exclusion_restores_the_manual_verdict(lab, render, fragments):
    client, _, _ = begin(lab)
    temperature(client, 0, '20')
    for version, comment in enumerate(("Fail", *fragments, "Not applicable"), start=1):
        saved = ok(client.post(DRAFTS, json=edit(version, **step(1), result='Cracked', comment=comment,
                                                 comment_edited=True, observation='Private observation')))
        assert saved['comment'] == comment and not saved.get('excluded_from_execution')
        if comment in fragments:
            assert preview(lab)['working_copy']
            assert cells(render.docs[-1])[0] == ['Cracked', comment]
    applicability(client, 1, 'exclude')
    restored = applicability(client, 1, 'restore')
    assert (restored['comment'], restored['observation']) == ('Fail', 'Private observation')
    assert not preview(lab)['working_copy']
    assert cells(render.docs[-1]) == [['Cracked', 'Fail'], ['20', 'Pass']]


def test_unfinished_applicability_text_without_a_previous_verdict_is_a_draft(lab, render):
    client, _, _ = begin(lab)
    temperature(client, 0, '20', 'Not applicabl', comment_edited=True)
    assert preview(lab)['working_copy']
    temperature(client, 1, '20', 'No', comment_edited=True)
    assert preview(lab)['working_copy']
    assert cells(render.docs[-1])[1] == ['20', 'No']
    temperature(client, 2, '20', 'Not applicable', comment_edited=True)
    applicability(client, 2, 'exclude')
    assert applicability(client, 2, 'restore')['comment'] == 'No'
    assert preview(lab)['working_copy'] and cells(render.docs[-1])[1] == ['20', 'No']


def test_typed_na_does_not_turn_an_automatic_visual_pass_into_a_manual_verdict(lab, render):
    client, _, _ = begin(lab)
    ok(client.post(DRAFTS, json=edit(1, **step(1), result='No detriment', comment='N/A',
                                    observation='No detriment', comment_edited=True)))
    applicability(client, 1, 'exclude')
    restored = applicability(client, 1, 'restore')
    assert restored['comment'] == 'Pass' and restored['auto_comment']
    changed = ok(client.post(DRAFTS, json=edit(4, **step(1), result='Cracked', comment='Pass',
                                            observation='Cracked')))
    assert changed['comment'] == 'Pending'


@pytest.mark.parametrize('number', [1, 2])
def test_explicit_exclusion_renders_only_na_and_restores_original_results(lab, render, number):
    client, _, folder = begin(lab)
    # The saved body has normal results. Restoring applicability must use the newer entries.
    temperature(client, 0, '20')
    ok(client.post(SAVE, json=submit(snapshot(lab))))
    ok(client.post(DRAFTS, json=edit(1, **step(1), result='Cracked housing', comment='Fail',
                                    comment_edited=True, observation='Private observation')))
    temperature(client, 1, '35', 'Pass', comment_edited=True, customer_exemption='Customer waiver W-5')
    original = [['Cracked housing', 'Fail'], ['35', 'Pass']]
    excluded = applicability(client, number, 'exclude')
    assert excluded['excluded_from_execution'] and excluded['decision'] is None
    assert [excluded['result'], excluded['comment']] == original[number - 1]
    state = enter(client)
    summary = ok(client.get('/api/projects/P1/group-completion'))['summary']
    assert summary['applicable'] == summary['tested'] == summary['not_applicable'] == 1
    expected = original.copy()
    expected[number - 1] = ['', 'N/A']
    assert not preview(lab)['working_copy'] and cells(render.docs[-1]) == expected
    target, request = reviewed(client, state)
    assert not target['working_copy']
    ok(action(client, 'generate', state, **request))
    report = (folder / target['file_name']).read_bytes()
    assert cells(report) == expected and not watermark(report) and not pending_cells(report)
    with ZipFile(BytesIO(report)) as package:
        content = package.read('word/document.xml')
        for note in (b'Internal scope decision R10', b'Private observation', b'Internal note', b'Customer waiver W-5'):
            assert note not in content
    assert_no_release(lab)
    applicability(client, number, 'restore')
    assert not preview(lab)['working_copy'] and cells(render.docs[-1]) == original


def test_untested_exclusion_is_complete_but_restoring_it_does_not_invent_a_measurement(lab, render):
    client, _, _ = begin(lab, mark_temperature=False)
    applicability(client, 2, 'exclude')
    assert not preview(lab)['working_copy'] and cells(render.docs[-1])[1] == ['', 'N/A']
    restored = applicability(client, 2, 'restore')
    assert preview(lab)['working_copy'] and cells(render.docs[-1])[1] == ['', '']
    ok(client.post(TESTED, json=command(1, **step(2))))
    temperature(client, restored['version'], '20', 'N/A', comment_edited=True)
    assert preview(lab)['working_copy']
    assert ok(client.get('/api/projects/P1/group-completion'))['summary']['not_applicable'] == 0
