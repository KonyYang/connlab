from pathlib import Path
from backend.infrastructure.files.recoverable_output_publisher import require_safe_output_path
from types import SimpleNamespace

from backend.application.project_file_generation_staging import RequiredFormsStagingGenerator


def test_operation_stage_overrides_legacy_shared_stage(tmp_path: Path):
    seen = []
    class Status:
        def generate(self, command):
            seen.append(command.output_dir)
            output = command.output_dir / command.target_name
            output.write_bytes(b"status")
            return output
    generator = RequiredFormsStagingGenerator(
        settings=SimpleNamespace(data_dir=tmp_path / "data"),
        fee_template_resource_store=None,
        test_record_service=None, fee_export_service=None,
        customer_feedback_service=None, test_status_service=Status())
    operation_stage = tmp_path / "operation" / "test_status"
    operation_stage.mkdir(parents=True)
    output = generator.generate(project_id="P1", key="test_status", target_name="status.xlsx",
        basic_information=None, confirmed_fee=None, stage_dir=operation_stage)
    assert output == operation_stage / "status.xlsx"
    assert seen == [operation_stage]
    assert not (tmp_path / "data").exists()


def application_service(tmp_path, *, selected=True, basic_available=True, office_warnings=()):
    from backend.application.project_application_form_write_back_service import ProjectApplicationFormWriteBackService
    from backend.application.project_basic_information_output import ConfirmedBasicInformationSnapshot
    from backend.domain import FileAsset, FileAssetType
    from backend.application.project_folder_required_forms_service import compute_sha256
    official = tmp_path / "official"
    submitted = official / "Submitted Material"
    submitted.mkdir(parents=True)
    target = submitted / "application.docx"
    target.write_bytes(b"original Word")
    basic = ConfirmedBasicInformationSnapshot("P1", 1, {
        "dl_number":"DL-001", "lab_performing_tests":"Lab", "project_leader":"Leader",
        "date_lab_received_samples":"10 Nov 2026", "condition_of_samples_when_received":"Good"},
        "basic", None, None)
    asset = FileAsset(asset_id="A1",project_id="P1",asset_type=FileAssetType.APPLICATION_FORM,
        path=tmp_path/"original.docx", original_name="application.docx",sha256=compute_sha256(target))
    calls = []
    class Office:
        def verify_saved_lab_fields(self, path, expected):
            assert path.read_bytes() == b"staged Word"
            from backend.infrastructure.office.models import SavedLabVerification
            assert "ltr_number" not in expected
            return SavedLabVerification(dict(expected))

        def write_word_application_form_fields_with_owned_session(self, path, fields, *, sample_rows):
            assert len(str(path)) < 240
            calls.append(dict(fields))
            path.write_bytes(b"staged Word")
            return SimpleNamespace(changed_fields=tuple(
                SimpleNamespace(field_key=k, new_value=v) for k, v in fields.items()
            ), unchanged_fields=(), warnings=office_warnings)
    service = ProjectApplicationFormWriteBackService(
        project_store=SimpleNamespace(get=lambda _: object()),
        workspace_store=SimpleNamespace(get_by_project=lambda _: SimpleNamespace(
            official_folder_path=official, dl_number="DL-001",
        )),
        application_form_store=SimpleNamespace(
            list_by_project=lambda _: [SimpleNamespace(form_id="F1", assigned_personnel="Leader")],
            current_original=lambda _: SimpleNamespace(project_id="P1", form_id="F1", source_asset_id="A1",
                revision=1, output_name="application.docx", data=b"original Word", sha256=asset.sha256) if selected else None,
        ),
        file_asset_store=SimpleNamespace(list_by_project=lambda _: [asset] if selected else []),
        basic_information_reader=SimpleNamespace(get_latest_confirmed=lambda _: basic if basic_available else None),
        project_schedule_reader=SimpleNamespace(get_latest_confirmed=lambda _: SimpleNamespace(
            context_signature="schedule",estimated_completion_date="20 Nov 2026")),
        output_record_service=SimpleNamespace(get_status_summary=lambda _: SimpleNamespace(items=())),
        file_gateway=SimpleNamespace(), office=Office())
    return service,target,calls


def test_application_generation_stages_without_publishing_or_registering(tmp_path):
    service,target,calls = application_service(tmp_path)
    context = service.prepare_staging("P1",path_guard=require_safe_output_path)
    stage = tmp_path / "owned-stage"
    stage.mkdir()
    output = service.generate_staged(context, stage_dir=stage, target_name=target.name,path_guard=require_safe_output_path)
    assert output.path == stage / "application.docx"
    assert output.path.read_bytes() == b"staged Word"
    assert output.summary == {"updated": 6, "unchanged": 0, "needs_review": 0}
    assert target.read_bytes() == b"original Word"
    assert calls[0]["estimated_completion_date"] == "20 Nov 2026"



def test_application_generation_supplies_confirmed_pairs_to_the_staged_word_writer(tmp_path):
    from dataclasses import replace
    from backend.domain.test_requirement import TestRequirementRow

    service, target, _ = application_service(tmp_path)
    prior = service._basic_information.get_latest_confirmed("P1")
    rows = (TestRequirementRow("Thermal test\nElectrical test", "Spec; Annex A"),
            TestRequirementRow("Visual inspection", "Second spec"))
    service._basic_information = SimpleNamespace(
        get_latest_confirmed=lambda _: replace(prior, test_requirement_rows=rows),
    )
    called = []
    existing = service._office.write_word_application_form_fields_with_owned_session

    def writer(path, fields, *, sample_rows, test_requirement_rows):
        called.append(test_requirement_rows)
        return existing(path, fields, sample_rows=sample_rows)

    service._office.write_word_application_form_fields_with_owned_session = writer
    stage = tmp_path / "stage"
    stage.mkdir()
    context = service.prepare_staging("P1", path_guard=require_safe_output_path)
    service.generate_staged(context, stage_dir=stage, target_name=target.name, path_guard=require_safe_output_path)

    assert called == [rows]


def test_application_generation_exposes_optional_word_field_warning(tmp_path):
    warning = "Application Form kept the original value in Project number. The Word field requires a number."
    service, target, _ = application_service(tmp_path, office_warnings=(warning, "Unclassified Office message"))
    context = service.prepare_staging("P1", path_guard=require_safe_output_path)
    stage = tmp_path / "owned-stage"
    stage.mkdir()
    output = service.generate_staged(
        context, stage_dir=stage, target_name=target.name, path_guard=require_safe_output_path,
    )

    assert output.path.read_bytes() == b"staged Word"
    assert target.read_bytes() == b"original Word"
    assert output.warnings == (warning,)



def test_application_form_detects_unconfirmed_pairing_even_when_scalar_projections_match(tmp_path):
    from datetime import date
    from backend.application.project_basic_information_output import ProjectBasicInformationSnapshotReader
    from backend.domain.test_requirement import TestRequirementRow

    service, _, _ = application_service(tmp_path)
    values = {"tests_to_be_performed": "First test", "applicable_specifications": "First spec"}
    confirmed = SimpleNamespace(values=values, updated_at=date(2026, 12, 1),
                                test_requirement_rows=(TestRequirementRow("First test", "First spec"),))
    draft = SimpleNamespace(values=values, updated_at=date(2026, 12, 2),
                            test_requirement_rows=(TestRequirementRow("First test", ""), TestRequirementRow("", "First spec")))
    service._basic_information = ProjectBasicInformationSnapshotReader(
        SimpleNamespace(get_latest_confirmed=lambda _: confirmed, get_latest_draft=lambda _: draft),
    )

    assert any("unconfirmed Basic Information" in warning for warning in service.unconfirmed_input_warnings("P1"))

    del confirmed.test_requirement_rows  # Legacy snapshot.
    draft.test_requirement_rows = (TestRequirementRow("First test", "First spec"), TestRequirementRow("", ""))
    assert service.unconfirmed_input_warnings("P1") == ()
    draft.test_requirement_rows = draft.test_requirement_rows[:1]
    assert service.unconfirmed_input_warnings("P1") == ()


def test_application_form_does_not_warn_about_sample_table_source_changes(tmp_path):
    from backend.application.project_basic_information_output import ProjectBasicInformationSnapshotReader

    service, _, _ = application_service(tmp_path)
    changed_sources = ["sample_information"]
    service._basic_information = ProjectBasicInformationSnapshotReader(
        SimpleNamespace(get_latest_confirmed=lambda _: object(), get_latest_draft=lambda _: None),
        changed_sources=lambda _: changed_sources,
    )

    assert service.unconfirmed_input_warnings("P1") == ()
    changed_sources.append("project_leader")
    assert any("unconfirmed Basic Information" in warning for warning in service.unconfirmed_input_warnings("P1"))


def test_application_stages_an_intact_outdated_system_copy_and_protects_manual_edits(tmp_path):
    from dataclasses import replace
    import pytest
    from backend.application.project_folder_required_forms_service import compute_sha256
    from backend.domain import ProjectOutputKind, ProjectOutputSource, ProjectOutputStatus

    service, target, _ = application_service(tmp_path)
    target.write_bytes(b"old system output")
    prior = SimpleNamespace(
        output_kind=ProjectOutputKind.SECTION2_WRITE_BACK, status=ProjectOutputStatus.STALE,
        source=ProjectOutputSource.SYSTEM_GENERATED, output_path=str(target),
        output_sha256=compute_sha256(target),
    )
    service._outputs = SimpleNamespace(get_status_summary=lambda _: SimpleNamespace(items=(prior,)))
    confirmed = service._basic_information.get_latest_confirmed("P1")
    confirmed = replace(confirmed, version=2, values={
        **confirmed.values, "date_lab_received_samples": "12 Nov 2026",
    })
    service._basic_information = SimpleNamespace(get_latest_confirmed=lambda _: confirmed)
    context = service.prepare_staging("P1", path_guard=require_safe_output_path)
    assert context["fields"]["received_date"] == "12 Nov 2026"
    assert context["source_sha256"] != prior.output_sha256
    target.write_bytes(b"operator edit")
    assert service.prepare_staging("P1", path_guard=require_safe_output_path) == context
    assert target.read_bytes() == b"operator edit"


def test_application_generation_does_not_accept_a_lone_unproven_docx(tmp_path):
    import pytest
    service,target,calls = application_service(tmp_path,selected=False)
    with pytest.raises(ValueError, match="original.*Word|Word.*original"):
        service.prepare_staging("P1",path_guard=require_safe_output_path)
    assert target.read_bytes() == b"original Word"
    assert calls == []


def test_missing_registered_copy_can_be_regenerated_without_an_external_file(tmp_path):
    import pytest
    service, target, _ = application_service(tmp_path)
    target.unlink()
    assert service.prepare_staging("P1", path_guard=require_safe_output_path)["target"] == target
    assert not target.exists()


def test_missing_copy_can_be_generated_from_an_intact_registered_original(tmp_path):
    import pytest
    service, target, _ = application_service(tmp_path)
    original = tmp_path / "original.docx"
    target.rename(original)
    guard = require_safe_output_path
    context = service.prepare_staging("P1", path_guard=guard)
    stage = tmp_path / "stage"
    stage.mkdir()
    service.generate_staged(context, stage_dir=stage, target_name=target.name, path_guard=guard)
    assert (stage / target.name).read_bytes() == b"staged Word"
    assert not target.exists()
    assert original.read_bytes() == b"original Word"
    target.write_bytes(b"manual changes")
    assert service.prepare_staging("P1", path_guard=guard) == context
    target.unlink()
    original.write_bytes(b"wrong Word")
    assert service.prepare_staging("P1", path_guard=guard) == context


def test_missing_copy_does_not_recover_a_conflicting_archived_selection(tmp_path):
    import pytest
    service, target, _ = application_service(tmp_path)
    target.rename(tmp_path / "original.docx")
    service._request_material_collections = SimpleNamespace(
        latest_by_project=lambda _: SimpleNamespace(collection_id="C"),
        list_items=lambda _: [SimpleNamespace(target_area="submitted_material", target_path=target,
            source_asset_type="application_form", source_role="selected_application_form",
            source_asset_id="other", review_required=False, sha256=None)])
    with pytest.raises(ValueError):
        service.prepare_staging("P1", path_guard=require_safe_output_path)
    assert not target.exists()


def test_application_reports_confirmed_input_gaps_by_field(tmp_path):
    import pytest
    service, target, calls = application_service(tmp_path)
    basic = service._basic_information.get_latest_confirmed("P1")
    basic.values["condition_of_samples_when_received"] = ""
    basic.values["project_leader"] = ""
    basic.values["estimated_completion_date"] = "unconfirmed legacy date"
    service._project_schedule = None

    context = service.prepare_staging("P1", path_guard=require_safe_output_path)
    stage = tmp_path / "stage"
    stage.mkdir()
    output = service.generate_staged(context, stage_dir=stage, target_name=target.name, path_guard=require_safe_output_path)
    issues = {issue["field"]: issue for issue in output.issues}
    assert output.summary == {"updated": 3, "unchanged": 0, "needs_review": 3}
    assert set(calls[0]) == {"ltr_number", "lab", "received_date"}
    assert set(issues) == {
        "Estimated Completion Date", "Condition of Samples when Received", "Lab Personnel Assigned",
    }
    assert "Project Leader" in issues["Lab Personnel Assigned"]["next_step"]
    assert "Matrix Editor" in issues["Estimated Completion Date"]["next_step"]
    assert "Basic Information" in issues["Condition of Samples when Received"]["next_step"]
    assert all(not issue.get("expected_value") for issue in issues.values())
    assert target.read_bytes() == b"original Word"


def test_unverified_unreported_word_result_never_publishes(tmp_path):
    import pytest
    service, target, _ = application_service(tmp_path)
    context = service.prepare_staging("P1", path_guard=require_safe_output_path)
    service._office = SimpleNamespace(write_word_application_form_fields_with_owned_session=lambda p, fields, *, sample_rows:
        SimpleNamespace(changed_fields=(), unchanged_fields=tuple(
            SimpleNamespace(field_key=k, new_value=v) for k, v in fields.items() if k != "received_date"
        ), warnings=()))
    stage = tmp_path / "stage"
    stage.mkdir()
    with pytest.raises(ValueError, match="Date Lab Received Samples") as exc:
        service.generate_staged(context, stage_dir=stage, target_name=target.name, path_guard=require_safe_output_path)
    issue, = exc.value.issues
    assert issue["field"] == "Date Lab Received Samples"
    assert issue["expected_value"] == "10 Nov 2026"
    assert "verify" in issue["reason"]
    assert "Word" in issue["next_step"]
    assert not any(stage.iterdir())
    assert target.read_bytes() == b"original Word"


def test_unreadable_saved_document_reports_unverified_fields_before_publication(tmp_path):
    import pytest
    from backend.application.project_application_form_write_back_service import ProjectApplicationFormFieldsError

    service, target, _ = application_service(tmp_path)
    context = service.prepare_staging("P1", path_guard=require_safe_output_path)
    stage = tmp_path / "stage"
    stage.mkdir()

    def cannot_read(path, fields):
        raise OSError("private temporary path")

    service._office.verify_saved_lab_fields = cannot_read
    with pytest.raises(ProjectApplicationFormFieldsError) as caught:
        service.generate_staged(context, stage_dir=stage, target_name=target.name, path_guard=require_safe_output_path)
    assert {issue["field"] for issue in caught.value.issues} == {
        "Lab Performing the Tests", "Lab Personnel Assigned", "Date Lab Received Samples",
        "Estimated Completion Date", "Condition of Samples when Received",
    }
    assert not list(stage.iterdir())
    assert target.read_bytes() == b"original Word"


def test_proven_application_target_uses_registered_ltr_without_confirmed_basic_information(tmp_path):
    service, target, _ = application_service(tmp_path, basic_available=False)
    context = service.prepare_staging("P1", path_guard=require_safe_output_path)
    assert context["target"] == target
    assert context["fields"] == {"ltr_number": "DL-001", "estimated_completion_date": "20 Nov 2026"}
    assert len(context["issues"]) == 4


def test_application_replays_a_failed_field_from_original_and_keeps_later_values(tmp_path):
    from backend.infrastructure.office.models import WordApplicationFormIssue, WordApplicationFormReplayRequired

    service, target, _ = application_service(tmp_path)
    context = service.prepare_staging("P1", path_guard=require_safe_output_path)
    stage = tmp_path / "stage"
    stage.mkdir()
    context["fields"]["product_description"] = "Connector"
    issue = WordApplicationFormIssue("product_description", "Word did not retain the requested value.")
    attempts = []
    from backend.shared.office_trace import trace_scope
    events = []

    def write(path, fields, *, sample_rows, skip_issues=()):
        assert path.read_bytes() == b"original Word"
        attempts.append(skip_issues)
        if not skip_issues:
            path.write_bytes(b"unsafe partial attempt")
            raise WordApplicationFormReplayRequired(issue)
        path.write_bytes(b"staged Word")
        return SimpleNamespace(
            changed_fields=tuple(SimpleNamespace(field_key=key, new_value=value)
                                 for key, value in fields.items() if key != "product_description"),
            unchanged_fields=(), issues=skip_issues, updated_row_numbers=(1, 3), unchanged_row_numbers=(2,),
        )

    service._office.write_word_application_form_fields_with_owned_session = write
    with trace_scope(observer=events.append, operation_id="op-replay"):
        output = service.generate_staged(context, stage_dir=stage, target_name=target.name, path_guard=require_safe_output_path)
    copies = [entry for entry in events if entry["phase"] == "working_copy" and entry.get("status") == "passed"]
    assert len({entry["attempt_id"] for entry in copies}) == 2
    assert all(entry["operation_id"] == "op-replay" for entry in events)
    assert [entry["skipped"] for entry in copies] == [[], ["product_description"]]
    assert all("Connector" not in str(entry) for entry in events)
    assert any(entry["phase"] == "stage_copy" and entry.get("status") == "passed" for entry in events)
    assert attempts == [(), (issue,)]
    assert output.path.read_bytes() == b"staged Word"
    assert target.read_bytes() == b"original Word"
    assert output.summary == {"updated": 8, "unchanged": 1, "needs_review": 1}
    assert output.issues[0]["field"] == "Product description"
    assert output.issues[0]["section"] == "Request fields"


def test_word_reports_field_reason_without_echoing_unsafe_read_back(tmp_path):
    import pytest
    service, target, _ = application_service(tmp_path)
    context = service.prepare_staging("P1", path_guard=require_safe_output_path)

    def reject_value(path, fields, *, sample_rows):
        raise ValueError(
            "Application Form field read-back mismatch for project_leader: "
            "expected 'Leader', got 'private Word content mentioning lab'"
        )

    service._office = SimpleNamespace(write_word_application_form_fields_with_owned_session=reject_value)
    stage = tmp_path / "stage"
    stage.mkdir()
    with pytest.raises(ValueError) as exc:
        service.generate_staged(context, stage_dir=stage, target_name=target.name, path_guard=require_safe_output_path)

    issue, = exc.value.issues
    assert issue["field"] == "Lab Personnel Assigned"
    assert issue["expected_value"] == "Leader"
    assert "retain" in issue["reason"]
    assert "private Word content" not in repr(issue)
    assert "private Word content" not in str(exc.value)
    assert not list(stage.iterdir())


def test_stage_copy_must_match_verified_working_bytes(tmp_path, monkeypatch):
    import pytest
    import shutil

    service, target, _ = application_service(tmp_path)
    stage = tmp_path / "stage"
    stage.mkdir()
    context = service.prepare_staging("P1", path_guard=require_safe_output_path)
    original = shutil.copyfileobj

    def corrupted_copy(source, output, *args, **kwargs):
        original(source, output, *args, **kwargs)
        if Path(output.name).parent == stage:
            output.write(b"unexpected")

    monkeypatch.setattr(shutil, "copyfileobj", corrupted_copy)
    with pytest.raises(ValueError, match="staged Application Form"):
        service.generate_staged(context, stage_dir=stage, target_name=target.name, path_guard=require_safe_output_path)
    assert target.read_bytes() == b"original Word"
