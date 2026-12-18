from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api.dependencies import (
    get_public_folder_context_service,
    get_public_folder_workflow_service,
    get_session,
    get_settings,
)
from backend.api.main import app
from backend.application.public_folder_workflow_service import (
    PublicFolderWorkflowConflictError,
    PublicFolderWorkflowContext,
    PublicFolderWorkflowItem,
    PublicFolderWorkflowPreview,
    PublicFolderWorkflowResult,
    PublicFolderWorkflowState,
)

from backend.infrastructure.storage.database import create_database_engine, create_session_factory, init_db
from backend.shared.config import Settings


@pytest.fixture(scope="module")
def isolated_storage(tmp_path_factory):
    root = tmp_path_factory.mktemp("public-sync-api")
    settings = Settings(root / "data", root / "projects", root / "templates", root / "data" / "db.sqlite3")
    engine = create_database_engine(settings)
    try:
        init_db(engine)
        yield settings, create_session_factory(engine)
    finally:
        engine.dispose()


@pytest.fixture(autouse=True)
def use_isolated_storage(isolated_storage, monkeypatch):
    settings, sessions = isolated_storage

    def open_session():
        with sessions.begin() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
    monkeypatch.setitem(app.dependency_overrides, get_session, open_session)


def test_public_folder_workflow_preview_api_returns_paths_and_hash() -> None:
    service = _FakeService(preview=_preview())
    app.dependency_overrides[get_public_folder_workflow_service] = lambda: service
    try:
        response = TestClient(app).post("/api/projects/P1/public-folder-workflow/sync/preview")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload["operation_type"] == "sync"
    assert payload["public_folder_year"] == 2026
    assert payload["preview_hash"] == "hash"
    assert payload["items"][0]["action"] == "add"


def test_sync_preview_api_serializes_comparison_metadata(monkeypatch) -> None:
    from dataclasses import replace

    relative = Path("Submitted Material/report.docx")
    item = PublicFolderWorkflowItem(
        "file", relative, Path("local") / relative, Path("public") / relative,
        "conflict", "conflict", "Changed", reason="content_differs",
        local_modified_at="2026-12-18T01:00:00+00:00", public_modified_at=None,
        local_size_bytes=6712, public_size_bytes=8192, change_kind="both_changed",
    )
    preview = replace(_preview(), items=(item,))
    monkeypatch.setitem(app.dependency_overrides, get_public_folder_workflow_service, lambda: _FakeService(preview=preview))
    response = TestClient(app).post("/api/projects/P1/public-folder-workflow/sync/preview")
    assert response.status_code == 200, response.text
    row, = response.json()["items"]
    assert row["relative_path"] == relative.as_posix()
    assert row["local_modified_at"] == "2026-12-18T01:00:00+00:00"
    assert row["public_modified_at"] is None
    assert (row["local_size_bytes"], row["public_size_bytes"], row["change_kind"]) == (6712, 8192, "both_changed")


def test_public_folder_workflow_execute_stale_preview_maps_to_409() -> None:
    service = _FakeService(error=PublicFolderWorkflowConflictError("Public folder preview is stale."))
    app.dependency_overrides[get_public_folder_workflow_service] = lambda: service
    try:
        response = TestClient(app).post(
            "/api/projects/P1/public-folder-workflow/sync/execute",
            json={
                "preview_hash": "old",
                "confirmed": True,
                "confirm_directory_creation": True,
            },
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 409
    assert response.json()["detail"] == "Public folder preview is stale."


def test_public_folder_sync_api_exposes_conflicts_and_existing_folder_confirmation() -> None:
    class PartialService(_FakeService):
        def execute_sync(self, project_id, command):
            assert command.confirm_existing_public_folder is True
            item = PublicFolderWorkflowItem("file", Path("conflict.txt"), Path("local/conflict.txt"), Path("public/conflict.txt"), "conflict", "conflict", "Manual review")
            return PublicFolderWorkflowResult(project_id, "op", "sync", "partial", {"add": 1, "conflict": 1}, (), self._preview, (item,))
    app.dependency_overrides[get_public_folder_workflow_service] = lambda: PartialService()
    try:
        response = TestClient(app).post("/api/projects/P1/public-folder-workflow/sync/execute", json={"preview_hash": "hash", "confirmed": True, "confirm_existing_public_folder": True})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json()["status"] == "partial"
    assert response.json()["items"][0]["relative_path"] == "conflict.txt"


@pytest.mark.parametrize(
    ("extra", "expected_status", "selected"),
    [
        ({}, 200, ()),
        ({"confirm_updates": True}, 200, ()),
        ({"replace_paths": ["folder/record.docx"]}, 200, ("folder/record.docx",)),
        ({"replace_paths": [2]}, 422, None),
        ({"replace_paths": "record.docx"}, 422, None),
    ],
)
def test_public_folder_sync_passes_only_explicitly_selected_paths(extra, expected_status, selected) -> None:
    selections = []

    class RecordingService(_FakeService):
        def execute_sync(self, project_id, command):
            selections.append(command.replace_paths)
            return super().execute_sync(project_id, command)

    app.dependency_overrides[get_public_folder_workflow_service] = lambda: RecordingService()
    try:
        response = TestClient(app).post(
            "/api/projects/P1/public-folder-workflow/sync/execute",
            json={"preview_hash": "hash", "confirmed": True, **extra},
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == expected_status, response.text
    assert selections == ([] if selected is None else [selected])


def test_sync_backup_shortcut_opens_only_the_server_resolved_folder(tmp_path, monkeypatch):
    from backend.api import routes_public_folder_workflow as routes

    history = tmp_path / "History" / "Sync backups"
    history.mkdir(parents=True)
    opened = []

    class BackupService:
        def sync_backup_folder(self, project_id):
            assert project_id == "P1"
            return history

    monkeypatch.setitem(app.dependency_overrides, get_public_folder_workflow_service, BackupService)
    monkeypatch.setattr(routes, "open_sync_conflict_target", lambda folder, side: opened.append(folder))
    response = TestClient(app).post("/api/projects/P1/public-folder-workflow/sync/open-backups",
                                    json={"path": str(tmp_path / "outside")})
    assert response.status_code == 200
    assert opened == [history]


def test_public_folder_workflow_auto_sync_api_returns_persisted_state() -> None:
    service = _FakeService(state=PublicFolderWorkflowState(project_id="P1", auto_sync_enabled=True))
    app.dependency_overrides[get_public_folder_workflow_service] = lambda: service
    try:
        response = TestClient(app).put(
            "/api/projects/P1/public-folder-workflow/auto-sync",
            json={"auto_sync_enabled": True},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["auto_sync_enabled"] is True


def test_public_folder_workflow_context_api_returns_local_folder_availability() -> None:
    service = _FakeService()
    app.dependency_overrides[get_public_folder_context_service] = lambda: service
    try:
        response = TestClient(app).get("/api/projects/P1/public-folder-workflow/context")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json()["local_official_folder_available"] is False


def _preview() -> PublicFolderWorkflowPreview:
    item = PublicFolderWorkflowItem(
        kind="file",
        relative_path=Path("Submitted Material/app.docx"),
        local_path=Path("local/app.docx"),
        public_path=Path("public/Open/2026/DL/app.docx"),
        action="add",
        status="ready",
        message="Will be copied.",
    )
    return PublicFolderWorkflowPreview(
        project_id="P1",
        operation_type="sync",
        status="ready",
        local_official_folder_path=Path("local/DL"),
        public_root=Path("public"),
        public_root_class="local_development_root",
        public_folder_year=2026,
        year_source="project_created_on",
        year_evidence="2026-06-30",
        public_open_path=Path("public/Open/2026/DL"),
        public_closed_path=Path("public/Closed/2026/DL"),
        target_path=None,
        items=(item,),
        blockers=tuple(),
        warnings=tuple(),
        conflicts=tuple(),
        required_confirmations=("create_missing_public_directories",),
        counts={"add": 1},
        preview_hash="hash",
        next_action="sync",
        auto_sync_enabled=False,
        sync_locked=False,
    )


class _FakeService:
    def __init__(
        self,
        *,
        preview: PublicFolderWorkflowPreview | None = None,
        state: PublicFolderWorkflowState | None = None,
        error: Exception | None = None,
    ) -> None:
        self._preview = preview or _preview()
        self._state = state or PublicFolderWorkflowState(project_id="P1")
        self._error = error

    def context(self, project_id: str) -> PublicFolderWorkflowContext:
        return PublicFolderWorkflowContext(
            project_id=project_id,
            auto_sync_enabled=False,
            sync_locked=False,
            submitted_at=None,
            public_root=Path("public"),
            public_root_class="local_development_root",
            public_folder_year=2026,
            year_source="project_created_on",
            year_evidence="2026-06-30",
            local_official_folder_path=Path("local/DL"),
            public_open_path=Path("public/Open/2026/DL"),
            public_closed_path=Path("public/Closed/2026/DL"),
            blockers=tuple(),
            warnings=tuple(),
        )

    def set_auto_sync(self, project_id: str, command) -> PublicFolderWorkflowState:
        return self._state

    def preview_sync(self, project_id: str) -> PublicFolderWorkflowPreview:
        return self._preview

    def execute_sync(self, project_id: str, command) -> PublicFolderWorkflowResult:
        if self._error:
            raise self._error
        return PublicFolderWorkflowResult(
            project_id=project_id,
            operation_id="operation-1",
            operation_type="sync",
            status="completed",
            counts={"add": 1},
            errors=tuple(),
            preview=self._preview,
        )

    def preview_submit(self, project_id: str) -> PublicFolderWorkflowPreview:
        return self._preview

    def execute_submit(self, project_id: str, command) -> PublicFolderWorkflowResult:
        return self.execute_sync(project_id, command)

    def preview_pull(self, project_id: str) -> PublicFolderWorkflowPreview:
        return self._preview

    def execute_pull(self, project_id: str, command) -> PublicFolderWorkflowResult:
        return self.execute_sync(project_id, command)

def test_selected_missing_restore_api_and_inspection_use_reviewed_paths(monkeypatch):
    from backend.api import routes_public_folder_workflow as routes
    from backend.application.public_sync_conflicts import RestoreOutcome
    path = Path("Submitted Material/a.pdf")
    token = "a"*64
    events = []
    class ReviewService:
        def restore_missing(self, project_id, selections):
            assert selections == [(path.as_posix(), token)]
            item = PublicFolderWorkflowItem("file", path, Path("local")/path, Path("public")/path, "conflict",
                                           "conflict", "Changed", reason="content_differs")
            events.append(("restore", project_id))
            return [RestoreOutcome(path, "changed", "公共文件已保留。", item)]
        def recheck_conflicts(self, project_id, names):
            assert names == [path.as_posix()]
            return [RestoreOutcome(path, "current", "两边相同。")]
        def inspect_conflict(self, project_id, relative, location):
            assert relative == path.as_posix() and location == "local_file"
            return Path("local")/path
    monkeypatch.setitem(app.dependency_overrides, routes.get_public_folder_conflict_service, ReviewService)
    monkeypatch.setattr(routes, "open_sync_conflict_target", lambda p, side: events.append((p, side)) or "已打开")
    client = TestClient(app)
    prefix = "/api/projects/P1/public-folder-workflow/sync"
    restored = client.post(prefix+"/restore-missing", json={"items":[{"relative_path":path.as_posix(), "restore_token":token}]})
    assert restored.status_code == 200, restored.text
    row = restored.json()["items"][0]
    assert (row["relative_path"], row["status"], row["item"]["reason"]) == (path.as_posix(), "changed", "content_differs")
    assert client.post(prefix+"/restore-missing", json={"items":[]}).status_code == 422
    assert client.post(prefix+"/restore-missing", json={"items":[{"relative_path":path.as_posix()}]}).status_code == 422
    checked = client.post(prefix+"/recheck-conflicts", json={"relative_paths": [path.as_posix()]})
    assert checked.status_code == 200 and checked.json()["items"][0]["status"] == "current"
    assert client.post(prefix+"/recheck-conflicts", json={"relative_paths": []}).status_code == 422
    opened = client.post(prefix+"/inspect-conflict", json={"relative_path":path.as_posix(),"location":"local_file"})
    assert opened.status_code == 200 and opened.json()["message"] == "已打开"
    assert events == [("restore", "P1"),(Path("local")/path, "local_file")]
