"""Application service for intake upload and precheck workflows."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from datetime import date
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from backend.domain import (
    ApplicationForm,
    FileAsset,
    FileAssetType,
    LtrStatus,
    PrecheckIssue,
    PrecheckResult,
    Project,
    SampleInfo,
)
from backend.application.intake_mappers import (
    from_application_form,
    to_application_form,
    to_sample_infos,
    with_persistent_ids,
)
from backend.infrastructure.files.recoverable_output_publisher import require_safe_output_path
from backend.infrastructure.office.application_original import parse_original
from backend.modules.intake import ParsedApplicationForm
from backend.modules.precheck import PrecheckEngine
from backend.shared.config import Settings


_MAX_REQUEST_BYTES = 64 * 1024 * 1024
logger = logging.getLogger(__name__)


class IntakeNotFoundError(LookupError):
    """Raised when a workflow record cannot be found."""


class ProjectRepositoryPort(Protocol):
    """Project repository operations required by the intake service."""

    def get(self, project_id: str) -> Project | None:
        """Return a project by ID."""


class ApplicationFormRepositoryPort(Protocol):
    """Application form repository operations required by the intake service."""

    def list_by_project(self, project_id: str) -> list[ApplicationForm]: ...

    def create_with_samples(
        self,
        form: ApplicationForm,
        samples: tuple[SampleInfo, ...],
    ) -> ApplicationForm:
        """Persist an application form with samples."""

    def get(self, form_id: str) -> ApplicationForm | None:
        """Return an application form by ID."""


class SampleInfoRepositoryPort(Protocol):
    """Sample repository operations required by the intake service."""

    def list_by_project(self, project_id: str) -> list[SampleInfo]:
        """Return samples for a project."""


class FileAssetRepositoryPort(Protocol):
    """File asset repository operations required by the intake service."""

    def create(self, asset: FileAsset) -> FileAsset:
        """Persist a file asset."""

    def get(self, asset_id: str) -> FileAsset | None:
        """Return a file asset by ID."""

    def list_by_project(self, project_id: str) -> list[FileAsset]:
        """Return registered file assets for a project."""


class PrecheckResultRepositoryPort(Protocol):
    """Precheck repository operations required by the intake service."""

    def create(self, result: PrecheckResult) -> PrecheckResult:
        """Persist a precheck result."""

    def latest_by_project(self, project_id: str) -> PrecheckResult | None:
        """Return latest precheck for a project."""

    def resolve_issue(self, issue_id: str) -> PrecheckIssue | None:
        """Resolve an issue by ID."""


@dataclass(frozen=True, slots=True)
class ParsedFormRecord:
    """Persisted parsed form and sample rows returned by intake upload."""

    form: ApplicationForm
    samples: tuple[SampleInfo, ...]
    asset: FileAsset


class IntakePrecheckService:
    """Coordinate application-form upload, parsing, persistence, and precheck."""

    def __init__(
        self,
        project_repository: ProjectRepositoryPort,
        form_repository: ApplicationFormRepositoryPort,
        sample_repository: SampleInfoRepositoryPort,
        file_asset_repository: FileAssetRepositoryPort,
        precheck_repository: PrecheckResultRepositoryPort,
        settings: Settings,
        ltr_repository=None,
        revision_check: Callable[[str | None, str | None], str | None] | None = None,
    ) -> None:
        """Create an intake/precheck service with storage dependencies."""
        self._projects = project_repository
        self._ltrs = ltr_repository
        self._forms = form_repository
        self._samples = sample_repository
        self._assets = file_asset_repository
        self._prechecks = precheck_repository
        self._settings = settings
        self._engine = PrecheckEngine()
        self._revision_check = revision_check

    def upload_application_form(
        self,
        project_id: str,
        filename: str,
        source,
    ) -> ParsedFormRecord:
        """Save, parse, and persist an uploaded application form."""
        project = self._get_project(project_id)
        if self._forms.list_by_project(project_id):
            raise ValueError("This project already has application data. Use the project Application Form review to update its working file.")
        if Path(filename).suffix.casefold() != ".docx":
            raise ValueError("Choose a DOCX Application Form.")
        data = source.read(_MAX_REQUEST_BYTES + 1)
        if len(data) > _MAX_REQUEST_BYTES:
            raise ValueError("The Application Form exceeds the 64 MB import limit.")
        digest = sha256(data).hexdigest()
        parsed = parse_original(data, digest)
        if (parsed.form_no or "").strip().upper() != "E-3718":
            raise ValueError("Choose an E-3718 Application Form.")
        number = (parsed.lab_test_request_number or "").strip().upper()
        numbers = {row.ltr_number.strip().upper() for row in self._ltrs.list_by_project(project_id)
                   if row.is_current_owner and row.status == LtrStatus.REGISTERED} if self._ltrs else set()
        if len(numbers) > 1 or (number and numbers and number not in numbers):
            raise ValueError("The LTR in the selected document does not match this project.")
        form_id = uuid4().hex
        form = to_application_form(form_id, project.project_id, parsed)
        samples = to_sample_infos(project.project_id, parsed.samples, source_form_id=form_id)
        target_path = self._upload_path(project.project_id, form_id, filename)
        asset = FileAsset(
            asset_id=form_id,
            project_id=project.project_id,
            asset_type=FileAssetType.APPLICATION_FORM,
            path=target_path,
            original_name=_safe_filename(filename),
            source_role="selected_application_form",
            sha256=digest,
            registered_on=date.today(),
        )
        created = False
        try:
            with target_path.open("xb") as target:
                created = True
                target.write(data)
            self._forms.create_with_samples(form, samples)
            self._assets.create(asset)
        except Exception:
            if created:
                try:
                    target_path.unlink(missing_ok=True)
                except OSError as exc:
                    logger.warning("Could not clean up a rejected Application Form upload (%s).", type(exc).__name__)
            raise
        return ParsedFormRecord(form=form, samples=samples, asset=asset)

    def run_precheck(self, application_form_id: str) -> PrecheckResult:
        """Run and persist deterministic precheck for an application form."""
        form = self._forms.get(application_form_id)
        if form is None:
            raise IntakeNotFoundError(f"Application form not found: {application_form_id}")
        parsed = self._load_parsed_form(form)
        result = self._engine.run(
            parsed,
            registered_attachments=self._registered_supporting_attachments(form.project_id),
            revision_warning=self._revision_check(parsed.form_no, parsed.form_rev) if self._revision_check else None,
        )
        persisted = with_persistent_ids(result, application_form_id)
        return self._prechecks.create(persisted)

    def latest_precheck(self, project_id: str) -> PrecheckResult:
        """Return the latest precheck result for a project."""
        self._get_project(project_id)
        result = self._prechecks.latest_by_project(project_id)
        if result is None:
            raise IntakeNotFoundError(f"No precheck result found for project: {project_id}")
        return result

    def resolve_issue(self, issue_id: str) -> PrecheckIssue:
        """Resolve a precheck issue."""
        issue = self._prechecks.resolve_issue(issue_id)
        if issue is None:
            raise IntakeNotFoundError(f"Precheck issue not found: {issue_id}")
        return issue

    def _get_project(self, project_id: str) -> Project:
        """Load a project or raise a workflow-level not-found error."""
        project = self._projects.get(project_id)
        if project is None:
            raise IntakeNotFoundError(f"Project not found: {project_id}")
        return project

    def _upload_path(self, project_id: str, form_id: str, filename: str) -> Path:
        """Return an owned path for the uploaded original once it has been validated."""
        safe_name = _safe_filename(filename)
        target_path = self._settings.data_dir / "projects" / project_id / "assets" / f"{form_id}_{safe_name}"
        require_safe_output_path(target_path)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        return target_path

    def _load_parsed_form(self, form: ApplicationForm) -> ParsedApplicationForm:
        """Evaluate the saved application data without reopening a Word file."""
        samples = self._samples.list_by_project(form.project_id)
        return from_application_form(form, [row for row in samples if row.source_form_id in (None, form.form_id)])

    def _registered_supporting_attachments(self, project_id: str) -> tuple[str, ...]:
        """Return project attachments that can satisfy attachment references."""
        return tuple(
            asset.original_name or asset.path.name
            for asset in self._assets.list_by_project(project_id)
            if asset.asset_type is not FileAssetType.APPLICATION_FORM
        )


def _safe_filename(filename: str) -> str:
    """Return a conservative filename safe for local storage."""
    return Path(filename).name.replace("/", "_").replace("\\", "_") or "application.docx"
