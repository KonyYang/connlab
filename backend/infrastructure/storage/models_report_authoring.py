"""Current workspace and retained preparation records. Signed and old LLCR rows stay unchanged."""
from sqlalchemy import ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from backend.infrastructure.storage.database import Base


class ReportAuthoringRevisionModel(Base):
    __tablename__ = "report_authoring_revisions"
    __table_args__ = (UniqueConstraint("project_id", "revision", name="uq_report_authoring_revision"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.project_id"), nullable=False, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)


class ResultsWorksheetRevisionModel(Base):
    """Immutable edits, including any decision signed against exactly these fields."""

    __tablename__ = "results_worksheet_revisions"
    __table_args__ = (UniqueConstraint("project_id", "request_id", name="uq_worksheet_request"),)

    project_id: Mapped[str] = mapped_column(ForeignKey("projects.project_id"), primary_key=True)
    matrix_id: Mapped[str] = mapped_column(ForeignKey("confirmed_matrix_versions.confirmed_matrix_id"), primary_key=True)
    group_id: Mapped[str] = mapped_column(ForeignKey("confirmed_matrix_groups.confirmed_group_id"), primary_key=True)
    row_id: Mapped[str] = mapped_column(ForeignKey("confirmed_matrix_rows.confirmed_row_id"), primary_key=True)
    step_token: Mapped[str] = mapped_column(Text, primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[str] = mapped_column(Text)
    request_sha256: Mapped[str] = mapped_column(Text)
    saved_at: Mapped[str] = mapped_column(Text)
    payload_json: Mapped[str] = mapped_column(Text)


class StepExecutionRevisionModel(Base):
    """One atomic progress command, including the exact steps changed and their prior states."""

    __tablename__ = "step_execution_revisions"
    __table_args__ = (UniqueConstraint("project_id", "request_id", name="uq_step_execution_request"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.project_id"), primary_key=True)
    matrix_id: Mapped[str] = mapped_column(ForeignKey("confirmed_matrix_versions.confirmed_matrix_id"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[str] = mapped_column(Text)
    payload_json: Mapped[str] = mapped_column(Text)


class MeasurementSourceRevisionModel(Base):
    """Parsed evidence is immutable and can be reused after a Matrix revision."""

    __tablename__ = "measurement_source_revisions"
    __table_args__ = (UniqueConstraint("project_id", "source_id", name="uq_measurement_source"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.project_id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    source_id: Mapped[str] = mapped_column(Text)
    metadata_json: Mapped[str] = mapped_column(Text)
    blocks_json: Mapped[str] = mapped_column(Text)


class MeasurementReviewRevisionModel(Base):
    """One revision per command, including its per-block versions and replay receipt."""

    __tablename__ = "measurement_review_revisions"
    __table_args__ = (UniqueConstraint("project_id", "request_id", name="uq_measurement_request"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.project_id"), primary_key=True)
    matrix_id: Mapped[str] = mapped_column(ForeignKey("confirmed_matrix_versions.confirmed_matrix_id"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_id: Mapped[str] = mapped_column(Text)
    payload_json: Mapped[str] = mapped_column(Text)
