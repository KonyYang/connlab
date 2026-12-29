"""RPT-01 at the public API using an isolated registry, template and working directory."""
from io import BytesIO
from hashlib import sha256
import json
import logging
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, is_zipfile

import pytest
from docx import Document
from lxml import etree
from PIL import Image
from tests.integration.test_worksheet_drafts import configured_profile
from tests.integration.test_incremental_report_save import (
    BASE, SAVE, WORD, DRAFTS, RECOVER, _stored, lab, empty, original, ok, snapshot,
    edit, submit, result_cells, render, PREVIEW,
)

LIVE = BASE + '/live'


def enter(client):
    return ok(client.post(LIVE + '/sync?internal=true'))


def action(client, name, state, **fields):
    return client.post(LIVE + '/' + name, json=dict(expected_revision=state['revision'], **fields))


def compare_version(client, state, revision):
    return client.get(LIVE + '/compare-version', params=dict(expected_revision=state['revision'], revision=revision))


def adopt(lab):
    client = lab['client']
    previous = enter(client)
    assert previous['live']['migration_required']
    if not is_zipfile(lab['template']):
        output_id = _stored(lab).outputs[-1]['output_id']
        retained = client.get(BASE + f'/outputs/{output_id}/download')
        assert retained.is_success
        lab['template'].write_bytes(retained.content)
    preview = ok(action(client, 'migration-preview', previous, choice='retained'))
    assert preview['review'] and preview['details']
    return ok(action(client, 'adopt-internal', previous, choice='retained', review=preview['review']))


def test_without_a_project_file_or_office(lab):
    folder, _ = empty(lab)
    client = lab['client']
    state = enter(client)
    assert state['live']['internal'] and state['live']['status'] == 'current'
    assert not state['live']['generated_current'] and not list(folder.iterdir())
    assert enter(client)['revision'] == state['revision']


def test_compare_working_history_from_saved_chapters_without_words_or_template(lab, monkeypatch):
    from backend.api.main import app
    from backend.api.project_registry_access_guard import require_registry_write_access
    from backend.application.report_authoring.live import LiveReports
    from backend.infrastructure.files.generation_journal import GenerationJournal
    from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets
    from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles
    from tests.integration.test_live_report import edit as chapter_edit

    empty(lab)
    doc = Document(lab['template'])
    doc.add_heading('Appendix Local Observations', level=1)
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = 'Observation'
    table.cell(0, 1).text = 'Earlier table text'
    doc.save(lab['template'])
    client = lab['client']
    earlier = ok(chapter_edit(client, enter(client), 'Earlier purpose text'))

    lab['template'].unlink()
    path, purpose = chapter_edit(client, earlier, 'Current purpose text', send=False)
    chapters = ok(client.get(path, params={'expected_revision': earlier['revision']}))['chapters']
    appendix = next(chapter for chapter in chapters if chapter['title'] == 'Appendix Local Observations')
    table = next(block for block in appendix['blocks'] if block['kind'] == 'table')
    edited_table = dict(expected_revision=earlier['revision'], chapter_id=appendix['id'],
                        edits=[dict(id=table['id'], rows=[['Observation', 'Current table text']])])
    frozen = snapshot(lab, dict(kind='chapter', request=purpose), dict(kind='chapter', request=edited_table))
    current = ok(client.post(SAVE, json=submit(frozen)))['state']
    assert current['revision'] > earlier['revision']

    def no_word(*args, **kwargs):
        pytest.fail('A working-history comparison must not read or render Word files.')

    release = LiveReports.release

    def protected(live, state, **options):
        return dict(release(live, state, **options), protected=True, protection_reason='Project is protected.')

    stored = _stored(lab)
    with monkeypatch.context() as scoped:
        scoped.setattr(ReportAuthoringAssets, 'read', no_word)
        scoped.setattr(ReportAuthoringAssets, 'compose_report', no_word)
        scoped.setattr(LiveReportFiles, 'read', no_word)
        scoped.setattr(GenerationJournal, 'lock', no_word)
        scoped.setitem(app.dependency_overrides, require_registry_write_access, no_word)
        scoped.setattr(LiveReports, 'release', protected)
        review = ok(compare_version(client, current, earlier['revision']))
    assert (review['current_revision'], review['revision']) == (current['revision'], earlier['revision'])
    changed = review['sections']
    assert len(changed) == 2
    purpose_change = next(section for section in changed if 'purpose' in section['title'].lower())
    table_change = next(section for section in changed if section['title'] == 'Appendix Local Observations')
    assert purpose_change['change'] == table_change['change'] == 'changed'
    assert 'Earlier purpose text' in purpose_change['before'] and 'Current purpose text' in purpose_change['after']
    assert 'Earlier table text' in table_change['before'] and 'Current table text' in table_change['after']
    assert not review['other_changes']
    history = next(row for row in current['live']['history'] if row['revision'] == earlier['revision'])
    assert history['can_compare']
    assert compare_version(client, earlier, earlier['revision'] - 1).status_code == 409
    assert compare_version(client, current, current['revision'] + 1).status_code == 409
    monkeypatch.setattr(LiveReports, 'release', protected)
    assert action(client, 'restore-draft', current, revision=earlier['revision']).status_code == 409
    assert _stored(lab) == stored


def test_compare_working_history_reports_formatting_and_routes_issued_content_to_delivery(lab):
    from dataclasses import replace

    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository

    folder, _ = empty(lab)
    client = lab['client']
    earlier = enter(client)
    first = earlier['outputs'][-1]
    original = client.get(first['download_url'])
    assert original.is_success
    word = Document(BytesIO(original.content))
    word.styles['Normal'].font.bold = True
    path = folder / first['file_name']
    word.save(path)
    choice = dict(choice='project', file_name=path.name, sha256=sha256(path.read_bytes()).hexdigest())
    preview = ok(action(client, 'migration-preview', earlier, **choice))
    current = ok(action(client, 'adopt-internal', earlier, **choice, review=preview['review']))
    review = ok(compare_version(client, current, earlier['revision']))
    assert review['sections'] == [] and review['other_changes']

    working = current['outputs'][-1]
    issue = dict(status='completed', formal_release=True, scope={'kind': 'final'},
                 output_id=working['output_id'], output_sha256=working['artifact']['sha256'])
    with lab['factory']() as session:
        repository = ReportAuthoringRepository(session)
        row = repository.get('P1')
        repository.save_durable(replace(row, delivery=issue), row.revision)
    locked = enter(client)
    assert locked['live']['issued']
    assert not any(version['can_compare'] for version in locked['live']['history'])
    rejected = compare_version(client, locked, earlier['revision'])
    assert rejected.status_code == 409 and 'Delivery history' in rejected.json()['detail']
    assert _stored(lab).delivery == issue


def test_new_standard_report_rebuilds_after_word_outputs_and_old_asset_storage_are_unavailable(lab):
    from fastapi.testclient import TestClient
    from backend.api.main import app
    from tests.integration.test_live_report import edit as chapter_edit

    folder, _ = empty(lab)
    standard = Document(lab['template'])
    standard.add_heading('Appendix Local Observations', level=1)
    standard.add_paragraph('Saved independent observation')
    standard.add_table(rows=1, cols=2).cell(0, 0).text = 'Observation'
    standard.save(lab['template'])
    client = lab['client']
    state = enter(client)
    saved = ok(chapter_edit(client, state, 'Saved while no report existed'))
    authority = lab['settings'].data_dir / 'report_authoring_assets'
    assert not list(authority.rglob('*.docx'))
    target = ok(action(client, 'inspect-output', saved))
    first = ok(action(client, 'generate', saved, request_id=str(uuid4()), target_review=target['target_review']))
    output = folder / target['file_name']
    output.unlink()
    if authority.exists():
        authority.rename(authority.with_name('disabled_report_authoring_assets'))

    lab['client'].close()
    with TestClient(app, raise_server_exceptions=False) as restarted:
        active = enter(restarted)
        assert active['revision'] == first['revision']
        chapters = LIVE.removesuffix('/live') + '/outputs/' + active['outputs'][-1]['output_id'] + '/chapters'
        assert 'Saved while no report existed' in str(ok(restarted.get(chapters, params={'expected_revision': active['revision']})))
        standard = Document(lab['template'])
        standard.styles['Normal'].font.name = 'Calibri'
        standard.save(lab['template'])
        new = ok(chapter_edit(restarted, active, 'Saved after restart'))
        target = ok(action(restarted, 'inspect-output', new))
        ok(action(restarted, 'generate', new, request_id=str(uuid4()), target_review=target['target_review']))
        rebuilt = Document(output)
        assert 'Saved after restart' in rebuilt._element.xml
        assert rebuilt.styles['Normal'].font.name == 'Calibri'
        assert not list(authority.rglob('*.docx'))
        latest_template = lab['template'].read_bytes()
        lab['template'].unlink()
        active = enter(restarted)
        view = active['outputs'][-1]['output_id']
        chapters = LIVE.removesuffix('/live') + '/outputs/' + view + '/chapters'
        directory = ok(restarted.get(chapters, params={'expected_revision': active['revision']}))
        assert 'Saved after restart' in str(directory)
        _, chapter_request = chapter_edit(restarted, active, 'Saved with no template', send=False)
        appendix = next(item for item in directory['chapters'] if item['title'] == 'Appendix Local Observations')
        table = next(block for block in appendix['blocks'] if block['kind'] == 'table')
        appendix_request = dict(expected_revision=active['revision'], chapter_id=appendix['id'],
                                edits=[dict(id=table['id'], rows=[['Observation', 'Saved table cell without template']])])
        body = snapshot({**lab, 'client': restarted}, {'kind': 'chapter', 'request': chapter_request},
                        {'kind': 'chapter', 'request': appendix_request})
        save_request = submit(body)
        saved = ok(restarted.post(SAVE, json=save_request))
        assert saved['plan']['status'] == 'ready'
        assert ok(restarted.post(SAVE, json=save_request))['replayed']
        active = saved['state']
        view = active['outputs'][-1]['output_id']
        chapters = LIVE.removesuffix('/live') + '/outputs/' + view + '/chapters'
        directory = ok(restarted.get(chapters, params={'expected_revision': active['revision']}))
        assert 'Saved with no template' in str(directory)
        assert 'Saved table cell without template' in str(directory)
        lab['template'].write_bytes(latest_template)
        output.unlink()
        target = ok(action(restarted, 'inspect-output', active))
        active = ok(action(restarted, 'generate', active, request_id=str(uuid4()), target_review=target['target_review']))
        rebuilt = Document(output)
        assert 'Saved with no template' in rebuilt._element.xml
        assert rebuilt.tables[-1].cell(0, 1).text == 'Saved table cell without template'
        incompatible = Document(lab['template'])
        incompatible.paragraphs[0].insert_paragraph_before('Incompatible template structure')
        incompatible.save(lab['template'])
        _, chapter_request = chapter_edit(restarted, active, 'Saved before template reconciliation', send=False)
        body = snapshot({**lab, 'client': restarted}, {'kind': 'chapter', 'request': chapter_request})
        saved = ok(restarted.post(SAVE, json=submit(body)))
        assert saved['plan']['status'] == 'ready'
        prior_output = output.read_bytes()
        active = saved['state']
        target = ok(action(restarted, 'inspect-output', active))
        blocked = action(restarted, 'generate', active, request_id=str(uuid4()), target_review=target['target_review'],
                         replace_sha256=target['sha256'], existing_file_action='overwrite')
        assert blocked.status_code == 409 and 'different structure' in str(blocked.json())
        assert output.read_bytes() == prior_output


def test_external_output_cannot_change_an_internal_edit_or_restore_a_signature(lab, render):
    client = lab['client']
    path = original(lab)
    state = adopt(lab)
    before = ok(client.get(WORD))
    doc = Document(path)
    doc.add_paragraph('External only')
    doc.save(path)
    external = path.read_bytes()
    assert enter(client)['revision'] == state['revision'] and ok(client.get(WORD)) == before
    row = edit(result='Slight discoloration', comment='Pending', observation='', basis=before['basis'])
    ok(client.post(DRAFTS, json=row))
    body = snapshot(lab)
    preview = ok(client.post(PREVIEW, json=body))
    assert 'External only' not in [p.text for p in Document(BytesIO(render.docs[-1])).paragraphs] and path.read_bytes() == external
    request = submit(body, plan_id=preview['plan_id'])
    saved = ok(client.post(SAVE, json=request))['state']
    assert saved['revision'] > state['revision']
    assert ok(client.post(SAVE, json=request))['replayed']
    assert path.read_bytes() == external
    assert result_cells(BytesIO(client.get(saved['outputs'][-1]['download_url']).content)) == ['Slight discoloration', 'Pending']
    assert not ok(client.get(RECOVER))['rows'][0].get('decision')
    path.unlink()
    assert enter(client)['live']['status'] == 'current'
    assert ok(client.get(WORD))['groups'][0]['rows'][0][-2:] == ['Slight discoloration', 'Pending']
    assert not path.exists()


def test_save_without_target_and_explicit_generation_receipt_and_conflict(lab, monkeypatch):
    from backend.application.report_authoring.service import ReportAuthoringService
    from tests.integration.test_live_report import edit as chapter_edit
    client = lab['client']
    folder, _ = empty(lab)
    state = enter(client)
    stale_url, stale_body = chapter_edit(client, state, 'Late edit', send=False)
    state = ok(chapter_edit(client, state, 'Internal purpose'))
    assert not list(folder.iterdir())
    assert client.post(stale_url, json=stale_body).status_code == 409
    assert b'Internal purpose' in _body(client, state)
    inspected = ok(action(client, 'inspect-output', state))
    command = dict(request_id=str(uuid4()), target_review=inspected['target_review'])
    missing = action(client, 'generate', state, **command, receipt_only=True)
    assert missing.status_code == 409 and missing.json()['detail']['code'] == 'report_generation_missing'
    assert not list(folder.iterdir())
    target = ok(action(client, 'inspect-output', state))
    assert not target['exists']
    generated = ok(action(client, 'generate', state, **command))
    path = folder/target['file_name']
    assert generated['live']['generated_current'] and path.is_file()
    timestamp = path.stat().st_mtime_ns
    assert ok(action(client, 'generate', state, **command, receipt_only=True))['revision'] == generated['revision']
    assert ok(action(client, 'generate', state, **command))['revision'] == generated['revision']
    assert path.stat().st_mtime_ns == timestamp
    document = Document(path)
    document.add_paragraph('Manual copy')
    document.save(path)
    manual = path.read_bytes()
    updated = ok(chapter_edit(client, generated, 'Another local version'))
    assert not updated['live']['generated_current'] and path.read_bytes() == manual
    target = ok(action(client, 'inspect-output', updated))
    assert target['exists'] and target['replace_allowed'] and target['sha256'] == sha256(manual).hexdigest()
    assert action(client, 'generate', updated, request_id=str(uuid4())).status_code == 409
    document.add_paragraph('Someone edited again')
    document.save(path)
    latest = path.read_bytes()
    assert action(client, 'generate', updated, request_id=str(uuid4()), replace_sha256=target['sha256']).status_code == 409
    assert path.read_bytes() == latest
    unknown = action(client, 'generate', updated, request_id=str(uuid4()), replace_sha256=target['sha256'], receipt_only=True)
    assert unknown.status_code == 409 and unknown.json()['detail']['code'] == 'report_generation_review'
    actual = ok(action(client, 'inspect-output', updated))
    regenerated = ok(action(client, 'generate', updated, request_id=str(uuid4()), target_review=actual['target_review'],
                            replace_sha256=sha256(latest).hexdigest(), existing_file_action='archive'))
    assert path.read_bytes() == client.get(regenerated['outputs'][-1]['download_url']).content
    history = folder.parent/'History'/'Report'
    assert (history / path.name).read_bytes() == latest
    updated = ok(chapter_edit(client, regenerated, 'Overwrite separate from History'))
    document = Document(path)
    document.add_paragraph('Retain this in recovery')
    document.save(path)
    overwrite = path.read_bytes()
    actual = ok(action(client, 'inspect-output', updated))
    with monkeypatch.context() as clock:
        clock.setattr(ReportAuthoringService, '_now', staticmethod(lambda: '2020-01-01T00:00:00+00:00'))
        overwritten = ok(action(client, 'generate', updated, request_id=str(uuid4()), target_review=actual['target_review'],
                                replace_sha256=sha256(overwrite).hexdigest(), existing_file_action='overwrite'))
    assert list(history.iterdir()) == [history / path.name]
    recovery, = list((lab['settings'].data_dir / 'report_output_recovery').rglob('*.docx'))
    assert recovery.read_bytes() == overwrite
    unrecorded = recovery.with_name('keep-unresolved.docx')
    unrecorded.write_bytes(b'Other recovery evidence')
    actual = ok(action(client, 'inspect-output', overwritten))
    ok(action(client, 'generate', overwritten, request_id=str(uuid4()), target_review=actual['target_review'],
              replace_sha256=actual['sha256'], existing_file_action='archive'))
    assert not recovery.exists() and unrecorded.read_bytes() == b'Other recovery evidence'
    assert {item.name for item in history.iterdir()} == {path.name, path.stem + ' (1).docx'}
    assert ok(action(client, 'generate', state, **command, receipt_only=True))['live']['checked_generation_id'] == command['request_id']


def _body(client, state):
    return _body_bytes(client.get(state['outputs'][-1]['download_url']).content)


def _body_bytes(content):
    from zipfile import ZipFile
    with ZipFile(BytesIO(content)) as archive:
        return archive.read('word/document.xml')


def test_migration_project_difference_review_avoids_ordinary_word_restore_and_no_resync(lab):
    client = lab['client']
    path = original(lab)
    initial = path.read_bytes()
    lab['template'].write_bytes(initial)
    before = enter(client)
    document = Document(path)
    document.add_paragraph('Manual legacy addition')
    document.save(path)
    chosen = path.read_bytes()
    choice = dict(choice='project', file_name=path.name, sha256=sha256(chosen).hexdigest())
    preview = ok(action(client, 'migration-preview', before, **choice))
    assert preview['warnings'] and _stored(lab).revision == before['revision']
    assert action(client, 'adopt-internal', before, **choice, review='wrong').status_code == 409
    assert _stored(lab).revision == before['revision']
    state = ok(action(client, 'adopt-internal', before, **choice, review=preview['review']))
    migrated = client.get(state['outputs'][-1]['download_url']).content
    assert 'Manual legacy addition' in Document(BytesIO(migrated))._element.xml
    assert not list((lab['settings'].data_dir / 'report_authoring_assets').rglob(sha256(chosen).hexdigest()+'.docx'))
    assert path.read_bytes() == chosen
    assert action(client, 'adopt-internal', before, **choice, review=preview['review']).status_code == 409
    path.unlink()
    assert action(client, 'restore-draft', state, revision=before['revision']).status_code == 409
    assert not path.exists()
    assert client.get(state['outputs'][-1]['download_url']).content == migrated
    assert enter(client)['revision'] == state['revision']


def test_first_retained_adoption_migrates_and_rebuilds_without_legacy_assets(lab):
    from tests.integration.test_live_report import sync

    client = lab['client']
    path = original(lab)
    source = Document(path)
    source.add_paragraph('Retained business text from before migration')
    source.save(path)
    sync(client)
    template = path.read_bytes()
    lab['template'].write_bytes(template)
    before = enter(client)
    assert before['live']['migration_required']
    choice = {'choice': 'retained'}
    review = ok(action(client, 'migration-preview', before, **choice))
    assert any('independently' in detail for detail in review['details'])

    lab['template'].unlink()
    rejected = action(client, 'adopt-internal', before, **choice, review=review['review'])
    assert rejected.status_code == 409
    assert _stored(lab).revision == before['revision']
    lab['template'].write_bytes(template)
    migrated = ok(action(client, 'adopt-internal', before, **choice, review=review['review']))
    assert migrated['live']['structured_content']
    assert not migrated['live']['content_migration_available']
    assert path.read_bytes() == template

    path.unlink()
    retained = lab['settings'].data_dir / 'report_authoring_assets'
    retained.rename(retained.with_name('offline-legacy-report-assets'))
    output = migrated['outputs'][-1]
    chapters = ok(client.get(BASE + '/outputs/' + output['output_id'] + '/chapters',
                             params={'expected_revision': migrated['revision']}))
    assert 'Retained business text from before migration' in str(chapters)
    target = ok(action(client, 'inspect-output', migrated))
    ok(action(client, 'generate', migrated, request_id=str(uuid4()), target_review=target['target_review']))
    assert 'Retained business text from before migration' in Document(path)._element.xml
    assert not list(retained.rglob('*.docx'))


def test_first_retained_adoption_explains_compatibility_and_can_retry_migration(lab):
    client = lab['client']
    path = original(lab)
    original_bytes = path.read_bytes()
    lab['template'].unlink()
    before = enter(client)
    review = ok(action(client, 'migration-preview', before, choice='retained'))
    assert any('compatibility mode' in warning for warning in review['warnings'])
    unavailable = action(client, 'resume-saved-draft', before)
    assert unavailable.status_code == 409
    assert unavailable.json()['detail']['code'] == 'saved_draft_unavailable'
    assert enter(client)['revision'] == before['revision']
    adopted = ok(action(client, 'adopt-internal', before, choice='retained', review=review['review']))
    assert not adopted['live']['structured_content']
    assert not adopted['live']['can_rollback']
    assert 'Compatibility mode' in adopted['live']['message']
    assert path.read_bytes() == original_bytes
    assert client.get(adopted['outputs'][-1]['download_url']).content == original_bytes

    lab['template'].write_bytes(original_bytes)
    retry = ok(action(client, 'migration-preview', adopted, choice='retained'))
    migrated = ok(action(client, 'adopt-internal', adopted, choice='retained', review=retry['review']))
    assert migrated['live']['structured_content']
    assert 'Compatibility mode' not in migrated['live']['message']


def _update_legacy_word_statistics(path):
    with ZipFile(path) as package:
        parts = {name: package.read(name) for name in package.namelist()}
    name = 'docProps/app.xml'
    properties = etree.fromstring(parts[name])
    properties.find('{*}Pages').text = '19'
    properties.find('{*}Words').text = '250'
    parts[name] = etree.tostring(properties)
    with ZipFile(path, 'w', ZIP_DEFLATED) as package:
        for name, content in parts.items():
            package.writestr(name, content)


@pytest.mark.parametrize('external_change', ['removed', 'edited'])
def test_open_saved_legacy_draft_uses_verified_connlab_content_not_the_project_word(lab, external_change):
    from tests.integration.test_live_report import sync

    client = lab['client']
    output_path = original(lab)
    lab['template'].write_bytes(output_path.read_bytes())
    document = Document(output_path)
    document.add_paragraph().add_run('Earlier saved report observation').bold = True
    document.tables[-1].cell(0, 0).text = 'Earlier manual table edit'
    photo = BytesIO()
    Image.new('RGB', (4, 4), 'blue').save(photo, format='PNG')
    photo.seek(0)
    document.add_picture(photo)
    document.save(output_path)
    _update_legacy_word_statistics(output_path)
    original_bytes = output_path.read_bytes()
    connected = sync(client)
    assert connected['outputs'], connected['live']
    if external_change == 'removed':
        output_path.unlink()
    else:
        document.add_paragraph('External-only edit')
        document.save(output_path)
    external_bytes = output_path.read_bytes() if output_path.exists() else None

    entrance = enter(client)
    assert entrance['live']['migration_required']
    assert enter(client)['revision'] == entrance['revision']
    opened = ok(action(client, 'resume-saved-draft', entrance))
    assert opened['live']['structured_content']
    assert opened['outputs'][-1]['output_id'] == connected['outputs'][-1]['output_id']
    retained = lab['settings'].data_dir / 'report_authoring_assets'
    assert any(path.read_bytes() == original_bytes for path in retained.rglob('*.docx'))
    retained.rename(retained.with_name('offline-legacy-assets'))

    reopened = enter(client)
    assert reopened['revision'] == opened['revision']
    assert not reopened['live'].get('migration_required')
    draft = client.get(reopened['outputs'][-1]['download_url'])
    assert draft.is_success, draft.text
    rebuilt = Document(BytesIO(draft.content))
    note = next(p for p in rebuilt.paragraphs if p.text == 'Earlier saved report observation')
    assert note.runs[0].bold
    assert rebuilt.tables[-1].cell(0, 0).text == 'Earlier manual table edit'
    assert len(rebuilt.inline_shapes) == 1
    assert 'External-only edit' not in rebuilt._element.xml
    if external_bytes is None:
        assert not output_path.exists()
    else:
        assert output_path.read_bytes() == external_bytes


def test_open_saved_legacy_draft_reports_structure_conflict_and_keeps_old_draft(lab, caplog, monkeypatch):
    from tests.integration.test_live_report import sync

    caplog.set_level(logging.INFO, logger='connlab.office')
    client = lab['client']
    path = original(lab)
    lab['template'].write_bytes(path.read_bytes())
    document = Document(path)
    document.add_paragraph('Manual observation to retain')
    document._element.set('{http://schemas.openxmlformats.org/markup-compatibility/2006}Ignorable', 'w14')
    document.save(path)
    _update_legacy_word_statistics(path)
    old_word = path.read_bytes()
    connected = sync(client)
    entrance = enter(client)

    response = action(client, 'resume-saved-draft', entrance)

    assert response.status_code == 409
    detail = response.json()['detail']
    assert detail['code'] == 'saved_draft_unavailable'
    assert 'changed the structure of word/document.xml' in detail['message']
    assert 'start a new editor version' not in detail['message']
    assert enter(client)['revision'] == entrance['revision']
    assert client.get(connected['outputs'][-1]['download_url']).content == old_word
    assert path.read_bytes() == old_word

    logs = lab['root'] / 'support-logs'
    logs.mkdir()
    (logs / 'connlab.log').write_text(caplog.text, encoding='utf-8')
    monkeypatch.setattr('backend.api.routes_diagnostics.log_destination', lambda: (logs, None))
    exported = client.get('/api/support/diagnostics')
    assert exported.is_success
    with ZipFile(BytesIO(exported.content)) as archive:
        trace = archive.read('report-migration-trace.jsonl').decode()
    assert 'Manual observation to retain' not in trace and str(lab['root']) not in trace
    assert any(record['source_mode'] == 'retained'
               and record['phase'] == 'report_saved_draft_check'
               and record['status'] == 'failed'
               and record['reason'] == 'report_part_structure_changed'
               for record in map(json.loads, trace.splitlines()))


@pytest.mark.parametrize('mode', ['legacy', 'compatibility'])
def test_unavailable_legacy_draft_can_start_from_current_template_without_old_word(lab, mode):
    from tests.integration.test_live_report import sync
    from tests.integration.test_report_project_information import _build_template

    client = lab['client']
    output_path = original(lab)
    document = Document(output_path)
    document.add_paragraph('Retained draft observation')
    document.save(output_path)
    connected = sync(client)
    assert connected['outputs'], connected['live']
    worksheet = ok(client.post(DRAFTS, json=edit(
        basis=ok(client.get(WORD))['basis'], result='Existing worksheet draft', comment='')))
    entrance = enter(client)
    previous = connected['outputs'][-1]
    assert entrance['live']['has_retained']
    if mode == 'compatibility':
        review = ok(action(client, 'migration-preview', entrance, choice='retained'))
        entrance = ok(action(client, 'adopt-internal', entrance, choice='retained', review=review['review']))
        assert entrance['live']['internal'] and not entrance['live']['structured_content']
    assert entrance['live']['legacy_template_allowed']
    old_assets = lab['settings'].data_dir / 'report_authoring_assets'
    old_assets.rename(old_assets.with_name('offline-legacy-assets'))
    external_bytes = b'Independent ordinary Word edit'
    output_path.write_bytes(external_bytes)
    template_path = lab['template']
    template = Document(_build_template(template_path))
    template.sections[0].footer.paragraphs[0].text = 'E-3707'
    template.save(template_path)
    review = ok(action(client, 'migration-preview', entrance, choice='template'))
    assert any('History' in detail for detail in review['details'])
    unavailable = action(client, 'resume-saved-draft', entrance)
    assert unavailable.status_code == 409
    assert unavailable.json()['detail']['code'] == 'saved_draft_unavailable'
    message = unavailable.json()['detail']['message']
    assert 'template' in message.lower()
    assert str(lab['root']) not in message
    stale_resume = action(client, 'resume-saved-draft', {'revision': entrance['revision'] - 1})
    assert stale_resume.status_code == 409 and isinstance(stale_resume.json()['detail'], str)
    assert enter(client)['revision'] == entrance['revision']
    template = Document(template_path)
    template.core_properties.author = 'Updated approved template'
    template.save(template_path)
    stale = action(client, 'adopt-internal', entrance, choice='template', review=review['review'])
    assert stale.status_code == 409
    assert enter(client)['revision'] == entrance['revision']
    review = ok(action(client, 'migration-preview', entrance, choice='template'))
    current = ok(action(client, 'adopt-internal', entrance, choice='template', review=review['review']))
    assert current['live']['structured_content'] and not current['live']['generated_current']
    assert [item['output_id'] for item in current['outputs'][:-1]] == [
        item['output_id'] for item in connected['outputs']]
    assert current['outputs'][-1]['output_id'] != previous['output_id']
    draft = client.get(current['outputs'][-1]['download_url'])
    assert draft.is_success, draft.text
    xml = Document(BytesIO(draft.content))._element.xml
    assert 'Latest Connector' in xml and 'Retained draft observation' not in xml
    history = next(row for row in current['live']['history'] if row['output_id'] == previous['output_id'])
    assert not history['can_restore']
    assert output_path.read_bytes() == external_bytes
    assert not list(old_assets.rglob('*.docx'))
    recovered = ok(client.get(RECOVER))['rows'][0]
    assert recovered['result'] == worksheet['result'] and recovered['version'] == worksheet['version']
    assert recovered['decision'] is None
    word = ok(client.get(WORD))
    assert word['status'] == 'current' and [group['label'] for group in word['groups']] == ['G1', 'G2']
    assert enter(client)['revision'] == current['revision']


def test_issued_legacy_report_and_its_successor_cannot_start_from_revision_a_template(lab):
    from dataclasses import replace

    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
    from tests.integration.test_report_revision import _project_revision, _successor

    client = lab['client']
    output_path, _, connected = _project_revision(lab)
    previous = connected['outputs'][-1]
    content = output_path.read_bytes()
    lab['template'].write_bytes(content)
    issue = dict(status='completed', formal_release=True, scope={'kind': 'final'},
                 output_id=previous['output_id'], output_sha256=sha256(content).hexdigest(),
                 items=[dict(role='internal', file_name=output_path.name, sha256=sha256(content).hexdigest())])
    with lab['factory']() as session:
        repository = ReportAuthoringRepository(session)
        current = repository.get('P1')
        repository.save_durable(replace(current, delivery=issue), current.revision)

    entrance = enter(client)
    assert entrance['live']['issued'] and entrance['live']['protected']
    assert not entrance['live']['legacy_template_allowed']
    assert action(client, 'resume-saved-draft', entrance).status_code == 409
    assert action(client, 'migration-preview', entrance, choice='template').status_code == 409
    assert enter(client)['revision'] == entrance['revision']
    assert _stored(lab).delivery == issue and output_path.read_bytes() == content

    successor = _successor(client, ok(client.get(BASE)))
    current = enter(client)
    assert current['revision'] == successor['revision']
    assert not current['live']['issued'] and not current['live']['legacy_template_allowed']
    rejected = action(client, 'migration-preview', current, choice='template')
    assert rejected.status_code == 409 and 'revision workflow' in rejected.json()['detail']
    assert enter(client)['revision'] == successor['revision']
    assert output_path.read_bytes() == content


def test_legacy_compatibility_draft_based_on_published_import_cannot_restart_from_template(lab):
    from dataclasses import replace

    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
    from tests.integration.test_live_report import sync

    client = lab['client']
    output_path = original(lab)
    document = Document(output_path)
    document.add_paragraph('Imported published observation')
    document.save(output_path)
    sync(client)
    entrance = enter(client)
    review = ok(action(client, 'migration-preview', entrance, choice='retained'))
    adopted = ok(action(client, 'adopt-internal', entrance, choice='retained', review=review['review']))
    assert not adopted['live']['structured_content']

    artifact = adopted['outputs'][-1]['artifact']
    with lab['factory']() as session:
        repository = ReportAuthoringRepository(session)
        current = repository.get('P1')
        source = dict(source_id=current.base_source_id, file_name=artifact['file_name'], sha256=artifact['sha256'])
        marker = dict(current.live, imported_issued=[source])
        repository.save_durable(replace(current, live=marker), current.revision)

    earlier = output_path.read_bytes()
    lab['template'].write_bytes(earlier)
    imported = enter(client)
    assert imported['live']['imported_revision'] and not imported['live']['legacy_template_allowed']
    assert action(client, 'migration-preview', imported, choice='template').status_code == 409
    assert enter(client)['revision'] == imported['revision']
    resumed = ok(action(client, 'resume-saved-draft', imported))
    assert resumed['live']['structured_content'] and resumed['live']['imported_revision']
    assert output_path.read_bytes() == earlier


@pytest.mark.parametrize('legacy_internal', [False, True])
def test_unmigrated_internal_report_reads_and_migrates_without_creating_word_copies(lab, monkeypatch, legacy_internal):
    from dataclasses import replace
    from PIL import Image
    from backend.api import dependencies
    from tests.integration.test_live_report import edit as chapter_edit, sync
    from tests.integration.test_report_authoring_api import upload

    client = lab['client']
    path = original(lab)
    document = Document(path)
    first = document.paragraphs[0]
    first.insert_paragraph_before('1. Purpose', style='Heading 1')
    first.insert_paragraph_before('Existing purpose')
    document.save(path)
    sync(client)
    source_bytes = path.read_bytes()
    lab['template'].unlink()
    before = enter(client)
    review = ok(action(client, 'migration-preview', before, choice='retained'))
    adopted = ok(action(client, 'adopt-internal', before, choice='retained', review=review['review']))
    with lab['factory']() as session:
        service = dependencies.get_report_authoring_service(session, lab['settings'])
        stored = service.repository.get('P1')
        item = stored.outputs[-1]['artifact']
        location = service.live._location(stored)
        generation = dict(id='old-generation', file_name=path.name, sha256=item['sha256'],
                          output_id=item['source_id'], binding=location.binding(path))
        stored_live = dict(stored.live, generation=generation)
        if legacy_internal:
            # Older internal report rows were written before migration markers existed.
            stored_live.pop('migration')
        service.repository.save_durable(replace(stored, live=stored_live), stored.revision)
    adopted = enter(client)
    output = adopted['outputs'][-1]
    assert not adopted['live']['structured_content']
    assert client.get(output['download_url']).content == source_bytes
    opened = []
    monkeypatch.setattr('backend.infrastructure.files.report_authoring_assets.open_associated_file',
                        lambda target: opened.append(target))
    monkeypatch.setattr('backend.infrastructure.office.report_authoring.live_files.LiveReportFiles.open_editable',
                        lambda *_: pytest.fail('Opened an unmigrated report for editing'))
    ok(client.post(BASE + '/outputs/' + output['output_id'] + '/open'))
    assert opened and opened[-1] != str(path)

    data_dir = lab['settings'].data_dir
    retained = {p.relative_to(data_dir) for folder in ('report_authoring_assets', 'report_working_drafts')
                for p in (data_dir / folder).rglob('*.docx')}
    _, request = chapter_edit(client, adopted, 'Blocked ordinary edit', send=False)
    direct = chapter_edit(client, adopted, 'Blocked ordinary edit')
    assert direct.status_code == 409 and 'Migrate' in str(direct.json())
    save = client.post(SAVE, json=submit(snapshot(lab, {'kind': 'chapter', 'request': request})))
    assert save.status_code == 409 and 'Migrate' in str(save.json())
    assert action(client, 'inspect-output', adopted).status_code == 409
    assert action(client, 'restore-draft', adopted, revision=before['revision']).status_code == 409
    generated = action(client, 'generate', adopted, request_id=str(uuid4()))
    assert generated.status_code == 409 and 'Migrate' in str(generated.json())
    assert retained == {p.relative_to(data_dir) for folder in ('report_authoring_assets', 'report_working_drafts')
                        for p in (data_dir / folder).rglob('*.docx')}
    assert path.read_bytes() == source_bytes and enter(client)['revision'] == adopted['revision']

    word = ok(client.get(WORD))
    ok(client.post(DRAFTS, json=edit(basis=word['basis'], result='Independent worksheet draft')))
    assert ok(client.get(RECOVER))['rows'][0]['result'] == 'Independent worksheet draft'
    picture = BytesIO()
    Image.new('RGB', (20, 10), 'blue').save(picture, 'PNG')
    adopted = ok(upload(lab, role='photo', name='Sample.png', content=picture.getvalue(), revision=adopted['revision']))
    photo = adopted['sources'][-1]
    assert client.get(photo['download_url']).content == picture.getvalue()
    blocked_source = upload(lab, role='original', name=path.name, content=source_bytes, revision=adopted['revision'])
    assert blocked_source.status_code == 409
    assert retained == {p.relative_to(data_dir) for folder in ('report_authoring_assets', 'report_working_drafts')
                        for p in (data_dir / folder).rglob('*.docx')}
    lab['template'].write_bytes(source_bytes)
    review = ok(action(client, 'migration-preview', adopted, choice='retained'))
    migrated = ok(action(client, 'adopt-internal', adopted, choice='retained', review=review['review']))
    assert migrated['live']['structured_content']
    ok(chapter_edit(client, migrated, 'Edit after reviewed migration'))


def test_issued_import_reimport_preserves_full_package_and_no_implicit_approval(lab):
    client = lab['client']
    path = original(lab)
    state = adopt(lab)
    content = path.read_bytes()
    def transfer(before, data, *, replacing=False):
        args = dict(expected_revision=before['revision'], replace=str(replacing).lower())
        files = {'file':(path.name, data)}
        preview = ok(client.post(LIVE + '/import-preview', data=args, files=files))
        assert preview['details'] and preview['warnings']
        return ok(client.post(LIVE + '/import-report', data=dict(args, review=preview['review']), files=files))
    saved = transfer(state, content)
    assert saved['live']['imported_revision']
    assert action(client, 'generate', saved, request_id=str(uuid4())).status_code == 409
    doc = Document(path)
    doc.add_paragraph('Explicit re-import only')
    doc.save(path)
    external = path.read_bytes()
    assert enter(client)['revision'] == saved['revision'] and client.get(saved['outputs'][-1]['download_url']).content == content
    second = transfer(saved, external, replacing=True)
    path.unlink()
    assert client.get(second['outputs'][-1]['download_url']).content == external
    assert client.get(saved['outputs'][-1]['download_url']).content == content
    assert not ok(client.get(RECOVER))['rows'] and not path.exists()


def test_appendix_text_works_without_flattening_protected_content(lab, render):
    from zipfile import ZipFile
    client = lab['client']
    path = original(lab)
    lab['template'].write_bytes(path.read_bytes())
    doc = Document(path)
    doc.add_paragraph('Appendix A: observations', style='Heading 1')
    doc.add_paragraph('Original observations')
    doc.add_table(rows=1, cols=2).cell(0, 0).text = 'Notes'
    doc.add_paragraph('Appendix B: LLCR', style='Heading 1')
    doc.add_paragraph('Specialist table')
    doc.save(path)
    before = enter(client)
    chosen = path.read_bytes()
    choice = dict(choice='project', file_name=path.name, sha256=sha256(chosen).hexdigest())
    preview = ok(action(client, 'migration-preview', before, **choice))
    state = ok(action(client, 'adopt-internal', before, **choice, review=preview['review']))
    url = BASE + '/outputs/' + state['outputs'][-1]['output_id'] + '/chapters'
    param = dict(expected_revision=state['revision'])
    chapters = ok(client.get(url, params=param))['chapters']
    a, b = chapters[-2:]
    assert a['blocks'][0]['editable'] and a['blocks'][1]['editable']
    assert not b['blocks'][0]['editable']
    from tests.integration.test_report_save_dependencies import action as operation
    body = snapshot(lab, operation('chapter', dict(**param, chapter_id=a['id'],
                edits=[dict(id=a['blocks'][0]['id'], text='Observed at 15 minutes')])))
    preview = ok(client.post(PREVIEW, json=body))
    assert b'Observed at 15 minutes' in _body_bytes(render.docs[-1])
    outcome = ok(client.post(SAVE, json=submit(body, plan_id=preview['plan_id'])))
    result = outcome['state']
    edited = client.get(result['outputs'][-1]['download_url']).content
    with ZipFile(BytesIO(edited)) as changed, ZipFile(BytesIO(chosen)) as archive:
        assert b'Observed at 15 minutes' in changed.read('word/document.xml')
        assert set(archive.namelist()) == set(changed.namelist())
        for part in archive.namelist():
            if part != 'word/document.xml':
                assert archive.read(part) == changed.read(part)
    assert path.read_bytes() == chosen


def test_external_change_does_not_revoke_visual_review_but_matrix_change_does(lab):
    from tests.integration.test_worksheet_drafts import CONFIRM, confirm
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
    client = lab['client']
    path = original(lab)
    adopt(lab)
    basis = ok(client.get(WORD))['basis']
    doc = Document(path)
    doc.add_paragraph('Independent external edit')
    doc.save(path)
    ok(client.post(CONFIRM, json=confirm(basis=basis, result='No damage')))
    path.unlink()
    row = ok(client.get(RECOVER))['rows'][0]
    assert row['decision'] and row['decision']['outcome'] == 'pass'
    with lab['factory']() as session:
        session.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1').condition = 'Changed test duration'
        session.commit()
    updated = ok(client.get(RECOVER))['rows'][0]
    assert not updated.get('decision') or updated['decision'].get('stale')
    assert not path.exists()

def test_superseded_generation_recovers_original_identity_without_replay(lab, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError
    from sqlalchemy.orm import Session
    from tests.integration.test_live_report import edit as chapter_edit
    client = lab['client']
    folder, _ = empty(lab)
    state = enter(client)
    path = folder / state['live']['file_name']
    target = ok(action(client, 'inspect-output', state))
    request = dict(request_id=str(uuid4()), target_review=target['target_review'])
    commit = Session.commit

    def interrupt(session):
        if path.exists():
            raise SQLAlchemyError('Interrupted after file installation')
        return commit(session)

    with monkeypatch.context() as patch:
        patch.setattr(Session, 'commit', interrupt)
        assert action(client, 'generate', state, **request).status_code == 503
    witness = path.read_bytes(), path.stat().st_mtime_ns
    changed = ok(chapter_edit(client, state, 'Written later'))
    missing = action(client, 'generate', state, request_id=str(uuid4()), receipt_only=True)
    assert missing.status_code == 409 and missing.json()['detail']['code'] == 'report_generation_review'
    recovered = ok(action(client, 'generate', state, **request, receipt_only=True))
    assert recovered['revision'] == changed['revision'] + 1
    assert not recovered['live']['generated_current']
    assert recovered['live']['checked_generation_id'] == request['request_id']
    assert ok(action(client, 'generate', state, **request, receipt_only=True))['revision'] == recovered['revision']
    assert (path.read_bytes(), path.stat().st_mtime_ns) == witness


def test_independent_published_draft_can_return_to_prior_edition(lab):
    client = lab['client']
    original_path = original(lab)
    state = adopt(lab)
    prior = _stored(lab)
    name = prior.outputs[-1]['artifact']['file_name']
    new_name = prior.live['dl_number'] + ' Alternate Test Report_Rev_B.docx'
    data = {'expected_revision':state['revision']}
    files = {'file':(new_name, original_path.read_bytes())}
    review = ok(client.post(LIVE + '/import-preview', data=data, files=files))
    imported = ok(client.post(LIVE + '/import-report', data=dict(data, review=review['review']), files=files))
    assert imported['live']['file_name'] != name
    assert prior.live['draft_id'] != _stored(lab).live['draft_id']
    assert not any(version['can_compare'] for version in imported['live']['history'])
    assert compare_version(client, imported, state['revision']).status_code == 409
    restored = ok(action(client, 'restore-draft', imported, revision=state['revision']))
    current = _stored(lab)
    assert current.live['draft_id'] == prior.live['draft_id'] and current.base_source_id == prior.base_source_id
    assert restored['live']['file_name'] == name and not restored['live']['imported_revision']
    assert not restored['live']['generated_current']
    assert compare_version(client, restored, imported['revision']).status_code == 409
    assert ok(action(client, 'restore-draft', restored, revision=imported['revision']))['live']['imported_revision']


def test_migration_resolves_prior_installation_before_source_selection(lab, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError
    from sqlalchemy.orm import Session
    from tests.integration.test_incremental_report_save import group_edit, _gallery, FILES, sync
    client = lab['client']
    path = original(lab)
    old = path.read_bytes()
    state = sync(client)
    body = submit(snapshot(lab, group_edit(client, state, [_gallery(0, 'Setup')], FILES[:1])))
    commit = Session.commit

    def interrupt(session):
        if path.read_bytes() != old:
            raise SQLAlchemyError('Interrupted prior to migration')
        return commit(session)

    with monkeypatch.context() as patch:
        patch.setattr(Session, 'commit', interrupt)
        assert client.post(SAVE, json=body).json()['detail']['code'] == 'report_receipt_pending'
    installed = path.read_bytes()
    assert installed != old
    recovered = enter(client)
    assert recovered['live']['migration_required'] and recovered['revision'] == state['revision'] + 1
    current = adopt(lab)
    assert client.get(current['outputs'][-1]['download_url']).content == installed == path.read_bytes()


def test_internal_apply_signed_rows_has_no_external_side_effect(lab):
    from tests.integration.test_worksheet_adoption import command, adopt as apply_signed, CONFIRM, confirm
    client = lab['client']
    ok(client.post(CONFIRM, json=confirm()))
    path = original(lab)
    state = adopt(lab)
    path.unlink()
    request = command(client)
    assert ok(apply_signed(client, request))['saved'] == 1
    assert ok(apply_signed(client, request))['saved'] == 0
    assert not path.exists() and enter(client)['live']['file_name'] == state['live']['file_name']

def test_internal_basis_review_points_to_the_matrix_without_a_word_dependency(lab):
    from backend.infrastructure.storage.models_confirmed_matrix_authority import ConfirmedMatrixRowModel
    from tests.integration.test_worksheet_adoption import command, adopt as apply_signed, CONFIRM, confirm, PLAN

    client = lab['client']
    ok(client.post(CONFIRM, json=confirm()))
    path = original(lab)
    adopt(lab)
    ok(apply_signed(client, command(client)))
    path.unlink()
    before = ok(client.get(RECOVER))['rows'][0]
    assert before['decision']['outcome'] == 'pass'
    with lab['factory']() as session:
        session.get(ConfirmedMatrixRowModel, 'cmr-cmv-1-1').requirement = 'Changed acceptance criterion'
        session.commit()

    checked = ok(client.get(PLAN + '/check?matrix_id=cmv-1'))['drafts']
    for response in (checked, ok(client.get(RECOVER))):
        row = response['rows'][0]
        assert row['decision'] is None and row['word_state'] == 'conflict'
        assert 'Matrix' in row['word_reason'] and 'Word' not in row['word_reason']
        assert (row['result'], row['comment'], row['version']) == (
            before['result'], before['comment'], before['version'])
    assert not path.exists()


def test_missing_template_preserves_external_report_until_migration_is_available(lab):
    from tests.integration.test_live_report import official_report
    client = lab['client']
    from tests.integration.test_worksheet_adoption import _source
    path, _ = official_report(lab)
    path.write_bytes(_source())
    lab['template'].unlink(missing_ok=True)
    previous = enter(client)
    assert previous['live']['template_unavailable'] and previous['live']['migration_required']
    choice = dict(choice='project', file_name=path.name, sha256=sha256(path.read_bytes()).hexdigest())
    original = path.read_bytes()
    blocked = action(client, 'migration-preview', previous, **choice)
    assert blocked.status_code == 422 and 'template' in str(blocked.json()).lower()
    assert path.read_bytes() == original
    assert _stored(lab).revision == previous['revision']
    assert not list((lab['settings'].data_dir / 'report_authoring_assets').rglob('*.docx'))


def test_empty_equipment_does_not_discover_the_project_output(lab, monkeypatch):
    from backend.application.customer_report_source_resolver import CustomerReportSourceResolver
    def forbidden(*args):
        raise AssertionError('Equipment must not select a Word output')
    empty(lab)
    monkeypatch.setattr(CustomerReportSourceResolver, 'get_current_report', forbidden)
    client = lab['client']
    state = enter(client)
    url = BASE + '/working-copy/equipment'
    ok(client.get(url, params=dict(expected_revision=state['revision'])))

def test_browsing_a_template_does_not_change_submission_eligibility(lab):
    from backend.api import dependencies
    from backend.domain.report_authoring import ReportAuthoringConflict
    from tests.integration.test_live_report import edit as chapter_edit
    import pytest
    client = lab['client']
    empty(lab)
    public = lab['root'] / 'PublicProject'
    public.mkdir()
    state = enter(client)
    with lab['factory']() as session:
        workflow = dependencies._build_public_folder_workflow_service(session, lab['settings'],
            dependencies.ProjectOfficialWorkspaceRepository(session))
        assert workflow._report_submission('P1', public) is None
        ok(chapter_edit(client, state, 'New local purpose'))
        with pytest.raises(ReportAuthoringConflict):
            workflow._report_submission('P1', public)

def test_long_name_requires_explicit_choice_before_word_is_generated(lab, monkeypatch):
    from tests.integration import test_report_r3c_naming as names
    client = lab['client']
    monkeypatch.setattr(names, 'begin', enter)
    folder, state = names.prepare(lab, 'Product'*35)
    assert state['live']['filename_review'] and 'Product'*35 in state['live']['file_name']
    assert action(client, 'generate', state, request_id=str(uuid4())).status_code == 409
    assert not list(folder.iterdir())
    from tests.integration.test_report_save_dependencies import _text
    request = snapshot(lab, _text(client, state, 1, 'New text before choosing the output title.'))
    state = ok(client.post(SAVE, json=submit(request)))['state']
    assert state['live']['filename_review'] and b'New text before' in _body(client, state)
    assert not list(folder.iterdir())
    rejected = action(client, 'revision/preview', state, output_id=state['outputs'][-1]['output_id'])
    assert rejected.status_code == 409 and 'filename' in rejected.text
    named = ok(names.set_name(client, state, 'Agreed product Thermal Shock Testing'))
    assert not named['live']['filename_review']
    path = folder/named['live']['file_name']
    path.write_bytes(b'Manual file')
    assert action(client, 'generate', named, request_id=str(uuid4())).status_code == 409
    assert path.read_bytes() == b'Manual file'


def test_migration_never_commits_against_a_late_worksheet_edit(lab):
    client = lab['client']
    path = original(lab)
    word = path.read_bytes()
    before = enter(client)
    preview = ok(action(client, 'migration-preview', before, choice='retained'))
    row = edit(result='Keep this observation', comment='Pending', observation='',
               basis=ok(client.get(WORD))['basis'])
    ok(client.post(DRAFTS, json=row))
    assert action(client, 'adopt-internal', before, choice='retained', review=preview['review']).status_code == 409
    assert _stored(lab).revision == before['revision']
    assert adopt(lab)['live']['internal']
    assert ok(client.get(RECOVER))['rows'][0]['result'] == 'Keep this observation'
    assert path.read_bytes() == word

def test_rebound_directory_with_an_identical_target_requires_another_review(lab, monkeypatch):
    from dataclasses import replace
    from backend.application.report_authoring.live import LiveReports
    client = lab['client']
    path = original(lab)
    content = path.read_bytes()
    state = adopt(lab)
    checked = ok(action(client, 'inspect-output', state))
    folder = lab['root'] / 'Second location'
    folder.mkdir()
    destination = folder / path.name
    destination.write_bytes(content)
    witness = destination.stat().st_mtime_ns
    resolve = LiveReports._location

    def relocated(self, current, **options):
        return replace(resolve(self, current, **options), folder=folder, identity=[31, 32])

    monkeypatch.setattr(LiveReports, '_location', relocated)
    current = ok(action(client, 'inspect-output', state))
    assert current['sha256'] == checked['sha256'] and current['target_review'] != checked['target_review']
    blocked = action(client, 'generate', state, request_id=str(uuid4()), replace_sha256=current['sha256'],
                     target_review=checked['target_review'])
    assert blocked.status_code == 409 and blocked.json()['detail']['code'] == 'report_generation_review'
    assert destination.stat().st_mtime_ns == witness and path.read_bytes() == destination.read_bytes() == content


def test_unknown_installation_followed_by_external_edit_never_republishes(lab, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError
    from sqlalchemy.orm import Session
    client = lab['client']
    folder, _ = empty(lab)
    state = enter(client)
    checked = ok(action(client, 'inspect-output', state))
    request = dict(request_id=str(uuid4()), target_review=checked['target_review'])
    path = folder / checked['file_name']
    commit = Session.commit

    def interrupt(session):
        if path.exists():
            raise SQLAlchemyError('Interrupted after output installation')
        return commit(session)

    with monkeypatch.context() as patch:
        patch.setattr(Session, 'commit', interrupt)
        assert action(client, 'generate', state, **request).status_code == 503
    original_version = path.read_bytes()
    document = Document(path)
    document.add_paragraph('Manual revision after installation')
    document.save(path)
    manual = path.read_bytes()
    for _ in range(2):
        pending = action(client, 'generate', state, **request, receipt_only=True)
        assert pending.status_code == 409 and 'History' in pending.text
        assert path.read_bytes() == manual and _stored(lab).revision == state['revision']
    assert client.get(state['outputs'][-1]['download_url']).content == original_version
