"""Early project Purpose drafts and the local historical wording collection."""
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path, PureWindowsPath
import re
from tempfile import TemporaryDirectory

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.api.dependencies import get_session, get_settings
from backend.api.routes_live_report import require_legacy_report
from backend.application.report_authoring.purpose_wording import purpose_specification
from backend.infrastructure.files.report_chapter_patterns import ChapterPatterns
from backend.shared.config import Settings
from backend.infrastructure.office.report_purpose import read_historical_purpose
from backend.infrastructure.storage.models import ProjectModel
from backend.infrastructure.storage.report_purpose_repository import (
    PurposeConflictError, PurposeDraft, ReportPurposeRepository,
)

router = APIRouter(tags=["report-workspace"])
_PROJECT = "/api/projects/{project_id}/report-workspace/purpose"
_TEMPLATES = "/api/report-templates/purpose"
_MAX_UPLOAD = 64 * 1024 * 1024
_MAX_TEXT = 40_000


class PurposeEdit(BaseModel):
    expected_revision: int = Field(ge=0)
    text: str = Field(max_length=_MAX_TEXT)
    template_id: str | None = Field(default=None, min_length=1, max_length=64)


class PurposeView(BaseModel):
    revision: int
    text: str
    template_id: str | None
    confirmed_fields: dict[str, str]
    origin: str = 'blank'


def _draft_view(project_id, draft: PurposeDraft, session: Session) -> PurposeView:
    from backend.infrastructure.storage.repositories import ProjectBasicInformationRepository

    basic = ProjectBasicInformationRepository(session).get_latest_confirmed(project_id)
    values = basic.values if basic else {}
    values = {key: str(value or "").strip() for key, value in values.items()}
    fields = {"product": values.get("product_description") or values.get("description_pn"),
              "test_item": values.get("test_item"), "specification": purpose_specification(values.get("applicable_specifications"))}
    origin = "manual" if draft.text.strip() else ("cleared" if draft.revision else "blank")
    return PurposeView(**asdict(draft), origin=origin, confirmed_fields={key: value for key, value in fields.items() if value})


class TemplateInput(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    text: str = Field(min_length=1, max_length=_MAX_TEXT)
    source_name: str = Field(default="", max_length=255)
    source_sha256: str = Field(default="", pattern=r"^(?:[0-9a-f]{64})?$")


class TemplateItem(BaseModel):
    id: str
    name: str
    text: str
    source_name: str
    source_sha256: str


def get_patterns(settings: Settings = Depends(get_settings), session: Session = Depends(get_session)) -> ChapterPatterns:
    from backend.infrastructure.storage.report_purpose_migration import historical_template_rows

    patterns = ChapterPatterns(settings.data_dir / "report_authoring_assets")
    for row in historical_template_rows(session):
        patterns.import_early_purpose(row)
    return patterns


def _repo_for_project(session: Session, project_id: str) -> ReportPurposeRepository:
    if session.get(ProjectModel, project_id) is None:
        raise HTTPException(404, detail="Project not found.")
    return ReportPurposeRepository(session)


def _valid_text(text: str) -> str:
    if re.search(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", text):
        raise HTTPException(422, detail="Chapter text contains characters Word cannot store.")
    return text.replace("\r\n", "\n").replace("\r", "\n")


@router.get(_PROJECT)
def get_purpose(project_id: str, session: Session = Depends(get_session)) -> PurposeView:
    return _draft_view(project_id, _repo_for_project(session, project_id).get(project_id), session)


@router.put(_PROJECT, dependencies=[Depends(require_legacy_report)])
def save_purpose(project_id: str, payload: PurposeEdit, session: Session = Depends(get_session),
                 templates: ChapterPatterns = Depends(get_patterns)) -> PurposeView:
    store = _repo_for_project(session, project_id)
    try:
        draft = store.save(project_id, payload.expected_revision, _valid_text(payload.text), payload.template_id, templates)
        return _draft_view(project_id, draft, session)
    except PurposeConflictError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@router.get(_TEMPLATES)
def list_templates(templates: ChapterPatterns = Depends(get_patterns)) -> dict[str, list[TemplateItem]]:
    return {"templates": [TemplateItem.model_validate(row) for row in templates.list(1)]}


@router.post(_TEMPLATES, response_model=TemplateItem)
def save_template(payload: TemplateInput, templates: ChapterPatterns = Depends(get_patterns)) -> TemplateItem:
    if not payload.name.strip() or not payload.text.strip():
        raise HTTPException(422, detail="Enter a name and the reusable Purpose text.")
    entry = templates.save(dict(
        chapter=1, name=payload.name.strip(), text=_valid_text(payload.text), conditions="",
        source_name=PureWindowsPath(payload.source_name).name, source_sha256=payload.source_sha256,
        source_title="1. PURPOSE", rows=None, layout=None,
    ))
    return TemplateItem.model_validate(entry)


@router.post(_TEMPLATES + "/inspect")
def inspect_template(file: UploadFile = File(...)) -> dict[str, str]:
    name = PureWindowsPath(file.filename or "").name
    if Path(name).suffix.lower() != ".docx":
        raise HTTPException(422, detail="Select a historical .docx report.")
    digest = sha256()
    size = 0
    with TemporaryDirectory(prefix="connlab-purpose-") as temporary:
        path = Path(temporary) / "source.docx"
        with path.open("wb") as stream:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > _MAX_UPLOAD:
                    raise HTTPException(413, detail="This Word document exceeds 64 MiB.")
                stream.write(chunk)
                digest.update(chunk)
        try:
            text = read_historical_purpose(path)
        except ValueError as exc:
            raise HTTPException(422, detail=str(exc)) from exc
    if len(text) > _MAX_TEXT:
        raise HTTPException(422, detail="The historical Purpose exceeds the maximum draft length.")
    return {"text": text, "source_name": name, "source_sha256": digest.hexdigest()}
