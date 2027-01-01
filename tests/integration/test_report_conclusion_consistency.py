"""Compare actual retained Chapter 2 against the exact adopted Chapter 6 results."""
import pytest
from docx import Document

from tests.fixtures.worksheet_execution import seed_checked
from tests.integration.test_live_report import BASE, lab, sync, ok
from tests.integration.test_live_report_delivery import customer_request
from tests.integration.test_measurement_api import (
    BASE as IMPORT, electrical, upload, book, choice, command as measurement_command,
)
from tests.integration.test_worksheet_adoption import original, adopt, command, review
from tests.integration.test_worksheet_drafts import configured_profile, confirm, CONFIRM


SUCCESS = 'The samples successfully completed all test items and met the specified requirements.'


def with_conclusion(lab, text=SUCCESS):
    path = original(lab)
    doc = Document(path)
    target = next(p for p in doc.paragraphs if p.text.startswith('6. TEST'))
    target.insert_paragraph_before('2. CONCLUSIONS')
    target.insert_paragraph_before(text)
    doc.save(path)
    return sync(lab['client'])


def chapter(client):
    state = sync(client)
    url = BASE + '/outputs/' + state['outputs'][-1]['output_id'] + '/chapters'
    chapters = ok(client.get(url, params={'expected_revision': state['revision']}))['chapters']
    return next(item for item in chapters if item['number'] == 2)


def test_early_success_is_retained_but_never_credited_until_adoption(lab):
    client = lab['client']
    seed_checked(lab, confirm(result='No damage'))
    with_conclusion(lab)
    pending = chapter(client)
    assert pending['blocks'][0]['text'] == SUCCESS
    assert pending['conclusion_conflict'] and not pending['wording'].get('suggestion')
    first = pending['result_issues'][0]
    assert (first['group_id'], first['row_id'], first['step_token']) == ('cmg-cmv-1-1', 'cmr-cmv-1-1', '1')
    assert first['code'] == 'not_written'
    assert ok(adopt(client, command(client)))['written'] == 1
    after = chapter(client)
    assert after['result_issues'] and all(i['row_id'] != first['row_id'] for i in after['result_issues'])
    assert after['conclusion_conflict'] and not after['wording'].get('suggestion')


def test_an_early_success_cannot_bypass_document_delivery_or_customer_checks(lab):
    client = lab['client']
    state = with_conclusion(lab)
    conflict = 'conclusion_conflict'
    assert conflict in {i['code'] for i in review(lab)['findings']}
    assert conflict in {i['code'] for i in ok(client.get(BASE + '/delivery'))['issues']}
    response = client.post(BASE + '/customer/generate', json=customer_request(state))
    assert response.status_code == 409 and 'Chapter 2' in response.text, response.text



@pytest.mark.parametrize("statement", [
    "All tests were successful.",
    "The Thermal Shock test was successful.",
    "All requirements were fulfilled.",
])
def test_word_success_requires_the_same_evidence_at_all_release_checks(lab, statement):
    client = lab['client']
    with_conclusion(lab, statement)
    view = chapter(client)
    findings = review(lab)['findings']
    issues = ok(client.get(BASE + '/delivery'))['issues']
    response = client.post(BASE + '/customer/generate', json=customer_request(sync(client)))
    assert view['blocks'][0]['text'] == statement
    observed = dict(chapter=bool(view['conclusion_conflict']),
                    document=any(f['code'] == 'conclusion_conflict' for f in findings),
                    delivery=any(i['code'] == 'conclusion_conflict' for i in issues),
                    customer=response.status_code == 409 and 'Chapter 2' in response.text)
    assert all(observed.values()), observed


def test_unwritten_professional_results_do_not_credit_old_word(electrical, lab):
    client = electrical
    first = upload(client, ('IR-DWV.xlsx', book()))
    rows = [choice(r, verify_scope=True, observation='no_breakdown' if r['metric']=='dwv' else r['observation'])
            for r in first['rows']]
    proposed = ok(client.post(IMPORT+'/preview', json=measurement_command(first, rows)))
    write = measurement_command(proposed, rows, [r['id'] for r in rows])
    assert ok(client.post(IMPORT+'/confirm', json=write))['saved'] == 2
    blank = ok(client.get(BASE + '/coverage'))['rows']
    assert [r['measurement_issue'] for r in blank] == ['measurement_not_written'] * 2
    # The old file has a different Step 1 test and no valid Group 2 table.
    with_conclusion(lab)
    view = chapter(client)
    assert view['conclusion_conflict'] and not view['wording'].get('suggestion')
    assert [r['code'] for r in view['result_issues']] == ['measurement_review'] * 2
