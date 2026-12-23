"""Create and bind a new formal Word revision without changing the previous report."""
from dataclasses import replace
from io import BytesIO
from urllib.parse import unquote
from zipfile import ZipFile

from docx import Document
import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.api import dependencies as deps
from backend.application.public_folder_workflow_service import PublicFolderWorkflowState
from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles
from backend.infrastructure.storage.repositories.public_folder_workflow import PublicFolderWorkflowRepository
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_customer_download_content_api import WordBoundary

from tests.integration.test_live_report import BASE, LIVE, lab, official_report, ok, sync
from tests.unit.report_authoring.test_word_headers import form


@pytest.fixture
def project_revision(lab):
    return _project_revision(lab)


@pytest.fixture
def initial_release_draft(lab):
    return _project_revision(lab, description='Initial draft - not released', revision_date='',
                             report_date='01/Dec/2026')


def _project_revision(lab, *, description='Original Release', revision_date='31/Aug/2025',
                      report_date='31/Aug/2025', earlier_interim=False):
    path, _ = official_report(lab)
    doc = Document()
    section = doc.sections[0]
    section.different_first_page_header_footer = True
    section.footer.paragraphs[0].text = 'E-3707'
    section.header.paragraphs[0].text = 'Report No. DL-2026-05-001'
    table = form(section.first_page_header, 'DL-2026-05-001')
    table.cell(1, 1).text = report_date
    table.cell(1, 2).text = '25/Jun/2025-25/Aug/2025'
    doc.add_paragraph('1. PURPOSE')
    doc.add_paragraph('Retain the existing test content.')
    doc.add_paragraph('8. REVISION RECORD')
    table = doc.add_table(rows=3, cols=4)
    for cell, val in zip(table.rows[0].cells, ('Revision\nLevel', 'Affected\nPages', 'Description', 'Revision\nDate')):
        cell.text = val
    for cell, val in zip(table.rows[1].cells, ('A', 'All', description, revision_date)):
        cell.text = val
    doc.add_paragraph('Note: Each new revision replaces/supersedes all previous revisions.')
    doc.add_paragraph('*** End of Report ***')
    doc.save(path)
    if earlier_interim:
        for name in (path.stem.removesuffix('_Rev_A') + '_Interim.docx', path.stem + '_Draft.docx'):
            path.with_name(name).write_bytes(path.read_bytes())
    customer = path.with_name('DL-2026-05-001-CR Old Connector Qualification Testing Report_Customer_Rev_A.docx')
    customer.write_bytes(b'previous customer file')
    state = sync(lab['client'])
    return path, customer, state


def _selection(state):
    return dict(expected_revision=state['revision'], output_id=state['outputs'][-1]['output_id'])


def _revision(state, preview, **fields):
    return {**_selection(state), 'preview_sha256': preview['preview_sha256'], 'affected_pages': 'All',
            'description': 'Add the Dust test item and result of Group F', 'revision_date': '2025-12-18', **fields}


def test_successor_preserves_previous_word_and_customer_and_updates_history(lab, project_revision):
    client = lab['client']
    path, customer, state = project_revision
    state = ok(client.post(LIVE + '/backup', json={'expected_revision': state['revision']}))
    original = path.read_bytes()
    preview = ok(client.post(LIVE + '/revision/preview', json=_selection(state)))
    assert preview['current_level'] == 'A' and preview['next_level'] == 'B'
    assert preview['source_file_name'] == path.name
    assert preview['target_file_name'] == path.name.replace('_Rev_A.docx', '_Rev_B.docx')
    assert preview['customer_file_name'] == customer.name.replace('_Rev_A.docx', '_Rev_B.docx')
    assert preview['dates_tested'] == '25/Jun/2025-25/Aug/2025'
    assert not path.with_name(preview['target_file_name']).exists()

    request = _revision(state, preview, dates_tested='25/Jun/2025-27/Oct/2025')
    created = ok(client.post(LIVE + '/revision/create', json=request))
    assert created['live']['file_name'] == preview['target_file_name']
    assert created['live']['status'] == 'current'
    assert created['live']['customer_target'] is None
    assert created['outputs'][-1]['parent_output_id'] == state['outputs'][-1]['output_id']
    assert path.read_bytes() == original and customer.read_bytes() == b'previous customer file'

    revised_path = path.with_name(preview['target_file_name'])
    word = Document(revised_path)
    cover = word.sections[0].first_page_header.tables[0]
    assert [cell.text for cell in cover.rows[1].cells[:3]] == [
        'DL-2026-05-001 Rev. B', '18/Dec/2025', '25/Jun/2025-27/Oct/2025']
    assert word.sections[0].header.paragraphs[0].text == 'Report No. DL-2026-05-001 Rev. B'
    assert [p.text for p in word.paragraphs][1] == 'Retain the existing test content.'
    assert [[cell.text for cell in row.cells] for row in word.tables[0].rows[1:]] == [
        ['A', 'All', 'Original Release', '31/Aug/2025'],
        ['B', 'All', 'Add the Dust test item and result of Group F', '18/Dec/2025'],
    ]
    assert word.paragraphs[-1].text == '*** End of Report ***'
    assert client.post(LIVE + '/revision/create', json=request).status_code == 409
    assert client.post(LIVE + '/restore', json={**_selection(created), 'output_id': state['outputs'][-1]['output_id']}).status_code == 409
    assert client.get(state['outputs'][-1]['download_url']).content == original
    history = {version['output_id']: version for version in created['live']['versions']}
    assert history[state['outputs'][-1]['output_id']]['file_name'] == path.name
    assert history[state['outputs'][-1]['output_id']]['can_restore'] is False
    backup = next(version for version in created['live']['versions'] if version['reason'] == 'Manual backup')
    assert backup['file_name'] == path.name and backup['can_restore'] is False
    assert history[created['outputs'][-1]['output_id']]['can_restore'] is True

    # The next revision can append to a full table without disturbing A or B.
    next_preview = ok(client.post(LIVE + '/revision/preview', json=_selection(created)))
    latest = ok(client.post(LIVE + '/revision/create', json=_revision(created, next_preview,
                     revision_date='2025-12-19', description='Another documented change')))
    third = Document(path.with_name(latest['live']['file_name']))
    assert third.tables[0].rows[-1].cells[0].text == 'C'
    assert third.sections[0].first_page_header.tables[0].cell(1, 2).text == '25/Jun/2025-27/Oct/2025'
    assert path.read_bytes() == original and customer.read_bytes() == b'previous customer file'


def _successor(client, state):
    preview = ok(client.post(LIVE + '/revision/preview', json=_selection(state)))
    return ok(client.post(LIVE + '/revision/create', json=_revision(state, preview)))


def _archive_selection(state, level):
    return {**_selection(state), 'revision_level': level}


def _archive_request(client, state, level):
    request = _archive_selection(state, level)
    preview = ok(client.post(LIVE + '/revision/archive/preview', json=request))
    return {**request, 'preview_sha256': preview['preview_sha256']}


def test_archive_latest_revision_preserves_bytes_and_reuses_number(lab, project_revision):
    client = lab['client']
    original, customer_a, first = project_revision
    original_bytes = original.read_bytes()
    current = _successor(client, first)
    current_path = original.with_name(current['live']['file_name'])
    current_bytes = current_path.read_bytes()
    chapter = _revision_chapter(client, current)
    assert chapter['archive_revision']['revision_level'] == 'B'
    request = _archive_request(client, current, 'B')

    restored = ok(client.post(LIVE + '/revision/archive', json=request))
    assert restored['live']['file_name'] == original.name
    assert restored['outputs'][-1]['output_id'] == first['outputs'][-1]['output_id']
    assert not current_path.exists()
    assert original.read_bytes() == original_bytes and customer_a.read_bytes() == b'previous customer file'
    archived = next(item for item in restored['live']['versions'] if item['output_id'] == current['outputs'][-1]['output_id'])
    archive_path = original.parent.parent / 'History' / 'Report' / archived['archive_name']
    assert archive_path.read_bytes() == current_bytes and archived['can_restore'] is False
    assert client.get(current['outputs'][-1]['download_url']).content == current_bytes
    assert ok(client.post(LIVE + '/revision/archive', json=request))['revision'] == restored['revision']

    repeated = _successor(client, restored)
    assert repeated['live']['file_name'] == current_path.name and current_path.exists()
    assert archive_path.read_bytes() == current_bytes
    retired_id = current['outputs'][-1]['output_id']
    assert client.post(LIVE + '/restore', json={'expected_revision': repeated['revision'],
                                              'output_id': retired_id}).status_code == 422


@pytest.mark.parametrize('change_predecessor', [True, False])
def test_archive_stale_file_preserves_both_words(lab, project_revision, change_predecessor):
    client = lab['client']
    original, _, first = project_revision
    current = _successor(client, first)
    current_path = original.with_name(current['live']['file_name'])
    request = _archive_request(client, current, 'B')
    changed = original if change_predecessor else current_path
    other = current_path if change_predecessor else original
    retained = other.read_bytes()
    changed.write_bytes(b'A newer operator edit')
    assert client.post(LIVE + '/revision/archive', json=request).status_code == 409
    assert changed.read_bytes() == b'A newer operator edit' and other.read_bytes() == retained


def test_archiving_back_to_an_issued_report_keeps_it_protected(lab, project_revision):
    client = lab['client']
    original, _, first = project_revision
    with lab['factory']() as session:
        repo = ReportAuthoringRepository(session)
        previous = repo.get('P1')
        repo.save_durable(replace(previous, delivery={
            'output_id': first['outputs'][-1]['output_id'], 'status': 'completed',
            'scope': {'kind': 'final'}, 'formal_release': True,
        }), previous.revision)
    first = sync(client)
    current = _successor(client, first)
    successor = _successor(client, current)
    assert client.post(LIVE + '/revision/archive/preview', json=_archive_selection(successor, 'B')).status_code == 409
    rolled_back = ok(client.post(LIVE + '/revision/archive', json=_archive_request(client, successor, 'C')))
    assert rolled_back['live']['file_name'] == current['live']['file_name']
    assert client.post(LIVE + '/revision/archive/preview', json=_archive_selection(rolled_back, 'B')).status_code == 409
    assert original.exists()


def test_archive_returns_to_prior_unkeyed_formal_issue(lab, project_revision):
    client = lab['client']
    _, _, first = project_revision
    second = _successor(client, first)
    with lab['factory']() as session:
        repo = ReportAuthoringRepository(session)
        state = repo.get('P1')
        repo.save_durable(replace(state, delivery={
            'status': 'completed', 'scope': {'kind': 'final'}, 'formal_release': True,
        }), state.revision)
    issued = sync(client)
    assert issued['live']['issued']
    latest = _successor(client, issued)
    result = ok(client.post(LIVE + '/revision/archive', json=_archive_request(client, latest, 'C')))
    assert result['live']['file_name'] == issued['live']['file_name']
    assert result['outputs'][-1]['output_id'] == second['outputs'][-1]['output_id']
    assert result['live']['issued'] and result['live']['protected']


def _generate_revision_customer(client, current):
    request = {**_selection(current), 'output_sha256': current['outputs'][-1]['artifact']['sha256'],
               'select_samples': True}
    inspected = ok(client.post(BASE + '/customer/inspect', json=request))
    return ok(client.post(BASE + '/customer/generate', json={
        **request, 'customer_decisions': inspected['decisions'],
        'customer_destination_token': inspected['customer_destination']['token'],
    }))


def test_archive_customer_only_when_owned_by_the_current_revision(lab, project_revision, monkeypatch):
    client = lab['client']
    original, older_customer, first = project_revision
    monkeypatch.setattr(deps, 'CustomerReportDocumentGateway', WordBoundary)
    (lab['settings'].templates_dir / 'E-4515 Customer Report.docx').write_bytes(b'Word boundary')
    next_plan = ok(client.post(LIVE + '/revision/preview', json=_selection(first)))
    current = ok(client.post(LIVE + '/revision/create', json=_revision(first, next_plan)))
    customer_path = original.with_name(next_plan['customer_file_name'])
    customer_path.write_bytes(b'Unrecognized customer word')
    blocked = client.post(LIVE + '/revision/archive/preview', json=_archive_selection(current, 'B'))
    assert blocked.status_code == 409 and customer_path.read_bytes() == b'Unrecognized customer word'
    customer_path.unlink()  # The test-created unowned file in the isolated project.
    created = _generate_revision_customer(client, current)
    customer_word = customer_path.read_bytes()
    restored = ok(client.post(LIVE + '/revision/archive', json=_archive_request(client, created, 'B')))
    assert restored['live']['file_name'] == original.name
    assert older_customer.read_bytes() == b'previous customer file' and not customer_path.exists()
    archived = next(item for item in restored['live']['versions'] if item['file_name'] == customer_path.name)
    assert (original.parent.parent / 'History' / 'Report' / archived['archive_name']).read_bytes() == customer_word


def test_archived_final_delivery_uses_original_output_after_revision_number_reuse(lab, project_revision, monkeypatch):
    from hashlib import sha256
    from backend.domain.report_authoring import ReportAuthoringConflict, ReportSource
    from backend.infrastructure.files.report_delivery_receipt import ReportDeliveryReceipts
    from backend.infrastructure.files.report_delivery_workspace import ReportDeliveryWorkspace

    client = lab['client']
    original, _, first = project_revision
    monkeypatch.setattr(deps, 'CustomerReportDocumentGateway', WordBoundary)
    (lab['settings'].templates_dir / 'E-4515 Customer Report.docx').write_bytes(b'Word boundary')
    reviewed = _generate_revision_customer(client, _successor(client, first))
    output, customer = reviewed['outputs'][-1], reviewed['customer_outputs'][-1]
    operation = 'a' * 32
    with lab['factory']() as session:
        service = deps.get_report_authoring_service(session, lab['settings'])
        state, context = service.state('P1')
        delivery = service.delivery
        workspace = delivery.workspace.live_snapshot('P1', state.live['relative_path'])
        artifacts = {'internal': ReportSource(**output['artifact']), 'customer': ReportSource(**customer['artifact'])}
        immutable = service.assets.path('P1', artifacts['internal'])
        # Seed the verified Final review without laboratory issuance or Office automation.
        items = [{**item, 'source': str(service.assets.path('P1', artifacts[item['role']])),
                  'sha256': artifacts[item['role']].sha256} for item in workspace['items']]
        review = {'request': {**_selection(reviewed), 'output_sha256': artifacts['internal'].sha256,
                              'customer_output_id': customer['output_id']},
                  'workspace': workspace, 'scope': {'kind': 'final'}, 'confirmed_by': 'Test reviewer',
                  'confirmed_at': '2026-01-01T00:00:00Z', 'preview_sha256': 'f' * 64}
        record = delivery.receipts.prepare('P1', operation, review, items)
        delivery._record_live(state, record, delivery._facts_stamp(state, context))

    reviewed = sync(client)
    previous = ok(client.post(LIVE + '/revision/archive', json=_archive_request(client, reviewed, 'B')))
    history_root = original.parent.parent / 'History' / 'Report'
    archive_name = next(item['archive_name'] for item in previous['live']['versions'] if item['output_id'] == output['output_id'])
    archived_word = history_root / archive_name
    old_bytes = archived_word.read_bytes()
    later = _successor(client, previous)
    recreated = original.with_name(later['live']['file_name'])
    assert recreated.name == output['artifact']['file_name'] and later['outputs'][-1]['output_id'] != output['output_id']
    recreated.write_bytes(old_bytes)
    assert sync(client)['outputs'][-1]['artifact']['sha256'] == output['artifact']['sha256']

    # Simulate a portable restore where receipt journals did not travel. A damaged
    # inventory cannot interfere with loading the specifically retained output.
    monkeypatch.setattr(ReportDeliveryReceipts, 'records', lambda *_: [])
    def unavailable_inventory(*_):
        raise ReportAuthoringConflict('Portable inventory is unavailable in this case.')
    monkeypatch.setattr(ReportDeliveryWorkspace, 'portable_inventory', unavailable_inventory)
    listing = ok(client.get(BASE + '/delivery/history'))
    entry = next(entry for entry in listing if entry['operation_id'] == operation)
    assert entry['status'] == 'completed'
    assert entry['output_id'] == output['output_id'] and entry['customer_output_id'] == customer['output_id']
    assert {item['role']: item['file_name'] for item in entry['items']} == {
        role: artifact.file_name for role, artifact in artifacts.items()}
    for item in entry['items']:
        assert sha256(client.get(item['download_url']).content).hexdigest() == item['sha256']

    # With both physical paths verified, only the original archive is eligible.
    inventory = {path.relative_to(original.parent.parent).as_posix(): sha256(old_bytes).hexdigest()
                 for path in (archived_word, recreated)}
    monkeypatch.setattr(ReportDeliveryWorkspace, 'portable_inventory', lambda *_: inventory)
    immutable.rename(lab['root'] / 'retained immutable output.docx')
    history_url = BASE + f'/delivery/history/{operation}/internal'
    assert client.get(history_url).content == old_bytes
    archived_word.rename(lab['root'] / 'retained official archive.docx')
    missing = client.get(history_url)
    assert missing.status_code in {404, 409}
    assert recreated.read_bytes() == old_bytes


def test_archive_index_survives_preparation_of_a_replacement(lab, project_revision):
    client = lab['client']
    _, _, original = project_revision
    latest = _successor(client, original)
    ok(client.post(LIVE + '/revision/archive', json=_archive_request(client, latest, 'B')))
    with lab['factory']() as session:
        repo = ReportAuthoringRepository(session)
        before = repo.get('P1')
        # The replacement preparation builds a new live marker instead of
        # inheriting all fields from the previous live destination.
        preparing = repo.save_durable(replace(before, live={'preparing': True}), before.revision)
        assert preparing.live['archived_revisions'] == before.live['archived_revisions']
        assert repo.get('P1').live['archived_revisions'] == before.live['archived_revisions']


@pytest.mark.parametrize('reload_after_failure', [False, True])
def test_archive_interrupt_before_commit_recovers_and_allows_retry(lab, project_revision, monkeypatch, reload_after_failure):
    from backend.application.report_authoring import revision_archive
    from backend.domain.report_authoring import ReportAuthoringConflict
    client = lab['client']
    original, _, first = project_revision
    current = _successor(client, first)
    current_path = original.with_name(current['live']['file_name'])
    content = current_path.read_bytes()
    request = _archive_request(client, current, 'B')
    commit = Session.commit

    def interrupted(session):
        if not current_path.exists():
            raise SQLAlchemyError('Injected archive commit interruption')
        return commit(session)

    recover = revision_archive.recover

    def interrupted_recovery(live, state):
        if not current_path.exists():
            raise ReportAuthoringConflict('Injected interruption before archive rollback')
        return recover(live, state)

    with monkeypatch.context() as patch:
        patch.setattr(Session, 'commit', interrupted)
        if reload_after_failure:
            patch.setattr(revision_archive, 'recover', interrupted_recovery)
        assert client.post(LIVE + '/revision/archive', json=request).status_code == 409
    if reload_after_failure:
        assert not current_path.exists()
        assert client.post(LIVE + '/backup', json={'expected_revision': current['revision']}).status_code == 409
        registry = '/api/project-registry/P1'
        blocked = ok(client.get(registry + '/preview', params={'action': 'trash'}))
        assert blocked['blockers']
        assert client.post(registry + '/trash', json={'token': blocked['token'], 'reason': 'Test'}).status_code == 409
        from backend.api.project_folder_generation_composition import ProjectFolderGenerationRunner
        from backend.domain.project_library import ProjectLibraryConflict
        from backend.infrastructure.project_library.files import LibraryFiles, PORTABLE_FILE
        from backend.infrastructure.project_library.portability import ProjectPortability
        from backend.infrastructure.storage.repositories.project_library import ProjectLibraryRepository

        recovery_message = 'Reload Report Workbench'
        settings = lab['settings']
        member = {'project_id': 'P1', 'folder_path': str(original.parent.parent),
                  'ltr_number': 'DL-2026-05-001', 'title': 'Connector report'}
        files = LibraryFiles(settings)
        snapshot = original.parent.parent / PORTABLE_FILE
        assert not snapshot.exists()
        with lab['factory']() as session:
            portability = ProjectPortability(ProjectLibraryRepository(session), files, settings)
            assert recovery_message in portability.status(member)['blockers'][0]
            with pytest.raises(ProjectLibraryConflict, match=recovery_message):
                portability.prepare_latest(member)
            with pytest.raises(ProjectLibraryConflict, match=recovery_message):
                with files.project_lock('P1'):
                    pytest.fail('The project folder can be relocated during archive recovery.')
        assert not snapshot.exists()

        runner = ProjectFolderGenerationRunner(lab['factory'], settings)
        monkeypatch.setitem(client.app.dependency_overrides, deps.get_project_folder_generation_service, runner.service)
        generation = '/api/projects/P1/project-folder/generation'
        preview = client.get(generation + '/preview', params={'intent': 'backup_rebuild'})
        assert preview.status_code == 409 and recovery_message in preview.json()['detail']
        start = client.post(generation + '/start', json={
            'expected_context': 'previous preview', 'request_id': 'regeneration during archive',
            'conflict_strategy': 'backup_and_recreate',
        })
        assert start.status_code == 409 and recovery_message in start.json()['detail']
        assert runner.journal.read('P1') is None
        assert sync(client)['live']['file_name'] == current_path.name
        assert not ok(client.get(registry + '/preview', params={'action': 'trash'}))['blockers']
        with files.project_lock('P1'):
            assert current_path.read_bytes() == content
        with lab['factory']() as session:
            portability = ProjectPortability(ProjectLibraryRepository(session), files, settings)
            assert all(recovery_message not in item for item in portability.status(member)['blockers'])
        assert client.get(generation + '/preview', params={'intent': 'backup_rebuild'}).status_code == 200
    assert current_path.read_bytes() == content
    assert ok(client.get(LIVE + '/status'))['file_name'] == current_path.name
    result = ok(client.post(LIVE + '/revision/archive', json=request))
    assert result['live']['file_name'] == original.name and not current_path.exists()


def test_revision_collision_and_ordinary_chapter_edit_preserve_prior_word(lab, project_revision):
    client = lab['client']
    path, _, state = project_revision
    original = path.read_bytes()
    preview = ok(client.post(LIVE + '/revision/preview', json=_selection(state)))
    url = BASE + f"/outputs/{state['outputs'][-1]['output_id']}/chapters"
    chapter = next(c for c in ok(client.get(url, params={'expected_revision': state['revision']}))['chapters']
                   if c['number'] == 8)
    block = chapter['blocks'][0]
    edited = [*block['rows'][:-1], ['B', 'All', 'An attempted edit', '18/Dec/2025']]
    ordinary = {'expected_revision': state['revision'], 'chapter_id': chapter['id'],
                'edits': [{'id': block['id'], 'rows': edited}]}
    assert client.post(url, json=ordinary).status_code in (409, 422)
    assert path.read_bytes() == original

    occupied = path.with_name(preview['target_file_name'])
    occupied.write_bytes(b'Operator-owned target')
    assert client.post(LIVE + '/revision/create', json=_revision(state, preview)).status_code == 409
    assert occupied.read_bytes() == b'Operator-owned target' and path.read_bytes() == original

    assert sync(client)['live']['file_name'] == path.name


def test_interrupted_revision_keeps_original_bound_and_never_reuses_unconfirmed_output(
        lab, project_revision, monkeypatch):
    client = lab['client']
    path, _, state = project_revision
    original = path.read_bytes()
    preview = ok(client.post(LIVE + '/revision/preview', json=_selection(state)))
    expected = path.with_name(preview['target_file_name'])
    request = _revision(state, preview)
    commit = Session.commit

    def interrupted(session):
        if expected.exists():
            raise SQLAlchemyError('Isolated revision commit interruption')
        return commit(session)

    with monkeypatch.context() as patch:
        patch.setattr(Session, 'commit', interrupted)
        assert client.post(LIVE + '/revision/create', json=request).status_code == 409
    interrupted_bytes = expected.read_bytes()
    assert sync(client)['live']['file_name'] == path.name
    assert client.post(LIVE + '/revision/create', json=request).status_code == 409
    assert expected.read_bytes() == interrupted_bytes and path.read_bytes() == original


def test_customer_conversion_and_check_bind_only_the_current_revision(lab, project_revision, monkeypatch):
    path, customer_a, state = project_revision
    client = lab['client']
    converter = WordBoundary()
    monkeypatch.setattr(deps, 'CustomerReportDocumentGateway', lambda: converter)
    (lab['settings'].templates_dir / 'E-4515 Customer Report.docx').write_bytes(b'Word boundary')
    preview = ok(client.post(LIVE + '/revision/preview', json=_selection(state)))
    current = ok(client.post(LIVE + '/revision/create', json=_revision(state, preview)))
    request = {**_selection(current), 'output_sha256': current['outputs'][-1]['artifact']['sha256'],
               'select_samples': True}
    inspected = ok(client.post(BASE + '/customer/inspect', json=request))
    target = inspected['customer_destination']
    assert target['file_name'] == preview['customer_file_name']
    assert target['existing_sha256'] is None
    created = ok(client.post(BASE + '/customer/generate', json={
        **request, 'customer_decisions': inspected['decisions'], 'customer_destination_token': target['token'],
    }))
    customer = created['customer_outputs'][-1]
    assert customer['parent_output_id'] == current['outputs'][-1]['output_id']
    assert created['live']['customer_target']['file_name'] == target['file_name']
    assert customer_a.read_bytes() == b'previous customer file'

    opened = []
    monkeypatch.setattr(LiveReportFiles, 'open_editable', lambda self, target: opened.append(target))
    assert client.post(BASE + f"/outputs/{customer['output_id']}/open").is_success
    assert opened == [path.with_name(target['file_name'])]
    customer_path = opened[0]
    customer_before = customer_path.read_bytes()
    draft = client.post(LIVE + '/revision/draft', json={
        'expected_revision': created['revision'], 'output_id': customer['output_id'],
    })
    assert draft.is_success
    assert unquote(draft.headers['Content-Disposition']).endswith(customer_path.stem + '_Draft.docx')
    with ZipFile(BytesIO(draft.content)) as word:
        assert any(b'string="DRAFT"' in word.read(name) for name in word.namelist() if name.startswith('word/header'))
    assert customer_path.read_bytes() == customer_before
    customer_path.write_bytes(customer_before + b'changed outside ConnLab')
    assert client.post(LIVE + '/revision/draft', json={
        'expected_revision': created['revision'], 'output_id': customer['output_id'],
    }).status_code == 409
    customer_path.write_bytes(customer_before)
    checked = ok(client.post(BASE + '/customer/check', json={
        'expected_revision': created['revision'], 'output_id': customer['output_id'],
        'output_sha256': customer['artifact']['sha256'],
    }))
    assert checked['customer_outputs'][-1]['audit']
    delivery = ok(client.get(BASE + '/delivery'))
    assert delivery['customer_output_id'] == customer['output_id']
    assert all(issue['code'] != 'project_report_changed' for issue in delivery['issues'])
    assert customer_a.read_bytes() == b'previous customer file'


@pytest.mark.parametrize('active_even_pages', [True, False])
def test_revision_checks_registered_number_in_all_active_continuation_headers(
        lab, project_revision, active_even_pages):
    path, _, _ = project_revision
    document = Document(path)
    document.settings.odd_and_even_pages_header_footer = active_even_pages
    document.sections[0].even_page_header.paragraphs[0].text = 'LTR: DL-2026-05-001'
    document.save(path)
    original = path.read_bytes()
    client = lab['client']
    state = sync(client)
    response = client.post(LIVE + '/revision/preview', json=_selection(state))
    if active_even_pages:
        assert response.status_code == 422
        assert 'continuation header' in response.json()['detail']
    else:
        assert ok(response)['next_level'] == 'B'
    assert path.read_bytes() == original
    assert not path.with_name(path.name.replace('_Rev_A.docx', '_Rev_B.docx')).exists()


def test_selected_revision_level_must_be_newer_and_match_the_reviewed_destination(lab, project_revision):
    client = lab['client']
    path, customer, state = project_revision
    original = path.read_bytes()
    request = _selection(state)
    proposed = ok(client.post(LIVE + '/revision/preview', json=request))
    assert proposed['next_level'] == 'B'
    selected = ok(client.post(LIVE + '/revision/preview', json={**request, 'revision_level': ' d '}))
    assert selected['next_level'] == 'D'
    assert selected['target_file_name'] == path.name.replace('_Rev_A.docx', '_Rev_D.docx')
    assert selected['customer_file_name'] == customer.name.replace('_Rev_A.docx', '_Rev_D.docx')

    for invalid in ('A', 'D4', '', 'Ｄ'):
        assert client.post(LIVE + '/revision/preview', json={**request, 'revision_level': invalid}).status_code == 422
    stale = client.post(LIVE + '/revision/create', json=_revision(state, proposed, revision_level='D'))
    assert stale.status_code == 409
    assert not path.with_name(proposed['target_file_name']).exists()
    target = path.with_name(selected['target_file_name'])
    assert not target.exists()

    created = ok(client.post(LIVE + '/revision/create', json=_revision(state, selected, revision_level='d')))
    assert created['live']['file_name'] == target.name
    word = Document(target)
    assert word.sections[0].first_page_header.tables[0].cell(1, 0).text == 'DL-2026-05-001 Rev. D'
    assert word.sections[0].header.paragraphs[0].text == 'Report No. DL-2026-05-001 Rev. D'
    assert [cell.text for cell in word.tables[0].rows[-1].cells][:2] == ['D', 'All']
    assert path.read_bytes() == original and customer.read_bytes() == b'previous customer file'

    current = _selection(created)
    for invalid in ('C', 'd'):
        assert client.post(LIVE + '/revision/preview', json={**current, 'revision_level': invalid}).status_code == 422
    later = ok(client.post(LIVE + '/revision/preview', json={**current, 'revision_level': 'aa'}))
    assert later['next_level'] == 'AA'


def _revision_chapter(client, state):
    url = BASE + f"/outputs/{state['outputs'][-1]['output_id']}/chapters"
    return next(chapter for chapter in ok(client.get(url, params={'expected_revision': state['revision']}))['chapters']
                if chapter['number'] == 8)


def test_unpublished_initial_record_uses_header_date_and_retains_explicit_edits(lab, initial_release_draft):
    client = lab['client']
    path, customer, state = initial_release_draft
    before = path.read_bytes()
    chapter = _revision_chapter(client, state)
    view = chapter['initial_revision']
    assert view == {'table_id': chapter['blocks'][0]['id'], 'row_index': 1,
                    'description': 'Original Release', 'release_date': '2026-12-01'}

    request = {**_selection(state), 'description': 'First release with checked results',
               'revision_date': '2026-12-02'}
    updated = ok(client.post(LIVE + '/revision/initial', json=request))
    assert updated['live']['file_name'] == path.name
    assert updated['outputs'][-1]['parent_output_id'] == state['outputs'][-1]['output_id']
    assert client.get(state['outputs'][-1]['download_url']).content == before
    assert customer.read_bytes() == b'previous customer file'
    word = Document(path)
    assert [cell.text for cell in word.tables[0].rows[1].cells] == [
        'A', 'All', 'First release with checked results', '02/Dec/2026']
    assert word.sections[0].first_page_header.tables[0].cell(1, 1).text == '01/Dec/2026'
    assert word.sections[0].header.paragraphs[0].text == 'Report No. DL-2026-05-001'
    assert word.paragraphs[-1].text == '*** End of Report ***'
    assert _revision_chapter(client, updated)['initial_revision']['release_date'] == '2026-12-02'
    assert _revision_chapter(client, updated)['initial_revision']['description'] == request['description']
    same = ok(client.post(LIVE + '/revision/initial', json={**request, **_selection(updated)}))
    assert same['revision'] == updated['revision']
    corrected = ok(client.post(LIVE + '/revision/initial', json={**request, **_selection(updated),
                                                                 'revision_date': '2026-12-03'}))
    assert _revision_chapter(client, corrected)['initial_revision']['release_date'] == '2026-12-03'


def test_imported_original_release_cannot_be_reopened_for_initial_row_edits(lab, project_revision):
    client = lab['client']
    path, _, state = project_revision
    before = path.read_bytes()
    assert 'initial_revision' not in _revision_chapter(client, state)
    response = client.post(LIVE + '/revision/initial', json={
        **_selection(state), 'description': 'Rewrite a historical release', 'revision_date': '2026-12-01',
    })
    assert response.status_code == 409
    assert path.read_bytes() == before


def test_initial_release_date_stays_empty_when_the_header_date_is_unavailable(lab):
    path, _, state = _project_revision(lab, description='Initial draft', revision_date='', report_date='TBD')
    before = path.read_bytes()
    view = _revision_chapter(lab['client'], state)['initial_revision']
    assert view['description'] == 'Original Release' and view['release_date'] == ''
    assert path.read_bytes() == before


@pytest.mark.parametrize('formally_issued', [False, True])
def test_initial_row_distinguishes_historical_issuance_from_local_review(lab, initial_release_draft, formally_issued):
    client = lab['client']
    path, _, state = initial_release_draft
    request = {**_selection(state), 'description': 'Original Release', 'revision_date': '2026-12-01'}
    ok(client.post(LIVE + '/revision/initial', json=request))
    with lab['factory']() as session:
        repository = ReportAuthoringRepository(session)
        previous = repository.get('P1')
        recorded = repository.save_durable(replace(previous, delivery={
            'status': 'completed', 'scope': {'kind': 'final'}, 'formal_release': formally_issued,
        }), previous.revision)
        repository.save_durable(replace(recorded, delivery=None), recorded.revision)

    state = ok(client.get(BASE))
    chapter = _revision_chapter(client, state)
    assert ('initial_revision' in chapter) is not formally_issued
    for snapshot in (state['live'], ok(client.get(LIVE + '/status'))):
        assert snapshot['issued'] is formally_issued
        assert snapshot['protected'] is formally_issued
    before = path.read_bytes()
    result = client.post(LIVE + '/revision/initial', json={**request, **_selection(state),
                                                         'description': 'Updated original release'})
    if formally_issued:
        assert result.status_code == 409 and path.read_bytes() == before
    else:
        assert _revision_chapter(client, ok(result))['initial_revision']['description'] == 'Updated original release'


def test_initial_row_is_locked_by_recorded_public_submission(lab, initial_release_draft):
    client = lab['client']
    path, _, state = initial_release_draft
    before = path.read_bytes()
    with lab['factory']() as session:
        PublicFolderWorkflowRepository(session).save_state(PublicFolderWorkflowState(
            project_id='P1', submitted_at='2026-12-03T10:00:00+00:00'))
        session.commit()

    assert 'initial_revision' not in _revision_chapter(client, state)
    result = client.post(LIVE + '/revision/initial', json={
        **_selection(state), 'description': 'Rewrite submitted report', 'revision_date': '2026-12-02',
    })
    assert result.status_code == 409 and path.read_bytes() == before
    status = ok(client.get(LIVE + '/status'))
    assert status['protected'] and not status['issued'] and not status['can_revise']


def test_issued_report_guards_open_save_and_review_but_allows_successor(lab, project_revision, monkeypatch):
    path, customer, state = project_revision
    original = path.read_bytes(), customer.read_bytes()
    client = lab['client']
    opened = []
    monkeypatch.setattr(LiveReportFiles, 'open_editable', lambda self, target: opened.append(target))
    with lab['factory']() as session:
        repo = ReportAuthoringRepository(session)
        previous = repo.get('P1')
        repo.save_durable(replace(previous, delivery={
            'output_id': state['outputs'][-1]['output_id'], 'status': 'completed',
            'scope': {'kind': 'final'}, 'formal_release': True,
        }), previous.revision)
    current = sync(client)
    from tests.integration.test_report_authoring_api import upload
    assert upload(lab, revision=current['revision']).status_code == 409
    assert ok(client.get(BASE))['sources'] == current['sources']
    mapping = client.post(BASE + '/mappings', json={
        'expected_revision': current['revision'], 'source_id': current['sources'][0]['source_id'],
        'kind': 'specification', 'source_locator': 'revision record', 'label': 'Specification',
        'value': '2026-06-18', 'status': 'confirmed', 'reason': 'Reviewed date',
    })
    assert mapping.status_code == 409 and ok(client.get(BASE))['revision'] == current['revision']
    assert client.post(BASE + '/outputs/' + current['outputs'][-1]['output_id'] + '/open').status_code == 409
    assert not opened
    assert current['live']['issued'] and current['live']['protected'] and current['live']['can_revise']
    assert client.post(LIVE + '/backup', json={'expected_revision': current['revision']}).status_code == 409
    review = ok(client.get(BASE + '/delivery'))
    assert not review['can_save'] and any(i['code'] == 'report_protected' for i in review['issues'])
    plan = ok(client.post(LIVE + '/revision/preview', json=_selection(current)))
    successor = ok(client.post(LIVE + '/revision/create', json=_revision(current, plan)))
    assert not successor['live']['issued'] and not successor['live']['protected']
    assert ok(client.get(LIVE + '/status'))['issued'] is False
    assert client.post(BASE + '/outputs/' + successor['outputs'][-1]['output_id'] + '/open').is_success
    assert opened == [path.with_name(plan['target_file_name'])]
    assert original == (path.read_bytes(), customer.read_bytes())
    # A portable current issue may lack an output identity, including on B.
    with lab['factory']() as session:
        repo = ReportAuthoringRepository(session)
        previous = repo.get('P1')
        issued_b = repo.save_durable(replace(previous, delivery={
            'status': 'completed', 'scope': {'kind': 'final'}, 'formal_release': True,
        }), previous.revision)
    assert ok(client.get(LIVE + '/status'))['issued']
    doc = Document(opened[0])
    doc.add_paragraph('External addition')
    doc.save(opened[0])
    changed = sync(client)
    assert changed['revision'] == issued_b.revision and changed['live']['status'] == 'changed'
    assert changed['live']['issued'] and changed['live']['protected']


@pytest.mark.parametrize('description', ['Draft', '临时版', 'Initial draft - not released'])
def test_manual_draft_description_is_preserved_in_the_initial_editor(lab, initial_release_draft, description):
    client = lab['client']
    path, _, state = initial_release_draft
    updated = ok(client.post(LIVE + '/revision/initial', json={
        **_selection(state), 'description': description, 'revision_date': '2026-12-02',
    }))
    assert _revision_chapter(client, updated)['initial_revision']['description'] == description
    assert Document(path).tables[0].cell(1, 2).text == description


@pytest.mark.parametrize('description', ['Draft', '临时版', 'Temporary version'])
def test_existing_unissued_note_is_the_initial_description(lab, description):
    _, _, state = _project_revision(lab, description=description, revision_date='',
                                    report_date='01/Dec/2026')
    proposal = _revision_chapter(lab['client'], state)['initial_revision']
    assert proposal['description'] == description
    assert proposal['release_date'] == '2026-12-01'


def test_exports_current_internal_as_a_watermarked_draft_without_saving_it(lab, initial_release_draft):
    client = lab['client']
    path, customer, state = initial_release_draft
    original = path.read_bytes()
    response = client.post(LIVE + '/revision/draft', json=_selection(state))
    assert response.status_code == 200, response.text[:500]
    assert unquote(response.headers['Content-Disposition']).endswith(path.stem + '_Draft.docx')
    with ZipFile(BytesIO(response.content)) as draft, ZipFile(BytesIO(original)) as source:
        assert draft.read('word/document.xml') == source.read('word/document.xml')
        headers = [draft.read(name) for name in draft.namelist() if name.startswith('word/header')]
        assert sum(header.count(b'string="DRAFT"') for header in headers) == 2
    assert path.read_bytes() == original
    assert customer.read_bytes() == b'previous customer file'
    assert ok(client.get(BASE))['revision'] == state['revision']
    assert client.post(LIVE + '/revision/draft', json={**_selection(state), 'output_id': 'wrong'}).status_code == 409


def test_existing_interim_and_draft_do_not_replace_the_current_formal_report(lab):
    path, _, state = _project_revision(lab, earlier_interim=True)
    previous = path.with_name(path.stem.removesuffix('_Rev_A') + '_Interim.docx')
    assert previous.is_file()
    assert state['live']['status'] == 'current'
    assert state['live']['file_name'] == path.name


def test_prepared_first_record_can_be_edited_and_downloaded_as_draft_without_publishing(lab):
    from tests.integration.test_report_first_entry import begin
    from tests.integration.test_live_report import empty

    folder, _ = empty(lab)
    client = lab['client']
    draft = begin(client)
    chapter = _revision_chapter(client, draft)
    assert chapter['initial_revision']['description'] == 'Original Release'
    edited = ok(client.post(LIVE + '/revision/initial', json={
        **_selection(draft), 'description': 'Draft for fixture review', 'revision_date': '2026-12-02',
    }))
    response = client.post(LIVE + '/revision/draft', json=_selection(edited))
    assert response.is_success
    word = Document(BytesIO(response.content))
    assert any(cell.text == 'Draft for fixture review' for table in word.tables for row in table.rows for cell in row.cells)
    assert edited['live']['status'] == 'preparing'
    assert not list(folder.glob('*.docx'))
