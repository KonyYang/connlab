"""Successors and issue archives must work from retained content alone."""
from dataclasses import asdict, replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import os
from stat import S_IWRITE
from uuid import uuid4
from zipfile import is_zipfile

from docx import Document
import pytest

from backend.api import dependencies
from backend.application.report_authoring.submission import guard_issued_target, issued_predecessor, reviewed_pair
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
    with lab['factory']() as session:
        service = dependencies.get_report_authoring_service(session, lab['settings'])
        current = service.repository.get('P1')
        if not is_zipfile(lab['template']):
            artifact = ReportSource(**current.outputs[-1]['artifact'])
            lab['template'].write_bytes(service.assets.read('P1', artifact))
        if issue:
            service.repository.save_durable(replace(current, delivery=issue), current.revision)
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
        checksum = first['artifact']['sha256']
        issue.update(output_id=first['output_id'], output_sha256=checksum,
                     items=[dict(role='internal', file_name=original.name, sha256=checksum)])
    state = internal_state(lab, issue=issue)
    assert state['live']['issued'] and state['live']['protected']
    original.write_bytes(b'Independent external edit')
    customer.write_bytes(b'Independent external customer edit')
    offline = original.parent.rename(original.parent.with_name('offline'))
    client = lab['client']
    if unkeyed:
        assert not state['live']['structured_content']
        assert client.get(first['download_url']).content == content
        assert client.post(LIVE + '/revision/preview', json=_selection(state)).status_code == 409
        assert (offline / original.name).read_bytes() == b'Independent external edit'
        assert (offline / customer.name).read_bytes() == b'Independent external customer edit'
        return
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
    assert all(restored['delivery'][key] == value for key, value in issue.items())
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
    checksum = first['artifact']['sha256']
    issue = dict(output_id=first['output_id'], output_sha256=checksum,
                 items=[dict(role='internal', file_name=original.name, sha256=checksum)],
                 status='completed', formal_release=True, scope={'kind': 'final'})
    internal_state(lab, issue=issue)
    with lab['factory']() as session:
        repo = ReportAuthoringRepository(session)
        stored = repo.get('P1')
        repo.save_durable(replace(stored, delivery=dict(stored.delivery, output_sha256='b' * 64)), stored.revision)
    state = ok(lab['client'].get(BASE))
    assert state['live']['structured_content']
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
    lab['template'].write_bytes(content)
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
        'replace_sha256': sha256(path.read_bytes()).hexdigest(), 'existing_file_action': 'archive',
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
    assert not replacement['live'].get('can_rollback')
    assert all(item['output_id'] != second['outputs'][-1]['output_id'] for item in replacement['live']['history'])
    assert path.read_bytes() == b'Manual change after generation'


def test_structured_issued_successor_uses_actual_published_evidence_and_withdraws_without_outputs(lab, project_revision):
    path, _, _ = project_revision
    client = lab['client']
    state = internal_state(lab)
    assert state['live']['structured_content']
    template = Document(lab['template'])
    template.styles['Normal'].font.name = 'Calibri'
    template.save(lab['template'])
    state = _generate(lab, path, state)
    output = state['outputs'][-1]
    published = path.read_bytes()
    checksum = sha256(published).hexdigest()
    assert output['artifact']['sha256'] != checksum
    with lab['factory']() as session:
        service = dependencies.get_report_authoring_service(session, lab['settings'])
        archived = ReportSource(uuid4().hex, 'delivery_evidence', path.name, checksum, len(published), service._now())
        service.assets.retain('P1', archived, published)
        formal = dict(status='completed', formal_release=True, scope={'kind': 'final'}, operation_id='approved-copy',
                      output_id=output['output_id'], output_sha256=output['artifact']['sha256'],
                      items=[dict(role='internal', file_name=path.name, sha256=checksum)],
                      reviewed_internal_asset=asdict(archived))
        current = service.repository.get('P1')
        service.repository.save_durable(replace(current, delivery=formal), current.revision)
    path.unlink()
    issued = ok(client.get(BASE))
    successor = _successor(client, issued)
    proof = successor['outputs'][-1]['evidence']['issued_predecessor']
    assert proof['sha256'] == checksum and proof['output_sha256'] == output['artifact']['sha256']
    assert not path.exists() and not path.with_name(successor['live']['file_name']).exists()
    restored = ok(client.post(LIVE + '/revision/archive', json=_archive_request(client, successor, 'B')))
    assert restored['live']['issued'] and restored['outputs'][-1]['output_id'] == output['output_id']
    assert client.get(output['download_url']).content == published


def test_first_adoption_of_an_exact_legacy_issue_keeps_its_published_bytes(lab, project_revision):
    path, _, legacy = project_revision
    artifact = legacy['outputs'][-1]
    original = path.read_bytes()
    lab['template'].write_bytes(original)
    assert sha256(original).hexdigest() == artifact['artifact']['sha256']
    formal = dict(status='completed', formal_release=True, scope={'kind': 'final'}, operation_id='prior-final-issue',
                  output_id=artifact['output_id'], output_sha256=artifact['artifact']['sha256'],
                  items=[dict(role='internal', file_name=path.name, sha256=artifact['artifact']['sha256'])])
    adopted = internal_state(lab, issue=formal)
    assert adopted['live']['structured_content'] and adopted['live']['issued']
    evidence = adopted['delivery']['reviewed_internal_asset']
    assert evidence['sha256'] == artifact['artifact']['sha256']
    assert evidence['role'] == 'delivery_evidence'

    template = Document(lab['template'])
    template.styles['Normal'].font.name = 'Calibri'
    template.save(lab['template'])
    path.unlink()
    assert lab['client'].get(artifact['download_url']).content == original
    assert lab['client'].post(LIVE + '/inspect-output', json={
        'expected_revision': adopted['revision'],
    }).status_code == 409


@pytest.mark.parametrize('structured', [False, True])
def test_delivery_requires_explicit_generation_and_exact_pair_retains_issue_archive(lab, monkeypatch, structured):
    retain_original_note(monkeypatch, '1. PURPOSE', 'Qualification testing.')
    legacy, path, _ = live_pair(lab, monkeypatch)
    customer = path.with_name(legacy['customer_outputs'][-1]['file_name'])
    originals = {'internal': path.read_bytes(), 'customer': customer.read_bytes()}
    client = lab['client']
    old_base_path = None
    if structured:
        with lab['factory']() as session:
            service = dependencies.get_report_authoring_service(session, lab['settings'])
            old = service.repository.get('P1')
            base = next(source for source in old.sources if source.source_id == old.base_source_id)
            assert base.sha256 != old.outputs[-1]['artifact']['sha256']
            old_base_path = service.assets.path('P1', base)
        lab['template'].write_bytes(originals['internal'])
    internal = internal_state(lab)
    if structured:
        assert internal['live']['structured_content']
        old_base_path.rename(old_base_path.with_name('offline-original-provenance.docx'))
        assert not old_base_path.exists()
        template = Document(lab['template'])
        template.styles['Normal'].font.name = 'Calibri'
        template.save(lab['template'])
    assert not internal['live']['generated_current']
    # Identical bytes left behind in the project folder are not a generation receipt.
    assert not ok(client.get(BASE + '/delivery'))['can_save']
    assert client.post(BASE + '/customer/generate', json=customer_request(internal)).status_code == 409
    state = _generate(lab, path, internal)
    if structured:
        generated = path.read_bytes()
        assert sha256(generated).hexdigest() != state['outputs'][-1]['artifact']['sha256']
        originals['internal'] = generated
        assert any(item['code'] == 'internal_visual_required' for item in ok(client.get(BASE + '/delivery'))['issues'])
        identity = customer_request(state)
        state = ok(client.post(BASE + '/visual-preview', json=identity))
        visual = state['outputs'][-1]['visual_preview']
        state = ok(client.post(BASE + '/visual-preview/review', json={
            **identity, 'expected_revision': state['revision'], 'preview_sha256': visual['artifact']['sha256'],
            'pages': [1], 'confirmed_by': 'QA', 'notes': 'Reviewed the updated template rendering',
        }))
        identity = customer_request(state)
        review = ok(client.get(BASE + f"/outputs/{identity['output_id']}/document-review",
                               params={'expected_revision': state['revision']}))
        state = ok(client.post(BASE + '/delivery/content-review', json={
            **identity, 'review_sha256': review['review_sha256'], 'confirmed_by': 'Isolated reviewer',
            'notes': 'Rechecked independently saved report content',
        }))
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
        assert next(file['sha256'] for file in proof['files'] if file['relative_path'] == path.name) == sha256(path.read_bytes()).hexdigest()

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
    if structured:
        with lab['factory']() as session:
            service = dependencies.get_report_authoring_service(session, lab['settings'])
            evidence = issued_predecessor(service, issued)
            assert evidence['sha256'] == sha256(originals['internal']).hexdigest()
            assert evidence['output_sha256'] == state['outputs'][-1]['artifact']['sha256']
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
        retained = ReportSource(**issued.delivery['reviewed_internal_asset'])
        service.assets.path('P1', retained).write_bytes(b'Broken isolated archive')
    assert ok(client.get(BASE + '/delivery/history'))[0]['status'] == 'needs_review'
    original_link = next(item for item in entry['items'] if item['role'] == 'internal')
    assert client.get(original_link['download_url']).status_code == 409


@pytest.mark.parametrize('archive_previous', [False, True])
def test_customer_replacement_requires_backup_of_exact_existing_target(lab, monkeypatch, archive_previous):
    retain_original_note(monkeypatch, '1. PURPOSE', 'Qualification testing.')
    legacy, path, local = live_pair(lab, monkeypatch)
    client = lab['client']
    state = internal_state(lab)
    path.unlink()
    target = path.with_name(legacy['customer_outputs'][-1]['file_name'])
    target.write_bytes(b'manually corrected customer report')
    request = {**customer_request(state), 'select_samples': True}
    preview = ok(client.post(BASE + '/customer/inspect', json=request))
    confirmation = dict(**request, customer_decisions=preview['decisions'],
                        customer_destination_token=preview['customer_destination']['token'],
                        replace_customer_sha256=sha256(target.read_bytes()).hexdigest(),
                        archive_previous=archive_previous)
    assert client.post(BASE + '/customer/generate', json={
        **customer_request(state), 'replace_customer_sha256': confirmation['replace_customer_sha256'],
    }).status_code == 409
    old_content = target.read_bytes()
    template_path = lab['settings'].templates_dir / 'E-4515 Customer Report.docx'
    template = Document(template_path)
    template.styles['Normal'].font.name = 'Arial'
    template.save(template_path)
    assert client.post(BASE + '/customer/generate', json=confirmation).status_code == 409
    assert target.read_bytes() == old_content
    renewed = ok(client.post(BASE + '/customer/inspect', json=request))
    confirmation['customer_destination_token'] = renewed['customer_destination']['token']
    replaced = target.with_name('ordinary-customer-race.tmp')
    replaced.write_bytes(old_content)
    replaced.replace(target)
    assert client.post(BASE + '/customer/generate', json=confirmation).status_code == 409
    assert target.read_bytes() == old_content
    renewed = ok(client.post(BASE + '/customer/inspect', json=request))
    confirmation['customer_destination_token'] = renewed['customer_destination']['token']
    generated = ok(client.post(BASE + '/customer/generate', json=confirmation))
    replay = ok(client.post(BASE + '/customer/generate', json=confirmation))
    assert replay['revision'] == generated['revision']
    history = local / 'History' / 'Report'
    recovery = lab['settings'].data_dir / 'report_output_recovery'
    assert any(f.read_bytes() == old_content for f in (history if archive_previous else recovery).rglob('*.docx'))
    assert not any(f.read_bytes() == old_content for f in (recovery if archive_previous else history).rglob('*.docx'))
    assert not path.exists()


def test_structured_customer_output_can_be_deleted_and_regenerated_without_an_internal_word_copy(lab, monkeypatch):
    from backend.infrastructure.office.report_authoring.customer_copy import CustomerReportCopy
    from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles

    retain_original_note(monkeypatch, '1. PURPOSE', 'Qualification testing.')
    legacy, path, _ = live_pair(lab, monkeypatch)
    client = lab['client']
    state = internal_state(lab)
    assert state['live']['structured_content']
    template = Document(lab['template'])
    template.styles['Normal'].font.name = 'Calibri'
    template.save(lab['template'])
    assert not state['live']['generated_current']
    path.unlink()
    customer = path.with_name(legacy['customer_outputs'][-1]['file_name'])
    customer.unlink()
    identity = customer_request(state)
    reviewed = ok(client.post(BASE + '/customer/inspect', json={**identity, 'select_samples': True}))
    assert reviewed['source_sha256'] != identity['output_sha256']
    assert reviewed['customer_destination']['existing_sha256'] is None
    state = ok(client.post(BASE + '/customer/generate', json=customer_request(state)))
    result = state['customer_outputs'][-1]
    customer = path.with_name(result['file_name'])
    checksum = sha256(customer.read_bytes()).hexdigest()
    visible_body = Document(customer)._element.xml
    retained_folder = lab['settings'].data_dir / 'report_authoring_assets'
    assert not list(retained_folder.rglob(checksum + '.docx'))
    assert client.get(result['download_url']).content == customer.read_bytes()
    customer.unlink()
    assert ok(client.get(BASE))['revision'] == state['revision']
    regenerated = ok(client.post(BASE + '/customer/generate', json=customer_request(state)))
    new_checksum = sha256(customer.read_bytes()).hexdigest()
    assert regenerated['customer_outputs'][-1]['artifact']['sha256'] == new_checksum
    assert Document(customer)._element.xml == visible_body
    assert not list(retained_folder.rglob(new_checksum + '.docx'))
    assert not path.exists() and not regenerated['live']['generated_current']
    result = regenerated['customer_outputs'][-1]
    opened = []
    monkeypatch.setattr(LiveReportFiles, 'open_editable', lambda self, target: opened.append(target))
    lab['template'].unlink()
    (lab['settings'].templates_dir / 'E-4515 Customer Report.docx').unlink()
    open_url = BASE + f"/outputs/{result['output_id']}/open"
    ok(client.post(open_url))
    assert opened == [customer]
    check = dict(expected_revision=regenerated['revision'], output_id=result['output_id'],
                 output_sha256=result['artifact']['sha256'])
    original = customer.read_bytes()
    audit = CustomerReportCopy.audit

    def concurrent_edit(adapter, audited, **kwargs):
        assert audited != customer and audited.read_bytes() == original
        customer.write_bytes(b'manual correction during checking')
        return audit(adapter, audited, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(CustomerReportCopy, 'audit', concurrent_edit)
        assert client.post(BASE + '/customer/check', json=check).status_code == 409
    assert customer.read_bytes() == b'manual correction during checking'
    assert ok(client.get(BASE))['revision'] == regenerated['revision']
    customer.write_bytes(original)
    checked = ok(client.post(BASE + '/customer/check', json=check))
    assert checked['customer_outputs'][-1]['audit']['output_sha256'] == new_checksum
    customer.write_bytes(b'manual correction after checking')
    assert client.post(open_url).status_code == 409
    assert client.post(BASE + '/customer/check', json={**check, 'expected_revision': checked['revision']}).status_code == 409
    assert customer.read_bytes() == b'manual correction after checking'


def test_customer_generation_recovers_the_exact_installed_file_after_commit_interruption(lab, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError
    from sqlalchemy.orm import Session

    retain_original_note(monkeypatch, '1. PURPOSE', 'Qualification testing.')
    legacy, path, _ = live_pair(lab, monkeypatch)
    state = internal_state(lab)
    path.unlink()
    target = path.with_name(legacy['customer_outputs'][-1]['file_name'])
    target.unlink()
    request = customer_request(state)
    commit = Session.commit

    def interrupt(session):
        if target.exists():
            raise SQLAlchemyError('Customer Word installed before database commit')
        return commit(session)

    client = lab['client']
    with monkeypatch.context() as patch:
        patch.setattr(Session, 'commit', interrupt)
        failed = client.post(BASE + '/customer/generate', json=request)
        assert failed.status_code == 409 and 'installed' in failed.text
    original = target.read_bytes(), target.stat().st_ino
    recovered = ok(client.post(BASE + '/customer/generate', json=request))
    assert recovered['customer_outputs'][-1]['artifact']['sha256'] == sha256(original[0]).hexdigest()
    assert (target.read_bytes(), target.stat().st_ino) == original
    assert not path.exists()


def test_customer_publication_rejects_worksheet_change_after_the_candidate_was_reviewed(lab, monkeypatch, caplog):
    import json
    from zipfile import ZipFile

    from backend.application.office_diagnostic_summary import write_office_views
    from backend.application.report_authoring.delivery import ReportDelivery
    from backend.infrastructure.storage.repositories.results_worksheet import WorksheetRepository

    retain_original_note(monkeypatch, '1. PURPOSE', 'Qualification testing.')
    legacy, internal, _ = live_pair(lab, monkeypatch)
    state = internal_state(lab)
    internal.unlink()
    target = internal.with_name(legacy['customer_outputs'][-1]['file_name'])
    target.unlink()
    save = ReportDelivery.retain_customer

    def revise_worksheet(delivery, prior, *args, **kwargs):
        with lab['factory']() as session:
            service = dependencies.get_report_authoring_service(session, lab['settings'])
            context = service.project_context('P1')
            step = context['steps'][0]
            worksheet = WorksheetRepository(session)
            _, _, old = worksheet.current('P1', context['matrix_id'],
                                           tuple(step[key] for key in ('group_id', 'row_id', 'step_token')))
            row = dict(step, version=(old['version'] if old else 0) + 1,
                       result='Independent observation after customer conversion', comment='Review', decision=None)
            worksheet.append('P1', context['matrix_id'], row, str(uuid4()), 'a' * 64, service._now())
            session.commit()
            assert service.repository.get('P1').revision == prior.revision
        return save(delivery, prior, *args, **kwargs)

    monkeypatch.setattr(ReportDelivery, 'retain_customer', revise_worksheet)
    client = lab['client']
    with caplog.at_level('INFO', logger='connlab.office'):
        rejected = client.post(BASE + '/customer/generate', json=customer_request(state))
    assert rejected.status_code == 409 and 'evidence changed' in rejected.text
    assert not target.exists() and not internal.exists()
    assert ok(client.get(BASE))['revision'] == state['revision']
    archive = BytesIO()
    with ZipFile(archive, 'w') as bundle:
        write_office_views(bundle, [json.loads(row.message) for row in caplog.records if row.name == 'connlab.office'], [])
    with ZipFile(archive) as bundle:
        [failure] = map(json.loads, bundle.read('report-generation-trace.jsonl').splitlines())
        assert (failure['stage'], failure['status'], failure['reason']) == (
            'customer_publication_authority', 'failed', 'project_evidence_changed')
        assert failure['operation_id']
        assert b'Independent observation' not in bundle.read('report-generation-trace.jsonl')


@pytest.mark.skipif(os.name != 'nt', reason='Directory rename protection uses Windows sharing modes')
@pytest.mark.parametrize('replace_history', [False, True])
def test_customer_publication_keeps_registered_folders_pinned(lab, monkeypatch, replace_history):
    from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles

    retain_original_note(monkeypatch, '1. PURPOSE', 'Qualification testing.')
    legacy, path, local = live_pair(lab, monkeypatch)
    state = internal_state(lab)
    path.unlink()
    customer = path.with_name(legacy['customer_outputs'][-1]['file_name'])
    folder = local / 'History' / 'Report' if replace_history else path.parent
    if replace_history:
        customer.write_bytes(b'manual customer correction')
        folder.mkdir(parents=True, exist_ok=True)
    else:
        customer.unlink()
    client = lab['client']
    request = {**customer_request(state), 'select_samples': True}
    reviewed = ok(client.post(BASE + '/customer/inspect', json=request))
    destination = reviewed['customer_destination']
    confirmation = dict(request, customer_decisions=reviewed['decisions'],
                        customer_destination_token=destination['token'],
                        replace_customer_sha256=destination['existing_sha256'])
    displaced = folder.with_name(folder.name + ' displaced')
    attempted = []
    publish = LiveReportFiles.publish

    def race(files, target, *args, **kwargs):
        try:
            folder.rename(displaced)
        except PermissionError:
            attempted.append('blocked')
        else:
            folder.mkdir()
            attempted.append('replaced')
        return publish(files, target, *args, **kwargs)

    monkeypatch.setattr(LiveReportFiles, 'publish', race)
    saved = ok(client.post(BASE + '/customer/generate', json=confirmation))
    assert attempted == ['blocked'] and not displaced.exists()
    assert sha256(customer.read_bytes()).hexdigest() == saved['customer_outputs'][-1]['artifact']['sha256']
    if replace_history:
        assert any(item.read_bytes() == b'manual customer correction' for item in folder.rglob('*.docx'))
