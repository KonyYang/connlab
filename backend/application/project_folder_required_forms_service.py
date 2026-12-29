"""Project Folder Required forms preview and generation service."""

from __future__ import annotations

from backend.application.project_folder_generation_outcome import ProjectFolderOutputUnavailable

from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import stat
from time import perf_counter
from typing import Protocol

from backend.application.official_project_workspace_service import OfficialWorkspaceRecord
from backend.application.customer_feedback_template_discovery import CustomerFeedbackTemplateDiscoveryError
from backend.application.project_basic_information_output import (
    ConfirmedBasicInformationReader,
    ConfirmedBasicInformationSnapshot,
)
from backend.application.project_lifecycle_write_guard import (
    LifecycleWriteOperation,
    ProjectLifecycleWriteGuard,
)
from backend.application.project_output_record_service import (
    ENGINEER_MANAGED_OUTPUT_KINDS,
    ProjectOutputRecordError,
    ProjectOutputRecordNotFoundError,
    ProjectOutputStatusSummary,
    RegisterProjectOutputCommand,
)
from backend.domain import ProjectOutputKind, ProjectOutputSource, ProjectOutputStatus
from backend.domain.models import ApplicationForm


REQUIRED_FORM_DEFINITIONS: tuple[tuple[str, str, ProjectOutputKind, str, str | None], ...] = (
    (
        "test_record",
        "Test Record",
        ProjectOutputKind.TEST_RECORD_FORM,
        "{dl} Test Record.docx",
        "Submitted Material",
    ),
    (
        "test_status",
        "Test Status",
        ProjectOutputKind.TEST_STATUS,
        "{dl} test status.xlsx",
        "Submitted Material",
    ),
    (
        "fee_form",
        "Fee Form",
        ProjectOutputKind.FEE_EVALUATION,
        "{dl} Fee Form.xlsx",
        None,
    ),
    (
        "customer_feedback_form",
        "Customer Feedback Form",
        ProjectOutputKind.CUSTOMER_FEEDBACK_FORM,
        "{dl} Customer Feedback Form{owner}.xlsx",
        None,
    ),
)

REQUIRED_FORM_GENERATION_ORDER = {
    "customer_feedback_form": 0,
    "fee_form": 1,
    "test_record": 2,
    "test_status": 3,
}


class RequiredFormsError(ValueError):
    """Base error for Project Folder Required forms workflows."""


class RequiredFormsContextMismatchError(RequiredFormsError):
    """Raised when a generate request no longer matches the current preview."""


class RequiredFormsConflictError(RequiredFormsError):
    """Raised when final target placement has conflicts."""


class RequiredFormsTargetChangedError(RequiredFormsError):
    """Raised when a managed target changed before safe update."""


class OfficialWorkspaceRepositoryPort(Protocol):
    """Completed Official project workspace lookup."""

    def get_by_project(self, project_id: str) -> OfficialWorkspaceRecord | None:
        """Return the completed local workspace record for a project."""


class OfficialFolderCheckPort(Protocol):
    """Official folder check preview dependency."""

    def preview(self, project_id: str) -> object:
        """Return TASK_318 Official folder check preview."""


class ConfirmedMatrixReader(Protocol):
    """Active Confirmed Matrix reader."""

    def get_active_snapshot(self, project_id: str) -> object | None:
        """Return active Confirmed Matrix snapshot."""


class ConfirmedFeeReader(Protocol):
    """Confirmed Fee reader."""

    def get_latest(self, project_id: str) -> object:
        """Return latest Confirmed Fee status/read model."""


class CustomerFeedbackTemplateReader(Protocol):
    """Customer Feedback template readiness reader."""

    def preview_template(self, project_id: str) -> Path:
        """Return the unique Customer Feedback template path."""


class FeeFormTemplateContextReader(Protocol):
    """Fee Form template identity for the selected generation inputs."""

    def preview_template_context(self, project_id: str) -> str:
        """Return a stable Fee Form template context token."""


@dataclass(frozen=True, slots=True)
class RequiredFormsTestRecordInput:
    """The inputs and approved measurement snapshot for one staged Test Record."""

    context_signature: str
    llcr_fingerprint: str | None
    cr_fingerprint: str | None = None


class RequiredFormInputContextReader(Protocol):
    """Resolve actual document inputs and template content before reuse."""

    def context(self, project_id: str, key: str) -> str:
        """Return a stable token, or raise when this file cannot be generated."""

    def test_record_input(self, project_id: str) -> RequiredFormsTestRecordInput:
        """Resolve the shared Test Record inputs and exact LLCR fingerprint together."""


class ApplicationFormReader(Protocol):
    """Application Form reader for formal Project Folder naming."""

    def list_by_project(self, project_id: str) -> list[ApplicationForm]:
        """Return Application Forms for a project."""


class RequiredFormsStagingGenerator(Protocol):
    """Output-record-free staging generator for Required forms."""

    def generate(
        self,
        *,
        project_id: str,
        key: str,
        target_name: str,
        basic_information: ConfirmedBasicInformationSnapshot | None,
        confirmed_fee: object,
        test_record_input: RequiredFormsTestRecordInput | None = None,
    ) -> Path:
        """Generate one form into ConnLab-controlled staging."""


class RequiredFormsFileGateway(Protocol):
    """Final file placement gateway."""

    def create_new(self, source: Path, target: Path, *, key: str) -> None:
        """Create a new target without overwriting."""

    def update_managed(
        self,
        source: Path,
        target: Path,
        *,
        key: str,
        expected_existing_sha256: str,
    ) -> None:
        """Update an unchanged ConnLab-managed target."""


class OutputStatusServicePort(Protocol):
    """Project output status and registration dependency."""

    def list_records(self, project_id: str) -> list:
        """Return output history in chronological order."""

    def get_status_summary(self, project_id: str) -> ProjectOutputStatusSummary:
        """Return current project output status."""

    def register_output(self, command: RegisterProjectOutputCommand) -> object:
        """Register one project output record."""


@dataclass(frozen=True, slots=True)
class RequiredFormPreviewItem:
    """One Required form preview item."""

    key: str
    label: str
    target_path: Path | None
    status: str
    action: str
    message: str
    output_kind: ProjectOutputKind
    existing_sha256: str | None = None
    source_context_signature: str | None = None
    safety_blocker: bool = False


@dataclass(frozen=True, slots=True)
class RequiredFormsPreview:
    """Read-only Required forms preview."""

    project_id: str
    status: str
    official_project_folder_path: Path | None
    confirmed_matrix_id: str | None
    confirmed_revision: int | None
    confirmed_fee_id: str | None
    confirmed_fee_revision: int | None
    confirmed_fee_pricing_draft_edit_id: str | None
    confirmed_basic_information_version: int | None
    confirmed_basic_information_source_signature_hash: str | None
    customer_feedback_template_path: Path | None
    source_context_signature: str | None
    items: tuple[RequiredFormPreviewItem, ...]
    blockers: tuple[str, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RequiredFormsGenerateTarget:
    """Expected final target from the operator preview."""

    key: str
    target_path: Path
    source_context_signature: str | None = None


@dataclass(frozen=True, slots=True)
class GenerateRequiredFormsCommand:
    """Command for generating Project Folder Required forms."""

    project_id: str
    expected_official_project_folder_path: Path
    expected_confirmed_matrix_id: str | None
    expected_confirmed_revision: int | None
    expected_confirmed_fee_id: str | None
    expected_confirmed_fee_revision: int | None
    expected_confirmed_fee_pricing_draft_edit_id: str | None
    expected_confirmed_basic_information_version: int | None
    expected_confirmed_basic_information_source_signature_hash: str | None
    expected_customer_feedback_template_path: Path | None
    expected_targets: tuple[RequiredFormsGenerateTarget, ...]


@dataclass(frozen=True, slots=True)
class RequiredFormsGenerateItem:
    """One Required forms generation item result."""

    key: str
    label: str
    target_path: Path
    status: str
    source_path: Path | None
    output_record_id: str | None
    message: str


@dataclass(frozen=True, slots=True)
class RequiredFormsTiming:
    """Diagnostic timing entry for one Required forms generation step."""

    label: str
    elapsed_ms: int


@dataclass(frozen=True, slots=True)
class RequiredFormsGenerateResult:
    """Required forms generation result."""

    project_id: str
    status: str
    official_project_folder_path: Path
    items: tuple[RequiredFormsGenerateItem, ...]
    warnings: tuple[str, ...]
    timings: tuple[RequiredFormsTiming, ...] = tuple()


class ProjectFolderRequiredFormsService:
    """Preview and generate the Project Folder Required forms."""

    def __init__(
        self,
        *,
        workspace_repository: OfficialWorkspaceRepositoryPort,
        folder_check_service: OfficialFolderCheckPort,
        confirmed_matrix_reader: ConfirmedMatrixReader,
        confirmed_fee_reader: ConfirmedFeeReader,
        basic_information_reader: ConfirmedBasicInformationReader,
        customer_feedback_template_reader: CustomerFeedbackTemplateReader,
        fee_form_template_context_reader: FeeFormTemplateContextReader,
        application_form_reader: ApplicationFormReader,
        generator: RequiredFormsStagingGenerator,
        file_gateway: RequiredFormsFileGateway,
        output_status_service: OutputStatusServicePort,
        lifecycle_write_guard: ProjectLifecycleWriteGuard | None = None,
        file_context_reader: RequiredFormInputContextReader,
    ) -> None:
        """Create the Required forms service with explicit ports."""
        self._workspaces = workspace_repository
        self._folder_check = folder_check_service
        self._matrices = confirmed_matrix_reader
        self._fees = confirmed_fee_reader
        self._basic_information = basic_information_reader
        self._feedback_templates = customer_feedback_template_reader
        self._fee_form_templates = fee_form_template_context_reader
        self._application_forms = application_form_reader
        self._generator = generator
        self._files = file_gateway
        self._outputs = output_status_service
        self._lifecycle_write_guard = lifecycle_write_guard
        self._file_context_reader = file_context_reader

    def preview(self, project_id: str, *, planned_workspace=None, rebuilding=False,
                inspect_ordinary_targets=False) -> RequiredFormsPreview:
        """Return the current Required forms preview."""
        workspace = planned_workspace or self._workspaces.get_by_project(project_id)
        if workspace is None or (planned_workspace is None and not workspace.official_folder_path.exists()):
            return _blocked_preview(project_id, "Create the Official project folder first.")
        folder_check = self._folder_check.preview(project_id) if planned_workspace is None and not rebuilding else None
        if folder_check is not None and getattr(folder_check, "status", "blocked") in {"blocked", "conflict"}:
            folders = getattr(folder_check, "required_folders", ())
            file_conflicts = {item.key for item in getattr(folder_check, "required_files", ())
                              if item.status == "conflict"}
            # Archived request materials are not inputs to these independently
            # generated forms. Keep directory and other file safety gates intact.
            materials_only = (folders and all(item.status == "ready" for item in folders)
                              and file_conflicts and file_conflicts <= {"request_material", "submitted_material"})
            if not materials_only:
                return _blocked_preview(project_id, "Resolve Project Folder check blockers first.")

        matrix = self._matrices.get_active_snapshot(project_id)
        try:
            fee_result = self._fees.get_latest(project_id) if matrix is not None else None
        except (ValueError, LookupError):
            fee_result = None
        fee = getattr(fee_result, "latest_confirmed_fee", None)
        basic_information = self._basic_information.get_latest_confirmed(project_id)
        template_path = None
        errors = {}
        if matrix is None:
            for key in ("test_record", "test_status", "fee_form"):
                errors[key] = "Confirm Matrix authority before generating this file."
        if fee is None or getattr(fee_result, "status", None) != "current":
            errors["fee_form"] = "Confirm Fee before generating Fee Form."
        if basic_information is None:
            for key in ("test_record", "fee_form", "customer_feedback_form"):
                errors[key] = "Confirm Basic Information before generating this file."
        try:
            template_path = self._feedback_templates.preview_template(project_id)
        except (ValueError, LookupError, OSError, CustomerFeedbackTemplateDiscoveryError) as exc:
            errors["customer_feedback_form"] = f"Customer Feedback template unavailable: {exc}"
        fee_template_context = None
        try:
            fee_template_context = self._fee_form_templates.preview_template_context(project_id)
        except (ValueError, LookupError, OSError) as exc:
            errors["fee_form"] = f"Fee template unavailable: {exc}"
        owner_suffix = _owner_suffix(
            self._application_forms.list_by_project(project_id),
            basic_information,
        )
        source_context = (_source_context_signature(
            matrix,
            fee,
            basic_information,
            fee_template_context,
        ) if "fee_form" not in errors else None)
        contexts = {
            "fee_form": source_context,
            "test_status": _test_status_source_context_signature(matrix) if matrix else None,
            "test_record": None,
            "customer_feedback_form": (f"customer-feedback:v2|{basic_information.context_signature}"
                                       if basic_information else None),
        }
        for key in ("test_record", "customer_feedback_form"):
            if key not in errors:
                try:
                    input_context = self._file_context_reader.context(project_id, key)
                    if key == "test_record":
                        contexts[key] = _test_record_context_signature(matrix, basic_information, input_context)
                    else:
                        contexts[key] += "|" + input_context
                except (ValueError, LookupError, OSError, CustomerFeedbackTemplateDiscoveryError) as exc:
                    errors[key] = str(exc)
        summary = self._outputs.get_status_summary(project_id)
        by_kind = {item.output_kind: item for item in summary.items}
        output_history = None
        items = []
        for definition in REQUIRED_FORM_DEFINITIONS:
            key, label, kind, pattern, relative_folder = definition
            if key in errors:
                items.append(RequiredFormPreviewItem(
                    key=key, label=label, output_kind=kind,
                    target_path=_target_path(workspace, pattern, relative_folder, owner_suffix=owner_suffix),
                    status="blocked", action="blocked", message=errors[key]))
                continue
            try:
                if rebuilding or kind in ENGINEER_MANAGED_OUTPUT_KINDS:
                    target = _target_path(workspace, pattern, relative_folder,
                                          owner_suffix=owner_suffix if key == "customer_feedback_form" else None)
                    if not rebuilding and inspect_ordinary_targets and os.path.lexists(target):
                        items.append(_conflict_item(
                            key, label, target, kind,
                            "Existing file was kept. Use Create Files to review and replace it.",
                            source_context=contexts[key],
                        ))
                        continue
                    items.append(RequiredFormPreviewItem(
                        key=key, label=label, output_kind=kind,
                        target_path=target,
                        status="ready", action="generate", message="Ready to generate a new file.",
                        source_context_signature=contexts[key]))
                    continue
                output_item = by_kind.get(kind)
                target = _target_path(workspace, pattern, relative_folder,
                                      owner_suffix=owner_suffix if key == "customer_feedback_form" else None)
                verified_relink = False
                if output_item is not None and Path(getattr(output_item, "output_path", None) or "") != target:
                    # Another output location must not hide this target's own
                    # latest record. Byte and input checks still apply below.
                    if output_history is None:
                        output_history = self._outputs.list_records(project_id)
                    matching_target = next((record for record in reversed(output_history)
                                            if record.output_kind == kind and Path(record.output_path or "") == target), None)
                    if matching_target is not None:
                        output_item = matching_target
                    elif target.is_file():
                        target_identity = _verified_regular_file(target)
                        target_sha = target_identity[0] if target_identity else None
                        candidates = [record for record in output_history
                                      if record.output_kind == kind
                                      and record.status == ProjectOutputStatus.CURRENT
                                      and record.source == ProjectOutputSource.SYSTEM_GENERATED
                                      and record.output_sha256 == target_sha
                                      and not Path(record.output_path or "").exists()]
                        live_alternate = any(
                            record.output_kind == kind
                            and record.status == ProjectOutputStatus.CURRENT
                            and Path(record.output_path or "").exists()
                            for record in output_history
                        )
                        if len(candidates) == 1 and not live_alternate:
                            output_item = candidates[0]
                            verified_relink = True
                item = self._preview_item(
                    definition=definition,
                    workspace=workspace,
                    owner_suffix=owner_suffix,
                    item_source_context=contexts[key],
                    output_item=output_item,
                    verified_relink=verified_relink,
                )
            except OSError as exc:
                errors[key] = f"Cannot read {label}; check file access or locks: {exc}"
                item = RequiredFormPreviewItem(
                    key=key, label=label, output_kind=kind,
                    target_path=_target_path(workspace, pattern, relative_folder,
                                             owner_suffix=owner_suffix if key == "customer_feedback_form" else None),
                    status="blocked", action="blocked", message=errors[key], safety_blocker=True)
            items.append(item)
        if any(item.status == "conflict" for item in items):
            status = "conflict"
        elif errors:
            status = "blocked"
        elif all(item.status == "current" for item in items):
            status = "current"
        else:
            status = "ready"
        return RequiredFormsPreview(
            project_id=project_id,
            status=status,
            official_project_folder_path=workspace.official_folder_path,
            confirmed_matrix_id=_matrix_id(matrix) if matrix else None,
            confirmed_revision=_matrix_revision(matrix) if matrix else None,
            confirmed_fee_id=_fee_id(fee) if fee else None,
            confirmed_fee_revision=_fee_revision(fee) if fee else None,
            confirmed_fee_pricing_draft_edit_id=str(getattr(fee, "pricing_draft_edit_id")) if fee else None,
            confirmed_basic_information_version=basic_information.version if basic_information else None,
            confirmed_basic_information_source_signature_hash=(
                basic_information.source_signature_hash if basic_information else None
            ),
            customer_feedback_template_path=template_path,
            source_context_signature=source_context,
            items=tuple(items),
            blockers=tuple(dict.fromkeys([
                *errors.values(),
                *(f"{item.label}: {item.message}" for item in items if item.status == "conflict"),
            ])),
            warnings=tuple(),
        )

    def generate(self, command: GenerateRequiredFormsCommand, recovery=None) -> RequiredFormsGenerateResult:
        """Generate and place Required forms after rechecking the preview context."""
        self._require_write_allowed(
            command.project_id,
            LifecycleWriteOperation.REQUIRED_FORMS_GENERATE,
        )
        total_start = perf_counter()
        timings: list[RequiredFormsTiming] = []
        preview_start = perf_counter()
        preview = self.preview(command.project_id, inspect_ordinary_targets=True)
        _append_timing(timings, "required_forms.preview", preview_start)
        validate_start = perf_counter()
        self._validate_context(command, preview)
        expected_target_keys = {item.key for item in command.expected_targets}
        selected_items = [item for item in preview.items if item.key in expected_target_keys]
        if not selected_items or all(item.status == "blocked" for item in selected_items):
            raise RequiredFormsConflictError(
                preview.blockers[0] if preview.blockers else "Required forms are blocked."
            )
        available_keys = {item.key for item in selected_items if item.action in {"generate", "update"}}
        confirmed_fee = None
        if "fee_form" in available_keys:
            confirmed_fee = self._require_confirmed_fee(command.project_id)
            self._validate_confirmed_fee_context(command, confirmed_fee)
        basic_information = self._basic_information.get_latest_confirmed(command.project_id)
        if available_keys & {"test_record", "fee_form", "customer_feedback_form"}:
            basic_information = self._require_basic_information(command.project_id)
            self._validate_basic_information_context(command, basic_information)
        _append_timing(timings, "required_forms.validate_context", validate_start)
        generated: list[RequiredFormsGenerateItem] = []
        warnings: list[str] = []
        final_placement_success_count = 0
        for item in sorted(
            preview.items,
            key=lambda preview_item: (
                REQUIRED_FORM_GENERATION_ORDER.get(preview_item.key, 99),
                preview_item.key,
            ),
        ):
            if item.key not in expected_target_keys:
                continue
            if item.target_path is None:
                continue
            if item.status == "blocked":
                if recovery is not None:
                    raise ProjectFolderOutputUnavailable(item.key, item.label, item.message)
                generated.append(_failed_item(item, "failed", item.message))
                continue
            if item.action == "conflict":
                generated.append(_failed_item(item, "conflict", item.message))
                continue
            if item.action == "skip":
                generated.append(
                    RequiredFormsGenerateItem(
                        key=item.key,
                        label=item.label,
                        target_path=item.target_path,
                        status="skipped",
                        source_path=None,
                        output_record_id=None,
                        message=item.message,
                    )
                )
                continue
            if item.action == "relink":
                try:
                    target_matches = (
                        item.target_path is not None
                        and item.existing_sha256 is not None
                        and (identity := _verified_regular_file(item.target_path)) is not None
                        and identity[0] == item.existing_sha256
                    )
                except OSError:
                    target_matches = False
                if not target_matches:
                    generated.append(_failed_item(item, "conflict", "Target changed before output record relink."))
                    continue
                try:
                    record = self._register_output(
                        command.project_id, item, item.source_context_signature,
                        expected_sha256=item.existing_sha256,
                    )
                except (OSError, RequiredFormsConflictError):
                    generated.append(_failed_item(
                        item, "conflict", "Target changed before output record relink."
                    ))
                    continue
                generated.append(RequiredFormsGenerateItem(
                    key=item.key, label=item.label, target_path=item.target_path,
                    status="linked", source_path=None,
                    output_record_id=str(getattr(record, "output_record_id", "")) or None,
                    message="Verified existing output record path was linked.",
                ))
                continue
            try:
                try:
                    source = self._source_for_item(
                        command=command,
                        item=item,
                        basic_information=basic_information,
                        confirmed_fee=confirmed_fee,
                        timings=timings,
                    )
                except RequiredFormsContextMismatchError:
                    raise
                except Exception as exc:
                    if recovery is not None:
                        # Only preparing the source is eligible for partial completion.
                        # Publication checks below remain fatal, even before an effect exists.
                        raise ProjectFolderOutputUnavailable(item.key, item.label, str(exc)) from exc
                    raise
                place_start = perf_counter()
                ordinary = item.output_kind in ENGINEER_MANAGED_OUTPUT_KINDS
                if recovery is not None:
                    registration = None
                    if not ordinary:
                        summary = self._outputs.get_status_summary(command.project_id)
                        registration = RegisterProjectOutputCommand(
                            project_id=command.project_id, output_kind=item.output_kind,
                            status=ProjectOutputStatus.CURRENT, source=ProjectOutputSource.SYSTEM_GENERATED,
                            output_path=str(item.target_path), draft_id=summary.active_draft_id,
                            output_sha256=compute_sha256(source), output_size_bytes=source.stat().st_size,
                            source_context_signature=item.source_context_signature,
                        )
                    recovery.publish_file(item.key, source, item.target_path, item.existing_sha256, registration)
                    status = "updated" if item.action == "update" else "generated"
                elif item.action == "update" and item.existing_sha256:
                    self._files.update_managed(
                        source,
                        item.target_path,
                        key=item.key,
                        expected_existing_sha256=item.existing_sha256,
                    )
                    status = "updated"
                else:
                    self._files.create_new(source, item.target_path, key=item.key)
                    status = "generated"
                _append_timing(timings, f"{item.key}.place", place_start)
            except RequiredFormsTargetChangedError as exc:
                generated.append(
                    _failed_item(item, "conflict", f"Target changed before update: {exc}")
                )
                return RequiredFormsGenerateResult(
                    project_id=command.project_id,
                    status="conflict",
                    official_project_folder_path=command.expected_official_project_folder_path,
                    items=tuple(generated),
                    warnings=tuple(warnings),
                    timings=_finish_timings(timings, total_start),
                )
            except OSError as exc:
                if recovery is not None:
                    raise
                generated.append(_failed_item(item, "failed", str(exc)))
                return RequiredFormsGenerateResult(
                    project_id=command.project_id,
                    status="partial" if final_placement_success_count > 0 else "blocked",
                    official_project_folder_path=command.expected_official_project_folder_path,
                    items=tuple(generated),
                    warnings=tuple(warnings),
                    timings=_finish_timings(timings, total_start),
                )
            output_record_id: str | None = None
            register_start = perf_counter()
            if not ordinary:
                try:
                    record = self._register_output(
                        command.project_id, item, item.source_context_signature
                    )
                    output_record_id = str(getattr(record, "output_record_id", "")) or None
                except (ProjectOutputRecordError, ProjectOutputRecordNotFoundError) as exc:
                    warnings.append(f"{item.label} was placed, but output tracking was not updated: {exc}")
                _append_timing(timings, f"{item.key}.register_output", register_start)
            final_placement_success_count += 1
            generated.append(
                RequiredFormsGenerateItem(
                    key=item.key,
                    label=item.label,
                    target_path=item.target_path,
                    status=status,
                    source_path=source,
                    output_record_id=output_record_id,
                    message="Placed in the Official project folder.",
                )
            )
        statuses = {item.status for item in generated}
        overall = "generated"
        if "failed" in statuses:
            overall = "partial" if final_placement_success_count > 0 else "blocked"
        elif "conflict" in statuses:
            overall = "partial" if final_placement_success_count > 0 else "conflict"
        return RequiredFormsGenerateResult(
            project_id=command.project_id,
            status=overall,
            official_project_folder_path=command.expected_official_project_folder_path,
            items=tuple(generated),
            warnings=tuple(warnings),
            timings=_finish_timings(timings, total_start),
        )

    def _preview_item(
        self,
        *,
        definition: tuple[str, str, ProjectOutputKind, str, str | None],
        workspace: OfficialWorkspaceRecord,
        owner_suffix: str | None,
        item_source_context: str,
        output_item: object | None,
        verified_relink: bool = False,
    ) -> RequiredFormPreviewItem:
        key, label, kind, pattern, relative_folder = definition
        target_path = _target_path(
            workspace,
            pattern,
            relative_folder,
            owner_suffix=owner_suffix if key == "customer_feedback_form" else None,
        )
        if not target_path.exists():
            return RequiredFormPreviewItem(
                key=key,
                label=label,
                target_path=target_path,
                status="ready",
                action="generate",
                message="Ready to generate.",
                output_kind=kind,
                source_context_signature=item_source_context,
            )
        if output_item is None:
            return _conflict_item(
                key, label, target_path, kind, source_context=item_source_context
            )
        if not verified_relink and Path(getattr(output_item, "output_path", None) or "") != target_path:
            return _conflict_item(
                key, label, target_path, kind,
                "The latest output record points to another location. Review both files before updating.",
                source_context=item_source_context
            )
        stored_sha = getattr(output_item, "output_sha256", None)
        if not stored_sha:
            return _conflict_item(
                key, label, target_path, kind,
                "The output record has no file fingerprint. Existing contents cannot be verified; review before updating.",
                source_context=item_source_context)
        target_identity = _verified_regular_file(target_path)
        if target_identity is None or target_identity[0] != stored_sha:
            return _conflict_item(
                key,
                label,
                target_path,
                kind,
                "Target was changed outside ConnLab.",
                source_context=item_source_context,
            )
        stored_context = getattr(output_item, "source_context_signature", None)
        action = ("relink" if verified_relink else "skip") if stored_context == item_source_context else "update"
        status = "current" if action == "skip" else "ready"
        return RequiredFormPreviewItem(
            key=key,
            label=label,
            target_path=target_path,
            status=status,
            action=action,
            message=(
                "Current."
                if action == "skip"
                else "Existing ConnLab-generated file can be safely updated."
            ),
            output_kind=kind,
            existing_sha256=stored_sha,
            source_context_signature=item_source_context,
        )

    def _validate_context(
        self,
        command: GenerateRequiredFormsCommand,
        preview: RequiredFormsPreview,
    ) -> None:
        expected_targets = {item.key: item.target_path for item in command.expected_targets}
        current_targets = {
            item.key: item.target_path
            for item in preview.items
            if item.action in {"generate", "update"}
        }
        all_current_targets = {item.key: item.target_path for item in preview.items}
        expected_keys = set(expected_targets)
        test_record_context = next(
            (target.source_context_signature for target in command.expected_targets if target.key == "test_record"),
            None,
        )
        if test_record_context is not None and not any(
            item.key == "test_record" and item.source_context_signature == test_record_context
            for item in preview.items
        ):
            raise RequiredFormsContextMismatchError("Test Record inputs changed after preview. Refresh Required Forms.")
        expected_paths_match = all(
            all_current_targets.get(key) == path for key, path in expected_targets.items()
        )
        target_context_matches = (
            expected_targets == current_targets or expected_targets == all_current_targets
            or (expected_paths_match and expected_keys.issubset(all_current_targets.keys()))
        )
        if (
            preview.official_project_folder_path != command.expected_official_project_folder_path
            or (expected_keys & {"test_record", "test_status", "fee_form"}
                and (preview.confirmed_matrix_id, preview.confirmed_revision)
                != (command.expected_confirmed_matrix_id, command.expected_confirmed_revision))
            or (expected_keys & {"test_record", "fee_form", "customer_feedback_form"}
                and (preview.confirmed_basic_information_version,
                     preview.confirmed_basic_information_source_signature_hash)
                != (command.expected_confirmed_basic_information_version,
                    command.expected_confirmed_basic_information_source_signature_hash))
            or ("customer_feedback_form" in expected_keys
                and preview.customer_feedback_template_path != command.expected_customer_feedback_template_path)
            or not target_context_matches
        ):
            raise RequiredFormsContextMismatchError("Required forms preview is stale.")

    def _require_write_allowed(
        self,
        project_id: str,
        operation: LifecycleWriteOperation,
    ) -> None:
        if self._lifecycle_write_guard is not None:
            self._lifecycle_write_guard.require_write_allowed(project_id, operation)

    def _register_output(
        self,
        project_id: str,
        item: RequiredFormPreviewItem,
        source_context: str | None,
        *,
        expected_sha256: str | None = None,
    ) -> object:
        if item.target_path is None:
            raise RequiredFormsConflictError("Cannot register a missing target path.")
        verified = (
            _verified_regular_file(item.target_path)
            if expected_sha256 is not None else None
        )
        if expected_sha256 is not None and (
            verified is None or verified[0] != expected_sha256
        ):
            raise RequiredFormsConflictError("Target changed before output record relink.")
        summary = self._outputs.get_status_summary(project_id)
        active_draft_id = getattr(summary, "active_draft_id", None)
        return self._outputs.register_output(
            RegisterProjectOutputCommand(
                project_id=project_id,
                output_kind=item.output_kind,
                status=ProjectOutputStatus.CURRENT,
                source=ProjectOutputSource.SYSTEM_GENERATED,
                output_path=str(item.target_path),
                draft_id=active_draft_id,
                output_sha256=verified[0] if verified else compute_sha256(item.target_path),
                output_size_bytes=verified[1] if verified else item.target_path.stat().st_size,
                source_context_signature=source_context,
            )
        )

    def _require_basic_information(
        self, project_id: str
    ) -> ConfirmedBasicInformationSnapshot:
        """Return confirmed Basic Information or raise a generation conflict."""
        snapshot = self._basic_information.get_latest_confirmed(project_id)
        if snapshot is None:
            raise RequiredFormsConflictError(
                "Confirm Basic Information before generating Project Folder outputs."
            )
        return snapshot

    def _require_confirmed_fee(self, project_id: str) -> object:
        """Return the current confirmed Fee version or raise a generation conflict."""
        fee_result = self._fees.get_latest(project_id)
        if getattr(fee_result, "status", None) != "current":
            raise RequiredFormsConflictError(
                "Confirm Fee before generating Required forms."
            )
        fee = getattr(fee_result, "latest_confirmed_fee", None)
        if fee is None:
            raise RequiredFormsConflictError("Confirmed Fee is missing.")
        return fee

    def _validate_confirmed_fee_context(
        self,
        command: GenerateRequiredFormsCommand,
        fee: object,
    ) -> None:
        """Ensure generation uses the same confirmed Fee snapshot as preview."""
        if (
            _fee_id(fee) != command.expected_confirmed_fee_id
            or _fee_revision(fee) != command.expected_confirmed_fee_revision
            or str(getattr(fee, "pricing_draft_edit_id"))
            != command.expected_confirmed_fee_pricing_draft_edit_id
        ):
            raise RequiredFormsContextMismatchError("Required forms preview is stale.")

    def _validate_basic_information_context(
        self,
        command: GenerateRequiredFormsCommand,
        snapshot: ConfirmedBasicInformationSnapshot,
    ) -> None:
        """Ensure generation uses the same Basic Information snapshot as preview."""
        if (
            snapshot.version != command.expected_confirmed_basic_information_version
            or snapshot.source_signature_hash
            != command.expected_confirmed_basic_information_source_signature_hash
        ):
            raise RequiredFormsContextMismatchError("Required forms preview is stale.")

    def _source_for_item(
        self,
        *,
        command: GenerateRequiredFormsCommand,
        item: RequiredFormPreviewItem,
        basic_information: ConfirmedBasicInformationSnapshot | None,
        confirmed_fee: object,
        timings: list[RequiredFormsTiming],
    ) -> Path:
        """Generate a staging source from this operation's confirmed inputs."""
        generate_start = perf_counter()
        test_record_input = (
            self._test_record_input(command.project_id, item) if item.key == "test_record" else None
        )
        source = self._generator.generate(
            project_id=command.project_id,
            key=item.key,
            target_name=item.target_path.name if item.target_path else item.key,
            basic_information=basic_information,
            confirmed_fee=confirmed_fee,
            test_record_input=test_record_input,
        )
        if test_record_input is not None:
            try:
                self._test_record_input(command.project_id, item, approved=test_record_input)
            except RequiredFormsContextMismatchError:
                source.unlink(missing_ok=True)
                raise
        _append_timing(timings, f"{item.key}.generate", generate_start)
        return source

    def _test_record_input(
        self, project_id: str, item: RequiredFormPreviewItem, *, approved: RequiredFormsTestRecordInput | None = None,
    ) -> RequiredFormsTestRecordInput:
        message = "Test Record inputs changed after preview. Refresh Required Forms."
        try:
            matrix = self._matrices.get_active_snapshot(project_id)
            basic = self._basic_information.get_latest_confirmed(project_id)
            inputs = self._file_context_reader.test_record_input(project_id)
        except (ValueError, LookupError, OSError) as exc:
            raise RequiredFormsContextMismatchError(message) from exc
        if matrix is None or basic is None:
            raise RequiredFormsContextMismatchError(message)
        current = _test_record_context_signature(matrix, basic, inputs.context_signature)
        if current != item.source_context_signature or (approved is not None and inputs != approved):
            raise RequiredFormsContextMismatchError(message)
        return inputs


def compute_sha256(path: Path) -> str:
    """Return the SHA-256 digest for one file."""
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verified_regular_file(path: Path) -> tuple[str, int] | None:
    """Hash a non-redirected file while checking its opened filesystem identity."""
    for component in (path, *path.parents):
        try:
            entry = os.lstat(component)
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(entry.st_mode) or getattr(entry, "st_file_attributes", 0) & 0x400:
            return None
    try:
        before = os.lstat(path)
        if not stat.S_ISREG(before.st_mode):
            return None
        digest = sha256()
        with path.open("rb") as handle:
            opened = os.fstat(handle.fileno())
            if (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino):
                return None
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
            after = os.lstat(path)
            if (opened.st_dev, opened.st_ino) != (after.st_dev, after.st_ino):
                return None
            return digest.hexdigest(), opened.st_size
    except FileNotFoundError:
        return None


def _append_timing(
    timings: list[RequiredFormsTiming], label: str, start: float
) -> None:
    """Append one elapsed timing entry."""
    timings.append(RequiredFormsTiming(label=label, elapsed_ms=_elapsed_ms(start)))


def _finish_timings(
    timings: list[RequiredFormsTiming], total_start: float
) -> tuple[RequiredFormsTiming, ...]:
    """Append total elapsed timing and return immutable entries."""
    return tuple(
        [
            *timings,
            RequiredFormsTiming(
                label="required_forms.total",
                elapsed_ms=_elapsed_ms(total_start),
            ),
        ]
    )


def _elapsed_ms(start: float) -> int:
    return int(round((perf_counter() - start) * 1000))


def _target_path(
    workspace: OfficialWorkspaceRecord,
    pattern: str,
    relative_folder: str | None,
    *,
    owner_suffix: str | None = None,
) -> Path:
    dl = _safe_name(workspace.dl_number)
    owner = f"_{_safe_name(owner_suffix)}" if owner_suffix else ""
    folder = (
        workspace.official_folder_path / relative_folder
        if relative_folder
        else workspace.official_folder_path
    )
    return folder / pattern.format(dl=dl, owner=owner)


def _safe_name(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in {"-", " "} else " " for ch in value).strip(" .")


def _owner_suffix(
    forms: list[ApplicationForm],
    basic_information: ConfirmedBasicInformationSnapshot,
) -> str | None:
    """Return the Project Leader suffix for Customer Feedback file names."""
    project_leader = basic_information.values.get("project_leader", "").strip() if basic_information else ""
    if project_leader:
        return project_leader
    form = forms[-1] if forms else None
    if form is None:
        return None
    text = (form.assigned_personnel or "").strip()
    return text or None


def _source_context_signature(
    matrix: object,
    fee: object,
    basic_information: ConfirmedBasicInformationSnapshot,
    fee_template_context: str,
) -> str:
    return (
        f"matrix:{_matrix_id(matrix)}@{_matrix_revision(matrix)}"
        f"|fee:{_fee_id(fee)}@{_fee_revision(fee)}"
        f"|pricing:{getattr(fee, 'pricing_draft_edit_id')}"
        f"|{basic_information.context_signature}"
        f"|{fee_template_context}"
        "|fee-output:matrix_basic_with_basic_information"
    )


def _test_record_context_signature(
    matrix: object, basic: ConfirmedBasicInformationSnapshot, input_context: str,
) -> str:
    return f"test-record:v2|matrix:{_matrix_id(matrix)}@{_matrix_revision(matrix)}|{basic.context_signature}|{input_context}"


def _test_status_source_context_signature(matrix: object) -> str:
    """Return the Matrix-only freshness identity for Test Status output."""
    return f"test-status:matrix:{_matrix_id(matrix)}@{_matrix_revision(matrix)}|layout:v1"


def _matrix_id(matrix: object) -> str:
    version = getattr(matrix, "version", matrix)
    return str(getattr(version, "confirmed_matrix_id"))


def _matrix_revision(matrix: object) -> int:
    version = getattr(matrix, "version", matrix)
    return int(getattr(version, "confirmed_revision", getattr(version, "revision", 0)))


def _fee_id(fee: object) -> str:
    return str(getattr(fee, "confirmed_fee_id"))


def _fee_revision(fee: object) -> int:
    return int(getattr(fee, "confirmed_fee_revision", getattr(fee, "revision", 0)))


def _blocked_preview(project_id: str, message: str) -> RequiredFormsPreview:
    return RequiredFormsPreview(
        project_id=project_id,
        status="blocked",
        official_project_folder_path=None,
        confirmed_matrix_id=None,
        confirmed_revision=None,
        confirmed_fee_id=None,
        confirmed_fee_revision=None,
        confirmed_fee_pricing_draft_edit_id=None,
        confirmed_basic_information_version=None,
        confirmed_basic_information_source_signature_hash=None,
        customer_feedback_template_path=None,
        source_context_signature=None,
        items=tuple(),
        blockers=(message,),
        warnings=tuple(),
    )


def _conflict_item(
    key: str,
    label: str,
    target_path: Path,
    kind: ProjectOutputKind,
    message: str = "Existing file is not a safe ConnLab-managed target.",
    *,
    source_context: str | None = None,
) -> RequiredFormPreviewItem:
    return RequiredFormPreviewItem(
        key=key,
        label=label,
        target_path=target_path,
        status="conflict",
        action="conflict",
        message=message,
        output_kind=kind,
        source_context_signature=source_context,
    )


def _failed_item(
    item: RequiredFormPreviewItem,
    status: str,
    message: str,
) -> RequiredFormsGenerateItem:
    return RequiredFormsGenerateItem(
        key=item.key,
        label=item.label,
        target_path=item.target_path or Path("."),
        status=status,
        source_path=None,
        output_record_id=None,
        message=message,
    )
