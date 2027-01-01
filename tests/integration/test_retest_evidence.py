"""A retest completion retires only the evidence that predates that execution."""
import pytest

from backend.application.report_authoring.delivery_scope import STEP_KEYS
from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_group_management import manage
from tests.integration.test_measurement_api import BASE as IMPORT, choice, command, electrical, review, upload as readings_upload
from tests.integration.test_measurement_resistance import _plan, prepare, readings
from tests.integration.test_report_authoring_api import upload
from tests.integration.test_report_delivery_api import ready_interim_pair, ready_pair, save_request
from tests.integration.test_status_evidence import _applied_cr, _prepared_cr, evidence, key
from tests.integration.test_worksheet_adoption import (
    BASE, DRAFTS, RECOVER, WORD, _stored, adopt, command as adoption, configured_profile,
    confirm, edit, lab, ok, original,
)
from tests.integration.test_worksheet_batch import scope
from tests.integration.test_worksheet_tested_confirmation import CONFIRM as PROFESSIONAL, _request
from tests.integration.test_worksheet_tested import TESTED, command as mark_step, group_command


def finish(client, token='1'):
    manage(client, 'request', [token], reason='Verify replacement sample')
    manage(client, 'complete', [token])


def _review(client, token='1', **values):
    request = _request(client, token)
    request['confirmed_by'] = 'Engineer'
    request['rows'][0].update(reviewed=True, **values)
    return request


def test_retest_reviews_only_the_affected_signature_and_rejects_stale_confirmation(lab):
    client = lab['client']
    previous = scope(lab)
    for token in ('1', '10(a)', '10(b)'):
        seed_signed(lab, confirm(step_token=token))
    ok(client.post(TESTED, json=group_command(client, 0)))
    manage(client, 'request', ['10(a)', '10(b)'], reason='Verify replacement samples')
    manage(client, 'cancel', ['10(b)'], reason='Sample retained')
    rows = evidence(lab)
    pending, restored = rows[key('10(a)')], rows[key('10(b)')]
    assert pending['retest_id'] and pending['previous_pass'] and not pending['verified_pass']
    assert not restored.get('retest_id') and restored['verified_pass']
    assert rows[key()]['verified_pass']
    manage(client, 'complete', ['10(a)'])
    rows = evidence(lab)
    assert rows[key()]['verified_pass'] and rows[key('10(b)')]['verified_pass']
    stale = rows[key('10(a)')]
    assert stale['retest_review'] and stale['review_required'] and not stale['verified_pass']
    assert stale['effective_tested'] and not stale['decision']
    current = ok(client.get(RECOVER))
    assert current['review_token'] != previous
    draft = next(d for d in current['rows'] if d['step_token'] == '10(a)')
    assert not draft['decision'] and draft['version'] == 1 and draft['comment'] == 'Pass'
    fresh = _review(client, '10(a)')
    assert client.post(PROFESSIONAL, json=dict(fresh, review_token=previous)).status_code == 409
    signed = ok(client.post(PROFESSIONAL, json=fresh))
    record, = signed['confirmed']
    assert record['version'] == 2 and record['decision']['outcome'] == 'pass'
    assert ok(client.post(PROFESSIONAL, json=fresh))['confirmed'] == [record]
    assert evidence(lab)[key('10(a)')]['verified_pass']
    finish(client, '10(a)')
    assert client.post(PROFESSIONAL, json=fresh).status_code == 409
    assert evidence(lab)[key('10(a)')]['retest_review']


@pytest.mark.parametrize('external_word', [False, True])
def test_autosave_after_retest_records_text_before_individual_review(lab, external_word):
    from backend.application.report_authoring.delivery_scope import step_key
    from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository

    client = lab['client']
    if external_word:
        path = original(lab)
    else:
        scope(lab)
    failure = confirm(result='Broken lock', observation='Broken lock', outcome='fail', comment='Fail',
                      basis=ok(client.get(WORD))['basis'])
    original_fail = seed_signed(lab, failure)
    ok(client.post(TESTED, json=group_command(client, 0)))
    if external_word:
        assert ok(adopt(client, adoption(client)))['saved'] == 1
        before = path.read_bytes()
    stale = _review(client)
    finish(client)
    source = ok(client.get(WORD))
    original_cells = source['groups'][0]['rows'][0][4:6] if external_word else ['', '']
    values = dict(result='No visible damage', comment='Pass', observation='No visible damage', observation_mode='result',
                  basis=source['basis'], base_result=original_cells[0], base_comment=original_cells[1])
    text = edit(1, **values)
    saved = ok(client.post(DRAFTS, json=text))
    assert ok(client.post(DRAFTS, json=text)) == saved
    assert saved['historical_decision']['outcome'] == 'fail'
    assert saved['version'] == 2 and not saved['decision'] and not saved.get('current_execution')
    reopened, = ok(client.get(RECOVER))['rows']
    assert reopened['result'] == 'No visible damage' and reopened['historical_decision']['outcome'] == 'fail'
    status = evidence(lab)[key()]
    assert status['retest_review'] and not status['verified_pass']
    assert client.post(PROFESSIONAL, json=stale).status_code == 409
    request = _review(client, **values, outcome='pass')
    invalid = dict(request, rows=[dict(request['rows'][0], reviewed=False)])
    assert ok(client.post(PROFESSIONAL, json=invalid))['skipped']
    report = ok(client.post(PROFESSIONAL, json=request))
    assert not report['skipped'], report['skipped']
    reviewed, = report['confirmed']
    assert reviewed['version'] == 3 and reviewed['retest_completion'] and reviewed['decision']['outcome'] == 'pass'
    assert ok(client.post(PROFESSIONAL, json=request))['confirmed'] == [reviewed]
    if external_word:
        # Explicit adoption is required before a written Fail can be superseded.
        assert path.read_bytes() == before
        assert evidence(lab)[key()]['previous_fail']
        assert ok(adopt(client, adoption(client)))['saved'] == 1
        assert ok(client.get(WORD))['groups'][0]['rows'][0][4:6] == ['No visible damage', 'Pass']
    assert evidence(lab)[key()]['verified_pass']
    with lab['factory']() as db:
        assert WorksheetRepository(db).worksheet_revision('P1', failure['matrix_id'], step_key(failure), 1) == original_fail


def test_retested_step_without_an_observation_requires_individual_review(lab):
    client = lab['client']
    scope(lab)
    ok(client.post(TESTED, json=group_command(client, 0)))
    finish(client)
    current = ok(client.get(RECOVER))
    assert current['retest_reviews'] == [dict(zip(STEP_KEYS, key()))]
    unreviewed = _review(client)
    unreviewed['rows'][0]['reviewed'] = False
    result = ok(client.post(PROFESSIONAL, json=unreviewed))
    assert not result['confirmed'] and 'retest' in result['skipped'][0]['reason']
    assert not ok(client.get(RECOVER))['rows']
    assert ok(client.post(PROFESSIONAL, json=_review(client)))['confirmed']
    assert not ok(client.get(RECOVER))['retest_reviews']
    assert evidence(lab)[key()]['verified_pass']


def test_retest_preserves_word_failure_and_requires_new_adoption_for_delivery(lab):
    client = lab['client']
    path = original(lab)
    failed = dict(result='Broken lock', observation='Broken lock', outcome='fail', comment='Fail')
    seed_signed(lab, confirm(**failed, basis=ok(client.get(WORD))['basis']))
    ok(client.post(TESTED, json=group_command(client, 0)))
    assert ok(adopt(client, adoption(client)))['saved'] == 1
    before = _stored(lab), path.read_bytes()
    finish(client)
    row = evidence(lab)[key()]
    assert row['written'] and row['previous_fail'] and row['retest_review']
    assert not (row['reported_fail'] or row['verified_fail'] or row['verified_pass'])
    assert (_stored(lab), path.read_bytes()) == before
    assert not ok(client.get(BASE + '/coverage'))['rows'][0]['applied_result_ids']
    review_request = _review(client, **failed, basis=ok(client.get(WORD))['basis'],
                             base_result='Broken lock', base_comment='Fail')
    assert ok(client.post(PROFESSIONAL, json=review_request))['confirmed']
    assert evidence(lab)[key()]['verified_fail']
    assert not ok(client.get(BASE + '/coverage'))['rows'][0]['applied_result_ids']
    assert ok(adopt(client, adoption(client)))['saved'] == 1
    assert ok(client.get(BASE + '/coverage'))['rows'][0]['applied_result_ids']


def test_manual_failure_and_completed_retest_survive_another_cancel(lab):
    client = lab['client']
    first = edit(result='Broken lock', observation='Broken lock', observation_mode='result', comment='Fail')
    ok(client.post(DRAFTS, json=first))
    ok(client.post(TESTED, json=group_command(client, 0)))
    before = evidence(lab)[key()]
    assert before['verified_fail'] and not before['decision']
    finish(client)
    retired = evidence(lab)[key()]
    assert retired['retest_review'] and not retired['verified_fail']
    saved, = ok(client.get(RECOVER))['rows']
    assert saved['result'] == 'Broken lock' and saved['comment'] == 'Fail'

    # This is a separate observation entered after the completed retest.
    latest = edit(1, result='Still broken', observation='Still broken', observation_mode='result', comment='Fail')
    ok(client.post(DRAFTS, json=latest))
    manage(client, 'request', ['1'], reason='Check again')
    manage(client, 'cancel', ['1'], reason='Cancelled')
    row = evidence(lab)[key()]
    assert row['retest_review'] and row['reported_fail'] and not row['verified_fail']
    assert row['saved_result'] == 'Still broken' and not row['decision']


@pytest.mark.parametrize('delta', [True, False])
def test_initial_retest_invalidates_the_actual_delta_only(electrical, lab, delta):
    _plan(lab, delta=delta)
    _, sign = prepare(electrical, readings(delta=delta))
    assert ok(electrical.post(IMPORT + '/confirm', json=sign))['saved'] == 2
    ok(electrical.post(TESTED, json=group_command(electrical, 0)))
    previous = review(electrical)
    finish(electrical, '2')
    rows = evidence(lab)
    assert rows[key('2')]['retest_review'] and not rows[key('2')]['verified_pass']
    assert rows[key('6')]['verified_pass'] is not delta
    assert bool(rows[key('6')].get('retest_review')) is delta
    old = command(previous, [], [r['id'] for r in previous['rows']])
    assert electrical.post(IMPORT + '/confirm', json=old).status_code == 409
    stale = review(electrical)['rows'][0]
    assert stale['status'] == 'review' and any('retest' in issue.lower() for issue in stale['issues'])
    from tests.integration.test_llcr_retest import _edit
    # The original helper changes only E10. Update all three initial specimens
    # without touching the absolute final or any of its raw measurements.
    fresh_initial = _edit(readings(delta=delta, initial=.081), D10=.079, F10=.078)
    current = readings_upload(electrical, ('readings.xlsx', fresh_initial))
    selected = [r['id'] for r in current['rows'] if r['status'] != 'confirmed']
    assert len(selected) == (2 if delta else 1)
    for ident in selected:
        current = review(electrical)
        row = next(r for r in current['rows'] if r['id'] == ident)
        assert row['retest']
        edit = choice(row, verify_scope=True, reason='Checked these readings against the retest sample')
        preview = ok(electrical.post(IMPORT + '/preview', json=command(current, [edit])))
        fresh = command(preview, [edit], [ident])
        assert ok(electrical.post(IMPORT + '/confirm', json=fresh))['saved'] == 1
    resolved = evidence(lab)
    assert all(resolved[key(token)]['verified_pass'] for token in ('2', '6'))


def test_old_confirmed_result_cannot_be_written_to_a_real_project_word(lab):
    client = lab['client']
    path, request = _prepared_cr(lab, 'pass')
    ok(client.post(TESTED, json=group_command(client, 0)))
    finish(client)
    before = _stored(lab), path.read_bytes()
    response = client.post(BASE + '/results/apply', json=request)
    assert (_stored(lab), path.read_bytes()) == before
    assert response.status_code == 409 and 'retest' in response.text.lower()


@pytest.mark.parametrize('dataset', [False, True])
def test_retest_rejects_prepared_batch_and_new_preview_only_for_stale_inputs(lab, dataset):
    from tests.integration.test_report_batch_llcr_api import apply, prepared_llcr_and_cr, preview
    from tests.integration.test_report_batch_assembly_api import prepared_results, preview_batch

    client = lab['client']
    if dataset:
        initial, source, _ = prepared_llcr_and_cr(lab)
        plan = ok(preview(lab, initial, source.dataset_id))
    else:
        initial, _ = prepared_results(lab)
        plan = ok(preview_batch(lab, initial))
    assert plan['assembly_plan']['can_apply']
    ok(client.post(TESTED, json=group_command(client, 0)))
    finish(client)
    before = _stored(lab)
    assert apply(lab, plan).status_code == 409
    assert not ok(client.get(BASE))['assembly_plan']['can_apply']
    rejected = preview(lab, plan, source.dataset_id) if dataset else preview_batch(lab, plan)
    assert rejected.status_code == 409 and 'retest' in rejected.text.lower()
    assert _stored(lab) == before
    remaining = dict(plan, results=plan['results'][-1:])
    assert ok(preview_batch(lab, remaining))['assembly_plan']['can_apply']


def test_retired_llcr_cannot_be_reapplied_as_a_whole_dataset(lab, monkeypatch):
    from tests.integration.test_report_batch_llcr_api import WordGateway, prepared_llcr_and_cr

    monkeypatch.setattr(lab['writer'], 'synchronize_llcr_results',
                        WordGateway().synchronize_llcr_results, raising=False)
    initial, dataset, _ = prepared_llcr_and_cr(lab, all_steps=True)
    client = lab['client']
    ok(client.post(TESTED, json=group_command(client, 0)))
    finish(client)
    before = _stored(lab)
    response = client.post(BASE + '/working-copy/llcr', json={
        'expected_revision': initial['revision'], 'dataset_revision_id': dataset.dataset_id,
        'expected_sha256': initial['outputs'][-1]['artifact']['sha256']})
    assert response.status_code == 409 and 'retest' in response.text.lower()
    assert _stored(lab) == before


@pytest.mark.parametrize('force', [False, True])
def test_changed_basis_cannot_reconfirm_the_same_professional_workbook(lab, electrical, force):
    from io import BytesIO
    from openpyxl import load_workbook
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
    from tests.integration.test_measurement_api import book
    from tests.integration.test_measurement_resistance import _bytes
    from tests.unit.test_report_force_workbook import workbook

    client = lab['client']
    step = dict(zip(STEP_KEYS, key()))
    if force:
        with lab['factory']() as db:
            db.get(ConfirmedMatrixRowModel, key()[1]).test_item = 'Mating / Un-mating force'
            db.commit()
        data = load_workbook(BytesIO(workbook()))
        data.active['N2'] = 'Group G1'
        content, route = _bytes(data), BASE + '/force-workbook'
    else:
        content, route = book(), BASE + '/electrical-workbook'
    source = ok(upload(lab, role='evidence', name='test.xlsx', content=content))
    params = dict(expected_revision=source['revision'], source_id=source['sources'][0]['source_id'])
    preview = ok(client.post(route + '/preview', json=params))
    if force:
        selected = dict(key=preview['components'][0]['key'], **step, limit='15', basis='Checked')
        choices = dict(selections=[selected])
    else:
        item = next(b for b in preview['blocks'] if b['metric'] == 'ir')
        selected = dict(block_id=item['block_id'], **step, outcome='pass', acceptance_reason='Checked')
        choices = dict(blocks=[selected])
    confirmed = ok(client.post(route + '/confirm', json=dict(
        **params, **choices, confirmed_by='Engineer', preview_sha256=preview['preview_sha256'])))
    params.update(expected_revision=confirmed['revision'])
    ok(client.post(TESTED, json=group_command(client, 0)))
    finish(client)
    before = _stored(lab)
    selected['basis' if force else 'acceptance_reason'] = 'Different reason, identical source'
    current = ok(client.post(route + '/preview', json=params))
    response = client.post(route + '/confirm', json=dict(
        **params, **choices, confirmed_by='Engineer', preview_sha256=current['preview_sha256']))
    assert response.status_code == 409 and 'retest' in response.text.lower()
    assert _stored(lab) == before


def test_retained_professional_evidence_cannot_supply_old_coverage(lab):
    client = lab['client']
    path, _ = _applied_cr(lab, 'pass')
    before = path.read_bytes()
    ok(client.post(TESTED, json=group_command(client, 0)))
    finish(client)
    row = evidence(lab)[key()]
    assert row['written'] and row['retest_review'] and not row['verified_pass']
    coverage = ok(client.get(BASE + '/coverage'))
    stale = coverage['rows'][0]
    assert stale['status'] == 'needs_review' and not stale['applied_result_ids']
    assert not stale['usable_result_ids'] and 'retest' in ' '.join(stale['reasons']).lower()
    assert path.read_bytes() == before


@pytest.mark.parametrize('reading', [b'21,100', b'40,200'], ids=['changed-R', 'equal-R-new-inputs'])
def test_retained_delta_rechecks_its_initial_and_rejects_old_result_previews(lab, reading):
    _plan(lab, delta=True, samples='1')
    client = lab['client']
    state = ok(upload(lab, role='cr', name='Readings.csv', content=b'SN,V,I,Initial\nSN1,20,100,0.1\n'))
    requests = []
    for token in ('2', '6'):
        request = dict(expected_revision=state['revision'], source_id=state['sources'][0]['source_id'],
                       kind='cr', group_id=key()[0], row_id=key()[1], step_token=token,
                       columns=dict(sample=1, voltage=2, current=3, initial_mohm=4),
                       quantity='absolute' if token == '2' else 'delta', outcome='pass',
                       acceptance_reason='Reviewed against the recorded requirement')
        preview = ok(client.post(BASE + '/results/preview', json=request))
        state = ok(client.post(BASE + '/results/confirm', json=dict(request, preview_sha256=preview['preview_sha256'])))
        requests.append(request)
    before = evidence(lab)
    assert all(before[key(token)]['verified_pass'] for token in ('2', '6'))
    again = dict(requests[0], expected_revision=state['revision'])
    old = ok(client.post(BASE + '/results/preview', json=again))
    ok(client.post(TESTED, json=group_command(client, 0)))
    finish(client, '2')
    after = evidence(lab)
    assert all(after[key(token)].get('retest_review') and not after[key(token)]['verified_pass']
               for token in ('2', '6'))
    assert client.post(BASE + '/results/confirm', json=dict(again, preview_sha256=old['preview_sha256'])).status_code == 409
    assert client.post(BASE + '/results/preview', json=again).status_code == 409
    copy = ok(upload(lab, role='cr', revision=state['revision'], name='Renamed.csv',
                     content=b'SN,V,I,Initial\r\nSN1,20.0,100,0.1\r\n'))
    for params in requests:
        old_input = dict(params, expected_revision=copy['revision'], source_id=copy['sources'][-1]['source_id'])
        assert client.post(BASE + '/results/preview', json=old_input).status_code == 409
    new = ok(upload(lab, role='cr', revision=copy['revision'], name='Retest.csv',
                    content=b'SN,V,I,Initial\nSN1,' + reading + b',0.11\n'))
    again.update(expected_revision=new['revision'], source_id=new['sources'][-1]['source_id'])
    fresh = ok(client.post(BASE + '/results/preview', json=again))
    ok(client.post(BASE + '/results/confirm', json=dict(again, preview_sha256=fresh['preview_sha256'])))
    signed = evidence(lab)
    assert signed[key('2')]['verified_pass'] and signed[key('6')]['retest_review']
    # A different V/I pair can yield the same R. The new baseline is also distinguishable.
    delta = dict(again, step_token='6', quantity='delta', expected_revision=new['revision'] + 1)
    assert ok(client.post(BASE + '/results/preview', json=delta))['data']['rows'][0]['initial_mohm'] == '0.11'


def test_reimporting_an_older_pass_cannot_replace_a_retired_llcr_failure(lab):
    from dataclasses import replace
    from backend.infrastructure.storage.repositories.result_dataset import ResultDatasetRepository
    from tests.integration.test_report_batch_llcr_api import seed_llcr

    client = lab['client']
    first = seed_llcr(lab)
    failed = replace(first.payload.entries[0], provisional_outcome='fail', confirmed_outcome='fail')
    second = replace(first, dataset_id='llcr-2', revision=2, source=replace(first.source, sha256='b' * 64),
                     payload=replace(first.payload, entries=(failed,)))
    with lab['factory']() as db:
        ResultDatasetRepository(db).create_dataset(second)
        db.commit()
    ok(client.post(TESTED, json=group_command(client, 0)))
    assert evidence(lab)[key()]['verified_fail']
    finish(client)
    third = seed_llcr(lab, revision=3)
    assert first.source.sha256 == third.source.sha256
    stale = evidence(lab)[key()]
    assert stale.get('retest_review') and stale['previous_fail'] and not stale['verified_pass']
    assert not ok(client.get(BASE + '/coverage'))['rows'][0]['usable_result_ids']


def test_republishing_the_same_llcr_dataset_cannot_reinstate_a_retired_signature(lab):
    from tests.integration.test_report_batch_llcr_api import seed_llcr

    client = lab['client']
    first = seed_llcr(lab)
    ok(client.post(TESTED, json=group_command(client, 0)))
    assert evidence(lab)[key()]['verified_pass']
    finish(client)
    assert evidence(lab)[key()]['retest_review']
    legacy = '/api/projects/P1/report-workspace/'
    for endpoint in ('current-report/llcr/preview', 'llcr-drafts'):
        denied = client.post(legacy + endpoint, json={'dataset_id': first.dataset_id})
        assert denied.status_code == 409 and 'retest' in denied.text.lower()
    duplicate = seed_llcr(lab, revision=2)
    assert duplicate.source.sha256 == first.source.sha256
    stale = evidence(lab)[key()]
    assert stale['retest_review'] and not stale['verified_pass']
    assert not ok(client.get(BASE + '/coverage'))['rows'][0]['usable_result_ids']


def test_final_rechecks_retest_after_preview_and_preserves_the_pair(lab, monkeypatch):
    state, official, _ = ready_pair(lab, monkeypatch)
    before = official.read_bytes()
    client = lab['client']
    ok(client.post(TESTED, json=group_command(client, 0)))
    preview = ok(client.get(BASE + '/delivery'))
    assert preview['can_save'], preview['issues']
    finish(client)
    blocked = ok(client.get(BASE + '/delivery'))
    assert not blocked['can_save']
    assert any(issue['code'] == 'coverage_incomplete' and 'retest' in issue['message'].lower()
               for issue in blocked['issues'])
    assert client.post(BASE + '/delivery/save', json=save_request(state, preview)).status_code == 409
    assert official.read_bytes() == before and not ok(client.get(BASE + '/delivery/history'))


def test_interim_can_still_deliver_the_unaffected_scope(lab, monkeypatch):
    client = lab['client']
    state, official, _ = ready_interim_pair(lab, monkeypatch, draft=True)
    before = official.read_bytes()
    first, second = [{k: step[k] for k in STEP_KEYS} for step in state['context']['steps']]
    ok(client.post(TESTED, json=mark_step(0, **second)))
    manage(client, 'request', ['2'], group_id=second['group_id'], reason='Check replacement')
    manage(client, 'complete', ['2'], group_id=second['group_id'])
    manage(client, 'hold', reason='Awaiting equipment')
    output = state['outputs'][-1]
    url = BASE + '/outputs/' + output['output_id'] + '/chapters'
    chapters = ok(client.get(url, params={'expected_revision': state['revision']}))['chapters']
    conclusion = next(c for c in chapters if c['number'] == 2)
    state = ok(client.post(url, json=dict(expected_revision=state['revision'], chapter_id=conclusion['id'],
        review=dict(scope=[first], source_ids=[state['results'][0]['source_id']], note='Checked selected measurements.'))))
    scope = dict(matrix_id='cmv-1', steps=[first], conclusions_checked=True)
    request = dict(expected_revision=state['revision'], output_id=output['output_id'],
                   output_sha256=output['artifact']['sha256'], delivery_scope=scope,
                   customer_output_id=state['customer_outputs'][-1]['output_id'])
    preview = ok(client.post(BASE + '/delivery/preview', json=request))
    assert preview['can_save'], preview['issues']
    ok(client.post(BASE + '/delivery/save', json=dict(request, preview_sha256=preview['preview_sha256'],
                                                        confirmed_by='QA')))
    entry, = ok(client.get(BASE + '/delivery/history'))
    assert entry['scope']['kind'] == 'interim' and len(entry['scope']['steps']) == 1
    assert official.read_bytes() == before
