"""Verify Notes through the same plan, save and Word directory that the editor uses."""
from docx import Document
from tests.integration.test_incremental_report_save import (
    BASE, PREVIEW, SAVE, _pictures, action, group_edit, package, chapter, configured_profile, lab, ok, render, seven_photos,
    snapshot, submit, sync,
)


def notes(client, state, number, *texts, group=False):
    section = chapter(client, state, number)
    area = section['result_photos'][0] if group else section
    request = dict(chapter_id=section['id'], expected_revision=state['revision'],
                   notes=[dict(id=f'local-{i}', text=text) for i, text in enumerate(texts)])
    if group:
        request.update(group_id=area['group_id'], matrix_id='cmv-1')
    return dict(kind='notes', request=request)


def test_literal_multi_notes_survive_preview_save_clear_and_reopen(lab, seven_photos, render):
    state, path, _, _ = seven_photos
    client = lab['client']
    original = path.read_bytes()
    pictures = _pictures(Document(path))
    contents = ['*LLCR\n① Mating & Unmating', '# 电流 ≤ 10 μA', '1. LLCR', 'Group 2 Test Results']
    places = [(3, False), (6, True), (6, False), (7, False)]
    changes = [notes(client, state, n, text, group=g) for (n, g), text in zip(places, contents)]
    body = snapshot(lab, *changes)
    view = ok(client.post(PREVIEW, json=body))
    assert original == path.read_bytes()
    assert len(view['applied']) == 4, view['excluded']
    saved = ok(client.post(SAVE, json=submit(body, plan_id=view['plan_id'])))
    assert len(saved['plan']['applied']) == 4
    doc = Document(path)
    assert _pictures(doc) == pictures
    state = sync(client)
    for (n, g), text in zip(places, contents):
        section = chapter(client, state, n)
        area = section['result_photos'][0] if g else section
        assert [note['text'] for note in area['report_notes']] == [text]
        assert [p.text for p in doc.paragraphs].count(text) == 1
    for n in (3, 6, 7):
        candidates = ok(client.post(BASE + '/chapter-patterns/inspect', data={'chapter': n},
                                    files={'files': ('history.docx', path.read_bytes())}))
        assert {text for (number, _), text in zip(places, contents) if number == n} <= {c['text'] for c in candidates}
    other = notes(client, state, 6)
    ok(client.post(SAVE, json=submit(snapshot(lab, other))))
    texts = [p.text for p in Document(path).paragraphs]
    assert contents[2] not in texts and contents[1] in texts


def test_notes_in_same_plan_as_photos_and_stable_group_binding(lab, seven_photos, render):
    state, path, upload, content = seven_photos
    upload['files'][0]['content'] = content
    client = lab['client']
    group = notes(client, state, 6, 'Figure 1: Report reference', 'Group 2 Test Results', group=True)
    tail = notes(client, state, 6, 'Closing measurement note.')
    body = snapshot(lab, upload, group, tail, notes(client, state, 3, 'Samples\r\n① test'))
    preview = ok(client.post(PREVIEW, json=body))
    assert not preview['excluded']
    saved = ok(client.post(SAVE, json=submit(body, plan_id=preview['plan_id'])))
    assert not saved['plan']['excluded']
    assert package(path.read_bytes()) == package(render.docs[-1])
    doc = Document(path)
    lines = [p.text for p in doc.paragraphs]
    assert len(doc.inline_shapes) == 8
    assert lines.index('Figure 1: Report reference') < lines.index('Figure 8: Extra') < lines.index('Closing measurement note.')
    state = sync(client)
    assert chapter(client, state, 3)['report_notes'][0]['text'] == 'Samples\n① test'
    change = notes(client, state, 6, 'Wrong Matrix', group=True)
    change['request']['matrix_id'] = 'earlier'
    held = ok(client.post(SAVE, json=submit(snapshot(lab, change, notes(client, state, 7, 'Independent')))))
    assert held['plan']['status'] == 'partial'
    assert 'Independent' in Document(path)._element.xml and 'Wrong Matrix' not in Document(path)._element.xml


def test_new_sample_note_shifts_physical_locations_but_keeps_original_receipt_parts(lab, seven_photos):
    state, path, missing, _ = seven_photos
    client = lab['client']
    sections = []
    for n in (4, 5):
        section = chapter(client, state, n)
        block = next(b for b in section['blocks'] if b['kind'] == 'table')
        block['rows'][0][0] = 'Group 1#' if n == 4 else 'LLCR*'
        wording = '*LLCR' if n == 4 else 'See Figure 8.'
        sections.append(dict(chapter_id=section['id'], method_sources=[], edits=[dict(
            id=block['id'], rows=block['rows'], notes=[dict(id='local-a', text=wording, editable=True)])]))
    tables = action('tables', dict(expected_revision=state['revision'], chapters=sections))
    body = snapshot(lab, tables, missing, notes(client, state, 3, 'New sample note'))
    plan = ok(client.post(SAVE, json=submit(body)))['plan']
    assert any(i.get('part') == sections[0]['chapter_id'] for i in plan['applied']), plan['excluded']
    assert any(i.get('part') == sections[1]['chapter_id'] for i in plan['excluded'])
    doc = Document(path)
    assert {'New sample note', '*LLCR'} <= {p.text for p in doc.paragraphs}
    assert 'Group 1#' in {c.text for t in doc.tables for c in t._cells}
    assert 'See Figure 8.' not in doc._element.xml


def test_group_note_follows_moved_photo_unless_its_scope_is_stale(lab, seven_photos):
    state, path, _, _ = seven_photos
    client = lab['client']
    groups = chapter(client, state, 6)['result_photos'][0]['photo_plan']['groups']
    move = group_edit(client, state, list(reversed(groups)))
    text = 'See Figure 3 and Figure 3 of the product specification GS-12-2226.'
    note = notes(client, state, 6, text, group=True)
    prior = path.read_bytes()
    stale = dict(note, request=dict(note['request'], matrix_id='earlier'))
    held = ok(client.post(SAVE, json=submit(snapshot(lab, move, stale))))
    assert not held['plan']['applied'] and path.read_bytes() == prior
    saved = ok(client.post(SAVE, json=submit(snapshot(lab, move, note))))
    assert not saved['plan']['excluded']
    after = chapter(client, sync(client), 6)['result_photos'][0]
    assert after['report_notes'][0]['text'] == text.replace('Figure 3', 'Figure 6', 1)
