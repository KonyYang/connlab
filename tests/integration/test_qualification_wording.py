"""First publication must use the adopted results of the prepared copy, never a preview."""
from io import BytesIO
import json

from docx import Document
from sqlalchemy import update

from backend.infrastructure.storage.models import ProjectBasicInformationRecordModel
from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixGroupModel, ConfirmedMatrixRowModel
from tests.integration.test_report_first_entry import lab, action, begin, empty, ok, BASE, sync
from tests.integration.test_report_authoring_api import upload
from tests.integration.test_report_preparation_coverage import confirm_cr, apply_selected_results


def chapter_url(state):
    return BASE + '/outputs/' + state['outputs'][-1]['output_id'] + '/chapters'


def chapters(client, state):
    result = ok(client.get(chapter_url(state), params={'expected_revision': state['revision']}))
    return {c['number']: c for c in result['chapters']}


def setup_resistance_steps(session):
    # Both groups receive measured CR rows. The shared fixture normally uses a
    # Visual step and an LLCR step, which CR readings cannot substantiate.
    session.execute(update(ConfirmedMatrixGroupModel).values(sample_quantity_expression='1'))
    session.execute(update(ConfirmedMatrixRowModel).values(
        test_item='Contact resistance', condition='100 A', requirement='≤ 0.60 mΩ'))


def qualification(lab, *, adopt=True, outcome='pass', resistance_steps=True, voltage=50):
    empty(lab)
    with lab['factory']() as session:
        if resistance_steps:
            setup_resistance_steps(session)
        facts = {**lab['basic'].values, 'applicable_specifications': 'GS-12-4567 (Rev. B)'}
        session.execute(update(ProjectBasicInformationRecordModel).values(values_json=json.dumps(facts)))
        session.commit()
    client = lab['client']
    state = begin(client)
    for i, _ in enumerate(state['context']['steps']):
        state = ok(upload(lab, role='cr', name=f'CR{i}.csv', revision=state['revision'],
                          content=f'SN,V,I\nSN1,{(85 if outcome=="fail" else voltage)+i},100\n'.encode()))
        state = confirm_cr(lab, state, step_index=i, outcome=outcome)
    if adopt:
        state = apply_selected_results(lab, state, [r['result_id'] for r in state['results']])
    return state


def test_disputed_pass_cannot_override_an_explicit_matrix_limit(lab):
    state = qualification(lab, voltage=90)
    chapter = chapters(lab['client'], state)[2]
    assert chapter['wording']['origin'] == 'placeholder'
    assert '0.60 mΩ' in chapter['wording']['reason']
    assert 'suggestion' not in chapter['wording']


def test_preparation_to_first_word_and_reopen(lab):
    client = lab['client']
    state = qualification(lab, adopt=False)
    before = chapters(client, state)
    assert before[1]['wording']['origin'] == 'system', before[1]['blocks']
    assert 'GS-12-4567 (Rev. B)' in before[1]['blocks'][0]['text']
    assert before[2]['wording']['origin'] == 'placeholder', before[2]['blocks']
    assert not before[2]['wording'].get('suggestion')
    state = apply_selected_results(lab, state, [r['result_id'] for r in state['results']])
    assert state['live']['status'] == 'preparing'
    prepared = chapters(client, state)
    assert prepared[2]['wording']['origin'] == 'system', (prepared[2]['blocks'], prepared[2]['wording'].get('reason'))
    assert prepared[2]['review']['status'] == 'unreviewed'
    assert prepared[2]['wording']['previous'] == ''
    assert not ok(client.get(BASE + '/coverage'))['complete']
    published = ok(action(client, state, 'create'))
    reopened = sync(client)
    assert reopened['live']['status'] == 'current'
    doc = Document(BytesIO(client.get(published['outputs'][-1]['download_url']).content))
    content = [p.text for p in doc.paragraphs]
    for number in (1, 2):
        body = prepared[number]['wording']['suggestion']
        assert 'Latest Connector' in body and 'GS-12-4567 (Rev. B)' in body
        assert body in content and body == chapters(client,reopened)[number]['blocks'][0]['text']
    assert 'successfully completed all test items' in prepared[2]['wording']['suggestion']
    assert ok(client.get(BASE + '/coverage'))['complete']


def replace_body(client, state, number, body, **extra):
    chapter = chapters(client, state)[number]
    return client.post(chapter_url(state), json=dict(
        expected_revision=state['revision'], chapter_id=chapter['id'],
        edits=[dict(id=chapter['blocks'][0]['id'], text=body, paragraphs=body.split('\n'))], **extra))


def test_auto_qualification_keeps_manual_draft_and_deliberate_clear(lab):
    client = lab['client']
    state = qualification(lab, adopt=False)
    state = ok(replace_body(client, state, 1, 'Laboratory note.\nFollow up required.'))
    state = ok(replace_body(client, state, 2, ''))
    state = apply_selected_results(lab, state, [r['result_id'] for r in state['results']])
    reopened = ok(action(client, state, 'create'))
    result = chapters(client, reopened)
    assert result[1]['wording']['origin'] == 'manual'
    assert result[2]['wording']['origin'] == 'cleared'
    assert result[2]['wording']['suggestion']
    assert not any(b['text'] for b in result[2]['blocks'])
    assert [b['text'] for b in result[1]['blocks']] == ['Laboratory note.', 'Follow up required.']


def test_manual_conclusion_before_adoption_remains_unconfirmed_across_purpose_and_result_changes(lab):
    client = lab['client']
    state = qualification(lab, adopt=False, outcome='fail')
    context = chapters(client, state)[2]['wording']
    assert not context.get('suggestion')
    first, complete, short, samples = context['templates'][:4]
    assert 'Latest Connector' in first['draft'] and 'GS-12-4567 (Rev. B)' in first['draft']
    assert 'all test items' in complete['draft'] and 'all test items' not in first['draft']
    assert 'GS-' not in short['draft']
    assert 'The samples successfully completed' in samples['draft'] and not samples.get('rendered')
    state = ok(replace_body(client, state, 2, samples['draft']))
    state = ok(replace_body(client, state, 1, 'An independently written purpose.'))
    state = apply_selected_results(lab, state, [r['result_id'] for r in state['results']])
    current = chapters(client, state)[2]
    assert current['wording']['origin'] == 'manual'
    assert current['review']['status'] == 'unreviewed'
    assert current['blocks'][0]['text'] == samples['draft']
    assert 'did not meet' in current['wording']['suggestion']
    scope = current['wording']['scope']
    result = replace_body(client, state, 2, samples['draft'], review=dict(scope=scope, source_ids=[], note=''))
    assert result.status_code == 422 and 'failed' in result.text.lower()


def test_first_generation_uses_preferred_reusable_version_and_counts_after_create(lab):
    from tests.integration.test_report_wording_library import URL
    client = lab['client']
    wording = 'This qualification report concerns {{product}} under {{specification}}.'
    pattern = dict(chapter=1, name='Lab qualification', scenario='qualification', text=wording, preferred=True)
    item = ok(client.post(URL, json=pattern))
    state = qualification(lab)
    def count():
        return next(entry['uses'] for entry in ok(client.get(URL, params={'chapter':1})) if entry['id']==item['id'])
    assert count() == 0
    result = chapters(client, state)[1]
    assert result['blocks'][0]['text'] == 'This qualification report concerns Latest Connector under GS-12-4567 (Rev. B).'
    assert result['wording']['previous'] == ''
    published = ok(action(client, state, 'create'))
    assert count() == 1
    ok(replace_body(client, published, 1, 'Edited after publication.'))
    assert count() == 1


def test_misassigned_results_cannot_supply_a_pass_even_after_assembly(lab):
    client = lab['client']
    state = qualification(lab, resistance_steps=False)
    chapter = chapters(client,state)[2]
    assert chapter['wording']['origin'] == 'placeholder'
    assert 'does not match' in chapter['wording']['reason']
    assert not chapter['wording'].get('suggestion')
    denied = replace_body(client, state, 2, 'All selected measurements met the requirements.',
                          review=dict(scope=chapter['wording']['scope'],
                                      source_ids=[state['results'][0]['source_id']], note='Reviewed'))
    assert denied.status_code == 422 and 'does not match' in denied.text


def test_no_temperature_claim_can_be_reviewed_against_resistance_steps(lab):
    client = lab['client']
    state = qualification(lab)
    scope = chapters(client, state)[2]['wording']['scope']
    for sentence in ('The maximum temperature rise was 99.99 °C at 480.0 A, with an ambient temperature of 60.00 °C.',
                     'The maximum T-Rise was 99.99 °C at 480.0 A, with an ambient temperature of 60.00 °C.',
                     'The maximum rise was 23 K.', 'The airflow was below 2 m/s.'):
        denied = replace_body(client, state, 2, sentence, review=dict(scope=scope, source_ids=[], note=''))
        assert denied.status_code == 422 and 'temperature' in denied.text
    saved = ok(replace_body(client, state, 2, 'Contact resistance was evaluated at 25 °C.',
                            review=dict(scope=scope, source_ids=[], note='')))
    assert chapters(client, saved)[2]['review']['status'] == 'current'


def test_failed_step_is_visible_and_cannot_be_attested_as_pass(lab):
    client = lab['client']
    state = qualification(lab, outcome='fail')
    chapter = chapters(client,state)[2]
    assert 'did not meet' in chapter['blocks'][0]['text']
    scope = chapter['wording']['scope']
    for text in ('All tests passed.', 'No failed steps were found.', 'None of the test items failed.',
                 'The following steps met the requirements: Group G1 / Step 1. '
                 'The following steps did not meet the requirements: Group G2 / Step 2.'):
        denied = replace_body(client,state,2,text,review=dict(scope=scope, source_ids=[], note='Checked'))
        assert denied.status_code == 422, denied.text
    assert chapters(client,state)[2]['review']['status'] == 'unreviewed'
    current = ok(client.post(chapter_url(state), json=dict(
        expected_revision=state['revision'], chapter_id=chapter['id'],
        review=dict(scope=scope, source_ids=[], note='Checked'))))
    assert chapters(client,current)[2]['review']['status'] == 'current'
    assert chapters(client,current)[2]['wording']['origin'] == 'confirmed'
    formatted = ok(replace_body(client, current, 2, chapter['blocks'][0]['text'].replace('steps ', 'steps  ')))
    assert chapters(client,formatted)[2]['review']['status'] == 'current'


def test_explicit_empty_project_draft_survives_initialization_and_creation(lab):
    client = lab['client']
    path = '/api/projects/P1/report-workspace/purpose'
    saved = ok(client.put(path,json={'expected_revision':0, 'text':''}))
    assert saved['revision'] > 0 and saved['origin'] == 'cleared'
    state = qualification(lab)
    before = chapters(client,state)[1]
    assert before['wording']['origin'] == 'cleared'
    assert not any(block['text'] for block in before['blocks'])
    published = ok(action(client,state,'create'))
    assert not any(block['text'] for block in chapters(client,published)[1]['blocks'])


def test_project_refresh_updates_only_original_system_sentence_with_undo(lab):
    from tests.integration.test_report_project_information import INFO, preview
    client = lab['client']
    state = qualification(lab)
    first = chapters(client,state)[1]['blocks'][0]['text']

    def update_basis(state, spec):
        with lab['factory']() as session:
            facts = {**lab['basic'].values, 'applicable_specifications':spec}
            session.execute(update(ProjectBasicInformationRecordModel).values(values_json=json.dumps(facts)))
            session.commit()
        plan = preview(client, mode='update', expected_revision=state['revision'],
                       output_id=state['outputs'][-1]['output_id'])
        return ok(client.post(INFO+'/apply',json=plan))

    updated = update_basis(state, 'GS-12-4567 (Rev. C)')
    current = chapters(client,updated)[1]
    assert current['wording']['previous'] == first
    assert current['blocks'][0]['text'] == first.replace('Rev. B','Rev. C')
    # Re-typing the exact system wording is still a manual adoption, not a new machine draft.
    manual = ok(replace_body(client,updated,1,current['blocks'][0]['text']))
    protected = update_basis(manual,'GS-12-4567 (Rev. D)')
    assert chapters(client,protected)[1]['blocks'][0]['text'] == current['blocks'][0]['text']
    assert chapters(client,protected)[1]['wording']['origin'] == 'manual'


def test_interim_matches_scope_and_follows_current_reviewed_cutoff(lab):
    client = lab['client']
    state = qualification(lab)
    outcome = chapters(client,state)[2]
    scope = outcome['wording']['scope'][:1]
    details = dict(kind='interim',cutoff_date='2026-10-31')
    request = dict(expected_revision=state['revision'],scope=scope,details=details)
    url = chapter_url(state)+'/conclusion-preview'
    preview = ok(client.post(url,json=request))
    assert preview['text'].startswith('As of 2026-10-31') and 'all test items' not in preview['text']
    review = dict(scope=scope,source_ids=[],note='Compared with Section 6',details=details)
    updated = ok(replace_body(client,state,2,preview['text'],review=review))
    reopened = chapters(client,updated)
    assert reopened[2]['review']['status']=='current'
    assert reopened[1]['wording']['scenario']=='interim'
    assert '2026-10-31' in reopened[1]['wording']['suggestion']


def test_unconfirmed_wording_keeps_its_own_scope_without_approving_it(lab):
    client = lab['client']
    state = qualification(lab)
    scope = chapters(client, state)[2]['wording']['scope'][:1]
    draft_scope = dict(scope=scope, details=dict(kind='interim', cutoff_date='2026-06-12'))
    interim = ok(client.post(chapter_url(state)+'/conclusion-preview',
                             json=dict(expected_revision=state['revision'], **draft_scope)))
    saved = ok(replace_body(client,state,2,interim['text'],draft_scope=draft_scope))
    result = chapters(client,saved)[2]
    assert result['review']['status']=='unreviewed'
    assert result['wording']['scope']==scope
    assert result['wording']['details']==draft_scope['details']
    assert result['wording']['suggestion']==interim['text']
    published = ok(action(client,saved,'create'))
    assert chapters(client,published)[2]['wording']['scope']==scope
    with lab['factory']() as session:
        session.execute(update(ProjectBasicInformationRecordModel).values(
            values_json=json.dumps({**lab['basic'].values,'product_description':'Changed connector'})))
        session.commit()
    stale = chapters(client,published)[2]
    assert stale['blocks'][0]['text']==interim['text']
    assert stale['wording']['origin']=='manual'
    assert stale['wording']['reason'] and not stale['wording'].get('suggestion')
    assert stale['review']['status']=='unreviewed'


def test_replaced_measurement_blocks_stale_system_claim_on_first_publication(lab):
    client = lab['client']
    state = qualification(lab)
    source = ok(upload(lab, role='cr', name='CR0.csv', revision=state['revision'],
                       content=b'SN,V,I\nSN1,90,100\n'))
    assert not chapters(client,source)[2]['wording'].get('suggestion')
    denied = action(client,source,'create')
    assert denied.status_code == 409 and 'Conclusions' in denied.text
    assert sync(client)['live']['status'] == 'preparing'
    # A deliberate correction can then be published as a draft without an old Pass.
    corrected = ok(replace_body(client,source,2,'Measurements require review.'))
    published = ok(action(client,corrected,'create'))
    assert chapters(client,published)[2]['blocks'][0]['text']=='Measurements require review.'
