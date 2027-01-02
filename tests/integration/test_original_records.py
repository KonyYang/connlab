"""A handwritten verdict, raw-data verification and release are different facts."""
import pytest

from tests.integration.test_current_execution_output import (
    DRAFTS, TESTED, action, assert_no_release, cells, command, edit, empty, enter, lab, ok, preview,
    render, reviewed, step, temperature_source, thermal, watermark,
)
from tests.integration.test_measurement_api import BASE, command as review_command, electrical, prepare
from tests.integration.test_report_execution_details import (
    DETAILS, REFERENCES, case, detail, editor, progress, read, save, target, workspace,
)


def fact(client):
    return ok(client.get('/api/projects/P1/group-completion'))['groups'][0]['steps'][0]


@pytest.mark.parametrize('reading,comment,outcome', [
    ('≥ 550 MΩ', 'Pass', 'pass'), ('≥ 400 MΩ', 'Fail', 'fail'),
])
def test_original_records_follow_done_and_measurement_review(electrical, reading, comment, outcome, monkeypatch):
    client = electrical
    ok(client.post(DRAFTS, json=edit(**step(1), result=reading, comment=comment, observation='', comment_edited=True)))
    assert not fact(client).get('missing_records')
    ok(client.post(TESTED, json=command(0, **step(1))))
    row = fact(client)
    assert row['outcome'] == outcome and row['effective_tested'] and not row['verified_pass']
    assert row['missing_records'] == [{'label': 'Insulation resistance'}]
    _, sign = prepare(client)
    review = fact(client)
    assert review['review_required'] and not review.get('missing_records')
    if outcome == 'pass':
        sign['rows'][0]['reason'] = 'Use instrument results and keep my manual note separately.'
        checked = ok(client.post(BASE + '/preview', json=dict(sign, selected=[])))
        response = ok(client.post(BASE + '/confirm', json=review_command(checked, sign['rows'], sign['selected'])))
        assert response['saved'] == 2, response['skipped']
        row = fact(client)
        assert not row.get('missing_records') and row['linked'] and row['saved_result'] == reading
        assert row['review_required'] and not row['verified_pass']  # Independent text still needs comparison.
        reason = 'The retained original is missing or changed. Restore it before confirming.'
        monkeypatch.setattr('backend.application.report_authoring.measurement_recheck.SourceChecks._check',
                            lambda *_: (reason, None))
        row = fact(client)
        assert not row['verified_pass'] and not row.get('missing_records') and reason in row['reasons'], row


@pytest.mark.parametrize('value,different', [('25 °C', True), ('20 °C', False)])
def test_original_temperature_difference_cannot_be_verified_by_done(lab, thermal, render, value, different):
    client, _ = thermal
    temperature_source(lab)
    ok(client.post(TESTED, json=command(0, **step(1))))
    ok(client.post(DRAFTS, json=edit(**step(1), result=value, comment='Pass')))
    row = fact(client)
    assert bool(row.get('result_conflict')) == different, (row['reasons'], row.get('saved_result'))
    assert not row['verified_pass'] and not row.get('missing_records') and row['review_required']
    assert preview(lab)['working_copy']


def test_each_detail_keeps_its_original_record_identity(case):
    client = case['client']
    plan = read(client)
    children = [detail('Contact Resistance, Low Level (LLCR)', stage + ' ≤ 0.02 mΩ', 'Pass',
                       condition='20 mV, 100 mA', requirement=stage + ' ≤ 0.3 mΩ', description=stage + ' LLCR')
                for stage in ('Initial', 'Final')]
    ok(client.post(DETAILS, json=save(plan, children)))
    row = progress(client)['steps'][2]
    assert row.get('missing_records') == [dict(label='LLCR', detail_id=d['detail_id']) for d in children]
    assert row['outcome'] == 'pass' and not row['verified_pass']

    from tests.integration.test_report_authoring_api import BASE as REPORT, upload
    revision = ok(client.get(REPORT))['revision']
    ok(upload(case, role='evidence', name='meter.txt', revision=revision, content=b'Initial; Final'))
    options = ok(client.get(REFERENCES, params=target(plan, 3)))['references']
    source = next(item for item in options if 'meter.txt' in item['label'])
    children[0].update(references=[source])
    ok(client.post(DETAILS, json=save(plan, children, 1)))
    row = progress(client)['steps'][2]
    assert row['missing_records'] == [dict(label='LLCR', detail_id=children[1]['detail_id'])]
    children[1].update(references=[source])
    ok(client.post(DETAILS, json=save(plan, children, 2)))
    row = progress(client)['steps'][2]
    assert row['review_required'] and 'distinct source section' in row['reasons'][0]
    for child in children:
        child['references'] = [dict(source, section=child['description'])]
    ok(client.post(DETAILS, json=save(plan, children, 3)))
    row = progress(client)['steps'][2]
    assert not row.get('missing_records') and not row['verified_pass'] and row['outcome'] == 'pass'


def test_unverified_manual_reading_stays_a_marked_working_copy(electrical, lab, render):
    folder, _ = empty(lab)
    state = enter(electrical)
    ok(electrical.post(DRAFTS, json=edit(**step(1), result='≥ 550 MΩ', comment='Pass', observation='',
                                        comment_edited=True)))
    ok(electrical.post(TESTED, json=command(0, **step(1))))
    assert preview(lab)['working_copy'] and watermark(render.docs[-1])
    target, request = reviewed(electrical, state)
    assert target['working_copy']
    ok(action(electrical, 'generate', state, **request))
    data = (folder / target['file_name']).read_bytes()
    assert watermark(data) and cells(data)[0] == ['≥ 550 MΩ', 'Pass']
    assert_no_release(lab, 'working copy cannot be released')


def test_pending_without_reading_then_confirmed_raw_workbook(electrical):
    client = electrical
    ok(client.post(TESTED, json=command(0, **step(1))))
    assert not fact(client).get('missing_records')
    _, sign = prepare(client)
    assert ok(client.post(BASE + '/confirm', json=sign))['saved'] == 2
    row = fact(client)
    assert row['verified_pass'] and row['linked'] and not row.get('missing_records')
