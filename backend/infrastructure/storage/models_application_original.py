"""Append-only DOCX snapshots. No startup backfill from project folders."""

from sqlalchemy import ForeignKey, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.infrastructure.storage.database import Base


class ApplicationOriginalModel(Base):
    __tablename__ = "application_form_originals"

    project_id: Mapped[str] = mapped_column(ForeignKey("projects.project_id"), primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    form_id: Mapped[str] = mapped_column(ForeignKey("application_forms.form_id"))
    source_name: Mapped[str] = mapped_column(Text)
    output_name: Mapped[str] = mapped_column(Text)
    source_asset_id: Mapped[str | None] = mapped_column(String(64))
    sha256: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    fields_json: Mapped[str] = mapped_column(Text)
    imported_at: Mapped[str] = mapped_column(String(40))
