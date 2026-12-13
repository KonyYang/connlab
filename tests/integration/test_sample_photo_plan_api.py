"""Public Chapter 3 multipart endpoint, source safety, links and evidence remapping."""
from io import BytesIO
import json

from docx import Document

from tests.integration.test_report_sample_chapter import (
    BASE, lab, ok, png, prepare, read, review, upload, url,
)


def submit(client, state, groups, *, files=(), edits=()):
    chapter = read(client, state)
    request = dict(expected_revision=state['revision'], chapter_id=chapter['id'], edits=edits,
                   photo_plan=dict(groups=groups))
    return client.post(url(state) + '/chapters/samples', data={'request': json.dumps(request)},
                       files=[('files', (name, content, 'image/png')) for name, content in files])


def test_end_to_end_groups_move_with_sample_rows_and_keep_later_evidence(lab):
    client = lab['client']
    state = prepare(lab)
    state = ok(upload(lab, role='photo', name='receptacle.png', revision=state['revision'], content=png('yellow')))
    project_id = state['sources'][-1]['source_id']
    state = ok(upload(lab, role='photo', name='result.png', revision=state['revision'], content=png('green')))
    output = state['outputs'][-1]
    state = ok(client.post(BASE + '/photos/apply', json={
        'expected_revision': state['revision'], 'output_id': output['output_id'],
        'output_sha256': output['artifact']['sha256'],
        'assignments': [{'slot_id': 'photo-1', 'source_id': state['sources'][-1]['source_id']}]}))
    chapter = read(client, state)
    table = next(b for b in chapter['blocks'] if b['kind'] == 'table')
    links = [dict(row=1, part='PN1'), dict(row=2, part='PN2')]
    edits = [dict(id=table['id'], rows=[table['rows'][0], ['A', 'PN1'], ['B', 'PN2']],
                  sample_grid={**table['sample_grid'], 'row_ids': [*table['sample_grid']['row_ids'], 'new1']})]
    photos = [dict(file_index=0, sample_rows=links, caption='Assembly'),
              dict(source_id=project_id, caption='Receptacle')]
    groups = [dict(photos=photos, caption='Connectors')]
    state = ok(submit(client, state, groups, edits=edits, files=[('both.png', png('blue'))]))
    chapter = read(client, state)
    group = chapter['photo_plan']['groups'][0]
    assert group['photos'][0]['sample_rows'] == links
    assert [slot['coverage'] for slot in review(client, state)['slots']] == ['replaced']*3
    table = next(b for b in chapter['blocks'] if b['kind'] == 'table')
    edits = [dict(id=table['id'], rows=[table['rows'][0], *reversed(table['rows'][1:])],
                  sample_grid={**table['sample_grid'], 'row_ids': table['sample_grid']['row_ids'][::-1]})]
    state = ok(client.post(url(state) + '/chapters', json={
        'chapter_id': chapter['id'], 'expected_revision': state['revision'], 'edits': edits}))
    chapter = read(client, state)
    group = chapter['photo_plan']['groups'][0]
    assert group['photos'][0]['sample_rows'] == [dict(row=2, part='PN1'), dict(row=1, part='PN2')]
    assert not group['photos'][0]['links_changed']
    table = next(b for b in chapter['blocks'] if b.get('sample_grid'))
    grid = table['sample_grid']
    grid['columns'].append(dict(id='notes', label='Notes', role='custom'))
    rows = [row + [extra] for row, extra in zip(table['rows'], ['Notes', 'A', 'B'], strict=True)]
    state = ok(client.post(url(state) + '/chapters', json={
        'chapter_id': chapter['id'], 'expected_revision': state['revision'],
        'edits': [dict(id=table['id'], rows=rows, sample_grid=grid)]}))
    group = read(client, state)['photo_plan']['groups'][0]
    assert not group['photos'][0]['links_changed']
    group['photos'].reverse()
    state = ok(submit(client, state, [group]))
    chapter = read(client, state)
    assert chapter['photo_plan']['groups'][0]['photos'][1]['sample_rows'][0]['row'] == 2
    assert [slot['coverage'] for slot in review(client, state)['slots']] == ['replaced']*3
    bad = submit(client, state, [dict(photos=[dict(slot_id='photo-3')])])
    assert bad.status_code == 422
    assert ok(client.get(BASE)) == state
    state = ok(submit(client, state, []))
    output = state['outputs'][-1]
    doc = Document(BytesIO(client.get(output['download_url']).content))
    assert len(doc.inline_shapes) == 1
    assert doc.paragraphs[-1].text == 'Figure 1: After testing'
    assert [slot['coverage'] for slot in review(client, state)['slots']] == ['replaced']
