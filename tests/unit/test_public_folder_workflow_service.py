from __future__ import annotations

from datetime import date
import json
import os
import threading
from pathlib import Path

import pytest

from backend.application.official_project_folder_check_service import OfficialFolderCheckPreview
from backend.application.official_project_workspace_service import OfficialWorkspaceRecord
from backend.application.public_folder_path_resolver import PublicFolderPathError, PublicFolderPathResolver
from backend.application.public_folder_workflow_service import (
    PublicFolderWorkflowBlockedError,
    PublicFolderWorkflowConflictError,
    PublicFolderWorkflowExecuteCommand,
    PublicFolderWorkflowService,
    PublicFolderWorkflowState,
    PublicFolderWorkflowFileRecord,
)
from backend.application.public_folder_year_resolver import PublicFolderYearResolver
from backend.domain import Project, ProjectStatus
from backend.infrastructure.files.public_folder_workflow_gateway import PublicFolderWorkflowGateway


def test_path_resolver_blocks_missing_public_root(tmp_path: Path) -> None:
    resolver = PublicFolderPathResolver()

    with pytest.raises(PublicFolderPathError):
        resolver.resolve(
            public_root=tmp_path / "missing",
            year=2026,
            project_folder_name="DL-1 Product",
        )

    assert not (tmp_path / "missing").exists()


def test_context_reports_existing_local_official_folder_as_available(tmp_path: Path) -> None:
    service, _repository, _paths = _service(tmp_path)

    context = service.context("P1")

    assert context.local_official_folder_available is True


def test_context_reports_public_project_folder_availability(tmp_path: Path) -> None:
    service, _repository, _paths = _service(tmp_path)
    context = service.context("P1")
    assert context.public_open_folder_available is False
    context.public_open_path.mkdir(parents=True)
    assert service.context("P1").public_open_folder_available is False
    _bind(service)
    assert service.context("P1").public_open_folder_available is True


def test_laboratory_share_sync_submit_and_pull_use_the_named_year_folders(tmp_path):
    service, repository, paths = _service(tmp_path, existing_years=False, public_name="Lab Projects Folder")
    root = paths["public"]
    short = root / "Open" / "2026" / paths["local"].name
    short.mkdir(parents=True)
    (short / "manual.txt").write_bytes(b"keep")
    (paths["local"] / "report.docx").write_bytes(b"approved content")
    opened = root / "Open projects" / "2026" / paths["local"].name
    closed = root / "Closed Projects" / "2026" / paths["local"].name

    preview = service.preview_sync("P1")
    assert preview.public_open_path == opened
    assert any(str(opened.parent.parent) in msg for msg in preview.blockers)
    assert not opened.parent.parent.exists()
    opened.parent.mkdir(parents=True)
    preview = service.preview_sync("P1")
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview.preview_hash, True, True))
    assert result.status == "completed"
    assert service.context("P1").public_open_folder_available
    assert (opened / "report.docx").read_bytes() == b"approved content"

    (root / "Closed" / "2026").mkdir(parents=True)
    pending = service.preview_submit("P1")
    assert pending.public_closed_path == closed
    assert any(str(closed.parent.parent) in msg for msg in pending.blockers)
    assert not closed.parent.parent.exists()
    closed.parent.mkdir(parents=True)
    pending = service.preview_submit("P1")
    assert service.execute_submit("P1", PublicFolderWorkflowExecuteCommand(pending.preview_hash, True)).status == "completed"
    assert not opened.exists()
    assert (closed / "report.docx").read_bytes() == b"approved content"
    assert service.context("P1").public_closed_folder_available
    assert Path(json.loads(repository.get_state("P1").binding_json)["path"]) == closed
    pull = service.preview_pull("P1")
    assert service.execute_pull("P1", PublicFolderWorkflowExecuteCommand(pull.preview_hash, True)).status == "completed"
    assert (pull.target_path / "report.docx").read_bytes() == b"approved content"
    assert list(short.iterdir()) == [short / "manual.txt"]
    assert (short / "manual.txt").read_bytes() == b"keep"
    assert not list((root / "Closed" / "2026").iterdir())


@pytest.mark.skipif(os.name != "nt", reason="Windows UNC and mapped drive semantics")
@pytest.mark.parametrize(("configured", "resolved", "open_name"), [
    (r"\\ap-don-lab02\DGRDLAB\DG Product Test Laboratory\Lab Projects Folder",
     r"\\ap-don-lab02\DGRDLAB\DG Product Test Laboratory\Lab Projects Folder", "Open projects"),
    (r"\\server\LAB PROJECTS FOLDER", r"\\server\LAB PROJECTS FOLDER", "Open projects"),
    ("Z:/", r"\\?\UNC\server\Lab Projects Folder", "Open projects"),
    ("Z:/", r"\\server\public\Lab Projects Folder", "Open projects"),
    (r"\\server\public\Other", r"\\server\public\Other", "Open"),
    (r"\\server\Lab Projects Folder\Unrelated", r"\\server\Lab Projects Folder\Unrelated", "Open"),
])
def test_windows_public_roots_select_layout_without_probing_the_share(
    configured, resolved, open_name, monkeypatch,
):
    from backend.infrastructure.files.windows_io_path import windows_io_path

    configured_path = Path(configured)
    native = windows_io_path(configured_path)
    resolved_path = Path(resolved)
    monkeypatch.setattr(Path, "is_dir", lambda path: path == native)
    monkeypatch.setattr(Path, "resolve", lambda path: resolved_path if path == native else pytest.fail(str(path)))
    paths = PublicFolderPathResolver().resolve(public_root=configured_path, year=2026,
        project_folder_name="DL-2026-11-101 Product", check_open=False, check_closed=False)
    expected = Path("\\\\" + resolved[8:]) if resolved.startswith("\\\\?\\UNC\\") else resolved_path
    assert paths.open_year_path == expected / open_name / "2026"


@pytest.mark.skipif(os.name != "nt", reason="Windows compares directory names case-insensitively")
def test_lab_working_association_retains_baseline_after_root_case_change_and_review(tmp_path):
    from dataclasses import replace

    service, repo, paths = _service(tmp_path, public_name="Lab Projects Folder", existing_years=False)
    root = paths["public"]
    (root / "Open projects" / "2026").mkdir(parents=True)
    file = paths["local"] / "managed.txt"
    file.write_text("original", encoding="utf-8")
    preview = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview.preview_hash, True, True))

    state = repo.get_state("P1")
    saved = json.loads(state.binding_json)
    saved["root"] = str(root.with_name("LAB PROJECTS FOLDER"))
    repo.save_state(replace(state, binding_json=json.dumps(saved)))
    assert service.context("P1").public_open_folder_available
    assert service.binding_preview("P1")["status"] == "bound"

    # A registered short layout requires a review, even when its year and project
    # directory were moved intact to the corrected location.
    saved["path"] = str(root / "Open" / "2026" / paths["local"].name)
    repo.save_state(replace(state, binding_json=json.dumps(saved)))
    assert not service.context("P1").public_open_folder_available
    choice = service.binding_preview("P1")
    assert choice["status"] == "review_required"
    service.confirm_binding("P1", choice["expected_context"], choice["candidates"][0]["candidate_id"])

    file.write_text("changed locally", encoding="utf-8")
    preview = service.preview_sync("P1")
    item = next(i for i in preview.items if i.relative_path == Path("managed.txt"))
    assert item.action == "update"
    assert item.public_path.read_text(encoding="utf-8") == "original"


@pytest.mark.skipif(os.name != "nt", reason="Windows compares directory names case-insensitively")
def test_pending_lab_submit_can_resume_with_prior_closed_spelling(tmp_path):
    from dataclasses import replace

    service, repo, paths = _service(tmp_path, public_name="Lab Projects Folder", existing_years=False)
    root = paths["public"]
    (root / "Open projects" / "2026").mkdir(parents=True)
    (root / "Closed Projects" / "2026").mkdir(parents=True)
    _bind(service)
    closed = service.context("P1").public_closed_path
    service.bindings.prepare_submit("P1", closed)
    state = repo.get_state("P1")
    binding = json.loads(state.binding_json)
    binding["root"] = str(root.with_name("LAB PROJECTS FOLDER"))
    binding["pending_submit"]["target"] = str(root / "Closed projects" / "2026" / closed.name)
    repo.save_state(replace(state, binding_json=json.dumps(binding)))
    Path(binding["path"]).rename(closed)

    preview = service.preview_submit("P1")
    assert preview.status == "ready"
    assert service.execute_submit("P1", PublicFolderWorkflowExecuteCommand(preview.preview_hash, True)).status == "completed"
    assert service.context("P1").public_closed_folder_available


def test_public_paths_use_short_names_for_local_public_root(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path, existing_years=False)
    context = service.context("P1")
    assert context.public_open_path == paths["public"] / "Open" / "2026" / paths["local"].name
    assert context.public_closed_path == paths["public"] / "Closed" / "2026" / paths["local"].name


def test_sync_requires_existing_open_year_and_reports_missing_path(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path, existing_years=False)
    (paths["local"] / "file.txt").write_text("data", encoding="utf-8")
    (paths["public"] / "Open").mkdir()
    preview = service.preview_sync("P1")
    missing = paths["public"] / "Open" / "2026"
    assert preview.status == "blocked"
    assert any(str(missing) in message and "create" in message.lower() for message in preview.blockers)
    with pytest.raises(PublicFolderWorkflowBlockedError):
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
            preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True,
        ))
    assert not missing.exists()


def test_sync_only_needs_open_year_and_requires_creation_confirmation(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path, existing_years=False)
    (paths["public"] / "Open" / "2026").mkdir(parents=True)
    (paths["local"] / "nested").mkdir()
    (paths["local"] / "nested" / "file.txt").write_text("data", encoding="utf-8")
    preview = service.preview_sync("P1")
    assert preview.status == "ready"
    assert "create_missing_public_directories" in preview.required_confirmations
    with pytest.raises(PublicFolderWorkflowBlockedError, match="Directory creation"):
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
            preview_hash=preview.preview_hash, confirmed=True,
        ))
    assert not preview.public_open_path.exists()
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
        preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True,
    ))
    assert result.status == "completed"
    assert (preview.public_open_path / "nested" / "file.txt").read_text(encoding="utf-8") == "data"
    assert not (paths["public"] / "Closed").exists()


def test_sync_blocks_when_closed_location_cannot_be_checked(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path, existing_years=False)
    (paths["public"] / "Open" / "2026").mkdir(parents=True)
    closed = paths["public"] / "Closed"
    closed.write_text("not a directory", encoding="utf-8")
    (paths["local"] / "file.txt").write_text("data", encoding="utf-8")
    assert service.context("P1").closed_archive_status == "blocked"
    preview = service.preview_sync("P1")
    assert preview.status == "blocked" and any(str(closed) in reason for reason in preview.blockers)
    with pytest.raises(PublicFolderWorkflowBlockedError):
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview.preview_hash, True, True))
    assert not preview.public_open_path.exists()
    assert closed.read_text(encoding="utf-8") == "not a directory"


def test_submit_requires_closed_year_but_does_not_create_it(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path, existing_years=False)
    (paths["public"] / "Open" / "2026").mkdir(parents=True)
    (paths["local"] / "file.txt").write_text("data", encoding="utf-8")
    sync = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
        preview_hash=sync.preview_hash, confirmed=True, confirm_directory_creation=True,
    ))
    closed = paths["public"] / "Closed"
    preview = service.preview_submit("P1")
    assert preview.status == "blocked"
    assert any(str(closed) in message and "create" in message.lower() for message in preview.blockers)
    with pytest.raises(PublicFolderWorkflowBlockedError):
        service.execute_submit("P1", PublicFolderWorkflowExecuteCommand(
            preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True,
        ))
    assert not closed.exists()
    assert (sync.public_open_path / "file.txt").exists()


def test_missing_year_directory_after_preview_is_never_recreated(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path)
    (paths["local"] / "file.txt").write_text("data", encoding="utf-8")
    preview = service.preview_sync("P1")
    year = paths["public"] / "Open" / "2026"
    year.rename(year.with_name("removed-year"))
    with pytest.raises(PublicFolderWorkflowBlockedError, match="create it manually") as exc:
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
            preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True,
        ))
    assert str(year) in str(exc.value)
    assert not year.exists()


def test_missing_year_can_be_created_manually_before_retry(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path, existing_years=False)
    (paths["local"] / "file.txt").write_text("data", encoding="utf-8")
    first = service.preview_sync("P1")
    assert first.status == "blocked"
    year = paths["public"] / "Open" / "2026"
    year.mkdir(parents=True)
    retry = service.preview_sync("P1")
    assert retry.status == "ready"
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
        preview_hash=retry.preview_hash, confirmed=True, confirm_directory_creation=True,
    ))
    assert result.status == "completed"
    assert (year / paths["local"].name / "file.txt").read_text(encoding="utf-8") == "data"


def test_year_removed_after_execute_preview_reports_path_without_recreating(tmp_path: Path, monkeypatch) -> None:
    service, _, paths = _service(tmp_path)
    (paths["local"] / "file.txt").write_text("data", encoding="utf-8")
    preview = service.preview_sync("P1")
    year = paths["public"] / "Open" / "2026"
    original = service.preview_sync
    def remove_year_after_preview(project_id):
        fresh = original(project_id)
        year.rename(year.with_name("removed-year"))
        return fresh
    monkeypatch.setattr(service, "preview_sync", remove_year_after_preview)
    with pytest.raises(PublicFolderWorkflowBlockedError, match="create it manually") as exc:
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
            preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True,
        ))
    assert str(year) in str(exc.value)
    assert not year.exists()


def test_public_year_removed_during_file_copy_is_not_recreated(tmp_path: Path, monkeypatch) -> None:
    service, _, paths = _service(tmp_path)
    (paths["local"] / "file.txt").write_text("data", encoding="utf-8")
    preview = service.preview_sync("P1")
    original = PublicFolderWorkflowGateway.copy_new_file
    year = paths["public"] / "Open" / "2026"
    def remove_year(gateway, source, target, **kwargs):
        year.rename(year.with_name("removed-year"))
        return original(gateway, source, target, **kwargs)
    monkeypatch.setattr(PublicFolderWorkflowGateway, "copy_new_file", remove_year)
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
        preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True,
    ))
    assert result.status == "failed"
    assert any(str(year) in error and "create it manually" in error for error in result.errors)
    assert not year.exists()


def test_closed_year_removed_during_submit_is_not_recreated(tmp_path: Path, monkeypatch) -> None:
    service, _, paths = _service(tmp_path)
    (paths["local"] / "file.txt").write_text("data", encoding="utf-8")
    sync = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
        preview_hash=sync.preview_hash, confirmed=True, confirm_directory_creation=True,
    ))
    preview = service.preview_submit("P1")
    year = paths["public"] / "Closed" / "2026"
    original = PublicFolderWorkflowGateway.move_directory_no_overwrite
    def remove_year(gateway, source, target):
        year.rename(year.with_name("removed-year"))
        return original(gateway, source, target)
    monkeypatch.setattr(PublicFolderWorkflowGateway, "move_directory_no_overwrite", remove_year)
    result = service.execute_submit("P1", PublicFolderWorkflowExecuteCommand(
        preview_hash=preview.preview_hash, confirmed=True,
    ))
    assert result.status == "failed"
    assert any(str(year) in error and "create it manually" in error for error in result.errors)
    assert not year.exists()
    assert (sync.public_open_path / "file.txt").read_text(encoding="utf-8") == "data"


def test_public_root_name_occupied_by_file_blocks_with_path(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path, existing_years=False)
    open_root = paths["public"] / "Open"
    open_root.write_text("not a directory", encoding="utf-8")
    preview = service.preview_sync("P1")
    assert preview.status == "blocked"
    assert any(str(open_root) in message for message in preview.blockers)
    assert open_root.read_text(encoding="utf-8") == "not a directory"


def test_public_year_occupied_by_file_blocks_with_path(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path, existing_years=False)
    year = paths["public"] / "Open" / "2026"
    year.parent.mkdir()
    year.write_text("not a directory", encoding="utf-8")
    preview = service.preview_sync("P1")
    assert preview.status == "blocked"
    assert any(str(year) in message and "create" in message.lower() for message in preview.blockers)
    assert year.read_text(encoding="utf-8") == "not a directory"


def test_pull_does_not_require_open_directory(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path, existing_years=False)
    closed = paths["public"] / "Closed" / "2026" / paths["local"].name
    closed.mkdir(parents=True)
    (closed / "approved.txt").write_text("approved", encoding="utf-8")
    preview = service.preview_pull("P1")
    assert preview.status == "ready"
    result = service.execute_pull("P1", PublicFolderWorkflowExecuteCommand(
        preview_hash=preview.preview_hash, confirmed=True,
    ))
    assert result.status == "completed"
    assert not (paths["public"] / "Open").exists()


def test_legacy_path_record_never_authorizes_replacing_new_target(tmp_path: Path) -> None:
    service, repository, paths = _service(tmp_path)
    local = paths["local"] / "file.txt"
    local.write_text("new version", encoding="utf-8")
    target = paths["public"] / "Open" / "2026" / paths["local"].name / "file.txt"
    target.parent.mkdir(parents=True)
    target.write_text("old version", encoding="utf-8")
    fingerprint = PublicFolderWorkflowGateway().fingerprint(target)
    repository.save_file(PublicFolderWorkflowFileRecord(
        project_id="P1", relative_path=Path("file.txt"),
        public_path=paths["public"] / "Open projects" / "2026" / paths["local"].name / "file.txt",
        local_fingerprint=fingerprint, public_fingerprint=fingerprint,
        updated_at="2026-01-01", operation_id="legacy",
    ))
    preview = service.preview_sync("P1")
    assert preview.status == "partial"
    item, = preview.items
    assert (item.action, item.reason) == ("conflict", "content_differs")
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
        preview_hash=preview.preview_hash, confirmed=True, confirm_existing_public_folder=True, confirm_updates=True,
    ))
    assert result.items[0].status == "unconfirmed"
    assert target.read_text(encoding="utf-8") == "old version"


def test_sync_leaves_legacy_directories_untouched_and_blocks_duplicate(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path)
    local = paths["local"] / "file.txt"
    local.write_text("current", encoding="utf-8")
    old_open = paths["public"] / "Open projects" / "2026" / paths["local"].name
    old_closed = paths["public"] / "Closed projects" / "2026" / paths["local"].name
    for folder in (old_open, old_closed):
        folder.mkdir(parents=True)
        (folder / "file.txt").write_text("legacy", encoding="utf-8")
    preview = service.preview_sync("P1")
    assert preview.status == "blocked" and any(str(old_closed) in reason for reason in preview.blockers)
    with pytest.raises(PublicFolderWorkflowBlockedError):
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview.preview_hash, True, True))
    assert not (paths["public"] / "Open" / "2026" / paths["local"].name).exists()
    assert (old_open / "file.txt").read_text(encoding="utf-8") == "legacy"
    assert (old_closed / "file.txt").read_text(encoding="utf-8") == "legacy"


def test_context_keeps_recorded_missing_local_official_folder_unavailable(tmp_path: Path) -> None:
    service, _repository, paths = _service(tmp_path)
    paths["local"].rmdir()

    context = service.context("P1")

    assert context.local_official_folder_path == paths["local"]
    assert context.local_official_folder_available is False


def test_sync_execute_copies_to_open_and_records_operation(tmp_path: Path) -> None:
    service, repository, paths = _service(tmp_path)
    (paths["local"] / "Submitted Material").mkdir()
    (paths["local"] / "Submitted Material" / "app.docx").write_text("v1", encoding="utf-8")

    preview = service.preview_sync("P1")
    result = service.execute_sync(
        "P1",
        PublicFolderWorkflowExecuteCommand(
            preview_hash=preview.preview_hash,
            confirmed=True,
            confirm_directory_creation=True,
            operator="tester",
        ),
    )

    copied = paths["public"] / "Open" / "2026" / paths["local"].name / "Submitted Material" / "app.docx"
    assert result.status == "completed"
    assert result.counts["directory_add"] == 2  # Project root and Submitted Material.
    assert copied.read_text(encoding="utf-8") == "v1"
    assert repository.operations[-1].operation_type == "sync"
    assert repository.get_file("P1", Path("Submitted Material/app.docx")) is not None


@pytest.mark.skipif(os.name != "nt", reason="Windows legacy path boundary")
def test_sync_long_submitted_material_installs_and_refreshes_without_native_paths(tmp_path, monkeypatch):
    from backend.infrastructure.files.windows_io_path import windows_io_path

    service, repository, paths = _service(tmp_path)
    local_parent = paths["local"] / "Submitted Material"
    local_parent.mkdir()
    public_parent = paths["public"] / "Open" / "2026" / paths["local"].name / local_parent.name
    filename = "Request " + "sample" * 40
    units = len(str(public_parent).encode("utf-16-le")) // 2 + 1
    filename = filename[: 265 - units - len(".docx")] + ".docx"
    target = public_parent / filename
    assert len(str(target).encode("utf-16-le")) // 2 == 265
    source = windows_io_path(local_parent / filename)
    native_target = windows_io_path(target)
    source.write_bytes(b"submitted material")
    rename = os.rename

    def legacy_rename(source, destination):
        for path in (source, destination):
            name = str(path)
            if not name.startswith("\\\\?\\") and len(name.encode("utf-16-le")) // 2 >= 260:
                raise OSError(2, "The system cannot find the path specified", source, 3, destination)
        rename(source, destination)

    monkeypatch.setattr(os, "rename", legacy_rename)
    preview = service.preview_sync("P1")
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
        preview_hash=preview.preview_hash,
        confirmed=True,
        confirm_directory_creation=True,
    ))

    assert result.status == "completed", result.errors
    assert result.errors == ()
    assert native_target.read_bytes() == b"submitted material"
    assert list(public_parent.iterdir()) == [target]
    relative = target.relative_to(public_parent.parent)
    assert repository.get_file("P1", relative).public_path == target
    assert result.preview.public_open_path == public_parent.parent
    assert any(item.relative_path == relative and item.status == "current" for item in result.preview.items)

    source.write_bytes(b"revised material")
    preview = service.preview_sync("P1")
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
        preview.preview_hash, True, replace_paths=(relative.as_posix(),),
    ))
    assert result.status == "completed", result.errors
    backup_root = service.sync_backup_folder("P1")
    backup_version, = windows_io_path(backup_root).iterdir()
    assert (backup_version / relative).read_bytes() == b"submitted material"
    assert native_target.read_bytes() == b"revised material"
    assert not list(public_parent.parent.parent.glob(".connlab-sync-*"))

    native_target.unlink()
    missing, = service.recheck_conflicts("P1", [relative.as_posix()])
    assert missing.item is not None and missing.item.restore_token
    assert missing.item.public_path == target
    restored, = service.restore_missing("P1", [(relative.as_posix(), missing.item.restore_token)])
    assert restored.status == "restored"
    assert native_target.read_bytes() == b"revised material"
    assert list(public_parent.iterdir()) == [target]


def test_partial_sync_skips_conflict_and_preserves_colleague_files(tmp_path: Path) -> None:
    service, repository, paths = _service(tmp_path)
    (paths["local"] / "conflict.txt").write_text("local", encoding="utf-8")
    (paths["local"] / "new.txt").write_text("new", encoding="utf-8")
    target = paths["public"] / "Open" / "2026" / paths["local"].name
    target.mkdir(parents=True)
    (target / "conflict.txt").write_text("colleague", encoding="utf-8")
    (target / "extra.txt").write_text("extra", encoding="utf-8")
    preview = service.preview_sync("P1")
    assert preview.status == "partial"
    assert "confirm_existing_public_folder" in preview.required_confirmations
    with pytest.raises(PublicFolderWorkflowBlockedError):
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True))
    assert not (target / "new.txt").exists()
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True, confirm_existing_public_folder=True))
    assert result.status == "partial"
    assert result.counts["add"] == 1
    assert result.counts["skip"] == 1
    assert (target / "new.txt").read_text(encoding="utf-8") == "new"
    assert (target / "conflict.txt").read_text(encoding="utf-8") == "colleague"
    assert (target / "extra.txt").read_text(encoding="utf-8") == "extra"
    assert repository.get_file("P1", Path("conflict.txt")) is None


def test_conflicting_directory_skips_entire_subtree_but_copies_other_files(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path)
    (paths["local"] / "blocked").mkdir()
    (paths["local"] / "blocked" / "nested.txt").write_text("nested", encoding="utf-8")
    (paths["local"] / "good.txt").write_text("good", encoding="utf-8")
    target = paths["public"] / "Open" / "2026" / paths["local"].name
    target.mkdir(parents=True)
    (target / "blocked").write_text("colleague", encoding="utf-8")
    preview = service.preview_sync("P1")
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True, confirm_existing_public_folder=True))
    assert result.status == "partial"
    assert (target / "blocked").read_text(encoding="utf-8") == "colleague"
    assert (target / "good.txt").read_text(encoding="utf-8") == "good"
    assert any(item.relative_path == Path("blocked/nested.txt") and item.status == "conflict" for item in result.items)


def test_preview_rejects_file_content_changes_even_if_action_is_unchanged(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path)
    source = paths["local"] / "new.txt"
    source.write_text("first", encoding="utf-8")
    preview = service.preview_sync("P1")
    source.write_text("changed", encoding="utf-8")
    with pytest.raises(PublicFolderWorkflowConflictError, match="stale"):
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True))
    assert not (paths["public"] / "Open" / "2026" / paths["local"].name / "new.txt").exists()


def test_sync_preview_overlaps_file_reads_and_keeps_order_and_conflicts(tmp_path: Path, monkeypatch) -> None:
    service, repository, paths = _service(tmp_path)
    _bind(service)
    target = paths["public"] / "Open" / "2026" / paths["local"].name
    for index in range(10):
        name = f"{index:02}.txt"
        (paths["local"] / name).write_bytes(b"local")
        (target / name).write_bytes(b"local")

    fingerprint = service._gateway.fingerprint
    main_thread = threading.get_ident()
    get_record = repository.get_file
    two_reads_reached = threading.Event()
    active = peak = 0
    lock = threading.Lock()

    def read_record(*args):
        assert threading.get_ident() == main_thread
        return get_record(*args)

    def read_file(path):
        nonlocal active, peak
        if path.parent != target:
            return fingerprint(path)
        with lock:
            active += 1
            peak = max(peak, active)
            if active >= 2:
                two_reads_reached.set()
        try:
            if path.name in {"00.txt", "01.txt"}:
                two_reads_reached.wait(2)
            elif path.name == "02.txt":
                raise OSError("offline file")
            return fingerprint(path)
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(service._gateway, "fingerprint", read_file)
    monkeypatch.setattr(repository, "get_file", read_record)
    preview = service.preview_sync("P1")
    files = [item for item in preview.items if item.kind == "file"]
    assert two_reads_reached.is_set() and 2 <= peak <= 4
    assert [item.relative_path.name for item in files] == [f"{index:02}.txt" for index in range(10)]
    assert files[2].action == "conflict" and "offline file" in files[2].message
    assert sum(item.action == "skip" for item in files) == 9


def test_same_size_public_edit_with_restored_mtime_is_still_a_conflict(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path)
    source = paths["local"] / "report.docx"
    source.write_bytes(b"first")
    _bind(service)
    preview = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview_hash=preview.preview_hash, confirmed=True))
    public = preview.public_open_path / source.name
    timestamp = public.stat()
    public.write_bytes(b"other")
    os.utime(public, ns=(timestamp.st_atime_ns, timestamp.st_mtime_ns))

    checked = service.preview_sync("P1")
    assert checked.items[0].action == "conflict"
    assert public.read_bytes() == b"other"


def test_sync_preview_describes_file_versions_against_last_common_content(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path)
    local = paths["local"]
    for name in ("local.txt", "public.txt", "both.txt", "same.txt"):
        (local / name).write_bytes(b"baseline")
    initial = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(initial.preview_hash, True, True))
    public = initial.public_open_path
    changes = (
        ("local.txt", b"local revision", b"baseline", "local_only", "update"),
        ("public.txt", b"baseline", b"public revision", "public_only", "conflict"),
        ("both.txt", b"local revision", b"public revision", "both_changed", "conflict"),
        ("unknown.txt", b"local version", b"public version", "unknown", "conflict"),
    )
    for name, local_bytes, public_bytes, _, _ in changes:
        (local / name).write_bytes(local_bytes)
        (public / name).write_bytes(public_bytes)
        os.utime(local / name, (1704067200, 1704067200))
        os.utime(public / name, (1704153600, 1704153600))
    (local / "new.txt").write_bytes(b"only one copy")

    preview = service.preview_sync("P1")
    rows = {item.relative_path.as_posix(): item for item in preview.items}
    for name, local_bytes, public_bytes, change_kind, action in changes:
        row = rows[name]
        assert (row.change_kind, row.action) == (change_kind, action)
        assert row.local_size_bytes == len(local_bytes)
        assert row.public_size_bytes == len(public_bytes)
        assert row.local_modified_at == "2024-01-01T00:00:00+00:00"
        assert row.public_modified_at == "2024-01-02T00:00:00+00:00"
    for name in ("new.txt", "same.txt"):
        assert rows[name].change_kind is None
        assert rows[name].local_size_bytes is None
        assert rows[name].public_modified_at is None

    os.utime(public / "both.txt", (1704240000, 1704240000))
    refreshed = service.preview_sync("P1")
    assert refreshed.preview_hash == preview.preview_hash
    assert next(row for row in refreshed.items if row.relative_path.name == "both.txt").public_modified_at == "2024-01-03T00:00:00+00:00"


def test_sync_preview_omits_file_metadata_when_the_version_changes_during_read(tmp_path: Path, monkeypatch) -> None:
    service, _, paths = _service(tmp_path)
    local = paths["local"] / "raced.txt"
    local.write_bytes(b"baseline")
    initial = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(initial.preview_hash, True, True))
    public = initial.public_open_path / local.name
    public.write_bytes(b"first public revision")
    fingerprint = service._gateway.fingerprint

    def change_during_read(path):
        digest = fingerprint(path)
        if path == public:
            path.write_bytes(b"different size after fingerprint")
        return digest

    monkeypatch.setattr(service._gateway, "fingerprint", change_during_read)
    row, = service.preview_sync("P1").items
    assert (row.action, row.reason, row.change_kind) == ("conflict", "content_differs", "unknown")
    assert row.local_size_bytes == len(b"baseline")
    assert row.public_size_bytes is None
    assert row.public_modified_at is None


def test_managed_existing_file_update_is_skipped_without_overwriting(tmp_path: Path) -> None:
    service, repository, paths = _service(tmp_path)
    source = paths["local"] / "old.txt"
    source.write_text("first", encoding="utf-8")
    first = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview_hash=first.preview_hash, confirmed=True, confirm_directory_creation=True))
    source.write_text("updated", encoding="utf-8")
    (paths["local"] / "new.txt").write_text("new", encoding="utf-8")
    preview = service.preview_sync("P1")
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True, confirm_updates=True))
    target = paths["public"] / "Open" / "2026" / paths["local"].name
    assert result.status == "partial"
    assert (target / "old.txt").read_text(encoding="utf-8") == "first"
    assert (target / "new.txt").read_text(encoding="utf-8") == "new"
    assert any(item.relative_path == Path("old.txt") and item.status == "unconfirmed" for item in result.items)
    assert repository.operations[-1].counts == result.counts
    audit = json.loads(repository.operations[-1].metadata_json)
    assert any(item["relative_path"] == "old.txt" and item["action"] == "skip" for item in audit["result_items"])


def test_empty_conflicting_directory_is_reported(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path)
    (paths["local"] / "empty").mkdir()
    (paths["local"] / "new.txt").write_text("new", encoding="utf-8")
    target = paths["public"] / "Open" / "2026" / paths["local"].name
    target.mkdir(parents=True)
    (target / "empty").write_text("colleague", encoding="utf-8")
    preview = service.preview_sync("P1")
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True, confirm_existing_public_folder=True))
    assert result.status == "partial"
    assert result.counts["directory_conflict"] == 1
    assert any(item.relative_path == Path("empty") and item.kind == "directory" and item.status == "conflict" for item in result.items)


def test_no_successful_files_is_failed_even_when_directories_created(tmp_path: Path, monkeypatch) -> None:
    service, repository, paths = _service(tmp_path)
    (paths["local"] / "file.txt").write_text("local", encoding="utf-8")
    preview = service.preview_sync("P1")
    def fail_copy(*args, **kwargs):
        raise FileExistsError("Target appeared during copy")
    monkeypatch.setattr(PublicFolderWorkflowGateway, "copy_new_file", fail_copy)
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True))
    assert result.status == "failed"
    assert result.counts["add"] == 0
    assert result.counts["conflict"] == 1
    assert repository.operations[-1].counts == result.counts
    assert any("Target appeared" in item.message for item in result.items)


def test_new_target_appearing_during_sync_is_skipped_and_other_files_continue(tmp_path: Path, monkeypatch) -> None:
    service, repository, paths = _service(tmp_path)
    (paths["local"] / "a.txt").write_text("local a", encoding="utf-8")
    (paths["local"] / "b.txt").write_text("local b", encoding="utf-8")
    preview = service.preview_sync("P1")
    original = PublicFolderWorkflowGateway.copy_new_file
    def competing_copy(gateway, source, target, **kwargs):
        if source.name == "a.txt":
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("colleague a", encoding="utf-8")
        return original(gateway, source, target, **kwargs)
    monkeypatch.setattr(PublicFolderWorkflowGateway, "copy_new_file", competing_copy)
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True))
    target = paths["public"] / "Open" / "2026" / paths["local"].name
    assert result.status == "partial"
    assert result.counts["add"] == 1 and result.counts["conflict"] == 1
    assert (target / "a.txt").read_text(encoding="utf-8") == "colleague a"
    assert (target / "b.txt").read_text(encoding="utf-8") == "local b"
    assert repository.operations[-1].counts == result.counts


def test_completed_copy_is_reported_if_post_sync_refresh_fails(tmp_path: Path, monkeypatch) -> None:
    service, repository, paths = _service(tmp_path)
    _bind(service)
    (paths["local"] / "file.txt").write_text("data", encoding="utf-8")
    preview = service.preview_sync("P1")
    original = PublicFolderWorkflowGateway.list_files
    calls = 0
    def fail_refresh(gateway, root):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("network unavailable")
        return original(gateway, root)
    monkeypatch.setattr(PublicFolderWorkflowGateway, "list_files", fail_refresh)
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True))
    target = paths["public"] / "Open" / "2026" / paths["local"].name / "file.txt"
    assert target.read_text(encoding="utf-8") == "data"
    assert result.status == "partial" and result.counts["add"] == 1
    assert any("Unable to refresh" in error for error in result.errors)
    assert repository.operations[-1].counts == result.counts


def test_execute_rejects_stale_preview_hash(tmp_path: Path) -> None:
    service, _repository, paths = _service(tmp_path)
    (paths["local"] / "file.txt").write_text("v1", encoding="utf-8")
    preview = service.preview_sync("P1")
    target = paths["public"] / "Open" / "2026" / paths["local"].name / "file.txt"
    target.parent.mkdir(parents=True)
    target.write_text("human", encoding="utf-8")

    with pytest.raises(PublicFolderWorkflowConflictError):
        service.execute_sync(
            "P1",
            PublicFolderWorkflowExecuteCommand(
                preview_hash=preview.preview_hash,
                confirmed=True,
                confirm_directory_creation=True,
            ),
        )


def test_submit_moves_open_to_closed_and_locks_sync(tmp_path: Path) -> None:
    service, repository, paths = _service(tmp_path)
    (paths["local"] / "file.txt").write_text("v1", encoding="utf-8")
    sync = service.preview_sync("P1")
    service.execute_sync(
        "P1",
        PublicFolderWorkflowExecuteCommand(
            preview_hash=sync.preview_hash,
            confirmed=True,
            confirm_directory_creation=True,
        ),
    )

    submit = service.preview_submit("P1")
    service.execute_submit(
        "P1",
        PublicFolderWorkflowExecuteCommand(
            preview_hash=submit.preview_hash,
            confirmed=True,
            confirm_directory_creation=True,
        ),
    )

    closed_file = paths["public"] / "Closed" / "2026" / paths["local"].name / "file.txt"
    assert closed_file.read_text(encoding="utf-8") == "v1"
    assert repository.get_state("P1").sync_locked is True
    assert "Sync is locked after Submit." in service.preview_sync("P1").blockers


def test_submit_preview_blocks_unmanaged_public_open_file(tmp_path: Path) -> None:
    service, _repository, paths = _service(tmp_path)
    (paths["local"] / "file.txt").write_text("v1", encoding="utf-8")
    sync = service.preview_sync("P1")
    service.execute_sync(
        "P1",
        PublicFolderWorkflowExecuteCommand(
            preview_hash=sync.preview_hash,
            confirmed=True,
            confirm_directory_creation=True,
        ),
    )
    open_folder = paths["public"] / "Open" / "2026" / paths["local"].name
    closed_folder = paths["public"] / "Closed" / "2026" / paths["local"].name
    unmanaged = open_folder / "human-extra.txt"
    unmanaged.write_text("outside ConnLab", encoding="utf-8")

    submit = service.preview_submit("P1")

    assert submit.status == "conflict"
    assert submit.next_action == "none"
    assert submit.counts["conflict"] == 1
    assert "Public Open file is not managed by ConnLab" in submit.conflicts[0]
    with pytest.raises(PublicFolderWorkflowConflictError):
        service.execute_submit(
            "P1",
            PublicFolderWorkflowExecuteCommand(
                preview_hash=submit.preview_hash,
                confirmed=True,
                confirm_directory_creation=True,
            ),
        )
    assert open_folder.is_dir()
    assert (open_folder / "file.txt").read_text(encoding="utf-8") == "v1"
    assert unmanaged.read_text(encoding="utf-8") == "outside ConnLab"
    assert not closed_folder.exists()


def test_submit_requires_explicit_current_forms_and_binds_their_exact_bytes(tmp_path: Path) -> None:
    from docx import Document
    from openpyxl import Workbook

    service, repository, paths = _service(tmp_path)
    local = paths["local"]
    record = Path("Submitted Material/DL-2026-06-001 Test Record.docx")
    renamed = "Submitted Material/Bench results.docx"
    fee = "Submitted Material/DL-2026-06-001 Fee Form.xlsx"
    (local / record.parent).mkdir()
    word = Document()
    word.add_paragraph("Laboratory Test Record · FDQF-E-036")
    word.add_paragraph("Lab Test Request Number: DL-2026-06-001")
    word.save(local / record)
    workbook = Workbook()
    workbook.active.append(["Testing Fee Evaluation · FDQF-E-176", "DL-2026-06-001", 120])
    workbook.save(local / fee)
    synced = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(synced.preview_hash, True, True))
    public = synced.public_open_path
    (public / record).rename(public / renamed)
    (local / record).unlink()
    workbook.active["C1"] = 132
    workbook.save(public / fee)
    assert repository.get_file("P1", record) is not None
    assert repository.get_file("P1", Path(renamed)) is None
    assert any(item.relative_path == Path(fee) and item.status == "conflict" for item in service.preview_sync("P1").items)

    selection = renamed, fee
    unreviewed = service.preview_submit("P1")
    assert unreviewed.status == "conflict"
    assert {row.relative_path.as_posix() for row in unreviewed.material_candidates} == set(selection)
    partial = service.preview_submit("P1", (renamed,))
    assert partial.status == "conflict" and partial.selected_material_paths == (renamed,)
    reviewed = service.preview_submit("P1", selection)
    assert reviewed.status == "ready" and set(reviewed.selected_material_paths) == set(selection)
    assert set(reviewed.material_candidates) == set(unreviewed.material_candidates)
    with pytest.raises(PublicFolderWorkflowConflictError, match="stale"):
        service.execute_submit("P1", PublicFolderWorkflowExecuteCommand(reviewed.preview_hash, True))

    missing_bytes = (public / fee).read_bytes()
    (public / fee).unlink()
    assert "missing" in service.preview_submit("P1", selection).blockers[0]
    with pytest.raises(PublicFolderWorkflowBlockedError, match="missing"):
        service.execute_submit("P1", PublicFolderWorkflowExecuteCommand(reviewed.preview_hash, True, selected_material_paths=selection))
    (public / fee).write_bytes(missing_bytes)
    workbook.active["C1"] = 156
    workbook.save(public / fee)
    with pytest.raises(PublicFolderWorkflowConflictError, match="stale"):
        service.execute_submit("P1", PublicFolderWorkflowExecuteCommand(reviewed.preview_hash, True, selected_material_paths=selection))

    extra = "Submitted Material/Another project.docx"
    other = Document()
    other.add_paragraph("Laboratory Test Record · FDQF-E-036")
    other.add_paragraph("DL-2026-06-999")
    other.save(public / extra)
    blocked = service.preview_submit("P1", (*selection, extra))
    assert blocked.status == "blocked" and extra not in blocked.selected_material_paths
    assert all(row.relative_path != Path(extra) for row in blocked.material_candidates)
    assert service.preview_submit("P1", selection).status == "conflict"
    (public / extra).unlink()

    reviewed = service.preview_submit("P1", selection)
    expected = {name: (public / name).read_bytes() for name in selection}
    submitted = service.execute_submit("P1", PublicFolderWorkflowExecuteCommand(
        reviewed.preview_hash, True, selected_material_paths=selection,
    ))
    closed = submitted.preview.public_closed_path
    assert submitted.status == "completed" and not public.exists()
    assert {name: (closed / name).read_bytes() for name in selection} == expected
    assert not (closed / record).exists()
    assert repository.get_file("P1", Path(renamed)) is None
    assert json.loads(repository.get_state("P1").binding_json)["approved_manifest"]["files"].keys() == expected.keys()


def test_submit_archives_synchronized_workspace_templates_without_selecting_them(tmp_path: Path) -> None:
    from shutil import copyfile

    from docx import Document
    from openpyxl import Workbook

    source = tmp_path / "standard templates"
    source.mkdir()
    service, repository, paths = _service(tmp_path, template_source=source)
    local = paths["local"]
    record_template = "FDQF-E-036 Test Record.docx"
    fee_template = "FDQF-E-176 Testing Fee Evaluation.xlsx"
    word = Document()
    word.add_paragraph("Laboratory Test Record · FDQF-E-036")
    word.save(source / record_template)
    workbook = Workbook()
    workbook.active.append(["Testing Fee Evaluation · FDQF-E-176"])
    workbook.save(source / fee_template)
    for name in (record_template, fee_template):
        copyfile(source / name, local / name)
    report = "DL-2026-06-001 Test Record.docx"
    word.add_paragraph("Lab Test Request Number: DL-2026-06-001")
    word.save(local / report)
    synced = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(synced.preview_hash, True, True))
    public = synced.public_open_path

    preview = service.preview_submit("P1", (report,))
    assert preview.status == "ready"
    assert {row.relative_path for row in preview.material_candidates} == {Path(report)}
    assert preview.selected_material_paths == (report,)

    original = (public / record_template).read_bytes()
    word.save(public / record_template)
    changed = service.preview_submit("P1", (report,))
    assert changed.status == "conflict"
    assert any(item.relative_path == Path(record_template) and item.status == "conflict" for item in changed.items)
    with pytest.raises(PublicFolderWorkflowConflictError):
        service.execute_submit("P1", PublicFolderWorkflowExecuteCommand(
            preview.preview_hash, True, selected_material_paths=(report,),
        ))
    (public / record_template).write_bytes(original)

    expected = {name: (public / name).read_bytes() for name in (record_template, fee_template, report)}
    reviewed = service.preview_submit("P1", (report,))
    result = service.execute_submit("P1", PublicFolderWorkflowExecuteCommand(
        reviewed.preview_hash, True, selected_material_paths=(report,),
    ))
    closed = result.preview.public_closed_path
    assert result.status == "completed" and not public.exists()
    assert {name: (closed / name).read_bytes() for name in expected} == expected
    manifest = json.loads(repository.get_state("P1").binding_json)["approved_manifest"]["files"]
    assert manifest == {name: service._gateway.fingerprint(closed / name) for name in expected}


@pytest.mark.parametrize("source_case", [
    "different bytes",
    "missing source",
    "project folder as source",
    "not synchronized",
    "foreign project number",
    "mixed project numbers",
    "unreadable package",
])
def test_submit_blocks_template_like_files_without_independent_source_and_synchronization(
    tmp_path: Path, source_case: str,
) -> None:
    from shutil import copyfile

    from docx import Document

    source = tmp_path / "standard templates"
    source.mkdir()
    if source_case == "project folder as source":
        source = tmp_path / "local" / "DL-2026-06-001 Product"
    service, repository, paths = _service(tmp_path, template_source=source)
    name = "FDQF-E-036 Test Record.docx"
    local = paths["local"]
    local_file = local / name
    word = Document()
    word.add_paragraph("Laboratory Test Record · FDQF-E-036")
    if source_case in {"foreign project number", "mixed project numbers"}:
        word.add_paragraph("Lab Test Request Number: DL-2026-06-002A")
    if source_case == "mixed project numbers":
        word.add_paragraph("Lab Test Request Number: DL-2026-06-001")
    word.save(local_file)
    if source_case == "unreadable package":
        local_file.write_bytes(b"Not an Office package")
    if source_case == "different bytes":
        word.add_paragraph("Standard source remains blank")
        word.save(source / name)
    elif source_case == "not synchronized":
        copyfile(local_file, source / name)
        local_file.unlink()
        (local / "managed.txt").write_text("synced file", encoding="utf-8")
    elif source_case in {"foreign project number", "mixed project numbers", "unreadable package"}:
        copyfile(local_file, source / name)
    sync = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(sync.preview_hash, True, True))
    public = sync.public_open_path
    if source_case == "not synchronized":
        copyfile(source / name, public / name)
        assert repository.get_file("P1", Path(name)) is None
    else:
        assert repository.get_file("P1", Path(name)) is not None

    preview = service.preview_submit("P1")
    assert preview.status == "conflict"
    assert any(item.relative_path == Path(name) and item.status == "conflict" for item in preview.items)
    assert not preview.material_candidates


@pytest.mark.parametrize(("registered", "codes", "role"), [
    ("DL-2026-06-001", ["DL-2026-06-001", "DL-2026-06-001A2"], None),
    ("DL-2026-06-001A2", ["DL-2026-06-001A2"], "Test Record"),
])
def test_submit_material_rejects_mixed_registered_ltr_numbers(tmp_path, registered, codes, role):
    from docx import Document

    gateway = PublicFolderWorkflowGateway()
    relative = Path("Reviewed material.docx")
    path = tmp_path / relative
    doc = Document()
    doc.add_paragraph("Laboratory Test Record · FDQF-E-036")
    for code in codes:
        doc.add_paragraph(f"Lab Test Request Number: {code}")
    doc.save(path)

    assert gateway.inspect_submit_material(path, relative, gateway.fingerprint(path), registered) == (role, True, False)


@pytest.mark.parametrize(("cells", "label"), [
    (("Resistance", "bulk1", "bulk2", "bulk3", "Tested By", "Test Equipment ID"), "LLCR Test Record"),
    (("Voltage", "bulk1", "bulk2", "bulk3", "Tested By", "Test Equipment ID", "Current(Unit:A)"), "CR Test Record"),
    (("Test/Test Condition", "FDQF-E-033"), "IR/DWV Test Record"),
])
def test_submit_identifies_renamed_specialized_form_in_actual_workbook(tmp_path: Path, cells, label: str) -> None:
    from openpyxl import Workbook

    gateway = PublicFolderWorkflowGateway()
    relative = Path("Test results/Measurements.xlsx")
    file = tmp_path / relative
    file.parent.mkdir()
    workbook = Workbook()
    workbook.active.append(["LTR", "DL-2026-09-002A", *cells])
    workbook.save(file)
    digest = gateway.fingerprint(file)
    assert gateway.inspect_submit_material(file, relative, digest, "DL-2026-09-002A") == (label, True, False)
    assert gateway.inspect_submit_material(file, relative, digest, "DL-2026-09-003A") == (None, True, False)
    assert gateway.inspect_submit_material(file, Path("Photos/Measurements.xlsx"), digest, "DL-2026-09-002A") == (None, False, False)


def test_submit_execute_rejects_stale_preview_when_unmanaged_file_appears(tmp_path: Path) -> None:
    service, _repository, paths = _service(tmp_path)
    (paths["local"] / "file.txt").write_text("v1", encoding="utf-8")
    sync = service.preview_sync("P1")
    service.execute_sync(
        "P1",
        PublicFolderWorkflowExecuteCommand(
            preview_hash=sync.preview_hash,
            confirmed=True,
            confirm_directory_creation=True,
        ),
    )
    submit = service.preview_submit("P1")
    assert submit.status == "ready"
    open_folder = paths["public"] / "Open" / "2026" / paths["local"].name
    closed_folder = paths["public"] / "Closed" / "2026" / paths["local"].name
    (open_folder / "human-extra.txt").write_text("outside ConnLab", encoding="utf-8")

    with pytest.raises(PublicFolderWorkflowConflictError, match="stale"):
        service.execute_submit(
            "P1",
            PublicFolderWorkflowExecuteCommand(
                preview_hash=submit.preview_hash,
                confirmed=True,
                confirm_directory_creation=True,
            ),
        )
    assert open_folder.is_dir()
    assert (open_folder / "human-extra.txt").exists()
    assert not closed_folder.exists()


def test_pull_copies_closed_to_local_history_without_overwriting_current(tmp_path: Path) -> None:
    service, _repository, paths = _service(tmp_path)
    closed = paths["public"] / "Closed" / "2026" / paths["local"].name
    closed.mkdir(parents=True)
    (closed / "approved.txt").write_text("approved", encoding="utf-8")
    (paths["local"] / "current.txt").write_text("current", encoding="utf-8")

    preview = service.preview_pull("P1")
    result = service.execute_pull(
        "P1",
        PublicFolderWorkflowExecuteCommand(
            preview_hash=preview.preview_hash,
            confirmed=True,
            confirm_directory_creation=True,
        ),
    )

    assert result.status == "completed"
    assert (paths["local"] / "current.txt").read_text(encoding="utf-8") == "current"
    assert preview.target_path is not None
    assert (preview.target_path / "approved.txt").read_text(encoding="utf-8") == "approved"


def test_sync_rejects_project_folder_created_after_execute_preview(tmp_path: Path, monkeypatch) -> None:
    service, _, paths = _service(tmp_path)
    (paths["local"] / "file.txt").write_text("local data", encoding="utf-8")
    parent = paths["public"] / "Open" / "2026"
    preview = service.preview_sync("P1")
    original = service.preview_sync
    target = parent / paths["local"].name

    def race(project_id):
        fresh = original(project_id)
        target.mkdir()
        (target / "colleague.txt").write_text("colleague", encoding="utf-8")
        return fresh

    monkeypatch.setattr(service, "preview_sync", race)
    with pytest.raises(PublicFolderWorkflowConflictError, match="appeared"):
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
            preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True,
        ))
    assert sorted(path.name for path in target.iterdir()) == ["colleague.txt"]


def test_existing_project_folder_replaced_after_preview_is_stale(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path)
    (paths["local"] / "new.txt").write_text("local", encoding="utf-8")
    target = paths["public"] / "Open" / "2026" / paths["local"].name
    target.mkdir(parents=True)
    (target / "existing.txt").write_text("same", encoding="utf-8")
    preview = service.preview_sync("P1")
    target.rename(target.with_name("other-folder"))
    target.mkdir()
    (target / "existing.txt").write_text("same", encoding="utf-8")
    with pytest.raises(PublicFolderWorkflowConflictError):
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
            preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True,
            confirm_existing_public_folder=True,
        ))
    assert not (target / "new.txt").exists()


def test_sync_skips_files_if_project_folder_identity_changes(tmp_path: Path, monkeypatch) -> None:
    import backend.application.public_folder_workflow_service as workflow

    service, _, paths = _service(tmp_path)
    _bind(service)
    (paths["local"] / "file.txt").write_text("local data", encoding="utf-8")
    preview = service.preview_sync("P1")
    original = workflow._directory_identity
    calls = 0

    def changed_identity(path):
        nonlocal calls
        calls += 1
        identity = original(path)
        return identity if calls == 1 else (identity[0], identity[1] + 1)

    monkeypatch.setattr(workflow, "_directory_identity", changed_identity)
    with pytest.raises(PublicFolderWorkflowConflictError, match="identity changed"):
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
            preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True,
        ))
    assert not (paths["public"] / "Open" / "2026" / paths["local"].name / "file.txt").exists()


def test_sync_reports_partial_when_identity_becomes_unavailable_after_one_copy(tmp_path: Path, monkeypatch) -> None:
    import backend.application.public_folder_workflow_service as workflow

    service, repository, paths = _service(tmp_path)
    _bind(service)
    for name in ("a.txt", "b.txt"):
        (paths["local"] / name).write_text(name, encoding="utf-8")
    preview = service.preview_sync("P1")
    original = workflow._directory_identity
    copied = False
    original_copy = service._gateway.copy_new_file
    def copy_once(*args, **kwargs):
        nonlocal copied
        original_copy(*args, **kwargs)
        copied = True
    monkeypatch.setattr(service._gateway, "copy_new_file", copy_once)
    def unavailable_after_first_file(path):
        if copied:
            raise PublicFolderWorkflowConflictError("Directory identity unavailable")
        return original(path)

    monkeypatch.setattr(workflow, "_directory_identity", unavailable_after_first_file)
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
        preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True,
    ))
    target = paths["public"] / "Open" / "2026" / paths["local"].name
    assert result.status == "partial"
    assert (target / "a.txt").read_text(encoding="utf-8") == "a.txt"
    assert not (target / "b.txt").exists()
    assert result.counts["add"] == 1
    assert repository.operations[-1].status == "partial"


def test_sync_record_failure_reports_copied_file_and_preserves_it(tmp_path: Path, monkeypatch) -> None:
    service, repository, paths = _service(tmp_path)
    (paths["local"] / "file.txt").write_text("local data", encoding="utf-8")
    preview = service.preview_sync("P1")

    def fail_record(_record):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(repository, "save_file", fail_record)
    with pytest.raises(ValueError, match="was copied.*record could not be saved"):
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
            preview_hash=preview.preview_hash, confirmed=True, confirm_directory_creation=True,
        ))
    target = paths["public"] / "Open" / "2026" / paths["local"].name / "file.txt"
    assert target.read_text(encoding="utf-8") == "local data"


def _bind(service):
    preview = service.binding_preview("P1")
    choice = "create" if preview["can_create"] else preview["candidates"][0]["candidate_id"]
    service.confirm_binding("P1", preview["expected_context"], choice)


def _service(tmp_path: Path, *, existing_years: bool = True, public_name: str = "PublicProject",
             template_source: Path | None = None):
    local = tmp_path / "local" / "DL-2026-06-001 Product"
    public = tmp_path / public_name
    local.mkdir(parents=True)
    public.mkdir()
    if existing_years:
        (public / "Open" / "2026").mkdir(parents=True)
        (public / "Closed" / "2026").mkdir(parents=True)
    project_repository = _Projects()
    ltr_repository = _Ltrs()
    repository = _WorkflowRepository()
    service = PublicFolderWorkflowService(
        project_repository=project_repository,
        workspace_repository=_Workspaces(local, template_source),
        year_resolver=PublicFolderYearResolver(
            project_repository=project_repository,
            ltr_repository=ltr_repository,
        ),
        workflow_repository=repository,
        folder_check_service=_FolderCheck(local),
        public_root=public,
        gateway=PublicFolderWorkflowGateway(),
    )
    return service, repository, {"local": local, "public": public}


class _Projects:
    def get(self, project_id: str) -> Project | None:
        if project_id != "P1":
            return None
        return Project(
            project_id="P1",
            project_no="DL-2026-06-001",
            product_name="Product",
            requestor="User",
            status=ProjectStatus.LTR_REGISTERED,
            created_on=date(2026, 6, 30),
        )


class _Ltrs:
    def list_by_project(self, project_id: str):
        return []


class _Workspaces:
    def __init__(self, official_folder: Path, template_source: Path | None = None) -> None:
        self._official_folder = official_folder
        self._template_source = template_source

    def get_by_project(self, project_id: str) -> OfficialWorkspaceRecord | None:
        return OfficialWorkspaceRecord(
            workspace_id="workspace",
            project_id=project_id,
            dl_number="DL-2026-06-001",
            local_workspace_path=self._official_folder.parent,
            source_book_path=self._official_folder.parent / "Source Book",
            official_folder_path=self._official_folder,
            manifest_path=self._official_folder.parent / ".connlab" / "manifest.json",
            template_source_path=self._template_source,
            created_at="2026-06-30T00:00:00+00:00",
        )


class _FolderCheck:
    def __init__(self, official_folder: Path) -> None:
        self._official_folder = official_folder

    def preview(self, project_id: str) -> OfficialFolderCheckPreview:
        return OfficialFolderCheckPreview(
            project_id=project_id,
            status="ready",
            local_workspace_path=self._official_folder.parent,
            official_project_folder_path=self._official_folder,
            required_folders=tuple(),
            required_files=tuple(),
            blockers=tuple(),
            warnings=tuple(),
            next_action="none",
        )


class _WorkflowRepository:
    def __init__(self) -> None:
        self.states: dict[str, PublicFolderWorkflowState] = {}
        self.files = {}
        self.operations = []

    def get_state(self, project_id: str) -> PublicFolderWorkflowState:
        return self.states.get(project_id, PublicFolderWorkflowState(project_id=project_id))

    def save_state(self, state: PublicFolderWorkflowState) -> PublicFolderWorkflowState:
        self.states[state.project_id] = state
        return state

    def get_file(self, project_id: str, relative_path: Path):
        return self.files.get((project_id, relative_path.as_posix()))

    def save_file(self, record):
        self.files[(record.project_id, record.relative_path.as_posix())] = record
        return record

    def forget_files(self, project_id: str) -> None:
        self.files = {key: rec for key, rec in self.files.items() if key[0] != project_id}

    def rebase_files(self, *, project_id: str, old_root: Path, new_root: Path, operation_id: str, updated_at: str) -> None:
        for key, record in list(self.files.items()):
            if key[0] != project_id:
                continue
            try:
                relative = record.public_path.relative_to(old_root)
            except ValueError:
                continue
            self.files[key] = record.__class__(
                project_id=record.project_id,
                relative_path=record.relative_path,
                public_path=new_root / relative,
                local_fingerprint=record.local_fingerprint,
                public_fingerprint=record.public_fingerprint,
                updated_at=updated_at,
                operation_id=operation_id,
            )

    def save_operation(self, record):
        self.operations.append(record)
        return record


def test_selected_replacement_backs_up_locally_and_preserves_unselected_edits(tmp_path: Path) -> None:
    service, repository, paths = _service(tmp_path)
    local = paths["local"]
    for name in ("changed", "both", "missing", "keep"):
        (local / name).write_bytes(b"first")
    initial = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(initial.preview_hash, True, True))
    target = initial.public_open_path
    (local / "changed").write_bytes(b"second")
    (local / "both").write_bytes(b"new local")
    (local / "keep").write_bytes(b"keep the public version")
    (target / "both").write_bytes(b"colleague")
    (target / "missing").unlink()
    (local / "new").write_bytes(b"fresh")
    current = service.preview_sync("P1")
    result = service.execute_sync(
        "P1", PublicFolderWorkflowExecuteCommand(current.preview_hash, True, replace_paths=("changed", "both")),
    )

    assert result.status == "partial"
    assert (result.counts["add"], result.counts["update"], result.counts["conflict"], result.counts["skip"]) == (1, 2, 1, 1)
    assert (target / "changed").read_bytes() == b"second"
    assert (target / "new").read_bytes() == b"fresh"
    assert (target / "both").read_bytes() == b"new local"
    assert (target / "keep").read_bytes() == b"first"
    assert not (target / "missing").exists()
    backup_root = service.sync_backup_folder("P1")
    assert backup_root == local / "History" / "Sync backups"
    backup, = list(backup_root.iterdir())
    assert backup.name.endswith(result.operation_id)
    assert (backup / "changed").read_bytes() == b"first"
    assert (backup / "both").read_bytes() == b"colleague"
    assert not (paths["public"] / "Sync backups").exists()
    assert not (target / "History").exists()
    assert str(backup / "changed") in next(i for i in result.items if i.relative_path == Path("changed")).message
    assert repository.get_file("P1", Path("changed")).public_fingerprint == service._gateway.fingerprint(target / "changed")
    assert not any(item.relative_path.parts[0].casefold() == "history" for item in service.preview_sync("P1").items)


def test_sync_failed_replacement_shows_recovery_and_keeps_os_diagnostic_separate(tmp_path, monkeypatch):
    from backend.infrastructure.files import public_folder_workflow_gateway as gateway
    from backend.infrastructure.files.windows_io_path import windows_io_path

    service, _, paths = _service(tmp_path)
    source = paths["local"] / "request.docx"
    source.write_bytes(b"public version")
    initial = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(initial.preview_hash, True, True))
    target = initial.public_open_path / source.name
    source.write_bytes(b"local revision")
    move = gateway._rename_sync_file

    def fail_install(old, new):
        if old.name == "incoming" and new == target:
            raise OSError(13, "Install denied by the share", windows_io_path(new))
        move(old, new)

    monkeypatch.setattr(gateway, "_rename_sync_file", fail_install)
    preview = service.preview_sync("P1")
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
        preview.preview_hash, True, replace_paths=(source.name,),
    ))

    failed, = (item for item in result.items if item.status == "conflict")
    assert result.status == "failed"
    assert "Could not install the replacement" in failed.message
    assert "The previous public file was restored" in failed.message
    assert "Local backup" in failed.message
    assert "Install denied by the share" not in failed.message
    diagnostic, = result.errors
    assert diagnostic.startswith(f"{source.name}: ")
    assert "Install denied by the share" in diagnostic
    assert "previous public file was restored" not in diagnostic
    assert "\\\\\\\\?\\\\" not in diagnostic
    assert target.read_bytes() == b"public version"
    backup, = service.sync_backup_folder("P1").iterdir()
    assert (backup / source.name).read_bytes() == b"public version"


@pytest.mark.parametrize("selection", [("missing",), ("only-local",), ("different", "different"), ("../different",)])
def test_invalid_file_selection_cannot_create_or_bind_public_material(tmp_path: Path, selection) -> None:
    service, repository, paths = _service(tmp_path)
    local = paths["local"]
    (local / "different").write_bytes(b"local")
    (local / "only-local").write_bytes(b"local")
    preview = service.preview_sync("P1")
    target = preview.public_open_path
    target.mkdir()
    (target / "different").write_bytes(b"public")
    preview = service.preview_sync("P1")

    with pytest.raises(PublicFolderWorkflowConflictError, match="selected file"):
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
            preview.preview_hash, True, confirm_existing_public_folder=True, replace_paths=selection,
        ))
    assert not repository.get_state("P1").binding_json
    assert not (target / "only-local").exists()
    assert (target / "different").read_bytes() == b"public"
    assert not (local / "History").exists()


def test_only_unmanaged_difference_can_be_selected_but_unreviewed_content_cannot(tmp_path: Path) -> None:
    service, _, paths = _service(tmp_path)
    (paths["local"] / "different").write_bytes(b"local")
    target = service.preview_sync("P1").public_open_path
    target.mkdir()
    (target / "different").write_bytes(b"public")
    preview = service.preview_sync("P1")
    assert (preview.status, preview.next_action) == ("partial", "sync")
    command = PublicFolderWorkflowExecuteCommand(
        preview.preview_hash, True, confirm_existing_public_folder=True, replace_paths=("different",),
    )
    (target / "different").write_bytes(b"changed since review")
    with pytest.raises(PublicFolderWorkflowConflictError, match="stale"):
        service.execute_sync("P1", command)
    assert (target / "different").read_bytes() == b"changed since review"
    with pytest.raises(PublicFolderWorkflowBlockedError, match="No local sync backup"):
        service.sync_backup_folder("P1")

    preview = service.preview_sync("P1")
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(
        preview.preview_hash, True, confirm_existing_public_folder=True, replace_paths=("different",),
    ))
    assert result.status == "completed"
    assert (target / "different").read_bytes() == b"local"
    backup, = service.sync_backup_folder("P1").glob("*/different")
    assert backup.read_bytes() == b"changed since review"


def test_binding_cannot_authorize_new_file_added_after_operator_preview(tmp_path: Path, monkeypatch) -> None:
    service, _, paths = _service(tmp_path)
    (paths["local"] / "expected").write_bytes(b"first")
    original = service.bindings.confirm
    def after_bind(*args):
        result = original(*args)
        (paths["local"] / "unreviewed").write_bytes(b"not in preview")
        return result
    monkeypatch.setattr(service.bindings, "confirm", after_bind)
    preview = service.preview_sync("P1")
    with pytest.raises(PublicFolderWorkflowConflictError):
        service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview.preview_hash, True, True))
    assert not (preview.public_open_path / "unreviewed").exists()


def test_converged_managed_file_records_baseline_without_writing_public_file(tmp_path):
    service, repo, paths = _service(tmp_path)
    local = paths["local"]
    (local / "managed").write_bytes(b"initial")
    preview = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview.preview_hash, True, True))
    target = preview.public_open_path
    for folder in (local, target):
        (folder / "managed").write_bytes(b"matching changes")
        (folder / "unknown").write_bytes(b"identical unowned bytes")

    current = service.preview_sync("P1")
    assert current.status == "ready"
    assert {i.relative_path.name: i.action for i in current.items} == {"managed": "reconcile", "unknown": "skip"}
    (target / "collision").write_bytes(b"theirs")
    (local / "collision").write_bytes(b"mine")
    current = service.preview_sync("P1")
    assert current.status == "partial"
    before = (target / "managed").stat()
    result = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(current.preview_hash, True))
    item, = (item for item in result.items if item.relative_path.name == "managed")
    assert result.status == "partial"
    assert (item.action, item.status) == ("skip", "current")
    assert (target / "managed").stat().st_mtime_ns == before.st_mtime_ns
    assert not (paths["public"] / "Sync backups").exists()
    assert repo.get_file("P1", Path("unknown")) is None
    (local / "managed").write_bytes(b"later local change")
    assert next(i for i in service.preview_sync("P1").items if i.relative_path.name == "managed").action == "update"


@pytest.mark.parametrize("public_name,previous_parent,open_parent,closed_parent", [
    ("PublicProject", "Closed projects", "Open", "Closed"),
    ("Lab Projects Folder", "Closed", "Open projects", "Closed Projects"),
])
@pytest.mark.parametrize("original_still_exists", [False, True])
def test_legacy_approved_package_only_read_after_proven_layout_rename(
    tmp_path, original_still_exists, public_name, previous_parent, open_parent, closed_parent,
):
    from dataclasses import replace
    service, repository, paths = _service(tmp_path, public_name=public_name, existing_years=False)
    for parent in [open_parent, closed_parent]:
        (paths["public"] / parent / "2026").mkdir(parents=True)
    (paths["local"] / "approved.txt").write_bytes(b"approved")
    pre = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(pre.preview_hash, True, True))
    pre = service.preview_submit("P1")
    service.execute_submit("P1", PublicFolderWorkflowExecuteCommand(pre.preview_hash, True))
    state = repository.get_state("P1")
    binding = json.loads(state.binding_json)
    current = Path(binding["path"])
    previous = paths["public"] / previous_parent / "2026" / current.name
    binding["path"] = str(previous)
    repository.save_state(replace(state, binding_json=json.dumps(binding)))
    if original_still_exists:
        previous.mkdir(parents=True)
        (previous / "approved.txt").write_bytes(b"other")
    choices = service.binding_preview("P1")
    context = service.context("P1")
    assert context.public_closed_folder_available is (not original_still_exists)
    assert not context.public_open_folder_available
    if original_still_exists:
        assert choices["status"] == "blocked"
        assert any(str(previous) in msg and str(current) in msg for msg in choices["blockers"])
        assert service.preview_pull("P1").blockers
        assert (previous / "approved.txt").read_bytes() == b"other"
    else:
        assert choices["current_path"] == str(current)
        preview = service.preview_pull("P1")
        assert preview.status == "ready" and preview.public_closed_path == current
        result = service.execute_pull("P1", PublicFolderWorkflowExecuteCommand(preview.preview_hash, True))
        assert result.status == "completed"
    assert repository.get_state("P1").sync_locked
    assert json.loads(repository.get_state("P1").binding_json)["path"] == str(previous)
    assert (current / "approved.txt").read_bytes() == b"approved"


@pytest.mark.parametrize("public_name,current_open,prior_open,prior_closed", [
    ("PublicProject", "Open", "Open projects", "Closed projects"),
    ("Lab Projects Folder", "Open projects", "Open", "Closed"),
])
def test_legacy_interrupted_submit_names_both_retained_paths_and_blocks_writes(
    tmp_path, public_name, current_open, prior_open, prior_closed,
):
    from dataclasses import replace
    service, repo, paths = _service(tmp_path, public_name=public_name, existing_years=False)
    (paths["public"] / current_open / "2026").mkdir(parents=True)
    _bind(service)
    state = repo.get_state("P1")
    saved = json.loads(state.binding_json)
    previous = paths["public"] / prior_open / "2026" / paths["local"].name
    pending = paths["public"] / prior_closed / "2026" / paths["local"].name
    saved.update(path=str(previous), pending_submit={"target": str(pending)})
    repo.save_state(replace(state, binding_json=json.dumps(saved)))
    preview = service.binding_preview("P1")
    assert preview["status"] == "blocked"
    assert any(str(previous) in msg and str(pending) in msg for msg in preview["blockers"])
    assert service.preview_submit("P1").status == "blocked"
    assert not previous.exists() and not pending.exists()


@pytest.mark.parametrize("public_name,current_parent,previous_parent", [
    ("PublicProject", "Closed", "Closed projects"),
    ("Lab Projects Folder", "Closed Projects", "Closed"),
])
def test_submitted_legacy_project_without_an_identity_never_adopts_a_matching_closed_folder(
    tmp_path, public_name, current_parent, previous_parent,
):
    from dataclasses import replace

    service, repository, paths = _service(tmp_path, public_name=public_name, existing_years=False)
    current = paths["public"] / current_parent / "2026" / paths["local"].name
    current.mkdir(parents=True)
    (current / "report.docx").write_bytes(b"unverified")
    repository.save_state(replace(repository.get_state("P1"), sync_locked=True, submitted_at="2026-01-01"))
    preview = service.preview_pull("P1")
    assert preview.status == "blocked"
    assert not service.context("P1").public_closed_folder_available
    legacy = paths["public"] / previous_parent / "2026" / current.name
    assert any(str(legacy) in reason and str(current) in reason for reason in preview.blockers)
    assert (current / "report.docx").read_bytes() == b"unverified"

def _missing_conflicts(tmp_path):
    service, repository, paths = _service(tmp_path)
    _bind(service)
    relative = [Path("Submitted Material") / name for name in ("A 请求.pdf", "B 请求.pptx", "C 请求.pdf")]
    local = paths["local"]
    (local / relative[0].parent).mkdir()
    for index, name in enumerate(relative):
        (local / name).write_bytes(bytes([index]))
    pre = service.preview_sync("P1")
    public = service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(pre.preview_hash, True, True)).preview.public_open_path
    for name in relative:
        (public / name).unlink()
    conflicts = [i for i in service.preview_sync("P1").items if i.kind == "file"]
    assert all(i.reason == "public_missing" and i.restore_token for i in conflicts)
    return service, repository, local, public, relative, {i.relative_path: i.restore_token for i in conflicts}


def test_restore_selected_missing_copies_only_reviewed_files_and_records_actual_outcomes(tmp_path):
    service, repo, local, public, names, tokens = _missing_conflicts(tmp_path)
    a, b, untouched = names
    (local / "unrelated.txt").write_text("unsynced", encoding="utf-8")
    (public / b).write_bytes(b"coworker")
    result = service.restore_missing("P1", [(p.as_posix(), tokens[p]) for p in (b, a)])
    assert [i.status for i in result] == ["changed", "restored"]
    assert result[0].item.reason == "content_differs"
    assert (public / b).read_bytes() == b"coworker"
    assert (public / a).read_bytes() == (local / a).read_bytes()
    assert not (public / untouched).exists() and not (public / "unrelated.txt").exists()
    assert repo.operations[-1].operation_type == "restore_missing"
    assert repo.get_file("P1", a).operation_id == repo.operations[-1].operation_id
    repeated = service.restore_missing("P1", [(a.as_posix(), tokens[a])])
    assert repeated[0].status == "current"


def test_restore_requires_fresh_file_content_and_never_writes_through_changed_folder(tmp_path):
    service, repo, local, public, names, tokens = _missing_conflicts(tmp_path)
    a, b, c = names
    old_stat = (local / a).stat()
    (local / a).write_bytes(b"x")
    os.utime(local / a, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns))
    (public / b).write_bytes((local / b).read_bytes())
    result = service.restore_missing("P1", [(p.as_posix(), tokens[p]) for p in (a,b)])
    assert result[0].status == "changed" and result[0].item.restore_token != tokens[a]
    assert not (public / a).exists()
    assert result[1].status == "current"
    old_public = public.with_name(public.name+"-moved")
    public.rename(old_public)
    public.mkdir()
    with pytest.raises(PublicFolderWorkflowBlockedError):
        service.restore_missing("P1", [(c.as_posix(), tokens[c])])
    assert not list(public.iterdir())


@pytest.mark.parametrize("invalid", ["../escape.pdf", "/absolute.pdf", "C:drive.pdf", "docs/file:stream", "CON.txt", "a/../b.pdf", "file.pdf."])
def test_conflict_actions_refuse_unsafe_names(tmp_path, invalid):
    service, _, _, public, names, tokens = _missing_conflicts(tmp_path)
    with pytest.raises(ValueError):
        service.restore_missing("P1", [(names[0].as_posix(), tokens[names[0]]), (invalid, "0"*64)])
    with pytest.raises(ValueError):
        service.inspect_conflict("P1", invalid, "public_parent")
    assert not (public / names[0]).exists()


def test_conflict_inspection_resolves_only_available_locations(tmp_path):
    service, _, local, public, names, _ = _missing_conflicts(tmp_path)
    a = names[0]
    assert service.inspect_conflict("P1", a.as_posix(), "public_parent") == (public / a).parent
    with pytest.raises(ValueError):
        service.inspect_conflict("P1", a.as_posix(), "public_file")
    (public / a).write_bytes(b"coworker")
    assert service.inspect_conflict("P1", a.as_posix(), "local_file") == local / a
    assert service.inspect_conflict("P1", a.as_posix(), "public_file") == public / a

def test_restore_keeps_arrivals_at_publish_and_continues_without_scanning_other_files(tmp_path, monkeypatch):
    service, _, local, public, names, tokens = _missing_conflicts(tmp_path)
    a, b, c = names
    def forbid_scan(_root):
        pytest.fail("Resolving two files must not rescan the project")
    monkeypatch.setattr(service._gateway, "list_files", forbid_scan)
    publish = service._gateway.copy_new_file
    def arrive_during_copy(source, target, **kwargs):
        if target == public / a:
            target.write_bytes(b"kept")
        return publish(source, target, **kwargs)
    monkeypatch.setattr(service._gateway, "copy_new_file", arrive_during_copy)
    result = service.restore_missing("P1", [(p.as_posix(), tokens[p]) for p in (a,b)])
    assert [o.status for o in result] == ["changed", "restored"]
    assert (public / a).read_bytes() == b"kept"
    assert (public / b).read_bytes() == (local / b).read_bytes()
    assert not (public / c).exists()


def test_restore_cannot_adopt_or_create_unmanaged_files(tmp_path):
    service, repo, local, public, names, tokens = _missing_conflicts(tmp_path)
    fname = "not-managed.pdf"
    (local / fname).write_bytes(b"local")
    result = service.restore_missing("P1", [(fname, tokens[names[0]])])
    assert result[0].status == "blocked" and not (public / fname).exists()
    assert repo.get_file("P1", Path(fname)) is None


def test_unreviewed_token_cannot_reconcile_a_common_changed_version(tmp_path):
    service, repo, local, public, names, tokens = _missing_conflicts(tmp_path)
    file = names[0]
    previous = repo.get_file("P1", file)
    (local / file).write_bytes(b"new")
    (public / file).write_bytes(b"new")
    outcomes = service.restore_missing("P1", [(file.as_posix(), tokens[file])])
    assert outcomes[0].status == "current"
    assert repo.get_file("P1", file) == previous


@pytest.mark.parametrize("replacement", ["missing", "replaced", "during_publish"])
def test_restore_requires_the_same_existing_public_parent(tmp_path, monkeypatch, replacement):
    service, _, local, public, names, tokens = _missing_conflicts(tmp_path)
    file = names[0]
    folder = (public / file).parent
    independent = Path("independent.pdf")
    (local / independent).write_bytes(b"independent")
    preview = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(preview.preview_hash, True, True))
    (public / independent).unlink()
    independent_token = next(i.restore_token for i in service.preview_sync("P1").items
                             if i.relative_path == independent)

    def move_folder():
        folder.rename(folder.with_name("relocated"))
        if replacement != "missing":
            folder.mkdir()

    if replacement == "during_publish":
        publish = service._gateway.copy_new_file
        def swap_before_publish(source, target, **options):
            if target == public / file:
                move_folder()
            return publish(source, target, **options)
        monkeypatch.setattr(service._gateway, "copy_new_file", swap_before_publish)
    else:
        move_folder()
    if replacement == "missing":
        missing = next(i for i in service.preview_sync("P1").items if i.relative_path == file)
        assert missing.restore_token is None and "公共目录" in missing.message
    outcomes = service.restore_missing("P1", [(file.as_posix(), tokens[file]),
                                                (independent.as_posix(), independent_token)])
    assert [item.status for item in outcomes] == ["blocked", "restored"]
    assert outcomes[0].item is None and "公共目录" in outcomes[0].message
    assert not (public / file).exists()
    assert folder.exists() == (replacement != "missing")


def test_recheck_reads_only_requested_conflicts_and_does_not_record_changes(tmp_path, monkeypatch):
    service, repository, local, public, names, _ = _missing_conflicts(tmp_path)
    a, b, c = names
    previous = repository.get_file("P1", b)
    (public / b).write_bytes(b"coworker")
    initial_operations = len(repository.operations)
    monkeypatch.setattr(service._gateway, "list_files", lambda *_: pytest.fail("Unexpected full project scan"))
    (local / c).unlink()
    def check():
        return service.recheck_conflicts("P1", [name.as_posix() for name in (c, b, a)])
    blocked, different, missing = check()
    assert blocked.status == "blocked"
    assert different.item.reason == "content_differs" and missing.item.restore_token
    assert not (public / a).exists()
    (local / b).write_bytes(b"coworker")
    assert check()[1].status == "current"
    assert len(repository.operations) == initial_operations
    assert repository.get_file("P1", b) == previous


def test_conflict_actions_announce_a_missing_project(tmp_path):
    from backend.application.public_folder_workflow_service import PublicFolderWorkflowNotFoundError
    service, _, _ = _service(tmp_path)
    for action in (
        lambda: service.recheck_conflicts("no-project", ["unknown.pdf"]),
        lambda: service.restore_missing("no-project", [("unknown.pdf", "0" * 64)]),
        lambda: service.inspect_conflict("no-project", "unknown.pdf", "public_file"),
    ):
        with pytest.raises(PublicFolderWorkflowNotFoundError):
            action()

@pytest.mark.parametrize("recreated_open", [False, True])
def test_submit_does_not_bind_changed_package_if_data_drifted_during_move(tmp_path, monkeypatch, recreated_open):
    service, repo, paths = _service(tmp_path)
    (paths["local"] / "report.txt").write_text("reviewed")
    pre = service.preview_sync("P1")
    service.execute_sync("P1", PublicFolderWorkflowExecuteCommand(pre.preview_hash, True, True))
    pre = service.preview_submit("P1")
    opened, closed = pre.public_open_path, pre.public_closed_path
    original = service._gateway.move_directory_no_overwrite

    def mutate_then_move(source, target):
        if source == opened:
            (source / "report.txt").write_text("changed before move")
        original(source, target)
        if source == opened and recreated_open:
            opened.mkdir()
            (opened / "keep.txt").write_text("new concurrent Open")

    monkeypatch.setattr(service._gateway, "move_directory_no_overwrite", mutate_then_move)
    result = service.execute_submit("P1", PublicFolderWorkflowExecuteCommand(pre.preview_hash, True))
    assert result.status == "failed" and not repo.get_state("P1").sync_locked
    if recreated_open:
        assert (opened / "keep.txt").read_text() == "new concurrent Open"
        assert (closed / "report.txt").read_text() == "changed before move"
        assert "pending_submit" in json.loads(repo.get_state("P1").binding_json)
        assert any("Retain both paths" in error for error in result.errors)
    else:
        assert (opened / "report.txt").read_text() == "changed before move"
        assert not closed.exists()
        assert "pending_submit" not in json.loads(repo.get_state("P1").binding_json)

@pytest.mark.skipif(os.name != "nt", reason="Windows mapped-drive path semantics")
def test_closed_projection_requires_operating_system_mapping(monkeypatch):
    from backend.application import public_folder_path_resolver as resolver

    mapped = Path(r"Y:\DG Product Test Laboratory\Lab Projects Folder")
    unc = Path(r"\\ap-don-lab02\DGRDLAB\DG Product Test Laboratory\Lab Projects Folder")
    tail = Path("Closed Projects") / "2026" / "DL-2026-11-101 CPI-500 Rec Thermal Shock Testing"
    monkeypatch.setattr(resolver, "_network_path", lambda _: unc)
    assert resolver.project_saved_public_path(str(mapped / tail), str(mapped), unc) == unc / tail

    def unavailable(path):
        if path == mapped:
            raise PermissionError("Mapped drive not visible in this session")
        return path

    monkeypatch.setattr(resolver, "_network_path", unavailable)
    assert resolver.project_saved_public_path(str(mapped / tail), str(mapped), unc) is None
