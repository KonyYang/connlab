"""Coordinate Internal Report draft revisions and LLCR synchronization."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re
from typing import Callable, Protocol
from uuid import uuid4

from backend.application.test_report_draft_service import (
    GenerateTestReportDraftCommand,
    TestReportDraftService,
)
from backend.domain.result_dataset_models import (
    ReportDraftRevision,
    ResultDatasetRevision,
)


class ReportWorkspaceError(ValueError):
    """Raised when a report revision cannot be created safely."""


class ReportRevisionStore(Protocol):
    def next_report_revision(self, project_id: str) -> int: ...
    def create_report_revision(self, revision: ReportDraftRevision) -> ReportDraftRevision: ...
    def latest_report_revision(self, project_id: str) -> ReportDraftRevision | None: ...
    def list_report_revisions(self, project_id: str) -> tuple[ReportDraftRevision, ...]: ...
    def get_report_revision(self, report_revision_id: str) -> ReportDraftRevision | None: ...
    def get_dataset(self, dataset_id: str) -> ResultDatasetRevision | None: ...
    def list_datasets(self, project_id: str) -> tuple[ResultDatasetRevision, ...]: ...
    def commit(self) -> None: ...
    def rollback(self) -> None: ...


class OfficialWorkspaceStore(Protocol):
    def get_by_project(self, project_id: str): ...


class LlcrReportWriter(Protocol):
    def synchronize_llcr_results(
        self,
        *,
        source_path: Path,
        output_path: Path,
        dataset: ResultDatasetRevision,
    ) -> Path: ...


class CustomerReportWriter(Protocol):
    def generate_customer_report(
        self,
        *,
        source_path: Path,
        template_path: Path,
        output_path: Path,
    ) -> Path: ...


@dataclass(frozen=True, slots=True)
class GenerateInitialReportCommand:
    project_id: str
    template_path: Path
    output_dir: Path
    created_by: str


@dataclass(frozen=True, slots=True)
class GenerateLlcrReportCommand:
    project_id: str
    dataset_id: str
    output_dir: Path
    created_by: str
    template_path: Path | None = None


@dataclass(frozen=True, slots=True)
class GenerateCustomerReportCommand:
    project_id: str
    report_revision_id: str
    template_path: Path
    output_dir: Path


@dataclass(frozen=True, slots=True)
class CustomerReportDraftGenerationResult:
    source_report_revision_id: str
    file_name: str
    file_path: str


@dataclass(frozen=True, slots=True)
class ReportWorkspaceState:
    project_id: str
    basic_information_status: str
    confirmed_basic_information_version: int | None
    active_confirmed_matrix_id: str | None
    active_confirmed_matrix_revision: int | None
    datasets: tuple[ResultDatasetRevision, ...]
    report_revisions: tuple[ReportDraftRevision, ...]
    latest_report_revision: ReportDraftRevision | None


class ReportWorkspaceService:
    """Deep module for append-only report draft history."""

    def __init__(
        self,
        *,
        repository: ReportRevisionStore,
        initial_report_service: TestReportDraftService,
        llcr_writer: LlcrReportWriter,
        customer_report_writer: CustomerReportWriter | None = None,
        clock: Callable[[], str],
        id_factory: Callable[[], str] = lambda: uuid4().hex,
        basic_information_reader=None,
        confirmed_matrix_store=None,
        official_workspace_store: OfficialWorkspaceStore | None = None,
        current_report_reader: Callable[[str], object] | None = None,
        archive_revision_location: Callable[[str, Path, Path], None] | None = None,
        llcr_retest_issue: Callable[[ResultDatasetRevision], str | None] = lambda dataset: None,
    ) -> None:
        self._repository = repository
        self._initial = initial_report_service
        self._writer = llcr_writer
        self._customer_writer = customer_report_writer
        self._clock = clock
        self._ids = id_factory
        self._basic_information = basic_information_reader
        self._confirmed_matrix = confirmed_matrix_store
        self._official_workspaces = official_workspace_store
        self._current_report_reader = current_report_reader
        self._archive_revision_location = archive_revision_location
        self._llcr_retest_issue = llcr_retest_issue

    def get_state(self, project_id: str) -> ReportWorkspaceState:
        reports = self._repository.list_report_revisions(project_id)
        basic_information = (
            self._basic_information.get_latest_confirmed(project_id)
            if self._basic_information is not None
            else None
        )
        matrix = (
            self._confirmed_matrix.get_active_by_project(project_id)
            if self._confirmed_matrix is not None
            else None
        )
        return ReportWorkspaceState(
            project_id=project_id,
            basic_information_status="confirmed" if basic_information is not None else "missing",
            confirmed_basic_information_version=(
                basic_information.version if basic_information is not None else None
            ),
            active_confirmed_matrix_id=(
                matrix.version.confirmed_matrix_id if matrix is not None else None
            ),
            active_confirmed_matrix_revision=(
                matrix.version.confirmed_revision if matrix is not None else None
            ),
            datasets=self._repository.list_datasets(project_id),
            report_revisions=reports,
            latest_report_revision=reports[-1] if reports else None,
        )

    def get_report_revision(
        self,
        project_id: str,
        report_revision_id: str,
    ) -> ReportDraftRevision:
        revision = self._repository.get_report_revision(report_revision_id)
        if revision is None or revision.project_id != project_id:
            raise LookupError("Report draft revision not found.")
        if not Path(revision.file_path).is_file():
            raise FileNotFoundError("Report draft revision file is missing.")
        return revision

    def generate_initial(
        self,
        command: GenerateInitialReportCommand,
    ) -> ReportDraftRevision:
        self._require_initial_report_slot(command.project_id)
        generated = self._initial.generate(
            self._initial_generation_command(
                project_id=command.project_id,
                template_path=command.template_path,
                managed_output_dir=command.output_dir,
            )
        )
        path = Path(generated.output_path)
        try:
            revision = self._build_report_revision(
                project_id=command.project_id, path=path,
                confirmed_matrix_id=generated.confirmed_matrix_id,
                dataset_id=None, base_report_id=None, created_by=command.created_by,
            )
            created = self._repository.create_report_revision(revision)
            self._repository.commit()
            return created
        except Exception:
            self._repository.rollback()
            path.unlink(missing_ok=True)
            raise

    def register_generated_report(
        self, *, project_id: str, path: Path, confirmed_matrix_id: str,
        created_by: str, previous_path: Path | None, archive_path: Path | None,
    ) -> ReportDraftRevision:
        """Commit new report metadata while the publication gateway retains rollback."""
        try:
            if previous_path is not None and archive_path is not None and self._archive_revision_location is not None:
                self._archive_revision_location(project_id, previous_path, archive_path)
            revision = self._build_report_revision(
                project_id=project_id, path=path, confirmed_matrix_id=confirmed_matrix_id,
                dataset_id=None, base_report_id=None, created_by=created_by,
            )
            created = self._repository.create_report_revision(revision)
            self._repository.commit()
            return created
        except Exception:
            self._repository.rollback()
            raise

    def generate_customer_report(
        self,
        command: GenerateCustomerReportCommand,
    ) -> CustomerReportDraftGenerationResult:
        """Generate a transient customer-facing draft from one internal revision."""
        if self._customer_writer is None:
            raise ReportWorkspaceError("Customer report generation is not configured.")
        source_revision = self.get_report_revision(
            command.project_id,
            command.report_revision_id,
        )
        source_path = Path(source_revision.file_path)
        template_path = Path(command.template_path)
        if template_path.suffix.lower() != ".docx":
            raise ReportWorkspaceError("Only .docx customer report templates are supported.")
        if not template_path.is_file():
            raise ReportWorkspaceError("Customer report template file is missing.")

        project_dir = Path(command.output_dir) / _safe_component(command.project_id)
        project_dir.mkdir(parents=True, exist_ok=True)
        download_name = _customer_report_file_name(source_revision.file_name)
        # The API creates an isolated request directory, so the physical file can
        # stay short even when the user-facing report name is long. Word COM still
        # fails on traditional MAX_PATH-sized paths on supported lab machines.
        output_path = _reserve_path(project_dir / "customer-report.docx")
        try:
            written = self._customer_writer.generate_customer_report(
                source_path=source_path,
                template_path=template_path,
                output_path=output_path,
            )
        except Exception as exc:
            output_path.unlink(missing_ok=True)
            if isinstance(exc, ReportWorkspaceError):
                raise
            raise ReportWorkspaceError(str(exc)) from exc
        if Path(written) != output_path or not output_path.is_file():
            output_path.unlink(missing_ok=True)
            raise ReportWorkspaceError(
                "Customer report writer did not produce the reserved draft."
            )
        return CustomerReportDraftGenerationResult(
            source_report_revision_id=source_revision.report_revision_id,
            file_name=download_name,
            file_path=str(output_path),
        )

    def generate_llcr_report(
        self,
        command: GenerateLlcrReportCommand,
    ) -> ReportDraftRevision:
        dataset = self._repository.get_dataset(command.dataset_id)
        if dataset is None or dataset.project_id != command.project_id:
            raise ReportWorkspaceError("Confirmed LLCR ResultDataset revision not found.")
        if self._confirmed_matrix is not None:
            active_matrix = self._confirmed_matrix.get_active_by_project(command.project_id)
            if active_matrix is None or (
                active_matrix.version.confirmed_matrix_id != dataset.confirmed_matrix_id
                or active_matrix.version.confirmed_revision != dataset.confirmed_matrix_revision
            ):
                raise ReportWorkspaceError(
                    "The LLCR dataset is stale for the Active Confirmed Matrix."
                )
            from backend.application.matrix_result_intent import llcr_dataset_issue
            if issue := llcr_dataset_issue(active_matrix, dataset):
                raise ReportWorkspaceError(issue)
        if issue := self._llcr_retest_issue(dataset):
            raise ReportWorkspaceError(issue)
        latest = self._repository.latest_report_revision(command.project_id)
        generated_initial_path: Path | None = None
        target: Path | None = None
        try:
            if latest is None:
                if command.template_path is None:
                    raise ReportWorkspaceError("Generate an initial report draft first.")
                latest, generated_initial_path = self._generate_initial_uncommitted(command)
            if latest.confirmed_matrix_id != dataset.confirmed_matrix_id:
                raise ReportWorkspaceError(
                    "The LLCR dataset and latest report use different Confirmed Matrix revisions."
                )
            source = Path(latest.file_path)
            if not source.is_file():
                raise ReportWorkspaceError("Latest report draft file is missing.")
            revision_number = self._repository.next_report_revision(command.project_id)
            folder = Path(command.output_dir) / _safe_component(command.project_id)
            folder.mkdir(parents=True, exist_ok=True)
            target = _reserve_path(
                folder / f"{source.stem} (LLCR Sync {revision_number}){source.suffix}"
            )
            written = self._writer.synchronize_llcr_results(
                source_path=source,
                output_path=target,
                dataset=dataset,
            )
            if Path(written) != target or not target.is_file():
                raise ReportWorkspaceError("LLCR report writer did not produce the reserved draft.")
            revision = self._build_report_revision(
                project_id=command.project_id,
                path=target,
                confirmed_matrix_id=dataset.confirmed_matrix_id,
                dataset_id=dataset.dataset_id,
                base_report_id=latest.report_revision_id,
                created_by=command.created_by,
                revision=revision_number,
            )
            created = self._repository.create_report_revision(revision)
            self._repository.commit()
            return created
        except Exception:
            self._repository.rollback()
            if target is not None:
                target.unlink(missing_ok=True)
            if generated_initial_path is not None:
                generated_initial_path.unlink(missing_ok=True)
            raise

    def _generate_initial_uncommitted(
        self,
        command: GenerateLlcrReportCommand,
    ) -> tuple[ReportDraftRevision, Path]:
        self._require_initial_report_slot(command.project_id)
        generated = self._initial.generate(
            self._initial_generation_command(
                project_id=command.project_id,
                template_path=command.template_path,
                managed_output_dir=command.output_dir,
            )
        )
        path = Path(generated.output_path)
        try:
            revision = self._build_report_revision(
                project_id=command.project_id,
                path=path,
                confirmed_matrix_id=generated.confirmed_matrix_id,
                dataset_id=None,
                base_report_id=None,
                created_by=command.created_by,
            )
            return self._repository.create_report_revision(revision), path
        except Exception:
            path.unlink(missing_ok=True)
            raise

    def _require_initial_report_slot(self, project_id: str) -> None:
        if self._current_report_reader is not None:
            current = self._current_report_reader(project_id)
            if current.status != "missing":
                raise ReportWorkspaceError("A current Internal Report already exists or is ambiguous. Use Generate Internal Report and explicitly Archive and regenerate after resolving any conflict.")

    def _initial_generation_command(
        self,
        *,
        project_id: str,
        template_path: Path,
        managed_output_dir: Path,
    ) -> GenerateTestReportDraftCommand:
        workspace = (
            self._official_workspaces.get_by_project(project_id)
            if self._official_workspaces is not None
            else None
        )
        official_folder = (
            Path(workspace.official_folder_path) if workspace is not None else None
        )
        if official_folder is not None and official_folder.is_dir():
            return GenerateTestReportDraftCommand(
                project_id=project_id,
                template_path=template_path,
                output_dir=official_folder,
                publication_mode="official_current",
            )
        return GenerateTestReportDraftCommand(
            project_id=project_id,
            template_path=template_path,
            output_dir=managed_output_dir,
        )

    def _build_report_revision(
        self,
        *,
        project_id: str,
        path: Path,
        confirmed_matrix_id: str,
        dataset_id: str | None,
        base_report_id: str | None,
        created_by: str,
        revision: int | None = None,
    ) -> ReportDraftRevision:
        content = path.read_bytes()
        return ReportDraftRevision(
            report_revision_id=f"report-draft-{self._ids()}",
            project_id=project_id,
            revision=revision or self._repository.next_report_revision(project_id),
            file_name=path.name,
            file_path=str(path),
            file_sha256=sha256(content).hexdigest(),
            size_bytes=len(content),
            confirmed_matrix_id=confirmed_matrix_id,
            result_dataset_id=dataset_id,
            base_report_revision_id=base_report_id,
            created_at=self._clock(),
            created_by=created_by.strip() or "Lab User",
        )


def _safe_component(value: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip()).strip("._")
    return safe or "project"


def _customer_report_file_name(source_name: str) -> str:
    source = Path(source_name)
    stem = source.stem
    first, separator, remainder = stem.partition(" ")
    if not first.upper().endswith("-CR"):
        first = f"{first}-CR"
    customer_stem = first + (separator + remainder if separator else "")
    if not re.search(r"REPORT_CUSTOMER_REV", customer_stem, flags=re.IGNORECASE):
        customer_stem, count = re.subn(
            r"REPORT_REV",
            "Report_Customer_Rev",
            customer_stem,
            count=1,
            flags=re.IGNORECASE,
        )
        if count == 0:
            customer_stem = f"{customer_stem}_Customer"
    return f"{customer_stem}.docx"


def _reserve_path(path: Path) -> Path:
    if not path.exists():
        return path
    for suffix in range(2, 10_000):
        candidate = path.with_name(f"{path.stem} ({suffix}){path.suffix}")
        if not candidate.exists():
            return candidate
    raise ReportWorkspaceError("Unable to reserve a non-overwriting report draft name.")
