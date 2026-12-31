"""Domain models for immutable Confirmed Matrix authority snapshots."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from backend.domain.enums import ConfirmedMatrixStatus
from backend.domain.matrix_contact_measurement_models import (
    MatrixPointProfile, MatrixStepContactPlan, MatrixStepPointOverride,
)


@dataclass(frozen=True, slots=True)
class ConfirmedMatrixVersion:
    """Root metadata for one immutable confirmed Matrix authority version."""

    confirmed_matrix_id: str
    project_id: str
    project_matrix_draft_id: str
    source_import_id: str
    source_snapshot_id: str
    confirmed_revision: int
    is_active_authority: bool
    status: ConfirmedMatrixStatus
    confirmed_by: str
    confirmed_at: str
    superseded_by_confirmed_matrix_id: str | None = None
    superseded_at: str | None = None
    superseded_reason: str | None = None
    pre_test_buffer_days: str | None = None
    post_test_buffer_days: str | None = None
    sample_received_date: str | None = None
    planned_test_start_date: str | None = None
    planned_test_complete_date: str | None = None
    estimated_completion_date: str | None = None
    point_profile: MatrixPointProfile | None = None
    point_overrides: tuple[MatrixStepPointOverride, ...] = ()


@dataclass(frozen=True, slots=True)
class ConfirmedMatrixGroup:
    """Confirmed selected group authority data."""

    confirmed_group_id: str
    confirmed_matrix_id: str
    draft_group_id: str
    source_group_snapshot_id: str | None
    group_order: int
    group_key: str
    group_label: str
    sample_quantity_expression: str
    sample_note: str | None = None


@dataclass(frozen=True, slots=True)
class ConfirmedMatrixRow:
    """Confirmed non-sample row authority data."""

    confirmed_row_id: str
    confirmed_matrix_id: str
    draft_row_id: str
    source_row_snapshot_id: str | None
    row_order: int
    test_item: str
    source_section: str | None = None
    method: str | None = None
    condition: str | None = None
    requirement: str | None = None
    day_expression: str | None = None


@dataclass(frozen=True, slots=True)
class ConfirmedMatrixCell:
    """Sparse non-empty confirmed cell for one confirmed row/group pair."""

    confirmed_cell_id: str
    confirmed_matrix_id: str
    confirmed_row_id: str
    confirmed_group_id: str
    draft_row_id: str
    draft_group_id: str
    cell_value: str


@dataclass(frozen=True, slots=True)
class ConfirmedMatrixStepQuantity:
    """Confirmed authority quantity setup for one parsed Matrix Step token."""

    confirmed_step_quantity_id: str
    confirmed_matrix_id: str
    confirmed_group_id: str
    confirmed_row_id: str
    draft_group_id: str
    draft_row_id: str
    step_sequence: int
    step_suffix_note: str | None
    raw_token: str | None
    test_points_per_sample: str | None
    readings_per_point: str | None
    contact_points_per_sample: str | None
    source: str
    review_required: bool
    review_reason: str | None
    confirmed_at: str
    contact_plan: MatrixStepContactPlan | None = None
    # A new occurrence uses its own primary key for both. Only continuations
    # need explicit values, so legacy projects need no content rewrite.
    step_id: str | None = None
    execution_scope_id: str | None = None


@dataclass(frozen=True, slots=True)
class ConfirmedMatrixDurationAuthority:
    """Immutable typed duration authority owned by a confirmed row and group."""

    confirmed_duration_authority_id: str
    confirmed_matrix_id: str
    confirmed_group_id: str
    confirmed_row_id: str
    step_sequence: int
    step_suffix_note: str
    duration_value: Decimal
    duration_unit: str
    normalized_hours: Decimal
    source_kind: str
    source_field: str
    source_import_id: str | None
    source_fingerprint: str
    lineage_fingerprint: str
    authority_revision: str
    status: str
    diagnostic_code: str | None
    diagnostic_message: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class ConfirmedMatrixStepTextOverride:
    """Immutable text for one confirmed group/row/token, without row-wide mutation."""

    confirmed_group_id: str
    confirmed_row_id: str
    step_sequence: int
    step_suffix_note: str = ""
    description: str | None = None
    requirement: str | None = None


@dataclass(frozen=True, slots=True)
class ConfirmedMatrixSnapshot:
    """Aggregate immutable confirmed Matrix authority snapshot."""

    version: ConfirmedMatrixVersion
    groups: tuple[ConfirmedMatrixGroup, ...] = field(default_factory=tuple)
    rows: tuple[ConfirmedMatrixRow, ...] = field(default_factory=tuple)
    cells: tuple[ConfirmedMatrixCell, ...] = field(default_factory=tuple)
    step_quantities: tuple[ConfirmedMatrixStepQuantity, ...] = field(
        default_factory=tuple
    )
    duration_authorities: tuple[ConfirmedMatrixDurationAuthority, ...] = field(
        default_factory=tuple
    )
    step_text_overrides: tuple[ConfirmedMatrixStepTextOverride, ...] = ()
