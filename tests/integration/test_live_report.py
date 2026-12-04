"""The registered project Word is the editable authority. All directories are isolated."""
from shutil import copyfile

from docx import Document

from tests.integration.test_internal_report_generation_api import lab, official_report
from tests.integration.test_report_project_information import BASE, INFO, preview, _build_template
from tests.integration.test_report_authoring_api import docx_bytes

LIVE = BASE + '/live'


def ok(response):
    assert response.is_success, response.text
    return response.json()


def sync(client):
    return ok(client.post(LIVE + '/sync', json={}))


def empty(lab):
    path, local = official_report(lab)
    path.unlink()
    template = Document(_build_template(lab['template']))
    template.sections[0].footer.paragraphs[0].text = 'E-3707'
    template.save(lab['template'])
    return path.parent, local


def create(client):
    state = sync(client)
    assert state['live']['status'] == 'new'
    plan = preview(client, mode='standard', expected_revision=state['revision'])
    return ok(client.post(INFO + '/apply', json=plan))


def edit(client, state, text, *, send=True):
    url = BASE + '/outputs/' + state['outputs'][-1]['output_id'] + '/chapters'
    revision = state['revision']
    chapters = ok(client.get(url, params={'expected_revision': revision}))['chapters']
    purpose = next(c for c in chapters if c['number'] == 1)
    body = dict(expected_revision=revision, chapter_id=purpose['id'],
                edits=[dict(id=purpose['blocks'][0]['id'], text=text)])
    return client.post(url, json=body) if send else (url, body)


def test_project_word_round_trip_conflict_and_restore(lab):
    client = lab['client']
    assert sync(client)['live']['status'] == 'folder'
    folder, local = empty(lab)
    state = create(client)
    path = folder / 'DL-2026-05-001 Latest Connector Qualification Testing Report_Rev_A.docx'
    assert state['live']['file_name'] == path.name
    original = path.read_bytes()
    first = state['outputs'][-1]['output_id']
    state = ok(edit(client, state, 'First edit'))
    assert 'First edit' in Document(path)._element.xml
    url, body = edit(client, state, 'Stale edit', send=False)
    doc = Document(path)
    doc.add_paragraph('Human appendix')
    doc.save(path)
    external = path.read_bytes()
    assert ok(client.get(LIVE + '/status'))['status'] == 'changed'
    assert client.post(url, json=body).status_code == 409
    assert path.read_bytes() == external
    state = sync(client)
    assert sync(client)['revision'] == state['revision']
    assert client.get(state['outputs'][-1]['download_url']).content == external
    state = ok(edit(client, state, 'Second edit'))
    assert 'Human appendix' in Document(path)._element.xml
    state = ok(client.post(LIVE + '/backup', json=dict(expected_revision=state['revision'])))
    assert len(state['live']['versions']) >= 4
    state = ok(client.post(LIVE + '/restore', json=dict(expected_revision=state['revision'], output_id=first)))
    assert path.read_bytes() == original
    assert list(folder.iterdir()) == [path]
    assert (local/'History'/'Report').is_dir()
    assert state['outputs'][-1]['output_id'] != first


def test_auto_attach_does_not_follow_save_as_or_recreate_missing_file(lab, monkeypatch):
    path, _ = official_report(lab)
    path.write_bytes(docx_bytes())
    client = lab['client']
    original = path.read_bytes()
    state = sync(client)
    assert state['live']['status'] == 'current'
    assert path.read_bytes() == original
    from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles
    opened = []
    monkeypatch.setattr(LiveReportFiles, 'open_editable', lambda self, target: opened.append(target))
    assert client.post(BASE + '/outputs/' + state['outputs'][-1]['output_id'] + '/open').is_success
    assert opened == [path]
    other = path.with_name('Save As.docx')
    copyfile(path, other)
    assert sync(client)['live']['file_name'] == path.name
    path.unlink()
    assert sync(client)['live']['status'] == 'blocked'
    assert not path.exists() and other.read_bytes() == original
    other.rename(path)
    assert sync(client)['live']['status'] == 'current'


def test_ambiguous_existing_and_legacy_are_not_silently_replaced(lab):
    path, _ = official_report(lab)
    path.write_bytes(docx_bytes())
    other = path.with_name('Second report.docx')
    copyfile(path, other)
    client = lab['client']
    state = sync(client)
    assert state['live']['status'] == 'choose' and not state['outputs']
    row = next(i for i in ok(client.get(BASE+'/report-candidates?scope=project'))['items']
               if i['file_name'] == other.name)
    source = ok(client.post(BASE+'/report-candidates/retain', json=dict(scope='project',
                candidate_id=row['candidate_id'], expected_revision=state['revision'])))
    state = ok(client.post(BASE+'/base', json=dict(source_id=source['source_id'],expected_revision=source['revision'])))
    assert state['live']['file_name'] == other.name
    assert path.read_bytes() == other.read_bytes()


def test_legacy_migration_is_explicit_and_preserves_original(lab):
    folder, _ = empty(lab)
    client = lab['client']
    old = ok(client.post(INFO+'/apply', json=preview(client,mode='standard',expected_revision=0)))
    original = client.get(old['outputs'][-1]['download_url']).content
    state = sync(client)
    assert state['live']['status'] == 'legacy' and not list(folder.iterdir())
    migrated = ok(client.post(LIVE+'/migrate',json=dict(expected_revision=state['revision'])))
    assert (folder/migrated['live']['file_name']).read_bytes() == original
    assert client.get(old['outputs'][-1]['download_url']).content == original


def test_failed_publish_leaves_editor_revision_retryable(lab, monkeypatch):
    from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles
    folder, _ = empty(lab)
    client = lab['client']
    state = create(client)
    path = folder / state['live']['file_name']
    original = path.read_bytes()
    url, body = edit(client, state, 'Retry this edit', send=False)
    def unavailable(*args):
        raise PermissionError('Isolated write failure')
    with monkeypatch.context() as patch:
        patch.setattr(LiveReportFiles, 'publish', unavailable)
        assert client.post(url, json=body).status_code in (409, 503)
    assert path.read_bytes() == original and sync(client)['revision'] == state['revision']
    ok(client.post(url, json=body))
    assert 'Retry this edit' in Document(path)._element.xml
