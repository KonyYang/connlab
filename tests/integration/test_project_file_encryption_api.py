from io import BytesIO
from pathlib import Path

import msoffcrypto
import pytest
from docx import Document
from fastapi.testclient import TestClient

from backend.api.dependencies import get_project_file_encryption_service, get_session, get_settings
from backend.api.main import app
from backend.application.official_project_workspace_service import OfficialWorkspaceRecord
from backend.application.project_file_encryption_service import (
    ProjectFileEncryptionItemResult,
    ProjectFileEncryptionPlanItem,
    ProjectFileEncryptionPreview,
    ProjectFileEncryptionResult,
)
from backend.infrastructure.files.generation_journal import GenerationJournal
from backend.infrastructure.official_workspace_manifest import (
    OfficialWorkspaceManifest, OfficialWorkspaceManifestGateway, stable_folder_identity,
)
from backend.infrastructure.storage.database import create_database_engine, create_session_factory, init_db
from backend.infrastructure.storage.models import ProjectModel
from backend.infrastructure.storage.repositories.official_workspace import ProjectOfficialWorkspaceRepository
from backend.shared.config import Settings


@pytest.fixture(autouse=True)
def registered_workspace(tmp_path, monkeypatch):
    settings = Settings(data_dir=tmp_path / "data", projects_dir=tmp_path / "projects",
                        templates_dir=tmp_path / "templates", database_path=tmp_path / "isolated.sqlite")
    settings.data_dir.mkdir()
    local = settings.projects_dir / "DL-2026-08-007"
    official = local / "Example Project"
    (official / "Test results").mkdir(parents=True)
    book = local / "Source Book"
    book.mkdir()
    record = OfficialWorkspaceRecord("ws", "P1", "DL-2026-08-007", local, book, official,
                                     local / ".connlab" / "manifest.json", None, "2026-12-01")
    OfficialWorkspaceManifestGateway().write(record.manifest_path, OfficialWorkspaceManifest(
        1, record.project_id, record.dl_number, str(local), str(book), str(official), None, record.created_at,
    ))
    engine = create_database_engine(settings)
    try:
        init_db(engine)
        sessions = create_session_factory(engine)
        with sessions.begin() as session:
            session.add(ProjectModel(project_id="P1", project_no=record.dl_number,
                                     product_name="Example", requestor="Lab", status="folder_created"))
            session.flush()
            ProjectOfficialWorkspaceRepository(session).save(record)

        def database_session():
            with sessions() as session:
                yield session

        monkeypatch.setitem(app.dependency_overrides, get_session, database_session)
        monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
        yield record
    finally:
        engine.dispose()


def test_preview_exposes_names_and_actions_without_absolute_paths(monkeypatch) -> None:
    service = _EncryptionService()
    monkeypatch.setitem(app.dependency_overrides, get_project_file_encryption_service, lambda: service)
    response = TestClient(app).post("/api/projects/P1/file-encryption/preview")

    assert response.status_code == 200
    body = response.json()
    assert service.preview_project_ids == ["P1"]
    assert body["status"] == "conflict"
    assert body["conflict_count"] == 1
    assert body["items"] == [
        {
            "file_name": "record.docx",
            "target_file_name": "record_Secured.docx",
            "location": "test_results",
            "office_kind": "word",
            "mode": "secured_copy",
            "conflict": True,
        }
    ]
    assert "D:\\Secret" not in response.text


def test_execute_passes_conflict_review_scope(monkeypatch) -> None:
    service = _EncryptionService()
    monkeypatch.setitem(app.dependency_overrides, get_project_file_encryption_service, lambda: service)
    response = TestClient(app).post(
        "/api/projects/P1/file-encryption/execute",
        json={"expected_plan_token": "token-1", "conflict_action": "overwrite", "conflicts_only": True},
    )

    assert response.status_code == 200
    assert service.commands == [("P1", "token-1", "overwrite", True)]
    assert response.json()["skipped_count"] == 1


def test_registered_project_encrypts_and_keeps_verified_original_on_retry(registered_workspace) -> None:
    workspace = registered_workspace
    report = workspace.official_folder_path / "report.docx"
    document = Document()
    document.add_paragraph("Measured 39 milliohms")
    document.save(report)
    original = report.read_bytes()
    unreadable = workspace.official_folder_path / "damaged.docx"
    unreadable.write_bytes(b"not an Office document")
    client = TestClient(app)
    base = "/api/projects/P1/file-encryption"

    preview = client.post(base + "/preview")
    assert preview.status_code == 200
    result = client.post(base + "/execute", json={
        "expected_plan_token": preview.json()["plan_token"], "conflict_action": "skip",
    })
    assert result.status_code == 200
    assert [(item["file_name"], item["status"]) for item in result.json()["items"]] == [
        ("damaged.docx", "failed"), ("report.docx", "encrypted"),
    ]
    assert unreadable.read_bytes() == b"not an Office document"
    assert (workspace.source_book_path / report.name).read_bytes() == original
    with report.open("rb") as source, BytesIO() as plain:
        package = msoffcrypto.OfficeFile(source)
        package.load_key(password="DGLAB", verify_password=True)
        package.decrypt(plain, verify_integrity=True)
        assert Document(plain).paragraphs[0].text == "Measured 39 milliohms"
    fresh = client.post(base + "/preview")
    assert fresh.status_code == 200
    assert [item["file_name"] for item in fresh.json()["items"]] == ["damaged.docx"]


def test_registration_blocks_same_name_replacement_of_identified_folder(registered_workspace):
    record = registered_workspace
    official = record.official_folder_path
    manifests = OfficialWorkspaceManifestGateway()
    manifests.write(record.manifest_path, OfficialWorkspaceManifest(
        2, record.project_id, record.dl_number, str(record.local_workspace_path),
        str(record.source_book_path), str(official), None, record.created_at, stable_folder_identity(official),
    ))
    official.rename(official.with_name("original folder"))
    (official / "Test results").mkdir(parents=True)
    response = TestClient(app).post("/api/projects/P1/file-encryption/preview")

    assert response.status_code == 200
    assert response.json()["status"] == "blocked"
    assert str(record.local_workspace_path) not in response.text


def test_remaining_transaction_requires_recovery_on_normal_api_entry(registered_workspace):
    record = registered_workspace
    stage = record.source_book_path / ".connlab-encryption-interrupted"
    stage.mkdir()
    receipt = stage / "recovery.json"
    receipt.write_text("incomplete", encoding="utf-8")
    client = TestClient(app)
    base = "/api/projects/P1/file-encryption"
    preview = client.post(base + "/preview")

    assert preview.status_code == 200
    body = preview.json()
    assert body["status"] == "blocked"
    assert stage.name in body["blockers"][0]
    execution = client.post(base + "/execute", json={
        "expected_plan_token": body["plan_token"], "conflict_action": "skip",
    })
    assert execution.status_code == 409
    assert receipt.read_text(encoding="utf-8") == "incomplete"


def test_unfinished_project_folder_write_blocks_encryption(registered_workspace, tmp_path, monkeypatch):
    service = _EncryptionService()
    monkeypatch.setitem(app.dependency_overrides, get_project_file_encryption_service, lambda: service)
    GenerationJournal(tmp_path / "data" / "basic_project_workspace").create("P1", None, "isolated")
    response = TestClient(app).post("/api/projects/P1/file-encryption/execute", json={
        "expected_plan_token": "token-1", "conflict_action": "skip",
    })

    assert response.status_code == 409
    assert "unfinished" in response.json()["detail"].lower()
    assert not service.commands


class _EncryptionService:
    def __init__(self) -> None:
        self.preview_project_ids: list[str] = []
        self.commands: list[tuple[str, str, str, bool]] = []

    def preview(self, project_id: str) -> ProjectFileEncryptionPreview:
        self.preview_project_ids.append(project_id)
        return ProjectFileEncryptionPreview(
            project_id=project_id,
            status="conflict",
            plan_token="token-1",
            items=(
                ProjectFileEncryptionPlanItem(
                    source_path=Path("D:/Secret/record.docx"),
                    target_path=Path("D:/Secret/record_Secured.docx"),
                    file_name="record.docx",
                    location="test_results",
                    office_kind="word",
                    mode="secured_copy",
                    conflict=True,
                    source_fingerprint="source",
                    target_fingerprint="target",
                ),
            ),
            blockers=(),
            warnings=("Nonrecursive scan.",),
        )

    def execute(self, command) -> ProjectFileEncryptionResult:
        self.commands.append(
            (command.project_id, command.expected_plan_token, command.conflict_action, command.conflicts_only)
        )
        return ProjectFileEncryptionResult(
            project_id=command.project_id,
            encrypted_count=0,
            skipped_count=1,
            failed_count=0,
            items=(
                ProjectFileEncryptionItemResult(
                    file_name="record.docx",
                    location="test_results",
                    status="skipped",
                    message="Existing secured file was kept; source was not changed.",
                ),
            ),
        )

