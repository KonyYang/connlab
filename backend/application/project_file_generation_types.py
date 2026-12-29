"""Per-file source facts for the existing-workspace generation boundary."""

from dataclasses import dataclass
from pathlib import Path
from typing import NotRequired, TypedDict


class ProjectFileTargetLockedError(PermissionError):
    """A specific file operation is locked; its frozen effect remains recoverable."""


class ApplicationFieldIssue(TypedDict):
    field: str
    reason: str
    next_step: str
    expected_value: NotRequired[str]
    section: NotRequired[str]
    row: NotRequired[int]


class ApplicationBackfillSummary(TypedDict):
    updated: int
    unchanged: int
    needs_review: int


class ApplicationResultEntry(TypedDict):
    field: str
    row: NotRequired[int]


class LabFieldComparison(TypedDict):
    field: str
    confirmed_value: str | None
    saved_value: str | None


class ApplicationResultDetails(TypedDict):
    section2: list[LabFieldComparison]
    verification_source: NotRequired[str]
    updated: NotRequired[list[ApplicationResultEntry]]
    unchanged: NotRequired[list[ApplicationResultEntry]]
    sample_table: NotRequired[str]


@dataclass(frozen=True, slots=True)
class StagedApplicationForm:
    path: Path
    warnings: tuple[str, ...]
    summary: ApplicationBackfillSummary
    issues: tuple[ApplicationFieldIssue, ...]
    details: ApplicationResultDetails
    verified_sha256: str
    confirmed_lab_fields: dict[str, str]
    selected_fields: dict[str, str] | None = None
    business_token: str | None = None

    def __fspath__(self) -> str:
        return str(self.path)


FILE_DEFINITIONS = (
    ("customer_feedback_form", "Customer Feedback Form", "customer_feedback_form"),
    ("fee_form", "Fee Form", "fee_evaluation"),
    ("test_record", "Test Record", "test_record_form"),
    ("test_status", "Test Status", "test_status"),
    ("application_form", "Application Form", "section2_write_back"),
    ("llcr_record", "LLCR Record", "llcr_record_form"),
    ("cr_record", "CR Record", "cr_record_form"),
    ("ir_dwv_record", "IR/DWV Record", "ir_dwv_record_form"),
)


@dataclass(frozen=True)
class ProjectFileSource:
    key: str
    label: str
    target: Path | None
    source_token: str | None
    output_kind: str
    status: str
    message: str
    warnings: tuple[str, ...] = ()
    application_issues: tuple[ApplicationFieldIssue, ...] = ()
