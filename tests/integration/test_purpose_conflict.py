"""A conflicting hint may delay release but cannot prevent explicit Purpose drafting."""
import json

from sqlalchemy import update

from backend.domain import FileAsset, FileAssetType
from backend.infrastructure.storage.models import ProjectBasicInformationRecordModel
from backend.infrastructure.storage.repositories.records import FileAssetRepository
from tests.integration.test_qualification_wording import (
    BASE, action, begin, chapters, empty, lab, ok, replace_body, sync,
)
from tests.integration.test_report_consistency import identity


def disputed_project(lab, specification='手动阀'):
    empty(lab)
    with lab['factory']() as session:
        facts = {**lab['basic'].values, 'applicable_specifications': specification,
                 'product_description': 'Coolpower HD3.5mm male connector For Group1-7&9',
                 'test_item': 'Coolpower HD3.5MM CTC qualification test'}
        session.execute(update(ProjectBasicInformationRecordModel).values(values_json=json.dumps(facts)))
        source = lab['root'] / 'GS-12-1941.txt'
        source.write_text('Isolated example. Application A, section 1: GS-12-1941 Rev. B.', encoding='utf-8')
        FileAssetRepository(session).create(FileAsset(
            'basis', 'P1', FileAssetType.ATTACHMENT, source, original_name=source.name,
            source_role='supporting_attachment'))
        session.commit()
    return begin(lab['client'])


def test_purpose_draft_conflict_rechecked_on_exact_word_before_delivery(lab):
    client = lab['client']
    state = disputed_project(lab)
    prepared = chapters(client, state)
    context = prepared[1]['wording']
    assert 'GS-12-1941' in context['reason'] and '手动阀' in context['reason']
    assert not context.get('suggestion') and not prepared[2]['wording'].get('suggestion')
    assert not any(t.get('draft') for t in prepared[2]['wording']['templates'])
    option = next(t for t in context['templates'] if t['id'] == 'seed-p01')
    assert not option.get('rendered') and context['basis_review']
    body = option['draft']
    assert 'Coolpower HD3.5mm' in body and '{{specification}}' in body
    assert '手动阀' not in body and 'GS-12-1941' not in body
    state = ok(replace_body(client, state, 1, body))
    ok(action(client, state, 'create'))
    state = sync(client)
    current = chapters(client, state)[1]
    assert current['wording']['origin'] == 'manual' and current['blocks'][0]['text'] == body

    def inspect():
        return ok(client.post(BASE + '/delivery/preview', json=identity(state)))['consistency']

    def record(check):
        return client.post(BASE + '/delivery/consistency-review', json={
            **identity(state), 'consistency_sha256': check['sha256'],
            'decisions': [dict(id=i['id'], reason='Verified GS-12-1941 Rev. B in application A §1.')
                          for i in check['items'] if not i['blocking']]})

    check = inspect()
    missing = next(i for i in check['items'] if i['id'] == 'unfilled-1')
    assert missing['chapter'] == 1 and missing['blocking'] and '{{specification}}' in missing['current']
    assert next(i for i in check['items'] if i['id'] == 'specification-basis')['blocking']
    review = ok(client.get(BASE + '/outputs/' + identity(state)['output_id'] + '/document-review',
                           params={'expected_revision': state['revision']}))
    assert any('{{specification}}' in item['message'] for item in ok(client.get(BASE + '/delivery'))['issues'])
    assert client.post(BASE + '/delivery/content-review', json={
        **{k:v for k,v in identity(state).items() if k != 'customer_output_id'},
        'review_sha256': review['review_sha256'], 'confirmed_by':'QA', 'notes':'Keep'}).status_code == 422
    filled = body.replace('{{specification}}', 'GS-12-1941 Rev. B')
    state = ok(replace_body(client, state, 1, filled))
    check = inspect()
    assert not any(i['id'] == 'unfilled-1' for i in check['items'])
    basis = next(i for i in check['items'] if i['id'] == 'specification-basis')
    assert basis['current'] == filled and '手动阀' in basis['proposed'] and not basis['reason']
    assert not any(i['id'] == 'purpose' for i in check['items'])
    state = ok(record(check))
    assert next(i for i in inspect()['items'] if i['id'] == 'specification-basis')['reason']
    state = ok(replace_body(client, state, 1, filled + ' Scope changed.'))
    assert not next(i for i in inspect()['items'] if i['id'] == 'specification-basis')['reason']
    assert chapters(client, state)[1]['wording']['values']['specification'] == '手动阀'


def test_conflicting_source_matrix_still_allows_drafting_but_not_an_equivalence_waiver(lab):
    from backend.infrastructure.storage.models_matrix_source import SourceMatrixImportRecordModel

    with lab['factory']() as session:
        session.execute(update(SourceMatrixImportRecordModel).values(
            source_spec_number='GS-12-1941', source_spec_revision='D'))
        session.commit()
    state = disputed_project(lab, specification='GS-12-1941_RevB')
    client = lab['client']
    context = chapters(client, state)[1]['wording']
    assert 'GS-12-1941 Rev. D' in context['reason'] and not context.get('suggestion')
    option = next(t for t in context['templates'] if t['id'] == 'seed-p01')
    state = ok(replace_body(client, state, 1, option['draft'].replace('{{specification}}', 'GS-12-1941')))
    state = ok(action(client, state, 'create'))
    check = ok(client.post(BASE + '/delivery/preview', json=identity(state)))['consistency']
    item = next(i for i in check['items'] if i['id'] == 'specification-basis')
    assert item['blocking'] and 'GS-12-1941 Rev. D' in item['proposed']
    denied = client.post(BASE + '/delivery/consistency-review', json={
        **identity(state), 'consistency_sha256': check['sha256'],
        'decisions': [dict(id=item['id'], reason='Equivalent wording')]})
    assert denied.status_code == 422
