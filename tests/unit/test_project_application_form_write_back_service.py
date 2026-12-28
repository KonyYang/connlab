from __future__ import annotations

from pathlib import Path
from backend.infrastructure.files.project_folder_required_forms_gateway import ProjectFolderRequiredFormsFileGateway
from types import SimpleNamespace

from docx import Document
import pytest

from backend.infrastructure.office import OfficeFacade
from backend.infrastructure.office.models import SavedLabVerification, WordApplicationFormIssue

from backend.application.project_basic_information_output import (
    ConfirmedBasicInformationSnapshot,
)
from backend.application.project_schedule_output import ConfirmedProjectScheduleSnapshot
from backend.application.official_project_workspace_service import OfficialWorkspaceRecord
from backend.application.project_application_form_write_back_service import (
    ProjectApplicationFormWriteBackError,
    ProjectApplicationFormWriteBackService,
)
from backend.application.project_folder_required_forms_service import compute_sha256
from backend.application.project_output_record_service import ProjectOutputStatusItem
from backend.domain import (
    ApplicationForm,
    FileAsset,
    FileAssetType,
    Project,
    ProjectOutputKind,
    ProjectOutputSource,
    ProjectOutputStatus,
    ProjectStatus,
)


def test_application_form_write_back_updates_copied_submitted_material_docx(
    tmp_path: Path,
) -> None:
    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    submitted = official / "Submitted Material"
    target = submitted / "application.docx"
    _write_docx(target, include_request=True)
    output_store = _OutputStore()
    service = ProjectApplicationFormWriteBackService(
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(),
        workspace_store=_WorkspaceStore(official),
        application_form_store=_ApplicationFormStore(target),
        file_asset_store=_FileAssetStore(target),
        basic_information_reader=_BasicInformationReader(_basic_information()),
        project_schedule_reader=_ScheduleReader(),
        output_record_service=output_store,
    )

    result = service.write_back("P1")

    assert result.status == "updated"
    assert result.target_path == target
    values = _read_table_values(target)
    assert values["LTR Number"] == "DL-001"
    assert values["Lab Performing the Tests"] == "Dongguan"
    assert values["Lab Personnel Assigned"] == "BI Leader"
    assert values["Date Lab Received Samples"] == "20 Jun 2026"
    assert values["Estimated Completion Date"] == "02 Jul 2026"
    assert values["Condition of Samples when Received"] == "Acceptable"
    assert output_store.commands
    assert str(target) == output_store.commands[-1].output_path
    assert output_store.commands[-1].source_context_signature == (
        f"application-form:F1@source:{service._forms.original.sha256}|"
        "basic:2@394f0d9772b800b7086b0d43d7a5bb748f33efafc474c39e9e25d4dc481712fe"
        "|retained-original:v3|verified-lab:v1|application-form-output:lab_section_v2|schedule:psr-1@fp"
    )
    assert output_store.commands[-1].status is ProjectOutputStatus.CURRENT
    assert output_store.commands[-1].source is ProjectOutputSource.SYSTEM_GENERATED
    assert any(item.label == "application_form.office_write" for item in result.timings)


def test_application_form_write_back_keeps_word_path_short_for_deep_project(tmp_path, monkeypatch):
    import os
    user_temp = tmp_path / 'Local' / 'Temp'
    user_temp.mkdir(parents=True)
    monkeypatch.setenv('LOCALAPPDATA', str(user_temp.parent))
    official = tmp_path / ('project-' + 'a' * 90)
    target = official / 'Submitted Material' / ('request-' + 'b' * 65 + '.docx')
    _write_docx(target)
    opened_paths = []

    class PathLimitedOffice(_CapturingOffice):
        def write_word_application_form_fields_with_owned_session(self, source_path, fields, **kwargs):
            opened_paths.append(source_path)
            assert len(str(source_path.resolve())) < 240, 'Word cannot open long staging paths'
            assert source_path.read_bytes() == target.read_bytes()
            return self._write(fields)

    service = ProjectApplicationFormWriteBackService(
        project_schedule_reader=_ConfirmedSchedule(),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(), workspace_store=_WorkspaceStore(official),
        application_form_store=_ApplicationFormStore(target), file_asset_store=_FileAssetStore(target),
        basic_information_reader=_BasicInformationReader(_basic_information()),
        output_record_service=_OutputStore(), office=PathLimitedOffice(),
    )
    assert service.write_back('P1').status == 'current'
    assert target.is_file()
    assert opened_paths and not opened_paths[0].exists()
    if os.name == 'nt':
        assert opened_paths[0].parent.parent == user_temp


def test_application_form_write_back_blocks_without_confirmed_basic_information(
    tmp_path: Path,
) -> None:
    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    target = official / "Submitted Material" / "application.docx"
    _write_docx(target)
    service = ProjectApplicationFormWriteBackService(
        project_schedule_reader=_ConfirmedSchedule(),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(),
        workspace_store=_WorkspaceStore(official),
        application_form_store=_ApplicationFormStore(target),
        file_asset_store=_FileAssetStore(target),
        basic_information_reader=_BasicInformationReader(None),
        output_record_service=_OutputStore(),
        office=_RejectingOffice(),
    )

    try:
        service.write_back("P1")
    except ProjectApplicationFormWriteBackError as exc:
        assert "Basic Information" in str(exc)
    else:
        raise AssertionError("Expected Basic Information blocker.")


def test_application_form_write_back_rebuilds_managed_output_and_backs_up_intermediate_edit(
    tmp_path: Path,
) -> None:
    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    target = official / "Submitted Material" / "application.docx"
    _write_docx(target)
    original_sha = compute_sha256(target)
    forms = _ApplicationFormStore(target)
    target.write_text("operator changed", encoding="utf-8")
    output_store = _OutputStore(
        items=(
            ProjectOutputStatusItem(
                output_kind=ProjectOutputKind.SECTION2_WRITE_BACK,
                status=ProjectOutputStatus.CURRENT,
                output_path=str(target),
                source=ProjectOutputSource.SYSTEM_GENERATED,
                draft_id="D1",
                draft_version=1,
                reason="current",
                updated_at="2026-06-20T00:00:00+00:00",
                output_sha256=original_sha,
                output_size_bytes=1,
                source_context_signature="application-form:F1|basic:1@old",
            ),
        )
    )
    office = OfficeFacade()
    service = ProjectApplicationFormWriteBackService(
        project_schedule_reader=_ConfirmedSchedule(),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(),
        workspace_store=_WorkspaceStore(official),
        application_form_store=forms,
        file_asset_store=_FileAssetStore(target),
        basic_information_reader=_BasicInformationReader(_basic_information()),
        output_record_service=output_store,
        office=office,
    )

    result = service.write_back("P1")
    assert result.status == "needs_review"
    assert result.application_issues and output_store.commands[-1].status == ProjectOutputStatus.STALE
    assert _read_table_values(target)["LTR Number"] == "DL-001"
    assert [p.read_bytes() for p in (official.parent / "History").rglob("*.docx")] == [b"operator changed"]


def test_application_form_write_back_skips_current_matching_target(
    tmp_path: Path,
) -> None:
    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    target = official / "Submitted Material" / "application.docx"
    _write_verified_docx(target)
    target_sha = compute_sha256(target)
    output_store = _OutputStore(
        items=(
            ProjectOutputStatusItem(
                output_kind=ProjectOutputKind.SECTION2_WRITE_BACK,
                status=ProjectOutputStatus.CURRENT,
                output_path=str(target),
                source=ProjectOutputSource.SYSTEM_GENERATED,
                draft_id="D1",
                draft_version=1,
                reason="current",
                updated_at="2026-06-20T00:00:00+00:00",
                output_sha256=target_sha,
                output_size_bytes=target.stat().st_size,
                source_context_signature=_context(target_sha),
            ),
        )
    )
    office = _RejectingOffice()
    service = ProjectApplicationFormWriteBackService(
        project_schedule_reader=_ConfirmedSchedule(),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(),
        workspace_store=_WorkspaceStore(official),
        application_form_store=_ApplicationFormStore(target),
        file_asset_store=_FileAssetStore(target),
        basic_information_reader=_BasicInformationReader(_basic_information()),
        output_record_service=output_store,
        office=office,
    )

    result = service.write_back("P1")

    assert result.status == "current"
    assert result.output_record_id is None
    assert office.calls == 0
    assert not output_store.commands
    assert any(item.label == "application_form.total" for item in result.timings)
    assert any(item.label == "application_form.reuse_lookup" for item in result.timings)


def test_application_form_write_back_reuses_verified_artifact_without_office(
    tmp_path: Path,
) -> None:
    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    target = official / "Submitted Material" / "application.docx"
    reusable = tmp_path / "cache" / "application.docx"
    _write_docx(target)
    _write_verified_docx(reusable)
    source_sha = compute_sha256(target)
    reusable_sha = compute_sha256(reusable)
    output_store = _OutputStore()
    artifact_store = _ReusableStore(reusable)
    service = ProjectApplicationFormWriteBackService(
        project_schedule_reader=_ConfirmedSchedule(),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(),
        workspace_store=_WorkspaceStore(official),
        application_form_store=_ApplicationFormStore(target),
        file_asset_store=_FileAssetStore(target),
        request_material_collection_store=_CollectionStore(target, source_sha),
        basic_information_reader=_BasicInformationReader(_basic_information()),
        output_record_service=output_store,
        office=_RejectingOffice(),
        reusable_artifact_store=artifact_store,
    )

    result = service.write_back("P1")

    assert result.status == "reused"
    assert compute_sha256(target) == reusable_sha
    assert artifact_store.find_calls == [("P1", _context(source_sha), target)]
    assert output_store.commands[-1].source_context_signature == _context(source_sha)
    assert any(item.label == "application_form.reuse_copy" for item in result.timings)


def test_application_form_write_back_does_not_reuse_cache_when_retained_original_is_unverified(
    tmp_path: Path,
) -> None:
    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    target = official / "Submitted Material" / "application.docx"
    reusable = tmp_path / "cache" / "application.docx"
    _write_docx(target)
    _write_docx(reusable)
    artifact_store = _ReusableStore(reusable)
    office = _CapturingOffice()
    service = ProjectApplicationFormWriteBackService(
        project_schedule_reader=_ConfirmedSchedule(),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(),
        workspace_store=_WorkspaceStore(official),
        application_form_store=_ApplicationFormStore(target),
        file_asset_store=_FileAssetStore(target),
        basic_information_reader=_BasicInformationReader(_basic_information()),
        output_record_service=_OutputStore(),
        office=office,
        reusable_artifact_store=artifact_store,
    )

    service._forms.original.sha256 = ""
    with pytest.raises(ProjectApplicationFormWriteBackError, match="verified"):
        service.write_back("P1")
    assert office.calls == 0
    assert artifact_store.find_calls == []


def test_application_form_write_back_uses_basic_information_without_project_fallback(
    tmp_path: Path,
) -> None:
    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    target = official / "Submitted Material" / "application.docx"
    _write_docx(target)
    office = _CapturingOffice()
    service = ProjectApplicationFormWriteBackService(
        project_schedule_reader=_ConfirmedSchedule(),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(),
        workspace_store=_WorkspaceStore(official),
        application_form_store=_ApplicationFormStore(target),
        file_asset_store=_FileAssetStore(target),
        basic_information_reader=_BasicInformationReader(
            _basic_information_with_conflicting_sources()
        ),
        output_record_service=_OutputStore(),
        office=office,
    )

    service.write_back("P1")

    assert office.fields["description_pn"] == "101-BI"
    assert "product_description" not in office.fields
    assert office.fields["test_item"] == "BI Test Item"
    assert office.fields["applicable_specifications"] == "BI Spec"
    assert office.fields["requested_by"] == "BI Requester"
    assert "requester" not in office.fields
    assert office.fields["location"] == "BI Dongguan"
    assert "manufacturing_site" not in office.fields
    assert office.fields["project_leader"] == "BI Leader"
    assert "assigned_personnel" not in office.fields
    assert "Connector" not in office.fields.values()
    assert "Qualification Testing" not in office.fields.values()
    assert "MP Cao" not in office.fields.values()


def test_application_form_write_back_does_not_promote_unconfirmed_parsed_assignee(
    tmp_path: Path,
) -> None:
    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    target = official / "Submitted Material" / "application.docx"
    _write_docx(target)
    office = _CapturingOffice()
    service = ProjectApplicationFormWriteBackService(
        project_schedule_reader=_ConfirmedSchedule(),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(),
        workspace_store=_WorkspaceStore(official),
        application_form_store=_ApplicationFormStore(target, assigned_personnel="Parsed Engineer"),
        file_asset_store=_FileAssetStore(target),
        basic_information_reader=_BasicInformationReader(
            _basic_information_with_blank_project_leader()
        ),
        output_record_service=_OutputStore(),
        office=office,
    )

    with pytest.raises(ProjectApplicationFormWriteBackError, match="Lab Personnel Assigned"):
        service.write_back("P1")
    assert office.calls == 0


def test_application_form_write_back_blocks_missing_required_value_before_office(
    tmp_path: Path,
) -> None:
    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    target = official / "Submitted Material" / "application.docx"
    _write_docx(target)
    office = _RejectingOffice()
    service = ProjectApplicationFormWriteBackService(
        project_schedule_reader=_ConfirmedSchedule(),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(),
        workspace_store=_WorkspaceStore(official),
        application_form_store=_ApplicationFormStore(target),
        file_asset_store=_FileAssetStore(target),
        basic_information_reader=_BasicInformationReader(_basic_information_missing_lab()),
        output_record_service=_OutputStore(),
        office=office,
    )

    try:
        service.write_back("P1")
    except ProjectApplicationFormWriteBackError as exc:
        assert "Lab Performing the Tests" in str(exc)
    else:
        raise AssertionError("Expected required Basic Information blocker.")
    assert office.calls == 0


def test_application_form_write_back_blocks_gateway_critical_failure(
    tmp_path: Path,
) -> None:
    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    target = official / "Submitted Material" / "application.docx"
    _write_docx(target)
    output_store = _OutputStore()
    service = ProjectApplicationFormWriteBackService(
        project_schedule_reader=_ConfirmedSchedule(),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(),
        workspace_store=_WorkspaceStore(official),
        application_form_store=_ApplicationFormStore(target),
        file_asset_store=_FileAssetStore(target),
        basic_information_reader=_BasicInformationReader(_basic_information()),
        output_record_service=output_store,
        office=_FailingOffice("Application Form header LTR location not found."),
    )

    try:
        service.write_back("P1")
    except ProjectApplicationFormWriteBackError as exc:
        assert "Lab Test Request Number" in str(exc)
    else:
        raise AssertionError("Expected gateway critical failure blocker.")
    assert not output_store.commands


def test_application_form_write_back_uses_selected_request_material_target(
    tmp_path: Path,
) -> None:
    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    submitted = official / "Submitted Material"
    selected_target = submitted / "selected request.docx"
    other_target = submitted / "other request.docx"
    _write_docx(selected_target)
    _write_docx(other_target)
    office = _CapturingOffice()
    service = ProjectApplicationFormWriteBackService(
        project_schedule_reader=_ConfirmedSchedule(),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(),
        workspace_store=_WorkspaceStore(official),
        application_form_store=_ApplicationFormStore(selected_target),
        file_asset_store=_FileAssetStore(other_target),
        request_material_collection_store=_CollectionStore(selected_target),
        basic_information_reader=_BasicInformationReader(_basic_information()),
        output_record_service=_OutputStore(),
        office=office,
    )

    result = service.write_back("P1")

    assert result.target_path == selected_target
    assert office.calls == 1
    assert office.owned_session_calls == 1
    assert office.default_calls == 0


def test_application_form_write_back_allows_rebuilt_target_restored_to_source(
    tmp_path: Path,
) -> None:
    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    target = official / "Submitted Material" / "application.docx"
    _write_docx(target)
    source_sha = compute_sha256(target)
    output_store = _OutputStore(
        items=(
            ProjectOutputStatusItem(
                output_kind=ProjectOutputKind.SECTION2_WRITE_BACK,
                status=ProjectOutputStatus.CURRENT,
                output_path=str(target),
                source=ProjectOutputSource.SYSTEM_GENERATED,
                draft_id="D1",
                draft_version=1,
                reason="current",
                updated_at="2026-06-20T00:00:00+00:00",
                output_sha256="old-managed-write-back-sha",
                output_size_bytes=1,
                source_context_signature="application-form:F1|basic:1@old",
            ),
        )
    )
    office = _CapturingOffice()
    service = ProjectApplicationFormWriteBackService(
        project_schedule_reader=_ConfirmedSchedule(),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(),
        workspace_store=_WorkspaceStore(official),
        application_form_store=_ApplicationFormStore(target),
        file_asset_store=_FileAssetStore(target),
        request_material_collection_store=_CollectionStore(target, source_sha),
        basic_information_reader=_BasicInformationReader(_basic_information()),
        output_record_service=output_store,
        office=office,
    )

    result = service.write_back("P1")

    assert result.target_path == target
    assert office.calls == 1


def _write_verified_docx(path):
    _write_docx(path)
    document = Document(path)
    for row, value in zip(document.tables[0].rows,
                          ("DL-001", "Dongguan", "BI Leader", "20 Jun 2026", "30 Jun 2026", "Acceptable"),
                          strict=True):
        row.cells[1].text = value
    document.save(path)


def _write_docx(path: Path, *, include_request=False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    document = Document()
    table = document.add_table(rows=0, cols=2)
    for label in (
        "LTR Number",
        "Lab Performing the Tests",
        "Lab Personnel Assigned",
        "Date Lab Received Samples",
        "Estimated Completion Date",
        "Condition of Samples when Received",
    ):
        row = table.add_row()
        row.cells[0].text = label
        row.cells[1].text = ""
    if include_request:
        request = document.add_table(rows=0, cols=2)
        for label in ("Project number", "Product name", "Requested testing", "Requested by", "Email"):
            request.add_row().cells[0].text = label
    document.save(path)


def _read_table_values(path: Path) -> dict[str, str]:
    document = Document(path)
    values = {
        row.cells[0].text.strip(): row.cells[1].text.strip()
        for row in document.tables[0].rows
    }
    return values


class _ProjectStore:
    def get(self, project_id: str) -> Project | None:
        return Project(
            project_id=project_id,
            project_no="DL-001",
            product_name="Connector",
            requestor="MP Cao",
            status=ProjectStatus.FOLDER_CREATED,
            business_unit="BU",
        )


class _WorkspaceStore:
    def __init__(self, official: Path) -> None:
        self.official = official

    def get_by_project(self, project_id: str) -> OfficialWorkspaceRecord:
        return OfficialWorkspaceRecord(
            workspace_id="W1",
            project_id=project_id,
            dl_number="DL-001",
            local_workspace_path=self.official.parent,
            source_book_path=self.official.parent / "Source Book",
            official_folder_path=self.official,
            manifest_path=self.official.parent / ".connlab" / "manifest.json",
            template_source_path=Path("D:/Source/Template/DL-XXXX-YY-ZZZ project"),
            created_at="2026-06-19T00:00:00Z",
        )


class _ApplicationFormStore:
    def __init__(self, source: Path, *, assigned_personnel: str = "", output_name=None) -> None:
        self.assigned_personnel = assigned_personnel
        self.original = SimpleNamespace(
            data=source.read_bytes(), sha256=compute_sha256(source), project_id="P1", form_id="F1",
            revision=1, source_asset_id="A1", output_name=output_name or source.name,
        )

    def current_original(self, project_id):
        return self.original

    def list_by_project(self, project_id: str) -> list[ApplicationForm]:
        return [
            ApplicationForm(
                form_id="F1",
                project_id=project_id,
                form_no="E-3718",
                revision="H",
                requester="MP Cao",
                email="mp@example.test",
                requested_testing="Qualification Testing",
                received_date="2026-06-01",
                assigned_personnel=self.assigned_personnel,
            )
        ]


class _FileAssetStore:
    def __init__(self, target: Path) -> None:
        self.target = target

    def list_by_project(self, project_id: str) -> list[FileAsset]:
        return [
            FileAsset(
                asset_id="A1",
                project_id=project_id,
                asset_type=FileAssetType.APPLICATION_FORM,
                path=self.target.parent.parent / "intake" / self.target.name,
                original_name="application.docx",
                source_role="selected_application_form",
            )
        ]


class _CollectionStore:
    def __init__(self, target: Path, source_sha: str | None = None) -> None:
        self.target = target
        self.source_sha = source_sha or compute_sha256(target)

    def latest_by_project(self, project_id: str):
        return SimpleNamespace(collection_id="C1")

    def list_items(self, collection_id: str):
        return (
            SimpleNamespace(
                source_asset_id="A1",
                status="copied",
                source_asset_type="application_form",
                source_role="selected_application_form",
                source_path=self.target,
                target_area="submitted_material",
                target_path=self.target,
                sha256=self.source_sha,
            ),
        )


class _OutputStore:
    def __init__(
        self,
        items: tuple[ProjectOutputStatusItem, ...] = tuple(),
    ) -> None:
        self.commands = []
        self.items = items

    def get_status_summary(self, project_id: str):
        return type(
            "_Summary",
            (),
            {"active_draft_id": "D1", "items": self.items},
        )()

    def register_output(self, command):
        self.commands.append(command)

        class _Record:
            output_record_id = "O1"

        return _Record()


class _ReusableStore:
    def __init__(self, reusable: Path | None = None) -> None:
        self.reusable = reusable
        self.find_calls: list[tuple[str, str, Path]] = []
        self.save_calls: list[tuple[str, str, Path, str]] = []

    def find_current_artifact(
        self,
        *,
        project_id: str,
        source_context_signature: str,
        final_target_path: Path,
    ) -> Path | None:
        self.find_calls.append(
            (project_id, source_context_signature, final_target_path)
        )
        return self.reusable

    def save_current_artifact(
        self,
        *,
        project_id: str,
        source_context_signature: str,
        source_path: Path,
        source_sha256: str,
    ) -> None:
        self.save_calls.append(
            (project_id, source_context_signature, source_path, source_sha256)
        )


class _BasicInformationReader:
    def __init__(self, snapshot: ConfirmedBasicInformationSnapshot | None) -> None:
        self.snapshot = snapshot

    def get_latest_confirmed(
        self, project_id: str
    ) -> ConfirmedBasicInformationSnapshot | None:
        return self.snapshot


class _ConfirmedSchedule:
    def get_latest_confirmed(self, project_id):
        return SimpleNamespace(estimated_completion_date="30 Jun 2026", context_signature="schedule:confirmed")


class _ScheduleReader:
    def get_latest_confirmed(self, project_id: str):
        return ConfirmedProjectScheduleSnapshot(
            project_id=project_id, revision_id="psr-1", revision_sequence=1,
            sample_received_date="20 Jun 2026", post_test_buffer_days="2",
            test_start_date="22 Jun 2026", test_complete_date="30 Jun 2026",
            estimated_completion_date="02 Jul 2026", context_signature="schedule:psr-1@fp",
        )


class _RejectingOffice:
    def verify_saved_lab_fields(self, path, expected):
        return OfficeFacade().verify_saved_lab_fields(path, expected)

    def __init__(self) -> None:
        self.calls = 0

    def write_word_application_form_fields(self, source_path: Path, fields: dict[str, str]):
        self.calls += 1
        raise AssertionError("Office writer should not be called.")

    def write_word_application_form_fields_with_owned_session(
        self,
        source_path: Path,
        fields: dict[str, str], **kwargs,
    ):
        self.calls += 1
        raise AssertionError("Office writer should not be called.")


class _CapturingOffice:
    def verify_saved_lab_fields(self, path, expected):
        return SavedLabVerification(values=dict(expected))

    def __init__(self) -> None:
        self.calls = 0
        self.default_calls = 0
        self.owned_session_calls = 0
        self.fields: dict[str, str] = {}

    def write_word_application_form_fields(self, source_path: Path, fields: dict[str, str]):
        self.default_calls += 1
        return self._write(fields)

    def write_word_application_form_fields_with_owned_session(
        self,
        source_path: Path,
        fields: dict[str, str], **kwargs,
    ):
        self.owned_session_calls += 1
        return self._write(fields)

    def _write(self, fields: dict[str, str]):
        self.calls += 1
        self.fields = dict(fields)

        class _Result:
            changed_fields = tuple()
            unchanged_fields = tuple()
            warnings = tuple()

        return _Result()


class _FailingOffice:
    def __init__(self, message: str) -> None:
        self.message = message

    def write_word_application_form_fields(self, source_path: Path, fields: dict[str, str]):
        raise ValueError(self.message)

    def write_word_application_form_fields_with_owned_session(
        self,
        source_path: Path,
        fields: dict[str, str], **kwargs,
    ):
        raise ValueError(self.message)


def _basic_information() -> ConfirmedBasicInformationSnapshot:
    return ConfirmedBasicInformationSnapshot(
        project_id="P1",
        version=2,
        values={
            "dl_number": "DL-001",
            "project_number": "PN-1",
            "product_description": "Connector from Basic Info",
            "tests_to_be_performed": "BI Qualification Test",
            "requested_by": "Requester BI",
            "requestor_email": "requester@example.test",
            "date_lab_received_samples": "20 Jun 2026",
            "estimated_completion_date": "30 Jun 2026",
            "condition_of_samples_when_received": "Acceptable",
            "lab_performing_tests": "Dongguan",
            "project_leader": "BI Leader",
        },
        source_signature='{"dl_number":"DL-001"}',
        confirmed_at="2026-06-20T00:00:00+00:00",
        confirmed_by="Lab User",
    )


def _context(source_sha: str = "unknown") -> str:
    return (
        f"application-form:F1@source:{source_sha}|"
        "basic:2@394f0d9772b800b7086b0d43d7a5bb748f33efafc474c39e9e25d4dc481712fe"
        "|retained-original:v3|verified-lab:v1|application-form-output:lab_section_v2|schedule:confirmed"
    )


def _basic_information_with_conflicting_sources() -> ConfirmedBasicInformationSnapshot:
    return ConfirmedBasicInformationSnapshot(
        project_id="P1",
        version=3,
        values={
            "dl_number": "DL-001",
            "description_pn": "101-BI",
            "product_description": "",
            "tests_to_be_performed": "BI Test Item",
            "requested_by": "BI Requester",
            "location": "BI Dongguan",
            "project_leader": "BI Leader",
            "applicable_specifications": "BI Spec",
            "lab_performing_tests": "BI Lab",
            "date_lab_received_samples": "21 Jun 2026",
            "estimated_completion_date": "30 Jun 2026",
            "condition_of_samples_when_received": "Acceptable",
        },
        source_signature='{"dl_number":"DL-001","version":3}',
        confirmed_at="2026-06-21T00:00:00+00:00",
        confirmed_by="Lab User",
    )


def _basic_information_with_blank_project_leader() -> ConfirmedBasicInformationSnapshot:
    return ConfirmedBasicInformationSnapshot(
        project_id="P1",
        version=4,
        values={
            "dl_number": "DL-001",
            "project_leader": "",
            "lab_performing_tests": "Dongguan",
            "date_lab_received_samples": "20 Jun 2026",
            "estimated_completion_date": "30 Jun 2026",
            "condition_of_samples_when_received": "Acceptable",
        },
        source_signature='{"dl_number":"DL-001","version":4}',
        confirmed_at="2026-06-21T00:00:00+00:00",
        confirmed_by="Lab User",
    )


def _basic_information_missing_lab() -> ConfirmedBasicInformationSnapshot:
    return ConfirmedBasicInformationSnapshot(
        project_id="P1",
        version=5,
        values={
            "dl_number": "DL-001",
            "project_leader": "BI Leader",
            "date_lab_received_samples": "20 Jun 2026",
            "estimated_completion_date": "30 Jun 2026",
            "condition_of_samples_when_received": "Acceptable",
        },
        source_signature='{"dl_number":"DL-001","version":5}',
        confirmed_at="2026-06-21T00:00:00+00:00",
        confirmed_by="Lab User",
    )


def _direct_service(target, outputs, *, office=None, cache=None):
    return ProjectApplicationFormWriteBackService(
        project_schedule_reader=_ConfirmedSchedule(),
        file_gateway=ProjectFolderRequiredFormsFileGateway(),
        project_store=_ProjectStore(), workspace_store=_WorkspaceStore(target.parent.parent),
        application_form_store=_ApplicationFormStore(target), file_asset_store=_FileAssetStore(target),
        request_material_collection_store=_CollectionStore(target, compute_sha256(target)),
        basic_information_reader=_BasicInformationReader(_basic_information()),
        output_record_service=outputs, office=office, reusable_artifact_store=cache,
    )


@pytest.mark.parametrize("scenario", ["old_context", "current", "reusable", "empty_receipt"])
def test_direct_write_requires_verified_lab_values_even_without_changes(tmp_path, scenario):
    target = tmp_path / "project" / "official" / "Submitted Material" / "application.docx"
    _write_docx(target)
    original = target.read_bytes()
    source_sha = compute_sha256(target)
    items = ()
    office = OfficeFacade()
    cache = None
    if scenario in {"current", "old_context"}:
        context = _context(source_sha)
        if scenario == "old_context":
            context = context.replace("|verified-lab:v1", "")
        items = (ProjectOutputStatusItem(
            output_kind=ProjectOutputKind.SECTION2_WRITE_BACK, status=ProjectOutputStatus.CURRENT,
            output_path=str(target), source=ProjectOutputSource.SYSTEM_GENERATED, draft_id="D1",
            draft_version=1, reason="current", updated_at="2026-06-20T00:00:00+00:00",
            output_sha256=source_sha, output_size_bytes=target.stat().st_size, source_context_signature=context,
        ),)
    elif scenario == "reusable":
        cached = tmp_path / "cache" / "application.docx"
        _write_docx(cached)
        cache = _ReusableStore(cached)
    else:
        office.write_word_application_form_fields_with_owned_session = (
            _CapturingOffice().write_word_application_form_fields_with_owned_session
        )
    outputs = _OutputStore(items=items)
    service = _direct_service(target, outputs, office=office, cache=cache)
    if scenario == "old_context":
        assert service.preview("P1")["action"] == "update"
        assert service.write_back("P1").status == "needs_review"
        assert outputs.commands[-1].status is ProjectOutputStatus.STALE
        assert _read_table_values(target)["Date Lab Received Samples"] == "20 Jun 2026"
        return
    with pytest.raises(ProjectApplicationFormWriteBackError, match="Section 2"):
        service.write_back("P1")
    assert not outputs.commands and target.read_bytes() == original


@pytest.mark.parametrize("conflict", [False, True])
def test_direct_write_rolls_back_only_its_own_publication_and_keeps_original(tmp_path, conflict):
    target = tmp_path / "project" / "official" / "Submitted Material" / "application.docx"
    _write_docx(target)
    original = target.read_bytes()
    outputs = _OutputStore()
    office = OfficeFacade()
    verify = office.verify_saved_lab_fields

    def fail_on_final(path, expected):
        assert len(expected) == 5
        if path == target:
            if conflict:
                target.write_bytes(b"external edit")
            return SavedLabVerification({}, (WordApplicationFormIssue("received_date", "mismatch"),))
        return verify(path, expected)

    office.verify_saved_lab_fields = fail_on_final
    with pytest.raises(ProjectApplicationFormWriteBackError, match="Section 2"):
        _direct_service(target, outputs, office=office).write_back("P1")
    assert not outputs.commands
    assert target.read_bytes() == (b"external edit" if conflict else original)
    assert any(path.read_bytes() == original for path in (tmp_path / "project" / "History").rglob("*.docx"))


def test_unmanaged_target_does_not_overwrite_an_edit_after_collection(tmp_path):
    target = tmp_path / "project" / "official" / "Submitted Material" / "application.docx"
    _write_docx(target)
    outputs = _OutputStore()
    office = OfficeFacade()
    service = _direct_service(target, outputs, office=office)
    write = office.write_word_application_form_fields_with_owned_session

    def concurrent_edit(path, fields, **kwargs):
        result = write(path, fields, **kwargs)
        target.write_bytes(b"concurrent edit")
        return result

    office.write_word_application_form_fields_with_owned_session = concurrent_edit
    with pytest.raises(ProjectApplicationFormWriteBackError, match="changed"):
        service.write_back("P1")
    assert target.read_bytes() == b"concurrent edit" and not outputs.commands


def test_direct_write_does_not_accept_missing_verification_results(tmp_path):
    target = tmp_path / "project" / "official" / "Submitted Material" / "application.docx"
    _write_docx(target)
    original = target.read_bytes()
    outputs = _OutputStore()
    office = _CapturingOffice()
    office.verify_saved_lab_fields = lambda path, expected: SavedLabVerification({})
    with pytest.raises(ProjectApplicationFormWriteBackError, match="Section 2"):
        _direct_service(target, outputs, office=office).write_back("P1")
    assert target.read_bytes() == original and not outputs.commands


def test_direct_output_refuses_an_unrelated_same_name_but_accepts_missing_destination(tmp_path):
    target = tmp_path / "project" / "official" / "Submitted Material" / "application.docx"
    _write_docx(target)
    outputs = _OutputStore()
    service = _direct_service(target, outputs)
    service._request_material_collections = None
    target.write_bytes(b"another project owns this output")
    with pytest.raises(ProjectApplicationFormWriteBackError, match="Another file"):
        service.write_back("P1")
    assert not outputs.commands and target.read_bytes() == b"another project owns this output"
    target.unlink()
    service.write_back("P1")
    assert _read_table_values(target)["LTR Number"] == "DL-001"
    assert len(outputs.commands) == 1


def test_direct_and_batch_supply_identical_confirmed_rows_and_no_sample_replacement(tmp_path):
    from dataclasses import replace
    from backend.domain.test_requirement import TestRequirementRow
    from backend.infrastructure.files.recoverable_output_publisher import require_safe_output_path

    target = tmp_path / "project" / "official" / "Submitted Material" / "application.docx"
    _write_docx(target)
    rows = (TestRequirementRow("Visual inspection", "IEC 1"), TestRequirementRow("Electrical", "IEC 2"))
    calls = []

    class Capture(_CapturingOffice):
        def write_word_application_form_fields_with_owned_session(self, path, fields, **options):
            calls.append((fields, options))
            return SimpleNamespace(changed_fields=[SimpleNamespace(field_key=k, new_value=v)
                                                   for k, v in fields.items()], unchanged_fields=(), warnings=())

    service = _direct_service(target, _OutputStore(), office=Capture())
    service._basic_information.snapshot = replace(_basic_information(), test_requirement_rows=rows)
    service.write_back("P1")
    stage = tmp_path / "stage"
    stage.mkdir()
    plan = service.prepare_staging("P1", path_guard=require_safe_output_path)
    service.generate_staged(plan, stage_dir=stage, target_name=target.name, path_guard=require_safe_output_path)
    assert len(calls) == 2 and calls[0] == calls[1]
    assert calls[0][1] == {"sample_rows": (), "test_requirement_rows": rows}


def test_partial_row_receipt_survives_repeated_generation_and_never_enters_current_cache(tmp_path):
    from dataclasses import replace
    from backend.domain.test_requirement import TestRequirementRow
    target = tmp_path / "project" / "official" / "Submitted Material" / "application.docx"
    _write_docx(target)
    request = Document(target)
    table = request.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Tests to Be Performed"
    table.cell(0, 1).text = "Applicable Specifications"
    request.save(target)
    cache, outputs = _ReusableStore(), _OutputStore()
    service = _direct_service(target, outputs, cache=cache)
    basic = _basic_information()
    service._basic_information.snapshot = replace(basic, test_requirement_rows=(
        TestRequirementRow("Visual inspection", "IEC 1"), TestRequirementRow("Electrical", "IEC 2")))
    for attempt in (1, 2):
        receipt = service.write_back("P1")
        assert receipt.status == "needs_review"
        assert receipt.updated_row_numbers == (1,)
        assert receipt.unchanged_row_numbers == ()
        assert any(item.get("row") == 2 and "no matching row" in item["reason"] for item in receipt.application_issues)
        assert any("row 2" in warning for warning in receipt.warnings)
        assert Document(target).tables[1].cell(1, 0).text == "Visual inspection"
        assert len(outputs.commands) == attempt and not cache.save_calls
        command = outputs.commands[-1]
        assert command.status is ProjectOutputStatus.STALE
        assert "row 2" in command.note
        outputs.items = (command,)
        assert service.preview("P1")["action"] == "update"
