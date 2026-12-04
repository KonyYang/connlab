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


def synced(tmp_path):
    service, repo, paths = _service(tmp_path)
    names = ['DL-2026-06-001 Internal Report.docx', 'DL-2026-06-001-CR Customer Report.docx']
    files = []
    for name in names:
        (paths['local'] / name).write_bytes(name.encode())
        files.append({'relative_path': name, 'sha256': sha256(name.encode()).hexdigest()})
    sync = service.preview_sync('P1')
    service.execute_sync('P1', PublicFolderWorkflowExecuteCommand(sync.preview_hash, True, confirm_directory_creation=True))
    proof = dict(operation_id='reviewed', files=files)
    service._report_submission = lambda project, public_folder: proof
    return service, repo, proof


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
    def changed(source, target):
        move(source, target)
        (target / proof['files'][1]['relative_path']).write_bytes(b'changed')
    monkeypatch.setattr(service._gateway, 'move_directory_no_overwrite', changed)
    result = service.execute_submit('P1', PublicFolderWorkflowExecuteCommand(preview.preview_hash, True))
    assert result.status == 'failed'
    assert report_protection(repo.get_state('P1'))
    assert service.preview_submit('P1').blockers
    name = proof['files'][1]['relative_path']
    (preview.public_closed_path / name).write_bytes(name.encode())
    recovery = service.preview_submit('P1')
    assert service.execute_submit('P1', PublicFolderWorkflowExecuteCommand(recovery.preview_hash, True)).status == 'completed'


def test_technical_report_files_never_travel_in_a_reviewed_package(tmp_path):
    service, _, _ = synced(tmp_path)
    preview = service.preview_submit('P1')
    (preview.public_open_path / 'History').mkdir()
    (preview.public_open_path / 'History' / 'old.docx').write_bytes(b'backup')
    assert service.preview_submit('P1').blockers
