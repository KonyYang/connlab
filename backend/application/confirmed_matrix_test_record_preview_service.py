"""Build read-only Test Record preview from active Confirmed Matrix authority."""

from __future__ import annotations

from dataclasses import dataclass, replace
import re
from typing import Protocol

from backend.application.matrix_step_text_output import apply_step_text, confirmed_step_text_lookup
from backend.application.confirmed_matrix_step_quantity_projection import (
    ConfirmedMatrixTestRecordStepQuantity,
    StepQuantityProjectionLookup,
    build_step_quantity_projection_lookup,
    project_test_record_step_quantity,
)
from backend.domain.step_semantics import llcr_quantity, llcr_requirement
from backend.domain import ConfirmedMatrixGroup, ConfirmedMatrixRow
from backend.domain import ConfirmedMatrixSnapshot
from backend.modules.test_plan.matrix_step_sequence_validation import parse_step_tokens


class ConfirmedMatrixTestRecordPreviewError(ValueError):
    """Raised when confirmed authority data cannot be mapped into preview output."""


class ConfirmedMatrixTestRecordPreviewNotFoundError(LookupError):
    """Raised when no active confirmed Matrix authority exists for a project."""


class ConfirmedMatrixAuthorityStore(Protocol):
    """Confirmed Matrix authority read operations required by this consumer."""

    def get_active_by_project(self, project_id: str) -> ConfirmedMatrixSnapshot | None:
        """Return one active confirmed authority aggregate in one project."""


@dataclass(frozen=True, slots=True)
class BuildConfirmedMatrixTestRecordPreviewCommand:
    """Input payload for confirmed-authority Test Record preview building."""

    project_id: str


@dataclass(frozen=True, slots=True)
class ConfirmedMatrixTestRecordPreviewStep:
    """One preview step row derived from a parsed confirmed sparse cell token."""

    sequence: int
    raw_token: str
    test_item: str
    section: str
    method: str
    condition: str
    requirement: str
    suffix_note: str | None = None
    quantity: ConfirmedMatrixTestRecordStepQuantity | None = None
    description: str | None = None
    requirement_is_override: bool = False
    confirmed_group_id: str | None = None
    confirmed_row_id: str | None = None

    @property
    def display_token(self) -> str:
        return self.raw_token + (self.suffix_note or "").strip()


@dataclass(frozen=True, slots=True)
class ConfirmedMatrixTestRecordPreviewGroup:
    """One preview group with ordered step rows."""

    group_key: str
    group_label: str
    sample_quantity_expression: str
    step_count: int
    steps: tuple[ConfirmedMatrixTestRecordPreviewStep, ...]


@dataclass(frozen=True, slots=True)
class ConfirmedMatrixTestRecordPreview:
    """Top-level read-only Test Record preview payload."""

    project_id: str
    confirmed_matrix_id: str
    preview_status: str
    groups: tuple[ConfirmedMatrixTestRecordPreviewGroup, ...]


class ConfirmedMatrixTestRecordPreviewService:
    """Map active confirmed Matrix authority into Test Record preview rows."""

    def __init__(self, *, confirmed_store: ConfirmedMatrixAuthorityStore) -> None:
        self._confirmed = confirmed_store

    def build_preview(
        self,
        command: BuildConfirmedMatrixTestRecordPreviewCommand,
    ) -> ConfirmedMatrixTestRecordPreview:
        """Return one Test Record preview snapshot for a project."""
        snapshot = self._confirmed.get_active_by_project(command.project_id)
        if snapshot is None:
            raise ConfirmedMatrixTestRecordPreviewNotFoundError(
                "Active confirmed matrix not found."
            )

        return project_confirmed_matrix(snapshot)


def project_confirmed_matrix(snapshot: ConfirmedMatrixSnapshot) -> ConfirmedMatrixTestRecordPreview:
    groups_by_id = {group.confirmed_group_id: group for group in snapshot.groups}
    rows_by_id = {row.confirmed_row_id: row for row in snapshot.rows}
    cell_lookup = _build_cell_lookup(snapshot=snapshot, groups_by_id=groups_by_id, rows_by_id=rows_by_id)
    quantity_lookup = build_step_quantity_projection_lookup(snapshot)

    preview_groups: list[ConfirmedMatrixTestRecordPreviewGroup] = []
    for group in snapshot.groups:
        steps = _build_group_steps(
            group=group,
            snapshot=snapshot,
            cell_lookup=cell_lookup,
            quantity_lookup=quantity_lookup,
        )
        if not steps:
            continue
        preview_groups.append(
            ConfirmedMatrixTestRecordPreviewGroup(
                group_key=group.group_key.strip(),
                group_label=group.group_label.strip(),
                sample_quantity_expression=_normalize_text(group.sample_quantity_expression),
                step_count=len(steps),
                steps=tuple(steps),
            )
        )

    return ConfirmedMatrixTestRecordPreview(
        project_id=snapshot.version.project_id,
        confirmed_matrix_id=snapshot.version.confirmed_matrix_id,
        preview_status="ready" if preview_groups else "empty",
        groups=tuple(preview_groups),
    )


def _build_cell_lookup(
    *,
    snapshot: ConfirmedMatrixSnapshot,
    groups_by_id: dict[str, object],
    rows_by_id: dict[str, object],
) -> dict[tuple[str, str], str]:
    lookup: dict[tuple[str, str], str] = {}
    for cell in snapshot.cells:
        if cell.confirmed_group_id not in groups_by_id or cell.confirmed_row_id not in rows_by_id:
            raise ConfirmedMatrixTestRecordPreviewError(
                "Confirmed matrix cell lineage is invalid."
            )
        lookup[(cell.confirmed_group_id, cell.confirmed_row_id)] = cell.cell_value
    return lookup


def _confirmed_cell_tokens(value, group_id, row_id, text_lookup, quantity_lookup):
    """Keep exact identities recorded by the old parser, within this snapshot and cell only."""
    tokens, _ = parse_step_tokens(value)

    def stored(token):
        key = (group_id, row_id, token.sequence, token.suffix_note or "")
        return key in text_lookup or key in quantity_lookup

    if not any(token.suffix_note and not stored(token) for token in tokens):
        return tokens
    legacy, _ = parse_step_tokens(value, normalize_editor_suffix=False)
    if len(tokens) != len(legacy) or len(set(legacy)) != len(legacy):
        return tokens
    return tuple(
        old if new.sequence == old.sequence and not stored(new) and stored(old) else new
        for new, old in zip(tokens, legacy, strict=True)
    )


def _build_group_steps(
    *,
    group: ConfirmedMatrixGroup,
    snapshot: ConfirmedMatrixSnapshot,
    cell_lookup: dict[tuple[str, str], str],
    quantity_lookup: StepQuantityProjectionLookup,
) -> list[ConfirmedMatrixTestRecordPreviewStep]:
    steps: list[ConfirmedMatrixTestRecordPreviewStep] = []
    step_sources = []
    text_lookup = confirmed_step_text_lookup(snapshot)
    for row in snapshot.rows:
        cell_value = _normalize_text(cell_lookup.get((group.confirmed_group_id, row.confirmed_row_id)))
        if not cell_value:
            continue
        parsed_tokens = _confirmed_cell_tokens(
            cell_value, group.confirmed_group_id, row.confirmed_row_id, text_lookup, quantity_lookup,
        )
        for token in parsed_tokens:
            step_sources.append((token.sequence, token.raw_token, text_lookup.get((
                group.confirmed_group_id, row.confirmed_row_id,
                token.sequence, (token.suffix_note or "").strip(),
            ))))
            steps.append(
                ConfirmedMatrixTestRecordPreviewStep(
                    sequence=token.sequence,
                    raw_token=token.raw_token,
                    confirmed_group_id=group.confirmed_group_id,
                    confirmed_row_id=row.confirmed_row_id,
                    suffix_note=token.suffix_note,
                    test_item=_normalize_text(row.test_item),
                    section=_normalize_text(row.source_section),
                    method=_normalize_text(row.method),
                    condition=_normalize_text(row.condition),
                    requirement=_normalize_text(row.requirement),
                    quantity=project_test_record_step_quantity(
                        group=group,
                        row=row,
                        token=token,
                        lookup=quantity_lookup,
                    ),
                )
            )
    steps.sort(key=lambda step: (step.sequence, step.raw_token))
    step_sources.sort(key=lambda item: (item[0], item[1]))
    return project_step_text(steps, step_sources)


def project_step_text(steps, step_sources) -> list[ConfirmedMatrixTestRecordPreviewStep]:
    steps = [apply_step_text(step, source[2]) for step, source in zip(steps, step_sources, strict=True)]
    llcr_indexes = [
        index
        for index, step in enumerate(steps)
        if is_llcr_test_item(step.test_item)
    ]
    for stage_index, index in enumerate(llcr_indexes):
        step = steps[index]
        # Resolve this row's own instruction. Other LLCR rows may have different limits.
        requirement = llcr_requirement(step.requirement, stage_index)
        steps[index] = replace(
            step,
            requirement=step.requirement if step.requirement_is_override else (requirement or step.requirement),
            description=(step.description if step.description is not None
                         else llcr_description(steps, index, stage_index, len(llcr_indexes))),
        )
    return steps


def llcr_description(steps, index: int, stage_index: int, count: int) -> str:
    step = steps[index]
    if stage_index == 0:
        phase = re.match(r"^\s*(after|final)\b", step.requirement, re.I)
        if phase:
            return "Final LLCR" if phase[1].lower() == "final" else "After"
    if count == 1:
        return "LLCR"
    if stage_index == 0:
        return "Initial LLCR"
    if stage_index == count - 1:
        return "Final ΔR" if llcr_quantity(step.requirement, stage_index) == "delta" else "Final LLCR"
    previous = steps[index - 1]
    return f"After {previous.test_item}" if not is_llcr_test_item(previous.test_item) else "LLCR"


def is_llcr_test_item(test_item: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", " ", test_item.strip().lower()).strip()
    if not normalized:
        return False
    if "llcr" in normalized.split():
        return True
    if normalized in {
        "contact resistance low level",
        "low level contact resistance",
    }:
        return True
    return "contact resistance" in normalized and "low level" in normalized


def _normalize_text(value: str | None) -> str:
    if value is None:
        return ""
    return value.strip()
