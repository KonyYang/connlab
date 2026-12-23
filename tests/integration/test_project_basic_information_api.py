from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.api.dependencies import get_project_basic_information_service, get_session, get_settings
from backend.api.main import app
from backend.application.project_lifecycle_write_guard import (
    ProjectLifecycleReadonlyError,
    ProjectLifecycleWriteGuardNotFoundError,
)
from backend.application.project_basic_information_service import (
    ProjectBasicInformationDraft,
    ProjectBasicInformationFieldSuggestion,
    ProjectBasicInformationMissingRequiredError,
    ProjectBasicInformationProjectNotFoundError,
    ProjectBasicInformationRecord,
    ProjectBasicInformationResult,
    ProjectBasicInformationSampleRow,
)
from backend.domain import (
    IntakeCase, IntakeCaseStatus, IntakeDraft, IntakePackage, IntakePackageSourceType,
    IntakePackageStatus, Project, ProjectLifecycleState, SampleInfo,
)
from backend.infrastructure.storage.database import init_db
from backend.infrastructure.storage.models import SampleInfoModel
from backend.infrastructure.storage.repositories import (
    IntakeCaseRepository, IntakeDraftRepository, IntakePackageRepository, ProjectRepository,
    SampleInfoRepository,
)
from backend.shared.config import Settings


def test_get_basic_information_returns_typed_unconfirmed_draft() -> None:
    service = _Service()
    app.dependency_overrides[get_project_basic_information_service] = lambda: service
    try:
        response = TestClient(app).get("/api/projects/P1/basic-information")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload["project_id"] == "P1"
    assert payload["status"] == "unconfirmed"
    assert payload["draft"]["values"]["dl_number"] == "DL-2026-05-011"
    assert payload["draft"]["sample_rows"][0]["product_name"] == "Pin"


def test_basic_information_prefills_reviewed_request_specifications_and_preserves_project_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'specifications.sqlite3'}")
    init_db(engine)
    try:
        with Session(engine) as session:
            monkeypatch.setitem(app.dependency_overrides, get_session, lambda: session)
            settings = Settings(
                data_dir=tmp_path / "data", database_path=tmp_path / "specifications.sqlite3",
                projects_dir=tmp_path / "projects", templates_dir=tmp_path / "templates",
            )
            monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)
            project_id = "request-specifications"
            ProjectRepository(session).create(Project(project_id, None, "Connector", "Lab User"))
            IntakePackageRepository(session).create(IntakePackage(
                "mail", IntakePackageSourceType.OUTLOOK_MSG, IntakePackageStatus.IMPORTED,
                "request.msg", tmp_path / "request.msg",
            ))
            IntakeCaseRepository(session).create(IntakeCase(
                "case", "mail", None, IntakeCaseStatus.CONFIRMED, confirmed_project_id=project_id,
            ))
            IntakeDraftRepository(session).create(IntakeDraft(
                "intake", "case", json.dumps({"requested_testing_rows": [
                    {"applicable_specification": "Original specification"},
                ]}), manual_overrides_json=json.dumps({"requested_testing_rows": [
                    {"test_to_be_performed": "Safety test", "applicable_specification": " IEC 62368-1 "},
                    {"test_to_be_performed": "Repeat test", "applicable_specification": "iec 62368-1"},
                    {"test_to_be_performed": "Visual inspection", "applicable_specification": ""},
                    {"test_to_be_performed": "Contact resistance", "applicable_specification": "EIA-364"},
                ]}),
            ))
            client = TestClient(app)
            path = f"/api/projects/{project_id}/basic-information"
            field = "applicable_specifications"
            result = client.get(path)
            assert result.status_code == 200, result.text
            assert result.json()["draft"]["values"][field] == "IEC 62368-1; EIA-364"

            confirmed = client.post(path + "/confirm", json={
                "values": {**_complete_values(), "tests_to_be_performed": "Safety test", field: "Project specification"},
                "confirmed_by": "Lab User",
            })
            assert confirmed.status_code == 200, confirmed.text
            saved = client.put(path + "/draft", json={"values": {"product_description": "Edited"}})
            assert saved.status_code == 200, saved.text
            reopened = client.get(path).json()
            assert reopened["draft"]["values"][field] == "Project specification"
            assert reopened["latest_confirmed"]["values"][field] == "Project specification"
            assert reopened["field_suggestions"][field]["source_value"] == "IEC 62368-1; EIA-364"
    finally:
        engine.dispose()



def test_legacy_and_paired_requirements_survive_save_confirm_and_row_removal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'test-requirements.sqlite3'}")
    init_db(engine)
    try:
        with Session(engine) as session:
            monkeypatch.setitem(app.dependency_overrides, get_session, lambda: session)
            ProjectRepository(session).create(Project("P1", None, "Connector", "Lab User"))
            client = TestClient(app)
            path = "/api/projects/P1/basic-information"
            first = {"tests_to_be_performed": "Safety; precheck\nElectrical verification",
                     "applicable_specifications": "IEC 62368-1; Annex G"}
            second = {"tests_to_be_performed": "Visual inspection", "applicable_specifications": "EIA-364"}
            blank = {"tests_to_be_performed": "", "applicable_specifications": ""}
            values = {**_complete_values(), **first}

            legacy = client.post(path + "/confirm", json={"values": values, "confirmed_by": "Lab User"})
            assert legacy.status_code == 200, legacy.text
            assert legacy.json()["latest_confirmed"]["test_requirement_rows"] is None
            assert legacy.json()["draft"]["values"]["tests_to_be_performed"] == first["tests_to_be_performed"]

            save = client.put(path + "/draft", json={"values": values, "test_requirement_rows": [first, second, blank]})
            assert save.status_code == 200, save.text
            assert client.get(path).json()["draft"]["test_requirement_rows"] == [first, second, blank]
            assert save.json()["latest_confirmed"]["test_requirement_rows"] is None
            legacy_confirm = client.post(path + "/confirm", json={
                "values": save.json()["draft"]["values"], "confirmed_by": "Legacy client",
            })
            assert legacy_confirm.status_code == 409
            assert client.get(path).json()["latest_confirmed"]["test_requirement_rows"] is None

            confirmed = client.post(path + "/confirm", json={
                "values": values, "test_requirement_rows": [first, second, blank], "confirmed_by": "Lab User",
            })
            assert confirmed.status_code == 200, confirmed.text
            reopened = client.get(path).json()
            assert reopened["latest_confirmed"]["test_requirement_rows"] == [first, second]
            assert reopened["draft"]["test_requirement_rows"] == [first, second]
            projected = reopened["latest_confirmed"]["values"]
            assert projected["tests_to_be_performed"] == first["tests_to_be_performed"] + "\nVisual inspection"
            assert projected["applicable_specifications"] == "IEC 62368-1; Annex G\nEIA-364"
            assert all(isinstance(value, str) for value in projected.values())

            old_client = client.put(path + "/draft", json={"values": {**projected, "phone": "1234"}})
            assert old_client.status_code == 200, old_client.text
            assert old_client.json()["draft"]["test_requirement_rows"] == [first, second]
            conflict = client.put(path + "/draft", json={"values": {**projected, "tests_to_be_performed": "Flattened"}})
            assert conflict.status_code == 409
            assert client.get(path).json()["draft"]["test_requirement_rows"] == [first, second]

            same_projection_draft = [first, {**second, "applicable_specifications": ""},
                                     {**second, "tests_to_be_performed": ""}]
            pending = client.put(path + "/draft", json={
                "values": projected, "test_requirement_rows": same_projection_draft,
            })
            assert pending.status_code == 200, pending.text
            assert pending.json()["draft"]["values"] == projected
            blocked = client.post(path + "/confirm", json={"values": projected, "confirmed_by": "Legacy client"})
            assert blocked.status_code == 409
            assert client.get(path).json()["latest_confirmed"]["test_requirement_rows"] == [first, second]

            removed = client.post(path + "/confirm", json={
                "values": projected, "test_requirement_rows": [first], "confirmed_by": "Lab User",
            })
            assert removed.status_code == 200, removed.text
            retained = client.get(path).json()
            assert retained["latest_confirmed"]["test_requirement_rows"] == [first]
            assert retained["draft"]["test_requirement_rows"] == [first]
            assert retained["latest_confirmed"]["values"]["applicable_specifications"] == first["applicable_specifications"]

            cleared = client.put(path + "/draft", json={
                "values": {**projected, "test_item": "Independent heading"},
                "test_requirement_rows": [{**first, "tests_to_be_performed": ""}],
            })
            assert cleared.status_code == 200, cleared.text
            assert cleared.json()["draft"]["values"]["tests_to_be_performed"] == ""
            assert cleared.json()["draft"]["values"]["test_item"] == "Independent heading"
    finally:
        engine.dispose()


def test_review_shows_changed_and_removed_source_samples_without_changing_the_confirmed_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'sample-review.sqlite3'}")
    try:
        init_db(engine)
        with Session(engine) as session:
            monkeypatch.setitem(app.dependency_overrides, get_session, lambda: session)
            client = TestClient(app)
            project_id = "review-samples"
            path = f"/api/projects/{project_id}/basic-information"
            ProjectRepository(session).create(Project(project_id, None, "Connector", "Lab User"))
            samples = SampleInfoRepository(session)
            sample = samples.create(SampleInfo("sample-1", project_id, "Connector", "PN-1"))
            confirmation = client.post(path + "/confirm", json={
                "values": {**_complete_values(), "tests_to_be_performed": "Qualification Testing"},
                "confirmed_by": "Lab User",
            })
            assert confirmation.status_code == 200, confirmation.text

            samples.update(replace(sample, part_number="PN-2"))
            changed = client.get(path).json()
            assert changed["status"] == "needs_review"
            assert "sample_information" in changed["changed_source_fields"]
            assert changed["latest_confirmed"]["sample_rows"][0]["part_number"] == "PN-1"
            assert changed["current_source_sample_rows"][0]["part_number"] == "PN-2"

            session.delete(session.get(SampleInfoModel, "sample-1"))
            session.flush()
            removed = client.get(path).json()
            assert removed["latest_confirmed"]["sample_rows"][0]["part_number"] == "PN-1"
            assert removed["latest_confirmed"]["version"] == 1
            assert removed["current_source_sample_rows"] == []
    finally:
        engine.dispose()


def test_put_basic_information_draft_saves_values() -> None:
    service = _Service()
    app.dependency_overrides[get_project_basic_information_service] = lambda: service
    try:
        response = TestClient(app).put(
            "/api/projects/P1/basic-information/draft",
            json={"values": {"project_type": "PEX"}},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert service.saved_values == {"project_type": "PEX"}
    assert response.json()["draft"]["values"]["project_type"] == "PEX"


def test_post_basic_information_confirm_returns_confirmed_version() -> None:
    service = _Service()
    app.dependency_overrides[get_project_basic_information_service] = lambda: service
    try:
        response = TestClient(app).post(
            "/api/projects/P1/basic-information/confirm",
            json={"values": _complete_values(), "confirmed_by": "Lab User"},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "confirmed"
    assert payload["latest_confirmed"]["version"] == 1
    assert payload["latest_confirmed"]["sample_rows"][0]["lubricant"] == "No"
    assert service.confirmed_by == "Lab User"


def test_post_basic_information_confirm_missing_fields_returns_422() -> None:
    service = _Service(missing=True)
    app.dependency_overrides[get_project_basic_information_service] = lambda: service
    try:
        response = TestClient(app).post(
            "/api/projects/P1/basic-information/confirm",
            json={"values": {"dl_number": "DL-2026-05-011"}, "confirmed_by": "Lab User"},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert "Project Type" in response.json()["detail"]["missing_labels"]


def test_get_basic_information_nonexistent_project_returns_404() -> None:
    service = _Service(not_found=True)
    app.dependency_overrides[get_project_basic_information_service] = lambda: service
    try:
        response = TestClient(app).get("/api/projects/NOPE/basic-information")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json()["detail"] == "Project not found: NOPE"


def test_lifecycle_readonly_draft_save_returns_structured_409_without_mutation() -> None:
    service = _Service(lifecycle_readonly=True)
    app.dependency_overrides[get_project_basic_information_service] = lambda: service
    try:
        response = TestClient(app, raise_server_exceptions=False).put(
            "/api/projects/P1/basic-information/draft",
            json={"values": {"project_type": "PEX"}},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "project_lifecycle_readonly"
    assert detail["project_id"] == "P1"
    assert detail["lifecycle_state"] == "stopped"
    assert detail["closure_type"] is None
    assert detail["close_reason_category"] is None
    assert detail["close_reason_label"] is None
    assert detail["message"] == "This project is stopped. Activate it before making changes."
    assert detail["allowed_actions"] == ["activate"]
    assert service.saved_values is None


def test_lifecycle_guard_missing_project_maps_to_404() -> None:
    service = _Service(lifecycle_guard_not_found=True)
    app.dependency_overrides[get_project_basic_information_service] = lambda: service
    try:
        response = TestClient(app, raise_server_exceptions=False).put(
            "/api/projects/NOPE/basic-information/draft",
            json={"values": {"project_type": "PEX"}},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404
    assert response.json()["detail"] == "Project not found: NOPE"


def _complete_values() -> dict[str, str]:
    return {
        "dl_number": "DL-2026-05-011",
        "project_type": "NPD",
        "product_description": "Coolpower HDF",
        "test_item": "Qualification Testing",
        "requested_by": "MP Cao",
        "project_leader": "Even Yang",
        "lab_performing_tests": "Dongguan",
    }


class _Service:
    def __init__(
        self,
        *,
        missing: bool = False,
        not_found: bool = False,
        lifecycle_readonly: bool = False,
        lifecycle_guard_not_found: bool = False,
    ) -> None:
        self.missing = missing
        self.not_found = not_found
        self.lifecycle_readonly = lifecycle_readonly
        self.lifecycle_guard_not_found = lifecycle_guard_not_found
        self.saved_values: dict[str, str] | None = None
        self.confirmed_by: str | None = None

    def get(self, project_id: str) -> ProjectBasicInformationResult:
        if self.not_found:
            raise ProjectBasicInformationProjectNotFoundError(
                f"Project not found: {project_id}"
            )
        return _result(project_id, status="unconfirmed")

    def save_draft(self, command) -> ProjectBasicInformationResult:
        if self.lifecycle_guard_not_found:
            raise ProjectLifecycleWriteGuardNotFoundError(
                f"Project not found: {command.project_id}"
            )
        if self.lifecycle_readonly:
            raise ProjectLifecycleReadonlyError(
                project_id=command.project_id,
                lifecycle_state=ProjectLifecycleState.STOPPED,
                closure_type=None,
                message="This project is stopped. Activate it before making changes.",
                allowed_actions=("activate",),
            )
        self.saved_values = command.values
        return _result(command.project_id, status="unconfirmed", values=command.values)

    def confirm(self, command) -> ProjectBasicInformationResult:
        if self.lifecycle_readonly:
            raise ProjectLifecycleReadonlyError(
                project_id=command.project_id,
                lifecycle_state=ProjectLifecycleState.STOPPED,
                closure_type=None,
                message="This project is stopped. Activate it before making changes.",
                allowed_actions=("activate",),
            )
        if self.missing:
            raise ProjectBasicInformationMissingRequiredError(
                missing_fields=("project_type",),
                missing_labels=("Project Type",),
            )
        self.confirmed_by = command.confirmed_by
        return _result(
            command.project_id,
            status="confirmed",
            values=command.values,
            confirmed=True,
        )


def _result(
    project_id: str,
    *,
    status: str,
    values: dict[str, str] | None = None,
    confirmed: bool = False,
) -> ProjectBasicInformationResult:
    draft_values = values or {"dl_number": "DL-2026-05-011"}
    sample_rows = (
        ProjectBasicInformationSampleRow(
            product_name="Pin",
            part_number="PN-1",
            lubricant="No",
        ),
    )
    latest_confirmed = None
    if confirmed:
        latest_confirmed = ProjectBasicInformationRecord(
            record_id="BASIC-1",
            project_id=project_id,
            status="confirmed",
            version=1,
            values=draft_values,
            source_signature="sig",
            created_at="2026-06-20T09:00:00+08:00",
            updated_at="2026-06-20T09:00:00+08:00",
            confirmed_at="2026-06-20T09:00:00+08:00",
            confirmed_by="Lab User",
            sample_rows=sample_rows,
        )
    return ProjectBasicInformationResult(
        project_id=project_id,
        status=status,
        draft=ProjectBasicInformationDraft(
            values=draft_values,
            sample_rows=sample_rows,
        ),
        latest_confirmed=latest_confirmed,
        field_suggestions={
            "dl_number": ProjectBasicInformationFieldSuggestion(
                field_key="dl_number",
                source="project_identity",
                source_value="DL-2026-05-011",
                needs_review=False,
            )
        },
        current_source_sample_rows=sample_rows,
        changed_source_fields=tuple(),
        missing_required_fields=tuple(),
        missing_required_labels=tuple(),
        blockers=tuple(),
        warnings=tuple(),
    )
