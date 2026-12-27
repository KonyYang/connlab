"""Successors and issue archives must work from retained content alone."""
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from stat import S_IWRITE
from uuid import uuid4

from docx import Document
import pytest

from backend.api import dependencies
from backend.application.report_authoring.submission import guard_issued_target, reviewed_pair
from backend.domain.report_authoring import ReportAuthoringConflict, ReportSource
from backend.infrastructure.storage.repositories.report_authoring import ReportAuthoringRepository
from tests.integration.test_live_report import BASE, LIVE, lab, ok
from tests.integration.test_live_report_delivery import live_pair, customer_request
from tests.integration.test_report_delivery_api import retain_original_note, save_request
from tests.integration.test_report_revision import (
    _archive_request, _revision, _selection, _successor, project_revision,
)


def internal_state(lab, *, issue=None):
    client = lab['client']
    if issue:
        with lab['factory']() as session:
            repo = ReportAuthoringRepository(session)
            current = repo.get('P1')
            repo.save_durable(replace(current, delivery=issue), current.revision)
    previous = ok(client.post(LIVE + '/sync?internal=true'))
    request = {'expected_revision': previous['revision'], 'choice': 'retained'}
    plan = ok(client.post(LIVE + '/migration-preview', json=request))
    return ok(client.post(LIVE + '/adopt-internal', json={**request, 'review': plan['review']}))


@pytest.mark.parametrize('unkeyed', [False, True])
def test_issued_successor_and_withdrawal_use_only_retained_content(lab, project_revision, unkeyed):
    original, customer, previous = project_revision
    first = previous['outputs'][-1]
    content = original.read_bytes()
    issue = dict(status='completed', formal_release=True, scope={'kind': 'final'},
                 issued_by='Authorized reviewer', issued_at='2025-08-31', operation_id='observed-issue')
    if not unkeyed:
        issue.update(output_id=first['output_id'], output_sha256=first['artifact']['sha256'])
    state = internal_state(lab, issue=issue)
    assert state['live']['issued'] and state['live']['protected']
    original.write_bytes(b'Independent external edit')
    customer.write_bytes(b'Independent external customer edit')
    offline = original.parent.rename(original.parent.with_name('offline'))
    client = lab['client']
    plan = ok(client.post(LIVE + '/revision/preview', json=_selection(state)))
    request = _revision(state, plan)
    successor = ok(client.post(LIVE + '/revision/create', json=request))
    assert not successor['live']['issued'] and not successor['live']['protected']
    assert not successor['live']['generated_current']
    assert successor['delivery'] is None
    assert client.post(LIVE + '/revision/create', json=request).status_code == 409
    revision = successor['outputs'][-1]
    assert revision['parent_output_id'] == first['output_id']
    assert revision['evidence']['issued_predecessor']['operation_id'] == 'observed-issue'
    assert revision['evidence']['description'] == request['description']
    new_content = client.get(revision['download_url']).content
    rebuilt = Document(BytesIO(new_content))
    assert rebuilt.tables[0].rows[-1].cells[0].text == 'B'
    assert rebuilt.sections[0].first_page_header.tables[0].cell(1, 0).text == 'DL-2026-05-001 Rev. B'
    assert client.get(first['download_url']).content == content

    archive = _archive_request(client, successor, 'B')
    view = ok(client.post(LIVE + '/revision/archive/preview', json={
        **_selection(successor), 'revision_level': 'B',
    }))
    assert view['internal'] and not view['files']
    restored = ok(client.post(LIVE + '/revision/archive', json=archive))
    assert restored['live']['issued'] and restored['live']['protected']
    assert restored['live']['history'][0]['issued']
    assert restored['delivery'] == issue
    assert restored['outputs'][-1]['output_id'] == first['output_id']
    assert ok(client.post(LIVE + '/revision/archive', json=archive))['revision'] == restored['revision']
    assert client.get(revision['download_url']).content == new_content
    assert not original.parent.exists()
    assert (offline / original.name).read_bytes() == b'Independent external edit'
    assert (offline / customer.name).read_bytes() == b'Independent external customer edit'
    assert not (offline / plan['target_file_name']).exists()


def test_unissued_successor_does_not_publish_even_when_a_target_exists(lab, project_revision):
    original, _, _ = project_revision
    target = original.with_name(original.name.replace('_Rev_A', '_Rev_B'))
    target.write_bytes(b'Manual file')
    state = internal_state(lab, issue={'status': 'completed', 'formal_release': False, 'scope': {'kind': 'final'}})
    assert not state['live']['issued']
    successor = _successor(lab['client'], state)
    assert not successor['live']['issued']
    assert 'issued_predecessor' not in successor['outputs'][-1]['evidence']
    assert target.read_bytes() == b'Manual file'


def test_issued_digest_mismatch_cannot_become_a_revision_basis(lab, project_revision):
    original, _, previous = project_revision
    first = previous['outputs'][-1]
    state = internal_state(lab, issue=dict(output_id=first['output_id'], output_sha256='b' * 64,
                                           status='completed', formal_release=True, scope={'kind': 'final'}))
    before = original.read_bytes()
    assert lab['client'].post(LIVE + '/revision/preview', json=_selection(state)).status_code == 409
    assert ok(lab['client'].get(BASE))['revision'] == state['revision']
    assert original.read_bytes() == before


@pytest.mark.parametrize('renamed', [False, True])
def test_retained_import_protects_target_and_does_not_create_new_release(lab, project_revision, renamed):
    original, _, previous = project_revision
    client = lab['client']
    name = 'Signed original.docx' if renamed else original.name
    data = {'expected_revision': previous['revision']}
    content = original.read_bytes()
    files = {'file': (name, content)}
    preview = ok(client.post(LIVE + '/import-preview', data=data, files=files))
    state = ok(client.post(LIVE + '/import-report', data={**data, 'review': preview['review']}, files=files))
    assert not state['live']['issued']
    assert state['live']['file_name'].endswith('_Rev_A.docx')
    assert client.post(LIVE + '/inspect-output', json={'expected_revision': state['revision']}).status_code == 409
    assert client.get(state['outputs'][-1]['download_url']).content == content
    with lab['factory']() as session:
        service = dependencies.get_report_authoring_service(session, lab['settings'])
        current, _ = service.state('P1')
        with pytest.raises(ReportAuthoringConflict):
            guard_issued_target(current, [], name.upper())
        guard_issued_target(current, [], original.name.replace('_Rev_A', '_Rev_B'))
    successor = _successor(client, state)
    assert not successor['live']['issued'] and not successor['live']['generated_current']
    assert successor['live']['file_name'].endswith('_Rev_B.docx')
    assert successor['outputs'][-1]['evidence']['imported_origin']['sha256'] == sha256(content).hexdigest()
    assert 'issued_predecessor' not in successor['outputs'][-1]['evidence']
    assert client.get(state['outputs'][-1]['download_url']).content == content
    assert original.read_bytes() == content


def _generate(lab, path, state):
    review = ok(lab['client'].post(LIVE + '/inspect-output', json={'expected_revision': state['revision']}))
    return ok(lab['client'].post(LIVE + '/generate', json={
        'target_review': review['target_review'],
        'expected_revision': state['revision'], 'request_id': str(uuid4()),
        'replace_sha256': sha256(path.read_bytes()).hexdigest(),
    }))


def test_withdrawal_restores_generation_identity_and_never_moves_generated_word(lab, project_revision):
    original, _, _ = project_revision
    client = lab['client']
    first = _generate(lab, original, internal_state(lab))
    second = _successor(client, first)
    assert not second['live']['generation_id']
    review = ok(client.post(LIVE + '/inspect-output', json={'expected_revision': second['revision']}))
    generated = ok(client.post(LIVE + '/generate', json={
        'target_review': review['target_review'],
        'expected_revision': second['revision'], 'request_id': str(uuid4()),
    }))
    path = original.with_name(second['live']['file_name'])
    assert path.read_bytes() == client.get(second['outputs'][-1]['download_url']).content
    path.write_bytes(b'Manual change after generation')
    request = _archive_request(client, generated, 'B')
    restored = ok(client.post(LIVE + '/revision/archive', json=request))
    assert restored['live']['generation_id'] == first['live']['generation_id']
    assert path.read_bytes() == b'Manual change after generation'
    replacement = _successor(client, restored)
    withdrawn = next(item for item in replacement['live']['history'] if item['revision'] == second['revision'])
    assert not withdrawn['can_restore']
    assert path.read_bytes() == b'Manual change after generation'


def test_delivery_requires_explicit_generation_and_exact_pair_retains_issue_archive(lab, monkeypatch):
    retain_original_note(monkeypatch, '1. PURPOSE', 'Qualification testing.')
    legacy, path, _ = live_pair(lab, monkeypatch)
    customer = path.with_name(legacy['customer_outputs'][-1]['file_name'])
    originals = {'internal': path.read_bytes(), 'customer': customer.read_bytes()}
    client = lab['client']
    internal = internal_state(lab)
    assert not internal['live']['generated_current']
    # Identical bytes left behind in the project folder are not a generation receipt.
    assert not ok(client.get(BASE + '/delivery'))['can_save']
    assert client.post(BASE + '/customer/generate', json=customer_request(internal)).status_code == 409
    state = _generate(lab, path, internal)
    preview = ok(client.get(BASE + '/delivery'))
    assert preview['can_save'], preview['issues']
    saved = ok(client.post(BASE + '/delivery/save', json=save_request(state, preview)))
    assert not saved['delivery']['formal_release'] and not saved['live']['issued']
    assert saved['delivery']['generation_id'] == state['live']['generation_id']
    assert not ok(client.get(BASE + '/delivery/history'))[0]['formal_release']
    with lab['factory']() as session:
        service = dependencies.get_report_authoring_service(session, lab['settings'])
        proof = reviewed_pair(service, 'P1')
        assert proof['generation_id'] == saved['delivery']['generation_id']
        assert {file['relative_path'] for file in proof['files']} == {path.name, customer.name}

    path.write_bytes(b'Externally changed')
    assert ok(client.get(BASE))['revision'] == saved['revision']
    assert not ok(client.get(BASE + '/delivery'))['can_save']
    with lab['factory']() as session:
        service = dependencies.get_report_authoring_service(session, lab['settings'])
        with pytest.raises(ReportAuthoringConflict):
            reviewed_pair(service, 'P1')
    path.write_bytes(originals['internal'])
    # An isolated formal record models pre-existing authoritative approval. The delivery API cannot grant it.
    with lab['factory']() as session:
        repo = ReportAuthoringRepository(session)
        current = repo.get('P1')
        formal = dict(current.delivery, formal_release=True, issued_by='Actual issuer', approved_by='Actual approver')
        issued = repo.save_durable(replace(current, delivery=formal), current.revision)
        for file in (path, customer):
            with pytest.raises(ReportAuthoringConflict):
                guard_issued_target(issued, repo.completed_deliveries('P1'), file.name)
    assert ok(client.get(BASE))['live']['issued']
    assert client.post(BASE + '/customer/generate', json=customer_request(ok(client.get(BASE)))).status_code == 409
    opened = []
    monkeypatch.setattr('backend.infrastructure.files.report_authoring_assets.open_associated_file',
                        lambda target: opened.append(Path(target)))
    monkeypatch.setattr('backend.infrastructure.office.report_authoring.live_files.LiveReportFiles.open_editable',
                        lambda *_: pytest.fail('Opened an issued Word for editing'))
    ok(client.post(BASE + '/outputs/' + saved['delivery']['output_id'] + '/open'))
    assert len(opened) == 1 and opened[0] != path and not opened[0].stat().st_mode & S_IWRITE
    assert opened[0].read_bytes() == originals['internal']
    path.write_bytes(b'Unrelated document')
    customer.write_bytes(b'Unrelated customer document')
    history = ok(client.get(BASE + '/delivery/history'))
    assert len(history) == 1
    entry = history[0]
    assert entry['formal_release'] and entry['issued_by'] == 'Actual issuer' and entry['approved_by'] == 'Actual approver'
    for item in entry['items']:
        assert client.get(item['download_url']).content == originals[item['role']]
    # Never substitute a same-name external Word when archive integrity fails.
    path.write_bytes(originals['internal'])
    with lab['factory']() as session:
        service = dependencies.get_report_authoring_service(session, lab['settings'])
        retained = ReportSource(**issued.outputs[-1]['artifact'])
        service.assets.path('P1', retained).write_bytes(b'Broken isolated archive')
    assert ok(client.get(BASE + '/delivery/history'))[0]['status'] == 'needs_review'
    original_link = next(item for item in entry['items'] if item['role'] == 'internal')
    assert client.get(original_link['download_url']).status_code == 409


def test_customer_replacement_requires_backup_of_exact_existing_target(lab, monkeypatch):
    retain_original_note(monkeypatch, '1. PURPOSE', 'Qualification testing.')
    legacy, path, local = live_pair(lab, monkeypatch)
    client = lab['client']
    state = _generate(lab, path, internal_state(lab))
    target = path.with_name(legacy['customer_outputs'][-1]['file_name'])
    target.write_bytes(b'manually corrected customer report')
    request = {**customer_request(state), 'select_samples': True}
    preview = ok(client.post(BASE + '/customer/inspect', json=request))
    confirmation = dict(**request, customer_decisions=preview['decisions'],
                        customer_destination_token=preview['customer_destination']['token'],
                        replace_customer_sha256=sha256(target.read_bytes()).hexdigest())
    assert client.post(BASE + '/customer/generate', json={**confirmation, 'archive_previous': False}).status_code == 409
    assert client.post(BASE + '/customer/generate', json={
        **customer_request(state), 'replace_customer_sha256': confirmation['replace_customer_sha256'],
    }).status_code == 409
    assert target.read_bytes() == b'manually corrected customer report'
    ok(client.post(BASE + '/customer/generate', json=confirmation))
    assert any(f.read_bytes() == b'manually corrected customer report' for f in (local/'History'/'Report').rglob('*.docx'))
