"""Project Basic Information snapshot types for formal output consumers."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import Callable, Protocol

from backend.application.project_basic_information_service import (
    ProjectBasicInformationRecord,
    ProjectBasicInformationSampleRow,
    _confirmation_values,
)
from backend.domain.test_requirement import TestRequirementRow


@dataclass(frozen=True, slots=True)
class ConfirmedBasicInformationSnapshot:
    """Confirmed Basic Information values used by formal outputs."""

    project_id: str
    version: int
    values: dict[str, str]
    source_signature: str
    confirmed_at: str | None
    confirmed_by: str | None
    sample_rows: tuple[ProjectBasicInformationSampleRow, ...] = tuple()
    test_requirement_rows: tuple[TestRequirementRow, ...] | None = None

    @property
    def source_signature_hash(self) -> str:
        """Return a bounded signature token safe for output records."""
        return sha256(self.source_signature.encode("utf-8")).hexdigest()

    @property
    def context_signature(self) -> str:
        """Return the Basic Information portion of an output context."""
        return f"basic:{self.version}@{self.source_signature_hash}"


@dataclass(frozen=True, slots=True)
class BasicInformationPreviewSnapshot:
    """Basic Information values available for non-mutating previews."""

    project_id: str
    version: int | None
    values: dict[str, str]
    source_signature_hash: str | None


class ConfirmedBasicInformationReader(Protocol):
    """Read latest confirmed Basic Information for formal outputs."""

    def get_latest_confirmed(
        self, project_id: str
    ) -> ConfirmedBasicInformationSnapshot | None:
        """Return latest confirmed Basic Information, if available."""

    def get_preview_snapshot(
        self, project_id: str
    ) -> BasicInformationPreviewSnapshot | None:
        """Return confirmed or draft Basic Information values for previews."""

    def get_download_snapshot(
        self, project_id: str
    ) -> BasicInformationPreviewSnapshot | None:
        """Read available draft-first values for downloads, never for publication."""


class ProjectBasicInformationSnapshotReader:
    """Adapt the Basic Information repository to output snapshot reads."""

    def __init__(
        self, repository: object, *, download_sources: Callable[[str], dict[str, str]] | None = None,
        changed_sources: Callable[[str], tuple[str, ...]] | None = None,
    ) -> None:
        """Create the reader from a repository with get_latest_confirmed."""
        self._repository = repository
        self._download_sources = download_sources
        self._changed_sources = changed_sources

    def get_latest_confirmed(
        self, project_id: str
    ) -> ConfirmedBasicInformationSnapshot | None:
        """Return the latest confirmed Basic Information snapshot."""
        record = self._repository.get_latest_confirmed(project_id)
        return snapshot_from_record(record) if record is not None else None

    def has_unconfirmed_changes(
        self, project_id: str, fields: frozenset[str], *, include_sample_rows: bool = False,
    ) -> bool:
        """Check saved changes in a single read pair without returning draft values."""
        confirmed = self._repository.get_latest_confirmed(project_id)
        draft = self._repository.get_latest_draft(project_id)
        if confirmed is None:
            return False
        if draft is not None and draft.updated_at > confirmed.updated_at:
            requirement_fields = {"tests_to_be_performed", "applicable_specifications"}
            draft_rows = getattr(draft, "test_requirement_rows", None)
            scalar_fields = fields
            if draft_rows is not None and fields & requirement_fields:
                if tuple(row for row in draft_rows if row.has_content) != _comparable_requirement_rows(confirmed):
                    return True
                scalar_fields = fields - requirement_fields
            draft_values = {key: draft.values[key] for key in scalar_fields & draft.values.keys()}
            confirmed_values = {key: confirmed.values.get(key, "") for key in draft_values}
            if _confirmation_values(draft_values) != _confirmation_values(confirmed_values) or (
                include_sample_rows and draft.sample_rows != confirmed.sample_rows
            ):
                return True
        changed = set(self._changed_sources(project_id)) if self._changed_sources is not None else set()
        return bool(fields & changed or (include_sample_rows and "sample_information" in changed))

    def get_download_snapshot(self, project_id: str) -> BasicInformationPreviewSnapshot | None:
        """Overlay explicitly present draft fields, including blank overrides, without writes."""
        confirmed = self.get_latest_confirmed(project_id)
        draft = (self._repository.get_latest_draft(project_id)
                 if hasattr(self._repository, 'get_latest_draft') else None)
        values = dict(self._download_sources(project_id)) if self._download_sources is not None else {}
        if confirmed is not None:
            values.update(confirmed.values)
        if draft is not None:
            values.update(draft.values)
        if draft is None and confirmed is None and not values:
            return None
        confirmed_only = draft is None and confirmed is not None and values == confirmed.values
        return BasicInformationPreviewSnapshot(
            project_id=project_id,
            version=confirmed.version if confirmed_only else None,
            values=values,
            source_signature_hash=confirmed.source_signature_hash if confirmed_only else None,
        )

    def get_preview_snapshot(
        self, project_id: str
    ) -> BasicInformationPreviewSnapshot | None:
        """Return confirmed Basic Information, or current draft values for preview only."""
        confirmed = self.get_latest_confirmed(project_id)
        if confirmed is not None:
            return BasicInformationPreviewSnapshot(
                project_id=confirmed.project_id,
                version=confirmed.version,
                values=dict(confirmed.values),
                source_signature_hash=confirmed.source_signature_hash,
            )
        if not hasattr(self._repository, "get_latest_draft"):
            return None
        draft = self._repository.get_latest_draft(project_id)
        if draft is None:
            return None
        return BasicInformationPreviewSnapshot(
            project_id=draft.project_id,
            version=None,
            values=dict(draft.values),
            source_signature_hash=None,
        )


def _comparable_requirement_rows(record: ProjectBasicInformationRecord) -> tuple[TestRequirementRow, ...]:
    rows = getattr(record, "test_requirement_rows", None)
    if rows is not None:
        return tuple(row for row in rows if row.has_content)
    values = _confirmation_values(record.values)
    legacy_pair = TestRequirementRow(values.get("tests_to_be_performed", ""), values.get("applicable_specifications", ""))
    return (legacy_pair,) if legacy_pair.has_content else ()


def snapshot_from_record(
    record: ProjectBasicInformationRecord,
) -> ConfirmedBasicInformationSnapshot:
    """Convert a persisted Basic Information record into an output snapshot."""
    return ConfirmedBasicInformationSnapshot(
        project_id=record.project_id,
        version=record.version,
        values=dict(record.values),
        source_signature=record.source_signature,
        confirmed_at=record.confirmed_at,
        confirmed_by=record.confirmed_by,
        sample_rows=record.sample_rows,
        test_requirement_rows=getattr(record, "test_requirement_rows", None),
    )
