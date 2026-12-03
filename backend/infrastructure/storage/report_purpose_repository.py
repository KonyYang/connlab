"""Append Purpose edits independently of Matrix and the current Word document."""
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from backend.infrastructure.storage.models_report_purpose import ReportPurposeRevisionModel


class PurposeConflictError(ValueError):
    pass


@dataclass(frozen=True)
class PurposeDraft:
    revision: int = 0
    text: str = ""
    template_id: str | None = None


class ReportPurposeRepository:
    def __init__(self, session: Session):
        self.session = session

    def _latest(self, project_id: str):
        return self.session.scalars(
            select(ReportPurposeRevisionModel)
            .where(ReportPurposeRevisionModel.project_id == project_id)
            .order_by(ReportPurposeRevisionModel.revision.desc()).limit(1)
        ).first()

    def get(self, project_id: str) -> PurposeDraft:
        row = self._latest(project_id)
        return PurposeDraft(row.revision, row.text, row.template_id) if row else PurposeDraft()

    def save(self, project_id: str, expected_revision: int, text: str,
             template_id: str | None, templates) -> PurposeDraft:
        current = self._latest(project_id)
        revision = current.revision if current else 0
        if expected_revision != revision:
            raise PurposeConflictError("Purpose changed. Reload the saved draft before editing.")
        if current and text == current.text and template_id == current.template_id:
            return PurposeDraft(revision, text, template_id)
        if not current and not text and not template_id:
            return PurposeDraft()
        name = source = digest = ""
        if template_id:
            # Portability carries the source even if the receiving workstation's
            # local template collection does not yet include this entry.
            if current and current.template_id == template_id:
                name, source, digest = current.template_name, current.source_name, current.source_sha256
            else:
                template = next((t for t in templates.list(1) if t["id"] == template_id), None)
                if template is None:
                    raise LookupError("The selected Purpose template is unavailable.")
                name, source, digest = template["name"], template["source_name"], template["source_sha256"]
        saved = PurposeDraft(revision + 1, text, template_id)
        inserted = self.session.execute(insert(ReportPurposeRevisionModel).values(
            project_id=project_id, revision=saved.revision, text=text, template_id=template_id,
            template_name=name, source_name=source, source_sha256=digest,
        ).on_conflict_do_nothing(index_elements=["project_id", "revision"]))
        if inserted.rowcount != 1:
            raise PurposeConflictError("Another edit was saved. Reload the saved Purpose.")
        return saved
