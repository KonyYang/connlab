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


def test_discovery_rechecks_project_file_before_binding(lab, monkeypatch):
    from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets
    path, _ = official_report(lab)
    path.write_bytes(docx_bytes())
    retain = ReportAuthoringAssets.retain

    def concurrent_save(*args, **kwargs):
        result = retain(*args, **kwargs)
        doc = Document(path)
        doc.add_paragraph('Saved during discovery')
        doc.save(path)
        return result

    client = lab['client']
    with monkeypatch.context() as patch:
        patch.setattr(ReportAuthoringAssets, 'retain', concurrent_save)
        assert client.post(LIVE + '/sync', json={}).status_code == 409
    state = sync(client)
    assert len(state['outputs']) == 1
    assert client.get(state['outputs'][0]['download_url']).content == path.read_bytes()


def test_commit_interruption_recovers_published_file_without_replaying_edit(lab, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError
    from sqlalchemy.orm import Session
    folder, _ = empty(lab)
    client = lab['client']
    state = create(client)
    path = folder / state['live']['file_name']
    original = path.read_bytes()
    url, body = edit(client, state, 'Published before interruption', send=False)
    commit = Session.commit

    def interrupted(session):
        if path.read_bytes() != original:
            raise SQLAlchemyError('Isolated commit interruption')
        return commit(session)

    with monkeypatch.context() as patch:
        patch.setattr(Session, 'commit', interrupted)
        assert client.post(url, json=body).status_code == 409
    assert 'Published before interruption' in Document(path)._element.xml
    assert client.post(url, json=body).status_code == 409
    recovered = sync(client)
    assert client.get(recovered['outputs'][-1]['download_url']).content == path.read_bytes()
    assert client.get(state['outputs'][-1]['download_url']).content == original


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


def test_temperature_project_report_is_discovered(lab):
    folder, _ = empty(lab)
    path = folder / 'DL-2026-05-001 Vibration + Temp cycling Report_Rev_A.docx'
    path.write_bytes(docx_bytes())
    assert sync(lab['client'])['live']['file_name'] == path.name


def test_supplier_attachment_does_not_hide_creation_but_unreadable_report_needs_review(lab):
    folder, _ = empty(lab)
    Document().save(folder / 'Supplier report.docx')
    client = lab['client']
    assert sync(client)['live']['status'] == 'new'
    (folder / 'Report.docx').write_bytes(b'interrupted')
    assert sync(client)['live']['status'] == 'choose'


def test_selecting_legacy_named_project_file_imports_without_binding_or_replacing_it(lab):
    folder, _ = empty(lab)
    original = folder / 'DL-2026-05-001 Internal Report_Draft.docx'
    data = docx_bytes()
    original.write_bytes(data)
    client = lab['client']
    state = sync(client)
    assert state['live']['status'] == 'choose'
    row = next(i for i in ok(client.get(BASE+'/report-candidates?scope=project'))['items']
               if i['file_name'] == original.name)
    source = ok(client.post(BASE+'/report-candidates/retain', json=dict(scope='project',
                candidate_id=row['candidate_id'], expected_revision=state['revision'])))
    state = ok(client.post(BASE+'/base', json=dict(source_id=source['source_id'],expected_revision=source['revision'])))
    assert state['live']['file_name'].endswith('Report_Rev_A.docx')
    assert (folder / state['live']['file_name']).read_bytes() == original.read_bytes() == data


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


def test_missing_file_restore_is_explicit_and_never_replaces_a_returning_file(lab):
    folder, _ = empty(lab)
    client = lab['client']
    state = create(client)
    path = folder / state['live']['file_name']
    original = path.read_bytes()
    path.unlink()
    state = sync(client)
    assert state['live']['can_restore_missing']
    body = dict(expected_revision=state['revision'], output_id=state['outputs'][-1]['output_id'])
    path.write_bytes(b'Another operator restored a different file')
    assert client.post(LIVE+'/restore', json=body).status_code == 409
    assert path.read_bytes().startswith(b'Another operator')
    path.unlink()
    ok(client.post(LIVE+'/restore', json=body))
    assert path.read_bytes() == original


def test_external_step_changes_retire_only_the_affected_matrix_evidence(lab):
    from tests.integration.test_report_batch_assembly_api import prepared_results
    from tests.integration.test_report_delivery_api import apply_review_batch
    client = lab['client']
    folder, _ = empty(lab)
    prepared_results(lab)
    state = sync(client)
    state = ok(client.post(LIVE+'/migrate',json=dict(expected_revision=state['revision'])))
    state = apply_review_batch(lab, state, state['results'])
    path = folder / state['live']['file_name']
    assert ok(client.get(BASE+'/coverage'))['complete']
    doc = Document(path)
    doc.add_paragraph('Manual note unrelated to results')
    doc.save(path)
    sync(client)
    assert ok(client.get(BASE+'/coverage'))['complete']
    doc.tables[0].cell(1, 2).text = 'Changed by reviewer in Word'
    doc.save(path)
    assert client.get(BASE+'/coverage').status_code == 409
    sync(client)
    coverage = ok(client.get(BASE+'/coverage'))
    assert not coverage['complete']
    assert not coverage['rows'][0]['applied_result_ids']
    assert coverage['rows'][1]['applied_result_ids']


def test_external_measurement_appendix_removal_retires_only_its_step(lab):
    from tests.integration.test_report_batch_assembly_api import prepared_results
    from tests.integration.test_report_delivery_api import apply_review_batch
    client = lab['client']
    folder, _ = empty(lab)
    prepared_results(lab)
    state = sync(client)
    state = ok(client.post(LIVE+'/migrate', json=dict(expected_revision=state['revision'])))
    state = apply_review_batch(lab, state, state['results'])
    path = folder / state['live']['file_name']
    doc = Document(path)
    regions = doc.element.xpath('//w:sdt[starts-with(w:sdtPr/w:tag/@w:val,"connlab-report-result:")]')
    regions[0].getparent().remove(regions[0])
    doc.save(path)
    sync(client)
    coverage = ok(client.get(BASE+'/coverage'))
    assert not coverage['complete']
    assert sum(bool(row['applied_result_ids']) for row in coverage['rows']) == 1


def test_external_llcr_summary_change_rechecks_appendix_a(lab, monkeypatch):
    from tests.integration.test_report_batch_llcr_api import WordGateway, prepared_llcr_and_cr
    gateway = WordGateway()
    for name in ('inspect_llcr_adoption', 'synchronize_tracked_llcr_results', 'synchronize_llcr_results'):
        monkeypatch.setattr(lab['writer'], name, getattr(gateway, name), raising=False)
    client = lab['client']
    folder, _ = empty(lab)
    initial, dataset, _ = prepared_llcr_and_cr(lab, all_steps=True)
    ok(client.post(BASE + '/working-copy/llcr', json={
        'expected_revision': initial['revision'], 'dataset_revision_id': dataset.dataset_id,
        'expected_sha256': initial['outputs'][-1]['artifact']['sha256']}))
    state = sync(client)
    state = ok(client.post(LIVE+'/migrate', json=dict(expected_revision=state['revision'])))
    path = folder / state['live']['file_name']
    doc = Document(path)
    doc.add_paragraph('Unrelated note')
    doc.save(path)
    sync(client)
    assert all(row['applied_result_ids'] for row in ok(client.get(BASE+'/coverage'))['rows'])
    from backend.infrastructure.office.test_report_document_gateway import _appendix_a_region
    _, table = _appendix_a_region(doc)
    table.rows[-1].cells[2].text = 'Changed in Word'
    doc.save(path)
    sync(client)
    coverage = ok(client.get(BASE+'/coverage'))
    assert sum(bool(row['applied_result_ids']) for row in coverage['rows']) == 1


def test_connected_report_rejects_parallel_legacy_generation(lab):
    import pytest
    from backend.api.project_customer_report_runner import ProjectCustomerReportRunner
    empty(lab)
    client = lab['client']
    create(client)
    runner = ProjectCustomerReportRunner(session_factory=lab['factory'], settings=lab['settings'])
    with pytest.raises(ValueError, match='Report Workbench'):
        runner('P1', '', '', lab['settings'].data_dir, lambda stage: None)
    assert client.post('/api/projects/P1/report-workspace/current-customer-report', json={}).status_code == 409
    response = client.post('/api/projects/P1/report-workspace/internal-report/generate',
                           json={'preview_token': 'obsolete', 'archive_and_regenerate': True})
    assert response.status_code == 409 and 'Report Workbench' in response.text


def test_previous_purpose_never_replaces_existing_word_and_restore_keeps_both_origins(lab):
    from tests.integration.test_report_authoring_api import upload
    client = lab['client']
    purpose = '/api/projects/P1/report-workspace/purpose'
    ok(client.put(purpose, json={'expected_revision':0,'text':'Earlier wording to compare'}))
    path, _ = official_report(lab)
    original = docx_bytes()
    path.write_bytes(original)
    state = sync(client)
    assert state['live']['legacy_purpose'] == 'Earlier wording to compare'
    assert path.read_bytes() == original
    first = state['outputs'][-1]
    assert client.put(purpose, json={'expected_revision':1,'text':'Parallel edit'}).status_code == 409
    doc = Document(path)
    doc.add_paragraph('Second origin')
    replacement = lab['root'] / 'import.docx'
    doc.save(replacement)
    state = ok(upload(lab, revision=state['revision'], content=replacement.read_bytes()))
    request = dict(source_id=state['sources'][-1]['source_id'],expected_revision=state['revision'])
    assert client.post(BASE+'/base',json=request).status_code == 409
    assert path.read_bytes() == original
    state = ok(client.post(BASE+'/base',json={**request,'confirm_replace':True}))
    second = state['outputs'][-1]
    assert path.read_bytes() == replacement.read_bytes()
    for version, expected in [(first, original), (second, replacement.read_bytes())]:
        state = ok(client.post(LIVE+'/restore',json=dict(expected_revision=state['revision'],
                                                        output_id=version['output_id'])))
        assert state['base_source_id'] == version['base_source_id']
        assert path.read_bytes() == expected
    assert sorted(path.parent.iterdir()) == [path]
