"""Approval binds both actual files and protects the reviewed version across interrupted moves."""
from dataclasses import replace
from hashlib import sha256
import json

import pytest

from backend.application.public_folder_workflow_service import (
    PublicFolderWorkflowBlockedError, PublicFolderWorkflowExecuteCommand, PublicFolderWorkflowState,
)
from backend.application.report_authoring.submission import report_protection
from tests.unit.test_public_folder_workflow_service import _service


def test_submitted_and_interrupted_associations_are_protected():
    state = PublicFolderWorkflowState('P1')
    assert not report_protection(state)
    assert report_protection(replace(state, sync_locked=True))
    assert report_protection(replace(state, submitted_at='previous submission'))
    assert report_protection(replace(state, binding_json='invalid'))


def synced(tmp_path, internal='DL-2026-06-001 Internal Report.docx'):
    service, repo, paths = _service(tmp_path)
    names = [internal, 'DL-2026-06-001-CR Customer Report.docx']
    files = []
    for name in names:
        (paths['local'] / name).write_bytes(name.encode())
        files.append({'relative_path': name, 'sha256': sha256(name.encode()).hexdigest()})
    sync = service.preview_sync('P1')
    service.execute_sync('P1', PublicFolderWorkflowExecuteCommand(sync.preview_hash, True, confirm_directory_creation=True))
    proof = dict(operation_id='reviewed', files=files)
    service._report_submission = lambda project, public_folder: proof
    return service, repo, proof


def test_temperature_test_title_is_allowed_but_temporary_copy_blocks_submission(tmp_path):
    service, _, _ = synced(tmp_path, 'DL-2026-06-001 Vibration + Temp cycling Report_Rev_A.docx')
    preview = service.preview_submit('P1')
    assert preview.status == 'ready'
    (preview.public_open_path / 'Notes_Temp.docx').write_bytes(b'temporary')
    assert service.preview_submit('P1').blockers


def test_submit_rechecks_local_and_public_bytes_and_records_the_approved_pair(tmp_path):
    service, repo, proof = synced(tmp_path)
    initial = service.preview_submit('P1')
    assert initial.status == 'ready'
    command = PublicFolderWorkflowExecuteCommand(initial.preview_hash, True)
    for root in (initial.local_official_folder_path, initial.public_open_path):
        target = root / proof['files'][0]['relative_path']
        old = target.read_bytes()
        target.write_bytes(b'changed outside ConnLab')
        assert service.preview_submit('P1').blockers
        with pytest.raises(PublicFolderWorkflowBlockedError):
            service.execute_submit('P1', command)
        target.write_bytes(old)
    assert service.execute_submit('P1', command).status == 'completed'
    assert json.loads(repo.get_state('P1').binding_json)['approved_reports'] == proof


def test_interrupted_submit_never_certifies_different_closed_bytes(tmp_path, monkeypatch):
    service, repo, proof = synced(tmp_path)
    preview = service.preview_submit('P1')
    move = service._gateway.move_directory_no_overwrite
    name = proof['files'][1]['relative_path']

    def changed(source, target):
        move(source, target)
        if target == preview.public_closed_path:
            (target / name).write_bytes(b'changed')

    with monkeypatch.context() as move_patch:
        move_patch.setattr(service._gateway, 'move_directory_no_overwrite', changed)
        result = service.execute_submit('P1', PublicFolderWorkflowExecuteCommand(preview.preview_hash, True))

    assert result.status == 'failed'
    state = repo.get_state('P1')
    assert not state.submitted_at and not state.sync_locked
    assert 'approved_reports' not in json.loads(state.binding_json)
    assert not preview.public_closed_path.exists()
    assert (preview.public_open_path / name).read_bytes() == b'changed'
    assert service.preview_submit('P1').blockers

    (preview.public_open_path / name).write_bytes(name.encode())
    retry = service.preview_submit('P1')
    assert service.execute_submit('P1', PublicFolderWorkflowExecuteCommand(retry.preview_hash, True)).status == 'completed'
    assert report_protection(repo.get_state('P1'))
    assert (preview.public_closed_path / name).read_bytes() == name.encode()


def test_technical_report_files_never_travel_in_a_reviewed_package(tmp_path):
    service, _, _ = synced(tmp_path)
    preview = service.preview_submit('P1')
    (preview.public_open_path / 'History').mkdir()
    (preview.public_open_path / 'History' / 'old.docx').write_bytes(b'backup')
    assert service.preview_submit('P1').blockers


def test_nested_renamed_reports_and_backups_are_blocked_but_ordinary_attachments_are_allowed(tmp_path):
    from docx import Document
    service, _, proof = synced(tmp_path)
    root = service.preview_submit('P1').local_official_folder_path
    folder = root / 'Submitted Material'
    folder.mkdir()
    attachment = Document()
    attachment.add_paragraph('Reference to E-3707 and E-4515')
    attachment.save(folder / 'Supplier report.docx')
    assert service.preview_submit('P1').status == 'ready'
    for name, form in [('Save As.docx', None), ('Save As.bin', None), ('Second report.docx', '3707'),
                       ('Renamed.docx', '4515'), ('Report backup.docx', None)]:
        path = folder / name
        if form:
            doc = Document()
            footer = doc.sections[0].footer.paragraphs[0]
            footer.add_run('E-')
            footer.add_run(form + '_F')
            doc.save(path)
        elif name.startswith('Save'):
            path.write_bytes((root / proof['files'][1]['relative_path']).read_bytes())
        else:
            path.write_bytes(b'old copy')
        assert service.preview_submit('P1').blockers, name
        path.unlink()


def test_projects_without_a_report_still_reject_technical_files_and_hidden_reports(tmp_path):
    from docx import Document
    service, _, paths = _service(tmp_path)
    (paths['local'] / 'application.txt').write_bytes(b'ordinary')
    plan = service.preview_sync('P1')
    service.execute_sync('P1', PublicFolderWorkflowExecuteCommand(plan.preview_hash, True, confirm_directory_creation=True))
    ready = service.preview_submit('P1')
    assert ready.status == 'ready'
    debris = ready.public_open_path / '.cl-interrupted.tmp'
    debris.write_bytes(b'temporary')
    assert service.preview_submit('P1').blockers
    debris.unlink()
    report = Document()
    report.sections[0].footer.paragraphs[0].text = 'E-4515'
    report.save(paths['local'] / 'Another document.docx')
    with pytest.raises(PublicFolderWorkflowBlockedError):
        service.execute_submit('P1', PublicFolderWorkflowExecuteCommand(ready.preview_hash, True))
