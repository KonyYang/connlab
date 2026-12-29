"""Edit chapters before the first exclusive publication, then continue on the same file."""
from dataclasses import replace
from io import BytesIO

from docx import Document
import pytest
from tests.integration.test_live_report import lab, BASE, LIVE, empty, sync, ok, edit, docx_bytes


def action(client, state, name, **values):
    return client.post(LIVE + '/' + name, json=dict(expected_revision=state['revision'], **values))


def begin(client):
    return ok(action(client, sync(client), 'begin'))


def historical_picker(lab, monkeypatch, state):
    from backend.infrastructure.files import windows_project_folder_dialog as dialog
    from backend.infrastructure.storage.repositories.material_receipt import MaterialReceiptRepository
    library = lab['root'] / 'Historical library'
    library.mkdir()
    with lab['factory']() as session:
        MaterialReceiptRepository(session).configure(str(library))
    file = library / 'Earlier.docx'
    file.write_bytes(lab['client'].get(state['outputs'][-1]['download_url']).content)
    calls = []
    def choose(*args, **kwargs):
        calls.append(kwargs)
        return choose.file
    choose.file = file
    monkeypatch.setattr(dialog, '_pick_existing_path', choose)
    return choose, calls


def initialize(client, picked, confirm=False, **changes):
    from tests.integration.test_report_project_information import INFO
    state = picked['state']
    request = dict(mode=picked['mode'], initialize=True, expected_revision=state['revision'],
                   output_id=state['outputs'][-1]['output_id'], source_id=picked['source_id'],
                   preview_sha256=picked['preview']['preview_sha256'], selected=picked['selected'],
                   confirm_replace=confirm)
    return client.post(INFO + '/apply', json={**request, **changes})


def standard_preview(client, state):
    from tests.integration.test_report_project_information import INFO
    request = dict(mode='standard', initialize=True, expected_revision=state['revision'],
                   output_id=state['outputs'][-1]['output_id'])
    return request, client.post(INFO + '/preview', json=request)


def apply_standard(client, request, plan, *, confirm=False):
    from tests.integration.test_report_project_information import INFO
    return client.post(INFO + '/apply', json={**request, 'preview_sha256': plan['preview_sha256'],
                       'selected': plan['selected'], 'confirm_replace': confirm})


def test_imported_template_draft_survives_reentry_and_only_replaces_word_on_save(lab, monkeypatch):
    folder, _ = empty(lab)
    client = lab['client']
    current = ok(action(client, ok(edit(client, begin(client), 'Previously saved Word purpose')), 'create'))
    path = folder / current['live']['file_name']
    original = path.read_bytes()
    history = folder.parent / 'History' / 'Report'
    choose, _ = historical_picker(lab, monkeypatch, current)
    choose.file = lab['template']

    picked = ok(action(client, current, 'pick-source'))
    assert not picked['requires_confirmation']
    draft = ok(initialize(client, picked))
    assert draft['live']['status'] == 'preparing'
    assert draft['live']['replacement_pending']
    assert path.read_bytes() == original and not list(history.rglob('*.docx'))

    draft = ok(edit(client, sync(client), 'New purpose edited in the draft'))
    assert sync(client)['outputs'][-1] == draft['outputs'][-1]
    assert action(client, draft, 'create').status_code == 409
    assert path.read_bytes() == original and not list(history.rglob('*.docx'))
    assert sync(client)['revision'] == draft['revision']

    moved = path.with_suffix('.bak')
    path.rename(moved)
    unavailable = sync(client)
    assert unavailable['live']['replacement_pending'] and not unavailable['live']['can_create']
    assert unavailable['outputs'][-1] == draft['outputs'][-1]
    assert action(client, draft, 'create', replace_sha256=draft['live']['creation_replace_sha256']).status_code == 409
    assert not path.exists() and moved.read_bytes() == original
    moved.rename(path)

    saved = ok(action(client, draft, 'create', replace_sha256=draft['live']['creation_replace_sha256']))
    assert saved['live']['status'] == 'current'
    assert 'New purpose edited in the draft' in Document(path)._element.xml
    assert [copy.read_bytes() for copy in history.rglob('*.docx')] == [original]
    updated = ok(edit(client, saved, 'Normal edit after replacement'))
    assert updated['live']['status'] == 'current'
    assert 'Normal edit after replacement' in Document(path)._element.xml


def test_standard_initialization_skips_duplicate_versions_and_refreshes_changed_template(lab):
    folder, _ = empty(lab)
    client = lab['client']
    initial = begin(client)
    request, response = standard_preview(client, initial)
    plan = ok(response)
    assert plan['unchanged'] and not plan['requires_confirmation']
    assert ok(apply_standard(client, request, plan))['revision'] == initial['revision']
    template = Document(lab['template'])
    template.add_paragraph('Current approved template addition')
    template.save(lab['template'])
    assert apply_standard(client, request, plan).status_code == 409
    request, response = standard_preview(client, initial)
    plan = ok(response)
    assert not plan['unchanged'] and not plan['requires_confirmation']
    updated = ok(apply_standard(client, request, plan))
    assert len(updated['outputs']) == len(initial['outputs']) + 1
    assert not list(folder.iterdir())
    assert ok(standard_preview(client, updated)[1])['unchanged']


@pytest.mark.parametrize('published', [False, True])
def test_standard_import_retains_prior_content_in_draft_history(lab, published):
    folder, _ = empty(lab)
    client = lab['client']
    state = ok(edit(client, begin(client), 'My project observations'))
    if published:
        state = ok(action(client, state, 'create'))
    old = state['outputs'][-1]
    before = client.get(old['download_url']).content
    request, response = standard_preview(client, state)
    plan = ok(response)
    assert not plan['requires_confirmation'] and not plan['unchanged']
    updated = ok(apply_standard(client, request, plan))
    assert updated['live']['status'] == 'preparing'
    if published:
        assert (folder / state['live']['file_name']).read_bytes() == before
    else:
        assert not list(folder.iterdir())
    restored = ok(action(client, updated, 'restore', output_id=old['output_id']))
    assert client.get(restored['outputs'][-1]['download_url']).content == before


@pytest.mark.parametrize('mode', ['standard', 'similar'])
def test_replacement_word_preview_opens_proposed_content_without_publishing(lab, monkeypatch, mode):
    from io import BytesIO
    from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets
    folder, _ = empty(lab)
    client = lab['client']
    state = ok(edit(client, begin(client), 'Saved manual chapter'))
    state = ok(action(client, state, 'create'))
    path = folder / state['live']['file_name']
    before = path.read_bytes()
    choose, _ = historical_picker(lab, monkeypatch, state)
    approved = Document(lab['template'])
    approved.add_paragraph('Proposed template appendix')
    approved.save(lab['template'])
    approved_bytes = lab['template'].read_bytes()
    if mode == 'standard':
        choose.file = lab['template']
    else:
        choose.file.write_bytes(docx_bytes())
    picked = ok(action(client, state, 'pick-source'))
    assert picked['mode'] == mode and not picked['requires_confirmation']
    retained = picked['state']
    request = dict(mode=mode, expected_revision=retained['revision'],
                   output_id=retained['outputs'][-1]['output_id'], source_id=picked['source_id'],
                   preview_sha256=picked['preview']['preview_sha256'])
    opened = []
    monkeypatch.setattr(ReportAuthoringAssets, 'open_preview', lambda self, pid, artifact, data: opened.append((artifact, data)))
    assert ok(client.post(LIVE + '/preview-template', json=request)) == {'status': 'opened'}
    artifact, content = opened[0]
    assert artifact.file_name == path.name
    doc = Document(BytesIO(content))
    assert 'Proposed template appendix' in doc._element.xml
    assert 'Saved manual chapter' not in doc._element.xml
    assert path.read_bytes() == before
    assert sync(client)['revision'] == retained['revision']
    assert list(folder.iterdir()) == [path]
    assert not list((folder.parent / 'History' / 'Report').rglob('*.docx'))

    approved.add_paragraph('Template changed after preview')
    approved.save(lab['template'])
    assert client.post(LIVE + '/preview-template', json=request).status_code == 409
    assert len(opened) == 1 and path.read_bytes() == before
    lab['template'].write_bytes(approved_bytes)
    draft = ok(initialize(client, picked))
    confirmed = ok(action(client, draft, 'create', replace_sha256=draft['live']['creation_replace_sha256']))
    assert confirmed['live']['file_name'] == path.name
    assert Document(path)._element.xml == doc._element.xml
    assert any(copy.read_bytes() == before for copy in (folder.parent / 'History' / 'Report').rglob('*.docx'))


def test_standard_unavailable_template_preserves_report(lab):
    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    lab['template'].rename(lab['template'].with_suffix('.offline'))
    _, response = standard_preview(client, state)
    assert response.status_code in (422, 503)
    assert 'Settings' in response.json()['detail']
    assert sync(client)['revision'] == state['revision']
    assert not list(folder.iterdir())


def test_picker_opens_template_folder_and_reuses_exact_source_without_publishing(lab, monkeypatch):
    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    choose, calls = historical_picker(lab, monkeypatch, state)
    original = choose.file
    before = original.read_bytes()
    choose.file = None
    assert ok(action(client, state, 'pick-source')) is None
    assert calls[-1]['initial_directory'] == lab['template'].parent
    assert calls[-1]['file_filter'][1] == '*.docx'
    assert sync(client)['revision'] == state['revision']
    choose.file = original
    first = ok(action(client, state, 'pick-source'))
    assert first['mode'] == 'similar' and not first['requires_confirmation']
    choose.file = original.with_name('Other.docx')
    choose.file.write_bytes(before)
    other = ok(action(client, first['state'], 'pick-source'))
    choose.file = original
    picked = ok(action(client, other['state'], 'pick-source'))
    assert len({first['source_id'], other['source_id'], picked['source_id']}) == 3
    assert picked['state']['revision'] == state['revision']
    assert all(pick['state']['sources'] == state['sources'] for pick in (first, other, picked))
    assert initialize(client, first).status_code in (404, 409)
    assert initialize(client, picked, selected=['unreviewed']).status_code in (409, 422)
    updated = ok(initialize(client, picked))
    assert updated['live']['status'] == 'preparing'
    assert updated['base_source_id'] != picked['source_id']
    assert all(source['source_id'] != picked['source_id'] for source in updated['sources'])
    assert not list(folder.iterdir()) and original.read_bytes() == before
    again = ok(action(client, updated, 'pick-source'))
    assert not again['requires_confirmation']
    assert ok(initialize(client, again))['live']['status'] == 'preparing'


def test_picker_can_reset_to_approved_template_after_historical_import(lab, monkeypatch):
    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    choose, _ = historical_picker(lab, monkeypatch, state)
    approved = lab['template']
    original = approved.read_bytes()
    initial = state['outputs'][-1]['evidence']['project_information']['template_origin']
    assert initial == {'file_name': approved.name, 'directory': str(approved.parent)}
    choose.file = approved
    standard = ok(action(client, state, 'pick-source'))
    assert standard['mode'] == 'standard' and standard['source_id'] is None and standard['unchanged']
    historical = approved.parent / 'Earlier model.docx'
    historical.write_bytes(docx_bytes())
    choose.file = historical
    state = ok(initialize(client, ok(action(client, state, 'pick-source'))))
    imported = sync(client)['outputs'][-1]['evidence']['project_information']['template_origin']
    assert imported == {'file_name': historical.name, 'directory': None}
    choose.file = approved
    reset = ok(action(client, state, 'pick-source'))
    assert reset['mode'] == 'standard' and not reset['unchanged'] and not reset['requires_confirmation']
    result = ok(initialize(client, reset))
    assert result['outputs'][-1]['evidence']['project_information']['template_origin'] == initial
    assert result['live']['status'] == 'preparing' and not list(folder.iterdir())
    assert ok(action(client, result, 'pick-source'))['unchanged']
    assert approved.read_bytes() == original


def test_template_equipment_replacement_is_reviewed_and_retained_without_writing_word(lab, monkeypatch):
    from backend.infrastructure.office.test_report_document_gateway import TestReportDocumentGateway

    monkeypatch.setattr(lab['writer'], 'synchronize_equipment_list',
                        TestReportDocumentGateway().synchronize_equipment_list, raising=False)
    folder, local = empty(lab)
    client = lab['client']
    state = begin(client)
    choose, _ = historical_picker(lab, monkeypatch, state)
    historical = Document(BytesIO(docx_bytes('DL-2026-01-601')))
    historical.add_paragraph('Unrelated equipment DG-Q-0777')
    historical.add_paragraph('7. EQUIPMENTS')
    table = historical.add_table(rows=1, cols=5)
    for cell, title in zip(table.rows[0].cells, ('Item', 'Manufacturer', 'ID Number', 'Last Cal.', 'Cal. Due')):
        cell.text = title

    def write_history(*ids):
        for row in list(table.rows[1:]):
            table._tbl.remove(row._tr)
        for identifier in ids:
            for cell, value in zip(table.add_row().cells, ('Old instrument', 'Old brand', identifier, '2024', '2025-07')):
                cell.text = value
        historical.save(choose.file)

    def write_selection(identifier):
        selection = Document()
        selection.add_paragraph(identifier)
        selection.save(local / 'EquipmentID.docx')

    def seed(current):
        return ok(client.get(BASE + '/working-copy/equipment', params={'expected_revision': current['revision']}))

    write_selection('DG-L-0001')
    write_history('q-0042', 'DG-Q-0042', 'DG-L-0003', 'invalid')
    historical_before = choose.file.read_bytes()
    picked = ok(action(client, state, 'pick-source'))
    assert picked['preview']['equipment'] == {
        'current_ids': ['DG-L-0001'], 'imported_ids': ['DG-Q-0042', 'DG-L-0003']}
    assert initialize(client, picked).status_code == 409
    assert sync(client)['outputs'] == picked['state']['outputs']
    assert seed(sync(client)) == {'ids': ['DG-L-0001']}

    write_selection('DG-L-0004')
    assert initialize(client, picked, confirm_equipment_replace=True).status_code == 409
    picked = ok(action(client, sync(client), 'pick-source'))
    assert picked['preview']['equipment']['current_ids'] == ['DG-L-0004']
    state = ok(initialize(client, picked, confirm_equipment_replace=True))
    assert seed(sync(client)) == {'ids': ['DG-Q-0042', 'DG-L-0003']}
    output = state['outputs'][-1]
    prepared = Document(BytesIO(client.get(output['download_url']).content))
    assert 'Old instrument' not in prepared.element.body.xml
    assert 'DG-Q-0042' not in prepared.element.body.xml
    assert not list(folder.iterdir())
    assert choose.file.read_bytes() == historical_before

    picked = ok(action(client, state, 'pick-source'))
    assert picked['preview']['equipment']['current_ids'] == picked['preview']['equipment']['imported_ids']
    state = ok(initialize(client, picked))
    assert seed(state) == {'ids': ['DG-Q-0042', 'DG-L-0003']}

    write_history('missing id', 'DG-Q-XXXX')
    picked = ok(action(client, state, 'pick-source'))
    assert picked['preview']['equipment']['imported_ids'] == []
    state = ok(initialize(client, picked))
    assert seed(state) == {'ids': ['DG-Q-0042', 'DG-L-0003']}
    choose.file = lab['template']
    picked = ok(action(client, state, 'pick-source'))
    assert picked['preview']['equipment']['imported_ids'] == []
    state = ok(initialize(client, picked))
    assert seed(state) == {'ids': ['DG-Q-0042', 'DG-L-0003']}
    assert not list(folder.iterdir())

    saved = ok(action(client, state, 'create'))
    path = folder / saved['live']['file_name']
    assert 'DG-Q-0042' not in Document(path).element.body.xml
    assert seed(sync(client)) == {'ids': ['DG-Q-0042', 'DG-L-0003']}
    cleared = ok(client.post(BASE + '/working-copy/equipment', data={
        'expected_revision': saved['revision'], 'expected_sha256': saved['outputs'][-1]['artifact']['sha256'],
        'report_ids': '[]',
    }))
    assert seed(cleared) == {'ids': []}
    document = Document(path)
    table = next(table for table in document.tables if [cell.text for cell in table.rows[0].cells]
                 == ['Item', 'Manufacturer', 'ID Number', 'Last Cal.', 'Cal. Due'])
    table.add_row().cells[2].text = 'q-0048'
    document.save(path)
    reopened = sync(client)
    picked = ok(action(client, reopened, 'pick-source'))
    assert picked['preview']['equipment'] == {'current_ids': ['DG-Q-0048'], 'imported_ids': []}


def test_create_replaces_verified_same_name_only_with_exact_confirmation(lab, monkeypatch):
    from backend.infrastructure.office.report_authoring import live_files
    folder, _ = empty(lab)
    client = lab['client']
    state = ok(edit(client, begin(client), 'Reviewed new purpose'))
    path = folder / state['live']['file_name']
    path.write_bytes(docx_bytes('DL-2026-05-002'))
    assert not sync(client)['live']['can_create']
    original = docx_bytes()
    path.write_bytes(original)
    collision = sync(client)
    assert collision['live']['can_create']
    replacement = collision['live']['creation_replace_sha256']
    assert action(client, collision, 'create').status_code == 409
    assert path.read_bytes() == original
    doc = Document(path)
    doc.add_paragraph('Saved after confirmation was displayed')
    doc.save(path)
    changed = path.read_bytes()
    assert action(client, collision, 'create', replace_sha256=replacement).status_code == 409
    assert path.read_bytes() == changed
    collision = sync(client)
    with monkeypatch.context() as patch:
        def fail_archive(*args):
            raise PermissionError('Test history folder is unavailable.')
        patch.setattr(live_files, '_retain', fail_archive)
        refused = action(client, collision, 'create', replace_sha256=collision['live']['creation_replace_sha256'])
        assert refused.status_code in (409, 503)
    assert sync(client)['revision'] == collision['revision']
    assert path.read_bytes() == changed
    created = ok(action(client, collision, 'create',
                        replace_sha256=collision['live']['creation_replace_sha256']))
    assert created['live']['status'] == 'current'
    assert list(folder.iterdir()) == [path]
    assert 'Reviewed new purpose' in Document(path)._element.xml
    assert any(copy.read_bytes() == changed for copy in (folder.parent / 'History' / 'Report').rglob('*.docx'))
    previous = next(item for item in created['outputs'] if item.get('live_reason') == 'Previous project report')
    assert client.get(previous['download_url']).content == changed


@pytest.mark.parametrize('published', [False, True])
def test_history_initialization_protects_edits_and_checks_word_again(lab, monkeypatch, published):
    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    choose, _ = historical_picker(lab, monkeypatch, state)
    edited = ok(edit(client, state, 'Preserve my manual Purpose'))
    if published:
        edited = ok(action(client, edited, 'create'))
        historical = choose.file
        choose.file = folder / edited['live']['file_name']
        assert action(client, edited, 'pick-source').status_code == 422
        choose.file = historical
    version = edited['outputs'][-1]['output_id']
    before = client.get(edited['outputs'][-1]['download_url']).content
    picked = ok(action(client, edited, 'pick-source'))
    assert not picked['requires_confirmation']
    updated = ok(initialize(client, picked))
    if published:
        path = folder / edited['live']['file_name']
        assert path.read_bytes() == before
        old_confirmation = updated['live']['creation_replace_sha256']
        changed = Document(path)
        changed.add_paragraph('New external edit')
        changed.save(path)
        external = path.read_bytes()
        assert action(client, updated, 'create', replace_sha256=old_confirmation).status_code == 409
        assert 'New external edit' in Document(path)._element.xml
        refreshed = sync(client)
        assert refreshed['outputs'][-1] == updated['outputs'][-1]
        assert refreshed['live']['replacement_changed']
        assert refreshed['live']['creation_replace_sha256'] != old_confirmation
        saved = ok(action(client, refreshed, 'create', replace_sha256=refreshed['live']['creation_replace_sha256']))
        assert external in [copy.read_bytes() for copy in (folder.parent / 'History' / 'Report').rglob('*.docx')]
    else:
        saved = updated
    restored = ok(action(client, saved, 'restore', output_id=version))
    assert client.get(restored['outputs'][-1]['download_url']).content == before


def test_picker_rejects_invalid_files_and_new_project_candidate(lab, monkeypatch):
    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    choose, _ = historical_picker(lab, monkeypatch, state)
    original = choose.file
    choose.file = original.with_suffix('.docm')
    choose.file.write_bytes(original.read_bytes())
    assert action(client, state, 'pick-source').status_code == 422
    choose.file = original
    picked = ok(action(client, state, 'pick-source'))
    existing = folder / 'Existing report.docx'
    existing.write_bytes(docx_bytes())
    assert initialize(client, picked).status_code == 409
    assert sync(client)['outputs'][-1]['output_id'] == state['outputs'][-1]['output_id']


def test_picker_does_not_lock_project_or_replace_edits_made_while_choosing(lab, monkeypatch):
    from backend.infrastructure.files import windows_project_folder_dialog as dialog
    empty(lab)
    client = lab['client']
    state = begin(client)
    choose, _ = historical_picker(lab, monkeypatch, state)
    def during_dialog(*args, **kwargs):
        ok(edit(client, state, 'New edit from a second window'))
        return choose.file
    monkeypatch.setattr(dialog, '_pick_existing_path', during_dialog)
    assert action(client, state, 'pick-source').status_code == 409
    assert sync(client)['revision'] == state['revision'] + 1


def test_picker_preserves_saved_project_purpose_in_imported_draft(lab, monkeypatch):
    from io import BytesIO
    empty(lab)
    client = lab['client']
    purpose = 'Review the first production lot.'
    ok(client.put('/api/projects/P1/report-workspace/purpose', json=dict(expected_revision=0, text=purpose)))
    state = begin(client)
    historical_picker(lab, monkeypatch, state)
    picked = ok(action(client, state, 'pick-source'))
    assert not picked['requires_confirmation']
    updated = ok(initialize(client, picked))
    document = Document(BytesIO(client.get(updated['outputs'][-1]['download_url']).content))
    assert purpose in document._element.xml


def test_historical_initialization_rechecks_template_after_selection(lab, monkeypatch):
    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    historical_picker(lab, monkeypatch, state)
    picked = ok(action(client, state, 'pick-source'))
    template = Document(lab['template'])
    template.add_paragraph('Revised while choosing the source')
    template.save(lab['template'])
    assert initialize(client, picked).status_code == 409
    assert sync(client)['outputs'][-1]['output_id'] == state['outputs'][-1]['output_id']
    assert not list(folder.iterdir())


def test_first_entry_edits_survive_reentry_and_publish_exactly_once(lab):
    folder, _ = empty(lab)
    client = lab['client']
    initial = begin(client)
    assert initial['live']['status'] == 'preparing' and initial['live']['can_create']
    assert initial['live']['file_name'].endswith('Report_Rev_A.docx')
    assert ok(action(client, initial, 'begin'))['revision'] == initial['revision']
    changed = ok(edit(client, initial, 'Purpose before publication'))
    resumed = sync(client)
    assert resumed['revision'] == changed['revision']
    assert resumed['live']['status'] == 'preparing'
    assert not list(folder.iterdir())
    assert action(client, initial, 'create').status_code == 409
    assert action(client, resumed, 'migrate').status_code == 409
    assert action(client, resumed, 'backup').status_code == 409
    assert client.post(BASE+'/outputs/'+resumed['outputs'][-1]['output_id']+'/open').status_code == 409
    expected = client.get(resumed['outputs'][-1]['download_url']).content
    created = ok(action(client, resumed, 'create'))
    path = folder / initial['live']['file_name']
    assert created['live']['status'] == 'current'
    assert list(folder.iterdir()) == [path] and path.read_bytes() == expected
    assert 'Purpose before publication' in Document(path)._element.xml
    assert action(client, created, 'create').status_code == 409
    ok(edit(client, created, 'Purpose after publication'))
    assert 'Purpose after publication' in Document(path)._element.xml


def test_first_header_seeds_planned_dates_and_default_roles_then_saves_actuals(lab, monkeypatch):
    from backend.application.local_identity_service import LocalProfileService
    from backend.infrastructure.storage.local_identity_store import LocalProfileStore
    from backend.infrastructure.storage.repositories import ProjectBasicInformationRepository
    from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
    from tests.unit.report_authoring.test_word_headers import form

    folder, _ = empty(lab)
    LocalProfileService(LocalProfileStore(lab['settings'].data_dir / 'local_profile.sqlite3')).save(
        'Local Engineer', 'Lab Test Technician')
    template = Document(lab['template'])
    first_page = template.sections[0].first_page_header
    for table in first_page.tables:
        table._tbl.getparent().remove(table._tbl)
    placeholders = form(first_page, 'WW-XXXX-YY-ZZZ')
    for row, column, text in ((1, 1, 'DDMMMYYYY'), (1, 2, 'DDMMMYYYY-DDMMMYYYY'),
                              (1, 3, 'Name(s)'), (3, 0, 'NAME'),
                              (3, 1, 'PRODUCT NAME/TEST DESCRIPTION ')):
        placeholders.cell(row, column).text = text
    template.save(lab['template'])
    basic = lab['basic']

    def confirm(version, requestor, leader='Project Leader'):
        with lab['factory']() as session:
            ProjectBasicInformationRepository(session).create_confirmed(replace(
                basic, record_id=f'basic-{version}', version=version,
                values={**basic.values, 'project_leader': leader, 'requestor_email': requestor}))
            session.commit()

    confirm(2, 'owner@example.test')

    client = lab['client']
    state = begin(client)

    def header(state):
        url = BASE + f"/outputs/{state['outputs'][-1]['output_id']}/chapters"
        return url, ok(client.get(url, params={'expected_revision': state['revision']}))['chapters'][0]

    url, chapter = header(state)
    fields = {b['field_key']: b for b in chapter['blocks'] if b['header_area'] == 'first'}
    assert chapter['header']['schedule'] == {'start': '2026-06-01', 'end': '2026-06-10', 'report_date': '2026-06-12'}
    assert chapter['header']['approver'] == {'name': 'Gentle Zeng', 'title': 'Lab Manager'}
    assert fields['tested_by']['text'] == fields['prepared_by']['text'] == 'Project Leader'
    assert fields['approved_by']['text'] == 'Gentle Zeng'
    assert fields['approved_title']['text'] == 'Lab Manager'
    assert fields['prepared_title']['text'] == 'Lab Test Technician'
    assert fields['dates_tested']['text'] == '01/Jun/2026 to 10/Jun/2026'
    assert fields['report_date']['text'] == '12/Jun/2026'
    assert fields['title']['text'] == 'Latest Connector Qualification Testing'
    assert fields['requestor']['text'] == 'owner@example.test'
    request = {'expected_revision': state['revision'], 'chapter_id': chapter['id'],
        'header_source_sha256': chapter['header']['source_sha256'], 'edits': [
            {'id': fields['tested_by']['id'], 'text': 'Project Leader, Second Engineer'},
            {'id': fields['dates_tested']['id'], 'text': '02/Jun/2026 to 11/Jun/2026'},
            {'id': fields['report_date']['id'], 'text': '13/Jun/2026'},
            {'id': fields['title']['id'], 'text': 'Title for current Word only'},
            {'id': fields['requestor']['id'], 'text': ''},
        ]}
    persist = ReportAuthoringRepository.save_with_file

    def confirm_before_draft_commit(*args, **kwargs):
        confirm(3, 'confirmed-owner@example.test', leader='Updated Project Leader')
        return persist(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(ReportAuthoringRepository, 'save_with_file', confirm_before_draft_commit)
        written = ok(client.post(url, json=request))
    state = sync(client)
    assert state['revision'] == written['revision']
    _, resumed = header(state)
    assert resumed['header']['schedule'] == chapter['header']['schedule']
    assert resumed['header']['project']['requestor'] == 'confirmed-owner@example.test'
    assert state['live']['file_name'] == 'DL-2026-05-001 Latest Connector Qualification Testing Report_Rev_A.docx'
    assert not list(folder.iterdir())
    state = ok(action(client, state, 'create', creation_review=state['live']['creation_review']))
    published = Document(folder / state['live']['file_name']).sections[0].first_page_header.tables[0]
    assert [published.cell(1, i).text for i in range(1, 4)] == [
        '13/Jun/2026', '02/Jun/2026 to 11/Jun/2026', 'Project Leader, Second Engineer']
    assert published.cell(3, 0).text == ''
    assert published.cell(3, 1).text == 'Title for current Word only'
    assert published.cell(3, 2)._tc.xpath('./w:sdt/w:sdtContent/w:p/w:r/w:t')[0].text == 'Lab Test Technician'


def test_new_project_file_during_preparation_requires_explicit_choice(lab):
    folder, _ = empty(lab)
    client = lab['client']
    state = ok(edit(client, begin(client), 'Keep my earlier wording'))
    version = state['outputs'][-1]['output_id']
    incoming = folder / 'Existing report.docx'
    incoming.write_bytes(docx_bytes())
    before = incoming.read_bytes()
    same = sync(client)
    assert same['live']['status'] == 'preparing' and not same['live']['can_create']
    assert action(client, same, 'create').status_code == 409
    row = next(i for i in ok(client.get(BASE+'/report-candidates?scope=project'))['items']
               if i['file_name'] == incoming.name)
    source = ok(client.post(BASE+'/report-candidates/retain', json=dict(scope='project',
                candidate_id=row['candidate_id'], expected_revision=same['revision'])))
    selection = dict(source_id=source['source_id'], expected_revision=source['revision'])
    assert client.post(BASE+'/base', json=selection).status_code == 409
    attached = ok(client.post(BASE+'/base', json={**selection, 'confirm_replace':True}))
    assert attached['live']['status'] == 'current' and attached['live']['file_name'] == incoming.name
    assert incoming.read_bytes() == before and list(folder.iterdir()) == [incoming]
    ok(action(client, attached, 'restore', output_id=version))
    assert 'Keep my earlier wording' in Document(incoming)._element.xml


def test_preparation_restore_and_preview_never_publish(lab, monkeypatch):
    from backend.infrastructure.files.report_authoring_assets import ReportAuthoringAssets
    folder, _ = empty(lab)
    client = lab['client']
    first = begin(client)
    second = ok(edit(client, first, 'Retained edit'))
    opened = []
    monkeypatch.setattr(ReportAuthoringAssets, 'open_preview', lambda self,p,a,data: opened.append((a.file_name, data)))
    ok(action(client, second, 'preview', output_id=second['outputs'][-1]['output_id']))
    assert opened[0][0] == second['live']['file_name']
    assert opened[0][1] == client.get(second['outputs'][-1]['download_url']).content
    restored = ok(action(client, second, 'restore', output_id=first['outputs'][-1]['output_id']))
    assert restored['live']['status'] == 'preparing'
    assert restored['outputs'][-1]['artifact']['sha256'] == first['outputs'][-1]['artifact']['sha256']
    assert not list(folder.iterdir())


def test_first_entry_does_not_mask_existing_or_unavailable_project(lab):
    client = lab['client']
    assert action(client, sync(client), 'begin').status_code == 409
    folder, _ = empty(lab)
    state = sync(client)
    existing = folder / 'Report.docx'
    existing.write_bytes(docx_bytes())
    assert action(client, state, 'begin').status_code == 409
    assert sync(client)['live']['file_name'] == existing.name
    assert list(folder.iterdir()) == [existing]


def test_template_drift_needs_fresh_confirmation_and_preserves_edited_bytes(lab):
    folder, _ = empty(lab)
    client = lab['client']
    state = ok(edit(client, begin(client), 'Do not regenerate this text'))
    expected = client.get(state['outputs'][-1]['download_url']).content
    template = Document(lab['template'])
    template.add_paragraph('New template content')
    template.save(lab['template'])
    assert action(client, state, 'create').status_code == 409
    review = sync(client)['live']['creation_review']
    assert review
    template.add_paragraph('Another change')
    template.save(lab['template'])
    assert action(client, state, 'create', creation_review=review).status_code == 409
    assert not list(folder.iterdir())
    latest = sync(client)
    created = ok(action(client, latest, 'create', creation_review=latest['live']['creation_review']))
    assert (folder / created['live']['file_name']).read_bytes() == expected


@pytest.mark.parametrize('mode', ['standard', 'update'])
def test_restoring_earlier_edits_reviews_their_own_inputs_before_creation(lab, mode):
    from tests.integration.test_report_project_information import INFO, set_confirmed
    folder, _ = empty(lab)
    client = lab['client']
    state = ok(edit(client, begin(client), 'Earlier wording'))
    original = state['outputs'][-1]['output_id']
    if mode == 'standard':
        template = Document(lab['template'])
        template.add_paragraph('Revised template')
        template.save(lab['template'])
    else:
        set_confirmed(lab, False)
    request = dict(mode=mode, expected_revision=state['revision'], output_id=original)
    plan = ok(client.post(INFO + '/preview', json=request))
    selected = [item['id'] for item in plan['changes'] if item['default']]
    current = ok(client.post(INFO + '/apply', json=dict(**request, selected=selected,
                 confirm_replace=mode == 'standard', preview_sha256=plan['preview_sha256'])))
    assert not current['live']['creation_review']
    restored = ok(action(client, current, 'restore', output_id=original))
    assert action(client, restored, 'create').status_code == 409
    assert not list(folder.iterdir())
    again = ok(action(client, restored, 'restore', output_id=restored['outputs'][-1]['output_id']))
    assert again['live']['creation_review']
    ok(action(client, again, 'create', creation_review=again['live']['creation_review']))


def test_browsing_alone_does_not_change_submission_but_prepared_edits_need_creation(lab):
    from backend.api import dependencies as deps
    from backend.domain.report_authoring import ReportAuthoringConflict
    from tests.integration.test_live_report_delivery import customer_request
    folder, _ = empty(lab)
    public = lab['root'] / 'PublicProject'
    public.mkdir()
    client = lab['client']
    state = begin(client)
    with lab['factory']() as session:
        service = deps._build_public_folder_workflow_service(session, lab['settings'],
            deps.ProjectOfficialWorkspaceRepository(session))
        assert service._report_submission('P1', public) is None
        edited = ok(edit(client, state, 'Entered before creation'))
        with pytest.raises(ReportAuthoringConflict):
            service._report_submission('P1', public)
    assert not ok(client.get(BASE+'/delivery'))['can_save']
    assert client.post(BASE+'/customer/generate', json=customer_request(edited)).status_code == 409
    assert not list(folder.iterdir())


def test_local_original_replaces_only_prepared_content_until_create(lab):
    from tests.integration.test_report_authoring_api import upload
    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    data = docx_bytes()
    uploaded = ok(upload(lab, revision=state['revision'], content=data))
    choice = dict(source_id=uploaded['sources'][-1]['source_id'], expected_revision=uploaded['revision'])
    assert client.post(BASE+'/base', json=choice).status_code == 409
    chosen = ok(client.post(BASE+'/base', json={**choice, 'confirm_replace':True}))
    assert chosen['live']['status'] == 'preparing' and not list(folder.iterdir())
    created = ok(action(client, chosen, 'create'))
    assert (folder / created['live']['file_name']).read_bytes() == data


def test_same_name_confirmation_expires_on_target_rename_without_sync_baseline(lab):
    import json
    from sqlalchemy import update
    from backend.infrastructure.storage.models import ProjectBasicInformationRecordModel
    from tests.integration.test_report_authoring_api import upload
    folder, _ = empty(lab)
    client = lab['client']
    initial = begin(client)
    uploaded = ok(upload(lab, revision=initial['revision'], content=docx_bytes()))
    current = ok(client.post(BASE + '/base', json={
        'source_id': uploaded['sources'][-1]['source_id'], 'expected_revision': uploaded['revision'],
        'confirm_replace': True}))
    path = folder / current['live']['file_name']
    existing = docx_bytes()
    path.write_bytes(existing)
    old = sync(client)
    assert not old['live']['creation_review']
    with lab['factory']() as session:
        values = {**lab['basic'].values, 'product_description': 'Updated product'}
        session.execute(update(ProjectBasicInformationRecordModel).values(values_json=json.dumps(values)))
        session.commit()
    target = folder / sync(client)['live']['file_name']
    assert target != path
    path.rename(target)
    refused = action(client, old, 'create', replace_sha256=old['live']['creation_replace_sha256'])
    assert refused.status_code == 409
    assert target.read_bytes() == existing and not path.exists()
    assert sync(client)['revision'] == old['revision']


def test_prepared_step_evidence_counts_only_after_project_word_exists(lab):
    from tests.integration.test_report_authoring_api import upload
    from tests.integration.test_report_delivery_api import apply_review_batch
    from tests.integration.test_report_preparation_coverage import confirm_cr
    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    for index in range(2):
        state = ok(upload(lab, role='cr', revision=state['revision'], name=f'CR{index}.csv',
                          content=f'SN,V,I\nSN{index+1},{50+10*index},100\n'.encode()))
        state = confirm_cr(lab, state, step_index=index, outcome='pass')
    state = apply_review_batch(lab, state, state['results'])
    assert not list(folder.iterdir())
    assert not any(row['applied_result_ids'] for row in ok(client.get(BASE+'/coverage'))['rows'])
    state = ok(action(client, state, 'create'))
    assert ok(client.get(BASE+'/coverage'))['complete']
    request, response = standard_preview(client, state)
    draft = ok(apply_standard(client, request, ok(response)))
    assert ok(client.get(BASE+'/coverage'))['complete']
    ok(action(client, draft, 'create', replace_sha256=draft['live']['creation_replace_sha256']))
    assert not ok(client.get(BASE+'/coverage'))['complete']


def test_explicit_legacy_selection_during_preparation_checks_original_again_at_creation(lab):
    folder, _ = empty(lab)
    client = lab['client']
    state = begin(client)
    original = folder / 'DL-2026-05-001 Internal Report_Draft.docx'
    data = docx_bytes()
    original.write_bytes(data)
    row = next(i for i in ok(client.get(BASE+'/report-candidates?scope=project'))['items']
               if i['file_name'] == original.name)
    source = ok(client.post(BASE+'/report-candidates/retain', json=dict(scope='project',
                candidate_id=row['candidate_id'], expected_revision=state['revision'])))
    chosen = ok(client.post(BASE+'/base', json=dict(source_id=source['source_id'],
                expected_revision=source['revision'], confirm_replace=True)))
    assert chosen['live']['selected_legacy'] is True
    assert chosen['live']['can_create'] and list(folder.iterdir()) == [original]
    changed = Document(original)
    changed.add_paragraph('Later Word edit')
    changed.save(original)
    assert action(client, chosen, 'create').status_code == 409
    assert 'Later Word edit' in Document(original)._element.xml
    original.write_bytes(data)
    created = ok(action(client, chosen, 'create'))
    assert (folder / created['live']['file_name']).read_bytes() == original.read_bytes() == data


def test_first_entry_builds_one_set_of_matrix_tables_and_reuses_the_pending_draft(lab, monkeypatch):
    from backend.infrastructure.office import test_report_document_gateway as tables

    folder, _ = empty(lab)
    client = lab['client']
    built = []
    original = tables._fill_test_description_table

    def fill(table, report, **kwargs):
        built.append(report.confirmed_matrix_id)
        return original(table, report, **kwargs)

    monkeypatch.setattr(tables, '_fill_test_description_table', fill)
    prepared = begin(client)
    restored = begin(client)
    assert restored['revision'] == prepared['revision']
    assert len(prepared['outputs']) == 1 and not list(folder.iterdir())
    assert built == [prepared['context']['matrix_id']]


def test_first_entry_rechecks_the_template_after_building_tables(lab, monkeypatch):
    from backend.infrastructure.office import test_report_document_gateway as tables

    folder, _ = empty(lab)
    client = lab['client']
    state = sync(client)
    original = tables._fill_test_description_table

    def change_template(table, report, **kwargs):
        original(table, report, **kwargs)
        monkeypatch.setattr(tables, '_fill_test_description_table', original)
        template = Document(lab['template'])
        template.add_paragraph('External template revision')
        template.save(lab['template'])

    monkeypatch.setattr(tables, '_fill_test_description_table', change_template)
    assert action(client, state, 'begin').status_code == 409
    assert not sync(client)['outputs'] and not list(folder.iterdir())
