from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.api.dependencies import (
    get_local_path_picker_service,
    get_session,
    get_settings,
)
from backend.api.main import app
from backend.application.local_path_picker_service import LocalPathPickerService
from backend.infrastructure.storage.database import (
    create_database_engine,
    create_session_factory,
    init_db,
)
from backend.shared.config import Settings


def test_external_resource_api_registers_lists_and_validates_folder(
    tmp_path: Path,
) -> None:
    client, engine = _client(tmp_path)
    template = tmp_path / "folder-template"
    (template / "{DL_NUMBER}").mkdir(parents=True)
    try:
        registered = client.put(
            "/api/external-resources/project_folder_template",
            json={"path": str(template), "active": True},
        )
        listed = client.get("/api/external-resources")
        validated = client.post(
            "/api/external-resources/project_folder_template/validate"
        )

        assert registered.status_code == 200
        assert registered.json()["validation_status"] == "not_validated"
        assert listed.status_code == 200
        assert listed.json()[0]["resource_type"] == "project_folder_template"
        assert validated.status_code == 200
        assert validated.json()["validation_status"] == "valid"
        assert validated.json()["validation_failure_reason"] is None
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_external_resource_api_registers_project_output_root(
    tmp_path: Path,
) -> None:
    client, engine = _client(tmp_path)
    output_root = tmp_path / "project-output"
    output_root.mkdir()
    try:
        registered = client.put(
            "/api/external-resources/project_output_root",
            json={"path": str(output_root), "active": True},
        )
        validated = client.post(
            "/api/external-resources/project_output_root/validate"
        )

        assert registered.status_code == 200
        assert registered.json()["resource_type"] == "project_output_root"
        assert registered.json()["validation_status"] == "not_validated"
        assert validated.status_code == 200
        assert validated.json()["validation_status"] == "valid"
        assert validated.json()["validation_failure_reason"] is None
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_external_resource_api_records_invalid_excel_path(tmp_path: Path) -> None:
    client, engine = _client(tmp_path)
    try:
        client.put(
            "/api/external-resources/standard_record_excel",
            json={"path": str(tmp_path / "missing.xlsx"), "active": True},
        )
        response = client.post(
            "/api/external-resources/standard_record_excel/validate"
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["validation_status"] == "invalid"
        assert "Expected an existing file" in payload["validation_failure_reason"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_external_resource_api_syncs_ltr_workbook_local_config(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config_path = tmp_path / "ConnLab" / "config" / "connlab.local.toml"
    workbook_path = tmp_path / "LTR_updated.xlsx"
    workbook_path.write_bytes(b"placeholder")
    monkeypatch.setenv("CONNLAB_LOCAL_CONFIG_PATH", str(config_path))
    client, engine = _client(tmp_path)
    try:
        response = client.put(
            "/api/external-resources/ltr_workbook",
            json={"path": str(workbook_path), "active": True},
        )

        assert response.status_code == 200
        source = config_path.read_text(encoding="utf-8")
        assert f'path = "{workbook_path.as_posix()}"' in source
        assert "write_enabled = true" in source
        assert 'mode = "excel_com"' in source
        assert "modify_password" not in source
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_external_resource_api_returns_404_for_missing_registration(
    tmp_path: Path,
) -> None:
    client, engine = _client(tmp_path)
    try:
        response = client.post("/api/external-resources/ltr_workbook/validate")

        assert response.status_code == 404
        assert "not registered" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_external_resource_api_picks_directory_path(tmp_path: Path) -> None:
    client, engine = _client(tmp_path)
    chosen = tmp_path / "templates"
    chosen.mkdir()
    app.dependency_overrides[get_local_path_picker_service] = lambda: _PickerService(chosen)
    try:
        response = client.post("/api/external-resources/project_folder_template/pick")

        assert response.status_code == 200
        assert response.json() == {"path": str(chosen)}
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_ir_dwv_resource_can_pick_register_and_validate_an_xlsx(tmp_path):
    import shutil
    from backend.domain import ExternalResourceType
    chosen = tmp_path / "IR&DWV Template.xlsx"
    shutil.copyfile(Path(__file__).parents[1] / "fixtures" / "ir_dwv" / "IR_DWV_Template.xlsx", chosen)
    class Picker:
        def pick_file(self, kind):
            assert kind is ExternalResourceType.IR_DWV_RECORD_TEMPLATE
            return chosen
        def pick_directory(self, kind):
            raise AssertionError("IR/DWV must select a file, not a directory")
    client, engine = _client(tmp_path)
    app.dependency_overrides[get_local_path_picker_service] = lambda: LocalPathPickerService(Picker())
    try:
        selected = client.post("/api/external-resources/ir_dwv_record_template/pick")
        assert selected.status_code == 200 and selected.json()["path"] == str(chosen)
        assert client.put("/api/external-resources/ir_dwv_record_template", json={"path": str(chosen), "active": True}).status_code == 200
        result = client.post("/api/external-resources/ir_dwv_record_template/validate")
        assert result.status_code == 200 and result.json()["validation_status"] == "valid"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _client(tmp_path: Path) -> tuple[TestClient, object]:
    """Create an isolated external resource API client."""
    settings = Settings(
        data_dir=tmp_path / "data",
        projects_dir=tmp_path / "projects",
        templates_dir=tmp_path / "templates",
        database_path=tmp_path / "connlab.sqlite3",
    )
    engine = create_database_engine(settings)
    init_db(engine)
    session_factory = create_session_factory(engine)

    def override_session() -> Generator[Session, None, None]:
        """Yield a test database session."""
        with session_factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app), engine


class _PickerService(LocalPathPickerService):
    def __init__(self, chosen: Path | None) -> None:
        self._chosen = chosen

    def pick_path(self, resource_type):  # type: ignore[override]
        return self._chosen


def test_slow_validation_cannot_restore_a_replaced_configuration(tmp_path):
    from backend.application.external_resource_service import ExternalResourceService
    from backend.infrastructure.storage.repositories.external_resources import ExternalResourceRepository
    from backend.domain import ExternalResourceType, ExternalResourceValidationStatus
    old, new = tmp_path / "old.docx", tmp_path / "new.docx"
    old.write_bytes(b"old fake Office input")
    new.write_bytes(b"new fake Office input")
    _, engine = _client(tmp_path)
    resource_type = ExternalResourceType.APPLICATION_FORM_TEMPLATE
    class SlowOffice:
        def read_word_document(self, path):
            assert path == old
            with Session(engine) as writer:
                ExternalResourceService(ExternalResourceRepository(writer)).upsert_resource(resource_type, new, True)
                writer.commit()
            raise ValueError("old template is unreadable")
    try:
        with Session(engine) as reader:
            service = ExternalResourceService(ExternalResourceRepository(reader), office=SlowOffice())
            service.upsert_resource(resource_type, old, True)
            reader.commit()
            result = service.validate_resource(resource_type)
            reader.commit()
            assert result.path == new
            assert result.validation_status is ExternalResourceValidationStatus.NOT_VALIDATED
        with Session(engine) as check:
            stored = ExternalResourceRepository(check).get_by_type(resource_type)
            assert stored.path == new
            assert stored.validation_failure_reason is None
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_slow_validation_cannot_restore_a_replaced_worksheet(tmp_path):
    from backend.application.external_resource_service import ExternalResourceService, WorksheetNameUpdate
    from backend.infrastructure.storage.repositories.external_resources import ExternalResourceRepository
    from backend.domain import ExternalResourceType, ExternalResourceValidationStatus
    source = tmp_path / "standard.xlsx"
    source.write_bytes(b"fake Office input")
    _, engine = _client(tmp_path)
    resource_type = ExternalResourceType.STANDARD_RECORD_EXCEL
    class SlowOffice:
        def probe_excel_structure(self, path, **rules):
            with Session(engine) as writer:
                ExternalResourceService(ExternalResourceRepository(writer)).upsert_resource(
                    resource_type, source, True, WorksheetNameUpdate(supplied=True, value="New sheet"))
                writer.commit()
            raise ValueError("old worksheet is unreadable")
    try:
        with Session(engine) as reader:
            service = ExternalResourceService(ExternalResourceRepository(reader), office=SlowOffice())
            service.upsert_resource(resource_type, source, True, WorksheetNameUpdate(supplied=True, value="Old sheet"))
            reader.commit()
            result = service.validate_resource(resource_type)
            reader.commit()
            assert result.worksheet_name == "New sheet"
            assert result.validation_status is ExternalResourceValidationStatus.NOT_VALIDATED
        with Session(engine) as check:
            stored = ExternalResourceRepository(check).get_by_type(resource_type)
            assert stored.worksheet_name == "New sheet"
            assert stored.validation_failure_reason is None
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_settings_checked_save_probes_before_mutation(tmp_path, monkeypatch):
    from openpyxl import Workbook
    from sqlalchemy import event

    config = tmp_path / "config" / "connlab.local.toml"
    monkeypatch.setenv("CONNLAB_LOCAL_CONFIG_PATH", str(config))
    client, engine = _client(tmp_path)
    path = tmp_path / "book.xlsx"
    wb = Workbook()
    wb.active.title = "Second"
    wb.active["B2"] = "文 件 编 号"
    wb.active["B3"] = "IEC 123"
    wb.create_sheet("First", 0)
    wb.save(path)
    wb.close()
    root = "/api/external-resources"
    standard = root + "/standard_record_excel"
    ltr = root + "/ltr_workbook/checked-save"
    def fail_commit(conn):
        raise RuntimeError("simulated database commit failure")

    try:
        payload = {"path": str(path)}
        sheets = client.post(standard + "/worksheets", json=payload)
        assert sheets.status_code == 200 and sheets.json()["sheet_names"] == ["First", "Second"]
        assert not client.get(root).json() and not config.exists()
        url = standard + "/checked-save"
        saved = client.post(url, json={**payload, "worksheet_name": "Second"})
        assert saved.status_code == 200 and saved.json()["validation_status"] == "valid", saved.text
        for value in ("Missing", "First"):
            assert client.post(url, json={**payload, "worksheet_name": value}).status_code == 400
            assert client.get(root).json() == [saved.json()]
        assert client.post(root + "/equipment_calibration_excel/checked-save", json=payload).status_code == 400
        bad = tmp_path / "fake.xls"
        bad.write_bytes(b"not excel")
        assert client.post(ltr, json={"path": str(bad)}).status_code == 400
        assert not config.exists()
        assert client.post(ltr, json=payload).status_code == 400
        assert not config.exists() and client.get(root).json() == [saved.json()]
        annual = tmp_path / "Registration.xlsx"
        book = Workbook()
        book.active.title = "2026"
        book.active["A1"] = "DL-2026-01-001"
        book.save(annual)
        rejected = client.post(ltr, json={"path": str(annual)})
        assert rejected.status_code == 400 and "D1" in rejected.json()["detail"]
        assert not config.exists() and client.get(root).json() == [saved.json()]
        book.active["D1"] = "DL"
        book.active["E1"] = "Project Type"
        book.active["G1"] = "Test Item"
        book.save(annual)
        book.close()
        assert client.post(ltr, json={"path": str(annual)}).status_code == 200
        validate = root + "/ltr_workbook/validate"
        assert client.post(validate).json()["validation_status"] == "valid"
        original = annual.read_bytes()
        annual.write_bytes(path.read_bytes())
        assert client.post(validate).json()["validation_status"] == "invalid"
        annual.write_bytes(original)
        assert client.post(validate).json()["validation_status"] == "valid"
        initial = config.read_bytes()
        registered = client.get(root).json()
        new = tmp_path / "new.xlsx"
        new.write_bytes(annual.read_bytes())
        event.listen(engine, "commit", fail_commit)
        try:
            assert client.post(ltr, json={"path": str(new)}).status_code == 500
        finally:
            event.remove(engine, "commit", fail_commit)
        assert config.read_bytes() == initial and client.get(root).json() == registered
        from backend.application import ltr_workbook_local_config_service as sync
        with monkeypatch.context() as m:
            m.setattr(sync, "_atomic_write", lambda *args: (_ for _ in ()).throw(OSError("locked")))
            assert client.post(ltr, json={"path": str(new)}).status_code == 500
        assert config.read_bytes() == initial and client.get(root).json() == registered
        for kind in ("project_output_root", "temporary_materials_root"):
            target = tmp_path / kind
            response = client.post(root + "/" + kind + "/checked-save", json={"path": str(target)})
            assert response.status_code == 200 and target.is_dir()
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
