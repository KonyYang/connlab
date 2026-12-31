"""SQLAlchemy models for immutable Confirmed Matrix authority persistence."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.infrastructure.storage.database import Base


class ConfirmedMatrixStepTextOverrideModel(Base):
    """Immutable text child records created in the authority publication transaction."""

    __tablename__ = "confirmed_matrix_step_text_overrides"
    __table_args__ = (CheckConstraint("step_sequence > 0", name="ck_confirmed_step_text_positive"),)
    confirmed_matrix_id: Mapped[str] = mapped_column(String(64), ForeignKey("confirmed_matrix_versions.confirmed_matrix_id"), primary_key=True)
    confirmed_group_id: Mapped[str] = mapped_column(String(64), ForeignKey("confirmed_matrix_groups.confirmed_group_id"), primary_key=True)
    confirmed_row_id: Mapped[str] = mapped_column(String(64), ForeignKey("confirmed_matrix_rows.confirmed_row_id"), primary_key=True)
    step_sequence: Mapped[int] = mapped_column(Integer, primary_key=True)
    step_suffix_note: Mapped[str] = mapped_column(String(128), primary_key=True, default="")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    requirement: Mapped[str | None] = mapped_column(Text, nullable=True)


class ConfirmedMatrixVersionModel(Base):
    """Database row for one confirmed Matrix authority root."""

    __tablename__ = "confirmed_matrix_versions"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "confirmed_revision",
            name="uq_confirmed_matrix_project_revision",
        ),
        Index(
            "uq_confirmed_matrix_active_authority_per_project",
            "project_id",
            unique=True,
            sqlite_where=text("is_active_authority = 1"),
        ),
    )

    confirmed_matrix_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.project_id"),
        nullable=False,
        index=True,
    )
    project_matrix_draft_id: Mapped[str] = mapped_column(
        ForeignKey("project_matrix_draft_records.project_matrix_draft_id"),
        nullable=False,
        index=True,
    )
    source_import_id: Mapped[str] = mapped_column(
        ForeignKey("source_matrix_import_records.import_id"),
        nullable=False,
    )
    source_snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("source_matrix_snapshots.snapshot_id"),
        nullable=False,
    )
    confirmed_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    # NULL keeps existing libraries on their original storage format.
    current_execution_json: Mapped[str | None] = mapped_column(Text)
    is_active_authority: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    confirmed_by: Mapped[str] = mapped_column(String(255), nullable=False)
    confirmed_at: Mapped[str] = mapped_column(String(64), nullable=False)
    superseded_by_confirmed_matrix_id: Mapped[str | None] = mapped_column(
        ForeignKey("confirmed_matrix_versions.confirmed_matrix_id"),
        nullable=True,
    )
    superseded_at: Mapped[str | None] = mapped_column(String(64))
    superseded_reason: Mapped[str | None] = mapped_column(Text)
    pre_test_buffer_days: Mapped[str | None] = mapped_column(String(64))
    post_test_buffer_days: Mapped[str | None] = mapped_column(String(64))
    sample_received_date: Mapped[str | None] = mapped_column(String(32))
    planned_test_start_date: Mapped[str | None] = mapped_column(String(32))
    planned_test_complete_date: Mapped[str | None] = mapped_column(String(32))
    estimated_completion_date: Mapped[str | None] = mapped_column(String(32))
    point_profile_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    point_overrides_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class ConfirmedMatrixGroupModel(Base):
    """Database row for one selected confirmed group authority record."""

    __tablename__ = "confirmed_matrix_groups"
    __table_args__ = (
        UniqueConstraint(
            "confirmed_matrix_id",
            "group_order",
            name="uq_confirmed_matrix_group_order",
        ),
        UniqueConstraint(
            "confirmed_matrix_id",
            "draft_group_id",
            name="uq_confirmed_matrix_group_draft_lineage",
        ),
    )

    confirmed_group_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    confirmed_matrix_id: Mapped[str] = mapped_column(
        ForeignKey("confirmed_matrix_versions.confirmed_matrix_id"),
        nullable=False,
        index=True,
    )
    draft_group_id: Mapped[str] = mapped_column(
        ForeignKey("project_matrix_draft_groups.draft_group_id"),
        nullable=False,
    )
    source_group_snapshot_id: Mapped[str | None] = mapped_column(
        ForeignKey("source_matrix_group_snapshots.group_snapshot_id"),
        nullable=True,
    )
    group_order: Mapped[int] = mapped_column(Integer, nullable=False)
    group_key: Mapped[str] = mapped_column(String(255), nullable=False)
    group_label: Mapped[str] = mapped_column(String(255), nullable=False)
    sample_quantity_expression: Mapped[str] = mapped_column(Text, nullable=False)
    sample_note: Mapped[str | None] = mapped_column(Text)


class ConfirmedMatrixRowModel(Base):
    """Database row for one non-sample confirmed row authority record."""

    __tablename__ = "confirmed_matrix_rows"
    __table_args__ = (
        UniqueConstraint(
            "confirmed_matrix_id",
            "row_order",
            name="uq_confirmed_matrix_row_order",
        ),
        UniqueConstraint(
            "confirmed_matrix_id",
            "draft_row_id",
            name="uq_confirmed_matrix_row_draft_lineage",
        ),
    )

    confirmed_row_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    confirmed_matrix_id: Mapped[str] = mapped_column(
        ForeignKey("confirmed_matrix_versions.confirmed_matrix_id"),
        nullable=False,
        index=True,
    )
    draft_row_id: Mapped[str] = mapped_column(
        ForeignKey("project_matrix_draft_rows.draft_row_id"),
        nullable=False,
    )
    source_row_snapshot_id: Mapped[str | None] = mapped_column(
        ForeignKey("source_matrix_row_snapshots.row_snapshot_id"),
        nullable=True,
    )
    row_order: Mapped[int] = mapped_column(Integer, nullable=False)
    test_item: Mapped[str] = mapped_column(Text, nullable=False)
    source_section: Mapped[str | None] = mapped_column(Text)
    method: Mapped[str | None] = mapped_column(Text)
    condition: Mapped[str | None] = mapped_column(Text)
    requirement: Mapped[str | None] = mapped_column(Text)
    day_expression: Mapped[str | None] = mapped_column(String(64))


class ConfirmedMatrixCellModel(Base):
    """Database row for one sparse non-empty confirmed row/group cell."""

    __tablename__ = "confirmed_matrix_cells"
    __table_args__ = (
        UniqueConstraint(
            "confirmed_matrix_id",
            "confirmed_row_id",
            "confirmed_group_id",
            name="uq_confirmed_matrix_cell_identity",
        ),
    )

    confirmed_cell_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    confirmed_matrix_id: Mapped[str] = mapped_column(
        ForeignKey("confirmed_matrix_versions.confirmed_matrix_id"),
        nullable=False,
        index=True,
    )
    confirmed_row_id: Mapped[str] = mapped_column(
        ForeignKey("confirmed_matrix_rows.confirmed_row_id"),
        nullable=False,
    )
    confirmed_group_id: Mapped[str] = mapped_column(
        ForeignKey("confirmed_matrix_groups.confirmed_group_id"),
        nullable=False,
    )
    draft_row_id: Mapped[str] = mapped_column(
        ForeignKey("project_matrix_draft_rows.draft_row_id"),
        nullable=False,
    )
    draft_group_id: Mapped[str] = mapped_column(
        ForeignKey("project_matrix_draft_groups.draft_group_id"),
        nullable=False,
    )
    cell_value: Mapped[str] = mapped_column(Text, nullable=False)


class ConfirmedMatrixStepQuantityModel(Base):
    """Database row for immutable confirmed Matrix Step quantity authority."""

    __tablename__ = "confirmed_matrix_step_quantities"
    __table_args__ = (
        UniqueConstraint(
            "confirmed_matrix_id",
            "confirmed_group_id",
            "confirmed_row_id",
            "step_sequence",
            "step_suffix_note",
            name="uq_confirmed_matrix_step_quantity_identity",
        ),
    )

    confirmed_step_quantity_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    step_id: Mapped[str | None] = mapped_column(String(64))
    execution_scope_id: Mapped[str | None] = mapped_column(String(64))
    confirmed_matrix_id: Mapped[str] = mapped_column(
        ForeignKey("confirmed_matrix_versions.confirmed_matrix_id"),
        nullable=False,
        index=True,
    )
    confirmed_group_id: Mapped[str] = mapped_column(
        ForeignKey("confirmed_matrix_groups.confirmed_group_id"),
        nullable=False,
    )
    confirmed_row_id: Mapped[str] = mapped_column(
        ForeignKey("confirmed_matrix_rows.confirmed_row_id"),
        nullable=False,
    )
    draft_group_id: Mapped[str] = mapped_column(
        ForeignKey("project_matrix_draft_groups.draft_group_id"),
        nullable=False,
    )
    draft_row_id: Mapped[str] = mapped_column(
        ForeignKey("project_matrix_draft_rows.draft_row_id"),
        nullable=False,
    )
    step_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    step_suffix_note: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    raw_token: Mapped[str | None] = mapped_column(String(64))
    test_points_per_sample: Mapped[str | None] = mapped_column(String(64))
    readings_per_point: Mapped[str | None] = mapped_column(String(64))
    contact_points_per_sample: Mapped[str | None] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    review_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    review_reason: Mapped[str | None] = mapped_column(Text)
    contact_plan_json: Mapped[str | None] = mapped_column(Text)
    confirmed_at: Mapped[str] = mapped_column(String(64), nullable=False)


class ConfirmedMatrixDurationAuthorityModel(Base):
    """Immutable duration authority published with a confirmed Matrix."""

    __tablename__ = "confirmed_matrix_duration_authorities"
    __table_args__ = (
        UniqueConstraint(
            "confirmed_matrix_id",
            "confirmed_group_id",
            "confirmed_row_id",
            "step_sequence",
            "step_suffix_note",
            name="uq_confirmed_matrix_duration_authority_identity",
        ),
        CheckConstraint(
            "step_sequence > 0",
            name="ck_confirmed_duration_step_positive",
        ),
        CheckConstraint(
            "duration_value > 0",
            name="ck_confirmed_duration_value_positive",
        ),
        CheckConstraint(
            "normalized_hours > 0",
            name="ck_confirmed_duration_hours_positive",
        ),
        CheckConstraint("status = 'usable'", name="ck_confirmed_duration_status"),
    )

    confirmed_duration_authority_id: Mapped[str] = mapped_column(
        String(64), primary_key=True
    )
    confirmed_matrix_id: Mapped[str] = mapped_column(
        ForeignKey("confirmed_matrix_versions.confirmed_matrix_id"),
        nullable=False,
        index=True,
    )
    confirmed_group_id: Mapped[str] = mapped_column(
        ForeignKey("confirmed_matrix_groups.confirmed_group_id"),
        nullable=False,
    )
    confirmed_row_id: Mapped[str] = mapped_column(
        ForeignKey("confirmed_matrix_rows.confirmed_row_id"),
        nullable=False,
    )
    step_sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    step_suffix_note: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    duration_value: Mapped[object] = mapped_column(Numeric, nullable=False)
    duration_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    normalized_hours: Mapped[object] = mapped_column(Numeric, nullable=False)
    source_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    source_field: Mapped[str] = mapped_column(String(128), nullable=False)
    source_import_id: Mapped[str | None] = mapped_column(String(64))
    source_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    lineage_fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    authority_revision: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    diagnostic_code: Mapped[str | None] = mapped_column(String(64))
    diagnostic_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)
