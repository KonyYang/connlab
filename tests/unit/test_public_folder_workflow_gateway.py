from __future__ import annotations

from pathlib import Path
import os
import errno
import shutil
import stat

import pytest

from backend.infrastructure.files.public_folder_workflow_gateway import (
    PublicFolderWorkflowGateway,
    PublicFolderWorkflowTargetChangedError,
)


@pytest.mark.parametrize(("operation", "filesystem_call"), [
    ("fingerprint", "open"),
    ("list_files", "rglob"),
    ("list_directories", "rglob"),
])
def test_shared_gateway_reads_preserve_ordinary_os_error_paths(tmp_path, monkeypatch, operation, filesystem_call):
    failure = PermissionError(errno.EACCES, "Could not read the share", r"\\?\UNC\server\share\file")

    def fail(*args, **kwargs):
        raise failure

    monkeypatch.setattr(Path, filesystem_call, fail)
    with pytest.raises(PermissionError) as error:
        getattr(PublicFolderWorkflowGateway(), operation)(tmp_path)

    assert error.value is failure
    assert failure.filename == r"\\server\share\file"


def test_gateway_copy_new_file_does_not_overwrite_existing_target(tmp_path: Path) -> None:
    gateway = PublicFolderWorkflowGateway()
    source = tmp_path / "local" / "a.txt"
    target = tmp_path / "public" / "a.txt"
    source.parent.mkdir()
    target.parent.mkdir()
    source.write_text("local", encoding="utf-8")
    target.write_text("human", encoding="utf-8")

    with pytest.raises(PublicFolderWorkflowTargetChangedError):
        gateway.copy_new_file(source, target)

    assert target.read_text(encoding="utf-8") == "human"


def test_new_file_publishes_the_verified_staged_bytes_without_a_second_copy(tmp_path: Path, monkeypatch) -> None:
    gateway = PublicFolderWorkflowGateway()
    source = tmp_path / "local"
    target = tmp_path / "public" / "report.docx"
    source.write_bytes(b"reviewed report")
    target.parent.mkdir()
    fingerprint = gateway.fingerprint
    expected = fingerprint(source)
    verified_files = []

    def note_verified_file(path):
        result = fingerprint(path)
        verified_files.append(path.stat())
        return result

    monkeypatch.setattr(gateway, "fingerprint", note_verified_file)
    gateway.copy_new_file(source, target, expected_source_fingerprint=expected)

    assert len(verified_files) == 1
    assert os.path.samestat(verified_files[0], target.stat())
    assert target.read_bytes() == source.read_bytes()
    assert list(target.parent.iterdir()) == [target]


def test_new_file_publish_preserves_file_arriving_after_staged_verification(tmp_path: Path, monkeypatch) -> None:
    gateway = PublicFolderWorkflowGateway()
    source, target = tmp_path / "local", tmp_path / "public" / "file"
    target.parent.mkdir()
    source.write_bytes(b"local")
    fingerprint = gateway.fingerprint
    expected = fingerprint(source)

    def colleague_arrives(path):
        digest = fingerprint(path)
        target.write_bytes(b"colleague")
        return digest

    monkeypatch.setattr(gateway, "fingerprint", colleague_arrives)
    with pytest.raises(PublicFolderWorkflowTargetChangedError, match="appeared"):
        gateway.copy_new_file(source, target, expected_source_fingerprint=expected)
    assert target.read_bytes() == b"colleague"
    assert list(target.parent.iterdir()) == [target]


@pytest.mark.parametrize("replace_parent", [False, True])
def test_new_file_publish_rejects_replaced_stage_and_keeps_new_occupant(tmp_path: Path, monkeypatch, replace_parent) -> None:
    gateway = PublicFolderWorkflowGateway()
    source, target = tmp_path / "local", tmp_path / "public" / "file"
    target.parent.mkdir()
    source.write_bytes(b"local")
    fingerprint = gateway.fingerprint
    expected = fingerprint(source)
    occupied = []

    def replace_stage(path):
        digest = fingerprint(path)
        if replace_parent:
            target.parent.rename(tmp_path / "moved public folder")
            target.parent.mkdir()
        else:
            path.rename(tmp_path / "moved stage")
        path.write_bytes(b"another user's file")
        occupied.append(path)
        return digest

    monkeypatch.setattr(gateway, "fingerprint", replace_stage)
    with pytest.raises(PublicFolderWorkflowTargetChangedError, match="changed"):
        gateway.copy_new_file(source, target, expected_source_fingerprint=expected)
    assert not target.exists()
    assert occupied[0].read_bytes() == b"another user's file"


def test_successful_new_file_publish_leaves_later_occupant_of_temporary_name(tmp_path: Path, monkeypatch) -> None:
    import backend.infrastructure.files.public_folder_workflow_gateway as module

    gateway = PublicFolderWorkflowGateway()
    source, target = tmp_path / "local", tmp_path / "public" / "file"
    target.parent.mkdir()
    source.write_bytes(b"local")
    rename = module._rename_sync_file
    occupied = []

    def rename_then_claim_old_name(staged, destination):
        rename(staged, destination)
        staged.write_bytes(b"later file")
        occupied.append(staged)

    monkeypatch.setattr(module, "_rename_sync_file", rename_then_claim_old_name)
    gateway.copy_new_file(source, target, expected_source_fingerprint=gateway.fingerprint(source))
    assert target.read_bytes() == b"local"
    assert occupied[0].read_bytes() == b"later file"


def test_failed_fallback_copy_retains_destination_for_review(tmp_path: Path, monkeypatch) -> None:
    import backend.infrastructure.files.public_folder_workflow_gateway as module

    def unsupported(source, destination):
        raise OSError(errno.ENOTSUP, "no atomic rename")

    monkeypatch.setattr(module, "_rename_sync_file", unsupported)
    gateway = PublicFolderWorkflowGateway()
    source = tmp_path / "source.txt"
    target = tmp_path / "public" / "target.txt"
    source.write_text("source", encoding="utf-8")
    target.parent.mkdir()
    original = shutil.copyfileobj
    def fail_destination_copy(source_handle, target_handle, *args, **kwargs):
        if isinstance(target_handle.name, int):
            target_handle.write(b"partial")
            raise OSError("simulated write error")
        return original(source_handle, target_handle, *args, **kwargs)
    monkeypatch.setattr(shutil, "copyfileobj", fail_destination_copy)
    with pytest.raises(PublicFolderWorkflowTargetChangedError, match="Review it manually"):
        gateway.copy_new_file(source, target)
    assert target.read_bytes() == b"partial"


@pytest.mark.parametrize("winerror", [1, 50, 120, 3, 5, None])
def test_windows_share_uses_exclusive_copy_only_when_rename_is_unsupported(tmp_path: Path, monkeypatch, winerror) -> None:
    import backend.infrastructure.files.public_folder_workflow_gateway as module

    source, target = tmp_path / "local", tmp_path / "public" / "file"
    target.parent.mkdir()
    source.write_bytes(b"requested")
    error = OSError(errno.EINVAL if winerror != 5 else errno.EACCES, "rename refused")
    if winerror is not None:
        error.winerror = winerror

    def fail_rename(staged, destination):
        raise error

    monkeypatch.setattr(module, "_rename_sync_file", fail_rename)
    gateway = PublicFolderWorkflowGateway()
    digest = gateway.fingerprint(source)
    if winerror in {1, 50, 120}:
        gateway.copy_new_file(source, target, expected_source_fingerprint=digest)
        assert target.read_bytes() == b"requested"
    else:
        with pytest.raises(OSError) as failure:
            gateway.copy_new_file(source, target, expected_source_fingerprint=digest)
        assert failure.value is error
        assert not target.exists()


def _sync_replacement(tmp_path: Path):
    local = tmp_path / "local"
    public = tmp_path / "public"
    project = public / "Open" / "2026" / "project"
    local.mkdir()
    project.mkdir(parents=True)
    source = local / "report.docx"
    target = project / source.name
    source.write_bytes(b"new local")
    target.write_bytes(b"first")
    backup = local / "History" / "Sync backups" / "run" / source.name
    info = project.stat()
    gateway = PublicFolderWorkflowGateway()
    arguments = dict(local_root=local, public_root=public, public_project_root=(project, (info.st_dev, info.st_ino)),
                     backup_path=backup, expected_public_fingerprint=gateway.fingerprint(target),
                     expected_source_fingerprint=gateway.fingerprint(source))
    return gateway, source, target, backup, arguments


def test_gateway_replace_managed_file_requires_expected_fingerprint(tmp_path: Path) -> None:
    gateway, source, target, backup, arguments = _sync_replacement(tmp_path)
    arguments["expected_public_fingerprint"] = "not-current"

    with pytest.raises(PublicFolderWorkflowTargetChangedError, match="content changed"):
        gateway.replace_managed_file(source, target, **arguments)
    assert target.read_bytes() == b"first"
    assert not backup.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows read-only attribute")
@pytest.mark.parametrize("changed_on_capture", [False, True])
def test_windows_readonly_public_file_is_retained(tmp_path: Path, monkeypatch, changed_on_capture) -> None:
    import backend.infrastructure.files.public_folder_workflow_gateway as gateway_module

    gateway, source, target, backup, arguments = _sync_replacement(tmp_path)
    original = gateway_module._rename_sync_file

    def mark_readonly_before_capture(old, new):
        if old == target:
            target.chmod(stat.S_IREAD)
        original(old, new)

    if changed_on_capture:
        monkeypatch.setattr(gateway_module, "_rename_sync_file", mark_readonly_before_capture)
    else:
        target.chmod(stat.S_IREAD)
    try:
        with pytest.raises(PublicFolderWorkflowTargetChangedError, match="read-only"):
            gateway.replace_managed_file(source, target, **arguments)
        assert target.read_bytes() == b"first"
        assert target.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
        assert backup.exists() == changed_on_capture
        assert not list(arguments["public_root"].rglob(".connlab-sync-*"))
    finally:
        if target.exists():
            target.chmod(stat.S_IWRITE)


@pytest.mark.skipif(os.name != "nt", reason="Windows read-only attribute")
def test_disposable_readonly_incoming_copy_is_cleaned_after_conflict(tmp_path: Path, monkeypatch) -> None:
    import backend.infrastructure.files.public_folder_workflow_gateway as gateway_module

    gateway, source, target, backup, arguments = _sync_replacement(tmp_path)
    source.chmod(stat.S_IREAD)
    original = gateway_module._rename_sync_file

    def competing_install(old, new):
        if old.name == "incoming" and new == target:
            target.write_bytes(b"colleague's edit")
        original(old, new)

    monkeypatch.setattr(gateway_module, "_rename_sync_file", competing_install)
    try:
        with pytest.raises(PublicFolderWorkflowTargetChangedError, match="retained locally"):
            gateway.replace_managed_file(source, target, **arguments)
        assert target.read_bytes() == b"colleague's edit"
        assert backup.read_bytes() == b"first"
        assert source.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
        assert not list(arguments["public_root"].rglob(".connlab-sync-*"))
    finally:
        source.chmod(stat.S_IWRITE)


def test_backup_failure_blocks_public_replace(tmp_path: Path, monkeypatch) -> None:
    gateway, source, target, backup, arguments = _sync_replacement(tmp_path)
    original = gateway.copy_new_file

    def backup_failed(old, new, **kwargs):
        if new == backup:
            raise PermissionError("History unavailable")
        original(old, new, **kwargs)

    monkeypatch.setattr(gateway, "copy_new_file", backup_failed)
    with pytest.raises(PermissionError, match="History unavailable"):
        gateway.replace_managed_file(source, target, **arguments)
    assert target.read_bytes() == b"first"
    assert not list(arguments["public_root"].rglob(".connlab-sync-*"))


def test_sync_cannot_write_backup_inside_public_tree(tmp_path: Path) -> None:
    gateway, source, target, backup, arguments = _sync_replacement(tmp_path)
    arguments["backup_path"] = arguments["public_root"] / "Sync backups" / source.name

    with pytest.raises(PublicFolderWorkflowTargetChangedError, match="local project"):
        gateway.replace_managed_file(source, target, **arguments)
    assert target.read_bytes() == b"first"
    assert not arguments["backup_path"].exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows volume classification")
@pytest.mark.parametrize("volume_type", [0, 4])
def test_sync_backup_rejects_unknown_or_network_mapped_drive(tmp_path: Path, monkeypatch, volume_type) -> None:
    import ctypes

    gateway, source, target, backup, arguments = _sync_replacement(tmp_path)
    monkeypatch.setattr(ctypes.windll.kernel32, "GetDriveTypeW", lambda drive: volume_type)
    with pytest.raises(PublicFolderWorkflowTargetChangedError, match="on a local drive"):
        gateway.replace_managed_file(source, target, **arguments)
    assert target.read_bytes() == b"first"
    assert not backup.exists()


def test_gateway_moves_directory_without_overwrite(tmp_path: Path) -> None:
    gateway = PublicFolderWorkflowGateway()
    source = tmp_path / "Open" / "2026" / "DL-1"
    target = tmp_path / "Closed" / "2026" / "DL-1"
    source.mkdir(parents=True)
    target.parent.mkdir(parents=True)
    (source / "file.txt").write_text("content", encoding="utf-8")

    gateway.move_directory_no_overwrite(source, target)

    assert not source.exists()
    assert (target / "file.txt").read_text(encoding="utf-8") == "content"


def test_gateway_refuses_move_when_parent_does_not_exist(tmp_path: Path) -> None:
    gateway = PublicFolderWorkflowGateway()
    source = tmp_path / "Open" / "2026" / "DL-1"
    target = tmp_path / "Closed" / "2026" / "DL-1"
    source.mkdir(parents=True)
    with pytest.raises(OSError):
        gateway.move_directory_no_overwrite(source, target)
    assert source.is_dir()
    assert not target.parent.exists()


def test_gateway_does_not_replace_directory_created_during_move(tmp_path: Path, monkeypatch) -> None:
    import backend.infrastructure.files.public_folder_workflow_gateway as gateway_module

    source = tmp_path / "Open" / "2026" / "DL-1"
    target = tmp_path / "Closed" / "2026" / "DL-1"
    source.mkdir(parents=True)
    target.parent.mkdir(parents=True)
    (source / "file.txt").write_text("source", encoding="utf-8")
    real_rename = gateway_module._rename_directory_no_replace

    def create_target_then_rename(source_path, target_path):
        target_path.mkdir()
        return real_rename(source_path, target_path)

    monkeypatch.setattr(gateway_module, "_rename_directory_no_replace", create_target_then_rename)
    with pytest.raises(OSError):
        PublicFolderWorkflowGateway().move_directory_no_overwrite(source, target)

    assert target.is_dir()
    assert not list(target.iterdir())
    assert (source / "file.txt").read_text(encoding="utf-8") == "source"


def test_gateway_reports_cross_device_move_without_copying(tmp_path: Path, monkeypatch) -> None:
    import backend.infrastructure.files.public_folder_workflow_gateway as gateway_module
    source = tmp_path / "Open" / "2026" / "DL-1"
    target = tmp_path / "Closed" / "2026" / "DL-1"
    source.mkdir(parents=True)
    target.parent.mkdir(parents=True)
    def cross_device(_source, _target):
        raise OSError(errno.EXDEV, "cross-device")
    monkeypatch.setattr(gateway_module, "_rename_directory_no_replace", cross_device)
    with pytest.raises(PublicFolderWorkflowTargetChangedError, match="remains unchanged"):
        PublicFolderWorkflowGateway().move_directory_no_overwrite(source, target)
    assert source.is_dir()
    assert not target.exists()


def test_interrupted_closed_copy_leaves_no_partial_history(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "Closed"
    source.mkdir()
    (source / "report.docx").write_bytes(b"approved report")
    target = tmp_path / "local" / "archive"

    def interrupted_copy(_source, destination):
        destination.mkdir()
        (destination / "report.docx").write_bytes(b"partial")
        raise OSError("share disconnected")

    monkeypatch.setattr(shutil, "copytree", interrupted_copy)
    with pytest.raises(OSError, match="share disconnected"):
        PublicFolderWorkflowGateway().copy_tree_no_overwrite(source, target)

    assert list(target.parent.iterdir()) == []
    assert (source / "report.docx").read_bytes() == b"approved report"


def test_closed_copy_preserves_destination_created_during_copy(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "Closed"
    source.mkdir()
    (source / "report.docx").write_bytes(b"approved report")
    target = tmp_path / "local" / "archive"
    copytree = shutil.copytree

    def copy_while_destination_appears(source_path, destination):
        copytree(source_path, destination)
        if destination != target:
            target.mkdir()

    monkeypatch.setattr(shutil, "copytree", copy_while_destination_appears)
    with pytest.raises(PublicFolderWorkflowTargetChangedError, match="Local pull target already exists"):
        PublicFolderWorkflowGateway().copy_tree_no_overwrite(source, target)

    assert target.is_dir()
    assert list(target.iterdir()) == []
    assert list(target.parent.iterdir()) == [target]


def test_gateway_pull_uses_unique_history_target(tmp_path: Path) -> None:
    gateway = PublicFolderWorkflowGateway()
    current = tmp_path / "DL-1"
    current.mkdir()
    existing = tmp_path / "DL-1 - Pull 20260630T0100000000"
    existing.mkdir()

    target = gateway.unique_history_target(current, "2026-06-30T01:00:00+00:00")

    assert target.name == "DL-1 - Pull 20260630T0100000000 (2)"


def test_backup_update_never_replaces_public_file_arriving_during_install(tmp_path: Path, monkeypatch) -> None:
    import backend.infrastructure.files.public_folder_workflow_gateway as module
    gateway, source, target, backup, arguments = _sync_replacement(tmp_path)
    rename = module._rename_sync_file

    def concurrent_write(old, new):
        if new == target and old.name == "incoming":
            assert backup.read_bytes() == b"first"
            target.write_bytes(b"colleague")
        rename(old, new)

    monkeypatch.setattr(module, "_rename_sync_file", concurrent_write)
    with pytest.raises(PublicFolderWorkflowTargetChangedError, match="retained locally"):
        gateway.replace_managed_file(source, target, **arguments)
    assert target.read_bytes() == b"colleague"
    assert backup.read_bytes() == b"first"
    assert not list(arguments["public_root"].rglob(".connlab-sync-*"))


@pytest.mark.parametrize("competing_install", [False, True])
def test_captured_public_edit_preserved_after_concurrent_changes(tmp_path: Path, monkeypatch, competing_install) -> None:
    import backend.infrastructure.files.public_folder_workflow_gateway as module

    gateway, source, target, backup, arguments = _sync_replacement(tmp_path)
    edited = b"colleague changed at capture"
    separate_file = b"other colleague"
    rename = module._rename_sync_file

    def change_during_capture(old, new):
        if old == target and new.name == "previous":
            target.write_bytes(edited)
            rename(old, new)
            if competing_install:
                target.write_bytes(separate_file)
            return
        rename(old, new)

    monkeypatch.setattr(module, "_rename_sync_file", change_during_capture)
    expected = "retained locally" if competing_install else "restored"
    with pytest.raises(PublicFolderWorkflowTargetChangedError, match=expected):
        gateway.replace_managed_file(source, target, **arguments)
    assert backup.read_bytes() == b"first"
    if competing_install:
        assert target.read_bytes() == separate_file
        recovered, = backup.parent.glob("Concurrent public version - */report.docx")
        assert recovered.read_bytes() == edited
    else:
        assert target.read_bytes() == edited
    assert not list(arguments["public_root"].rglob(".connlab-sync-*"))
