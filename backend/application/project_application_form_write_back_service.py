"""Write structured application data into the copied Project Folder Word form."""

from __future__ import annotations

from backend.application.project_folder_generation_outcome import ProjectFolderOutputUnavailable

from contextlib import contextmanager
from hashlib import sha256
from uuid import uuid4
import shutil
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from typing import Protocol

from backend.application.project_basic_information_output import (
    ConfirmedBasicInformationReader,
    ConfirmedBasicInformationSnapshot,
)
from backend.application.project_basic_information_output_identity import (
    application_form_identity,
    APPLICATION_FORM_CONFIRMED_INPUTS,
)
from backend.application.project_schedule_output import ConfirmedProjectScheduleReader
from backend.application.project_application_form_target_selection import (
    RequestMaterialCollectionStore,
)
from backend.application.project_application_form_review import (
    FIELD_KEYS, comparison, matches, parsed_values, selected_fields,
)
from backend.application.project_application_form_working_source import (
    RequestSelectionRequired, RequestSourceMissing, resolve_working_request,
)
from backend.application.project_request_material_collection_helpers import safe_material_filename
from backend.application.project_application_form_write_back_support import (
    ApplicationFormWriteBackTiming,
    NullReusableApplicationFormArtifactStore,
    ReusableApplicationFormArtifactStore,
    append_timing,
    is_current_target_reusable,
    office_timings,
    sha256_file,
    source_context_signature,
)
from backend.application.official_project_workspace_service import OfficialWorkspaceRecord
from backend.application.project_output_record_service import RegisterProjectOutputCommand
from backend.application.project_folder_required_forms_service import RequiredFormsFileGateway
from backend.application.project_file_generation_types import (
    ApplicationFieldIssue, ApplicationResultDetails, ApplicationResultEntry, LabFieldComparison, StagedApplicationForm,
)
from backend.domain import (
    ApplicationForm,
    FileAsset,
    FileAssetType,
    Project,
    ProjectOutputKind,
    ProjectOutputSource,
    ProjectOutputStatus,
)
from backend.domain.application_original import ApplicationOriginal
from backend.domain.test_requirement import TestRequirementRow
from backend.infrastructure.files.recoverable_output_publisher import file_identity, require_safe_output_path
from backend.infrastructure.files.generation_journal import fingerprint
from backend.infrastructure.office import OfficeFacade, WordSection2FieldChange
from backend.infrastructure.office.application_original import parse_original
from backend.infrastructure.office.application_form_review_tables import row_identity
from backend.infrastructure.office.application_form_word_mapping import (
    APPLICATION_FORM_FIELD_LABELS,
    OPTIONAL_WORD_FIELD_WARNING_PREFIX,
)
from backend.infrastructure.office.models import SavedLabVerification, WordApplicationFormIssue, WordApplicationFormReplayRequired
from backend.infrastructure.office.office_lifecycle import OfficeAutomationUnavailable
from backend.infrastructure.office.office_protected_document_gateway import OfficeProtectedDocumentError
from backend.infrastructure.office.word_working_directory import new_word_directory, word_directory_policy

from backend.shared.office_trace import environment, event, phase, policy, snapshot, trace_scope
from backend.shared.operation_diagnostics import context_payload

_APPLICATION_FORM_REQUIRED_LABELS = {
    "ltr_number": "Lab Test Request Number",
    "lab": "Lab Performing the Tests",
    "project_leader": "Lab Personnel Assigned",
    "received_date": "Date Lab Received Samples",
    "estimated_completion_date": "Estimated Completion Date",
    "sample_condition": "Condition of Samples when Received",
}

_APPLICATION_FORM_BASIC_LABELS = {
    "lab": "Lab Performing",
    "project_leader": "Project Leader",
    "received_date": "Lab Received Samples",
    "sample_condition": "Condition of Samples",
}
_WORD_FIELD_NEXT_STEP = "Open the original E-3718 in Word and fill this field in an editable copy."


class ProjectApplicationFormWriteBackError(ValueError):
    """Raised when Project Folder application write-back cannot proceed."""


class ProjectApplicationFormWriteBackNotFoundError(ProjectApplicationFormWriteBackError):
    """Raised when required project, workspace, form, or file data is missing."""


class ProjectApplicationFormFieldsError(ProjectApplicationFormWriteBackError):
    """Report failed fields without returning the values for the rest of the form."""

    def __init__(self, message: str, issues: list[ApplicationFieldIssue], *, details: ApplicationResultDetails | None = None) -> None:
        self.issues = tuple(issues)
        self.details = details
        super().__init__(f"{message}: " + ", ".join(issue["field"] for issue in issues) + ".")


class ApplicationFormFileGateway(RequiredFormsFileGateway, Protocol):
    def archive_application_form(self, target, workspace, *, prior, identity) -> Path: ...
    def quarantine_application_form(self, target, workspace, *, identity, digest) -> None: ...
    def install_application_form(self, source, target, *, prior, identity, verified_sha256,
                                 before_replace=None) -> list[int]: ...


class ProjectStore(Protocol):
    """Project lookup port."""

    def get(self, project_id: str) -> Project | None:
        """Return a project by id."""


class WorkspaceStore(Protocol):
    """Official workspace lookup port."""

    def get_by_project(self, project_id: str) -> OfficialWorkspaceRecord | None:
        """Return the completed Official workspace for a project."""


class ApplicationFormStore(Protocol):
    """Application Form lookup port."""

    def current_original(self, project_id: str) -> ApplicationOriginal | None: ...

    def list_by_project(self, project_id: str) -> list[ApplicationForm]:
        """Return Application Forms for a project."""


class FileAssetStore(Protocol):
    """Project file asset lookup port."""

    def list_by_project(self, project_id: str) -> list[FileAsset]:
        """Return FileAsset rows for a project."""


class ApplicationFormWordWriter(Protocol):
    """Office write boundary for Application Form fields."""

    def verify_saved_lab_fields(self, path: Path, expected: dict[str, str]) -> SavedLabVerification:
        """Independently read confirmed laboratory fields from the saved file."""

    def write_word_application_form_fields(
        self,
        source_path: Path,
        fields: dict[str, str],
    ) -> object:
        """Write known application fields into a Word document."""

    def write_word_application_form_fields_with_owned_session(
        self,
        source_path: Path,
        fields: dict[str, str],
        *,
        sample_rows: tuple[dict[str, str], ...] | None = None,
        skip_issues: tuple[WordApplicationFormIssue, ...] = (),
        test_requirement_rows: tuple[TestRequirementRow, ...] | None = None,
    ) -> object:
        """Write known application fields inside an Office-owned Word session."""


class OutputRecordService(Protocol):
    """Project output registration dependency."""

    def get_status_summary(self, project_id: str) -> object:
        """Return current output status summary."""

    def register_output(self, command: RegisterProjectOutputCommand) -> object:
        """Register one generated/updated output record."""


@dataclass(frozen=True, slots=True)
class ProjectApplicationFormWriteBackResult:
    """Application Form write-back result."""

    project_id: str
    target_path: Path
    status: str
    changed_fields: tuple[WordSection2FieldChange, ...]
    unchanged_fields: tuple[WordSection2FieldChange, ...]
    warnings: tuple[str, ...]
    output_record_id: str | None
    timings: tuple[ApplicationFormWriteBackTiming, ...] = tuple()
    office_timings: tuple[ApplicationFormWriteBackTiming, ...] = tuple()
    backup_path: Path | None = None
    application_issues: tuple[ApplicationFieldIssue, ...] = ()
    updated_row_numbers: tuple[int, ...] = ()
    unchanged_row_numbers: tuple[int, ...] = ()

    @property
    def application_backfill(self):
        return {"updated": len(self.changed_fields) + len(self.updated_row_numbers),
                "unchanged": len(self.unchanged_fields) + len(self.unchanged_row_numbers),
                "needs_review": len(self.application_issues)}


@dataclass(frozen=True, slots=True)
class Section2Approval:
    """The legacy explicit draft request may only confirm the current project output."""
    draft_id: str
    target: Path
    fields: dict[str, str]

    def verify(self, target, fields, summary):
        if target != self.target or not target.is_file():
            raise ProjectApplicationFormWriteBackError("Choose the linked Application Form output in Submitted Material.")
        if getattr(summary, "active_draft_id", None) != self.draft_id:
            raise ProjectApplicationFormWriteBackError("Review the current test plan before generating an Application Form.")
        for key, value in self.fields.items():
            if not value:
                continue
            expected = fields.get(key, "")
            if key in {"received_date", "estimated_completion_date"}:
                day = date.fromisoformat(value)
                expected_date = f"{day.day:02d} {day.strftime('%b')} {day.year}"
                if expected == expected_date:
                    continue
            if value != expected:
                raise ProjectApplicationFormWriteBackError(
                    f"Review {key} against the confirmed Basic Information and Matrix schedule."
                )


@contextmanager
def _working_directory():
    try:
        directory = new_word_directory("connlab-word-")
    except (ValueError, OSError) as exc:
        raise ValueError("Word working directory unavailable. Check local Temp access and export diagnostics.") from exc
    failed = False
    try:
        with trace_scope(working_dir_policy=word_directory_policy()):
            yield directory.name
    except BaseException:
        failed = True
        raise
    finally:
        try:
            with phase("cleanup", resource="working_directory", working_dir_policy=word_directory_policy()):
                directory.cleanup()
        except Exception:
            if not failed:
                raise


class ProjectApplicationFormWriteBackService:
    """Write application/project metadata into the copied request Word form."""

    def __init__(
        self,
        *,
        project_store: ProjectStore,
        workspace_store: WorkspaceStore,
        application_form_store: ApplicationFormStore,
        file_asset_store: FileAssetStore,
        request_material_collection_store: RequestMaterialCollectionStore | None = None,
        basic_information_reader: ConfirmedBasicInformationReader,
        project_schedule_reader: ConfirmedProjectScheduleReader | None = None,
        output_record_service: OutputRecordService,
        file_gateway: ApplicationFormFileGateway,
        office: ApplicationFormWordWriter | None = None,
        reusable_artifact_store: ReusableApplicationFormArtifactStore | None = None,
        verify_workspace=None,
        template_path=None,
        manual_intake_reader=None,
        samples_reader=None,
        commit_output=None,
    ) -> None:
        self._projects = project_store
        self._workspaces = workspace_store
        self._verify_workspace = verify_workspace
        self._forms = application_form_store
        self._assets = file_asset_store
        self._request_material_collections = request_material_collection_store
        self._basic_information = basic_information_reader
        self._project_schedule = project_schedule_reader
        self._outputs = output_record_service
        self._files = file_gateway
        self._office = office or OfficeFacade()
        self._template_path = template_path
        self._manual_intake = manual_intake_reader
        self._samples = samples_reader
        self._commit_output = commit_output
        self._reusable_artifacts = (
            reusable_artifact_store or NullReusableApplicationFormArtifactStore()
        )

    def write_back(self, project_id: str, recovery=None, *, approval: Section2Approval | None = None,
                   review_approval: dict | None = None) -> ProjectApplicationFormWriteBackResult:
        reviewed_id = (review_approval or {}).get("review_operation_id")
        identifier = policy("operation_id") or reviewed_id or context_payload().get("operation_id") or uuid4().hex
        with trace_scope(channel="application_form", operation_id=identifier, preview_id=reviewed_id, attempt_id=uuid4().hex):
            event("write_back", **environment())
            with phase("write_back"):
                if self._template_path is not None:
                    if recovery is not None and not review_approval:
                        review_approval = self._review_folder_request(project_id)
                    if not review_approval:
                        raise ProjectApplicationFormWriteBackError(
                            "Review the Application Form differences before confirming write-back."
                        )
                    try:
                        return self._write_selected(project_id, review_approval, approval, recovery=recovery)
                    except (ValueError, LookupError, OSError, OfficeAutomationUnavailable, OfficeProtectedDocumentError) as exc:
                        if recovery is not None:
                            raise ProjectFolderOutputUnavailable("application_form", "Application Form", str(exc)) from exc
                        if isinstance(exc, (OfficeAutomationUnavailable, OfficeProtectedDocumentError)):
                            raise ProjectApplicationFormWriteBackError(str(exc)) from exc
                        raise
                return self._write_back(project_id, recovery=recovery, approval=approval)

    def preview(self, project_id: str) -> dict:
        """Check the same source, authority and target safety without writing files."""
        if self._template_path is not None:
            review = self.review_working_request(project_id)
            current = _working_request_matches(review)
            return {"key": "application_form", "label": "Application Form",
                    "status": "current" if current else "waiting",
                    "action": "skip" if current else "review",
                    "message": "Current." if current else "Review Application Form differences in Generate project files."}
        return self._write_back(project_id, preview_only=True)

    def review_working_request(self, project_id, *, candidate=None, rebuild=False):
        """Present a read-only proposal. A fresh proposal is required after either input changes."""
        identifier = policy("operation_id") or context_payload().get("operation_id") or uuid4().hex
        with trace_scope(channel="application_form", operation_id=identifier):
            try:
                context = self.prepare_staging(project_id, path_guard=require_safe_output_path,
                                               candidate=candidate, rebuild=rebuild)
                return {**self.review_staging(context), "operation_id": identifier}
            except RequestSelectionRequired as exc:
                return {"candidates": exc.candidates, "message": str(exc), "operation_id": identifier}
            except RequestSourceMissing as exc:
                return {"can_rebuild": True, "message": str(exc), "operation_id": identifier}
            except (OfficeAutomationUnavailable, OfficeProtectedDocumentError) as exc:
                raise ProjectApplicationFormWriteBackError(str(exc)) from exc

    @property
    def requires_working_request_review(self):
        return self._template_path is not None

    def review_staging(self, context):
        source = context["working_request"]
        with phase("review", source_mode=source.kind):
            data = source.read(require_safe_output_path)
            parsed = parse_original(data, source.digest)
            with _working_directory() as directory:
                path = Path(directory) / "review.docx"
                path.write_bytes(data)
                readable = self._office.read_application_form_values(path, FIELD_KEYS)
                table_values = self._office.read_application_form_table_values(path)
            review = comparison(context, readable, parsed, context.get("samples", ()), table_values)
            event("identified_differences", source_mode=source.kind,
                  count=sum(row["state"] == "different" for row in review["rows"]))
            return review

    def _assert_review_current(self, context, approval):
        fresh = self.prepare_staging(
            context["project_id"], path_guard=require_safe_output_path,
            candidate=approval.get("candidate"), rebuild=approval.get("rebuild", False),
        )
        fresh_review = self.review_staging(fresh)
        if fresh_review["token"] != approval["token"]:
            raise ProjectApplicationFormWriteBackError(
                "The Application Form or confirmed project values changed. Review the differences again."
            )
        if fresh["working_request"].kind == "current":
            self._files.require_working_form_writable(fresh["target"])

    def _review_folder_request(self, project_id):
        message = "Review Application Form differences in Generate project files before updating."
        try:
            review = self.review_working_request(project_id)
            if _working_request_matches(review):
                return {"token": review["token"], "fields": [], "create": False}
            if review.get("source") != "template" or not self._manual_intake or not self._manual_intake(project_id):
                raise ValueError(review.get("message", message))
            approved = {
                "token": review["token"], "fields": [row["key"] for row in review["rows"] if row["recommended"]],
                "create": True,
            }
            selected_fields(review, approved)
            return approved
        except (ValueError, OSError, LookupError) as exc:
            raise ProjectFolderOutputUnavailable("application_form", "Application Form", str(exc)) from exc

    def _write_selected(self, project_id, review_approval, section2_approval, *, recovery=None):
        context = self.prepare_staging(project_id, path_guard=require_safe_output_path,
            candidate=review_approval.get("candidate"), rebuild=review_approval.get("rebuild", False))
        target = context["target"]
        workspace = self._workspaces.get_by_project(project_id)
        summary = self._outputs.get_status_summary(project_id)
        if section2_approval is not None:
            section2_approval.verify(target, context["fields"], summary)
        review = self.review_staging(context)
        fields, unmet = selected_fields(review, review_approval)
        unmet_issues = tuple(_word_field_issue(row["key"], row["connlab"] or "",
                             "The confirmed value still requires review.") for row in unmet)
        if not fields and not review["can_create"]:
            return ProjectApplicationFormWriteBackResult(
                project_id=project_id, target_path=target, status="needs_review" if unmet else "current",
                changed_fields=(), unchanged_fields=(),
                warnings=tuple(f"{row['label']} still requires review." for row in unmet), output_record_id=None,
                application_issues=unmet_issues,
            )
        source = context["working_request"]
        prior, identity = (source.digest, list(source.identity)) if source.kind == "current" else (None, None)
        note = " ".join(f"{row['label']} still requires review." for row in unmet) or None
        registered_context = context["context_signature"] + ("|needs-review" if note else "|selected-fields:v1")
        record = None

        def register_saved(digest):
            nonlocal record
            record = self._register_output(
                project_id=project_id, target=target, summary=summary, context_signature=registered_context,
                target_sha256=digest, review_note=note,
            )
            if self._commit_output is not None:
                self._commit_output()

        with _working_directory() as folder:
            staged = Path(folder) / "form.docx"
            result, verify = self._write_reviewed_candidate(context, fields, staged)
            _, backup = self._publish_staged(
                project_id, staged, target, summary, registered_context, recovery,
                workspace=workspace.local_workspace_path, prior=prior, identity=identity, expected_lab={},
                review_note=note, verify_saved=verify,
                verify_inputs=lambda: self._assert_review_current(context, review_approval),
                register_saved=register_saved if recovery is None else None,
            )
        return ProjectApplicationFormWriteBackResult(
            project_id=project_id, target_path=target, status="needs_review" if note else
                "updated" if prior else "created", backup_path=backup,
            changed_fields=result.changed_fields, unchanged_fields=result.unchanged_fields,
            warnings=(note,) if note else (), output_record_id=str(getattr(record, "output_record_id", "")) or None,
            application_issues=unmet_issues,
            office_timings=office_timings(result),
        )

    def _write_reviewed_candidate(self, context, fields, working):
        source = context["working_request"]
        if source.kind == "current":
            self._files.require_working_form_writable(source.path)
        before = source.read(require_safe_output_path)
        working.write_bytes(before)
        original_assets = self._office.application_form_embedded_assets(working)
        requirements = context.get("test_requirement_rows") if source.kind == "template" else None
        samples = ()
        if source.kind == "template":
            samples = tuple(_sample_fields(value) for value in context.get("samples", ()))
        if requirements:
            fields = {key: value for key, value in fields.items() if key not in {"test_item", "applicable_specifications"}}
        table_fields = {key: value for key, value in fields.items() if key not in FIELD_KEYS}
        scalar = {key: value for key, value in fields.items() if key in FIELD_KEYS}
        if not fields and source.kind == "recovery":
            working.write_bytes(before)
            result = SimpleNamespace(changed_fields=(), unchanged_fields=(), warnings=(), issues=())
        else:
            result, _ = self._write_staged_word(before, working, source.digest, scalar, requirements,
                                                 sample_rows=samples, table_fields=table_fields)
            if getattr(result, "issues", ()):
                raise ProjectApplicationFormFieldsError(
                    "Word could not safely write all selected fields",
                    [_application_backfill_issue(issue) for issue in result.issues],
                )
        before = parse_original(before, source.digest)

        def verify(path):
            parsed, _, verified_tables = self._read_and_verify_selected(path, fields)
            if self._office.application_form_embedded_assets(path) != original_assets:
                raise ProjectApplicationFormWriteBackError(
                    "An embedded image or object changed in Word. The working Application Form was kept."
                )
            if source.kind == "template":
                if requirements and [(row.test_to_be_performed, row.applicable_specification)
                    for row in parsed.requested_testing_rows] != [
                    (row.tests_to_be_performed.strip(), row.applicable_specifications.strip())
                    for row in requirements if row.has_content
                ]:
                    raise ProjectApplicationFormWriteBackError("Could not verify all confirmed test requirements in the created request.")
                if samples and not _samples_match(parsed.samples, samples):
                    raise ProjectApplicationFormWriteBackError("Could not verify all registered samples in the created request.")
            else:
                original_values = parsed_values(before)
                saved_values = parsed_values(parsed)
                changes = sorted(key for key, value in original_values.items()
                                 if key not in fields and not matches(key, value, saved_values[key]))
                changes.extend(key for key in ("form_no", "form_rev", "reference_doc", "transfer_time_hint")
                               if getattr(before, key, None) != getattr(parsed, key, None))
                tables_preserved = _selected_tables_preserved(before, parsed, verified_tables)
                if changes or not tables_preserved:
                    event("preservation_verify", status="failed", changed=changes,
                          matches=tables_preserved)
                    raise ProjectApplicationFormWriteBackError(
                        "Unselected content changed in Word. The working Application Form was kept."
                    )

        return result, verify

    def _read_and_verify_selected(self, path, fields):
        saved = path.read_bytes()
        parsed = parse_original(saved, sha256(saved).hexdigest())
        expected = {key: value for key, value in fields.items() if key in FIELD_KEYS and key != "ltr_number"}
        values = self._office.verify_saved_lab_fields(path, expected) if expected else SavedLabVerification({})
        issues = [_word_field_issue(key, value, "The saved Word field could not be verified.")
                  for key, value in expected.items() if not matches(key, values.values.get(key), value)]
        failed = {issue.field_key for issue in values.issues}
        issues.extend(_word_field_issue(key, expected[key], "The saved Word field could not be verified.")
                      for key in failed if key in expected and matches(key, values.values.get(key), expected[key]))
        if "ltr_number" in fields and not matches("ltr_number", parsed.lab_test_request_number, fields["ltr_number"]):
            issues.append(_word_field_issue("ltr_number", fields["ltr_number"], "The saved LTR does not match the project."))
        table_fields = {key: value for key, value in fields.items() if key not in FIELD_KEYS}
        verified_tables = {}
        if table_fields:
            tabular = self._office.read_application_form_table_values(path, reopen=True)
            for key, expected_value in table_fields.items():
                actual = tabular.get(key)
                if not actual or not matches(key, actual["value"], expected_value):
                    issues.append(_word_field_issue(key, expected_value, "The selected table cell could not be verified."))
                    continue
                verified_tables[key] = actual
        if issues:
            raise ProjectApplicationFormFieldsError("Could not verify all selected changes in the saved Application Form.", issues)
        return parsed, values.values, verified_tables

    def verify_published_selected_fields(self, path, fields):
        """Reopen the published package using only previously approved values."""
        try:
            _, values, _ = self._read_and_verify_selected(path, fields)
        except ProjectApplicationFormFieldsError:
            raise
        except (OSError, ValueError, OfficeAutomationUnavailable, OfficeProtectedDocumentError) as exc:
            raise ProjectApplicationFormFieldsError("The published Application Form could not be reopened.", []) from exc
        expected = {key: value for key, value in fields.items() if key in _APPLICATION_FORM_REQUIRED_LABELS and key != "ltr_number"}
        return _lab_comparisons(expected, values)

    def _original(self, project_id: str) -> ApplicationOriginal:
        original = self._forms.current_original(project_id)
        if not original:
            raise ProjectApplicationFormWriteBackError(
                "No original Word request retained. Choose Import Application Form to review a DOCX copy."
            )
        if (original.project_id != project_id or not original.data
                or sha256(original.data).hexdigest() != original.sha256):
            raise ProjectApplicationFormWriteBackError(
                "The retained request could not be verified. Restore or re-import the Application Form."
            )
        return original

    def staging_target(self, project_id: str, *, path_guard) -> dict:
        """Resolve a designated output by project identity, never by matching a file's contents."""
        workspace = self._workspaces.get_by_project(project_id)
        if workspace is None or getattr(workspace, "project_id", project_id) != project_id:
            raise ProjectApplicationFormWriteBackNotFoundError("Existing linked directory is required.")
        if self._verify_workspace:
            try:
                self._verify_workspace(workspace)
            except ValueError as exc:
                raise ProjectApplicationFormWriteBackError(str(exc)) from exc
        original = self._original(project_id)
        name = original.output_name
        submitted = workspace.official_folder_path / "Submitted Material"
        target = submitted / name
        path_guard(submitted)
        path_guard(target)
        if (target.parent != submitted or target.name != name or name != safe_material_filename(name, original.form_id)
                or target.suffix.lower() != ".docx" or name.startswith("~$")
                or name.casefold() == f"{workspace.dl_number} Test Record.docx".casefold()):
            raise ProjectApplicationFormWriteBackError("The designated Application Form output is unsafe.")
        if target.exists() and not target.is_file():
            raise ProjectApplicationFormWriteBackError("The Application Form target must be a regular file.")
        for asset in self._assets.list_by_project(project_id):
            if asset.path == target:
                raise ProjectApplicationFormWriteBackError(
                    "The output would replace a registered source. Import a separate Application Form copy."
                )
        collected = False
        store = self._request_material_collections
        collection = store.latest_by_project(project_id) if store else None
        if collection is not None:
            for item in store.list_items(collection.collection_id):
                if item.target_area != "submitted_material":
                    continue
                is_request = (item.source_asset_type == FileAssetType.APPLICATION_FORM.value
                              or item.source_role == "selected_application_form")
                if is_request and (Path(item.target_path).name.casefold() != name.casefold()
                                   or getattr(item, "review_required", False)
                                   or item.source_asset_id != (original.source_asset_id or original.form_id)):
                    raise ProjectApplicationFormWriteBackError(
                        "The collected request belongs to another selection. Review the Application Form."
                    )
                if (is_request and Path(item.target_path) == target
                        and getattr(item, "project_id", project_id) == project_id
                        and getattr(item, "status", "") == "copied"):
                    collected = True
                if not is_request and Path(item.target_path).name.casefold() == name.casefold():
                    raise ProjectApplicationFormWriteBackError("Another submitted material owns the requested name.")
        return {"target": target, "project_id": project_id, "form_id": original.form_id, "collected": collected,
                "revision": original.revision, "source_sha256": original.sha256}

    def _selected_form(self, selected):
        return _single_form([form for form in self._forms.list_by_project(selected["project_id"])
                             if form.form_id == selected["form_id"]
                             and getattr(form, "project_id", selected["project_id"]) == selected["project_id"]])

    def _source_bytes(self, selected):
        original = self._original(selected["project_id"])
        if (original.revision != selected["revision"] or original.form_id != selected["form_id"]
                or original.sha256 != selected["source_sha256"] or original.output_name != selected["target"].name):
            raise ProjectApplicationFormWriteBackError("Application Form import changed. Review the source again.")
        return original.data

    def unconfirmed_input_warnings(self, project_id: str) -> tuple[str, ...]:
        """Explain which saved changes the confirmed output will leave out."""
        warnings = []
        has_basic_draft = getattr(self._basic_information, "has_unconfirmed_changes", None)
        if has_basic_draft and has_basic_draft(project_id, APPLICATION_FORM_CONFIRMED_INPUTS):
            warnings.append(
                "Application Form has unconfirmed Basic Information changes. "
                "Generation uses the last confirmed values. Confirm your changes and choose Refresh files to use them."
            )
        has_draft_estimate = getattr(self._project_schedule, "has_unconfirmed_estimated_completion", None)
        if has_draft_estimate and has_draft_estimate(project_id):
            warnings.append(
                "The Matrix estimated completion date has an unconfirmed change. "
                "Generation uses the last confirmed Matrix date. Confirm the Matrix and choose Refresh files to use the new date."
            )
        return tuple(warnings)

    def prepare_staging(self, project_id: str, *, path_guard, direct=False, candidate=None, rebuild=False) -> dict:
        """Resolve the request and confirmed fields without publication."""
        project = self._projects.get(project_id)
        if project is None:
            raise ProjectApplicationFormWriteBackNotFoundError("Existing project is required.")
        workspace = self._workspaces.get_by_project(project_id)
        if self._template_path is not None:
            if workspace is None or workspace.project_id != project_id:
                raise ProjectApplicationFormWriteBackNotFoundError("Existing linked directory is required.")
            if self._verify_workspace:
                self._verify_workspace(workspace)
            form = _single_form(self._forms.list_by_project(project_id))
            submitted = workspace.official_folder_path / "Submitted Material"
            with phase("resolve_request"):
                source, target, _ = resolve_working_request(
                    submitted=submitted, workspace=workspace, project=project, form=form, path_guard=path_guard,
                    assets=self._assets.list_by_project(project_id), collection_store=self._request_material_collections,
                    template_path=self._template_path, manual=bool(self._manual_intake and self._manual_intake(project_id)),
                    candidate=candidate, rebuild=rebuild,
                )
            path_guard(target)
            if source.kind != "current" and (target.exists() or target.is_symlink()):
                raise ProjectApplicationFormWriteBackError("The proposed Application Form name is already in use.")
            selected = {"target": target, "project_id": project_id, "form_id": form.form_id,
                        "source_sha256": source.digest, "working_request": source}
        else:
            selected = self.staging_target(project_id, path_guard=path_guard)
            form = self._selected_form(selected)
        authority = self._staging_authority(project_id, form, workspace, selected["source_sha256"], direct=direct)
        return {**selected, **authority}

    def publication_business_token(self, project_id, reviewed_sha):
        """Check the business inputs without rediscovering a work file moved into History."""
        workspace = self._workspaces.get_by_project(project_id)
        if workspace is None or workspace.project_id != project_id:
            raise ProjectApplicationFormWriteBackNotFoundError("Existing linked directory is required.")
        if self._verify_workspace:
            self._verify_workspace(workspace)
        form = _single_form(self._forms.list_by_project(project_id))
        return fingerprint(self._staging_authority(project_id, form, workspace, reviewed_sha))

    def _staging_authority(self, project_id, form, workspace, source_sha, *, direct=False):
        basic = self._basic_information.get_latest_confirmed(project_id)
        schedule = self._application_schedule(project_id)
        if direct and not basic:
            raise ProjectApplicationFormWriteBackError("Confirm Basic Information before writing the Application Form.")
        if direct and not schedule:
            raise ProjectApplicationFormWriteBackError("Confirm Matrix plan dates before writing the Application Form.")
        authority = application_form_identity(basic).fields if basic else {}
        if self._template_path is not None:
            for key, value in _registered_request_fields(form).items():
                if not authority.get(key) and value:
                    authority[key] = value
        # The Basic Information identity contains compatibility aliases. Passing
        # both would target the same physical cell twice in the COM adapter.
        authority.pop("requester", None)
        authority.pop("manufacturing_site", None)
        lab_fields = {key: str(authority.get(key) or "").strip() for key in _APPLICATION_FORM_REQUIRED_LABELS}
        lab_fields["estimated_completion_date"] = schedule.estimated_completion_date if schedule else ""
        _apply_registered_ltr(lab_fields, workspace.dl_number)
        if not lab_fields["ltr_number"]:
            raise ProjectApplicationFormFieldsError(
                "Verify the Application Form identity", [_missing_application_field("ltr_number")],
            )
        missing = [_missing_application_field(key) for key, value in lab_fields.items() if not value]
        if direct and missing:
            raise ProjectApplicationFormFieldsError("Complete and confirm Basic Information", missing)
        testing = str(basic.values.get("tests_to_be_performed") or "").strip() if basic else ""
        if testing:
            authority["test_item"] = testing
        authority.update(lab_fields)
        fields = {key: value for key, value in authority.items() if value and key in APPLICATION_FORM_FIELD_LABELS}
        context = (source_context_signature(form, basic, source_sha256=source_sha, verified_lab=direct) if basic else
                   f"application-form:{form.form_id}@source:{source_sha or 'unknown'}|basic:unconfirmed")
        schedule_context = "|" + schedule.context_signature if schedule else "|schedule:unconfirmed"
        staging = {"context_signature": context + schedule_context, "fields": fields, "issues": missing}
        if self._template_path is not None and self._samples:
            staging["samples"] = tuple(self._samples(project_id))
        if basic is not None and basic.test_requirement_rows is not None:
            staging["test_requirement_rows"] = basic.test_requirement_rows
        return staging

    def _application_schedule(self, project_id: str):
        if self._project_schedule is None:
            return None
        read = getattr(self._project_schedule, "get_confirmed_application_schedule",
                       self._project_schedule.get_latest_confirmed)
        return read(project_id)

    def generate_staged(
        self, context: dict, *, stage_dir: Path, target_name: str, path_guard, review_approval=None,
    ) -> StagedApplicationForm:
        """Stage verified Word bytes and their field-level operation receipt."""
        if Path(target_name).name != target_name or not target_name:
            raise ValueError("Invalid staged Application Form name.")
        if target_name != context["target"].name:
            raise ValueError("The requested output name changed.")
        output = stage_dir / target_name
        path_guard(context["target"])
        path_guard(stage_dir)
        if not stage_dir.is_dir() or output.exists():
            raise ValueError("Application Form staging must be an existing empty operation destination.")
        if "working_request" in context:
            return self._generate_reviewed_staged(context, output, review_approval)
        expected = context["source_sha256"]
        with phase("source", expected_sha256=expected):
            source = self._source_bytes(context)
            event("source", revision=context["revision"], stage=output, target=Path(context["target"]),
                  working_dir_policy=word_directory_policy(), **environment())
        with _working_directory() as directory:
            working = Path(directory) / "form.docx"
            fields = context["fields"]
            confirmed_lab = {key: fields.get(key, "") for key in _APPLICATION_FORM_REQUIRED_LABELS if key != "ltr_number"}
            result, attempt_id = self._write_staged_word(
                source, working, expected, fields, context.get("test_requirement_rows")
            )
            with trace_scope(attempt_id=attempt_id):
                verified = {change.field_key: change.new_value for change in (*result.changed_fields, *result.unchanged_fields)}
                word_issues = getattr(result, "issues", ())
                skipped = {issue.field_key for issue in word_issues}
                missing = [
                    _word_field_issue(key, fields[key], "Word could not verify the value in this field.")
                    for key in _APPLICATION_FORM_REQUIRED_LABELS
                    if key in fields and verified.get(key) != fields[key] and (key == "ltr_number" or key not in skipped)
                ]
                if missing:
                    raise ProjectApplicationFormFieldsError("Word could not verify the requested fields", missing)
                with phase("working_verify"):
                    verified_sha = sha256_file(working)
                    comparisons = self._verify_saved_lab_fields(working, confirmed_lab, "working")
                    if sha256_file(working) != verified_sha:
                        raise ValueError("The Application Form changed during working copy verification.")
                issues = (*context["issues"], *(_application_backfill_issue(issue) for issue in word_issues))
                word_warnings = getattr(result, "warnings", ())
                warnings = tuple(warning for warning in word_warnings if warning.startswith(OPTIONAL_WORD_FIELD_WARNING_PREFIX))
                with phase("stage_copy", verified_sha256=verified_sha):
                    with working.open("rb") as source, output.open("xb") as destination:
                        shutil.copyfileobj(source, destination)
                    event("stage_copy", artifact=snapshot(output))
                    if sha256_file(output) != verified_sha:
                        raise ValueError("The staged Application Form differs from the verified Word file. The project file was kept.")
        updated = _backfill_entries(result.changed_fields, getattr(result, "updated_row_numbers", ()))
        unchanged = _backfill_entries(result.unchanged_fields, getattr(result, "unchanged_row_numbers", ()))
        return StagedApplicationForm(
            path=output, warnings=warnings, verified_sha256=verified_sha, confirmed_lab_fields=confirmed_lab,
            summary={"updated": len(updated), "unchanged": len(unchanged), "needs_review": len(issues)},
            issues=issues,
            details={"updated": updated, "unchanged": unchanged, "section2": comparisons, "sample_table": "preserved"},
        )

    def _generate_reviewed_staged(self, context, output, approval):
        review = self.review_staging(context)
        fields, remaining = selected_fields(review, approval)
        if not fields and not review["can_create"]:
            raise ProjectApplicationFormWriteBackError("No Application Form updates were selected.")
        with _working_directory() as directory:
            working = Path(directory) / "form.docx"
            result, verify = self._write_reviewed_candidate(context, fields, working)
            digest = sha256_file(working)
            verify(working)
            if sha256_file(working) != digest:
                raise ProjectApplicationFormWriteBackError("The reviewed Application Form changed during read-back.")
            with working.open("rb") as source, output.open("xb") as destination:
                shutil.copyfileobj(source, destination)
            if sha256_file(output) != digest:
                raise ProjectApplicationFormWriteBackError("The staged Application Form differs from the verified Word file.")
        issues = tuple(_word_field_issue(row["key"], row["connlab"] or "",
                       "The confirmed value still requires review.") for row in remaining)
        updated = _backfill_entries(result.changed_fields, getattr(result, "updated_row_numbers", ()))
        unchanged = _backfill_entries(result.unchanged_fields, getattr(result, "unchanged_row_numbers", ()))
        verified_fields = fields
        if context["working_request"].kind == "template" and context.get("test_requirement_rows"):
            verified_fields = {key: value for key, value in fields.items()
                               if key not in {"test_item", "applicable_specifications"}}
        business = {key: value for key, value in context.items()
                    if key in {"context_signature", "fields", "issues", "samples", "test_requirement_rows"}}
        return StagedApplicationForm(
            path=output, warnings=(), verified_sha256=digest, confirmed_lab_fields={}, selected_fields=verified_fields,
            business_token=fingerprint(business),
            summary={"updated": len(updated), "unchanged": len(unchanged), "needs_review": len(issues)},
            issues=issues,
            details={"updated": updated, "unchanged": unchanged, "section2": [], "sample_table": "preserved"},
        )

    def verify_published_lab_fields(self, path: Path, expected: dict[str, str]) -> list[LabFieldComparison]:
        """Open the installed document using the confirmed inputs frozen at generation."""
        if expected.keys() != _APPLICATION_FORM_REQUIRED_LABELS.keys() - {"ltr_number"}:
            raise ValueError("The confirmed Section 2 fields for this publication are incomplete.")
        return self._verify_saved_lab_fields(path, expected, "submitted_material")

    def _verify_saved_lab_fields(self, path: Path, expected: dict[str, str], location: str) -> list[LabFieldComparison]:
        event("readback", location=location, artifact=snapshot(path))
        try:
            with phase("readback", location=location):
                verification = self._office.verify_saved_lab_fields(path, expected)
        except Exception as exc:
            # Office and package readers have different exceptions. Both must stop publication.
            problems = tuple(WordApplicationFormIssue(key, "Could not reopen or read the saved Word file.")
                             for key, value in expected.items() if value or not any(expected.values()))
            comparisons = _lab_comparisons(expected, {})
            if problems:
                raise self._saved_lab_error(problems, expected, comparisons) from exc
            return comparisons
        comparisons = _lab_comparisons(expected, verification.values)
        failed = {issue.field_key for issue in verification.issues}
        missing = tuple(
            WordApplicationFormIssue(key, "The saved field could not be verified.")
            for key, value in expected.items() if value and key not in failed and not verification.values.get(key)
        )
        failed.update(issue.field_key for issue in missing)
        for key, confirmed in expected.items():
            event("field_verification", field=key, location=location,
                  status="failed" if key in failed else "passed" if confirmed else "skipped")
        if failed:
            raise self._saved_lab_error((*verification.issues, *missing), expected, comparisons)
        return comparisons

    @staticmethod
    def _saved_lab_error(
        problems: tuple[WordApplicationFormIssue, ...], expected: dict[str, str], comparisons: list[LabFieldComparison],
    ) -> ProjectApplicationFormFieldsError:
        issues: list[ApplicationFieldIssue] = [{
            "field": _APPLICATION_FORM_REQUIRED_LABELS[issue.field_key],
            "section": "Section 2",
            "expected_value": expected[issue.field_key],
            "reason": issue.reason,
            "next_step": "Check the confirmed value and the field in the request form, then retry Create Files.",
        } for issue in problems]
        return ProjectApplicationFormFieldsError("Saved Application Form failed Section 2 verification", issues,
                                                 details={"section2": comparisons})

    def _write_staged_word(
        self, source: bytes, working: Path, expected: str, fields: dict[str, str],
        test_requirement_rows: tuple[TestRequirementRow, ...] | None,
        *, sample_rows=(), table_fields=None,
    ):
        replay_issues: dict[tuple[str, int | None], WordApplicationFormIssue] = {}
        while True:
            # The new attempt starts before copying over a discarded partial edit.
            attempt = uuid4().hex
            with trace_scope(channel="application_form", attempt_id=attempt):
                skipped = sorted({key for key, _ in replay_issues})
                with phase("working_copy", skipped=skipped, recopy=bool(replay_issues)):
                    working.write_bytes(source)
                    event("working_copy", artifact=snapshot(working), requested_fields=sorted(fields),
                          skipped=skipped, skip_rows=[row for _, row in replay_issues if row is not None])
                    if sha256_file(working) != expected:
                        raise ValueError("Application Form input changed during staging.")
                options = {"skip_issues": tuple(replay_issues.values())} if replay_issues else {}
                if test_requirement_rows is not None:
                    options["test_requirement_rows"] = test_requirement_rows
                if table_fields:
                    options["table_fields"] = table_fields
                try:
                    with phase("write_form"):
                        result = self._office.write_word_application_form_fields_with_owned_session(
                            working, fields, sample_rows=sample_rows, **options,
                        )
                    return result, attempt
                except WordApplicationFormReplayRequired as exc:
                    issue = exc.issue
                    if table_fields and issue.field_key in table_fields:
                        raise ProjectApplicationFormFieldsError(
                            "Word did not save a selected table cell.",
                            [_word_field_issue(issue.field_key, table_fields[issue.field_key], issue.reason)],
                        ) from exc
                    if getattr(exc, "cleanup_failed", False):
                        event("replay", status="skipped", reason="cleanup_failed", field=issue.field_key)
                        raise ValueError("Word could not release the working copy. No retry was attempted.") from exc
                    event("replay", field=issue.field_key, row=issue.row_number,
                          reason="unverified_edit", artifact=snapshot(working))
                    key = (issue.field_key, issue.row_number)
                    if key in replay_issues or issue.field_key == "ltr_number":
                        raise ValueError("Word could not safely complete the Application Form after retrying.") from exc
                    replay_issues[key] = issue
                except ValueError as exc:
                    issue = _word_error_issue(str(exc), fields)
                    if issue is None:
                        raise
                    raise ProjectApplicationFormFieldsError("Word could not fill the requested field", [issue]) from exc

    def _write_back(self, project_id: str, recovery=None, *, preview_only=False, approval=None):
        """Write known project/application fields into the copied Word form."""
        total_start = perf_counter()
        timings: list[ApplicationFormWriteBackTiming] = []
        resolve_inputs_start = perf_counter()
        project = self._projects.get(project_id)
        if project is None:
            raise ProjectApplicationFormWriteBackNotFoundError(
                f"Project not found: {project_id}"
            )
        workspace = self._workspaces.get_by_project(project_id)
        if workspace is None or not workspace.official_folder_path.is_dir():
            raise ProjectApplicationFormWriteBackNotFoundError(
                "Create the Official project folder before writing the Application Form."
            )
        append_timing(timings, "application_form.resolve_inputs", resolve_inputs_start)
        resolve_target_start = perf_counter()
        try:
            selected = self.prepare_staging(project_id, path_guard=require_safe_output_path, direct=True)
        except ProjectApplicationFormWriteBackError as exc:
            if recovery is not None and self._forms.current_original(project_id) is None:
                raise ProjectFolderOutputUnavailable("application_form", "Application Form", str(exc)) from exc
            raise
        target = selected["target"]
        if not target.parent.is_dir():
            raise ProjectApplicationFormWriteBackNotFoundError("Restore Submitted Material before generation.")
        append_timing(timings, "application_form.resolve_target", resolve_target_start)
        basic_start = perf_counter()
        context_signature = selected["context_signature"]
        fields = selected["fields"]
        append_timing(timings, "application_form.basic_information", basic_start)
        safety_start = perf_counter()
        summary = self._outputs.get_status_summary(project_id)
        if approval is not None:
            approval.verify(target, fields, summary)
        expected_lab = {key: fields[key] for key in _APPLICATION_FORM_REQUIRED_LABELS if key != "ltr_number"}
        require_safe_output_path(target)
        prior_identity = file_identity(target) if target.exists() else None
        prior = sha256_file(target) if prior_identity else None
        publication = dict(workspace=workspace.local_workspace_path, prior=prior,
                           identity=prior_identity, expected_lab=expected_lab)
        current_item = _latest_section_write_back_item(summary, target)
        registered = (current_item is not None and current_item.source is ProjectOutputSource.SYSTEM_GENERATED
                      and current_item.status not in {ProjectOutputStatus.FAILED, ProjectOutputStatus.MANUAL}
                      and current_item.output_sha256 and current_item.source_context_signature)
        if prior is not None and not (registered or selected["collected"] or prior == selected["source_sha256"]):
            message = ("Another file uses the Application Form name. Review the destination in Create Files "
                       "and explicitly choose Back up before replacing it.")
            if recovery is not None:
                raise ProjectFolderOutputUnavailable("application_form", "Application Form", message)
            raise ProjectApplicationFormWriteBackError(message)
        append_timing(timings, "application_form.safety_check", safety_start)
        if preview_only:
            current = is_current_target_reusable(current_item, target, context_signature)
            return {"key": "application_form", "label": "Application Form",
                    "status": "current" if current else "ready",
                    "action": "skip" if current else "update",
                    "message": "Current." if current else "Ready to update the archived Application Form.",
                    "source_context_signature": context_signature}
        reuse_start = perf_counter()
        if approval is None and is_current_target_reusable(current_item, target, context_signature):
            self._verify_direct_form(target, expected_lab, "submitted_material", prior, prior_identity)
            event("reuse", source="current", artifact=snapshot(target))
            append_timing(timings, "application_form.reuse_lookup", reuse_start)
            append_timing(timings, "application_form.total", total_start)
            return ProjectApplicationFormWriteBackResult(
                project_id=project_id,
                target_path=target,
                status="current",
                changed_fields=tuple(),
                unchanged_fields=tuple(),
                warnings=tuple(),
                output_record_id=None,
                timings=tuple(timings),
                office_timings=tuple(),
            )
        reusable = self._reusable_artifacts.find_current_artifact(
            project_id=project_id, source_context_signature=context_signature, final_target_path=target,
        )
        append_timing(timings, "application_form.reuse_lookup", reuse_start)
        if approval is None and reusable is not None:
            event("reuse", source="verified_artifact", artifact=snapshot(reusable))
            copy_start = perf_counter()
            target_sha, backup = self._publish_staged(
                project_id, reusable, target, summary, context_signature, recovery, **publication,
            )
            append_timing(timings, "application_form.reuse_copy", copy_start)
            register_start = perf_counter()
            record = self._register_output(
                project_id=project_id,
                target=target,
                summary=summary,
                context_signature=context_signature, target_sha256=target_sha,
            )
            append_timing(timings, "application_form.register_output", register_start)
            append_timing(timings, "application_form.total", total_start)
            return ProjectApplicationFormWriteBackResult(
                project_id=project_id,
                target_path=target,
                status="reused", backup_path=backup,
                changed_fields=tuple(),
                unchanged_fields=tuple(),
                warnings=tuple(),
                output_record_id=str(getattr(record, "output_record_id", "")) or None,
                timings=tuple(timings),
                office_timings=tuple(),
            )
        office_start = perf_counter()
        try:
            # Word COM can return None for long paths. Keep its working copy short;
            # the publisher still owns durable staging and target conflict checks.
            with _working_directory() as directory:
                staged = Path(directory) / ("form" + target.suffix)
                event("source", revision=selected["revision"], expected_sha256=selected["source_sha256"])
                try:
                    write_result, _ = self._write_staged_word(
                        self._source_bytes(selected), staged, selected["source_sha256"], fields,
                        selected.get("test_requirement_rows"),
                    )
                except Exception as exc:
                    if recovery is not None:
                        raise ProjectFolderOutputUnavailable("application_form", "Application Form", str(exc)) from exc
                    raise
                issues = tuple(_application_backfill_issue(issue) for issue in getattr(write_result, "issues", ()))
                issue_messages = tuple(_application_issue_message(issue) for issue in issues)
                note = " ".join(issue_messages) or None
                if issues:
                    context_signature += "|needs-review"
                target_sha, backup = self._publish_staged(
                    project_id, staged, target, summary, context_signature, recovery, **publication,
                    review_note=note,
                )
        except ProjectApplicationFormWriteBackError:
            raise
        except OfficeAutomationUnavailable as exc:
            raise ProjectApplicationFormWriteBackError(str(exc)) from exc
        except ValueError as exc:
            raise ProjectApplicationFormWriteBackError(str(exc)) from exc
        append_timing(timings, "application_form.office_write", office_start)
        if not issues:
            try:
                self._reusable_artifacts.save_current_artifact(
                    project_id=project_id,
                    source_context_signature=context_signature,
                    source_path=target,
                    source_sha256=target_sha,
                )
            except OSError as exc:
                event("reuse", status="failed", failure=exc)
        register_start = perf_counter()
        record = self._register_output(
            project_id=project_id,
            target=target,
            summary=summary,
            context_signature=context_signature,
            target_sha256=target_sha, review_note=note,
        )
        append_timing(timings, "application_form.register_output", register_start)
        status = "updated" if write_result.changed_fields or prior != target_sha else "current"
        if issues:
            status = "needs_review"
        append_timing(timings, "application_form.total", total_start)
        return ProjectApplicationFormWriteBackResult(
            project_id=project_id,
            target_path=target,
            status=status, backup_path=backup,
            changed_fields=write_result.changed_fields,
            unchanged_fields=write_result.unchanged_fields,
            warnings=tuple(write_result.warnings) + issue_messages,
            application_issues=issues,
            updated_row_numbers=getattr(write_result, "updated_row_numbers", ()),
            unchanged_row_numbers=getattr(write_result, "unchanged_row_numbers", ()),
            output_record_id=str(getattr(record, "output_record_id", "")) or None,
            timings=tuple(timings),
            office_timings=office_timings(write_result),
        )

    def _verify_direct_form(self, path, expected_lab, location, digest, identity):
        def check_artifact():
            require_safe_output_path(path)
            if sha256_file(path) != digest or file_identity(path) != identity:
                raise ProjectApplicationFormWriteBackError("Application Form changed during verification.")

        check_artifact()
        self._verify_saved_lab_fields(path, expected_lab, location)
        check_artifact()

    def _publish_staged(self, project_id, staged, target, summary, context, recovery, *,
                        workspace, prior, identity, expected_lab, review_note=None, verify_saved=None, verify_inputs=None,
                        register_saved=None):
        digest = sha256_file(staged)

        def verify(path, expected_identity, location):
            if verify_saved is None:
                self._verify_direct_form(path, expected_lab, location, digest, expected_identity)
                return
            require_safe_output_path(path)
            if sha256_file(path) != digest or file_identity(path) != expected_identity:
                raise ProjectApplicationFormWriteBackError("Application Form changed before verification.")
            verify_saved(path)
            if sha256_file(path) != digest or file_identity(path) != expected_identity:
                raise ProjectApplicationFormWriteBackError("Application Form changed during verification.")

        with phase("working_verify"):
            verify(staged, file_identity(staged), "working")
        if verify_inputs:
            verify_inputs()
        with phase("backup"):
            backup = (self._files.archive_application_form(target, workspace, prior=prior, identity=identity)
                      if prior is not None else None)

        def verify_installed(installed_identity):
            try:
                with phase("published_verify"):
                    event("published_verify", artifact=snapshot(target))
                    verify(target, installed_identity, "submitted_material")
                if register_saved:
                    with phase("register_output"):
                        register_saved(digest)
            except BaseException:
                if backup is None:
                    # Quarantine a failed new output only if we still own its exact bytes.
                    self._files.quarantine_application_form(target, workspace, identity=installed_identity, digest=digest)
                    raise
                # Never overwrite a manual edit made during readback. The durable
                # History copy remains available even if restoration is refused.
                try:
                    with phase("rollback", restore_previous=True):
                        restored = self._files.install_application_form(
                            backup, target, prior=digest, identity=installed_identity, verified_sha256=prior,
                            before_replace=recovery.record_application_restore if recovery is not None else None,
                        )
                        if file_identity(target) != restored or sha256_file(target) != prior:
                            raise ValueError("Application Form restoration could not be verified.")
                        event("after_rollback", artifact=snapshot(target), restored=True)
                except Exception as exc:
                    event("rollback_pending", status="failed", failure=exc, backup=snapshot(backup))
                raise

        with phase("publish", stage=staged, target=target, verified_sha256=digest):
            if recovery is None:
                options = {"before_replace": lambda _: verify_inputs()} if verify_inputs else {}
                installed = self._files.install_application_form(
                    staged, target, prior=prior, identity=identity, verified_sha256=digest, **options,
                )
                verify_installed(installed)
            else:
                command = RegisterProjectOutputCommand(
                    project_id=project_id, output_kind=ProjectOutputKind.SECTION2_WRITE_BACK,
                    status=ProjectOutputStatus.STALE if review_note else ProjectOutputStatus.CURRENT,
                    note=review_note, source=ProjectOutputSource.SYSTEM_GENERATED,
                    output_path=str(target), draft_id=getattr(summary, "active_draft_id", None),
                    output_sha256=digest, output_size_bytes=staged.stat().st_size,
                    source_context_signature=context,
                )
                recovery.publish_file(
                    "application_form", staged, target, prior, command, expected_sha256=digest,
                    expected_identity=identity, verify_installed=verify_installed,
                )
        return digest, backup

    def _register_output(
        self,
        *,
        project_id: str,
        target: Path,
        summary: object,
        context_signature: str,
        target_sha256: str | None = None,
        review_note: str | None = None,
    ) -> object:
        active_draft_id = getattr(summary, "active_draft_id", None)
        sha = sha256_file(target)
        if target_sha256 is not None and sha != target_sha256:
            raise ProjectApplicationFormWriteBackError("Application Form changed before output registration.")
        return self._outputs.register_output(
            RegisterProjectOutputCommand(
                project_id=project_id,
                output_kind=ProjectOutputKind.SECTION2_WRITE_BACK,
                status=ProjectOutputStatus.STALE if review_note else ProjectOutputStatus.CURRENT,
                note=review_note, source=ProjectOutputSource.SYSTEM_GENERATED,
                output_path=str(target),
                draft_id=active_draft_id,
                output_sha256=sha,
                output_size_bytes=target.stat().st_size,
                source_context_signature=context_signature,
            )
        )


def _working_request_matches(review):
    if (review.get("source") != "current" or not review.get("rows")
            or any(row["state"] != "same" for row in review["rows"])):
        return False
    for table in review.get("tables", ()):
        word, confirmed = table["word"], table["connlab"]
        if len(word) != len(confirmed) or any(not matches("", current, expected)
                                          for current, expected in zip(word, confirmed)):
            return False
    return True


def _registered_request_fields(form):
    # These are confirmed intake fields. Laboratory data comes separately from
    # confirmed Basic Information and the Matrix schedule.
    aliases = {
        "requested_by": "requester", "location": "manufacturing_site",
        "test_sample_status": "sample_status", "test_item": "requested_testing",
        "sub_contract": "subcontract", "send_report_copies_to": "send_copies_recipients",
    }
    return {key: str(getattr(form, aliases.get(key, key), "") or "").strip()
            for key in FIELD_KEYS - _APPLICATION_FORM_REQUIRED_LABELS.keys()}


def _sample_fields(value):
    parts = asdict(value)
    return {key: str(parts[key]) for key in (
        "product_name", "part_number", "revision", "lot_or_traceability", "material", "plating",
        "lubricant", "housing_material", "quantity",
    ) if parts[key] is not None}


def _samples_match(parsed, expected):
    if len(parsed) != len(expected):
        return False
    return all(matches(key, str(getattr(actual, key) or ""), value)
               for actual, sample in zip(parsed, expected, strict=True) for key, value in sample.items())


def _selected_tables_preserved(before, after, changes):
    reviewed = {}
    for change in changes.values():
        column = "applicable_specification" if change["table"] == "test" else change["column"]
        reviewed.setdefault((change["table"], change["identity"]), {})[column] = change["value"]
    pairs = (
        ("sample", "part_number", before.samples, after.samples),
        ("test", "test_to_be_performed", before.requested_testing_rows, after.requested_testing_rows),
    )
    for kind, identity, old, saved in pairs:
        if len(old) != len(saved):
            event("table_preservation", field=kind, status="failed", reason="row_count_changed", count=len(saved))
            return False
        for row, (original, current) in enumerate(zip(old, saved, strict=True), 1):
            expected = asdict(original)
            updates = reviewed.get((kind, row_identity(expected[identity] or "")), {})
            expected.update(updates)
            changed = sorted(key for key, value in expected.items() if not matches(key, value, getattr(current, key)))
            if changed:
                event("table_preservation", field=kind, row=row, status="failed", changed=changed)
                return False
    return True


def _single_form(forms: list[ApplicationForm]) -> ApplicationForm:
    if not forms:
        raise ProjectApplicationFormWriteBackNotFoundError(
            "This project has no imported request data. Complete the laboratory section in a copy of the original E-3718."
        )
    if len(forms) > 1:
        raise ProjectApplicationFormWriteBackError(
            "Multiple requests are registered for this project. Check which original E-3718 applies before filling its laboratory section."
        )
    return forms[0]


def _missing_application_field(key: str) -> ApplicationFieldIssue:
    if key == "ltr_number":
        return {
            "field": _APPLICATION_FORM_REQUIRED_LABELS[key],
            "reason": "The confirmed project information has no LTR number.",
            "next_step": "Ask a lab administrator to verify the project's registered LTR, then choose Refresh files.",
        }
    if key == "estimated_completion_date":
        return {
            "field": _APPLICATION_FORM_REQUIRED_LABELS[key],
            "section": "Section 2",
            "reason": "The confirmed Matrix schedule has no usable estimated completion date.",
            "next_step": "Check the plan dates in Matrix Editor, confirm the Matrix, then choose Refresh files.",
        }
    return {
        "field": _APPLICATION_FORM_REQUIRED_LABELS[key],
        "section": "Section 2",
        "reason": "This value is missing from the confirmed project information.",
        "next_step": f"Complete and confirm {_APPLICATION_FORM_BASIC_LABELS[key]} in Basic Information, then choose Refresh files.",
    }


def _word_error_issue(message: str, fields: dict[str, str]) -> ApplicationFieldIssue | None:
    if message.startswith("Application Form header LTR "):
        if "read-back mismatch:" in message:
            reason = "Word did not retain the expected header value."
        else:
            reason = "Word could not locate or safely fill this field in the header."
        return _word_field_issue("ltr_number", fields["ltr_number"], reason)
    for key in fields:
        if message == f"Application Form Section 2 field location not found: {key}":
            reason = "Word could not locate this field in Section 2."
        elif message == f"Application Form Section 2 field location is ambiguous: {key}":
            reason = "Word found more than one possible location for this field in Section 2."
        elif message == f"Application Form field location not found: {key}":
            reason = "Word could not locate this field in the request."
        elif message.startswith(f"Application Form field read-back mismatch for {key}:"):
            reason = "Word did not retain the expected value."
        elif message.startswith(f"{key}: Word content control is locked."):
            reason = "This field is locked in Word."
        elif message.startswith(f"{key}: Dropdown value is not available:"):
            reason = "The Word dropdown does not offer the expected value."
        elif message.startswith(f"{key}: "):
            reason = "The control for this field in Word did not accept the expected value."
        else:
            continue
        return _word_field_issue(key, fields[key], reason)
    return None


def confirmed_lab_fields_from_receipt(rows: list[LabFieldComparison]) -> dict[str, str] | None:
    """Recover only a complete, unambiguous confirmed snapshot from a legacy receipt."""
    labels = {label: key for key, label in _APPLICATION_FORM_REQUIRED_LABELS.items() if key != "ltr_number"}
    if not isinstance(rows, list) or len(rows) != len(labels):
        return None
    confirmed = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("field"), str) or "confirmed_value" not in row:
            return None
        key = labels.get(row["field"])
        value = row["confirmed_value"]
        if key is None or key in confirmed or (value is not None and not isinstance(value, str)):
            return None
        confirmed[key] = value or ""
    return confirmed


def _lab_comparisons(expected: dict[str, str], saved: dict[str, str]) -> list[LabFieldComparison]:
    return [{"field": _APPLICATION_FORM_REQUIRED_LABELS[key], "confirmed_value": value or None,
             "saved_value": saved.get(key)} for key, value in expected.items()]


def _backfill_entries(changes, rows: tuple[int, ...]) -> list[ApplicationResultEntry]:
    entries: list[ApplicationResultEntry] = [{"field": _application_word_label(item.field_key)} for item in changes]
    entries.extend({"field": "Tests to Be Performed / Applicable Specifications", "row": row} for row in rows)
    return entries


def _application_word_label(key: str) -> str:
    if key in _APPLICATION_FORM_REQUIRED_LABELS:
        return _APPLICATION_FORM_REQUIRED_LABELS[key]
    if key in APPLICATION_FORM_FIELD_LABELS:
        return APPLICATION_FORM_FIELD_LABELS[key][0].capitalize()
    parts = key.split(":")
    if len(parts) == 4 and parts[0] in {"sample", "test"}:
        kind, row, column, _ = parts
        return f"{kind.capitalize()} row {row} · {column.replace('_', ' ').capitalize()}"
    return key.replace("_", " ").capitalize()


def _application_issue_message(issue: ApplicationFieldIssue) -> str:
    row = f" row {issue['row']}" if "row" in issue else ""
    return f"{issue['field']}{row} was not updated. {issue['reason']}"


def _application_backfill_issue(issue: WordApplicationFormIssue) -> ApplicationFieldIssue:
    key = issue.field_key
    if key == "tests_and_specifications":
        detail: ApplicationFieldIssue = {
            "field": "Tests to Be Performed / Applicable Specifications",
            "section": "Section 1",
            "reason": issue.reason,
            "next_step": "Review the tests and specifications table in the generated Word file.",
        }
        if issue.row_number is not None:
            detail["row"] = issue.row_number
        return detail
    return {
        "field": _application_word_label(key),
        "section": "Section 2" if key in _APPLICATION_FORM_BASIC_LABELS or key == "estimated_completion_date" else "Request fields",
        "reason": issue.reason,
        "next_step": "Review this field in the generated Word file and fill it manually if applicable.",
    }


def _word_field_issue(key: str, expected: str, reason: str) -> ApplicationFieldIssue:
    return {
        "field": _application_word_label(key),
        "reason": reason,
        "expected_value": expected,
        "next_step": _WORD_FIELD_NEXT_STEP,
    }


def _apply_registered_ltr(fields, registered_ltr):
    registered_ltr = str(registered_ltr or "").strip()
    if registered_ltr:
        if fields["ltr_number"] and fields["ltr_number"].casefold() != registered_ltr.casefold():
            raise ProjectApplicationFormWriteBackError(
                "The confirmed Basic Information LTR does not match the registered project folder."
            )
        fields["ltr_number"] = registered_ltr


def _latest_section_write_back_item(summary: object, target: Path) -> object | None:
    """Return the latest matching SECTION2 write-back status item."""
    items = getattr(summary, "items", tuple())
    for item in reversed(tuple(items)):
        if getattr(item, "output_kind", None) is not ProjectOutputKind.SECTION2_WRITE_BACK:
            continue
        if getattr(item, "output_path", None) == str(target):
            return item
    return None
