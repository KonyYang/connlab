"""Create non-overwriting internal test-report drafts from confirmed authority."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import os
import logging
from pathlib import Path
import re
from typing import Callable, Literal, Protocol

from backend.application.confirmed_matrix_test_record_preview_service import (
    BuildConfirmedMatrixTestRecordPreviewCommand,
    ConfirmedMatrixTestRecordPreviewGroup,
    ConfirmedMatrixTestRecordPreviewNotFoundError,
    ConfirmedMatrixTestRecordPreviewService,
)
from backend.application.project_basic_information_output import (
    ConfirmedBasicInformationReader,
)
from backend.application.project_basic_information_service import (
    ProjectBasicInformationSampleRow,
)
from backend.application.project_schedule_output import ConfirmedProjectScheduleReader
from backend.application.report_authoring.purpose_wording import generated_purpose

logger = logging.getLogger(__name__)


class TestReportDraftGenerationError(ValueError):
    """Raised when confirmed authority cannot generate a report draft."""

    __test__ = False


class TestReportDraftNotFoundError(LookupError):
    """Raised when the active confirmed Matrix cannot be found."""

    __test__ = False


@dataclass(frozen=True, slots=True)
class TestReportDraftData:
    """Semantic data written into one controlled E-3707_H draft."""

    project_id: str
    report_number: str
    product_name: str
    test_description: str
    applicable_specification: str
    received_samples_date: str
    start_test_date: str
    finish_test_date: str
    description_part_number: str
    requestor: str
    project_leader: str
    confirmed_matrix_id: str
    groups: tuple[ConfirmedMatrixTestRecordPreviewGroup, ...]
    generated_on: date | None
    sample_rows: tuple[ProjectBasicInformationSampleRow, ...] = tuple()
    purpose_text: str = ""
    purpose_revision: int = 0
    reviewed_purpose: str | None = None
    tested_by: str = ""
    prepared_by: str = ""
    approved_by: str = ""
    sample_condition: str = ""
    suggested_wording: str = ""
    wording_id: str = ""
    wording_reason: str = ""

    __test__ = False

    @property
    def rendered_purpose(self) -> str | None:
        if self.reviewed_purpose is not None:
            return self.reviewed_purpose
        if not self.purpose_text.strip() and not self.purpose_revision and not self.suggested_wording:
            return None
        return generated_purpose(self)


def project_report_data(project_id, report_number, values, sample_rows, schedule, matrix_id, groups,
                        purpose, *, fallback_date=None) -> TestReportDraftData:
    return TestReportDraftData(
        project_id=project_id,
        report_number=report_number,
        product_name=_first_value(values, "product_description", "description_pn"),
        test_description=_value(values, "test_item"),
        applicable_specification=_value(values, "applicable_specifications"),
        received_samples_date=_value(values, "date_lab_received_samples"),
        sample_condition=_value(values, "condition_of_samples_when_received"),
        start_test_date=(schedule.test_start_date if schedule else _value(values, "start_test_date")),
        finish_test_date=(schedule.test_complete_date if schedule else _value(values, "finish_test_date")),
        description_part_number=_value(values, "description_pn"),
        requestor=_first_value(values, "requestor_email", "requested_by"),
        project_leader=_value(values, "project_leader"),
        tested_by=_value(values, "tested_by"),
        prepared_by=_value(values, "prepared_by"),
        approved_by=_value(values, "approved_by"),
        confirmed_matrix_id=matrix_id,
        groups=groups,
        generated_on=(
            _parse_report_date(schedule.estimated_completion_date)
            if schedule else fallback_date
        ),
        sample_rows=sample_rows,
        purpose_text=purpose.text if purpose else "",
        purpose_revision=purpose.revision if purpose else 0,
    )


class ProjectPurpose(Protocol):
    @property
    def text(self) -> str: ...

    @property
    def revision(self) -> int: ...


class TestReportDraftWriter(Protocol):
    """Infrastructure boundary for editing a copied report template."""

    def generate(
        self,
        *,
        template_path: Path,
        output_path: Path,
        report: TestReportDraftData,
    ) -> Path:
        """Generate a report draft and return the written path."""


@dataclass(frozen=True, slots=True)
class GenerateTestReportDraftCommand:
    """Inputs for one report draft generation."""

    project_id: str
    template_path: Path
    output_dir: Path
    publication_mode: Literal["managed_draft", "official_current"] = "managed_draft"


@dataclass(frozen=True, slots=True)
class TestReportDraftGenerationResult:
    """Generated draft location and source-authority identity."""

    project_id: str
    confirmed_matrix_id: str
    output_path: Path
    file_name: str
    confirmed_basic_information_version: int
    confirmed_basic_information_source_signature_hash: str

    __test__ = False


@dataclass(frozen=True, slots=True)
class PreparedTestReportDraft:
    """Validated authority projection; preparation has no filesystem side effects."""

    template_path: Path
    report: TestReportDraftData
    file_name: str
    target_dir: Path
    confirmed_basic_information_version: int
    confirmed_basic_information_source_signature_hash: str

    __test__ = False


class TestReportDraftService:
    """Coordinate confirmed report data without exposing Word implementation details."""

    __test__ = False

    def __init__(
        self,
        *,
        preview_service: ConfirmedMatrixTestRecordPreviewService,
        basic_information_reader: ConfirmedBasicInformationReader,
        project_schedule_reader: ConfirmedProjectScheduleReader | None = None,
        writer: TestReportDraftWriter,
        purpose_reader: Callable[[str], ProjectPurpose] | None = None,
        prepare_wording: Callable[[TestReportDraftData], TestReportDraftData] | None = None,
    ) -> None:
        self._preview_service = preview_service
        self._basic_information = basic_information_reader
        self._project_schedule = project_schedule_reader
        self._writer = writer
        self._purpose_reader = purpose_reader
        self._prepare_wording = prepare_wording

    def generate(
        self,
        command: GenerateTestReportDraftCommand,
    ) -> TestReportDraftGenerationResult:
        """Generate one new draft in ConnLab-controlled storage."""
        prepared = self.prepare(command)
        target_dir = prepared.target_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        output_path = _reserve_report_path(
            target_dir / prepared.file_name,
            allow_numbered_copy=command.publication_mode == "managed_draft",
        )
        return self.generate_staged(prepared, output_path=output_path, reserved=True)

    def prepare(self, command: GenerateTestReportDraftCommand) -> PreparedTestReportDraft:
        """Project only the latest confirmed Basic Information and Matrix."""
        template_path = Path(command.template_path)
        if template_path.suffix.lower() != ".docx":
            raise TestReportDraftGenerationError(
                f"Only .docx report templates are supported: {template_path}"
            )
        if not template_path.is_file():
            raise TestReportDraftGenerationError(
                f"Test report template does not exist: {template_path}"
            )

        basic_information = self._basic_information.get_latest_confirmed(
            command.project_id
        )
        if basic_information is None:
            raise TestReportDraftGenerationError(
                "Confirm Basic Information before generating a Test Report draft."
            )
        values = basic_information.values
        schedule = (
            self._project_schedule.get_latest_confirmed(command.project_id)
            if self._project_schedule is not None
            else None
        )
        if self._project_schedule is not None and schedule is None:
            raise TestReportDraftGenerationError(
                "Confirm Matrix plan dates before generating a Test Report draft."
            )
        report_number = _required_value(values, "dl_number", "DL/LTR Number")
        product_name = _first_value(
            values,
            "product_description",
            "description_pn",
        )
        if not product_name:
            raise TestReportDraftGenerationError(
                "Confirmed Basic Information requires Product Description or Description P/N."
            )
        _required_value(values, "test_item", "Test Item")
        _required_value(
            values,
            "applicable_specifications",
            "Applicable Specifications",
        )

        try:
            preview = self._preview_service.build_preview(
                BuildConfirmedMatrixTestRecordPreviewCommand(
                    project_id=command.project_id
                )
            )
        except ConfirmedMatrixTestRecordPreviewNotFoundError as exc:
            raise TestReportDraftNotFoundError(str(exc)) from exc
        if preview.preview_status != "ready" or not preview.groups:
            raise TestReportDraftGenerationError(
                "Active confirmed matrix has no reportable steps."
            )

        purpose = self._purpose_reader(command.project_id) if self._purpose_reader else None
        report = project_report_data(command.project_id, report_number, values, basic_information.sample_rows,
                                     schedule, preview.confirmed_matrix_id, preview.groups, purpose,
                                     fallback_date=date.today())
        if self._prepare_wording:
            report = self._prepare_wording(report)
        if command.publication_mode == "official_current":
            target_dir = Path(command.output_dir)
            file_name = _report_file_name(report, draft=False)
        elif command.publication_mode == "managed_draft":
            target_dir = Path(command.output_dir) / _safe_file_component(command.project_id, 80)
            file_name = _report_file_name(report, draft=True)
        else:
            raise TestReportDraftGenerationError(
                f"Unsupported report publication mode: {command.publication_mode}"
            )
        return PreparedTestReportDraft(
            template_path, report, file_name, target_dir, basic_information.version,
            basic_information.source_signature_hash,
        )

    def generate_staged(
        self, prepared: PreparedTestReportDraft, *, output_path: Path, reserved: bool = False,
    ) -> TestReportDraftGenerationResult:
        """Write a fresh template into a caller-owned isolated staging destination."""
        output_path = Path(output_path)
        if not reserved:
            _reserve_report_path(output_path, allow_numbered_copy=False)
        try:
            written_path = self._writer.generate(
                template_path=prepared.template_path,
                output_path=output_path,
                report=prepared.report,
            )
        except Exception as exc:
            logger.exception("Report template generation failed for project %s at %s", prepared.report.project_id, output_path)
            output_path.unlink(missing_ok=True)
            raise TestReportDraftGenerationError(str(exc)) from exc
        if Path(written_path) != output_path or not output_path.is_file():
            output_path.unlink(missing_ok=True)
            raise TestReportDraftGenerationError(
                "Test report writer did not produce the reserved draft path."
            )
        return TestReportDraftGenerationResult(
            project_id=prepared.report.project_id,
            confirmed_matrix_id=prepared.report.confirmed_matrix_id,
            output_path=output_path,
            file_name=prepared.file_name if not reserved else output_path.name,
            confirmed_basic_information_version=prepared.confirmed_basic_information_version,
            confirmed_basic_information_source_signature_hash=(
                prepared.confirmed_basic_information_source_signature_hash
            ),
        )


def _parse_report_date(value: str) -> date:
    from datetime import datetime

    for parser in (date.fromisoformat, lambda text: datetime.strptime(text, "%d %b %Y").date()):
        try:
            return parser(value.strip())
        except ValueError:
            continue
    raise TestReportDraftGenerationError(
        "Confirmed Project Schedule has an invalid Estimated Completion date."
    )


def _report_file_name(report: TestReportDraftData, *, draft: bool) -> str:
    report_number = _safe_file_component(report.report_number, 50)
    product_name = _safe_file_component(report.product_name, 80)
    test_description = _safe_file_component(report.test_description, 60)
    suffix = "Report_Rev_A_Draft.docx" if draft else "Report_Rev_A.docx"
    return f"{report_number} {product_name} {test_description} {suffix}"


def _reserve_report_path(path: Path, *, allow_numbered_copy: bool) -> Path:
    candidate = path
    index = 2
    while True:
        try:
            descriptor = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if not allow_numbered_copy:
                raise TestReportDraftGenerationError(
                    f"An official report already exists at the target path: {path}"
                )
            candidate = path.with_name(f"{path.stem} ({index}){path.suffix}")
            index += 1
            continue
        os.close(descriptor)
        return candidate


def _safe_file_component(value: str, limit: int) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", " ".join(value.split()))
    cleaned = cleaned.strip(" .")[:limit].rstrip(" .")
    if not cleaned:
        raise TestReportDraftGenerationError("Report file identity is empty.")
    return cleaned


def _required_value(values: dict[str, str], key: str, label: str) -> str:
    value = _value(values, key)
    if not value:
        raise TestReportDraftGenerationError(
            f"Confirmed Basic Information requires {label}."
        )
    return value


def _first_value(values: dict[str, str], *keys: str) -> str:
    for key in keys:
        value = _value(values, key)
        if value:
            return value
    return ""


def _value(values: dict[str, str], key: str) -> str:
    return str(values.get(key, "") or "").strip()
