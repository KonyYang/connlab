from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import os

import pytest

from backend.infrastructure.official_workspace_manifest import (
    OfficialWorkspaceManifest, OfficialWorkspaceManifestGateway,
)

from backend.application.official_project_workspace_service import OfficialWorkspaceRecord
from backend.application.project_file_encryption_service import (
    ProjectFileEncryptionCommand,
    ProjectFileEncryptionPlanStaleError,
    ProjectFileEncryptionService,
)


@dataclass
class _WorkspaceRepository:
    record: OfficialWorkspaceRecord | None

    def get_by_project(self, project_id: str) -> OfficialWorkspaceRecord | None:
        return self.record if self.record and self.record.project_id == project_id else None


class _RecordingGateway:
    def __init__(self) -> None:
        self.source_books: list[Path] = []
        self.calls: list[tuple[str, str, str, bool]] = []

    def recovery_blockers(self, *, source_book, official):
        return ()

    def encrypt(self, *, item, password: str, history_root: Path, overwrite: bool, source_book: Path):
        self.source_books.append(source_book)
        self.calls.append((item.source_path.name, password, str(history_root), overwrite))
        return item.target_path


def _workspace(
    tmp_path: Path, dl_number: str = "DL-2026-08-007"
) -> OfficialWorkspaceRecord:
    local = tmp_path / dl_number
    official = local / f"{dl_number} Example project"
    test_results = official / "Test results"
    test_results.mkdir(parents=True)
    (local / "Source Book").mkdir()
    record = OfficialWorkspaceRecord(
        workspace_id="workspace-1",
        project_id="project-1",
        dl_number=dl_number,
        local_workspace_path=local,
        source_book_path=local / "Source Book",
        official_folder_path=official,
        manifest_path=local / ".connlab" / "manifest.json",
        template_source_path=tmp_path / "template",
        created_at="2026-08-31T10:00:00+08:00",
    )
    OfficialWorkspaceManifestGateway().write(record.manifest_path, OfficialWorkspaceManifest(
        1, record.project_id, record.dl_number, str(local), str(record.source_book_path),
        str(official), None, record.created_at,
    ))
    return record


def _touch(path: Path, content: str = "source") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_preview_scans_only_two_current_layers_and_applies_file_rules(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    official = workspace.official_folder_path
    results = official / "Test results"
    for name in ("report.doc", "report.docx", "slides.pptx"):
        _touch(official / name)
    for name in ("Fee Form.xlsx", "Customer Feedback.xls", "macro.docm", "deck.pptm"):
        _touch(official / name)
    for name in ("record.docx", "measurements.xlsx", "legacy.xls", "slides.pptx"):
        _touch(results / name)
    _touch(results / "record_Secured.docx", "existing secured")
    _touch(results / "nested" / "ignored.docx")
    _touch(official / "nested" / "ignored.pptx")

    service = ProjectFileEncryptionService(
        verify_registration=OfficialWorkspaceManifestGateway().verify_report_workspace,
        workspace_repository=_WorkspaceRepository(workspace),
        is_encrypted=lambda path: False,
        gateway=_RecordingGateway(),
    )

    preview = service.preview("project-1")

    assert preview.status == "conflict"
    assert [(item.location, item.file_name, item.conflict) for item in preview.items] == [
        ("official_root", "report.doc", False),
        ("official_root", "report.docx", False),
        ("official_root", "slides.pptx", False),
        ("test_results", "legacy.xls", False),
        ("test_results", "measurements.xlsx", False),
        ("test_results", "record.docx", True),
        ("test_results", "slides.pptx", False),
    ]
    assert all("nested" not in item.file_name for item in preview.items)
    assert preview.plan_token


def test_execute_uses_fixed_document_password_and_dl_excel_password(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    _touch(workspace.official_folder_path / "report.docx")
    _touch(workspace.official_folder_path / "Test results" / "measurements.xlsx")
    gateway = _RecordingGateway()
    service = ProjectFileEncryptionService(
        verify_registration=OfficialWorkspaceManifestGateway().verify_report_workspace,
        workspace_repository=_WorkspaceRepository(workspace),
        is_encrypted=lambda path: False,
        gateway=gateway,
    )
    preview = service.preview("project-1")

    result = service.execute(
        ProjectFileEncryptionCommand(
            project_id="project-1",
            expected_plan_token=preview.plan_token,
            conflict_action="overwrite",
        )
    )

    assert result.encrypted_count == 2
    assert result.skipped_count == 0
    assert gateway.source_books == [workspace.source_book_path] * 2
    assert all(not call[3] for call in gateway.calls)
    assert [(name, password) for name, password, _, _ in gateway.calls] == [
        ("report.docx", "DGLAB"),
        ("measurements.xlsx", "202608007"),
    ]
    assert all("History\\Encryption" in history for _, _, history, _ in gateway.calls)


def test_execute_keeps_excel_dl_suffix_in_derived_password(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path, dl_number="DL-2026-04-038A")
    _touch(workspace.official_folder_path / "Test results" / "measurements.xlsx")
    gateway = _RecordingGateway()
    service = ProjectFileEncryptionService(
        verify_registration=OfficialWorkspaceManifestGateway().verify_report_workspace,
        workspace_repository=_WorkspaceRepository(workspace),
        is_encrypted=lambda path: False,
        gateway=gateway,
    )
    preview = service.preview("project-1")

    service.execute(
        ProjectFileEncryptionCommand(
            project_id="project-1",
            expected_plan_token=preview.plan_token,
            conflict_action="overwrite",
        )
    )

    assert [(name, password) for name, password, _, _ in gateway.calls] == [
        ("measurements.xlsx", "202604038A"),
    ]


def test_execute_skip_leaves_conflicting_source_out_of_gateway(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    results = workspace.official_folder_path / "Test results"
    _touch(results / "a.docx")
    _touch(results / "a_Secured.docx")
    _touch(results / "b.docx")
    gateway = _RecordingGateway()
    service = ProjectFileEncryptionService(
        verify_registration=OfficialWorkspaceManifestGateway().verify_report_workspace,
        workspace_repository=_WorkspaceRepository(workspace),
        is_encrypted=lambda path: False,
        gateway=gateway,
    )
    preview = service.preview("project-1")

    result = service.execute(
        ProjectFileEncryptionCommand(
            project_id="project-1",
            expected_plan_token=preview.plan_token,
            conflict_action="skip",
        )
    )

    assert result.encrypted_count == 1
    assert result.skipped_count == 1
    assert [call[0] for call in gateway.calls] == ["b.docx"]


def test_execute_rejects_changed_plan_before_mutation(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    source = workspace.official_folder_path / "report.docx"
    _touch(source)
    gateway = _RecordingGateway()
    service = ProjectFileEncryptionService(
        verify_registration=OfficialWorkspaceManifestGateway().verify_report_workspace,
        workspace_repository=_WorkspaceRepository(workspace),
        is_encrypted=lambda path: False,
        gateway=gateway,
    )
    preview = service.preview("project-1")
    source.write_text("changed after preview", encoding="utf-8")

    with pytest.raises(ProjectFileEncryptionPlanStaleError):
        service.execute(
            ProjectFileEncryptionCommand(
                project_id="project-1",
                expected_plan_token=preview.plan_token,
                conflict_action="overwrite",
            )
        )

    assert gateway.calls == []


def test_conflicts_only_executes_previously_confirmed_targets(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    results = workspace.official_folder_path / "Test results"
    for name in ("record.docx", "record_Secured.docx", "unrelated.docx"):
        _touch(results / name)
    _touch(workspace.official_folder_path / "report.docx")
    gateway = _RecordingGateway()
    service = ProjectFileEncryptionService(
        verify_registration=OfficialWorkspaceManifestGateway().verify_report_workspace,
        workspace_repository=_WorkspaceRepository(workspace),
        gateway=gateway,
        is_encrypted=lambda path: False,
    )
    preview = service.preview(workspace.project_id)

    result = service.execute(ProjectFileEncryptionCommand(
        workspace.project_id, preview.plan_token, "overwrite", conflicts_only=True,
    ))

    assert [(item.file_name, item.status) for item in result.items] == [("record.docx", "encrypted")]
    assert [(call[0], call[3]) for call in gateway.calls] == [("record.docx", True)]


@pytest.mark.parametrize("invalid", ["outside_book", "book_as_official", "missing_book", "nested_official"])
def test_preview_blocks_inconsistent_registered_folders(tmp_path: Path, invalid: str) -> None:
    workspace = _workspace(tmp_path)
    if invalid == "outside_book":
        workspace = replace(workspace, source_book_path=tmp_path)
    elif invalid == "book_as_official":
        workspace = replace(workspace, official_folder_path=workspace.source_book_path)
        (workspace.official_folder_path / "Test results").mkdir()
    elif invalid == "missing_book":
        workspace.source_book_path.rmdir()
    else:
        workspace = replace(workspace, official_folder_path=workspace.official_folder_path / "nested")
        (workspace.official_folder_path / "Test results").mkdir(parents=True)
    gateway = _RecordingGateway()
    service = ProjectFileEncryptionService(
        verify_registration=OfficialWorkspaceManifestGateway().verify_report_workspace,
        workspace_repository=_WorkspaceRepository(workspace),
        gateway=gateway, is_encrypted=lambda path: False,
    )

    assert service.preview(workspace.project_id).status == "blocked"
    assert gateway.calls == []


def test_preview_excludes_protected_inputs_but_failure_to_inspect_is_a_file_failure(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path)
    official = workspace.official_folder_path
    for name in ("protected.docx", "corrupt.docx", "usable.docx", ".connlab-encryption-stage.docx"):
        _touch(official / name)
    _touch(official / "Test results" / "protected.xlsx")
    gateway = _RecordingGateway()

    def inspect(path):
        if path.name == "corrupt.docx":
            raise ValueError("unreadable Office metadata")
        return path.name.startswith("protected.")

    service = ProjectFileEncryptionService(
        verify_registration=OfficialWorkspaceManifestGateway().verify_report_workspace,
        workspace_repository=_WorkspaceRepository(workspace), gateway=gateway, is_encrypted=inspect,
    )
    preview = service.preview(workspace.project_id)
    assert [item.file_name for item in preview.items] == ["corrupt.docx", "usable.docx"]
    result = service.execute(ProjectFileEncryptionCommand(workspace.project_id, preview.plan_token, "skip"))

    assert [(item.file_name, item.status) for item in result.items] == [
        ("corrupt.docx", "failed"), ("usable.docx", "encrypted"),
    ]
    assert [call[0] for call in gateway.calls] == ["usable.docx"]


def test_preview_surfaces_pending_encryption_recovery_before_empty_result(tmp_path):
    workspace = _workspace(tmp_path)
    message = "Restore the retained original from the listed transaction folder."

    class PendingRecovery(_RecordingGateway):
        def recovery_blockers(self, *, source_book, official):
            assert source_book == workspace.source_book_path
            assert official == workspace.official_folder_path
            return (message,)

    gateway = PendingRecovery()
    service = ProjectFileEncryptionService(
        workspace_repository=_WorkspaceRepository(workspace), gateway=gateway,
        verify_registration=OfficialWorkspaceManifestGateway().verify_report_workspace,
        is_encrypted=lambda path: False,
    )

    preview = service.preview(workspace.project_id)
    assert preview.status == "blocked"
    assert preview.blockers == (message,)
    assert not gateway.calls


@pytest.mark.parametrize("role", ["workspace", "official", "book", "results"])
def test_preview_rejects_redirected_registered_directories(tmp_path, role):
    workspace = _workspace(tmp_path)
    redirected = {
        "workspace": workspace.local_workspace_path, "official": workspace.official_folder_path,
        "results": workspace.official_folder_path / "Test results", "book": workspace.source_book_path,
    }[role]
    outside = tmp_path / "outside"
    redirected.rename(outside)
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(outside), str(redirected))
    else:
        redirected.symlink_to(outside, target_is_directory=True)
    gateway = _RecordingGateway()
    service = ProjectFileEncryptionService(
        workspace_repository=_WorkspaceRepository(workspace), gateway=gateway,
        verify_registration=OfficialWorkspaceManifestGateway().verify_report_workspace,
        is_encrypted=lambda path: False,
    )

    try:
        assert service.preview(workspace.project_id).status == "blocked"
        assert not gateway.calls
    finally:
        if os.name == "nt":
            redirected.rmdir()
        else:
            redirected.unlink()
