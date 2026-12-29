"""Application service for controlled Section 2 Word write-back."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from pathlib import Path
from backend.application.project_application_form_write_back_service import (
    ProjectApplicationFormWriteBackService, Section2Approval,
)

from backend.application.section2_completion_preview_service import (
    Section2CompletionPreviewCommand,
    Section2CompletionPreviewError,
    Section2CompletionPreviewNotFoundError,
    Section2CompletionPreviewService,
    Section2DraftStore,
    Section2ProjectStore,
)
from backend.infrastructure.office import (
    WordSection2FieldChange,
)


class Section2WriteBackError(ValueError):
    """Raised when a Section 2 write-back request is invalid."""


class Section2WriteBackNotFoundError(LookupError):
    """Raised when write-back input data cannot be found."""


@dataclass(frozen=True, slots=True)
class Section2WriteBackCommand:
    """Input for controlled Section 2 write-back."""

    project_id: str
    draft_id: str
    target_application_form_path: Path
    received_date: date
    lab: str | None = None
    assigned_personnel: str | None = None
    sample_condition: str | None = None
    sample_preparation_days: int = 1
    test_group_scheduling_buffer_days: int = 1
    report_drafting_days: int = 3
    review_days: int = 1
    operator: str | None = None
    review_approval: dict | None = None


@dataclass(frozen=True, slots=True)
class Section2WriteBackResult:
    """Result of controlled Section 2 write-back."""

    project_id: str
    draft_id: str
    target_application_form_path: Path
    backup_path: Path | None
    changed_fields: tuple[WordSection2FieldChange, ...]
    unchanged_fields: tuple[WordSection2FieldChange, ...]
    warnings: tuple[str, ...]
    written_at: str
    operator: str | None
    status: str
    application_issues: tuple[dict, ...]
    application_backfill: dict[str, int]
    updated_row_numbers: tuple[int, ...]
    unchanged_row_numbers: tuple[int, ...]


class Section2WriteBackService:
    """Write approved Section 2 preview values into a `.docx` application form."""

    def __init__(
        self,
        *,
        project_store: Section2ProjectStore,
        draft_store: Section2DraftStore,
        application: ProjectApplicationFormWriteBackService,
    ) -> None:
        """Create the service with repository ports and an Office boundary."""
        self._preview_service = Section2CompletionPreviewService(
            project_store=project_store,
            draft_store=draft_store,
        )
        self._application = application

    def write_back(self, command: Section2WriteBackCommand) -> Section2WriteBackResult:
        """Back up and write approved Section 2 values into the target form."""
        target = _validate_target_path(command.target_application_form_path)
        preview = _preview_or_raise(self._preview_service, command)
        fields = {
            "lab": preview.lab or "",
            "project_leader": preview.assigned_personnel or "",
            "received_date": preview.received_date.isoformat(),
            "estimated_completion_date": preview.estimated_completion_date.isoformat(),
            "sample_condition": preview.sample_condition or "",
        }
        try:
            if command.review_approval is not None and not set(command.review_approval["fields"]) <= fields.keys():
                raise ValueError("The Section 2 write-back accepts only approved laboratory fields.")
            options = {"review_approval": command.review_approval} if command.review_approval else {}
            write_result = self._application.write_back(
                command.project_id, approval=Section2Approval(command.draft_id, target, fields), **options,
            )
        except (ValueError, OSError) as exc:
            raise Section2WriteBackError(str(exc)) from exc
        if write_result.changed_fields and not write_result.backup_path:
            raise Section2WriteBackError("Check the Application Form backup before continuing.")

        def section_fields(changes):
            return tuple(replace(change, field_key="assigned_personnel")
                         if change.field_key == "project_leader" else change
                         for change in changes if change.field_key != "ltr_number")

        return Section2WriteBackResult(
            project_id=command.project_id,
            draft_id=command.draft_id,
            target_application_form_path=target,
            backup_path=write_result.backup_path,
            status=write_result.status,
            application_issues=write_result.application_issues,
            application_backfill=write_result.application_backfill,
            updated_row_numbers=write_result.updated_row_numbers,
            unchanged_row_numbers=write_result.unchanged_row_numbers,
            changed_fields=section_fields(write_result.changed_fields),
            unchanged_fields=section_fields(write_result.unchanged_fields),
            warnings=tuple(preview.warnings) + tuple(write_result.warnings),
            written_at=datetime.now(UTC).isoformat(),
            operator=_optional_text(command.operator),
        )


def _preview_or_raise(
    preview_service: Section2CompletionPreviewService,
    command: Section2WriteBackCommand,
):
    """Compute Section 2 preview and map preview exceptions to write-back errors."""
    try:
        return preview_service.preview(
            Section2CompletionPreviewCommand(
                project_id=command.project_id,
                draft_id=command.draft_id,
                received_date=command.received_date,
                lab=command.lab,
                assigned_personnel=command.assigned_personnel,
                sample_condition=command.sample_condition,
                sample_preparation_days=command.sample_preparation_days,
                test_group_scheduling_buffer_days=(
                    command.test_group_scheduling_buffer_days
                ),
                report_drafting_days=command.report_drafting_days,
                review_days=command.review_days,
            )
        )
    except Section2CompletionPreviewNotFoundError as exc:
        raise Section2WriteBackNotFoundError(str(exc)) from exc
    except Section2CompletionPreviewError as exc:
        raise Section2WriteBackError(str(exc)) from exc


def _validate_target_path(path: Path) -> Path:
    """Validate the target application form path."""
    target = Path(path)
    if target.suffix.lower() != ".docx":
        raise Section2WriteBackError(f"Only .docx write-back is supported: {target}")
    if not target.is_file():
        raise Section2WriteBackNotFoundError(
            f"Application form target does not exist: {target}"
        )
    return target


def _optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text or None
