"""Exercise a single retained Word revision for sample text, tables and photos."""
from io import BytesIO
import json

from docx import Document
from PIL import Image

from tests.integration.test_report_authoring_api import BASE, docx_bytes, lab, upload


def png(color):
    data = BytesIO()
    Image.new('RGB', (80, 40), color).save(data, 'PNG')
    return data.getvalue()


def ok(response):
    assert response.is_success, response.text
    return response.json()


def prepare(lab):
    doc = Document(BytesIO(docx_bytes()))
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_paragraph('Samples received on 01/May/2026.')
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = 'Description'
    table.cell(0, 1).text = 'Part #'
    doc.add_paragraph('Sample photo 1 · [To be confirmed]')
    doc.add_paragraph('Figure 1: Samples')
    doc.add_paragraph('6. TEST RESULTS')
    doc.add_picture(BytesIO(png('red')))
    doc.add_paragraph('Figure 2: After testing')
    data = BytesIO()
    doc.save(data)
    state = ok(upload(lab, content=data.getvalue()))
    return ok(lab['client'].post(BASE + '/base', json={
        'source_id': state['sources'][0]['source_id'], 'expected_revision': state['revision']}))


def url(state):
    return BASE + '/outputs/' + state['outputs'][-1]['output_id']


def read(client, state):
    directory = ok(client.get(url(state) + '/chapters', params={'expected_revision': state['revision']}))
    return next(ch for ch in directory['chapters'] if ch['number'] == 3)


def save(client, state, chapter, photos, files=(), edits=()):
    request = dict(expected_revision=state['revision'], chapter_id=chapter['id'], edits=edits, photos=photos)
    return client.post(url(state) + '/chapters/samples', data={'request': json.dumps(request)},
                       files=[('files', (name, content, 'image/png')) for name, content in files])


def review(client, state):
    return ok(client.get(url(state) + '/document-review', params={'expected_revision': state['revision']}))


def test_pending_sample_preview_renders_the_edited_copy_without_committing(lab, monkeypatch):
    from backend.infrastructure.office.report_authoring.visual_preview import WordReportPreview
    state = prepare(lab)
    client = lab['client']
    chapter = read(client, state)
    before = client.get(state['outputs'][-1]['download_url']).content
    note = 'Samples received on May 04, 2026 and May 06, 2026.'
    seen = []

    def render(self, content, *, review):
        seen.append(Document(BytesIO(content)))
        return {'content': b'%PDF-test', 'pages': [
            {'page': 1, 'text': 'Sample description .... 4'}, {'page': 4, 'text': '3. SAMPLE DESCRIPTION\n' + note}]}

    monkeypatch.setattr(WordReportPreview, 'render', render)
    request = dict(expected_revision=state['revision'], chapter_id=chapter['id'],
                   edits=[dict(id=chapter['blocks'][0]['id'], text=note)],
                   photos=[dict(target_id=next(t['id'] for t in chapter['sample_photos']
                                               if t['kind']=='placeholder'), file_index=0)])
    response = client.post(url(state)+'/chapters/sample-preview', data={'request':json.dumps(request)},
                           files=[('files',('x.png',png('green'),'image/png'))])
    assert response.status_code == 200, response.text
    assert 'Samples-page-4.pdf' in response.headers['content-disposition']
    assert response.content == b'%PDF-test'
    assert note in [p.text for p in seen[0].paragraphs] and len(seen[0].inline_shapes) == 2
    assert client.get(state['outputs'][-1]['download_url']).content == before
    now = ok(client.get(BASE))
    assert now['revision'] == state['revision'] and now['sources'] == state['sources']


def test_samples_save_once_and_keep_later_photo_evidence_when_slot_numbers_move(lab):
    client = lab['client']
    state = prepare(lab)
    state = ok(upload(lab, role='photo', name='after.png', revision=state['revision'], content=png('green')))
    source = state['sources'][-1]
    output = state['outputs'][-1]
    state = ok(client.post(BASE + '/photos/apply', json={
        'expected_revision': state['revision'], 'output_id': output['output_id'],
        'output_sha256': output['artifact']['sha256'],
        'assignments': [{'slot_id': 'photo-1', 'source_id': source['source_id']}]}))
    inspected = review(client, state)
    later = next(r for r in inspected['regions'] if r['text'] == 'Figure 2: After testing')
    state = ok(client.post(BASE + '/document-review/regions', json={
        'expected_revision': state['revision'], 'output_id': state['outputs'][-1]['output_id'],
        'output_sha256': state['outputs'][-1]['artifact']['sha256'],
        'review_sha256': inspected['review_sha256'], 'confirmed_by': 'Tester',
        'decisions': [dict(region_id=later['region_id'], region_sha256=later['sha256'],
                           source_id=source['source_id'], locator='After test', reason='Verified caption')]}))
    original_url = state['outputs'][-1]['download_url']
    original = client.get(original_url).content
    chapter = read(client, state)
    targets = {item['kind']: item['id'] for item in chapter['sample_photos']}
    assert set(targets) == {'placeholder', 'insert'}
    table = next(b for b in chapter['blocks'] if b['kind'] == 'table')
    receipt = next(b for b in chapter['blocks'] if 'received' in b.get('text', ''))
    edits = [dict(id=receipt['id'], text='Samples received on 02/May/2026.'),
             dict(id=table['id'], rows=[table['rows'][0], ['Plug', 'PN-22']])]
    photos = [dict(target_id=targets['placeholder'], file_index=0, caption='Plug before testing',
                   sample_rows=[{'row': 1, 'part': 'PN-22'}]),
              dict(target_id=targets['insert'], source_id=source['source_id'])]
    files = [('plug.png', png('blue'))]
    updated = ok(save(client, state, chapter, photos, files, edits))
    assert updated['revision'] == state['revision'] + 1
    assert len(updated['outputs']) == len(state['outputs']) + 1
    assert client.get(original_url).content == original
    assert client.get(updated['sources'][-1]['download_url']).content == files[0][1]
    assert save(client, state, chapter, photos, files, edits).status_code == 409
    doc = Document(BytesIO(client.get(updated['outputs'][-1]['download_url']).content))
    assert '02/May/2026' in doc._element.xml and 'PN-22' in doc._element.xml
    assert 'Plug before testing' in doc._element.xml and '[To be confirmed]' not in doc._element.xml
    inspected = review(client, updated)
    moved = next(r for r in inspected['regions'] if r['text'] == later['text'])
    assert moved['region_id'] != later['region_id']
    assert moved['decision']['source_id'] == source['source_id']
    slots = inspected['slots']
    assert [s['coverage'] for s in slots] == ['replaced'] * 3
    assert slots[-1]['media_sha256'] == source['sha256']
    current = read(client, updated)
    assert len([b for b in current['blocks'] if b['kind'] == 'table']) == 1
    existing = [p for p in current['sample_photos'] if p['kind'] == 'existing']
    assert [p['slot_id'] for p in existing] == ['photo-1', 'photo-2']
    assert existing[0]['sample_rows'] == [{'row': 1, 'part': 'PN-22'}]
    stale = save(client, updated, current,
                 [dict(target_id=existing[0]['id'], file_index=0, sample_rows=[dict(row=1, part='PN-Old')])],
                 [('different.png', png('yellow'))])
    assert stale.status_code == 409 and 'sample' in stale.text.lower()
    conflict = save(client, updated, current, [dict(target_id=existing[0]['id'], file_index=0)],
                    [('after.png', png('yellow'))])
    assert conflict.status_code == 422 and 'rename' in conflict.text.lower()
    assert ok(client.get(BASE)) == updated
    def confirm(state, inspection, region, source_id):
        return ok(client.post(BASE + '/document-review/regions', json={
            'expected_revision': state['revision'], 'output_id': state['outputs'][-1]['output_id'],
            'output_sha256': state['outputs'][-1]['artifact']['sha256'],
            'review_sha256': inspection['review_sha256'], 'confirmed_by': 'Tester',
            'decisions': [dict(region_id=region['region_id'], region_sha256=region['sha256'],
                               source_id=source_id, locator='Sample', reason='Checked against photo')]}))

    figure = next(r for r in inspected['regions'] if r['text'] == 'Figure 1: Samples')
    updated = confirm(updated, inspected, figure, updated['sources'][-1]['source_id'])
    replaced = ok(save(client, updated, current, [dict(target_id=existing[0]['id'], file_index=0)],
                       [('plug.png', png('yellow'))]))
    assert [s['coverage'] for s in review(client, replaced)['slots']] == ['replaced'] * 3
    inspected = review(client, replaced)
    group = next(g for g in inspected['region_groups'] if figure['region_id'] in g['region_ids'])
    replacement_id = replaced['sources'][-1]['source_id']
    replaced = confirm(replaced, inspected, group, replacement_id)
    checked = next(r for r in review(client, replaced)['regions'] if r['region_id'] == figure['region_id'])
    assert checked['decision']['source_id'] == replacement_id
    delivery = ok(client.post(BASE + '/delivery/preview', json={
        'expected_revision': replaced['revision'], 'output_id': replaced['outputs'][-1]['output_id'],
        'output_sha256': replaced['outputs'][-1]['artifact']['sha256'], 'customer_output_id': None}))
    assert 'source_unavailable' not in {i['code'] for i in delivery['issues']}


def test_failed_batch_does_not_commit_a_photo_source_or_any_word_changes(lab):
    client = lab['client']
    state = prepare(lab)
    chapter = read(client, state)
    target = next(p['id'] for p in chapter['sample_photos'] if p['kind'] == 'insert')
    photos = [dict(target_id=target, file_index=i) for i in range(2)]
    response = save(client, state, chapter, photos, [('one.png', png('green')), ('bad.png', b'bad')])
    assert response.status_code == 422, response.text
    assert save(client, state, chapter, [dict(target_id='photo-1', file_index=0)],
                [('one.png', png('blue'))]).status_code == 422
    assert save(client, state, chapter, [dict(target_id=target, source_id=state['sources'][0]['source_id'])]).status_code == 422
    assert save(client, state, chapter, [dict(target_id=target, file_index=1)]).status_code == 422
    assert ok(client.get(BASE)) == state
